"""v53 CREW - brain-driven vehicles (step 7, USER 2026-11-01). Bots board vehicles (walk to an entry point, press E = DLL 'use', as the
stationary guns), drive them, work their guns and fight them by vehicle class:
  JEEP  (VTScoutCar)  fast, light, no gun: far flanking routes away from every known enemy, out of sight, into the enemy's capture points.
  APC   (VTApc)       armoured troop carrier: load passengers at the base, drive them to a drop point short of the objective, unload, the
                      top MG (a separate gunner seat) fights; then shuttle back for more.
  TANK  (VTLightTank / VTHeavyTank / VTArmoredCar) and TD (USER: tanks that only fight armour, e.g. the M10; also VTTankHunter): 1940s armour
                      doctrine as rules [D]: advance in bounds with halts to scan (bounding overwatch), fight from the short halt, keep the
                      frontal armour toward the most dangerous armour / AT threat, stand off from known AT infantry, do not run far ahead of
                      the own infantry into a defended objective, pull back to a repair pad when badly hurt; the TD sets an ambush (overwatch)
                      on the enemy armour's approach, shoots armour only (coax for self-defence) and relocates after shooting (shoot and scoot).
  ARTY  (VTArtillery) driver keeps the gun behind friendly lines, away from every known enemy; the gunner (separate seat) shells enemy
                      positions the TEAM knows (no omniscience) with a ballistic arc; the driver turns the hull for the gun's yaw limits.
FACTS used (REFERENCE 2.6 / 4.2 / 9, vehicles_<mod>.json from tools/vehcrew.py):
  - Every land vehicle: steer = input slot 0 (Engine / front wheels setInputToYaw c_PIYaw; AI driveTurnControl PIYaw), throttle = slot 3
    (Engine setInputToRoll c_PIThrottle; AI driveThrottleControl PIThrottle). The driver seat (root PCO) also carries the turret: yaw bundle
    input 4 (MouseLookX), gun pitch bundle input 5 (MouseLookY), main gun on Fire (slot 8), coaxial MG on AltFire (slot 23, setInputFire
    c_PIAltFire). Nested PCOs = gunner / passenger seats (tank MG, APC MG, artillery gun, passenger benches).
  - Brain bots enter with DLL 'use' (0x546340: nearest FREE seat whose entry lies within its own radius; occupied seats are skipped -
    static trace 2026-11-01) and stay brain-owned (B field 29 = 1, DLL v98). ctl = throttle / look / fire / lookY (held ms); DLL v102h 'ctlx i 0 v'
    = steer (slot 0, also on the setInput path), 'ctlx i 23 v' = coax (sets mask bit 23).
  - B row of a brain driver: fields 5-9 = the soldier object's matrix = [soldier+0x3C] = the PCO's matrix when in the driver seat (vp3: the MG
    driver seat makes [soldier+0x3C] the PCO) [U for tanks -> VDRV lines compare it with the 'vehs' row]; 26-28 the seat point; 30-34 gun parts.
UNVERIFIED (measured live, logged): the steer sign (+slot 0 = which way: VCAL lines learn it per vehicle and gear), the turret yaw sign and
rate per unit lookX (learned like the gunner's), whether throttle magnitude matters in vehicles (only +-1 / 0 are used), shell gravity for
templates without gravityModifier (rounds.py ROCKET lines measure the drop), whether vision rays started inside a hull hit it (ray_off).
Values marked [D] are design choices."""
import json, math, os, re, time
from .vnav import VNav
from . import vdrive as _vdrive_mod   # v59z215
from . import escape as _esc_mod427   # s8t427 ESCAPE
from . import mineway as _mw432   # s8t432 MINEWAY (rules at brainlib/mineway.py)
from . import vnav as _vnav_mod   # v58p: WET_BANK_* for the VBANK log line
from . import hullwalk   # v59z150: boarding walks round the hull
from .vehicles import ballistic_el, rocket_g, weapon_g, HUNT_TYPES, gun_aim_y as _gun_aim_y
from .perception import view_cap as _pm_view_cap   # s8t364 FOGCAP (reads perception.VIEW_M at call time)
try:   # v59 (USER 2026-11-03 step 8): brain-driven ships; v59b: an import failure never stops the brain (s8t2: it did - numpy)
    from .naval import Naval, SHIP_ROLE, CRAFT_VT, TRANS_PLAYER_WAIT_S; _NAVAL_ERR = None
except Exception as _e:
    Naval = None; SHIP_ROLE = {"VTCarrier": "carrier", "VTDestroyer": "destroyer", "VTBattleship": "battleship"}; CRAFT_VT = {}; TRANS_PLAYER_WAIT_S = 5.0; _NAVAL_ERR = repr(_e)
try: from .sub import SUB_BOARD_M, SUB_USE_M   # v59z60
except Exception: SUB_BOARD_M, SUB_USE_M = 15.0, 4.0

def wrap(a): return (a + 180.0) % 360.0 - 180.0
PLANE_VTS = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")   # v59z16
SHIP_SEE_M = 1200.0   # [D] v59z16: an enemy ship this close is a gun target even if the team has no report of it (ships are big, sea is open)
GUN_REFILL_S, GUN_RETRY_S = 15.0, 60.0   # [D] v59z17: APC waits this long for a new gunner / then no new try for this long
SHIP_GUN_R = 1500.0   # [D] v59z17: driver-gun range for enemy ships (gunner.SHIP_GUN_M)
SHIP_AIM_DY = 4.0     # [D] v59z16: aim this far above a ship's root (hull side / superstructure)
def hd_of(dx, dz): return math.degrees(math.atan2(dx, dz))

ROLE_BY_VTYPE = {"VTScoutCar": "jeep", "VTApc": "apc", "VTArtillery": "arty", "VTLightTank": "tank", "VTHeavyTank": "tank",
                 "VTArmoredCar": "tank", "VTTankHunter": "td", **SHIP_ROLE, "VTSubmarine": "submarine"}   # v59: carrier / destroyer / battleship (naval.py); v59z60: subs (brainlib/sub.py)
TD_NAMES = {"m10", "sturmtiger"}   # USER 2026-11-01: 'tanks that only have AT abilities (such as the m10)' (data: the M10 also has a coax Browning on AltFire)
# v59z170 + sturmtiger (USER 2026-11-22 19:40 notes: 'Are the axis using their tank destroyer? I didnt notice it engaging'. FACTS [V log]: SturmTiger =
# VTArtillery in vehicles_XPack2.json (rocket mortar 200 m/s) -> role 'arty'; bot17 drove it in 'battery' mode toward a far firing point, stuck at
# (944.5,784.9) 'why vavoid' from 19:42:22, later drivers in 'flee' mode, crew_arty_shots 0 all round): it fights as a tank destroyer [D, USER]
GUN_CARRIER_ROF = 1.0         # [D] v59z114: see Crew.gun_carrier
ROLE_PRIO = {"tank": 0, "td": 0, "arty": 1, "apc": 2, "jeep": 3, "carrier": 0, "destroyer": 0, "battleship": 0, "submarine": 0}   # [D] which empty vehicle a free bot takes first
CTL_MS_V = 400                # [D] crew ctl hold (resent every tick)
BOARD_BASE_M = 90.0           # [D] a bot takes a BASE vehicle (spawned at its team's spawner) within this distance
BOARD_NEAR_M = 35.0           # [D] ... any other empty own vehicle within this
KIT_WAIT_S, KIT_NEAR_M, KIT_DEFER_S = 20.0, 150.0, 60.0   # [D] v59z112 (crew.kit_gate): a vehicle must have stood free this long before a bot on another kit takes it / a teammate on ITS kit this near it comes first / but only until it has stood free this long (sim: 41 deferrals, 11 plane boardings against 59 without the rule - a pilot who is busy must not keep a plane on the ground)
KIT_VEH_ROLES = ("tank", "td", "apc", "arty")   # v59z112: the crew kit's vehicles (= kitsel.CREW_VEH_ROLES)
ELEV_BACK_MAX_M, ELEV_REPLAN_S, ELEV_GOAL_S, ELEV_REACH_M = 100.0, 6.0, 20.0, 6.0
# s8t284 TRIED AND REVERTED (an elevation hysteresis: a target skipped within 3 s back only inside the limits): it cut the target / no-target
# flicker at limit + 1 deg (CREWTGT re-logs) but sim Tobruk 2 seeds lost ~40 % of the turret time on soldiers < 45 m (187 / 420 -> 110 / 258 s) -
# a close soldier is ~1.4 deg tall at 20 m, so the gate can open with the gun 1 deg past its limit. Keep the 1 deg margin as it is.
BADPLAN_RETRY_S = 20.0        # [D] v59z66: re-plan interval to a goal found unreachable within BADGOAL_S
BADGOAL_M, BADGOAL_S, ELEV_BLOCK_S = 15.0, 40.0, 30.0
STEAL_BOARD_M, STEAL_BOARD_S = 400.0, 150.0   # [D] v59z58c: the plane-steal job's walk limit / time limit (air.steal_tick picks within 350 m)
BEACH_M, BEACH_CACHE_S, BO_ARMOUR_M = 60.0, 2.0, 120.0
BO_HYST_M = 120.0             # [D] v59z60: a started breakout lasts until this far beyond BREAKOUT_M
VEH_HOLD_STUCK_S = 8.0   # [D] v59z150: a vehicle_avoid hold this long behind a vehicle that will not move (empty / not brain-driven, standing) counts as stuck
REJOIN_M, REJOIN_CAP, REJOIN_MAX = 30.0, 6000, 2   # [D] v59z151: after a stuck - search to the route point this far on, at most this many expansions, this many in a row
LANE_TURN_DEG, LANE_HOLD_MAX_S, LANE_STUCK_S = 90.0, 25.0, 10.0   # [D] v59z151: inside a narrow lane a new goal more than this off the hull waits (at most this long; not within this long after a stuck - its way ahead failed)
# s8t432 POCKETBACK (log sweep of the USER's Wake round 2026-12-12). FACTS [V bf42brain.log 16:01:21-16:03:39 + offline planner]: Sherman bot19 rolled 2 m past the
# end of its route at (1258,1152) into a hollow of five planner cells (1238..1258,1142..1150) the planner sees no way out of - 'no path' after 10
# expansions whatever the goal, it stood there two minutes. RULE [D] (switch pocketback): a search that runs dry within POCKET_EXP expansions = a closed
# pocket: the vehicle backs out along its own track (came_from) POCKET_S at a time and plans again, at most POCKET_N times in POCKET_AGAIN_S. 0 = as before
POCKET_EXP, POCKET_S, POCKET_N, POCKET_AGAIN_S = 60, 3.0, 6, 120.0
TRAIL_STEP_M, TRAIL_N, TRAIL_TOL_M, TRAIL_AGE_S, TRAIL_JUMP_M = 1.0, 30, 1.5, 90.0, 15.0   # [D] v59z156: the hull centre's own track (a point per m, the last 30); a back-off along it within this far / this old is driven ground
CROSS_SCAN_M, CROSS_LEAD_M, CROSS_BEYOND_M, CROSS_ON_M = 400.0, 200.0, 20.0, 10.0   # [D] v59z153: crossing look-ahead / tank lead range / route past it / 'on it'
CROSS_HOLD_M, CROSS_FOLLOW_S, CROSS_WAIT_MAX_S, CROSS_COMING_S, CROSS_NEAR_M, CROSS_BRAKE_T = 35.0, 60.0, 150.0, 15.0, 15.0, 2.0   # [D] v59z153: transports stop this far before it, follow this long after a tank was on it, wait at most, tank heading there seen this recently
CROSS_THREAT_M = 150.0   # [D] v59z215: see drive() 'TRUCKS FOLLOW THE TANKS'
CROSS_PROG_M, CROSS_STALL_S = 5.0, 20.0   # [D] v59z155: a coming tank must get this much nearer the crossing within this long, else waiting trucks go
HULL_WALK_M = 25.0   # [D] v59z150: within this of a vehicle a boarding walk takes its hull into account (brainlib/hullwalk.py)
LANE_LEAD_M, LANE_ALIGN_DEG = 8.0, 20.0   # [D] v59z150: lane entry - a point this far before the mouth on the lane's axis when the approach is this far off it (or the vehicle off the axis)
VEH_PASS_DEG, VEH_JAM_REPLAN_S = 25.0, 3.0   # [D] v59z60: a blocker more than this off the nose is driven past (crawl + steer); dead ahead this long -> re-plan around it   # [D] v59z58: breakout lasts while water is within 60 m; only enemy tanks / TDs within 120 m stop it
BREAKOUT_M, BREAKOUT_OBJ_M, PROGRESS_TOL_M, TANK_DEF_PEN_M, TANK_UNREACH_PEN_M = 150.0, 70.0, 10.0, 40.0, 600.0   # [D] v59z52 breakout / tank objective   # [D] v59z51 goal_bad / climb block
ELEV_CLIMB_M = 30.0           # [D] v59z40: a target above the gun arc -> drive up to this far from it
SIEGE_MAG_MAX, SIEGE_SPLASH_M = 20.0, 10.0   # [D] v59z189 crew.siege: a TD main gun with a magazine this small and a blast this big is a stand-off gun
SIEGE_RING_M, SIEGE_BEHIND_M, SIEGE_FRONT_R, SIEGE_REPLAN_S, SIEGE_MOVE_M, SIEGE_SELF_M = (170.0, 200.0, 230.0), 30.0, 400.0, 30.0, 60.0, 40.0   # [D] v59z189 siege_pos / turret
SIEGE_GROUP_R, SIEGE_GROUP_N, SIEGE_SCOOT_M = 12.0, 2, 20.0   # [D] v59z189: soldiers this close together worth a 20 m blast; a scoot leaves the last spot by this much
SIEGE_GROUP_M, SIEGE_FRONT_HYST_M = 60.0, 100.0   # [D] v59z189b siege_pos: the enemy group round the nearest one / front point change hysteresis
SIEGE_HOLD_MIN_S, SIEGE_NONE_S, SIEGE_FALLBACK_M = 45.0, 5.0, (60.0, 90.0, 120.0)   # v59z189c: 45 s (sim: picks every 20 s as paratroopers landed elsewhere - it never arrived)   # [D] v59z189 (sim: 4 SIEGEPOS in 7 s as the known-enemy centroid jumped;
                             # crew_siege_nospot 132 - high ground over the beach is past the gun's -8 deg): at least this long at a spot (scoot / no spot
                             # aside); after a search without a spot wait this long and go this far behind the front point on the enemy -> front axis
TGT_AIR_H, ELEV_IGN_S = 15.0, 30.0   # [D] v59z188: a soldier this high over the ground under it is airborne (no main-gun / reposition target); a target no
                                     # reposition can bring into the arc is left out of _elev_goal this long
INF_HALT_MAX_S = 8.0   # [D] v59z46: longest halt on seen soldiers before the tank closes in anyway
INF_CLOSE_M, INF_ORBIT_DEG = 35.0, 70.0   # [D] v59z40 infantry assault: close to this distance, then keep moving around the target at it   # [D] v59z39 elevation reposition (_elev_goal)
SPAWN_JOB_NEAR_M = 150.0      # [D] v59z39: a spawn job's vehicle must be this near (spawnsel only offers jobs with an own spawn point this near)
SPAWN_JOB_S = 60.0            # [D] v59z39: a spawn job (spawnsel) is honoured this long after it was last set (set every 1 s while dead)
BOARD_EVERY_S = 1.0           # [D] per-bot board check period
BOARD_TRY_S, BOARD_TRIES, BOARD_MAX_S = 1.2, 5, 45.0   # E every 1.2 s (use cool-down 1 s), max tries, give up after [D]
WET_ROUTE_M, WET_ROUTE_S = 8.0, 5.0   # [D] v59z129: water along the line to the bot's point that makes an amphibious vehicle its first choice; cache
SHORE_DIRECT_M, SHORE_PLAN_TICK, SHORE_LAND_KEEP_S = 30.0, 2, 60.0   # [D] v59z160: straight to the craft within this / shore routes planned per tick / waterline cache
SHORE_LAND_R = 60   # [D] v59z160: waterline search radius (m) around a floating craft's entry for the walk
WET_CROSS_M, WET_HOLD_RECHECK_S = 120.0, 5.0   # [D] v59z162 wet_hold: deep water on the straight line to the objective that is a sea crossing, not a river / recheck
WET_CACHE_M = 8.0   # [D] v59z192: a cached wet-crossing value holds while the bot stays this close to where it was measured
def dry_route(nv, cp, x, z):
    """v59z192 (s8t283, facts at Crew._wet_cross): True when the walk from (x, z) to point cp needs no deep water - the nav's metric field (65535 on
    every deep-water cell [V Market_Garden, Mimoyecques, GuadalCanal, Tobruk nav files]) is finite at the bot's dry open cell or, in a pocket the
    metric field misses, at the nearest open cell that has a value (nav.dist's own fallback, open_fin); False without metric fields"""
    mf_ = getattr(nv, "mfield", None)
    if mf_ is None or mf_ is getattr(nv, "field", None) or cp not in mf_ or getattr(nv, "water", None) is None: return False
    k_ = nv.open_k(x, z)
    if k_ is None or nv.water[k_]: return False
    f_ = mf_[cp]
    if f_[k_] != 65535: return True   # nav.INF
    k2_ = nv.open_fin(x, z, f_) if hasattr(nv, "open_fin") else None
    return k2_ is not None and not nv.water[k2_]
SHORE_SWIM_M, SHORE_SWIM_FROM_M = 16.0, 200.0   # [D] v59z164 swim_point: a moored craft this close to open dry ground may be swum to; walkers from this far
LCVP_BOX = (-1.7, 1.7, -5.5, 5.5)   # [D] v59z164: landing-craft hull box (x right, z forward; ~3.4 x 11 m) - vehicle data has no footprint for it
SHORE_NOGO_S = 60.0   # [D] v59z162: a craft this bot could not reach from dry ground is not offered to it again for this long
SWIM_BOARD_EVERY_S, SWIM_V_MS, SWIM_BOARD_EXTRA_S = 2.0, 2.0, 30.0   # v59z166 swim_board: check per swimmer [D] / swim speed (bot9 172 m in ~82 s = 2.1 m/s [V 15:50 log]) / time-limit margin [D]
SWIM_DMG_DELAY_S = 90.0    # v59z166 swim_board: the game's WaterDamageDelay (CommonSoldierData.inc, hazards.py) - deep-water time + swim must stay below it
# v59z227 / s8t327 NO SWIM TO A CRAFT OVER LAND (USER 2026-12-02: 'Yes, look into Island swim stalls'). FACTS [V brain logs 12-02 02:00 + 12-01 23:06, the walking
# map; scratchpad p327\island\ana linecheck.py]: men in the island's mooring basin (x 891-906, z 1515-1534 - in the sea after the moored Lcvp left, or on its
# deck spawn) were sent to the east-quay Lcvps (1031,1477) / (1079,1477) 131-195 m away: 'swims to the craft at rest' (swim_board: bot3, bot40, bot31, bot58
# at 02:01:19-02:01:34, bot21 / bot37 / bot54 at 23:07:25-23:07:40) or a deck-spawn BOARD that walked off the craft's side (bot48 02:00:49, bot21 23:07:09).
# The straight line runs over the island: 88-144 m of dry walking cells on it; every one stuck at the quay corner (906.2,1517.5) heading 108 ('pathmap
# blocked ahead 11111', 'RESCUE ... noway'): bot40 10 s, bot31 14 s, bot58 26 s, bot48 20 s, bot37 / bot54 10+ s, then swam to the beach anyway. The
# swim-boards that worked (bot1 02:01:57 48 m, bot37 / bot44 23:16:50 47 m) and the moored island craft run over 0 m of land; a swimmer leaving from the
# beach toward the basin craft (bot48 02:01:15) over 8 m. NOW [D]: for a swimmer or a man standing over deep water (a craft's deck), shore_craft skips a
# craft whose straight line crosses more than SWB_LAND_M of dry cells (open or blocked, neither deep water nor wet; outside the map box = water), every
# SWB_STEP_M (shore_craft_land; SHORECRAFT ... over land, up to SWB_LOG_N lines). Switch swimbline (0 = the old straight swim / walk).
from . import switches as _sw27
# s8t421 PLANQUEUE (facts at plan()): a re-planned vehicle keeps its queue place, a stuck vehicle's short search (_rejoin) goes REJOIN_FRONT_S ahead,
# a search that finishes early hands the rest of PLANQ_SLICE_MS to the next (at most PLANQ_MAX_JOBS a loop); VQUEUE line when PLANQ_LOG_N or more
# wait (every PLANQ_LOG_S). Switch planqueue (0 = one oldest-first slice per loop, restarts at the back) [D]
PLANQ_ON = _sw27.flag("planqueue", True)
REJOIN_FRONT_S, PLANQ_MAX_JOBS, PLANQ_SLICE_MS, PLANQ_LOG_N, PLANQ_LOG_S = 1.0e5, 3, 6.0, 4, 20.0
# s8t421 MAPBACK (USER same note. FACT [V log 14:25:41-14:27:09]: the Patton at (1441.0,603.5) hd 179 pushed (thr +1, spd 0.0) into ground the
# vehicle map shows open, VSTUCK 'cell ahead blocked' x3; each back-off was refused - the map called the way back blocked (crew_back_blocked 7) -
# so it stood 90 s until the 3rd stuck forced it; it backed 9 m at once): a vehicle stuck going forward or back on ground the map calls OPEN backs
# off the other way even when the map calls that way blocked - the map is wrong here (forced back-off) [D]
MAPBACK_ON = _sw27.flag("mapback", True)
SWB_LINE_ON = _sw27.flag("swimbline", True)   # switch swimbline
SWB_STEP_M, SWB_LAND_M, SWB_LOG_N = 2.0, 6.0, 20   # s8t327 review: 6 m (was 10) - every swim-board that worked crossed 0 m; bot48's 8.3 m one (beach -> moored craft) also jammed at the quay corner and failed 5 entries
# v59z228 / s8t328 SWIM ROUND TO A FREE SEAT (USER 2026-12-02: '"Men drop into the island basin to board the moored landing craft from the water and often can't get
# in." can you fix this now?'). FACTS [V replay 20261202-020018 + bf42brain log of that round; scratchpad p328 basin_rp.py / basin_eps.py / noent_basin.py]: 22 water
# episodes beside the two moored island Lcvps ((893,1532) / (896,1519), both heading -z, end to end ~2 m apart): 10 ended in a seat after 1-3 s, 10 swam 16-61 s (338 s
# of water in all) and climbed out at the east quay (915,1508) / (909,1512). Every swimmer came from the east quay and held at 3.49-4.06 m from the craft's centre line
# on that side (the brain's LCVP_BOX + a soldier = 2.3 m). The DLL's noentry diag lists the game's own entries: passengers in two rows at local x -0.65 / +0.65 on the
# deck (y +2.9 over the craft's root 14.55; water 16.0, swimmer body 15.51), gunner (0, +2.3, -1.1) r 1.0, driver (0, +2.0, 0 / -3) r 6.0 - the vehicle data has the
# passenger entries at (0, 0, +1) (the seat's own offset only). In all 11 failed boardings (9 'not entered after 5 tries', 2 'vehicle left') a FREE entry (occ 0) lay
# in the far row (+0.65, 0 / +1.8) 5.01-5.64 m (3D) from the swimmer, the near row full; the game's AI form takes a free entry within 5.0 m 3D [V bf42ai.c 'use'], the 10
# water entries came from 4.06-5.78 m off the near side. NOW [D] (switch swimside): a shore-craft swimmer whose E gets 'noentry' with a free entry of that craft in the
# diag swims to that entry's side of the hull (SWS_SIDE_M from the centre line, level with it), round the bow / stern and past the other landing craft near (hold boxes
# SWS_SIDE_M / SWS_END_M; another craft as its bounding box in this frame), presses E once that entry is within SWS_REACH_M (3D); up to SWS_MAX switches a plan, each
# gives the tries back and adds the swim to its time limit. swim_point (the first approach) uses the same side distance; BOARDALT (beside the data entry = inside the
# hull) is skipped for such a swimmer. Review (s8t328): the target must be deep water with a clear leg; no switch that would outlast the deep-water timer (hazards);
# a crowded-out diag uses the craft's learned layout (_sws_layout: per craft, latest sighting, far side first); a taken driver seat ('want driver seen N occ N') or
# every non-driver seat taken ('want gunner seen N occ N') still ends the plan as before; no seat change (the game takes any free entry); the rule and its hold lines
# only for the Lcvp layout (_sws_lcvp: lcvp, itlcvp, lcvp_omaha*), other boats near as obstacles by their own hull. naval BOATHOLD waits for such a swimmer (sws_eta).
SWS_ON = _sw27.flag("swimside", True)   # switch swimside
# v59z249 FILL ONE BOAT (s8t351, facts at naval PIER BOATS: the four FH Stalingrad river boats 9 m apart each got 1-2 men - every boarder took the driver
# seat of an empty boat first): a landing craft at the shore that is already LOADING (a man in its driver seat, or a boarder walking to that seat, and
# no trip under way) is offered before an empty craft when it is at most FILL_EXTRA_M farther than the nearest offered craft; the first man still
# drives an empty craft when none is loading (switch fillboat)
FILL_ON = _sw27.flag("fillboat", True)
FILL_EXTRA_M = 40.0
# v59z250 BOAT BOARDING (s8t352, USER FH Stalingrad quick test 15:02: 'the bots fall into the water/into the boats trying to get board the boats and then get
# stuck on other vehicles/objects and can't board'). FACTS [V bf42brain.log 15:02:49-15:05:44]: 42 BOARD plans, 14 in; 11 'not entered after 5 tries', 5
# 'blocked - stuck after the side-steps'; 44 STUCKPOS, all BOARD, 41 of them 5.6 m over the river bed at the boats' sterns (602,396) / (596,396) / (604,398)
# (local to the boat at (604.3,401.9): (-0.3,-5.9) pinned behind a stern, (-1.2,-3.6) = standing INSIDE a neighbouring boat); the quay top is ~78.2, the
# water 75.0, the boats' entries 73.1 - nothing is in reach from the quay, every boarder swims. [V vehicles_FH.json riverboattransport]: no footprint ->
# the board walk's hull was hullwalk's default 2.6 x 6 m box (BOARDHULL corners (594.1,398.2) = local (-1.95,-3.65)) while the boat is ~3.4 x 11 m
# (LCVP_BOX; swim_point already used it) - the 'round the hull' route cut through the real stern and the neighbours were no obstacles at all (_sws_boxes
# only for the Lcvp layout); the approach point (x, -6.2) behind the stern is 6.06 m 3D from the passenger entries (0,0,0) r 6 at the centre - in reach of
# the DRIVER entry (0,0,-2.5) only, so every second man pressed E there in vain ('noentry', no boat entry within 6 m); and a man who dropped INTO another
# boat kept walking for his own (trap_tick skips BOARD plans) against its gunwale. [V bf42ai.c v102y]: the 'E{... r 3.000 occ 1 ... pco -}' rows in those
# diags are other SOLDIERS (every soldier has an entry), not seats.
# RULES [D] (switch boatboard) for a shore-craft boarder of a landing craft: the hull is the data footprint else LCVP_BOX, and every other landing craft at
# rest within SWS_NEAR_M is an obstacle (its box); the approach point moves to the nearest point beside the hulls from which an entry of the WANTED seat
# is in the game's 3D reach for a body at the water level (the plane rule of v59z161); a boarder standing on foot inside the hull box of an own landing
# craft at rest (body INHULL_DY over its root) presses E there - for that craft when it has a seat for him (his plan moves to it)
BOATBOARD_ON = _sw27.flag("boatboard", True)
INHULL_DY = (-1.5, 4.2)   # v59z251: was 3.0 - [V JUMPPROBE 16:39] men standing in a moored river boat are 3.2 m over its root (deck 76.3, root 73.1); the piers / quay are 5.2-5.7 m up
# v59z251 PIER BOARDING (s8t353, USER after the v59z250 quick test 16:38 + 2 screenshots - men crowded inside a moored boat, swimmers pressed against a hull:
# 'Problem appears to persist'). FACTS [V bf42brain.log 16:38:41-16:40:32 + DLL noentry diags + modwork/FH Riverboat/Objects.con + the walking map]:
# (1) the river boat's four passenger entries (radius 6) are at its passenger PCOs (+-1.0, 2.15, +-2.0) - the diags list them free at local (0.6,1.9) /
# (-1.4,1.9) 2.2 m over the root, seated men 1 m higher - but vehicles_FH.json had every seat entry at (0,0,0): tools/vehcrew.seat_info walked each nested
# PCO from 0/0/0 (the same for 601 seats of FH vehicles, 62 of bf1942 - tools/seatpos.py adds 'pco_pos'); (2) between boats 1 / 2 and 3 / 4 lie wooden
# piers (walking map: open, not deep water, x 590-591 and 608-609, z 395-410, 2 m wide; spawns on them at y 78.3-78.5); from a pier at y 78.3 the
# near seats of BOTH boats beside it are 3.6-4.6 m (3D) away - every passenger could press E from the pier, nobody needs to swim; (3) instead the
# swim point / BOARDREACH sent them to the water beside the hull (bot24 / bot29 / bot37 / bot39 from the 3-4 pier to boat 2's side across boat 3: they
# dropped INTO boat 3 at y 76.3 and pressed against its far gunwale until it sailed with them - INHULL_DY stopped at 3.0); bot46 / bot62 from the 1-2
# pier to boat 4 (22-24 m) swam straight into boat 2's side ('steer wp2d 1 pts', no route round); bot62 / bot9 then pressed E 6.2-6.8 m from boat 4's
# only free entry (local (1.0,1.9)) - 10 'not entered' / 'blocked' ends; the driver's own entries (0,0,-2.5) / (0,0,0.5) are at the root height 73.1
# (under water) - from a pier out of reach (a passenger in the boat takes the wheel: naval._pax_wheel).
# RULES [D]: seatpos - a seat entry is at its PCO's position + the entry offset (data 'pco_pos') for the landing craft boarded from the shore (not the
# Lcvp layout - the s8t328 swim rules learn its free entries from the diags); seatposall - the same for every vehicle (601 FH seats move: off until
# tested); dryboard - a shore-craft boarder on dry ground with no entry of his seat in reach walks to the nearest open dry walking-map cell within
# DRY_NEAR_M of the craft (piers count) from which one is in the game's 3D reach at his own height, by the walking map; only with none there the old
# swim point; a wet board route the walking map refuses goes round the hull boxes anyway (water)
SEATPOS_ON = _sw27.flag("seatpos", True)
SEATPOS_ALL_ON = _sw27.flag("seatposall", False)
DRYBOARD_ON = _sw27.flag("dryboard", True)
DRY_NEAR_M, DRY_PAD_M, DRY_EXP, DRY_KEEP_S = 12.0, 0.2, 12000, 15.0   # [D] candidate square half side round the craft / reach margin at the cell centre (on top of REACH_MARGIN_M) / max cells of the dry-walk search box / cache s
# s8t353 review (2 agents, 7 of 9 findings confirmed) [D]: (1) a pier spot that reaches only TAKEN seats -> E refused there 5x and the boat refused: the
# DLL noentry diag lists every entry of the boat 'occ 0/1' at the game's own positions ([V 16:39:18 bot9: boat 1's entries (587.58,75.34,403.84) /
# (585.58,..) / (587.58,75.29,399.84) / (585.58,..) = root (586.58,73.14) + (+-1.0, 2.2, +-2.0) - the pco_pos spots]) -> _occ_note keeps the taken ones
# per boat (while its crew only grows, DRY_OCC_S at most); reach_any(free_only) / the dry spot / the foot offers skip them; a refusal re-targets to a
# spot reaching a free seat (else the old swim); (2) a driver offer turned 'passenger' (wheel) still counts as the boat's driver claim for FILL ONE
# BOAT, and only while a passenger seat is free; (3) the craft moved > 2 m -> the dry spot again; (4) a shore plan without a dry spot looks again every
# DRY_RECHECK_S on dry ground (far / higher starts, budget waits, the player's GET IN); (5) at most DRY_TICK_CELLS search cells per brain tick
# (round-start waves: 4-45 ms a search); (7) the walk picks, within DRY_SLACK of the first in-reach cell, the cell deepest in reach.
# SECOND REVIEW (1 agent, 5 findings, all fixed): the mover counts < 1 m as arrived (no walk 'to the centre' possible) -> arrived at the spot: E when he
# or the spot's centre reaches a free seat (the game's reach is REACH_MARGIN_M wider; a refusal with no taken seat learned -> a spot DRY_EDGE_PAD deeper),
# else (its seats were taken meanwhile) another spot; a spent budget HOLDS the man a tick (never ends the plan), after DRY_FORCE_N waits he searches
# anyway; want_board waits a check (BOARD_EVERY_S) instead of judging a boat 'not on foot'; a driver plan's look-again also tries the passenger seats
# (wheel); the taken list is forgotten when the driver seat changes hands (the wheel man moves over) or a human leaves; the 'full in the game' end waits
# while a seat of his kind is not known taken (the diag lists only 12 entries within 6 m)
DRY_OCC_S, DRY_OCC_TOL, DRY_RECHECK_S, DRY_TICK_CELLS, DRY_SLACK, DRY_EDGE_PAD, DRY_FORCE_N = 90.0, 0.5, 2.0, 15000, 20, 0.6, 3
DRY_ARRIVED_M = 1.05   # = move.ARRIVE_M 1.0 (the mover's 'arrived' - it sends nothing nearer) + 0.05
# (FACT [V level StaticObjects.con + walking map]: each pier is two 'woodock' pieces (z 394.1 / 403.1); the walking map blocks their seam row z 398, the
# geometry has no wall there - the dry walk does not cross it [D: a 1-cell seam looks like a thin fence] (s8t355 seamstep: it does now): from the quay the rear pier-side seats, the
# men spawning on the outer pieces (591.5,404.5) / (608.9,398.2) reach the front ones from where they stand)
# s8t355 (v59z253, USER 2026-12-06 Stalingrad: 'they're just not taking the last two seats in every boat and standing on the docks/falling into the
# water'). FACTS [V bf42brain.log 18:21-18:24 + vehicles_FH.json + the walking map]: the river boats sat at crew 3/5 - 4/5 after 52 s ('BOATHOLD ...
# crew 3/5, ... waited 52 s'); a passenger entry lies at its PCO (+-1.0, 2.15, +-2.0) = y 75.3, the pier decks at 78.0-78.2: from every pier cell the
# boat's far-side seats are beyond reach_ents' 5.5 m (3D), only the pier-side pair is in reach; 140 of 140 refused presses at the piers listed free
# entries only beyond 6.0 m (none in reach) and the diag rarely listed the target boat's own entries (12 entries within 6 m, in query order) - nothing
# was learned, the same spot was pressed until 'not entered after 5 tries' -> SHORE_NOGO (standing on the pier) or the swim point (the water); the seat
# key works on the river boat ('LCVPWHEEL bot7 ... takes the driver seat by its key' -> 'CRAFTSEAT bot7 ... as driver' the same second).
# seatshift - a passenger seated in a moored shore craft (seatpos craft, at rest, no trip) who pressed E for it on DRY ground asks the DLL for the seat
# list ('seat i 0') every SHIFT_Q_S: the exact taken seats go to the taken-seat memory (_dry_occ) for the boarders; his own seat reached from a dry
# cell and a free passenger seat reached from NO dry cell (the _dry_point test at his press height: _seat_dry_reach) -> 'seat i <key>' to the farthest
# such seat from where he pressed: his pier-side seat is free for the next man. A boarder with no dry spot reaching a free seat WAITS on dry ground SHIFT_WAIT_S (SHIFT_WAITS times a
# plan) while such a man sits in the boat and a seat is free in it (no swim, no SHORE_NOGO); the foot offers count the taken seats of such a boat.
# occinfer - a refused press on dry ground marks every entry of the craft within max(5, radius) - OCCINF_PAD (3D, from the reply's 'pos') taken (the
# game takes any free entry inside its radius: none of the 140 refusals had one), the diag's own 'occ 0' entries stay free (_occ_note after it).
# seamstep - the dry walk crosses a ONE-cell blocked wet cell between two open wet cells in a straight line (SEAM_COST; the pier seam above), jumps
# ('jump i 150') with the seam SEAM_JUMP_M ahead; a seam a man stood at SEAM_FAIL_S (or ended his plan at) is not crossed for SEAM_BAD_S
# (s8t356: only real seams - open wet cells on both sides along x or z - count for the jump / the marks; a plan end marks it only when STUCK: 'blocked' /
# 'time limit', not 'full')
SEATSHIFT_ON = _sw27.flag("seatshift", True)
OCCINFER_ON = _sw27.flag("occinfer", True)
SEAMSTEP_ON = _sw27.flag("seamstep", True)
SHIFT_Q_S, SHIFT_GAP_S, SHIFT_WAIT_S, SHIFT_WAITS, SHIFT_PRESS_S, SHIFT_BAD_S, SHIFT_REPLY_S = 3.0, 3.0, 8.0, 3, 600.0, 600.0, 2.0   # [D]
OCCINF_PAD = 0.4   # [D] inside the game's reach (bot2 got in 5.95 m from an entry of radius 6.0)
SEAM_COST, SEAM_JUMP_M, SEAM_JUMP_GAP_S, SEAM_FAIL_S, SEAM_BAD_S = 30, 1.4, 1.5, 10.0, 300.0   # [D] 3 cells' walk / look-ahead / jump gap / stall at a seam / memory
_SEAT_RX = re.compile(r"(\d+):(occ|free|\?):(\S+)")
SWS_SIDE_M, SWS_END_M = 3.95, 7.5   # [V replay: swimmers held 3.49-4.06 m (most 3.85-4.06) off a moored Lcvp's side] / [D] 2.0 m beyond LCVP_BOX at the bow / stern (no swimmer went round there)
SWS_REACH_M, SWS_MAX, SWS_NEAR_M, SWS_LOG_N = 4.7, 3, 30.0, 60   # [D] 0.3 m inside the AI form's 5.0 m / switches per plan / other landing craft this near are obstacles / log lines
SWS_DY_M = 1.94   # [V diags: a swimmer's body 1.91-1.94 m under the passenger entries] when the craft's or the bot's height is unknown
SWS_LAYOUT_N, SWS_EXIT_S, SWS_EXIT_PAD_S = 6, 55.0, 3.0   # s8t328 review: a diag with fewer own entries is crowded out [D] / = hazards.SWIM_EXIT_S (a quay plan's deep-water limit) / [D] margin
SWS_BOX = (-(SWS_SIDE_M - hullwalk.SOLDIER_R), SWS_SIDE_M - hullwalk.SOLDIER_R, -(SWS_END_M - hullwalk.SOLDIER_R), SWS_END_M - hullwalk.SOLDIER_R)   # inflated by hullwalk = the hold line
_SWS_RX = re.compile(r"E\{d ([\d.-]+) p ([\d.-]+),([\d.-]+),([\d.-]+) dy ([\d.-]+) r ([\d.-]+) occ (\d)")
SHORE_AFLOAT_M, LC_HOME_M, WET_RIDE_M, WET_RIDE_BOARD_S = 1.5, 50.0, 300.0, 90.0   # [D] v59z190: see shore_craft / want_board (a craft on land is no ride; home = within the
#   level's landing-craft abandon distance of its spawner; a man whose way crosses a sea is offered a waiting transport plane this far off, walk limit)
LC_WALK_K, LC_WALK_ADD_M, LC_NOGO_S = 1.5, 150.0, 300.0   # [D] v59z194 shore_craft: walk short enough = no craft (k x straight + add) / a craft whose trip found no water route rests this long
# v59z196 shore_craft TIME RULE (replaces the LC_WALK_K distance rule where a dry walk exists): the craft is offered when walk to it + LC_BOARD_S +
# the boat leg (ferry.trip_eta) + the walk from that beach to the point, plus LC_GAIN_S, is no longer than the dry walk. FACTS: [V replay
# 20261127-234207, scratchpad rep_footspd.py] bots on foot make 4.38 m/s median progress over 10 s windows (p25 3.55, p75 4.70); [V bf42brain.log
# 23:46:18-37 FERRY trip 1] the harbour Lcvp ran 200 m from rest in 15.4 s (13.0 m/s), loading 6 s, ramp 2.5 s; [V HUMANVEH 23:42:59-23:43:24]
# the player's Lcvp 330 m in 25.8 s (12.8 m/s); 30 s windows of travelling bots (>= 60 m net) 4.28 m/s median [D: LC_DETOUR_K walk to the craft
# over the straight distance; LC_GAIN_S 0 = a tie goes to the boat: the walk estimate is a non-stop walk at the moving median - the Anzio dry walks
# cross the front at o_bunker - while the boat leg was measured in the game; sim s8t288 with 10 s: 7 of 8 radiobunker bots 'boat 90-101 s vs walk
# 94-100 s' -> walked]
LC_FOOT_MS, LC_BOAT_MS, LC_BOARD_S, LC_GAIN_S, LC_DETOUR_K = 4.4, 12.5, 12.0, 0.0, 1.2
DRY_SWIM_M, DRY_SWIM_K = 40.0, 2.0   # [D] v59z195 dry_walk: a swimmer's walk starts at the nearest land within this / the swim there counts this many times
SHORE_CRAFT_M, SHORE_CP_M, SHORE_BOARD_S = 250.0, 300.0, 90.0   # [D] v59z160: landing craft at a shore offered within this (Mimoyecques island spawn 140-170 m
#   from its 4 Lcvp [V]) / a control point this near gives an unowned craft its team / BOARD time limit (a walk + wade to a floating boat)
RIDE_ROLES = ("apc", "jeep")   # v59z129: vehicles whose PASSENGER seats every kit may take (engineers / medics ride; crew seats stay kit-gated)
FLAK_ROF_MIN, FLAK_V_MIN, AUTO_ROF_MIN = 2.0, 250.0, 7.5   # [D] v59z129: flak vehicle gunner weapons (rounds/s, m/s); automatic weapon (MGs / autocannon 7.5-20 /s, gun_carrier note)
APC_FLEE_CLOSE_M, APC_FLEE_SEEN_S = 100.0, 4.0   # [D] v59z128: an APC flees a bot-crewed tank beyond this only after its crew saw the APC this recently
APC_FLEE_WAIT_S = 30.0   # [D] v59z216
ARTY_STAND_M, ARTY_STAND_S = 60.0, 45.0   # [D] s8t311: see arty_mission
APC_FLEE_TANK_M, APC_FLEE_GUN_M, APC_FLEE_GAIN_M, APC_FLEE_HOLD_S = 250.0, 300.0, 80.0, 10.0   # [D] v59z62i half-track retreat: tank / AT-gun radius, the refuge this much farther from it, keep going this long after
ARMOUR_KNOWN_M = 150.0        # [D] v59z62g: known (not seen) enemy armour within this counts as seen for the turret's target order
# v59z193 (USER 2026-11-26: 'Let's do 175. But swap to the soldier if the soldier is a threat'; FACT [V s8t283 sim + reports/history.jsonl]: 'a tank
# left an enemy armour target within 150 m for a soldier' sim Tobruk 72-101 per round, real games Hellendoorn 5-43, Fall Weiss up to 75 - the turret
# flipped between known armour at the ARMOUR_KNOWN_M edge (150 m) and a seen soldier 25-114 m away): the CURRENT armour target keeps counting as seen
# out to ARMOUR_KEEP_M (hysteresis: a new known one still needs ARMOUR_KNOWN_M), unless a soldier candidate is a THREAT to the tank - within
# CLOSE_INF_M, or an AT soldier within KEEP_AT_M that is seen (or known while we were just hit) - then the turret switches to him at once [D]
ARMOUR_KEEP_M, KEEP_AT_M = 175.0, 120.0
KP_BOT_M, KP_VEH_M, KP_USE_M, KP_PRESS_S, KP_CHECK_S, KP_TRIES, KP_MAX_S, KP_BAD_S, GKITS_AFTER_S = 80.0, 150.0, 0.8, 2.3, 0.5, 3, 45.0, 120.0, 2.3   # [D] v59z115: see kit_detour_start
ENTRY_SIDE_R, ENTRY_ALT_M = 0.75, 4.0   # [D] v59z114: see board_step 'ENTRY BESIDE THE HULL'
REACH_USE_M, REACH_MARGIN_M = 5.0, 0.5   # v59z161: the DLL's targeted 'use' reach (seatEntry rmax) / [D] margin inside the game's 3D entry rule (reach_ents)
BOARD_REAR_M = 2.2            # [D] approach point behind the chosen entry (USER t98c: approach from the rear)
MIN_ON_FOOT = 6               # [D] gunner / passenger seats only while the team keeps this many brain bots on foot
# v53k ARMOUR / COVER / COOPERATION (USER 2026-11-01: fire at flanks, front toward the enemy, terrain + structures as cover, work with infantry;
# reference WWII doctrine). FACTS (game data, tools/armorfaces.py): hull collision faces carry per-sector materials - Sherman / PanzerIV front 52,
# sides 51, rear 50; Tiger / M10 front 54, sides 51 (Tiger also 53), rear 51 - and every AT damage table gives the higher material less damage
# (Sherman gun 236: 50:10 51:5 52:4 53:2.5 54:1; bazooka 226: 50:10 51:3.5 52:2.6 54:1.3). DOCTRINE (sources in REFERENCE 9): FM 18-5 (1942) 3.a(4)
# "maximum armored protection to the front ... far more vulnerable to fire delivered from the flank or from the rear"; 6.b "move quickly to hull
# defiladed positions and open fire from a stationary position"; Soviet practice (TTT): fire from partially defiladed positions; US tank-infantry
# practice: tanks take on strongpoints / MGs while the infantry deals with AT weapons, infantry leads into towns, tanks follow and support by fire.
ASPECT_COS = 0.7071           # [D] |angle| < 45 deg between a vehicle's forward and the line to the shooter = its FRONT faces the shooter (> 135 = rear)
FLANK_GAIN = 1.25             # [D] manoeuvre for a flank only if the side sector takes >= 1.25 x the front's damage from our main gun
FLANK_R_MIN, FLANK_R_MAX, FLANK_MAX_S = 90.0, 160.0, 40.0   # [D] flank point radius around the enemy vehicle / give up after
# v53p (USER 2026-11-01: flanking tanks drove into enemy lines and lost their cover; FM 17-10 / FM 18-5: covered routes, bounds, infantry support) [D]
FLANK_INF_MAX_M = 80.0        # flank point at most this far from the nearest friendly soldier on foot (no lone drive into enemy lines)
FLANK_INF_R, FLANK_PATH_R = 60.0, 40.0   # known enemy soldiers this close to the point / to the straight route count as risk
FLANK_AT_W, FLANK_SUPPORT_R, FLANK_SUPPORT_W = 3.0, 50.0, 0.5   # AT soldier weight; friendly infantry near the point lowers the risk
FLANK_RISK_MAX, FLANK_ABORT_RISK = 3.0, 3.0   # reject a flank side at this risk; abort a running flank when the tank's own spot reaches it
FLANK_BOUND_M, FLANK_HALT_S = 40.0, 3.0       # move by bounds: halt FLANK_HALT_S after each FLANK_BOUND_M (look / fire from the halt)
FACE_ARMOUR_DEG = 35.0        # [D] a halted tank turns its front toward the most dangerous enemy armour when it is off by more than this (also while firing)
COVER_RINGS, COVER_DIRS, COVER_EVERY_S, COVER_MOVE_M = (8.0, 16.0, 24.0), 12, 8.0, 20.0   # [D] vehicle cover search around the vehicle
HULL_Y, GUN_Y, COVER_NEAR_V = 1.0, 2.3, 25.0  # [D] hull / gun heights above the terrain; a hull-hiding hit must lie within this of the spot
URBAN_FRAC, URBAN_R, URBAN_BEHIND_M = 0.25, 60.0, 20.0   # [D] objective is built-up when >= 25 % of the tank map within 60 m is blocked (Tobruk: AXIS_BASE
                                                         # 56 %, ALLIES_BASE 28 %, the rest 9-18 %) -> the tank stays 20 m behind the nearest friendly infantry
INF_NEAR_M, ESCORT_N, ESCORT_R, ESCORT_BACK_M, ESCORT_SIDE_M = 50.0, 2, 60.0, 12.0, 8.0   # [D] soldiers near friendly infantry = support targets; 2 escorts per
                                                                                          # moving tank from friendly infantry within 60 m, 12 m behind / 8 m aside
REV_CHECK_M, HULL_HALF_M = 6.0, 3.0   # [D] v53k: ground checked behind / ahead of the hull before reversing / unsticking; half hull length
PIVOT_STEER, PIVOT_SPD, PIVOT_R_M, PIVOT_GROW_M = 0.8, 2.0, 3.5, 1.5   # [D] v59z188 pivot_guard: hard steer / slow / hull swing radius / the tank map's growth
PIVOT_BACK_S, PIVOT_COOL_S, PIVOT_SPOT_N, PIVOT_SPOT_S = 1.0, 3.0, 3, 20.0   # [D] v59z188 pivot_guard: back-off / cool-down / guards at one spot -> off there
NARROW_W, NARROW_SEEK_M, NARROW_ARRIVE_M, NARROW_LOOK_M, NARROW_SPD, NARROW_AHEAD_N = 10.0, 25.0, 2.5, 5.0, 3.5, 4   # [D] v59z139: see follow (narrow passages)
LOOK_M, ARRIVE_M = 10.0, 7.0  # [D] pure-pursuit look-ahead / path point reached
# s8t423 STOPGO (USER 2026-12-11: 'vehicles stop and accelerate repeatedly when driving on roads sometimes'. FACTS [V replay 155705, scratchpad
# tstopgo.py]: 171 cycles >= 6 -> <= 1.5 -> >= 6 m/s within 12 s in 59 land vehicles (PT76 bot9 11x: VDRV 'ctl +0' at 0.6 m/s on a winding
# road); [V crew counters] crew_vtcoast_narrow 5524 + crew_vtcoast_turn 898 throttle cuts; in a lane (NARROW_W) the look-ahead is NARROW_LOOK_M 5 m,
# so the turn speed (turn rate x L / 2 sin e) fell to TURN_V_MIN at 30 deg; jungle roads 7-10 m wide all count as 'narrow' at 3.5 m/s): the turn
# speed uses a chord of at least TURN_L_MIN_M; a lane at least NARROW_FAST_W across allows NARROW_FAST_SPD
STOPGO_ON = _sw27.flag("stopgo", True)
TURN_L_MIN_M, NARROW_FAST_W, NARROW_FAST_SPD = 12.0, 7.0, 6.0   # [D]
STEER_LEAD_S = 0.5            # [D] v59z114: see follow() 'TURN LEAD'
STEER_FULL_DEG = 25.0         # [D] heading error for full steer
# v59z144 STEADY TRACKS (USER 2026-11-20 FH Fall Weiss: 'The reason vehicle AI seem to not be able to go full speed is because they shimmer left and
# right as they move forward, this is more evident in FH'). FACTS [V log 23:18-23:27]: the DLL v104r probe found the queued input = the brain's
# throttle / steer in every entry (thrOff 0, strOff 0 for all drivers) - the input path is not the cause; at throttle +1 while following a path
# the tracked (c_ETTank) vehicles held a median 3.3 m/s (Panzer II), 2.5 (7tp / 7tpTwin), 4.1 (Hanomag) with |steer| median 0.10 / 0.10 / 0.03, while
# the SdKfz7Flak18 (c_ETCar, front wheels steer) reached 10.8-13.8 m/s with the same small steers (+0.13 / -0.05 / +0.06); the steer sign
# flipped between 67 of 122 pairs of samples <= 3 s apart (small steers, same goal) - a constant small left / right correction. [V code]: steer
# = heading error / 25 deg toward a path VERTEX 10 m ahead, so it is never 0 and jumps when the look-ahead moves to the next vertex.
# RULE [D] (tracked vehicles; wheeled ones keep the proportional steer): the look-ahead point slides along the path (interpolated, max(LOOK_M,
# LOOK_SPD_S x speed) ahead); no steer while the error is within STEER_DEAD_DEG (STEER_DEAD_NARROW in a narrow passage), a correction starts
# beyond it and runs until the error is under STEER_HYST of it. Counters crew_trk_* (steer 0 share, sign flips, speed at full throttle).
STEER_DEAD_DEG, STEER_DEAD_NARROW, STEER_HYST, LOOK_SPD_S = 6.0, 2.0, 0.5, 2.0
# v59z113 SPAWN EXIT (USER 2026-11-16, Forgotten Hope Fall Weiss: 'On the german side bots got stuck in the following vehicles - SDKFZ7, PANZER II').
# FACTS [V log + level files]: the Panzer II spawner at (817.1, 116.5) stands inside the static object greencammo_m1 (a camouflage-net shelter,
# same position, rotation 13.5 = the spawner's axis); bot55 took it at 00:29:59 heading -165, got 'ctl +1/-1.00' (drive + full steer toward its
# first route point to the west) and stood 1 m further at heading -81 from 00:30:03 - 105 VSTUCK lines there until 00:37 and again 00:54-00:55.
# The Panzer II in the next net (827.6, 114.5, heading -177) drove STRAIGHT ahead first, (827.0, 111.3) -> (827.3, 108.7), and was out in 6 s.
# RULE [D, every map]: a vehicle taken at its spawner (within SPAWN_EXIT_AT_M of the spawner's position, hull within SPAWN_EXIT_DEG of its
# yaw, not driven yet) first drives straight along the spawner's axis for SPAWN_EXIT_M - whatever the route and the vehicle map say (the map
# marks the net as an obstacle) - with no stuck handling meanwhile; no progress after SPAWN_EXIT_TRY_S -> straight back instead; no progress
# again or SPAWN_EXIT_S over -> normal driving.
SPAWN_EXIT_M, SPAWN_EXIT_AT_M, SPAWN_EXIT_DEG, SPAWN_EXIT_TRY_S, SPAWN_EXIT_S = 10.0, 2.5, 30.0, 3.0, 12.0
# v59z113 STUCK FOR GOOD (same round. FACTS [V log]: the 7tp of bot26 stood at (238.0, 716.6), 2 m from the tree at (240, 716), from 00:32:46
# to the end of the round - VSTUCK #1..#64, position unchanged; counter crew_back_blocked 505: with the 1 m map blocked behind the hull the
# back-off was cancelled every time ('ctl +0/+0.00 why back'), the tank drove at the tree again 2.5 s later. Same picture for the Wz34
# (90 x) and the Panzer II in its net (105 x)). RULE [D]: the STUCK_FORCE_N-th stuck in a row at one place backs off straight for
# STUCK_FORCE_S WHATEVER the map says (the way the hull came is free), the two after that the other way; after STUCK_ABANDON_N in a row with
# no enemy in the gunner's sight the crew gets out and the vehicle is left alone for STUCK_REFUSE_S.
STUCK_FORCE_N, STUCK_FORCE_S, STUCK_ABANDON_N, STUCK_REFUSE_S = 3, 3.0, 8, 180.0
# s8t423 WETCAP (USER 2026-12-11 pic: 'this APC was stuck under a bridge'. FACTS [V bf42brain.log 15:57-16:22]: 'VSTUCK EoD_T63apc at (1206.5,965.6)
# ... stuck #123 ... why water' over 11 minutes beside bridge_big_m1 (1185,965); M163 94x / V-100 77x / M113_Mk19 25x within 30 m of woodbrdg_m1
# (1146,684): the s8t422 rule kept an amphibious crew in the water for good): in the water the crew gives up after STUCK_ABANDON_WET_N stucks
STUCK_ABANDON_WET_N = 20   # [D]
def _HELIRIDE_PREF():   # s8t423 HELIRIDE (brainlib/heli.py)
    from . import heli as _hm_
    return _hm_.HELI3_ON and _hm_.HELIRIDE_ON
STUCK_REJOIN_MAX = 3       # [D] s8t423: from this many stucks at one spot on, VSTUCK plans the route again instead of rejoining the old one
# s8t422 (USER 2026-12-11: 'vehicles getting stuck in traffic jams/clipping on each other'. FACT [V replay 20261211-145649]: the M551 on the
# woodbrdg_m1 deck (y 39) braked for the M113 in the river under it (y 35) - dy 4.0 was not > 4.0): another vehicle more than VJAM_DY_M above /
# below is on another level (a deck, a bridge) and not in the way [D]
VJAM_DY_M = 3.0
# s8t424 DECKLEVEL (USER 2026-12-11 18:13 Hastings, pic 2: 'APC stuck under the bridge again. Also, the Tanks on the bridge stop because they think
# the APC under the bridge is blocking them'. FACTS [V bf42brain.log]: EoD_M113_acav (bot4) stood under the woodbrdg_m1 deck at (1152,698) y ~34
# (deck 39) 18:24:48-18:27:19; 'VJAM bot60 M551 at (1157,695) hd 35: EoD_M113_acav in the way 10 s' and the M35Open the same; [V code] the route
# planner's moving-vehicle cells (crew._dyn) and vdrive's narrow-stretch right of way had no height test - the deck's cells were taken by the APC
# below): both skip a vehicle more than VJAM_DY_M above / below (vdrive GATE: the same)
DECKLEVEL_ON = _sw27.flag("decklevel", True)
DECK_SLOPE = 0.6   # [D] dy / horizontal distance: steeper than ~31 deg is no slope a vehicle drives (deck 6 m along, 5 m above: 0.83)
PIVOT_DEG = 50.0              # (v53b: unused - s7t2 FACT: steer with throttle 0 does not turn a Sherman / Priest; they turn only while moving)
CAL_HOLD_S, CAL_FLIP_N = 0.6, 5   # v53h [D] (s7t4 FACT: VCAL 'sherman steer-' flipped on every sample 03:36:36-37 - heading rate + for steer -1 AND +1: the hull
                                 # kept turning after the command flipped): learn only from a steer + throttle direction held >= CAL_HOLD_S; flip after CAL_FLIP_N disagreements
ARTY_MASK_SHIFT_N, ARTY_MASK_SHORT_S, ARTY_NEAR_S = 3, 120.0, 15.0   # v59z79 [D]
ARTY_MASK_M, ARTY_RAY0_M, ARTY_MASK_KEEP_S, ARTY_SHORT_FRAC, ARTY_SHIFT_M = 60.0, 3.5, 30.0, 0.3, 30.0   # [D] v57 artillery mask clearance (arty_mask)
REV_SHORT_M = 30.0            # [D] v54: a goal behind the hull this close (front toward the threat) is backed into, not turned to
CORNER_M, CORNER_SPD = 25.0, (4.0, 6.0)   # [D] v54: within this of a path corner > 60 / > 30 deg -> at most these m/s
TURN_W0, TURN_LEARN_V, TURN_LEARN_N = 0.30, 5.0, 60   # v59z183: full-steer turn rate rad/s (17 deg/s [V DRVPROBE human PanzerIV 6.5-10.8 m/s]) until learned at >= 5 m/s over 60 ticks [D]
TURN_W_LO, TURN_W_HI, TURN_V_MIN = 0.15, 0.9, 2.5     # v59z183: learned rate clamp (rad/s); turn speed floor = the old > 45 deg speed [D]
# v59z193 OPEN-GROUND SPEED (USER 2026-11-27: address 'the driving controller'. FACTS [V Anzio 23:47-23:54 BF42AI.log DRVPROBE, scratchpad
# drvsum.py]: human M3Grant full throttle straight 52 % of the time at 9.0 m/s, full lock only 8 % and at 9.0 m/s; brain M3Grant 25 % / 6.8 m/s
# straight, 17 % full lock at 2.4 m/s; M11-39 28 % full lock at 2.0, StuG 32 % at 1.5; [V bf42brain.log] crew_trk_fullS 20469 ticks at 1.9 m/s vs
# crew_trk_full0 11365 at 6.2, crew_stuck_coast (at the speed target) 8834 of 35133 tracked ticks; VDRV 'follow' median 2.9 m/s; [V spanstat.py]
# 90 % of moving samples had >= 10 m open across the hull and the stucks were not in tight spots (56 % with >= 10 m open, 36 % on a blocked
# cell). The v59z183 turn speed sizes the arc to reach the look-ahead point (10 m) - right beside walls, needlessly slow in the open; the v54
# corner cap was for tanks running wide into the map edge on the outside of a bend): where the 1 m map is open OPEN_SIDE_M to both sides at the
# hull and at the look-ahead point, the turn speed is sized for a TURN_L_OPEN_M arc; the corner cap applies only where the corner point is tight [D]
OPEN_SIDE_M, TURN_L_OPEN_M = 6.0, 20.0
STAB_ON = True   # [D] v59z195 STEERING A/B (see _steer_ab): on open ground every other tank / TD turn caps the steer
STAB_E0, STAB_E1, STAB_BIG_DEG, STAB_CAP, STAB_MAX_S, STAB_GAP_S, STAB_LOG_N = 20.0, 8.0, 90.0, 0.5, 12.0, 1.0, 400   # [D] episode from |e| / aligned below / no cap above / cap / time-out / follow gap that drops it / STEERAB lines
STAB_REL_S, STAB_REL_F = 3.0, 0.7   # [D] a 'cap' turn still above this share of its starting error this long after its start goes back to full steer (steerab_cap_release)
# v59z197 DECIDED (s8t289 FACTS [V STEERAB lines + steerab_* counters, session scratchpad s287cmp.py], Anzio 11-27 23:42 / 11-28 11:18): cap 19 + 21
# episodes - aligned 16 + 21, time-outs 3 + 0, stucks 2 + 1, time to align 2.76 / 1.95 s, mean speed 3.1 / 4.3 m/s; full 20 + 24 - aligned 20 + 22,
# time-outs 0 + 2, stucks 1 + 2, 3.44 / 2.14 s, 2.5 / 3.1 m/s: the cap aligned sooner and kept more speed in both rounds, failures 6 vs 5 -> every
# open-ground tank / TD turn is a 'cap' turn (the release safety stays; STEERAB lines / steerab_cap_* keep counting it); None = the A/B again
STAB_ARM = "cap"
REV_TURN_DEG = 120.0          # [D] v53c: above this heading error back up while steering (every vehicle), else drive forward on full steer
ARTY_SOLO_S, ARTY_SOLO_REFUSE_S = 90.0, 60.0   # [D] v58e: artillery driver without a firing brain gunner this long -> leaves; vehicle refused this long; v58f (USER s7t27: abandoned, nobody got back in - 180 s outlasted the run): 60 / 180 -> 90 / 60
ARTY_GUN_RETRY_S = 15.0       # [D] v58b (USER 2026-11-02 s7t24: a Priest neither moved nor fired - driver only, crew [14]; FACT: the Priest / Wespe driver
#                               seat has no weapon, the gunner seat has the cannon [vehicles_XPack1.json]; bot29's gunner 'use' got 'noentry' (all 6 entries
#                               within 7 m occ 1, occupant 0) and the 60 s refusal followed; s7t23: 1 of 3 gunner attempts on a driver-only Priest entered [U why])
HULL_PITCH_MAX = 30.0   # [D] v58j: a hull pitch estimate beyond this is ignored (bad reading)
WATER_PROBE_M, ON_DECK_M = 3.0, 2.0   # [D] v58d: wet check this far beyond the hull end (+ speed x 1 s) / vehicle this far above the water = on a deck
WATER_CORNER_M, TURN_STEER = 1.0, 0.2   # [D] v58p: hull-corner / side probes this far outside the hull; steer above this = a turn sweeps the sides
YIELD_AHEAD_M = 15.0          # [D] v58: corridor length in front of the hull that soldiers are asked to clear
YIELD_CLEAR_M = 1.5           # [D] v58: clearance beside the hull (hazards VEH_MARGIN_M 1.2 + soldier 0.3)
# v59z216 EDGE GUARD (USER 2026-11-30: 'pulling off roads to face random directions'. FACTS [V 12 Anzio replays, session scratchpad slipchk310.py /
# canal310.py / fall310.py]: vehicles got onto a slope that ends in the canal 107 times, 85 of them went into the water (~7 a round, 15 of 42 in the
# last one): 8 of 17 'face' (throttle + full steer, 3-10 m of travel), 8 on a route that runs along the rim, 1 'duel turn'. A hull on such a slope
# cannot hold itself): whatever set steer and throttle, a hull's leading end is kept off the slip cells of Maps/<level>/vclear.bin: the way it would go
# (its steer's arc, stopping distance + EDGE_PAD_M) is looked at every tick near one; into it -> brake, then the same turn in the other gear, then
# nothing; a hull already on one drives up to the nearest open ground [D]
VCLEAR_ON = True   # switch vclear
EDGE_BRAKE, EDGE_T, EDGE_PAD_M, EDGE_REV_M, EDGE_REV_S, EDGE_DECK_M, EDGE_HOLD_S, CLIMB_M = 4.0, 0.3, 0.8, 2.5, 0.9, 2.5, 6.0, 14
LANE_MOUTH_M, LANE_MOUTH_S = 14.0, 12.0   # [D] v59z216: see lane_mouth
FACE_K, FACE_DRIFT_M = 0.25, 5.0   # [D] v59z216: a tracked hull's turn at full lock (1/m) / a hull that turns to a bearing stays within this of where it began
FACE_BRAKE_V, HALT_BRAKE_V = 2.5, 4.0   # [D] v59z215: a hull faster than this is braked before it turns to a bearing / when it halts
FACE_RETRY_S = 8.0            # [D] v58 (USER 2026-11-02 s7t23: a Priest at the Allied base faced away from the fight and never fired): after FACE_MAX_S without
#                               reaching the bearing, pause this long and try again (was: never again for the same bearing)
MORT_FACE_MAX_S, MORT_FACE_TOL_DEG = 12.0, 6.0   # [D] s8t334: a lone driver's mortar face turns as long as soloswap waits (FACE_GIVEUP_S) and to 6 deg
FACE_MAX_S = 6.0              # [D] v53c: halted vehicle may creep forward on full steer this long to face a bearing (artillery gun arc)
WAIT_CREW_S = 15.0            # [D] v53c: a base vehicle waits this long for teammates walking to its other seats (s7t2: 21 boardings ended 'vehicle left')
CAR_REV_DEG = 115.0           # [D] wheeled: reverse-turn above this heading error
STUCK_TURN_DEG, STUCK_TURN_MAX_S = 10.0, 10.0   # [D] v59z215: see stuck_check
STUCK_S, STUCK_M = 2.5, 1.0   # [D] throttle on for 2.5 s and moved < 1 m -> back off 1.5 s, block the cell ahead, re-plan
FEEL_EVERY_S, FEEL_H_M, FEEL_SIDE_DEG, FEEL_MIN_M, FEEL_MAX_M, FEEL_T_S, FEEL_HOLD_S = 0.2, 1.0, 30.0, 6.0, 18.0, 1.5, 0.7   # [D] v59z181 feel_ahead
MINE_LOOK_M, MINE_LOOK_T, MINE_LANE_M = 8.0, 2.5, 2.0   # [D] v59z63: mine corridor ahead: 8 m + 2.5 s of travel, half footprint x0.6 + 2 m either side
MINE_BACK_S = 3.0             # [D] v59z63: held this long in front of a mine -> back off 2 s and re-plan
MINE_STOP_M, MINE_STOP_T = 3.0, 1.0   # [D] v59z63: brake when the mine is closer than 3 m + 1 s of travel
MINE_R = 4.0                  # [D] own / known enemy mines block this radius for the planner (USER: friendly vehicles must know their mines)
THREAT_CELL = 16.0            # [D] threat cost stamp cell
REPAIR_DIRECT_M = 70.0       # [D] v59z65: within this of the pad with no route left -> straight onto it
REPAIR_STALL_S, REPAIR_BAD_S, PAD_CP_M = 30.0, 300.0, 150.0   # [D] v59z65: repair with no gain / progress this long -> pad off this long; pads this close to an enemy-held point unused
REPAIR_FRAC, REPAIRED_FRAC = 0.40, 0.90   # [D] tank pulls back below / leaves the pad above this health fraction
REPAIR_FIGHT_M, REPAIR_FIGHT_HOLD_S = 150.0, 5.0   # [D] v59z174: no repair run while a SEEN enemy tank / TD is this close (and this long after its last sight)
REPAIR_TOPUP_FRAC, REPAIR_TOPUP_M = 0.65, 200.0   # v53w: also below this fraction when a pad is this close and no contact for 10 s
# s8t341 PAD KEEP (USER 2026-12-05 'Vehicles also seemed to get stuck in the ponds'). FACTS [V bf42brain.log 02:12:16-02:13:11 + scratchpad t341 pond341.py]: the
# Mark4 (hp 25) in repair mode at (724-728, 797-802) on a dry strip 10 m wide between flooded shell craters; the two pads (663,774) and (756,743) lay 66.7 / 66.2 m
# away, so the nearest pad (straight line) changed with every metre it moved: 'GOALFLIP ... back to (663,774) [repair] 13 s after leaving it' / 'back to (756,743)'
# every 2-5 s, the route turned north then south (VPLAN first (730,806) / (722,794)), each turn swept the hull over the water rule ('wet 7.0 m ahead', 'wet
# 8.5 m behind') - VSTUCK #1-#4, VLOOP #3. The repair source passes the goal commitment and the flip guard (GOAL_URGENT), and REPAIRSTALL started over with
# every pad change (rep_w 'pad'). NOW [D]: the pad a repair run picked stays its pad (st 'rpad') while the team may use it, unless another pad is PAD_SWITCH_M
# nearer AND under PAD_SWITCH_F of its distance; leaving repair mode forgets it. Switch padkeep.
PAD_SWITCH_M, PAD_SWITCH_F = 25.0, 0.7
try:
    from . import switches as _sw41
    PADKEEP_ON = _sw41.flag("padkeep", True); POCKET_ON = _sw41.flag("pocketback", True)   # s8t432 (rule at POCKET_EXP)
except Exception: PADKEEP_ON = POCKET_ON = True
# v58u (USER 2026-11-02: tanks should flank AT guns, or at least get close enough to fire with cover from terrain / infantry, instead of shooting
# from range). FACTS s7t41-42: Grant main gun vs Pak40 2 hits / 29 shots, all from 234-246 m; on seeing a target a tank only moved to cover within
# 24 m or halted and fired (never manoeuvred against what it shoots at). Pak40 game data: yaw limits -26..+26 deg on its carriage, barrel along the
# carriage's +z (meshes), shield front (material 52) vs side area 18.6 [V]. [D]: a crewed AT gun seen beyond ATG_FIRE_M -> approach spot on rings
# ATG_RINGS around the gun, scored: outside its traverse arc (+ATG_ARC_MARGIN) strongly preferred, hull-down on terrain (gun sees, hull does not)
# preferred, near own infantry (FLANK_INF_MAX_M rule), flank_risk as the armour flank, then route length; kept ATG_KEEP_S; ends at the spot, when
# the gun is gone / unmanned, on infantry risk at the tank, or when the tank is inside ATG_FIRE_M. No main-gun shots at AT guns beyond ATG_FIRE_MAX_M.
ATG_FIRE_M, ATG_FIRE_MAX_M = 150.0, 180.0
ATG_RINGS = (110.0, 140.0)
ATG_ARC_MARGIN, ATG_KEEP_S, ATG_RETRY_S = 15.0, 45.0, 10.0
GUN_WANT_S = 2.0              # [D] v58r: a hull-turn request from the gun older than this is ignored
# s8t434 LANEPUSH / ELEVQUIET (USER 2026-12-12, EoD_Operation_Hastings: 'tanks struggle to navigate near Helicopter Valley', 'Big pileup near helicopter
# valley'). FACTS [V replay 20261212-172633 + bf42brain.log 17:37:20-17:42]: one lane 12-16 m wide, 24-30 deg steep over 100 m leads from the road (1158,738) up to
# Helicopter_Valley. Tanks half way up it left the breakout goal for ELEVMOVE goals ('back to 233 m from soldier X at (1212,758)'), turned round at (1201,832)
# and drove back down into the ones behind (bot6, bot39); 49 of the round's 60 logged ELEVMOVE lines were for one soldier. RULES [D]: (1) LANEPUSH: a tank
# inside a narrow lane (open width <= LANE_W_M where it stands and LANE_STEP_M before and behind) that is steep (LANE_GRADE), or at most LANE_FLAT_M wide with another own vehicle
# within LANE_NEAR_M, drives like a breakout, on to its objective, until LANE_HOLD_S after the lane; an enemy tank still stops it. (2) ELEVQUIET: for a
# soldier no elevation move in a lane or with an own vehicle within LANE_NEAR_M, and backing off for him at most ELEVQ_BACK_M. Switches lanepush, elevquiet.
LANE_W_M, LANE_FLAT_M, LANE_STEP_M, LANE_GRADE, LANE_NEAR_M, LANE_HOLD_S, LANE_OBJ_M, ELEVQ_BACK_M = 18.0, 10.0, 8.0, 0.18, 35.0, 3.0, 60.0, 25.0
# s8t434 LEADLAG. FACT [V replay 20261212-172633, main-gun shots at moving vehicles]: the shells crossed the target's path behind it - 0.13 s of its motion at
# 1-2.5 m/s sideways, 0.18 s at 2.5-5, 0.22 s at 5-9: the lead counted the position's age in the brain, not the way game -> brain -> trigger. RULE [D]: the
# lead gets LEADLAG_S more. Switch leadlag.
LEADLAG_S = 0.16
AT_GUN_AIM_DY = 0.45          # [V geometry] v58r: aim height above an AT gun's root - Pak40 collision meshes (carriage -0.6..1.0, mount at +0.495: -0.27..1.0) span -0.6..+1.5 m; s7t40: Grant shells aimed at +1.0 crossed the gun's position and landed 30-70 m beyond
TANK_STANDOFF_M = 90.0        # [D] tank halts this far from the objective while enemies are known around it
BOUND_SAFE_M = 150.0          # [D] v54b: no bounding halt this close to an own-team vehicle spawn
COVER_HOLD_S, COVER_HOLD_DEG = 15.0, 45.0   # [D] v54b: a reached cover spot is kept this long while the threat bearing stays within this
BOUND_M, HALT_S = 70.0, 5.0   # [D] bounding overwatch: halt HALT_S after each BOUND_M of travel without contact
# s8t425 BOUNDFAR (USER 2026-12-11: 'a lot of vehicles getting stuck/slowing down behind telephone poles'. FACTS [V bf42brain.log 19:41:19-19:41:34]: the
# two M551 stood still on the road 5 s each time ('halt mission:tank:None') at (1178,331), (1174,385), (1166,391) - the bounding halt above, 240-330 m
# from their objective with no enemy known; the M125 mortar behind ran into the second one (hp 120 -> 116)). RULE [D]: bounds start where contact is
# possible: no halt while the objective is more than BOUND_FAR_M off and no known enemy is within BOUND_CONTACT_M, nor while a crewed own land vehicle
# follows within BOUND_TAIL_M behind it (it halts for nobody's sake and blocks the road). Switch boundfar.
try:
    from . import switches as _sw425
    BOUNDFAR_ON = _sw425.flag("boundfar", True); PLANEHULL_ON = _sw425.flag("planehull", True)
except Exception: BOUNDFAR_ON = PLANEHULL_ON = True
BOUND_FAR_M, BOUND_CONTACT_M, BOUND_TAIL_M = 200.0, 300.0, 30.0
# s8t425 PLANEHULL (USER 2026-12-11 pic: 'these two vehicles just drove straight into a parked aircraft'). FACTS [V bf42brain.log 19:41:13-19:42:03]: the
# M109 and an M35Open drove into the parked SR71 at (1365,141) and went on ('VJAM ... SR71 in the way 2 s - backs off, new route' 18x, SR71 hp 310 -> 279);
# [V code] no plane has a 'footprint': planner and driver took each as a 7 m square round its middle (PLANE_HALF_SPAN_M) - the SR71 is 20 x 31 m, a B17
# 34 m wide; and route smoothing looked at the ground map only, so each new route was pulled straight through the hull again. RULE [D]: a plane /
# helicopter counts with its real outline (hazards._plane_fp, airframes_<mod>.json) as up to 3 boxes along the fuselage (hazards.plane_boxes): its cells
# (+ PLANEHULL_PAD_M) cost DYN_EXTRA, a standing one's are never cut by the smoothing (vnav 'solid'), the driver steers round the boxes. Switch planehull.
PLANEHULL_PAD_M = 2.5
CMD_GOAL_S, CMD_GOAL_REACH_M, PICKUP_S, PICKUP_WAIT_S, PICKUP_REACH_M = 90.0, 25.0, 90.0, 30.0, 8.0   # [D] v59z42 commander / player vehicle orders
ASSAULT_SEEK_M = 160.0        # [D] v59z41: known (not seen) enemy soldiers this close -> the tank closes in
ASSAULT_ARMOUR_M = 150.0      # [D] v59z40: no infantry assault with known enemy armour this close
AT_STANDOFF_M = 35.0          # [D] tank backs away from a known enemy AT soldier closer than this
# v59z56 (USER s8t109: 'the axis tank was not very accurate with its guns as I approached it. I should have been killed before I had the chance
# to place the expack'). FACTS [V s8t109 log 22:35:50-22:36:24, bot19 Chi-ha, one-man crew]: the player came 54 -> 23 -> 3 m (CREWTGT -> H) while
# the turret stayed on a Sherman 77-107 m away (armour always ranked first); MINESPOT 22:36:10 'spots enemy pack at 1.4 m' and the tank stood
# still firing for 14 s until the pack went off [D]:
DUEL_SEEN_S = 4.0             # [D] v59z125: a crew's clear sight ray at the enemy vehicle within this long counts as line of sight for the duel rank
# v59z139 FUTILE TARGETS (USER 2026-11-19 FH Fall Weiss: 'slower targeting'. FACTS [V log]: 263 of the round's 277 tank main-gun misses were
# Panzer II rounds at an EMPTY RedTractor (VTScoutCar, hp 50, its one weapon a horn) at (584,144), 150-170 m, hp 50 -> 50 every time, for
# 4 min by four tanks): an enemy vehicle with nobody in it and no weapon is no target; a vehicle that FUTILE_N main-gun rounds in a row did not
# hurt (hp unchanged) is dropped by that crew for FUTILE_S [D]. SLOW TURRETS [V vehicles_FH.json]: Panzer II turret 10 deg/s (7tp 32, base-game
# Sherman / Panzer IV 35); [V log] new SEEN target to first shot: FH median 5 s (Panzer II 7 s) vs 2 s on XPack2 (00:48 round): among targets
# of the same rank the one the turret reaches sooner wins - TURN_M_PER_S metres of distance per second of traverse at the seat's yaw speed [D]
FUTILE_N, FUTILE_S, TURN_M_PER_S = 8, 60.0, 25.0
ARMED_DMG_MIN = 0.1           # [D] v59z123: armed_at threshold (game damage modifier on our front)
AMPHREACH_ON = _sw27.flag("amphreach", True); AMPH_WAY_F, AMPH_WAY_M, AMPH_WAY_EXP = 1.8, 60.0, 2400   # s8t429 (rule at _amph_way) [D]
AMPH_FLANK_MIN_M, AMPH_WET_M, AMPH_ENEMY_M, AMPH_STANDOFF_M, AMPH_REACH_M = 150.0, 15.0, 50.0, 20.0, 15.0   # [D] v59z125: see Crew.amph_flank
SWARM_M, SWARM_N, SWARM_SUPPORT_M, SWARM_BACK_M, SWARM_HOLD_S = 30.0, 2, 30.0, 45.0, 8.0   # [D] v59z125: see 'SWARMED WHILE FIGHTING ARMOUR'
TANK_DUEL_M = 150.0           # [D] v59z123: an armed enemy vehicle within this ranks before the close soldiers (see the target ranking)
CLOSE_INF_M = 25.0            # an enemy soldier this close ranks before every other target (he can place a pack / use AT next)
# v59z90 (USER Market Garden test s8t161: 'The Tiger Tank is really bad against infantry at close range'). FACTS [V s8t161 log 14:44:40-14:46:17,
# bot2 Tiger, one-man crew]: a bazooka soldier (bot34) stood 59 -> 27 -> 17 m from it for 97 s and fired 12 rockets (hp 125 -> 6 %, crew out);
# the Tiger fired 2 shells at him and a few coax bursts; its turret left him for a Sherman 260 / 231 / 210 / 147 m away that it only KNEW of
# ('armour ... known', 4 switches - armour ranks before AT soldiers, and known armour within ARMOUR_KNOWN_M counts as seen); from 14:45:26
# to 14:46:01 (35 s, the soldier 27 m away, 5 more rocket hits) the turret stayed on that unseen Sherman and nothing was fired. He stood
# outside CLOSE_INF_M (25 m) nearly all the time. RULE [D]: an AT soldier within AT_CLOSE_M ranks like a soldier at the hull - before every
# other target, turret onto him even when he is only known.
AT_CLOSE_M = 60.0             # [D] s8t161: every one of the 12 rocket hits came from 17-59 m
AT_CLOSE_HYST_M = 10.0        # [D] v59z193 (s8t284 CREWWHY, sim Tobruk 2 rounds: of 51 armour targets left for an AT soldier inside AT_CLOSE_M,
#                               17 had him at 59.5-60 m and 9 at 55-59 m; the turret went back to the armour within 1-5 s as he crossed 60 m): the
#                               CURRENT target AT soldier stays 'close' to AT_CLOSE_M + this (a new one still needs AT_CLOSE_M)
CLOSE_FLEE_M = 12.0           # a stopped / slow tank backs away from any enemy soldier this close (gives the gun its angle back)
PACK_FLEE_M, PACK_FLEE_S = 12.0, 3.0   # a known enemy explosive pack this close -> drive away from it for this long
# v59z56 (USER s8t109: 'take note on how I used the tank cannon against infantry ... they were all bunched up together so I could clear multiple
# quickly'): soldiers bunched within CLUSTER_R of the target (CLUSTER_N or more including it) -> the main gun (not the coax) at CLUSTER_MIN_M or more.
# The shells' splash radius is not in the extracted data (radius 0.0, att_splash -1 for every tank gun) -> CLUSTER_R is a design value [U/D]
CLUSTER_R, CLUSTER_N, CLUSTER_MIN_M = 5.0, 3, 20.0
INF_LEAD_M = 120.0            # [D] tank waits when this far ahead of the nearest friendly infantry with enemies known at the objective
COAX_TOL_FULL_M, COAX_WATCH_S = 30.0, 3.0   # [D] v59z41: coax gate extra tolerance at full size up to this range / one sampled coax round per this long
MAIN_INF_FRIEND_M = 10.0      # [D] v59z63: ... but not with an own soldier within this of the target
MAIN_PREAIM_S = 0.8           # [D] v59z63b: the coax fills the main gun's reload on a soldier; the main gun's arc is taken this long before it is ready
MAIN_INF_M, MAIN_INF_V = 45.0, 1.5   # [D] v59z63: a still soldier (< 1.5 m/s) 45 m or farther gets the main gun (human Sherman kills 50-100 m, s8t132)
COAX_BURST_N, COAX_PAUSE_S = 9, 1.3   # [D] v59z67: coax burst (rounds) and pause from the human tankers' bursts (medians 5-11 rounds, pauses 1.3-2.8 s)
COAX_M = 150.0                # [D] coax range vs soldiers
# v59z123 (USER Hellendoorn: 'Tank MG's ... miss a lot of shots against infantry. This is very noticable at close ranges'. FACTS [V COAXIMPACT,
# 11 sampled coax rounds at soldiers within 25 m]: 2 passed within 0.4 m of the aim line, 6 were 0.6-1.8 m off and 3 were 10-13 m off; 7 of
# the 11 LEFT; the gate let a round go with up to atan(0.8 / d) + 1 deg error (4 deg = 1.1 m at 15 m) while the turret slewed): half width
# 0.8 -> COAX_HALF_M 0.45 m (a soldier's half width + aim spread), walk-on extra 1.0 -> 0.5 deg, no coax round while the turret slews faster
# than COAX_SLEW_DPS within CLOSE_INF_M, and the coax aims from its own muzzle (sideways offset learned from launches, COAX_LAT_MIN_N) [D]
COAX_SLEW_DPS, COAX_LAT_MIN_N = 25.0, 3
COAX_HALF_M, COAX_TOL_DEG = 0.45, 0.5   # v59z123 (was 0.8 / 1.0) # [D] v59z36: coax fire gate vs soldiers (half width m + deg); v59z41 half width 1.2 -> 0.8 m (USER s8t75: inaccurate at range)
ENGAGE_M = 260.0              # [D] main gun engagement cap (also the map view distance)
SHORE_ROLES, SHORE_R, SHORE_FRIEND_M = ("battleship", "destroyer"), 900.0, 35.0   # [D] v59z53e: ship main guns shell ground targets the team knows within 900 m, none within 35 m of own soldiers
# s8t368 SHIPCOUNTER (USER 2026-12-08 Wake quick test: warships 'should only retreat when they're about to be sunk / ... flanked'). FACTS [V bf42brain.log
# 01:35:11-01:36:23]: the manned Allied coastal gun at (1474,602) (DefgunGunBarrel, bot56) hit the Hatsuzuki 13 times from ~345-490 m; the ship's CREWTGT lines
# then were 'AA_Allies 498 m', '16 soldier 429 m', '16 soldier 467 m', 'AA_Allies 484 m' - never the gun - and no CREWFIRE after 01:31:37; GUNSIGN pitch
# flip-flops at +7..+13.5 deg error. [V code] turret(): the hit reaction adds only AT soldiers within HIT_REACT_M 120 m; a manned static gun is no
# HUNT_TYPES vehicle, so it was never even a candidate; targets within +1 deg beyond the pitch limit pass. RULE [D] (switch shipcounter): a ship role in
# SHORE_ROLES hit within SHIPCTR_HIT_S adds every MANNED hostile coastal gun that can fire on it (naval.shore_guns + gun_sees) and ranks it, and any known
# crewed enemy armour whose guns can hurt the ship (armed_at), right after enemy ships, before every soldier; a ship's shore / counter target needs its
# elevation at least SHIPCTR_PITCH_PAD inside the gun's pitch limits (no turret stuck at a stop). 0 = as before
try: SHIPCTR_ON = _sw41.flag("shipcounter", True)
except Exception: SHIPCTR_ON = True
SHIPCTR_HIT_S, SHIPCTR_PITCH_PAD, SHIPCTR_LOG_N = 15.0, 1.0, 20   # [D] (the coastal gun's rof 0.2: a hit every ~5-6 s)
try: from .naval import GUN_HOT_W as _NV_GUN_HOT_W
except Exception: _NV_GUN_HOT_W = 3
TD_SCOOT_SHOTS, TD_SCOOT_M = 2, 25.0   # [D]
TD_SIDE_W = 30.0              # [D] v53k: ambush spot penalty per |cos| between our line of sight and the enemy armour's approach direction (side shots)
APC_FRONT_M, APC_FRONT_DEG = 200.0, 60.0   # [D] v59z215: see apc_front
APC_DROP_M, APC_LOAD_S, APC_SUPPORT_S = 80.0, 12.0, 12.0   # [D]
# v59z230 / s8t330 (USER 2026-12-02 FH Iwo Jima, LVT4: 'Passengers ... should get out in combat (so the seats 4-5-6, and sometimes 2 and 3 if extra infantry is
# needed on foot)'; facts at pax_gunseat / apc_gunners_out): passenger seats with personal-weapon fields are passengers; an APC is also 'under fire' when its
# own hp dropped by more than APC_DMG_MIN or a passenger was hit within APC_HIT_S (on land only); at the drop the MG gunners get out too while fewer than
# APC_INF_NEED own men on foot (with the passengers getting out) are within APC_INF_R of a point to take / a point under fire [D]
APC_HIT_S, APC_DMG_MIN, APC_INF_NEED, APC_INF_R = 4.0, 0.5, 6, 60.0
PAX_YAW_SPAN, PAX_PITCH_SPAN = 150.0, 120.0   # [D] pax_gunseat: a firing-from-the-vehicle seat (FH LVT4 / Lcvp passengers -90..90 / -80..80 [V SEATMATCH]); MG seats are narrower
OWN_SPAWNER_CP_M = 120.0   # [D] v59z230 spawner_mine: a team's spawner with no control-point link counts as its base unless another team holds a point this near
AMPH_STEP_M, AMPH_INLAND_M = 4.0, 8.0   # [D] v59z230 amph_land: search step along battery -> objective / how far past the waterline (an amphibious battery stands on land)
AMPH_RING_STEP_M, AMPH_RING_DEG = 10.0, 10.0   # [D] v59z230 amph_land: shore search rings round the objective (radius step / bearing step)
GUNOUT_KEEP_S = 60.0   # [D] v59z230: after apc_gunners_out the men ordered out do not re-board that APC, nobody takes its gun seats, it holds its support post (no gun-swap hold, no return)
# s8t331 AMPHIBIOUS VEHICLES ON LAND (USER 2026-12-02 FH Iwo Jima: 'The LVT4's seem to have difficulty navigating on land'). FACTS [V replay 20261202-140200,
# bf42brain.log, BF42AI.log DRVPROBE; scratchpad r331\*.py]: the LVT4 (id 1146) drove 263 s on land at a mean 2.2 m/s (68 s standing, 90 s turning > 15 deg/s)
# for 587 m; DRIVESUM LVT4 full lock 29-31 % (Ha-Go 7-8 %); DRVPROBE full steer 24.4 of 30 s at 1.0 m/s, 30 deg/s; 14:05:51-14:06:25 'ctl +1/-1.00' alternating
# every 2 s at 0.4-1.7 m/s with FEEL 'steers right' / 'steers left' and PIVOTGUARD back-offs; VSTUCK 'cell ahead blocked' at (786,1074) 3x and (873,987) 4x.
# vd_on() kept every amphibious vehicle on the old driver (its routes run over water, which the 1 m map blocks) - on land too, where brainlib/vdrive.py drives
# every other vehicle (arcs round objects, pulse steering, a turn on the spot counts as moving) -> an amphibious vehicle whose hull is ashore (not afloat, on an
# open 1 m cell without a slope into water) with AMPH_VD_ON_M of its route ahead on dry ground is driven by vdrive; back to the old driver afloat or when its
# route is wet within AMPH_VD_OFF_M (amph_vd) [D]. Review s8t331: a blocked bank / water cell only amphibious plans may cross counts as wet
# (_route_wet). Switch amphvd (0 = the old driver everywhere, as before).
AMPH_VD_ON = _sw27.flag("amphvd", True)   # switch amphvd
AMPH_VD_ON_M, AMPH_VD_OFF_M, AMPH_VD_STEP_M, AMPH_VD_LOG_N = 40.0, 15.0, 2.0, 60   # [D] s8t331
# s8t331 APC RETREAT CYCLES (same round, FACTS [V log]: the LVT4 took 14:05:09-14:09:25 for the ~150 m from the beach (767,1085) to its drop point (918,1067):
# VFLEE from a Ha-Go 97 m (14:06:20), a Chi-ha 98 m (14:07:09) and the Ha-Go_Pillbox 100 m (14:08:03, a dug-in tank that never moves), each followed by the
# flee wait and a GOALFLIP back to the point 35-44 s later round the same lane mouth (885,981) - 121 s of the 263 s ashore): a transport that retreated
# APC_FLEE_CYC_N times within APC_FLEE_CYC_S on land takes a support post where it is (its passengers got out at the retreat; no drive back into the
# threat's reach) [D]. Review s8t331: only retreats that start in 'transport' on land and in the same transport leg (t_mode) count; the post's support
# clock starts at its first support tick (after the retreat and the flee wait). Switch apcfleecyc.
APC_FLEE_CYC_ON = _sw27.flag("apcfleecyc", True)   # switch apcfleecyc
APC_FLEE_CYC_S, APC_FLEE_CYC_N = 150.0, 2   # [D] s8t331
# s8t332 AMPHIBIOUS REFUGES ON LAND (USER 2026-12-02 21:21 FH Iwo Jima: 'The LVT4A got near the shore than drove to sea' / 'I spawned into a LVT4 and it was
# just spinning in circles in the water'). FACTS [V replay 20261202-212127 + bf42brain.log; scratchpad r332\lvta4_sea, r332\lvt4_spin]: both LVTa4 lives reached
# the beach ((800,962) 21:22:43, (789,1060) 21:28:46) and fled to (362,990) = the carrier spawner 430 m out at sea - Nav.is_wet is False outside the
# walking-map box (x 502..1298, z 693..1570), so that spawner was the one 'dry' refuge (crew_arty_flee_land 6 -> 2939); life 1 jammed on the hull and the crew
# bailed into the sea; the flee triggers were a rifleman at 119 m, a Zero at 96 m and a US LVT4 (team 2 crew + the user) at 100 m. The LVT4 that landed empty
# at (807,1102) fled a Chi-ha 99 m away to its own spawner (503,967) in the sea (own_land_spawns tests only names), U-turned in the water after the flee
# wait and circled 4.2 times (+1521 deg in 60 s) until the round ended -> an amphibious vehicle's land refuge must be dry ground INSIDE the walking map
# (_land_xz), no ship spawner; ashore with no land refuge out of the threat's reach it looks for dry ground along the shore (_shore_refuge), else the gun
# stands and fires; an amphibious gun flees only from what can hurt it (no planes, a plain soldier only within ARTY_AMPH_INF_M); veh_wet outside the box
# = the root near the water level; a vehicle with an own-team crew is never a known enemy [D]. Switch amphrefuge (0 = as before).
AMPH_REFUGE_ON = _sw27.flag("amphrefuge", True)   # switch amphrefuge
ARTY_AMPH_INF_M = 50.0   # [D] s8t332: a soldier without an AT kit makes an amphibious gun flee only this close (Japanese grenades do no damage to the LVTa4 - 'GRENVEH ... nodmg')
AMPH_SHORE_R = (30.0, 150.0, 15.0)   # [D] s8t332 _shore_refuge: rings round the vehicle from / to / step (m), every AMPH_RING_DEG
# s8t332 PASSENGERS OUT WHEN STOPPED UNDER FIRE (USER same round: 'Upon hitting the beach in a LVT4 during the first spawn, and being under fire from a gun on the
# mountain, the passengers did not disembark until I told them to, despite being underfire'). FACTS [V replay + log; scratchpad r332\pax_underfire]: bot11
# drove, the user sat in seat 3; the LVT4 grounded in the surf at (781.9,50.5,1106.5) in 0.57 m of water (vnav ground 49.43) - veh_wet True, which every
# passenger exit treats as 'afloat' (the VFLEE 'passengers [20, 37] get out' 21:23:04 kept them: apc_flee_wet_keep 28 -> 94); the capture-on-the-way rule
# (CAPOPP 21:22:45) replaced apc_mission for the whole approach; a Stationary_Type99 on Suribachi (bot22, 315 m) fired 145 rounds at bot29 aboard and hit
# nobody - invisible to the under-fire test (hits, hull damage, enemies firing within 60 m); the men got out 5.6 s after the stop, on the user's BAIL OUT
# -> men may step out where the vehicle stands in water up to PAX_WADE_M deep (veh_deep); a loaded APC takes no passing point (capopp); passengers of a
# stopped APC get out when it or a man aboard is under fire - hull damage, a man aboard hit, an enemy gunner aiming at a man aboard / the vehicle, the
# perception danger of a man aboard - whoever drives (the player too) [D]. Switch paxfire (0 = as before).
PAX_FIRE_ON = _sw27.flag("paxfire", True)   # switch paxfire
PLANETEAM_ON = _sw27.flag("planeteam", True); PLANE_SPAWNER_M = 25.0
# s8t409 BOARDHOME (BoB round 2 20:37-20:53 FACTS [V bf42brain.log]: 26 'BOARD end botN: vehicle not ours (crew [])' - every one an Axis bot sent by
# 'SPAWNSEL ... -> plane Ju88A as driver (planes are filled first)' to an empty Ju88A on the Axis airfield; bot48 then stood 110+ s at (501,247),
# 'WATCHDOG ... re-picked' every 30 s, and the refusal (refuse=True) blocked the plane for the next spawns. [V code]: spawnsel takes an empty parked
# plane's side from plane_home_team (its airfield / spawner), BOARD from own_team (last crew's team by root - roots are reused - or a both-teams
# spawner's CP owner, which reads unreliably on BoB). RULE [D]: BOARD accepts an empty plane standing still when plane_home_team says ours.
try: BOARDHOME_ON = _sw27.flag("boardhome", True)
except Exception: BOARDHOME_ON = True   # s8t372 PLANETEAM (rule at crew.plane_home_team); switch planeteam
# s8t374 VEHUSE (USER Battle of Britain test 2026-12-08: 'On this map, axis should ignore the half track - it serves no purpose'). FACT [V VEHS]: the
# Hanomag stands at the Axis airfield (469,231) on the continent; every Allied target and the Allied point lie across the sea. RULE [D]: on an
# objective round a land vehicle that is not amphibious, whose vehicle-map part (vnav.bin, 4-neighbour labels) holds no enemy target, no own target
# and no point the team does not own, is never boarded (any seat) nor offered as a spawn job. Switch vehuse.
VEHUSE_ON = _sw27.flag("vehuse", True)
# s8t387 BOARDREACH (USER BoB test 23:10: 'Axis bots seem to struggle to get into JU88's due to colliding with geometry on the plane. I notice this with a lot
# of planes/vehicles'; 'I catch allied soldiers standing next to empty, re-spawned spitfires'. FACTS [V bf42brain.log 23:12:12-29]: bot49 walked to a
# Spitfire's approach point, stuck 3.9 m from the plane's centre ('chest' hit = the wing), 4 side-steps / scans, 'BOARD end: blocked after 17.7 s', then
# manned an AA gun; [V BOARDSEAT] the Spitfire's driver entry has radius 5.5 (entered from 3.7-3.9 m, refused at 5.54); [V replay_20261209-230939] 3 of
# 9 respawned Spitfires never moved with men 4.5-5 m from them, the others 7-28 s). RULE [D]: a land / plane boarding (not a craft, a dry spot or a
# swimmer) presses E as soon as an entry of its seat kind (driver while nobody drives, gunner, passenger) is inside the game's 3D reach (reach_ents, the
# rule the shore craft use) instead of walking on to the approach point. Switch boardreach.
try: BOARDREACH_ON = _sw27.flag("boardreach", True)
except Exception: BOARDREACH_ON = True
# s8t385 VEHSTART (USER BoB test 00:43: 'Axis bots are still using the half track'. FACT [V bf42brain.log 00:43:27]: four men boarded the Hanomag in the
# round's first second, 'VEHUSE t1 Hanomag' only at 00:43:52 - at the start no point's owner is known, so the Axis' own airfield point counted as a
# point to take (same part) and that answer was cached 30 s). RULE [D]: a point whose owner is not known yet is no drive goal. Switch vehstart.
try: VEHSTART_ON = _sw27.flag("vehstart", True)
except Exception: VEHSTART_ON = True
# s8t375 FIELDRIDE (USER 2026-12-08: 'they can walk, but they should take a jeep when ideal and when crossing a large distance (which is often on this
# map)'). RULE [D]: brainlib/objfield.py picks a free own jeep for an airfield waiter when the ride saves time (rules there) and writes ctx.field_ride
# [i] = {jeep, x, z, until}; want_board pins that jeep as his driver seat (as a spawn job's vehicle, within FIELDRIDE_BOARD_M); jeep_mission drives it
# to his airfield spot before any point and puts everybody out within FIELDRIDE_DROP_M on dry ground; the ride is dropped when the jeep is taken /
# gone / not boarded in time. Switch fieldride (0 = waiters walk).
# s8t376 OBJCREW (USER BoB quick test 2026-12-08: 'All the jeeps drove to the factory and not the airfields. I don't think any allied soldier got into
# a plane'. FACTS [V bf42brain.log 22:27-22:30]: 0 Spitfire boards, board_start 97 (56 drivers - all Willys), every Willy 'VJEEP target point
# Allied_Base' (the factory), airwalk 'done - boarded' 8x = waiters taken along as jeep passengers; [V code] kit_ok() = no RepairPack, and OBJKIT
# makes every man an engineer -> no man could take a parked plane (the plane branch needs kit_ok), only a ride). RULES [D]: on an objective round
# engineers take parked planes (PLANEENG below, every map); a land vehicle whose part holds only own targets / own points is useless (VEHUSE: field rides still pin jeeps);
# an airfield waiter (objfield ctx.field_wait) boards only a plane or his ride jeep, and a plane in reach comes before the ride. Switch objcrew.
OBJCREW_ON = _sw27.flag("objcrew", True)
# s8t376 PLANEENG (USER 2026-12-08: 'Engineers shouldn't be barred from planes on any map'). RULE [D]: kit_ok() (no RepairPack / MedPack) still decides
# tanks / APCs / guns, but an engineer (RepairPack, no MedPack) may take a plane parked on land on every map, through the same kit_gate (pilot kits
# first) and tiers as any other kit; carrier / ship planes were already open to every kit. Switch planeeng (0 = engineers stay off parked planes).
PLANEENG_ON = _sw27.flag("planeeng", True)
# s8t377 ALLKITS (USER 2026-12-08: 'engineers and medics should be able to drive all vehicles. Only in Forgotten Hope should they prefer Crew kits (or any
# mod that only has parachutes on a specific kit) as those kits have parachutes. In the base game/expansions/most mods, all kits have parachutes').
# RULES [D]: kit_ok() is True for every kit (the v59 'engineers and medics stay infantry' rule is off - they take driver / gunner seats of every vehicle);
# kit_gate: land vehicles - any kit takes the seat at once (AMENDMENT: 'only in Forgotten Hope should Plane drivers prefer crew kits. land vehicles,
# anybody can take the vehicles'); planes - only where a spawn kit of the team has no parachute (kitsel.team_nochute: kit files with
# OverrideAirMovementInhibitations - FH), a kit WITH a parachute (can_chute) first: others wait KIT_WAIT_S and defer to a chute-kit teammate within
# KIT_NEAR_M until KIT_DEFER_S; elsewhere any kit takes a plane at once. Switch allkits (0 = the old kit rules; PLANEENG
# then still lets engineers take parked planes).
ALLKITS_ON = _sw27.flag("allkits", True)
CHUTENONE_ON = _sw27.flag("chutenone", True)   # s8t430 (rule in crew.kit_gate): no wait for a parachute kit on a map that has none
# s8t429 TRUCKRIDE (USER 2026-12-12: 'bots always solo drive the trucks and nobody ever gets in as passengers, when in reality bots should prefer (not always,
# but prefer) to ride with teammates as it allows for greater #'s at the destination'). FACTS [V replay 20261212-112636]: rides with the driver alone - Zil131Open 14 of
# 16, M35Open 8 of 9, Willy 7 of 9, Gaz69 6 of 7, Gaz69c 5 of 5 (the open trucks carry 5); a truck left 0 s after its driver sat down; a man by a second empty truck
# became its driver. RULES [D]: (1) a man about to take the wheel of a truck / jeep rides in an own one with a driver (or one on his way to it) within TR_JOIN_M that goes
# his way and has a seat - TR_JOIN_P of the time; (2) a driver orders the men on foot within TR_START_M who go his way aboard and waits for them, TR_WAIT_S at most;
# (3) on the road he stops for men within TR_ROAD_M of his way, TR_STOP_S at most, once in TR_STOP_EVERY_S; never with a known enemy within TR_ENEMY_M, nor the last
# TR_LAST_M before the point. 'His way': the same point, or the truck's point brings him at least half the way to his.
# (4) review of the same round: 24 men on their way to a truck / jeep seat saw it drive off ('vehicle left' 0.7-1.4 s after BOARD), 17 more at tanks and APCs: the old
# wait (WAIT_CREW_S) counts from the vehicle's first driver and never holds an APC. BOARDWAIT: any vehicle standing or just rolling waits for the men on their way within
# BW_NEAR_M, BW_S at most, again BW_AGAIN_S later, no known enemy within TR_ENEMY_M. (5) of two men who race for one wheel the second takes a seat instead of giving up.
TRUCKRIDE_ON = _sw27.flag("truckride", True); BW_NEAR_M, BW_S, BW_AGAIN_S, BW_PLAN_S = 45.0, 14.0, 30.0, 22.0
TR_JOIN_M, TR_JOIN_P, TR_START_M, TR_WAIT_S, TR_ROAD_M, TR_STOP_S, TR_STOP_EVERY_S, TR_ENEMY_M, TR_LAST_M, TR_WALK_M = 55.0, 0.8, 60.0, 22.0, 24.0, 14.0, 30.0, 110.0, 180.0, 160.0
TR_BUSY = ("FIGHT", "UNDERFIRE", "BOARD", "REPAIR", "HEALGO", "MINE", "DISARM", "VEXP", "BREACH", "DEFEND")
# s8t435 WHEELCALL (FACTS [V replay 20261212-172633]: of 60 VJAM 39 were a vehicle of ours with men aboard and nobody at the wheel, 13 one with a driver, 8 an empty one: bot60 alone in a Willy went to its
# gun on the bridge road (1187,555) at 17:32:29 and stayed 86 s, the M35Open behind it backed off 12 times; bot49's Willy before the PT76 10 times; two men on the gun / bench of an M113_Mk19 8 times).
# RULE [D] (switch wheelcall): a vehicle held by one like that asks for a driver: the man without a gun (then the lowest number) takes the wheel by number key, whatever he sees; he does not go back to
# the gun for WHEELKEEP_S; nor does a lone driver leave the wheel where another vehicle of ours is about to come through (soloswap._way_block).
WHEELCALL_ON = _sw27.flag("wheelcall", True); WHEELCALL_S = 8.0
# s8t435 RIDESPOT (FACT [V 17:26 round, bot60 94 s]: the ride to the airfield spot (1416,79) ended on the runway at (1414,122), 42 m short - the spot's ground is blocked; STRIP sent the jeep off, it came
# back): the ride ends at the nearest open ground that is on no runway. GOALOPEN (FACT [V 17:43 bot51 T34-85, goal (1269,948)]: a goal with no open cell within 48 m gave a one-point 'route' straight at it).
RIDESPOT_ON = _sw27.flag("ridespot", True); GOALOPEN_ON = _sw27.flag("goalopen", True); GOALOPEN_N = 45; LANE_CLEAR_M = 12.0; LANE_DROP_S = 20.0; LANE_OUT_NOT = ("cover", "standoff", "repair", "flee", "return", "orbit")   # [D]
FIELDRIDE_ON = _sw27.flag("fieldride", True); FIELDRIDE_BOARD_M, FIELDRIDE_DROP_M = 120.0, 30.0
PLANEGUN_ON = _sw27.flag("planegun", True)   # s8t372 BOMBER GUNNERS (rule at crew.gun_plane_seats); switch planegun
PAX_WADE_M = 1.0   # [D] s8t332: water this deep over the vnav ground still lets men step out (a soldier swims from ~1.32 m: root 0.97 m over the ground, SWIM_Y_M -0.35) [V depth.py]
PAX_SHOT_S, PAX_STILL_S, PAX_STILL_V = 3.0, 1.0, 1.0   # [D] s8t332: enemy fire within PAX_SHOT_S; the vehicle below PAX_STILL_V m/s for PAX_STILL_S before the under-fire exit
HDMG_GAP_S = 1.5   # [D] review s8t332: a hull hp drop seen after a gap this long since the last _hull_dmg call is old damage (resynced, not stamped 'now')
NODRV_AFLOAT_S = 30.0   # [D] review s8t332: passengers of a driverless amphibious vehicle afloat (deep water) still get out after this long (the old exit was 6 s, no water rule)
WATER_END_M = 8.0   # [D] review s8t332: a water route's last point in the water counts as reached this near (inside the ~12 m water turning circle the 4.2 m test orbited it: 376 of 1080 start states in the reviewer's kinematic model, 0 at 8 m)
SHORE_KEEP_S = 5.0   # [D] review s8t332: the remembered shore refuge is dropped when no flee tick used it for this long
BAILED_KEEP_S = 60.0   # [D] s8t332: a man the player ordered out / put out under fire does not board that vehicle again for this long (as v59z219's craft rule)
# s8t332 AMPHIBIOUS VEHICLES AFLOAT (same round, FACTS [V replay LVT4 1366 t 424-484 s, DLL DRVPROBE B52, scratchpad r332\lvt4_spin\spinscan.py / route*.py]: the old
# driver (land pure pursuit) span the LVT4 4.2 times round (687,1056) at +24..+28 deg/s, 1.8-3.1 m/s, hull 50-88 deg off its track: it aimed at the next 4 m
# water-route point 7-20 m away (ARRIVE_M 7 m, inside the ~10-13 m water turning circle; line_wide is always False over water so the look-ahead fell back to
# that point), slowed to TURN_V_MIN 2.5 m/s for the turn - and afloat below ~3.5 m/s the hull does not answer the steering (full opposite steer: -0.4 deg/s2
# in 172 ticks; >= 3.5 m/s +6.4 deg/s2); nothing caught the spin (stuck_check counts motion as progress) -> afloat an amphibious vehicle aims WATER_LOOK_M along
# its route (segment test on the vehicle map: open, water or bank cells), counts points reached at WATER_ARRIVE_M, skips a point inside its water turning circle,
# keeps way on (full throttle; coasts only near the route end), counter-steers for the slow water yaw (stopping angle hrate^2 / 2 WATER_YAW_ACC); a one-way turn
# > WATER_SPIN_DPS for WATER_SPIN_S with no route point gained straightens WATER_STRAIGHT_S at full throttle (VSPIN) [D]. Switch amphwater (0 = the old driver).
AMPH_WATER_ON = _sw27.flag("amphwater", True)   # switch amphwater
WATER_LOOK_M, WATER_ARRIVE_M, WATER_R_M, WATER_YAW_ACC = 25.0, 12.0, 12.0, 5.5   # [D] s8t332 (WATER_YAW_ACC deg/s2 [V replay t 418-422]; WATER_R_M the water turning radius at 5 m/s [V t 410-416])
WATER_SPIN_DPS, WATER_SPIN_S, WATER_STRAIGHT_S, WATER_SPIN_LOG_N = 15.0, 10.0, 3.0, 40   # [D] s8t332 spin guard afloat
# s8t333 ROAD CLEAR (USER 2026-12-03 FH Foy: 'one bot should try and move the stuck vehicle out of the way'; FACTS at vdrive SQUEEZE_ON). NOW [D]: a vehicle
# held RCLEAR_JAM_N times by one EMPTY drivable vehicle (vdrive.jam) opens a job for it: a spot RCLEAR_R_M..36 m from it, open for a hull, not back toward the
# held vehicle and RCLEAR_OFF_M off the held vehicle's way (else RCLEAR_AHEAD_M along it). A free teammate on foot within RCLEAR_NEAR_M (no enemy in sight;
# bf42brain calls rclear_board before want_board) walks to its driver seat; after RCLEAR_WAIT_S with nobody, one man of the held vehicle gets out for it (a
# non-driver first; the driver only when no known enemy is within RCLEAR_SAFE_M) and boards his own vehicle again after it. The new driver takes the spot
# as his goal (crew.drive, before every mission; no gun swap), gets out within RCLEAR_DONE_M of it or after RCLEAR_DRIVE_S; the whole job ends after RCLEAR_S,
# when the blocker moved / got a crew, or the walk ended. The held vehicle's crew does not VABANDON while its job runs. RCLEAR lines; switch roadclear.
RCLEAR_ON = _sw27.flag("roadclear", True)   # switch roadclear
RCLEAR_R_M, RCLEAR_OFF_M, RCLEAR_AHEAD_M, RCLEAR_NEAR_M, RCLEAR_SAFE_M = 10.0, 7.0, 45.0, 60.0, 60.0
RCLEAR_WAIT_S, RCLEAR_WALK_S, RCLEAR_DRIVE_S, RCLEAR_S, RCLEAR_COOL_S, RCLEAR_DONE_M = 6.0, 30.0, 25.0, 75.0, 60.0, 3.0
RCLEAR_REFUSE_S, RCLEAR_HOME_S = 20.0, 40.0
RCLEAR_STOP_M, RCLEAR_STOP_S = 5.0, 4.0   # review: standing this near the spot after this long = arrived (vdrive's route ends < 4.2 m short)
MORT_ON = _sw27.flag("vmortar", True)   # s8t333 switch vmortar (rule at soloswap MORT_ON): mort_want / the lone driver's face request / passengers to the mortar
MORT_HOLD_S, MORT_OFF_S, MORT_TGT_S = 40.0, 20.0, 3.0   # [D] an APC halts for its mortar this long at most, then drives this long; 'the mortar has a target' this fresh
# s8t340 ARTILLERY WITH NO WAY OUT (USER 2026-12-04 'Yes fix the notes you'd change and apply them for every map's vehicles/emplacements'). FACTS [V Broodseinde
# round 23:25-23:33 + the level's Tank0Level0Map.raw, scratchpad t340 tankmap.py]: the tank map's only open part is x 502-1206, z 633-1049; the German
# Ger77er field guns spawn at (1302,856) / (1299,746), 85-95 m outside it (their gun: 100 m/s, gravity x0.3, up to 25 deg - ~2.6 km of reach, every point of the
# map); 'VBATTERY Ger77er -> (1007,827)': with no open vehicle cell near the start (vnav nearest_open None) the route was the bare goal, the gun pushed into its
# emplacement walls - VSTUCK #1-#4, VLOOP #1-#3, 'below 1 m/s 99 %' - and never fired (the gunner fires only in position). NOW [D]: an artillery vehicle that
# stands where the vehicle map has no open cell within the planner's start search (the reason its routes are a bare goal), or that got stuck ARTY_NOWAY_N
# times within ARTY_NOWAY_M on its way to a battery, is a battery where it stands; that is kept while it stays within ARTY_NOWAY_M, up to ARTY_NOWAY_KEEP_S
# (then the battery is chosen again); the flee rules are unchanged. Not amphibious ones (their water cells are open to the planner). Switch artynoway.
ARTY_NOWAY_ON = _sw27.flag("artynoway", True)   # switch artynoway
ARTY_NOWAY_N, ARTY_NOWAY_M, ARTY_NOWAY_KEEP_S = 3, 15.0, 600.0
# s8t420 BATREACH (USER 2026-12-11: 'Bots still were getting their vehicles stuck in the allied main spawn'. FACTS [V bf42brain.log 13:36-13:42 and
# the 00:50 round]: 'VBATTERY M109 -> (1290,460) for Razorback_Ridge' - [V vnav offline, scratchpad vroute.py] the vehicle map has no open cell within
# 12 cells (48 m) of that spot, the nearest is (1210,502), 90 m off; every route was a bare goal ('path 1') and the M109 looped by its spawner at
# (1273-1287,126-130) for 54 s (VLOOP x4; the 00:50 round's M109 the same for 90 s, then VSOLO)). RULE [D]: a battery spot no route can reach is
# moved to the nearest open vehicle-map cell of the vehicle's own part within ARTY_REACH_M of it (a VBATTERY line says so); none -> kept as before.
# Not amphibious ones. Switch batreach.
ARTY_REACH_ON = _sw27.flag("batreach", True)   # switch batreach
ARTY_REACH_M = 160.0
# review s8t340: the stucks count only within ARTY_NOWAY_WIN_S on one drive to one battery in one mode (unstick_n counts the vehicle's life); a masked-fire
# battery shift (_arty_shift) drops the kept no-way battery and the 'no open cell' test waits ARTY_NOWAY_KEEP_S (it would put the masked spot back)
ARTY_NOWAY_WIN_S = 120.0   # [D]
# s8t340 SPAWNER OWNER (same USER message; 'the MarkISupplyMGSpawn and PomPom never got a crew'). FACTS [V Maps/Broodseinde vehicles.json, scratchpad t340
# spawners.py]: the 'pompom' spawner and the 'markspawnpoint' spawner are team 2 at cp Zonnebeke (team 2's, not capturable) and list the SAME template for both
# teams - {'1': 'pompom', '2': 'pompom'} / {'1': 'markisupplymgspawn', '2': ...}; own_team returned the first team listed whose template matched (1) - the British
# base guns were German to the brain, no BOARD / spawn job all round. NOW [D]: when a spawner at the vehicle makes it for BOTH teams, the vehicle is the team's
# that holds the spawner's control point (cp field) now, else the spawner's own team, else the first as before. Switch spawnowner.
SPAWN_OWNER_ON = _sw27.flag("spawnowner", True)   # switch spawnowner
SUBSIDE_ON = _sw27.flag("subside", True); SEA_SPAWN_R_M = 80.0   # s8t370 SUBSIDE (rule at own_team) [D 80 m: drift / dive, spawners of one map far apart]
# s8t343 WETHOLD STALL (USER 2026-12-05 FH Battle of Stalingrad: 'all the allied soldiers are sitting idle in spawn despite the brain loading'). FACTS [V
# bf42brain.log 14:17-14:29]: the whole Soviet team held at its pier 12 min ('WETHOLD ... crosses 168-192 m of deep water', 180 lines) - wet_hold holds while
# the team has ANY landing craft alive (_wet_ride), and shore_craft never offered one (all four read as beached, see naval.MOOR_FLOAT_ON); nothing in the
# log said why (the shore_craft_* counters were in no log line). RULE [D]: when a team's men have held for WETSTALL_S and in that time none of its men
# walked to / sat in a landing craft or transport plane and no ferry trip of its own ran, a man whose crossing is at most WETSTALL_SWIM_M of deep water is
# let go (the old swim: the game's water damage starts after 90 s, ~190 m at 2.1 m/s - v59z185; pocket.SWIM_M 175 for the same physics) and keeps
# swimming (swim_wet) for WETSTALL_KEEP_S; ride progress ends the stall. Longer crossings keep holding (a sea swim drowns - Mimoyecques 576 m). WETRIDE lines
# (each WETRIDE_EVERY_S per team, at most WETRIDE_LOG_N a round) name why shore_craft passed over each craft near a man who holds.
# Review s8t343: PROGRESS = what moves men, not what is tried (a BOARD walk that fails, is refused and is offered again would reset the clock for ever): a
# ferry trip of the team that is not an abort / ramp drop, a landing craft or transport plane with men of the team aboard that moves (> 1.5 m/s), a man of
# the team seated in one at rest for at most WETSTALL_SEAT_S since men were first seen aboard it at rest (the boat hold ends by SHORE_HOLD_MAX_S 60 s; reset
# when it moves), a BOARD walk of the team to one no man was refused by within WETSTALL_S. The clock stands still while the world is frozen (pause / quit,
# brainlib/freeze.py); a new round, or WETSTALL_GAP_S with nobody held (WETSTALL_S while stalled), starts a new clock; WETSTALL lines at most
# WETSTALL_LOG_N a round
WETSTALL_ON = _sw27.flag("wetstall", True)   # switch wetstall
WETSTALL_S, WETSTALL_SWIM_M, WETSTALL_KEEP_S, WETSTALL_GAP_S, WETSTALL_SEAT_S, WETSTALL_LOG_N = 120.0, 175.0, 240.0, 30.0, 75.0, 20   # [D]
WETRIDE_EVERY_S, WETRIDE_LOG_N = 60.0, 40
# s8t361 GOALROUTE (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:41:22-21:48:40 VDRV / GOALFLIP bot9 Sherman]: on the ~300 m east
# road it drove north / south / north 4-5 times without reaching a goal - (1010,1188) overwatch, (1155,821) overwatch 21:42:31, (1282,1178) breakout
# 21:43:19, 'held:breakout' 21:43:44, (1171,724) seek 21:43:49 = 30 s after the breakout goal was set (GOAL_REV_S); flips 28-43 s apart, in line with
# flag owner changes (CMD LOST 21:41:33 / 21:42:57 / 21:44:00); bot9 drove 4.9-5.8 m/s on that road (186 m in 38 s, 145 m in 25 s) against its
# ai_max_speed 16 [V vehicles_bf1942.json sherman]. RULE [D] (_goal_commit -> _goalroute, tanks / TDs only): past the old hold (GOAL_COMMIT_S /
# GOAL_REV_S) a held goal stays for its trip - GR_F x its route's metres (the planned path when it leads there, else the straight line) / (GR_SPEED_F x
# ai_max_speed, GR_SPEED_DEF when the data has none) from when it was set, at most GR_MAX_S - attack or defend alike; it gives way (the old hold again)
# to an order (cmd:*, new or held), a GR_PASS source, a held goal the planner found unreachable (goal_bad), a held goal whose control point (the nearest
# within its radius + GR_CP_M) changed owner since the goal was set (taken / lost), and a new goal nearer by route than GR_NEAR_F of what is left that
# is not behind the route's way ahead (GR_AHEAD_M along it; more than GOAL_REV_DEG off). GOALROUTE line once per held goal (GR_LOG_N a round)
# s8t361 review GOALROUTE CP / STUCK (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log]: 21:44:00 'CMD t1 LOST ALLIES_north_base'
# = 1 -> neutral (t2 owned it again only later; 21:43:02 picture neutral after a LOST) - the team-2 Sherman's breakout goal there lost its hold at
# the very flag change the rule covers; flags changed every 28-43 s. RULE [D]: the owner change ends the hold only when it matters to the tank's
# team (own_team) - the point taken by it or lost by it; other team <-> neutral keeps the hold; tank team unknown = any change, as before. A tank
# that hit VSTUCK within FLIP_STUCK_S and is past half its trip time gets the old hold (a jam / long back-off makes no progress)
GOALROUTE_ON = _sw27.flag("goalroute", True)   # switch goalroute
GR_F, GR_SPEED_F, GR_SPEED_DEF, GR_MAX_S, GR_NEAR_F, GR_PATH_M, GR_CP_M, GR_AHEAD_M, GR_LOG_N = 1.2, 0.5, 8.0, 150.0, 0.5, 40.0, 100.0, 25.0, 40   # [D]
GR_PASS = ("swarm", "flank", "atgun", "elev")   # [D] fall-back from a swarm, manoeuvres against armour / an AT gun / to reach targets: the old hold only
# s8t361 BURNHP (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log]: 21:41:26 'SEATEXIT bot23 leaves 0x1C016588 - vehicle health 33.4 %
# (burning below 34 %)' (six men left that Daihatsu), 21:41:29 'BOARD bot31 -> Daihatsu ... hp 52.396/150.0' (V row 34.9 %), 21:42:05 bot31 left it at
# 33.5 %, boarded again 21:42:25 / 21:42:28 / 21:43:08 and left 21:43:22 at 33.7 %; VEHS 21:43:04 'Daihatsu (1485,1315) hp 58.5/150.0' (39 %) while
# its men's B rows read 33.7 % - the V row is behind; Daihatsu hp 150 / critical 50 -> exit line 33.8 %. RULE [D] (burning): the lower of the V-row
# health, the B-row vhp of the bots aboard and the reading its crew bailed at (BURN_HP_MEM_S); a vehicle within BURN_BOARD_MARGIN above the exit line
# is not boarded; none for BURN_REBOARD_S after a bot left it on its health (bf42brain.seat_exit_tick -> note_bail). BURNHP line per vehicle
# (BURN_LOG_N a round) when this rule alone refuses
# s8t361 review BURNHP REPAIRED (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log M3A1 0x1BF98F04]: 21:49:41-46 VDRV 'hp 53.009'
# (V row), 21:49:47 / 21:49:48 SEATEXIT bot8 at 10.5 % / 7.5 % (B row), 21:49:49-51 REPAIR bot51 at the M3A1, 21:50:05 'BOARD bot54 -> M3A1 ... hp
# 63.33/100.0', 21:50:07 hp 70.381, bot54 drove it 2 min - the bail kept by time alone refused it 120 s; roots are reused on respawn (ferry / air
# notes); the Daihatsu 0x1C016588 rose 33 -> 39 % in 2 min under REPAIR bot60 21:41:28 / bot42 21:42:07. RULE [D]: note_bail keeps the V-row
# reading at the bail too; once the V row reads more than BURN_RISE_F above max(that, the bail's B-row reading) the bail record is dropped (its
# ban and its reading) - health only rises by repair / respawn and the V row lags toward older, higher values. A bail with no V-row reading is
# kept by time as before. Under switch burnhp
BURNHP_ON = _sw27.flag("burnhp", True)   # switch burnhp
BURN_BOARD_MARGIN, BURN_REBOARD_S, BURN_HP_MEM_S, BURN_LOG_N = 0.02, 30.0, 120.0, 40   # [D]
BURN_RISE_F = 0.10   # [D] s8t361 review: M3A1 53.0 % at the bail -> 63.3 % at 21:50:05 clears
# s8t361 CRAFTTEAM (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain_20261206_213840_prev.log]: 'SHIPHOLD ... on Hatsuzuki: nothing free to
# board ... other team / player 1' / '... 2' 38 lines 21:34:47-21:38:08 (deck waits up to 130 s, the user on team 1); VEHS 21:36:52 / 21:37:52: both
# craft hanging from the Hatsuzuki empty ('crew -', no players, V-row team -1) - with nobody aboard only 'own_team != team' refuses, so own_team gave
# another team or None (the ship's fallback) [U which - not logged]; 21:37:50 the user took one (crew ['H']) and it was offered at once; [V bf42brain.log]
# round 2 the same on the Shokaku ('other team / player 1' 21:42:39-21:44:45; VEHS 21:43:04: its Daihatsus empty, AichiVal crew [60]). RULE [D]:
# an occupant of a known other team (the player 'H' by his team, bots / other human players by theirs) refuses the craft; teammates and the player of
# this team do not; with no occupant team known a craft on this ship (landing craft / parked plane) takes the ship's team, else own_team - unknown does
# not refuse; a plane with the player / another human player aboard stays his ('player aboard', as before). CRAFTTEAM line with the occupants when it still refuses
# (or offers what the old rule refused), CT_LOG_N a round. s8t361 review: men aboard but none of a known team (another human player's row is
# usually team-less) - the craft's V-row team counts as an occupant's, as own_team -> vteam read it before
CRAFTTEAM_ON = _sw27.flag("craftteam", True)   # switch craftteam
CT_LOG_N, CT_LOG_EVERY_S = 40, 30.0   # [D]
# s8t362 ELEVTILT (USER 2026-12-07 Wake / Iwo / Tobruk / Stalingrad test: fix all 4). FACTS [V bf42brain_20261207_191511_prev.log]: 'GOALFLIP by source'
# 63 lines, 7 of them '... for (x,z) [elev]' (19:11:32 'GOALFLIP bot40 M10 at (2121,760): back to (2090,726) [cmd:cmd] 4 s after leaving it [cmd:cmd] for
# (2123,764) [elev]'); 19:11:29 'ELEVMOVE bot40 M10: armour 0x1C2C887C at 152 m dh -2 m needs el -11.4 (limits +20/-5) -> back to 162 m from it at
# (2123,764), el +5.8' while it drove its order at 8.2 m/s (VDRV 19:11:28), spd 0.3 at 19:11:33; 52 of the 60 logged ELEVMOVE lines were 'back to
# <d + 9..10> m ... el' -0.1..+12.0 - the first step: the elevation the target needs WITHOUT the hull's tilt was already inside the gun's arc, the skip
# came from the tilt (19:03:54 'ELEVSKIP bot5 Tiger -> armour ... needs el -6.3 (tilt toward it +11.8 ...)' at 6.5 m/s over the dunes); a 10 m step
# along the line does not change that tilt. RULE [D]: no elevation goal for a target whose untilted elevation (needed el + tilt) is inside the band the
# goal search accepts (-down + 1.5 .. up - 2); the next target is tried as before; real geometry (Iwo 18:58:27 'dh -10 m at 78 m ... el -7.9') keeps its
# goal. Counter crew_elevtilt_skip, ELEVTILT lines ELEVTILT_LOG_N a round (switch elevtilt). s8t362 review [V 19:13:38 'ELEVMOVE bot40 M10: armour
# 0x1C2AF178 at 123 m dh +0 m needs el -14.5' at VDRV spd 0.1-1.2, 'cmd:tankfm hold']: a STANDING tank keeps its tilt, so the rule holds only while the
# tank drives faster than TILT_MOVE_V (_tank_moving); standing, the old move goes on (counter crew_elevtilt_still) [D]
ELEVTILT_ON = _sw27.flag("elevtilt", True)   # switch elevtilt
ELEVTILT_LOG_N = 30
TILT_MOVE_V = 2.0   # [D] m/s
# s8t362 ARMHOLD (USER 2026-12-07 Wake / Iwo / Tobruk / Stalingrad test: fix all 4). FACTS [V bf42brain_20261207_191511_prev.log, roundreport]: '41 times a
# tank left an enemy armour target within 150 m for a soldier'; every CREWWHY logged for them reads 'armour no candidate' (10 of 10 before the 60-line cap;
# counters crew_why_nocand 33 / crew_why_noduel 115): 19:03:56 'TGTFLIP bot5 Tiger: back to Sherman 124 m after 0.67 s' after 19:03:55 'CREWWHY bot5 Tiger:
# armour no candidate -> soldier 44 ... 208 m' - the Sherman fell out of the candidates for single ticks (19:03:54 ELEVSKIP '... hull pitch along the gun
# +11.7' at 6.5 m/s); 19:12:49 'CREWTGT bot53 Sherman -> PanzerIV armour 40 m SEEN ... its side faces us' -> 19:12:51 '-> 59 soldier 191 m SEEN' -> '->
# PanzerIV armour 41 m known' the same second; 19:08:50 bot20 Tiger 113 m -> soldier 222 m -> Tiger 98 m 1 s later. TGT_GRACE_S keeps a dropped target
# 1 s only. RULE [D]: the current armour target that drops out of the candidates (elevation skip, a gap in the team memory) keeps the turret up to
# ARMHOLD_S after it was last picked, with its live position, while it is alive, crewed, within ARMHOLD_M, our main gun hurts it and it is not futile -
# unless another armour target / a ship is the best candidate, or a soldier candidate is a threat (within CLOSE_INF_M, or anti-tank within KEEP_AT_M
# seen / after a hit - the v59z193 band rule). Counter crew_armhold, ARMHOLD lines ARMHOLD_LOG_N a round (switch armhold). s8t362 review [D]: no hold
# for a target the gun cannot elevate / depress to (its live elevation outside the arc; only the tilt while driving is allowed - _arm_hold_arc,
# crew_armhold_elev) - a held target blocks _elev_goal and may halt the tank for a shot; none for a vehicle now of our own team (crew_armhold_own)
ARMHOLD_ON = _sw27.flag("armhold", True)   # switch armhold
ARMHOLD_S, ARMHOLD_M, ARMHOLD_LOG_N = 4.0, 150.0, 30
# s8t362 INFFAR (USER 2026-12-07 Wake / Iwo / Tobruk / Stalingrad test: fix all 4). FACTS [V bf42brain_20261207_191511_prev.log]: bot1 Sherman 5 GOALFLIP
# lines 19:12:56-19:13:23 'back to (2122,650) [cmd:cmd] .. for (2051,534) / (2032,538) / (1978,654) / (1932,660) / (1941,589) [close]' - VDRV 19:13:11 'goal
# (1932.1, 660.3) ... src close' toward 'CREWTGT bot1 Sherman -> 13 soldier 257 m SEEN'; bot6 6 flips overwatch / close (19:05:11-19:05:52) for soldiers
# 120-200 m off; [V code] the infantry assault (v59z40: the USER's Sherman closed from 80 m) runs before the order and has no range limit, while v59z215
# lets a soldier beyond ORD_INF_M without an AT weapon set no order aside. RULE [D]: a seen soldier without an anti-tank weapon farther than ORD_INF_M
# starts no infantry assault (close / orbit) - the turret fires at him from the tank's own way. Counter crew_inffar_skip (switch inffar)
INFFAR_ON = _sw27.flag("inffar", True)   # switch inffar
# s8t367 SEEKFAR (USER 2026-12-08 "do the still open fixes"; s8t364 Wake GOALFLIP study). FACT [V code]: the known-soldier seek (v59z41) runs only
# while the tank's target is NOT seen, so a soldier beyond ORD_INF_M coming into sight (no assault for him - INFFAR) dropped the tank from 'seek' to
# the goals below and back when the sight faded (VEH_SEEN_S 2 s) - the seek / standoff flips. RULE [D] (switch seekfar): a SEEN target that INFFAR
# skips (soldier, no AT weapon, beyond ORD_INF_M) keeps the seek branch as an unseen one would (crew_seekfar_keep). 0 = as before
SEEKFAR_ON = _sw27.flag("seekfar", True)
# s8t367 BOBACK (same USER note / GOALFLIP study). FACT [V code]: the breakout goal (v59z59) is returned only while no back-off runs, so every short
# DRIVE back-off (unstick, vehicle jam, mine steer, water edge, pivot) dropped it for 1.5-4.5 s - the goal chain picked seek / standoff / order goals
# meanwhile and the planner re-planned twice per back-off. RULE [D] (switch boback): while a DRIVE back-off runs (st['back_why'] 'drive'; the AT
# stand-off, pack flee and close flee are tagged 'tac' and still interrupt it), a running breakout keeps its goal (crew_boback_keep). 0 = as before
BOBACK_ON = _sw27.flag("boback", True)
# s8t362 ORDSEEN (USER 2026-12-07 Wake / Iwo / Tobruk / Stalingrad test: fix all 4). FACTS [V bf42brain_20261207_191511_prev.log]: GOALFLIP 'cmd:cmd' <->
# 'cover' 20 of 63 (19:04:01 'GOALFLIP bot20 Sherman ... back to (2122,650) [cmd:cmd] 10 s after leaving it [cmd:cmd] for (2157,765) [cover]'; bot43 Tiger
# 19:09:38 / 19:09:44 / 19:10:17 / 19:10:19 cover <-> cmd every 1-8 s; 19:12:49 'CMDORDER bot53 ... set aside: target 0x1C0AB2E8 seen 40 m away (armour)'
# -> 19:12:51 'followed (was set aside)' -> 19:12:54 GOALFLIP back to the order after 'why rev_short' toward the cover); 45 of 55 'set aside' were for
# armour - its 'seen' flag (VEH_SEEN_S 2 s) comes and goes, and a turret swap to a far soldier (far_inf_) resumes the order too. RULE [D]: an order set
# aside for a seen target stays aside ORD_RESUME_S after the last tick that set it aside - the tank halts where it is (a halt keeps its route and goal:
# no new plan, no GOALFLIP) - unless the order expired / was reached / is unreachable (dropped as before) or the tank was stuck within FLIP_STUCK_S.
# Counter crew_ordseen_hold, ORDSEEN lines ORDSEEN_LOG_N a round (switch ordseen). s8t362 review [D]: a halt on every unseen tick made seen / unseen
# armour a cover <-> halt swap (the tank stood in the open) - the hold drives on to the cover spot the last seen tick picked (until within
# ORD_COVER_REACH_M or unreachable; crew_ordseen_cover), a halt only without one; the hold is tied to the order set aside (a new order more than
# ORD_SAME_M away is followed at once, crew_ordseen_neworder) and never delays a player's order (as FLIPSTUCK, crew_ordseen_player)
ORDSEEN_ON = _sw27.flag("ordseen", True)   # switch ordseen
ORD_RESUME_S, ORDSEEN_LOG_N = 5.0, 30
ORD_SAME_M, ORD_COVER_REACH_M = 30.0, 6.0   # [D]
# s8t362 OWKEEP (USER 2026-12-07 Wake / Iwo / Tobruk / Stalingrad test: fix all 4). FACTS [V bf42brain_20261207_185628_prev.log]: 18:50:21 'GOALFLIP bot2
# Sherman at (1321,778): back to (1002,1206) [overwatch] 2 s after leaving it [overwatch] for (1078,1206) [overwatch]' - 450 m from either; 18:55:49 bot2
# '(1010,1257) [overwatch] ... for (1054,1254) [overwatch]'; [V code] the overwatch spot of an own point lies 60 m from it toward the mean of ALL the
# team's known enemies - each new / lost contact swings it round the point. RULE [D]: the overwatch spot keeps its direction from the point while the
# new direction is within OW_KEEP_DEG of it (a new point, no known enemy or a larger swing takes the new one). Counter crew_owkeep (switch owkeep).
# s8t362 review [V same log]: the 18:50:21 pair (1002,1206) / (1078,1206), 60 m from the point and 76 m apart, is a 78.6 deg swing - beyond 45 deg;
# RULE [D]: a direction younger than OW_KEEP_S is also kept for swings up to OW_BIG_DEG (an enemy from the far side still turns it at once)
OWKEEP_ON = _sw27.flag("owkeep", True)   # switch owkeep
OW_KEEP_DEG, OW_KEEP_S, OW_BIG_DEG = 45.0, 20.0, 120.0
# s8t363 RELBOARD (USER 2026-12-07: 'lets do those two now' - bots still walk to ship posts that are being released). FACTS [V logs/
# bf42brain_20261207_190223_prev.log.gz (Iwo)]: '18:57:07 SHIPRELEASE t2 ON'; '19:00:03 BOARD bot51 -> Enterprise (carrier, base) as gunner, 69 m'
# while bot23 was also on his way to the one AA post a released carrier keeps (REL_KEEP_GUNS 1) - '19:00:16 BOARDSEAT bot51 ... crew [bot23:.../gun y]'
# -> 'CREWEXIT bot51: release Enterprise (extra post)' 2 s after he sat; Wake bot1 / Iwo bot6 walked on to posts they were given before SHIPRELEASE
# came on and were released at the seat (the s8t362 RELSETTLE / RELSTRAND entries: men released < 8 s after sitting froze at the exit).
# board_step re-checks the seat only for 'someone else drives it' / 'full'. RULE [D]: while the team's ship release is on, a walk to a ship's
# driver / gunner post ends ('released post') as soon as wants_seat no longer gives this man that seat kind (another man took the kept post,
# the post is not kept under release); the man re-plans (to the craft / ashore). Counter board_end_released (switch relboard; 0 = as before)
RELBOARD_ON = _sw27.flag("relboard", True)
# s8t364 DEADCLAIM (USER 2026-12-07 Wake test: 'planes still feel a little slow to take off from the carriers'). FACTS [V logs/bf42brain_20261207_221658_prev.log.gz,
# take-off agent's sortie table]: frozen released gunners bot4 (21:58:51-22:07:40, 165 'DECKBLOCK ... moved 0.00 m') and bot5 (22:07:41-22:11:09) kept BOARD
# plans on the Shokaku Zero (driver, 11 m) / Val; their claims counted in wants_seat, so the next boarder got 'gunner' in the Val and the Zero queued behind a
# gunner-only Val 31-116 s. RULE [D] (switch deadclaim): a BOARD claim of a man no input reaches (ctx.inp_dead - STUCK peek 'Throttle 0 / LookX 0' or botrep
# 'planCalls=0' - within DEADCLAIM_S) holds no seat in wants_seat. 0 = as before.
DEADCLAIM_ON = _sw27.flag("deadclaim", True)
DEADCLAIM_S = 15.0
# v59z193 APC SPEARHEAD (USER 2026-11-26 Anzio: 'The half track should be used along with tanks to spearhead assaults and be fast moving.
# Instead, it drove to the front, back to the main base, and then back to the front again'. FACTS [V bf42brain.log 23:47-23:54, bot13 M3A1]:
# load -> transport (4 aboard) -> 'unload: under fire' 23:48:55 -> support (halted, 36 s) -> 'return: back for more troops' 23:49:33 -> load at
# the base 23:50:29 -> transport; 23:51:50 'VFLEE M3A1: M11-39 136 m away - retreat to (1318,1119), 561 m from it' = ALLIES_BASE_harbur, the own
# point FARTHEST from the threat): after its drop a half-track whose gun is manned follows the nearest own tank / TD (bot or player) within
# APC_ESCORT_M - a point APC_ESCORT_BACK_M behind it, APC_ESCORT_SIDE_M to the half-track's side, moved only when the tank moved APC_ESCORT_MOVE_M;
# with no such tank, support / return as before. The retreat goes to the NEAREST own point / spawn APC_FLEE_GAIN_M farther from the threat [D]
APC_ESCORT_M, APC_ESCORT_BACK_M, APC_ESCORT_SIDE_M, APC_ESCORT_MOVE_M, APC_ESCORT_NEAR_M = 300.0, 18.0, 10.0, 20.0, 12.0
NODRV_PAS_S = 6.0   # [D] s8t51: a passenger of a stopped vehicle with no driver gets out after this long
HIT_REACT_S, HIT_REACT_M = 6.0, 120.0   # [D] s8t50: after a hit, known AT soldiers / armour within this range rank as seen for this long
JEEP_LEAD_S, JEEP_UNLOAD_MAX_S = 1.5, 8.0   # [D] v59z31: drop circle + speed x this (braking room); unloading holds this long at most
JEEP_DROP_M, JEEP_STILL_S = 25.0, 1.5   # [D] s8t50: a jeep at a point we do not own (within max(0.8 x radius, 25 m), driven > 25 m) unloads; a passenger of a stopped jeep near one gets out after 1.5 s
JEEP_DEF_PEN_M = 60.0   # [D] v59z109
JEEP_NOPATH_EXIT_S, JEEP_IDLE_EXIT_S, JEEP_IDLE_REFUSE_S = 20.0, 10.0, 120.0   # [D] v59z178: idle jeep driver gets out (crew.drive)
# v59z133 JEEP DISMOUNT UNDER THREAT (USER 2026-11-18: 'When jeeps/jeep equivalent transports arrive/are close to their destinations and are under
# fire, both the driver and passenger should eject (unless said passenger has a weapon on the jeep that's more effective and can aim at the enemy
# firing i.e. the Schwimmwagen). If bots arrive to a destination and an enemy is within a close radius despite not being engaged, they should also
# eject. They can re-board the vehicles after the threat(s) are eliminated.') [D values]: 'close to the destination' = within its drop circle
# (max(0.8 x capture radius, JEEP_DROP_M)) + JEEP_NEAR_M; 'under fire' = the jeep lost hp within JEEP_FIRE_S or an occupant is in danger
# (perception.danger: hit / targeted / fired at); 'arrived' = within the drop circle + JEEP_ARRIVE_M; 'close enemy' = a known enemy within
# JEEP_ENEMY_R of the jeep (team memory JEEP_MEM_S). The jeep brakes and everybody gets out below JEEP_EJECT_V; a gunner whose seat gun has
# a SEEN target in its arc stays and fires (vg_leave_check); nobody re-boards it while a known enemy is within JEEP_REBOARD_R of it.
# v59z133b (USER: 'have it so the jeeps don't brake first before bailing out'): UNDER FIRE everybody gets out at once at any speed (no brake,
# no unload mode); the arrival case (enemy close, not engaged) still brakes first
JEEP_NEAR_M, JEEP_ARRIVE_M, JEEP_ENEMY_R, JEEP_FIRE_S, JEEP_MEM_S = 75.0, 15.0, 40.0, 3.0, 5.0
VEH_WET_DY = 1.5   # [D] v59z135: a vehicle root this close above the water level over a wet cell floats (crew.veh_wet) - floating Schwimmwagen / LVT roots 0.1-0.8 m over it [V replay 223529 exits, level 56.0]; bridge decks are higher
JEEP_EJECT_V, JEEP_EJECT_HOLD_S, JEEP_REBOARD_R, JEEP_REBOARD_KEEP_S = 3.0, 4.0, 60.0, 120.0
# s8t424 JEEPBUMP (USER 2026-12-11: 'At the west entrance a jeep driver kept getting out and back in while parked in the lane, in the tanks' way -
# fix this'). FACTS [V bf42brain.log 18:15:08-18:15:37]: Gaz69 bot31 jammed 5-10 m behind the Zil131Open stuck at the ruin's corner ('SOLOSWAP ..
# Zil131Open (bot11) 10 m away in a narrow lane'); hp 95 -> 90.4 (18:15:12, speed 0.5) and -> 88.2 (18:15:26, 'why back', backing off): each drop
# was read as 'under fire (jeep hit)' -> VJEEPEJECT everybody out -> JEEPREBOARD 0-6 s later ('no known enemy within 60 m') -> again; the jeep stood
# in the west entrance all the while. RULE [D]: a health drop is a HIT only when an enemy fired at the jeep (ctx.fired_at within JEEP_FIRE_S) or it
# is no BUMP; bump = backing off / unsticking (within JEEP_BUMP_S of back_until), a stuck record, another vehicle's centre within JEEP_BUMP_M, or a
# sudden stop (speed down JEEP_CRASH_DV+ since the last tick). The occupants' own danger test (hit / targeted / fired at) is unchanged. Switch jeepbump.
JEEPBUMP_ON = _sw27.flag("jeepbump", True)
JEEP_BUMP_S, JEEP_BUMP_M, JEEP_CRASH_DV = 2.0, 7.0, 4.0
# v59z109 TANK CREW REPAIRS ITS OWN TANK (USER 2026-11-15 'implement them all'. FACT [V replay 2vbg7sjgfc]: a human stays in a tank for a median
# 46-54 s at a time). An ENGINEER driver whose tank is at SELFREP_FRAC or below (the engineers' own repair start), with no hit and no gun target
# for SELFREP_QUIET_S and no enemy the team knows within SELFREP_SAFE_M, stops, gets out, repairs (engineer.py REPAIR plan) and boards again;
# nobody else takes the tank meanwhile; once per SELFREP_COOL_S; given up after SELFREP_START_S on foot without a repair start [D values]
SELFREP_FRAC, SELFREP_SAFE_M, SELFREP_QUIET_S, SELFREP_COOL_S, SELFREP_MAX_S, SELFREP_START_S = 0.60, 150.0, 10.0, 120.0, 80.0, 4.0
JEEP_THREAT_R, JEEP_THREAT_W = 200.0, 8.0   # [D] jeep route cost near known enemies (x per metre at the threat, falls to 0 at R)
TANK_THREAT_R, TANK_THREAT_W = 120.0, 1.0   # [D] tanks / APCs mild avoidance of known AT positions
ARTY_SAFE_M, ARTY_BACK_M = 180.0, 60.0      # [D] battery at least this far from known enemies; this far behind the front CP
ARTY_THREAT_MEM_S = 60.0   # [D] v59z156: a fleeing gun remembers an enemy it knew within ARTY_SAFE_M this long after the team last knew it (see arty_mission)
# v59z144 DIRECT-FIRE GUN CARRIERS (USER 2026-11-20 pic: the SdKfz7Flak18 'was shooting into the ground and not effective overall. Maybe it should be
# treated as an AT gun if it can't be used as proper long range artillery?'). FACTS [V vehicles_FH.json / vehicles_bf1942.json]: every real artillery
# gun has a splash radius 15-20 m (FH Priest 155 m/s gravity x2, Wespe / Bishop / Sexton / BT42 220-225 x2, T19 157, Katyusha 100; bf1942 Priest /
# Wespe 100) - the 8.8 cm on the SdKfz 7 has radius 0, 405 m/s, gravity x1 (elevation 0.7 deg for 300 m: a flat shot), as Lorraine37L (300 m/s,
# radius 0); [V log 23:21-23:22]: 'ARTYFIRE bot55 SdKfz7Flak18 -> vehicle ... d 251 m el -0.3' at targets the team knew, not ones it saw.
# RULE [D]: a gun whose shell has a splash radius under ARTY_SPLASH_MIN is a DIRECT-fire gun: it fires only at enemies within ARTY_DIRECT_M with
# an open terrain sight line from the gun (heightmap, checked every ARTY_LOS_S per target), armour first as before, no registered-cell fire
ARTY_SPLASH_MIN, ARTY_DIRECT_M, ARTY_LOS_S = 10.0, 900.0, 1.5
ARTY_HB_MIN, ARTY_HB_SNAP_M, ARTY_HB_OBJ_M, ARTY_GLOBAL_MIN_N = 5, 250.0, (80.0, 330.0), 20   # [D] v59z69: a human battery cell counts from 5 shots; taken when within 250 m of the planned battery and 80-330 m from the objective; the global stand-off needs 20 kills
ARTY_REG_S, ARTY_REG_CP_M, ARTY_REG_FRIEND_M = 8.0, 90.0, 35.0   # [D] v59z69 registered fire: one round per 8 s at a human target cell within 90 m of a point we do not hold, no own man within 35 m
ARTY_STANDOFF_M = 300.0       # [D] v53c: battery this far from the objective, toward the own spawners
TURRET_TAU = 0.15             # [D] turret P controller time constant (gunner.py TAU)
# s8t433 APCONWARD / ESCKEEP (USER 2026-12-12, on the half-track of the Wake round: 'Yes, look into it'). FACTS [V bf42brain.log 16:02:56-16:06:06]: M3A1 bot10 (gunner
# bot11, nobody in the back) followed Sherman bot36; the tank, undamaged, drove on at 10 m/s, at 16:03:08 it was more than APC_ESCORT_M 300 away = escort over,
# half way, 86 m from the own point behind it and 421 m from the next point to take; it stood there 3 min (35 samples), 0 rounds fired, until another tank came
# by. SUPPORTBACK (below) never worked for a half-track: it read st['cp'], which only jeeps set. RULES [D]: (switch esckeep) a tank it follows is kept up to
# APC_ESCORT_LOSE_M; (switch apconward) a post with the gun manned, nobody carried, farther than APC_POST_FAR_M from its point (apc objective of now) and no enemy
# known within APC_POST_ENEMY_M for APC_ONWARD_S ends: on to the point with the gun (USER Anzio: 'used along with tanks to spearhead assaults and be fast moving',
# not 'back to the main base'); after a retreat within APC_FLEE_CYC_S: back for men after APC_POST_S as s8t429 meant. 0 / 0 = s8t429 with the lookup repaired
ESCKEEP_ON, APCONWARD_ON = _sw27.flag("esckeep", True), _sw27.flag("apconward", True)
APC_ESCORT_LOSE_M, APC_ESCORT_KEEP_S, APC_ONWARD_S = 600.0, 5.0, 8.0
SUPPORTBACK_ON = _sw27.flag("supportback", True); APC_POST_S, APC_POST_FAR_M, APC_POST_ENEMY_M = 40.0, 150.0, 250.0   # s8t429 (rule in apc_mission, mode support)
# s8t429 MUZZLEY. FACTS [V round 2026-12-12 11:26, ROCKETLAUNCH / ROCKET lines]: the shells of T54, Patton and M551 leave 0.50 m above the gun position the aim is
# solved from (140 / 97 / 23 shots, whatever the elevation), the PT76's 0.05 m. With the same drop (g 13.1-13.6, as the aim has it) 65 of 107 T54 shells and 45 of 74
# Patton shells flew on past the target, 14 and 14 fell short, those near it came in 0.56 / 0.32 m above the aim line; hits 25 % / 23 %, the PT76 42 %. RULE: the launch
# height over the gun position is measured per gun (rounds.py, median of the last 15, from 2 shots on) and the elevation is solved from there
# s8t429 ROOFBOARD. FACT [V round 2026-12-12 11:30-11:46]: an Mi4T spawns on a rooftop pad in Con Thien (1807,1213), 11 m above the street; 19 men one after another ran
# to the wall below it, pressed E ('noentry ... d 11.6 dy 11.5') and gave up; it stood there the whole round. The building map links that roof to the street by stairs.
# RULE [D]: a man for an aircraft standing ROOF_UP_M or more above him and above the ground goes there over the building map (bwalk, the window walk); no way up or a
# failed walk = nobody tries it again for ROOF_REFUSE_S
ROOFBOARD_ON = _sw27.flag("roofboard", True); ROOF_UP_M, ROOF_TMAX_S, ROOF_REFUSE_S = 3.5, 110.0, 600.0
LANEPUSH_ON = _sw27.flag("lanepush", True); ELEVQUIET_ON = _sw27.flag("elevquiet", True)   # s8t434 (rules at LANE_W_M)
LEADLAG_ON = _sw27.flag("leadlag", True)   # s8t434 (rules at LEADLAG_S)
MUZZLEY_ON = _sw27.flag("muzzley", True); MUZZLEY_MIN_N, MUZZLEY_MAX = 2, 2.0
LAUNCH_OFF_DEF, LAUNCH_OFF_MIN_N = 0.55, 3   # v53s: main-gun launch pitch above the gun reading until measured (s7t13 median of 9 = +0.59)
KNOWN_SOL_S, KNOWN_SOL_M = 4.0, 150.0   # [D] v59z31: team-reported soldiers a tank turret turns toward
YSIGN_VOTES, YSTUCK_S = 3, 1.5   # [D] v59z29 main-gun pitch sign: samples in a row to flip / stuck-at-a-limit time that flips it
XSTUCK_DEG, XSTOP_DEG, XSTUCK_DPS = 1.5, 1.5, 1.0   # [D] v59z194 limited-traverse gun yaw (see yaw_m): error that counts / within this of a traverse stop / slower than this = not moving
VEH_AVOID_T, VEH_BRAKE_T, OWN_HALF_W = 2.0, 1.0, 1.5   # [D] v59z35: look-ahead s at speed, brake distance s at speed, own half width m
PLANE_HALF_SPAN_M, VEH_SIZE_DEFAULT = 7.0, 3.0          # [D] v59z35: parked plane radius (wings), other vehicles without footprint data
VLEARN_VEH_M = 8.0   # [D] v59z26: a stuck vehicle learns no wall ahead when another vehicle is this close to that cell (the obstacle is the vehicle)
VEH_BLOCK_R, VEH_AVOID_M, VEH_AVOID_DEG, VEH_STOP_M, VEH_UNJAM_S = 5.0, 12.0, 40.0, 7.0, 2.0   # v53z [D]: route block radius per other vehicle, avoid cone, stop distance, back-off after
VEH_SPACING_M, SPREAD_KEEP_S = 35.0, 10.0   # v53u: goal interval to other friendly vehicles (doctrine: ~50 yd+ between tanks), keep the choice this long
DECK_STALL_S, SHIP_SWIM_CP_M = 60.0, 350.0   # [D] v59z53c: deck wait before going over the side / only with a control point this near
STANDOFF_OFF_S = 8.0          # [D] v59z102: see drive() 'back'
# v59z102 CAPTURE OF OPPORTUNITY (USER Market Garden test 8: 'Do tanks capture points? ... the tanks crossed the smaller bridge and simply drove
# past the allied point instead of capping it'. FACTS [V test 8 log]: the stone-bridge point stayed NEUTRAL until 14:11:22 (7.7 min into the
# round); before that four Axis tanks passed 19-22 m from its flag (radius 25 m) at 5-7 m/s on the way to other goals - bot2 Tiger 14:05:41,
# bot7 PanzerIV 14:07:03 and 14:07:23, bot11 Tiger 14:10:53, bot14 PanzerIV 14:10:59. A tank holds inside a capture radius only when that
# point is its own goal): a tank / tank destroyer / APC / jeep that comes within CAPOPP_M of the capture radius of a capturable point its
# team does not own, with no known enemy within CAPOPP_CLEAR_M of the vehicle, drives into the radius and holds there until the point is its
# team's (at most CAPOPP_S; the same point not again for CAPOPP_COOL_S after a time-out), then goes on [D]
CAPOPP_M, CAPOPP_CLEAR_M, CAPOPP_S, CAPOPP_COOL_S = 60.0, 80.0, 60.0, 90.0
CAPOPP_INF_N, CAPOPP_HP_F, CAPOPP_ARM_M = 3, 0.35, 150.0   # [D] v59z194 (_cap_push_ok): a tank still takes the point past this many non-AT soldiers, at this hp share, no armour this near
CAP_SPREAD_F = 0.6            # [D] v59z53: a vehicle's spread spot on a point to capture stays within this share of the capture radius (USER s8t99)
TANK_OBJ_KEEP_S = 45.0        # [D] v59z53: a tank keeps its objective this long (FACT s8t99: bot39's goal flipped BigBASE <-> midbase every 2-6 s as known-defender counts changed)
# v59z73 (USER Tobruk test s8t142, pic D6: 'This tiger drove up with its gun facing the opposite direction, never turned its gun to engage, and
# died'). FACTS [V s8t142 GATE bot3 Tiger 01:21:54-58]: yaw error -176.6 / +178.1 / +175.0 / +175.9 / +168.4 deg in 4 s - the gun pointed
# backwards and two targets either side of the 180 deg line (71-80 m and 219-224 m) alternated, so the slew command changed sign every tick
# (slew 26 -> 4 -> 15 deg/s of 27.5); before that the tank had no target for 38 s and an idle turret was only levelled, never brought back to
# the front. NOW [D]: beyond SLEW_COMMIT_DEG of error the turret keeps the direction it started in until the error is below it; a turret with
# no target turns to the hull's heading (dead zone IDLE_FWD_DEG). Counters crew_slew_commit / crew_gun_forward; TGTFLIP lines + crew_tgt_pingpong
# record a target taken back within 1 s (926 target switches in 9.4 min - cause not yet known [U]).
SLEW_COMMIT_DEG, IDLE_FWD_DEG = 150.0, 5.0
TGT_GRACE_S, TGT_SEEN_MEM_S = 1.0, 2.0   # [D] v59z74: a target that drops out of the candidates keeps the turret this long; 'seen' memory of the current target
# v59z73 (USER s8t142: 'The Wespe was struggling to find a firing position for its artillery'). FACTS [V s8t142]: 135 VMASK 'launch line
# blocked' in 9.4 min, 36 battery plans; the first battery (human cell (1800,712)) was planned at 01:19:54 and given up at 01:20:25 when the
# gunner's mask check ran at (1779,582), 130 m short of it, ON THE WAY - every masked line moves the battery ARTY_SHIFT_M from where the
# vehicle IS, so it wandered around its own base. NOW [D]: mask checks and shots only IN POSITION - within ARTY_INPOS_M of the battery point
# and slower than 1.5 m/s, or stopped for ARTY_SETTLE_S (a battery point it cannot reach) - crew_arty_enroute
ARTY_INPOS_M, ARTY_SETTLE_S = 15.0, 8.0
ARTY_NEAR_M = 30.0   # [D] v59z75: stuck twice this close to the battery point = fire from here
TGT_KEEP_S, TGT_KEEP_M = 4.0, 40.0   # v53r: keep a target at least this long / unless the new one is this much closer (same class)
ASSAULT_TURRET_MIN, TURRET_REF, FACE_TGT_MIN_DEG = 30.0, 35.0, 25.0   # [D] v59z116: see tank_mission 'A SLOW TURRET FIGHTS FROM THE HALT'
FACE_TGT_DEG = 100.0          # v53r (USER: tanks faced away from what they shot at): halted + no armour threat -> hull front toward the gun target when off by more
# v53p main-gun gate (USER 2026-11-01: tanks miss a lot) [D]: hit window = target half-width / half-length; gun steady; short halt to fire
# v59z98 SHELL AT A HIDDEN SOLDIER'S COVER (USER test 5, see brainlib/blast.py for the facts): a tank / tank destroyer whose soldier target
# went out of sight BLAST_SEEN_S ago or less fires the main gun at his known position when (1) the gun's blast radius R is known - game data,
# or measured by blast.py - and at least BLAST_MIN_R, (2) he is max(BLAST_MIN_M, R + 10) .. BLAST_MAX_M away, (3) no own soldier stands
# within R + BLAST_FRIEND_M of him, (4) a ray from the gun toward him (every BLAST_RAY_S) is stopped no more than BLAST_REACH x R short of
# him - the wall / bank / house the round will burst on is within reach of the blast. At most BLAST_MAX_N rounds until he is seen again [D]
BLAST_ON = True
BLAST_SEED_R = 10.0   # v59z99 (USER 2026-11-14: Tiger / Sherman shells 'kill within the blast radius, so 10 meters or so'): the radius of a tank / tank destroyer main gun whose data has none, until blast.py has measured it
BLAST_MIN_R, BLAST_MIN_M, BLAST_MAX_M, BLAST_SEEN_S, BLAST_FRIEND_M, BLAST_REACH, BLAST_RAY_S, BLAST_MAX_N, BLAST_OK_S = 2.0, 30.0, 220.0, 8.0, 5.0, 0.7, 0.7, 3, 1.5
SPLASH_FRAC = 0.3   # [D] v59z31: a shell landing within 0.3 x its splash radius counts against soldiers
MAIN_HALF_W_ARM, MAIN_HALF_W_INF, MAIN_RANGE_TOL = 1.2, 0.6, 6.0   # m: tank half-width, soldier, range error allowed (hull ~6 m long + a short round still hits the front)
MAIN_MIN_TOL, MAIN_STEADY_DPS, MAIN_STEADY_N = 0.2, 5.0, 2        # deg floor, max gun slew deg/s at the shot, consecutive fine+steady ticks
GATE_LOG_N, GATE_SEAT_N = 2000, 40   # [D] v59z194 GATE diagnostic lines per brain run / per crew seat (was 400 per run)
OWN_MOTION_LEAD, MAIN_HALT_WAIT_S = True, 1.5   # v59z79 [D]; v59z129: 3.0 -> 1.5 (stop-and-go, see WAIT_CREW_NEAR_M)
HALT_INF_M, CAS_INF_M, CAS_INF_DEG, ORD_INF_M = 120.0, 80.0, 25.0, 120.0   # [D] v59z215: soldiers farther than this do not stop a driving tank / turn its hull / set its order aside
HALT_MIN_M, HALT_EY_DEG, CAS_HALT_S, HALT_COOL_S = 25.0, 8.0, 3.0, 1.0   # [D] v59z180: short halt for any seen target (turret); a casemate halts to turn its hull
MAIN_HALT_MIN_M = 100.0       # [D] v59z129: the short halt for a main-gun shot only at armour farther than this (closer: fire on the move, like the player)
WAIT_CREW_NEAR_M = 15.0       # [D] v59z129: a crew wait holds only while a boarding teammate is this close
# v59z214 CASEMATE DUEL (USER 2026-11-30 Anzio: 'The AI stug is still very poor against enemy armor and does not fire enough but rather moves
# constantly'). FACTS [V bf42brain.log 00:26-00:34, bot37's StuG, 4.6 min in two lives]: 69 GATE rows (main gun ready, target SEEN): the gun inside
# both tolerances 0x, |yaw error| median 28.5 deg, moving > 1 m/s in 40; 2 main-gun shots (M3Grants 44, M11-39s 17). Duel 1, 00:27:45-00:28:16:
# a Grant SEEN 59-77 m away, front 'ey' +70..+113 deg for 12 s - fire_halt faced it 3 s (CAS_HALT_S), then 'why follow src cover' drove to a hull-down
# spot 24 m aside, turning the gun off it, VSWARM 45 m away, VSTANDOFF back-offs; the Grant fired every 2.7 s, 8 hits, 100 -> 4 %. Duel 2,
# 00:31:58-00:32:47: 'face' until 00:32:06 with ey +2.8 / +6 / +9 against the gun's 8 deg (the hull stops turning inside 15 deg, the gun cannot reach),
# then 'held:cmd' turned it 90 deg away, then 'halt' ctl 0/0 at ey -65 for 8 s (FACE_MAX_S spent, FACE_RETRY_S), dead 00:32:47. M3GMC (+-10 deg) 51
# GATE rows, 0 in both tolerances. RULE [D]: a driver gun of at most CAS_HALF_MAX deg traverse each side with enemy armour (not a jeep) SEEN in the last
# CAS_HOLD_S within CAS_DUEL_M (a tank, as the M3Grant +-16 deg: CAS_TANK_M; a tank destroyer: also armour only known within CAS_KNOWN_M, at most CAS_KNOWN_S in CAS_KNOWN_OFF_S, the hull must turn
# to see it) DUELS: brakes, turns the hull until the target is within half the traverse (at least CAS_FACE_MIN deg) and holds still; no cover / swarm /
# elevation / order goals; a back-off from AT soldiers only straight back and only while the gun reloads; no turn in CAS_TURN_S s -> the other gear; a
# duel of CAS_MAX_S without a shot is dropped for CAS_OFF_S. A tank destroyer that lost its target keeps facing that way CAS_WATCH_S.
CAS_ON, CAS_HALF_MAX, CAS_DUEL_M, CAS_TANK_M, CAS_HOLD_S, CAS_FACE_MIN, CAS_BRAKE_V = True, 20.0, 250.0, 150.0, 4.0, 2.0, 3.0
CAS_KNOWN_M, CAS_KNOWN_S, CAS_KNOWN_OFF_S, CAS_TURN_S, CAS_TURN_DEG, CAS_MAX_S, CAS_OFF_S, CAS_WATCH_S = 150.0, 8.0, 20.0, 1.5, 4.0, 25.0, 10.0, 6.0
CAS_SKIP_VT = ("VTScoutCar",)
TANK_MAIN_M, CAPOPP_TD_EST = 150.0, 3.0   # [D] v59z214: metres the commander's main effort counts nearer for a tank; a tank destroyer takes no passing point the commander believes held by this many
CAS_BRIDGE_M = 3.0   # [D] v59z214: the hull this far above the terrain under it stands on a bridge / deck - the terrain says nothing about its tilt
TILT_PROBE_M, TILT_OFF_MAX = 4.0, 6.0   # [D] v59z122: terrain probe for the hull's tilt toward a target; larger hull-vs-terrain gaps = not resting on the terrain
DRIVESUM_S = 60.0
PLAN_SHORT_M = 25.0   # [D] v59z215: see plan_step
REPLAN_FRAC = 0.1   # [D] v59z121: a far drive goal is re-planned only when it moved this share of the distance to it
GOAL_COMMIT, GOAL_COMMIT_S, GOAL_SAME_M, GOAL_SAME_DEG, GOAL_REACH_M = True, 15.0, 20.0, 40.0, 8.0   # v59z79 [D] (crew._goal_commit); v59z118: 8 -> 15 s
GOAL_URGENT = ("cover", "repair")   # [D] v59z118: goal sources that pass the commitment at once (hull-down from a threat, the repair pad); so do orders (cmd: other than tankfm / tanksolo)
GOAL_FLIP_S, GOAL_FLIP_LOG = 45.0, 80   # v59z118: GOALFLIP = back to a goal left less than this ago (log line limit)
FLIP_GUARD_S = 10.0   # [D] v59z181: no return to a goal left less than this ago while the held one is younger than this (_goal_commit FLIP GUARD)
# s8t342 FLIP GUARD WHILE STUCK (USER 2026-12-05 Broodseinde quick test: 'the Mark IV is struggling to navigate'). FACTS [V bf42brain.log 12:38-12:46]: 23
# GOALFLIP lines, every one breakout <-> cmd:cmd; Mark4 bot12 at (720-723,787-798) flipped (918,974) [breakout] <-> (1154,832) [cmd:cmd] 7 times in 37 s,
# 10-24 s after leaving each, between VSTUCK 'backing off, cell ahead blocked' #2 / #3 there; Mark4 bot7 the same at (725,795) 12:44:49-12:45:06; PomPom bot4
# 10 flips at (610-647,753-770) beside its VSTUCK #1-#6. The 10 s guard let every flip through (orders are urgent), and each new goal is a new route plan from
# a hull that is backing off a blocked cell. NOW [D]: within FLIP_STUCK_S of a VSTUCK the guard spans FLIP_STUCK_S (one return per 40 s while stuck), urgent
# or not; the repair pad excepted. Switch flipstuck
FLIP_STUCK_S = 40.0
try: FLIPSTUCK_ON = _sw41.flag("flipstuck", True)
except Exception: FLIPSTUCK_ON = True
# s8t367 FLIPBRG (USER 2026-12-08: 'Fix those two' - the Wake 23:49 round's 32 GOALFLIP lines). FACTS [V bf42brain.log, scratchpad workflow
# goalflip analysis]: bot9 Sherman standoff (1068,823) <-> seek (1217,800) 10 flips 23:55:06-23:55:35 (the crew target's 'seen' flag on a soldier
# beyond ORD_INF_M blocks seek -> standoff; 'known' the next tick -> seek); bot24 Chi-ha breakout <-> seek 7 flips 00:00:55-00:01:34 (back_until
# from mine steer / unstick skips the breakout branch); bot54 Chi-ha close <-> cmd:tankfm 8 flips 00:03:17-00:04:31 (seen / known again). Each pair
# lay within GOAL_SAME_DEG of each other from the hull (19-38 deg), so _goal_commit passed the swap at once AND kept the held goal's commit time
# (st['gc'] = (goal, c[2])) - the FLIP GUARD read the held goal as old ('back to (1068,823) 5 s after leaving it') and let every return through;
# routes differed (bot9 west via (1246,750) vs east via (1346,726)). RULE [D] (switch flipbrg): a same-bearing swap to a goal more than GOAL_SAME_M
# away from ANOTHER source stamps st['gc_sw'] = now; the FLIP GUARD measures the held goal's age from max(commit time, that swap). Same-source moves
# (a sought soldier walking) stamp nothing; GOAL_COMMIT / GOALROUTE timing keeps c[2]; the guard's exits (repair pad, goal_bad, reached goal) stay.
# 0 = as before
try: FLIPBRG_ON = _sw41.flag("flipbrg", True)
except Exception: FLIPBRG_ON = True
TANKFM_GOAL_S = 30.0   # [D] v59z118: a tank-with-squad goal counts this long without a refresh (tactics refreshes it every 20 s while the pairing lives)
# v59z141 DELIBERATE TANK MOVES (USER 2026-11-20 FH Fall Weiss quick test: 'two axis Tank bots ... idling and driving in small circles, facing random
# directions ... on the road. ... the AI tanks should be moving in a similar fashion i.e. quick, deliberate'). FACTS [V bf42brain.log VDRV bot56
# 20:15:07-20:16:02, 5 s samples]: goal cmd:cmd (218,526) west -> seek (614,407) -> cmd:cmd (234,518) -> held -> cmd:tankfm (889,481) east (rev_turn
# -1/-1.00) -> seek (600,234) -> seek (711,330) -> cmd:tankfm (893,527); 'CMD t1 ARMOUR to sq2 ... PanzerII 566 m away' (an order life of
# CMD_GOAL_S 90 s = 170 s of driving at the measured 3.3 m/s: it ran out on the way, tactics' pairing then wrote the opposite goal 222-298 m away);
# the seek goal followed the NEAREST known soldier (three soldiers, three directions in 10 s); round: 46 GOALFLIP, 572 route plans in 8.1 min.
# Rules [D]: (1) an order ('cmd' / 'player') lives CMD_GOAL_S + its distance when first seen / CMD_TRIP_MPS (crew.order_live, also read by tactics);
# (2) while an order or a squad pairing is live, seek only soldiers within SEEK_ORDER_M or within SEEK_AHEAD_DEG of the bearing to that goal, and
# keep the soldier sought for SEEK_KEEP_S while he is still known (unless another is under half the distance); (3) a goal more than GOAL_REV_DEG
# off the held goal's bearing (= turning round) is held GOAL_REV_S, not GOAL_COMMIT_S, while the tank drives (GOAL_REV_SPD), unless urgent (cover, repair, orders)
CMD_TRIP_MPS, SEEK_ORDER_M, SEEK_AHEAD_DEG, SEEK_KEEP_S, GOAL_REV_DEG, GOAL_REV_S = 3.0, 60.0, 45.0, 20.0, 90.0, 30.0
GOAL_REV_SPD = 2.0   # [D] v59z141 (3) applies only at this speed or more (sim bridge_cross: a tank stuck at the lane mouth held a goal behind it 30 s, 1 of 3 runs passed)
WATER_HOLD_S, WATER_HOLD_M, WATER_BACK_S, WATER_BAD_N, WATER_BAD_M = 4.0, 3.0, 2.5, 3, 30.0   # [D] v59z118: see Crew.water_hold
DEF_OBJ_KEEP_S, DEF_OBJ_MORE = 30.0, 2   # [D] v59z118: see Crew.objective (the own point a vehicle defends)
MAIN_HALT_SPD, MAIN_HALT_S, MAIN_FALLBACK_S = 1.5, 1.5, 2.5        # m/s above which a ready gun stops the tank, halt length, old-gate fallback
RAY_OFF = 3.5                 # [D] crew vision rays start this far out along the ray (outside the hull) [U whether needed]
SEEN_S = 0.8                  # [D] fire only at what this bot saw within this
GUN_AIM_DY = 0.0              # [D from V data] v59z129: tank guns / coax aim at a soldier's position point (gunner.GUN_AIM_DY: hit odds by height)
VEH_SEEN_S = 2.0              # [D] v59z129: a VEHICLE counts as seen this long after the crew's last clear ray (positions come from the game, not the eye)
TEAM_MEM_S = 12.0             # [D] team memory age used for missions
GM_DEFAULT = 1.0              # [U] projectile gravityModifier when the template sets none (rounds.py ROCKET lines measure the drop)

BO_STOP_HOLD_S = 8.0   # [D] v59z130: see the breakout goal (hysteresis of the armour stop)
# s8t365 BOWET / DEFHOLD (USER 2026-12-07 Wake test: 'fix the six now' - tank goal flips). FACTS [V logs/bf42brain_20261207_221658_prev.log.gz]: 33
# GOALFLIP lines, bot10 Sherman 11, bot42 Chi-ha 10, bot2 Sherman 8; pairs breakout <-> standoff 6, objective <-> standoff 4 (+ breakout <-> objective on
# the same point). bot10 22:00:06-22:01:24 drove the east shore road (1340-1393, 656-1017), 350-400 m from its objective (1018,834) and far beyond
# BREAKOUT_M + BO_HYST_M from home: breakout() stayed on only while near_water() saw a wet cell within BEACH_M 60 m, which the road came in and out of
# (cache 2 s) -> breakout (1018,834) <-> standoff (1067,821) every 1-30 s; with breakout off, 'defended' (a known enemy within 80 m of the point)
# came and went with the enemy list -> standoff <-> objective. RULE [D] (switch bowet): a running breakout beyond the radius holds BO_WET_HOLD_S after
# the last near-water reading; (switch defhold): an objective seen defended stays defended (the last defender list) DEF_HOLD_S after the last
# known defender. 0 = as before.
BOWET_ON = _sw27.flag("bowet", True)
DEFHOLD_ON = _sw27.flag("defhold", True)
BO_WET_HOLD_S, DEF_HOLD_S = 20.0, 12.0
# s8t365 WETREJOIN (USER 2026-12-07 Wake test: 'fix the six now' - swimmers 60+ s). FACTS [V logs/bf42brain_20261207_221658_prev.log.gz 21:55:36-21:58:33
# bot60 t2 -> ALLIES_north_village; Wake nav offline (scratchpad t363 navq.py)]: his dry walking route ran along the lagoon bank - (1309.5,871.2) metric 5268
# -> (1293.0,879.9) dry, metric 5148 - and he slid 7 m off it into deep water (1293.9,886.8) (water, metric 65535); there swim_wet saw no dry route
# (his own cell is wet) and a 316 m straight-line crossing -> 'to land, waits for a ride' 27 m BACK south (1284,862), 'exit stalled' there, other exits
# 19-52 m off, back on the route, slid in again: 6 SWIM plans, CENSUS 'swim 75 s'. (bot8 / bot24 / bot52 60+ s were real swims: a 55 s HAZARD exit,
# a Corsair bail 410 m out, a squad travel.) RULE [D] (switch wetrejoin): a swimmer swim_wet would send to the nearest land is sent instead to the dry
# open cell within WET_REJOIN_M that continues his dry walk best (metric field + swim), not within 3 m of a stalled exit; after WET_REJOIN_N such
# slips within WET_REJOIN_AREA_M in WET_REJOIN_WIN_S -> the old ride wait. 0 = as before.
WETREJOIN_ON = _sw27.flag("wetrejoin", True)
# s8t365 SHIPYSIGN (USER 2026-12-07 Wake test: 'fix the six now' - Hatsuzuki gun pitch sign flips). FACTS [V logs/bf42brain_20261207_221658_prev.log.gz
# 21:53:33-21:59:48]: 40+ 'GUNSIGN bot0 Hatsuzuki: gun pitch not moving for 1.5 s at -53 / +11..+19 deg error - pitch input sign now -1', every one
# back to -1 (votes had made it +1 in between); [V vehicles_bf1942.json] the main gun's pitch is -60..+4 (up 60, down 4), so the errors are the gun
# held at its up / down stop by a wrong sign; the ship's gun has no live mount reading (gp_live never set), so the learner reads the WORLD elevation,
# which the rolling / pitching hull moves - votes for either sign (the v59z159 tank problem on a ship) - and the stop check (gp_live only) never
# applies. v51c FACT: lookY + = gun down on every gun type seen. RULE [D] (switch shipysign): a ship's turret gun without a live mount pitch reading
# keeps pitch sign -1 (no votes, no stuck flips; the rate is still learned). 0 = as before.
SHIPYSIGN_ON = _sw27.flag("shipysign", True)
SHIPYSIGN2_ON = _sw27.flag("shipysign2", True)   # s8t367: ships keep -1 with a live mount pitch reading too (facts at the turret learner)
# s8t367 SHIPFLIP (USER 2026-12-08 "do the still open fixes"). FACT [V code]: SHIPYSIGN / SHIPYSIGN2 pin a ship gun at -1 with no stuck flip, so a ship
# gun that really needs +1 (none seen yet; v51c: lookY + = gun down on every gun type seen) could never aim. RULE [D] (switch shipflip): a ship gun
# with a LIVE mount pitch reading (gp_live), pushed (|lookY| >= 0.5) more than 2 deg off, NOT at the stop it is pushed toward and not moving for
# YSTUCK_S, flips its ship sign (s['yship'], kept by the reset); the flip to +1 at most SHIPFLIP_MAX times per gun (then -1 stays, crew_ysign_ship_ban);
# no votes on ships (the Hatsuzuki case). 0 = as before (always -1)
SHIPFLIP_ON = _sw27.flag("shipflip", True)
SHIPFLIP_MAX = 2
WET_REJOIN_M, WET_REJOIN_N, WET_REJOIN_AREA_M, WET_REJOIN_WIN_S = 16.0, 3, 30.0, 120.0   # review: 16 m - at bot60's spot the first non-swim cell is 12.6-14 m east (the route crosses 0.4-1.4 m deep wet cells)
WET_REJOIN_WADE_M = 0.15   # [D] review s8t365: a wet (under the water level) cell counts only when its ground lies this far above the swim line (nav SWIM_Y_M); no deck / learned stall cells
# s8t368 APCHITMOVE (USER 2026-12-08 Wake quick test: a lone M3A1 driver did not react to Japanese infantry or the player shooting it). FACTS [V bf42brain.log
# bot62 01:36:02-01:37:26 + code]: hull 81.8 -> 36.9 (CREWHIT Chi-ha, VFIRE bot33/52/14), no passenger, no gunner (the Browning is seat 1 = key 2); apc_mission
# forced under_fire False with no passengers ('if not pas'), hull damage only unloads, apc_threat knows only armour / AT guns, and the flee wait held it in
# the open facing the tank (apc_flee_wait 5 -> 215, 01:37:03-01:37:23), then LANEHOLD at speed 0. RULE [D] (switch apchitmove): a driver alone in an APC
# (no passenger, no gunner aboard, on land) whose hull lost hp within APC_HIT_S or who was hit within 2 s - or, standing (< APC_HITMOVE_STILL_V), shot at
# (pax_under_fire: an enemy gunner on it, shots toward him) - swaps to the gun when soloswap allows it (could_swap; its want_gun runs later in the tick),
# else drives for APC_HITMOVE_S: to a spot hidden from the shooter (cover_goal 'full'), else a 40-60 m jink at 60-120 deg off the shooter's bearing (open,
# dry, straight-line reachable, not in a narrow lane); the flee-wait halt and the rest of the mission wait meanwhile; it never holds in a lane mouth.
# 'VHIT' lines. Review: a human aboard ('H' / pcrew) = not alone; a lone driver hit (or in a hit move) takes no passing point (crew_capopp_hit_skip). 0 = as before.
APC_HITMOVE_ON = _sw27.flag("apchitmove", True)
APC_HITMOVE_S, APC_HITMOVE_STILL_V, APC_HITMOVE_ARRIVE_M = 8.0, 2.0, 6.0
APC_JINK_OFFS, APC_JINK_DISTS, APC_SHOOTER_M = (100.0, 120.0, 80.0, 60.0), (50.0, 40.0, 60.0), 300.0
# s8t369 APCHITWHY (USER 2026-12-08 Wake test 13:34). FACTS [V counters]: apc_hitmove_none = 151 ticks with neither a cover spot nor a jink point found,
# no line said why, and the lone driver under fire stayed on his mission. RULE [D] (switch apchitwhy): a capped VHITNONE line counts why each jink point
# failed (closed / learned, wet, narrow lane, line not clear), then a fallback straight away from the shooter (180 deg +- APC_AWAY_OFFS, APC_AWAY_DISTS m;
# open, dry, 1 m line clear - no lane / width test; no shooter: straight on along the hull); counters apc_hitmove_away / apc_hitmove_away_none. 0 = as before.
APC_HITWHY_ON = _sw27.flag("apchitwhy", True)
APC_AWAY_OFFS, APC_AWAY_DISTS = (0.0, 20.0, 40.0), (30.0, 20.0, 12.0)
# s8t369 CREWGAP (USER 2026-12-08 Wake test 13:34). FACTS [V bf42brain.log 13:39:34 + DLL BF42AI.log RELINKSEAT]: the M3A1 gunner bot21's B row vanished
# while he sat (VANISH bot21, no death); gun_tick dropped him ('dismounted / gone'), 'VGUN M3A1: gun seat empty - passenger bot21 moves to the gun' (his
# missing row read as a passenger - seat_role of an empty row), SOLOSWAP bot14 'alone' pressed key 2 into his seat; bot11 13:37:25 the same 2 s before his
# death. RULE [D] (switch crewgap): every seated brain row is remembered (rowmem: time, vehicle root, seat role); a crew man whose row is missing now and
# was seen seated in that vehicle at most CREWGAP_S ago keeps that seat role - gun_tick keeps his gunner state, the gun-seat-empty swap counts him as the
# gunner and never picks a man with no row, soloswap.alone() counts him aboard (gap_mates). 0 = as before.
CREWGAP_ON = _sw27.flag("crewgap", True)
CREWGAP_S = 5.0
# s8t368 APCFLEEROUTE (same test). FACTS [V bf42brain.log]: 'VFLEE M3A1: Chi-ha (VTLightTank) 232 m away - retreat to (655,1080)' 01:34:59 = 571 m off;
# 'VLOOP bot62 ... next point (655,1080), 1 points' 01:35:21 / 01:35:45, VSTUCK 01:35:12 / 01:36:50, EDGE 'a slope into water' - the refuge had no route
# (a 1-point straight line) and the half-track bumped in one spot for two minutes. RULE [D] (switch apcfleeroute): a retreat goal more than
# APC_FLEE_ROUTE_M away, or one whose route stayed at 1 point after 2 stucks / loops, is replaced by the nearest refuge within APC_FLEE_ROUTE_M with a
# route (its open cell in the vehicle's part of the vehicle map, not a goal found unreachable), else a spot hidden from the threat (cover_goal 'full');
# the replaced goal stays set aside APC_FLEE_BAD_S. 0 = as before.
APC_FLEE_ROUTE_ON = _sw27.flag("apcfleeroute", True)
APC_FLEE_ROUTE_M, APC_FLEE_BAD_S = 300.0, 120.0
# s8t428 (USER 2026-12-12 quick Hastings test: 'These two APC's froze whilst an enemy tank stared at them. Only until after I said bail out, did the US
# soldiers jump out and then try to engage the tank'; 'The T54 also didn't shoot at them'). FACTS [V replay_20261212-010825 + bf42brain.log 01:11:47-01:13:04]:
# both M113s had fled a T34-85 at (1806,1234) to cover spots (1752,1135) / (1746,1138); _flee_route keeps such a replacement refuge APC_FLEE_BAD_S whatever
# the threat is (apc_flee_alt_keep 3221) - the T54 (bot1) drove up to 12-17 m and both APCs 'fled' to the spot they stood on for 45 s ('path None ctl
# +0/+0.00'), their gunners (MGs: no damage to a tank) fired 0 rounds and nobody got out; the player's first BAIL OUT (01:11:56, two APCs side by side) had
# put 11 men out, 2 s later the two crews sat in EACH OTHER'S APC ('bailed' is kept per man and vehicle). The T54 took the M113's roof gunner (soldier 6,
# 17 m, rank 'soldier at the hull') before the M113 itself: 0 cannon shells, and its coax, the trigger held 27 s, overheated (Coaxial_PK heatAddWhenFire
# 0.05, 12 /s, coolDownPerSec 0.3: 26 rounds, then one round every ~8 s); VCLOSEFLEE backed away from the man in the APC. RULES [D]:
# APCCLOSE: (1) a replacement refuge is dropped when it lies within APC_REF_MIN_M of the tank, when it would bring the APC nearer to it, or (a cover spot)
# when the tank moved APC_REF_MOVE_M since it was chosen; a new cover spot nearer than APC_REF_MIN_M to the tank does not count; with none the APC drives
# to its far refuge; (2) men with an anti-tank weapon get out when the tank is within AT_CLOSE_M and the APC is slower than APC_OUT_V; (3) an APC that has
# stood APC_CORNER_S with the tank within APC_CLOSE_M is left by everyone; (4) an APC / jeep with a crewed enemy tank within APC_REBOARD_M is not boarded;
# (5) the player's BAIL OUT over several vehicles keeps its men out of all of them (cmdsupport). Switch apcclose.
# CREWVEH: a man seated in an enemy land vehicle our main gun hurts is no soldier target - his vehicle is (seen when he is); a soldier in a vehicle makes no
# tank back away; an armour target below the gun's reach is aimed at higher on its hull (CREWVEH_HI_M, within CREWVEH_HI_D). Switch crewveh.
# COAXHEAT: the trigger is let go at COAX_HEAT_STOP of the modelled heat until COAX_HEAT_GO (gunner.py's values; heat data: tools/vehcrew.heat_of, in
# vehicles_<mod>.json; vehicle gun seats use it too). Switch coaxheat.
APCCLOSE_ON = _sw27.flag("apcclose", True); CREWVEH_ON = _sw27.flag("crewveh", True); COAXHEAT_ON = _sw27.flag("coaxheat", True)
APC_CLOSE_M, APC_REF_MIN_M, APC_REF_MOVE_M, APC_OUT_V, APC_CORNER_S, APC_REBOARD_M = 45.0, 70.0, 25.0, 3.0, 4.0, 80.0   # [D]
APC_REF_FAR_S = 6.0   # [D] no new search for a near refuge this long after none was found
CREWVEH_HI_M, CREWVEH_HI_D = 0.8, 40.0   # [D]
COAX_HEAT_STOP, COAX_HEAT_GO = 0.80, 0.35   # [D] as gunner.HEAT_STOP / HEAT_GO
TANK_VTS = ("VTLightTank", "VTHeavyTank", "VTTankHunter")
# s8t428 ARTYROAD. FACTS [V bf42brain.log 01:12:02-01:12:46]: the M109 halted as 'battery here' at (1194,571), 15 m short of its battery (1187,587) - both in the
# 10 m wide way between blocked ground that is the only link north; an M35 and an M113 stood 40 s behind it (VJAM 'M109 in the way' 6 x). RULE [D]: a
# battery point 'in the way' - a road within BAT_ROAD_M, or open ground less than BAT_PASS_M wide between two sides - moves to the nearest open spot
# within 45 m that is not; a gun that would fire from such a place drives on to a clear one first (once per battery, BAT_ROAD_S at most). None = as
# before. Switch artyroad.
ARTYROAD_ON = _sw27.flag("artyroad", True); BAT_ROAD_M, BAT_ROAD_S, BAT_PASS_M = 5.0, 15.0, 14.0
# s8t368 JOBPLACE (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log]: 01:33:23 'SPAWNSEL bot2 t1 dead -> plane Zero as driver', 01:33:34 'SPAWNFIX
# bot2 ... off the deck graph' (placed), 01:33:35 'SPAWNJOB bot2 plane Zero as driver not taken: bot on Shokaku, vehicle on Shokaku, 3 m' and the same
# second 'BOARD bot2 -> Daihatsu ... 67 m'; bot58 01:35:35-36 the same; spawnjob_nogo_plane 6 vs spawnjob_take_plane 3. [V code] _spawn_job_pick is
# one-shot: the craft_entry test ran from the not-yet-placed spot. RULE [D] (switch jobplace): a plane / craft job on the man's own ship within
# SPAWN_JOB_NEAR_M whose seat test fails while his SPAWNFIX place is pending or within JOB_PLACE_S after its result is kept and tried again on the
# next board check (counter spawnjob_retry_place); review: that board check boards nothing else (counter spawnjob_wait_board). 0 = as before.
JOBPLACE_ON = _sw27.flag("jobplace", True)
JOB_PLACE_S = 3.0
from . import spawnsel as _ss   # s8t368 EXITALIVE (rule at spawnsel.EXIT_ALIVE_ON): its switch / EXIT_JOB_S
# s8t368 YSIGNBOTH (same test). FACTS [V bf42brain.log]: bot36 Sherman 01:37:02-01:37:28 'GUNSIGN ... gun pitch not moving for 1.5 s at -2.4 deg error -
# pitch input sign now +1/-1' 18 times in 26 s; bot0 Hatsuzuki 01:34:55 sign +1, 01:34:57 back to -1 at mount el -4.0 (the down stop), again 01:35:35/37
# (crew_ysign_ship_stuck 4). [V code] the land branch flips on every YSTUCK_S with no limit. RULE [D] (switch ysignboth): after YSIGN_BOTH_N stuck flips
# in a row with no movement either way (both signs failed) the gun keeps the last sign that moved it (last voted / ship sign, else -1) for YSIGN_HOLD_S
# - a stop or a dead input, not the sign (counter crew_ysign_bothstuck); on a ship the SHIPFLIP trial is not repeated after both failed. 0 = as before.
YSIGNBOTH_ON = _sw27.flag("ysignboth", True)
YSIGN_BOTH_N, YSIGN_HOLD_S = 2, 20.0
# s8t369 YSIGNALT (USER 2026-12-08 Wake test 13:34 "fix all"). FACTS [V bf42brain.log GUNSIGN bot43 Sherman 'pitch input sign now +1' at 13:54:06 /
# :16 / :31; crew_ysign_bothstuck 0]: [V code] between two stuck flips the vote flip (YSIGN_VOTES samples, logs nothing) set the sign back to -1, and
# the movement that made the votes also zeroed the both-stuck count (ystkn) - so ysignboth never fired. RULE [D] (switch ysignalt): a vote flip that
# undoes a stuck flip within YSIGN_ALT_S (back to the sign the stuck flip left) is an alternation: the voted sign (the one the gun's movement shows)
# is kept and held YSIGN_HOLD_S x the alternations so far (at most YSIGN_ALT_MAX_S) - no stuck flip while held (crew_ysign_alt); every vote flip is
# logged (GUNSIGN '... vote flip', capped YSIGN_ALT_LOG_N a round). 0 = as before
YSIGNALT_ON = _sw27.flag("ysignalt", True)
YSIGN_ALT_S, YSIGN_ALT_MAX_S, YSIGN_ALT_LOG_N = 15.0, 120.0, 40

class Crew:
    def __init__(self, ctx, veh, perc, hits, nav, cps, items, mover, here, level):
        self.ctx, self.veh, self.perc, self.hits, self.nav, self.cps, self.items, self.mover = ctx, veh, perc, hits, nav, cps, items, mover
        self.vdata = (veh.data or {}).get("vehicles") or {}
        fa_ = self._fp_alias()   # s8t331
        if fa_:
            ctx.log("FPALIAS footprint from the same vehicle under another name: " + ", ".join(fa_))
            hz_ = getattr(ctx, "hazards", None)   # review s8t331: built before the crew (bf42brain), it keeps its own copy of the footprints
            if hz_ is not None and isinstance(getattr(hz_, "fp", None), dict):
                for a_ in fa_:
                    n_ = a_.split(" <- ")[0]; hz_.fp[n_] = tuple(self.vdata[n_]["footprint"])
        self._gc = {}   # v59z114: gun_carrier cache by vehicle name
        md = veh.mapd or {}
        self.spawns = [s for s in (md.get("vehicle_spawns") or []) + (md.get("vehicle_spawns_conquest") or []) if s.get("pos")]
        self.repair = md.get("repair_points") or [dict(pos=p["pos"], radius=p["radius"], object=p.get("object")) for p in (md.get("supply_points") or []) if p.get("kind") == "vrepair"]   # v53w: supplymap fallback
        self.routes = md.get("tank_routes") or []
        # v59z69 (USER 'Lets do 1-6' - 2 artillery): human battery cells / target cells of this level (replay_learned.json 'arty') and the human
        # artillery kill range of all replays (replay_global.json) as the battery stand-off of every level
        self.hbat = {1: [], 2: []}; self.htgt = {1: [], 2: []}; self.arty_standoff = ARTY_STANDOFF_M
        try:
            from .learnstore import replay_learned, replay_global, median
            ar_ = replay_learned(os.path.join(here, "Maps", level), "arty")
            for key, e in (ar_.get("bat") or {}).items():
                tq, xq, zq = (float(q) for q in key.split(","))
                if int(tq) in self.hbat and e[0] >= ARTY_HB_MIN:   # v59z75: the mean firing position when the file has it (was always the 16 m cell's centre)
                    self.hbat[int(tq)].append((e[2] / e[4], e[3] / e[4], e[0]) if (len(e) >= 5 and e[4] > 0) else (xq + 8.0, zq + 8.0, e[0]))
            for key, n_ in (ar_.get("tgt") or {}).items():
                tq, xq, zq = (float(q) for q in key.split(","))
                if int(tq) in self.htgt: self.htgt[int(tq)].append((xq + 10.0, zq + 10.0, n_))
            km_ = replay_global(here, "arty_kill_m")
            if len(km_) >= ARTY_GLOBAL_MIN_N: self.arty_standoff = max(120.0, min(ARTY_STANDOFF_M, float(median(km_))))
            if any(self.hbat.values()) or any(self.htgt.values()) or self.arty_standoff != ARTY_STANDOFF_M:
                ctx.log(f"ARTYLEARN battery cells {[len(self.hbat[q]) for q in (1, 2)]}, target cells {[len(self.htgt[q]) for q in (1, 2)]} (replay_learned.json); stand-off {self.arty_standoff:.0f} m ({len(km_)} human artillery kills)")
        except Exception as e_: ctx.log(f"ARTYLEARN load failed {e_!r}")
        try: self.vn = VNav(os.path.join(here, "Maps", level, "vnav.bin"))
        except (OSError, ValueError) as e: self.vn = None; ctx.log(f"CREW no vnav.bin for {level} ({e!r}) - straight-line driving only")
        if self.vn is not None and getattr(self.vn, "wall", None) is not None:   # s8t422 FINEWALL
            ctx.log(f"CREW FINEWALL {getattr(self.vn, 'wall_n', 0)} steps closed (blocked across a tank's width on the 1 m map), {max(self.vn.wpart) if self.vn.wpart else 0} wall parts")
        self.learn_path = os.path.join(here, "Maps", level, "vnav_learned.json")
        if self.vn:   # v54c: cells learned blocked in earlier rounds
            n_ = self.vn.load_learned(self.learn_path); ctx.stats["vlearn_prior"] = n_
            ctx.log(f"VLEARN {n_} vehicle cells costlier from earlier rounds, {getattr(self.vn, 'walled', 0)} of them walls (stuck >= {_vnav_mod.LEARN_WALL_N} and >= {_vnav_mod.LEARN_WALL_K} x drive-throughs), "
                    f"{getattr(self.vn, 'wall_cut_kept', 0)} kept open as passages ({self.learn_path})"); ctx.stats["vlearn_walled"] = getattr(self.vn, "walled", 0)
            try:   # v59z57: the player's driven routes (humanrec.py)
                hd_, op_ = self.vn.load_human_drive(os.path.join(here, "Maps", level, "human_drive.json"))
                if hd_ or op_: ctx.log(f"HUMANDRIVE {hd_} vehicle cells on routes a human drove (cheaper), {op_} blocked cells opened, {getattr(self.vn, 'rim_skip', 0)} beside a deck kept blocked, opened cells cost more ({getattr(self.vn, 'once_n', 0)} sampled in one round only: most), {getattr(self.vn, 'corner_n', 0)} diagonal corners opened (v59z149), {getattr(self.vn, 'stuck_closed', 0)} kept blocked after stuck events")
            except Exception as e_: ctx.log(f"HUMANDRIVE load failed {e_!r}")
        if self.vn and VCLEAR_ON:   # v59z216: the real room round objects and the slopes that end in water (tools/vclear.py)
            try:
                q_ = self.vn.load_clear(os.path.join(here, "Maps", level, "vclear.bin"))
                ctx.log(f"VCLEAR {level}: " + ("no vclear.bin - the map's own walls only" if q_ is None else f"{q_['free']} m2 blocked only by the map's growth are open to the vehicle driver, {q_['hard']} m2 at an object's metal stay shut, {q_['slip']} m2 slope into water (edge guard), {q_['closed']} cells opened by a player's driving closed again (slope)" + (", the tank map lacks this level's objects - their metal is blocked" if q_.get("mesh_open") else "")))
                ctx.stats["vclear_slip_m2"] = q_["slip"] if q_ else 0
            except Exception as e_: self.vn.slip = None; ctx.log(f"VCLEAR load failed {e_!r}")
        if self.vn:
            # s8t424 BRIDGELIVE (FACT [V code + bf42brain.log 18:13]: vnav.set_bridges ran only in vnav.load(), the offline loader - the brain builds
            # VNav itself, so the s8t423 BRIDGEWET and s8t424 BRIDGEEND rules never reached a game: no 'VBRIDGE' line, crew_amph_deck absent) and
            # s8t424 BLDBURN (rule at vnav.BURN_OPEN_F): both from Maps/<level>/buildings.json, after the metal layer (load_clear) and the learned /
            # human-driven cells (the burn keeps boxes vehicles drove through)
            try: rows_ = json.load(open(os.path.join(here, "Maps", level, "buildings.json"))).get("rows") or []
            except (OSError, ValueError, AttributeError): rows_ = []
            if rows_ and _vnav_mod.BRIDGEWET_ON:
                try:
                    self.vn.set_bridges(rows_)
                    ctx.log(f"VBRIDGE {len(self.vn.ubr or ())} vehicle cells on / round {sum(1 for r_ in rows_ if any(h_ in str(r_[8]).lower() for h_ in ('brdg', 'bridge')))} bridges, "
                            f"{len(getattr(self.vn, 'ubr_end', None) or ())} at the deck ends (amphibious plans join a deck only there)")
                except Exception as e_: ctx.log(f"VBRIDGE failed {e_!r}")
            if rows_:
                try:
                    keep_ = []
                    try:
                        vj_ = json.load(open(os.path.join(here, "Maps", level, "vehicles.json")))
                        for key_ in ("vehicle_spawns", "vehicle_spawns_conquest"):
                            keep_ += [(float(s_["pos"][0]), float(s_["pos"][1]), float(s_["pos"][2])) for s_ in (vj_.get(key_) or []) if s_.get("pos")]
                        keep_ += [(float(p_[0]), float(p_[1]), float(p_[2])) for p_ in (vj_.get("cps") or {}).values() if p_ and len(p_) >= 3]
                    except (OSError, ValueError, AttributeError, TypeError, KeyError, IndexError): pass
                    po_ = self.vn.set_posts(rows_, keep_)   # s8t425 POSTS / POLELINE (rules at vnav.POSTS_ON)
                    if po_ is not None:
                        ctx.stats["vposts"] = po_["posts"]
                        ctx.log(f"VPOSTS {po_['posts']} of {po_['seen']} thin posts (poles) widened on the vehicle map to a hull's clearance ({po_['m2']} m2); {po_['rows']} pole rows along roads, "
                                f"{po_['cells']} cells cost +{_vnav_mod.PLINE_EXTRA:.0f}/m to cross")
                    br_ = self.vn.burn_buildings(rows_, keep_)
                    if self.vn.stale: self.vn.refit()
                    if br_ is not None:
                        ctx.stats["vburn_bld"] = br_["buildings"]
                        ctx.log(f"VBURN {br_['buildings']} buildings the tank map lacks are blocked for vehicles ({br_['m2']} m2, {br_['cells']} planner cells closed); kept: {br_['keep']} with a spawn / point, "
                                f"{br_['driven']} driven through, {br_['raised']} raised / low" + (f" - {', '.join(sorted(set(b_['t'] for b_ in getattr(self.vn, 'burned', []))))[:300]}" if br_["buildings"] else ""))
                except Exception as e_: ctx.log(f"VBURN failed {e_!r}")
        self.roads_path = os.path.join(here, "Maps", level, "roads.json"); self.roads_t = time.time(); self.load_roads("at start")   # s8t426 ROADS (rules at vnav.ROADS_ON)
        if self.vn:   # v58p: routes keep off river banks (wet layer of the walking map)
            try: nb_ = self.vn.set_bank(nav); ctx.log(f"VBANK {nb_} vehicle cells within {_vnav_mod.WET_BANK_M} m of water cost +{_vnav_mod.WET_BANK_EXTRA}/m; {sum(self.vn.wetc or b'')} water cells open to amphibious vehicles (+{_vnav_mod.WATER_EXTRA}/m)"
                                                      + f"; s8t340: {len(self.vn.hollow or {})} flooded hollows cost land vehicles more, {len(self.vn.bwp)} bridge cells join the map's parts ({self.vn.meta.get('parts_before', '?')} parts, {self.vn.meta.get('parts_joined', '?')} joined)")
            except Exception as e_: ctx.log(f"VBANK not built {e_!r}")
        self.vdrv = _vdrive_mod.VDrive(self) if _vdrive_mod.ON else None   # v59z215 (switch vdrive)
        if self.vdrv is not None: n_ = self.vdrv.load(os.path.join(here, "drive_learned.json")); ctx.log(f"VDRIVE on: turn gains of {n_} vehicle types from earlier rounds (drive_learned.json)")
        if self.vn: ctx.log(f"CREW vnav {level}: coarse {self.vn.w}x{self.vn.h} cells of {self.vn.c} m, box ({self.vn.x0},{self.vn.z0}) {self.vn.fw}x{self.vn.fh} m")
        self.vs = {}          # root -> vehicle mission state
        self.climb = None
        try:
            from . import climbcap as _cc434
            self.climb = _cc434.ClimbCap(self, here) if _cc434.ON else None   # s8t434 CLIMBCAP (rules at brainlib/climbcap.py)
            if self.climb is not None: ctx.log("CLIMBCAP slopes closed to routes: " + (", ".join(f"{k_} from {self.climb.cap(k_):.0f} deg" for k_ in sorted(self.climb.n) if self.climb.cap(k_)) or "none") + f" ({len(self.climb.n)} vehicle types known)")
        except Exception as e_: ctx.log(f"CLIMBCAP not started {e_!r}")
        self.dmem = self.esc = self.gvw = None   # s8t427 (rules at brainlib/drivemem.py, brainlib/escape.py): the driving score + crash memory, the way out when stuck
        try:
            from . import drivemem as _dm427, escape as _esc427
            self.dmem = _dm427.DriveMem(self, here, level); self.esc = _esc427.Escape(self)
            try: from . import giveway as _gw429; self.gvw = _gw429.GiveWay(self) if _gw429.ON else None   # s8t429 PULLOFF (rules at brainlib/giveway.py)
            except Exception as e_: ctx.log(f"GIVEWAY not started {e_!r}")
            ctx.log(f"DRIVEMEM on: score {_dm427.SCORE_ON}, crash memory {_dm427.MEM_ON} ({len(self.dmem.pl)} places, {sum(self.dmem.solid(p_) for p_ in self.dmem.pl)} hit often, {sum(p_['s'] >= _dm427.TRAP_N for p_ in self.dmem.pl)} traps), escape {_esc427.ON}")
        except Exception as e_: ctx.log(f"DRIVEMEM not started {e_!r}")
        self.bs = {}          # bot -> seated state (role, root, controller memory)
        self.board_t = {}     # bot -> last board check
        self.refused = {}     # root -> time a boarding was refused ('wrongteam' / gave up)
        self.rclear = {}; self.rclear_home = {}   # s8t333: blocker root -> road-clear job; bot -> (own vehicle root, until) to board again after one
        self.mway = _mw432.MineWay(self) if _mw432.ON else None   # s8t432 MINEWAY
        self.selfrep = {}     # v59z109: bot -> dict(root, t0, hp0) while it is out of its own tank to repair it
        self.eng = None       # v59z109: engineer.py (set by bf42brain)
        self.shotq = []       # v53t: main-gun shots at armour waiting for the hit check
        self.use_rep = {}     # bot -> (reply, wall time)
        self.exit_req = {}    # bot -> [t0, last E, why]
        self.gunout = {}      # v59z230: bot -> (APC root, t) - an MG gunner apc_gunners_out ordered out (bf42brain seat_exit_tick runs that exit; want_board: no re-boarding)
        self.jeject = {}      # v59z133: jeep root -> (until, why, t0) - dismount under threat
        self.cal = ctx.__dict__.setdefault("crew_cal", {})   # (template, kind) -> [sign, n agreeing]  kind: 'steer+', 'steer-', 'turret'
        self.n_log = 0; self.n_drv = 0; self.boarded = {}   # v53b: bot -> time of its last BOARD 'use' press
        self.escort = {}; self.escort_t = 0.0; self._urban = {}; self.at_near = {}   # v53k: infantry bot -> (goal x, z, time, tank root); objective -> built-up flag
        self.seat_wait = {}   # v53g: bot -> (wall time of its 'entered' reply, wanted seat, vehicle name, root) until its B row shows the seat
        self.vwake_on = True                 # v53b: bf42brain sets it from vwake.txt
        self.capturable = None   # set by bf42brain (CAPTURABLE): points a team can take; None = all
        self.naval = None
        if Naval is None: ctx.log(f"NAVAL module not loaded ({_NAVAL_ERR}) - ships stay with the game's own AI")
        else:
            try: self.naval = Naval(ctx, self, here, level)   # v59
            except Exception as e_: self.naval = None; ctx.log(f"NAVAL init failed {e_!r} - ships stay with the game's own AI")
    # ---------------------------------------------------------------- facts
    def human_pts(self, t):
        """v59z70 (review of v59z63 / v59z69 [V code]: the tank's 'no shell on a soldier with an own man within 10 m' rule and the artillery's
        registered fire counted own BOTS only - the human players are not rows of ctx.bots): positions of the living human players of team t
        (humanrec, DLL 'players' poll) for every own-men check"""
        hr = getattr(self, "hrec", None)
        if hr is None: return []
        return [(h["last"][1], h["last"][2]) for h in hr.H.values() if h.get("team") == t and h.get("alive") and h.get("last")]
    def team(self, i):
        t = self.hits.team.get(i)
        if t in (1, 2): return t
        # v58k (USER 2026-11-02 s7t34: TDs drive without infantry support; FACT s7t33 / s7t34: every Allied driver seated before the brain started
        # had team None ('CREW bot30 driver of M10 (td) team None', M3 Grants, Priests) - hits.team is learned from on-foot bodies - so the M10's
        # ambush took its OWN routes as enemy routes (watch point (568,858) = the own-route answer; team 1 routes give (548.5,500.5)) and the
        # escort search (same team) found nobody). A seated bot with no team gets its vehicle's team (own_team: crew / last crew / the template the
        # spawner makes for a team [game data]), written to hits.team [D]
        b = self.ctx.bots.get(i)
        if b and b.get("veh") not in (None, "0x00000000", "0"):
            v = self.vehicle_of_bot(i)
            ot = self.own_team(v) if v else None
            if ot in (1, 2):
                self.hits.team[i] = ot; self.ctx.inc("crew_team_from_vehicle")
                self.ctx.log(f"TEAMFIX bot{i}: team {ot} from its vehicle {v.get('name')} (own_team)")
                return ot
        return t
    def data(self, v): return self.vdata.get((v.get("name") or "").lower()) or {}
    def _fp_alias(self):
        """s8t331 (FACT [V vehicles_FH.json]: 'lvt4' has no footprint while 'lvt-4' - the same 'LVT-4Engine', the same vtype - has [-1.39, 1.39, -3.24, 3.23];
        vdrive and the boarding walk took the default 1.3 x 2.9 m box): a vehicle with an engine and no footprint takes the footprint of the one vehicle whose name
        has the same letters and digits, the same vtype and the same engine (in place, once at start) [D] -> ['name <- other', ...]"""
        key = lambda n: re.sub(r"[^a-z0-9]", "", (n or "").lower()); has = {}; out = []
        for n, q in self.vdata.items():
            if isinstance(q, dict) and q.get("drive") and isinstance(q.get("footprint"), list) and len(q["footprint"]) == 4: has.setdefault(key(n), []).append((n, q))
        for n, q in self.vdata.items():
            if not isinstance(q, dict) or q.get("footprint") or not q.get("drive"): continue
            m = [(n2, q2) for n2, q2 in has.get(key(n), ()) if n2 != n and q2.get("vtype") == q.get("vtype") and (q2.get("drive") or {}).get("name") == (q.get("drive") or {}).get("name")]
            if len(m) == 1: q["footprint"] = list(m[0][1]["footprint"]); out.append(f"{n} <- {m[0][0]}")
        return out
    def role(self, v):
        n = (v.get("name") or "").lower()
        if n in TD_NAMES: return "td"
        r_ = ROLE_BY_VTYPE.get(v.get("vtype"))
        if r_ in ("tank", "td") and self.gun_carrier(n): return "arty"
        if r_ == "arty" and self.flak_carrier(n): return "tank"   # v59z129: a flak vehicle drives and fights as a tank
        if r_ == "submarine" and getattr(getattr(self, "naval", None), "sub", None) is None: return None   # v59z60: no sub module (switch 'subs' 0 / no numpy) -> no brain controller, as before
        if r_ is None and v.get("vtype") not in ROLE_BY_VTYPE:   # s8t339 (brainlib/vehlearn.py FILL, switch vrolefill): a vtype with no role (BF1918 MarkISupplyMGSpawn 'TTMunitionsPanzer')
            vl_ = self.__dict__.get("vlearn")                     # gets one from its seats / weapons (tank / apc / jeep; a trial picks among the candidates)
            if vl_ is not None:
                try: r_ = vl_.role_fill(v)
                except Exception: self.ctx.inc("vlrole_exc"); r_ = None
        return r_
    def turret_rate(self, v):
        """v59z116: the driver seat's turret traverse figure from the vehicle data (yaw max_speed), None when unknown / no turret"""
        try: r = float((((self.seats(v) or [{}])[0].get("yaw") or {}).get("max_speed")) or 0.0)
        except (TypeError, ValueError): r = 0.0
        return r if r > 0.0 else None
    def turret_fast(self, v):
        r = self.turret_rate(v)
        if r is None or r >= ASSAULT_TURRET_MIN: return True
        self.ctx.inc("crew_assault_slow_turret"); return False
    def flak_carrier(self, n):
        """v59z129 FLAK VEHICLES (USER Hellendoorn 21:19: 'The Flak-Tanks on the Axis were not moving. These should be treated as tanks but with
        less powerful guns that are more suited against infantry/aircraft'. FACTS [V log + data]: FlakPanzer is vtype VTArtillery -> role
        'arty': battery position, 345 ARTYFIRE at soldiers ~500 m away; its gunner seat fires 5 rounds/s at 300 m/s (gravity 0) while every
        real artillery piece fires 0.15-0.45 /s (Priest / Wespe / Sexton / Bishop / Lorraine / T19; Katyusha 1-2 /s at 45-100 m/s) in
        vehicles_bf1942 / XPack2 / FH; FH Brummbar / Firefly / Sherman105 list an MG first in the gunner seat next to the gun): an artillery-typed
        vehicle that drives and whose gunner-seat weapons are ALL fast-firing (>= FLAK_ROF_MIN /s) and fast (>= FLAK_V_MIN m/s) is a flak
        vehicle - role 'tank' (its flak seat is a land-vehicle gun seat in gunner.py: soldiers first, low planes) [D]"""
        c = self.__dict__.setdefault("_fc", {}).get(n)
        if c is None:
            d_ = self.vdata.get(n) or {}; ss = d_.get("seats") or []
            ws = [w for q in ss if q.get("role") == "gunner" for w in (q.get("weapons") or []) if w.get("projectile")]
            dws = [w for w in ((ss[0].get("weapons") if ss else None) or []) if w.get("projectile")]   # FH Brummbar / Firefly / Sherman105: the gun in the DRIVER seat - not flak, unchanged
            c = bool(d_.get("drive")) and bool(ws) and all((w.get("rof") or 0.0) >= FLAK_ROF_MIN and (w.get("velocity") or 0.0) >= FLAK_V_MIN for w in ws) and not any((w.get("rof") or 0.0) < FLAK_ROF_MIN for w in dws)
            self._fc[n] = c
            if c: self.ctx.log(f"FLAKVEH {n}: artillery type with only fast-firing gunner weapons ({', '.join(str(w.get('name')) for w in ws)}) - crewed as a tank")
        return c
    def gun_carrier(self, n):
        """v59z114 GUN CARRIER (USER 2026-11-16, FH Fall Weiss round 2: 'Bots are not getting in the 2nd seat of the SDKFZ7 artillery truck. The
        2nd seat is the actual artillery piece. Treat it like the Priests/other artillery pieces from the base game'. FACTS [V log]: SdKfz7Flak18
        is vtype VTLightTank -> role 'tank': 2 drivers boarded and drove it as a tank (its driver seat has NO weapon [V vehicles_FH.json]), 19
        walks to the gunner seat ended 'vehicle left', 1 'full' - the 8.8 cm was never manned. [V data] the base Priest / Wespe / Sexton /
        Bishop / Katyusha have the same build: driver seat without a weapon, the gun in seat 2, rate of fire 0.15-0.3 /s). RULE [D]: a tank-class
        vehicle whose driver seat has no projectile weapon and whose first armed seat is a gunner seat with a slow-firing gun (<= GUN_CARRIER_ROF
        rounds/s; machine guns and automatic cannon fire 7.5-20) is ARTILLERY: battery, driver waits for the gunner, arty_gunner fires.
        FH: sdkfz7flak18, lvta4, piatcarrier. Not changed: brencarrier, sdkfz10/4, sdkfz7 (weaponless driver + automatic gun) stay 'tank' [U]"""
        c = self._gc.get(n)
        if c is None:
            ss = (self.vdata.get(n) or {}).get("seats") or []; c = False
            if len(ss) >= 2 and not any(w.get("projectile") for w in ss[0].get("weapons") or []):
                g = next((q for q in ss[1:] if q.get("weapons")), None)
                w = g["weapons"][0] if g and g.get("role") == "gunner" else None
                c = bool(w and w.get("projectile") and 0.0 < float(w.get("rof") or 99.0) <= GUN_CARRIER_ROF)
            self._gc[n] = c
        return c
    def spawn_of(self, v, r=10.0):
        best = None
        for s in self.spawns:
            d = math.hypot(s["pos"][0] - v["x"], s["pos"][2] - v["z"])
            if d <= r and (best is None or d < best[0]): best = (d, s)
        return best[1] if best else None
    def own_team(self, v):
        """team that may use this vehicle: its crew's, else the last crew's, else the team whose template the nearby spawner makes (a spawner
        tied to a CP makes the owner's template - ObjectSpawnTemplates setObjectTemplate <team> <template>)"""
        t = self.veh.vteam(v)
        if t in (1, 2): return t
        lt = self.veh.last_team.get(v["root"])
        if lt in (1, 2): return lt
        # v59z187 (USER 2026-11-25: 'Address the Panzer IV staying empty issue as well as ideally, the Axis man that tank as it helps them defend their
        # points'. FACTS [V bf42brain.log 00:14-00:27 + 8 earlier Mimoyecques logs]: no bot ever boarded or got a spawn job for the PanzerIV at (877,399),
        # while an R75 22 m away was a job at cost 60 (a tank costs -3) - it was never an option. [V Maps/XPack2_Mimoyecques/vehicles.json]: the
        # lighttankspawner at (876.9, 399.3) is listed twice - vehicle_spawns {'2': 'sherman', '1': 'panzer'} and vehicle_spawns_conquest {'2': 'sherman',
        # '1': 'panzeriv'}; spawn_of returned the FIRST of the two equal-distance entries ('panzer' != 'PanzerIV') -> own_team None -> skipped by
        # spawnsel and want_board): every spawner listed at the vehicle's spot counts (vehicles.spawn_team already reads them all)
        n_ = (v.get("name") or "").lower()
        sp_ = sorted(self.spawns, key=lambda s: math.hypot(s["pos"][0] - v["x"], s["pos"][2] - v["z"])) if SUBSIDE_ON else self.spawns   # review s8t370: nearest first (stable: equal distances keep the list order) - two sides' sea spawners within 80 m
        for s in sp_:
            # s8t370 SUBSIDE (server developer, for_burd/2_DETAIL.md: 'an empty submarine has no side at round start (Midway: SUBSKIP ... team None);
            # the side was known 4.5 minutes later' = once a crew had sat in it): a submarine / ship / boat spawner's vehicle floats, sinks to periscope
            # depth or drifts away from the spawn point - its spawner counts within SEA_SPAWN_R_M (Midway's two sub spawners stand 1000 m apart).
            # Switch subside 0 = 10 m for every spawner as before.
            r_ = SEA_SPAWN_R_M if (SUBSIDE_ON and any(w_ in str(s.get("spawner") or "").lower() for w_ in ("submarine", "ship", "boat", "carrier", "destroyer"))) else 10.0
            if math.hypot(s["pos"][0] - v["x"], s["pos"][2] - v["z"]) > r_: continue
            ts_ = [int(tm) for tm, tp in (s.get("templates") or {}).items() if tp and str(tp).lower() == n_ and str(tm) in ("1", "2")]
            if not ts_: continue
            if SPAWN_OWNER_ON and len(set(ts_)) > 1:   # s8t340: the same vehicle for both teams - the spawner's control point owner, else its own team
                cn_ = s.get("cp"); o_ = (self.cps.owner.get(cn_) if (cn_ and self.cps is not None) else None)
                if o_ in (1, 2): return o_
                if s.get("team") in (1, 2): return s["team"]
            return ts_[0]
        return None
    def is_base(self, v): return self.spawn_of(v) is not None
    def craft_home(self, v):
        """v59z190: vehicle v is within LC_HOME_M of a spawner that makes its template (the level's abandon distance for landing craft is 50 m)"""
        n_ = (v.get("name") or "").lower()
        return any(math.hypot(s["pos"][0] - v["x"], s["pos"][2] - v["z"]) <= LC_HOME_M and any(tp and tp.lower() == n_ for tp in (s.get("templates") or {}).values())
                   for s in self.spawns)
    def seats(self, v): return self.data(v).get("seats") or []
    def crew_bots(self, v): return [c for c in v.get("crew") or [] if isinstance(c, int)]
    def driver_of(self, v):
        for c in v.get("crew") or []:
            if c == "H": continue
            b = self.ctx.bots.get(c)
            if b and b.get("veh") == v["root"]: return c
            # v53h (s7t4: Sherman 'crew [2]', bot2's B 25 = 0x00000000 while the Sherman moved; bot18 + bot58 went for the driver seat and the game gave
            # them the MG): a NATIVE AI driver is a kind-1 B row with no field 25 (REFERENCE 2.6 vp1/vp3: vehicle drivers are kind-1 rows, native
            # tank-MG gunners stay kind 2 + seated) -> it drives
            if b and b.get("kind") == 1: return c
        return None
    def plane_crew(self, e):
        """v59z62d (USER s8t123: 'the destroyers main guns may have been aiming at incoming planes. Like battleships, destroyers shouldn't attempt to
        target planes with their cannons'; FACT [V s8t123 GUNNER]: the Hatsuzuki main gun (160 m/s seat) took soldier targets 13 / 16 (SBD crew),
        19 (Corsair pilot), 33 (Zero pilot) at pitch -26..-60 = up - the plane filters only looked at vehicle targets): True when soldier e sits in a
        plane (any seat)"""
        b = self.ctx.bots.get(e) if isinstance(e, int) else None
        if not b or b.get("veh") in (None, "0x00000000", "0"): return False
        v = self.vehicle_of_bot(e)
        return v is not None and v.get("vtype") in PLANE_VTS
    def in_vehicle(self, e):
        """s8t428 CREWVEH: soldier e sits in a living land vehicle that can move"""
        v = self.vehicle_of_bot(e); return v is not None and self.role(v) in ("jeep", "apc", "arty", "tank", "td") and self.veh.alive(v)
    def _crew_as_vehicle(self, i, v, tgs, main, t):
        """s8t428 CREWVEH (rule at CREWVEH_ON): target list tgs with every soldier seated in an enemy land vehicle our main gun hurts replaced by that vehicle"""
        out = []; have = {q["key"]: q for q in tgs if isinstance(q["key"], str) and q["key"] in self.veh.v}
        for q in tgs:
            k_ = q["key"]
            if k_ in have or q.get("ship") or not self.in_vehicle(k_): out.append(q); continue
            W = self.vehicle_of_bot(k_); r_ = W["root"]; w2_ = have.get(r_)
            if r_ == v["root"] or self.veh.vteam(W) == t or self.weapon_vs(main, dict(mat=W.get("material"))) <= 0: out.append(q); continue
            if w2_ is None:
                w2_ = have[r_] = dict(key=r_, x=W["x"], y=W["y"] + self.aim_dy(W), z=W["z"], vx=W.get("vx", 0.0), vz=W.get("vz", 0.0), seen=False, armour=W.get("vtype") in HUNT_TYPES, at=False,
                                      mat=W.get("material"), name=W["name"], t=W.get("t"), vt=W.get("vtype")); out.append(w2_)
            w2_["seen"] = bool(w2_["seen"] or q["seen"]); self.ctx.inc("crew_tgt_crewveh")
        return out
    def vehicle_of_bot(self, i):
        bv = (self.ctx.bots.get(i) or {}).get("veh")
        # v59z31 (s8t62 profile: 703k calls 5.8 s - two scans of every vehicle per call): root lookup + a crew index rebuilt per vehicle list
        if bv is not None:
            v = self.veh.v.get(bv)   # v53b: a driver's seat IS the root (B 25 == the 'vehs' root) - no wait for the 0.5 s vehicle list
            if v is not None and v["root"] == bv: return v
        ci = self.__dict__.get("_crew_ix")
        if ci is None or ci[0] is not self.veh.v or ci[1] != len(self.veh.v):
            ix = {}
            for v in self.veh.v.values():
                for c in (v.get("crew") or []): ix.setdefault(c, v)
            ci = self._crew_ix = (self.veh.v, len(self.veh.v), ix)
        return ci[2].get(i)
    # ---------- s8t369 CREWGAP (rule at CREWGAP_ON) ----------
    def rowmem(self, now):
        """once per state packet: every seated brain row (kind 2, a vehicle field) -> self._rowm[i] = (time, vehicle root, seat role)"""
        if not CREWGAP_ON: return
        sq_ = getattr(self.ctx, "s_seq", None)
        if sq_ is not None and sq_ == self.__dict__.get("_rowm_seq"): return
        self._rowm_seq = sq_; rm_ = self.__dict__.setdefault("_rowm", {})
        for i, b in list(self.ctx.bots.items()):
            if not isinstance(i, int) or b.get("kind") != 2 or b.get("veh") in (None, "0x00000000", "0") or b.get("person"): continue
            v = self.vehicle_of_bot(i)
            if v is None: continue
            try: rm_[i] = (now, v["root"], self.seat_role(i, b, v))
            except Exception: self.ctx.inc("crew_rowmem_exc")
    def gap_role(self, c, v, now):
        """crew man c of v has no B row now and was seen seated in v at most CREWGAP_S ago -> that seat role ('driver' / 'gunner' / 'passenger'), else None;
        v None = the vehicle he was last seen in, while it is still in the vehicle list"""
        if not CREWGAP_ON or not isinstance(c, int) or c in self.ctx.bots: return None
        m_ = (self.__dict__.get("_rowm") or {}).get(c)
        if m_ is None or now - m_[0] > CREWGAP_S: return None
        if (v is None and m_[1] not in self.veh.v) or (v is not None and m_[1] != v.get("root")): return None
        return m_[2]
    def gap_mates(self, v, i, now, role=None):
        """men other than i with no B row now whose last seated row (at most CREWGAP_S ago) was in v (in seat role 'role' when given) -> (bot, seconds since)
        of the latest, else None"""
        if not CREWGAP_ON or v is None: return None
        best = None
        for c, m_ in (self.__dict__.get("_rowm") or {}).items():
            if c == i or c in self.ctx.bots or m_[1] != v.get("root") or now - m_[0] > CREWGAP_S or (role is not None and m_[2] != role): continue
            if best is None or now - m_[0] < best[1]: best = (c, now - m_[0])
        return best
    def role_or_gap(self, c, v, now):
        """seat_role of crew man c in v; no row -> his gap role (CREWGAP), else 'passenger' (seat_role of an empty row, as before)"""
        b = self.ctx.bots.get(c)
        if b is None:
            g_ = self.gap_role(c, v, now)
            if g_ is not None: self.ctx.inc("crew_gap_role"); return g_
            b = {}
        return self.seat_role(c, b, v)
    def kit_ok(self, i):
        """[D] engineers and medics stay infantry (repairs / healing); everyone else may crew"""
        if ALLKITS_ON: return True   # s8t377 ALLKITS (rule at ALLKITS_ON): every kit may crew every vehicle (kit_gate weighs the kit where parachutes are kit-bound)
        ks_ = getattr(self.ctx, "kitsel", None)
        if ks_ is not None and ks_.kit_class(i) == "crew": return True   # v59z112 (FACT [V FH kit files]: the TankCommander kit carries a RepairPack - this rule kept every crew-kit bot out of every vehicle but its spawn job's)
        names = set(self.items.by_index(i).values()) if self.items else set()
        return not ({"RepairPack", "MedPack"} & names)
    def plane_eng(self, i):
        """s8t376 PLANEENG: bot i carries a RepairPack and no MedPack (an engineer kit)"""
        names = set(self.items.by_index(i).values()) if self.items else set()
        return "RepairPack" in names and "MedPack" not in names
    def kit_gate(self, i, t, W, cls, now):
        """v59z112 (USER 2026-11-16: 'a bot's decision is more weighted than vanilla BF42 regarding the kit he has (i.e. an assault class is
        less likely (but still can) to take a plane even if the opportunity is presented)') -> True when bot i may take the driver seat of W,
        a vehicle of kit class cls ('pilot' = a plane, 'crew' = tank / tank destroyer / APC / artillery). Only where the team HAS a kit of
        that class and the DLL has reported this bot's kit (else as before). A bot on that kit: always. A bot on another kit [D]: not before
        the vehicle has stood free KIT_WAIT_S, and until KIT_DEFER_S not while a teammate on that kit stands on foot within KIT_NEAR_M of
        it - after that it takes it (planes and tanks are still used when no pilot / crewman comes)."""
        fs = self.__dict__.setdefault("_kit_free", {}); t0 = fs.setdefault(W["root"], now)
        try:
            from .kitsel import OBJKIT_ON as _okit
            ks0_ = getattr(self.ctx, "kitsel", None)
            if _okit and getattr(self.ctx, "objmode", None) is not None and ks0_ is not None and ks0_.has_class(t, "engineer"): return True   # s8t372 OBJKIT: everyone is an engineer - no kit wait for planes (review: only when the team has that kit)
        except ImportError: pass
        ks = getattr(self.ctx, "kitsel", None)
        if ALLKITS_ON and ks is not None:   # s8t377 ALLKITS: land vehicles - any kit at once; planes - kits WITH a parachute first, only where some kit of the team has none (FH)
            if cls != "pilot" or not ks.team_nochute(t): self.ctx.inc("board_kit_any"); return True
            # s8t430 CHUTENONE (switch chutenone). FACT [V FH_Bombing_The_Reich-1943 Init.con + kits_FH.json]: all ten kits of the map are pilot kits with a
            # Chutedisabler; [V bf42brain.log 13:53-13:55]: board_kit_wait_chute 4432 in 2 min - every plane stood KIT_WAIT_S for a man with a parachute who
            # cannot exist. RULE: the wait is only for a team that has both sorts of kit.
            if CHUTENONE_ON and not ks.team_anychute(t): self.ctx.inc("board_kit_nochute_map"); return True
            if ks.can_chute(i) is not False: return True
            if now - t0 < KIT_WAIT_S: self.ctx.inc("board_kit_wait_chute"); return False
            for j, bj in (self.ctx.bots.items() if now - t0 < KIT_DEFER_S else ()):
                if j == i or bj.get("kind") != 2 or bj.get("veh") not in (None, "0x00000000", "0") or bj.get("x") is None: continue
                if self.team(j) == t and ks.can_chute(j) and math.hypot(bj["x"] - W["x"], bj["z"] - W["z"]) < KIT_NEAR_M:
                    self.ctx.inc("board_kit_defer_chute"); return False
            self.ctx.inc("board_kit_other_chute"); return True
        if ks is None or not ks.has_class(t, cls): return True
        mine = ks.kit_class(i)
        if mine is None or mine == cls: return True
        if now - t0 < KIT_WAIT_S: self.ctx.inc(f"board_kit_wait_{cls}"); return False
        for j, bj in (self.ctx.bots.items() if now - t0 < KIT_DEFER_S else ()):
            if j == i or bj.get("kind") != 2 or bj.get("veh") not in (None, "0x00000000", "0") or bj.get("x") is None: continue
            if self.team(j) == t and ks.kit_class(j) == cls and math.hypot(bj["x"] - W["x"], bj["z"] - W["z"]) < KIT_NEAR_M:
                self.ctx.inc(f"board_kit_defer_{cls}"); return False
        self.ctx.inc(f"board_kit_other_{cls}"); return True
    def known_enemies(self, t, now, max_age=TEAM_MEM_S):
        """-> list of (x, z, kind, key, at) the team knows: soldiers (perception team memory) and vehicles (vehicles.py known); at = anti-tank"""
        out = []; pc = self.perc
        for e, m in (pc.mem.get(t) or {}).items():
            if isinstance(e, tuple) or now - m[3] > max_age: continue
            o = pc._obj(e); x, z = (o["x"], o["z"]) if o else (m[0], m[2])
            out.append((x, z, "soldier", e, self.is_at_soldier(e)))
        for r, k in (self.veh.known.get(t) or {}).items():
            v = self.veh.v.get(r)
            if v and now - k[0] <= max_age and self.veh.alive(v):   # v59z131: not a wreck
                if AMPH_REFUGE_ON and self.veh.vteam(v) == t: continue   # s8t332: never an own-team vehicle (FH Iwo 21:29:18: the LVTa4 fled a US LVT4 holding bot52 and the user)
                out.append((v["x"], v["z"], "vehicle", r, v.get("vtype") in HUNT_TYPES))
        return out
    def is_at_soldier(self, e):
        """v59z175 (sim profile: 362418 calls, 2.7 s of 65 s): memoised per state packet (ctx.s_seq) - a soldier's items change only with a packet"""
        if not isinstance(e, int): return False
        s_ = getattr(self.ctx, "s_seq", None); c = self.__dict__.get("_ats_c")
        if c is None or c[0] != s_: c = self._ats_c = (s_, {})
        r = c[1].get(e)
        if r is None: r = c[1][e] = self._is_at_soldier(e)
        return r
    def _is_at_soldier(self, e):
        names = set(self.items.by_index(e).values()) if self.items else set()
        # v59z118 [V code + weapons_FH.json]: the three base-game names were the whole rule - no Forgotten Hope AT weapon (PzB35(p), Boys, PTRD,
        # Panzershreck spelled the FH way ...) made its carrier an AT soldier for the tanks. Now the weapon data decides (weapons.anti_armour_name:
        # the item damages armour materials); the names stay as the fallback when the data knows nothing
        wp = getattr(self, "weapons", None)
        if wp is not None:
            try:
                if any(wp.anti_armour_name(n_) for n_ in names): return True
            except Exception: self.ctx.inc("crew_at_soldier_exc")
        return bool({"Bazooka", "Panzerschreck", "PIAT"} & names)   # [D] AT kit names (base game item templates); unknown -> False
    def mines_for(self, t):
        pts = [(m[0], m[1]) for m in (self.ctx.__dict__.get("team_mines_live") or {}).get(t, [])]   # own mines (game list, v52b)
        for o in self.veh.mine_known.get(t, ()):                                                      # enemy mines this team spotted
            m = self.veh.mines.get(o)
            if m: pts.append((m["x"], m["z"]))
        return pts
    # ---------------------------------------------------------------- planner
    def load_roads(self, when):
        """s8t426 ROADS: Maps/<level>/roads.json (tools/roadgen.py) -> the planner; the map build of a first round writes it while the round runs"""
        if not self.vn or not _vnav_mod.ROADS_ON: self.roads_path = None; return
        if not os.path.exists(self.roads_path):
            if when == "at start": self.ctx.log("VROADS no roads.json yet - the map build (step roadgen) makes it; read as soon as it is there")
            return
        r_ = self.vn.load_roads(self.roads_path); self.roads_path = None   # once a round
        if r_ is None: self.ctx.log("VROADS roads.json not readable"); return
        self.ctx.stats["vroads_m"] = r_[1]
        self.ctx.log(f"VROADS {r_[1]} m of road ({r_[0]} planner cells) read {when}: ground off a road costs +{_vnav_mod.ROAD_OFF}/m, smoothed routes stay on it" if r_[0] else "VROADS this level has no roads on ground vehicles can drive")
    def extra_fn(self, t, role, now):
        vn = self.vn; mine_cells = set()
        if vn:
            rc = int(MINE_R // vn.c) + 1
            for (mx, mz) in self.mines_for(t):
                k0 = vn.k(mx, mz)
                if k0 is None: continue
                gx, gz = k0 % vn.w, k0 // vn.w
                for dz in range(-rc, rc + 1):
                    for dx in range(-rc, rc + 1):
                        if 0 <= gx + dx < vn.w and 0 <= gz + dz < vn.h:
                            cx, cz = vn.xz((gz + dz) * vn.w + gx + dx)
                            if math.hypot(cx - mx, cz - mz) <= MINE_R + vn.c * 0.71: mine_cells.add((gz + dz) * vn.w + gx + dx)
        R, W = (JEEP_THREAT_R, JEEP_THREAT_W) if role == "jeep" else (TANK_THREAT_R, TANK_THREAT_W) if role in ("tank", "td", "apc") else (ARTY_SAFE_M, 4.0)
        stamp = {}
        for (x, z, kind, key, at) in self.known_enemies(t, now):
            if role in ("tank", "td", "apc") and not at: continue   # armour: only anti-tank threats shape the route [D]
            rc = int(R // THREAT_CELL) + 1; cx0, cz0 = int(x // THREAT_CELL), int(z // THREAT_CELL)
            for dz in range(-rc, rc + 1):
                for dx in range(-rc, rc + 1):
                    d = math.hypot((cx0 + dx + 0.5) * THREAT_CELL - x, (cz0 + dz + 0.5) * THREAT_CELL - z)
                    if d < R: stamp[(cx0 + dx, cz0 + dz)] = stamp.get((cx0 + dx, cz0 + dz), 0.0) + W * (1.0 - d / R)
        if not vn: return None, mine_cells
        def extra(k):
            if k in mine_cells: return None
            if not stamp: return 0.0
            x, z = vn.xz(k); return stamp.get((int(x // THREAT_CELL), int(z // THREAT_CELL)), 0.0)
        return extra, mine_cells
    def plan(self, st, v, goal, t, role, now, why):
        if not self.vn:
            st["path"] = [goal]; st["job"] = None; st["goal"] = goal; return
        ex, mc = self.extra_fn(t, role, now)
        if self.mway is not None: ex = self.mway.soften(st, ex, mc, t, now)   # s8t432 MINEWAY: mines dear, not walls
        if self.esc is not None and st.get("wayout_zone") is not None: ex = self.esc.extra(st, ex, now)   # s8t427 ESCAPE
        sc_ = None
        if self.climb is not None:   # s8t434 CLIMBCAP
            try: ex, sc_ = self.climb.wrap(ex, v)
            except Exception as e_: sc_ = None; self.ctx.inc("climbcap_exc"); (self.ctx.log(f"CLIMBCAP failed {e_!r}") if self.ctx.stats["climbcap_exc"] <= 3 else None)
        st["plan_steep"] = ex if sc_ is not None else None
        dyn = self._dyn(v)   # v53z (USER: vehicles drove into each other): every other vehicle's footprint (VEH_BLOCK_R); v59z151: a cost
        st.pop("rejoin_tail", None); st["rejoin_n"] = 0
        # s8t421 PLANQUEUE (USER 2026-12-11: 'Vehicles are getting stuck routinely still'. FACTS [V bf42brain.log 14:23-14:28]: 219 of 286 VDRV
        # samples of a vehicle standing still read 'path planning' - the Patton 47 s + 40 s at (1441,604), a Zil 100 s, an M551 95 s; no search
        # finished from 14:25:28 to 14:26:22 while the slice ran every loop (post_vplan 9-10 ms of a 44 ms loop); 125 searches started, 68
        # finished - a vehicle whose goal moved while it queued started again at the BACK (plan_t = now) and its next restart came before its turn;
        # offline the same routes take 10-27 slices, 50-155 ms): a re-plan of a vehicle whose search is still queued keeps its place [D]
        old_t_ = st.get("plan_t") if (PLANQ_ON and st.get("job") is not None and st.get("plan_why") != "rejoin") else None
        if st.get("job") is not None: self.ctx.inc("crew_plan_replaced")
        st["job"] = self.vn.start(v["x"], v["z"], goal[0], goal[1], ex, dyn=dyn, amph=self.amphibious(v), solid=self._solid(v) | (mc if st.get("mine_cost") else set())); st["goal"] = goal; st["dyn_retry"] = False; st["dyn_retry2"] = False; st["plan_why"] = why; st["plan_t"] = now if old_t_ is None else min(old_t_, now)
        st["plan_t0"] = now if old_t_ is None else st.get("plan_t0", now)   # s8t421: when this vehicle began waiting (VPLAN 'waited')
        st["plain_retry"] = False; st["plan_mines"] = mc   # v59z102
        if sc_ is not None and st["job"] is not None: sc_.update(st["job"].get("solid") or ()); st["job"]["solid"] = sc_   # s8t434: the smoother keeps off the steep cells the search met
        if st["job"] is None and GOALOPEN_ON:   # s8t435 GOALOPEN: no open ground within 48 m of the goal -> to the nearest there is
            k_ = self.vn.nearest_open(goal[0], goal[1], GOALOPEN_N)
            if k_ is not None: gx_, gz_ = self.vn.xz(k_); st["job"] = self.vn.start(v["x"], v["z"], gx_, gz_, ex, dyn=dyn, amph=self.amphibious(v), solid=self._solid(v) | (mc if st.get("mine_cost") else set())); self.ctx.inc("crew_goalopen")
        if st["job"] is None: st["path"] = [goal]
        self.ctx.inc("crew_plans")
    def _dyn(self, v):
        dyn = set()
        for r_, ov in self.veh.v.items():
            if self.other_level(v, ov): continue   # s8t424 DECKLEVEL: one under / on a bridge deck is not on this level
            if r_ != v["root"] and self.veh.alive(ov) and ov.get("mobile", True):
                hb_ = self.plane_hull(ov)
                if hb_: dyn |= self.hull_cells(ov, hb_); continue   # s8t425 PLANEHULL
                dyn |= self.vn.cells_around(ov["x"], ov["z"], max(VEH_BLOCK_R, self.veh_size(ov) + 1.5))   # v59z35: plane wings
        return dyn
    def plane_hull(self, ov):
        """s8t425 PLANEHULL (rule at PLANEHULL_ON): vehicle row ov is a plane / helicopter -> its outline as boxes (x0, x1, z0, z1), local x right, z forward;
        None for anything else (or no outline to be had: the old square)"""
        if not PLANEHULL_ON or ov.get("vtype") not in _vdrive_mod.PLANE_VT: return None
        n_ = (ov.get("name") or "").lower(); C = self.__dict__.setdefault("_phull", {})
        if n_ not in C:
            hz_ = getattr(self.ctx, "hazards", None); C[n_] = None
            if hz_ is None or not hasattr(hz_, "_plane_fp"): del C[n_]; return None   # (not built yet)
            try:
                from . import hazards as _hz425
                C[n_] = _hz425.plane_boxes(hz_._plane_fp(ov.get("name"), ov.get("vtype")))
            except Exception as e_: self.ctx.inc("crew_phull_exc"); self.ctx.log(f"PLANEHULL {n_} failed {e_!r}")
        return C[n_]
    def hull_cells(self, ov, boxes):
        """planner cells whose centre lies within PLANEHULL_PAD_M of one of the boxes of plane ov"""
        fx, fz = ov.get("fx") or 0.0, ov.get("fz"); fz = 1.0 if fz is None or (fz == 0.0 and fx == 0.0) else fz; n_ = math.hypot(fx, fz) or 1.0; fx /= n_; fz /= n_
        R = max(math.hypot(max(abs(b[0]), abs(b[1])), max(abs(b[2]), abs(b[3]))) for b in boxes) + PLANEHULL_PAD_M; out = set(); p = PLANEHULL_PAD_M
        for k in self.vn.cells_around(ov["x"], ov["z"], R):
            kx, kz = self.vn.xz(k); dx, dz = kx - ov["x"], kz - ov["z"]; lz, lx = dx * fx + dz * fz, dx * fz - dz * fx
            if any(b[0] - p <= lx <= b[1] + p and b[2] - p <= lz <= b[3] + p for b in boxes): out.add(k)
        return out
    def _solid(self, v):
        """s8t425 PLANEHULL: the cells of the standing planes / helicopters (route smoothing keeps off them)"""
        out = set()
        for r_, ov in self.veh.v.items():
            if r_ == v["root"] or not self.veh.alive(ov) or (ov.get("speed") or 0.0) > 0.5 or self.other_level(v, ov): continue
            hb_ = self.plane_hull(ov)
            if hb_: out |= self.hull_cells(ov, hb_)
        return out
    def other_level(self, v, ov):
        """s8t424 DECKLEVEL: True when vehicle row ov is on another level than v (a bridge deck over / under it): more than VJAM_DY_M apart in height
        and steeper than DECK_SLOPE from it (no drivable slope)"""
        if not DECKLEVEL_ON or v.get("y") is None or ov.get("y") is None: return False
        dy = abs(ov["y"] - v["y"])
        return dy > VJAM_DY_M and dy > DECK_SLOPE * math.hypot(ov["x"] - v["x"], ov["z"] - v["z"])
    def _rejoin(self, st, v, x, z, now):
        """v59z151 (rule at vnav DYN_EXTRA; FACTS [V FH log]: every VSTUCK cleared goal, path and search - 'VSTUCK Opelblitz at (309.5,463.6)' 00:52:53,
        then 'VPLAN Opelblitz flank: no path after 31429 expansions ... to (218,526)' 00:53:07 and 00:53:23, ok 00:53:25 - 30 s of 'back' / 'path
        planning' for a route it already had): after a stuck the route is kept and only the stretch to its point REJOIN_M on is searched again
        (at most REJOIN_CAP expansions, the cell just learned counts); REJOIN_MAX in a row, a short remaining route or no way back -> the whole
        route as before [D]. -> True when the short search started"""
        pth = st.get("path"); g = st.get("goal")
        if not self.vn or not pth or g is None or st.get("rejoin_n", 0) >= REJOIN_MAX: return False
        acc = 0.0; px, pz = x, z; k = None
        for q_, p_ in enumerate(pth):
            acc += math.hypot(p_[0] - px, p_[1] - pz); px, pz = p_
            if acc >= REJOIN_M: k = q_; break
        if k is None or k >= len(pth) - 1: return False
        mc_ = st.get("plan_mines") or set(); mf_ = st.get("mine_cost")   # s8t432 MINEWAY
        j = self.vn.start(x, z, pth[k][0], pth[k][1], mf_ or (lambda kk, mc_=mc_: None if kk in mc_ else 0.0), max_total=REJOIN_CAP, dyn=self._dyn(v), amph=self.amphibious(v), solid=self._solid(v) | (mc_ if mf_ else set()))
        if j is None: return False
        st["job"] = j; st["path"] = None; st["rejoin_tail"] = list(pth[k + 1:]); st["rejoin_n"] = st.get("rejoin_n", 0) + 1
        st["plan_t"] = now - (REJOIN_FRONT_S if PLANQ_ON else 0.0); st["plan_t0"] = now; st["plan_why"] = "rejoin"; st["dyn_retry"] = st["dyn_retry2"] = st["plain_retry"] = True; self.ctx.inc("crew_rejoin")   # s8t421 PLANQUEUE: a stuck vehicle's short search (REJOIN_CAP) goes first
        return True
    def pocket_back(self, i, v, st, x, z, hull, now):
        """s8t432 POCKETBACK (rule at POCKET_EXP): the last search ran dry at once -> back out along the own track"""
        n_ = st.pop("pocket", None); h_ = st.get("pocket_h")
        if n_ is None or st.get("back_until", 0) > now or not self.came_from(st, x, z, hull, -1.0, now): return False
        if h_ is None or now - h_[0] > POCKET_AGAIN_S: h_ = st["pocket_h"] = [now, 0]
        if h_[1] >= POCKET_N: return False
        h_[1] += 1; st["back_until"] = now + POCKET_S; st["back_why"] = "pocket"; st["back_dir"] = -1.0; st["back_steer"] = 0.0
        st["goal"] = None; st["path"] = None; st["job"] = None; self.ctx.inc("crew_pocket_back")
        if self.ctx.rn("crew_pocket_back") <= 30: self.ctx.log(f"POCKETBACK bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) hd {hull:.0f}: no way on from here ({n_} cells searched) - backs out along its track (#{h_[1]})")
        return True
    def crossing_ahead(self, st, x, z, now):
        """v59z153 CROSSINGS (rule at tank_mission 'TANKS LEAD THE CROSSING'): the first water crossing on the vehicle's route within CROSS_SCAN_M -
        route samples every 4 m on a coarse cell beside or over water (vnav bank / water layer) where the 1 m map is open less than NARROW_W in the
        tightest of 4 directions (the planner's cell route zig-zags, so 'across the route' is not reliable); a run of them (gaps up to 8 m) ->
        dict(d = route metres to its first sample, start, end, key, beyond = route metres after its last) or None. Cached per route for 2 s."""
        vn = self.vn; pth = st.get("path")
        if vn is None or not pth or getattr(vn, "bank", None) is None: return None
        ck_ = (id(pth), len(pth)); c_ = st.get("cross_c")
        if c_ is not None and c_[0] == ck_ and now - c_[1] < 2.0: return c_[2]
        run = None; acc = 0.0; px, pz = x, z; wc = getattr(vn, "wetc", None); done = False; tot_ = 0.0
        for p_ in pth:
            dx_, dz_ = p_[0] - px, p_[1] - pz; L_ = math.hypot(dx_, dz_)
            if not done and L_ > 1e-3:
                n_ = max(1, int(L_ / 4.0))
                for q_ in range(1, n_ + 1):
                    sx_, sz_ = px + dx_ * q_ / n_, pz + dz_ * q_ / n_; d_ = acc + L_ * q_ / n_; k_ = vn.k(sx_, sz_)
                    if run is not None and d_ - run[3] > 8.0: done = True; break
                    if run is None and d_ > CROSS_SCAN_M: done = True; break
                    if k_ is None or not (vn.bank[k_] or (wc is not None and wc[k_])): continue
                    if min(sum(vn.span(sx_, sz_, a_, b_, NARROW_W)) or 99.0 for a_, b_ in ((1.0, 0.0), (0.0, 1.0), (0.707, 0.707), (0.707, -0.707))) >= NARROW_W: continue
                    if run is None: run = [d_, (sx_, sz_), (sx_, sz_), d_]
                    else: run[2] = (sx_, sz_); run[3] = d_
            acc += L_; px, pz = p_
        tot_ = acc
        res = None
        if run is not None:
            res = dict(d=run[0], start=run[1], end=run[2], key=(round(run[1][0] / 8.0), round(run[1][1] / 8.0)), beyond=max(0.0, tot_ - run[3]))
        st["cross_c"] = (ck_, now, res)
        return res
    def _cross_seen(self, name, t, start, horizon, now):
        """v59z153: an own tank's record (time, crossing start) of the same team for a crossing starting within 15 m of 'start', newer than horizon.
        v59z154 (USER 2026-11-21: 'instead of the 150s loss, can you just make it so the truck driver realizes that the tank died when it happens?'):
        one record per tank (its root); a tank that is destroyed or has no driver of this team any more drops out at once - its record goes and
        the crossing it led is noted in cross_gone (time, tank name, why) for the waiting trucks [D]. -> True when a live record matches"""
        d_ = self.__dict__.setdefault(name, {}); gone_ = self.__dict__.setdefault("cross_gone", {}); hit_ = False
        for key_, rec_ in list(d_.items()):
            ts_, st_ = rec_[0], rec_[1]   # v59z155: coming records also carry (nearest distance, its time)
            if now - ts_ > 300.0: d_.pop(key_, None); continue
            if key_[0] != t or now - ts_ >= horizon or math.hypot(st_[0] - start[0], st_[1] - start[1]) >= 15.0: continue
            tv_ = self.veh.v.get(key_[2]) if len(key_) > 2 else None
            if len(key_) > 2:
                why_ = "destroyed" if (tv_ is None or not self.veh.alive(tv_)) else None
                if why_ is None:
                    dr_ = self.driver_of(tv_)
                    if dr_ is None or self.team(dr_) != t: why_ = "left without a driver"
                if why_ is not None:
                    d_.pop(key_, None); gone_[(t, round(st_[0]), round(st_[1]))] = (now, (tv_ or {}).get("name", "tank"), why_, st_); continue
                if len(rec_) >= 4 and now - rec_[3] > CROSS_STALL_S:   # v59z155: alive but no progress toward the crossing - not counted (record kept)
                    gone_[(t, round(st_[0]), round(st_[1]))] = (now, tv_.get("name", "tank"), f"stuck - no progress toward the crossing for {now - rec_[3]:.0f} s ({rec_[2]:.0f} m from it)", st_); continue
            hit_ = True
        return hit_
    def _cross_gone(self, t, start, since):
        """v59z154: (tank name, why) when an own tank heading for / on the crossing at 'start' dropped out after 'since', else None"""
        for (t_, _x, _z), (ts_, nm_, why_, st_) in list(self.__dict__.get("cross_gone", {}).items()):
            if t_ == t and ts_ >= since and math.hypot(st_[0] - start[0], st_[1] - start[1]) < 15.0: return nm_, why_
        return None
    def lane_mouth(self, v, st, x, z, now):
        """v59z216 (FACTS [V sims s310_n31 19:16:10-19:16:50, s310_n33 19:40:51-19:41:40]: M3Grants halted on the 7 m canal bridge to shoot ('halt shot', 'duel', 'face'), turned
        the hull 30-120 deg across it and were stuck there with others behind them - 16 of 18 bridge events; the user's pictures 2 / 3): True while the vehicle is on a bridge deck or in a
        lane that opens within LANE_MOUTH_M ahead or behind and has a route on - at most LANE_MOUTH_S at a time (a blocked one fights where it stands)"""
        if not self.vd_on(v) or not st.get("path"): st.pop("lm_t0", None); return False
        c = st.get("lm")
        if c is None or now - c[0] > 0.25:
            hull = hd_of(v["fx"], v["fz"]); r = False
            if self.in_lane(x, z, hull):
                fx, fz = math.sin(math.radians(hull)), math.cos(math.radians(hull)); deck = False
                try: deck = self.nav is not None and self.nav.is_wet(x, z) and self.vn.fine_open(x, z)
                except Exception: deck = False
                r = deck or not self.in_lane(x + fx * LANE_MOUTH_M, z + fz * LANE_MOUTH_M, hull) or not self.in_lane(x - fx * LANE_MOUTH_M, z - fz * LANE_MOUTH_M, hull)
            c = st["lm"] = (now, r)
        if not c[1]:
            if now - st.get("lm_off", -1e9) > 1.0: st.pop("lm_t0", None)
            return False
        st["lm_off"] = now
        return now - st.setdefault("lm_t0", now) < LANE_MOUTH_S
    def in_lane(self, x, z, hull):
        """v59z151: the vehicle stands in a narrow lane (bridge deck, gap): the 1 m map open less than NARROW_W across its hull"""
        if not self.vn: return False
        l_, r_ = self.vn.span(x, z, math.cos(math.radians(hull)), -math.sin(math.radians(hull)), NARROW_W)
        return 0.0 < l_ + r_ < NARROW_W
    def _cap_push_ok(self, v, near_, t, now, x, z):
        """v59z194 TANK CAPTURE UNDER LIGHT FIRE (USER Anzio 2026-11-27: 'I single handedly won the game for the Allies. Check my log ... my flanks
        with the M3 Grant'). FACTS [V bf42brain.log / humans_round.json]: the Allies stood at 100 tickets vs 290 at 10:46:25, bleeding 72/min with
        both open points Axis-held; the player's Grant drove into the radiobunker (1301,1534) at 38 % hp with 3 known Axis soldiers within 50 m
        (HUMANVEH 'enemy inf known 3/3/9') and took it in 17 s (CPCAP 1 -> 0 10:46:39, 0 -> 2 10:46:56); with o_bunker retaken the Axis bled
        55-66/min and lost 230 tickets in 3 min; 10:49:39 it neutralised axis_BASE_trainsation the same way (1 known soldier within 50 m). The
        CAPOPP rule turns away at ANY known enemy within CAPOPP_CLEAR_M. Now a tank / tank destroyer (not an APC / jeep) at >= CAPOPP_HP_F of its
        hp still drives in when the known enemies within CAPOPP_CLEAR_M are at most CAPOPP_INF_N soldiers with no anti-tank weapon, and no
        known enemy armour / AT gun is within CAPOPP_ARM_M [D]"""
        if self.role(v) not in ("tank", "td"): return False
        hp_, hm_ = v.get("hp"), v.get("hpmax")
        if hp_ is None or not hm_ or hp_ < CAPOPP_HP_F * hm_: return False
        sol_ = [e for e in near_ if e[2] == "soldier"]
        if len(sol_) > CAPOPP_INF_N or any(e[4] for e in sol_): return False   # (a stationary MG / AA nest or a jeep near is no reason to turn away)
        for e in self.known_enemies(t, now):
            if e[2] != "vehicle" or math.hypot(e[0] - x, e[1] - z) > CAPOPP_ARM_M: continue
            if (self.veh.v.get(e[3]) or {}).get("vtype") in HUNT_TYPES + ("VTATGun",): return False
        return True
    def cas_half(self, v):
        """v59z214: degrees the driver's gun turns to each side of the hull when its traverse is limited (casemate / hull gun), None for a turret"""
        c = self.__dict__.setdefault("_cas_h", {}); n = (v.get("name") or "").lower()
        if n not in c:
            y = ((self.seats(v) or [{}])[0].get("yaw") or {}); mn, mx = y.get("min") or 0.0, y.get("max") or 0.0
            c[n] = None if ((mn == 0.0 and mx == 0.0) or mx - mn >= 300.0 or not ((self.seats(v) or [{}])[0].get("weapons"))) else min(abs(mn), abs(mx))
        return c[n]
    def cas_duel(self, i, v, st, tgt, role, now):
        """v59z214 (rule at CAS_ON): True while this limited-traverse gun fights the armour it aims at from the halt"""
        if not CAS_ON or role not in ("tank", "td"): return False
        h = self.cas_half(v)
        if h is None or h > CAS_HALF_MAX: return False
        ok = False
        if tgt is not None and tgt.get("armour") and not tgt.get("ship") and tgt.get("key") in self.veh.v and (self.veh.v[tgt["key"]].get("vtype") not in CAS_SKIP_VT):
            k = tgt["key"]; d = math.hypot(tgt["x"] - v["x"], tgt["z"] - v["z"]); cs = st.get("cas_seen")
            if tgt.get("seen"): cs = st["cas_seen"] = (k, now)
            if d <= (CAS_DUEL_M if role == "td" else CAS_TANK_M) and cs is not None and cs[0] == k and now - cs[1] <= CAS_HOLD_S: ok = True
            elif role == "td" and d <= CAS_KNOWN_M and self.armed_at(self.veh.v[k], v):
                kn = st.get("cas_kn")
                if kn is None or kn[0] != k or now - kn[1] > CAS_KNOWN_OFF_S: kn = st["cas_kn"] = (k, now)
                ok = now - kn[1] <= CAS_KNOWN_S
            if ok: st["cas_brg"] = (hd_of(tgt["x"] - v["x"], tgt["z"] - v["z"]), now)
        if ok and now < st.get("cas_off", 0.0): return False
        if not ok: st.pop("cas_t0", None); st.pop("cas_turn", None); return False
        if st.get("cas_t0") is None:
            st["cas_t0"] = now; self.ctx.inc("crew_cas_duel")
            if self.ctx.rn("crew_cas_duel") <= 60: self.ctx.log(f"CASDUEL bot{i} {v.get('name')} halts and faces {tgt.get('name', tgt['key'])} {d:.0f} m {'SEEN' if tgt.get('seen') else 'known'}, {wrap(st['cas_brg'][0] - hd_of(v['fx'], v['fz'])):+.0f} deg off the hull (gun +-{h:.0f})")
        elif now - max(st["cas_t0"], st.get("main_t", -1e9)) > CAS_MAX_S:
            st["cas_off"] = now + CAS_OFF_S; st.pop("cas_t0", None); self.ctx.inc("crew_cas_dropped")
            if self.ctx.rn("crew_cas_dropped") <= 40: self.ctx.log(f"CASDUEL bot{i} {v.get('name')} dropped for {CAS_OFF_S:.0f} s: no shot in {CAS_MAX_S:.0f} s")
            return False
        self.ctx.inc("crew_cas_ticks"); return True
    def cas_turn(self, v, st, hull, x, z, now):
        """v59z214 -> (steer, throttle) that puts the hull on st['cas_brg'] within half the traverse: brake, then turn (forward gear, the other one when
        the hull does not come round), then nothing"""
        h = self.cas_half(v) or 8.0; e = wrap(st["cas_brg"][0] - hull); vf = v.get("vx", 0.0) * v.get("fx", 0.0) + v.get("vz", 0.0) * v.get("fz", 0.0)
        if abs(vf) > CAS_BRAKE_V:
            if st.get("cas_turn") is not None and vf * st.get("cas_gear", 1.0) > 0.0: st["cas_gear"] = -st.get("cas_gear", 1.0)   # rolling away while it turns: on in the other gear
            st["why"] = "duel brake"; return 0.0, (-1.0 if vf > 0 else 1.0)
        lim = max(CAS_FACE_MIN, 0.5 * h)
        if st.get("cas_turn") is None and abs(e) > max(lim, h - 1.5): st["cas_turn"] = (abs(e), now)
        if st.get("cas_turn") is None: st["why"] = "duel"; return 0.0, 0.0
        e_s = e - st.get("hrate", 0.0) * STEER_LEAD_S
        if abs(e) <= lim or e * e_s <= 0.0:   # there, or the hull's own swing brings it there
            if abs(e) <= lim: st["cas_turn"] = None
            st["why"] = "duel"; return 0.0, 0.0
        ct = st["cas_turn"]; g = st.get("cas_gear", 1.0)
        if now - ct[1] > CAS_TURN_S:
            if ct[0] - abs(e) < CAS_TURN_DEG: g = st["cas_gear"] = -g; self.ctx.inc("crew_cas_gear")
            st["cas_turn"] = (abs(e), now)
        if not self.clear_dir(x, z, hull, g):
            if self.clear_dir(x, z, hull, -g): g = st["cas_gear"] = -g
        st["why"] = "duel turn"; self.ctx.inc("crew_cas_turn")
        sg = 1.0 if e_s > 0 else -1.0
        return sg * max(0.5, min(1.0, abs(e_s) / STEER_FULL_DEG)) * self._sign(v, 1 if g > 0 else -1), g
    def _lane_stop(self, st, x, z, dcp, now):
        """s8t435 LANEBOOK (FACT [sim s435b 20:39:02-20:40:57]: an M35Open's driver got out at (1143,622), the end of the Razorback bridge, 24 m from the flag: it was shut for 115 s; a Patton held the point
        at (1134,632), 10 m from that end): a vehicle that could stop at its point stands within LANE_CLEAR_M of a one-lane stretch -> True = it drives on toward the flag first (LANE_DROP_S at most)"""
        lb_ = getattr(getattr(self, "vdrv", None), "lb", None)
        if lb_ is None or dcp < 6.0 or not (st.get("path") or st.get("job")) or not lb_.near(x, z, LANE_CLEAR_M): return False
        q = st.get("drop_lane")
        if q is None or now - q[1] > 30.0: q = st["drop_lane"] = [now, now]; self.ctx.inc("lanebook_nodrop")
        q[1] = now; return now - q[0] < LANE_DROP_S
    def _cap_opp(self, i, v, st, t, now):
        """v59z102 (rule at CAPOPP_M) -> (goal, halt) while this vehicle takes a point it passes, else None"""
        cps = self.cp_list(); own = self.cps.owner if self.cps is not None else {}
        if not cps or t not in (1, 2): return None
        x, z = v["x"], v["z"]; co = st.get("capopp")
        if co is not None:
            c = cps.get(co["cp"]); mine_ = own.get(co["cp"]) == t
            if c is None or mine_ or now - co["t0"] > CAPOPP_S:
                st.pop("capopp", None); st["capopp_cool"] = (co["cp"], now + (0.0 if mine_ else CAPOPP_COOL_S)); self.ctx.inc("crew_capopp_done" if mine_ else "crew_capopp_timeout")
                if self.n_log < 600: self.n_log += 1; self.ctx.log(f"CAPOPP bot{i} {v.get('name')} {co['cp']}: {'captured' if mine_ else 'not captured'} after {now - co['t0']:.0f} s - on with its mission")
                return None
        best = None
        if co is None:   # (the cheap test first: most ticks no such point is near)
            only_ = getattr(self.ctx, "cp_only", None) or {}; cool = st.get("capopp_cool")
            for n, c in cps.items():
                if own.get(n) == t or (self.capturable is not None and n not in self.capturable) or only_.get(n) not in (None, 0, t): continue
                if cool and cool[0] == n and now < cool[1]: continue
                if self.role(v) == "td" and ((getattr(self.ctx, "cmd_est", None) or {}).get(t) or {}).get(n, 0.0) >= CAPOPP_TD_EST: self.ctx.inc("crew_capopp_td_est"); continue   # v59z214: 00:27:46 the StuG drove at o_bunker, 14 men there
                d = math.hypot(c[0] - x, c[1] - z)
                if d <= c[2] + CAPOPP_M and (best is None or d < best[0]): best = (d, n)
            if best is None: return None
        near_ = [e for e in self.known_enemies(t, now) if math.hypot(e[0] - x, e[1] - z) < CAPOPP_CLEAR_M]
        if near_ and not self._cap_push_ok(v, near_, t, now, x, z):
            if co is not None: self.ctx.inc("crew_capopp_enemy")
            return None   # an enemy near: the mission (fight / cover / stand-off) decides
        if near_: self.ctx.inc("crew_capopp_push")
        if co is None:
            co = st["capopp"] = dict(cp=best[1], t0=now); self.ctx.inc("crew_capopp")
            if self.n_log < 600: self.n_log += 1; self.ctx.log(f"CAPOPP bot{i} {v.get('name')} passes {best[1]} ({best[0]:.0f} m, owner {own.get(best[1])}, no known enemy within {CAPOPP_CLEAR_M:.0f} m) -> into its capture radius until it is ours")
        c = cps[co["cp"]]
        if math.hypot(c[0] - x, c[1] - z) < c[2] * CAP_SPREAD_F and not self._lane_stop(st, x, z, math.hypot(c[0] - x, c[1] - z), now): self.ctx.inc("crew_capopp_hold"); return None, True
        return (c[0], c[1]), False
    def goal_bad(self, st, g, now):
        """v59z51 (USER s8t95 pic: a Sherman 'sat on the edge of the beach and did nothing'. FACT [V s8t95 log 22:28:51-22:29:41]: bot29's Sherman
        stood at (829.7,1086.6), hull pitch -20, for 48 s: ELEVMOVE kept choosing climb goals up the cliff toward soldiers 19-32 m above it
        ('needs el +28..+48', limits +20/-5) and every one was 'no path after 7900-8070 expansions', path None): a goal within BADGOAL_M of a
        goal the planner found unreachable in the last BADGOAL_S is skipped [D]"""
        return any(now - q[2] < BADGOAL_S and math.hypot(q[0] - g[0], q[1] - g[1]) < BADGOAL_M for q in st.get("badg") or [])
    def plan_step(self, st, budget):
        j = st.get("job")
        if not j: return
        if self.vn.step(j, budget):
            st["job"] = None; st["path"] = list(j["path"][1:]) if j["path"] else None
            if st["path"]: st.pop("nopath_t0", None)   # v59z178: see JEEP_NOPATH_EXIT_S
            tail_ = st.pop("rejoin_tail", None)
            if tail_ is not None:   # v59z151: a short search back onto the route after a stuck (see _rejoin)
                if st["path"] and j["why"] == "ok": st["path"] = st["path"] + tail_; self.ctx.inc("crew_rejoin_ok")
                else: st["path"] = None; st["goal"] = None; self.ctx.inc("crew_rejoin_fail")   # no way back onto it: the whole route is planned again
                return
            if st.get("goal") is None:   # v59z114 (FACT [V sim Iwo_Jima]: 'CREW tick exception TypeError NoneType is not subscriptable' right after 'VJEEP BlackMedal target
                st["path"] = None; self.ctx.inc("crew_plan_goal_gone"); return   # point ...' - a mission cleared the goal while its route search ran; the lines below read st['goal']): the route is for a goal that is gone
            self.ctx.inc("crew_plan_" + (j["why"] or "x"))
            if st["path"] or not j["why"] or j["why"].startswith("ok"):   # v59z215: a route that ends far from its goal (the goal lies in blocked ground)
                pe_ = st["path"][-1] if st["path"] else j["start_xz"]; sh_ = math.hypot(pe_[0] - st["goal"][0], pe_[1] - st["goal"][1])
                if sh_ > PLAN_SHORT_M:
                    self.ctx.inc("crew_plan_short")
                    if self.ctx.rn("crew_plan_short") <= 40: self.ctx.log(f"VPLANSHORT {st.get('name')} {st.get('plan_why')}: the route to ({st['goal'][0]:.0f},{st['goal'][1]:.0f}) ends at ({pe_[0]:.0f},{pe_[1]:.0f}), {sh_:.0f} m short")
            rs_ = self.vn.road_share([j["start_xz"]] + st["path"]) if st["path"] else None   # s8t426 ROADS
            if self.n_log < 400: self.n_log += 1; self.ctx.log(f"VPLAN {st.get('name')} {st.get('plan_why')}{'' if rs_ is None else f' ({100 * rs_:.0f}% on roads)'}: {j['why']} after {j['n']} expansions (waited {time.time() - st.get('plan_t0', time.time()):.1f} s), {len(st['path'] or [])} points to ({st['goal'][0]:.0f},{st['goal'][1]:.0f}) from ({j['start_xz'][0]:.0f},{j['start_xz'][1]:.0f}) first {[(round(p[0]), round(p[1])) for p in (st['path'] or [])[:3]]}")   # v53k first points
            if not st["path"] and j["why"] == "cap" and not st.get("plain_retry"):
                # v59z102 (USER Market Garden test 8: 'The jeeps still are idling in main. I noticed the behavior starts after the round has been
                # ongoing for a few minutes'; a Tiger 'sitting still' under bazooka fire. FACTS [V test 8 log]: the base jeeps were CREWED and
                # stood - 'VDRV bot60 Willy jeep mode flank pos (1065.7,1663.9) spd 0.0 ... path planning ... why halt' from 14:11 to the end;
                # 'VPLAN Willy flank: cap after 60001 expansions, 0 points' 87x against 5 routes found, Kubelwagen 50 against 6, Wespe battery
                # 57 against 2, PanzerIV 15 against 71 (400 logged lines). Plans that ended with no route after all retries: 125 of 424 (test 7:
                # 152 of 687, test 5: 110 of 652). The route cost adds JEEP_THREAT_W 8 / TANK_THREAT_W per metre within 200 m of every enemy
                # the team knows - a few minutes into a round that covers the map, the search loses its direction and runs into its 60000
                # limit; the two retries kept the same cost. bot11's Tiger: 'path planning' with thr 0 from 14:12:34 to 14:13:14 while an AT
                # soldier 34 m away hit it three times): a search that hits the limit is run again at once WITHOUT the threat cost and without
                # other vehicles' footprints (own / known mines stay blocked) - the shortest route beats standing still [D]
                st["plain_retry"] = True; sx, sz = j["start_xz"]; gx_, gz_ = j["goal_xz"]; mc_ = st.get("plan_mines") or set(); mf_ = st.get("mine_cost")   # s8t432 MINEWAY
                cf_ = st.get("plan_steep"); pf_ = mf_ or (lambda k, mc_=mc_: None if k in mc_ else 0.0)
                if cf_ is not None: pf_ = (lambda k, pf_=pf_, cf_=cf_: None if cf_(k) is None else pf_(k))   # s8t434 CLIMBCAP
                j4 = self.vn.start(sx, sz, gx_, gz_, pf_, dyn=set(), amph=j.get("wc") is not None, solid=mc_ if mf_ else None); self.ctx.inc("crew_plan_plain")
                if j4 is not None: st["job"] = j4; st["path"] = None; return
            if not st["path"] and j["why"] in ("no path", "cap") and (not j.get("dyn") or j.get("dyn_cost") or st.get("dyn_retry2")):   # v59z51: remember an unreachable goal (goal_bad); v59z56: after the last retry
                bg_ = st.setdefault("badg", []); bg_.append((st["goal"][0], st["goal"][1], time.time())); del bg_[:-8]; self.ctx.inc("crew_goal_unreachable")
            if not st["path"] and j["why"] in ("no path", "cap") and j.get("dyn") and not j.get("dyn_cost") and not st.get("dyn_retry"):   # 'cap': an enclosed goal on a big map (fixtest Tobruk)
                # v59z26 (offline sim: PanzerIV at its spawn 'no path after 1 expansions' 80x - every neighbour cell of its start lay inside the
                # parked Kubelwagen's VEH_BLOCK_R; fixtest Tobruk: a Sherman parked 2 m from ALLIES_BASE_SECONDLINE_left closed that goal to every
                # other vehicle): one re-plan per plan() with the other vehicles' cells near the own start and near the goal opened [D]
                st["dyn_retry"] = True; sx, sz = j["start_xz"]; gx_, gz_ = j["goal_xz"]; rr_ = VEH_BLOCK_R + 2.0 * self.vn.c
                j2 = self.vn.start(sx, sz, gx_, gz_, j["extra"], dyn=j["dyn"] - self.vn.cells_around(sx, sz, rr_) - self.vn.cells_around(gx_, gz_, rr_), amph=j.get("wc") is not None, solid=st.get("plan_mines") if st.get("mine_cost") else None)   # s8t432: solid
                self.ctx.inc("crew_plan_dynretry")
                if j2 is not None: st["job"] = j2; return
            if not st["path"] and j["why"] in ("no path", "cap") and j.get("dyn") and not j.get("dyn_cost") and st.get("dyn_retry") and not st.get("dyn_retry2"):
                # v59z56 (offline sim Iwo Jima: BlackMedal 'no path after 10399 expansions' BigBASE -> TopBASE while the empty grid plans it in 1217):
                # a vehicle standing on a one-lane road (Suribachi's) closed it to every other vehicle for good; last retry without other vehicles'
                # footprints (vehicle_avoid / VEH_STOP_M handle them on the way) [D]
                st["dyn_retry2"] = True; sx, sz = j["start_xz"]; gx_, gz_ = j["goal_xz"]
                j3 = self.vn.start(sx, sz, gx_, gz_, j["extra"], dyn=set(), amph=j.get("wc") is not None, solid=st.get("plan_mines") if st.get("mine_cost") else None); self.ctx.inc("crew_plan_dynretry2")
                if j3 is not None: st["job"] = j3; return
            if not st["path"]:
                st["path"] = None; st["noplan"] = time.time(); st.setdefault("nopath_t0", time.time())   # v59z178: no route since
                if POCKET_ON and j["why"] == "no path" and j["n"] <= POCKET_EXP and j.get("wc") is None and (st.get("mine_cost") or not st.get("plan_mines")): st["pocket"] = j["n"]   # s8t432
                if j["why"] == "no path" and self.ctx.stats.get("vplan_nopath_diag", 0) < 40:   # v59z139: why a route is missing (mines / cells closed this round / amphibious)
                    self.ctx.inc("vplan_nopath_diag"); mc_ = st.get("plan_mines") or set()
                    self.ctx.log(f"VPLANDIAG {st.get('name')}: no path after the retries - mine cells {len(mc_)}, cells closed this round {getattr(self.vn, 'round_closed', 0)} (all closures {self.vn.stuck_closed}), "
                                 f"opened {len(self.vn.opened)}, amphibious {j.get('wc') is not None}, extra {'yes' if j.get('extra') else 'no'}, start ({j['start_xz'][0]:.0f},{j['start_xz'][1]:.0f}) goal ({j['goal_xz'][0]:.0f},{j['goal_xz'][1]:.0f})")
    # ---------------------------------------------------------------- boarding (on foot)
    def on_use(self, d):
        p = d.split()
        try: self.use_rep[int(p[1])] = (" ".join(p[2:]), time.time())
        except (IndexError, ValueError): return
        try: self._seat_log(int(p[1]), " ".join(p[2:]))
        except Exception as e: self.ctx.inc("boardseat_exc"); self.ctx.log(f"BOARDSEAT log error {e!r}") if self.ctx.stats["boardseat_exc"] <= 3 else None
    def _ew(self, v, pos):
        """vehicle-local entry position -> world (x, z) (same transform as entry_point, back 0)"""
        n = math.hypot(v["fx"], v["fz"]) or 1.0; fx, fz = v["fx"] / n, v["fz"] / n; rx, rz = fz, -fx
        return (v["x"] + rx * pos[0] + fx * pos[2], v["z"] + rz * pos[0] + fz * pos[2])
    def _seat_log(self, i, rep):
        """v53g (USER 2026-11-01: confirm bots enter vehicles, esp. tank drivers): one BOARDSEAT line per DLL 'use' reply of a bot with a BOARD plan:
        wanted seat, the reply (pco = the seat object the game put the bot in; '= root' -> the driver seat [D: the driver's seat object IS the vehicle
        root, REFERENCE 9 s7t1] is read from the bot's B row afterwards: BOARDSEAT ... SEATED line; the reply's pco is NOT the seat - s7t3: driver and
        gunner of one Priest both got pco 0x18759250, root 0x18759134), who sits where (crew member -> 'drv' when its B 25 == root, else its seat object + gun yes/no), and the bot's
        distance to every entry point of the vehicle data vs that entry's radius (0x546340 picks the nearest FREE seat whose entry is in range)."""
        pl = self.ctx.plan.get(i)
        if "entered" in (rep or ""): self.ctx.__dict__.setdefault("exit_t", {})[i] = time.time()   # s8t368 EXITALIVE (rule at spawnsel.EXIT_ALIVE_ON): seated - his row goes
        if not pl or pl.get("state") != "BOARD" or self.ctx.stats.get("boardseat_log", 0) >= 400: return
        self.ctx.inc("boardseat_log"); v = self.veh.v.get(pl["root"]); b = self.ctx.bots.get(i) or {}
        if v is None: self.ctx.log(f"BOARDSEAT bot{i} wanted {pl.get('seat')} reply '{rep}' vehicle not in the list"); return
        def ih(a):
            try: return int(str(a), 16)
            except (TypeError, ValueError): return None
        gave = ""
        if "entered" in rep: self.seat_wait[i] = (time.time(), pl.get("seat"), v["name"], v["root"]); gave = " (seat: see SEATED line)"
        occ = []
        for c in v.get("crew") or []:
            if c == "H": occ.append("human"); continue
            bc = self.ctx.bots.get(c) or {}
            occ.append(f"bot{c}:" + ("drv" if ih(bc.get("veh")) == ih(v["root"]) else "drv(native, kind 1)" if bc.get("kind") == 1 else f"{bc.get('veh')}/gun {'y' if bc.get('gun') is not None else 'n'}"))
        d = self.data(v); ents = []
        for e in d.get("entry_pts") or []:
            wx, wz = self._ew(v, e["pos"]); ents.append(f"drv {math.hypot(wx - b.get('x', 0), wz - b.get('z', 0)):.1f}/{e.get('radius', '?')}@({wx:.1f},{wz:.1f})")   # v59n: + world xz (vs DLL E{p})
        for si, st in enumerate((d.get("seats") or [])[1:], 1):
            for e in self._seat_es(st, self._seatpos_on(v)):   # v59z251 seatpos
                wx, wz = self._ew(v, e["pos"]); ents.append(f"s{si}:{st.get('role', '?')} {math.hypot(wx - b.get('x', 0), wz - b.get('z', 0)):.1f}/{e.get('radius', '?')}@({wx:.1f},{wz:.1f})")
        self.ctx.inc("boardseat_" + ("entered" if gave else (rep.split()[-1][:12] if rep else "x")))
        self.ctx.log(f"BOARDSEAT bot{i} {v['name']} wanted {pl.get('seat')} reply '{rep}'{gave} | seats {len(d.get('seats') or [])} crew [{', '.join(occ) or '-'}]"
                     f" | bot at ({b.get('x', 0):.1f},{b.get('z', 0):.1f}) veh at ({v['x']:.1f},{v['z']:.1f}) fwd ({v.get('fx', 0):.2f},{v.get('fz', 0):.2f}) spd {v.get('speed', 0):.1f} | entry dist/radius {'; '.join(ents) or '-'}")
    def burning(self, v, now=None):
        """v59z167 NO SEAT IN A VEHICLE THAT IS ABOUT TO BE LEFT (USER 2026-11-22: 'R75 seat swapping ... look into this'. FACTS [V 15:50 log]: bot15 /
        bot56 boarded the R75 at 'hp 10.189/40.0' (25.5 %) 8x in 17 s, each time 'SEATEXIT ... vehicle health 25.5 % (burning below 26 %)' 0-1 s
        later, 'CIRCLE bot15 ... +571 deg in 12 s'; [V 17:00 log] bot5 boarded a Ho 229 at 24.1 % and left after 1 s, same rule): True when v's
        health is at / below bf42brain.seat_exit_tick's level (critical / hp + 0.005, at least SEAT_EXIT 0.02; submarines never).
        s8t361 BURNHP (switch burnhp, facts at BURNHP_ON): the lower of the V row and the B rows of the men aboard / the bail reading, BURN_BOARD_MARGIN
        above that level, and BURN_REBOARD_S after a bot left it on its health (note_bail)"""
        if v is None or v.get("vtype") == "VTSubmarine": return False
        f = self.veh.frac(v)
        if BURNHP_ON: return self._burn_hp(v, f, now)
        if f is None: return False
        d = self.data(v) or {}
        return f <= max(0.02, (d["critical"] / d["hp"] + 0.005) if d.get("critical") and d.get("hp") else 0.02)
    def _burn_hp(self, v, f, now=None):
        """s8t361 BURNHP (rule at BURNHP_ON): burning(v) with the switch on; f = the V-row health fraction (None = unknown)"""
        lim = 0.02
        try:
            now = time.time() if now is None else now
            d = self.data(v) or {}
            lim = max(0.02, (d["critical"] / d["hp"] + 0.005) if d.get("critical") and d.get("hp") else 0.02)
            old_ = f is not None and f <= lim   # the v59z167 answer
            bl_ = (self.__dict__.get("bail_t") or {}).get(v.get("root"))
            if bl_ is not None and f is not None and len(bl_) > 2 and bl_[2] is not None and f > max(bl_[1] or 0.0, bl_[2]) + BURN_RISE_F:
                # s8t361 review BURNHP REPAIRED (facts / rule at BURN_RISE_F): the V row rose above its bail reading - repaired / respawned
                self.__dict__["bail_t"].pop(v.get("root"), None); self.ctx.inc("crew_burnhp_clear"); self.ctx.inc("crew_burnhp_clrlog")
                if self.ctx.rn("crew_burnhp_clrlog") <= BURN_LOG_N:
                    self.ctx.log(f"BURNHP {v.get('name')} {v.get('root')} at ({v.get('x', 0):.0f},{v.get('z', 0):.0f}): bail {now - bl_[0]:.0f} s ago forgotten - V row {100 * f:.1f} %, "
                                 f"{100 * bl_[2]:.1f} % at the bail (B row {'-' if bl_[1] is None else f'{100 * bl_[1]:.1f} %'}) - repaired / respawned")
                bl_ = None
            why_ = None; fs_ = [] if f is None else [f]
            if bl_ is not None and now - bl_[0] < BURN_REBOARD_S: why_ = f"its crew bailed {now - bl_[0]:.0f} s ago"
            else:
                for c in self.crew_bots(v):
                    bh_ = (self.ctx.bots.get(c) or {}).get("vhp")
                    if isinstance(bh_, (int, float)) and 0.0 <= bh_ <= 1.5: fs_.append(float(bh_))
                if bl_ is not None and bl_[1] is not None and now - bl_[0] < BURN_HP_MEM_S: fs_.append(bl_[1])
                if fs_ and min(fs_) <= lim + BURN_BOARD_MARGIN: why_ = f"health {100 * min(fs_):.1f} % (V row {'-' if f is None else f'{100 * f:.1f} %'})"
            if why_ is None: return False
            if not old_:   # refused by this rule alone
                self.ctx.inc("crew_burnhp_refuse"); bg_ = self.__dict__.setdefault("_burn_log", {})
                if now - bg_.get(v.get("root"), -1e9) > BURN_REBOARD_S:
                    bg_[v.get("root")] = now; self.ctx.inc("crew_burnhp_log")
                    if self.ctx.rn("crew_burnhp_log") <= BURN_LOG_N:
                        self.ctx.log(f"BURNHP {v.get('name')} {v.get('root')} at ({v.get('x', 0):.0f},{v.get('z', 0):.0f}): not boarded - {why_}, exit line {100 * lim:.1f} % + {100 * BURN_BOARD_MARGIN:.0f} %")
            return True
        except Exception:
            self.ctx.inc("crew_burnhp_exc")
            return f is not None and f <= lim
    def note_bail(self, v, now, hp=None):
        """s8t361 BURNHP (rule at BURNHP_ON): bf42brain.seat_exit_tick calls this when a bot starts to leave v on its health (hp = his B-row vhp) ->
        burning(v) for BURN_REBOARD_S, the reading for BURN_HP_MEM_S (the lowest of one bail). s8t361 review: bail_t[root] = (t, B-row reading,
        V-row reading - the highest of one bail; BURN_RISE_F). Never raises"""
        if not BURNHP_ON: return
        try:
            r_ = v.get("root") if isinstance(v, dict) else None
            if r_ is None: return
            bt_ = self.__dict__.setdefault("bail_t", {}); o_ = bt_.get(r_)
            h_ = float(hp) if isinstance(hp, (int, float)) and 0.0 <= hp <= 1.5 else None
            if o_ is not None and o_[1] is not None and now - o_[0] < BURN_REBOARD_S and (h_ is None or o_[1] < h_): h_ = o_[1]
            fv_ = self.veh.frac(v); fv_ = float(fv_) if isinstance(fv_, (int, float)) and 0.0 <= fv_ <= 1.5 else None   # s8t361 review (rule at BURN_RISE_F)
            if o_ is not None and len(o_) > 2 and o_[2] is not None and now - o_[0] < BURN_REBOARD_S and (fv_ is None or o_[2] > fv_): fv_ = o_[2]
            bt_[r_] = (now, h_, fv_); self.ctx.inc("crew_burnhp_bail")
            if len(bt_) > 300:
                for k_ in [k_ for k_, q_ in bt_.items() if now - q_[0] > BURN_HP_MEM_S]: bt_.pop(k_, None)
        except Exception: self.ctx.inc("crew_burnhp_exc")
    def _craft_team_old(self, W, t, ot):
        """the v59z58 test of want_board's ship-craft loop (switch craftteam 0): True = 'other team / player'"""
        return ot != t or any(((c == "H") and CRAFT_VT[W["vtype"]] != "lcvp") or (c != "H" and self.team(c) not in (t, None)) for c in W.get("crew") or []) or any(CRAFT_VT[W["vtype"]] != "lcvp" or self.team(c) not in (t, None) for c in W.get("pcrew") or [])
    def _craft_team(self, i, W, S, t, ot, now):
        """s8t361 CRAFTTEAM (rule at CRAFTTEAM_ON): why craft W on ship S is not offered to bot i of team t on team grounds - 'other team' / 'player
        aboard' - or None; ot = want_board's own_team(W), else the ship's. An error = the old test"""
        try:
            lc_ = CRAFT_VT.get(W.get("vtype")) == "lcvp"; ht_ = getattr(getattr(self.veh, "human", None), "team", None)
            occ_ = []; known_ = []; player_ = False
            for c in W.get("crew") or []:
                if c == "H":
                    occ_.append(f"H:{ht_}"); player_ = player_ or not lc_
                    if ht_ in (1, 2): known_.append(ht_)
                else:
                    tc_ = self.team(c); occ_.append(f"bot{c}:{tc_}")
                    if tc_ in (1, 2): known_.append(tc_)
            for c in W.get("pcrew") or []:   # other human players (s8t347)
                tc_ = self.team(c); occ_.append(f"P{c}:{tc_}"); player_ = player_ or not lc_
                if tc_ in (1, 2): known_.append(tc_)
            if not known_ and (W.get("crew") or W.get("pcrew")) and W.get("team") in (1, 2): known_.append(W["team"])   # s8t361 review: men of unknown team aboard (another human player's row) - the craft's V-row team, as own_team read it
            st_ = self.own_team(S) if S is not None else None
            if known_: ot_ = next((k for k in known_ if k != t), t)   # an occupant of another team decides; teammates / the player of this team never refuse
            elif st_ in (1, 2): ot_ = st_                             # nobody of a known team aboard: a craft on this ship is the ship's
            else: ot_ = ot if ot in (1, 2) else None                   # else own_team; unknown does not refuse
            why_ = "other team" if (ot_ is not None and ot_ != t) else ("player aboard" if player_ else None)
            old_ = self._craft_team_old(W, t, ot)
            if why_ is not None or old_:
                k_ = why_ or "offered"
                self.ctx.inc("crew_craftteam_" + ("allow" if why_ is None else why_.split()[0]))
                lg_ = self.__dict__.setdefault("_ct_log", {})
                if now - lg_.get((W.get("root"), k_), -1e9) > CT_LOG_EVERY_S:
                    lg_[(W.get("root"), k_)] = now; self.ctx.inc("crew_craftteam_log")
                    if self.ctx.rn("crew_craftteam_log") <= CT_LOG_N:
                        self.ctx.log(f"CRAFTTEAM bot{i} on {(S or {}).get('name')}: {W.get('name')} {W.get('root')} " + (f"refused - {why_}" if why_ else "offered (the old rule refused it)")
                                     + f" | bot team {t}, aboard [{', '.join(occ_) or '-'}], craft own_team {ot} (V-row team {W.get('team')}, last crew team "
                                     + f"{(getattr(self.veh, 'last_team', None) or {}).get(W.get('root'))}), ship team {st_}")
            return why_
        except Exception:
            self.ctx.inc("crew_craftteam_exc")
            try: return "other team / player" if self._craft_team_old(W, t, ot) else None
            except Exception: return "other team / player"
    def gun_plane_seats(self, i, b, t, now, air_, rmax=BOARD_BASE_M):
        """s8t372 BOMBER GUNNERS (USER Battle of Britain test 2026-12-08: 'The bots did not seem to be fully manning the JU88 (it has 3 gunner
        positions)'. FACTS [V bf42brain.log 20:18-20:20]: every Ju88 'GUNNER ... takeoff after 6 s (nobody coming), crew [pilot]' - air.gunner_wait
        waits for gunners, but on land nothing offered a plane's gunner seat (trans_seats: transports only; the SBD gunner came from the carrier
        deck rule free_on_ship); [V replay 8h4sbcea4g]: human Ju88s flew with 2-4 aboard in 14 of 28 sorties). RULE [D]: an own plane with a pilot
        aboard, standing still, not a transport, with a free gunner seat (crew + men walking to it < 1 + gunner seats) within rmax -> its gunner
        seat is offered (the passenger tier, after an empty plane's cockpit). Switch planegun (0 = none) -> [(m, plane)]"""
        out = []
        for W in self.veh.v.values():
            if W.get("vtype") not in PLANE_VTS or not (W.get("crew") or W.get("pcrew")) or (W.get("speed") or 0.0) > 1.0 or not self.veh.alive(W) or self.burning(W): continue
            if air_.is_transport(W) or self.own_team(W) != t or now - self.refused.get(W["root"], -1e9) < 60.0: continue
            ng_ = air_.gun_seats(W)
            if ng_ < 1: continue
            d = math.hypot(W["x"] - b["x"], W["z"] - b["z"])
            if d > rmax: continue
            if self.driver_of(W) is None and not self.person_drives(W): continue   # a pilot must be aboard (else the cockpit offer, not a gun seat)
            claims = sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"])
            if len(W.get("crew") or []) + len(W.get("pcrew") or []) + claims >= 1 + ng_: continue
            out.append((d, W))
        return out
    def trans_seats(self, i, b, t, now, air_, rmax=BOARD_BASE_M):
        """v59z136 -> [(m, plane)] own crewed transport planes standing still within rmax (BOARD_BASE_M; v59z190: WET_RIDE_M for a man whose way
        crosses a sea) with a free seat (bot i has a parachute)"""
        out = []; hr_ = None
        for W in self.veh.v.values():
            if W.get("vtype") not in PLANE_VTS or not (W.get("crew") or W.get("pcrew")) or (W.get("speed") or 0.0) > 1.0 or not self.veh.alive(W) or self.burning(W): continue
            # s8t421 HELI3 RIDES (facts and rule at brainlib/heli.py HELI3: nobody boarded a helicopter - this offer wanted a parachute): a landed own
            # helicopter whose pilot waits for men (pad / pick-up) and has a free passenger seat is a ride for a man whose objective is
            # HELI_RIDE_MIN_M or more away - no parachute (it lands); within its pick-up radius [D]
            hl_ = air_.is_heli(W) if hasattr(air_, "is_heli") else False
            if hl_:
                from . import heli as _hm
                if not _hm.HELI3_ON or self.own_team(W) != t or now - self.refused.get(W["root"], -1e9) < 60.0: continue
                if not any(q.get("role") == "passenger" for q in (self.seats(W) or [])[1:]): continue
                pst_ = (getattr(air_, "st", None) or {}).get(self.driver_of(W)) or {}
                # s8t423 HELIRIDE (rule at brainlib/heli.py HELIRIDE_ON): + a helicopter a person flies that stands on the ground; the man a pickup call is for rides whatever his objective
                hp_ = _hm.HELIRIDE_ON and self.driver_of(W) is None and self.person_drives(W) and (W.get("y") or 0.0) - air_.ground_h(W["x"], W["z"]) < 3.0
                if pst_.get("phase") not in ("board", "pickup") and not hp_: self.ctx.inc("board_heli_notwaiting"); continue
                if _hm.HELIRIDE_ON and pst_.get("call_who") == i: hr_ = True; self.ctx.inc("board_heli_caller")
                if hr_ is None:
                    pl_ = self.ctx.plan.get(i) or {}; c_ = (self.cp_list() or {}).get(pl_.get("cp")) if pl_.get("cp") else None
                    hr_ = c_ is not None and math.hypot(c_[0] - b["x"], c_[1] - b["z"]) >= _hm.HELI_RIDE_MIN_M
                if not hr_: self.ctx.inc("board_heli_near_obj"); continue
                d = math.hypot(W["x"] - b["x"], W["z"] - b["z"])
                if d > max(rmax, _hm.HELI_PICK_R + 20.0, _hm.HELI_RIDERS_M if _hm.HELIRIDE_ON else 0.0): continue
                claims = sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"])
                if len(W["crew"]) + len(W.get("pcrew") or []) + claims >= len(self.seats(W)): continue
                out.append((d, W)); self.ctx.inc("board_heli_offer"); continue
            if not air_.is_transport(W) or self.own_team(W) != t or now - self.refused.get(W["root"], -1e9) < 60.0: continue
            d = math.hypot(W["x"] - b["x"], W["z"] - b["z"])
            if d > rmax: continue
            claims = sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"])
            if len(W["crew"]) + len(W.get("pcrew") or []) + claims >= len(self.seats(W)): continue
            if self.driver_of(W) is None and "H" not in W["crew"] and not self.person_drives(W) and not any(j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"] and p.get("seat") == "driver" for j, p in self.ctx.plan.items()):
                self.ctx.inc("board_trans_nopilot"); continue   # v59z160: no pilot aboard or walking to it -> no paratrooper seat (trans_needs_pilot offers the cockpit)
            if not air_.chute_ok(i, t): self.ctx.inc("board_trans_nochute"); continue
            out.append((d, W))
        return out
    def _shore_path(self, i, b, v, g, dg, now):
        """v59z160 walk to a floating landing craft (crew.shore_craft) -> [(x, z)...], None (no way) or 'wait' (the planning budget of this tick is
        spent). FACTS [V sim Mimoyecques s8t244 + Heightmap.raw / StaticObjects.con]: the island Lcvp float at the foot of quay walls (ground 19.5 m,
        water 16 m, sea floor 7-9 m) - the entry is over water, so an A* to it fails after its full 40000 expansions; 24 boarders planned in one tick
        (a 4.61 s loop, plan 4.59 s), and men in the water re-planned as the boats drifted (0.2-0.27 s loops). Now: within SHORE_DIRECT_M of the
        entry or already in the water -> straight to it; else the walking-map route to the waterline cell nearest the entry (cached per craft for
        SHORE_LAND_KEEP_S), then straight on through the water (off the quay); at most SHORE_PLAN_TICK such routes per brain tick [D]"""
        wet_ = False
        try: wet_ = bool(self.nav.is_wet(b["x"], b["z"])) if hasattr(self.nav, "is_wet") else False
        except Exception: wet_ = False
        if dg < SHORE_DIRECT_M or wet_: self.ctx.inc("board_shore_direct"); return [g]
        tk_ = self.__dict__.get("_shp")
        if tk_ is None or tk_[0] != now: tk_ = self._shp = [now, 0]
        if tk_[1] >= SHORE_PLAN_TICK: self.ctx.inc("board_shore_wait"); return "wait"
        tk_[1] += 1
        lc_ = self.__dict__.setdefault("_shland", {}); c_ = lc_.get(v["root"])
        if c_ is None or now - c_[1] > SHORE_LAND_KEEP_S:
            try: ln_ = self.nav.nearest_land(g[0], g[1], rmax=SHORE_LAND_R, inland=0) if hasattr(self.nav, "nearest_land") else None
            except Exception: ln_ = None
            c_ = lc_[v["root"]] = (ln_, now)
        ln_ = c_[0]
        if ln_ is None: return None
        p0 = self.nav.astar_xz(b["x"], b["z"], ln_[0], ln_[1], max_exp=40000)
        if p0: self.ctx.inc("board_shore_wade"); return list(p0) + [g]
        if p0 is not None or math.hypot(ln_[0] - b["x"], ln_[1] - b["z"]) < 6.0: self.ctx.inc("board_shore_wade"); return [ln_, g]
        return None
    def shore_craft(self, i, b, t, pl, now):
        """v59z160 (USER Mimoyecques 2026-11-22: 'Allied bots that spawn on the island attempt to swim across even though it is impossible, instead
        of boarding the landing crafts that spawn on the allied island'. FACTS [V bf42brain.log]: 4 Lcvp stood unowned and empty at the island
        ((1035,1475) (1079,1475) (896,1519) (893,1532)) all round; CENSUS t2 'swim 17' of 28 at 00:38:53, 'SWIM ... exit stalled' and 55 s in deep
        water; [V code] want_board skipped every vehicle with no land role ('landing craft - the native AI keeps them') and offered landing craft
        only from a ship's deck (craft_ship)). -> [(m, craft, seat)]: own landing craft NOT on a ship, at rest, no trip under way, within
        SHORE_CRAFT_M, for a bot whose way to its point crosses water (wet_route); seat by naval.craft_seat (first man drives). Team: crew / last
        crew / spawner template (own_team), else the owner of a control point within SHORE_CP_M (the island base) [D]"""
        if self.naval is None or getattr(self.naval, "ferry", None) is None or not CRAFT_VT: return []
        lc_ = [W for W in self.veh.v.values() if CRAFT_VT.get(W.get("vtype")) == "lcvp" and self.veh.alive(W) and not self.burning(W) and math.hypot(W["x"] - b["x"], W["z"] - b["z"]) <= SHORE_CRAFT_M]
        if not lc_ or not self.wet_route(i, b, pl, now): return []
        cpd = self.cp_list(); own_ = self.cps.owner if self.cps is not None else {}; out = []
        dry_ = not self.bot_swimming(b)   # v59z162: a bot on dry ground / on a deck takes only a craft already in its reach (see reach_any)
        sea_ = SWB_LINE_ON and self.nav is not None and hasattr(self.nav, "is_wet") and (not dry_ or bool(self.nav.in_water(b["x"], b["z"])))   # v59z227: swimmer / deck over the sea (NO SWIM TO A CRAFT OVER LAND)
        cp_ = (pl or {}).get("cp"); deep_ = None   # v59z190: this bot's way crosses a sea (wet_hold's rule), worked out only when a craft away from home is near
        # v59z194 NO RIDE WHERE THE WALK IS SHORT (USER Anzio 2026-11-27: 'Bots are using landing crafts nonsensically on this map. If they have
        # nowhere to go with the landing craft, they should just not get in as opposed to driving in circles and getting themselves stuck'). FACTS
        # [V bf42brain.log 10:39-10:48 + sea.bin + nav]: 12 FERRY trips; the Italian craft at (962,1584) / (965,1564) sit in a 30 m canal that leaves
        # no route on the boats' 16 m safe grid: trip 2 'GROUNDED in transit' after 89.6 s, trip 3 after 235.5 s ('stuck in 8 m of water ... astern'
        # every few s); the Allied harbour craft 'BEACHED at depth 7.5-8.3 m, 261-378 m from the beach cell' (trips 1 / 4 / 5 / 7 / 8); every
        # boarding came from here (board_in_shore_craft 4, board_wet_route 744: the straight line to the point crosses the canal), while the walk
        # to the same points is dry over the bridges - metric walking field (no deep water) 313-360 m vs 259-312 m straight from the Axis side,
        # 272-327 m vs 257-269 m from the harbour (scratchpad walkdry.py). Now: a bot whose walk to its point avoids deep water and is at most
        # LC_WALK_K x the straight distance + LC_WALK_ADD_M gets no shore craft [D]
        # v59z196 (USER Anzio 2026-11-28: 'As you can see in my log, there is a good use for Landing Crafts. For whatever reason, the bots are
        # incapable of using them like I did on Anzio. Please fix this'. FACTS [V replay 20261127-234207 + HUMANVEH]: the player spawned at
        # ALLIES_BASE (1106,1202), walked 115 m to the harbour Lcvp (1184,1118), drove it 330 m straight up the channel in 25.8 s, beached at
        # (1229,1457) and walked 104 m to OpenSpawnPoint_radiobunker - there 72 s after spawning; [V bf42brain.log] 15 'SHORECRAFT ... walks to'
        # refusals this round (e.g. bot54: radiobunker 467 m dry walk vs 408 m straight, within 1.5 x + 150) and one boat trip all round; the
        # s8t286 'nonsensical' trips that made the distance rule were canal craft (now ferry.trip_possible) and harbour trips that grounded in a
        # U-turn (now shore_plan's direct run: 'BEACHED at depth 2.0 m, 20 m from the beach cell' 23:46:34). Now: the TIME rule at LC_FOOT_MS
        # per craft (below); the distance rule only where trip_eta has no answer [D]
        walk_ = None
        if cp_ in cpd:
            dw_ = self.dry_walk(i, b, cp_, cpd, now)
            if dw_ is not None: walk_ = dw_
        scw_ = self.__dict__.setdefault("_sc_why", {}).setdefault(t, {})   # s8t343: team -> craft root -> (why shore_craft last passed it over / 'offered', time) - wet_hold's WETRIDE line
        for W in lc_:
            if self.naval.craft_ship(W) is not None or (W.get("speed") or 0.0) > 1.5 or W["root"] in self.naval.ferry.st: scw_[W["root"]] = ("on a ship / moving / on a trip", now); continue
            if now - self.refused.get(W["root"], -1e9) < 60.0: scw_[W["root"]] = ("refused a man in the last 60 s", now); continue
            if now - (self.__dict__.get("bailed") or {}).get((i, W["root"]), -1e9) < 60.0: self.ctx.inc("shore_craft_bailed"); scw_[W["root"]] = ("bailed out of", now); continue   # v59z219: the player's BAIL OUT is not undone
            # v59z190 (USER 2026-11-25 09:21 test: 'Too many bots still spawn and sit idle on the Allied main cap island'. FACTS [V bf42brain.log VEHS]:
            # all 4 Allied Lcvp crossed by 09:25 and lay on the Axis shore for the rest of the round ((1027,987) 09:25-09:44, (998,991) 09:33-09:44,
            # (872,955) 09:25-09:38); 10-15 Allied bots WETHOLD on the island every minute; 'FERRY trip 6 / 7 / 8 / 9 / 13 / 14 / 20 / 21 / 22 START
            # ... crew [one bot]' = Axis-shore bots boarding those craft for 21 s hops along the coast or 'DETACH FAIL' on stranded ones; [V level
            # ObjectSpawnTemplates.con] landingcraftspawner TimeToLive 120 / Distance 50 / SpawnDelay 60 - a craft left empty 50+ m from its spawner
            # respawns at the island after ~3 min, and every boarding restarts that clock): a craft on land / in shallows (not afloat) is never offered;
            # a craft more than LC_HOME_M from its own spawner only to a bot whose way crosses a sea (WET_CROSS_M of deep water) [D]
            if self.naval.depth(W["x"], W["z"]) < SHORE_AFLOAT_M: self.ctx.inc("shore_craft_aground"); scw_[W["root"]] = ("aground (depth %.1f m)" % self.naval.depth(W["x"], W["z"]), now); continue
            if self.naval.beached(W, now): self.ctx.inc("shore_craft_beached"); scw_[W["root"]] = ("beached (depth %.1f m, land near)" % self.naval.depth(W["x"], W["z"]), now); continue   # v59z219: craft_tick empties a beached craft at once - offering it is the in / out loop
            if not self.craft_home(W):
                if deep_ is None: deep_ = bool(cp_ in cpd and self._wet_cross(i, b, cp_, cpd, now) >= WET_CROSS_M)
                if not deep_: self.ctx.inc("shore_craft_away"); scw_[W["root"]] = ("away from home, no sea on the way", now); continue
            if now - (self.__dict__.get("_shore_nogo") or {}).get((i, W["root"]), -1e9) < SHORE_NOGO_S: scw_[W["root"]] = ("not reached from dry ground lately", now); continue
            if now - self.naval.ferry.nogo.get(W["root"], -1e9) < LC_NOGO_S: self.ctx.inc("shore_craft_noroute"); scw_[W["root"]] = ("its last trip found no water route", now); continue   # v59z194: its last trip found no water route
            if dry_ and not self.reach_any(W, b, free_only=True) and self.swim_point(W, b) is None: self.ctx.inc("shore_craft_dry_out_of_reach"); scw_[W["root"]] = ("out of reach from dry ground, no short swim", now); continue
            if any(c != "H" and self.team(c) not in (t, None) for c in W.get("crew") or []) or any(self.team(c) not in (t, None) for c in W.get("pcrew") or []): scw_[W["root"]] = ("enemy crew aboard", now); continue
            ot = self.own_team(W)
            if ot is None:
                near = [n for n, c in cpd.items() if math.hypot(c[0] - W["x"], c[1] - W["z"]) < SHORE_CP_M]
                ot = own_.get(min(near, key=lambda n: math.hypot(cpd[n][0] - W["x"], cpd[n][1] - W["z"]))) if near else None
            if ot != t: scw_[W["root"]] = (f"team {ot}'s craft", now); continue
            tp_ = getattr(self.naval.ferry, "trip_possible", None)   # v59z195: no craft that could make no trip (ferry.trip_possible - the canal craft)
            if tp_ is not None and not tp_(W, t, now): self.ctx.inc("shore_craft_notrip"); scw_[W["root"]] = ("no trip possible (FERRY line)", now); continue
            if walk_ is not None and not self.boat_faster(i, b, W, t, cp_, cpd, walk_, now): scw_[W["root"]] = ("the walk is as quick", now); continue   # v59z196: the time rule (above)
            if sea_:   # v59z227: no swim to a craft over land (rule at SWB_LAND_M)
                ll_ = self._swim_line_land(b, W)
                if ll_ > SWB_LAND_M:
                    self.ctx.inc("shore_craft_land"); scw_[W["root"]] = ("land between swimmer and craft", now)
                    if self.ctx.stats.get("shore_craft_land_log", 0) < SWB_LOG_N: self.ctx.inc("shore_craft_land_log"); self.ctx.log(f"SHORECRAFT bot{i} at ({b['x']:.0f},{b['z']:.0f}) {'swimming' if not dry_ else 'over the sea'}: not to {W['name']} ({W['x']:.0f},{W['z']:.0f}) - its straight line crosses {ll_:.0f} m of land")
                    continue
            cs = self.naval.craft_seat(W, None, t, i, now)
            if cs is None: scw_[W["root"]] = ("no free seat", now); continue
            scw_[W["root"]] = ("offered", now)
            out.append((math.hypot(W["x"] - b["x"], W["z"] - b["z"]), W, cs[0]))
        return out
    def _lc_loading_set(self, offers, now):
        """v59z249 FILL ONE BOAT (rule at FILL_ON): roots of the offered landing craft [(m, craft, seat)] that are loading (a man in the driver seat or a
        BOARD plan walking to it, no trip under way) within FILL_EXTRA_M of the nearest offer - empty set when the switch is off or none is loading"""
        if not FILL_ON or len(offers) < 2: return set()
        dmin_ = min(o[0] for o in offers); st_ = self.naval.ferry.st if self.naval is not None and getattr(self.naval, "ferry", None) is not None else {}
        drv_claim_ = {p.get("root") for p in self.ctx.plan.values() if p and p.get("state") == "BOARD" and (p.get("seat") == "driver" or p.get("wheel"))}   # s8t353 review: + a driver offer walked as passenger (dryboard wheel)
        out = {W["root"] for d_, W, _s in offers if d_ <= dmin_ + FILL_EXTRA_M and W["root"] not in st_ and (self.driver_of(W) is not None or W["root"] in drv_claim_)}
        if out: self.ctx.inc("board_fill_loading")
        return out
    def _craft_box(self, W):
        """v59z250 BOAT BOARDING: landing craft W's hull box (local, not inflated) - the data footprint, else LCVP_BOX"""
        fp_ = (self.data(W) or {}).get("footprint")
        return tuple(float(q) for q in fp_) if fp_ and len(fp_) == 4 else LCVP_BOX
    def _craft_boxes(self, v):
        """v59z250: v's own hull box, then every other live landing craft on no ship within SWS_NEAR_M as the bounding box (in v's frame) of its hull"""
        fr_ = hullwalk.Frame(v); out = [self._craft_box(v)]
        for W in self.veh.v.values():
            if W.get("root") == v.get("root") or CRAFT_VT.get(W.get("vtype")) != "lcvp" or not self.veh.alive(W) or W.get("x") is None: continue
            if math.hypot(W["x"] - v["x"], W["z"] - v["z"]) > SWS_NEAR_M or (self.naval is not None and self.naval.craft_ship(W) is not None): continue
            f2_ = hullwalk.Frame(W); q_ = self._craft_box(W)
            cs_ = [fr_.loc(f2_.wld((x_, z_))) for x_ in (q_[0], q_[1]) for z_ in (q_[2], q_[3])]
            out.append((min(c_[0] for c_ in cs_), max(c_[0] for c_ in cs_), min(c_[1] for c_ in cs_), max(c_[1] for c_ in cs_)))
        return out
    def _craft_under(self, b, t):
        """v59z250: the own landing craft at rest (no trip, on no ship) whose hull box holds bot b on foot (0.1 m inside - a swimmer at the hull's side is
        outside it; nav.swimming cannot tell: a boat's deck lies under the water level), body INHULL_DY over its root, no enemy crew -> craft or None"""
        if self.naval is None or getattr(self.naval, "ferry", None) is None or b.get("x") is None or b.get("y") is None: return None
        for W in self.veh.v.values():
            if CRAFT_VT.get(W.get("vtype")) != "lcvp" or W.get("x") is None or W.get("y") is None or abs(W["x"] - b["x"]) > 9.0 or abs(W["z"] - b["z"]) > 9.0: continue
            if not self.veh.alive(W) or (W.get("speed") or 0.0) > 1.5 or W["root"] in self.naval.ferry.st or self.naval.craft_ship(W) is not None: continue
            if not (INHULL_DY[0] <= b["y"] - W["y"] <= INHULL_DY[1]): continue
            q_ = self._craft_box(W); lx_, lz_ = hullwalk.Frame(W).loc((b["x"], b["z"]))
            if not (q_[0] + 0.1 < lx_ < q_[1] - 0.1 and q_[2] + 0.1 < lz_ < q_[3] - 0.1): continue
            if any(c != "H" and self.team(c) not in (t, None) for c in W.get("crew") or []) or self.own_team(W) not in (t, None): continue
            return W
        return None
    def _seatpos_on(self, v):
        """v59z251 PIER BOARDING (rule at SEATPOS_ON): True when v's seat entries are taken at their PCO position (data 'pco_pos')"""
        if v is None: return False
        if SEATPOS_ALL_ON: return True
        return SEATPOS_ON and CRAFT_VT.get(v.get("vtype")) == "lcvp" and not self._sws_lcvp(v)
    @staticmethod
    def _seat_es(s_, on):
        """v59z251: seat s_'s entries in the vehicle frame - the entry offset + the seat PCO's position when 'on' and the data has it"""
        es_ = s_.get("entries") or []; pp_ = s_.get("pco_pos") if on else None
        if not pp_ or len(pp_) < 3: return es_
        return [dict(e_, pos=[float((e_.get("pos") or [0, 0, 0])[k_]) + float(pp_[k_]) for k_ in range(3)]) for e_ in es_]
    def _occ_keys(self, v):
        """s8t353 review: craft v's seat entries the DLL's noentry diags last listed as taken -> ((local x, local z), ...); empty once DRY_OCC_S old or
        a man of the crew it was learned with has left"""
        m_ = (self.__dict__.get("_dry_occ") or {}).get(v.get("root"))
        if not m_ or time.time() - m_[2] > DRY_OCC_S or not m_[0] <= set(list(v.get("crew") or []) + list(v.get("pcrew") or [])): return ()
        if m_[3] != self._drv_taken(v): return ()   # second review: the driver seat changed hands (naval._pax_wheel moved a passenger over)
        return m_[1]
    def _occ_free_left(self, v, seat):
        """second review: craft v has an entry of `seat`'s kind not known taken (_occ_keys) - the driver's while nobody drives, else the seat entries"""
        d_ = self.data(v) or {}; ok_ = self._occ_keys(v)
        if seat == "driver": ps_ = [] if self._drv_taken(v) else [e_["pos"] for e_ in (d_.get("entry_pts") or []) if len(e_.get("pos") or ()) >= 3]
        else: ps_ = [e_["pos"] for s_ in (d_.get("seats") or [])[1:] for e_ in self._seat_es(s_, True) if len(e_.get("pos") or ()) >= 3]
        return any(not any(math.hypot(float(p_[0]) - ox_, float(p_[2]) - oz_) < 0.3 for ox_, oz_ in ok_) for p_ in ps_)
    def _occ_drop(self, v, ents):
        """s8t353 review: reach_ents' [(x, z, reach)] of craft v without the entries known taken (_occ_keys)"""
        ok_ = self._occ_keys(v)
        return [e_ for e_ in ents if not any(math.hypot(e_[0] - ox_, e_[1] - oz_) < 0.3 for ox_, oz_ in ok_)] if ok_ else ents
    def _occ_note(self, v, rep):
        """s8t353 review: learn craft v's taken / free seat entries from a DLL noentry diag rep (only for seatpos craft) - each listed entry matched to a
        data entry (driver entry or a seat entry at its PCO) by local position, height (DRY_OCC_TOL) and radius; soldiers standing in the boat (r 3,
        1 m higher) match none -> number of taken entries learned"""
        if not self._seatpos_on(v) or v.get("y") is None or not rep: return 0
        d_ = self.data(v) or {}; fr_ = hullwalk.Frame(v)
        kn_ = [(float(e_["pos"][0]), float(e_["pos"][2]), float(e_["pos"][1]), float(e_.get("radius") or 0.0)) for e_ in (d_.get("entry_pts") or []) if len(e_.get("pos") or ()) >= 3]
        kn_ += [(float(e_["pos"][0]), float(e_["pos"][2]), float(e_["pos"][1]), float(e_.get("radius") or 0.0)) for s_ in (d_.get("seats") or [])[1:] for e_ in self._seat_es(s_, True) if len(e_.get("pos") or ()) >= 3]
        occ_, free_ = set(), set()
        for m_ in _SWS_RX.finditer(rep):
            lx_, lz_ = fr_.loc((float(m_.group(2)), float(m_.group(4)))); h_ = float(m_.group(3)) - v["y"]; r_ = float(m_.group(6))
            k_ = next(((kx_, kz_) for kx_, kz_, ky_, kr_ in kn_ if math.hypot(kx_ - lx_, kz_ - lz_) < DRY_OCC_TOL and abs(ky_ - h_) < DRY_OCC_TOL + 0.1 and (kr_ <= 0.0 or abs(kr_ - r_) < 0.6)), None)
            if k_ is not None: (occ_ if int(m_.group(7)) else free_).add((round(k_[0], 2), round(k_[1], 2)))
        if not occ_ and not free_: return 0
        cur_ = set(self._occ_keys(v))
        self.__dict__.setdefault("_dry_occ", {})[v["root"]] = (frozenset(list(v.get("crew") or []) + list(v.get("pcrew") or [])), tuple(sorted((cur_ | occ_) - free_)), time.time(), self._drv_taken(v))
        return len(occ_)
    def _pas_free(self, W, i):
        """s8t353 review: craft W (driver seat free) has a free non-driver seat for bot i - crew + other humans + the other BOARD claims below its seats - 1"""
        cl_ = sum(1 for j_, p_ in self.ctx.plan.items() if j_ != i and p_ and p_.get("state") == "BOARD" and p_.get("root") == W["root"])
        return len(W.get("crew") or []) + len(W.get("pcrew") or []) + cl_ < len(self.seats(W)) - 1
    def _occ_set(self, v, keys):
        """s8t355: craft v's taken-seat memory (_dry_occ) = the local entry keys `keys`, learned now with v's present crew and driver state"""
        self.__dict__.setdefault("_dry_occ", {})[v["root"]] = (frozenset(list(v.get("crew") or []) + list(v.get("pcrew") or [])), tuple(sorted(keys)), time.time(), self._drv_taken(v))
    def _seat_ents(self, v, k):
        """s8t355: data seat k's entries of craft v (dicts, local 'pos'): the driver's entry_pts for k 0, else the seat entries at the PCO (seatpos)"""
        d_ = self.data(v) or {}; ss_ = d_.get("seats") or []
        es_ = (d_.get("entry_pts") or []) if k == 0 else (self._seat_es(ss_[k], True) if 0 < k < len(ss_) else [])
        return [e_ for e_ in es_ if len(e_.get("pos") or ()) >= 3]
    def _seat_map(self, v, rep):
        """s8t355: a DLL 'seat' reply (bf42ai.c 'seat': ' cur <k> seats <key>:occ|free|?:<pco> ...') -> (cur key, {key: (data seat index, taken)}) for
        the keys whose PCO name matches a data seat of v ('?' left out); None when unreadable"""
        m_ = re.search(r" cur (-?\d+) seats", rep or "")
        if not m_: return None
        nm_ = {str(s_.get("pco") or "").lower(): k_ for k_, s_ in enumerate((self.data(v) or {}).get("seats") or [])}
        out = {}
        for q_ in _SEAT_RX.finditer(rep[m_.end():]):
            k_ = nm_.get(q_.group(3).lower())
            if k_ is not None and q_.group(2) != "?": out[int(q_.group(1))] = (k_, q_.group(2) == "occ")
        return int(m_.group(1)), out
    def _shift_d3(self, v, k, P):
        """s8t355: (3D distance, reach) of data seat k's entry of craft v nearest inside its reach from point P = (x, y, z) - reach = max(5 m, radius) -
        REACH_MARGIN_M as reach_ents; None without entries"""
        fr_ = hullwalk.Frame(v); best = None
        for e_ in self._seat_ents(v, k):
            p_ = e_["pos"]; wx_, wz_ = fr_.wld((float(p_[0]), float(p_[2]))); dy_ = v["y"] + float(p_[1]) - P[1]
            d_ = math.sqrt((wx_ - P[0]) ** 2 + (wz_ - P[2]) ** 2 + dy_ * dy_); R_ = max(REACH_USE_M, float(e_.get("radius") or 0.0)) - REACH_MARGIN_M
            if best is None or d_ - R_ < best[0] - best[1]: best = (d_, R_)
        return best
    def _seat_dry_reach(self, v, k, y):
        """s8t355: an open dry walking-map cell within DRY_NEAR_M of craft v, outside every hull box (+ the other boats), reaches an entry of data seat k
        for a man standing at body height y (reach_ents' reach minus DRY_PAD_M at the cell centre - the test _dry_point uses) -> True (also without a
        walking map); cached DRY_KEEP_S"""
        nv = self.nav
        if y is None or nv is None or getattr(nv, "grid", None) is None or not hasattr(nv, "_k") or not hasattr(nv, "in_water"): return True
        c_ = self.__dict__.setdefault("_sdr", {}); tw_ = time.time()
        key_ = (v["root"], k, round(y, 1), round(v["x"], 1), round(v["z"], 1), round(v.get("fx") or 0.0, 2), round(v.get("fz") or 0.0, 2))
        if key_ in c_ and tw_ - c_[key_][0] < DRY_KEEP_S: return c_[key_][1]
        if len(c_) > 256: c_.clear()
        ents = []
        for e_ in self._seat_ents(v, k):
            p_ = e_["pos"]; R_ = max(REACH_USE_M, float(e_.get("radius") or 0.0)) - REACH_MARGIN_M; dy_ = v["y"] + float(p_[1]) - y
            if R_ > abs(dy_): ents.append((float(p_[0]), float(p_[2]), math.sqrt(R_ * R_ - dy_ * dy_)))
        r_ = False
        if ents:
            fr_ = hullwalk.Frame(v); B_ = hullwalk._infl(self._craft_boxes(v))
            def hit(gx, gz):
                cx, cz = gx + 0.5, gz + 0.5; kk = nv._k(cx, cz)
                if kk is None or nv.grid[kk] or nv.in_water(cx, cz): return False
                lp_ = fr_.loc((cx, cz))
                return not any(hullwalk._inside(lp_, q_) for q_ in B_) and any(e_[2] - DRY_PAD_M - math.hypot(lp_[0] - e_[0], lp_[1] - e_[1]) >= 0.0 for e_ in ents)
            r_ = any(hit(gx, gz) for gx in range(int(math.floor(v["x"] - DRY_NEAR_M)), int(math.floor(v["x"] + DRY_NEAR_M)) + 1)
                     for gz in range(int(math.floor(v["z"] - DRY_NEAR_M)), int(math.floor(v["z"] + DRY_NEAR_M)) + 1))
        c_[key_] = (tw_, r_)
        return r_
    def _shift_moored(self, v):
        """s8t355: craft v rests at its shore for seatshift - a seatpos craft at rest, no ferry trip, on no ship"""
        if not SEATSHIFT_ON or v is None or v.get("x") is None or v.get("y") is None or not self._seatpos_on(v) or (v.get("speed") or 0.0) > 1.5: return False
        if self.naval is None or self.naval.craft_ship(v) is not None: return False
        fe_ = getattr(self.naval, "ferry", None)
        if fe_ is not None and v["root"] in fe_.st: return False
        return time.time() - (self.__dict__.get("_shift_bad") or {}).get(str(v.get("name") or "").lower(), -1e9) >= SHIFT_BAD_S
    def _shift_from(self, j, v):
        """s8t355: bot j pressed E for craft v on dry ground within SHIFT_PRESS_S while v lay where it lies now (+-3 m) -> his press record
        (root, x, y, z, dry, wall t, craft x, craft z), else None"""
        u_ = (self.__dict__.get("_use_at") or {}).get(j)
        if not u_ or u_[0] != v.get("root") or not u_[4] or u_[2] is None or time.time() - u_[5] > SHIFT_PRESS_S or math.hypot(v["x"] - u_[6], v["z"] - u_[7]) > 3.0: return None
        return u_
    def _shift_soon(self, v, i=None):
        """s8t355: moored craft v has a seat free in the game (crew + other humans below its seats) and a bot passenger seated from dry ground who may move
        over to free his seat (seat_shift) -> True"""
        if not self._shift_moored(v) or len(v.get("crew") or []) + len(v.get("pcrew") or []) >= len(self.seats(v)): return False
        so_ = getattr(self, "solo", None)
        if so_ is None or getattr(so_, "reply_t", None) is None: return False
        for c in v.get("crew") or []:
            if c == i or not isinstance(c, int): continue
            bc_ = self.ctx.bots.get(c) or {}
            if bc_.get("veh") in (None, "0x00000000", "0", v["root"]): continue   # on foot / the driver
            if self._shift_from(c, v) is not None: return True
        return False
    def seat_shift(self, i, b, W, now, beached=False):
        """s8t355 SEATSHIFT (rule at SEATSHIFT_ON; naval.craft_tick for every bot passenger of a landing craft): bot i seated in craft W at rest at its
        shore, who pressed E for it on dry ground (_shift_from) -> 'seat i 0' every SHIFT_Q_S (one per craft every 0.7 s); its reply: the exact taken
        seats -> the taken-seat memory; his own seat a passenger seat that a dry cell reaches and a free passenger seat that none reaches
        (_seat_dry_reach at his press height) -> 'seat i <key>' to the such seat farthest from his press spot. 'notallowed' / 'enter refused' / 'exit
        refused' / an error -> no more shifts in this craft type for SHIFT_BAD_S. -> True when a command went out this tick"""
        if beached or not self._shift_moored(W): return False
        u_ = self._shift_from(i, W)
        so_ = getattr(self, "solo", None); rt_ = getattr(so_, "reply_t", None)
        if u_ is None or rt_ is None or i in (getattr(so_, "jobs", None) or {}): return False
        sh_ = self.__dict__.setdefault("_shift", {}); st_ = sh_.get(i); tw_ = time.time()
        if st_ is None or st_["root"] != W["root"]: st_ = sh_[i] = dict(root=W["root"], wq=-1e9, ws=-1e9, seen=tw_, key=None, n=0)   # older replies (the wheel key's) are not his
        rp_ = rt_.get(i); ctx = self.ctx; tpl_ = str(W.get("name") or "").lower()
        if rp_ is not None and rp_[0] > st_["seen"]:
            st_["seen"] = rp_[0]; m_ = re.match(r"seat \d+ key (\d+)", rp_[1])
            if m_ and int(m_.group(1)) != 0 and st_["ws"] > 0.0 and rp_[0] >= st_["ws"]:   # the outcome of his shift
                ok_ = " switched" in rp_[1]; ctx.inc("board_shore_shift_ok" if ok_ else "board_shore_shift_fail")
                bad_ = not ok_ and any(k_ in rp_[1] for k_ in (" notallowed", " enter refused", " exit refused", " err"))
                if bad_: self.__dict__.setdefault("_shift_bad", {})[tpl_] = tw_; ctx.inc("board_shore_shift_bad")
                if ctx.rn("board_shore_shift_res") <= 60: ctx.inc("board_shore_shift_res"); ctx.log(f"SEATSHIFT bot{i} {W['name']} ({W['x']:.0f},{W['z']:.0f}) key {m_.group(1)}: {rp_[1][rp_[1].rfind(' seats') + 1:][-90:]}{' - no more shifts in ' + str(W['name']) + ' for %.0f s' % SHIFT_BAD_S if bad_ else ''}")
                st_["wq"] = -1e9; st_["ws"] = -1e9   # asks again at once: the memory learns the freed seat
                if bad_: return False
            elif m_ and int(m_.group(1)) == 0 and st_["wq"] > 0.0 and rp_[0] >= st_["wq"]:   # his seat list
                cm_ = self._seat_map(W, rp_[1])
                if cm_ is not None:
                    cur_, mp_ = cm_; tk_ = set()
                    for _q, (k_, oc_) in mp_.items():
                        if oc_: tk_ |= {(round(float(e_["pos"][0]), 2), round(float(e_["pos"][2]), 2)) for e_ in self._seat_ents(W, k_)}
                    if mp_: self._occ_set(W, tk_); ctx.inc("board_shore_shift_list")
                    ss_ = (self.data(W) or {}).get("seats") or []
                    pas_ = lambda k_: 0 < k_ < len(ss_) and ss_[k_].get("role") in (None, "passenger")
                    if cur_ in mp_ and pas_(mp_[cur_][0]) and self._seat_dry_reach(W, mp_[cur_][0], u_[2]):   # his own seat is boarded from dry ground
                        P_ = (u_[1], u_[2], u_[3]); own_ = self._shift_d3(W, mp_[cur_][0], P_); cs_ = []
                        for q_, (k_, oc_) in mp_.items():
                            if oc_ or q_ == cur_ or not pas_(k_) or self._seat_dry_reach(W, k_, u_[2]): continue   # free and out of reach from every dry cell
                            dr_ = self._shift_d3(W, k_, P_)
                            if dr_ is not None and own_ is not None: cs_.append((dr_[0], q_, k_, dr_[1]))
                        if cs_:
                            d_, q_, k_, R_ = max(cs_); st_["ws"] = tw_; st_["key"] = q_; st_["n"] += 1
                            ctx.send(f"seat {i} {q_}"); ctx.inc("board_shore_shift_go")
                            if ctx.rn("board_shore_shift_go") <= 60: ctx.log(f"SEATSHIFT bot{i} in {W['name']} ({W['x']:.0f},{W['z']:.0f}): his seat key {cur_} ({ss_[mp_[cur_][0]].get('pco')}) is {own_[0]:.1f} m from where he pressed E"
                                                                            f" ({u_[1]:.1f},{u_[2]:.1f},{u_[3]:.1f}); free key {q_} ({ss_[k_].get('pco')}) {d_:.1f} m off (reach {R_:.1f}) - no dry spot reaches it: moves over, his seat is free for the next man")
                            return True
        if tw_ - st_["ws"] < SHIFT_GAP_S or tw_ - st_["wq"] < SHIFT_Q_S or (st_["wq"] > st_["seen"] and tw_ - st_["wq"] < SHIFT_REPLY_S): return False
        bq_ = self.__dict__.setdefault("_shift_bq", {})
        if tw_ - bq_.get(W["root"], -1e9) < 0.7: return False
        bq_[W["root"]] = tw_; st_["wq"] = tw_; ctx.send(f"seat {i} 0"); ctx.inc("board_shore_shift_ask")
        return True
    def _occ_infer(self, v, rep, b):
        """s8t355 OCCINFER (rule at OCCINFER_ON): an E refused on dry ground at seatpos craft v (DLL noentry reply rep) -> every entry of v (driver entries,
        seat entries at their PCO) within max(5 m, radius) - OCCINF_PAD in 3D of the body position in the reply ('pos x y z', else b's) is taken (the game
        takes any free entry inside its radius) -> number of entries newly marked (the diag's own 'occ 0' entries: _occ_note afterwards frees them)"""
        if not OCCINFER_ON or not self._seatpos_on(v) or v.get("y") is None or not rep: return 0
        m_ = re.search(r" pos ([-\d.]+) ([-\d.]+) ([-\d.]+)", rep)
        px_, py_, pz_ = (float(m_.group(1)), float(m_.group(2)), float(m_.group(3))) if m_ else (b.get("x"), b.get("y"), b.get("z"))
        if px_ is None or py_ is None or pz_ is None: return 0
        fr_ = hullwalk.Frame(v); new_ = set()
        for k_ in range(len((self.data(v) or {}).get("seats") or [None])):
            for e_ in self._seat_ents(v, k_):
                p_ = e_["pos"]; wx_, wz_ = fr_.wld((float(p_[0]), float(p_[2]))); dy_ = v["y"] + float(p_[1]) - py_
                if math.sqrt((wx_ - px_) ** 2 + (wz_ - pz_) ** 2 + dy_ * dy_) <= max(REACH_USE_M, float(e_.get("radius") or 0.0)) - OCCINF_PAD:
                    new_.add((round(float(p_[0]), 2), round(float(p_[2]), 2)))
        cur_ = set(self._occ_keys(v)); add_ = new_ - cur_
        if not add_: return 0
        self._occ_set(v, cur_ | new_); self.ctx.inc("board_shore_occinfer")
        return len(add_)
    def _no_spot(self, i, v, b, pl, now, cnt=None, swim=True):
        """s8t355: no dry spot reaches a free seat of craft v for bot i -> he waits on dry ground SHIFT_WAIT_S while a man seated in v may move over
        (_shift_soon; SHIFT_WAITS a plan; the wait does not count against the plan's time limit), else (as before; swim False: nothing) the swim point
        when no free entry is in reach where he stands"""
        if not self.bot_swimming(b) and self._shift_soon(v, i) and pl.get("shw_n", 0) < SHIFT_WAITS:
            pl["shwait"] = now + SHIFT_WAIT_S; pl["shw_n"] = pl.get("shw_n", 0) + 1; pl["dry_chk"] = now + 1.0; pl["t0"] = min(pl["t0"] + SHIFT_WAIT_S, now); self.ctx.inc("board_shore_shift_wait")
            if self.ctx.rn("board_shore_shift_wait") <= 40: self.ctx.log(f"SEATSHIFTWAIT bot{i} -> {v['name']} ({v['x']:.0f},{v['z']:.0f}): no dry spot reaches a free seat - a man seated from the pier moves over to the far seat; waits at ({b['x']:.1f},{b['z']:.1f}) up to {SHIFT_WAIT_S:.0f} s (wait {pl['shw_n']})")
            return
        if swim and not self.reach_any(v, b, free_only=True):
            pl["swim_pt"] = self.swim_point(v, b)
            if cnt: self.ctx.inc(cnt)
    def _seam_cell(self, x, z):
        """s8t355: the 1 m cell (gx, gz) holding (x, z) when it is a seam the dry walk crosses - a blocked WET cell between two open wet cells (not deep
        water) along x or along z - else None. s8t356 (s8t355 played 19:07:19: 'SEAMBAD bot5: the seam cell (589,394) ... plan ended there: full' - the
        blocked quay corner beside the 1-2 pier, deep river behind it): was any blocked wet cell ahead"""
        nv = self.nav; gx, gz = int(math.floor(x)), int(math.floor(z)); k_ = nv._k(gx + 0.5, gz + 0.5)
        if k_ is None or not nv.grid[k_] or not nv.is_wet(gx + 0.5, gz + 0.5): return None
        def op(cx, cz):
            kk = nv._k(cx + 0.5, cz + 0.5)
            return kk is not None and not nv.grid[kk] and not nv.in_water(cx + 0.5, cz + 0.5) and nv.is_wet(cx + 0.5, cz + 0.5)
        return (gx, gz) if (op(gx - 1, gz) and op(gx + 1, gz)) or (op(gx, gz - 1) and op(gx, gz + 1)) else None
    def _seam_mark(self, i, c, why):
        """s8t355: seam cell c is not crossed by the dry walks for SEAM_BAD_S (the spot searches start again)"""
        self.__dict__.setdefault("_seam_bad", {})[tuple(c)] = time.time(); (self.__dict__.get("_drypt") or {}).clear(); self.ctx.inc("board_shore_seam_bad")
        if self.ctx.rn("board_shore_seam_bad") <= 40: self.ctx.log(f"SEAMBAD bot{i}: the seam cell ({c[0]},{c[1]}) on his dry walk held him ({why}) - no dry walk crosses it for {SEAM_BAD_S:.0f} s")
    def _seam_step(self, i, b, pl, tgt, now):
        """s8t355 SEAMSTEP: bot i on a dry walk toward its path point tgt -> 'jump i 150' (SEAM_JUMP_GAP_S apart) while a seam cell (_seam_cell) lies within
        SEAM_JUMP_M ahead on that line; still within 2 m of that seam SEAM_FAIL_S after first seeing it -> the seam is marked bad and the dry spot is
        looked for again -> True when the plan was reset this tick"""
        nv = self.nav
        if nv is None or not hasattr(nv, "is_wet") or getattr(nv, "grid", None) is None or not hasattr(nv, "_k") or b.get("x") is None: return False
        sm_ = pl.get("seam")
        if sm_ is not None and math.hypot(sm_[0][0] + 0.5 - b["x"], sm_[0][1] + 0.5 - b["z"]) > 2.5: pl.pop("seam", None); sm_ = None; self.ctx.inc("board_shore_seam_past")
        dx_, dz_ = tgt[0] - b["x"], tgt[1] - b["z"]; dd_ = math.hypot(dx_, dz_); c_ = None
        if dd_ > 0.05:
            for s_ in (0.4, 0.9, SEAM_JUMP_M):
                if s_ > dd_ + 0.6: break
                c_ = self._seam_cell(b["x"] + dx_ / dd_ * s_, b["z"] + dz_ / dd_ * s_)
                if c_ is not None: break
        if c_ is not None:
            if sm_ is None or sm_[0] != c_: pl["seam"] = sm_ = (c_, now)
            if now - pl.get("seam_j", -1e9) >= SEAM_JUMP_GAP_S: pl["seam_j"] = now; self.ctx.send(f"jump {i} 150"); self.ctx.inc("board_shore_seam_jump")
        if sm_ is not None and now - sm_[1] > SEAM_FAIL_S and math.hypot(sm_[0][0] + 0.5 - b["x"], sm_[0][1] + 0.5 - b["z"]) < 2.0:
            self._seam_mark(i, sm_[0], "stood at it %.0f s" % (now - sm_[1])); pl.pop("seam", None)
            pl.update(dry_pt=None, dry_path=None, goal=None, path=None, hull_k=None, hull_goal=None, dry_chk=now); self.ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0")
            return True
        return False
    def _dry_point(self, v, b, seat, now=None, force=False, pad=DRY_PAD_M, occ=True):
        """v59z251 PIER BOARDING (rule at DRYBOARD_ON): bot b on dry ground -> ((x, z) cell centre, walking-map path) of the nearest open dry walking-map
        cell within DRY_NEAR_M of craft v, outside every hull box, from which an entry of `seat` is in the game's 3D reach at b's own height (reach_ents
        minus DRY_PAD_M) and that a walk over open DRY cells reaches (nav.astar_xz would cross the water: deep-water cells are open on the walking map, no
        swim cost there) - the cell nearest by that walk; else None; cached per craft / seat / 4 m start cell. s8t353 review: entries known taken
        (_occ_keys) do not count; within DRY_SLACK of the nearest the cell deepest in reach; 'wait' = this brain tick's search budget is spent
        (force: search anyway); pad = the reach margin asked at the cell centre (deeper after a refusal at the reach edge); s8t355: occ False = the taken
        entries count too (a boat whose seated man moves over soon: seat_shift)"""
        nv = self.nav
        if not DRYBOARD_ON or nv is None or getattr(nv, "grid", None) is None or not hasattr(nv, "_k") or not hasattr(nv, "in_water"): return None
        if b.get("x") is None or b.get("y") is None or v.get("x") is None or self.bot_swimming(b): return None
        c_ = self.__dict__.setdefault("_drypt", {}); now_ = time.time(); ok_ = self._occ_keys(v) if occ else ("all",)
        k_ = (v["root"], seat, int(b["x"] // 4), int(b["z"] // 4), round(b["y"]), round(v["x"]), round(v["z"]), round(v.get("fx") or 0.0, 1), round(v.get("fz") or 0.0, 1), ok_, round(pad, 2))
        if k_ in c_ and now_ - c_[k_][0] < DRY_KEEP_S: return c_[k_][1]
        if len(c_) > 256: c_.clear()
        ents = self.reach_ents(v, seat, b); ents = self._occ_drop(v, ents) if occ else ents; r_ = None
        if ents:
            fr_ = hullwalk.Frame(v); B_ = hullwalk._infl(self._craft_boxes(v)); cs_ = {}
            for gx in range(int(math.floor(v["x"] - DRY_NEAR_M)), int(math.floor(v["x"] + DRY_NEAR_M)) + 1):
                for gz in range(int(math.floor(v["z"] - DRY_NEAR_M)), int(math.floor(v["z"] + DRY_NEAR_M)) + 1):
                    cx, cz = gx + 0.5, gz + 0.5; kk = nv._k(cx, cz)
                    if kk is None or nv.grid[kk] or nv.in_water(cx, cz): continue
                    lp_ = fr_.loc((cx, cz))
                    if any(hullwalk._inside(lp_, q_) for q_ in B_): continue
                    mg_ = max(e_[2] - pad - math.hypot(lp_[0] - e_[0], lp_[1] - e_[1]) for e_ in ents)
                    if mg_ >= 0.0: cs_[(cx, cz)] = mg_
            if cs_:
                pad_ = DRY_NEAR_M + 8.0
                box_ = (int(math.floor(min(b["x"], v["x"]) - pad_)), int(math.floor(max(b["x"], v["x"]) + pad_)), int(math.floor(min(b["z"], v["z"]) - pad_)), int(math.floor(max(b["z"], v["z"]) + pad_)))
                r_ = self._dry_walk(b, cs_, box_, now, force)
                if r_ == "wait": self.ctx.inc("board_dry_wait"); return "wait"   # not cached: the next tick searches
            self.ctx.inc("board_dry_found" if r_ else ("board_dry_noway" if cs_ else "board_dry_none"))
        c_[k_] = (now_, r_)
        return r_
    def _foot_offers(self, i, b, offers, now=None, force=False):
        """v59z251 dryboard: of the offered shore craft [(m, craft, seat)] those bot b (on dry ground) can board on foot -> ({root: seat}, waited): the offered
        seat when one of its free entries is in reach from where he stands or from a dry spot (_dry_point); an offered DRIVER seat that is not (its entries
        lie at the root - on the river boat under water) but a passenger seat is, while one is free (_pas_free) -> 'passenger' (seated with nobody driving he
        takes the wheel: naval._pax_wheel; his plan's 'wheel' keeps the boat 'loading' for FILL ONE BOAT). waited: a search hit the spent budget (second
        review: want_board then decides at its next check instead of taking such a boat for 'not on foot')"""
        if not DRYBOARD_ON or self.nav is None or self.bot_swimming(b): return {}, False
        out = {}; wt_ = False
        for _d, W, seat in offers:
            if not self._seatpos_on(W): continue
            lp_ = hullwalk.Frame(W).loc((b["x"], b["z"])); sh_ = self._shift_soon(W, i)   # s8t355: a seated man moves over soon - his seat counts
            for s_ in ((seat, "passenger") if seat == "driver" and self._pas_free(W, i) else (seat,)):
                es_ = self.reach_ents(W, s_, b)
                here_ = any(math.hypot(e_[0] - lp_[0], e_[1] - lp_[1]) <= e_[2] for e_ in (es_ if sh_ else self._occ_drop(W, es_)))
                dp_ = None if here_ else self._dry_point(W, b, s_, now, force, occ=not sh_)
                if dp_ == "wait": wt_ = True
                if here_ or dp_ not in (None, "wait"): out[W["root"]] = s_; break
        if out: self.ctx.inc("board_foot_offer")
        return out, wt_
    def _dry_walk(self, b, cands, box, now=None, force=False):
        """v59z251: Dijkstra from bot b's open dry cell (or the nearest such cell in the 3 x 3 round it - spawns stand on blocked cells) over open cells
        that are not deep water inside box (x0, x1, z0, z1; 8 neighbours, no corner cutting) to the candidate cells cands {(x, z): reach margin} ->
        ((x, z) its centre, [waypoints: cell centres where the walk turns, then the goal]) or None (s8t353 review: None for a box over DRY_EXP cells;
        of the candidates within DRY_SLACK of the nearest by walk the one with the largest margin; 'wait' when this brain tick (now) has searched
        DRY_TICK_CELLS cells already). s8t355 SEAMSTEP: also 2 cells straight over a one-cell blocked WET cell between open wet cells (SEAM_COST; the
        pier pieces' seam), not over a seam marked bad (_seam_bad, SEAM_BAD_S)"""
        import heapq
        x0, x1, z0, z1 = box
        if (x1 - x0) * (z1 - z0) > DRY_EXP: return None
        tk_ = self.__dict__.get("_dryb"); nw_ = time.time() if now is None else now
        if tk_ is None or tk_[0] != nw_: tk_ = self._dryb = [nw_, 0]
        if tk_[1] >= DRY_TICK_CELLS and not force: return "wait"
        if not isinstance(cands, dict): cands = {tuple(c_): 0.0 for c_ in cands}
        nv = self.nav; ok_c = {}
        def ok(gx, gz):
            r = ok_c.get((gx, gz))
            if r is None:
                kk = nv._k(gx + 0.5, gz + 0.5) if (x0 <= gx <= x1 and z0 <= gz <= z1) else None
                r = ok_c[(gx, gz)] = kk is not None and not nv.grid[kk] and not nv.in_water(gx + 0.5, gz + 0.5)
            return r
        sx, sz = int(math.floor(b["x"])), int(math.floor(b["z"]))
        if not ok(sx, sz):
            st_ = [((sx + ox + 0.5 - b["x"]) ** 2 + (sz + oz + 0.5 - b["z"]) ** 2, sx + ox, sz + oz) for ox in (-1, 0, 1) for oz in (-1, 0, 1) if ok(sx + ox, sz + oz)]
            if not st_: return None
            _, sx, sz = min(st_)
        goal = {(int(math.floor(cx)), int(math.floor(cz))): float(m_) for (cx, cz), m_ in cands.items()}
        dist = {(sx, sz): 0}; prev = {}; pq = [(0, sx, sz)]; best_ = None; lim_ = None; n_ = 0
        sb_ = self.__dict__.get("_seam_bad") or {}; tw_ = time.time()
        def seam(ax, az, mx, mz, nx, nz):   # s8t355 SEAMSTEP: (mx, mz) a blocked wet cell between the open wet cells (ax, az) / (nx, nz), not known bad
            if not (x0 <= mx <= x1 and z0 <= mz <= z1) or tw_ - sb_.get((mx, mz), -1e9) < SEAM_BAD_S: return False
            km = nv._k(mx + 0.5, mz + 0.5)
            return km is not None and bool(nv.grid[km]) and nv.is_wet(mx + 0.5, mz + 0.5) and nv.is_wet(ax + 0.5, az + 0.5) and nv.is_wet(nx + 0.5, nz + 0.5)
        sm_ = SEAMSTEP_ON and hasattr(nv, "is_wet")
        while pq:
            d, gx, gz = heapq.heappop(pq)
            if d > dist.get((gx, gz), 1 << 30): continue
            if lim_ is not None and d > lim_: break
            n_ += 1
            if (gx, gz) in goal:   # s8t353 review: walk on up to DRY_SLACK past the first in-reach cell for one deeper in reach
                kb_ = (-goal[(gx, gz)], d)
                if best_ is None or kb_ < best_[0]: best_ = (kb_, (gx, gz))
                if lim_ is None: lim_ = d + DRY_SLACK
            for ox, oz, c in ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14)):
                nx, nz = gx + ox, gz + oz
                if not ok(nx, nz) or (ox and oz and (not ok(gx + ox, gz) or not ok(gx, gz + oz))): continue
                if d + c < dist.get((nx, nz), 1 << 30): dist[(nx, nz)] = d + c; prev[(nx, nz)] = (gx, gz); heapq.heappush(pq, (d + c, nx, nz))
            if sm_:   # s8t355: over a one-cell seam, straight
                for ox, oz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    mx, mz, nx, nz = gx + ox, gz + oz, gx + 2 * ox, gz + 2 * oz
                    if ok(mx, mz) or not ok(nx, nz) or d + SEAM_COST >= dist.get((nx, nz), 1 << 30) or not seam(gx, gz, mx, mz, nx, nz): continue
                    dist[(nx, nz)] = d + SEAM_COST; prev[(nx, nz)] = (gx, gz); heapq.heappush(pq, (d + SEAM_COST, nx, nz))
        tk_[1] += n_
        if best_ is None: return None
        hit = best_[1]
        ch = [hit]
        while ch[-1] in prev: ch.append(prev[ch[-1]])
        ch.reverse()
        pts = [(ch[k][0] + 0.5, ch[k][1] + 0.5) for k in range(1, len(ch))
               if k == len(ch) - 1 or (ch[k][0] - ch[k - 1][0], ch[k][1] - ch[k - 1][1]) != (ch[k + 1][0] - ch[k][0], ch[k + 1][1] - ch[k][1])]
        return (hit[0] + 0.5, hit[1] + 0.5), pts or [(hit[0] + 0.5, hit[1] + 0.5)]
    def boat_faster(self, i, b, W, t, cp_, cpd, dw_, now):
        """v59z196 (rule at LC_FOOT_MS in shore_craft) -> True when landing craft W gets bot i to point cp_ at least LC_GAIN_S sooner than the dry
        walk dw_ = (walk m, straight m); with no trip estimate (ferry.trip_eta None / missing) the v59z194 distance rule decides"""
        te_ = getattr(self.naval.ferry, "trip_eta", None)
        eta_ = te_(W, t, cp_, now) if te_ is not None else None
        lw_ = self.__dict__.setdefault("_scw_log", {}); log_ = now - lw_.get((i, W["root"]), -1e9) > 60.0 and self.ctx.stats.get("shore_craft_walk", 0) + self.ctx.stats.get("shore_craft_faster", 0) <= 300
        if eta_ is None:
            if dw_[0] <= LC_WALK_K * dw_[1] + LC_WALK_ADD_M:
                self.ctx.inc("shore_craft_walk")
                if log_: lw_[(i, W["root"])] = now; self.ctx.log(f"SHORECRAFT bot{i}: walks to {cp_} ({dw_[0]:.0f} m on foot without deep water vs {dw_[1]:.0f} m straight) - no trip estimate for {W['name']}, no landing craft")
                return False
            return True
        boat_m, (bx, bz), kind_ = eta_
        # the craft's own bank (the waterline cell nearest its centre, cached SHORE_LAND_KEEP_S): a bot whose straight line to it crosses WET_ROUTE_M
        # of water stands on the other side (Anzio: the harbour pair moor at the west bank (1175,1118) and the east bank (1209,1134) of the channel
        # [V nav.nearest_land, scratchpad lcland.py]) - no time rule [D]
        lc_ = self.__dict__.setdefault("_shbank", {}); c_ = lc_.get(W["root"])
        if c_ is None or now - c_[1] > SHORE_LAND_KEEP_S:
            try: ln_ = self.nav.nearest_land(W["x"], W["z"], rmax=SHORE_LAND_R, inland=0) if hasattr(self.nav, "nearest_land") else None
            except Exception: ln_ = None
            c_ = lc_[W["root"]] = (ln_, now)
        if c_[0] is not None:
            L_ = math.hypot(c_[0][0] - b["x"], c_[0][1] - b["z"]); k_ = max(1, int(L_ / 4.0))
            wet_ = sum(4.0 for q in range(1, k_) if self.naval.depth(b["x"] + (c_[0][0] - b["x"]) * q / k_, b["z"] + (c_[0][1] - b["z"]) * q / k_) >= 1.0)
            if wet_ >= WET_ROUTE_M: self.ctx.inc("shore_craft_across"); return False
        to_ = math.hypot(W["x"] - b["x"], W["z"] - b["z"]) * LC_DETOUR_K
        land_ = self._beach_walk(cp_, bx, bz, cpd)
        tb_ = to_ / LC_FOOT_MS + LC_BOARD_S + boat_m / LC_BOAT_MS + land_ / LC_FOOT_MS; tw_ = dw_[0] / LC_FOOT_MS
        ok_ = tb_ + LC_GAIN_S <= tw_
        self.ctx.inc("shore_craft_faster" if ok_ else "shore_craft_walk")
        if ok_: self.__dict__.setdefault("_sc_timed", {})[(i, W["root"])] = now   # the BOARD plan start marks it 'timed' (ferry.want_cp, naval.TIMED_HOLD_S)
        if log_:
            lw_[(i, W["root"])] = now
            self.ctx.log(f"SHORECRAFT bot{i}: {'TAKES' if ok_ else 'walks, not'} {W['name']} for {cp_} - boat {tb_:.0f} s (walk {to_:.0f} m to it, board {LC_BOARD_S:.0f} s, {kind_} {boat_m:.0f} m to the beach ({bx:.0f},{bz:.0f}), walk {land_:.0f} m from it) vs dry walk {tw_:.0f} s ({dw_[0]:.0f} m)")
        return ok_
    def _beach_walk(self, cp_, bx, bz, cpd):
        """v59z196: walk (m) from beach cell (bx, bz) to point cp_: its metric walking field at the beach (or the nearest land within 20 m), else
        1.3 x the straight distance [D]"""
        nv = self.nav; mf_ = getattr(nv, "mfield", None); st_ = math.hypot(cpd[cp_][0] - bx, cpd[cp_][1] - bz)
        if not isinstance(mf_, dict) or mf_.get(cp_) is None or not hasattr(nv, "open_k"): return 1.3 * st_
        try:
            k_ = nv.open_k(bx, bz)
            if k_ is None and hasattr(nv, "nearest_land"):
                ln_ = nv.nearest_land(bx, bz, rmax=20)
                k_ = nv.open_k(ln_[0], ln_[1]) if ln_ is not None else None
            if k_ is not None and mf_[cp_][k_] != 65535: return mf_[cp_][k_] / 10.0
        except Exception: self.ctx.inc("shore_beach_walk_exc")
        return 1.3 * st_
    def dry_walk(self, i, b, cp_, cpd, now):
        """v59z194 (rule in shore_craft) -> (walk m, straight m) when the metric walking field of point cp_ (no deep-water cells - nav.dist) reaches
        bot i, else None (no such walk, or the nav file has no separate metric field); cached per bot and point for WET_ROUTE_S"""
        c_ = self.__dict__.setdefault("_dryw", {}).get(i)
        if c_ is not None and c_[1] == cp_ and now - c_[0] < WET_ROUTE_S: return c_[2]
        r_ = None; nv = self.nav; mf_ = getattr(nv, "mfield", None)
        if isinstance(mf_, dict) and mf_ is not getattr(nv, "field", None) and mf_.get(cp_) is not None and hasattr(nv, "open_k"):
            k_ = nv.open_k(b["x"], b["z"])
            if k_ is not None and mf_[cp_][k_] != 65535: r_ = (mf_[cp_][k_] / 10.0, math.hypot(cpd[cp_][0] - b["x"], cpd[cp_][1] - b["z"]))
            elif self.bot_swimming(b) and hasattr(nv, "nearest_land"):
                # v59z195 (s8t287 FACTS [V bf42brain.log]: bot28, swimming in the harbour channel at (1182,1355) 235 m from the radiobunker, was
                # offered the Lcvp 187 m back down the channel ('BOARD bot28 -> Lcvp (lcvp, base) as driver, 187 m' 11:50:14), swam 55 s, boarded,
                # grounded it and died at it 3 min later - his own cell is water, so this rule had no walk to compare): a swimmer counts from the
                # nearest land within DRY_SWIM_M, the swim to it counted DRY_SWIM_K times [D]
                ln_ = nv.nearest_land(b["x"], b["z"], rmax=int(DRY_SWIM_M))
                k2_ = nv.open_k(ln_[0], ln_[1]) if ln_ is not None else None
                if k2_ is not None and mf_[cp_][k2_] != 65535:
                    r_ = (mf_[cp_][k2_] / 10.0 + DRY_SWIM_K * math.hypot(ln_[0] - b["x"], ln_[1] - b["z"]), math.hypot(cpd[cp_][0] - b["x"], cpd[cp_][1] - b["z"])); self.ctx.inc("shore_craft_swim_walk")
        self._dryw[i] = (now, cp_, r_); return r_
    def trans_needs_pilot(self, W, i, air_):
        """v59z160 (USER Mimoyecques 2026-11-22: 'Bots that spawn in the C47 at the start of the mission don't fly it and takeoff'. FACTS [V BF42AI.log
        census 3/4 + bf42brain.log]: 6 Allied AI spawned SEATED in the C47 before the brain had rows for them (REGFAIL soldierMat 2498 - a seated AI
        drives no soldier), the DLL ejected all 6 (v103b) and they registered on foot beside it; crew.want_board offered a parked plane's driver seat
        only when the plane was EMPTY and trans_seats gave paratrooper seats whenever ANY crew sat in it - so bots kept boarding the pilotless C47 as
        passengers ('CRAFTHOLD ... holds', bot12/22/8 from 00:37:33) and nobody took the cockpit until a dead bot respawned on it 2 min later):
        -> True when W is an own transport plane parked with crew aboard but no pilot, no player aboard and no other bot walking to its driver seat"""
        if air_ is None or not air_.is_transport(W) or self.driver_of(W) is not None: return False
        if self.person_drives(W) or (any(c == "H" for c in W.get("crew") or []) and not self.player_pax_waits(W)): return False   # v59z58: a plane with the player aboard stays his (v59z178: unless he sits in the back)
        return not any(j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"] and p.get("seat") == "driver" for j, p in self.ctx.plan.items())
    def person_drives(self, W):
        """s8t347 (final review): another human player sits in the driver / pilot seat of W - that person's B 25 (the controlled object) is the
        vehicle root, as for a bot driver (vehicle_of_bot v53b); a person in a back seat is a passenger, not a pilot"""
        return any((self.ctx.bots.get(p) or {}).get("veh") == W.get("root") for p in W.get("pcrew") or [])
    def player_pax_waits(self, W):
        """v59z178 (USER 2026-11-24: 'A few times bots sat idle in the passenger seat, and nobody took the pilot seat so the C47 never left the base.
        If no bot/player is getting in the pilot seat after 5-10 s, can one of the bots get in the pilot seat?'. FACT [V 23:50 log]: the player
        boarded the parked C47 23:50:37, bots 10 / 52 / 49 took passenger seats 23:50:51-23:51:06, nothing moved until 23:51:36; v59z58 / v59z160
        leave a plane with the player aboard to him): -> True when the player is in W but, by the DLL 'hkeys' seat report (seatswap), NOT in its
        driver seat, and W has stood parked with no pilot for TRANS_PLAYER_WAIT_S [D]"""
        ss_ = getattr(self.naval, "seatswap", None) if self.naval is not None else None
        hp_ = self.__dict__.setdefault("_hpax", {}); now_ = time.time()
        try: r_ = int(str(W.get("root")), 16)
        except (TypeError, ValueError): r_ = None
        if ss_ is None or r_ is None or now_ - ss_.t_info >= 3.0 or ss_.hroot != r_ or ss_.hseat == ss_.hroot or (W.get("speed") or 0.0) > 1.0:
            hp_.pop(W.get("root"), None); return False   # no fresh seat report for this plane, or the player sits in its driver seat
        t0_ = hp_.setdefault(W["root"], now_)
        return now_ - t0_ >= TRANS_PLAYER_WAIT_S
    def wants_seat(self, v, t, i, before=None):
        """-> 'driver' / 'gunner' / 'passenger' / None: the seat kind bot i should board in v [D]. s8t363 RELBOARD: before = (t0, i) of bot i's own
        BOARD plan -> only claims started before it count (the first claimer of a kept post keeps it; None = every claim, as before)"""
        seats = self.seats(v)
        if not seats or not v.get("mobile"): return None
        claims = [p.get("seat") for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == v["root"]
                  and (before is None or (p.get("t0", 0.0), j) < before)
                  and not (DEADCLAIM_ON and time.time() - (getattr(self.ctx, "inp_dead", None) or {}).get(j, -1e9) <= DEADCLAIM_S)]   # s8t364 DEADCLAIM: a frozen man's claim holds no seat
        occ = len(v.get("crew") or []) + len(v.get("pcrew") or []) + len(claims)
        if occ >= len(seats): return None
        drv = self.driver_of(v) is not None or "driver" in claims or self.person_drives(v)   # s8t347 final review: + another human player at the wheel
        role = self.role(v); st = self.vs.get(v["root"]) or {}
        rel_ = self.naval is not None and self.naval.is_ship(v) and self.naval.rel_on(t)   # v59z55b ship post release (naval.release_tick)
        if not drv and not (rel_ and role == "carrier"): return "driver"
        guns = sum(1 for s in seats[1:] if s.get("role") == "gunner")
        if rel_:
            guns = min(guns, self.naval.rel_guns(v, t, time.time()))   # v59z109: a gunner only while the ship is threatened
        if role == "carrier" and self.naval is not None:   # v59e: USER 'driver plus two AA guns ... under heavier threat, bump it to four AA' (naval.posts_tick)
            guns = min(guns, self.naval.aa_quota.get(v["root"], 2))
        gun_taken = sum(1 for c in v.get("crew") or [] if c != "H" and (self.ctx.bots.get(c) or {}).get("veh") not in (None, v["root"]) and (self.ctx.bots.get(c) or {}).get("gun") is not None
                        and not self.pax_gunseat(c, self.ctx.bots.get(c) or {}, v)) + claims.count("gunner") \
                   + sum(1 for p in v.get("pcrew") or [] if (self.ctx.bots.get(p) or {}).get("veh") not in (None, "0x00000000", "0", v["root"]))   # v59z230 review: an LVT4 passenger seat with gun fields is not an MG seat; s8t347: + human players in other seats (as naval.posts_tick)
        if guns and gun_taken < guns: return "gunner"
        if self.driver_of(v) is not None and ((role == "apc" and st.get("mode") == "load") or (role == "jeep" and v.get("speed", 0.0) < 1.0 and st.get("mode") in (None, "flank"))):
            # v59z116 NO SEAT IN A TRUCK THAT STANDS AT A POINT (USER quick test 2026-11-16 13:18, pic 1: German soldiers standing round an Opel Blitz
            # at the lumber mill with a Polish soldier among them. FACTS [V log, 8.9 min]: 'BOARD ... Opelblitz as passenger' 205x (bot54 35x), 'CREWEXIT:
            # stopped at openbase_lumbermill_Cpoint' 147x, each 2 s after boarding; the driver (bot57) held the truck inside the capture radius
            # ('why halt'); passenger(): a stopped jeep / APC within max(60 m, radius) of a point that is not ours puts its passengers out - and
            # this rule seated them again): no passenger seat in a vehicle standing where its passengers must get out [D]
            own_ = self.cps.owner if self.cps is not None else {}
            if any(own_.get(n_) != t and math.hypot(c_[0] - v["x"], c_[1] - v["z"]) < max(60.0, c_[2]) for n_, c_ in self.cp_list().items()): self.ctx.inc("board_pas_at_point"); return None
            return "passenger"
        return None
    def selfrep_ok(self, i, v, st, t, now, tgt):
        """v59z109: may the driver get out and repair this tank now?"""
        eng = self.eng; hp = v.get("hp")
        if hp is not None and hp < st.get("sr_hp", hp) - 0.01: st["sr_hit"] = now
        st["sr_hp"] = hp; st.setdefault("sr_hit", now)
        if tgt is not None: st["sr_hit"] = now
        if eng is None or eng.idx(i, "RepairPack") is None:
            self.ctx.inc("crew_selfrep_nokit")
            # v59z110 (FACT [V round on v59z109]: crew_selfrep_nokit 965, starts 0 - no engineer drove, or a seated bot's kit cannot be read?)
            if eng is not None and i not in self.__dict__.setdefault("_srdiag", set()) and len(self._srdiag) < 12:
                self._srdiag.add(i); self.ctx.log(f"SELFREPDIAG bot{i} {v['name']} health {self.veh.frac(v):.2f}: no RepairPack in the driver's items {sorted(set(eng.items.by_index(i).values()))}")
            return False
        if now - st["sr_hit"] < SELFREP_QUIET_S or now - st.get("contact", -1e9) < SELFREP_QUIET_S or now - st.get("selfrep_t", -1e9) < SELFREP_COOL_S: return False
        if now - eng.__dict__.get("norepair", {}).get((v["root"], t), -1e9) < SELFREP_COOL_S: return False
        if v.get("pcrew") or any(c == "H" for c in v.get("crew") or []): return False   # a human aboard decides himself
        if any(math.hypot(e[0] - v["x"], e[1] - v["z"]) < SELFREP_SAFE_M for e in self.known_enemies(t, now)): self.ctx.inc("crew_selfrep_unsafe"); return False
        return True
    def selfrep_step(self, i, b, pl, now):
        """v59z109 -> True while bot i is out of its tank to repair it (the REPAIR plan is started here; no boarding meanwhile)"""
        sr = self.selfrep.get(i)
        if sr is None: return False
        def end(why):
            v_ = self.veh.v.get(sr["root"]) or {}; self.selfrep.pop(i, None); self.refused.pop(sr["root"], None); self.board_t.pop(i, None)
            self.ctx.inc("crew_selfrep_" + why.split()[0]); self.ctx.log(f"SELFREPAIR bot{i} {sr['name']}: {why}, hp {sr.get('hp0')} -> {v_.get('hp')}, {now - sr['t0']:.0f} s")
            return False
        if b.get("veh") not in (None, "0x00000000", "0"):
            return end("still aboard") if now - sr["t0"] > 14.0 else False
        v = self.veh.v.get(sr["root"])
        if v is None or not self.veh.alive(v): return end("gone")
        if sr.get("mine") is not None:   # s8t432 MINEWAY: out to clear the mines ahead, then back in
            why_ = self.mway.self_step(i, b, sr, now); return end("mine " + why_) if why_ else True
        f = self.veh.frac(v)
        if sr.get("started"): return end("done" if (f is not None and f > SELFREP_FRAC) else "stopped")   # the REPAIR plan is over (this is not reached while it runs)
        if now - sr.setdefault("foot_t", now) > SELFREP_START_S: return end("nostart")   # on foot this long and no repair started (not below the start health, moving, refused)
        if now - sr.get("try_t", -1e9) < 0.5: return True
        sr["try_t"] = now; self.refused[sr["root"]] = now
        if self.eng is not None and self.eng.want_repair(i, b, self.team(i), now): sr["started"] = now; self.refused[sr["root"]] = now + 30.0; self.ctx.inc("crew_selfrep_repair"); return True
        return True
    def want_board(self, i, b, pl, now, ab_ctl):
        """idle / travelling bot (no enemy in sight): board an own vehicle that needs crew -> True if a BOARD plan started"""
        if now - self.board_t.get(i, -1e9) < BOARD_EVERY_S: return False
        self.board_t[i] = now
        t = self.team(i)
        if t not in (1, 2) or b.get("veh") not in (None, "0x00000000", "0"): return False
        cmd_ = getattr(self.ctx, "cmd", None)
        if cmd_ is not None and getattr(cmd_, "garrison_keep", None) and cmd_.garrison_keep(i): self.ctx.inc("board_skip_garrison"); return False   # v59z83: the garrison's men on foot
        if self.naval is not None and self.naval.spawn_pending(i, b, now): self.ctx.inc("board_wait_spawnfix"); return False   # v59g: in the water, about to be put on deck
        ship_on = self.naval.on_ship(b) if self.naval is not None else None   # v59: the ship this bot stands on
        if ship_on is not None and hasattr(self.naval, "deck_out") and self.naval.deck_out(i, ship_on, now): self.ctx.inc("board_skip_deckstall"); return False   # s8t369 DECKSTALL (rules at naval.DECK_STALL_ON): his deck walk here failed - over the side (ship_hold)
        kit = self.kit_ok(i)
        eng_ = PLANEENG_ON and not kit and self.plane_eng(i)   # s8t376 PLANEENG (rule at PLANEENG_ON): an engineer may take a parked plane on any map
        kf_ = self.__dict__.get("_kit_free")   # v59z112: a vehicle that got a crew starts its 'stood free' clock again (kit_gate)
        if kf_:
            for r_ in [r_ for r_ in kf_ if (self.veh.v.get(r_) or {}).get("crew") or (self.veh.v.get(r_) or {}).get("pcrew") or r_ not in self.veh.v]: kf_.pop(r_, None)
        ks_ = getattr(self.ctx, "kitsel", None); kcls_ = ks_.kit_class(i) if ks_ is not None else None   # v59z112: 'pilot' / 'crew' / 'other' / None
        pin = self._spawn_job_pick(i, b, t, ship_on, now)   # v59z39: the vehicle this bot was spawned beside (spawnsel job) comes first
        fw_ = OBJCREW_ON and i in (self.ctx.__dict__.get("field_wait") or {})   # s8t376: an airfield waiter (objfield) - a plane or his ride jeep only
        if pin is None and FIELDRIDE_ON and not (fw_ and self._plane_in_reach(i, b, t, now)): pin = self._field_ride_pin(i, b, t, now)   # s8t375 FIELDRIDE (rule at FIELDRIDE_ON): the jeep objfield picked for his ride
        if JOBPLACE_ON and pin is None and (self.__dict__.get("_jp_wait") or {}).pop(i, None) == now:   # s8t368 review JOBPLACE: the pinned job is kept for a retry -
            self.ctx.inc("spawnjob_wait_board"); return False   # no other plane / craft this board check (it would start a BOARD plan and the retry never comes)
        st_j = ((getattr(getattr(self.naval, "air", None), "steal", None) or {}).get(t) if self.naval is not None else None)   # v59z58c: a plane-steal job ignores the kit
        sub_near = self.naval is not None and self.naval.sub is not None and any(self.naval.sub.is_sub(w) and math.hypot(w["x"] - b["x"], w["z"] - b["z"]) < SUB_BOARD_M for w in self.veh.v.values())   # v59z60: on a sub's deck
        air_t = getattr(self.naval, "air", None) if self.naval is not None else None
        # v59z190 (USER 09:21 test: 'Too many bots still spawn and sit idle on the Allied main cap island'. FACTS [V bf42brain.log]: 10-15 t2 bots WETHOLD
        # every minute at (998,1519) / (1032,1517) / (1078,1519) / (1204,1634) - 126-194 m from the C47 spawn (1010,1645); trans_seats offered the waiting
        # C47 only within BOARD_BASE_M 90 m; 'air_trans_go_nobody 8' - it left empty): a man whose way to his point crosses a sea gets its seats within WET_RIDE_M
        trans_ = self.trans_seats(i, b, t, now, air_t) if (air_t is not None and ship_on is None) else []   # v59z136: crewed transport planes waiting on the ground
        pgun_ = self.gun_plane_seats(i, b, t, now, air_t) if (PLANEGUN_ON and air_t is not None and ship_on is None) else []   # s8t372 BOMBER GUNNERS
        if not trans_ and air_t is not None and ship_on is None and pl and pl.get("state") == "OBJ" and self.nav is not None and hasattr(self.nav, "in_water"):
            cpw_ = self.cp_list() or {}; cpn_ = pl.get("cp")
            far_ = self.trans_seats(i, b, t, now, air_t, WET_RIDE_M) if cpn_ in cpw_ else []
            if far_ and self._wet_cross(i, b, cpn_, cpw_, now) >= WET_CROSS_M: trans_ = far_   # the sea test only when a transport waits in reach
        ride_ = bool(trans_) or bool(pgun_) or not kit and any(self.role(w) in RIDE_ROLES and self.own_team(w) == t and math.hypot(w["x"] - b["x"], w["z"] - b["z"]) <= BOARD_BASE_M for w in self.veh.v.values())   # v59z129: a ride is near
        shore_ = self.shore_craft(i, b, t, pl, now) if (ship_on is None and pin is None) else []   # v59z160: landing craft at a shore, when the way crosses water
        if fw_: ride_ = False; trans_ = []; pgun_ = []; shore_ = []   # s8t376: an airfield waiter's seats: the plane or his ride jeep
        if not kit and not eng_ and ship_on is None and pin is None and not sub_near and not ride_ and not shore_ and not (st_j and st_j.get("i") == i): return False   # v59 (USER: engineers should generally man ship posts): every kit may crew a ship
        on_foot = sum(1 for j, bj in self.ctx.bots.items() if bj["kind"] == 2 and ab_ctl(j) and self.team(j) == t and bj.get("veh") in (None, "0x00000000", "0"))
        wet_ = self.wet_route(i, b, pl, now)   # v59z129: this bot's way to its point crosses water -> amphibious vehicles first
        best = pin
        if pin is not None and self.burning(pin[1] if isinstance(pin, tuple) and len(pin) > 1 and isinstance(pin[1], dict) else None): pin = None; best = None; self.ctx.inc("board_skip_burning")   # v59z167
        for v in (self.veh.v.values() if pin is None else ()):
            if not v.get("mobile") or not self.veh.alive(v) or now - self.refused.get(v["root"], -1e9) < 60.0: continue
            if self.burning(v): self.ctx.inc("board_skip_burning"); continue   # v59z167: it would be left at once (seat_exit_tick)
            je_ = self.jeject.get(v["root"])   # v59z133: a jeep its crew left under threat - no boarding while a known enemy is within JEEP_REBOARD_R
            if je_ and now - je_[0] < JEEP_REBOARD_KEEP_S and self.jeep_threat_near(v, t, now, JEEP_REBOARD_R, TEAM_MEM_S) is not None: self.ctx.inc("crew_jeep_reboard_wait"); continue
            if self.role(v) is None: continue   # v59: no brain controller for this class (planes, landing craft, subs) - the native AI keeps them
            if fw_: self.ctx.inc("board_skip_waiter"); continue   # s8t376: an airfield waiter takes no other ride (FACT 22:27-22:30: they rode passenger to the factory)
            if VEHUSE_ON and self.veh_useless(v, t, now): self.ctx.inc("board_skip_useless"); continue   # s8t374 VEHUSE (rule at VEHUSE_ON)
            go_ = self.gunout.get(i)
            if go_ and go_[0] == v["root"] and now - go_[1] < GUNOUT_KEEP_S: self.ctx.inc("board_skip_gunout"); continue   # v59z230: ordered out to fight on foot - not back in at once
            # s8t332 (FH Iwo 21:23 FACTS [V replay]: after the player's BAIL OUT at 21:23:07 bot37 took the LVT4's driver seat at t 105, bot20 seat 3 at 113.5,
            # bot24 seat 5 at 115.9 - the v59z219 'bailed' memory only stopped landing-craft offers): a man the player ordered out (or put out under fire)
            # does not board that vehicle again for BAILED_KEEP_S [D]
            if PAX_FIRE_ON and now - (self.__dict__.get("bailed") or {}).get((i, v["root"]), -1e9) < BAILED_KEEP_S: self.ctx.inc("board_skip_bailed"); continue
            if APCCLOSE_ON and self.role(v) in ("apc", "jeep") and self._tank_near(v, t, now, APC_REBOARD_M) is not None: self.ctx.inc("board_skip_tanknear"); continue   # s8t428 APCCLOSE (4)
            if self.naval is None and self.role(v) in SHIP_ROLE.values(): continue   # v59b: no ship module -> ships stay native
            ship = self.naval is not None and self.naval.is_ship(v)
            if ship and ship_on is not v: continue   # v59: a ship's seats are boarded from its own deck
            if ship and now - self.naval.nogo.get((i, v["root"]), -1e9) < 30.0: continue
            if not ship and not kit and self.role(v) not in ("submarine",) + RIDE_ROLES: continue   # v59z60: every kit may take a sub (it is boarded from its own deck); v59z129: + a PASSENGER seat (below)
            if self.own_team(v) != t or (self.veh.frac(v) is not None and self.veh.frac(v) < 0.25): continue
            if v.get("pcrew") or any((c == "H") or self.team(c) not in (t, None) for c in v.get("crew") or []): continue
            d = math.hypot(v["x"] - b["x"], v["z"] - b["z"]); base = self.is_base(v)
            if not ship and d > (BOARD_BASE_M if base else BOARD_NEAR_M): continue
            if self.role(v) == "submarine" and d > SUB_BOARD_M: continue   # v59z60: a sub is boarded from its own deck / beside it, never walked to across the water
            seat = self.wants_seat(v, t, i)
            amph_ = wet_ and not ship and self.amphibious(v)
            if amph_ and seat is None and self.driver_of(v) is not None and v["speed"] < 1.5 and len(v.get("crew") or []) + len(v.get("pcrew") or []) < len(self.seats(v)): seat = "passenger"   # a ride across
            if seat == "gunner" and now - (self.vs.get(v["root"]) or {}).get("gun_out_t", -1e9) < GUNOUT_KEEP_S: self.ctx.inc("board_skip_gunout_seat"); continue   # v59z230: its MG gunners were sent to fight on foot - the men just put out do not take the guns again
            if not ship and not kit and self.role(v) in RIDE_ROLES and seat != "passenger": continue   # v59z129: engineers / medics ride, they do not crew
            if seat is None or (seat != "driver" and on_foot <= MIN_ON_FOOT and not ship): continue
            if ship and self.naval.seat_entry(v, seat, b) is None: self.ctx.inc("board_skip_unreach"); continue   # v59h s8t7: 60+ 'no free seat entry / craft entry not reachable after 0.0 s'

            if seat == "driver" and not ship and self.role(v) in KIT_VEH_ROLES and not self.kit_gate(i, t, v, "crew", now): continue   # v59z112
            if seat != "driver" and v["speed"] > 1.5 and not ship: continue   # v59: a bot on the ship moves with it   # v53e (s7t3: 22 gunner walks to a driving Priest restarted every second, 'vehicle left')
            # nearest free bot per vehicle: skip if a teammate on foot is clearly nearer and idle (avoids several walking to one seat)
            key = ((-3 if ship else -1 if (kcls_ == "crew" and self.role(v) in KIT_VEH_ROLES) else 0) if seat == "driver" else (-3 if ship and seat == "gunner" else 1), ROLE_PRIO.get(self.role(v), 9), 0 if base else 1, d)   # v59z
            if amph_: key = (-5,) + key[1:]; self.ctx.inc("board_amph_pref")   # v59z129: across water an amphibious vehicle comes first (any seat)112: a crew-kit bot takes a tank / TD / APC / artillery driver seat before any other land seat   # s8t51 (USER s8t50: 'The Japanese carrier had no one in it'; FACT: the ferry test tier -1 for landing craft beat the Shokaku driver seat (0) for every bot, all round): a ship's empty driver seat comes before the test tiers
            if best is None or key < best[0]: best = (key, v, seat, d)
        if ship_on is not None and self.naval is not None and pin is None:   # v59e: planes parked on / landing craft hanging from this ship, after its posts
            self.__dict__.setdefault("_craft_unr", {})[i] = set()   # v59z53c: craft this bot could not walk to (marked for spawnsel only if it then waits on deck)
            why_ = self.__dict__.setdefault("_craft_why", {})[i] = {}   # v59z48: why no landing craft / plane of this ship was offered (SHIPHOLD line)
            def _w(k): why_[k] = why_.get(k, 0) + 1
            for W in self.veh.v.values():
                if W.get("vtype") not in CRAFT_VT or not self.veh.alive(W): continue
                if self.naval.craft_ship(W) is not ship_on: continue
                if self.burning(W): _w("burning"); continue   # v59z167
                if now - self.refused.get(W["root"], -1e9) < 60.0: _w("refused"); continue
                if now - self.naval.nogo.get((i, W["root"]), -1e9) < 30.0: _w("nogo"); continue
                ot = self.own_team(W)
                if ot is None: ot = self.own_team(ship_on)
                # v59z58 (USER s8t112: 'bots not getting in the landing craft when I was first to board and moved to the driver position'. FACT [V log
                # 00:11:31]: 'SHIPHOLD bot38 on PrinceOW: nothing free to board ... other team / player 1' - a craft with the player aboard was never
                # offered): a LANDING CRAFT of our team with the player aboard is offered (planes with the player stay his) [D]
                if CRAFTTEAM_ON:   # s8t361 CRAFTTEAM (rule at CRAFTTEAM_ON): occupants by their known teams, unknown never refuses
                    ct_ = self._craft_team(i, W, ship_on, t, ot, now)
                    if ct_ is not None: _w(ct_); continue
                elif self._craft_team_old(W, t, ot): _w("other team / player"); continue
                cs = self.naval.craft_seat(W, ship_on, t, i, now)
                if cs is None: _w("full / claimed"); continue
                if self.naval.craft_entry(ship_on, W, cs[0], b) is None: self.ctx.inc("board_skip_unreach"); _w("entry unreachable"); self.__dict__.setdefault("_craft_unr", {}).setdefault(i, set()).add(W["root"]); continue   # v59h: only what this bot can walk to (repeats -> SHIPHOLD)
                air_, fer_ = getattr(self.naval, "air", None), getattr(self.naval, "ferry", None)   # v59z11 test modes: planes / landing craft first
                if CRAFT_VT[W["vtype"]] == "plane" and cs[0] == "driver" and not (air_ is not None and air_.test) and not self.kit_gate(i, t, W, "pilot", now): _w("kit: a pilot first"); continue   # v59z112
                _w("offered")
                seat_, tier = cs; d = math.hypot(W["x"] - b["x"], W["z"] - b["z"])
                if CRAFT_VT[W["vtype"]] == "plane" and seat_ == "driver" and kcls_ == "pilot": tier = min(tier, -4)   # v59z112: a pilot-kit bot takes a plane before a ship post (-3)
                if CRAFT_VT[W["vtype"]] == "plane" and air_ is not None and air_.test:
                    if seat_ == "driver" and air_.test_slots() > 0: tier = -2
                elif CRAFT_VT[W["vtype"]] == "lcvp" and fer_ is not None and fer_.test: tier = -1
                key = (tier, 9, 0, d)
                if best is None or key < best[0]: best = (key, W, seat_, d)
        air_s = getattr(self.naval, "air", None) if self.naval is not None else None
        thief = (getattr(air_s, "steal", None) or {}).get(t) if air_s is not None else None   # v59z58c: this team's plane-steal job (air.steal_tick)
        thief = thief if (thief and thief["i"] == i) else None
        if ship_on is None and (kit or eng_ or thief) and air_s is not None and pin is None:   # v59z11: planes parked on land (runway takeoff); s8t376: + engineers
            cpd = self.cp_list(); own_ = self.cps.owner if self.cps is not None else {}
            for W in self.veh.v.values():
                if CRAFT_VT.get(W.get("vtype")) != "plane" or not self.veh.alive(W) or W.get("speed", 0.0) > 1.0 or self.burning(W): continue   # v59z167: + burning
                if (W.get("crew") or W.get("pcrew")) and not self.trans_needs_pilot(W, i, air_s): continue   # v59z160: + a transport with paratroopers aboard and no pilot
                if now - self.refused.get(W["root"], -1e9) < 60.0 or self.naval.craft_ship(W) is not None: continue
                if any(j != i and p_ and p_.get("state") == "BOARD" and p_.get("root") == W["root"] for j, p_ in self.ctx.plan.items()): continue   # v59z13 s8t42: 6 bots took one SBD-T
                d = math.hypot(W["x"] - b["x"], W["z"] - b["z"])
                mine_ = thief is not None and thief["root"] == W["root"]
                if d > (STEAL_BOARD_M if mine_ else BOARD_BASE_M): continue
                ot = self.own_team(W)
                near = [n for n, c in cpd.items() if math.hypot(c[0] - W["x"], c[1] - W["z"]) < 150.0]
                if ot is None:   # [D] an empty plane's team = the owner of a control point within 150 m (its airfield); s8t372: else its spawner's team
                    ot = self.plane_home_team(W, own_, cpd)
                stolen_ = False
                if ot != t and (mine_ or (near and own_.get(near[0]) == t)):   # v59z58c: the steal job's plane / an enemy plane left on an airfield we hold
                    stolen_ = True
                if ot != t and not stolen_: continue
                air_ = self.naval.air
                if not mine_ and not air_.test and not self.kit_gate(i, t, W, "pilot", now): continue   # v59z112
                tier = -5 if mine_ else (-2 if (air_.test and air_.test_slots() > 0) else -4 if kcls_ == "pilot" else 2)   # v59z112: a pilot-kit bot takes a plane before anything else
                key = (tier, 9, 0, d)
                if best is None or key < best[0]: best = (key, W, "driver", d, stolen_)
        hlr_ = [(d_, W_) for d_, W_ in trans_ if _HELIRIDE_PREF() and air_t is not None and air_t.is_heli(W_)] if (pin is None and trans_) else []
        for d_, W_ in hlr_:   # s8t423 HELIRIDE (USER 2026-12-11: a helicopter should almost be the preferred way to move): a waiting helicopter seat comes before
            key = (0, -1, 0, d_)   # a vehicle to drive (crew-kit tankers keep their tier -1) and is offered however few men stay on foot [D]
            if best is None or key < best[0]: best = (key, W_, "passenger", d_); self.ctx.inc("board_heli_pref")
        if pin is None and on_foot > MIN_ON_FOOT:   # v59z136: a paratrooper seat in an own transport plane waiting on the ground (any kit with a parachute)
            for d_, W_ in trans_:
                if any(W_ is h_ for _, h_ in hlr_): continue
                key = (1, -1, 0, d_)   # [D] the passenger tier, before a jeep / APC ride
                if best is None or key < best[0]: best = (key, W_, "passenger", d_)
            for d_, W_ in pgun_:   # s8t372 BOMBER GUNNERS: the same tier
                key = (1, -1, 0, d_)
                if best is None or key < best[0]: best = (key, W_, "gunner", d_); self.ctx.inc("board_plane_gunner_offer")
        ld_ = self._lc_loading_set(shore_, now)   # v59z249 FILL ONE BOAT
        fw_ = self.__dict__.setdefault("_ftw", {})
        ft_, wt_ = self._foot_offers(i, b, shore_, now, fw_.get(i, 0) >= DRY_FORCE_N) if shore_ else ({}, False)   # v59z251 dryboard: craft he can board on foot (from where he stands / a dry spot)
        if wt_: fw_[i] = fw_.get(i, 0) + 1; self.ctx.inc("board_foot_wait"); return False   # second review: this tick's search budget is spent - his next check (BOARD_EVERY_S) decides
        fw_.pop(i, None)
        wh_ = set()   # s8t353 review: craft whose driver offer he walks as passenger (plan 'wheel')
        for d_, W_, seat_ in shore_:   # v59z160: across water a landing craft at the shore comes first, like an amphibious vehicle (key -5)
            key = ((-5, -1, 0, d_) if W_["root"] in ld_ else (-5, 0, 1, d_)) if ld_ else (-5, -1 if seat_ == "driver" else 0, 0, d_)
            if ft_:
                if W_["root"] in ft_:
                    if seat_ == "driver" and ft_[W_["root"]] == "passenger": wh_.add(W_["root"])
                    seat_ = ft_[W_["root"]]
                key = (key[0], 0 if W_["root"] in ft_ else 1) + key[1:]   # on foot before a swim (bot24 swam for the LOADING boat 2 past boats 3 / 4 in reach)
            if best is None or key < best[0]: best = (key, W_, seat_, d_)
        if not best: return False
        _, v, seat, d = best[:4]; stolen_ = best[4] if len(best) > 4 else False
        if TRUCKRIDE_ON and seat == "driver" and self.role(v) == "jeep" and not (pin is not None and FIELDRIDE_ON and fw_):   # s8t429 TRUCKRIDE (1)
            try: tr_ = self._ride_join(i, b, v, t, pl, now)
            except Exception as e_: tr_ = None; self.ctx.inc("truck_exc"); self.ctx.log(f"TRUCKRIDE exception (join) {e_!r}") if self.ctx.stats["truck_exc"] <= 3 else None
            if tr_ is not None:
                self.ctx.inc("truck_join"); self.ctx.log(f"TRUCKRIDE bot{i}: rides in the {tr_[0]['name']} ({tr_[1]}) instead of driving the {v['name']} alone, {tr_[2]:.0f} m") if self.ctx.stats["truck_join"] <= 60 else None
                v, seat, d = tr_
        je_ = self.jeject.get(v["root"])   # v59z133: also for a vehicle chosen outside the candidate loop (spawn job pin)
        if je_ and now - je_[0] < JEEP_REBOARD_KEEP_S:
            tn_ = self.jeep_threat_near(v, t, now, JEEP_REBOARD_R, TEAM_MEM_S)
            if tn_ is not None: self.ctx.inc("crew_jeep_reboard_wait"); return False
            self.ctx.log(f"JEEPREBOARD bot{i} -> {v['name']} {v['root']}: no known enemy within {JEEP_REBOARD_R:.0f} m (team {t}, {len(self.known_enemies(t, now, TEAM_MEM_S))} known, {now - je_[2]:.0f} s after the dismount)")
        craft = ship_on is not None and v.get("vtype") in CRAFT_VT
        self.ctx.plan[i] = dict(state="BOARD", root=v["root"], seat=seat, t0=now, tries=0, tu=0.0, path=None, goal=None, vpos=(v["x"], v["z"]), back=BOARD_REAR_M, tu_wall=1e18)
        if TRUCKRIDE_ON and pl and pl.get("cp"): self.ctx.plan[i]["ride_cp"] = pl["cp"]   # s8t429
        if seat == "driver" and v.get("vtype") in PLANE_VTS and ship_on is None: self.kit_detour_start(i, b, v, now)   # v59z115
        if craft: self.ctx.plan[i].update(craft=v["root"], ship=ship_on["root"])   # v59e: walked on the ship's deck (naval.board_walk)
        if not craft and CRAFT_VT.get(v.get("vtype")) == "plane": self.ctx.plan[i]["land_plane"] = t   # v59z11: team from its airfield control point (want_board)
        if not craft and CRAFT_VT.get(v.get("vtype")) == "lcvp" and any(W_ is v for _, W_, _ in shore_):   # v59z160: a landing craft at the shore
            self.ctx.plan[i].update(shore_craft=v["root"], shore_team=t, tmax=SHORE_BOARD_S); self.ctx.inc("board_start_shore_craft")
            wc_ = getattr(self.naval.ferry, "want_cp", None)   # v59z196: the trip lands for the point the boarders wanted (ferry.pick_beach)
            if wc_ is not None and pl: wc_(v["root"], i, pl.get("cp"), now, now - (self.__dict__.get("_sc_timed") or {}).get((i, v["root"]), -1e9) < 5.0)
            if seat == "passenger" and v["root"] in wh_: self.ctx.plan[i]["wheel"] = True; self.ctx.inc("board_start_wheel")   # s8t353 review: still the boat's driver claim (FILL ONE BOAT)
            if not self.bot_swimming(b) and not self.reach_any(v, b, free_only=True):   # v59z164: a short swim to the side of a moored craft (swim_point)
                dp_ = self._dry_point(v, b, seat, now) if self._seatpos_on(v) else None   # v59z251 dryboard: a pier / quay spot in reach first
                self.ctx.plan[i]["dry_chk"] = now if dp_ == "wait" else now + DRY_RECHECK_S   # s8t353 review: board_step looks again (budget spent: next tick)
                if dp_ == "wait": dp_ = None
                if dp_ is not None:
                    self.ctx.plan[i].update(dry_pt=dp_[0], dry_path=dp_[1]); self.ctx.inc("board_start_dry")
                    if self.ctx.rn("board_start_dry") <= 40: self.ctx.log(f"BOARDDRY bot{i} -> {v['name']} ({v['x']:.0f},{v['z']:.0f}) {seat}: walks on dry ground to ({dp_[0][0]:.1f},{dp_[0][1]:.1f}) - {seat} entry in the game's reach from there at his height {b['y']:.1f} (walk {len(dp_[1])} legs) instead of swimming")
                else:
                    sp_ = self.swim_point(v, b)
                    if sp_ is not None: self.ctx.plan[i]["swim_pt"] = sp_; self.ctx.inc("board_start_shore_swim")
        if stolen_: self.ctx.plan[i]["steal"] = t; self.ctx.plan[i]["tmax"] = STEAL_BOARD_S; self.ctx.inc("board_steal_plane")   # v59z58c: an enemy plane (board_step skips the team check)
        if seat == "passenger" and d > BOARD_BASE_M and any(W_ is v for _, W_ in trans_):   # v59z190: a far transport seat (wet_far_) gets the walk time
            self.ctx.plan[i]["tmax"] = WET_RIDE_BOARD_S; self.ctx.inc("board_trans_far")
        self.ctx.inc("board_start"); self.ctx.inc("board_start_" + seat)
        if craft: self.ctx.inc("board_start_craft_" + CRAFT_VT[v["vtype"]])
        self.ctx.log(f"BOARD bot{i} -> {v['name']} ({self.role(v) or CRAFT_VT.get(v.get('vtype'))}, {'on ' + ship_on['name'] if craft else 'base' if self.is_base(v) else 'field'}) as {seat}, {d:.0f} m, crew {v.get('crew') or '-'} hp {v.get('hp')}/{v.get('hpmax')}")
        return True
    def _elev_goal(self, i, v, eskip, bx, by_, bz, up_lim, dn_lim, now):
        """v59z39 (USER s8t73: 'The AI tanks are still not very effective'. FACT [V s8t73 log]: crew_tgt_elev_skip 70617 vs 16 main-gun shots in 7 min;
        Shermans skipped soldiers 62 m away / 34 m up ('needs el +24.0' vs +20) - the gun cannot reach them from there, and the tank stayed). No
        target the gun can reach, only targets above / below its arc -> drive to the nearest spot on the line target -> tank where the nearest such
        target is inside the arc (ballistic, same weapon), at most ELEV_BACK_MAX_M farther; tank_mission drives there (ELEVMOVE) [D]."""
        st = self.vstate(v)
        if now - st.get("elev_t", -1e9) < ELEV_REPLAN_S: return
        st["elev_t"] = now
        # v59z188 (USER 2026-11-25: 'The SturmTiger still wastes time on targets it can't aim at'. FACTS [V bf42brain.log 00:14-00:27 bot29]:
        # crew_tgt_elev_skip 2844, 3 main-gun shots; ELEVMOVE 'climb toward' soldier 34 at 170 m dh +193 m, soldier H (the player in the C47) at 66 m
        # dh +39 m, soldier 36 at 243 m dh +103 m - men in the air - and soldier 21 at 75 m dh +35 m; GOALFLIP bot29 14x between [td] and [elev]):
        # airborne men never reach this list (turret: TGT_AIR_H); a tank destroyer never climbs toward soldiers (its gun is for armour, AT men wait on
        # the high ground); the nearest target a move CAN bring into the arc is used - one that none can is left out for ELEV_IGN_S [D]
        ign_ = st.setdefault("elev_ign", {}); td_ = self.role(v) == "td"
        for k_ in [k_ for k_, u_ in ign_.items() if u_ < now]: ign_.pop(k_, None)
        quiet_ = ELEVQUIET_ON and (self.lane_at(v, st, bx, bz, now) or self._own_near(v, bx, bz, LANE_NEAR_M))   # s8t434 ELEVQUIET (rules at LANE_W_M)
        for d, tg, el_r, (vel, g) in sorted(eskip, key=lambda q: q[0]):
            if tg.get("key") in ign_: continue
            if quiet_ and not tg.get("armour") and not tg.get("ship"): self.ctx.inc("crew_elevquiet"); continue
            if ELEVTILT_ON and self._elev_tilt(i, v, d, tg, el_r, up_lim, dn_lim): continue   # s8t362 ELEVTILT (rule at ELEVTILT_ON)
            if self._elev_goal_one(i, v, st, d, tg, el_r, vel, g, by_, bx, bz, up_lim, dn_lim, now, climb=not (td_ and not tg.get("armour"))): return
            ign_[tg.get("key")] = now + ELEV_IGN_S; self.ctx.inc("crew_elev_ignore")
        self.ctx.inc("crew_elev_nomove")
    def _elev_tilt(self, i, v, d, tg, el_r, up_lim, dn_lim):
        """s8t362 ELEVTILT (rule at ELEVTILT_ON) -> True when target tg was skipped only for the hull's tilt: its elevation without the tilt (el_r + the
        tilt turret() noted in tg['etilt']) lies inside the band _elev_goal_one accepts - no elevation goal for it"""
        tl_ = tg.get("etilt")
        if tl_ is None or el_r is None: return False
        w_ = el_r + tl_
        if not (-dn_lim + 1.5 <= w_ <= up_lim - 2.0): return False
        if not self._tank_moving(v): self.ctx.inc("crew_elevtilt_still"); return False   # s8t362 review: a STANDING tank keeps its tilt - the old move goes on
        self.ctx.inc("crew_elevtilt_skip")
        if self.ctx.rn("crew_elevtilt_log") < ELEVTILT_LOG_N:
            self.ctx.inc("crew_elevtilt_log")
            self.ctx.log(f"ELEVTILT bot{i} {v.get('name')}: {'armour' if tg.get('armour') else 'soldier'} {tg.get('key')} at {d:.0f} m needs el {el_r:+.1f} on the hull"
                         f" (tilt toward it {tl_:+.1f}, untilted {w_:+.1f} inside +{up_lim:.0f}/-{dn_lim:.0f}) - no elevation move")
        return True
    def _tank_moving(self, v):
        """s8t362 review (ELEVTILT / ARMHOLD): the tank drives (smoothed planner speed or the V-row speed above TILT_MOVE_V) - a tilt skip then
        comes from rocking over the ground and passes; a standing tank keeps its tilt"""
        return max(self.vstate(v).get("spd", 0.0) or 0.0, v.get("speed") or 0.0) > TILT_MOVE_V
    def _elev_goal_one(self, i, v, st, d, tg, el_r, vel, g, by_, bx, bz, up_lim, dn_lim, now, climb=True):
        """-> True when an elevation goal toward target tg was set (climb toward it / back off along the line), False when no move brings it into the arc"""
        dh = tg["y"] - (by_ + 0.6)
        if el_r is None or not (el_r > up_lim + 1.0 or el_r < -dn_lim - 1.0): return False
        ux, uz = (bx - tg["x"]) / max(d, 1e-3), (bz - tg["z"]) / max(d, 1e-3)
        if climb and el_r > up_lim + 1.0 and dh > 0 and d > ELEV_CLIMB_M + 10.0 and now - st.get("elev_block_t", -1e9) > ELEV_BLOCK_S:   # v59z51: climbing found no path -> back off instead (below)
            # v59z40 (s8t74 FACTS: crew_elev_move 53 / elev_drive 7520 ticks / crew_tgt_elev_skip 103577 / 19 main-gun shots, 0 hits - backing off
            # left the Shermans on the beach; the USER's Sherman drove from the beach (y 55) up the ridge (y 84) and fought at 11-60 m, 16 hits in
            # 66 s): a target ABOVE the arc -> drive up toward it (the tank planner follows the slope) to ELEV_CLIMB_M from it [D]
            gx, gz = tg["x"] + ux * ELEV_CLIMB_M, tg["z"] + uz * ELEV_CLIMB_M
            st["elev_goal"] = (gx, gz, now); self.ctx.inc("crew_elev_climb")
            if self.ctx.stats.get("crew_elev_log", 0) < 60:
                self.ctx.inc("crew_elev_log")
                self.ctx.log(f"ELEVMOVE bot{i} {v.get('name')}: {'soldier' if not tg.get('armour') else 'armour'} {tg.get('key')} at {d:.0f} m dh {dh:+.0f} m needs el {el_r:+.1f} "
                             f"(limits +{up_lim:.0f}/-{dn_lim:.0f}) -> climb toward it to ({gx:.0f},{gz:.0f}), {ELEV_CLIMB_M:.0f} m short")
            return True
        for dd in range(int(d) + 10, int(d + (ELEVQ_BACK_M if ELEVQUIET_ON and not tg.get("armour") and not tg.get("ship") else ELEV_BACK_MAX_M)) + 1, 10):
            e2 = ballistic_el(dd, dh, vel, g) if g > 0 else math.degrees(math.atan2(dh, dd))
            if e2 is not None and -dn_lim + 1.5 <= e2 <= up_lim - 2.0:
                gx, gz = tg["x"] + ux * dd, tg["z"] + uz * dd
                st["elev_goal"] = (gx, gz, now); self.ctx.inc("crew_elev_move")
                if self.ctx.stats.get("crew_elev_log", 0) < 60:
                    self.ctx.inc("crew_elev_log")
                    self.ctx.log(f"ELEVMOVE bot{i} {v.get('name')}: {'soldier' if not tg.get('armour') else 'armour'} {tg.get('key')} at {d:.0f} m dh {dh:+.0f} m needs el {el_r:+.1f} "
                                 f"(limits +{up_lim:.0f}/-{dn_lim:.0f}) -> back to {dd} m from it at ({gx:.0f},{gz:.0f}), el {e2:+.1f}")
                return True
        return False
    def _own_near(self, v, x, z, r):
        """s8t434: another manned land vehicle of v's team within r"""
        t_ = self.veh.vteam(v)
        for k_, o in self.veh.v.items():
            if o is v or k_ == v.get("root") or o.get("x") is None or not o.get("crew") or self.role(o) not in ("tank", "td", "apc", "jeep", "arty"): continue
            if abs(o["x"] - x) < r and abs(o["z"] - z) < r and math.hypot(o["x"] - x, o["z"] - z) < r and self.veh.vteam(o) == t_: return True
        return False
    def lane_at(self, v, st, x, z, now):
        """s8t434 LANEPUSH (rules at LANE_W_M): the vehicle stands in a narrow lane (a wall close on both sides, also a little ahead and behind) that is
        steep or shared with an own vehicle; looked up once a second, holds LANE_HOLD_S"""
        c_ = st.get("lane_c")
        if c_ is None or now - c_[0] > 1.0:
            r_ = False; vn = self.vn
            if vn is not None and hasattr(vn, "span"):
                def width(px, pz, hs):
                    b_ = (99.0, 0.0)
                    for h_ in hs:
                        q_ = math.radians(h_); s0_, s1_ = vn.span(px, pz, math.sin(q_), math.cos(q_), LANE_W_M - 2.0, 1.0)
                        if max(s0_, s1_) < LANE_W_M - 2.0 and 0.0 < s0_ + s1_ < b_[0]: b_ = (s0_ + s1_, h_)
                    return b_
                w_, h_ = width(x, z, (0.0, 22.5, 45.0, 67.5, 90.0, 112.5, 135.0, 157.5))
                if w_ <= LANE_W_M:
                    ux_, uz_ = math.cos(math.radians(h_)), -math.sin(math.radians(h_)); r_ = True   # along the lane (its width runs along h_)
                    for s_ in (LANE_STEP_M, -LANE_STEP_M):
                        p_ = next((p for p in ((x + ux_ * s_ + uz_ * o_, z + uz_ * s_ - ux_ * o_) for o_ in (0.0, 3.0, -3.0, 5.0, -5.0)) if vn.fine_open(*p)), None)
                        if p_ is None or width(p_[0], p_[1], (h_, h_ - 22.5, h_ + 22.5))[0] > LANE_W_M: r_ = False; break
                    if r_:
                        dh_ = abs(vn.height(x + ux_ * LANE_STEP_M, z + uz_ * LANE_STEP_M) - vn.height(x - ux_ * LANE_STEP_M, z - uz_ * LANE_STEP_M))
                        r_ = dh_ / (2.0 * LANE_STEP_M) >= LANE_GRADE or (w_ <= LANE_FLAT_M and self._own_near(v, x, z, LANE_NEAR_M))
            st["lane_c"] = (now, r_)
            if r_: st["lane_until"] = now + LANE_HOLD_S
        return now < st.get("lane_until", -1e9)
    def _tgt_airborne(self, tg):
        """v59z188: a soldier more than TGT_AIR_H above the ground under it (falling, under a chute, in a plane) -> True; unknown ground -> False"""
        vn = self.vn
        if vn is None or not hasattr(vn, "height") or tg.get("y") is None or tg.get("x") is None: return False
        try: h = vn.height(tg["x"], tg["z"])
        except Exception: return False
        return h is not None and tg["y"] - h > TGT_AIR_H
    def _spawn_job_pick(self, i, b, t, ship_on, now):
        """v59z39 (USER s8t73: 'Bots that spawn close to the landing crafts on ships should enter the landing crafts, bots that spawn close to the
        planes board the planes ... a bot spawns next to a landing craft then runs to the planes'): spawnsel chose the spawn point for a vehicle job
        (ctx.spawn_job[i] = (root, seat, kind, t)); the first board check after the spawn takes that vehicle if it still has the seat. One-shot.
        -> (key, vehicle, seat, d) or None"""
        jobs = self.ctx.__dict__.get("spawn_job") or {}; job = jobs.get(i)
        if not job or now - job[3] > SPAWN_JOB_S or job[2] == "gun": return None   # v59z52: 'gun' jobs belong to gunuse
        if self.naval is None and job[2] != "veh": return None
        hl_ = getattr(self.ctx, "health", None)
        if hl_ is not None and hl_.dead(i): return None   # still waiting to respawn (sim s8t74: jobs were dropped before the spawn)
        W = self.veh.v.get(job[0])
        if W is not None and W.get("objective"): jobs.pop(i, None); self.ctx.inc("spawnjob_objective"); return None   # s8t371: a target repair errand has no seat (engineer.want_repair)
        if W is not None and math.hypot(W["x"] - b["x"], W["z"] - b["z"]) > SPAWN_JOB_NEAR_M and now - job[3] < 3.0: return None   # position not updated yet
        jobs.pop(i, None)
        if W is None or not self.veh.alive(W): self.ctx.inc("spawnjob_gone"); return None
        if self.refused.get(W["root"], -1e9) > now: self.ctx.inc("spawnjob_refused"); return None   # v59z156: under a long refusal since the job was made (see spawnsel)
        d = math.hypot(W["x"] - b["x"], W["z"] - b["z"]); seat = None
        if job[2] in ("plane", "craft") and ship_on is not None and self.naval.craft_ship(W) is ship_on:
            cs = self.naval.craft_seat(W, ship_on, t, i, now)
            if cs and self.naval.craft_entry(ship_on, W, cs[0], b) is not None: seat = cs[0]
        elif job[2] == "post" and ship_on is W:
            sk = self.wants_seat(W, t, i)
            if sk and self.naval.seat_entry(W, sk, b) is not None: seat = sk
        elif job[2] == "plane" and ship_on is None and not (W.get("crew") or W.get("pcrew")) and d < SPAWN_JOB_NEAR_M: seat = "driver"
        elif job[2] == "veh" and ship_on is None and not (W.get("crew") or W.get("pcrew")) and d < SPAWN_JOB_NEAR_M: seat = self.wants_seat(W, t, i) or "driver"   # v59z52: an empty own land vehicle
        elif job[2] == "sub" and not (W.get("crew") or W.get("pcrew")) and d < SUB_BOARD_M: seat = "driver"   # v59z60: spawned on the sub's own deck (its driver spawn point)
        if seat is None:
            if JOBPLACE_ON and job[2] in ("plane", "craft") and ship_on is not None and d <= SPAWN_JOB_NEAR_M and self.naval is not None \
                    and self.naval.craft_ship(W) is ship_on:   # s8t368 JOBPLACE (rule at JOBPLACE_ON): his SPAWNFIX place pending / just done - try again
                f_ = (getattr(self.naval, "sp_fix", None) or {}).get(i)
                if f_ and (not f_[3] or now - f_[1] < 2.0 + JOB_PLACE_S):   # the place result is read 2 s after the place (naval.spawn_tick)
                    jobs[i] = job; self.ctx.inc("spawnjob_retry_place"); self.__dict__.setdefault("_jp_wait", {})[i] = now; return None   # review: want_board waits (no other craft now)
            self.ctx.inc("spawnjob_nogo_" + job[2])
            if self.naval is None: return None
            ex_t_ = (self.ctx.__dict__.get("exit_t") or {}).get(i)
            if _ss.EXIT_ALIVE_ON and ex_t_ is not None and abs(job[3] - ex_t_) <= _ss.EXIT_JOB_S: self.ctx.inc("spawnjob_exit_nobad")   # s8t368 EXITALIVE: a job from a seat exit's row gap marks nothing
            elif d > SPAWN_JOB_NEAR_M: self.ctx.__dict__.setdefault("spawn_job_bad", {})[job[0]] = now   # v59z41 (s8t75: 4 Japanese spawned 320-350 m from the airfield planes they were sent to): no more jobs there for a while
            if self.ctx.stats.get("spawnjob_log", 0) < 60:
                self.ctx.inc("spawnjob_log"); cs_ = self.naval.craft_ship(W) if job[2] != "post" else W
                self.ctx.log(f"SPAWNJOB bot{i} {job[2]} {W.get('name')} as {job[1]} not taken: bot on {ship_on['name'] if ship_on else 'land/water'}, vehicle on "
                             f"{cs_['name'] if cs_ else 'land'}, {d:.0f} m, crew {W.get('crew') or '-'}, {now - job[3]:.0f} s after the job")
            return None
        self.ctx.inc("spawnjob_take_" + job[2]); return ((-99,), W, seat, d)
    def ship_hold(self, i, b, now):
        """v59e: a brain bot standing on a ship deck with nothing to board (no free post / craft) waits there - the land planner would walk it overboard"""
        if self.naval is None or b.get("veh") not in (None, "0x00000000", "0"): return False
        S = self.naval.on_ship(b)
        if S is None: return False
        # v59z53c (USER s8t100: 'the allied bots stopped spawning on the beach by the end of the round'. FACTS [V s8t100 log]: PrinceOW ran aground
        # at (712,902) from 00:37 to the round end ('aground - no deep water astern'); its landing craft 'entry unreachable 2' (212 SHIPHOLD lines);
        # US deck_wait grew to 18 men, the longest 600+ s, ashore 0-1 from 00:37:29): a man waiting on a ship deck longer than DECK_STALL_S with a
        # point to fight for within SHIP_SWIM_CP_M goes over the side (the land planner walks him off, the swim code takes him ashore) [D]
        sw_ = self.__dict__.setdefault("_swait", {}); w0_ = sw_.get(i)
        if w0_ is None or w0_[1] is not S or now - w0_[2] > 5.0: w0_ = sw_[i] = [now, S, now]
        w0_[2] = now
        for r_ in (self.__dict__.get("_craft_unr") or {}).get(i, ()): self.ctx.__dict__.setdefault("craft_unreach", {})[r_] = now   # v59z53c: waiting on deck, that craft unreachable -> no spawns for it (spawnsel)
        dso_ = hasattr(self.naval, "deck_out") and self.naval.deck_out(i, S, now)   # s8t369 DECKSTALL (rules at naval.DECK_STALL_ON): a failed deck walk goes over the side now
        if (now - w0_[0] > DECK_STALL_S or dso_) and self.nav is not None:
            dcp_ = min((math.hypot(c[0] - b["x"], c[1] - b["z"]) for c in self.cp_list().values()), default=1e9)
            if dcp_ < SHIP_SWIM_CP_M:
                self.ctx.inc("ship_overboard")
                if self.ctx.rn("ship_overboard") <= 40: self.ctx.log(f"SHIPSWIM bot{i} waited {now - w0_[0]:.0f} s on {S['name']} with nothing to board - goes ashore (nearest point {dcp_:.0f} m)")
                return False
        self.ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); self.ctx.inc("ship_hold")
        if b.get("pose") in (1, 2): self.ctx.set_pose(i, "stand"); self.ctx.inc("ship_hold_stand")   # v59i USER: bots stand on ships
        h = self.__dict__.setdefault("_shold", {})
        if now - h.get(i, -1e9) > 30.0:
            w_ = (self.__dict__.get("_craft_why") or {}).get(i) or {}
            h[i] = now; self.ctx.log(f"SHIPHOLD bot{i} on {S['name']}: nothing free to board - waits on deck | craft on this ship: " + (", ".join(f"{k} {n}" for k, n in sorted(w_.items())) or "none"))
            for k in w_: self.ctx.inc("shiphold_craft_" + k.split()[0])
        return True
    def wet_hold(self, i, b, pl, now):
        """v59z162 WETHOLD (USER Mimoyecques 2026-11-22 03:27 test, pic: 'all the bots decided to loiter off the eastern coast instead of getting into a
        landing craft or boarding a plane. This should not be happening'. FACTS [V bf42brain.log]: CENSUS t2 ashore 18 / swim 1 (03:27:58) -> ashore
        1 / swim 21 (03:28:58), 'SWIM ... no progress ... while travelling (OBJ)' then 'exit stalled' / 'stuck after 3 stalls' at the Axis shore
        (1033-1038,986) and east at (1157,1529); [V walking map] the island craft lie 10-14 m off quay walls (boarded only from their deck spawn
        points, naval.deck_spawn)): True (the bot holds on land this tick) for a bot on dry ground, not on a ship, travelling to an objective whose
        straight line crosses WET_CROSS_M or more of deep water while its team still has a landing craft or a transport plane on the map - it waits
        for a ride (want_board keeps offering seats) instead of swimming the crossing; maps with no such ride keep the old swim [D]"""
        if not pl or pl.get("state") != "OBJ" or self.nav is None or not hasattr(self.nav, "in_water") or self.bot_swimming(b): return False
        pk_ = getattr(self.ctx, "pocket", None)
        if pk_ is not None and pk_.swims(i, b, now): return False   # v59z219: on his way out of a dead end by the water
        if self.naval is not None and hasattr(self.naval, "on_ship") and self.naval.on_ship(b) is not None: return False
        cp_ = pl.get("cp"); cps = self.cp_list() or {}
        if cp_ not in cps: return False
        w = self._wet_cross(i, b, cp_, cps, now)
        if w < WET_CROSS_M: return False
        t = self.team(i)
        if not self._wet_ride(t): return False
        if self._wet_stall(i, t, w, b, now): return False   # s8t343 WETHOLD STALL (rule at WETSTALL_ON): no ride progress for the team - the old swim
        self.ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); self.ctx.inc("wet_hold")
        lg_ = self.__dict__.setdefault("_wethl", {})
        if now - lg_.get(i, -1e9) > 60.0: lg_[i] = now; self.ctx.log(f"WETHOLD bot{i} t{t} at ({b['x']:.0f},{b['z']:.0f}): the way to {cp_} crosses {w:.0f} m of deep water - waits on land for a boat / plane seat instead of swimming")
        wr_ = self.__dict__.setdefault("_wride_t", {})   # s8t343 WETRIDE: why the craft near the men who wait are not theirs
        if now - wr_.get(t, -1e9) > WETRIDE_EVERY_S:
            wr_[t] = now; self.ctx.inc("wetride_log")
            if self.ctx.rn("wetride_log") <= WETRIDE_LOG_N: self.ctx.log(f"WETRIDE t{t} bot{i} at ({b['x']:.0f},{b['z']:.0f}) waits - craft near him: " + self._wride_txt(b, t, now))
        return True
    def _wet_prog(self, t, now):
        """s8t343 (rule and review at WETSTALL_ON) -> True when team t makes ride progress now: a ferry trip of its own that is no abort, a landing craft /
        transport plane with its men aboard that moves, its men seated in one at rest for under WETSTALL_SEAT_S, a BOARD walk of its men to one nobody
        was refused by within WETSTALL_S"""
        air_ = getattr(self.naval, "air", None) if self.naval is not None else None
        def ride_(W): return W is not None and (CRAFT_VT.get(W.get("vtype")) == "lcvp" or (air_ is not None and air_.is_transport(W)))
        fy_ = getattr(self.naval, "ferry", None) if self.naval is not None else None
        if fy_ is not None and any((s_ or {}).get("team") == t and not (s_ or {}).get("abort") for s_ in fy_.st.values()): return True
        seat_ = self.__dict__.setdefault("_wseat", {}); r_ = False   # craft root -> first time seen at rest with men aboard (dropped when it moves / is gone)
        for W in self.veh.v.values():
            if not ride_(W) or not any(isinstance(c, int) and self.team(c) == t for c in W.get("crew") or []): continue
            if (W.get("speed") or 0.0) > 1.5: seat_.pop(W["root"], None); r_ = True; continue
            if now - seat_.setdefault(W["root"], now) < WETSTALL_SEAT_S: r_ = True
        for k_ in [k_ for k_, t0 in seat_.items() if k_ not in self.veh.v or now - t0 > 600.0]: seat_.pop(k_, None)
        if r_: return True
        for j, p in list(self.ctx.plan.items()):
            if p and p.get("state") == "BOARD" and self.team(j) == t and ride_(self.veh.v.get(p.get("root"))) and now - self.refused.get(p.get("root"), -1e9) > WETSTALL_S: return True
        return False
    def _wet_stall(self, i, t, w, b, now):
        """s8t343 (rule and review at WETSTALL_ON) -> True when wet_hold lets bot i of team t (crossing w m of deep water) go: the team's men have held
        WETSTALL_S with no ride progress (_wet_prog, checked once a second, the clock stands still in a frozen world); the stall lasts until progress, a new
        round or WETSTALL_S with nobody held; a man let go keeps swimming (swim_wet) for WETSTALL_KEEP_S"""
        if not WETSTALL_ON: return False
        ws_ = self.__dict__.setdefault("_wstall", {}); s_ = ws_.get(t)   # team -> [last progress / clock start, last progress check, last hold call, stalled, round]
        rd_ = self.ctx.__dict__.get("rbase")   # roundsum puts a new dict here at each round start
        if s_ is None or s_[4] is not rd_ or now - s_[2] > (WETSTALL_S if s_[3] else WETSTALL_GAP_S): s_ = ws_[t] = [now, -1e9, now, False, rd_]
        dt_ = now - s_[2]; s_[2] = now
        if getattr(self.ctx, "frozen", False): s_[0] = min(now, s_[0] + dt_); return False   # s8t338 rule (brainlib/freeze.py): a frozen world counts nothing - the clock stands still
        if now - s_[1] >= 1.0:
            s_[1] = now
            if self._wet_prog(t, now):
                s_[0] = now
                if s_[3]:
                    s_[3] = False; self.ctx.inc("wet_stall_over")
                    if self.ctx.rn("wet_stall_over") <= WETSTALL_LOG_N: self.ctx.log(f"WETSTALL t{t} over: men of the team ride / walk to a boat or transport plane, or a trip of its own runs - men wait for seats again")
        if now - s_[0] < WETSTALL_S: return False
        if not s_[3]:
            s_[3] = True; self.ctx.inc("wet_stall_on")
            if self.ctx.rn("wet_stall_on") <= WETSTALL_LOG_N: self.ctx.log(f"WETSTALL t{t}: men waited {now - s_[0]:.0f} s for a boat / plane seat with nothing moving men across - a man whose crossing is at most {WETSTALL_SWIM_M:.0f} m of deep water swims (the old rule); craft near bot{i}: " + self._wride_txt(b, t, now))
        if w > WETSTALL_SWIM_M: self.ctx.inc("wet_stall_far_hold"); return False
        self.__dict__.setdefault("_wsgo", {})[i] = now; self.ctx.inc("wet_stall_go")
        return True
    def _wride_txt(self, b, t, now):
        """s8t343: shore_craft's last word for team t on each landing craft within SHORE_CRAFT_M of b (WETRIDE / WETSTALL lines)"""
        sc_ = (self.__dict__.get("_sc_why") or {}).get(t) or {}; out = []
        for W in self.veh.v.values():
            if CRAFT_VT.get(W.get("vtype")) != "lcvp" or W.get("x") is None or math.hypot(W["x"] - b["x"], W["z"] - b["z"]) > SHORE_CRAFT_M: continue
            q = sc_.get(W["root"])
            out.append(f"{W.get('name')} ({W['x']:.0f},{W['z']:.0f}) " + (("dead / burning" if not self.veh.alive(W) or self.burning(W) else "not asked") if q is None else f"{q[0]} ({now - q[1]:.0f} s ago)"))
        return "; ".join(out[:8]) or f"none within {SHORE_CRAFT_M:.0f} m"
    def _wet_ride(self, t):
        """team t still has a landing craft or a transport plane on the map (wet_hold's ride rule, split out v59z185 for swim_wet)"""
        air_ = getattr(self.naval, "air", None) if self.naval is not None else None
        return any(self.veh.alive(W) and self.own_team(W) in (t, None) and (CRAFT_VT.get(W.get("vtype")) == "lcvp" or (air_ is not None and air_.is_transport(W)))
                   and not (self.naval is not None and self.naval.craft_ship(W) is not None and self.own_team(W) != t) for W in self.veh.v.values())
    def swim_wet(self, i, b, pl, now):
        """v59z185 A SWIMMER DOES NOT SWIM A SEA CROSSING (USER 2026-11-24 16:50 test: 'Allied Bots still seem to somehow make it out to the middle of
        the sea between the island and the German cap points, and subsequentially drown'). FACTS [V bf42brain.log]: 12 t2 bots spawned on the
        island deck point (896.4,18.4,1518.2) - 'NAV3D ... out (swim) after 1 s' (the craft had left); bot37 16:44:13 'WETHOLD ... crosses 576 m
        of deep water' yet swam its OBJ line (swim_step: a travelling swimmer keeps travelling; wet_hold skips swimmers) from (896,1518) to
        (864,1286) in 2 min and died there (VANISH 16:46:13); CENSUS t2 swim up to 11, longest 101-111 s; HAZARD bot1 '55 s in deep water ... nearest
        land 111 m'; RUNSUM swim_obj 18844 ticks, haz_swim_exit 289, swim_board_none 338; the game's water damage starts after 90 s
        (WaterDamageDelay) = ~190 m at 2.1 m/s. -> (cp, deep water m) when swimmer i travels to a point whose straight line still crosses
        WET_CROSS_M of deep water while its team has a ride (_wet_ride): the caller swims him to the nearest land, where wet_hold makes him wait;
        None otherwise (no ride: the old swim) [D]"""
        if not pl or pl.get("state") not in ("OBJ", "OBJHOLD") or self.nav is None or not hasattr(self.nav, "in_water"): return None
        pk_ = getattr(self.ctx, "pocket", None)
        if pk_ is not None and pk_.swims(i, b, now): return None   # v59z219
        cp_ = pl.get("cp"); cps = self.cp_list() or {}
        if cp_ not in cps: return None
        if WETSTALL_ON and now - (self.__dict__.get("_wsgo") or {}).get(i, -1e9) < WETSTALL_KEEP_S: self.ctx.inc("wet_stall_swim_keep"); return None   # s8t343: let go by WETHOLD STALL - he keeps swimming
        w = self._wet_cross(i, b, cp_, cps, now)
        if w < WET_CROSS_M or not self._wet_ride(self.team(i)): return None
        self.ctx.inc("swim_wet_exit")
        return cp_, w
    def _wet_cross(self, i, b, cp_, cps, now):
        """deep water (m) on the straight line from bot i to control point cp_ (nav.in_water, 4 m steps), cached WET_HOLD_RECHECK_S per bot and point
        (v59z166: split out of wet_hold, same rule, shared with swim_board)"""
        c_ = self.__dict__.setdefault("_weth", {}).get(i)
        # v59z192: the cached value holds only while the bot stays within WET_CACHE_M of where it was measured (s8t283 sim: a swimmer's 136 m
        # straight-line value made it WETHOLD on the bank it had just reached, where the walking route has no deep water) and while its cell is
        # still deep water / still not (v192b sim: WETHOLD 74 at the stone-bridge bank (1056-1080,1008-1016), dry_route True there - each bot had
        # swum there from the river within 8 m and 5 s)
        iw_ = bool(self.nav.in_water(b["x"], b["z"]))
        if c_ is not None and now - c_[0] < WET_HOLD_RECHECK_S and c_[1] == cp_ and (len(c_) < 6 or (math.hypot(b["x"] - c_[3], b["z"] - c_[4]) < WET_CACHE_M and c_[5] == iw_)): return c_[2]
        # v59z192 (s8t283 sim Market_Garden s1: 660 WATCHDOG 'still' events, t1 11 deaths in 21 min - the Axis team stood at its base, 'WETHOLD ...
        # crosses 128-160 m of deep water' to every allied point; [V offline, real nav file] the walking routes there cross the bridges: metric
        # 358-886 m, 0 deep-water cells, 116-257 deck cells; the metric field is 65535 on EVERY deep-water cell (Market_Garden, Mimoyecques,
        # GuadalCanal, Tobruk)): a finite metric walking distance from the bot's dry cell = a route without deep water -> 0 m to cross; the
        # straight line stays for a bot whose point has no dry route (Mimoyecques island) or a nav file without metric fields
        if dry_route(self.nav, cp_, b["x"], b["z"]):
            self._weth[i] = (now, cp_, 0.0, b["x"], b["z"], iw_); self.ctx.inc("wet_cross_dry_route"); return 0.0
        tx, tz = cps[cp_][0], cps[cp_][1]; n = int(math.hypot(tx - b["x"], tz - b["z"]) // 4.0)
        w = sum(1 for k_ in range(1, n) if self.nav.in_water(b["x"] + (tx - b["x"]) * k_ / n, b["z"] + (tz - b["z"]) * k_ / n)) * 4.0 if n > 1 else 0.0
        self._weth[i] = (now, cp_, w, b["x"], b["z"], iw_)
        return w
    def wet_rejoin(self, i, cp_, x, z, now, bad=()):
        """s8t365 WETREJOIN (rules at WETREJOIN_ON) -> (x, z) of the dry open cell within WET_REJOIN_M of swimmer i that continues his dry walk to cp_
        best (least walking m to the point via that cell: metric field + the swim to it), not within 3 m of a stalled exit in bad; None when no such
        cell, the switch is off or he slipped off here WET_REJOIN_N times within WET_REJOIN_WIN_S (then the old ride wait)"""
        nv = self.nav
        if not WETREJOIN_ON or nv is None or getattr(nv, "water", None) is None: return None
        mf_ = getattr(nv, "mfield", None)
        if mf_ is None or mf_ is getattr(nv, "field", None) or cp_ not in mf_: return None
        h_ = [q_ for q_ in self.__dict__.setdefault("_wrj", {}).get(i, ()) if now - q_[2] < WET_REJOIN_WIN_S and math.hypot(q_[0] - x, q_[1] - z) < WET_REJOIN_AREA_M]
        if len(h_) >= WET_REJOIN_N: self.ctx.inc("wet_rejoin_repeat"); return None
        nc_ = self.__dict__.setdefault("_wrjn", {}).get(i)   # review: a search that found nothing is not rerun every swim tick from the same spot
        if nc_ is not None and now - nc_[0] < 2.0 and math.hypot(nc_[1] - x, nc_[2] - z) < 2.0: return None
        wet_ = getattr(nv, "wet", None); deck_ = getattr(nv, "deck", None) or (); sxb_ = getattr(nv, "sx_bad", None) if getattr(nv, "sx_badset", None) else None
        from . import nav as _nav_; vn_ = getattr(self, "vn", None); wl_ = getattr(nv, "wl", None); swy_ = getattr(_nav_, "SWIM_Y_M", -0.35)
        f_ = mf_[cp_]; best = None; r_ = int(WET_REJOIN_M)
        for oz in range(-r_, r_ + 1):
            for ox in range(-r_, r_ + 1):
                d_ = math.hypot(ox, oz)
                if d_ > WET_REJOIN_M: continue
                px, pz = x + ox, z + oz; k_ = nv._k(px, pz)
                if k_ is None or nv.grid[k_] or nv.water[k_] or f_[k_] == 65535: continue
                if k_ in deck_ or (sxb_ is not None and sxb_(px, pz)): continue   # review: as nav._nearest_land - no deck cell, no learned stall spot
                if wet_ is not None and wet_[k_]:   # review: ground under the water level only where a man stands there without swimming (nav.swimming: feet below wl + SWIM_Y_M)
                    hg_ = vn_.height(px, pz) if vn_ is not None and wl_ is not None else None
                    if hg_ is None or hg_ < wl_ + swy_ + WET_REJOIN_WADE_M: continue
                if any(p_ and math.hypot(p_[0] - px, p_[1] - pz) < 3.0 for p_ in bad): continue
                c_ = f_[k_] / 10.0 + d_
                if best is None or c_ < best[0]: best = (c_, px, pz)
        if best is None:
            self._wrjn[i] = (now, x, z)
            if len(self._wrjn) > 300: self._wrjn.clear()
            self.ctx.inc("wet_rejoin_none"); return None
        self._wrj[i] = h_ + [(x, z, now)]
        if len(self._wrj) > 300: self._wrj.clear()
        self.ctx.inc("wet_rejoin"); return (best[1], best[2])
    def swim_board(self, i, b, pl, now):
        """v59z166 A SWIMMER BOARDS A LANDING CRAFT AT REST (USER 2026-11-22 'Check bot9 swim'. FACTS [V bf42brain.log 15:50 round]: bot9 spawned
        15:51:52 on deck point _9_2 (896.4,18.4,1518.2) 54 s after both island craft had left from there (FERRY trips 1 / 2 15:50:58), dropped into
        the sea ('NAV3D ... out (swim) after 1 s') and swam its OBJ line south for V3_Complex - CENSUS swim 20 / 50 / 80 s, STUCKPOS 15:53:19 at
        (898.0,15.5,1345.9) still in the sea - while the Lcvp (1035,1475) lay empty at rest 145 m away (VEHS v 0.0). [V code] the main loop sends
        every swimmer to swim_step and skips want_board, the only caller of shore_craft, so the swimmer branch of shore_craft (s8t248) never ran;
        swim_step kept an existing shore-craft plan but started none; RUNSUM swim_obj 11504): -> True when a shore-craft BOARD plan started for
        swimmer i, travelling (OBJ) to a point whose straight line still crosses WET_CROSS_M of deep water (the wet_hold rule), to the best craft of
        shore_craft (own Lcvp at rest within SHORE_CRAFT_M, no trip, seat by craft_seat, want_board's order: driver seat first, then the nearest)
        when that craft is nearer than the deep water left on the way; approach = swim_point beside the hull (its entries in the game's 3D reach
        from the water); time limit from the swim (SWIM_V_MS) [D]"""
        if now - self.__dict__.setdefault("_swb_t", {}).get(i, -1e9) < SWIM_BOARD_EVERY_S: return False
        self._swb_t[i] = now
        t = self.team(i)
        if t not in (1, 2) or b.get("veh") not in (None, "0x00000000", "0") or not pl or pl.get("state") != "OBJ" or pl.get("swim_exit"): return False
        if self.nav is None or not hasattr(self.nav, "in_water") or self.naval is None: return False
        if self.naval.spawn_pending(i, b, now): self.ctx.inc("swim_board_spawnfix"); return False   # about to be put on a ship's deck
        cps = self.cp_list() or {}; cp_ = pl.get("cp")
        if cp_ not in cps: return False
        w = self._wet_cross(i, b, cp_, cps, now)
        if w < WET_CROSS_M: return False
        sc_ = self.shore_craft(i, b, t, pl, now)
        if not sc_: self.ctx.inc("swim_board_none"); return False
        ld_ = self._lc_loading_set(sc_, now)   # v59z249 FILL ONE BOAT
        d, v, seat = min(sc_, key=lambda c_: ((0 if c_[1]["root"] in ld_ else 1) if ld_ else (-1 if c_[2] == "driver" else 0), c_[0]))
        if d >= w: self.ctx.inc("swim_board_far"); return False   # the far shore is nearer than the craft
        # the game's water damage starts after WaterDamageDelay 90 s in deep water [V CommonSoldierData.inc, hazards.SWIM_EXIT_S note]: the craft must
        # be reached before it (time already in deep water from the hazards timer + the swim); hazards keeps such a plan until then
        hz_ = getattr(self.ctx, "hazards", None); rec_ = (getattr(hz_, "swim", None) or {}).get(i) if hz_ is not None else None
        wet_s = now - rec_[0] if rec_ else 0.0
        if wet_s + d / SWIM_V_MS > SWIM_DMG_DELAY_S: self.ctx.inc("swim_board_late"); return False
        tm_ = max(SHORE_BOARD_S, d / SWIM_V_MS + SWIM_BOARD_EXTRA_S)
        self.ctx.plan[i] = dict(state="BOARD", root=v["root"], seat=seat, t0=now, tries=0, tu=0.0, path=None, goal=None, vpos=(v["x"], v["z"]), back=BOARD_REAR_M, tu_wall=1e18,
                                shore_craft=v["root"], shore_team=t, tmax=tm_, swimmer=True)
        sp_ = self.swim_point(v, b) if not self.reach_any(v, b, free_only=True) else None
        if sp_ is not None: self.ctx.plan[i]["swim_pt"] = sp_
        self.ctx.inc("board_start"); self.ctx.inc("board_start_" + seat); self.ctx.inc("board_start_shore_craft"); self.ctx.inc("swim_board_start")
        wc_ = getattr(self.naval.ferry, "want_cp", None)   # v59z196 (want_board's note)
        if wc_ is not None: wc_(v["root"], i, cp_, now, now - (self.__dict__.get("_sc_timed") or {}).get((i, v["root"]), -1e9) < 5.0)
        self.ctx.log(f"BOARD bot{i} -> {v['name']} (lcvp, shore) as {seat}, {d:.0f} m, crew {v.get('crew') or '-'}: swimming ({b['x']:.0f},{b['z']:.0f}), the way to {cp_}"
                     f" still crosses {w:.0f} m of deep water - swims to the craft at rest ({'beside the hull' if sp_ is not None else 'entry point'}, limit {tm_:.0f} s, {wet_s:.0f} s in the water)")
        return True
    def _swim_line_land(self, b, W):
        """v59z227 (rule at SWB_LAND_M): metres of dry walking-map cells (open or blocked, neither deep water nor wet) on the straight line from bot b to
        craft W, sampled every SWB_STEP_M (end points excluded); cells outside the map box count as water"""
        nv = self.nav; dx_, dz_ = W["x"] - b["x"], W["z"] - b["z"]; L_ = math.hypot(dx_, dz_); n_ = int(L_ // SWB_STEP_M)
        if n_ < 2: return 0.0
        m_ = 0
        for k_ in range(1, n_):
            x_, z_ = b["x"] + dx_ * k_ / n_, b["z"] + dz_ * k_ / n_
            if nv._k(x_, z_) is not None and not nv.in_water(x_, z_) and not nv.is_wet(x_, z_): m_ += 1
        return m_ * L_ / n_
    def swim_point(self, W, b):
        """v59z164 SHORT SWIM TO A MOORED CRAFT (USER Mimoyecques 2026-11-22 15:50 test: 'The bots did not use the 2 southern landing craft by the Allied
        main spawn'. FACTS [V level files + walking map]: those Lcvps spawn at (1035,1475) / (1079,1475), 12 m off the quay wall Berlin_waterwall_M1
        (1059,1487), nearest open dry cells 13 m away ((1031,1488) / (1079,1488)), and have NO deck spawn point (only the island pair does); [V 03:12
        round] bot54 / bot55 / bot26 boarded them from the water; the 03:12 failures came from approach points off the side (bot29: entries 3.7-7.4 m,
        hull in the way)): -> the craft-local (x, z) of a point beside the hull from which a swimmer (body at the water level - 0.5 m [V bot29 15.5 /
        water 16.0]) reaches an entry inside the game's 3D reach, when the craft lies within SHORE_SWIM_M of open dry ground and bot b within
        SHORE_SWIM_FROM_M of it; None otherwise. Hull = data footprint, else LCVP_BOX for a landing craft (data has none) [D box]"""
        nv = self.nav
        if nv is None or getattr(nv, "wl", None) is None or not hasattr(nv, "nearest_land") or CRAFT_VT.get(W.get("vtype")) != "lcvp": return None
        if math.hypot(W["x"] - b["x"], W["z"] - b["z"]) > SHORE_SWIM_FROM_M: return None
        drv_ = not self._drv_taken(W)   # a driver aboard: only the seat entries count (his entries lead to an occupied seat)
        c_ = self.__dict__.setdefault("_swimpt", {}); k_ = (W["root"], round(W["x"]), round(W["z"]), round(W.get("fx", 0.0), 1), round(W.get("fz", 0.0), 1), drv_)
        if k_ in c_: return c_[k_]
        r_ = None
        ld_ = nv.nearest_land(W["x"], W["z"], rmax=int(SHORE_SWIM_M), inland=0)
        if ld_ is not None and math.hypot(ld_[0] - W["x"], ld_[1] - W["z"]) <= SHORE_SWIM_M:
            sb_ = {"x": W["x"], "z": W["z"], "y": nv.wl - 0.5}
            ents = (self.reach_ents(W, "driver", sb_) if drv_ else []) + self.reach_ents(W, "passenger", sb_)
            d_ = self.data(W); sw_ = not (d_.get("footprint") and len(d_["footprint"]) == 4) and SWS_ON and self._sws_lcvp(W)   # s8t328: where swimmers hold (the Lcvp)
            bs_ = [tuple(d_["footprint"])] if d_.get("footprint") and len(d_["footprint"]) == 4 else [SWS_BOX if sw_ else LCVP_BOX]
            fr_ = hullwalk.Frame(W)
            r_ = hullwalk.reach_point(bs_, ents, fr_.loc(ld_)) if ents else None   # the point nearest the land side
            if sw_ and r_ is not None and self._sws_dry(*fr_.wld(r_)):   # s8t328 review 2: the hold line on a quay / in a wall -> the old box
                r_ = hullwalk.reach_point([LCVP_BOX], ents, fr_.loc(ld_)); self.ctx.inc("board_sws_swimpt_dry")
        if len(c_) > 64: c_.clear()
        c_[k_] = r_
        return r_
    # s8t328 SWIM ROUND TO A FREE SEAT (rule and facts at SWS_ON)
    def _sws_lcvp(self, v):
        """s8t328 review: the rule's hold lines are the Lcvp's - True for a vehicle whose data has its layout (6 seats, driver entries (0,2,0) /
        (0,2,-3) r 6, gunner (0,0,-1.1) r 1: lcvp, itlcvp, lcvp_omaha*), not the other VTLcvp boats (PT boats, rafts, Daihatsu, LCT, Sturmboot ...)"""
        c_ = self.__dict__.setdefault("_sws_lc", {}); k_ = v.get("name") or "?"
        if k_ not in c_:
            d_ = self.data(v) or {}; ss_ = d_.get("seats") or []
            ep_ = sorted((tuple(round(float(q), 1) for q in (e_.get("pos") or ())), float(e_.get("radius") or 0.0)) for e_ in d_.get("entry_pts") or [])
            g1_ = [(tuple(round(float(q), 1) for q in (e_.get("pos") or ())), float(e_.get("radius") or 0.0)) for e_ in (ss_[1].get("entries") or [])] if len(ss_) > 1 else []
            c_[k_] = len(ss_) == 6 and ep_ == [((0.0, 2.0, -3.0), 6.0), ((0.0, 2.0, 0.0), 6.0)] and g1_ == [((0.0, 0.0, -1.1), 1.0)]
        return c_[k_]
    def _sws_entries(self, v, rep):
        """the entries of craft v in a DLL noentry diag -> [(local x, local z, height over v's root or None, radius, occ)]; entries outside v's hull
        (another vehicle's) are left out"""
        fr_ = hullwalk.Frame(v); vy_ = v.get("y"); out = []
        for m_ in _SWS_RX.finditer(rep):
            ex_, ey_, ez_ = float(m_.group(2)), float(m_.group(3)), float(m_.group(4)); lx_, lz_ = fr_.loc((ex_, ez_))
            if abs(lx_) > LCVP_BOX[1] + 0.8 or abs(lz_) > LCVP_BOX[3] + 0.8: continue
            out.append((lx_, lz_, (ey_ - vy_) if vy_ is not None else None, float(m_.group(6)), int(m_.group(7))))
        return out
    def _sws_dry(self, x, z):
        """s8t328 review 2: (x, z) is a walking-map cell that is not deep water (a quay, a beach, a wall); outside the map box counts as water
        (nav.swimming's own rule there)"""
        nv = self.nav
        if nv is None or not hasattr(nv, "in_water") or not hasattr(nv, "_k"): return False
        return nv._k(x, z) is not None and not nv.in_water(x, z)
    def _sws_boxes(self, v):
        """the swimmer's hold boxes in craft v's frame (not inflated - hullwalk adds its soldier): v's own SWS_BOX, then every other live landing
        craft within SWS_NEAR_M as the bounding box (in v's frame) of its SWS_BOX - s8t328 review 2: a boat of another layout (PT boat, LCT ...)
        by its own hull boxes (hullwalk.boxes) widened by the same stand-off as the Lcvp's (SWS_SIDE_M - LCVP_BOX - soldier)"""
        fr_ = hullwalk.Frame(v); bs_ = [SWS_BOX]; m_ = SWS_SIDE_M - LCVP_BOX[1] - hullwalk.SOLDIER_R
        for W in self.veh.v.values():
            if W.get("root") == v.get("root") or CRAFT_VT.get(W.get("vtype")) != "lcvp" or not self.veh.alive(W): continue
            if W.get("x") is None or math.hypot(W["x"] - v["x"], W["z"] - v["z"]) > SWS_NEAR_M: continue
            f2_ = hullwalk.Frame(W)
            hb_ = [SWS_BOX] if self._sws_lcvp(W) else [(q_[0] - m_, q_[1] + m_, q_[2] - m_, q_[3] + m_) for q_ in hullwalk.boxes(self.data(W) or {}, W.get("vtype"))]
            for q_ in hb_:
                cs_ = [fr_.loc(f2_.wld((x_, z_))) for x_ in (q_[0], q_[1]) for z_ in (q_[2], q_[3])]
                bs_.append((min(c_[0] for c_ in cs_), max(c_[0] for c_ in cs_), min(c_[1] for c_ in cs_), max(c_[1] for c_ in cs_)))
        return bs_
    def _sws_d3(self, v, b, fe_):
        """3D distance from bot b's body to the entry fe_ = (local x, local z, height over v's root or None) of craft v"""
        ex_, ez_ = hullwalk.Frame(v).wld((fe_[0], fe_[1]))
        dy_ = (v["y"] + fe_[2] - b["y"]) if (fe_[2] is not None and v.get("y") is not None and b.get("y") is not None) else SWS_DY_M
        return math.sqrt((ex_ - b["x"]) ** 2 + (ez_ - b["z"]) ** 2 + dy_ * dy_)
    def _sws_layout(self, v, ents_):
        """s8t328 review: learn craft v's entry layout (per vehicle name) from a diag's own entries -> {key: [local x, local z, height, radius, seen free]}.
        FACT [V 50 island-basin diags 12-02 02:00, review scan]: the DLL's list is a spatial query in its own order, cut at 12 entries, not at 6 m - 21 of
        50 mixed in the other moored craft's entries and 2 listed only 1-2 of the bot's own craft (bot36 02:01:14: 11 of 12 from the other craft)"""
        L_ = self.__dict__.setdefault("_sws_lay", {}).setdefault((v.get("name") or "?", v.get("root")), [])   # s8t328 review 2: per craft, the latest state
        for e_ in ents_:
            q_ = next((q for q in L_ if math.hypot(q[0] - e_[0], q[1] - e_[1]) < 0.3), None)   # review 2: merged by nearness (frame jitter), not rounded keys
            if q_ is None:
                if len(L_) < 24: L_.append([e_[0], e_[1], e_[2], e_[3], e_[4] == 0])
            else: q_[4] = e_[4] == 0   # review 2: the latest sighting decides (was: once free = free for good)
        return L_
    def _sws_retarget(self, i, b, pl, v, rep, m_, now):
        """swimmer i's E at shore craft v got 'noentry' (diag rep): -> True when it now swims to a point beside the hull from which a FREE entry of
        v that the game listed is within SWS_REACH_M (the shortest swim round the hold boxes); False = no free entry of v listed, none reachable
        from the water, no way round, the swim would outlast the deep-water timer, or the best one is in reach from here already (not a reach
        problem). s8t328 review: a diag that lists fewer than SWS_LAYOUT_N of v's own entries and no free one (crowded out by the other craft) -> the
        entries of v's learned layout whose latest sighting was free and that are not in this list count as free [D], the far side first. Review 2:
        a targeted 'want gunner seen N occ N' (the DLL counts every non-driver seat of the craft, no cap [V bf42ai.c seatEntry]) = no free seat but
        the driver's -> no switch (the old 'full in the game' end)"""
        ctx = self.ctx; ents_ = self._sws_entries(v, rep); lay_ = self._sws_layout(v, ents_); free_ = [e_ + (False,) for e_ in ents_ if e_[4] == 0]
        if m_ is not None and m_.group(1) == "gunner" and int(m_.group(2)) > 0 and int(m_.group(3)) >= int(m_.group(2)): ctx.inc("board_sws_gunfull"); return False
        if not free_ and len(ents_) < SWS_LAYOUT_N:
            seen_ = [(e_[0], e_[1]) for e_ in ents_]
            free_ = [(q_[0], q_[1], q_[2], q_[3], 0, True) for q_ in lay_ if q_[4] and not any(math.hypot(q_[0] - s_[0], q_[1] - s_[1]) < 0.3 for s_ in seen_)]
            if free_: ctx.inc("board_sws_layout")
        if not free_: ctx.inc("board_sws_nofree"); return False
        fr_ = hullwalk.Frame(v); sl_ = fr_.loc((b["x"], b["z"])); side0_ = 1.0 if sl_[0] >= 0.0 else -1.0
        bs_ = self._sws_boxes(v); B_ = hullwalk._infl(bs_)
        sl_ = hullwalk.push_out(bs_, sl_) or sl_   # a swimmer holds 3.49-4.06 m off: from inside the line the route starts at its nearest edge
        nv = self.nav; clr_ = (lambda p_, q_: nv._clear(*fr_.wld(p_), *fr_.wld(q_))) if nv is not None and hasattr(nv, "_clear") else None
        best_ = None
        for e_ in free_:
            if e_[5] and self._sws_d3(v, b, e_) <= REACH_USE_M + 0.2: continue   # a learned entry within the AI form's 5 m was not taken by it: occupied (review 2: 5.0, not 4.7)
            if self._sws_d3(v, b, e_) <= SWS_REACH_M: ctx.inc("board_sws_here"); return False   # well inside the AI form's 5 m already: refused for another reason (at 4.7-5.0 m a drift may have cost it - the switch is cheap)
            sd_ = (1.0 if e_[0] >= 0.0 else -1.0) if abs(e_[0]) >= 0.3 else side0_
            T_ = (sd_ * (SWS_SIDE_M + 0.05), max(-(SWS_END_M - 1.0), min(SWS_END_M - 1.0, e_[1])))
            dh_ = math.hypot(T_[0] - e_[0], T_[1] - e_[1]); dy_ = (v["y"] + e_[2] - b["y"]) if (e_[2] is not None and v.get("y") is not None and b.get("y") is not None) else SWS_DY_M
            if math.hypot(dh_, dy_) > SWS_REACH_M: ctx.inc("board_sws_high"); continue   # not reachable from the water at all
            if any(hullwalk._inside(T_, q_) for q_ in B_): ctx.inc("board_sws_blocked"); continue   # another craft lies there
            if self._sws_dry(*fr_.wld(T_)): ctx.inc("board_sws_land"); continue   # s8t328 review: a quay / beach / wall on that side
            if any(hullwalk._seg_hits(sl_, T_, q_) for q_ in B_):
                rt_ = hullwalk.route(bs_, sl_, T_, clr_)
                if not rt_: ctx.inc("board_sws_noway"); continue
                pts_ = [sl_] + list(rt_)
            elif clr_ is not None and not clr_(sl_, T_): ctx.inc("board_sws_noway"); continue
            else: pts_ = [sl_, T_]
            L_ = sum(math.hypot(pts_[k_ + 1][0] - pts_[k_][0], pts_[k_ + 1][1] - pts_[k_][1]) for k_ in range(len(pts_) - 1))
            key_ = (1 if (e_[5] and sd_ == side0_) else 0, L_)   # review 2: a learned guess on his own side last (the near row filled first in all 11 failures)
            if best_ is None or key_ < best_[0]: best_ = (key_, L_, T_, e_, len(pts_) > 2)
        if best_ is None: return False
        _k, L_, T_, e_, round_ = best_
        # s8t328 review: the deep-water timer (hazards): a plan from the quay is replaced by a swim exit after SWS_EXIT_S in deep water, a swimmer's
        # plan (crew.swim_board) after SWIM_DMG_DELAY_S - a swim that would end later than that is not started [as swim_board]
        hz_ = getattr(ctx, "hazards", None); rec_ = (getattr(hz_, "swim", None) or {}).get(i) if hz_ is not None else None
        wet_s = now - rec_[0] if rec_ else 0.0
        if wet_s + L_ / SWIM_V_MS > (SWIM_DMG_DELAY_S if pl.get("swimmer") else SWS_EXIT_S) - SWS_EXIT_PAD_S: ctx.inc("board_sws_late"); return False
        pl["swim_pt"] = T_; pl["free_e"] = (e_[0], e_[1], e_[2]); pl["goal"] = None; pl["path"] = None; pl["hull_k"] = None; pl["hull_goal"] = None
        pl["sws"] = pl.get("sws", 0) + 1; pl["tries"] = 0; pl["blocked"] = False; pl["stucks"] = 0
        pl["tmax"] = pl.get("tmax", BOARD_MAX_S) + L_ / SWIM_V_MS + 5.0; pl["sws_eta"] = now + L_ / SWIM_V_MS + 5.0   # naval's BOATHOLD counts him as coming until then
        ctx.inc("board_sws_side")   # (no seat change: the DLL's targeted search counts every non-driver seat as 'gunner', and after it the game's / AI form takes any free entry [V bf42ai.c seatEntry])
        if ctx.stats["board_sws_side"] <= SWS_LOG_N:
            ctx.log(f"BOARDSIDE bot{i} -> {v['name']} {pl['seat']}: E refused at ({sl_[0]:+.1f},{sl_[1]:+.1f}) beside the hull; free entry ({e_[0]:+.2f},{e_[1]:+.2f}){' (learned layout)' if e_[5] else ''} {self._sws_d3(v, b, e_):.1f} m (3D) - swims"
                    f" {L_:.0f} m{' round the hull' if round_ else ''} to ({T_[0]:+.1f},{T_[1]:+.1f}), {wet_s:.0f} s in deep water, switch {pl['sws']}")
        return True
    def bot_swimming(self, b):
        """v59z162: bot b is in the water (nav.swimming: wet cell and body below water level + SWIM_Y_M)"""
        nv = self.nav
        if nv is None or getattr(nv, "water", None) is None or not hasattr(nv, "swimming") or b.get("x") is None: return False
        return bool(nv.swimming(b["x"], b["z"], b.get("y")))
    def _drv_taken(self, v):
        """v59z219: the driver seat is taken, by a bot or by the PLAYER (driver_of skips him - FACT [V 00:00:11-15]: men on their way to the craft he drove
        stopped at his driver entry 4.6-5.5 m off (occ 1) and pressed E 5 times; the free entries were 5.4-10 m away)"""
        if self.driver_of(v) is not None: return True
        ss_ = getattr(self.naval, "seatswap", None) if self.naval is not None else None
        return "H" in (v.get("crew") or []) and ss_ is not None and bool(ss_.human_drives(v, time.time()))
    def reach_any(self, v, b, free_only=False):
        """v59z162 (USER Mimoyecques 2026-11-22 03:12 test: 'a majority of the allied team seemed to jump into water attempting to get into the landing
        craft'. FACTS [V bf42brain.log / BF42AI.log + Maps walking map]: the island spawn points ARE the craft positions - SPAWNHOOK team 2 at
        (892.7,19.2,1534.6) / (896.4,18.35,1518.2) = Lcvp (893,1532) / (896,1519), body 2-3 m above the water (16.0), seated 0; bot10 / bot34 got in
        at once from 1.4-2 m; the nearest dry walking-map cell is 10-14 m from every island craft (walls), the nearest open one 12-15 m; the others
        walked to an approach point beside the hull = in deep water, 32 shore BOARD plans, 4 'not entered after 5 tries' from the water (bot29: entries
        d 3.7-7.4 m, dy 1.8-2.0, r 3.0), 7 'blocked', then 'swim exit: 55 s in deep water' at the quay walls; [V bf42ai.c 'use']: untargeted E = game
        form within the entry radius, then the AI form within 5 m 3D): True when any entry of v (driver or seat) is inside the game's reach from
        where b stands (reach_ents: max(5 m, radius) - margin, 3D with the entry height) [D margin].
        v59z167 free_only (USER 2026-11-22 17:00 test; FACTS [V log]: bot28 / bot40 / bot36 pressed E 1.0-1.3 m from the island Lcvp's DRIVER entries
        while bot38 sat in the driver seat - 'noentry E{d 1.000 ... r 3.000 occ 1 ...}', the free passenger entry 6.2 m off at deck height; bot62 at
        the southern Lcvp 5x 'noentry' 5.38-5.41 m from the entries - bot43 drove, its driver entry has radius 6.0 (reach 5.4 m on the ground), the
        only free one (r 1.0) was 5.58 m off): the driver's entries count only while nobody drives"""
        ents = (self.reach_ents(v, "driver", b) if not (free_only and self._drv_taken(v)) else []) + self.reach_ents(v, "passenger", b)
        if free_only: ents = self._occ_drop(v, ents)   # s8t353 review: + the seat entries the game's diags listed as taken (seatpos craft)
        if not ents: return False
        lx, lz = hullwalk.Frame(v).loc((b["x"], b["z"]))
        return any(math.hypot(lx - e_[0], lz - e_[1]) <= e_[2] for e_ in ents)
    def reach_ents(self, v, seat, b):
        """v59z161 (USER 2026-11-22 Mimoyecques: 'C47 did not take off. Bots should take off regardless of start-of-round ejection'. FACTS [V bf42brain.log
        02:38:35-46]: bot25 walked to the C47 driver seat after the player left it and pressed E 5x from (1016,1641) = IN FRONT OF THE NOSE: 'want driver seen 2
        occ 0 untargeted noentry', entries d 6.6 / 7.9 m (3D), dy 2.3 / 2.6 m above the bot, radius 6.6 [V vehicles_XPack2.json C47 entry_pts (0,0,-0.5) /
        (0,0,1.0) r 6.6]; the approach point was the entry moved 'back' outward = forward along the centre line, pushed out of the hull to the nose tip, which
        passed the 2D radius test (6.25 m) but not the game's 3D one. [V bf42ai.c seatEntry v104p]: targeted 'use' takes a free entry within 5 m OR inside its
        own radius, 3D from the body position. The passengers that got in stood behind the wing at the side (1004.5,1645.8) = 5.2 m 3D from the rear entry):
        -> [(x, z, reach)] in the vehicle frame for the entries of the wanted seat kind; reach = the ground distance at which the 3D distance is still
        REACH_MARGIN_M inside max(5 m, radius), with the entry height above the bot's body (v y + entry y - bot y) [D margin]"""
        d = self.data(v); seats = d.get("seats") or []; sp_ = self._seatpos_on(v)   # v59z251 seatpos: seat entries at their PCO
        if seat == "driver": es = d.get("entry_pts") or []
        else: es = [e_ for s_ in seats[1:] if seat != "gunner" or s_.get("role") == "gunner" for e_ in self._seat_es(s_, sp_)]
        vy, by = v.get("y"), b.get("y"); out = []
        for e_ in es:
            p_ = e_.get("pos") or [0, 0, 0]; R = max(REACH_USE_M, float(e_.get("radius") or 0.0)) - REACH_MARGIN_M
            dy = (vy + float(p_[1]) - by) if vy is not None and by is not None else 0.0
            if R > abs(dy): out.append((float(p_[0]), float(p_[2]), math.sqrt(R * R - dy * dy)))
        return out
    def entry_point(self, v, seat, back, alt=0, near=None):
        """world approach point for the wanted seat: the driver's own entry farthest from every gunner / passenger entry (APC front door),
        else the rear entry (USER: approach from the rear), moved 'back' metres outward. v59z114: alt 1 / 2 = BESIDE the entry instead (the
        side nearer 'near' first), ENTRY_SIDE_R of its radius out - see board_step 'ENTRY BESIDE THE HULL'"""
        d = self.data(v); ents = d.get("entry_pts") or [{"pos": [0, 0, -1.2]}]
        sp_ = self._seatpos_on(v); ss_ = [(s_, self._seat_es(s_, sp_)) for s_ in (d.get("seats") or [])[1:]]   # v59z251 seatpos: seat entries at their PCO
        other = [e["pos"] for s, es_ in ss_ for e in es_]
        gun_e = [e_["pos"] for s_, es_ in ss_ if s_.get("role") == "gunner" for e_ in es_]
        pas_e = [e_["pos"] for s_, es_ in ss_ if s_.get("role") != "gunner" for e_ in es_]
        if seat == "driver" and other:
            e = max(ents, key=lambda e_: (round(min(math.hypot(e_["pos"][0] - o[0], e_["pos"][2] - o[2]) for o in other), 2), math.hypot(e_["pos"][0], e_["pos"][2])))["pos"]   # v59z62e: a tie -> the entry off the
            # vehicle centre (M3A1 driver entries (0,2) / (0,0) tie at 0.84 m; (0,0) has no outward direction -> the approach went to (0,-2.2) = 0.4 m from the rear passenger door)
        elif seat == "gunner" and gun_e and pas_e:   # v59z62e (USER s8t124: bots took the rear seats of empty half-tracks; FACT [V s8t124 BOARDSEAT]: M3A1
            # 'wanted gunner, game gave passenger' 25x - the approach point was the REARMOST non-driver entry = the rear passenger door (bot 2.9 m from it,
            # 4.9 m from the gunner entries, DLL targeted gunner search 'seen 0' -> untargeted E -> passenger): the gunner entry farthest from every
            # passenger entry [D]
            e = max(gun_e, key=lambda g_: min(math.hypot(g_[0] - o[0], g_[2] - o[2]) for o in pas_e))
        elif seat != "driver" and other: e = min(other, key=lambda o: o[2])
        else: e = min(ents, key=lambda e_: e_["pos"][2])["pos"]
        n = math.hypot(v["fx"], v["fz"]) or 1.0; fx, fz = v["fx"] / n, v["fz"] / n; rx, rz = fz, -fx   # right row = (fz, -fx) (REFERENCE 3.2)
        lx, lz = e[0], e[2]; L = math.hypot(lx, lz)
        ox, oz = (lx / L, lz / L) if L > 0.3 else (0.0, -1.0)
        if alt:
            rad = next((float(q.get("radius") or 0.0) for q in list(ents) + [e_ for _s, es_ in ss_ for e_ in es_] if list(q["pos"]) == list(e)), 0.0)
            k = min(ENTRY_SIDE_R * rad, back) if rad > 0.0 else back
            cs = [(e[0] + k, e[2]), (e[0] - k, e[2])]
            if near is not None: cs.sort(key=lambda c: math.hypot(v["x"] + rx * c[0] + fx * c[1] - near[0], v["z"] + rz * c[0] + fz * c[1] - near[1]))
            lx, lz = cs[(alt - 1) % 2]
        else: lx, lz = lx + ox * back, lz + oz * back
        return (round(v["x"] + rx * lx + fx * lz, 2), round(v["z"] + rz * lx + fz * lz, 2))
    # v59z115 KIT PICK-UP ON THE WAY TO A PLANE (USER 2026-11-17: 'could you add the ability for bots to pick up kits? For a human player, you press G.
    # Mainly ... for the special kits in Forgotten Hope (i.e. a bot that is planning on piloting a plane wants to run over and pick up the pilot
    # kit if it's available with the parachute before getting in the plane)'. FACTS: [V kit files, v59z112] 435 of FH's 705 kit templates carry
    # the Chutedisabler; [V static BF1942.exe, DLL v104p] the pick-up key is input slot 25, the game takes the nearest Kit object within 1.1 m,
    # 2.0 s between two pick-ups). RULE [D]: a bot that starts to walk to a land-based plane's pilot seat on a kit WITHOUT a parachute (kitsel.
    # can_chute False) first walks to a pilot kit WITH a parachute lying within KP_BOT_M of it and KP_VEH_M of the plane, presses the key on
    # it (up to KP_TRIES times) and then boards. One bot per kit; a kit that did not come off the ground in KP_MAX_S is left alone KP_BAD_S.
    def kit_detour_start(self, i, b, v, now):
        ks = getattr(self.ctx, "kitsel", None); pl = self.ctx.plan.get(i)
        if ks is None or pl is None or not ks.gk_n or ks.can_chute(i) is not False: return
        taken = {q["kp"]["obj"] for j, q in self.ctx.plan.items() if j != i and isinstance(q, dict) and isinstance(q.get("kp"), dict)}   # s8t429: 'kp' is True in other plans (TypeError 11:41:04)
        cs = [k for k in ks.ground_kits("pilot", now) if k[0] not in taken and math.hypot(k[2] - b["x"], k[3] - b["z"]) <= KP_BOT_M and math.hypot(k[2] - v["x"], k[3] - v["z"]) <= KP_VEH_M]
        if not cs: return
        k = min(cs, key=lambda k: math.hypot(k[2] - b["x"], k[3] - b["z"]))
        pl["kp"] = dict(obj=k[0], name=k[1], x=k[2], z=k[3], t0=now, tries=0, tp=-1e9, pressed=None, path=None); self.ctx.inc("kitpick_start")
        bk = ks.bot_kit(i)
        self.ctx.log(f"KITPICK bot{i} ({bk[1] if bk else '?'}: no parachute) goes for the pilot kit {k[1]} at ({k[2]:.0f},{k[3]:.0f}), {math.hypot(k[2] - b['x'], k[3] - b['z']):.0f} m, before it boards {v.get('name')}")
    def kit_detour(self, i, b, pl, now):
        """-> True while the bot is busy with its kit detour (board_step waits)"""
        kp = pl["kp"]; ks = getattr(self.ctx, "kitsel", None); ctx = self.ctx
        def done(why, ok=False):
            if not ok: ks.gk_bad[kp["obj"]] = now + KP_BAD_S
            ctx.inc("kitpick_ok" if ok else "kitpick_fail"); ctx.log(f"KITPICK bot{i} {'TOOK' if ok else 'gives up'} {kp['name']} after {now - kp['t0']:.0f} s, {kp['tries']} key press(es): {why}")
            pl.pop("kp", None); pl["t0"] = now; pl["path"] = None; pl["goal"] = None; pl["blocked"] = False; pl["stucks"] = 0; pl["scans"] = 0; pl["walls"] = 0
            return False
        if ks is None: pl.pop("kp", None); return False
        pl["t0"] = now   # the boarding clock starts when the detour is over
        cur = ks.gk.get(kp["obj"]); here = cur is not None and cur[0] == kp["name"] and math.hypot(cur[1] - kp["x"], cur[3] - kp["z"]) < 3.0
        if kp["pressed"] is not None and (ks.kit_fresh_t(kp["x"], kp["z"], kp["obj"]) if hasattr(ks, "kit_fresh_t") else ks.gk_t) > kp["pressed"] + KP_CHECK_S:   # a list of the ground kits newer than the key press (s8t339: of the kit's own (home) tile)
            if not here: ks.set_picked(i, kp["name"], b.get("sol")); return done("the kit is off the ground", ok=True)
            if kp["tries"] >= KP_TRIES: return done("still on the ground (the game refused: team / kit rule [U], or not within 1.1 m)")
            kp["pressed"] = None
        if not here and kp["pressed"] is None: return done("the kit is gone (someone else took it)")
        if now - kp["t0"] > KP_MAX_S: return done("time limit")
        if pl.get("blocked"): return done("walk blocked")
        d = math.hypot(kp["x"] - b["x"], kp["z"] - b["z"])
        if d < KP_USE_M:
            ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0")
            if kp["pressed"] is None and now - kp["tp"] > KP_PRESS_S:
                kp["tp"] = now; kp["pressed"] = time.time(); kp["tries"] += 1; ctx.send(f"kitpick {i} 250"); ctx.inc("kitpick_press"); ks._gkt = now - GKITS_AFTER_S   # ask for the ground kits soon after
                if hasattr(ks, "watch"): ks.watch(kp["obj"], kp["x"], kp["z"], now + 15.0)   # s8t339 review: its tiles are asked first (tiled kit lists)
            return True
        if kp.get("path") is None:
            p = self.nav.astar_xz(b["x"], b["z"], kp["x"], kp["z"], max_exp=40000) if self.nav is not None else None
            kp["path"] = p if p else [(kp["x"], kp["z"])]
        pth = kp["path"]
        while pth and math.hypot(pth[0][0] - b["x"], pth[0][1] - b["z"]) < 0.8: pth.pop(0)
        if not pth: pth.append((kp["x"], kp["z"]))
        pl["target"] = pth[0]; pl["wp2d_pts"] = pth[:6]; self.mover.step(i, b, pl, now); ctx.inc("kitpick_ticks")
        return True
    def board_step(self, i, b, pl, now):
        ctx = self.ctx; v = self.veh.v.get(pl["root"]); t = self.team(i)
        def end(why, refuse=False):
            ctx.log(f"BOARD end bot{i}: {why} after {now - pl['t0']:.1f} s"); ctx.inc("board_end_" + why.split()[0])
            sm_ = pl.get("seam")   # s8t355: a plan given up at a seam on its dry walk -> that seam is not crossed for SEAM_BAD_S (s8t356: only a STUCK end - 'blocked' / 'time limit'; a boat
            if sm_ is not None and why.startswith(("blocked", "time limit")) and b.get("x") is not None and math.hypot(sm_[0][0] + 0.5 - b["x"], sm_[0][1] + 0.5 - b["z"]) < 2.0:   # that filled meanwhile ('full') says nothing of the seam)
                self._seam_mark(i, sm_[0], "plan ended there: " + why)
            if refuse and v is not None and self.naval is not None and (pl.get("craft") or self.naval.is_ship(v)):   # v59g s8t6 FACT: one bot's 45 s time limit
                self.naval.nogo[(i, v["root"])] = now; ctx.inc("board_nogo_ship")   # refused the Shokaku / its planes to EVERY bot for 60 s -> this bot only, 30 s
            elif refuse and v is not None and pl.get("shore_craft"):   # v59z196 (sim s8t288 Anzio seed 11: four bots at the harbour base 'BOARD end ... no path' in
                self.__dict__.setdefault("_shore_nogo", {})[(i, v["root"])] = now; ctx.inc("board_nogo_shore")   # one tick refused the craft to the whole team 60 s): this bot only, SHORE_NOGO_S
            elif refuse and v is not None:
                self.refused[v["root"]] = now
                if pl.get("seat") == "gunner" and self.role(v) == "arty" and why.startswith("full"):   # v58b: retry an artillery gun seat after ARTY_GUN_RETRY_S
                    self.refused[v["root"]] = now - 60.0 + ARTY_GUN_RETRY_S; ctx.inc("board_arty_gun_retry")
            ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); ctx.plan.pop(i, None)
        if b.get("bseat") == 1 or b.get("veh") not in (None, "0x00000000", "0"):
            ctx.inc("board_in"); ctx.plan.pop(i, None)
            if pl.get("craft") and self.naval is not None: self.naval.craft_board[i] = (pl["root"], pl["seat"]); ctx.inc("board_in_craft")   # v59e
            if pl.get("shore_craft") and self.naval is not None:   # v59z160: the craft crew rules (craft_tick: BOATHOLD at the shore, ferry trip)
                self.naval.craft_board[i] = (pl["root"], pl["seat"]); self.naval.note_shore_board(i, v if v is not None else dict(root=pl["root"]), pl, now)   # v59z219
            ctx.log(f"BOARD bot{i} IN {v['name'] if v else pl['root']} after {now - pl['t0']:.1f} s, wanted {pl['seat']}, seat {b.get('veh')} ({'driver' if v and b.get('veh') == v['root'] else 'other'}) gun {'yes' if b.get('gun') is not None else 'no'}")
            return
        if v is None or not self.veh.alive(v): return end("vehicle gone/destroyed")
        fr_bl_ = getattr(self.naval, "ferry", None) if self.naval is not None else None   # s8t369 BEACHLEFT (rules at ferry.BEACHLEFT_ON): a landed craft is no ride - out and on to the objective
        if fr_bl_ is not None and pl.get("why") != "player GET IN" and hasattr(fr_bl_, "beach_noride") and fr_bl_.beach_noride(i, v, now):
            return end("beachleft - the craft lies beached, no way back in")
        if pl.get("kp") is not None and self.driver_of(v) is None and self.kit_detour(i, b, pl, now): return   # v59z115: pilot kit first
        ot_ = self.own_team(v)
        if ot_ is None and pl.get("craft") and self.veh.v.get(pl.get("ship")): ot_ = self.own_team(self.veh.v[pl["ship"]])   # v59e: craft = its ship's team
        if ot_ is None and pl.get("land_plane"): ot_ = pl["land_plane"]   # v59z11
        if ot_ is None and pl.get("shore_craft"): ot_ = pl.get("shore_team")   # v59z160: an empty landing craft at our shore (shore_craft)
        if pl.get("steal") and not v.get("pcrew") and not any(c == "H" or self.team(c) not in (t, None) for c in v.get("crew") or []): ot_ = t   # v59z58c: stealing an empty enemy plane
        if pl.get("rclear") and not (v.get("crew") or v.get("pcrew")): ot_ = t   # s8t333: an empty vehicle (either side's) to drive off the way
        if ot_ != t and BOARDHOME_ON and v.get("vtype") in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber") and not (v.get("crew") or v.get("pcrew")) and (v.get("speed") or 0.0) < 1.0:   # s8t409 BOARDHOME
            try:
                if self.plane_home_team(v, self.cps.owner if self.cps is not None else {}, self.cp_list()) == t: ot_ = t; self.ctx.inc("board_plane_home")
            except Exception as e_: self.ctx.inc("board_plane_home_exc"); (self.ctx.stats.get("board_plane_home_exc", 0) <= 3) and self.ctx.log(f"BOARD plane home failed {e_!r}")
        if ot_ != t: return end("vehicle not ours (crew %s)" % (v.get("crew"),), refuse=True)
        if pl["seat"] == "driver" and self.driver_of(v) is not None:
            f_ = self._ride_free(v) if TRUCKRIDE_ON and self.role(v) in ("jeep", "apc") and self.team(self.driver_of(v)) == t and not pl.get("second") and not pl.get("craft") else None   # s8t429 TRUCKRIDE (5)
            if f_ is None or f_[0] + 1 <= 0: return end("someone else drives it")
            pl["second"] = True; pl["seat"] = f_[1]; pl["path"] = None; pl["goal"] = None; pl["tries"] = 0; pl["t0"] = now; self.ctx.inc("truck_second")
            self.ctx.log(f"TRUCKRIDE bot{i}: bot{self.driver_of(v)} has the wheel of the {v['name']} - takes a {f_[1]} seat, {math.hypot(v['x'] - b['x'], v['z'] - b['z']):.0f} m") if self.ctx.stats["truck_second"] <= 40 else None
        if len(v.get("crew") or []) + len(v.get("pcrew") or []) >= len(self.seats(v)): return end("full")
        if RELBOARD_ON and pl.get("seat") in ("driver", "gunner") and self.naval is not None and self.naval.is_ship(v) and self.naval.rel_on(t):   # s8t363 RELBOARD (rules at RELBOARD_ON)
            try: ws_ = self.wants_seat(v, t, i, before=(pl.get("t0", now), i))
            except Exception: ws_ = pl["seat"]; ctx.inc("board_rel_exc")
            if ws_ != pl["seat"]: return end(f"released post - the team's ship release keeps no {pl['seat']} seat for him (now {ws_})")
        if now - pl["t0"] > pl.get("tmax", BOARD_MAX_S): return end("time limit", refuse=True)   # v59h: deck walks set tmax from the path length
        if ROOFBOARD_ON and v.get("vtype") in PLANE_VTS and not pl.get("craft") and not pl.get("roof_done") and (v.get("speed") or 0.0) < 1.0 and b.get("y") is not None and (pl.get("roof") or v["y"] - b["y"] > ROOF_UP_M):
            try: rf_ = self._roof_step(i, b, v, pl, now)
            except Exception as e_x: rf_ = "fail"; ctx.inc("board_roof_exc"); ctx.rn("board_roof_exc") <= 3 and ctx.log(f"ROOFBOARD exception {e_x!r}")
            if rf_ == "fail": self.refused[v["root"]] = now + ROOF_REFUSE_S; return end(f"stands on a roof {v['y'] - b['y']:.0f} m up - no way there")
            if rf_ == "walk": return
        # v59z114 ENTRY BESIDE THE HULL (USER 2026-11-16: 'Bots cannot board the Opel Blitz'. FACTS [V log, v59z113 - the truck now HAS entry points]:
        # 59 walks to its driver seat, 57 ended 'blocked - stuck', 0 drivers; bot0 stood 1.3-1.5 m from its approach point 'above ground 0.92 m',
        # 'moved 0.00 m in 1.5 s'. [V vehicles_FH.json] the driver entries are (0,0,+1) / (0,0,-1) ON the centre line, radius 2.3 m; the approach
        # point is the chosen entry moved 2.2 m 'outward' = (0,0,-3.2): in the load bed / at the tail board, 2.2 m from an entry that takes 2.3):
        # a walk that sticks within ENTRY_ALT_M of its approach point goes BESIDE the entry instead - the side nearer the bot, then the other
        # - before it is given up [D]
        if (pl.get("blocked") or pl.get("stucks", 0) >= 1) and pl.get("alt", 0) < 2 and v is not None and pl.get("goal") is not None \
                and not pl.get("craft") and not (self.naval is not None and self.naval.is_ship(v)) \
                and not (SWS_ON and pl.get("shore_craft") and pl.get("swim_pt") is not None and self._sws_lcvp(v) and self.bot_swimming(b)) \
                and math.hypot(pl["goal"][0] - b["x"], pl["goal"][1] - b["z"]) < ENTRY_ALT_M:   # s8t328: a swimmer at a moored craft keeps his point beside the hull (BOARDALT's is inside it)
            do_ = math.hypot(pl["goal"][0] - b["x"], pl["goal"][1] - b["z"])
            pl["alt"] = pl.get("alt", 0) + 1; pl["goal"] = self.entry_point(v, pl["seat"], pl["back"], pl["alt"], (b["x"], b["z"])); pl["vpos"] = (v["x"], v["z"])
            pl["path"] = None; pl["blocked"] = False; pl["stucks"] = 0; pl["scans"] = 0; pl["walls"] = 0; ctx.inc("board_entry_alt")
            if ctx.rn("board_entry_alt") <= 60: ctx.log(f"BOARDALT bot{i} -> {v['name']} {pl['seat']}: stuck {do_:.1f} m from its approach point; approach {pl['alt']} = beside the entry at ({pl['goal'][0]:.1f},{pl['goal'][1]:.1f}), {math.hypot(pl['goal'][0] - b['x'], pl['goal'][1] - b['z']):.1f} m away")
        if pl.get("blocked"): return end("blocked - stuck after the side-steps and ray scans (move.py)", refuse=True)   # s8t50 (s8t49 FACT: bot43/46/58 pushed 0.55 m from a Shokaku wall for 35-90 s, stucks 22-28, BOARD ignored 'blocked')
        ship = self.naval is not None and self.naval.is_ship(v)
        craft_S = self.veh.v.get(pl["ship"]) if pl.get("craft") and self.naval is not None else None   # v59e: craft on a ship
        if pl.get("craft") and (craft_S is None or self.naval.craft_ship(v) is not craft_S): return end("craft left the ship")
        if v["speed"] > 2.0 and pl["seat"] != "driver" and not ship and craft_S is None \
                and not (pl.get("shore_craft") and v["root"] not in self.naval.ferry.st and not v["speed"] > 4.0): return end("vehicle left")   # v59z162 (03:12 test: 9 'vehicle left' 03:12:31-47 at the island, first trip 03:13:06): a moored craft bobs
        rep = self.use_rep.get(i)
        if rep and rep[1] >= pl.get("tu_wall", 1e18):
            pl["tu_wall"] = 1e18; ctx.log(f"BOARD bot{i} use reply: {rep[0]}"); ctx.inc("board_reply_" + (rep[0].split()[0][:12] if rep[0] else "x"))
            if rep[0].startswith("wrongteam"): return end("wrongteam (the game refuses this team)", refuse=True)
            m_ = re.search(r"want (driver|gunner) seen (\d+) occ (\d+)", rep[0])   # v58c (DLL v102y): the targeted seat search's own count
            drv_full_ = m_ is not None and m_.group(1) == "driver" and int(m_.group(2)) > 0 and int(m_.group(3)) >= int(m_.group(2))   # s8t328 review: a taken driver seat still ends the plan
            sws_ = SWS_ON and "noentry" in rep[0] and bool(pl.get("shore_craft")) and pl.get("sws", 0) < SWS_MAX and not drv_full_ and self._sws_lcvp(v) and self.bot_swimming(b) and self._sws_retarget(i, b, pl, v, rep[0], m_, now)
            dryq_ = DRYBOARD_ON and rep[0].startswith("noentry") and not sws_ and bool(pl.get("shore_craft")) and self._seatpos_on(v) and not self.bot_swimming(b)   # s8t353 review: E refused on dry ground
            nq_ = (self._occ_infer(v, rep[0], b) + self._occ_note(v, rep[0])) if dryq_ else 0   # the seats the game lists as taken - learned before the 'full' ends (second review); s8t355: + every entry in its reach (occinfer)
            if sws_: pass   # s8t328: swims round to the free seat's side (SWS_ON)
            elif m_ and "noentry" in rep[0]:
                ns_, no_ = int(m_.group(2)), int(m_.group(3)); ctx.inc("board_tgt_seen" if ns_ else "board_tgt_unseen")
                if ns_ and no_ >= ns_: return end(f"full in the game ({m_.group(1)} seat occupied, {no_}/{ns_} entries)", refuse=True)
                pl["back"] = max(0.0, pl["back"] - 0.8); pl["goal"] = None; pl["path"] = None   # free seat not within 5 m / not seen -> closer [D]
            elif rep[0].startswith("noentry") and "want " not in rep[0] and "E{" in rep[0] and "occ 0" not in rep[0] and rep[0].count("occ 1") >= 2 and not (dryq_ and self._occ_free_left(v, pl["seat"])):
                # v53z (s7t18 bot52: 36 s at a Sherman whose MG seat the game held for a bot the DLL maps to no index, occBot -1): DLL v102n-r entry diag -
                # every entry within 6 m occupied (game seat flag [ifc+0xC]) -> the vehicle is full in the game whatever the crew list says
                # (second review: a dry-ground boarder of a seatpos craft only when no seat of his kind is left that the diags did not list taken - the
                # diag lists at most 12 entries within 6 m: the boat's far seats never show)
                return end("full in the game (all entries occupied)", refuse=True)
            if rep[0].startswith("noentry") and not sws_: pl["back"] = max(0.0, pl["back"] - 0.8); pl["goal"] = None; pl["path"] = None   # [D] closer
            if dryq_:
                od_ = pl.get("dry_pt"); dp_ = "-"
                if nq_:   # a spot reaching a free seat (forced search: one per refusal, BOARD_TRY_S apart)
                    dp_ = self._dry_point(v, b, pl["seat"], now, True)
                    if dp_ not in (None, "wait"):
                        if od_ is None or math.hypot(dp_[0][0] - od_[0], dp_[0][1] - od_[1]) > 0.5: pl["tries"] = max(0, pl["tries"] - 1)   # a new spot: this try was spent on the taken seats
                        pl.update(dry_pt=dp_[0], dry_path=dp_[1], swim_pt=None, free_e=None, goal=None, path=None, hull_k=None, hull_goal=None); ctx.inc("board_dry_retarget")
                    else:
                        pl.update(dry_pt=None, dry_path=None, goal=None, path=None, hull_k=None, hull_goal=None, dry_chk=now if dp_ == "wait" else now + DRY_RECHECK_S)
                        if dp_ is None: self._no_spot(i, v, b, pl, now, "board_dry_occ_swim")   # s8t355: waits while a seated man moves over, else the swim point (as before)
                    ctx.inc("board_dry_occ")
                elif od_ is not None and math.hypot(od_[0] - b["x"], od_[1] - b["z"]) < 1.5:   # second review: refused AT the spot, no seat learned taken = the reach edge -> deeper
                    pd_ = pl.get("dry_pad", DRY_PAD_M) + DRY_EDGE_PAD; dp_ = self._dry_point(v, b, pl["seat"], now, True, pd_)
                    if dp_ not in (None, "wait") and math.hypot(dp_[0][0] - od_[0], dp_[0][1] - od_[1]) > 0.5:
                        pl.update(dry_pt=dp_[0], dry_path=dp_[1], dry_pad=pd_, goal=None, path=None, hull_k=None, hull_goal=None); ctx.inc("board_dry_deeper")
                    else: dp_ = "-"
                if dp_ != "-" and ctx.rn("board_dry_occ") + ctx.rn("board_dry_deeper") <= 40:
                    ctx.log(f"BOARDDRYOCC bot{i} -> {v['name']} ({v['x']:.0f},{v['z']:.0f}) {pl['seat']}: E refused at ({b['x']:.1f},{b['z']:.1f}) - the game lists {nq_} of its seats taken {list(self._occ_keys(v))};"
                            f" {'walks to (%.1f,%.1f)' % tuple(dp_[0]) if dp_ not in (None, 'wait') else 'no dry spot reaches a free seat - swim point %s' % (pl.get('swim_pt'),) if dp_ is None else 'search next tick'}{' (deeper in reach)' if not nq_ else ''}")
        if ship or craft_S is not None:   # v59: walk the ship's deck graph to the seat's SHIP-LOCAL entry (naval.json), press E inside its radius
            r_, a_ = self.naval.board_walk(i, b, pl, v if ship else craft_S, now)
            if r_ == "fail": self.naval.nogo[(i, v["root"])] = now; return end(a_)   # v59: this bot only, 30 s (the ship stays open for its crew)
            if r_ == "use":
                ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0")
                if now - pl["tu"] > BOARD_TRY_S:
                    if pl["tries"] >= BOARD_TRIES: return end(f"not entered after {BOARD_TRIES} tries", refuse=True)
                    pl["tu"] = now; pl["tries"] += 1; pl["tu_wall"] = time.time() - 0.05; self.boarded[i] = time.time()
                    ctx.send(f"use {i} {v['root']} {pl['seat']}" if pl["seat"] in ("driver", "gunner") and str(v["root"]).startswith("0x") else f"use {i}"); ctx.inc("board_use"); ctx.inc("board_use_craft" if craft_S is not None else "board_use_ship")
                return
            if r_ == "climb": self.naval.climb_step(i, b, a_); return   # v59: ladder (USER: run up, look up, move forward)
            pl["target"] = a_; pl["wp2d_pts"] = [a_]; self.mover.step(i, b, pl, now); ctx.inc("board_ticks_ship"); return
        if self.role(v) == "submarine" and self.naval is not None and self.naval.sub is not None:
            # v59z60: the entries sit at the hull side (x +-5 m [V data]) - walk ON the deck level with the nearest one, E within SUB_USE_M of it
            # (the DLL's targeted seat search: 5 m); the land planner has no cells on a hull at sea -> straight walk
            g_, de_ = self.naval.sub.board_point(v, b)
            if de_ < SUB_USE_M:
                ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0")
                if now - pl["tu"] > BOARD_TRY_S:
                    if pl["tries"] >= BOARD_TRIES: return end(f"not entered after {BOARD_TRIES} tries", refuse=True)
                    pl["tu"] = now; pl["tries"] += 1; pl["tu_wall"] = time.time() - 0.05; self.boarded[i] = time.time()
                    ctx.send(f"use {i} {v['root']} driver" if str(v["root"]).startswith("0x") else f"use {i}"); ctx.inc("board_use"); ctx.inc("board_use_sub")
                return
            if math.hypot(g_[0] - b["x"], g_[1] - b["z"]) > SUB_BOARD_M: return end("too far from the sub (not on its deck)", refuse=True)
            pl["target"] = g_; pl["wp2d_pts"] = [g_]; self.mover.step(i, b, pl, now); ctx.inc("board_ticks_sub"); return
        inhull_ = False; bb_ = BOATBOARD_ON and bool(pl.get("shore_craft")) and CRAFT_VT.get(v.get("vtype")) == "lcvp"   # v59z250 BOAT BOARDING
        if bb_:
            W2_ = self._craft_under(b, t)
            if W2_ is not None and W2_["root"] != v["root"]:   # standing in another boat: its seat from where he stands
                cs_ = self.naval.craft_seat(W2_, None, t, i, now)
                if cs_ is not None:
                    ctx.inc("board_inhull_switch")
                    if ctx.rn("board_inhull_switch") <= 40: ctx.log(f"BOARDINHULL bot{i} stands in {W2_['name']} ({W2_['x']:.0f},{W2_['z']:.0f}) on his way to {v['name']} ({v['x']:.0f},{v['z']:.0f}) - takes its {cs_[0]} seat from where he stands")
                    pl.update(root=W2_["root"], shore_craft=W2_["root"], seat=cs_[0], goal=None, path=None, hull_k=None, hull_goal=None, vpos=(W2_["x"], W2_["z"]), swim_pt=None, free_e=None, dry_pt=None, dry_path=None, tries=0, tu=0.0, wheel=None)
                    v = W2_
            inhull_ = W2_ is not None and W2_["root"] == v["root"]
        if pl.get("dry_pt") is not None and (self.bot_swimming(b) or inhull_):   # v59z251 dryboard: off the pier on the way - the swimmer's / in-hull rules from here
            pl.update(dry_pt=None, dry_path=None, goal=None, path=None, hull_k=None, hull_goal=None); ctx.inc("board_dry_fell")
        if pl.get("shwait") is not None:   # s8t355 SEATSHIFT: he waits on dry ground for a man seated from the pier to move over to a far seat
            if now >= pl["shwait"] or inhull_ or self.bot_swimming(b) or pl.get("dry_pt") is not None or pl.get("swim_pt") is not None: pl["shwait"] = None
            else:
                if now >= pl.get("dry_chk", 0.0):
                    pl["dry_chk"] = now + 1.0; dp_ = self._dry_point(v, b, pl["seat"], now)
                    if dp_ not in (None, "wait"):   # a seat came free: the walk / E as usual, this wait's refusal is not counted
                        pl.update(dry_pt=dp_[0], dry_path=dp_[1], swim_pt=None, free_e=None, goal=None, path=None, hull_k=None, hull_goal=None, shwait=None, tries=max(0, pl["tries"] - 1)); ctx.inc("board_shore_shift_waited")
                if pl.get("shwait") is not None: ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); ctx.inc("board_shore_shift_wait_ticks"); return
        if DRYBOARD_ON and pl.get("shore_craft") and pl.get("dry_pt") is None and not inhull_ and now >= pl.get("dry_chk", 0.0) and self._seatpos_on(v) \
                and not self.bot_swimming(b) and not self.reach_any(v, b, free_only=True):   # s8t353 review: a dry spot found later (far / higher start, budget, GET IN, a drop-off)
            pl["dry_chk"] = now + DRY_RECHECK_S; fc_ = pl.get("dry_waits", 0) >= DRY_FORCE_N; dp_ = None
            for s_ in ((pl["seat"], "passenger") if pl["seat"] == "driver" and self._pas_free(v, i) else (pl["seat"],)):   # second review: a driver plan tries the passenger seats too (wheel)
                dp_ = self._dry_point(v, b, s_, now, fc_)
                if dp_ == "wait": break
                if dp_ is not None:
                    if s_ != pl["seat"]: pl.update(seat=s_, wheel=True); ctx.inc("board_dry_wheel")
                    break
            if dp_ == "wait":   # second review: this tick's search budget is spent - he waits a tick (never ends the plan for it)
                pl["dry_chk"] = now; pl["dry_waits"] = pl.get("dry_waits", 0) + 1; ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); return
            pl["dry_waits"] = 0
            if dp_ is None:   # s8t355: waits while a seated man moves over (else as before: no swim from here)
                self._no_spot(i, v, b, pl, now, swim=False)
                if pl.get("shwait") is not None: ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); return
            if dp_ is not None:
                pl.update(dry_pt=dp_[0], dry_path=dp_[1], swim_pt=None, free_e=None, goal=None, path=None, hull_k=None, hull_goal=None); ctx.inc("board_dry_late")
                if ctx.rn("board_dry_late") <= 40: ctx.log(f"BOARDDRY bot{i} -> {v['name']} ({v['x']:.0f},{v['z']:.0f}) {pl['seat']}: on the way, walks on dry ground to ({dp_[0][0]:.1f},{dp_[0][1]:.1f}) - in the game's reach from there at his height {b['y']:.1f} (walk {len(dp_[1])} legs)")
        mv_ = pl.get("goal") is not None and math.hypot(v["x"] - pl["vpos"][0], v["z"] - pl["vpos"][1]) > 2.0
        if pl.get("goal") is None or mv_:
            if mv_ and pl.get("dry_pt") is not None: pl["dry_stale"] = True   # s8t353 review: the craft moved - the spot is looked for again
            pl["vpos"] = (v["x"], v["z"]); pl["goal"] = self.entry_point(v, pl["seat"], pl["back"], pl.get("alt", 0), (b["x"], b["z"])); pl["path"] = None
            if pl.get("dry_pt") is not None and pl.get("dry_stale"):
                dp_ = self._dry_point(v, b, pl["seat"], now, pl.get("dry_waits", 0) >= DRY_FORCE_N)
                if dp_ == "wait": pl["goal"] = None; pl["dry_waits"] = pl.get("dry_waits", 0) + 1; ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); return
                pl["dry_stale"] = False; pl["dry_waits"] = 0; ctx.inc("board_dry_moved" if dp_ else "board_dry_moved_none")
                if dp_ is not None: pl.update(dry_pt=dp_[0], dry_path=dp_[1])
                else:
                    pl.update(dry_pt=None, dry_path=None, dry_chk=now + DRY_RECHECK_S)
                    self._no_spot(i, v, b, pl, now)   # s8t355 (was: the swim point when nothing free is in reach)
            if pl.get("swim_pt") is not None: pl["goal"] = hullwalk.Frame(v).wld(pl["swim_pt"])   # v59z164: the swimmer's reach point beside the hull
            if pl.get("dry_pt") is not None: pl["goal"] = tuple(pl["dry_pt"]); pl["path"] = list(pl.pop("dry_path", None) or []) or None   # v59z251 dryboard: the pier / quay spot, its dry walk
        g = pl["goal"]
        # v59z150 WALK ROUND THE HULL (rule and facts at brainlib/hullwalk.py): near a mobile vehicle / plane the approach point moves out of
        # the hull (only within an entry's radius) and the walk goes corner to corner round it when the straight line crosses it
        if v.get("mobile", True) and not pl.get("craft") and pl.get("dry_pt") is None and math.hypot(v["x"] - b["x"], v["z"] - b["z"]) < HULL_WALK_M:   # v59z251: a dry walk keeps its own way
            sws_b_ = SWS_ON and bool(pl.get("shore_craft")) and pl.get("swim_pt") is not None and self._sws_lcvp(v) and self.bot_swimming(b)   # s8t328: a swimmer's hold line + the other craft near
            hk_ = (round(v["x"], 1), round(v["z"], 1), round(v["fx"], 2), round(v["fz"], 2), g, sws_b_)
            if pl.get("hull_k") != hk_:
                pl["hull_k"] = hk_; fr_ = hullwalk.Frame(v); d_ = self.data(v); bs_ = self._sws_boxes(v) if sws_b_ else (self._craft_boxes(v) if bb_ else hullwalk.boxes(d_, v.get("vtype")))   # v59z250: the real hull + the other boats
                sl_ = fr_.loc((b["x"], b["z"])); gl_ = fr_.loc(g); g2_ = hullwalk.push_out(bs_, gl_, sl_)
                if sws_b_:   # s8t328: a swimmer's goal inside the hold line (an older goal set on the quay) goes to its edge; he routes from his nearest edge
                    if g2_ is not None: gl_ = g2_; g2_ = None; ctx.inc("board_sws_goal_out")
                    sl_ = hullwalk.push_out(bs_, sl_) or sl_
                wl_ = getattr(self.nav, "wl", None) if self.nav is not None else None
                rb_ = dict(b, y=min(b["y"], wl_ - 0.5)) if bb_ and wl_ is not None and b.get("y") is not None else b   # v59z250: a boat boarder ends at the water level (or on its deck)
                re_ = self.reach_ents(v, pl["seat"], rb_)   # v59z161: the game's 3D entry reach (was: the 2D radius of any driver entry)
                rch_ = lambda q_: any(math.hypot(q_[0] - e_[0], q_[1] - e_[1]) <= e_[2] for e_ in re_)
                if g2_ is not None and (rch_(g2_) if re_ else any(math.hypot(g2_[0] - e_["pos"][0], g2_[1] - e_["pos"][2]) <= float(e_.get("radius") or 2.0) for e_ in (d_.get("entry_pts") or []))):
                    gl_ = g2_; ctx.inc("board_hull_goal_out")
                if re_ and (v.get("vtype") in hullwalk.PLANE_VTS or bb_) and (not rch_(gl_) or hullwalk.push_out(bs_, gl_) is not None):   # goal out of 3D reach / inside the hull (v59z250: + boats)
                    g3_ = hullwalk.reach_point(bs_, re_, sl_)   # v59z161 PLANE ENTRY IN 3D REACH (USER 2026-11-22 Mimoyecques: 'C47 did not take off')
                    if g3_ is not None:
                        gl_ = g3_; ctx.inc("board_hull_goal_reach")
                        if ctx.rn("board_hull_goal_reach") <= 40: ctx.log(f"BOARDREACH bot{i} -> {v['name']} {pl['seat']}: approach ({fr_.wld(g3_)[0]:.1f},{fr_.wld(g3_)[1]:.1f}) beside the hull, entry in 3D reach")
                    else: ctx.inc("board_hull_goal_noreach")
                clr_ = (lambda p_, q_: self.nav._clear(*fr_.wld(p_), *fr_.wld(q_))) if self.nav is not None and hasattr(self.nav, "_clear") else None
                rt_ = hullwalk.route(bs_, sl_, gl_, clr_)
                if rt_ is None and bb_ and clr_ is not None and DRYBOARD_ON and any(hullwalk._seg_hits(sl_, gl_, q_) for q_ in hullwalk._infl(bs_)):   # v59z251: the straight line crosses a hull and the
                    clr2_ = (lambda p_, q_: self.nav._clear(*fr_.wld(p_), *fr_.wld(q_), r=0.2))   # walking map refused every way round (bot46 / bot62 swam into boat 2's side): its walls with a thin body, then the boxes only
                    rt_ = hullwalk.route(bs_, sl_, gl_, clr2_) or hullwalk.route(bs_, sl_, gl_, None)
                    ctx.inc("board_hull_route_wet" if rt_ else "board_hull_route_none")
                pl["hull_goal"] = fr_.wld(gl_)
                if rt_:
                    pl["path"] = [fr_.wld(q_) for q_ in rt_]; ctx.inc("board_hull_route")
                    if ctx.rn("board_hull_route") <= 40: ctx.log(f"BOARDHULL bot{i} -> {v['name']} {pl['seat']}: round the hull via {[(round(q_[0], 1), round(q_[1], 1)) for q_ in pl['path'][:-1]]} to ({pl['path'][-1][0]:.1f},{pl['path'][-1][1]:.1f})")
                else: pl["path"] = None   # the straight way is free of the hull: the walking-map route to the (moved) approach point
            g = pl.get("hull_goal") or g
        dg = math.hypot(g[0] - b["x"], g[1] - b["z"])
        if inhull_ and dg >= 0.9: dg = 0.0; ctx.inc("board_inhull_use")   # v59z250: on its deck every entry is in reach - E here
        if pl.get("shore_craft") and dg >= 0.9:   # v59z162: a floating craft - E where the game's 3D reach takes an entry (reach_any; was 0.7 x radius on the ground)
            fe_ = pl.get("free_e") if (SWS_ON and self.bot_swimming(b)) else None   # s8t328: after a switch, the free entry the game listed decides (the data's are wrong for the Lcvp)
            if fe_ is not None:
                if self._sws_d3(v, b, fe_) <= SWS_REACH_M: dg = 0.0; ctx.inc("board_sws_reach")
            elif self.reach_any(v, b, free_only=True): dg = 0.0; ctx.inc("board_shore_radius")   # v59z167: free entries only
            elif not self.bot_swimming(b) and pl.get("swim_pt") is None and pl.get("dry_pt") is None and pl.get("why") != "player GET IN":   # v59z162 (v59z251: + a dry walk) (v59z219: the player's order is walked): never walk off a deck / quay into the water for it (v59z164: unless a short-swim plan)
                self.__dict__.setdefault("_shore_nogo", {})[(i, v["root"])] = now; return end("craft out of reach from dry ground (no jump into the water)")
        if pl.get("land_plane") and dg >= 0.9:   # v59z13 (s8t42 FACT: bot26 stood 4.3 m from an SBD-T entry point it could not reach - the wing / hull, 'wall 0.47 m ahead' -
            for e_ in (self.data(v).get("entry_pts") or []):   # for 45 s, x6 bots; the driver entry radius is 5.4 m [V data]): E inside 0.7 x the entry radius
                ex_, ez_ = self._ew(v, e_["pos"])
                if math.hypot(ex_ - b["x"], ez_ - b["z"]) < 0.7 * float(e_.get("radius") or 3.0): dg = 0.0; ctx.inc("board_plane_radius"); break
        if BOARDREACH_ON and dg >= 0.9 and not pl.get("shore_craft") and pl.get("dry_pt") is None and pl.get("seat") in ("driver", "gunner", "passenger") and not self.bot_swimming(b):   # s8t387 BOARDREACH (rule at BOARDREACH_ON)
            try:
                if not (pl["seat"] == "driver" and self._drv_taken(v)):
                    ents_ = self.reach_ents(v, pl["seat"], b)
                    if ents_:
                        lx_, lz_ = hullwalk.Frame(v).loc((b["x"], b["z"]))
                        if any(math.hypot(lx_ - e_[0], lz_ - e_[1]) <= e_[2] for e_ in ents_):
                            dg = 0.0; ctx.inc("board_reach_e")
                            if not pl.get("reach_log"): pl["reach_log"] = True; ctx.rn("board_reach_e") <= 40 and ctx.log(f"BOARDREACH bot{i} -> {v['name']} {pl['seat']}: its entry is in the game's reach here - E now (not on to the approach point)")
            except Exception as e_x:
                ctx.inc("board_reach_exc"); ctx.rn("board_reach_exc") <= 3 and ctx.log(f"BOARDREACH failed {e_x!r}")
        if pl.get("dry_pt") is not None and 0.0 < dg < DRY_ARRIVED_M and not inhull_:   # s8t353 second review: arrived at the dry spot (the mover stops within ARRIVE_M of it)
            if self.reach_any(v, b, free_only=True): dg = 0.0; ctx.inc("board_shore_radius")
            elif self.reach_any(v, dict(b, x=pl["dry_pt"][0], z=pl["dry_pt"][1]), free_only=True): dg = 0.0; ctx.inc("board_dry_edge")   # its centre reaches a free seat: E (the game's reach
            else:   # is REACH_MARGIN_M wider; a refusal there -> a spot deeper in reach). Its seats were taken meanwhile (another man's refusal taught it): another spot
                dp_ = self._dry_point(v, b, pl["seat"], now, pl.get("dry_waits", 0) >= DRY_FORCE_N); od_ = pl["dry_pt"]
                if dp_ == "wait": pl["dry_waits"] = pl.get("dry_waits", 0) + 1; ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); return
                pl["dry_waits"] = 0
                if dp_ is None:
                    pl.update(dry_pt=None, dry_path=None, goal=None, path=None, hull_k=None, hull_goal=None, dry_chk=now + DRY_RECHECK_S); ctx.inc("board_dry_retaken_none")
                    self._no_spot(i, v, b, pl, now)   # s8t355 (was: the swim point when nothing free is in reach)
                    ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); return
                if math.hypot(dp_[0][0] - od_[0], dp_[0][1] - od_[1]) > 0.5:
                    pl.update(dry_pt=dp_[0], dry_path=dp_[1], goal=None, path=None, hull_k=None, hull_goal=None); ctx.inc("board_dry_retaken"); ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); return
                dg = 0.0   # the same spot: E
        if dg < 0.9:
            ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0")
            if now - pl["tu"] > BOARD_TRY_S:
                rp_ = self.use_rep.get(i)   # v53r (s7t12: spawn Sherman never boarded - 5x 'nogamelogic' at match start used up the tries): DLL not ready yet -> no try spent
                if rp_ and "nogamelogic" in rp_[0] and pl["tries"] > 0 and pl.get("ngl", 0) < 40: pl["tries"] -= 1; pl["ngl"] = pl.get("ngl", 0) + 1; pl["t0"] = min(pl["t0"] + BOARD_TRY_S, now)
                if pl["tries"] >= BOARD_TRIES: return end(f"not entered after {BOARD_TRIES} tries", refuse=True)
                pl["tu"] = now; pl["tries"] += 1; pl["tu_wall"] = time.time() - 0.05; self.boarded[i] = time.time()
                ctx.send(f"use {i} {v['root']} {pl['seat']}" if pl["seat"] in ("driver", "gunner") and str(v["root"]).startswith("0x") else f"use {i}"); ctx.inc("board_use")   # v58c: DLL v102y targeted seat
                if pl.get("shore_craft"):   # s8t355 SEATSHIFT: where he pressed E (dry ground or not) - seat_shift judges the seats from there
                    self.__dict__.setdefault("_use_at", {})[i] = (v["root"], b["x"], b.get("y"), b["z"], b.get("y") is not None and not inhull_ and not self.bot_swimming(b), time.time(), v["x"], v["z"])
            return
        if pl.get("path") is None and pl.get("dry_pt") is not None and self.nav is not None:   # v59z251 dryboard: the dry walk again (nav.astar_xz would cross the water)
            pd_ = DRY_NEAR_M + 8.0; dw_ = self._dry_walk(b, [pl["dry_pt"]], (int(math.floor(min(b["x"], v["x"]) - pd_)), int(math.floor(max(b["x"], v["x"]) + pd_)), int(math.floor(min(b["z"], v["z"]) - pd_)), int(math.floor(max(b["z"], v["z"]) + pd_))), now)
            if dw_ == "wait": ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); ctx.inc("board_dry_rewalk_wait"); return   # s8t353 review: this tick's search budget is spent
            pl["path"] = list(dw_[1]) if dw_ else [g]; ctx.inc("board_dry_rewalk" if dw_ else "board_dry_rewalk_none")
        if pl.get("path") is None and pl.get("shore_craft") and self.nav is not None and not (pl.get("why") == "player GET IN" and not self.bot_swimming(b) and self.naval.beached(v, now)):   # v59z219: a LANDED craft is walked to
            p = self._shore_path(i, b, v, g, dg, now)
            if p == "wait": ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); return
            if not p: return end("no path", refuse=True)
            pl["path"] = p
        if pl.get("path") is None:
            p = self.nav.astar_xz(b["x"], b["z"], g[0], g[1], max_exp=40000) if self.nav is not None else None
            if not p: p = [g] if (p is not None or dg < 6.0) else None
            if not p: return end("no path", refuse=True)
            pl["path"] = p
        pth = pl["path"]
        while pth and math.hypot(pth[0][0] - b["x"], pth[0][1] - b["z"]) < 0.8: pth.pop(0)
        if not pth: pth.append(g)
        if SEAMSTEP_ON and pl.get("dry_pt") is not None and self._seam_step(i, b, pl, pth[0], now): return   # s8t355: a seam on the dry walk (jump over / bad seam)
        pl["target"] = pth[0]; pl["wp2d_pts"] = pth[:6]; self.mover.step(i, b, pl, now); ctx.inc("board_ticks")
    # ---------------------------------------------------------------- seated bots
    def handles(self, i, b):
        """a brain bot that sits in a MOBILE vehicle (driver, artillery gunner, passenger) -> crew code; nested MG seats stay with the gunner"""
        if b.get("veh") in (None, "0x00000000", "0"): return False
        v = self.vehicle_of_bot(i)
        if v is None: return time.time() - self.boarded.get(i, -1e9) < 4.0   # v53b (s7t1: 'entered' bots went to the stationary-gun code before the
        if not v.get("mobile"): return False                                 # vehicle list listed them - 'no gun fields' -> E -> out after ~1 s)
        if self.role(v) is None: return False   # v59c: no brain controller (plane / landing craft / sub) - never driven as a 'tank' (native_seat)
        if b.get("veh") == v["root"]: return True
        if self.role(v) == "arty" and b.get("gun") is not None: return True
        if b.get("gun") is not None and self.pax_gunseat(i, b, v): return True   # v59z230: a passenger seat with personal-weapon fields (FH LVT4 seats 4-6)
        return b.get("gun") is None   # passenger seat (no gun parts)
    def pax_gunseat(self, i, b, v=None):
        """v59z230 / s8t330 PASSENGER SEATS WITH GUN FIELDS (USER 2026-12-02 FH Iwo Jima: 'Passengers in the LVT4's aren't getting out. They should get out in
        combat (so the seats 4-5-6, and sometimes 2 and 3 if extra infantry is needed on foot)'). FACTS [V bf42brain.log 12-02 14:02-14:10 + replay
        20261202-140200]: the LVT4's passenger seats give their men gun fields (a soldier fires his own weapon from them) - 'SEATMATCH bot30 / bot37 / bot43 /
        bot49 / bot56 LVT4 limits (-90.0, 90.0, -80.0, 80.0) -> no match weapons []' (the Browning seats match '(-75, 20, ...) -> LVT4Browning_PCO1'); seat_role
        called every gun-field seat 'gunner', so the APC saw none: 'VMODE LVT4 load -> transport: 0 passengers aboard', 'unload -> support: unloaded' with
        five men aboard (replay: seats 2-5 taken t 216-366 s, nobody out until the round ended at t 497), and the gunner module kept them seated. -> True
        when bot i sits in a non-driver seat with gun fields whose limits are at least PAX_YAW_SPAN / PAX_PITCH_SPAN wide and match no weapon seat of the
        vehicle data (gunner.seat_of), the data has a passenger seat and the vehicle is not artillery [D: the spans keep a real gun seat the matcher
        missed (v59z139 yaw 0/0) out]"""
        if b.get("gun") is None: return False
        lim = b.get("glim")
        if not lim or len(lim) < 4 or abs(lim[1] - lim[0]) < PAX_YAW_SPAN or abs(lim[3] - lim[2]) < PAX_PITCH_SPAN: return False
        v = v or self.vehicle_of_bot(i)
        if v is None or b.get("veh") == v.get("root") or self.role(v) in ("arty", None) or not v.get("mobile"): return False   # review: no brain controller (planes / craft) -> never a crew passenger
        if not any((s_ or {}).get("role") == "passenger" for s_ in (self.seats(v) or [])[1:]): return False
        gm_ = getattr(self, "gunner", None)
        if gm_ is None: return False
        try: W_, st_ = gm_.seat_of(i)
        except Exception: self.ctx.inc("crew_pax_gunseat_exc"); return False
        ok_ = W_ is not None and W_.get("root") == v.get("root") and st_ is None
        if ok_ and (i, v.get("root")) not in self.__dict__.setdefault("_paxlog", set()):
            self._paxlog.add((i, v.get("root"))); self.ctx.inc("crew_pax_gunseat")
            if len(self._paxlog) <= 60: self.ctx.log(f"SEATPAX bot{i} {v.get('name')}: seat with gun fields, limits {lim}, no weapon seat in the data -> passenger (gets out at the drop / in combat, fires his own weapon riding)")
        return ok_
    def native_seat(self, i, b):
        """v59c: brain-owned bot in a seat of a class with no brain controller (DLL v103m leaves those native unless the ship-post logic pulled it)"""
        if b.get("veh") in (None, "0x00000000", "0"): return False
        v = self.vehicle_of_bot(i)
        return bool(v and v.get("mobile") and self.role(v) is None)
    def native_tick(self, i, b, now):
        if self.naval is not None: self.naval.pull_tick(i, b, now)
    def seat_role(self, i, b, v):
        if b.get("veh") == v["root"]: return "driver"
        if b.get("gun") is not None: return "passenger" if self.pax_gunseat(i, b, v) else "gunner"   # v59z230: a gun-field seat with no weapon = a passenger
        return "passenger"
    def step(self, i, b, now):
        v = self.vehicle_of_bot(i)
        if v is None: self.ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); self.ctx.inc("crew_wait_list"); return   # just entered: hold still
        role = self.seat_role(i, b, v); s = self.bs.get(i)
        if s is None or s.get("root") != v["root"] or s.get("role") != role:
            s = self.bs[i] = dict(root=v["root"], role=role, t0=now, prev=None, tl=0.0, ctlx0=None, ctlx23=None, last_fire=0.0, shots=0, tgt=None, rx=30.0, ry=15.0)
            self.ctx.send(f"aim {i} 0 0 0 0")   # no per-frame aim on this bot: its look input is the turret / gun
            self.ctx.inc("crew_mount_" + role)
            self.ctx.log(f"CREW bot{i} {role} of {v['name']} ({self.role(v)}) team {self.team(i)} hp {v.get('hp')}/{v.get('hpmax')} seats {len(self.seats(v))} crew {v.get('crew')}")
            if role != "passenger": self.ctx.send(f"peek Zm{i} {int(b['inp'], 16) + 0xE0:#x} 8")   # input mask (bits 0/3/4/5/8/23) for the log
            if role == "driver" and self.role(v) in ("destroyer", "battleship", "carrier", "submarine") and self.ctx.stats.get("seatwatch_sent", 0) < 3:
                self.ctx.send(f"seatwatch {i}"); self.ctx.inc("seatwatch_sent")   # v59m (s8t14: every ship driver left within ~1 s, found alive on the carrier - DLL v103w SEATWATCH logs the writer)
        b["ray_off"] = RAY_OFF
        if i in self.exit_req:
            er_ = self.exit_req[i]
            if len(er_) > 3 and er_[3] not in (None, v["root"]): self.exit_req.pop(i, None)   # v59z187: an order for another vehicle (it left that one)
            else: self._exit_tick(i, b, now); return
        if role == "driver": self.drive(i, b, v, s, now)
        elif role == "gunner": self.arty_gunner(i, b, v, s, now)
        else: self.passenger(i, b, v, s, now)
    # ---- s8t333 ROAD CLEAR (rule at RCLEAR_ON) ----
    def rclear_ok(self, ov):
        """an empty vehicle a bot can drive away"""
        return ov is not None and self.veh.alive(ov) and ov.get("mobile", True) and not (ov.get("crew") or ov.get("pcrew")) and self.role(ov) in ("tank", "td", "apc", "jeep", "arty") and not self.burning(ov)
    def rclear_spot(self, v, ov, x, z):
        """where the blocker goes: nearest open spot (hull room on the 1 m map) RCLEAR_R_M..36 m from it, not back toward the held vehicle at (x, z), RCLEAR_OFF_M off
        the line from the held vehicle through the blocker (else RCLEAR_AHEAD_M along it) -> (x, z) or None"""
        vd_ = self.vdrv
        if vd_ is None or not self.vn: return None
        if vd_.fine is None: vd_.map_()
        ox, oz = ov["x"], ov["z"]; ux, uz = ox - x, oz - z; L = math.hypot(ux, uz) or 1.0; ux, uz = ux / L, uz / L; best = None
        room = lambda px, pz: all(vd_.fo(px + a_, pz + b_) for a_, b_ in ((0.0, 0.0), (2.0, 0.0), (-2.0, 0.0), (0.0, 2.0), (0.0, -2.0)))
        for R in (RCLEAR_R_M, 14.0, 18.0, 24.0, 30.0, 36.0):
            for k in range(16):
                a = k * math.pi / 8.0; px, pz = ox + R * math.sin(a), oz + R * math.cos(a)
                al = (px - x) * ux + (pz - z) * uz; off = abs((px - x) * uz - (pz - z) * ux) >= RCLEAR_OFF_M
                if al < L - 3.0 or not off or not room(px, pz): continue
                if best is None or R < best[0]: best = (R, px, pz)
            if best is not None: break
        if best is None:   # review [3]: no room off the way (a narrow road / bridge) -> RCLEAR_AHEAD_M (+8, +16) on along the held vehicle's way
            for A in (RCLEAR_AHEAD_M, RCLEAR_AHEAD_M + 8.0, RCLEAR_AHEAD_M + 16.0):
                px, pz = ox + ux * A, oz + uz * A
                if room(px, pz): best = (A + 20.0, px, pz); self.ctx.inc("rclear_spot_ahead"); break
        return None if best is None else (round(best[1], 1), round(best[2], 1))
    def rclear_ask(self, i, v, ov, x, z, hull, now):
        """vdrive.jam: bot i's vehicle v is held by the empty vehicle ov for the RCLEAR_JAM_N-th time -> a road-clear job"""
        if not RCLEAR_ON or not self.rclear_ok(ov): return
        r_ = ov["root"]; q = self.rclear.get(r_)
        if q is not None and (q.get("done") is None or now < q["done"]): return
        t = self.team(i)
        if t not in (1, 2): return
        g = self.rclear_spot(v, ov, x, z)
        if g is None:
            self.rclear[r_] = dict(done=now + RCLEAR_COOL_S); self.ctx.inc("rclear_nospot")
            self.ctx.log(f"RCLEAR {ov.get('name')} at ({ov['x']:.0f},{ov['z']:.0f}) holds bot{i}'s {v.get('name')}: no open spot off its way within 36 m, none {RCLEAR_AHEAD_M:.0f}-{RCLEAR_AHEAD_M + 16.0:.0f} m on along it"); return
        self.rclear[r_] = dict(root=r_, name=ov.get("name"), t0=now, team=t, by=v["root"], byi=i, goal=g, who=None, phase="ask", o0=(ov["x"], ov["z"]), done=None, exit=None, home=None)
        self.ctx.inc("rclear_ask")
        self.ctx.log(f"RCLEAR ask: the empty {ov.get('name')} at ({ov['x']:.0f},{ov['z']:.0f}) holds bot{i}'s {v.get('name')} at ({x:.0f},{z:.0f}) hd {hull:.0f} - a man of team {t} drives it to ({g[0]:.0f},{g[1]:.0f})")
    def rclear_exit(self, q, bv, now):
        """nobody on foot came: one man of the held vehicle gets out for it (a non-driver first; the driver only alone), none with a known enemy within RCLEAR_SAFE_M"""
        q["exit"] = -1; cb = self.crew_bots(bv); drv = self.driver_of(bv)
        others = [c for c in cb if c != drv]; pick = others[0] if others else (drv if drv in cb else None)
        if pick is None or self.jeep_threat_near(bv, q["team"], now, RCLEAR_SAFE_M) is not None:
            self.ctx.inc("rclear_noexit"); self.ctx.log(f"RCLEAR {q['name']}: nobody on foot within {RCLEAR_NEAR_M:.0f} m and nobody of the {bv.get('name')} gets out ({'an enemy near' if pick is not None else 'no crew'})"); return
        q["exit"] = pick; q["home"] = bv["root"]; self.ctx.inc("rclear_exit")
        self.request_exit(pick, f"roadclear: gets out to move the empty {q['name']} out of the {bv.get('name')}'s way", now, bv["root"])
    def rclear_end(self, r_, q, why, now):
        q["done"] = now + RCLEAR_COOL_S; w = q.get("who")
        self.ctx.inc("rclear_" + ("done" if why == "done" else "end")); self.ctx.log(f"RCLEAR end {q.get('name')}: {why} after {now - q['t0']:.0f} s (driver {w}, phase {q.get('phase')})")
        pl_ = self.ctx.plan.get(w) if w is not None else None
        if pl_ and pl_.get("state") == "BOARD" and pl_.get("rclear") == r_: self.ctx.plan.pop(w, None); self.ctx.send(f"ctl {w} 0 0 {CTL_MS_V} 0 0")
        if w is not None and q.get("phase") == "drive" and (self.ctx.bots.get(w) or {}).get("veh") == r_: self.request_exit(w, f"roadclear over ({why})", now, r_)
        if q.get("home") is not None and q.get("exit") not in (None, -1): self.rclear_home[q["exit"]] = (q["home"], now + RCLEAR_HOME_S)
        q["phase"] = "over"
    def rclear_tick(self, now):
        """once per loop: road-clear jobs - the walk, the seat, the drive, their ends"""
        if not RCLEAR_ON or not self.rclear: return
        for r_, q in list(self.rclear.items()):
            if q.get("done") is not None:
                if now > q["done"]: self.rclear.pop(r_, None)
                continue
            ov = self.veh.v.get(r_); w = q.get("who"); ph = q["phase"]; cr = (ov.get("crew") or []) if ov is not None else []; why = None
            bw = self.ctx.bots.get(w) if w is not None else None; sv = (bw or {}).get("veh")
            if ov is None or not self.veh.alive(ov): why = "blocker gone"
            elif now - q["t0"] > RCLEAR_S: why = "time limit"
            elif ph in ("ask", "walk") and (any(c != w for c in cr) or ov.get("pcrew")): why = "someone else got in"
            elif ph in ("ask", "walk") and math.hypot(ov["x"] - q["o0"][0], ov["z"] - q["o0"][1]) > 6.0: why = "it moved"
            elif ph == "ask":
                bv = self.veh.v.get(q["by"])
                if bv is None or not self.veh.alive(bv): why = "held vehicle gone"
                elif q.get("exit") is None and now - q["t0"] > RCLEAR_WAIT_S: self.rclear_exit(q, bv, now)
            elif ph == "walk":
                pl_ = self.ctx.plan.get(w)
                if sv not in (None, "0x00000000", "0"):
                    if sv == r_:
                        q["phase"] = "drive"; q["td"] = now; self.ctx.inc("rclear_seated")
                        self.ctx.log(f"RCLEAR bot{w} drives the {q['name']} from ({ov['x']:.0f},{ov['z']:.0f}) to ({q['goal'][0]:.0f},{q['goal'][1]:.0f}) ({now - q['t0']:.0f} s after the ask)")
                    else:
                        if w in cr or self.vehicle_of_bot(w) is ov: self.request_exit(w, "roadclear: not the driver seat", now, r_)
                        why = "wrong seat"
                elif bw is None or not pl_ or pl_.get("state") != "BOARD" or pl_.get("rclear") != r_: why = "the walk ended"
            elif ph == "drive" and sv != r_: why = "done" if q.get("moved") else "the driver left"
            if why is not None: self.rclear_end(r_, q, why, now)
    def rclear_board(self, i, b, pl, now):
        """bf42brain (a bot on foot, no enemy in sight, before want_board): a road-clear walk or the way back to its own vehicle -> True if a BOARD plan started"""
        if not RCLEAR_ON or b.get("veh") not in (None, "0x00000000", "0"): return False
        er_ = self.exit_req.get(i)   # review [5]: on foot - a road-clear exit order is done (a gun seat's man keeps his in exit_req; back in the seat it put him out again)
        if er_ is not None and str(er_[2]).startswith("roadclear"): self.exit_req.pop(i, None); self.ctx.inc("rclear_exit_req_pop")
        hm = self.rclear_home.pop(i, None) if self.rclear_home else None
        if hm is not None:
            hv = self.veh.v.get(hm[0]); t = self.team(i)
            if hv is None or now > hm[1] or not self.veh.alive(hv) or len(hv.get("crew") or []) + len(hv.get("pcrew") or []) >= len(self.seats(hv)) or math.hypot(hv["x"] - b["x"], hv["z"] - b["z"]) > RCLEAR_NEAR_M \
                    or hv.get("pcrew") or any(c == "H" or self.team(c) not in (t, None) for c in hv.get("crew") or []): return False
            seat = "driver" if self.driver_of(hv) is None else (self.wants_seat(hv, t, i) or "passenger")
            self.ctx.plan[i] = dict(state="BOARD", root=hv["root"], seat=seat, t0=now, tries=0, tu=0.0, path=None, goal=None, vpos=(hv["x"], hv["z"]), back=BOARD_REAR_M, tu_wall=1e18, tmax=RCLEAR_WALK_S)
            self.ctx.inc("rclear_home"); self.ctx.log(f"RCLEAR bot{i} back to his {hv.get('name')} as {seat}"); return True
        if not self.rclear: return False
        t = self.team(i); best = None
        for r_, q in self.rclear.items():
            if q.get("done") is not None or q.get("phase") != "ask" or q.get("team") != t: continue
            ov = self.veh.v.get(r_)
            if ov is None: continue
            d = math.hypot(ov["x"] - b["x"], ov["z"] - b["z"])
            if q.get("exit") == i: d = -1.0
            elif d > RCLEAR_NEAR_M: continue
            if best is None or d < best[0]: best = (d, r_, q, ov)
        if best is None: return False
        d, r_, q, ov = best
        self.ctx.plan[i] = dict(state="BOARD", root=r_, seat="driver", t0=now, tries=0, tu=0.0, path=None, goal=None, vpos=(ov["x"], ov["z"]), back=BOARD_REAR_M, tu_wall=1e18, rclear=r_, tmax=RCLEAR_WALK_S)
        q["who"] = i; q["phase"] = "walk"; self.ctx.inc("rclear_walk")
        self.ctx.log(f"RCLEAR bot{i} walks to the empty {q['name']} ({max(0.0, d):.0f} m{', out of the held vehicle' if q.get('exit') == i else ''}) to drive it off the way")
        return True
    def rclear_goal(self, i, v, x, z, now):
        """crew.drive: the road-clear driver's goal -> (goal, halt) or None (no job for this driver)"""
        q = self.rclear.get(v["root"]) if self.rclear else None
        if q is None or q.get("done") is not None or q.get("who") != i or q.get("phase") != "drive": return None
        g = q["goal"]; dg = math.hypot(g[0] - x, g[1] - z)
        # review note: vdrive ends a route < 4.2 m from its last point - standing within RCLEAR_STOP_M after RCLEAR_STOP_S of driving is arrival (not 25 s parked)
        at_ = dg <= RCLEAR_STOP_M and (v.get("speed") or 0.0) < 0.5 and now - q["td"] > RCLEAR_STOP_S
        if dg > RCLEAR_DONE_M and now - q["td"] <= RCLEAR_DRIVE_S and not at_: return (g, False)
        if not q.get("out"):
            mv = math.hypot(x - q["o0"][0], z - q["o0"][1]); q["out"] = True; q["moved"] = mv >= 4.0
            self.refused[v["root"]] = now - 60.0 + RCLEAR_REFUSE_S; self.ctx.inc("rclear_moved" if q["moved"] else "rclear_stalled")
            self.request_exit(i, f"roadclear: {v.get('name')} moved {mv:.0f} m off the way ({dg:.0f} m short of its spot)", now, v["root"])
        return (None, True)
    def mort_want(self, v, st, role, now):
        """s8t333 (rule at soloswap MORT_ON): an APC whose mortar works (its gunner has a target / asks for the hull turned / the lone driver turns before
        his swap) halts -> (hull heading or None,), at most MORT_HOLD_S in MORT_HOLD_S + MORT_OFF_S, never while it carries men to a drop; else None"""
        if not MORT_ON or role != "apc" or st.get("mode") not in (None, "support"): st.pop("mort_h0", None); return None
        mf_ = st.get("mort_face"); ff_ = mf_ is not None and now - mf_[1] < 1.0
        w_ = now - st.get("ind_want_t", -1e9) < GUN_WANT_S; tg_ = now - st.get("ind_tgt_t", -1e9) < MORT_TGT_S
        h0 = st.get("mort_h0")
        if not (ff_ or w_ or tg_):
            if h0 is not None and now - h0 <= MORT_HOLD_S: st.pop("mort_h0", None)
            return None
        if h0 is None or now - h0 > MORT_HOLD_S + MORT_OFF_S: h0 = st["mort_h0"] = now
        if now - h0 > MORT_HOLD_S: self.ctx.inc("crew_mort_hold_off"); return None
        return (mf_[0] if ff_ else st.get("gun_want_hd") if w_ else None,)
    def rclear_by(self, v):
        """a road-clear job runs for this held vehicle (its crew does not VABANDON meanwhile)"""
        return RCLEAR_ON and any(q.get("done") is None and q.get("by") == v.get("root") for q in self.rclear.values())
    wrongseat = {}   # v59z62e: (bot, vehicle root) -> passenger-seat exits
    def request_exit(self, i, why, now, root=None):
        """v59z187: root = the vehicle the order is for (None = whatever it sits in); naval._order_exit serves plane / landing-craft seats"""
        er_ = self.exit_req.get(i)
        if er_ is not None and now - er_[0] > 12.0: self.exit_req.pop(i, None); self.ctx.inc("crew_exit_stale_pop")   # v59z230: an order nobody ran (_exit_tick's 12 s; a gun seat the crew code does not run) never blocks a new one
        if i not in self.exit_req: self.exit_req[i] = [now, 0.0, why, root]; self.ctx.inc("crew_exit_" + why.split()[0]); self.ctx.log(f"CREWEXIT bot{i}: {why}")
        self.ctx.__dict__.setdefault("exit_t", {})[i] = now   # s8t368 EXITALIVE (rule at spawnsel.EXIT_ALIVE_ON): a stamp only
    def _exit_tick(self, i, b, now):
        self.ctx.__dict__.setdefault("exit_t", {})[i] = now   # s8t368 EXITALIVE: still seated with the exit order (the row goes at the exit)
        r = self.exit_req[i]; self.ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0"); self.ctx.send(f"ctlx {i} 0 0")
        if now - r[0] > 12.0: self.exit_req.pop(i, None); return
        if now - r[1] > 1.1: r[1] = now; self.ctx.send(f"use {i}")
    def escorts_tick(self, now):
        """v53k (US practice: infantry protects the tanks from AT weapons and moves with them): every 2 s up to ESCORT_N friendly infantry bots on an
        objective walk (plan OBJ) within ESCORT_R of each moving brain-driven tank / TD are assigned escort points ESCORT_BACK_M behind and
        ESCORT_SIDE_M to either side of it (bf42brain objective_step walks them there while the line is clear)"""
        if now - self.escort_t < 2.0: return
        self.escort_t = now; self.escort = {}
        for i, s in self.bs.items():
            if s.get("role") != "driver": continue
            v = self.vehicle_of_bot(i)
            if not v or self.role(v) not in ("tank", "td"): continue
            st = self.vs.get(v["root"]) or {}
            if st.get("goal") is None or st.get("spd", 0.0) < 1.0: continue
            t = self.team(i); n = math.hypot(v["fx"], v["fz"]) or 1.0; fx, fz = v["fx"] / n, v["fz"] / n; rx, rz = fz, -fx
            cand = sorted((math.hypot(bj["x"] - v["x"], bj["z"] - v["z"]), j) for j, bj in self.ctx.bots.items()
                          if bj["kind"] == 2 and bj.get("veh") in (None, "0x00000000", "0") and self.team(j) == t and j not in self.escort
                          and (self.ctx.plan.get(j) or {}).get("state") == "OBJ")
            for k_, (d, j) in enumerate([c for c in cand if c[0] < ESCORT_R][:ESCORT_N]):
                side = ESCORT_SIDE_M if k_ == 0 else -ESCORT_SIDE_M
                self.escort[j] = (v["x"] - fx * ESCORT_BACK_M + rx * side, v["z"] - fz * ESCORT_BACK_M + rz * side, now, v["root"])
        if self.escort: self.ctx.inc("crew_escort_assign", len(self.escort))
    def at_near_vehicle(self, e, team, r=50.0):
        """v53k: enemy soldier e carries an AT kit and stands within r of a crewed vehicle of 'team' (infantry shoots it first: protect the tanks).
        v53l (s7t7 profile: perception.pick 2.8 ms/loop with the per-candidate check): a set lookup - the sets are built once per loop (at_tick)"""
        return e in (self.at_near.get(team) or ())
    def at_tick(self, now, r=50.0):
        """v53l: per team, the enemy AT soldiers within r of a crewed vehicle of that team (one pass per loop)"""
        out = {}; vs = [(self.own_team(v), v["x"], v["z"]) for v in self.veh.v.values() if v["crew"] or v.get("pcrew")]
        if vs:
            for e, o in self.perc._soldiers():
                te = self.perc._team(e)
                for tv, vx, vz in vs:
                    if tv is not None and tv != te and math.hypot(vx - o["x"], vz - o["z"]) < r and self.is_at_soldier(e): out.setdefault(tv, set()).add(e); break
        self.at_near = out
    def shot_check(self, now):
        """v53t: resolve main-gun shots at armour: HP lower than at the shot -> CREWHIT, unchanged -> CREWMISS, vehicle gone -> crew_hit_gone"""
        keep = []
        for q in self.shotq:
            if now < q["t"]: keep.append(q); continue
            ev = self.veh.v.get(q["key"])
            if ev is None or q["hp"] is None: self.ctx.inc("crew_hit_gone"); continue
            hit = ev.get("hp") is not None and ev["hp"] < q["hp"] - 0.5
            if q.get("arm", True): self.ctx.inc("crew_hit" if hit else "crew_miss")   # armour (the v53t counters keep their meaning)
            else:   # v58r (USER 2026-11-02: log tank shots at AT guns; s7t40: 96 Grant shots at Pak40s, none checked): crew_hit_gun / crew_miss_gun + per 50 m band
                band = int(q["d"] // 50) * 50; self.ctx.inc("crew_hit_gun" if hit else "crew_miss_gun"); self.ctx.inc(f"crew_{'hit' if hit else 'miss'}_gun_{band}")
            self.ctx.log(f"{'CREWHIT' if hit else 'CREWMISS'} bot{q['i']} {q['w']} -> {ev['name']} ({q.get('vt') or '?'}) {q['d']:.0f} m hp {q['hp']:.1f} -> {ev.get('hp')}")
            fm_ = self.__dict__.setdefault("_fmiss", {}); fk_ = (q["i"], q["key"])   # v59z139 futile targets
            if hit: fm_.pop(fk_, None)
            else:
                fm_[fk_] = fm_.get(fk_, 0) + 1
                if fm_[fk_] >= FUTILE_N:
                    fm_.pop(fk_, None); self.__dict__.setdefault("futile", {})[fk_] = now + FUTILE_S; self.ctx.inc("crew_tgt_futile")
                    self.ctx.log(f"VFUTILE bot{q['i']} {q['w']}: {FUTILE_N} rounds in a row did not hurt {ev['name']} (hp {ev.get('hp')}, crew {ev.get('crew') or '-'}) - dropped for {FUTILE_S:.0f} s")
        self.shotq = keep
    def tick(self, now):
        """once per loop: drop state of bots / vehicles gone, finish exits, advance ONE planning slice"""
        if self.naval is not None:   # v59c: ship posts (pull crews out of parked planes / attached landing craft)
            try:
                self.naval.posts_tick(now)
                for j, bj in self.ctx.bots.items():
                    if j in self.naval.pulled: self.naval.post_out(j, bj)
            except Exception as e_:
                self.ctx.inc("post_exc")
                if self.ctx.rn("post_exc") <= 3: self.ctx.log(f"POST exception {e_!r}")
        self.shot_check(now); self.drive_sum(now)   # v59z215
        if self.dmem is not None:   # s8t427
            try: self.dmem.tick(now)
            except Exception as ex: self.ctx.inc("drivemem_exc"); (self.ctx.log(f"DRIVEMEM exception {ex!r}") if self.ctx.stats["drivemem_exc"] <= 3 else None)
        try: self.at_tick(now)
        except Exception as ex: self.ctx.inc("crew_at_exc"); (self.ctx.log(f"ATSET exception {ex!r}") if self.ctx.stats["crew_at_exc"] <= 3 else None)
        try: self.escorts_tick(now)
        except Exception as ex: self.ctx.inc("crew_escort_exc"); (self.ctx.log(f"ESCORT exception {ex!r}") if self.ctx.stats["crew_escort_exc"] <= 3 else None)
        try: self.rclear_tick(now)   # s8t333
        except Exception as ex: self.ctx.inc("rclear_exc"); (self.ctx.log(f"RCLEAR exception (tick) {ex!r}") if self.ctx.stats["rclear_exc"] <= 3 else None)
        for i in [i for i in self.bs if (self.ctx.bots.get(i) or {}).get("veh") in (None, "0x00000000", "0")]:
            s = self.bs.pop(i); self.exit_req.pop(i, None); self.ctx.log(f"CREW bot{i} left the {s['role']} seat after {now - s['t0']:.0f} s")
        for r in [r for r in self.vs if r not in self.veh.v]: self.vs.pop(r)
        for i, (t_, want, vn, root) in list(self.seat_wait.items()):   # v53g: which seat the game gave (B 25 == root -> driver)
            b = self.ctx.bots.get(i) or {}; sv = b.get("veh"); age = time.time() - t_
            if sv not in (None, "0x00000000", "0"):
                try: drv = int(str(sv), 16) == int(str(root), 16)
                except ValueError: drv = False
                got = "driver" if drv else ("gunner" if b.get("gun") is not None else "passenger/other")
                self.seat_wait.pop(i); self.ctx.inc("boardseat_got_" + got.split("/")[0]); self.ctx.inc("boardseat_" + ("match" if got == want else "mismatch"))
                self.ctx.log(f"BOARDSEAT bot{i} SEATED {vn}: wanted {want}, game gave {got} (seat {sv}, root {root}, gun {'yes' if b.get('gun') is not None else 'no'}) {age:.1f} s after the reply")
                v_ = self.veh.v.get(root) if got.startswith("passenger") and want in ("driver", "gunner") else None
                if v_ is not None and self.role(v_) in ("apc", "jeep", "tank") and self.wrongseat.get((i, root), 0) < 2:   # v59z62e (USER s8t124: 'the second bot that
                    self.wrongseat[(i, root)] = self.wrongseat.get((i, root), 0) + 1                                    # enters should always be in either the driver or gunner
                    self.request_exit(i, f"wrong seat - passenger, wanted {want} (re-board)", now)                    # seat'): out again, re-board (2 tries per vehicle) [D]
            elif age > 3.0:
                self.seat_wait.pop(i); self.ctx.inc("boardseat_noseat"); self.ctx.log(f"BOARDSEAT bot{i} {vn}: 'entered' but no seat in its B row after 3 s (bseat {b.get('bseat')})")
    def plan_slice(self):
        """v59z179: ONE vehicle route search slice per loop - was the end of tick(); bf42brain runs it after the per-bot loop (REACTION FIRST)"""
        if self.vn:
            # v59z151 (rule at vnav DYN_EXTRA): the slice goes to the search that started first (was: the first vehicle in the dict - a vehicle
            # whose goal kept changing re-started its searches in front of the others; waits of 40-65 s [V FH log])
            js_ = [st for st in self.vs.values() if st.get("job")]
            if not js_: return
            t0_ = time.perf_counter(); n_ = 0
            while js_ and n_ < (PLANQ_MAX_JOBS if PLANQ_ON else 1):
                s_ = min(js_, key=lambda s_: s_.get("plan_t", 0.0)); self.plan_step(s_, 1500); n_ += 1   # [D] one slice per loop (ARCHITECTURE 0: loop budget)
                # s8t421 PLANQUEUE: a search that finished early leaves the rest of the slice time (PLANQ_SLICE_MS) to the next in the queue
                if s_.get("job") is not None or (time.perf_counter() - t0_) * 1000.0 >= PLANQ_SLICE_MS: break
                js_ = [st for st in self.vs.values() if st.get("job")]
            nq_ = len(js_) if js_ else 0
            if PLANQ_ON and nq_ >= PLANQ_LOG_N and time.time() - self.__dict__.get("_pq_log", 0.0) > PLANQ_LOG_S:
                self._pq_log = time.time(); s_ = min(js_, key=lambda s_: s_.get("plan_t", 0.0)); j_ = s_.get("job") or {}
                self.ctx.log(f"VQUEUE {nq_} vehicle route searches queued, longest wait {max(time.time() - q_.get('plan_t0', time.time()) for q_ in js_):.0f} s; "
                             f"first {s_.get('name')} {s_.get('plan_why')} {j_.get('n', 0)} expansions{' (smoothing)' if j_.get('sm') is not None else ''}")
    # ---------------------------------------------------------------- driving
    def vstate(self, v):
        st = self.vs.get(v["root"])
        if st is None: st = self.vs[v["root"]] = dict(name=v["name"], mode=None, path=None, job=None, goal=None, t_mode=time.time(), odo=0.0, last_xz=None,
                                                    stuck=None, back_until=0.0, unstick_n=0, halt_until=0.0, bound0=0.0, drop=0.0, spd=0.0, hd_prev=None)
        return st
    def cp_list(self):
        return {n: (c[0], c[1], c[2] if len(c) > 2 else 15.0) for n, c in (self.nav.cps.items() if self.nav is not None else [])}
    def objective(self, t, v, role, now):
        cps = self.cp_list(); own = self.cps.owner if self.cps is not None else {}
        if not cps: return None, None
        enemy_known = self.known_enemies(t, now)
        def enemies_near(c, r=80.0): return sum(1 for e in enemy_known if math.hypot(e[0] - c[0], e[1] - c[1]) < r)
        only_ = getattr(self.ctx, "cp_only", None) or {}   # v59z41: not the points only the other team can take (Iwo sandBase for the Japanese)
        foe = {n: c for n, c in cps.items() if own.get(n) != t and (self.capturable is None or n in self.capturable) and only_.get(n) in (None, 0, t)}
        if foe:
            st0_ = self.vs.get(v["root"]) or {}
            def unreach(k):   # v59z53f (USER s8t103: 'multiple Allied Jeeps sitting idle near the Airfield capture point after it was taken'. FACT [V s8t103 log]:
                # Willys bot17 / bot34 / bot59 at (1106,922) 'goal TopBASE (652,1420) path None, why halt' for 1-2 min each - the jeep rule picked the
                # Suribachi summit (fewest known enemies), no vehicle route exists, nothing remembered it): a point whose goal the planner found unreachable
                # in the last 3 x BADGOAL_S is skipped by every role, as the tank score already did [D]
                c = foe[k]; return any(math.hypot(q[0] - c[0], q[1] - c[1]) < 40.0 and now - q[2] < BADGOAL_S * 3 for q in st0_.get("badg") or [])
            if role != "tank" and len(foe) > 1 and any(not unreach(k) for k in foe):
                f2_ = {k: c for k, c in foe.items() if not unreach(k)}
                if len(f2_) < len(foe): self.ctx.inc("crew_obj_unreach_skip")
                foe = f2_
            if role == "jeep":
                # v59z109 JEEP = TAXI (USER 2026-11-15 'implement them all'. FACTS [V replay 2vbg7sjgfc]: 50 human jeep rides, median 29 s - a
                # lift to the next flag; [V log 20:50:11] 'VJEEP Willy target point Axis_Bunker ... 1226 m' - the old rule took the point with
                # the fewest known enemies farthest from them, the long flank): the driver's own squad task point when it is one to take, else
                # the nearest point to take, each known enemy within 80 m of it counting JEEP_DEF_PEN_M [D]
                cm_ = getattr(self.ctx, "cmd", None); dj_ = self.driver_of(v); tp_ = None
                if cm_ is not None and isinstance(dj_, int):
                    try: tp_ = cm_.task_for(dj_, now)
                    except Exception: tp_ = None
                if tp_ in foe: n = tp_; self.ctx.inc("crew_jeep_squad_point")
                else:
                    n = min(foe, key=lambda k: math.hypot(foe[k][0] - v["x"], foe[k][1] - v["z"]) + JEEP_DEF_PEN_M * enemies_near(foe[k])); self.ctx.inc("crew_jeep_near_point")
            elif role == "tank":   # v59z52 (USER s8t97: 'took the airfield unopposed and broke the stalemate'): distance + known defenders + unreachable
                st_ = self.vs.get(v["root"]) or {}
                def tsc(k):
                    c = foe[k]; bad = any(math.hypot(q[0] - c[0], q[1] - c[1]) < 40.0 and now - q[2] < BADGOAL_S * 3 for q in st_.get("badg") or [])
                    return math.hypot(c[0] - v["x"], c[1] - v["z"]) + TANK_DEF_PEN_M * enemies_near(c) + (TANK_UNREACH_PEN_M if bad else 0.0) - (TANK_MAIN_M if (getattr(self.ctx, "cmd_main", None) or {}).get(t) == k else 0.0)   # v59z214: the commander's main effort
                n = min(foe, key=tsc)
            else: n = min(foe, key=lambda k: math.hypot(foe[k][0] - v["x"], foe[k][1] - v["z"]))
            st = self.vs.get(v["root"])   # [D] hysteresis: keep the current objective while it is still not ours unless another is 30 % nearer
            if st is not None:
                o = st.get("obj")
                sc_ = tsc if role == "tank" else (lambda k: math.hypot(foe[k][0] - v["x"], foe[k][1] - v["z"]))   # v59z52: tanks compare their own score (sim: BigBASE <-> midbase flips)
                if o in foe and o != n and sc_(n) > 0.7 * sc_(o): n = o
                if role == "tank" and o in foe and o != n and now - st.get("obj_t", -1e9) < TANK_OBJ_KEEP_S: n = o; self.ctx.inc("crew_obj_keep")   # v59z53
                if n != o: st["obj_t"] = now
                st["obj"] = n
            return n, foe[n]
        mine = {n: c for n, c in cps.items() if own.get(n) == t and only_.get(n) in (None, 0, 3 - t)} or {n: c for n, c in cps.items() if own.get(n) == t}   # all ours: defend the one most threatened / nearest the enemy (v59z41: one the enemy can take)
        n = max(mine, key=lambda k: (enemies_near(mine[k], 150.0), -math.hypot(mine[k][0] - v["x"], mine[k][1] - v["z"]))) if mine else None
        # v59z118 (FACT [V sim Iwo 300 s with the new goal sources]: 20 GOALFLIP lines, all 'overwatch' - Chi-has sent between two of their own
        # points ~250 m apart, back within 2-23 s: the point to defend was re-chosen every tick by the count of known enemies within 150 m, with
        # no hysteresis (the attack branch above has one)): the defended point is kept DEF_OBJ_KEEP_S, and after that until another point
        # has DEF_OBJ_MORE more known enemies near it [D]
        st = self.vs.get(v["root"])
        if n is not None and st is not None:
            o = st.get("dobj")
            if o in mine and o != n and (now - st.get("dobj_t", -1e9) < DEF_OBJ_KEEP_S or enemies_near(mine[n], 150.0) < enemies_near(mine[o], 150.0) + DEF_OBJ_MORE):
                n = o; self.ctx.inc("crew_dobj_keep")
            if n != o: st["dobj_t"] = now
            st["dobj"] = n
        return n, (mine[n] if n else None)
    def drive(self, i, b, v, s, now):
        if self.naval is not None and (self.naval.is_ship(v) or (self.naval.sub is not None and self.naval.sub.is_sub(v))): return self.naval.drive(i, b, v, s, now)   # v59; v59z60 subs
        if self.role(v) in SHIP_ROLE.values(): self.ctl_drive(i, s, 0.0, 0.0, now); return   # v59b: a ship without the ship module: hold
        so_ = getattr(self, "solo", None)   # v59z180: a one-man crew on its way to the gun seat (brainlib/soloswap.py)
        if so_ is not None and i in so_.jobs:
            th_ = so_.stop_tick(i, v, now)   # braking first (phase 'stop'), then out of the seat
            if th_ is not None: self.ctl_drive(i, s, th_, 0.0, now); return
            so_.step(i, b, now); self.ctl_drive(i, s, 0.0, 0.0, now); return
        ctx = self.ctx; t = self.team(i); role = self.role(v) or "tank"; st = self.vstate(v); d = self.data(v); seats = self.seats(v)
        hull = b["hd"]; b["vhd"] = hull
        x, z = b.get("ox", v["x"]), b.get("oz", v["z"])
        if st["last_xz"] is not None:
            dt = max(1e-3, now - st["last_t"]); step = math.hypot(x - st["last_xz"][0], z - st["last_xz"][1])
            st["spd"] = 0.7 * st["spd"] + 0.3 * step / dt; st["odo"] += step
            if st["hd_prev"] is not None and dt > 0.02:
                hr_ = wrap(hull - st["hd_prev"]) / dt; self._learn_steer(st, v, hr_, now)
                st["hrate"] = 0.6 * st.get("hrate", 0.0) + 0.4 * max(-150.0, min(150.0, hr_))   # v59z114: smoothed hull turn rate (STEER_LEAD_S)
        st["last_xz"], st["last_t"], st["hd_prev"] = (x, z), now, hull
        tr_ = st.get("trail")   # v59z156: see came_from
        if tr_ is None or math.hypot(x - tr_[-1][0], z - tr_[-1][1]) > TRAIL_JUMP_M: st["trail"] = [(x, z, now)]
        elif math.hypot(x - tr_[-1][0], z - tr_[-1][1]) >= TRAIL_STEP_M: tr_.append((x, z, now)); del tr_[:-TRAIL_N]
        if self.amphibious(v): self.amph_vd(i, v, st, x, z, now)   # s8t331: ashore with a dry route ahead -> vdrive (every vd_on() of this tick)
        if role in ("tank", "td"):   # v59z57: bot tank drivers' moving share (humanrec HUMANTANK comparison)
            ctx.inc("tank_drv_ticks")
            if st["spd"] > 3.0: ctx.inc("tank_drv_moving")
        if self.vn:   # v54c: drive-throughs of learned cells (evidence against them next round)
            kc_ = self.vn.k(x, z)
            if kc_ != st.get("cell_k"):
                st["cell_k"] = kc_
                if kc_ in self.vn.prior or kc_ in self.vn.ev: self.vn.note_pass(kc_); ctx.inc("vlearn_pass")
        if now - s["tl"] > (2.0 if self.n_drv < 600 else 5.0) and self.n_drv < 2400:   # v54: own budget (s7t19: the shared 600 ran out at 2 min)
            self.n_drv += 1; s["tl"] = now
            ctx.log(f"VDRV bot{i} {v['name']} {role} mode {st['mode']} pos ({x:.1f},{z:.1f}) B-hd {hull:.0f} vehs-hd {hd_of(v['fx'], v['fz']):.0f} vehs-pos ({v['x']:.1f},{v['z']:.1f}) spd {st['spd']:.1f} hp {v.get('hp')} goal {st.get('goal')} path {len(st['path'] or []) if st.get('path') else st.get('job') and 'planning'} steer-sign {self._sign(v, 1)}/{self._sign(v, -1)} ctl {st.get('cmd_thr', 0.0):+.0f}/{st.get('cmd_steer', 0.0):+.2f} why {st.get('why')} gun {'yes' if b.get('gun') is not None else 'no'} src {st.get('gsrc')}" + (f" halt {st.get('halt_why')}" if st.get('halt_why') else ""))
        frac = self.veh.frac(v)
        # ---- gun (tank / TD driver seat carries the turret) ----
        tgt = None
        if seats and seats[0].get("weapons") and b.get("gun") is not None: tgt = self.turret(i, b, v, s, now, role); ctx.inc("crew_drv_gun")
        else:
            ctx.inc("crew_drv_nogun")
            if seats and seats[0].get("weapons") and now - s["t0"] > 3.0 and not s.get("treed") and ctx.stats.get("crew_tree", 0) < 6:
                s["treed"] = True; ctx.inc("crew_tree"); ctx.send(f"tree {i}")   # v53l (DLL v102j): dump the seat subtree - why no gun fields
        # ---- mission ----
        mode = st["mode"]
        pads_ = self.pads(t, now) if role in ("tank", "td") else []   # v59z65: usable repair pads (not stalled, not at an enemy-held point)
        if role in ("tank", "td", "apc") and frac is not None and frac <= SELFREP_FRAC and mode != "repair" and self.selfrep_ok(i, v, st, t, now, tgt):
            st["selfrep_halt"] = now
            if v["speed"] < 1.0:
                st["selfrep_t"] = now; self.selfrep[i] = dict(root=v["root"], t0=now, hp0=v.get("hp"), name=v["name"]); self.refused[v["root"]] = now
                ctx.inc("crew_selfrep_start"); self.request_exit(i, f"selfrepair {v['name']} health {frac:.2f}", now)
        # v59z174 (USER 22:58 quick test: 'the german tank turned away from my tank and let me kill it'. FACTS [V bf42brain.log]: SturmTiger bot43
        # 'CREWTGT ... PanzerIV armour 47 m SEEN' 22:56:18 -> 'VMODE SturmTiger None -> repair: health 0.32' 22:56:25, 'VPLAN ... repair: 24 points to
        # (1082,869)', 'GATE ... ey +153.49' (the casemate gun 153 deg off the tank) 22:56:26, dead 22:56:28; [V code] the repair goal comes before every
        # fight in the goal order): no repair run while an enemy tank / TD this crew SEES is within REPAIR_FIGHT_M (held REPAIR_FIGHT_HOLD_S after the
        # last sight) - turning away gives it a free shot at the rear; a repair run under way stops for it [D]
        if tgt is not None and tgt.get("armour") and tgt.get("seen") and not tgt.get("ship") and math.hypot(tgt["x"] - v["x"], tgt["z"] - v["z"]) <= REPAIR_FIGHT_M: st["arm_fight_t"] = now
        arm_hold_ = now - st.get("arm_fight_t", -1e9) < REPAIR_FIGHT_HOLD_S
        if arm_hold_ and mode == "repair": mode = self.set_mode(st, None, now, f"enemy armour seen within {REPAIR_FIGHT_M:.0f} m - fight it first"); ctx.inc("crew_repair_hold_armour")
        if arm_hold_ and role in ("tank", "td") and frac is not None and frac <= REPAIR_FRAC and pads_: ctx.inc("crew_repair_wait_armour")
        elif role in ("tank", "td") and frac is not None and frac <= REPAIR_FRAC and pads_ and mode != "repair": mode = self.set_mode(st, "repair", now, f"health {frac:.2f}")
        elif role in ("tank", "td") and frac is not None and frac <= REPAIR_TOPUP_FRAC and pads_ and mode != "repair" and not arm_hold_ and now - st.get("contact", -1e9) > 10.0 \
                and min(math.hypot(r_["pos"][0] - v["x"], r_["pos"][2] - v["z"]) for r_ in pads_) < REPAIR_TOPUP_M:   # v53w (USER: use the repair stations)
            mode = self.set_mode(st, "repair", now, f"top-up health {frac:.2f}, pad within {REPAIR_TOPUP_M:.0f} m, no contact 10 s"); ctx.inc("crew_repair_topup")
        if mode == "repair" and frac is not None and frac >= REPAIRED_FRAC: mode = self.set_mode(st, None, now, "repaired")
        if mode == "repair":
            # v59z65 (USER Tobruk test pic 1: 'this bot sat unresponsive on this hill for the entire match in the Panzer IV'). FACT [V Tobruk log VDRV bot4
            # 13:42:47-13:51:29]: mode repair (top-up 0.45; an engineer then repaired it to 0.85 < REPAIRED_FRAC 0.90) at (1748,647), goal (1750,646) 52 m from
            # the pad (1759,594) (moved off it - spread_goal, see below), path None, spd 0 for 9 min. bot7's PanzerIV (hp
            # 0.32): 'cap after 60001 expansions' to the same pad 42x, 'face' at (2033,585) for 9+ min. Now: no health gain and no 5 m of progress
            # toward the pad in REPAIR_STALL_S -> the pad is off for this team for REPAIR_BAD_S, repair mode ends [D]
            rp_ = self.repair_pad(st, pads_ or self.repair, v["x"], v["z"])   # s8t341 PADKEEP_ON: the run's pad, not whichever is nearest this tick
            dp_ = math.hypot(rp_["pos"][0] - v["x"], rp_["pos"][2] - v["z"]); hp_ = v.get("hp") or 0.0; w_ = st.get("rep_w")
            if w_ is None or w_["pad"] != tuple(rp_["pos"]) or hp_ > w_["hp"] + 0.5 or dp_ < w_["d"] - 5.0: st["rep_w"] = dict(pad=tuple(rp_["pos"]), hp=hp_, d=dp_, t=now)
            elif now - w_["t"] > REPAIR_STALL_S or not pads_:
                k_ = (round(rp_["pos"][0]), round(rp_["pos"][2])); self.__dict__.setdefault("_pad_bad", {})[(t, k_)] = now + REPAIR_BAD_S; st.pop("rep_w", None)
                ctx.inc("crew_repair_stalled"); ctx.log(f"REPAIRSTALL bot{i} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}) hp {hp_:.1f}: pad ({k_[0]},{k_[1]}) {dp_:.0f} m - no repair / no progress for {REPAIR_STALL_S:.0f} s -> pad off for team {t} {REPAIR_BAD_S:.0f} s, back to the fight")
                mode = self.set_mode(st, None, now, "repair stalled")
        else: st.pop("rep_w", None); st.pop("rpad", None)   # s8t341: a new repair run picks its pad afresh
        # v59z178 IDLE JEEP DRIVER (USER 2026-11-24: 'a few times, the R75 sat at cap points fully crewed doing nothing. If defending, there either
        # should not be a driver in the vehicle as he is unnecessary if the vehicle is sitting still with no intentions of moving, or the driver
        # should be driving the gunner around to defensive positions ... It's a wasted bot'. FACTS [V 23:47-00:08 log]: bot21 (driver) + bot48
        # (gunner) in the R75 at its spawn (948,777) by mimoyecques, spd 0 in 195 VDRV samples 23:48:25-23:59:48 - every route 'no path after 2
        # expansions' (VPLANDIAG: opened 12 cells); [V code] jeep_mission holds a jeep inside the radius of a point it reached until the point turns):
        # a jeep standing still with no route for JEEP_NOPATH_EXIT_S, or parked at a point we own for JEEP_IDLE_EXIT_S, with no known enemy within
        # JEEP_NEAR_M -> the driver gets out and fights on foot (a gunner stays on the gun); nobody re-boards it for JEEP_IDLE_REFUSE_S + 60 s [D]
        if role == "jeep" and st["spd"] < 1.0 and v["speed"] < 1.0 and i not in self.exit_req:
            np0_, ho0_ = st.get("nopath_t0"), st.get("hold_t0"); why_ = None
            if np0_ is not None and now - np0_ > JEEP_NOPATH_EXIT_S: why_ = f"no route out for {now - np0_:.0f} s"
            elif ho0_ is not None and now - ho0_ > JEEP_IDLE_EXIT_S: why_ = f"parked at our point {st.get('cp')} for {now - ho0_:.0f} s"
            if why_ is not None and self.jeep_threat_near(v, t, now, JEEP_NEAR_M) is None:
                self.refused[v["root"]] = now + JEEP_IDLE_REFUSE_S; st.pop("nopath_t0", None); st.pop("hold_t0", None); ctx.inc("crew_jeep_idle_exit")
                self.request_exit(i, f"jeep {v['name']} idle - {why_}: the driver gets out" + (" (the gunner stays on the gun)" if len(v.get("crew") or []) > 1 else ""), now)
        boarding = [j for j, p in ctx.plan.items() if p and p.get("state") == "BOARD" and p.get("root") == v["root"]]
        st["gsrc"] = None   # v59z118: the rule that gives this tick's goal (tank_mission names its own; else role:mode below)
        # v59z129 STOP-AND-GO (USER: 'Look at my LVT and Tank Gameplay ... model AI behavior accordingly'; asked for the speed fix. FACTS [V replay
        # 20261117-211903, positions at 10 Hz]: bot tanks DO reach 9.9 / 9.3 m/s median in stretches of 20-40 / 40+ s without stopping (p90 11.1 /
        # 10.7) - no speed cap (full throttle, the ctl hold is re-sent every tick) - but 478 of their 582 moving stretches lasted < 5 s (top speed 2.4
        # median); the player 79 % moving; stops: 'halt' 98 of 254 stopped VDRV samples, crew_wait_crew 5190 ticks, crew_fire_halt 114 x MAIN_HALT_S
        # 1.5 s): the crew wait holds only while a boarding teammate is within WAIT_CREW_NEAR_M of the vehicle [D]
        boarding = [j for j in boarding if math.hypot((ctx.bots.get(j) or {}).get("x", 1e9) - v["x"], (ctx.bots.get(j) or {}).get("z", 1e9) - v["z"]) <= WAIT_CREW_NEAR_M]
        duel_ = self.cas_duel(i, v, st, tgt, role, now); st["duel_t"] = now if duel_ else None   # v59z214
        if duel_ and st.get("mode") == "repair": duel_ = False; st["duel_t"] = None
        mouth_ = role in ("tank", "td", "apc", "jeep") and self.lane_mouth(v, st, x, z, now)   # v59z216: on a bridge / in a gap: no halt to shoot, no turning across it
        if duel_ and mouth_: duel_ = False; st["duel_t"] = None; ctx.inc("crew_lane_noduel")
        if not duel_ and role == "td" and st.get("cas_brg") is not None and st.get("cas_w0") != st["cas_brg"][1] and (tgt is None or not tgt.get("armour")):
            # v59z214: the duel's target is gone / out of sight -> keep the gun on that bearing for a while (a hit meanwhile ends it)
            cw_ = now - st["cas_brg"][1]; hp_w = v.get("hp") or 0.0
            if cw_ > CAS_WATCH_S or now < st.get("cas_off", 0.0) or hp_w < st.get("cas_whp", hp_w) - 0.5 or st.get("mode") == "repair": st["cas_w0"] = st["cas_brg"][1]; st.pop("cas_whp", None)
            else: st["cas_whp"] = hp_w; duel_ = "watch"
        if not duel_: st.pop("cas_turn", None)
        # s8t311 (FACT [V sim s311_n2 Hanomag bot8 22:38:05-22:38:36]: on its retreat it turned 190 deg round for a point it passed, halted there and fled again - the passing-point rule comes before the mission): a half-track under threat takes no passing point
        fl_ = role == "apc" and (self.apc_threat(v, t, now) is not None or bool(st.get("flee") and now < st["flee"][1]) or now - (st.get("flee_from") or (0.0, 0.0, -1e9))[2] < APC_FLEE_WAIT_S)
        if role == "apc" and PAX_FIRE_ON:   # s8t332: hull damage noted every tick (pax_under_fire); a loaded APC takes no passing point - its own mission unloads them
            self._hull_dmg(v, now)          # (FH Iwo: 'CAPOPP bot11 LVT4 passes sandBase' replaced apc_mission for the whole beach approach)
            if not fl_ and any(c != i and self.seat_role(c, ctx.bots.get(c) or {}, v) == "passenger" for c in self.crew_bots(v)):
                fl_ = "pax"; ctx.inc("crew_capopp_pax_skip")   # (fl_ only gates the capopp branch below)
        if APC_HITMOVE_ON and role == "apc" and not fl_ and not any(c != i for c in (v.get("crew") or [])) and not v.get("pcrew") and not self.veh_wet(v):   # s8t368 review APCHITMOVE: a lone driver under fire
            hm0_ = st.get("hitmove"); h0_ = self.hits.last_hit.get(i) if self.hits is not None else None   # takes no passing point - apc_mission's hit reaction runs
            if (hm0_ is not None and now <= hm0_["until"]) or now - (self._hull_dmg(v, now) if PAX_FIRE_ON else st.get("dmg_t", -1e9)) < APC_HIT_S or (h0_ and now - h0_[0] < 2.0):
                fl_ = "hit"; ctx.inc("crew_capopp_hit_skip")
        if fl_: st.pop("capopp", None)
        rc_ = self.rclear_goal(i, v, x, z, now) if (RCLEAR_ON and self.rclear) else None   # s8t333: driving an empty blocker off the way comes first
        mort_ = self.mort_want(v, st, role, now) if (MORT_ON and rc_ is None and fl_ is not True) else None   # s8t333: the mortar works -> the APC stands (its hull on the target); review [11]: 'pax' (men aboard) does not block it, a threat does
        if rc_ is not None: goal, halt = rc_; st["gsrc"] = "roadclear"; ctx.inc("crew_rclear_drive")
        elif mort_ is not None: goal, halt = None, True; st["gsrc"] = "mortar"; st["halt_why"] = "mortar"; ctx.inc("crew_mort_halt")
        elif boarding and now - st.get("t0", st.setdefault("t0", now)) < WAIT_CREW_S and v["speed"] < 1.0 and role != "apc" and duel_ is not True:
            ctx.inc("crew_wait_crew"); goal, halt = None, True; st["halt_why"] = "crew"   # v53c: let the teammates walking to the other seats get in
        elif now - st.get("selfrep_halt", -1e9) < 0.5: ctx.inc("crew_selfrep_halt"); goal, halt = None, True; st["halt_why"] = "selfrep"   # v59z109: stopping to repair
        elif role == "jeep" and self.jeep_dismount_tick(i, v, st, t, now): goal, halt = None, True; st["halt_why"] = "dismount"   # v59z133
        elif boarding and TRUCKRIDE_ON and not fl_ and duel_ is not True and self._board_wait(v, st, t, now, x, z, boarding): goal, halt = None, True; st["halt_why"] = "crew"; st["gsrc"] = "boardwait"   # s8t429
        elif duel_ == "watch": self.ctx.inc("crew_cas_watch"); goal, halt = None, True; st["gsrc"] = "watch"   # v59z214
        elif duel_: goal, halt = self.tank_mission(i, b, v, st, t, now, role, tgt); goal, halt = None, True; st["gsrc"] = "duel"   # v59z214: the mission's own back-offs (AT soldiers, packs) stay
        elif role in ("tank", "td", "apc", "jeep") and not fl_ and st.get("mode") not in ("repair", "unload") and (opp_ := self._cap_opp(i, v, st, t, now)) is not None: goal, halt = opp_   # v59z102
        elif role == "apc": goal, halt = self.apc_mission(i, b, v, st, t, now)
        elif role == "jeep": goal, halt = self.jeep_mission(i, b, v, st, t, now)
        elif role == "arty": goal, halt = self.arty_mission(i, b, v, st, t, now)
        else:
            goal, halt = self.tank_mission(i, b, v, st, t, now, role, tgt)
            if GOAL_COMMIT and role in ("tank", "td") and goal is not None: goal = self._goal_commit(st, goal, v, now, st.get("gsrc"))
        if st.get("gsrc") is None: st["gsrc"] = "capopp" if st.get("capopp") is not None else f"{role}:{st.get('mode')}"
        if GOAL_COMMIT and goal is not None and not halt and (role in ("apc", "jeep") or st["gsrc"] == "capopp"): goal = self._goal_commit_lt(st, goal, v, now, st["gsrc"])   # v59z216
        if so_ is not None and rc_ is None:   # v59z180 ONE-MAN CREW: alone, the better gun on another seat and something to shoot (artillery: at its battery) -> to the gun seat
            inp_ = role == "arty" and st.get("bat") is not None and math.hypot(st["bat"][0] - x, st["bat"][1] - z) < ARTY_INPOS_M
            wg_ = so_.want_gun(i, b, v, st, t, role, now, in_pos=inp_)
            if wg_ == "face": goal, halt = None, True; st["halt_why"] = "mortar face"; st["gsrc"] = "mortar"; ctx.inc("crew_mort_face")   # s8t333: the hull turns first (face block below)
            elif wg_: self.ctl_drive(i, s, 0.0, 0.0, now); return
        if goal is not None and not halt and rc_ is None and role in ("tank", "td", "apc") and math.hypot(goal[0] - v["x"], goal[1] - v["z"]) > 25.0 and st.get("mode") != "repair":   # not the short cover moves (<= 24 m rings); v59z65: never the repair pad (Tobruk FACT: pad (1759,594), the two repairing PanzerIVs' goals (1750,646) / (1794,626), ~50 m off it - spread_goal moves goals > 25 m away [U which vehicle it spread from]; bot4 parked there 9 min)
            goal = self.spread_goal(v, st, t, goal, now)   # v53u: intervals between vehicles
        if now < st.get("fire_halt", 0) and now >= st.get("back_until", 0):   # v53p: short halt for a main-gun shot
            if mouth_ and goal is not None: ctx.inc("crew_lane_nohalt")   # v59z216
            else: goal, halt = None, True; st["halt_why"] = "shot"
        elif halt and st.get("halt_why") not in ("crew", "selfrep"): st["halt_why"] = "mission:" + str(st.get("gsrc"))
        if not halt: st["halt_why"] = None
        # v59z153 TRUCKS FOLLOW THE TANKS OVER A CROSSING (rule at tank_mission 'TANKS LEAD THE CROSSING'): a jeep / APC whose route reaches a water
        # crossing within CROSS_HOLD_M stops there while an own tank is heading for the same crossing (seen within CROSS_COMING_S) and none has
        # been on it in the last CROSS_FOLLOW_S - then follows; at most CROSS_WAIT_MAX_S; no tank coming -> it goes as before [D]
        if role in ("jeep", "apc") and goal is not None and not halt and t in (1, 2):
            cx_ = self.crossing_ahead(st, x, z, now)
            if cx_ is not None and CROSS_NEAR_M <= cx_["d"] <= CROSS_HOLD_M + CROSS_BRAKE_T * max(st.get("spd", 0.0), 15.0 if st.get("cross_halt") else 0.0):   # (closer than CROSS_NEAR_M it goes on: a stop there blocks the lane's mouth; v59z154: + the braking distance - sim: an Opel at 10 m/s stopped IN the mouth)
                led_ = self._cross_seen("cross_tank", t, cx_["start"], CROSS_FOLLOW_S, now)
                coming_ = self._cross_seen("cross_coming", t, cx_["start"], CROSS_COMING_S, now)
                cw_ = st.get("cross_wait")
                if cw_ is None or math.hypot(cw_[0][0] - cx_["start"][0], cw_[0][1] - cx_["start"][1]) > 15.0: cw_ = st["cross_wait"] = (cx_["start"], now)
                if not coming_ and not led_ and st.get("cross_halt"):   # v59z154: it was waiting and its lead is gone -> it goes now (log once)
                    g_ = self._cross_gone(t, cx_["start"], cw_[1])
                    if g_ is not None and self.n_log < 600:
                        self.n_log += 1; ctx.inc("crew_cross_lead_gone")
                        ctx.log(f"CROSSGO {v['name']} at ({x:.0f},{z:.0f}): its lead {g_[0]} was {g_[1]} - no own tank comes to the crossing ({cx_['start'][0]:.0f},{cx_['start'][1]:.0f}), it goes after {now - cw_[1]:.0f} s")
                st["cross_halt"] = False
                # v59z215 (FACT [V Anzio 12:47:17-12:47:33 + 25 of 285 jeep samples 'halt cross']: jeeps stood 35 m before a canal bridge with no enemy anywhere near it): the wait is
                # for a crossing under threat - an enemy the team knows within CROSS_THREAT_M of either end (Fall Weiss: AT rifles 69-100 m from the stone bridge)
                if coming_ and not led_ and not any(math.hypot(e[0] - q_[0], e[1] - q_[1]) < CROSS_THREAT_M for e in self.known_enemies(t, now) for q_ in (cx_["start"], cx_["end"])): coming_ = False; ctx.inc("crew_cross_free")
                if coming_ and not led_ and (st.get("cross_off", 0.0) > now or self._holds_up(v, now)):   # s8t435: the tank it waits for may be the one it stands in front of
                    if st.get("cross_off", 0.0) <= now: st["cross_off"] = now + 40.0; ctx.inc("lanebook_cross_go")
                    coming_ = False; st["cross_halt"] = False
                if not led_ and coming_ and now - cw_[1] < CROSS_WAIT_MAX_S:
                    halt = True; goal = None; st["halt_why"] = "cross"; ctx.inc("crew_cross_wait"); st["cross_halt"] = True
                    if getattr(getattr(self, "vdrv", None), "lb", None) is not None: self.vdrv.lb.leave(v["root"], st.get("vd"))   # s8t435: the tank it waits for gets the bridge
                    if st.get("cross_wlog") != cw_[1] and self.n_log < 600:
                        st["cross_wlog"] = cw_[1]; self.n_log += 1
                        ctx.log(f"CROSSWAIT {v['name']} at ({x:.0f},{z:.0f}): water crossing ({cx_['start'][0]:.0f},{cx_['start'][1]:.0f}) {cx_['d']:.0f} m ahead - waits for an own tank to lead it")
                elif led_: ctx.inc("crew_cross_follow")
            else: st.pop("cross_wait", None); st["cross_halt"] = False
        # ---- route ----
        if goal is not None and not halt:
            # v59z151 LANE HOLD (USER 2026-11-21: 'A vehicle whose goal flips while it's on a bridge deck turns around there'. FACT [V sim
            # bridge_cross 06:23:34]: 7tpTwin on the stone bridge deck at (284.9,496.7), its goal (271.7,499.2) -> (738,514) behind it -> 'rev_turn',
            # 'VWATER ... wet 4.0 m ahead' x9, VSTUCK at (282,496.5), stood there to the end): inside a narrow lane a new goal more than LANE_TURN_DEG
            # off the hull waits while the route ahead still runs forward (at most LANE_HOLD_MAX_S) - the vehicle leaves the lane first [D]
            og_ = st.get("goal"); pt_ = st.get("path")
            if og_ is not None and pt_ and math.hypot(goal[0] - og_[0], goal[1] - og_[1]) > 12.0 and abs(wrap(hd_of(goal[0] - x, goal[1] - z) - hull)) > LANE_TURN_DEG \
                    and abs(wrap(hd_of(pt_[0][0] - x, pt_[0][1] - z) - hull)) <= LANE_TURN_DEG and now - st.get("stuck_t", -1e9) > LANE_STUCK_S and self.in_lane(x, z, hull):
                lt_ = st.setdefault("lane_hold_t0", now)
                if now - lt_ < LANE_HOLD_MAX_S:
                    goal = og_; ctx.inc("crew_lane_hold")
                    if now - lt_ < 0.05 and self.n_log < 600: self.n_log += 1; ctx.log(f"LANEHOLD {v['name']} at ({x:.0f},{z:.0f}) hd {hull:.0f}: in a narrow lane - the new goal behind it waits until it is out")
            else:
                st.pop("lane_hold_t0", None); lb_ = getattr(getattr(self, "vdrv", None), "lb", None)   # s8t435 (FACT [sim s435c 20:54:02]: an M163 unloaded on the Razorback bridge - no goal, no route left to hold - and turned round there for its next one: crosswise on it 100 s): out at the front first
                if lb_ is not None and st.get("wayout") is None and math.hypot(goal[0] - x, goal[1] - z) > 30.0 and abs(wrap(hd_of(goal[0] - x, goal[1] - z) - hull)) > LANE_TURN_DEG and now - st.get("stuck_t", -1e9) > LANE_STUCK_S \
                        and st.get("mode") not in ("return", "flee", "repair") and not any(q_ in str(st.get("gsrc")) for q_ in LANE_OUT_NOT):   # (one that falls back or takes cover does not drive on at the enemy first)
                    ex_ = lb_.ahead(x, z, hull); lo_ = st.get("lane_out")
                    if ex_ is not None:
                        if lo_ is None or now - lo_[1] > 10.0: lo_ = st["lane_out"] = [now, now, ex_]; ctx.inc("lanebook_out"); ctx.log(f"LANEOUT {v['name']} at ({x:.0f},{z:.0f}) hd {hull:.0f}: its new goal ({goal[0]:.0f},{goal[1]:.0f}) lies behind it - first out of the lane to ({ex_[0]:.0f},{ex_[1]:.0f})") if ctx.rn("lanebook_out") <= 60 else None
                        lo_[1] = now
                        if now - lo_[0] < LANE_HOLD_MAX_S: goal = lo_[2]
                    elif lo_ is not None and now - lo_[0] < LANE_HOLD_MAX_S and now - lo_[1] < 8.0 and math.hypot(lo_[2][0] - x, lo_[2][1] - z) > 5.0: goal = lo_[2]   # (clear of the end before it turns)
            # v59z121 (USER 2026-11-17: 'Tanks still seem slow to move cap point to cap point'. FACTS [V log 01:09-01:15]: 11 % of tank / APC /
            # arty VDRV samples stood still with the route 'planning'; 7tp bot57 stood 2.5 min at (240.9,733.7), 30 of 32 samples 'path planning',
            # its goal 560 m away moving between (782,574) / (786,586) / (?,595) as spread_goal re-spaced the vehicles - every move > 12 m started
            # a new search (finished searches: median 569, p90 12350, max 39926 expansions at 1500 per loop) that never ended): a far goal is
            # re-planned when it moved more than REPLAN_FRAC of the vehicle's distance to it (at least 12 m, as before) [D]
            dgo_ = math.hypot(goal[0] - v["x"], goal[1] - v["z"])
            if st.get("goal") is None or math.hypot(goal[0] - st["goal"][0], goal[1] - st["goal"][1]) > max(12.0, REPLAN_FRAC * dgo_) or (st.get("path") is None and st.get("job") is None and now - st.get("noplan", -1e9) > (BADPLAN_RETRY_S if self.goal_bad(st, goal, now) else 5.0) and now - st.get("path_done", -1e9) > 5.0):   # v59z66: a goal the planner just found unreachable (all retries) is re-planned every 20 s, not 5 (Tobruk: 'cap after 60001 expansions' 42x for one PanzerIV)   # v58r audit: a path that ends short of the goal (goal cell blocked -> cell centre) was re-planned EVERY tick (s7t40: 'Wespe flee' 264x, crew_plans 1821, ~5 ms extra_fn each)
                gh_ = st.setdefault("g_hist", [])   # v59z118 GOALFLIP: (goal, source, time it was left) of the last goals
                og_ = st.get("goal")
                if og_ is not None and math.hypot(goal[0] - og_[0], goal[1] - og_[1]) > 30.0:
                    bk_ = next((q for q in gh_ if now - q[2] < GOAL_FLIP_S and math.hypot(q[0][0] - goal[0], q[0][1] - goal[1]) < 15.0), None)
                    if bk_ is not None:
                        ctx.inc("crew_goal_flip")
                        if ctx.stats["crew_goal_flip"] <= GOAL_FLIP_LOG: ctx.log(f"GOALFLIP bot{i} {v.get('name')} at ({x:.0f},{z:.0f}): back to ({goal[0]:.0f},{goal[1]:.0f}) [{st.get('gsrc')}] {now - bk_[2]:.0f} s after leaving it [{bk_[1]}] for ({og_[0]:.0f},{og_[1]:.0f}) [{st.get('goal_src')}]")
                    gh_.append(((og_[0], og_[1]), st.get("goal_src"), now)); del gh_[:-4]
                self.plan(st, v, goal, t, role, now, st["mode"] or "go"); st["goal_src"] = st.get("gsrc")
        if st.get("pocket") is not None and not halt and goal is not None: self.pocket_back(i, v, st, x, z, hull, now)   # s8t432
        if self.mway is not None and goal is not None and not halt and st.get("path") and self.mway.tick(i, v, st, t, tgt, x, z, now): halt = True; st["halt_why"] = "mine"   # s8t432 MINEWAY: waits short of a mined stretch, engineers asked
        elif st.get("mw_pts") and self.mway is not None: self.mway.keep(v, now)
        steer, thr = 0.0, 0.0
        coast = False; vd_ = False   # v59z113; v59z215
        want_hd = st.get("face_hd")
        gwh_ = st.get("gun_want_hd") if now - st.get("gun_want_t", -1e9) < GUN_WANT_S else None   # v58r audit: only a fresh request (turret / arty gunner return early without clearing it)
        if role in ("tank", "td") and gwh_ is not None: want_hd = gwh_   # v56b: limited-traverse gun -> hull on the target
        if duel_ and (halt or goal is None): steer, thr = self.cas_turn(v, st, hull, x, z, now)   # v59z214
        elif halt or goal is None:
            # v53k: while firing at a seen target the hull still turns its front toward the most dangerous enemy ARMOUR when off by > FACE_ARMOUR_DEG
            face_ok = not (tgt is not None and tgt.get("seen")) or (st.get("face_armour") and abs(wrap(want_hd - hull)) > FACE_ARMOUR_DEG if want_hd is not None else False) \
                or (role in ("tank", "td") and gwh_ is not None)
            if role == "apc": want_hd = self.apc_front(v, st, t, now, x, z); face_ok = want_hd is not None   # v59z215 (USER pic 2: a half-track 'loitered with the rear of the vehicle facing the direction in which the enemies were coming')
            if MORT_ON and role == "apc":   # s8t333: the mortar's bearing (rear mount: the rear toward the enemy) over apc_front while the mortar works
                mf_ = st.get("mort_face"); hm_ = mf_[0] if (mf_ is not None and now - mf_[1] < 1.0) else (mort_[0] if mort_ is not None else None)
                if hm_ is not None: want_hd = hm_; face_ok = True; ctx.inc("crew_mort_face_hull"); st["mface_t"] = now   # s8t334: a mortar face (budget / tolerance below)
                elif mort_ is not None: want_hd = None; face_ok = False   # review [6]: target in the arc - the hull stands (apc_front would swing a rear mortar off it)
            if want_hd is not None and role in ("tank", "td", "arty", "apc") and face_ok:   # face a bearing (frontal armour / gun arc)
                e = wrap(want_hd - hull)                  # v53c: vehicles turn only while moving (s7t2) -> creep forward on full steer, FACE_MAX_S per bearing
                # v59z215 (USER 2026-11-30: 'pulling off roads to face random directions'. FACT [V sim Anzio s309_n1 13:46:18-13:46:26, the same rule in the game]: an
                # M11-39 halted for a shot at 9.3 m/s, 'face' put throttle + full steer on at that speed - it rolled 20 m off the road into the hill's
                # edge): a moving hull is braked first, then turned where it stands
                vf_ = v.get("vx", 0.0) * v.get("fx", 0.0) + v.get("vz", 0.0) * v.get("fz", 0.0); vf_ = vf_ if abs(vf_) < 1e-6 else math.copysign(min(abs(vf_), st["spd"] + 1.0), vf_)
                if st["spd"] > FACE_BRAKE_V and abs(vf_) > 0.5: thr = -1.0 if vf_ > 0 else 1.0; steer = 0.0; st["why"] = "face brake"; ctx.inc("crew_face_brake")
                elif abs(e) > (MORT_FACE_TOL_DEG if now - st.get("mface_t", -1e9) < 0.2 else 15.0):
                    fmax_ = MORT_FACE_MAX_S if now - st.get("mface_t", -1e9) < 0.2 else FACE_MAX_S   # s8t334 (soloswap MORT_ALIGN_PAD rule)
                    if st.get("face_for") is None or abs(wrap(st["face_for"] - want_hd)) > 30.0: st["face_for"], st["face_t0"] = want_hd, now
                    if now - st["face_t0"] < fmax_:
                        e_s = e if ((d.get("drive") or {}).get("type") == "c_ETCar" or role == "jeep") else e - st.get("hrate", 0.0) * STEER_LEAD_S   # v59z114: see follow() 'TURN LEAD'
                        fg_ = self.face_gear(v, st, e, x, z, hull, now)   # v59z216: the gear it has room to turn in
                        if fg_ == 0.0: ctx.inc("crew_face_noroom")
                        else: steer = max(-1.0, min(1.0, e_s / STEER_FULL_DEG)) * self._sign(v, 1 if fg_ > 0 else -1); thr = fg_; ctx.inc("crew_face_turn" if fg_ > 0 else "crew_face_rev")
                    elif now - st["face_t0"] > fmax_ + FACE_RETRY_S: st["face_t0"] = now; ctx.inc("crew_face_retry")   # v58: the budget ran out (s7t23: a Priest backed off a stuck in its first 6 s, then sat 49 deg off its targets for 2.5 min)
        else:
            steer, thr = self.follow(i, b, v, st, x, z, hull, role, now); followed = thr != 0.0
            # v59z113 STUCK BEHIND A SPEED PULSE (same USER note. FACT [V log]: bot57's SdKfz7Flak18 stood at (741.9-742.7, 263.2-263.4), 2.5 m
            # from the tree EU_asp2_m1 (740, 264), from 00:35:37 to past 00:37:26 with ONE VSTUCK line: its speed is taken from position steps,
            # the hull shook against the trunk, 'spd' read 2.6-6.1 m/s, follow() cut the throttle to hold its turn speed and a tick without
            # throttle cleared the stuck clock): a coasting pulse of follow() keeps the stuck clock running
            coast = thr == 0.0 and st.get("why") == "follow" and bool(st.get("path"))
            vd_ = self.vd_on(v) and bool(st.get("path"))   # v59z215: the route is driven by vdrive
            if vd_ and coast and self.vdrv.held(st): coast = False   # it waits (a vehicle in the way, the route's end): not stuck
            if followed or coast:
                s2_, t2_ = self.spawn_exit(v, st, x, z, hull, steer, thr, now)
                if st.get("sx"): steer, thr = s2_, t2_; followed = True; coast = False; st["why"] = "spawn exit"
        if halt or goal is None:
            followed = False; coast = False
            if not duel_:
                if thr == 0.0 and st["spd"] > HALT_BRAKE_V and role in ("tank", "td", "apc", "arty", "jeep"):   # v59z215: a halt is a stop, not 15-20 m of rolling on
                    vb_ = v.get("vx", 0.0) * v.get("fx", 0.0) + v.get("vz", 0.0) * v.get("fz", 0.0)
                    if abs(vb_) > 1.0: thr = -1.0 if vb_ > 0 else 1.0; ctx.inc("crew_halt_brake")
                st["why"] = "halt" if thr == 0.0 else st["why"] if thr != 0.0 and st.get("why") == "face brake" and steer == 0.0 else "face" if steer != 0.0 else "halt brake"
        if halt and ((role == "jeep" and st.get("mode") == "unload") or st.get("halt_why") == "cross") and v["speed"] > 2.0 and (v.get("vx", 0.0) * v.get("fx", 0.0) + v.get("vz", 0.0) * v.get("fz", 0.0)) > 0:   # v59z154: + the crossing wait (sim: an Opel rolled 21 m toward the bridge while 'waiting')
            thr = -1.0; steer = 0.0; st["why"] = "unload brake"; ctx.inc("crew_jeep_brake")   # v59z31: brake to a stop at the drop point
        chosen_ = False
        if self.gvw is not None:   # s8t429 PULLOFF
            try: self.gvw.watch(i, v, st, x, z, hull, now)
            except Exception as ex_: self.ctx.inc("gv_exc"); (self.ctx.log(f"GIVEWAY exception {ex_!r}") if self.ctx.stats["gv_exc"] <= 3 else None)
        if self.gvw is not None and st.get("gvw") is not None:   # s8t429 PULLOFF: aside, out of another one's way (or off a runway)
            followed = False; coast = False; chosen_ = True
            try: steer, thr = self.gvw.drive(i, v, st, x, z, hull, now)
            except Exception as ex_: st.pop("gvw", None); steer = thr = 0.0; self.ctx.inc("gv_exc"); (self.ctx.log(f"GIVEWAY exception {ex_!r}") if self.ctx.stats["gv_exc"] <= 3 else None)
        elif st.get("wayout") is not None:   # s8t427 ESCAPE: a chosen way out, driven along points
            chosen_ = self.gvw is not None
            followed = False; coast = False
            try: steer, thr = self.esc.drive(i, v, st, x, z, hull, now)
            except Exception as ex_: st.pop("wayout", None); steer = thr = 0.0; self.ctx.inc("esc_exc"); (self.ctx.log(f"ESCAPE exception {ex_!r}") if self.ctx.stats["esc_exc"] <= 3 else None)
        elif st.get("back_until", 0) > now:   # backing off (stuck / AT standoff); v53k: back_dir +1 = forward (stuck while reversing)
            thr = st.get("back_dir", -1.0); steer = st.get("back_steer", 0.0); st["why"] = "back"
            if thr < 0 and not st.get("back_force") and not self.clear_dir(x, z, hull, -1.0) and not self.came_from(st, x, z, hull, -1.0, now):   # v59z113: a forced back-off (stuck 3x at one place) goes whatever the map says
                # v59z102 (test 8 FACT [V]: crew_back_blocked 395 ticks, crew_at_standoff 349 - the AT stand-off backed bot11's Tiger against a mapped
                # obstacle, stopped it, and was ordered again 2 s later, for 40 s): a blocked way back ends the stand-off for STANDOFF_OFF_S -
                # the tank goes on with its mission (it moves; the turret keeps fighting)
                thr = 0.0; st["back_until"] = 0.0; st["standoff_off"] = now + STANDOFF_OFF_S; self.ctx.inc("crew_back_blocked")   # v53k: never into a mapped obstacle
        if thr != 0.0 and self.water_ahead(v, x, z, thr, steer):
            if abs(steer) > TURN_STEER and not self.water_ahead(v, x, z, thr, 0.0, quiet=True): steer = 0.0; st["why"] = "water_straight"; ctx.inc("crew_water_straight")   # v58p: the turn sweeps the hull over water, straight on is dry -> straight until the turn is clear
            else:
                sg_w = 1.0 if thr > 0 else -1.0
                thr = 0.0; steer = 0.0; st["why"] = "water"; st["back_until"] = 0.0; st["face_t0"] = now - (MORT_FACE_MAX_S if now - st.get("mface_t", -1e9) < 0.2 else FACE_MAX_S)   # v58d; s8t334 review: a mortar face's own budget
                self.water_hold(i, v, st, x, z, hull, sg_w, now)
        thr_in_ = thr   # v59z150: the throttle the route asked for (before brakes / vehicle avoidance)
        self.friendly_brake(i, b, v, st, x, z, hull, t, thr)
        if st.get("brake"): thr = 0.0
        if chosen_: pass   # s8t429: these moves were searched round the other hulls - vehicle_avoid turned or stopped them
        elif vd_ and (followed or coast or st.get("why") == "follow") and st.get("back_until", 0) <= now and not st.get("sx"): pass   # v59z215: its arcs go round other vehicles / its jam rule waits or backs off
        else: thr, steer = self.vehicle_avoid(v, st, x, z, hull, thr, steer, now)   # v53z: other vehicles in the way
        thr, steer = self.mine_ahead(i, v, st, x, z, hull, thr, steer, t, now)   # v59z63: own / known mines in the way
        if vd_: self.vdrv.feel(i, v, st, x, z, hull, now)   # v59z215
        elif followed and thr > 0.0 and role in ("tank", "td", "apc", "jeep", "arty"): thr, steer = self.feel_ahead(i, v, st, x, z, hull, thr, steer, now)   # v59z181: objects ahead
        if not vd_ and followed and thr != 0.0 and abs(steer) >= PIVOT_STEER and (v.get("speed") or 0.0) < PIVOT_SPD and role in ("tank", "td", "apc", "jeep", "arty"):
            thr, steer = self.pivot_guard(i, v, st, x, z, hull, thr, steer, now)   # v59z188: a slow hard turn with the map blocked in front -> back off first
        if VCLEAR_ON: thr, steer = self.edge_guard(i, v, st, x, z, hull, thr, steer, now)   # v59z216
        # v54 (s7t19: 34 of 83 VSTUCK on open tank map - waiting behind another vehicle / braking for own soldiers counted as 'stuck' because the
        # check ran inside follow() on the INTENDED throttle; each one backed off, spun the hull and blocked a road cell team-wide): stuck check
        # on the throttle actually sent; a hold by vehicle_avoid / friendly_brake is not stuck
        # v59z150 (USER 2026-11-21 FH Fall Weiss pics 1 / 2: a Panzer II and the SdKfz 251 'stuck on this portion of the road'. FACTS [V log]: the
        # Hanomag's driver left it at (374.7,398.2) after 'vehicle stuck 6x' (00:54:14); Panzer II bot4 stood 5.5 m behind it at (377.5,403.0)
        # 'why vavoid' spd 0.0 from 00:53:40 to the end (00:58:42), throttle 0, its goals flipping cover / seek / cmd every ~5 s: vehicle_avoid
        # held it (blocker dead ahead inside VEH_STOP_M), each back-off was refused (clear_dir: the 1 m map blocked 7 m behind), and a hold never
        # counts as stuck (v54), so the stuck escalation - longer and forced back-offs, re-plan - never ran): a hold behind a vehicle that will not
        # move by itself (empty, or not brain-driven and standing) longer than VEH_HOLD_STUCK_S goes to the stuck check on the asked throttle [D]
        vh_ = st.get("vhold")
        if followed and thr == 0.0 and not st.get("brake") and vh_ is not None and now - vh_[1] > VEH_HOLD_STUCK_S and thr_in_ != 0.0:
            ctx.inc("crew_vhold_stuck"); st["why"] = "vhold"; self.stuck_check(i, v, st, x, z, hull, thr_in_, now)
        elif followed and thr == 0.0: st["stuck"] = None; ctx.inc("crew_stuck_held"); st["why"] = "brake" if st.get("brake") else "vavoid"
        elif st.get("sx"): st["stuck"] = None   # v59z113: the spawn exit has its own 'no progress' rule
        elif followed: self.stuck_check(i, v, st, x, z, hull, thr, now)
        elif coast and not st.get("brake"): ctx.inc("crew_stuck_coast"); self.stuck_check(i, v, st, x, z, hull, 1.0, now)   # v59z113: see 'STUCK BEHIND A SPEED PULSE'
        else: st["stuck"] = None
        if st.get("stuck_nl", 0) >= STUCK_ABANDON_N and st.get("stuck_xz") and math.hypot(x - st["stuck_xz"][0], z - st["stuck_xz"][1]) < 8.0 and not (tgt is not None and tgt.get("seen")) \
                and not (self.rclear_by(v) and not ctx.inc("crew_stuck_abandon_rclear")) \
                and not (self.data(v).get("amphibious") and self.veh_wet(v) and st.get("stuck_nl", 0) < STUCK_ABANDON_WET_N and not ctx.inc("crew_stuck_abandon_wet")):   # s8t423 WETCAP: at most STUCK_ABANDON_WET_N   # s8t333: a man is on his way to move the empty vehicle in front; s8t422: an amphibious one in the water keeps trying (the M113 crew bailed into the river under the woodbrdg_m1 bridge [V 14:56 round]) - as the 6x rule
            # v59z113 (rule at STUCK_FORCE_N): stuck for good - the crew walks
            st["stuck_nl"] = 0; self.refused[v["root"]] = now + STUCK_REFUSE_S - 60.0; ctx.inc("crew_stuck_abandon")
            ctx.__dict__.setdefault("spawn_job_bad", {})[v["root"]] = now   # no spawn job on it either (spawnsel JOB_BAD_S)
            ctx.log(f"VABANDON {v.get('name')} at ({x:.1f},{z:.1f}): {STUCK_ABANDON_N} stuck events in a row at one place - crew {self.crew_bots(v)} gets out, no boarding for {STUCK_REFUSE_S:.0f} s")
            for c_ in self.crew_bots(v): self.request_exit(c_, "stuck vehicle left", now)
        if st.get("path") and not halt and goal is not None:   # v59z215 DRIVESUM
            q_ = self.__dict__.setdefault("_dsum", {}).setdefault(v.get("name"), [0.0, 0.0, 0.0, 0.0, 0]); dtq_ = min(0.2, max(0.0, now - st.get("dsum_t", now))); st["dsum_t"] = now
            q_[0] += dtq_; q_[1] += dtq_ * st["spd"]; q_[2] += dtq_ if st["spd"] < 1.0 else 0.0; q_[3] += dtq_ if abs(steer) > 0.9 else 0.0
        else: st["dsum_t"] = now
        st["cmd_steer"], st["cmd_thr"] = steer, thr   # what the slots get this tick (the next tick learns the steer sign from the heading change)
        ck_ = (0 if abs(steer) < 0.05 else 1 if steer > 0 else -1, 0 if thr == 0 else 1 if thr > 0 else -1)
        if ck_ != st.get("cmd_key"): st["cmd_key"], st["cmd_since"] = ck_, now   # v53h: how long this steer / gear direction has been held
        if now - s.get("probe_t", 0) > 1.0: s["probe_t"] = now; self.ctx.send(f"vprobe {i}")   # v53b (DLL v102i): input slots + vehicle rigid bodies
        if self.vwake_on and (thr != 0.0 or abs(steer) > 0.05) and now - s.get("wake_t", 0) > 0.25: s["wake_t"] = now; self.ctx.send(f"vwake {i}"); self.ctx.inc("crew_vwake")
        self.ctl_drive(i, s, thr, steer, now)
    def drive_sum(self, now):
        """v59z215 DRIVESUM: per vehicle name - driven minutes with a route, mean speed, share below 1 m/s, stucks / loops per minute (every DRIVESUM_S)"""
        if self.vn and now - self.__dict__.get("_road_t", 0.0) >= 1.0:   # s8t426 ROADS: once a second - the share of driving (a route, 2+ m/s) done on roads
            self._road_t = now
            if self.vn.road is not None:
                for r_, s_ in self.vs.items():
                    v_ = self.veh.v.get(r_)
                    if v_ is None or not s_.get("path") or (v_.get("speed") or 0.0) < 2.0 or v_.get("x") is None: continue
                    self.ctx.inc("crew_road_on" if self.vn.on_road(v_["x"], v_["z"]) else "crew_road_off")
            elif self.roads_path and time.time() - self.roads_t > 20.0: self.roads_t = time.time(); self.load_roads("during the round")
        d_ = self.__dict__.get("_dsum") or {}
        if not d_ or now - self.__dict__.get("_dsum_t", now) < DRIVESUM_S:
            self.__dict__.setdefault("_dsum_t", now); return
        self._dsum_t = now
        self.ctx.log("DRIVESUM " + " | ".join(f"{n} {q[0] / 60.0:.1f} min {q[1] / max(0.1, q[0]):.1f} m/s, below 1 m/s {100.0 * q[2] / max(0.1, q[0]):.0f} %, full lock {100.0 * q[3] / max(0.1, q[0]):.0f} %, stuck {q[4]}" for n, q in sorted(d_.items()) if q[0] > 20.0))
    def set_mode(self, st, mode, now, why):
        if st["mode"] != mode:
            if self.n_log < 600: self.n_log += 1; self.ctx.log(f"VMODE {st['name']} {st['mode']} -> {mode}: {why}")
            self.ctx.inc(f"vmode_{mode}"); st["mode"] = mode; st["t_mode"] = now; st["goal"] = None; st["path"] = None; st["job"] = None
        return mode
    def spawn_exit(self, v, st, x, z, hull, steer, thr, now):
        """v59z113 (rule at SPAWN_EXIT_M) -> (steer, throttle); st['sx'] is the running exit, st['sx_done'] = decided for this vehicle"""
        sx = st.get("sx")
        if sx is None:
            if st.get("sx_done"): return steer, thr
            st["sx_done"] = True
            sp = min((s for s in self.spawns), key=lambda s: math.hypot(s["pos"][0] - x, s["pos"][2] - z), default=None)
            if sp is None or sp.get("yaw") is None or math.hypot(sp["pos"][0] - x, sp["pos"][2] - z) > SPAWN_EXIT_AT_M or st["odo"] > 3.0: return steer, thr
            if abs(wrap(float(sp["yaw"]) - hull)) > SPAWN_EXIT_DEG: return steer, thr
            # v59z129 (USER Hellendoorn: 'the motorcycle at the Axis base spawn (345,471) has no route out - fix this'. FACTS [V replay 20261117-211903
            # + vnav.bin]: the route out exists - 'VPLAN R75 flank: ok after 5321 expansions ... first [(354, 450), ...]' 1 s after two plans that
            # counted the parked vehicles as walls; the R75 then drove the spawner's axis east 10 m, swung wide in the 115 deg turn to its first
            # point into the map's blocked fringe (367,459) and every stuck back-off (reverse) took it further east - stuck 8x at (360-384, 455-457);
            # R75 / Schwimmwagen samples inside blocked 1 m cells there 320 / 335 in that round (t5 283 / 274, t6 314 / 268). The spawns stand on
            # open 1 m map with a clear first leg (line_wide): the axis exit is for a spawner INSIDE something the map blocks (the FH net): on open
            # map ground with a clear first route leg (or open ground all round when no route is planned yet) the vehicle takes its route at once [D]
            if self.vn is not None and self.vn.fine_open(x, z):
                pth_ = st.get("path")
                q_ = next((q for q in (pth_ or []) if math.hypot(q[0] - x, q[1] - z) > 3.0), None)   # the first route point beyond the start
                clear_ = self.vn.line_wide((x, z), q_) if q_ is not None else all(self.vn.fine_open(x + 2.5 * math.sin(math.radians(a_)), z + 2.5 * math.cos(math.radians(a_))) for a_ in range(0, 360, 45))
                if clear_:
                    self.ctx.inc("crew_spawn_exit_skip")
                    if self.n_log < 600: self.n_log += 1; self.ctx.log(f"VEXIT {v.get('name')} at its spawner ({x:.1f},{z:.1f}) hd {hull:.0f}: open map ground and a clear first leg - no straight-out exit")
                    return steer, thr
            sx = st["sx"] = dict(x0=x, z0=z, hd=hull, t0=now, dir=1.0, tt=now, d0=0.0)
            self.ctx.inc("crew_spawn_exit")
            if self.n_log < 600: self.n_log += 1; self.ctx.log(f"VEXIT {v.get('name')} at its spawner ({x:.1f},{z:.1f}) hd {hull:.0f}: straight out {SPAWN_EXIT_M:.0f} m before the route")
        d = math.hypot(x - sx["x0"], z - sx["z0"])
        if d >= SPAWN_EXIT_M or now - sx["t0"] > SPAWN_EXIT_S:
            st["sx"] = None; self.ctx.inc("crew_spawn_exit_done" if d >= SPAWN_EXIT_M else "crew_spawn_exit_timeout")
            if d < SPAWN_EXIT_M and self.n_log < 600: self.n_log += 1; self.ctx.log(f"VEXIT {v.get('name')} gave up after {now - sx['t0']:.0f} s, {d:.1f} m from its spawner")
            return steer, thr
        if now - sx["tt"] >= SPAWN_EXIT_TRY_S:
            if d - sx["d0"] < 1.0:   # no progress this way
                if sx["dir"] > 0: sx["dir"] = -1.0; self.ctx.inc("crew_spawn_exit_rev")
                else: st["sx"] = None; self.ctx.inc("crew_spawn_exit_blocked"); return steer, thr
            sx["tt"] = now; sx["d0"] = d
        e = wrap(sx["hd"] - hull)   # hold the spawner's axis
        return max(-1.0, min(1.0, e / STEER_FULL_DEG)) * self._sign(v, 1 if sx["dir"] > 0 else -1), sx["dir"]
    def vd_on(self, v):
        """v59z215: brainlib/vdrive.py drives this vehicle's route (not an amphibious one: its routes run over water, which the 1 m map blocks - the old driver);
        s8t331: an amphibious one while amph_vd says it is ashore with a dry route ahead (st['vd_land'])"""
        if getattr(self, "vdrv", None) is None or self.vn is None: return False
        if not self.amphibious(v): return True
        return AMPH_VD_ON and bool((self.vs.get(v.get("root")) or {}).get("vd_land"))
    def amph_vd(self, i, v, st, x, z, now):
        """s8t331 (facts and rule at AMPH_VD_ON) -> st['vd_land']: vdrive drives this amphibious vehicle's route now. On: hull not afloat, its cell open on the
        1 m map without a slope into water, the route dry for AMPH_VD_ON_M; off: afloat or the route wet within AMPH_VD_OFF_M; without a route it stays as it is"""
        on_ = bool(st.get("vd_land")); pth = st.get("path"); why_ = None
        if not AMPH_VD_ON or getattr(self, "vdrv", None) is None or self.vn is None: new_ = False
        elif self.veh_wet(v): new_ = False; why_ = "afloat"
        elif not pth: new_ = on_
        else:
            w_ = self._route_wet(x, z, pth, AMPH_VD_OFF_M if on_ else AMPH_VD_ON_M)
            if w_ is not None: new_ = False; why_ = f"water or a bank only amphibious routes use, {w_:.0f} m ahead on its route"
            elif not on_ and not self._vd_spot(x, z): new_ = False; self.ctx.inc("crew_amph_vd_spot")
            else: new_ = True; why_ = f"ashore, its route dry for {AMPH_VD_ON_M:.0f} m"
        if new_ != on_:
            st["vd_land"] = new_; st.pop("vd", None); self.ctx.inc("crew_amph_vd_" + ("on" if new_ else "off"))
            if self.ctx.stats.get("crew_amph_vd_log", 0) < AMPH_VD_LOG_N:
                self.ctx.inc("crew_amph_vd_log"); self.ctx.log(f"AMPHVD bot{i} {v.get('name')} at ({x:.0f},{z:.0f}): " + ("vdrive drives" if new_ else "old driver") + f" ({why_})")
        if new_: self.ctx.inc("crew_amph_vd_ticks")
        return new_
    def _route_wet(self, x, z, pth, L):
        """s8t331: distance along the route from (x, z) to its first sample (every AMPH_VD_STEP_M, up to L m) that is wet on the walking map or ground only an
        amphibious plan may use - a coarse cell the vehicle map blocks that is a water / bank cell (vnav.start opens those for amphibious routes; vdrive's 1 m map
        blocks them - review s8t331), None when the route is dry vdrive ground that far; 0.0 when there is no wet test (no walking map: the old driver keeps it)"""
        nv, vn = self.nav, self.vn
        if nv is None or not hasattr(nv, "is_wet"): return 0.0
        gr_ = getattr(vn, "grid", None); bk_ = getattr(vn, "bank", None); wc_ = getattr(vn, "wetc", None)
        from . import vnav as _vnm424
        ub_ = getattr(vn, "ubr", None) if (_vnm424.BRIDGEEND_ON and gr_ is not None) else None   # s8t424 BRIDGEEND: amphibious routes reach a bridge's cells only over its ends = the deck
        acc = 0.0; ax, az = x, z
        for p in pth:
            seg = math.hypot(p[0] - ax, p[1] - az); n = max(1, int(math.ceil(seg / AMPH_VD_STEP_M)))
            for k in range(1, n + 1):
                f = k / n; d_ = acc + seg * f
                if d_ > L + AMPH_VD_STEP_M: return None   # review s8t331: only the first L m count (a 300 m single-leg route)
                qx, qz = ax + (p[0] - ax) * f, az + (p[1] - az) * f
                if ub_ is not None:
                    kd_ = vn.k(qx, qz)
                    if kd_ is not None and kd_ in ub_ and not gr_[kd_]: self.ctx.inc("crew_amph_deck"); continue   # the deck over the river: vdrive drives it like a tank
                if nv.is_wet(qx, qz): return d_
                if gr_ is not None:
                    kq = vn.k(qx, qz)
                    if kq is not None and gr_[kq] and ((bk_ is not None and bk_[kq]) or (wc_ is not None and wc_[kq])): return d_
            acc += seg; ax, az = p[0], p[1]
            if acc >= L: break
        return None
    def _vd_spot(self, x, z):
        """s8t331: the hull's own 1 m cell is open and not on a slope into water (vdrive's arcs start from it)"""
        vn = self.vn
        try:
            if not vn.fine_open(x, z): return False
            if getattr(vn, "slip1", None) is not None:
                b = int(z - vn.z0) * vn.fw + int(x - vn.x0)
                if (vn.slip1[b >> 3] >> (b & 7)) & 1: return False
            return True
        except Exception: return False
    def follow(self, i, b, v, st, x, z, hull, role, now):
        pth = st.get("path")
        if not pth:
            if pth is not None: st["path"] = None; st["path_done"] = now   # s8t311: an empty route is a finished one (it was never planned again)
            return 0.0, 0.0
        # v59z139 NARROW PASSAGES (USER FH Fall Weiss: 'tanks sitting on the bank of the rivers'. FACTS [V Tank0Level0Map.raw]: the stone bridge
        # at (294,482) is a 7 m open lane on the game's own vehicle map (the vehicle width is already in it), the route's 4 m cell points zig-zag
        # inside it; [V earlier FH logs v59z121] 'VSTUCK 7tp at (276-278, 494-498)' = 5 m west of the lane at the bridge's west end; [V sim]
        # 7tp / 7tpTwin stuck 10x at (283.6,512) / (286.9,514), the lane's east edge where it narrows): where the 1 m map is open less than
        # NARROW_W m across the route at the next point, that point moves to the middle of the open span, path points count as reached only
        # within NARROW_ARRIVE_M, the look-ahead is NARROW_LOOK_M and the speed at most NARROW_SPD [D]
        narrow_ = False; nq_ = None
        np_ = st.get("narrow_c")
        if np_ is not None and np_[0] == id(pth) and now - np_[1] < 0.25 and self.vd_on(v): narrow_ = bool(st.get("narrow"))   # v59z215: looked at 4 times a second is enough for vdrive (its own lane width decides)
        elif self.vn is not None and pth:
            st["narrow_c"] = (id(pth), now); st["nspan"] = 99.0
            for q_ in range(min(NARROW_AHEAD_N, len(pth))):   # the next points within NARROW_SEEK_M: slow and precise BEFORE the lane, centre the first one
                p0_ = pth[q_]; pn_ = pth[q_ + 1] if len(pth) > q_ + 1 else None
                if math.hypot(p0_[0] - x, p0_[1] - z) > NARROW_SEEK_M: break
                dx_, dz_ = ((pn_[0] - p0_[0], pn_[1] - p0_[1]) if pn_ is not None else (p0_[0] - x, p0_[1] - z)); L_ = math.hypot(dx_, dz_)
                if L_ < 1e-3: continue
                nx_, nz_ = -dz_ / L_, dx_ / L_; l_, r_ = self.vn.span(p0_[0], p0_[1], nx_, nz_, NARROW_W)
                if 0.0 < l_ + r_ < NARROW_W:
                    narrow_ = True; sh_ = (l_ - r_) / 2.0; nq_ = q_ if nq_ is None else nq_; st["nspan"] = min(st["nspan"], l_ + r_)
                    if abs(sh_) > 0.4: pth[q_] = (p0_[0] + nx_ * sh_, p0_[1] + nz_ * sh_); self.ctx.inc("crew_narrow_centre")
            if narrow_: self.ctx.inc("crew_narrow")
            # v59z150 LANE ENTRY (USER 2026-11-21 FH Fall Weiss: 'No Axis vehicles crossed the bridge, they all stalled beforehand', pic 4 'flipped opel
            # attempting to cross the bridge'. FACTS [V log + the PC's vnav.bin 1 m map]: no Axis vehicle reached the west bank; 30 VSTUCK within 15 m
            # of the stone bridge's east mouth (306,458), where the 6-7 m deck lane runs at -30 deg between walls; Opel bot0 came north along x 313-314
            # (hd -3..+8), passed 7 m east of the mouth point, turned hard left into the east wall at (313.5,464.6) hd -50..-55, stuck 3x, burned
            # (4 % health) - the flipped Opel of pic 4; Opel bot2 came from the south-west field at hd +31..+39 and ended in the same wall at
            # (309.4,463.6); Opels / Panzer IIs from the south-east (hd -48..-58 against the lane's -30) stuck on its west wall (300-303, 456-461).
            # Each had to turn 25-70 deg AT the mouth point): when the approach to the first narrow point is more than LANE_ALIGN_DEG off the lane's
            # own direction or the vehicle is more than OWN_HALF_W off the lane's axis, a point LANE_LEAD_M before the mouth on the lane's axis is put in front of it (once per mouth; only where the 1 m map
            # is open a hull's width around it and on the way there) - the vehicle turns in the open and enters straight [D]
            if nq_ is not None and len(pth) > nq_ + 1:
                m_ = pth[nq_]; n_ = pth[nq_ + 1]; ux_, uz_ = n_[0] - m_[0], n_[1] - m_[1]; Lu_ = math.hypot(ux_, uz_)
                dm_ = math.hypot(m_[0] - x, m_[1] - z); mk_ = (round(m_[0] / 4.0), round(m_[1] / 4.0))
                if Lu_ > 1e-3 and dm_ > LANE_LEAD_M + NARROW_ARRIVE_M and st.get("lane_al") != mk_:
                    ux_, uz_ = ux_ / Lu_, uz_ / Lu_
                    lv_, rv_ = self.vn.span(x, z, -uz_, ux_, NARROW_W)
                    if 0.0 < lv_ + rv_ < NARROW_W: ux_ = None   # already inside a lane: no line-up point (only an approach from open ground)
                if Lu_ > 1e-3 and dm_ > LANE_LEAD_M + NARROW_ARRIVE_M and st.get("lane_al") != mk_ and ux_ is not None:
                    lat_ = abs((x - m_[0]) * uz_ - (z - m_[1]) * ux_)   # off the lane's axis (m)
                    if abs(wrap(hd_of(m_[0] - x, m_[1] - z) - hd_of(ux_, uz_))) > LANE_ALIGN_DEG or lat_ > OWN_HALF_W:
                        a_ = (m_[0] - ux_ * LANE_LEAD_M, m_[1] - uz_ * LANE_LEAD_M)
                        la_, ra_ = self.vn.span(a_[0], a_[1], -uz_, ux_, 4.0)
                        da_ = math.hypot(a_[0] - x, a_[1] - z); s3_ = min(3.0, 0.5 * da_) / (da_ or 1.0); p3_ = (x + (a_[0] - x) * s3_, z + (a_[1] - z) * s3_)   # v59z153: the corridor from 3 m out (the hull's own cell can read blocked beside a wall)
                        if la_ >= OWN_HALF_W and ra_ >= OWN_HALF_W and da_ < dm_ and self.vn.line_wide(p3_, a_, OWN_HALF_W) and self.vn.line_wide(a_, m_, OWN_HALF_W):
                            pth.insert(nq_, a_); st["lane_al"] = mk_; self.ctx.inc("crew_lane_align")
                            if self.n_log < 600: self.n_log += 1; self.ctx.log(f"LANEALIGN {v.get('name')} at ({x:.0f},{z:.0f}): lane mouth ({m_[0]:.0f},{m_[1]:.0f}) dir {hd_of(ux_, uz_):.0f}, approach {hd_of(m_[0] - x, m_[1] - z):.0f} -> line up at ({a_[0]:.0f},{a_[1]:.0f})")
                        else: self.ctx.inc("crew_lane_align_blocked")
        st["narrow"] = narrow_
        if self.vd_on(v):
            try: return self.vdrv.drive(i, b, v, st, x, z, hull, role, now)
            except Exception as e_:   # the old driver below takes this tick
                self.ctx.inc("vdrive_exc")
                if self.ctx.stats["vdrive_exc"] <= 5:
                    import traceback; self.ctx.log(f"VDRIVE exception {e_!r} {v.get('name')} at ({x:.0f},{z:.0f}): " + " | ".join(traceback.format_exc().strip().splitlines()[-4:]))
                st.pop("vd", None); pth = st.get("path")
                if not pth: return 0.0, 0.0   # v59z215 brainlib/vdrive.py (the rules below: the driver until v59z214, switch vdrive = 0)
        if AMPH_WATER_ON and self.amphibious(v) and self.veh_wet(v):   # s8t332: afloat - the water rules (see AMPH_WATER_ON)
            return self._follow_water(i, v, st, pth, x, z, hull, now)
        st.pop("wsp", None)
        while len(pth) > 1 and math.hypot(pth[0][0] - x, pth[0][1] - z) < (NARROW_ARRIVE_M if narrow_ else ARRIVE_M): pth.pop(0)
        # v53y (USER: tanks stop and face random directions on open ground): a (re)planned path can start with points BEHIND a moving tank (the plan
        # starts at the cell it was in) -> it turned around for them; skip leading points within 12 m that lie > 100 deg off the hull when the next
        # point is better aligned
        while len(pth) > 1 and math.hypot(pth[0][0] - x, pth[0][1] - z) < 12.0 and abs(wrap(hd_of(pth[0][0] - x, pth[0][1] - z) - hull)) > 100.0 \
                and abs(wrap(hd_of(pth[1][0] - x, pth[1][1] - z) - hull)) < abs(wrap(hd_of(pth[0][0] - x, pth[0][1] - z) - hull)):
            pth.pop(0); self.ctx.inc("crew_path_skip_back")
        if len(pth) == 1 and math.hypot(pth[0][0] - x, pth[0][1] - z) < ARRIVE_M * 0.6: st["path"] = None; st["path_done"] = now; return 0.0, 0.0   # v58r: path end reached (see drive)
        # pure pursuit: the point LOOK_M ahead along the path
        la = NARROW_LOOK_M if narrow_ else max(LOOK_M, st["spd"] * LOOK_SPD_S); px, pz = pth[0]; acc = math.hypot(px - x, pz - z); k = 0   # v59z144: x LOOK_SPD_S (was 1.2)
        interp_ = False
        while acc < la and k + 1 < len(pth):   # v59z144: the look-ahead point slides along the leg (was: the next vertex past la)
            sx_, sz_ = pth[k + 1][0] - pth[k][0], pth[k + 1][1] - pth[k][1]; sl_ = math.hypot(sx_, sz_)
            if sl_ > 1e-6 and acc + sl_ >= la:
                f_ = (la - acc) / sl_; px, pz = pth[k][0] + sx_ * f_, pth[k][1] + sz_ * f_; k += 1; interp_ = True; break
            acc += sl_; k += 1; px, pz = pth[k]
        if interp_ and self.vn and not self.vn.line_wide((x, z), (px, pz)): k -= 1; px, pz = pth[k]; self.ctx.inc("crew_la_interp_back")
        # v53k (s7t6: bot51 stuck 17x at (2256, 690) pushing west into a blob the path skirted - the look-ahead point on the next leg cut the corner):
        # aim only at a path point the 1 m tank map shows in an open line from the hull (line_wide), stepping back toward the current point
        while k > 0 and self.vn and not self.vn.line_wide((x, z), (px, pz)): k -= 1; px, pz = pth[k]; self.ctx.inc("crew_la_back")
        e = wrap(hd_of(px - x, pz - z) - hull)
        wheeled = (self.data(v).get("drive") or {}).get("type") == "c_ETCar" or role == "jeep"
        dist_end = math.hypot(pth[-1][0] - x, pth[-1][1] - z)
        if abs(e) > REV_TURN_DEG and dist_end < REV_SHORT_M and role in ("tank", "td") and st.get("face_hd") is not None \
                and abs(wrap(st["face_hd"] - hull)) < 90.0 and self.clear_dir(x, z, hull, -1.0):
            # v54 (USER 2026-11-02 pic: a Tiger reversing toward combat; FM 17-12 hull-down practice: back into the firing position, front kept
            # to the enemy): a short move to a point BEHIND the hull while the front already faces the threat -> reverse with the REAR aimed at
            # the point (no turn-around showing the sides / rear)
            er = wrap(hd_of(px - x, pz - z) + 180.0 - hull); st["why"] = "rev_short"; self.ctx.inc("crew_rev_short"); st["fs_prev"] = False
            return max(-1.0, min(1.0, er / STEER_FULL_DEG)) * self._sign(v, -1), -1.0
        if abs(e) > REV_TURN_DEG and math.hypot(pth[0][0] - x, pth[0][1] - z) > 8.0:   # v53c: back up while steering (3-point turn) - every vehicle
            if self.clear_dir(x, z, hull, -1.0):   # v53k: only when the tank map is open behind the hull; else turn forward on full steer
                # v54 FIX (s7t19: the Tiger reversed toward combat): the steer was -e * reverse-gear sign; the reverse sign is LEARNED (VCAL
                # 'steer-' = -1 for every tank, agree 850 / disagree 10) and already says +steer lowers the heading in reverse, so the extra minus
                # turned the hull AWAY from the goal - the error stayed near 180 deg and the tank backed all the way to its goal. Now: steer so the
                # heading moves toward the goal = e * learned sign (same rule as forward).
                st["why"] = "rev_turn"; self.ctx.inc("crew_rev_turn"); st["fs_prev"] = False
                return max(-1.0, min(1.0, e / STEER_FULL_DEG)) * self._sign(v, -1), -1.0
            self.ctx.inc("crew_rev_blocked")
        # v59z114 TURN LEAD (USER 2026-11-16, FH round 2: 'Tanks do not seem very responsive ... often times doing circles in place'. FACTS [V log]:
        # VCAL full-steer hull rates Panzer II +53 / +62 deg/s, 7tp -52, 7tpTwin +62 (the steer is full until 25 deg from the bearing); VCAL
        # 'disagree' samples: the hull still turned the OLD way at 15 deg/s (Panzer II), 19 (SdKfz 7), 15 (7tpTwin) more than 0.6 s after the
        # steer had reversed; VDRV: bot39's Panzer II -140 -> +7 -> -47 deg around a bearing of about -55 with steer +1.00, -1.00; in 13 % of
        # the tank sample pairs the hull turned >= 40 deg inside 6 m (round 1: 15 %); full steer with the sign flipped between two samples on the
        # same goal: Panzer II 25x, 7tp 8x): a tracked hull is steered for where it will point STEER_LEAD_S from now at its present turn rate [D]
        e_s = e if wheeled else e - st.get("hrate", 0.0) * STEER_LEAD_S
        if e_s != e and abs(e_s) < abs(e) - 5.0: self.ctx.inc("crew_steer_lead")
        steer = max(-1.0, min(1.0, e_s / STEER_FULL_DEG)) * self._sign(v, 1)
        if not wheeled:   # v59z144 STEADY TRACKS (see STEER_DEAD_DEG)
            dead_ = STEER_DEAD_NARROW if narrow_ else STEER_DEAD_DEG
            on_ = abs(e_s) > (dead_ * STEER_HYST if st.get("steer_on") else dead_); st["steer_on"] = on_
            if not on_: steer = 0.0
            self.ctx.inc("crew_trk_ticks"); self.ctx.inc("crew_trk_steer0", int(steer == 0.0))
            if steer != 0.0:
                sg_ = 1 if steer > 0 else -1
                if st.get("steer_sg") not in (None, sg_): self.ctx.inc("crew_trk_flip")
                st["steer_sg"] = sg_
        if STAB_ON and not wheeled: steer = self._steer_ab(i, v, st, x, z, px, pz, e, steer, narrow_, role, now)   # v59z195 STEERING A/B
        # v53c (s7t2 FACT: no turn at throttle 0): turns are driven forward; the throttle (sign only) is pulsed to hold a speed that shrinks with
        # the heading error so the turning circle fits (offline sim: full speed orbited a point 16 m away) [D]: > 45 deg 2.5 m/s, > 20 deg 5 m/s
        # v59z183 TURN SPEED FROM THE MEASURED TURN (USER 2026-11-24: tanks 'turn in place and expose themselves ... struggle to navigate the terrain
        # efficiently especially compared to players'). FACTS [V DLL v105h DRVPROBE 11:04-11:09, scratchpad drvprobe_sum.py]: the human's PanzerIV
        # spent 21.8 % of its time on full steer at a mean 6.5 m/s and 17 deg/s (17 deg/s also at 10.8 m/s = a 22-36 m circle) and never steered
        # partway (steer histogram 0 or +-1); FlakPanzer bots spent 21 % on full steer at 2.0 m/s and 27 deg/s (a 4 m circle) - the line below
        # braked every turn > 45 deg to 2.5 m/s and > 20 deg to 5 m/s. Tracked hulls now: the speed that still makes the turn to the look-ahead
        # point = the hull's full-steer turn rate x the radius that turn needs (L / (2 sin e)); the rate is learned per vehicle type at
        # >= TURN_LEARN_V m/s (TURN_W0 = the human's 17 deg/s until TURN_LEARN_N samples); never below the old 2.5 m/s [D]. Wheeled: unchanged.
        if wheeled: vt_ = 2.5 if abs(e) > 45.0 else 5.0 if abs(e) > 20.0 else 99.0
        else:
            s_ = math.sin(math.radians(min(90.0, abs(e)))); L_ = max(TURN_L_MIN_M if STOPGO_ON else 1.0, math.hypot(px - x, pz - z))
            if not narrow_ and s_ >= 0.02 and L_ < TURN_L_OPEN_M and self._open_around(x, z, px, pz) and self._open_around(px, pz, px + (px - x), pz + (pz - z)):
                L_ = TURN_L_OPEN_M; self.ctx.inc("crew_turn_open")   # v59z193 OPEN-GROUND SPEED
            vt_ = 99.0 if s_ < 0.02 else max(TURN_V_MIN, self.turn_w(v) * L_ / (2.0 * s_))
            if vt_ > (2.5 if abs(e) > 45.0 else 5.0 if abs(e) > 20.0 else 99.0): self.ctx.inc("crew_turn_faster")
        vt0_ = vt_   # s8t285 VTLIM (USER 'the driving controller'): which rule set the speed target - turn / corner / narrow / none
        if len(pth) > 1 and math.hypot(pth[0][0] - x, pth[0][1] - z) < CORNER_M:
            # v54 (USER: Axis tanks always stop at one road point; s7t19 FACT: 3 Panzer IVs stuck 5x at (1822,548) / (1826,541), 1-3 m from the
            # tank-map edge on the OUTSIDE of the bend at path point (1802,566) where the route turns ~60 deg; they reached it at 8-10 m/s) ->
            # slow before a sharp path corner so the turn fits [D]
            ang_ = abs(wrap(hd_of(pth[1][0] - pth[0][0], pth[1][1] - pth[0][1]) - hd_of(pth[0][0] - x, pth[0][1] - z)))
            if ang_ > 30.0 and not wheeled and self._open_around(x, z, pth[0][0], pth[0][1], at_end=True): ang_ = 0.0; self.ctx.inc("crew_corner_open")   # v59z193: room on both sides at the corner
            if ang_ > 30.0:
                vt_ = min(vt_, CORNER_SPD[0] if ang_ > 60.0 else CORNER_SPD[1])
                if st["spd"] > vt_: self.ctx.inc("crew_corner_slow")
        vt1_ = vt_
        if narrow_: vt_ = min(vt_, NARROW_FAST_SPD if (STOPGO_ON and (st.get("nspan", 0.0) >= NARROW_FAST_W or (_vdrive_mod.SMOOTH_ON and abs(e) < 8.0))) else NARROW_SPD)   # v59z139; s8t423 STOPGO: a road-wide lane at NARROW_FAST_SPD; s8t427 SMOOTHDRIVE: any lane while it points along it (amphibious vehicles near water, 10 % of their driving)
        thr = 1.0 if st["spd"] < vt_ else 0.0
        if not wheeled:   # s8t285 VTLIM counters: crew_vtlim_<rule> ticks, crew_vtcoast_<rule> ticks it cut the throttle, crew_vt10 sum of 10 x target (<= 20 m/s)
            lim_ = "narrow" if (narrow_ and vt_ < vt1_) else "corner" if vt1_ < vt0_ else "turn" if vt0_ < 99.0 else "none"
            self.ctx.inc("crew_vtlim_" + lim_); self.ctx.inc("crew_vt10", int(10.0 * min(vt_, 20.0)))
            if thr == 0.0: self.ctx.inc("crew_vtcoast_" + lim_)
        if dist_end < 15.0 and st["spd"] > 4.0: thr = 0.0   # slow before the goal [D]
        if not wheeled and thr > 0.0:   # v59z144: speed at full throttle with / without steer (crew_trk_full*_spd10 = sum of 10 x m/s)
            k_ = "crew_trk_full0" if steer == 0.0 else "crew_trk_fullS"; self.ctx.inc(k_ + "_n"); self.ctx.inc(k_ + "_spd10", int(st["spd"] * 10.0))
        if not wheeled:   # v59z183: learn the full-steer turn rate (the hull's answer to the previous tick's full steer at speed)
            if st.get("fs_prev") and st["spd"] >= TURN_LEARN_V: self._learn_turn(v, abs(st.get("hrate", 0.0)))
            st["fs_prev"] = abs(steer) >= 0.95 and thr > 0.0
        st["why"] = "follow"
        return steer, thr
    def _water_line(self, ax, az, bx, bz):
        """s8t332: the straight line a -> b crosses only vehicle-map cells an amphibious vehicle may use (open, water or bank cells; outside the map = open sea)"""
        vn = self.vn
        if vn is None: return True
        gr_ = getattr(vn, "grid", None); bk_ = getattr(vn, "bank", None); wc_ = getattr(vn, "wetc", None)
        L = math.hypot(bx - ax, bz - az); n = max(1, int(math.ceil(L / 2.0)))
        try:
            for k in range(1, n + 1):
                f = k / n; kq = vn.k(ax + (bx - ax) * f, az + (bz - az) * f)
                if kq is None or gr_ is None or not gr_[kq]: continue
                if (bk_ is not None and bk_[kq]) or (wc_ is not None and wc_[kq]): continue
                return False
        except Exception: return True
        return True
    def _follow_water(self, i, v, st, pth, x, z, hull, now):
        """s8t332 AMPHIBIOUS VEHICLE AFLOAT (see AMPH_WATER_ON) -> (steer, throttle)"""
        dist_ = lambda p: math.hypot(p[0] - x, p[1] - z)
        n0_ = len(pth)
        while len(pth) > 1 and dist_(pth[0]) < WATER_ARRIVE_M: pth.pop(0)
        while len(pth) > 1 and dist_(pth[0]) < WATER_LOOK_M and abs(wrap(hd_of(pth[0][0] - x, pth[0][1] - z) - hull)) > 100.0 \
                and abs(wrap(hd_of(pth[1][0] - x, pth[1][1] - z) - hull)) < abs(wrap(hd_of(pth[0][0] - x, pth[0][1] - z) - hull)):
            pth.pop(0); self.ctx.inc("crew_water_skip_back")
        spd = st.get("spd", 0.0); R_ = max(WATER_R_M, spd / max(0.2, math.radians(max(1.0, abs(st.get("hrate", 0.0))))) if abs(st.get("hrate", 0.0)) > 5.0 else WATER_R_M)
        # a point inside the water turning circle cannot be reached on this pass: skip it while a later one remains (the land rule would orbit it)
        while len(pth) > 1:
            e0_ = abs(wrap(hd_of(pth[0][0] - x, pth[0][1] - z) - hull)); s0_ = math.sin(math.radians(min(90.0, e0_)))
            if s0_ < 0.05 or dist_(pth[0]) / (2.0 * s0_) >= R_ * 0.9: break
            pth.pop(0); self.ctx.inc("crew_water_skip_circle")
        if len(pth) == 1 and dist_(pth[0]) < (ARRIVE_M * 0.6 if self._land_xz(pth[0][0], pth[0][1]) else max(ARRIVE_M * 0.6, WATER_END_M)):   # review s8t332: a last point in the water at WATER_END_M
            st["path"] = None; st["path_done"] = now; return 0.0, 0.0
        la = max(WATER_LOOK_M, spd * 3.0); px, pz = pth[0]; acc = dist_(pth[0]); k = 0
        while acc < la and k + 1 < len(pth):
            sx_, sz_ = pth[k + 1][0] - pth[k][0], pth[k + 1][1] - pth[k][1]; sl_ = math.hypot(sx_, sz_)
            if sl_ > 1e-6 and acc + sl_ >= la:
                f_ = (la - acc) / sl_; px, pz = pth[k][0] + sx_ * f_, pth[k][1] + sz_ * f_; k += 1; break
            acc += sl_; k += 1; px, pz = pth[k]
        while k > 0 and not self._water_line(x, z, px, pz): k -= 1; px, pz = pth[k]; self.ctx.inc("crew_water_la_back")
        e = wrap(hd_of(px - x, pz - z) - hull); hr_ = st.get("hrate", 0.0)
        e_s = e - hr_ * abs(hr_) / (2.0 * WATER_YAW_ACC)   # the yaw it still turns before it stops (slow water yaw)
        steer = max(-1.0, min(1.0, e_s / STEER_FULL_DEG)) * self._sign(v, 1); thr = 1.0
        dist_end = dist_(pth[-1])
        if dist_end < 15.0 and spd > 4.0: thr = 0.0   # slow before the route end (as on land)
        # spin guard: a one-way turn > WATER_SPIN_DPS for WATER_SPIN_S with no route point gained -> straighten WATER_STRAIGHT_S at full throttle
        sg_ = 1 if hr_ > 0 else -1; sp_ = st.get("wsp")
        if sp_ is None: sp_ = st["wsp"] = dict(sg=sg_, t0=now, n=n0_, pid=id(pth), until=0.0, n_trig=0, t_trig=-1e9)
        if sp_["until"] > now:
            st["why"] = "water_straight"; self.ctx.inc("crew_water_straight_ticks"); return 0.0, 1.0
        if abs(hr_) < WATER_SPIN_DPS or sp_["sg"] != sg_ or len(pth) < sp_["n"] or sp_["pid"] != id(pth):   # a slow turn, the other way, a point gained or a new route: the clock starts again
            sp_["sg"], sp_["t0"], sp_["n"], sp_["pid"] = sg_, now, len(pth), id(pth)
        elif now - sp_["t0"] >= WATER_SPIN_S:
            sp_["n_trig"] = sp_["n_trig"] + 1 if now - sp_["t_trig"] < 60.0 else 1; sp_["t_trig"] = now; sp_["until"] = now + WATER_STRAIGHT_S; sp_["t0"] = now
            if sp_["n_trig"] >= 2 and len(pth) > 1: pth.pop(0)   # again within 60 s: that route point is given up
            self.ctx.inc("crew_water_spin")
            if self.ctx.stats["crew_water_spin"] <= WATER_SPIN_LOG_N:
                self.ctx.log(f"VSPIN bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) afloat: turning {hr_:+.0f} deg/s for {WATER_SPIN_S:.0f} s at {spd:.1f} m/s, no route point gained - straightens {WATER_STRAIGHT_S:.0f} s at full throttle" + (" and drops the next point" if sp_["n_trig"] >= 2 else ""))
            st["why"] = "water_straight"; return 0.0, 1.0
        st["why"] = "water"; self.ctx.inc("crew_water_ticks")
        return steer, thr
    def _open_around(self, ax, az, bx, bz, at_end=False):
        """v59z193 OPEN-GROUND SPEED: the 1 m map is open OPEN_SIDE_M to both sides across the line a -> b at a (at_end: at b); False without a map"""
        if not self.vn: return False
        dx, dz = bx - ax, bz - az; L = math.hypot(dx, dz)
        if L < 1e-3: return False
        nx, nz = -dz / L, dx / L; qx, qz = (bx, bz) if at_end else (ax, az)
        l_, r_ = self.vn.span(qx, qz, nx, nz, OPEN_SIDE_M)
        return l_ >= OPEN_SIDE_M - 0.25 and r_ >= OPEN_SIDE_M - 0.25
    def _steer_ab(self, i, v, st, x, z, px, pz, e, steer, narrow_, role, now):
        """v59z195 STEERING A/B (USER 2026-11-27: address 'the driving controller'; s8t287 FACTS [V Anzio 11:45-11:53 BF42AI.log DRVPROBE, kept by
        v59z194; scratchpad drvbins.py / vdrvwhy.py / widthspd.py / rep_wiggle.py]: brain tanks spent 25-33 % of their driving time at full
        steer (|steer| > 0.7) with the throttle on, at 2.3-2.5 m/s, turning 22-31 deg/s (a 5-6 m circle), speed change -0.2..-0.5 m/s2 - full
        steer + full throttle gains no speed; at |steer| 0.35-0.7 they turned 26-36 deg/s at 2.0-2.3 m/s and gained +1.1..+1.6 m/s2, at <= 0.35
        19-21 deg/s, +1.3..+1.5 (M3Grant / M11-39 / StuG); the human's M3Grant took full steer at 8.8 m/s, 9 deg/s (a 56 m arc); brain tanks
        'follow' at a mean 4.1-4.7 m/s with 36-45 % full-steer samples even where the 1 m map is open 20 m across the hull (5.1 m/s there; the
        human 9-12 m/s); their turning is not more zig-zag than the human's (6 s windows 42-45 % vs 16-42 %, yaw sign reversals 8.9 vs 4-9 per
        moving minute) - every kind of stretch is ~30 % slower. The bins cannot say whether part steer CAUSES the gain (it is also the end of a
        turn, the hull still swinging from full steer), and the sim's vehicle model cannot answer it (memory: sim vehicles never reach the speed
        targets) -> a measured A/B in the game: on open ground (_open_around at the hull and the look-ahead point, no narrow lane) a tank / TD
        turn with |e| >= STAB_E0 is one episode, alternately 'full' (unchanged) or 'cap' (|steer| <= STAB_CAP while |e| < STAB_BIG_DEG); it ends
        aligned (|e| < STAB_E1) or after STAB_MAX_S; per arm: episodes, time to align, speed at the start / end / mean, stucks, time-outs
        (counters steerab_<arm>_*, STEERAB lines). The next round decides [D]"""
        ab_ = st.get("stab")
        if ab_ is not None and (now - ab_["tl"] > STAB_GAP_S or narrow_):   # left follow (halt / face / a planner gap) or entered a lane: not counted
            self.ctx.inc("steerab_drop"); st["stab"] = ab_ = None
        if ab_ is None:
            if role not in ("tank", "td") or narrow_ or not (STAB_E0 <= abs(e) <= REV_TURN_DEG): return steer
            if not (self._open_around(x, z, px, pz) and self._open_around(px, pz, px + (px - x), pz + (pz - z))): return steer
            n_ = self.__dict__.get("_stab_n", 0) + 1; self._stab_n = n_
            ab_ = st["stab"] = dict(arm=STAB_ARM or ("cap" if n_ % 2 else "full"), t0=now, e0=abs(e), v0=st["spd"], x0=x, z0=z, vs=0.0, n=0, tl=now, u0=st.get("unstick_n", 0))
        ab_["tl"] = now; ab_["vs"] += st["spd"]; ab_["n"] += 1
        if ab_["arm"] == "cap" and not ab_.get("rel") and now - ab_["t0"] > STAB_REL_S and abs(e) > STAB_REL_F * ab_["e0"]:
            # safety (sim XPack2_Mimoyecques s8t287: 'cap' 10 time-outs in 19 episodes vs 'full' 2 in 12 - the sim's vehicle model, but a capped turn
            # that is not closing must not run on): STAB_REL_S into the turn with less than (1 - STAB_REL_F) of the error gone -> full steer again
            ab_["rel"] = now - ab_["t0"]; self.ctx.inc("steerab_cap_release")
        if ab_["arm"] == "cap" and not ab_.get("rel") and abs(e) < STAB_BIG_DEG: steer = max(-STAB_CAP, min(STAB_CAP, steer))
        if abs(e) < STAB_E1 or now - ab_["t0"] > STAB_MAX_S:
            ok_ = abs(e) < STAB_E1; dt_ = now - ab_["t0"]; k_ = "steerab_" + ab_["arm"]; vm_ = ab_["vs"] / max(1, ab_["n"])
            sk_ = st.get("unstick_n", 0) - ab_["u0"]; d_ = math.hypot(x - ab_["x0"], z - ab_["z0"]); C = self.ctx
            C.inc(k_ + "_n"); C.inc(k_ + "_stuck", sk_)
            if ok_:
                C.inc(k_ + "_ok"); C.inc(k_ + "_dt100", int(dt_ * 100)); C.inc(k_ + "_v010", int(ab_["v0"] * 10)); C.inc(k_ + "_vend10", int(st["spd"] * 10))
                C.inc(k_ + "_vmean10", int(vm_ * 10)); C.inc(k_ + "_e0", int(ab_["e0"])); C.inc(k_ + "_dist10", int(d_ * 10))
            else: C.inc(k_ + "_to")
            if C.stats.get("steerab_log", 0) < STAB_LOG_N:
                C.inc("steerab_log")
                C.log(f"STEERAB bot{i} {v.get('name')} {ab_['arm']}: |e| {ab_['e0']:.0f} -> {abs(e):.0f} deg {'aligned' if ok_ else 'TIMEOUT'} in {dt_:.1f} s, speed {ab_['v0']:.1f} -> {st['spd']:.1f} m/s (mean {vm_:.1f}), {d_:.0f} m, stucks {sk_}"
                      + (f", cap released after {ab_['rel']:.1f} s" if ab_.get("rel") else ""))
            st["stab"] = None
        return steer
    def turn_w(self, v):
        """v59z183: full-steer hull turn rate (rad/s) for this vehicle type at >= TURN_LEARN_V m/s; TURN_W0 until learned"""
        q = self.__dict__.setdefault("_turnw", {}).get(v.get("name"))
        return q[0] if q is not None and q[1] >= TURN_LEARN_N else TURN_W0
    def _learn_turn(self, v, hr_deg):
        d = self.__dict__.setdefault("_turnw", {}); nm = v.get("name"); w = max(TURN_W_LO, min(TURN_W_HI, math.radians(hr_deg)))
        q = d.get(nm); q = [w, 1] if q is None else [0.97 * q[0] + 0.03 * w, q[1] + 1]; d[nm] = q
        if q[1] == TURN_LEARN_N:
            self.ctx.log(f"TURNRATE {nm}: full steer {math.degrees(q[0]):.1f} deg/s at >= {TURN_LEARN_V:.0f} m/s ({TURN_LEARN_N} samples) - turn speeds use it (default {math.degrees(TURN_W0):.0f})")
    def came_from(self, st, x, z, hull, sign, now, dist=REV_CHECK_M):
        """v59z156 (USER 2026-11-22 FH Fall Weiss full round. FACT [V log]: Panzer II bot2 drove in to (308.6,471.2), east of the 1 m map's wedge
        at the stone bridge mouth, and stood there 109 s until killed - 21 VWATERHOLD lines 'backing off', speed 0; crew_back_blocked 435 in the
        round. [V probe] there the hull centre line behind is open on the 1 m map, the 1.5 m side lines (clear_dir / line_wide) are not; [V sim
        mouth_wedge] the same 36 holds, 0 m out): True when every 1 m point of the hull centre's way for dist m along the hull axis (sign -1 =
        behind) lies within TRAIL_TOL_M of the vehicle's own track of the last TRAIL_AGE_S - it drove that ground itself [D]"""
        tr_ = [p_ for p_ in (st.get("trail") or ()) if now - p_[2] < TRAIL_AGE_S]
        if len(tr_) < 2: return False
        hx, hz = math.sin(math.radians(hull)) * sign, math.cos(math.radians(hull)) * sign
        for k_ in range(1, int(dist) + 1):
            px_, pz_ = x + hx * k_, z + hz * k_; ok_ = False
            for (ax, az, _), (bx, bz, _) in zip(tr_, tr_[1:]):
                ux, uz = bx - ax, bz - az; L2 = ux * ux + uz * uz
                f_ = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((px_ - ax) * ux + (pz_ - az) * uz) / L2))
                if math.hypot(px_ - ax - ux * f_, pz_ - az - uz * f_) <= TRAIL_TOL_M: ok_ = True; break
            if not ok_: return False
        self.ctx.inc("crew_back_trail"); return True
    def clear_dir(self, x, z, hull, sign, dist=REV_CHECK_M):
        """v53k (s7t6 FACT: Sherman bot51 reverse-turned at (2241,705) and backed 15 m east into a blocked blob of the tank map, x 2243-2257 /
        z 677-694, then stuck 17x): True when the 1 m tank map is open along the hull axis (sign +1 ahead, -1 behind) for dist m from the hull end,
        WIDE_HALF_M to both sides (vnav.line_wide); True without a map"""
        if not self.vn: return True
        hx, hz = math.sin(math.radians(hull)) * sign, math.cos(math.radians(hull)) * sign
        a = (x + hx * HULL_HALF_M, z + hz * HULL_HALF_M); b_ = (a[0] + hx * dist, a[1] + hz * dist)
        return self.vn.line_wide(a, b_)
    def water_hold(self, i, v, st, x, z, hull, sg, now):
        """v59z118 (USER 2026-11-16: vehicles 'just stop'. FACT [V log]: 7tp bot15 stood at (280,490) from 21:46:05 for 457 s, 7tpTwin bot6 65 s at
        (447,545) - 53 VWATER lines 'wet 2.4 m ahead - no throttle that way', crew_water_stop 11849 ticks; the water rule cut the throttle, a held
        throttle is 'not stuck' (crew_stuck_held), so nothing ever backed off or planned another way while the route still led into the wet
        cells). Held by the water rule within WATER_HOLD_M for WATER_HOLD_S: the cells ahead are learned as blocked for vehicles (as VSTUCK
        does), the route is dropped and the vehicle backs off WATER_BACK_S when the other direction is dry [D]."""
        w = st.get("wet")
        if w is None or math.hypot(x - w[1], z - w[2]) > WATER_HOLD_M or now - w[3] > 2.0: st["wet"] = [now, x, z, now]; return
        w[3] = now
        if now - w[0] < WATER_HOLD_S: return
        st.pop("wet", None); self.ctx.inc("crew_water_hold")
        fx, fz = sg * math.sin(math.radians(hull)), sg * math.cos(math.radians(hull)); n_ = 0
        if self.vn:
            for d_ in (4.0, 8.0, 12.0):
                for s_ in (-3.0, 0.0, 3.0):
                    px_, pz_ = x + fx * d_ + fz * s_, z + fz * d_ - fx * s_; k = self.vn.k(px_, pz_)
                    if k is not None and self.vn.fine_open(px_, pz_): self.ctx.inc("crew_water_hold_deck"); continue   # v59z139: the game's vehicle map is open there (a bridge deck)
                    if k is not None: self.vn.note_stuck(k); n_ += 1
        dry_ = not self.water_ahead(v, x, z, -sg, 0.0, quiet=True)
        if dry_: st["back_until"] = now + WATER_BACK_S; st["back_why"] = "drive"; st["back_dir"] = -sg; st["back_steer"] = 0.0; st["back_force"] = False
        # the same bank again and again = the goal lies across water no route gets round: WATER_BAD_N holds within WATER_BAD_M make the goal
        # 'unreachable' (goal_bad / objective() skip it for BADGOAL_S) instead of a back-and-forth at the bank [D]
        wn = st.get("wet_n"); wn = [x, z, wn[2] + 1] if (wn is not None and math.hypot(x - wn[0], z - wn[1]) < WATER_BAD_M) else [x, z, 1]; st["wet_n"] = wn
        g_ = st.get("goal"); bad_ = ""
        if wn[2] >= WATER_BAD_N and g_ is not None:
            bg_ = st.setdefault("badg", []); bg_.append((g_[0], g_[1], now)); del bg_[:-8]; st["wet_n"] = None; self.ctx.inc("crew_water_goal_bad")
            bad_ = f"; hold #{wn[2]} here - goal ({g_[0]:.0f},{g_[1]:.0f}) counts as unreachable"
        st["goal"] = None; st["path"] = None; st["job"] = None; st.pop("gc", None)
        self.ctx.log(f"VWATERHOLD bot{i} {v.get('name')} at ({x:.1f},{z:.1f}) hd {hull:.0f}: held by the water rule {WATER_HOLD_S:.0f} s - {n_} cells {'ahead' if sg > 0 else 'behind'} learned as blocked, new route{', backing off' if dry_ else ' (water on both sides - no back-off)'}{bad_}")
    def feel_ahead(self, i, v, st, x, z, hull, thr, steer, now):
        """v59z181 FEELER (USER 2026-11-24: 'Tanks for example still routinely get stuck on terrain objects, turn in place and expose themselves, go back
        and forth, etc ... vehicles and tanks in particular still struggle to navigate the terrain efficiently especially compared to players'. FACTS
        [V 23:47-00:08 log]: 85 VSTUCK, every one 'cell ahead blocked' - noticed only after STUCK_S 2.5 s of throttle without STUCK_M of progress
        (= on contact), then a back-off, a learned cell and a re-plan; [V code] the route follower checks the vehicle grid (vnav, line_wide) but casts
        no ray - small objects the grid lacks (trees, rocks, wrecks, posts) are found by bumping into them): while following a route forward, three
        rays every FEEL_EVERY_S from just in front of the hull at FEEL_H_M - straight and FEEL_SIDE_DEG either side, max(FEEL_MIN_M, speed x FEEL_T_S)
        long (capped FEEL_MAX_M); an OBJECT hit straight ahead (terrain vt 0 and soldier bodies ignored) steers toward the clearer side for FEEL_HOLD_S
        (the follower takes the route back after it); objects on both sides nearer than the one ahead -> no change (the stuck rule as before) [D]"""
        from .core import BODY_VT
        f = st.setdefault("feel", {})
        gm = f.get("gm")
        if gm is not None and now - f["t"] > 0.02:
            rr = self.ctx.ray_take(gm); f["gm"] = None; f["res_t"] = now
            f["res"] = {k: (q[1] if (q is not None and q[0] != 0 and (len(q) < 3 or q[2] not in ("0x00000000", BODY_VT))) else None) for k, q in rr.items()}
        spd = max(0.0, v.get("speed") or 0.0); L = max(FEEL_MIN_M, min(FEEL_MAX_M, spd * FEEL_T_S)); h = math.radians(hull)
        if f.get("gm") is None and now - f.get("t", -1e9) >= FEEL_EVERY_S:
            o_ = self.veh_size(v) + 0.3; sx, sz = x + math.sin(h) * o_, z + math.cos(h) * o_; y0 = (v.get("y") or 0.0) + FEEL_H_M
            f["gm"] = self.ctx.ray_submit({k: (i, (sx, y0, sz), (math.sin(h + math.radians(a)) * L, 0.0, math.cos(h + math.radians(a)) * L))
                                           for k, a in (("c", 0.0), ("l", -FEEL_SIDE_DEG), ("r", FEEL_SIDE_DEG))})
            f["t"] = now; f["L"] = L
        res = f.get("res") if now - f.get("res_t", -1e9) < 0.5 else None
        if res and res.get("c") is not None:
            c = res["c"]; fl = res.get("l") if res.get("l") is not None else 1e9; fr = res.get("r") if res.get("r") is not None else 1e9
            if max(fl, fr) > c:
                side = -1.0 if fl > fr else 1.0
                if f.get("side") != side or now >= f.get("hold_until", 0.0):
                    self.ctx.inc("crew_feel_turn")
                    if self.ctx.rn("crew_feel_turn") <= 60: self.ctx.log(f"FEEL bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) hd {hull:.0f} spd {spd:.1f}: object {c:.1f} m ahead - steers {'left' if side < 0 else 'right'} (sides {('%.1f' % fl) if fl < 1e8 else 'clear'} / {('%.1f' % fr) if fr < 1e8 else 'clear'} m)")
                f["side"] = side; f["hold_until"] = now + FEEL_HOLD_S
            else: self.ctx.inc("crew_feel_boxed")
        if now < f.get("hold_until", 0.0) and f.get("side") is not None:
            steer = max(-1.0, min(1.0, f["side"] * FEEL_SIDE_DEG / STEER_FULL_DEG)) * self._sign(v, 1); st["why"] = "feel"; self.ctx.inc("crew_feel_ticks")
        return thr, steer
    def pivot_guard(self, i, v, st, x, z, hull, thr, steer, now):
        """v59z188 TURN GUARD (USER 2026-11-25: 'Tanks still get stuck' - fix it. FACTS [V bf42brain.log 00:14-00:27, offline vnav.bin + this round's
        VSTUCK]: 69 VSTUCK; the last VDRV before each (63 found): forward 47 / reverse 13, |steer| >= 0.9 in 45 (spd 0.0-0.5 m/s, 'follow' 47,
        'rev_turn' 13); the coarse cell 6 m ahead was a WALL of the vehicle map in 31, the vehicle stood in one in 14, 33 had > 9 of the 49 1 m cells
        within 3 m blocked - slow hard turns into obstacles the map knows, the route itself keeps NEAR / FINE_EDGE costs [V vnav]): before a turn at
        |steer| >= PIVOT_STEER below PIVOT_SPD, the game's 1 m tank map (blocked cells already grown by the vehicle half width, brush 3.0) is
        checked on the half disc in the push direction (+-60 deg, PIVOT_R_M from the hull centre minus that growth); a blocked cell there and a
        clear way the other way (clear_dir) -> PIVOT_BACK_S straight the other way first; once per PIVOT_COOL_S; PIVOT_SPOT_N guards within 8 m
        of each other and the spot is left to the stuck rule for PIVOT_SPOT_S [D]"""
        vn = self.vn
        if not vn or not hasattr(vn, "fine_open") or now - st.get("pg_t", -1e9) < PIVOT_COOL_S or st.get("sx"): return thr, steer
        ps_ = st.get("pg_spot")
        if ps_ is not None and now < ps_[3] and math.hypot(x - ps_[0], z - ps_[1]) < 8.0: return thr, steer
        sg = 1.0 if thr > 0 else -1.0; h = math.radians(hull); R = max(1.0, PIVOT_R_M - PIVOT_GROW_M)
        blk_ = None
        for a in (-60.0, -30.0, 0.0, 30.0, 60.0):
            ha = h + math.radians(a)
            for r in (R * 0.5, R):
                px, pz = x + math.sin(ha) * sg * r, z + math.cos(ha) * sg * r
                if not vn.fine_open(px, pz): blk_ = (a, r); break
            if blk_: break
        if blk_ is None: return thr, steer
        if not self.clear_dir(x, z, hull, -sg, dist=3.0): self.ctx.inc("crew_pivot_boxed"); return thr, steer
        st["pg_t"] = now; st["back_until"] = now + PIVOT_BACK_S; st["back_why"] = "drive"; st["back_dir"] = -sg; st["back_steer"] = 0.0; st["back_force"] = False; st["stuck"] = None
        if ps_ is not None and math.hypot(x - ps_[0], z - ps_[1]) < 8.0: n_ = ps_[2] + 1
        else: n_ = 1
        st["pg_spot"] = (x, z, n_, now + PIVOT_SPOT_S if n_ >= PIVOT_SPOT_N else 0.0)
        self.ctx.inc("crew_pivot_back"); st["why"] = "pivot back"
        if self.ctx.rn("crew_pivot_back") <= 40:
            self.ctx.log(f"PIVOTGUARD bot{i} {v.get('name')} at ({x:.1f},{z:.1f}) hd {hull:.0f} spd {v.get('speed', 0.0):.1f} steer {steer:+.2f}: the map is blocked {blk_[1]:.1f} m "
                         f"{'ahead' if sg > 0 else 'behind'} at {blk_[0]:+.0f} deg - {PIVOT_BACK_S:.1f} s {'back' if sg > 0 else 'forward'} before the turn (#{n_} here)")
        return -sg, 0.0
    def stuck_check(self, i, v, st, x, z, hull, thr, now):
        if getattr(self.ctx, "frozen", False): st["stuck"] = None; st.pop("turn_t0", None); return   # s8t338 (rules at brainlib/freeze.py): the world stands still (pause / quit) - nothing counted (no VSTUCK, no learned cell)
        sk = st.get("stuck")
        if thr == 0.0 or st.get("back_until", 0) > now: st["stuck"] = None; return
        if sk is None: st["stuck"] = (now, x, z, hull); return
        if math.hypot(x - sk[1], z - sk[2]) >= STUCK_M: st["stuck"] = (now, x, z, hull); st.pop("turn_t0", None); return
        # v59z215 TURNING IS MOVING (facts in brainlib/vdrive.py: 48 of 77 VSTUCK of Anzio 2026-11-30 12:46 were a hull turning on the spot as commanded -
        # the rule broke the turn off and learned a wall): a hull that turned STUCK_TURN_DEG since the mark moves; a turn on one spot may go on
        # STUCK_TURN_MAX_S, then it counts as stuck (no wall learned)
        turn_ = False
        if abs(wrap(hull - sk[3])) >= STUCK_TURN_DEG:
            tt_ = st.setdefault("turn_t0", now); self.ctx.inc("crew_stuck_turning")
            if now - tt_ < STUCK_TURN_MAX_S: st["stuck"] = (now, x, z, hull); return
            turn_ = True; st.pop("turn_t0", None); self.ctx.inc("crew_stuck_turn_max")
        elif now - sk[0] < STUCK_S: return
        else: st.pop("turn_t0", None)
        # v54b (s7t20: a Priest stuck 9x at (2278,796) nose against a tank-map blob - each 1.5 s back-off gained ~1 m, the same path led back in):
        # repeated stucks within 8 m of the last one back off longer, 1.5 / 3 / 4.5 s [D]
        sx_ = st.get("stuck_xz"); nl_ = (st.get("stuck_nl", 0) + 1) if sx_ and math.hypot(sx_[0] - x, sx_[1] - z) < 8.0 else 1
        st["stuck_xz"], st["stuck_nl"] = (x, z), nl_
        if self.dmem is not None:
            try: self.dmem.stuck(v, x, z, hull, 1.0 if thr > 0 else -1.0, nl_)
            except Exception as ex_: self.ctx.inc("drivemem_exc")
        st["stuck"] = None; st["unstick_n"] += 1; st["back_until"] = now + 1.5 * min(nl_, 3); st["back_why"] = "drive"; st["back_steer"] = (0.0, 0.6, -0.6)[(st["unstick_n"] - 1) % 3]   # v54 (s7t19: +-1 every time spun the hull - bot2 turned 38 -> -174 deg in 3 unsticks): straight first [D]
        # v53k: free it in the direction OPPOSITE to the stuck motion (s7t6: stuck while reversing, the old rule reversed again, deeper in); if that
        # side is blocked on the tank map and the other is open, use the other
        d_ = 1.0 if thr < 0 else -1.0; bf_ = False
        if not self.clear_dir(x, z, hull, d_) and self.clear_dir(x, z, hull, -d_):
            if MAPBACK_ON and not turn_: bf_ = True; self.ctx.inc("crew_unstick_mapback")   # s8t421 MAPBACK: stuck on open map ground - the map is wrong here, so is its 'blocked' behind
            else: d_ = -d_
        st["back_force"] = bf_
        if nl_ >= STUCK_FORCE_N:   # v59z113 (rule at STUCK_FORCE_N)
            d_ = (1.0 if thr < 0 else -1.0) * (-1.0 if (nl_ - STUCK_FORCE_N) % 4 in (2, 3) else 1.0)
            st["back_force"] = True; st["back_until"] = now + STUCK_FORCE_S; st["back_why"] = "drive"; st["back_steer"] = 0.0; self.ctx.inc("crew_unstick_forced")
        st["back_dir"] = d_; self.ctx.inc("crew_unstick_" + ("fwd" if d_ > 0 else "rev"))
        esc_ = False
        if self.esc is not None and nl_ >= _esc_mod427.ESC_N:   # s8t427 ESCAPE: no third time the same two moves
            try: esc_ = self.esc.begin(i, v, st, x, z, hull, 1.0 if thr > 0 else -1.0, now, nl_)
            except Exception as ex_: st.pop("wayout", None); self.ctx.inc("esc_exc"); (self.ctx.log(f"ESCAPE exception {ex_!r}") if self.ctx.stats["esc_exc"] <= 3 else None)
        if not turn_ and self.vd_on(v): self.vdrv.bump(v, st, x, z, hull, 1.0 if thr > 0 else -1.0, now)   # v59z215
        self.ctx.inc("crew_stuck"); self.__dict__.setdefault("_dsum", {}).setdefault(v.get("name"), [0.0, 0.0, 0.0, 0.0, 0])[4] += 1
        if self.vn:
            sg_ = 1.0 if thr > 0 else -1.0   # v54c: the cell in the direction it was pushing (was always ahead, also when stuck reversing)
            ax, az = x + sg_ * math.sin(math.radians(hull)) * 6.0, z + sg_ * math.cos(math.radians(hull)) * 6.0; k = self.vn.k(ax, az)
            # v59z26 (offline sim Stalingrad: a PanzerIV and a Kubelwagen jammed together at the Axis spawn learned the cells around them as walls,
            # then 'no path after 3 expansions' for the rest of the round): no wall learned when another vehicle is within VLEARN_VEH_M of that cell [D]
            near_v = next((ov.get("name") for r_, ov in self.veh.v.items() if r_ != v["root"] and self.veh.alive(ov) and math.hypot(ov["x"] - ax, ov["z"] - az) < VLEARN_VEH_M), None)
            if near_v is not None: self.ctx.inc("vlearn_skip_vehicle")
            elif turn_: self.ctx.inc("vlearn_skip_turn")   # v59z215
            elif k is not None: self.vn.note_stuck(k); self.ctx.inc("vlearn_stuck")
        # s8t423 WETCAP: the 4th stuck at one spot plans the route again (the closed cells count) - the T63 rejoined the same route 123 times
        st["stuck_t"] = now; rj_ = self._rejoin(st, v, x, z, now) if (nl_ < STUCK_REJOIN_MAX or not STUCK_REJOIN_MAX) else False   # v59z151: back onto the route it has (see _rejoin)
        if not rj_: st["goal"] = None; st["path"] = None; st["job"] = None
        self.ctx.log(f"VSTUCK {v['name']} at ({x:.1f},{z:.1f}) hd {hull:.0f} - backing off, {'turning on the spot' if turn_ else 'cell ahead blocked'} (stuck #{st['unstick_n']})" + (" - back onto its route" if rj_ else " - a way out first" if esc_ else " - route planned again") + f" | why {st.get('why')} thr {thr:+.0f} steer {st.get('cmd_steer', 0.0):+.2f}")
        # s8t427 ESCAPE: unstick_n counts the vehicle's whole life - the 6th single stuck of a long drive put the crew of a jeep / APC out; now 6 in a row at one spot
        if (nl_ if _esc_mod427.ON else st["unstick_n"]) >= 6 and self.role(v) in ("jeep", "apc") and not (self.data(v).get("amphibious") and self.veh_wet(v)):   # [D] hopeless: crew dismounts; v59z135: an amphibious one in the water keeps trying (nobody bails into the water)
            for c in self.crew_bots(v): self.request_exit(c, "vehicle stuck 6x", now)
    def face_gear(self, v, st, e, x, z, hull, now):
        """v59z216: the gear (1 / -1) in which a hull that turns to a bearing e deg off has room, 0 = neither (a lane, a wall, a slope into water beside it); it
        stays within FACE_DRIFT_M of where the turning began"""
        if not self.vd_on(v): return 1.0
        fa = st.get("face_a")
        if fa is None or now - fa[2] > 2.0: fa = st["face_a"] = [x, z, now]; st.pop("face_g", None)
        fa[2] = now; fg = st.get("face_g")
        if fg is not None and now - fg[1] < 0.4: return fg[0]
        vd = self.vdrv; _kd, _P, hw, front, rear, _g = vd.kind(v); vd.map_(hw); h = math.radians(hull); sg = 1.0 if e > 0 else -1.0
        need = max(2.0, min(6.0, math.radians(min(150.0, abs(e))) / FACE_K))
        f = vd.arc(x, z, h, sg * FACE_K, need, 1, (), 2.0, front, hw)[0]; r = vd.arc(x, z, h, sg * FACE_K, need, -1, (), 2.0, rear, hw)[0]
        g = fg[0] if fg is not None and fg[0] != 0.0 else 1.0
        if math.hypot(x - fa[0], z - fa[1]) > FACE_DRIFT_M: g = 1.0 if (fa[0] - x) * math.sin(h) + (fa[1] - z) * math.cos(h) > 0 else -1.0   # back toward where it began
        ok = {1.0: f, -1.0: r}
        if ok[g] < need - 1.3: g = -g if ok[-g] > ok[g] else g
        if ok[g] < 1.2: g = 0.0
        st["face_g"] = (g, now); return g
    def edge_guard(self, i, v, st, x, z, hull, thr, steer, now):
        """v59z216 (facts and rule at VCLEAR_ON) -> (throttle, steer)"""
        vn = self.vn
        if vn is None or vn.slip is None: return thr, steer
        k = vn.k(x, z)
        if k is None or not vn.slip_near[k] or self.amphibious(v): st.pop("etr", None); st.pop("climb", None); return thr, steer
        y = v.get("y"); slips = vn.slips
        if y is not None and y - vn.height(x, z) > EDGE_DECK_M: return thr, steer   # on a deck
        h = math.radians(hull); sh, ch = math.sin(h), math.cos(h); tr = st.setdefault("etr", []); tr.append((now, x, z)); del tr[:-8]; dt_ = now - tr[0][0]
        vs = ((x - tr[0][1]) * sh + (z - tr[0][2]) * ch) / dt_ if dt_ > 0.05 else st.get("spd", 0.0) * (1.0 if thr >= 0 else -1.0)
        fp = self.data(v).get("footprint") or (-1.3, 1.3, -2.8, 2.9); hw = max(abs(fp[0]), abs(fp[1])); front, rear = max(0.5, fp[3]), max(0.5, -fp[2])
        if slips(x, z):   # its middle is on it: up, to the nearest open ground
            c_ = st.get("climb")
            if c_ is not None and st.get("back_until", 0) > now and thr * c_[3] < 0.0: c_ = st["climb"] = (c_[0], c_[1], c_[2], -c_[3])   # stuck on it: the other gear, still toward the open ground
            if c_ is None or now - c_[0] > 1.0:
                b_ = None
                for r_ in range(1, CLIMB_M + 1):
                    for q in range(16):
                        a_ = q * 0.3927; px, pz = x + r_ * math.sin(a_), z + r_ * math.cos(a_)
                        if vn.fine_open(px, pz) and not slips(px, pz): b_ = (px, pz); break
                    if b_: break
                if b_ is None: return thr, steer
                e_ = wrap(hd_of(b_[0] - x, b_[1] - z) - hull); g_ = c_[3] if c_ is not None else (1.0 if abs(e_) <= 90.0 else -1.0)
                if c_ is None:
                    self.ctx.inc("crew_slip_climb")
                    if self.ctx.rn("crew_slip_climb") <= 60: self.ctx.log(f"EDGECLIMB bot{i} {v.get('name')} at ({x:.1f},{z:.1f}) hd {hull:.0f} {vs:+.1f} m/s why {st.get('why')}: on a slope into water - {'drives' if g_ > 0 else 'backs'} up to ({b_[0]:.0f},{b_[1]:.0f})")
                c_ = st["climb"] = (now, b_[0], b_[1], g_)
            e_ = wrap(hd_of(c_[1] - x, c_[2] - z) - hull + (0.0 if c_[3] > 0 else 180.0)); st["why"] = "climb"; self.ctx.inc("crew_slip_ticks")
            return c_[3], max(-1.0, min(1.0, e_ / 30.0)) * self._sign(v, 1 if c_[3] > 0 else -1)
        st.pop("climb", None)
        if thr == 0.0 and abs(vs) < 0.6: st.pop("edge_rev", None); return thr, steer
        kd, P = (self.vdrv.kind(v)[:2] if getattr(self, "vdrv", None) is not None else ("track", dict(yf=38.0, ex=0.55)))
        def way(sg, rot, dist):
            """metres the leading end (middle + both corners) goes before it is over a slip cell, None = free for dist"""
            ext = front if sg > 0 else rear; av_ = abs(vs) if vs * sg > 0 else 0.0; a_ = 0.0 if rot is None else abs(rot)
            if rot is None: kap = math.radians(abs(st.get("hrate", 0.0))) / max(av_, 2.0); rot = st.get("hrate", 0.0)
            elif kd == "car": kap = 0.2 * P.get("g", 1.0) * a_ ** _vdrive_mod.CAR_EX / (1.0 + (av_ / 6.0) ** 2)
            else: kap = math.radians(P["yf"] * a_ ** P["ex"]) / max(av_, 1.8) if a_ > 0.02 else 0.0
            kap = math.copysign(kap, rot); cx, cz, cd = x, z, h; n_ = max(1, int(dist / 0.8)); s_ = dist / n_
            for q in range(1, n_ + 1):
                m_ = cd + kap * s_ * 0.5; cx += math.sin(m_) * s_ * sg; cz += math.cos(m_) * s_ * sg; cd += kap * s_
                ux, uz = math.sin(cd), math.cos(cd)
                for la in (0.0, hw * 0.9, -hw * 0.9):
                    if slips(cx + ux * ext * sg + uz * la, cz + uz * ext * sg - ux * la): return q * s_
            return None
        er = st.get("edge_rev")
        if er is not None:
            if now < er[0] and way(er[1], er[2] * self._sign(v, 1 if er[1] > 0 else -1), 1.6) is None: st["why"] = "edge rev"; return er[1], er[2]
            st.pop("edge_rev", None)
        sg = 1.0 if vs > 0.6 else -1.0 if vs < -0.6 else (1.0 if thr > 0 else -1.0); rot = steer * self._sign(v, 1 if sg > 0 else -1); av = abs(vs) if vs * sg > 0 else 0.0
        need_ = EDGE_PAD_M + EDGE_T * av + av * av / (2.0 * EDGE_BRAKE); hit = way(sg, rot, need_)
        if hit is None and av > 2.0:   # s8t311 (FACT [V 21:45:57 Kubelwagen (1048,1605)]: 'man R' braked with the steer at 0 while the hull was still turning right at 5 m/s - onto the slope): the turn it is in
            yr_ = st.get("hrate", 0.0)
            if abs(yr_) > 8.0 and way(sg, None, need_ * 0.8) is not None:
                st["why"] = "edge brake"; self.ctx.inc("crew_edge_brake_turn"); return -sg, (max(-1.0, min(1.0, -yr_ / 40.0)) * self._sign(v, 1 if sg > 0 else -1) if kd == "car" else 0.0)
        if hit is None: st.pop("edge_t0", None); return thr, steer
        if av > 1.2: st["why"] = "edge brake"; self.ctx.inc("crew_edge_brake"); return -sg, steer
        if thr * sg <= 0.0: return thr, steer   # it is going the other way already
        if st.get("edge_t0") is None:
            st["edge_t0"] = now; self.ctx.inc("crew_edge")
            if self.ctx.rn("crew_edge") <= 60: self.ctx.log(f"EDGE bot{i} {v.get('name')} at ({x:.1f},{z:.1f}) hd {hull:.0f} {vs:+.1f} m/s why {st.get('why')} thr {thr:+.0f} steer {steer:+.2f}: a slope into water {hit:.1f} m {'ahead' if sg > 0 else 'behind'}")
        s2 = abs(steer) * (1.0 if rot > 0 else -1.0) * self._sign(v, -1 if sg > 0 else 1)
        if way(-sg, rot, EDGE_REV_M) is None: st["edge_rev"] = (now + EDGE_REV_S, -sg, s2); st["why"] = "edge rev"; self.ctx.inc("crew_edge_rev"); return -sg, s2
        if way(-sg, 0.0, EDGE_REV_M) is None: st["edge_rev"] = (now + EDGE_REV_S, -sg, 0.0); st["why"] = "edge rev"; self.ctx.inc("crew_edge_rev"); return -sg, 0.0
        self.ctx.inc("crew_edge_hold"); st["why"] = "edge"
        if now - st["edge_t0"] > EDGE_HOLD_S: st.pop("edge_t0", None); st["path"] = None; st["job"] = None; st["goal"] = None; self.ctx.inc("crew_edge_replan")
        return 0.0, 0.0
    def vehicle_avoid(self, v, st, x, z, hull, thr, steer, now):
        """v53z (USER 2026-11-01 pics: a Tiger driven into a Wespe, two Panzer IVs touching): another vehicle (any team, crewed or not) within
        VEH_AVOID_M in the direction of travel (+-VEH_AVOID_DEG of the hull, reversed when backing) -> steer away from it; within VEH_STOP_M -> stop
        (forward) and, if stopped for VEH_UNJAM_S, back off 1.5 s steering away. Sizes [D]: tank hulls ~6 x 3 m (Sherman / Panzer IV)."""
        if thr == 0.0: return thr, steer
        # v59z35 (USER s8t68 pic: a jeep ran into a parked Zero and pushed it). FACT [V VDRV bot29 19:03:06-08]: the BlackMedal came at 19.8 m/s,
        # 2 s later it stood at the Zero's spawner (1020.5, 911) with hp 50 -> 17.7 and kept full throttle into it; the look-ahead was a fixed
        # 12 m (0.6 s at that speed) from the other vehicle's CENTRE, the stop only cut the throttle (coasting). Now: look-ahead VEH_AVOID_M +
        # VEH_AVOID_T x speed, the other vehicle's size (planes: half wing span) and our half width count (lateral corridor test), and inside
        # the stopping distance a forward-moving vehicle brakes with reverse throttle [D]
        fwd = hull if thr > 0 else hull + 180.0; best = None; spd_ = st.get("spd", 0.0)
        look = VEH_AVOID_M + VEH_AVOID_T * spd_; fx_, fz_ = math.sin(math.radians(fwd)), math.cos(math.radians(fwd))
        for r_, ov in self.veh.v.items():
            if r_ == v["root"] or not self.veh.alive(ov): continue
            dx, dz = ov["x"] - x, ov["z"] - z; d = math.hypot(dx, dz)
            rs_ = self.veh_size(ov)
            if d > look + rs_ or abs((ov.get("y") or 0.0) - (v.get("y") or 0.0)) > VJAM_DY_M: continue   # planes in flight / other levels: not in the way
            along = dx * fx_ + dz * fz_; lat = abs(dx * fz_ - dz * fx_)
            off = wrap(hd_of(dx, dz) - fwd)
            if along <= 0.0 or (lat > rs_ + OWN_HALF_W + 1.0 and abs(off) > VEH_AVOID_DEG): continue
            cl_ = max(0.0, d - rs_)
            if best is None or cl_ < best[0]: best = (cl_, off, ov)
        if best is None: st.pop("vjam", None); st.pop("vhold", None); return thr, steer
        d, off, ov = best; self.ctx.inc("crew_vavoid")
        if thr > 0 and spd_ > 3.0 and d < VEH_STOP_M + VEH_BRAKE_T * spd_:   # v59z35: too fast for the gap -> brake hard (reverse throttle), steer away
            away = -1.0 if off > 0 else 1.0; self.ctx.inc("crew_vavoid_brake")
            return -1.0, max(-1.0, min(1.0, away * self._sign(v, 1)))
        away = -1.0 if off > 0 else 1.0   # steer to the side the other vehicle is NOT on (sign as the hull-heading error convention)
        steer = max(-1.0, min(1.0, away * self._sign(v, 1) if thr > 0 else away * self._sign(v, -1)))   # v54 FIX: reversing, the travel direction turns with the hull -> heading away too (learned reverse sign already holds the inversion)
        if d < VEH_STOP_M:
            # v59z60 (USER s8t130 pic 2: '3 tanks in a traffic jam on the airfield despite there being loads of space'. FACT [V s8t130 VDRV 01:22:30-01:23:11]:
            # Shermans bot16 (goal east (1082,..)) and bot26 (goal west (874-898,..)) stood nose to nose at (995,1011) / (1001,1007), 'vavoid' spd 0.0-1.6
            # for 40 s: both stopped inside VEH_STOP_M, both backed off after VEH_UNJAM_S, both came on again on the same route). Now [D]: a blocker more
            # than VEH_PASS_DEG off the nose is driven past (throttle on, steer away); dead ahead -> after VEH_JAM_REPLAN_S the route is planned again with
            # the blocker's cells closed (plan() blocks other vehicles' footprints), and only ONE of two brain-driven vehicles backs off (the lower root
            # gives way; an empty / human / native vehicle -> we give way)
            if thr > 0 and abs(off) > VEH_PASS_DEG: self.ctx.inc("crew_vavoid_pass"); return thr, steer
            st.setdefault("vjam", now)
            od0_ = self.driver_of(ov)
            if (not ov.get("crew") or od0_ is None or self.ctx.bots.get(od0_) is None) and (ov.get("speed") or 0.0) < 0.5:   # v59z150: a blocker that will not move by itself
                vh_ = st.get("vhold")
                if vh_ is None or vh_[0] != ov["root"]: st["vhold"] = (ov["root"], now)
            else: st.pop("vhold", None)
            if now - st["vjam"] > VEH_JAM_REPLAN_S and not st.get("vjam_plan"):
                st["vjam_plan"] = True; st["path"] = None; st["job"] = None; st["goal"] = None; self.ctx.inc("crew_vavoid_replan")
            if now - st["vjam"] > VEH_UNJAM_S and now >= st.get("back_until", 0):
                od_ = self.driver_of(ov); ours_ = od_ is not None and self.ctx.bots.get(od_) is not None
                if (not ours_) or str(v["root"]) < str(ov["root"]):
                    st["back_until"] = now + 1.5; st["back_why"] = "drive"; st["back_dir"] = -1.0 if thr > 0 else 1.0; st["back_steer"] = -steer; st["vjam"] = now; st["vjam_plan"] = False; self.ctx.inc("crew_vunjam")
                else: self.ctx.inc("crew_vavoid_wait")
            return 0.0, steer
        st.pop("vjam_plan", None); st.pop("vhold", None)
        return thr, steer
    def sol_speed(self, e, x, z, now):
        """v59z63: ground speed of soldier target e from its positions >= 0.5 s apart (the previous estimate until then; 99 until known)"""
        h = self.__dict__.setdefault("_solsp", {}); r = h.get(e)
        if r is None or now - r[2] > 5.0: h[e] = (x, z, now, 99.0); return 99.0
        if now - r[2] >= 0.5: sp_ = math.hypot(x - r[0], z - r[1]) / (now - r[2]); h[e] = (x, z, now, sp_); return sp_
        return r[3]
    def mine_ahead(self, i, v, st, x, z, hull, thr, steer, t, now):
        """v59z63 (USER s8t132: 'Vehicles should be aware of friendly mines so they don't run into them and explode'). The planner blocks own /
        known mines (MINE_R) only at planning time - a mine laid after the plan, a corner cut on the way, or a backing move crossed them. A mine
        of mines_for(t) in the corridor ahead (direction of travel, half footprint + MINE_LANE_M either side, MINE_LOOK_M + MINE_LOOK_T x speed)
        -> steer away from it (coast above 6 m/s); within the stopping distance -> brake; then a new plan around it (once per mine) [D]"""
        if thr == 0.0 or v.get("vtype") in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber") or (self.naval is not None and self.naval.is_ship(v)): return thr, steer
        ms = self.mines_for(t)
        if not ms: return thr, steer
        spd_ = st.get("spd", 0.0); fwd = hull if thr > 0 else hull + 180.0
        fx_, fz_ = math.sin(math.radians(fwd)), math.cos(math.radians(fwd)); rx_, rz_ = fz_, -fx_
        look = MINE_LOOK_M + MINE_LOOK_T * spd_; half = self.veh_size(v) * 0.6 + MINE_LANE_M; best = None
        ask_ = st.get("mw_pts") if self.mway is not None and st.get("path") and st.get("wayout") is None and st.get("gvw") is None and st.get("back_until", 0) <= now else None   # s8t432 MINEWAY: mines on its route - it stops short of them by itself, no steering off the road
        for mx, mz in ms:
            dx, dz = mx - x, mz - z
            if abs(dx) > look + 5.0 or abs(dz) > look + 5.0: continue
            a_ = dx * fx_ + dz * fz_; c_ = dx * rx_ + dz * rz_
            if ask_ and a_ >= MINE_STOP_M + MINE_STOP_T * spd_ and (round(mx, 1), round(mz, 1)) in ask_: continue   # s8t432
            if 0.0 < a_ < look and abs(c_) < half and (best is None or a_ < best[0]): best = (a_, c_, mx, mz)
        if best is None: return thr, steer
        a_, c_, mx, mz = best
        stop_ = MINE_STOP_M + MINE_STOP_T * spd_
        if a_ < stop_:
            thr = (-1.0 if thr > 0 else 1.0) if spd_ > 1.5 else 0.0; steer = 0.0; st["why"] = "mine stop"; self.ctx.inc("crew_mine_stop")
            if fwd != hull and st.get("back_until", 0) > now: st["back_until"] = 0.0; self.ctx.inc("crew_mine_back_cancel")   # backing onto a mine: stop backing (sim: a PanzerIV held 'back' 1 m from one)
            t0_ = st.get("mine_stop_t0")
            if t0_ is None or now - t0_ > 10.0: st["mine_stop_t0"] = now
            elif now - t0_ > MINE_BACK_S and spd_ <= 1.5 and fwd == hull:   # held in front of it: back off, steering away (the next plan goes round)
                st["back_until"] = now + 2.0; st["back_why"] = "drive"; st["back_dir"] = -1.0; st["back_steer"] = (1.0 if c_ > 0 else -1.0) * self._sign(v, -1); st["mine_stop_t0"] = None
                st["path"] = None; st["job"] = None; st["goal"] = None; self.ctx.inc("crew_mine_back")
        else:
            away = -1.0 if c_ > 0 else 1.0   # mine to the right (c > 0) -> turn left; heading sign as vehicle_avoid
            steer = away * self._sign(v, 1) if thr > 0 else away * self._sign(v, -1)   # reversing: as vehicle_avoid (learned reverse sign)
            thr = 0.0 if spd_ > 6.0 else thr; st["why"] = "mine steer"; self.ctx.inc("crew_mine_steer")
        key_ = (round(mx, 1), round(mz, 1))
        if key_ not in st.setdefault("mine_replan", set()):
            st["mine_replan"].add(key_); st["path"] = None; st["job"] = None; st["goal"] = None; self.ctx.inc("crew_mine_replan")
            self.ctx.log(f"MINEAHEAD bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) spd {spd_:.1f} {'fwd' if fwd == hull else 'rev'}: mine at ({mx:.0f},{mz:.0f}) {a_:.0f} m ahead {c_:+.1f} m off - {st['why']}, re-plan")
        return thr, steer
    def veh_size(self, ov):
        """v59z35: the other vehicle's radius for avoidance: planes the half wing span (PLANE_HALF_SPAN_M), land vehicles the largest footprint
        extent (vehsize data), else VEH_SIZE_DEFAULT"""
        if ov.get("vtype") in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber"): return PLANE_HALF_SPAN_M
        fp = (self.vdata.get((ov.get("name") or "").lower()) or {}).get("footprint")
        return max(abs(q) for q in fp) if fp else VEH_SIZE_DEFAULT
    def friendly_brake(self, i, b, v, st, x, z, hull, t, thr):
        """[D] do not drive over own soldiers: a teammate within 7 m ahead (+-35 deg) while moving -> brake"""
        st["brake"] = False
        if thr != 0.0: self.yield_requests(i, v, x, z, thr, t)   # v58: ask soldiers in the drive corridor to step aside (also while braked / stopped)
        if thr == 0.0 or st["spd"] < 1.0: return False
        for j, bj in self.ctx.bots.items():
            if j == i or bj["kind"] != 2 or bj.get("veh") not in (None, "0x00000000", "0") or self.team(j) != t: continue
            dx, dz = bj["x"] - x, bj["z"] - z; d = math.hypot(dx, dz)
            if d < 7.0 and abs(wrap(hd_of(dx, dz) - (hull if thr > 0 else hull + 180.0))) < 35.0: st["brake"] = True; self.ctx.inc("crew_brake"); return True
        return False
    def amph_flank(self, v, st, n, cp, t, now, R):
        """v59z125 (USER 2026-11-17: 'The kubelwagon and LVT's can drive on water, so make sure they utilize this to flank and hit points from/in
        the rear'): for an amphibious vehicle more than AMPH_FLANK_MIN_M from objective n, an approach point R m from the point at a bearing
        offset (0, +-60, +-90, +-120, 180 deg from the direct line) that has water within AMPH_WET_M (it arrives over the water) - fewest known
        enemies within AMPH_ENEMY_M first, then the largest offset (rear / flank before head-on). None = no such point (or head-on wins).
        Chosen once per objective [D]."""
        if not self.amphibious(v) or self.nav is None or not hasattr(self.nav, "is_wet"): return None
        c = st.get("amph_fl")
        if c and c[0] == n: return c[1]
        x, z = v["x"], v["z"]; dcp = math.hypot(cp[0] - x, cp[1] - z)
        if dcp < AMPH_FLANK_MIN_M: st["amph_fl"] = (n, None); return None
        base = hd_of(x - cp[0], z - cp[1]); known = [e for e in self.known_enemies(t, now)]; best = None; cand_ = []
        ring_ = [(AMPH_WET_M * math.sin(math.radians(a_)), AMPH_WET_M * math.cos(math.radians(a_))) for a_ in range(0, 360, 45)] + [(0.0, 0.0)]
        for off in (0, 60, -60, 90, -90, 120, -120, 180):
            a = math.radians(base + off); px, pz = cp[0] + math.sin(a) * R, cp[1] + math.cos(a) * R
            try: wet_ = any(self.nav.is_wet(px + dx_, pz + dz_) for dx_, dz_ in ring_)
            except Exception: wet_ = False
            if not wet_: continue
            sc = (sum(1 for e in known if math.hypot(e[0] - px, e[1] - pz) < AMPH_ENEMY_M), -abs(off))
            if AMPHREACH_ON: cand_.append((sc, (px, pz), off)); continue
            if best is None or sc < best[0]: best = (sc, (px, pz), off)
        for q_ in sorted(cand_, key=lambda q: q[0]):   # s8t429 AMPHREACH
            w_ = q_[2] == 0 or self._amph_way(v, n, q_[1], cp, now)
            if w_ is None: return None   # (one search per loop: the rest next time)
            if w_: best = q_; break
            self.ctx.inc("crew_amph_noway")
        ap = best[1] if best and best[2] != 0 else None
        st["amph_fl"] = (n, ap)
        if ap is not None:
            self.ctx.inc("crew_amph_flank")
            self.ctx.log(f"AMPHFLANK {v['name']} -> {n}: approach over the water from ({ap[0]:.0f},{ap[1]:.0f}), {best[2]:+d} deg off the direct line ({best[0][0]} known enemies near it)")
        return ap
    def _amph_way(self, v, n, p, cp, now=None):
        """s8t429 AMPHREACH (USER 2026-12-12 pic 4: 'this NVA APC was stuck'. FACT [V log + replay 11:34-11:36]: the T63 APC got the approach point (1232,986) of
        Helicopter_Valley - the river bed of a canyon whose walls it cannot climb; the only land way from there is ~610 points long; it ran against the
        wall 6 times until it was shot): True when a way leads from the approach point p to the control point, at most AMPH_WAY_F x the straight line +
        AMPH_WAY_M long (kept per point for the round) [D]"""
        if self.vn is None: return True
        c = self.__dict__.setdefault("_amphw", {}); k = (n, round(p[0] / 8.0), round(p[1] / 8.0), (v.get("name") or "").lower())
        if isinstance(c.get(k), bool): return c[k]
        if now is not None and self.__dict__.get("_amphw_t") == now: return None
        self._amphw_t = now; ok = True   # (a slice of 300 cells per loop, ~ 20 ms)
        try:
            if k not in c: c[k] = [self.vn.start(p[0], p[1], cp[0], cp[1], None, max_total=AMPH_WAY_EXP, amph=True, solid=self._solid(v)), 0]
            j = c[k][0]
            if j is not None and not j.get("done"):
                self.vn.step(j, 300); c[k][1] += 1
                if not j.get("done") and c[k][1] < 20: return None
            pth = j.get("path") if j is not None else None; d = math.hypot(cp[0] - p[0], cp[1] - p[1])
            if not pth: ok = False; L = None
            else:
                L = math.hypot(pth[0][0] - p[0], pth[0][1] - p[1]) + sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pth, pth[1:])); e_ = math.hypot(pth[-1][0] - cp[0], pth[-1][1] - cp[1])
                ok = L <= AMPH_WAY_F * d + AMPH_WAY_M and e_ < 40.0
            if not ok: self.ctx.log(f"AMPHFLANK {v.get('name')} -> {n}: no way from the water at ({p[0]:.0f},{p[1]:.0f}) to the point ({'none found' if L is None else f'{L:.0f} m'} for {d:.0f} m) - not this side")
        except Exception as e_: self.ctx.inc("crew_amphreach_exc"); self.ctx.log(f"AMPHREACH exception {e_!r}") if self.ctx.stats["crew_amphreach_exc"] <= 3 else None
        c[k] = ok; return ok
    def wet_route(self, i, b, pl, now):
        """v59z129 AMPHIBIOUS RIDES FIRST (USER Hellendoorn 21:19: 'bots should still swim, but when given the option, they should prefer taking
        the LVT/Schwimmwagen/any amphibious vehicle'. FACTS [V log / replay]: 3 bots swam 60-105 s (round report) while an LVT4 stood at the
        Allied base with 'transport: 0 passengers aboard' 7x; the human crossed that river in the LVT): True when the straight line from bot i to
        the point of its OBJ plan runs WET_ROUTE_M or more over wet walking-map cells (nav.is_wet, 4 m steps); cached WET_ROUTE_S [D]"""
        r_ = False; cp_ = (pl or {}).get("cp"); cps = self.cp_list() if self.nav is not None and hasattr(self.nav, "is_wet") else {}
        # v59z219 (FACT [V Mimoyecques 23:50:59-23:51:08]: asked before the bot had an objective this cached 'no water on the way' for 5 s - 16 of 17
        # Allied bots got their first boat seat 5-6 s after their first line, the 'trapped in a craft' rule fired after 4 s): no point = no answer kept,
        # and the cached answer holds for the same point only
        if cp_ not in cps: return False
        c_ = self.__dict__.setdefault("_wetr", {}).get(i)
        if c_ is not None and now - c_[0] < WET_ROUTE_S and c_[2] == cp_: return c_[1]
        if cp_ in cps:
            tx, tz = cps[cp_][0], cps[cp_][1]; d = math.hypot(tx - b["x"], tz - b["z"]); n = int(d // 4.0); w = 0
            for k_ in range(1, n):
                f_ = k_ / n
                if self.nav.is_wet(b["x"] + (tx - b["x"]) * f_, b["z"] + (tz - b["z"]) * f_): w += 1
            r_ = w * 4.0 >= WET_ROUTE_M
        self._wetr[i] = (now, r_, cp_)
        if r_: self.ctx.inc("board_wet_route")
        return r_
    def amphibious(self, v):
        """v59z125: the vehicle floats (vehicles_<mod>.json 'amphibious' = a FloatingBundle in its template tree, tools/vehcrew.py)"""
        return bool(self.data(v).get("amphibious"))
    def water_ahead(self, v, x, z, thr, steer=0.0, quiet=False):
        """v58d (USER 2026-11-02 s7t25: tanks drove into the water and blew up - most land vehicles are not amphibious). FACTS s7t25: the M10
        (bot12) and an M3 Grant (bot20) left the open bank (bank terrain 72.3 / 73.1 vs water level 72.0) while halted-facing ('face': full
        throttle + full steer) / following a path, into tank-map-blocked cells and on into the river; the game's own Tank0 search map is built
        with waterDepth 0 (AIpathFinding.con). Rule [D]: no throttle when the point WATER_PROBE_M + speed x 1 s beyond the hull end in the
        direction of travel (forward / reverse) is a wet cell (walking-map wet mask, terrain > 0.2 m under the water level) - unless the vehicle
        is ON_DECK_M above the water (a bridge deck over wet cells)."""
        nv = self.nav
        if nv is None or not hasattr(nv, "is_wet") or nv.wl is None: return False
        if self.amphibious(v): self.ctx.inc("crew_water_amph"); return False   # v59z125: it floats
        if v.get("y") is not None and v["y"] - nv.wl > ON_DECK_M: return False
        n_ = math.hypot(v.get("fx", 0.0), v.get("fz", 0.0))
        if n_ < 1e-6: return False
        sg = 1.0 if thr > 0 else -1.0; fx, fz = sg * v["fx"] / n_, sg * v["fz"] / n_
        hz = getattr(self.ctx, "hazards", None); fp = (hz.fp.get((v.get("name") or "").lower()) if hz else None) or (-1.8, 1.8, -3.0, 4.3)
        end = fp[3] if sg > 0 else -fp[2]
        # v58p (s7t39: a Grant turning on full steer + throttle on the bank, centre 0.1 m from the water, went in; only the hull axis was probed):
        # + the leading corners WATER_CORNER_M beyond the hull end and side, and while turning (|steer| > TURN_STEER) the hull sides and the
        # trailing corners (a pivoting hull sweeps them outward) [D]
        lx, lz = fz, -fx; hw = max(abs(fp[0]), abs(fp[1])); rear = -fp[2] if sg > 0 else fp[3]
        pts = [(fx * d_, fz * d_, d_) for d_ in (end + 1.0, end + WATER_PROBE_M + max(0.0, v.get("speed", 0.0)))]
        for s_ in (-1.0, 1.0):
            pts.append((fx * (end + WATER_CORNER_M) + lx * s_ * (hw + WATER_CORNER_M), fz * (end + WATER_CORNER_M) + lz * s_ * (hw + WATER_CORNER_M), end + WATER_CORNER_M))
            if abs(steer) > TURN_STEER:
                pts.append((lx * s_ * (hw + WATER_CORNER_M), lz * s_ * (hw + WATER_CORNER_M), hw + WATER_CORNER_M))
                pts.append((-fx * (rear + WATER_CORNER_M) + lx * s_ * (hw + WATER_CORNER_M), -fz * (rear + WATER_CORNER_M) + lz * s_ * (hw + WATER_CORNER_M), rear + WATER_CORNER_M))
        # v59z139 BRIDGES (USER FH Fall Weiss: 'tanks sitting on the bank of the rivers'. FACTS [V Tank0Level0Map.raw + Heightmap.raw]: the game's
        # own vehicle map is open over water at exactly the three bridges of the map (2.1-3.6 m deep below them - no ford), nowhere else; [V game
        # logs v59z118 / v59z121] 'VWATER 7tp at (280,490): wet ahead - no throttle' for 457 s at the stone bridge, the deck only 1 m above the
        # water so the ON_DECK_M rule never held): a wet point the 1 m vehicle map marks open is a deck, not water; on a deck (the hull centre or
        # an axis probe) the corner probes over the side are not water stops either [D]
        vn_ = self.vn
        deck_ = (lambda px, pz: vn_ is not None and nv.is_wet(px, pz) and vn_.fine_open(px, pz))
        axis_n = 2
        on_deck = deck_(x, z) or any(deck_(x + ox_, z + oz_) for ox_, oz_, _ in pts[:axis_n])
        for pi_, (ox_, oz_, d_) in enumerate(pts):
            if pi_ >= axis_n and on_deck: continue
            if nv.is_wet(x + ox_, z + oz_) and not deck_(x + ox_, z + oz_):
                if quiet: return True
                self.ctx.inc("crew_water_stop")
                if self.n_log < 600 and self.__dict__.setdefault("_wlog", {}).get(v["root"], -1e9) < time.time() - 10.0:
                    self._wlog[v["root"]] = time.time(); self.n_log += 1
                    self.ctx.log(f"VWATER {v['name']} at ({x:.1f},{z:.1f}) y {v.get('y', 0):.1f}: wet {d_:.1f} m {'ahead' if sg > 0 else 'behind'} - no throttle that way")
                return True
        return False
    def yield_requests(self, i, v, x, z, thr, t):
        """v58 (USER 2026-11-02 s7t23: infantry should get out of the way of vehicles - jams on the Cassino bridge, infantry blocked the tanks; the
        tank's friendly_brake stops it and nobody moved). Every on-foot brain teammate inside the corridor the vehicle wants to drive (YIELD_AHEAD_M
        ahead of its centre, half hull width + YIELD_CLEAR_M either side) gets a request: ctx.yreq[j] = (time, vx, vz, dir x, dir z, half width,
        signed lateral offset); bf42brain.yield_pass turns it into a short side-step [D]."""
        n_ = math.hypot(v.get("fx", 0.0), v.get("fz", 0.0))
        if n_ < 1e-6: return
        sg = 1.0 if thr > 0 else -1.0; fx, fz = sg * v["fx"] / n_, sg * v["fz"] / n_
        hz = getattr(self.ctx, "hazards", None); fp = (hz.fp.get((v.get("name") or "").lower()) if hz else None) or (-1.8, 1.8, -3.0, 4.3)
        hw = max(-fp[0], fp[1]); front = fp[3] if sg > 0 else -fp[2]
        yr = self.ctx.__dict__.setdefault("yreq", {}); now = time.time()
        for j, bj in self.ctx.bots.items():
            if j == i or bj.get("kind") != 2 or bj.get("veh") not in (None, "0x00000000", "0") or bj.get("x") is None or self.team(j) != t: continue
            dx, dz = bj["x"] - x, bj["z"] - z
            if abs(dx) > YIELD_AHEAD_M + 5.0 or abs(dz) > YIELD_AHEAD_M + 5.0: continue
            al = dx * fx + dz * fz; lat = dx * fz - dz * fx
            if 0.0 < al < front + YIELD_AHEAD_M and abs(lat) < hw + YIELD_CLEAR_M and abs(bj.get("y", 0.0) - v.get("y", 0.0)) < 2.5:
                yr[j] = (now, x, z, fx, fz, hw, lat, v.get("name")); self.ctx.inc("crew_yield_req")
    def ctl_drive(self, i, s, thr, steer, now, look=0.0, fire=0, ly=0.0):
        s["thr"], s["steer"] = thr, steer
        lk, fr, l_y = s.get("look", look), s.get("fire", fire), s.get("ly", ly)
        self.ctx.send(f"ctl {i} {thr:.2f} {lk:.3f} {CTL_MS_V} {fr} {l_y:.3f}")   # s8t427 SMOOTHDRIVE: part throttle
        if s.get("ctlx0") is None or abs(steer - s["ctlx0"]) > 0.05 or now - s.get("ctlx0_t", 0) > 0.5:
            s["ctlx0"] = steer; s["ctlx0_t"] = now; self.ctx.send(f"ctlx {i} 0 {steer:.2f}")
        c23 = s.get("coax", 0)
        if s.get("ctlx23") != c23: s["ctlx23"] = c23; self.ctx.send(f"ctlx {i} 23 {c23}")
        s["fire"] = 0
    # ---- steer sign learning (VCAL) ----
    def _sign(self, v, gear):
        c = self.cal.get(((v.get("name") or "").lower(), "steer+" if gear >= 0 else "steer-"))
        return c[0] if c else 1.0
    def _learn_steer(self, st, v, rate, now):
        s = st.get("cmd_steer", 0.0); thr = st.get("cmd_thr", 0.0)
        if abs(s) < 0.8 or abs(rate) < 6.0: return
        if now - st.get("cmd_since", now) < CAL_HOLD_S: self.ctx.inc("vcal_skip_hold"); return   # v53h: the hull still turns from the previous command
        key = ((v.get("name") or "").lower(), "steer+" if thr >= 0 else "steer-")
        obs = 1.0 if (rate > 0) == (s > 0) else -1.0          # +steer raised the heading -> +1
        c = self.cal.setdefault(key, [1.0, 0, 0])
        if obs == c[0]: c[1] += 1
        else:
            c[2] += 1
            nf = c[3] if len(c) > 3 else 0   # v53h: every flip of this key doubles the disagreements the next one needs (offline sim: a hull that keeps
            if c[2] >= CAL_FLIP_N * (2 ** nf) and c[2] > c[1]:   # turning whatever the command still flipped 3x in 4 s with the hold rule alone; now 1x)
                c[0], c[1], c[2] = obs, c[2], 0; self.ctx.inc("vcal_flip")
                if len(c) > 3: c[3] += 1
                else: c.append(1)
        if (obs == c[0] and c[1] in (3, 20, 100)) or (obs != c[0] and c[2] == CAL_FLIP_N * (2 ** (c[3] if len(c) > 3 else 0))): self.ctx.log(f"VCAL {key[0]} {key[1]}: steer {s:+.2f} -> heading rate {rate:+.1f} deg/s; sign now {c[0]:+.0f} (agree {c[1]}, disagree {c[2]})")
    def save_learned(self):
        """v54c: called at brain stop - merge this round's vehicle stuck cells / drive-throughs into Maps/<level>/vnav_learned.json"""
        if getattr(self, "vdrv", None) is not None:   # v59z215
            try: self.vdrv.save(); self.ctx.log("VDRIVE turn gains " + (" ".join(f"{k}:{q[0]:.2f}/{q[1]}" for k, q in sorted(self.vdrv.g.items())) or "none"))
            except Exception as e_: self.ctx.log(f"VDRIVE gains not saved {e_!r}")
        return self.vn.save_learned(self.learn_path) if self.vn else None
    # ---------------------------------------------------------------- missions
    def breakout(self, st, v, t, role, now):
        """v59z52 (USER s8t97: 'Tanks still didn't leave the beach ... we are going in circles on the tanks'. FACTS [V s8t97 log]: Sherman bot24 drove
        4 min (22:55:15-22:59:01) inside x 800-845 / z 1064-1125 next to its spawn: goals came from TANKFM (squads pinned on the beach: 21 goals all on
        the beach), infantry seek (4281 ticks), elevation moves (8656 ticks) and urban waits (1072) - all local; the player's Sherman drove the
        same beach to the airfield (1106,926) in 85 s (HUMANVEH 22:56:47-22:58:12) and bot24 later drove 250 m there in 70 s to repair - the route
        exists). A tank within BREAKOUT_M of where it was first driven is BREAKING OUT: it heads for its objective; local goals (elevation, seek,
        tank support) count only if they bring it nearer the objective, and no waits. -> (objective name, (x, z)) or None"""
        if role != "tank" or st.get("home") is None: return None
        dh_ = math.hypot(v["x"] - st["home"][0], v["z"] - st["home"][1])
        # v59z60 (USER s8t130 pic 1: 'tanks still get stuck on this slope and can't pass'. FACT [V s8t130 VDRV bot21 / bot26 01:14:50-01:16:01]: on the ridge
        # at (890-921, 958-980), 148 m from their start, both flipped every 2-4 s between the breakout goal BigBASE (1086,918) and goals back to the beach
        # (773,1035) / (794,1070) / (822,1074) - in and out of the 150 m breakout radius - with rev_turn / back manoeuvres on the slope, VSTUCK 9x): a
        # breakout that started stays on until BO_HYST_M beyond the radius (or the objective is reached / ours) [D]
        lim_ = BREAKOUT_M + (BO_HYST_M if st.get("bo_on") else 0.0)
        if BOWET_ON and dh_ > lim_:   # s8t365 BOWET (rules at BOWET_ON): a shore breakout holds BO_WET_HOLD_S past the last wet cell
            if self.near_water(st, v, now): st["bo_wet_t"] = now
            elif not (st.get("bo_on") and now - st.get("bo_wet_t", -1e9) < BO_WET_HOLD_S): st["bo_on"] = False; return None
            else: self.ctx.inc("crew_bowet_hold")
        elif dh_ > lim_ and not self.near_water(st, v, now): st["bo_on"] = False; return None   # v59z58: still on the beach -> still breaking out
        c_ = st.get("bo_c")
        if c_ is None or now - c_[0] > 2.0:
            n_, cp_ = self.objective(t, v, role, now); c_ = st["bo_c"] = (now, n_, cp_)
        if c_[2] is None or (self.cps is not None and self.cps.owner.get(c_[1]) == t): st["bo_on"] = False; return None
        if math.hypot(c_[2][0] - v["x"], c_[2][1] - v["z"]) < BREAKOUT_OBJ_M: st["bo_on"] = False; return None
        st["bo_on"] = True
        return c_[1], (c_[2][0], c_[2][1])
    def near_water(self, st, v, now):
        """v59z58 (USER s8t112: 'US Shermans again, stalled on the beaches ... the tanks main priority on the beach should be to get off the beach and
        engage from preferable positions'): a wet walking-map cell within BEACH_M (8 bearings x 3 rings), cached BEACH_CACHE_S per vehicle [D]"""
        c_ = st.get("nw_c")
        if c_ is not None and now - c_[0] < BEACH_CACHE_S: return c_[1]
        r_ = False; nv = self.nav
        if nv is not None and hasattr(nv, "is_wet"):
            for d_ in (BEACH_M / 3.0, 2.0 * BEACH_M / 3.0, BEACH_M):
                for a_ in range(0, 360, 45):
                    if nv.is_wet(v["x"] + d_ * math.sin(math.radians(a_)), v["z"] + d_ * math.cos(math.radians(a_))): r_ = True; break
                if r_: break
        st["nw_c"] = (now, r_); return r_
    def armour_stops_breakout(self, tgt, x, z):
        """v59z58: while breaking out only an enemy TANK / TD within BO_ARMOUR_M halts the tank to fight it from cover; jeeps, scout cars, APCs,
        guns and farther armour are fought on the move (FACT s8t112: Sherman bot44 sat at (835.7,1043.9) on the beach exit, hull pitch +18-20,
        cover goals 2-8 m away, CREWTGT 'BlackMedal armour 82-108 m' - a scout car) [D]"""
        if not tgt.get("armour") or tgt["key"] not in self.veh.v: return False
        ev = self.veh.v[tgt["key"]]
        return self.role(ev) in ("tank", "td") and math.hypot(ev["x"] - x, ev["z"] - z) < BO_ARMOUR_M
    def _progress(self, bo, g, x, z):
        """v59z52: goal g brings the tank no farther from the breakout objective than it is now (+ PROGRESS_TOL_M)"""
        if bo is None or g is None: return True
        return math.hypot(g[0] - bo[1][0], g[1] - bo[1][1]) <= math.hypot(x - bo[1][0], z - bo[1][1]) + PROGRESS_TOL_M
    def order_life(self, st, x=None, z=None):
        """v59z141 (1): seconds the current cmd_goal lives from its write time: TANKFM_GOAL_S for a squad pairing, CMD_GOAL_S + the distance
        when first seen / CMD_TRIP_MPS for an order ('cmd' / 'player'), CMD_GOAL_S otherwise"""
        cg_ = st.get("cmd_goal"); src_ = st.get("cmd_goal_src")
        if cg_ is None: return 0.0
        if src_ == "tankfm": return TANKFM_GOAL_S
        if src_ not in ("cmd", "player"): return CMD_GOAL_S
        if st.get("cg_seen") != cg_ and x is not None:
            st["cg_seen"] = cg_; st["cg_d0"] = math.hypot(cg_[0] - x, cg_[1] - z)
        return CMD_GOAL_S + (st.get("cg_d0", 0.0) / CMD_TRIP_MPS if st.get("cg_seen") == cg_ else 0.0)
    def order_live(self, st, now):
        """v59z141: an order ('cmd' / 'player') that has not run out (tactics: the squad pairing does not overwrite it)"""
        cg_ = st.get("cmd_goal")
        return cg_ is not None and st.get("cmd_goal_src") in ("cmd", "player") and now - cg_[2] < self.order_life(st)
    def order_goal(self, st, x, z, now):
        """v59z141 (2): the live order / squad-pairing goal of this tank, or None"""
        cg_ = st.get("cmd_goal")
        if cg_ is None or st.get("cmd_goal_src") not in ("cmd", "player", "tankfm", "tanksolo"): return None
        if now - cg_[2] > self.order_life(st, x, z) or math.hypot(cg_[0] - x, cg_[1] - z) < CMD_GOAL_REACH_M: return None
        return cg_
    def _order_log(self, i, v, st, now, state, why, force=False):
        """v59z158 diagnostic (USER 2026-11-22: 'add that log line'. FACT [V log 22:06-22:38]: 29 of 80 GOALFLIP lines were a tank's order
        (cmd:cmd) <-> a hull-down cover move, the order back within 1-3 s; [V code] tank_mission follows the order only while no target is
        SEEN - a seen target sends it to the cover / halt branch without dropping the order): CMDORDER line when the order's state changes
        (followed / set aside / dropped, with the reason), at most one per vehicle per 1 s unless dropped (the next line counts the changes in between);
        crew_order_<state> counts every change; 1500 lines at most"""
        cg_ = st.get("cmd_goal")
        if cg_ is None or st.get("ord_state") == state: return
        prev_ = st.get("ord_state"); st["ord_state"] = state; self.ctx.inc("crew_order_" + state.replace(" ", "_")); st["ord_chg"] = st.get("ord_chg", 0) + 1
        if state == "dropped": st["ord_state"] = None
        if not force and now - st.get("ord_log_t", -1e9) < 1.0: return
        st["ord_log_t"] = now; nchg_ = st.pop("ord_chg", 1)
        if self.__dict__.setdefault("_ord_n", 0) >= 1500: return
        self._ord_n += 1
        self.ctx.log(f"CMDORDER bot{i} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}): order ({cg_[0]:.0f},{cg_[1]:.0f}) [{st.get('cmd_goal_src')}] {now - cg_[2]:.0f} s old, "
                     f"{math.hypot(cg_[0] - v['x'], cg_[1] - v['z']):.0f} m away - {state}{(': ' + why) if why else ''} (was {prev_ or 'new'}{f'; {nchg_} changes since the last line' if nchg_ > 1 else ''})")
    def _gs(self, st, src, goal):
        """v59z118: names the rule that produced this drive goal (VDRV 'src', GOALFLIP) -> the goal"""
        st["gsrc"] = src; return goal
    def _goal_commit(self, st, goal, v, now, src=None):
        """v59z79 (USER Tobruk test s8t148: the Tiger 'drives in circles sometimes, often is spinning'. FACTS [V s8t148 VDRV / VPLAN bot2]: once in
        contact its drive goal changed about every 5 s - 21:18:19-21:19:32 fourteen goals: the objective (2217,843), tank-with-squad points 200 m
        south, hull-down spots 8-24 m off that moved with the threat, elevation moves, armour orders; 46 route plans in the round; heading 130,
        145, 173, -169, 150, 36, 43, 65, 58, 90, 159, -135, 39, -114, 179 in 70 s on 44 m of ground, hp 125 -> 107; 21:22:23-21:23:18 the same
        on 10 m, hp 123 -> 93. tank_mission is a chain of ~20 rules re-read every tick): a goal that needs a new direction is HELD for
        GOAL_COMMIT_S. Passing at once: a halt (the caller), the same goal moved less than GOAL_SAME_M, a goal within GOAL_SAME_DEG of the held
        one's bearing, any goal once the held one is reached. Back-offs (AT soldier, explosive pack, stuck) do not come through here [D]."""
        x, z = v["x"], v["z"]; c = st.get("gc")
        if GOALROUTE_ON and c is not None and (st.get("gr_cp") or (None,))[0] == c[2] and not ((st.get("gr_trip") or (None,))[0] == c[2] and st["gr_trip"][3]):
            try: self._gr_measure(st, v, c, now)   # s8t361 GOALROUTE (rule at GOALROUTE_ON): a tank's trip is measured once its route is known
            except Exception: self.ctx.inc("crew_goalroute_exc")
        # v59z118 (USER 2026-11-16, third note of this kind: vehicles 'just stop and circle around, move back and forth'. FACTS [V log, 13.6 min FH
        # Fall Weiss, VDRV 5 s samples]: a tank's goal jumped more than 30 m in 331 of 1331 samples (PanzerII 31 %, 7tp 17 %; bot1: 57 new
        # directions in 11 min), 98 of them back to a goal it had left less than 45 s before; replaying those goals through this rule: 8 s -> 290
        # direction changes, 15 s -> 227 [estimate]): held GOAL_COMMIT_S 15 s; goals from GOAL_URGENT sources and orders pass at once [D]
        urgent = src is not None and (src in GOAL_URGENT or (src.startswith("cmd:") and src not in ("cmd:tankfm", "cmd:tanksolo")))
        if c is not None and st.get("narrow") and st.get("path") and math.hypot(c[0] - x, c[1] - z) >= GOAL_REACH_M and math.hypot(c[0] - goal[0], c[1] - goal[1]) > GOAL_SAME_M:
            # v59z139 (sim bridge_cross FACT: the 7tpTwin's goal went overwatch -> seek (302,504) -> seek (338,594) at the bridge mouth; each new
            # direction turned it across the 7 m lane into the water rule, 'VWATERHOLD ... hd 95' 5x): in a narrow passage the held goal stays
            # until the route leaves the passage, urgent goals included (back-offs do not come through here) [D]
            self.ctx.inc("crew_narrow_keep"); st["gsrc"] = "held:" + str(st.get("gc_src")); return (c[0], c[1])
        # v59z181 FLIP GUARD (USER 2026-11-24: tanks 'go back and forth' / 'turn in place and expose themselves'. FACTS [V 23:47-00:08 log]: 56 GOALFLIP
        # lines, 30 of them back to a goal left 0-6 s before; pairs cover <-> cmd:cmd, cmd:cmd <-> close, cmd:tanksolo <-> td, breakout -> cover - urgent
        # sources (cover, orders) pass the commitment at once both ways, and a goal behind the hull is a turn on the spot; 32 rev_turn VDRV samples):
        # a goal within 15 m of one this vehicle left less than FLIP_GUARD_S ago does not replace a held goal younger than FLIP_GUARD_S - urgent or not;
        # the repair pad excepted [D]
        # s8t342 review: the long span never holds a player's order; neither span holds a goal the planner found unreachable (goal_bad: the stuck hull
        # would keep a dead goal for 40 s)
        fg_ = FLIP_STUCK_S if FLIPSTUCK_ON and src != "cmd:player" and now - st.get("stuck_t", -1e9) < FLIP_STUCK_S else FLIP_GUARD_S   # s8t342 (rule at FLIP_STUCK_S)
        cage_ = (now - max(c[2], st.get("gc_sw", -1e9))) if (c is not None and FLIPBRG_ON) else (now - c[2] if c is not None else 0.0)   # s8t367 flipbrg: a same-bearing swap restarts the age
        if c is not None and src != "repair" and cage_ < fg_ and not (FLIPSTUCK_ON and self.goal_bad(st, (c[0], c[1]), now)) and math.hypot(c[0] - goal[0], c[1] - goal[1]) > GOAL_SAME_M and math.hypot(c[0] - x, c[1] - z) >= GOAL_REACH_M \
                and any(now - q[2] < fg_ and math.hypot(q[0][0] - goal[0], q[0][1] - goal[1]) < 15.0 for q in st.get("g_hist") or []):
            self.ctx.inc("crew_goal_flip_held" if fg_ == FLIP_GUARD_S else "crew_goal_flip_held_stuck"); st["gsrc"] = "held:" + str(st.get("gc_src"))
            if now - c[2] >= fg_:   # s8t367 flipbrg: held only because of the same-bearing swap
                self.ctx.inc("crew_flipbrg_held")
                if self.ctx.rn("crew_flipbrg_held") <= 40 and now - st.get("fb_log", -1e9) > 20.0:
                    st["fb_log"] = now
                    self.ctx.log(f"FLIPBRG {v.get('name', '?')} at ({x:.0f},{z:.0f}): keeps ({c[0]:.0f},{c[1]:.0f}) [{st.get('gc_src')}] - ({goal[0]:.0f},{goal[1]:.0f}) [{src}] was left {now - st['gc_sw']:.0f} s ago by a same-bearing swap")
            return (c[0], c[1])
        rev_ = c is not None and st.get("spd", 0.0) >= GOAL_REV_SPD and abs(wrap(hd_of(goal[0] - x, goal[1] - z) - hd_of(c[0] - x, c[1] - z))) > GOAL_REV_DEG   # v59z141 (3): only while driving
        if GOALROUTE_ON and c is not None and not urgent and now - c[2] >= (GOAL_REV_S if rev_ else GOAL_COMMIT_S) and math.hypot(c[0] - x, c[1] - z) >= GOAL_REACH_M \
                and math.hypot(c[0] - goal[0], c[1] - goal[1]) > GOAL_SAME_M and abs(wrap(hd_of(goal[0] - x, goal[1] - z) - hd_of(c[0] - x, c[1] - z))) > GOAL_SAME_DEG:
            # s8t361 GOALROUTE (USER 2026-12-06 Wake test: fix them all; facts / rule at GOALROUTE_ON): past the old hold a tank's goal stays for its trip
            if now - c[2] < self._goalroute(st, goal, v, now, src, c, GOAL_REV_S if rev_ else GOAL_COMMIT_S):
                self.ctx.inc("crew_goalroute_held"); st["gsrc"] = "held:" + str(st.get("gc_src")); return (c[0], c[1])
        if c is not None and not urgent and now - c[2] < (GOAL_REV_S if rev_ else GOAL_COMMIT_S) and math.hypot(c[0] - x, c[1] - z) >= GOAL_REACH_M:
            if math.hypot(c[0] - goal[0], c[1] - goal[1]) <= GOAL_SAME_M or abs(wrap(hd_of(goal[0] - x, goal[1] - z) - hd_of(c[0] - x, c[1] - z))) <= GOAL_SAME_DEG:
                if FLIPBRG_ON and math.hypot(c[0] - goal[0], c[1] - goal[1]) > GOAL_SAME_M and src != st.get("gc_src"): st["gc_sw"] = now; self.ctx.inc("crew_flipbrg_swap")   # s8t367 flipbrg
                st["gc"] = (goal[0], goal[1], c[2]); st["gc_src"] = src; return goal
            self.ctx.inc("crew_goal_held_rev" if rev_ and now - c[2] >= GOAL_COMMIT_S else "crew_goal_held"); st["gsrc"] = "held:" + str(st.get("gc_src")); return (c[0], c[1])
        if urgent and c is not None and math.hypot(c[0] - goal[0], c[1] - goal[1]) > GOAL_SAME_M: self.ctx.inc("crew_goal_urgent")
        if c is None or math.hypot(c[0] - goal[0], c[1] - goal[1]) > GOAL_SAME_M: self.ctx.inc("crew_goal_new")
        st["gc"] = (goal[0], goal[1], now if (c is None or math.hypot(c[0] - goal[0], c[1] - goal[1]) > GOAL_SAME_M) else c[2]); st["gc_src"] = src
        if st["gc"][2] == now: st.pop("gc_sw", None)   # s8t367 flipbrg: a new commitment's own time counts
        if GOALROUTE_ON and st["gc"][2] == now and self.role(v) in ("tank", "td"): self._gr_mark(st, goal, now)   # s8t361 GOALROUTE: a new goal - its control point's owner now
        return goal
    def _gr_cp(self, g):
        """s8t361 GOALROUTE: the control point goal g belongs to - the nearest whose radius + GR_CP_M reaches it - or None"""
        best = None
        for n, q in (self.cp_list() or {}).items():
            d = math.hypot(q[0] - g[0], q[1] - g[1])
            if d <= (q[2] if len(q) > 2 and q[2] else 0.0) + GR_CP_M and (best is None or d < best[0]): best = (d, n)
        return best[1] if best else None
    def _gr_mark(self, st, g, t0):
        """s8t361 GOALROUTE: the held goal set at t0 -> st['gr_cp'] = (t0, its control point, that point's owner now); the trip is measured again"""
        try:
            n_ = self._gr_cp(g); st["gr_cp"] = (t0, n_, (self.cps.owner.get(n_) if (n_ is not None and self.cps is not None) else None)); st.pop("gr_trip", None)
        except Exception: self.ctx.inc("crew_goalroute_exc"); st["gr_cp"] = (t0, None, None)
    def _gr_route(self, st, v, c):
        """s8t361 GOALROUTE: (metres left to the held goal c, [(x, z, metres along)] of its route's points) - the planned path when it ends within GR_PATH_M of
        c (+ its end to c), else the straight line and no points"""
        x, z = v["x"], v["z"]; d0 = math.hypot(c[0] - x, c[1] - z); pth = st.get("path"); g = st.get("goal")
        if not pth or g is None or math.hypot(g[0] - c[0], g[1] - c[1]) > GR_PATH_M: return d0, []
        pts = []; px, pz, L = x, z, 0.0
        for p in pth:
            L += math.hypot(p[0] - px, p[1] - pz); px, pz = p[0], p[1]; pts.append((px, pz, L))
        return max(d0, L + math.hypot(c[0] - px, c[1] - pz)), pts
    def _gr_measure(self, st, v, c, now, rem_=None, pts_=None):
        """s8t361 GOALROUTE: the held goal's trip st['gr_trip'] = (c[2], seconds from c[2], metres, by route) - measured once per goal (_goal_commit
        every tick until then), again once its route turns up: elapsed + GR_F x metres left / (GR_SPEED_F x ai_max_speed), at most GR_MAX_S"""
        gt_ = st.get("gr_trip")
        if gt_ is not None and gt_[0] == c[2] and (gt_[3] or (pts_ is not None and not pts_)): return gt_
        if rem_ is None: rem_, pts_ = self._gr_route(st, v, c)
        if gt_ is not None and gt_[0] == c[2] and not pts_: return gt_
        vm_ = float((self.data(v) or {}).get("ai_max_speed") or 0.0)
        gt_ = st["gr_trip"] = (c[2], min(GR_MAX_S, (now - c[2]) + GR_F * rem_ / max(1.0, GR_SPEED_F * vm_ if vm_ > 0.0 else GR_SPEED_DEF)), rem_, bool(pts_))
        return gt_
    def _goalroute(self, st, goal, v, now, src, c, keep_s):
        """s8t361 GOALROUTE (USER 2026-12-06 Wake test: fix them all; facts / rule at GOALROUTE_ON) -> seconds from c[2] the held goal c = st['gc'] stays
        against goal (from src): keep_s (= the old hold, GOAL_COMMIT_S / GOAL_REV_S) or the trip's time. An error = keep_s"""
        try:
            s_, h_ = str(src or ""), str(st.get("gc_src") or "")
            if s_.startswith("cmd") or h_.startswith("cmd") or s_ in GR_PASS or self.role(v) not in ("tank", "td"): self.ctx.inc("crew_goalroute_pass_src"); return keep_s
            if self.goal_bad(st, (c[0], c[1]), now): self.ctx.inc("crew_goalroute_pass_bad"); return keep_s
            gc_ = st.get("gr_cp")
            if gc_ is None or gc_[0] != c[2]: self._gr_mark(st, c, c[2]); gc_ = st.get("gr_cp")
            on_ = self.cps.owner.get(gc_[1]) if (gc_[1] is not None and self.cps is not None) else gc_[2]
            if on_ != gc_[2]:   # s8t361 review GOALROUTE CP (rule at GOALROUTE_ON): taken / lost by the tank's team ends it; other team <-> neutral does not
                tm_ = self.own_team(v)
                if tm_ not in (1, 2) or (on_ == tm_) != (gc_[2] == tm_): self.ctx.inc("crew_goalroute_pass_cp"); return keep_s
                self.ctx.inc("crew_goalroute_keep_cp")
            x, z = v["x"], v["z"]; rem_, pts_ = self._gr_route(st, v, c)
            gt_ = self._gr_measure(st, v, c, now, rem_, pts_)
            if now - c[2] >= gt_[1]: return keep_s
            if now - st.get("stuck_t", -1e9) < FLIP_STUCK_S and now - c[2] >= 0.5 * gt_[1]: self.ctx.inc("crew_goalroute_pass_stuck"); return keep_s   # s8t361 review GOALROUTE STUCK
            d0_ = math.hypot(c[0] - x, c[1] - z); dn_ = math.hypot(goal[0] - x, goal[1] - z) * max(1.0, rem_ / max(1.0, d0_))   # the straight line x the held route's detour
            for px_, pz_, L_ in pts_: dn_ = min(dn_, L_ + math.hypot(goal[0] - px_, goal[1] - pz_))   # or along the route and across from a point of it
            ah_ = next(((px_, pz_) for px_, pz_, L_ in pts_ if L_ >= GR_AHEAD_M), (c[0], c[1]))   # the way ahead
            behind_ = abs(wrap(hd_of(goal[0] - x, goal[1] - z) - hd_of(ah_[0] - x, ah_[1] - z))) > GOAL_REV_DEG
            if dn_ < GR_NEAR_F * rem_ and not behind_: self.ctx.inc("crew_goalroute_pass_near"); return keep_s
            if st.get("gr_log") != c[2]:
                st["gr_log"] = c[2]; self.ctx.inc("crew_goalroute_log")
                if self.ctx.rn("crew_goalroute_log") <= GR_LOG_N:
                    self.ctx.log(f"GOALROUTE {v.get('name')} {v.get('root')} at ({x:.0f},{z:.0f}): keeps ({c[0]:.0f},{c[1]:.0f}) [{h_}] {now - c[2]:.0f} s into a {gt_[1]:.0f} s trip"
                                 f" ({rem_:.0f} m left by {'route' if pts_ else 'straight line'}, cp {gc_[1]} owner {gc_[2]}{'' if on_ == gc_[2] else f' -> {on_}'}) - not ({goal[0]:.0f},{goal[1]:.0f}) [{s_}] {dn_:.0f} m{', behind' if behind_ else ''}")
            return max(keep_s, gt_[1])
        except Exception:
            self.ctx.inc("crew_goalroute_exc"); return keep_s
    def _goal_commit_lt(self, st, goal, v, now, src):
        """v59z216 (USER 2026-11-30 pic 2 / 'pile-ups in the sandbag gap'. FACTS [V log 12:46 round: 5 goal changes of the M3A1 in 40 s; sim s310_n12 bot7 18:29:43-18:32:56: 24
        new routes, (1097,1222) <-> (1124,1388) <-> (1238,1494) every 1-15 s - the passing point ('capopp', off while an enemy is known within 80 m, on again when not), the
        transport objective and the tank it escorts took turns, and each one is on the other side of the gap: it turned round inside it six times]): the tank's
        goal commitment for half-tracks, jeeps and passing points. A new mode, a retreat, a pick-up, an order and a point taken meanwhile pass at once"""
        if st.get("gc_mode") != st.get("mode") or st.get("flee") or st.get("pickup") or src.startswith("cmd") or (st.get("gc_src") == "capopp" and st.get("capopp") is None):
            st.pop("gc", None); st["gc_mode"] = st.get("mode")
            if st.get("flee") or st.get("pickup"): return goal
        g = self._goal_commit(st, goal, v, now, src)
        if g is not goal: self.ctx.inc("crew_goal_held_lt")
        return g
    def _ow_keep(self, st, n, cp, ux, uz, g, now):
        """s8t362 OWKEEP (rule at OWKEEP_ON) -> the overwatch spot of own point n: the held direction (unit ux, uz from the point) while the new one
        is within OW_KEEP_DEG of it - or, s8t362 review, within OW_BIG_DEG while the held direction is younger than OW_KEEP_S - else g (the new
        direction is held from now on)"""
        k_ = st.get("ow_keep")
        if k_ is not None and k_[0] == n:
            c_ = k_[1] * ux + k_[2] * uz
            if c_ >= math.cos(math.radians(OW_KEEP_DEG)) or (now - k_[3] < OW_KEEP_S and c_ >= math.cos(math.radians(OW_BIG_DEG))):
                if abs(k_[1] - ux) + abs(k_[2] - uz) > 1e-6: self.ctx.inc("crew_owkeep")
                return (cp[0] + k_[1] * 60.0, cp[1] + k_[2] * 60.0)
            self.ctx.inc("crew_owkeep_new")
        st["ow_keep"] = (n, ux, uz, now)
        return g
    def _ord_seen_hold(self, st, cg_, now):
        """s8t362 ORDSEEN (rule at ORDSEEN_ON) -> True while order cg_ stays set aside: set aside for a seen target less than ORD_RESUME_S ago, the
        SAME order (s8t362 review: within ORD_SAME_M of the one set aside - a new order elsewhere is followed at once), not a player's order (as
        FLIPSTUCK), the tank not stuck within FLIP_STUCK_S"""
        oa_ = st.get("ord_aside")
        if oa_ is None or now - oa_[0] >= ORD_RESUME_S or now - st.get("stuck_t", -1e9) < FLIP_STUCK_S: return False
        if st.get("cmd_goal_src") == "player": self.ctx.inc("crew_ordseen_player"); return False
        if math.hypot(cg_[0] - oa_[1], cg_[1] - oa_[2]) > ORD_SAME_M: self.ctx.inc("crew_ordseen_neworder"); return False
        return True
    def tank_mission(self, i, b, v, st, t, now, role, tgt):
        x, z = v["x"], v["z"]; known = self.known_enemies(t, now)
        st.setdefault("home", (x, z)); bo = self.breakout(st, v, t, role, now)   # v59z52
        sg_ = role == "td" and self.siege(v)   # v59z189: a stand-off gun stays behind the front (siege_pos): no breakout, no squad / commander pushes
        if sg_:
            if bo is not None: bo = None; self.ctx.inc("crew_siege_no_breakout")
            if st.get("cmd_goal") is not None and st.get("cmd_goal_src") != "player": st.pop("cmd_goal", None); self.ctx.inc("crew_siege_cmd_skip")
        # v59z153 TANKS LEAD THE CROSSING (USER 2026-11-21: 'tanks get priority to lead the crossing, with trucks following behind them'. FACTS [V FH
        # Fall Weiss full round 09:13-09:37]: 11 Axis trucks / the Hanomag drove onto the stone bridge alone and burned there (Opelblitz bot58
        # 63 -> 6 % in 1 s at (298.9,474.1) from three M35 AT rifles at 69-100 m; Hanomag bot17 92 -> 2 % from bot7's M35); no Panzer II came
        # closer than 91 m - 147 of their samples within 200 m of the bridge, 121 of them 150-200 m out, 'halt' 37, cover / seek goals; [V offline,
        # the PC's vnav.bin + the walking map's wet layer] the deck lane (300,466)-(290,490) is narrow AND beside / over water, 37 of 1161 narrow
        # spots on the map are): a tank whose route crosses water within CROSS_LEAD_M drives it like a breakout - straight for the route's goal,
        # no halts for soldiers, cover / flank goals only forward; an enemy tank within BO_ARMOUR_M still stops it to fight [D]
        if role == "tank" and st.get("goal") is not None:   # (a tank already breaking out drives on to its objective; it still counts as the lead)
            cx_ = self.crossing_ahead(st, x, z, now)
            if cx_ is not None:
                # v59z155 (USER 2026-11-21: 'release them when the tank has made no progress toward the bridge for a set time ... so waypoint issues don't
                # lead to logic issues'): the record keeps the tank's nearest straight-line distance to the crossing and when it got there - a tank that
                # has not come CROSS_PROG_M nearer for CROSS_STALL_S no longer counts as coming (it counts again as soon as it does) [D]
                cc_ = self.__dict__.setdefault("cross_coming", {}); ck2_ = (t, cx_["key"], v["root"]); dd_ = math.hypot(x - cx_["start"][0], z - cx_["start"][1]); o_ = cc_.get(ck2_)
                if o_ is None:   # the same tank and crossing under a slightly different start sample: carry its progress over (sim: the stall clock restarted)
                    for kq_ in [kq_ for kq_, rq_ in cc_.items() if len(kq_) > 2 and kq_[2] == v["root"] and kq_[0] == t and math.hypot(rq_[1][0] - cx_["start"][0], rq_[1][1] - cx_["start"][1]) < 15.0]:
                        o_ = cc_.pop(kq_)
                bd_, bt_ = (dd_, now) if (o_ is None or len(o_) < 4 or dd_ < o_[2] - CROSS_PROG_M) else (o_[2], o_[3])
                cc_[ck2_] = (now, cx_["start"], bd_, bt_)   # v59z154: one record per tank
                if cx_["d"] <= CROSS_ON_M: self.__dict__.setdefault("cross_tank", {})[(t, cx_["key"], v["root"])] = (now, cx_["start"])
                if cx_["d"] <= CROSS_LEAD_M and cx_["beyond"] >= CROSS_BEYOND_M:
                    if bo is None: bo = ("crossing", (st["goal"][0], st["goal"][1]))
                    self.ctx.inc("crew_cross_lead")
                    if st.get("cross_log") != cx_["key"] and self.n_log < 600:
                        st["cross_log"] = cx_["key"]; self.n_log += 1
                        self.ctx.log(f"CROSSLEAD bot{i} {v.get('name')} leads the water crossing at ({cx_['start'][0]:.0f},{cx_['start'][1]:.0f})-({cx_['end'][0]:.0f},{cx_['end'][1]:.0f}), {cx_['d']:.0f} m ahead on its route to ({st['goal'][0]:.0f},{st['goal'][1]:.0f})")
        if LANEPUSH_ON and bo is None and role == "tank" and st.get("goal") is not None and st["mode"] != "repair" and self.lane_at(v, st, x, z, now):   # s8t434 LANEPUSH (rules at LANE_W_M)
            c_ = st.get("bo_c")
            if c_ is None or now - c_[0] > 2.0: n_, cp_ = self.objective(t, v, role, now); c_ = st["bo_c"] = (now, n_, cp_)
            if c_[2] is not None and not (self.cps is not None and self.cps.owner.get(c_[1]) == t) and math.hypot(c_[2][0] - x, c_[2][1] - z) > LANE_OBJ_M:
                bo = (f"{c_[1]} through the lane", (c_[2][0], c_[2][1])); self.ctx.inc("crew_lanepush")
        if bo is not None:
            self.ctx.inc("crew_breakout")
            if now - st.get("bo_log", -1e9) > 20.0: st["bo_log"] = now; self.ctx.log(f"TANKOUT bot{i} {v.get('name')} breaking out toward {bo[0]} ({bo[1][0]:.0f},{bo[1][1]:.0f}), {math.hypot(bo[1][0] - x, bo[1][1] - z):.0f} m, {math.hypot(x - st['home'][0], z - st['home'][1]):.0f} m from its start")
        armour = [e for e in known if e[2] == "vehicle" and e[4]]; at_inf = [e for e in known if e[2] == "soldier" and e[4]]
        st["face_hd"] = None; st["face_armour"] = False
        tb_ = self.threat_bearing(v, x, z, t, now)   # v53k: front toward the most DANGEROUS known enemy (its gun on our side sector / range), not just the nearest
        if tb_: st["face_hd"] = tb_[1]; st["face_armour"] = not tb_[2].startswith("AT soldier")
        elif armour:   # frontal armour toward the nearest enemy armour [D doctrine]
            a = min(armour, key=lambda e: math.hypot(e[0] - x, e[1] - z)); st["face_hd"] = hd_of(a[0] - x, a[1] - z)
        if st["face_hd"] is None and tgt is not None and tgt.get("seen"):   # v53r: no armour / AT threat -> front toward what the gun shoots at
            hull_ = hd_of(v["fx"], v["fz"]); tb2 = hd_of(tgt["x"] - x, tgt["z"] - z); off_ = abs(wrap(tb2 - hull_))
            tr_ = self.turret_rate(v); lim_ = FACE_TGT_DEG if not tr_ else max(FACE_TGT_MIN_DEG, min(FACE_TGT_DEG, FACE_TGT_DEG * tr_ / TURRET_REF))   # v59z116: a slow turret gets the hull's help sooner (Panzer II 29 deg, Tiger 57, Sherman 100)
            if off_ > lim_ or (st.get("face_tgt") and off_ > min(30.0, lim_)):
                st["face_hd"] = tb2; st["face_armour"] = True; st["face_tgt"] = True; self.ctx.inc("crew_face_target")
            else: st["face_tgt"] = False
        else: st["face_tgt"] = False
        duelling_ = st.get("duel_t") == now; shot_ = now - st.get("main_t", -1e9)   # v59z214 (CAS_ON): back-offs only in the reload after a shot
        near_at = [e for e in at_inf if math.hypot(e[0] - x, e[1] - z) < AT_STANDOFF_M and not (CREWVEH_ON and self.in_vehicle(e[3]))]   # s8t428 CREWVEH
        if duelling_ and not shot_ < 1.5: near_at = []
        swarm_on_ = bool(st.get("swarm") and now < st["swarm"][1])   # v59z128c: a swarm fall-back in progress outranks the one-soldier back-offs below
        if near_at and not swarm_on_ and st.get("back_until", 0) < now and st["spd"] < 3.0 and now >= st.get("standoff_off", 0):   # v59z102: not while the way back is known blocked
            a = min(near_at, key=lambda e: math.hypot(e[0] - x, e[1] - z))
            st["face_hd"] = hd_of(a[0] - x, a[1] - z); st["back_until"] = now + (1.2 if duelling_ else 2.0); st["back_why"] = "tac"; st["back_steer"] = 0.0
            st["back_dir"] = -1.0 if abs(wrap(st["face_hd"] - hd_of(v["fx"], v["fz"]))) <= 90.0 else 1.0; self.ctx.inc("crew_at_standoff")   # v58r audit: AT soldier behind the hull -> drive forward, away from him (was: always reverse = toward him)
            self.ctx.log(f"VSTANDOFF {v['name']} enemy AT soldier {a[3]} at {math.hypot(a[0] - x, a[1] - z):.0f} m - backing off, front toward it")
        if st.get("back_until", 0) < now:   # v59z56 close defence (CLOSE_* / PACK_* above)
            hull_ = hd_of(v["fx"], v["fz"]); pk_ = None
            for o_, m_ in (getattr(self.veh, "mines", None) or {}).items():
                if m_.get("kind") == 1 or m_.get("team") == t or o_ not in (self.veh.mine_known.get(t) or ()): continue
                dd_ = math.hypot(m_["x"] - x, m_["z"] - z)
                if dd_ < PACK_FLEE_M and (pk_ is None or dd_ < pk_[0]): pk_ = (dd_, m_["x"], m_["z"])
            if pk_ is not None:
                st["back_until"] = now + PACK_FLEE_S; st["back_why"] = "tac"; st["back_steer"] = 0.0
                st["back_dir"] = -1.0 if abs(wrap(hd_of(pk_[1] - x, pk_[2] - z) - hull_)) <= 90.0 else 1.0; self.ctx.inc("crew_pack_flee")
                self.ctx.log(f"VPACKFLEE {v['name']} enemy explosive pack {pk_[0]:.1f} m away - driving {'back' if st['back_dir'] < 0 else 'forward'} away from it")
            elif st["spd"] < 3.0 and now >= st.get("standoff_off", 0) and not swarm_on_:
                # v59z113 (FACT [V sim Iwo_Jima, FH kit names]: crew_close_flee 4354 = crew_back_blocked 4363 in 145 s - one tank, an enemy soldier
                # at its hull, the map blocked behind: the back-off was cancelled and ordered again EVERY tick, the tank stood to the end of the
                # run. The AT stand-off has had this guard since v59z102): a way back known blocked -> on with the mission for STANDOFF_OFF_S
                cl_ = [e for e in known if e[2] == "soldier" and math.hypot(e[0] - x, e[1] - z) < CLOSE_FLEE_M and not (CREWVEH_ON and self.in_vehicle(e[3]))]   # s8t428 CREWVEH
                if cl_ and not (duelling_ and not shot_ < 1.5):
                    a = min(cl_, key=lambda e: math.hypot(e[0] - x, e[1] - z))
                    st["back_until"] = now + 2.0; st["back_why"] = "tac"; st["back_steer"] = 0.0
                    st["back_dir"] = -1.0 if abs(wrap(hd_of(a[0] - x, a[1] - z) - hull_)) <= 90.0 else 1.0; self.ctx.inc("crew_close_flee")
                    if self.ctx.rn("crew_close_flee") <= 60: self.ctx.log(f"VCLOSEFLEE {v['name']} enemy soldier {a[3]} {math.hypot(a[0] - x, a[1] - z):.0f} m from the hull - backing away")
        # v59z125 SWARMED WHILE FIGHTING ARMOUR (USER Hellendoorn round 2: 'Tanks should also reposition/fall back if they're being swarmed by infantry
        # whilst targetting a tank, and have no support around them to kill the infantry. Infantry swarms can be deadly for tanks especially if they
        # include engineers throwing expacks/mines, or bazookas'): the turret on a SEEN enemy vehicle, SWARM_N or more enemy soldiers within SWARM_M
        # (or one anti-armour soldier - bazooka / pack / mine carriers by the weapon data, is_at_soldier) and no friendly soldier on foot within
        # SWARM_SUPPORT_M -> fall back SWARM_BACK_M away from the swarm's centre (toward friendly ground) for SWARM_HOLD_S [D values]
        sw_ = st.get("swarm")
        # v59z128c (sim XPack2_Hellendoorn, scenario tank_swarm: a PanzerIV turned on a Sherman 60 m away that it KNEW of, three grenadiers at
        # 10-18 m on three sides - no VSWARM (the target was not 'seen' that tick), VSTANDOFF backed away from whichever soldier was nearest,
        # i.e. toward the next one: 5 m moved in 17 s, destroyed. USER rule: 'whilst targeting a tank') - an armour target within TANK_DUEL_M
        # counts as fighting armour seen or not; the fall-back cancels a running one-soldier back-off [D]
        tgt_arm_ = tgt is not None and tgt.get("armour") and (tgt.get("seen") or math.hypot((tgt.get("x") or x) - x, (tgt.get("z") or z) - z) <= TANK_DUEL_M)
        if duelling_: self.ctx.inc("crew_cas_mission"); return None, True   # v59z214: no swarm / repair / elevation / cover / order goals in a duel
        if not (sw_ and now < sw_[1]) and tgt_arm_:
            near_ = [e for e in known if e[2] == "soldier" and math.hypot(e[0] - x, e[1] - z) < SWARM_M]
            if len(near_) >= SWARM_N or any(e[4] for e in near_):
                own_ = sum(1 for j, bj in self.ctx.bots.items() if bj.get("kind") == 2 and self.hits.team.get(j) == t and bj.get("veh") in (None, "0x00000000", "0")
                           and math.hypot(bj["x"] - x, bj["z"] - z) < SWARM_SUPPORT_M)
                if own_ == 0:
                    cx_ = sum(e[0] for e in near_) / len(near_); cz_ = sum(e[1] for e in near_) / len(near_); dd_ = math.hypot(x - cx_, z - cz_) or 1.0
                    ux_, uz_ = (x - cx_) / dd_, (z - cz_) / dd_
                    fr_ = self.own_land_spawns(t)   # lean the way back toward friendly ground when one is near that side
                    if fr_:
                        s0_ = min(fr_, key=lambda s_: math.hypot(s_["pos"][0] - x, s_["pos"][2] - z)); fx_, fz_ = s0_["pos"][0] - x, s0_["pos"][2] - z; fn_ = math.hypot(fx_, fz_) or 1.0
                        if (fx_ * ux_ + fz_ * uz_) / fn_ > -0.2: ux_, uz_ = ux_ + 0.5 * fx_ / fn_, uz_ + 0.5 * fz_ / fn_; n2_ = math.hypot(ux_, uz_) or 1.0; ux_, uz_ = ux_ / n2_, uz_ / n2_
                    sw_ = st["swarm"] = ((x + ux_ * SWARM_BACK_M, z + uz_ * SWARM_BACK_M), now + SWARM_HOLD_S); self.ctx.inc("crew_swarm_fallback"); st["back_until"] = 0.0
                    self.ctx.log(f"VSWARM {v['name']} fighting {tgt.get('name', tgt.get('key'))}: {len(near_)} enemy soldier(s) within {SWARM_M:.0f} m ({sum(1 for e in near_ if e[4])} anti-armour), no friendly infantry within {SWARM_SUPPORT_M:.0f} m - falling back to ({sw_[0][0]:.0f},{sw_[0][1]:.0f})")
        if sw_ and now < sw_[1] and math.hypot(sw_[0][0] - x, sw_[0][1] - z) > 6.0: return self._gs(st, "swarm", sw_[0]), False
        if st["mode"] == "repair":
            rp = self.repair_pad(st, self.pads(t, now) or self.repair, x, z, False)   # s8t341 PADKEEP_ON (counted in the drive block)
            dp_ = math.hypot(rp["pos"][0] - x, rp["pos"][2] - z)
            if dp_ < rp.get("radius", 5.0) * 0.8: return None, True
            if dp_ < REPAIR_DIRECT_M and st.get("path") is None and st.get("job") is None and st.get("goal") is not None:
                # v59z65: no route left (the pad's own vehicle-map cell can be blocked - the planner then ends at the nearest open cell) -> the last
                # stretch straight onto the pad (stuck checks and REPAIRSTALL still apply) [D]
                st["path"] = [(rp["pos"][0], rp["pos"][2])]; self.ctx.inc("crew_repair_direct")
            return self._gs(st, "repair", (rp["pos"][0], rp["pos"][2])), False
        # v59z130 (FACT [V log 22:37:00-22:39:36]: 'GOALFLIP bot7 FlakPanzer at (378,303)' 78x - breakout <-> standoff every 2 s on the same spot,
        # the tank never left it: the armour test follows the target's 'seen' flag, which comes and goes with VEH_SEEN_S 2.0): an armour stop
        # holds BO_STOP_HOLD_S after its last true test [D]
        if bo is not None and tgt is not None and tgt.get("seen") and self.armour_stops_breakout(tgt, x, z): st["bo_stop_until"] = now + BO_STOP_HOLD_S
        bb_ = BOBACK_ON and bo is not None and st.get("back_until", 0) >= now and st.get("back_why") == "drive"   # s8t367 BOBACK (rule at BOBACK_ON)
        if bb_ and st.get("bo_stop_until", 0.0) < now: self.ctx.inc("crew_boback_keep")
        if bo is not None and (st.get("back_until", 0) < now or bb_) and st.get("bo_stop_until", 0.0) < now:
            # v59z59 (USER s8t115: 'US Tanks were still stalling on the beach and wasting time'. FACT [V s8t115 VDRV bot21 12:35:22-12:36:12]: at the
            # top of the sandBase exit (821-841, 1017-1026) the goal changed every 5 s - TopBASE road (688,1349), (846,1086), BigBASE (1086,918), local
            # (863,1024), ELEVMOVE 'back to 84 m' (826,1023) - 50 s of back / rev_turn / follow on 25 m of ground; counters crew_cmd_goal 10858,
            # crew_inf_seek 18623, crew_elev_drive 11700; the player's Sherman: 962 m in 155 s, 70 % moving): while breaking out the tank drives to its
            # breakout objective and nothing else - the turret fights on the move; only enemy tanks / TDs within BO_ARMOUR_M (seen-armour fight),
            # AT standoff, packs and close soldiers (the back-offs above) interrupt it [D]
            st.pop("elev_goal", None); self.ctx.inc("crew_bo_drive")
            return self._gs(st, "breakout", (bo[1][0], bo[1][1])), False
        eg_ = st.get("elev_goal")   # v59z39: drive to where the gun can reach the targets above / below its arc (turret._elev_goal)
        if eg_ is not None and self.goal_bad(st, eg_, now):   # v59z51: unreachable (cliff) -> no climb goals for ELEV_BLOCK_S, the back-off rule instead
            st.pop("elev_goal", None); st["elev_block_t"] = now; self.ctx.inc("crew_elev_unreachable")
            if now - st.get("elev_block_log", -1e9) > 20.0: st["elev_block_log"] = now; self.ctx.log(f"ELEVMOVE bot{i} {v.get('name')}: climb goal ({eg_[0]:.0f},{eg_[1]:.0f}) unreachable - no climbing for {ELEV_BLOCK_S:.0f} s")
            eg_ = None
        if eg_ is not None and not self._progress(bo, eg_, x, z): st.pop("elev_goal", None); self.ctx.inc("crew_bo_skip_elev"); eg_ = None   # v59z52: breaking out
        if eg_ is not None:
            if (tgt is not None and tgt.get("seen")) or now - eg_[2] > ELEV_GOAL_S or math.hypot(eg_[0] - x, eg_[1] - z) < ELEV_REACH_M: st.pop("elev_goal", None)
            else: self.ctx.inc("crew_elev_drive"); return self._gs(st, "elev", (eg_[0], eg_[1])), False
        ag = self.atg_goal(i, v, st, t, now, x, z, tgt) if role == "tank" else None   # v58u: close in on / flank a crewed AT gun before fighting it
        if ag is not None: return self._gs(st, "atgun", ag), False
        # v59z116 A SLOW TURRET FIGHTS FROM THE HALT (USER quick test 2026-11-16: 'The tanks were still doing circles and largely ineffective against
        # infantry'. FACTS [V log, 8.9 min]: infantry-assault rule 8604 ticks + closing on known soldiers 11157; 395 GATE samples: the gun inside
        # its tolerance in 16 %, yaw error over 20 deg in 37 %, the tank moving in 70 %; 53 main-gun shots and 379 coax ticks at soldiers for ~10
        # tanks; turn-in-place 10.3 % of samples with the v59z114 turn lead (13 % before). [V vehicle data] turret traverse (yaw max_speed): FH
        # Panzer II 10, 7tp / 7tpTwin 32; base Sherman / Panzer IV 35, Tiger / T-34 20 - the v59z40 assault (close to 35 m, then keep moving round
        # the target) was measured on the user's SHERMAN; the hull's own turn (Panzer II 53-62 deg/s) is carried by the turret): the moving
        # assault only for a turret of ASSAULT_TURRET_MIN or more; a slower one takes the halt-and-fire branch below (INF_HALT_MAX_S, then closer) [D]
        inffar_ = INFFAR_ON and tgt is not None and tgt.get("seen") and not tgt.get("armour") and not tgt.get("ship") and not tgt.get("at") \
            and math.hypot(tgt["x"] - x, tgt["z"] - z) > ORD_INF_M   # s8t362 INFFAR (rule at INFFAR_ON): no assault for a far soldier without an AT weapon
        as_ = role == "tank" and bo is None and tgt is not None and tgt.get("seen") and not tgt.get("armour") and not tgt.get("ship") and self.turret_fast(v) and \
            not any(math.hypot(e[0] - x, e[1] - z) < ASSAULT_ARMOUR_M for e in armour) and not near_at   # v59z52: breaking out = drive on, the turret fights
        if as_ and inffar_: self.ctx.inc("crew_inffar_skip"); as_ = False
        if as_:
            # v59z40 INFANTRY ASSAULT (USER s8t74 tank run, HUMANVEH FACTS: closed from 80 m to 11-25 m of enemy infantry, kept 4-14 m/s with stops
            # <= 3 s, climbed off the beach onto the ridge, fired with the enemy 40-140 deg off the hull; 16 hits in 66 s while the AI's hull-down
            # halts (FM 18-5 armour doctrine) gave 0 main-gun hits): close to INF_CLOSE_M, then keep moving around the target at that distance;
            # AT soldiers within AT_STANDOFF_M still make it back off (above), enemy armour within ASSAULT_ARMOUR_M keeps the armour rules [D]
            st["bound0"] = st["odo"]; st["contact"] = now; self.ctx.inc("crew_inf_assault")
            dx_, dz_ = x - tgt["x"], z - tgt["z"]; dd_ = math.hypot(dx_, dz_) or 1.0
            if dd_ > INF_CLOSE_M + 8.0: return self._gs(st, "close", (tgt["x"] + dx_ / dd_ * INF_CLOSE_M, tgt["z"] + dz_ / dd_ * INF_CLOSE_M)), False
            og_ = st.get("orbit_g")   # keep one orbit point until reached / 6 s (the planner re-plans when a goal moves > 12 m)
            if og_ and now - og_[2] < 6.0 and math.hypot(og_[0] - x, og_[1] - z) > 8.0: return self._gs(st, "orbit", (og_[0], og_[1])), False
            sgn = st.setdefault("orbit_sgn", 1.0 if (hash(v["root"]) & 1) else -1.0); a_ = math.atan2(dx_, dz_) + math.radians(INF_ORBIT_DEG) * sgn
            g_ = (tgt["x"] + math.sin(a_) * INF_CLOSE_M, tgt["z"] + math.cos(a_) * INF_CLOSE_M); st["orbit_g"] = (g_[0], g_[1], now); self.ctx.inc("crew_inf_orbit")
            return self._gs(st, "orbit", g_), False
        sf_ = SEEKFAR_ON and inffar_ and tgt is not None and tgt.get("seen")   # s8t367 SEEKFAR (rule at SEEKFAR_ON): a far seen soldier keeps the seek
        if sf_: self.ctx.inc("crew_seekfar_keep")
        if role == "tank" and not near_at and not any(math.hypot(e[0] - x, e[1] - z) < ASSAULT_ARMOUR_M for e in armour) and (tgt is None or not tgt.get("seen") or sf_):
            # v59z41 (USER s8t75: 'The Shermans never left the beach'. FACTS [V s8t75 log]: crew_main_shots 0, crew_tgt_elev_skip 156318, crew_inf_assault 17
            # (needs a SEEN target - the elevation skips left none), crew_wait_urban 27, Sherman bot45 'halt' at (817,1104) for 13 s then goals along the
            # beach (790,1186)): known enemy soldiers within ASSAULT_SEEK_M -> close in on the nearest (the planner climbs the slope) [D]
            sol_ = [e for e in known if e[2] == "soldier" and math.hypot(e[0] - x, e[1] - z) < ASSAULT_SEEK_M]
            og_ = self.order_goal(st, x, z, now)   # v59z141 (2): on an order / a squad pairing only soldiers near or along the way
            if og_ is not None and sol_:
                ob_ = hd_of(og_[0] - x, og_[1] - z); n0_ = len(sol_)
                sol_ = [e for e in sol_ if math.hypot(e[0] - x, e[1] - z) < SEEK_ORDER_M or abs(wrap(hd_of(e[0] - x, e[1] - z) - ob_)) <= SEEK_AHEAD_DEG]
                if len(sol_) < n0_: self.ctx.inc("crew_seek_order_skip")
            if sol_:
                e0 = min(sol_, key=lambda e: math.hypot(e[0] - x, e[1] - z)); d0_ = math.hypot(x - e0[0], z - e0[1])
                sk_ = st.get("seek_k")   # v59z141 (2): keep the soldier sought while he is known
                if sk_ is not None and now - sk_[1] < SEEK_KEEP_S:
                    ek_ = next((e for e in sol_ if e[3] == sk_[0]), None)
                    if ek_ is not None and ek_ is not e0 and d0_ >= 0.5 * math.hypot(x - ek_[0], z - ek_[1]): e0 = ek_; self.ctx.inc("crew_seek_keep")
                if sk_ is None or sk_[0] != e0[3] or now - sk_[1] >= SEEK_KEEP_S: st["seek_k"] = (e0[3], now)
                dd_ = math.hypot(x - e0[0], z - e0[1]) or 1.0
                g_ = (e0[0] + (x - e0[0]) / dd_ * INF_CLOSE_M, e0[1] + (z - e0[1]) / dd_ * INF_CLOSE_M)
                if dd_ > INF_CLOSE_M + 8.0 and not self.goal_bad(st, g_, now) and self._progress(bo, g_, x, z):   # v59z51: not toward an unreachable spot; v59z52 breakout
                    self.ctx.inc("crew_inf_seek"); return self._gs(st, "seek", g_), False
        cg_ = st.get("cmd_goal")   # v59z42: the commander / the player sent this tank somewhere (cmdsupport: armour request, APC / ANTITANK SUPPORT radio)
        # v59z215 (facts at HALT_INF_M): a soldier beyond ORD_INF_M without an anti-tank weapon is fired at on the move - no order is set aside, no halt for him
        far_inf_ = tgt is not None and tgt.get("seen") and not tgt.get("armour") and not tgt.get("ship") and not tgt.get("at") and math.hypot(tgt["x"] - x, tgt["z"] - z) > ORD_INF_M
        if far_inf_: self.ctx.inc("crew_far_inf")
        if cg_ is not None and tgt is not None and tgt.get("seen") and not far_inf_: self._order_log(i, v, st, now, "set aside", f"target {tgt.get('key')} seen {math.hypot(tgt['x'] - x, tgt['z'] - z):.0f} m away ({'armour' if tgt.get('armour') else 'soldier'})")
        if cg_ is not None and (tgt is None or not tgt.get("seen") or far_inf_):
            # v59z118 AT THE SUPPORT SPOT THE TANK STAYS WITH ITS SQUAD (same USER note. FACT [V log VDRV bot15 7tp 21:40:54-21:42:54]: goal near
            # (162,746) .. (218,750), 6-40 m away = '20 m behind its moving team', then the objective 570-680 m away, then near again - eleven
            # changes in 2 min, every ~10-20 s. [V code]: within CMD_GOAL_REACH_M of the support spot the goal was dropped, the chain below sent
            # the tank to its far objective, and tactics set the support goal again at its 20 s refresh): a tankfm goal that is reached = halt
            # there while the pairing keeps it fresh (TANKFM_GOAL_S; tactics 'SOLO' still sends a tank on alone when its squad lags) [D]
            fm_ = st.get("cmd_goal_src") == "tankfm"
            if fm_ and now - cg_[2] <= TANKFM_GOAL_S and math.hypot(cg_[0] - x, cg_[1] - z) < CMD_GOAL_REACH_M and not self.goal_bad(st, cg_, now) and self._progress(bo, cg_, x, z):
                self.ctx.inc("crew_fm_hold"); st["gsrc"] = "cmd:tankfm hold"; return None, True
            if now - cg_[2] > self.order_life(st, x, z) or math.hypot(cg_[0] - x, cg_[1] - z) < CMD_GOAL_REACH_M or self.goal_bad(st, cg_, now) \
                    or (st.get("cmd_goal_src") == "tankfm" and not self._progress(bo, cg_, x, z)):
                # v59z158 diagnostic (USER 2026-11-22: 'add that log line' - why a tank's order goes; 29 of 80 GOALFLIP were order <-> cover)
                why_ = [w_ for w_, c_ in ((f"expired ({now - cg_[2]:.0f} s > life {self.order_life(st, x, z):.0f} s)", now - cg_[2] > self.order_life(st, x, z)),
                                          (f"reached ({math.hypot(cg_[0] - x, cg_[1] - z):.0f} m < {CMD_GOAL_REACH_M:.0f} m)", math.hypot(cg_[0] - x, cg_[1] - z) < CMD_GOAL_REACH_M),
                                          ("unreachable (planner, BADGOAL_S)", self.goal_bad(st, cg_, now)),
                                          ("pairing goal behind a breakout", st.get("cmd_goal_src") == "tankfm" and not self._progress(bo, cg_, x, z))) if c_]
                self._order_log(i, v, st, now, "dropped", " + ".join(why_), force=True); st.pop("cmd_goal", None)   # v59z51: + unreachable; v59z52: tank support goals while breaking out only forward
            elif ORDSEEN_ON and self._ord_seen_hold(st, cg_, now):   # s8t362 ORDSEEN (rule at ORDSEEN_ON)
                oa_ = st["ord_aside"]; oc_ = st.get("ord_cover"); self.ctx.inc("crew_ordseen_hold")
                cv_ = oc_ is not None and oc_[1] == oa_[0] and math.hypot(oc_[0][0] - x, oc_[0][1] - z) > ORD_COVER_REACH_M and not self.goal_bad(st, oc_[0], now)
                if st.get("ordseen_log") != oa_[0]:
                    st["ordseen_log"] = oa_[0]; self.ctx.inc("crew_ordseen_start")
                    if self.ctx.rn("crew_ordseen_start") <= ORDSEEN_LOG_N:
                        self.ctx.log(f"ORDSEEN bot{i} {v.get('name')} at ({x:.0f},{z:.0f}): order ({cg_[0]:.0f},{cg_[1]:.0f}) [{st.get('cmd_goal_src')}] waits - its target was seen {now - oa_[0]:.1f} s ago,"
                                     f" holds {ORD_RESUME_S:.0f} s after the last sight ({'drives on to its cover spot (%.0f,%.0f)' % (oc_[0][0], oc_[0][1]) if cv_ else 'halts'};"
                                     f" now: {'no target' if tgt is None else ('%s %.0f m %s' % ('armour' if tgt.get('armour') else 'soldier', math.hypot(tgt['x'] - x, tgt['z'] - z), 'SEEN' if tgt.get('seen') else 'known'))})")
                if cv_: self.ctx.inc("crew_ordseen_cover"); return self._gs(st, "cover", (oc_[0][0], oc_[0][1])), False   # s8t362 review: on to the cover spot
                st["gsrc"] = "ordseen"; return None, True
            else: self._order_log(i, v, st, now, "followed", ""); self.ctx.inc("crew_cmd_goal"); return self._gs(st, "cmd:" + str(st.get("cmd_goal_src")), (cg_[0], cg_[1])), False
        if tgt is not None and tgt.get("seen") and not far_inf_ and (role != "td" or tgt.get("armour")) and (bo is None or self.armour_stops_breakout(tgt, x, z)):   # v59z52: breaking out - no halts for soldiers; v59z58: nor for light armour
            if ORDSEEN_ON and cg_ is not None: st["ord_aside"] = (now, cg_[0], cg_[1]); st.pop("ord_cover", None)   # s8t362 ORDSEEN: the order is set aside for this target (review: which order)
            st["bound0"] = st["odo"]; st["contact"] = now
            # v59z46 (USER s8t88: 'The US tanks still did not get off the beach'; FACT [V log]: Sherman VDRV reasons halt 117 / follow 78 - bot49 sat at
            # (829,1081) ~90 s 'halt' with infantry seen up the slope: the assault rule is skipped while enemy AT soldiers are near (near_at), so the
            # seen-soldier branch halted for good): a tank halted on SOLDIERS longer than INF_HALT_MAX_S closes in on its target anyway (moving)
            if role == "tank" and not tgt.get("armour"):
                if now - st.get("ih_last", -1e9) > 3.0: st["ih_t0"] = now
                st["ih_last"] = now
                if now - st.get("ih_t0", now) > INF_HALT_MAX_S:
                    dx_, dz_ = x - tgt["x"], z - tgt["z"]; dd_ = math.hypot(dx_, dz_) or 1.0
                    if dd_ > INF_CLOSE_M + 8.0:
                        self.ctx.inc("crew_inf_halt_break")
                        if now - st.get("ih_log", -1e9) > 20.0: st["ih_log"] = now; self.ctx.log(f"TANKMOVE bot{i} {v.get('name')}: halted {now - st['ih_t0']:.0f} s on soldier {tgt.get('key')} {dd_:.0f} m away - closing in")
                        return self._gs(st, "close", (tgt["x"] + dx_ / dd_ * INF_CLOSE_M, tgt["z"] + dz_ / dd_ * INF_CLOSE_M)), False
            # v53k (FM 18-5 6.b: "move quickly to hull defiladed positions and open fire from a stationary position"): a hull-down spot within 24 m
            # (terrain or structure, game rays) -> move there, the turret keeps firing; outmatched by the target's frontal armour -> full cover
            want = "hull"
            if tgt.get("armour") and tgt["key"] in self.veh.v:
                ev = self.veh.v[tgt["key"]]; att = self.main_att(v["name"]); eatt = self.main_att(ev["name"])
                if att is not None and eatt is not None and self.face_dmg(att, ev["name"], self.aspect(ev, x, z)) < 0.5 * self.face_dmg(eatt, v["name"], "front"): want = "full"
            cg = self.cover_goal(i, v, st, (tgt["x"], tgt["y"] + 0.5, tgt["z"]), now, want)
            if cg is not None and bo is not None and not self._progress(bo, cg, x, z): cg = None; self.ctx.inc("crew_bo_skip_cover")   # v59z58
            if cg is not None:
                if ORDSEEN_ON and cg_ is not None: st["ord_cover"] = ((cg[0], cg[1]), now)   # s8t362 review ORDSEEN: the hold drives on to this spot
                self.ctx.inc("crew_cover_move"); return self._gs(st, "cover", cg), False
            return None, True                         # fight from the short halt [D doctrine]
        if now < st.get("halt_until", 0) and bo is None: return None, True   # v59z58: no bounding halts while breaking out
        if role == "td": st["gsrc"] = "td"; return self.siege_pos(i, b, v, st, t, now, known) if sg_ else self.td_ambush(i, b, v, st, t, now, armour)
        fg = self.flank_goal(i, v, st, t, now, x, z)   # v53k: manoeuvre to the side of enemy armour that shows us its front
        if fg is not None and bo is not None and not self._progress(bo, fg, x, z): fg = None; self.ctx.inc("crew_bo_skip_flank")   # v59z58: breaking out - only forward flanks
        if fg is not None: return self._gs(st, "flank", fg), False
        if now < st.get("halt_until", 0): return None, True   # v53p: flank bound halt set just now
        n, cp = self.objective(t, v, role, now)
        if cp is None: return None, True
        d_cp = math.hypot(cp[0] - x, cp[1] - z); defended = [e for e in known if math.hypot(e[0] - cp[0], e[1] - cp[1]) < 80.0]
        if DEFHOLD_ON:   # s8t365 DEFHOLD (rules at BOWET_ON): an objective seen defended stays defended DEF_HOLD_S after its last known defender
            if defended: st["def_seen"] = (n, now, defended)
            elif st.get("def_seen") and st["def_seen"][0] == n and now - st["def_seen"][1] < DEF_HOLD_S: defended = st["def_seen"][2]; self.ctx.inc("crew_defhold_keep")
        if self.cps is not None and self.cps.owner.get(n) == t:   # defending our own point: overwatch 60 m in front of it toward the known enemy [D]
            if known:
                ex_ = sum(e[0] for e in known) / len(known); ez_ = sum(e[1] for e in known) / len(known); dd = math.hypot(ex_ - cp[0], ez_ - cp[1]) or 1.0
                g = (cp[0] + (ex_ - cp[0]) / dd * 60.0, cp[1] + (ez_ - cp[1]) / dd * 60.0)
                if OWKEEP_ON: g = self._ow_keep(st, n, cp, (ex_ - cp[0]) / dd, (ez_ - cp[1]) / dd, g, now)   # s8t362 OWKEEP (rule at OWKEEP_ON)
            else: g = (cp[0], cp[1])
            if self.at_goal(st, g, x, z, 10.0):   # v58r: + the spread spot
                if known:   # v53k: overwatch from a hull-down spot facing the known enemy
                    ex_ = sum(e[0] for e in known) / len(known); ez_ = sum(e[1] for e in known) / len(known)
                    cg = self.cover_goal(i, v, st, (ex_, (self.vn.height(ex_, ez_) if self.vn else v["y"]) + 1.5, ez_), now, "hull")
                    if cg is not None: return self._gs(st, "cover", cg), False
                return None, True
            return self._gs(st, "overwatch", g), False
        if defended and d_cp < TANK_STANDOFF_M:   # standoff: shoot the defenders from range, let infantry close in [D]; v53k from a hull-down spot
            dx_ = sum(e[0] for e in defended) / len(defended); dz_ = sum(e[1] for e in defended) / len(defended)
            cg = self.cover_goal(i, v, st, (dx_, (self.vn.height(dx_, dz_) if self.vn else v["y"]) + 1.5, dz_), now, "hull")
            if cg is not None: return self._gs(st, "cover", cg), False
            return None, True
        if defended and bo is None and self.urban(cp) and d_cp < 160.0 and self.inf_lead(t, x, z, cp) < URBAN_BEHIND_M:   # v59z52: no waits while breaking out
            self.ctx.inc("crew_wait_urban"); return None, True   # v53k (US practice: infantry leads into towns, tanks follow and support by fire)
        if defended and bo is None and self.ahead_of_infantry(t, x, z, cp) > INF_LEAD_M:
            self.ctx.inc("crew_wait_infantry"); return None, True
        if st["odo"] - st.get("bound0", 0.0) > BOUND_M and d_cp > 60.0 and bo is None:   # bounding overwatch halt [D]; v59z52 not while breaking out
            # v54b (USER: Axis tanks ALWAYS stop at one road point and face the wrong way; s7t20 FACT: that bend (1820,540) is ~75 m from the Axis
            # tank spawns = the first 70 m bound -> every Axis tank halted there and turned its front toward the known enemy): no bound halt within
            # BOUND_SAFE_M of an own-team vehicle spawn (bounds start where contact is possible) or within CORNER_M of a path corner [D]
            pth_ = st.get("path") or []
            corner_ = len(pth_) > 1 and math.hypot(pth_[0][0] - x, pth_[0][1] - z) < CORNER_M and \
                abs(wrap(hd_of(pth_[1][0] - pth_[0][0], pth_[1][1] - pth_[0][1]) - hd_of(pth_[0][0] - x, pth_[0][1] - z))) > 30.0
            home_ = any(sp_.get("team") == t and math.hypot(sp_["pos"][0] - x, sp_["pos"][2] - z) < BOUND_SAFE_M for sp_ in self.spawns)
            far_ = BOUNDFAR_ON and ((d_cp > BOUND_FAR_M and not any(math.hypot(e[0] - x, e[1] - z) < BOUND_CONTACT_M for e in known)) or self._tailed(v, x, z, t))   # s8t425 BOUNDFAR
            if far_: self.ctx.inc("crew_bound_far")
            elif corner_ or home_: self.ctx.inc("crew_bound_skip")
            else: st["bound0"] = st["odo"]; st["halt_until"] = now + HALT_S; self.ctx.inc("crew_bound_halt"); return None, True
        if defended: return self._gs(st, "standoff", (cp[0] + (x - cp[0]) / max(d_cp, 1.0) * (TANK_STANDOFF_M - 10.0), cp[1] + (z - cp[1]) / max(d_cp, 1.0) * (TANK_STANDOFF_M - 10.0))), False
        if self.at_goal(st, (cp[0], cp[1]), x, z, cp[2] * 0.4): return None, True            # in the capture radius, nobody known around: hold (capture); v58r: or at its spread spot
        return self._gs(st, "objective", (cp[0], cp[1])), False
    def _tailed(self, v, x, z, t):
        """s8t425 BOUNDFAR: a crewed own land vehicle follows within BOUND_TAIL_M behind vehicle v, heading its way"""
        h_ = math.radians(v.get("hd") if v.get("hd") is not None else math.degrees(math.atan2(v.get("fx") or 0.0, v.get("fz") or 1.0))); hx, hz = math.sin(h_), math.cos(h_)
        for r_, ov in self.veh.v.items():
            if r_ == v["root"] or not self.veh.alive(ov) or ov.get("vtype") in _vdrive_mod.PLANE_VT or not ov.get("mobile", True): continue
            dx, dz = ov["x"] - x, ov["z"] - z
            if abs(dx) > BOUND_TAIL_M or abs(dz) > BOUND_TAIL_M or self.driver_of(ov) is None or self.other_level(v, ov): continue
            al = dx * hx + dz * hz
            if -BOUND_TAIL_M < al < -2.0 and abs(dx * hz - dz * hx) < 8.0 and (ov.get("fx") or 0.0) * hx + (ov.get("fz") or 0.0) * hz > 0.3: return True
        return False
    def inf_lead(self, t, x, z, cp):
        """v53k: how much nearer to the objective the nearest friendly infantry is than this vehicle (m, negative = the vehicle is ahead)"""
        dv = math.hypot(cp[0] - x, cp[1] - z); best = None
        for j, bj in self.ctx.bots.items():
            if bj["kind"] == 2 and bj.get("veh") in (None, "0x00000000", "0") and self.team(j) == t:
                dj = math.hypot(cp[0] - bj["x"], cp[1] - bj["z"]); best = dj if best is None or dj < best else best
        return (dv - best) if best is not None else 1e9   # no friendly infantry known: do not wait for it
    def ahead_of_infantry(self, t, x, z, cp):
        """how much nearer to the objective this vehicle is than the nearest friendly infantry (m); 0 if infantry is ahead"""
        dv = math.hypot(cp[0] - x, cp[1] - z); best = None
        for j, bj in self.ctx.bots.items():
            if bj["kind"] == 2 and bj.get("veh") in (None, "0x00000000", "0") and self.team(j) == t:
                dj = math.hypot(cp[0] - bj["x"], cp[1] - bj["z"]); best = dj if best is None or dj < best else best
        return max(0.0, (best if best is not None else dv) - dv)
    def siege(self, v):
        """v59z189: True for a tank destroyer whose main gun (seat 1, fire slot 8) has a magazine of at most SIEGE_MAG_MAX and a blast radius of at
        least SIEGE_SPLASH_M - few heavy rounds [V vehicles json: XPack2 sturmtiger mag 15 radius 20 = the only one; every other TD / m10 / t95
        mag >= 30]; cached per vehicle name"""
        c_ = self.__dict__.setdefault("_siege_c", {}); n_ = (v.get("name") or "").lower()
        if n_ not in c_:
            ws = ((self.seats(v) or [{}])[0].get("weapons") or [])
            m = next((w for w in ws if w.get("fire_slot") == 8), None)
            try: c_[n_] = bool(m) and 0.0 < float(m.get("mag") or 0.0) <= SIEGE_MAG_MAX and float(m.get("radius") or 0.0) >= SIEGE_SPLASH_M
            except (TypeError, ValueError): c_[n_] = False
        return c_[n_]
    def siege_pos(self, i, b, v, st, t, now, known):
        """v59z189 STAND-OFF GUN (USER 2026-11-25 on the SturmTiger: 'It has a powerful long range gun. It just has limited ammo so ideally it wants to
        linger in the rear behind the front line'. FACTS [V bf42brain.log 00:14-00:27 bot29 + code]: td_ambush watches enemy ARMOUR routes - the Allies
        have none on Mimoyecques, so it parked on the own point it guarded (VDRV goal (1071.5,906.2) = calais_neutral, the front) and followed squad
        pairings (src cmd:tankfm) forward; [V vehicles_XPack2.json] SturmTigerGunBarrel mag 15, rof 0.2, 200 m/s, blast 20 m, yaw +-2 / pitch +20 -8):
        the FRONT = the own point nearest to known enemies within SIEGE_FRONT_R (none known: the own point nearest to a point it does not hold); the
        ENEMY = the known enemies within SIEGE_FRONT_R of it (centroid), else that point; no own point -> the point to take. Spot: on a ring
        SIEGE_RING_M round the enemy, at least SIEGE_BEHIND_M farther from it than the front (behind the line), an open vehicle cell, the gun able to
        reach the enemy (pitch limits), scored by the walk + line of sight (hull-down 0 / gun only 40 / none 200) + the offset from the enemy -> front
        axis; again when the enemy group moves SIEGE_MOVE_M (not within SIEGE_HOLD_MIN_S of the last pick) or after TD_SCOOT_SHOTS shots (shoot and
        scoot); no spot the gun reaches -> SIEGE_FALLBACK_M behind the front point; at the spot it holds facing the enemy [D]"""
        x, z = v["x"], v["z"]
        cps = self.cp_list() or {}; own = self.cps.owner if self.cps is not None else {}; cap = getattr(self, "capturable", None)
        mine = {n: c for n, c in cps.items() if own.get(n) == t}
        foe = {n: c for n, c in cps.items() if own.get(n) != t and (cap is None or n in cap)}
        en = [(e[0], e[1]) for e in known]
        # v59z189b (sim: 'enemy at (1214,1267)' = the centroid of everything known within 400 m, boats at sea included; the front flipped between
        # calais_neutral and V3_Complex, the gun drove ~250 m every 20 s): the enemy = the known enemies within SIEGE_GROUP_M of the one nearest the
        # front, on land when any is (an open vehicle cell); the front keeps its point unless another is SIEGE_FRONT_HYST_M nearer the enemy [D]
        en_l = [p for p in en if self.vn is None or self.vn.open_soft(self.vn.k(p[0], p[1]))]   # (none on land: the point-based reference below)
        F = fn = None; E = None
        if mine:
            dmin = 1e9
            if en_l:
                near_ = [(min((math.hypot(ex - c[0], ez - c[1]) for ex, ez in en_l), default=1e9), n, c) for n, c in mine.items()]
                cand_ = min(near_, key=lambda q: q[0]); pf_ = next((q for q in near_ if q[1] == st.get("siege_front")), None)
                if pf_ is not None and pf_[0] <= cand_[0] + SIEGE_FRONT_HYST_M: cand_ = pf_
                dmin, fn, Fc = cand_
            if dmin <= SIEGE_FRONT_R:
                F = (Fc[0], Fc[1]); st["siege_front"] = fn
                e0_ = min(en_l, key=lambda p: math.hypot(p[0] - F[0], p[1] - F[1])); grp = [p for p in en_l if math.hypot(p[0] - e0_[0], p[1] - e0_[1]) <= SIEGE_GROUP_M]
                E = (sum(p[0] for p in grp) / len(grp), sum(p[1] for p in grp) / len(grp))
            elif foe:
                fn, Fc, fc_ = min(((n, c, fc) for n, c in mine.items() for fc in foe.values()), key=lambda q: math.hypot(q[1][0] - q[2][0], q[1][1] - q[2][1]))
                F = (Fc[0], Fc[1]); E = (fc_[0], fc_[1])
        elif foe:
            nn_ = min(foe, key=lambda n: math.hypot(foe[n][0] - x, foe[n][1] - z)); E = (foe[nn_][0], foe[nn_][1]); fn = None
        if E is None: return None, True
        sp_ = st.get("siege"); last_ = None
        if st.get("scoot_n", 0) >= TD_SCOOT_SHOTS: last_ = sp_[0] if sp_ else None; sp_ = None; st["scoot_n"] = 0; self.ctx.inc("crew_siege_scoot")
        due_ = sp_ is None or (now - sp_[2] >= SIEGE_HOLD_MIN_S and math.hypot(sp_[1][0] - E[0], sp_[1][1] - E[1]) > SIEGE_MOVE_M)   # v59z189b: moves only when the enemy does
        if due_ and sp_ is None and last_ is None and now - st.get("siege_none_t", -1e9) < SIEGE_NONE_S: due_ = False
        if due_:
            dFE = math.hypot(F[0] - E[0], F[1] - E[1]) if F else 0.0
            need_ = min(dFE + SIEGE_BEHIND_M, SIEGE_RING_M[-1]) if F else 0.0
            ax_ = (F[0] - E[0], F[1] - E[1]) if F else (x - E[0], z - E[1]); al_ = math.hypot(*ax_) or 1.0; ux_, uz_ = ax_[0] / al_, ax_[1] / al_
            pl_ = self.seats(v)[0].get("pitch") or {}; ey_ = (self.vn.height(E[0], E[1]) + 1.5) if self.vn else (v.get("y") or 0.0); best = None
            for ang in range(0, 360, 20):
                for rr in SIEGE_RING_M:
                    if rr < need_: continue
                    cx, cz = E[0] + math.sin(math.radians(ang)) * rr, E[1] + math.cos(math.radians(ang)) * rr
                    if self.vn and not self.vn.open_soft(self.vn.k(cx, cz)): continue
                    sc = math.hypot(cx - x, cz - z) * 0.1 + abs((cx - E[0]) * uz_ - (cz - E[1]) * ux_) / 5.0   # walk + off the enemy -> front axis
                    if (cx - E[0]) * ux_ + (cz - E[1]) * uz_ < 0.0: sc += 300.0   # the enemy's far side
                    if last_ is not None and math.hypot(cx - last_[0], cz - last_[1]) < SIEGE_SCOOT_M: sc += 60.0   # shoot and scoot: not the spot it fired from
                    if self.vn:
                        hy = self.vn.height(cx, cz)
                        if pl_.get("min") or pl_.get("max"):
                            el_a = math.degrees(math.atan2(ey_ - (hy + 2.3), rr))
                            if el_a < -pl_.get("max", 90.0) + 1.0 or el_a > -pl_.get("min", -90.0) - 1.0: self.ctx.inc("crew_siege_elev_rej"); continue
                        gun = self.vn.terrain_los((cx, cz), hy + 2.3, E, ey_); hullv = self.vn.terrain_los((cx, cz), hy + 1.0, E, ey_)
                        sc += (0.0 if gun and not hullv else 40.0 if gun else 200.0)
                    if best is None or sc < best[0]: best = (sc, (cx, cz), rr)
            if best is None:   # no spot reaches the enemy (pitch limits): at least out of the front line - behind the front point on the axis
                st["siege_none_t"] = now; self.ctx.inc("crew_siege_nospot")
                if F is not None:
                    for bb_ in SIEGE_FALLBACK_M:
                        cx, cz = F[0] + ux_ * bb_, F[1] + uz_ * bb_
                        if not self.vn or self.vn.open_soft(self.vn.k(cx, cz)): best = (0.0, (cx, cz), math.hypot(cx - E[0], cz - E[1])); self.ctx.inc("crew_siege_fallback"); break
                if best is None: return (self._gs(st, "siege", sp_[0]), False) if sp_ is not None else (None, True)
            moved_ = sp_ is None or math.hypot(best[1][0] - sp_[0][0], best[1][1] - sp_[0][1]) > 10.0
            sp_ = st["siege"] = (best[1], E, now); self.ctx.inc("crew_siege_pos")
            if moved_ and self.n_log < 600:
                self.n_log += 1
                self.ctx.log(f"SIEGEPOS bot{i} {v.get('name')} (stand-off gun) -> ({best[1][0]:.0f},{best[1][1]:.0f}), {best[2]:.0f} m from the enemy at ({E[0]:.0f},{E[1]:.0f})"
                             + (f", behind the front {fn} ({dFE:.0f} m from it)" if F else " (no own point: stand-off from the point to take)"))
        if sp_ is None: return None, True   # (no spot yet, search paused after a miss)
        if self.at_goal(st, sp_[0], x, z, 8.0):
            if st.get("face_hd") is None: st["face_hd"] = hd_of(sp_[1][0] - x, sp_[1][1] - z)
            self.ctx.inc("crew_siege_hold"); return None, True
        return self._gs(st, "siege", sp_[0]), False
    def td_ambush(self, i, b, v, st, t, now, armour):
        """tank destroyer (USER: kills enemy tanks): overwatch the enemy armour's approach to the own point it must hold (or the point being
        attacked) from 130-190 m on the own side, preferring a spot whose hull the terrain masks from the route while the gun sees over it
        (hull-down on the coarse heights) [D doctrine]; relocate after TD_SCOOT_SHOTS shots (shoot and scoot)."""
        x, z = v["x"], v["z"]
        if st.get("scoot_n", 0) >= TD_SCOOT_SHOTS and st.get("amb"):
            ax, az = st["amb"]; side = st.get("scoot_side", 1.0); st["scoot_side"] = -side
            hx, hz = math.sin(math.radians(b.get("vhd", b["hd"]))), math.cos(math.radians(b.get("vhd", b["hd"])))
            st["amb"] = (ax + hz * TD_SCOOT_M * side, az - hx * TD_SCOOT_M * side); st["scoot_n"] = 0; st["amb_t"] = now; self.ctx.inc("crew_td_scoot")
            self.ctx.log(f"VSCOOT {v['name']} relocating to ({st['amb'][0]:.0f},{st['amb'][1]:.0f}) after {TD_SCOOT_SHOTS} shots")
        if st.get("amb") is None or now - st.get("amb_t", 0) > 60.0:
            cps = self.cp_list(); own = self.cps.owner if self.cps is not None else {}
            mine = {n: c for n, c in cps.items() if own.get(n) == t}
            foe_c = [c for n, c in cps.items() if own.get(n) != t]
            if armour: ax_, az_ = sum(e[0] for e in armour) / len(armour), sum(e[1] for e in armour) / len(armour)
            elif foe_c: ax_, az_ = sum(c[0] for c in foe_c) / len(foe_c), sum(c[1] for c in foe_c) / len(foe_c)
            else: ax_, az_ = x, z
            if mine: ref_n = min(mine, key=lambda k: math.hypot(mine[k][0] - ax_, mine[k][1] - az_)); ref = mine[ref_n]
            else:
                ref_n, ref = self.objective(t, v, "td", now)
                if ref is None: return None, True
            # v59z138: a route of a spawner with no team ('cp', tools/vehmap) counts while its team holds that CP (initial owner until read)
            own_ = self.cps.owner if self.cps is not None else {}; t0_ = self.veh.mapd.get("cp_team") or {}
            live_ = [r for r in self.routes if r.get("team") not in (t, 0)
                     and (not r.get("cp") or (own_.get(r["cp"]) if own_.get(r["cp"]) is not None else t0_.get(r["cp"])) == r["team"])]
            pts = [tuple(p) for r in live_ if r.get("to") == ref_n for p in r.get("pts", [])]
            if not pts: pts = [tuple(p) for r in live_ for p in r.get("pts", [])]
            pts = [(e[0], e[1]) for e in armour] + pts
            if not pts: st["amb"] = (ref[0], ref[1]); rp = (ax_, az_)
            else:
                rp = min(pts, key=lambda p: abs(math.hypot(p[0] - ref[0], p[1] - ref[1]) - 180.0))
                d_rp = math.hypot(rp[0] - ref[0], rp[1] - ref[1]); best = None
                for ang in range(0, 360, 30):
                    for rr in (130.0, 160.0, 190.0):
                        cx, cz = rp[0] + math.sin(math.radians(ang)) * rr, rp[1] + math.cos(math.radians(ang)) * rr
                        if self.vn and not self.vn.open_soft(self.vn.k(cx, cz)): continue
                        if math.hypot(cx - ref[0], cz - ref[1]) > d_rp - 30.0: continue   # on the own side of the route point [D]
                        sc = math.hypot(cx - x, cz - z) * 0.1
                        # v53k (FM 18-5 3.a(4) flank vulnerability): the enemy armour drives rp -> ref; a spot that sees it side-on (line of sight
                        # perpendicular to that direction) scores better: + TD_SIDE_W x |cos| of the angle [D]
                        lx_, lz_ = rp[0] - cx, rp[1] - cz; mx_, mz_ = ref[0] - rp[0], ref[1] - rp[1]; ll_ = (math.hypot(lx_, lz_) * math.hypot(mx_, mz_)) or 1.0
                        sc += TD_SIDE_W * abs((lx_ * mx_ + lz_ * mz_) / ll_)
                        if self.vn:
                            hy = self.vn.height(cx, cz); ry = self.vn.height(rp[0], rp[1]) + 1.5
                            pl_ = self.seats(v)[0].get("pitch") or {}   # v58j (s7t33: the StuG's hill spots needed 7-11 deg depression, limit 6): the gun must reach the route point
                            if pl_.get("min") or pl_.get("max"):
                                el_a = math.degrees(math.atan2(ry - (hy + 2.3), math.hypot(rp[0] - cx, rp[1] - cz)))
                                if el_a < -pl_.get("max", 90.0) + 1.0 or el_a > -pl_.get("min", -90.0) - 1.0: self.ctx.inc("crew_amb_elev_rej"); continue
                            gun = self.vn.terrain_los((cx, cz), hy + 2.3, rp, ry); hullv = self.vn.terrain_los((cx, cz), hy + 1.0, rp, ry)
                            sc += (0.0 if gun and not hullv else 40.0 if gun else 200.0)
                        if best is None or sc < best[0]: best = (sc, (cx, cz))
                st["amb"] = best[1] if best else (ref[0], ref[1])
            st["amb_t"] = now; st["amb_look"] = hd_of(rp[0] - st["amb"][0], rp[1] - st["amb"][1])
            self.ctx.log(f"VAMBUSH {v['name']} guarding {ref_n} -> ({st['amb'][0]:.0f},{st['amb'][1]:.0f}) watching ({rp[0]:.0f},{rp[1]:.0f}) on the enemy armour approach")
        if self.at_goal(st, st["amb"], x, z, 8.0):   # v58r: + the spread spot
            st["face_hd"] = st.get("amb_look") if not armour else st.get("face_hd"); return None, True
        return st["amb"], False
    def repair_pad(self, st, pads, x, z, count=True):
        """s8t341 PAD KEEP (rules at PAD_SWITCH_M): the pad of this repair run - the kept one (st 'rpad', its position) while it is among 'pads' and no other pad
        is PAD_SWITCH_M nearer and under PAD_SWITCH_F of its distance, else the nearest (kept from now on); count = add to crew_pad_kept (one caller per tick)"""
        near_ = min(pads, key=lambda r: math.hypot(r["pos"][0] - x, r["pos"][2] - z))
        if not PADKEEP_ON: return near_
        kp_ = st.get("rpad")
        cur_ = next((r for r in pads if kp_ is not None and math.hypot(r["pos"][0] - kp_[0], r["pos"][2] - kp_[1]) < 1.0), None)
        if cur_ is not None and cur_ is not near_:
            dc_ = math.hypot(cur_["pos"][0] - x, cur_["pos"][2] - z); dn_ = math.hypot(near_["pos"][0] - x, near_["pos"][2] - z)
            if not (dn_ < dc_ - PAD_SWITCH_M and dn_ < PAD_SWITCH_F * dc_):
                if count: self.ctx.inc("crew_pad_kept")
                return cur_
        st["rpad"] = (near_["pos"][0], near_["pos"][2]); return near_
    def pads(self, t, now):
        """v59z65: repair pads team t may use: not stalled for it (REPAIRSTALL, _pad_bad) and not beside a control point the enemy holds (Tobruk's
        two pads lie in the two main bases - a tank must not drive into the enemy base for repairs) [D]"""
        bad = self.__dict__.get("_pad_bad") or {}; cpl = self.cp_list(); own_ = self.cps.owner if self.cps is not None else {}; out = []
        for r in self.repair or []:
            k_ = (round(r["pos"][0]), round(r["pos"][2]))
            if bad.get((t, k_), 0) > now: continue
            if cpl:
                n_ = min(cpl, key=lambda n: math.hypot(cpl[n][0] - r["pos"][0], cpl[n][1] - r["pos"][2]))
                if math.hypot(cpl[n_][0] - r["pos"][0], cpl[n_][1] - r["pos"][2]) < PAD_CP_M and own_.get(n_) not in (t, 0, None): continue
            out.append(r)
        return out
    def own_land_spawns(self, t):
        """v59z62g/i: vehicle spawns of team t on land - its own, or team-0 ones (they follow their control point) whose nearest point it holds;
        no carrier / destroyer / battleship / sub / landing-craft spawners"""
        sea_ = ("carrier", "destroyer", "battleship", "sub", "lcvp", "boat", "landing")
        # v59z230: this round's layout only (mode_spawns), and a spawner tied to a point another team holds is not ours (spawner_mine)
        return [s for s in self.mode_spawns() if self.spawner_mine(s, t) and not any(k in (s.get("spawner") or "").lower() for k in sea_)]
    def veh_useless(self, v, t, now):
        """s8t374 VEHUSE (rule at VEHUSE_ON) -> True for a land vehicle with nothing to drive to on this objective round (cached 30 s)"""
        om = getattr(self.ctx, "objmode", None)
        if not VEHUSE_ON or om is None or self.vn is None or v.get("x") is None: return False   # review s8t374 [8]: the switch for every caller
        c_ = self.__dict__.setdefault("_vuse", {}); k_ = (v["root"], t); e_ = c_.get(k_)
        if e_ is not None and now - e_[0] < 30.0: return e_[1]
        r_ = False
        try:
            if self.data(v).get("category") == "VCLand" and v.get("mobile") and not self.amphibious(v):
                lab = self.vn._parts(); kv = self.vn.nearest_open(v["x"], v["z"], 4)
                if lab is not None and kv is not None and int(lab[kv]):
                    pv = int(lab[kv]); own = self.cps.owner if self.cps is not None else {}
                    goals = [(q[1][0], q[1][2]) for q in om.enemy_targets(t)] + ([] if OBJCREW_ON else [(q[1], q[2]) for q in om.own_targets(t)])   # s8t376: the own factory is no drive goal
                    goals += [(c[0], c[1]) for n, c in (self.cp_list() or {}).items() if own.get(n) != t and (not VEHSTART_ON or n in own)]   # s8t385 VEHSTART: a point whose owner is not known yet is no goal
                    r_ = not any((lambda kg: kg is not None and int(lab[kg]) == pv)(self.vn.nearest_open(gx, gz, 6)) for gx, gz in goals)
                    if r_ and v.get("name") not in self.__dict__.setdefault("_vuse_log", set()):
                        self._vuse_log.add(v.get("name"))
                        self.ctx.log(f"VEHUSE t{t} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}): no target or point to take in its part of the vehicle map ({len(goals)} goals elsewhere) - never boarded")
        except Exception as e:
            self.ctx.inc("crew_vehuse_exc"); r_ = False
        c_[k_] = (now, r_); return r_
    def plane_home_team(self, W, own_, cpd):
        """s8t372 PLANETEAM -> the team of an empty plane parked on land: the owner of a control point within 150 m (its airfield, as before), else
        (switch planeteam) the team of the vehicle spawner it stands on (within PLANE_SPAWNER_M; the spawner's team template that names this plane, else
        its 'team'). USER Battle of Britain test 2026-12-08: 'the allied bots weren't taking their jeeps to the airfields to get a plane'. FACTS
        [V bf42brain.log 20:17-20:24]: 18 Axis sorties, 0 Allied - the RAF airfields (Spitfires at (1644,1683) / (1580,1683) / (883,1546) / (937,1551))
        have no control point (the map's two points: Axis_East_Airfield, Allied_Base = the factory), so every Spitfire was nobody's; [V replay
        8h4sbcea4g]: humans spawned at those airfields 178 times and took a plane within 60 s 164 times."""
        near = [n for n, c in cpd.items() if math.hypot(c[0] - W["x"], c[1] - W["z"]) < 150.0]
        if near: return own_.get(near[0])
        if not PLANETEAM_ON: return None
        nm_ = (W.get("name") or "").lower(); best = None
        for s in self.mode_spawns():
            p_ = s.get("pos"); d_ = math.hypot(p_[0] - W["x"], p_[2] - W["z"]) if p_ and len(p_) > 2 else 1e9
            if d_ > PLANE_SPAWNER_M or (best is not None and d_ >= best[0]): continue
            ks_ = [int(k) for k, v in (s.get("templates") or {}).items() if (v or "").lower() == nm_ and str(k).isdigit()]
            tm_ = ks_[0] if len(ks_) == 1 else s.get("team")   # review s8t372: both teams' template names this plane -> the spawner's team
            best = (d_, tm_)
        if best is not None and best[1] in (1, 2): self.ctx.inc("crew_planeteam_spawner"); return best[1]
        return None
    def mode_spawns(self):
        """v59z230 / s8t330: the vehicle spawners of this round's layout - Maps/<level>/vehicles.json 'vehicle_spawns' (co-op = singleplayer) or
        'vehicle_spawns_conquest' by brainlib.level.CURRENT['mode'] (self.spawns holds both: FH Iwo_Jima's carrier at (362,990) and at (233,571)); both when the
        mode is unknown"""
        c_ = self.__dict__.get("_mspawns")
        if c_ is None:
            try:
                from . import level as _lvm
                m_ = (_lvm.CURRENT.get("mode") or "").lower()
            except Exception: m_ = ""
            md = self.veh.mapd or {}   # s8t347: + 'vehicle_spawns_<mode>' of the other modes (tdm / ctf / objectivemode, tools/vehmap.py)
            k_ = "vehicle_spawns_conquest" if m_ == "conquest" else ("vehicle_spawns" if m_ in ("singleplayer", "coop") else (f"vehicle_spawns_{m_}" if m_ else None))
            L_ = [s for s in (md.get(k_) or []) if s.get("pos")] if k_ else []
            c_ = self._mspawns = L_ or self.spawns
        return c_
    def apc_threat(self, v, t, now):
        """v59z62i (USER s8t127: 'halftracks should avoid and retreat from tanks/AT Cannons as they have no ways to defend themselves'): the nearest
        enemy tank / tank hunter / armoured car (crewed) within APC_FLEE_TANK_M or crewed AT / coastal gun within APC_FLEE_GUN_M the team knows
        (seen or engine-heard) -> (vehicle, distance) or None [D]"""
        best = None
        for e in self.veh.known_for(t, now):
            if not (e.get("crew") or e.get("pcrew")) or not self.veh.alive(e) or self.veh.vteam(e) in (0, t): continue
            vt = e.get("vtype"); d = math.hypot(e["x"] - v["x"], e["z"] - v["z"])
            lim = APC_FLEE_TANK_M if vt in ("VTLightTank", "VTHeavyTank", "VTArmoredCar", "VTTankHunter") else APC_FLEE_GUN_M if vt in ("VTATGun", "VTDefGun") else None
            if lim is not None and d < lim and lim == APC_FLEE_TANK_M and d >= APC_FLEE_CLOSE_M:   # v59z128 (USER Hellendoorn: 'The LVT's seemed non effective'.
                # FACTS [V log]: LVT4s logged 14 VFLEE from PanzerIVs 190-250 m away (team-known, not engaging them), drove back and forth between
                # retreat points (29 VSTUCK), fired 20 rounds all round, 0 hits): beyond APC_FLEE_CLOSE_M a tank crewed only by bots is a threat
                # when one of them has SEEN this vehicle within APC_FLEE_SEEN_S (a human in it counts as seeing) [D]
                cr_ = e.get("crew") or []; cb_ = [c for c in cr_ if isinstance(c, int)]
                if cb_ and len(cb_) == len(cr_) and not e.get("pcrew") and not any(self.veh.sees(c, v["root"], now, APC_FLEE_SEEN_S) for c in cb_):
                    self.ctx.inc("apc_flee_unseen"); continue
            if lim is not None and d < lim and (best is None or d < best[1]): best = (e, d)
        return best
    def apc_gunners_out(self, i, v, t, n, cp, pas, now, under_fire):
        """v59z230 / s8t330 ('sometimes 2 and 3 if extra infantry is needed on foot'): at the drop, the MG gunners (seats 2-3) of APC v get out too when the
        point is not ours or the APC is under fire, and fewer than APC_INF_NEED own men on foot (counting the passengers getting out) stand within
        APC_INF_R of the point; the driver stays [D] -> the bots ordered out (crew exit orders; a gunner seat's exit runs in seat_exit_tick).
        Only a vehicle with at least two MG seats and a passenger seat in its data (the LVT4 the user named; a one-MG half-track keeps its gun), never in the water"""
        if not under_fire and self.cps is not None and self.cps.owner.get(n) == t: return []
        if (self.veh_deep(v) if PAX_FIRE_ON else self.veh_wet(v)): self.ctx.inc("apc_gunners_wet"); return []
        sd_ = self.seats(v) or []
        if sum(1 for s_ in sd_[1:] if (s_ or {}).get("role") == "gunner") < 2 or not any((s_ or {}).get("role") == "passenger" for s_ in sd_[1:]): return []
        cb_ = self.crew_bots(v)
        gun_ = [c for c in cb_ if c != i and self.seat_role(c, self.ctx.bots.get(c) or {}, v) == "gunner"]
        if not gun_: return []
        foot_ = 0
        for j, bj in self.ctx.bots.items():
            if bj.get("kind") != 2 or j in cb_ or bj.get("x") is None or bj.get("veh") not in (None, "0x00000000", "0") or self.team(j) != t: continue
            if math.hypot(bj["x"] - cp[0], bj["z"] - cp[1]) < APC_INF_R: foot_ += 1
        need_ = APC_INF_NEED - foot_ - len(pas)
        if need_ <= 0: self.ctx.inc("apc_gunners_stay"); return []
        out_ = gun_[:need_]
        for k_ in [k_ for k_, r_ in self.gunout.items() if now - r_[1] > GUNOUT_KEEP_S]: self.gunout.pop(k_, None)
        for c in out_:
            self.request_exit(c, f"infantry needed on foot at {n} ({foot_} own men within {APC_INF_R:.0f} m + {len(pas)} passengers)", now, v["root"])
            self.gunout[c] = (v["root"], now)
        self.ctx.inc("apc_gunners_out", len(out_))
        self.ctx.log(f"VUNLOAD {v['name']} at ({v['x']:.0f},{v['z']:.0f}) for {n}: {len(pas)} passengers out" + (" (under fire)" if under_fire else "") + f", gunners {out_} out too - {foot_} own men on foot within {APC_INF_R:.0f} m (want {APC_INF_NEED})")
        return out_
    def amph_land(self, g, cp, known=()):
        """v59z230 / s8t330 AMPHIBIOUS BATTERY ON THE SHORE. FACTS [V replay 20261202-140200 + bf42brain.log, FH Iwo_Jima]: the LVTA4 (role 'arty': VTLightTank +
        howitzer, amphibious) got 'VBATTERY LVTa4 -> (632,920) for sandBase_Cpoint' - in the sea - and both LVTA4 lives stayed afloat all round (y 50.2 = the
        water level), circling at (625-690, 880-945) and (700-771, 939-995) 100-150 m off the beach (full lock 72 % of the time), never landing; the
        battery is placed on the line objective -> the team's spawners, and every US spawner there is at sea. -> the first point along g -> cp (every
        AMPH_STEP_M) that is dry on the walking map and open on the vehicle map, AMPH_INLAND_M farther on while that stays dry and open; g itself when it
        is dry; None when the line never reaches such ground [D].
        Review s8t330: that shore point is taken only when it keeps ARTY_HB_OBJ_M[0] from the objective and ARTY_SAFE_M from every known enemy (known =
        known_enemies rows); else the shore search - rings round the objective from ARTY_HB_OBJ_M[0] out to max(ARTY_HB_OBJ_M[1], |g - cp|) (at most 100 m
        more), every AMPH_RING_STEP_M / AMPH_RING_DEG: a point dry and open with AMPH_INLAND_M of dry open ground on all four sides, nearest to g, safe ones
        first [D]"""
        nv, vn = self.nav, self.vn
        if nv is None or vn is None or not hasattr(nv, "is_wet"): return None
        def ok_(x_, z_):
            try: return (not nv.is_wet(x_, z_)) and vn.open_c(vn.k(x_, z_))
            except Exception: return False
        r0_, r1_ = ARTY_HB_OBJ_M
        safe_ = lambda x_, z_: all(math.hypot(e[0] - x_, e[1] - z_) >= ARTY_SAFE_M for e in known or ())
        try:
            if ok_(g[0], g[1]): return g
            L_ = math.hypot(cp[0] - g[0], cp[1] - g[1])
            if L_ < 1.0: return None
            ux, uz = (cp[0] - g[0]) / L_, (cp[1] - g[1]) / L_; s_ = AMPH_STEP_M
            while s_ < L_:
                x_, z_ = g[0] + ux * s_, g[1] + uz * s_
                if ok_(x_, z_):
                    e_ = s_
                    while e_ + AMPH_STEP_M <= min(L_, s_ + AMPH_INLAND_M) and ok_(g[0] + ux * (e_ + AMPH_STEP_M), g[1] + uz * (e_ + AMPH_STEP_M)): e_ += AMPH_STEP_M
                    p_ = (g[0] + ux * e_, g[1] + uz * e_)
                    if math.hypot(p_[0] - cp[0], p_[1] - cp[1]) >= r0_ and safe_(*p_): return p_
                    self.ctx.inc("crew_amph_land_line_near"); break
                s_ += AMPH_STEP_M
            best_, any_ = None, None; r_ = r0_; rmax_ = min(max(r1_, L_), r1_ + 100.0); n_ = int(round(360.0 / AMPH_RING_DEG))
            while r_ <= rmax_:
                for k_ in range(n_):
                    a_ = math.radians(k_ * AMPH_RING_DEG); x_, z_ = cp[0] + math.sin(a_) * r_, cp[1] + math.cos(a_) * r_
                    if not ok_(x_, z_) or not all(ok_(x_ + AMPH_INLAND_M * dx_, z_ + AMPH_INLAND_M * dz_) for dx_, dz_ in ((1, 0), (-1, 0), (0, 1), (0, -1))): continue
                    d_ = math.hypot(x_ - g[0], z_ - g[1])
                    if safe_(x_, z_):
                        if best_ is None or d_ < best_[0]: best_ = (d_, x_, z_)
                    elif any_ is None or d_ < any_[0]: any_ = (d_, x_, z_)
                r_ += AMPH_RING_STEP_M
            q_ = best_ or any_
            self.ctx.inc("crew_amph_land_ring" if best_ else "crew_amph_land_ring_unsafe" if any_ else "crew_amph_land_none")
            return (q_[1], q_[2]) if q_ else None
        except Exception: self.ctx.inc("crew_amph_land_exc")
        return None
    def spawner_mine(self, s_, t):
        """v59z230 / s8t330 (FACT [V FH Iwo_Jima vehicles.json + bf42brain.log 14:06:20]: the US 'fighterspawner4' (1028,913) / 'fighterspawner3' (1009,930) are
        team 2 but tied to BigBASE_Cpoint (cp field, osid 4) - they make a Mustang / Corsair only while the US hold it; the LVT4 fleeing a Ha-Go took
        (1028,913), inside the Japanese main base, as its 'refuge' - 'VFLEE LVT4: Ha-Go 97 m away - retreat to (1028,913)'): a spawner works for team t
        when its linked control point is t's; with no link, a team-t spawner unless another team holds a point within OWN_SPAWNER_CP_M, a team-0 one when
        t holds its nearest point (v59z62g)"""
        cpl = self.cp_list(); own_ = self.cps.owner if self.cps is not None else {}
        tp_ = (s_.get("templates") or {}).get(str(t))
        if tp_ is not None and str(tp_).lower() in ("none", ""): return False   # it makes nothing for team t (Iwo: the Japanese fighter spawners for the US)
        cn_ = s_.get("cp")
        if cn_ and cn_ in cpl: return own_.get(cn_) == t
        if s_.get("team") == t:
            for n_, c_ in cpl.items():
                if own_.get(n_) not in (t, 0, None) and math.hypot(c_[0] - s_["pos"][0], c_[1] - s_["pos"][2]) < OWN_SPAWNER_CP_M: return False
            return True
        if s_.get("team") not in (0, None) or not cpl: return False
        n_ = min(cpl, key=lambda n: math.hypot(cpl[n][0] - s_["pos"][0], cpl[n][1] - s_["pos"][2])); return own_.get(n_) == t
    def apc_mission(self, i, b, v, st, t, now):
        x, z = v["x"], v["z"]; pas = [c for c in self.crew_bots(v) if c != i and (self.role_or_gap(c, v, now) if CREWGAP_ON else self.seat_role(c, self.ctx.bots.get(c) or {}, v)) == "passenger"]   # s8t369 CREWGAP: a row gap keeps the seat role
        if PAX_FIRE_ON:   # s8t332: one hull damage record per vehicle (_hull_dmg), noted every drive tick (capopp / flee / duel ticks too) and by passengers of a player's vehicle
            dt_ = self._hull_dmg(v, now)
            if dt_ > -1e8: st["dmg_t"] = dt_
        else:
            hp_ = v.get("hp")   # v59z230: the vehicle's own damage marks it under fire (APC_HIT_S) - hits on the hull never show in a crew man's hit rows
            if hp_ is not None:
                if st.get("hp_prev") is not None and hp_ < st["hp_prev"] - APC_DMG_MIN: st["dmg_t"] = now
                st["hp_prev"] = hp_
        th_ = self.apc_threat(v, t, now)   # v59z62i: retreat from tanks / AT guns first - a half-track cannot fight them
        if th_ is not None or (st.get("flee") and now < st["flee"][1]):
            if th_ is not None:
                e, de = th_; ex, ez = e["x"], e["z"]
                cands = [(c[0], c[1]) for n, c in self.cp_list().items() if (self.cps.owner if self.cps is not None else {}).get(n) == t] + [(s_["pos"][0], s_["pos"][2]) for s_ in self.own_land_spawns(t)]
                amp_ = AMPH_REFUGE_ON and self.amphibious(v) and self.nav is not None and hasattr(self.nav, "is_wet")   # review s8t332: no walking map -> the old refuges
                if amp_:   # s8t332: an amphibious APC's refuges are dry ground inside the walking map (FH Iwo: the LVT4 fled 432 m to its sea spawner (503,967) and span in the water)
                    cl_ = [c for c in cands if self._land_xz(c[0], c[1])]
                    if cl_ or not self.veh_wet(v): cands = cl_   # afloat with no land refuge at all: the old ones (it is at sea already)
                far = [c for c in cands if math.hypot(c[0] - ex, c[1] - ez) > de + APC_FLEE_GAIN_M and math.hypot(c[0] - x, c[1] - z) > 20.0]
                if amp_ and not far and not self.veh_wet(v):   # ashore, no land refuge out of its reach: dry ground along the shore, else where it is (the retreat-cycle post)
                    sr_ = self._shore_keep(st, x, z, [(ex, ez)], now) or self._shore_refuge(x, z, [(ex, ez)], APC_FLEE_GAIN_M)   # review s8t332: the refuge is kept (it moved with the hull)
                    if sr_ is not None: st["shore_ref"] = (sr_[0], sr_[1], now)
                    self.ctx.inc("apc_flee_shore" if sr_ is not None else "apc_flee_shore_none")
                    far = cands = [sr_] if sr_ is not None else [(x, z)]
                # v59z193 (APC SPEARHEAD facts): the nearest refuge out of its reach, not the one farthest from it (the rear base); none -> as before
                pick = min(far, key=lambda c: math.hypot(c[0] - x, c[1] - z)) if far else max(cands or [(x, z)], key=lambda c: math.hypot(c[0] - ex, c[1] - ez))
                fo_ = st.get("flee")   # s8t311 (FACT [V round 21:53:37-21:53:54]: a Hanomag's refuge went (915,1632) <-> (936,1516) 14 times in 17 s, 12 of its 13 turning manoeuvres were new goals): the refuge it drives to is
                # kept while it is not reached and does not lie nearer to this threat than the half-track itself
                if fo_ is None and APC_FLEE_CYC_ON and st["mode"] == "transport" and not self.veh_wet(v):   # s8t331: a new retreat (not the one going on) of a transport on land,
                    fh_ = st.setdefault("flee_hist", []); fh_.append((now, st.get("t_mode"))); del fh_[:-8]   # with its leg (t_mode) - review s8t331: retreats in load / support / return or afloat do not count
                keep_ = False
                if fo_ is not None and math.hypot(fo_[0][0] - x, fo_[0][1] - z) > 20.0 and math.hypot(fo_[0][0] - ex, fo_[0][1] - ez) > de - 15.0:   # ... is still the team's, and the straight way there does not pass the threat
                    rx_, rz_ = fo_[0][0] - x, fo_[0][1] - z; L_ = math.hypot(rx_, rz_) or 1.0; s_ = max(0.0, min(L_, ((ex - x) * rx_ + (ez - z) * rz_) / L_))
                    keep_ = math.hypot(x + rx_ / L_ * s_ - ex, z + rz_ / L_ * s_ - ez) > 0.7 * de and any(math.hypot(c[0] - fo_[0][0], c[1] - fo_[0][1]) < 1.0 for c in cands)
                if keep_:
                    if math.hypot(fo_[0][0] - pick[0], fo_[0][1] - pick[1]) > 30.0: self.ctx.inc("apc_flee_keep")
                    pick = fo_[0]
                if APC_FLEE_ROUTE_ON: pick = self._flee_route(i, v, st, pick, far, e, x, z, now)   # s8t368 APCFLEEROUTE: no far / route-less refuge
                if not st.get("flee") or math.hypot(st["flee"][0][0] - pick[0], st["flee"][0][1] - pick[1]) > 30.0:
                    self.ctx.inc("apc_flee"); self.ctx.log(f"VFLEE {v['name']}: {e.get('name')} ({e.get('vtype')}) {de:.0f} m away - retreat to ({pick[0]:.0f},{pick[1]:.0f}), {math.hypot(pick[0] - ex, pick[1] - ez):.0f} m from it"
                                                          + (f" | passengers {pas} get out" if pas else ""))
                st["flee"] = (pick, now + APC_FLEE_HOLD_S, e["root"]); st["flee_from"] = (ex, ez, now, pick)   # v59z216
            wet_ = self.veh_deep(v) if PAX_FIRE_ON else self.veh_wet(v)   # v59z230: not into the sea - an amphibious APC keeps them aboard until it is on land; s8t332: or in wading depth
            if wet_ and pas: self.ctx.inc("apc_flee_wet_keep")
            for c in (pas if not wet_ else ()):   # v59z62j (USER s8t128: 'When half tracks retreat, their passengers (everyone but the drivers and the MG gunners), should eject')
                self.request_exit(c, "half-track retreats from armour - passengers out", now)
            if APC_FLEE_CYC_ON and th_ is not None and st["mode"] == "transport" and not wet_:   # s8t331 (rule at APC_FLEE_CYC_ON)
                n_ = sum(1 for q_ in st.get("flee_hist") or () if now - q_[0] < APC_FLEE_CYC_S and q_[1] == st.get("t_mode"))   # this transport leg only
                if n_ >= APC_FLEE_CYC_N:
                    self.set_mode(st, "support", now, f"{n_} retreats in {APC_FLEE_CYC_S:.0f} s ({e.get('name')} {de:.0f} m) - a support post out of its reach, no new run at the point"); self.ctx.inc("apc_flee_cycle_end")
                    st["cyc_post"] = True   # review s8t331: its support clock starts at the first support tick (after the retreat and the flee wait), not here
            self.ctx.inc("apc_flee_ticks")
            if APCCLOSE_ON and th_ is not None and not wet_: self._apc_close_out(i, v, st, e, de, now)   # s8t428
            return st["flee"][0], False
        st.pop("flee", None)
        if APC_HITMOVE_ON:   # s8t368 APCHITMOVE: a lone driver under fire swaps to the gun or moves out of the fire (before the pick-up, the flee wait and the mission)
            hm_ = self._apc_hitmove(i, b, v, st, t, pas, now)
            if hm_ is not None: return hm_
        pg_ = self.pickup_goal(v, st, x, z, now)   # v59z42
        if pg_ is not None: return pg_
        # v59z216 (FACTS [V sim s310_n12 18:29:43-18:32:56, s310_n17 18:51:14-18:52:30; the real round: 8 VFLEE]: a half-track that drew back from a tank went for its
        # point again when the hold (10 s) was over, into the tank's sight, back again - every turn inside the sandbag gap): while its way on leads to within
        # the tank's reach it waits where it is, front to the enemy, until APC_FLEE_WAIT_S after the tank was last a threat (not in a lane: on to the refuge) [D]
        ff_ = st.get("flee_from")
        if ff_ is not None and now - ff_[2] < APC_FLEE_WAIT_S and st["mode"] in ("transport", "support"):
            _n, cq_ = self.objective(t, v, "apc", now)
            if cq_ is None or math.hypot(cq_[0] - ff_[0], cq_[1] - ff_[1]) < APC_FLEE_TANK_M:
                if st.get("narrow") and st.get("path"): self.ctx.inc("apc_flee_lane"); return ff_[3], False
                if AMPH_REFUGE_ON and self.veh_wet(v): self.ctx.inc("apc_flee_wait_wet"); return ff_[3], False   # s8t332: no halt afloat (FH Iwo: the LVT4 drifted and faced about in the surf) - on to the refuge
                self.ctx.inc("apc_flee_wait"); st["flee_wait"] = now; return None, True
        if st["mode"] is None: self.set_mode(st, "load" if self.is_base(v) or not pas else "transport", now, "start")
        # v59z17 (USER s8t46: 'When a half track loses its gunner, another bot should occupy the gun'): gun seat empty while transporting /
        # supporting -> a passenger gets out and re-boards as the gunner (want_board gives the free gun seat to a bot next to a stopped APC)
        # while the vehicle holds GUN_REFILL_S; no passenger -> hold only while a teammate's BOARD plan for the gun is under way; then no
        # new try for GUN_RETRY_S [D]
        gseats = sum(1 for s_ in self.seats(v)[1:] if s_.get("role") == "gunner")
        gout_ = now - st.get("gun_out_t", -1e9) < GUNOUT_KEEP_S   # v59z230: its MG gunners were ordered out to fight on foot - no gun-swap hold / refill
        if gout_ and gseats and st["mode"] in ("transport", "support"): self.ctx.inc("apc_gunout_noswap")
        elif gseats and st["mode"] in ("transport", "support") and self.veh_wet(v): self.ctx.inc("apc_gunswap_wet_skip")   # review s8t330: never a swap / hold afloat (the man would go into the sea)
        elif gseats and st["mode"] in ("transport", "support"):
            gun_now = any((self.role_or_gap(c, v, now) if CREWGAP_ON else self.seat_role(c, self.ctx.bots.get(c) or {}, v)) == "gunner" for c in self.crew_bots(v))   # s8t369 CREWGAP
            if CREWGAP_ON and not gun_now:   # s8t369 CREWGAP: a gunner whose row (and V-row crew entry) is missing for a moment still mans the gun
                if self.gap_mates(v, i, now, "gunner") is not None: gun_now = True; self.ctx.inc("crew_gap_gunner")
            if gun_now: st.pop("gunless_t", None); st.pop("gswap", None)
            elif now - st.get("gun_giveup", -1e9) > GUN_RETRY_S:
                st.setdefault("gunless_t", now)
                coming = any(p and p.get("state") == "BOARD" and p.get("root") == v["root"] and p.get("seat") == "gunner" for p in self.ctx.plan.values())
                sw_ = [c for c in pas if (self.ctx.bots.get(c) or {}).get("gun") is None and (not CREWGAP_ON or c in self.ctx.bots)]   # s8t369 CREWGAP: never a man with no row; review s8t330: a gun-field passenger seat (LVT4 4-6) is no swap man - the DLL's 'gunner' entry is any non-driver seat, he may sit down there again
                if sw_ and not st.get("gswap"):
                    st["gswap"] = (sw_[0], now); self.request_exit(sw_[0], "to the empty gun seat", now); self.ctx.inc("apc_gun_swap")
                    self.ctx.log(f"VGUN {v['name']}: gun seat empty - passenger bot{sw_[0]} moves to the gun, vehicle holds")
                if now - st["gunless_t"] < GUN_REFILL_S and (coming or st.get("gswap")): self.ctx.inc("apc_gun_hold"); return None, True
                st["gun_giveup"] = now; st.pop("gunless_t", None); st.pop("gswap", None)
                self.ctx.log(f"VGUN {v['name']}: nobody took the gun in {GUN_REFILL_S:.0f} s - drives on")
        if st["mode"] == "load":
            free = len(self.seats(v)) - len(v.get("crew") or []) - len(v.get("pcrew") or [])
            boarding = sum(1 for p in self.ctx.plan.values() if p and p.get("state") == "BOARD" and p.get("root") == v["root"])
            if (pas and (free == 0 or now - st["t_mode"] > APC_LOAD_S) and not boarding) or (now - st["t_mode"] > APC_LOAD_S * 2.5):
                self.set_mode(st, "transport", now, f"{len(pas)} passengers aboard"); st["carried"] = len(pas)
            return None, True
        n, cp = self.objective(t, v, "apc", now)
        if cp is None: return None, True
        if st["mode"] == "transport":
            known = self.known_enemies(t, now); hit = self.hits.last_hit.get(i)
            d_cp = math.hypot(cp[0] - x, cp[1] - z); dm = APC_DROP_M if any(math.hypot(e[0] - cp[0], e[1] - cp[1]) < 100.0 for e in known) else (cp[2] * CAP_SPREAD_F + 5.0 if self.cps is not None and self.cps.owner.get(n) != t else 35.0)   # v59z53 (USER s8t99): undefended point to take -> into the capture radius
            under_fire = (hit and now - hit[0] < 2.0) or any(e[4] and math.hypot(e[0] - x, e[1] - z) < 60.0 for e in known)
            # v59z230 (USER 2026-12-02 FH Iwo Jima: LVT4 passengers 'should get out in combat'): also when the vehicle itself took damage or a man aboard was hit
            # within APC_HIT_S - not while it swims (they would go into the sea; it unloads on land)
            if not under_fire and (now - st.get("dmg_t", -1e9) < APC_HIT_S or any(now - (self.hits.last_hit.get(c) or (-1e9,))[0] < APC_HIT_S for c in pas)):
                under_fire = True; self.ctx.inc("apc_under_fire_dmg")
            if PAX_FIRE_ON and not under_fire and pas and v["speed"] < PAX_STILL_V:   # s8t332: fire the old tests miss (a long-range MG aiming at a man aboard - FH Iwo Suribachi Type99, 145 rounds, 0 hits)
                uf_ = self.pax_under_fire(v, now, pas)
                if uf_: under_fire = True; self.ctx.inc("apc_under_fire_aim")
            if under_fire and (self.veh_deep(v) if PAX_FIRE_ON else self.veh_wet(v)): under_fire = False; self.ctx.inc("apc_under_fire_wet")
            if not pas: under_fire = False   # v59z129: nobody to put out - an empty APC does not stop 'to unload' under fire
            # v59z123 (USER Hellendoorn: 'LVT's were exhibiting weird/slow movement'. FACT [V VPLAN / GOALFLIP]: the LVT's transport goal moved every
            # 3-10 s - (511,724) -> (510,778) -> (514,724) -> (502,654) -> (528,718), 14 apc GOALFLIPs, a new 2300-3600-expansion route each time: the
            # drop point was re-derived each tick from the direction CP -> vehicle (which turns as the route bends) and from enemies near the CP,
            # which came and went): the approach direction is fixed when the leg starts (per objective), the drop distance only grows in a leg [D]
            lg_ = st.get("apc_leg")
            if not lg_ or lg_[0] != n or lg_[4] != st.get("t_mode"):
                lg_ = st["apc_leg"] = [n, (x - cp[0]) / max(d_cp, 1.0), (z - cp[1]) / max(d_cp, 1.0), dm, st.get("t_mode")]
                ap_ = self.amph_flank(v, st, n, cp, t, now, dm + AMPH_STANDOFF_M)   # v59z125: an amphibious APC drops its troops on the flank / rear, over the water
                if ap_ is not None:
                    dd_ = math.hypot(ap_[0] - cp[0], ap_[1] - cp[1]) or 1.0; lg_[1], lg_[2] = (ap_[0] - cp[0]) / dd_, (ap_[1] - cp[1]) / dd_; lg_.append(True)
            elif dm > lg_[3] + 1.0: lg_[3] = dm; self.ctx.inc("apc_leg_dm_grow")
            elif dm < lg_[3] - 1.0: self.ctx.inc("apc_leg_dm_keep")
            dm = lg_[3]
            if (d_cp <= dm or under_fire) and (self.veh_deep(v) if PAX_FIRE_ON else self.veh_wet(v)):   # v59z230 (review s8t330): never unloads afloat; s8t332: grounded in wading depth it does (under_fire is cleared there) - on toward the point until it is on land
                self.ctx.inc("apc_drop_wet")
                return (cp[0], cp[1]), False
            if d_cp <= dm and not under_fire and self._lane_stop(st, x, z, d_cp, now): return (cp[0], cp[1]), False   # s8t435: not on a bridge / at its mouth
            if d_cp <= dm or under_fire:
                st["drop"] = now; self.set_mode(st, "unload", now, "under fire - unload here" if under_fire else f"drop point {d_cp:.0f} m from {n}")
                st["gun_out"] = self.apc_gunners_out(i, v, t, n, cp, pas, now, under_fire)   # v59z230: the MG gunners too when the point needs men on foot
                if st["gun_out"]: st["gun_out_t"] = now
                return None, True
            # v59z215 (USER 2026-11-30 Anzio: vehicles that do not move on. FACTS [V 12:47:55-12:50:14 log]: the Hanomag with 4 men aboard stood at (1006,1471)
            # for 2 min 18 s - its drop point, 85 m short of o_bunker on the straight line, (1057,1422), lies inside a hill; the planner's nearest open cell
            # was (1010,1470), 68 m off, 'VPLAN Hanomag transport: ok after 3 expansions, 1 points' 24 times): the half-track drives its route to the point itself
            # and unloads where that comes within the drop distance; only a water approach keeps its own drop point
            if not lg_[5:]: return (cp[0], cp[1]), False
            return (cp[0] + lg_[1] * (dm - 5.0), cp[1] + lg_[2] * (dm - 5.0)), False
        if st["mode"] == "unload":
            go_ = [c for c in st.get("gun_out") or () if c in self.crew_bots(v)]   # v59z230: ordered-out gunners still aboard
            if (not pas and not go_) or now - st["t_mode"] > 8.0: self.set_mode(st, "support", now, "unloaded")
            return None, True
        if st["mode"] == "support":
            if st.pop("cyc_post", None): st["t_mode"] = now   # s8t331 (review): a retreat-cycle support post's clock starts here, after the retreat and the flee wait
            gunner = any(self.seat_role(c, self.ctx.bots.get(c) or {}, v) == "gunner" for c in self.crew_bots(v))
            # v59z129 (USER Hellendoorn 21:19: 'bots were swimming across that river I crossed in my LVT when they should have been supported by the
            # LVT that instead was sitting at spawn doing nothing'. FACTS [V log]: LVT4 cycles 'load -> transport: 0 passengers aboard' (7x), 'unload:
            # under fire - unload here' 4 s later with nobody aboard, 'support', 'return: back for more troops' to the base; 9 passenger boardings all
            # round vs 426 driver / 132 gunner): a trip that carried nobody keeps its support post while its gun is manned; without a gunner it
            # goes back for troops as before [D]
            if gunner:   # v59z193 APC SPEARHEAD: with the tanks while one is near; the support / return clock starts when it ends
                esc_ = self.apc_escort(v, t, x, z, st, now)
                if esc_ is not None: st["t_mode"] = now; return esc_
            if not st.get("carried") and gunner:
                # s8t429 SUPPORTBACK. FACT [V round 2026-12-12 11:31-11:38]: after '2 retreats in 150 s' a M113 and a M113 Mk19 stood at their refuges beside the US base,
                # 330-350 m behind the point, for 6 minutes each, gun manned, no enemy near: 'a trip that carried nobody keeps its post' had no end. RULE [D]: a post
                # farther than APC_POST_FAR_M from its point with no enemy known within APC_POST_ENEMY_M for APC_POST_S ends - back for men, then a new run
                fled_ = st.get("flee_from") is not None and now - st["flee_from"][2] < APC_FLEE_CYC_S; on_ = APCONWARD_ON and not fled_   # s8t433
                if SUPPORTBACK_ON and now - st["t_mode"] > (APC_ONWARD_S if on_ else APC_POST_S):
                    dp_ = math.hypot(cp[0] - x, cp[1] - z)   # s8t433: was st['cp'] = never set for a half-track
                    if dp_ > APC_POST_FAR_M and not any(math.hypot(e[0] - x, e[1] - z) < APC_POST_ENEMY_M for e in self.known_enemies(t, now)):
                        if on_:
                            self.ctx.inc("apc_support_onward"); self.set_mode(st, "transport", now, f"nobody to fight here, no tank near - on to {n}, {dp_:.0f} m, with its gun"); return (cp[0], cp[1]), False
                        self.ctx.inc("apc_support_back"); self.set_mode(st, "return", now, f"its post is {dp_:.0f} m from {n}, nobody to fight here - back for men")
                return None, True
            if gout_ and not gunner: self.ctx.inc("apc_gunout_hold"); return None, True   # v59z230: its gunners fight on foot nearby - it holds its post (no trip back without guns) for GUNOUT_KEEP_S
            if now - st["t_mode"] > (APC_SUPPORT_S * 3 if gunner else APC_SUPPORT_S): self.set_mode(st, "return", now, "back for more troops")
            return None, True
        if st["mode"] == "return":
            # v59z62g (USER s8t126 pic 1: 'The half track started driving into the fence on the bridge'; FACT [V s8t126 VDRV + Midway vehicles.json]:
            # the Ho-Ha (hp 78) went 'return' to goal (1845, 1500) = the Japanese DESTROYER spawn in the sea, path 1 (straight line, nothing reachable),
            # turned south on the bridge into the railing and stuck: Midway's apcspawners are team 0 (they follow their control point), so the team
            # filter found none and fell back to ANY own spawn, ships included). Now: APC spawners of team t, or team 0 ones whose nearest point is
            # ours; else own LAND vehicle spawns (no carrier / destroyer / battleship / sub / landing-craft spawners); none -> stay [D]
            land_ = self.own_land_spawns(t)
            sp = [s for s in land_ if (s.get("spawner") or "").lower().startswith("apc")] or land_
            if not sp: self.ctx.inc("apc_return_nobase"); self.set_mode(st, "support", now, "no own land base to return to"); return None, True
            s0 = min(sp, key=lambda s: math.hypot(s["pos"][0] - x, s["pos"][2] - z))
            if math.hypot(s0["pos"][0] - x, s0["pos"][2] - z) < 15.0: self.set_mode(st, "load", now, "at base")
            return (s0["pos"][0], s0["pos"][2]), False
        return None, True
    def apc_front(self, v, st, t, now, x, z):
        """v59z215: the bearing a standing half-track turns its front (its gun's side) to: the nearest enemy known within APC_FRONT_M, once it is more than
        APC_FRONT_DEG off (kept until within 20 deg); None = as it stands (also while loading at the base)"""
        if st.get("mode") not in ("support", "unload") and now - st.get("flee_wait", -1e9) > 1.0: return None
        best = None
        for e in self.known_enemies(t, now):
            d = math.hypot(e[0] - x, e[1] - z)
            if d < APC_FRONT_M and (best is None or d < best[0]): best = (d, e[0], e[1])
        ff_ = st.get("flee_from")
        if best is None and ff_ is not None and now - st.get("flee_wait", -1e9) <= 1.0: best = (math.hypot(ff_[0] - x, ff_[1] - z), ff_[0], ff_[1])   # waiting after a retreat: toward what it drew back from
        if best is None or best[0] < 8.0: st.pop("apc_fr", None); return None
        hd_ = hd_of(best[1] - x, best[2] - z); off_ = abs(wrap(hd_ - hd_of(v["fx"], v["fz"])))
        if off_ > APC_FRONT_DEG: st["apc_fr"] = True
        elif off_ < 20.0: st.pop("apc_fr", None)
        if not st.get("apc_fr"): return None
        self.ctx.inc("crew_apc_front"); return hd_
    def spot_ok(self, x, z):
        """v59z216: a vehicle can stand at (x, z): open 1 m vehicle map, no slope into water beside it, no lane / bridge deck / gap"""
        vn = self.vn
        if vn is None: return True
        if not vn.fine_open(x, z): return False
        if vn.slip1 is not None:
            b = int(z - vn.z0) * vn.fw + int(x - vn.x0)
            if (vn.slip1[b >> 3] >> (b & 7)) & 1: return False
        return min(sum(vn.span(x, z, a_, b_, NARROW_W)) for a_, b_ in ((1.0, 0.0), (0.0, 1.0), (0.707, 0.707), (0.707, -0.707))) >= NARROW_W * 0.8
    def apc_escort(self, v, t, x, z, st, now):
        """v59z193 APC SPEARHEAD: the nearest own tank / TD with a driver (bot or the player) within APC_ESCORT_M -> (goal, halt): a point
        APC_ESCORT_BACK_M behind it and APC_ESCORT_SIDE_M to the half-track's side, kept until the tank moved APC_ESCORT_MOVE_M; None = no tank"""
        best = None
        eo_ = (st.get("esc") or (None,))[0] if ESCKEEP_ON and now - st.get("esc_t", -1e9) < APC_ESCORT_KEEP_S else None   # s8t433: the tank it follows right now
        for w in self.veh.v.values():
            if w is v or not self.veh.alive(w) or self.role(w) not in ("tank", "td") or self.own_team(w) != t: continue
            if self.driver_of(w) is None and "H" not in (w.get("crew") or []) and not w.get("pcrew"): continue
            d = math.hypot(w["x"] - x, w["z"] - z)
            if d < (APC_ESCORT_LOSE_M if eo_ is not None and w["root"] == eo_ else APC_ESCORT_M) and (best is None or d < best[0]): best = (d, w)
        if best is None:
            if st.pop("esc", None) is not None: self.ctx.inc("apc_escort_end")
            return None
        d, w = best; es = st.get("esc"); st["esc_t"] = now
        if d >= APC_ESCORT_M: self.ctx.inc("apc_escort_far")
        if es is None or es[0] != w["root"] or math.hypot(w["x"] - es[3], w["z"] - es[4]) > APC_ESCORT_MOVE_M:
            fx, fz = w.get("fx") or 0.0, w.get("fz") or 0.0; n_ = math.hypot(fx, fz)
            if n_ < 1e-3: fx, fz = (x - w["x"]) / max(d, 1.0), (z - w["z"]) / max(d, 1.0); fx, fz = -fx, -fz   # no heading: 'behind' = toward the half-track
            else: fx, fz = fx / n_, fz / n_
            sd_ = 1.0 if fx * (z - w["z"]) - fz * (x - w["x"]) >= 0.0 else -1.0   # the half-track's side of the tank
            gx = None
            for q_ in (sd_, -sd_, 0.0):   # v59z216 (FACTS [V sim s310_n17]: escort points (1164,1308) on the canal slope, (1170,1282) / (1178,1282) on the bridge - the half-track turned round there)
                px_, pz_ = w["x"] - fx * APC_ESCORT_BACK_M - fz * q_ * APC_ESCORT_SIDE_M, w["z"] - fz * APC_ESCORT_BACK_M + fx * q_ * APC_ESCORT_SIDE_M
                if self.spot_ok(px_, pz_): gx, gz = px_, pz_; break
            if gx is None:   # nowhere to stand behind it: on to the spot it had, or it stays near it; far off the support clock runs on (s8t311)
                self.ctx.inc("apc_escort_nospot")
                if es is not None and es[0] == w["root"]: return (None, True) if math.hypot(es[1] - x, es[2] - z) < APC_ESCORT_NEAR_M else ((es[1], es[2]), False)
                return (None, True) if d < 60.0 else None
            if es is None or es[0] != w["root"]:
                self.ctx.inc("apc_escort_start")
                if self.n_log < 600: self.n_log += 1; self.ctx.log(f"VESCORT {v.get('name')} spearheads with {w.get('name')} ({d:.0f} m away) - {APC_ESCORT_BACK_M:.0f} m behind it")
            es = st["esc"] = (w["root"], gx, gz, w["x"], w["z"])
        self.ctx.inc("apc_escort_ticks")
        if math.hypot(es[1] - x, es[2] - z) < APC_ESCORT_NEAR_M: return None, True
        return (es[1], es[2]), False
    def pickup_goal(self, v, st, x, z, now):
        """v59z42 (USER: the player's radio 'request a pick up'): drive to the player, wait PICKUP_WAIT_S there (or until he is aboard) -> (goal, halt) or None"""
        pk = st.get("pickup")
        if not pk: return None
        if now - pk[2] > PICKUP_S or "H" in (v.get("crew") or []):
            st.pop("pickup", None); self.ctx.log(f"VPICKUP {v.get('name')} pickup ended ({'player aboard' if 'H' in (v.get('crew') or []) else 'time'})"); return None
        hm = getattr(self.ctx, "cmd", None); hp = hm._hpos() if hm is not None else None
        gx, gz = (hp[0], hp[2]) if hp else (pk[0], pk[1])
        if math.hypot(gx - x, gz - z) > PICKUP_REACH_M: self.ctx.inc("crew_pickup_drive"); return (gx, gz), False
        if st.get("pk_at") is None: st["pk_at"] = now; self.ctx.log(f"VPICKUP {v.get('name')} at the player - waiting {PICKUP_WAIT_S:.0f} s")
        if now - st["pk_at"] > PICKUP_WAIT_S: st.pop("pickup", None); st.pop("pk_at", None); return None
        self.ctx.inc("crew_pickup_wait"); return None, True
    def veh_wet(self, v):
        """v59z135: the vehicle floats - its centre over water (walking-map wet layer) and its root within VEH_WET_DY m of the water level
        (a vehicle on a bridge deck is not)"""
        try:
            nv = self.nav
            if nv is None: return False
            wl_ = getattr(nv, "wl", None)
            if AMPH_REFUGE_ON and hasattr(nv, "_k") and nv._k(v["x"], v["z"]) is None:   # s8t332: outside the walking-map box is_wet is always False (FH Iwo: the LVTa4
                # floating at (420,980) counted as ashore - crew_amph_vd_spot, VABANDON into the sea) -> afloat when its root is near the water level (Nav.swimming's rule)
                return wl_ is not None and (getattr(nv, "wet", None) is not None or getattr(nv, "water", None) is not None) and v.get("y") is not None and v["y"] < wl_ + VEH_WET_DY
            if not nv.is_wet(v["x"], v["z"]): return False
            return wl_ is None or v.get("y") is None or v["y"] < wl_ + VEH_WET_DY
        except Exception: return False
    def veh_deep(self, v):
        """s8t332: afloat in water deeper than PAX_WADE_M over the vehicle-map ground - men must not step out; a hull grounded in the surf (veh_wet True) is not
        (FH Iwo: the LVT4 stopped in 0.57 m of water kept its passengers - see PAX_FIRE_ON). Outside the vehicle map / no water data -> veh_wet"""
        if not self.veh_wet(v): return False
        if not PAX_FIRE_ON: return True
        vn = self.vn; wl_ = getattr(self.nav, "wl", None) if self.nav is not None else None
        if wl_ is None or vn is None or not hasattr(vn, "height"): return True
        try:
            if vn.k(v["x"], v["z"]) is None: return True
            return wl_ - vn.height(v["x"], v["z"]) > PAX_WADE_M
        except Exception: return True
    def _bat_reach(self, v, g, x, z, n):
        """s8t420 BATREACH (rule at ARTY_REACH_ON) -> the battery spot g, or the nearest open vehicle-map cell of the vehicle's own part within
        ARTY_REACH_M of it when no route reaches g"""
        vn = self.vn
        try:
            ks_ = vn.nearest_open(x, z)
            if ks_ is None: return g
            kg_ = vn.nearest_open(g[0], g[1], 12); lab = vn._parts()
            if kg_ is not None and (lab is None or int(lab[kg_]) == int(lab[ks_])): return g
            best = None
            if lab is not None and int(lab[ks_]) != 0:
                import numpy as np
                ls_ = int(lab[ks_]); c = vn.c; r_ = int(ARTY_REACH_M // c) + 1
                ga_, gb_ = int((g[0] - vn.x0) // c), int((g[1] - vn.z0) // c)
                a0, a1, b0, b1 = max(0, ga_ - r_), min(vn.w, ga_ + r_ + 1), max(0, gb_ - r_), min(vn.h, gb_ + r_ + 1)
                if a0 < a1 and b0 < b1:
                    zz, xx = np.nonzero(lab.reshape(vn.h, vn.w)[b0:b1, a0:a1] == ls_)
                    if len(zz):
                        cx_, cz_ = vn.x0 + (xx + a0 + 0.5) * c, vn.z0 + (zz + b0 + 0.5) * c; d_ = np.hypot(cx_ - g[0], cz_ - g[1]); j_ = int(np.argmin(d_))
                        if d_[j_] <= ARTY_REACH_M: best = (float(cx_[j_]), float(cz_[j_]))
            elif lab is None and kg_ is None:
                kq_ = vn.nearest_open(g[0], g[1], int(ARTY_REACH_M // vn.c)); best = vn.xz(kq_) if kq_ is not None else None
            if best is None: self.ctx.inc("crew_arty_reach_none"); return g
            self.ctx.inc("crew_arty_reach")
            if self.ctx.rn("crew_arty_reach") <= 40: self.ctx.log(f"VBATTERY {v['name']} at ({x:.0f},{z:.0f}): no vehicle route reaches ({g[0]:.0f},{g[1]:.0f}) for {n} - battery at the nearest reachable spot ({best[0]:.0f},{best[1]:.0f}), {math.hypot(best[0] - g[0], best[1] - g[1]):.0f} m off")
            return best
        except Exception: self.ctx.inc("crew_arty_reach_exc"); return g
    def _land_xz(self, x, z):
        """s8t332: (x, z) is dry ground the walking map knows - inside its box and not wet (Nav.is_wet is False outside the box: FH Iwo's carrier spawner (362,990)
        out at sea was the LVTa4's one 'dry' refuge)"""
        nv = self.nav
        if nv is None or not hasattr(nv, "is_wet"): return False
        try: return (not hasattr(nv, "_k") or nv._k(x, z) is not None) and not nv.is_wet(x, z)
        except Exception: return False
    def _land_spawn(self, s_):
        """s8t332: a vehicle spawner on dry land the walking map knows, not a ship / landing-craft one"""
        sea_ = ("carrier", "destroyer", "battleship", "sub", "lcvp", "boat", "landing")
        return not any(k in (s_.get("spawner") or "").lower() for k in sea_) and self._land_xz(s_["pos"][0], s_["pos"][2])
    def _shore_refuge(self, x, z, thr, gain):
        """s8t332: a dry open spot near (x, z) for an amphibious vehicle ashore that must draw back from the threats thr [(x, z)] - on rings AMPH_SHORE_R round it
        (every AMPH_RING_DEG), dry with AMPH_INLAND_M of dry open ground on all four sides, gain m farther from the nearest threat than the vehicle is now (or
        ARTY_SAFE_M from all), not nearer to any threat than it is; the nearest such spot -> (x, z) or None"""
        nv, vn = self.nav, self.vn
        if nv is None or vn is None or not thr: return None
        def ok_(x_, z_):
            try: return self._land_xz(x_, z_) and vn.open_c(vn.k(x_, z_))
            except Exception: return False
        dv_ = min(math.hypot(x - q[0], z - q[1]) for q in thr); r_, r1_, dr_ = AMPH_SHORE_R; n_ = int(round(360.0 / AMPH_RING_DEG))
        try:
            while r_ <= r1_:
                best_ = None
                for k_ in range(n_):
                    a_ = math.radians(k_ * AMPH_RING_DEG); x_, z_ = x + math.sin(a_) * r_, z + math.cos(a_) * r_
                    dn_ = min(math.hypot(x_ - q[0], z_ - q[1]) for q in thr)
                    if not (dn_ >= ARTY_SAFE_M or dn_ > dv_ + gain): continue
                    if dn_ < ARTY_SAFE_M and any(math.hypot(x_ - q[0], z_ - q[1]) < math.hypot(x - q[0], z - q[1]) for q in thr): continue   # review s8t332: not nearer to ANY threat (as the docstring says)
                    if not ok_(x_, z_) or not all(ok_(x_ + AMPH_INLAND_M * dx_, z_ + AMPH_INLAND_M * dz_) for dx_, dz_ in ((1, 0), (-1, 0), (0, 1), (0, -1))): continue
                    if best_ is None or dn_ > best_[0]: best_ = (dn_, x_, z_)
                if best_ is not None: return (best_[1], best_[2])
                r_ += dr_
        except Exception: self.ctx.inc("crew_shore_refuge_exc")
        return None
    def _shore_keep(self, st, x, z, thr, now):
        """review s8t332 (_shore_refuge searches round the vehicle's own position, so a refuge picked anew each tick moved with the hull, always 30 m or more
        ahead: the arty 'fires from its refuge' stand never fired, the APC's keep rule could not hold it): the remembered shore refuge st['shore_ref'] (x, z, t)
        while a flee tick used it within SHORE_KEEP_S, it is still dry open ground, and it is within 20 m of the vehicle or not nearer to the nearest threat
        than the vehicle is (5 m slack) -> (x, z) or None"""
        r_ = st.get("shore_ref")
        if r_ is None or now - r_[2] > SHORE_KEEP_S or not thr: return None
        try:
            if not (self._land_xz(r_[0], r_[1]) and (self.vn is None or self.vn.open_c(self.vn.k(r_[0], r_[1])))): return None
        except Exception: return None
        dv_ = min(math.hypot(x - q[0], z - q[1]) for q in thr); dr_ = min(math.hypot(r_[0] - q[0], r_[1] - q[1]) for q in thr)
        if math.hypot(r_[0] - x, r_[1] - z) < 20.0 or dr_ >= dv_ - 5.0:
            self.ctx.inc("crew_shore_ref_kept"); return (r_[0], r_[1])
        return None
    def _route_ok(self, v, c):
        """s8t368 APCFLEEROUTE: goal c has an open cell (within 12 cells) in the vehicle's part of the vehicle map (no map / no part labels: an open cell is enough)"""
        vn = self.vn
        if vn is None: return True
        try:
            s_, g_ = vn.nearest_open(v["x"], v["z"]), vn.nearest_open(c[0], c[1], 12)
            if s_ is None or g_ is None: return False
            if self.amphibious(v): return True
            lab = vn._parts() if hasattr(vn, "_parts") else None
            return lab is None or (int(lab[s_]) != 0 and int(lab[s_]) == int(lab[g_]))
        except Exception: self.ctx.inc("apc_route_ok_exc"); return True
    def _hit_jink(self, v, x, z, sp, hull, offs, dists=APC_JINK_DISTS, why=None):
        """s8t368 APCHITMOVE -> (x, z): a point dists m out at offs deg off the bearing to the shooter sp (either side; no shooter: off the hull heading),
        open (not learned) and dry, straight-line reachable on the vehicle map, not in a narrow lane; the earliest offset, then the least hull turn; None = none.
        s8t369 APCHITWHY: why (a dict) counts the failed points by cause (closed / wet / lane / line)"""
        vn = self.vn
        if vn is None:
            if why is not None: why["novmap"] = 1
            return None
        bs_ = hd_of(sp[0] - x, sp[2] - z) if sp is not None else hull
        best = None
        for r_, off in enumerate(offs):
            for sg in (1.0, -1.0):
                a_ = bs_ + sg * off
                for d_ in dists:
                    px, pz = x + math.sin(math.radians(a_)) * d_, z + math.cos(math.radians(a_)) * d_
                    if not vn.open_soft(vn.k(px, pz)):
                        if why is not None: why["closed"] = why.get("closed", 0) + 1
                        continue
                    try:
                        if self.nav is not None and hasattr(self.nav, "is_wet") and self.nav.is_wet(px, pz):
                            if why is not None: why["wet"] = why.get("wet", 0) + 1
                            continue
                    except Exception: pass
                    if self.in_lane(px, pz, a_) or not vn.line_wide((x, z), (px, pz)):
                        if why is not None: k_ = "lane" if self.in_lane(px, pz, a_) else "line"; why[k_] = why.get(k_, 0) + 1
                        continue
                    sc_ = (r_, abs(wrap(a_ - hull)))
                    if best is None or sc_ < best[0]: best = (sc_, (px, pz))
                    break
        return best[1] if best else None
    def _hit_away(self, v, x, z, sp, hull, why=None):
        """s8t369 APCHITWHY -> (x, z): a point APC_AWAY_DISTS m out straight away from the shooter sp (180 deg +- APC_AWAY_OFFS; no shooter: along the hull),
        open (a learned cell too) and dry, its 1 m line clear on the vehicle map (no lane / width test); the smallest offset, then the farthest; None = none"""
        vn = self.vn
        if vn is None:
            if why is not None: why["novmap"] = 1
            return None
        bs_ = (hd_of(sp[0] - x, sp[2] - z) + 180.0) if sp is not None else hull
        for off in APC_AWAY_OFFS:
            for sg in ((1.0,) if off == 0.0 else (1.0, -1.0)):
                a_ = bs_ + sg * off
                for d_ in APC_AWAY_DISTS:
                    px, pz = x + math.sin(math.radians(a_)) * d_, z + math.cos(math.radians(a_)) * d_
                    k_ = vn.k(px, pz)
                    if k_ is None or not vn.open_c(k_):
                        if why is not None: why["closed"] = why.get("closed", 0) + 1
                        continue
                    try:
                        if self.nav is not None and hasattr(self.nav, "is_wet") and self.nav.is_wet(px, pz):
                            if why is not None: why["wet"] = why.get("wet", 0) + 1
                            continue
                    except Exception: pass
                    if not vn.line_fine((x, z), (px, pz)):
                        if why is not None: why["line"] = why.get("line", 0) + 1
                        continue
                    return (px, pz)   # counted apc_hitmove_away by the caller (apc_hitmove_<kind>)
        return None
    def _apc_hitmove(self, i, b, v, st, t, pas, now):
        """s8t368 APCHITMOVE (rule at APC_HITMOVE_ON) -> (goal, halt) while a lone APC driver moves out of fire, else None (the mission goes on)"""
        x, z = v["x"], v["z"]
        hp_ = v.get("hp"); hr_ = st.get("hm_hp")
        if hp_ is not None and (hr_ is None or now - hr_[0] > 10.0): st["hm_hp"] = hr_ = (now, hp_)
        if pas or self.veh_wet(v): st.pop("hitmove", None); return None
        if any(c != i and self.seat_role(c, self.ctx.bots.get(c) or {}, v) == "gunner" for c in self.crew_bots(v)): st.pop("hitmove", None); return None
        if any(not isinstance(c, int) for c in (v.get("crew") or [])) or v.get("pcrew"): st.pop("hitmove", None); self.ctx.inc("apc_hitmove_human"); return None   # s8t368 review: a human aboard (the player 'H' / another player) - not alone
        hm = st.get("hitmove")
        if hm is not None and now > hm["until"]: st.pop("hitmove", None); hm = None
        if hm is not None:
            if hm["kind"] == "jink" and hm.get("tp") is not None:   # the cover search answers a tick or two later
                cg_ = self.cover_goal(i, v, st, hm["tp"], now, want="full")
                if cg_ is not None: hm["goal"], hm["kind"] = cg_, "cover"; self.ctx.inc("apc_hitmove_cover")
            if math.hypot(hm["goal"][0] - x, hm["goal"][1] - z) < APC_HITMOVE_ARRIVE_M:
                if self.lane_mouth(v, st, x, z, now): st.pop("hitmove", None); self.ctx.inc("apc_hitmove_mouth"); return None   # never holds in a lane mouth
                st["gsrc"] = "cover"; self.ctx.inc("apc_hitmove_hold"); return None, True
            st["gsrc"] = "cover"; return hm["goal"], False   # 'cover' passes the goal commitment (GOAL_URGENT)
        why = None; h_ = self.hits.last_hit.get(i) if self.hits is not None else None
        if now - st.get("dmg_t", -1e9) < APC_HIT_S: why = "hull hit"
        elif h_ and now - h_[0] < 2.0: why = "driver hit"
        elif (v.get("speed") or 0.0) < APC_HITMOVE_STILL_V:
            try: why = self.pax_under_fire(v, now, [i])
            except Exception: why = None; self.ctx.inc("apc_hitmove_uf_exc")
        if not why: return None
        so_ = getattr(self, "solo", None)
        if so_ is not None and hasattr(so_, "could_swap"):
            try: cs_ = so_.could_swap(i, v, t, now)
            except Exception: cs_ = False; self.ctx.inc("apc_hitmove_swap_exc")
            if cs_: self.ctx.inc("apc_hitmove_swap"); return None   # soloswap.want_gun takes him to the gun later this tick
        sp, who = None, "?"
        if h_ and now - h_[0] < APC_HIT_S and len(h_) > 3 and h_[3] is not None:
            bs_ = self.ctx.bots.get(h_[3]) if isinstance(h_[3], int) else None
            if bs_ is not None and bs_.get("x") is not None: sp = (bs_["x"], (bs_.get("y") or v.get("y") or 0.0) + 1.5, bs_["z"]); who = f"bot{h_[3]}"
            elif h_[3] == "H": who = "H"
        if sp is None:
            ke_ = [e for e in self.known_enemies(t, now, 10.0) if math.hypot(e[0] - x, e[1] - z) < APC_SHOOTER_M]
            if ke_:
                e_ = min(ke_, key=lambda e: math.hypot(e[0] - x, e[1] - z))
                sp = (e_[0], (self.vn.height(e_[0], e_[1]) if self.vn else (v.get("y") or 0.0)) + 1.5, e_[1])
                if who == "?": who = f"bot{e_[3]}" if isinstance(e_[3], int) else "vehicle"
        hull = hd_of(v.get("fx") or 0.0, 1.0 if v.get("fz") is None else v["fz"])
        g_, kind = None, None
        if sp is not None:
            g_ = self.cover_goal(i, v, st, sp, now, want="full")
            if g_ is not None: kind = "cover"
        jw_ = {} if APC_HITWHY_ON else None
        if g_ is None:
            g_ = self._hit_jink(v, x, z, sp, hull, APC_JINK_OFFS, why=jw_)
            if g_ is not None: kind = "jink"
        if g_ is None and APC_HITWHY_ON:   # s8t369 APCHITWHY: why no jink point + straight away from the shooter
            aw_ = {}; g_ = self._hit_away(v, x, z, sp, hull, why=aw_)
            if g_ is not None: kind = "away"
            if self.ctx.rn("apc_hitmove_whylog") < 30:
                self.ctx.inc("apc_hitmove_whylog")
                ds_ = f"{math.hypot(sp[0] - x, sp[2] - z):.0f} m" if sp is not None else "none"
                self.ctx.log(f"VHITNONE {v['name']} bot{i} at ({x:.0f},{z:.0f}) ({why}): no cover spot (shooter {who} {ds_}), jink points failed {jw_ or '-'}"
                             + (f" - straight away to ({g_[0]:.0f},{g_[1]:.0f})" if g_ is not None else f" - no way away either {aw_ or '-'}"))
            if g_ is None: self.ctx.inc("apc_hitmove_away_none")
        if g_ is None: self.ctx.inc("apc_hitmove_none"); return None
        ff_ = st.get("flee_from")
        if ff_ is not None and now - ff_[2] < APC_FLEE_WAIT_S: self.ctx.inc("apc_flee_wait_hit_skip")
        st["hitmove"] = dict(goal=g_, kind=kind, tp=sp, until=now + APC_HITMOVE_S)
        self.ctx.inc("apc_hitmove_start"); self.ctx.inc("apc_hitmove_" + kind)
        if self.ctx.rn("apc_hitmove_start") <= 40:
            ds_ = f"{math.hypot(sp[0] - x, sp[2] - z):.0f} m" if sp is not None else "unknown"
            hs_ = f"hull {hr_[1]:.1f}->{hp_:.1f} in {now - hr_[0]:.0f} s" if (hr_ is not None and hp_ is not None) else "hull ?"
            self.ctx.log(f"VHIT {v['name']}: {hs_}, shooter {who} {ds_} ({why}) - moves to ({g_[0]:.0f},{g_[1]:.0f}) [{kind}]")
        st["gsrc"] = "cover"; return g_, False
    def _flee_route(self, i, v, st, pick, far, e, x, z, now):
        """s8t368 APCFLEEROUTE (rule at APC_FLEE_ROUTE_ON) -> the retreat goal to drive to: pick, or its replacement when pick lies over APC_FLEE_ROUTE_M away
        or its route stayed at 1 point through 2 stucks / loops (set aside APC_FLEE_BAD_S)"""
        fb_ = st.get("flee_bad")
        if fb_ is not None and now < fb_[1] and math.hypot(fb_[0][0] - pick[0], fb_[0][1] - pick[1]) < 30.0:
            alt_ = st.get("flee_alt"); k_ = st.get("flee_alt_k")
            if APCCLOSE_ON and alt_ is None and now < st.get("flee_far_t", 0.0): return pick   # s8t428: no near refuge found a moment ago - on to the far one
            if APCCLOSE_ON and alt_ is not None and self._ref_stale(st, alt_, k_, e, x, z): alt_ = k_ = None; st["flee_alt"] = st["flee_alt_k"] = None; st.pop("cover_at", None); self.ctx.inc("apc_flee_alt_stale")   # s8t428 APCCLOSE (1)
            if alt_ is None or k_ == "away":   # the cover search answers a tick or two after the first ask: a straight-away point gives way to a refuge / cover spot
                a2_ = self._flee_alt(i, v, st, fb_[0], far, e, x, z, now); k2_ = st.get("flee_alt_k")
                if a2_ is not None and (alt_ is None or k2_ != "away"): alt_ = st["flee_alt"] = a2_; st["flee_alt_e"] = (e["x"], e["z"])
                else: st["flee_alt_k"] = k_ if alt_ is not None else k2_
            if alt_ is not None: self.ctx.inc("apc_flee_alt_keep"); return alt_
            if APCCLOSE_ON and not st.get("cjob"): st["flee_far_t"] = now + APC_REF_FAR_S; self.ctx.inc("apc_flee_far")   # s8t428 (the cover rays are answered)
            return pick
        fr = st.get("flee_rt"); lp_ = (st.get("vd") or {}).get("loop")
        if fr is None or math.hypot(fr["pick"][0] - pick[0], fr["pick"][1] - pick[1]) > 30.0:
            fr = st["flee_rt"] = dict(pick=pick, un0=st.get("unstick_n", 0), lp=lp_, nl=0, plen=0)
        if lp_ is not None and lp_ is not fr["lp"]: fr["lp"] = lp_; fr["nl"] += 1
        g_ = st.get("goal")
        if g_ is not None and st.get("path") and math.hypot(g_[0] - pick[0], g_[1] - pick[1]) < 30.0: fr["plen"] = max(fr["plen"], len(st["path"]))
        stk_ = fr["nl"] + max(0, st.get("unstick_n", 0) - fr["un0"]); d_ = math.hypot(pick[0] - x, pick[1] - z)
        why_ = f"{d_:.0f} m away" if d_ > APC_FLEE_ROUTE_M else (f"no route ({stk_} stucks / loops, {fr['plen']} route points)" if stk_ >= 2 and fr["plen"] <= 1 else None)
        if why_ is None: return pick
        alt_ = self._flee_alt(i, v, st, pick, far, e, x, z, now)
        st["flee_bad"] = (pick, now + APC_FLEE_BAD_S); st["flee_alt"] = alt_; st["flee_alt_e"] = (e["x"], e["z"]); st.pop("flee_rt", None); self.ctx.inc("apc_flee_noroute")
        if self.ctx.rn("apc_flee_noroute") <= 30:
            self.ctx.log(f"VFLEEROUTE {v['name']}: retreat goal ({pick[0]:.0f},{pick[1]:.0f}) {why_} - " + (f"to ({alt_[0]:.0f},{alt_[1]:.0f}) instead" if alt_ is not None else "no other refuge yet"))
        return alt_ if alt_ is not None else pick
    def _ref_stale(self, st, alt, kind, e, x, z):
        """s8t428 APCCLOSE (1) -> True: the replacement refuge alt ('refuge' / 'cover' / 'away') is none against threat e as it stands now"""
        da_, dh_ = math.hypot(alt[0] - e["x"], alt[1] - e["z"]), math.hypot(x - e["x"], z - e["z"])
        if da_ < min(APC_REF_MIN_M, dh_ + 20.0) or da_ < dh_ - 15.0: return True   # within the tank's close reach (and no real gain), or toward it
        if kind == "refuge": return False
        if kind == "away": return math.hypot(alt[0] - x, alt[1] - z) < 12.0   # reached: the next stretch
        e0_ = st.get("flee_alt_e"); return e0_ is not None and math.hypot(e0_[0] - e["x"], e0_[1] - e["z"]) > APC_REF_MOVE_M   # hidden from where the tank was
    def _apc_close_out(self, i, v, st, e, de, now):
        """s8t428 APCCLOSE (2) (3): an enemy tank e de m from the fleeing APC v - its men with anti-tank weapons get out, everyone out of a cornered one"""
        if e.get("vtype") not in TANK_VTS or de > AT_CLOSE_M: st.pop("cl_still", None); return
        sp_ = v.get("speed") or 0.0
        if sp_ < 1.0 and de < APC_CLOSE_M: st.setdefault("cl_still", now)
        else: st.pop("cl_still", None)
        cr_ = self.crew_bots(v); corner_ = st.get("cl_still") is not None and now - st["cl_still"] >= APC_CORNER_S
        if corner_: out_ = cr_; why_ = f"cornered - {e.get('name')} {de:.0f} m away"
        elif sp_ < APC_OUT_V: out_ = [c for c in cr_ if c != i and self.is_at_soldier(c)]; why_ = f"AT weapon - {e.get('name')} {de:.0f} m away"
        else: return
        new_ = [c for c in out_ if c not in self.exit_req]
        for c in new_:
            self.request_exit(c, why_, now, v["root"]); self.gunout[c] = (v["root"], now); self.__dict__.setdefault("bailed", {})[(c, v["root"])] = now
        if not new_: return
        self.ctx.inc("apc_close_corner" if corner_ else "apc_close_at_out", len(new_))
        if self.ctx.rn("apc_close_log") < 40:
            self.ctx.inc("apc_close_log"); self.ctx.log(f"APCCLOSE {v['name']} at ({v['x']:.0f},{v['z']:.0f}): {why_} - {new_} of {cr_} get out")
    def _tank_near(self, v, t, now, r):
        """s8t428 APCCLOSE (4) -> a crewed enemy tank the team knows within r m of vehicle v, which v's own guns do not hurt, else None (kept 1 s)"""
        c_ = self.__dict__.setdefault("_tkn", {}); q_ = c_.get((v["root"], t))
        if q_ is not None and now - q_[0] < 1.0: return q_[1]
        hit_ = None
        for e in self.veh.known_for(t, now):
            if e.get("vtype") not in TANK_VTS or not (e.get("crew") or e.get("pcrew")) or not self.veh.alive(e) or self.veh.vteam(e) in (0, t): continue
            if math.hypot(e["x"] - v["x"], e["z"] - v["z"]) < r and not self.armed_at(v, e): hit_ = e; break
        c_[(v["root"], t)] = (now, hit_)
        if len(c_) > 200: c_.clear()
        return hit_
    def _flee_alt(self, i, v, st, bad, far, e, x, z, now):
        """s8t368 APCFLEEROUTE -> the nearest refuge out of the threat's reach within APC_FLEE_ROUTE_M with a route, else a spot hidden from the threat
        (cover_goal 'full', answered a tick later), else 60 m straight away from it (open, dry, reachable), else None"""
        alts = [c for c in far or () if math.hypot(c[0] - bad[0], c[1] - bad[1]) > 30.0 and 20.0 < math.hypot(c[0] - x, c[1] - z) <= APC_FLEE_ROUTE_M
                and not self.goal_bad(st, c, now) and self._route_ok(v, c)]
        if alts: self.ctx.inc("apc_flee_noroute_refuge"); st["flee_alt_k"] = "refuge"; return min(alts, key=lambda c: math.hypot(c[0] - x, c[1] - z))
        tp = (e["x"], (e.get("y") if e.get("y") is not None else ((self.vn.height(e["x"], e["z"]) if self.vn else 0.0) + 1.5)) + 1.0, e["z"])
        cg_ = self.cover_goal(i, v, st, tp, now, want="full")
        if cg_ is not None and APCCLOSE_ON and math.hypot(cg_[0] - e["x"], cg_[1] - e["z"]) < APC_REF_MIN_M: cg_ = None; self.ctx.inc("apc_flee_cover_near")   # s8t428 APCCLOSE (1)
        if cg_ is not None: self.ctx.inc("apc_flee_noroute_cover"); st["flee_alt_k"] = "cover"; return cg_
        hull = hd_of(v.get("fx") or 0.0, 1.0 if v.get("fz") is None else v["fz"])
        aw_ = self._hit_jink(v, x, z, tp, hull, (180.0, 150.0, 120.0), (60.0, 45.0))
        if aw_ is not None: self.ctx.inc("apc_flee_noroute_away"); st["flee_alt_k"] = "away"; return aw_
        self.ctx.inc("apc_flee_noroute_none"); st["flee_alt_k"] = None; return None
    def _hull_dmg(self, v, now):
        """s8t332: notes a hull hp drop > APC_DMG_MIN of vehicle v (any driver, the player too) -> the time of its last such drop. Review s8t332: a drop first
        seen after a gap > HDMG_GAP_S since the last call (no bot drove, passengers call it only while stopped) is old damage: resynced, not stamped 'now'"""
        hd_ = self.__dict__.setdefault("_hdmg", {}); r_ = hd_.get(v["root"]); hp_ = v.get("hp")
        if hp_ is None: return r_[1] if r_ else -1e9
        if r_ is None: hd_[v["root"]] = r_ = [hp_, -1e9, now]
        if hp_ < r_[0] - APC_DMG_MIN:
            if now - r_[2] <= HDMG_GAP_S: r_[1] = now
            else: self.ctx.inc("crew_hull_dmg_stale")
        r_[0] = hp_; r_[2] = now; return r_[1]
    def pax_under_fire(self, v, now, aboard=None):
        """s8t332 -> why (str) when vehicle v or a man aboard is under fire now, else None: hull damage or a man aboard hit within APC_HIT_S; an enemy brain gunner
        whose target is a man aboard or the vehicle and who fired within PAX_SHOT_S (or sits on a gun with that target for 1 s); the perception danger of a
        man aboard (shots toward him, known enemies firing close) [D]"""
        if now - self._hull_dmg(v, now) < APC_HIT_S: return "the vehicle took damage"
        cb_ = list(aboard) if aboard is not None else self.crew_bots(v)
        for c in cb_:
            h_ = self.hits.last_hit.get(c) if self.hits is not None else None
            if h_ and now - h_[0] < APC_HIT_S: return f"bot{c} aboard was hit"
        aim_ = set(cb_) | {v["root"], ("v", v["root"])}; g_ = getattr(self, "gunner", None); t_ = self.team(cb_[0]) if cb_ else None
        ls_ = getattr(self.perc, "last_shot", {}) if self.perc is not None else {}
        for j, gs_ in ((g_.st or {}).items() if g_ is not None and isinstance(getattr(g_, "st", None), dict) else ()):
            if not isinstance(gs_, dict) or gs_.get("tgt") not in aim_ or (t_ is not None and self.team(j) == t_): continue
            bj_ = self.ctx.bots.get(j) or {}
            if now - ls_.get(j, -1e9) < PAX_SHOT_S or (bj_.get("veh") not in (None, "0x00000000", "0") and now - gs_.get("tgt_t", now) > 1.0):
                return f"enemy gunner bot{j} fires at " + (f"bot{gs_['tgt']}" if isinstance(gs_.get("tgt"), int) else "the vehicle")
        for c in cb_:
            bc = self.ctx.bots.get(c)
            if bc is None: continue
            try: dg_ = self.perc.danger(c, bc, now, self.hits)
            except Exception: dg_ = ""
            if dg_: return f"bot{c}: {dg_}"
        return None
    def jeep_eject(self, root, now):
        """v59z133: (until, why, t0) while jeep root's crew is to dismount under threat, else None"""
        e = self.jeject.get(root); return e if e and now < e[0] else None
    def jeep_threat_near(self, v, t, now, r, mem=JEEP_MEM_S):
        """v59z133: nearest known enemy (soldier or crewed vehicle) within r m of vehicle v (team memory mem s) -> (d, key) or None"""
        best = None
        for ex, ez, kind, key, at in self.known_enemies(t, now, mem):
            d = math.hypot(ex - v["x"], ez - v["z"])
            if d <= r and (best is None or d < best[0]): best = (d, key)
        return best
    def jeep_bump(self, v, st, now, sp_):
        """s8t424 JEEPBUMP (rule at JEEPBUMP_ON) -> why a health drop of jeep v is a bump, not enemy fire, or None"""
        fa_ = (self.ctx.__dict__.get("fired_at") or {}).get(v["root"])
        if fa_ and now - fa_[0] < JEEP_FIRE_S: return None
        if now < st.get("back_until", 0.0) + JEEP_BUMP_S: return "backing off"
        if st.get("stuck") is not None: return "stuck"
        if (st.get("spd_last") or 0.0) - sp_ >= JEEP_CRASH_DV: return f"sudden stop {st.get('spd_last') or 0.0:.0f} -> {sp_:.0f} m/s"
        for r, ov in self.veh.v.items():
            if r != v["root"] and self.veh.alive(ov) and abs((ov.get("y") or 0.0) - (v.get("y") or 0.0)) < 4.0 and math.hypot(ov["x"] - v["x"], ov["z"] - v["z"]) < JEEP_BUMP_M:
                return f"{ov.get('name')} {math.hypot(ov['x'] - v['x'], ov['z'] - v['z']):.0f} m away"
        return None
    def jeep_check(self, i, v, st, t, now, dest, arr_r):
        """v59z133: the driver's test each tick -> why (string) when the crew dismounts, else None (see JEEP DISMOUNT UNDER THREAT)"""
        hp_ = v.get("hp"); sp_ = v.get("speed") or 0.0
        if hp_ is not None:
            if st.get("hp_last") is not None and hp_ < st["hp_last"] - 0.5:
                bump_ = self.jeep_bump(v, st, now, sp_) if JEEPBUMP_ON else None   # s8t424 JEEPBUMP
                if bump_:
                    self.ctx.inc("crew_jeep_bump")
                    if now - st.get("bump_log", -1e9) > 10.0: st["bump_log"] = now; self.ctx.log(f"JEEPBUMP {v['name']} {v['root']} at ({v['x']:.0f},{v['z']:.0f}) lost {st['hp_last'] - hp_:.1f} hp: {bump_} - no enemy fire, the crew stays")
                else: st["vhit_t"] = now
            st["hp_last"] = hp_
        st["spd_last"] = sp_
        dd = math.hypot(dest[0] - v["x"], dest[1] - v["z"])
        if dd > arr_r + JEEP_NEAR_M: return None
        if self.veh_wet(v): self.ctx.inc("crew_jeep_eject_wet_wait"); return None   # v59z135 (USER 2026-11-18: 'Jeeps such as the Schwimmwagen shouldn't bail out when they're still in water. They should wait before they're on land')
        why = None
        if now - st.get("vhit_t", -1e9) < JEEP_FIRE_S: why = "under fire (jeep hit)"
        else:
            for c in v.get("crew") or []:
                bc = self.ctx.bots.get(c) if c != "H" else None
                if bc is None: continue
                try: dg_ = self.perc.danger(c, bc, now, self.hits)
                except Exception: dg_ = ""
                if dg_: why = f"under fire (bot{c}: {dg_})"; break
        if why is None and dd <= arr_r + JEEP_ARRIVE_M:
            ne_ = self.jeep_threat_near(v, t, now, JEEP_ENEMY_R)
            if ne_ is not None: why = f"enemy {ne_[1]} {ne_[0]:.0f} m away on arrival"
        if why is None: return None
        e0 = self.jeject.get(v["root"])
        if not e0 or now >= e0[0]:
            self.ctx.inc("crew_jeep_eject"); self.ctx.log(f"VJEEPEJECT {v['name']} {v['root']} at ({v['x']:.0f},{v['z']:.0f}) {dd:.0f} m from its destination, speed {v.get('speed', 0.0):.1f}: {why} - everybody out (a gunner with a target in its arc stays)")
        self.jeject[v["root"]] = (now + JEEP_EJECT_HOLD_S, why, e0[2] if e0 and now < e0[0] else now)
        return why
    def jeep_dismount_tick(self, i, v, st, t, now):
        """v59z133: the jeep driver's dismount test against its destination - the point it is taking on the way (capopp), its mission point,
        else its goal (drop circle JEEP_DROP_M) -> True while the crew dismounts (brake, everybody out below JEEP_EJECT_V)"""
        cps = self.cp_list(); co = st.get("capopp"); n = (co or {}).get("cp") or st.get("cp"); c = cps.get(n) if n is not None else None
        if c is not None: dest, arr = (c[0], c[1]), max(c[2] * 0.8, JEEP_DROP_M)
        elif st.get("goal") is not None: dest, arr = (st["goal"][0], st["goal"][1]), JEEP_DROP_M
        else: return False
        ej_ = self.jeep_check(i, v, st, t, now, dest, arr)
        if not ej_: return False
        if ej_.startswith("under fire"):   # v59z133b (USER 2026-11-18: 'have it so the jeeps don't brake first before bailing out'): out at once, at any speed
            self.request_exit(i, "jeep dismount: " + ej_, now); return True
        if st.get("mode") != "unload": self.set_mode(st, "unload", now, "dismount: " + ej_); st["unload_t"] = now   # arrival with an enemy close: brakes; passengers out below 2 m/s
        if v["speed"] < JEEP_EJECT_V: self.request_exit(i, "jeep dismount: " + ej_, now)
        return True
    def _plane_in_reach(self, i, b, t, now):
        """s8t376: a free own plane parked within BOARD_BASE_M of bot i"""
        return self.plane_free_near(i, b, t, now, BOARD_BASE_M) is not None
    def plane_free_near(self, i, b, t, now, r, boarding_ok=True):
        """s8t379: the nearest free own plane parked on land within r m of bot i that he may take (kit_gate, not burning / refused; with boarding_ok
        False: nobody else is walking to it) -> plane row or None"""
        own_ = self.cps.owner if self.cps is not None else {}; cpd = self.cp_list() or {}; best = None
        for W in self.veh.v.values():
            if CRAFT_VT.get(W.get("vtype")) != "plane" or W.get("x") is None or not self.veh.alive(W) or (W.get("speed") or 0.0) > 1.0 or W.get("crew") or W.get("pcrew"): continue
            d = math.hypot(W["x"] - b["x"], W["z"] - b["z"])
            if d > r or (best is not None and d >= best[0]) or self.burning(W) or now - self.refused.get(W["root"], -1e9) < 60.0: continue
            if self.naval is not None and self.naval.craft_ship(W) is not None: continue
            if (self.own_team(W) or self.plane_home_team(W, own_, cpd)) != t: continue
            if not boarding_ok and any(j != i and p_ and p_.get("state") == "BOARD" and p_.get("root") == W["root"] for j, p_ in self.ctx.plan.items()): continue
            if not self.kit_gate(i, t, W, "pilot", now): continue
            best = (d, W)
        return best[1] if best else None
    def _field_ride_pin(self, i, b, t, now):
        """s8t375 FIELDRIDE -> the want_board pin ((-99,), jeep, 'driver', d) for the jeep objfield gave bot i, or None (the ride is dropped when the jeep is
        no longer free)"""
        fr = (self.ctx.__dict__.get("field_ride") or {}).get(i)
        if not fr or fr.get("boarded") or now > fr["until"]: return None
        W = self.veh.v.get(fr["jeep"])
        ok_ = W is not None and self.veh.alive(W) and not W.get("crew") and not W.get("pcrew") and (W.get("speed") or 0.0) < 1.5 and not self.burning(W)
        d = math.hypot(W["x"] - b["x"], W["z"] - b["z"]) if W is not None else 1e9
        if not ok_ or d > FIELDRIDE_BOARD_M or any(j != i and p_ and p_.get("state") == "BOARD" and p_.get("root") == fr["jeep"] for j, p_ in self.ctx.plan.items()):
            self.ctx.__dict__["field_ride"].pop(i, None); self.ctx.inc("crew_fieldride_lost"); return None
        self.ctx.inc("crew_fieldride_pin"); return ((-99,), W, "driver", d)
    def _holds_up(self, v, now):
        """s8t435 LANEBOOK (FACTS [sim s435a 20:27:13-20:28:50, Razorback bridge]: an M35Open and three APCs stood 10-35 m before the bridge, 'halt cross' = TANKS LEAD THE CROSSING, 95 s; the Pattons and the
        M551 they waited for stood behind them, held up by them; real 17:26 round: 3 short waits): one of ours stands right behind v and cannot get on because of it"""
        if getattr(getattr(self, "vdrv", None), "lb", None) is None: return False
        for r_, s_ in self.vs.items():
            d_ = s_.get("vd") or {}
            if r_ == v["root"] or d_.get("hit") != v["root"] or d_.get("what") != "veh" or now - d_.get("tp", -1e9) > 1.0: continue
            ov = self.veh.v.get(r_); dr_ = self.driver_of(ov) if ov is not None else None; me_ = self.driver_of(v)
            if dr_ is not None and me_ is not None and (ov.get("speed") or 0.0) < 1.0 and self.team(dr_) == self.team(me_) and self.veh.alive(ov): return True
        return False
    def wheel_call(self, ov, v, i, now):
        """s8t435 WHEELCALL (rule at WHEELCALL_ON; vdrive.jam): bot i's vehicle v is held by ov, our men sit in it and nobody is at the wheel -> one of them is asked
        to it (soloswap.check_back) -> True while v waits for that (WHEELCALL_S)"""
        if not WHEELCALL_ON or getattr(self, "solo", None) is None or "H" in (ov.get("crew") or []) or ov.get("pcrew") or not ov.get("mobile", True): return False
        cb_ = self.crew_bots(ov)
        if not cb_ or self.team(cb_[0]) != self.team(i) or self.role(ov) not in ("tank", "td", "apc", "jeep", "arty") or self.veh_wet(ov): return False
        A = self.__dict__.setdefault("wheel_ask", {}); q = A.get(ov["root"])
        if q is None or now - q["t"] > 20.0:
            q = A[ov["root"]] = dict(t0=now, t=now); self.ctx.inc("wheelcall_ask")
            if self.ctx.rn("wheelcall_ask") <= 40: self.ctx.log(f"WHEELCALL bot{i} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}) is held by {ov.get('name')} at ({ov['x']:.0f},{ov['z']:.0f}), {len(cb_)} of ours aboard, nobody at the wheel - asks for a driver")
        q["t"] = now; return now - q["t0"] < WHEELCALL_S
    def _ride_spot(self, x, z, now):
        """s8t435 RIDESPOT: where a ride to (x, z) ends: the nearest open ground to it that is on no runway, or (x, z)"""
        vn = self.vn
        if not RIDESPOT_ON or vn is None: return (x, z)
        ok_ = lambda a, c: vn.open_c(vn.k(a, c)) and not (self.gvw is not None and self.gvw.on_strip(a, c, now, 3.0) is not None) and not (self.nav is not None and hasattr(self.nav, "is_wet") and self.nav.is_wet(a, c))
        for r in range(0, 85, 6):
            n = max(1, int(r * 1.05))
            for q in range(n):
                a, c = x + r * math.sin(6.2832 * q / n), z + r * math.cos(6.2832 * q / n)
                if ok_(a, c): return (a, c)
        return (x, z)
    def field_ride_goal(self, i, v, st, x, z, now):
        """s8t375 FIELDRIDE: the driver's own ride (objfield.field_ride: his airfield spot) -> (goal, halt) for jeep_mission, or None. Within FIELDRIDE_DROP_M
        (+ the braking lead) everybody gets out on dry ground and the ride ends; he walks the rest under his airfield order"""
        rides = self.ctx.__dict__.get("field_ride") or {}; fr = rides.get(i)
        if not fr or now > fr["until"]: return None
        fr["boarded"] = True
        dd = math.hypot(fr["x"] - x, fr["z"] - z)
        if fr.get("spot") is None: fr["spot"] = self._ride_spot(fr["x"], fr["z"], now)
        gx_, gz_ = fr["spot"]; lead_ = JEEP_LEAD_S * (v.get("speed") or 0.0); far_ = math.hypot(gx_ - fr["x"], gz_ - fr["z"]) > 1.0
        if (math.hypot(gx_ - x, gz_ - z) > 12.0 + lead_) if far_ else (dd > FIELDRIDE_DROP_M + lead_): self.ctx.inc("crew_fieldride_drive"); return self._gs(st, "fieldride", (gx_, gz_)), False   # s8t435 RIDESPOT
        if st.get("mode") != "unload": self.set_mode(st, "unload", now, "field ride: at the airfield"); st["unload_t"] = now
        if (v.get("speed") or 0.0) < 2.0 and not self.veh_wet(v):
            self.request_exit(i, "field ride: at the airfield", now); rides.pop(i, None); self.ctx.inc("crew_fieldride_arrived")
            self.ctx.log(f"FIELDRIDE bot{i} {v.get('name')} at ({x:.0f},{z:.0f}), {dd:.0f} m from his airfield spot - out, walks the rest")
        return None, True
    def _goes_my_way(self, x, z, cp, tcp):
        """s8t429 TRUCKRIDE: a truck to point tcp helps a man at (x, z) whose point is cp"""
        c = self.cp_list() or {}
        if cp not in c or tcp not in c: return False
        d = math.hypot(c[cp][0] - x, c[cp][1] - z)
        return d >= TR_WALK_M and (cp == tcp or math.hypot(c[cp][0] - c[tcp][0], c[cp][1] - c[tcp][1]) <= 0.5 * d)
    def _ride_free(self, W):
        """s8t429 TRUCKRIDE -> (free seats less the men on their way, seat kind)"""
        ss = self.seats(W) or []; coming = [p.get("seat") for p in self.ctx.plan.values() if p and p.get("state") == "BOARD" and p.get("root") == W["root"]]
        free = len(ss) - len(W.get("crew") or []) - len(W.get("pcrew") or []) - len(coming); pas = sum(1 for q in ss[1:] if q.get("role") == "passenger")
        return free, ("passenger" if pas else "gunner"), len(coming), coming.count("driver")
    def _roof_step(self, i, b, v, pl, now):
        """s8t429 ROOFBOARD -> 'walk' (on his way up), 'fail', or None = go on as usual (not on a roof / he is up there)"""
        r = pl.get("roof"); ctx = self.ctx; n3 = getattr(ctx, "nav3d", None); G = getattr(n3, "pg", None); bw = getattr(ctx, "bwalk", None)
        if r is None:
            h = self.vn.height(v["x"], v["z"]) if self.vn is not None and hasattr(self.vn, "height") else None
            if h is None or v["y"] - h < ROOF_UP_M: return None   # (it stands on higher ground)
            if G is None or bw is None: return "fail"
            best = None
            for e_ in (self.data(v).get("entry_pts") or [dict(pos=(0.0, 0.0, 0.0), radius=3.0)]):
                ex, ez = self._ew(v, e_["pos"]); ey = v["y"] + float(e_["pos"][1]); R = 0.8 * float(e_.get("radius") or 3.0)
                for dx, dz in ((0.0, 0.0), (1.5, 0.0), (-1.5, 0.0), (0.0, 1.5), (0.0, -1.5), (2.5, 0.0), (-2.5, 0.0), (0.0, 2.5), (0.0, -2.5)):
                    k = G.nearest(ex + dx, v["y"] - 1.0, ez + dz, 1.0, 2.0)
                    if k is None: continue
                    q = G.p(k); d = math.dist((q[0], q[1] + 1.0, q[2]), (ex, ey, ez))
                    if d <= R and (best is None or d < best[0]): best = (d, q)
            if best is None: return "fail"
            pl["roof"] = r = dict(goal=tuple(best[1])); pl["tmax"] = max(pl.get("tmax", 0.0), ROOF_TMAX_S); pl["path"] = None; ctx.inc("board_roof")
            ctx.rn("board_roof") <= 30 and ctx.log(f"ROOFBOARD bot{i} -> {v['name']} {v['y'] - b['y']:.0f} m up: over the building map to ({best[1][0]:.1f},{best[1][1]:.1f},{best[1][2]:.1f})")
        g = r["goal"]
        if math.hypot(g[0] - b["x"], g[2] - b["z"]) < 0.9 and abs(b["y"] - 1.0 - g[1]) < 1.2: w = "DONE"
        else: w = bw(i, b, pl, now, g)
        if w == "FAIL": ctx.inc("board_roof_fail"); return "fail"
        if w == "DONE":
            pl["roof_done"] = True; pl["goal"] = (g[0], g[2]); pl["vpos"] = (v["x"], v["z"]); pl["path"] = [(g[0], g[2])]; ctx.inc("board_roof_up")
            ctx.log(f"ROOFBOARD bot{i} is up beside the {v['name']} after {now - pl['t0']:.0f} s"); return None
        ctx.inc("board_roof_ticks"); return "walk"
    def _board_wait(self, v, st, t, now, x, z, boarding):
        """s8t429 TRUCKRIDE (4): men on their way to another seat of v are near -> True = stand for them"""
        if (v.get("speed") or 0.0) > 3.5: return False
        n = 0
        for j in boarding:
            p = self.ctx.plan.get(j) or {}; bj = self.ctx.bots.get(j) or {}
            if p.get("seat") != "driver" and now - p.get("t0", -1e9) < BW_PLAN_S and math.hypot(bj.get("x", 1e9) - x, bj.get("z", 1e9) - z) <= BW_NEAR_M: n += 1
        if not n: return False
        q = st.get("bwait")
        if q is None or now - q[1] > BW_AGAIN_S: q = st["bwait"] = [now, now]
        if now - q[0] > BW_S: return False
        if any(math.hypot(e[0] - x, e[1] - z) < TR_ENEMY_M for e in self.known_enemies(t, now)): return False
        if q[0] == now: self.ctx.inc("truck_bw"); self.ctx.log(f"BOARDWAIT {v['name']} at ({x:.0f},{z:.0f}) waits for {n} men on their way") if self.ctx.stats["truck_bw"] <= 80 else None
        q[1] = now; self.ctx.inc("truck_bw_ticks"); return True
    def _ride_join(self, i, b, v, t, pl, now):
        """s8t429 TRUCKRIDE (1) -> (vehicle, seat, metres) of a ride with a team mate at the wheel, or None"""
        cp = (pl or {}).get("cp")
        if not cp or (hash((i, v["root"], int(now / 60.0))) % 100) >= 100 * TR_JOIN_P: return None
        best = None
        for W in self.veh.v.values():
            if self.role(W) != "jeep" or not self.veh.alive(W) or self.burning(W) or (W.get("speed") or 0.0) > 1.5 or now - self.refused.get(W["root"], -1e9) < 60.0: continue
            d = math.hypot(W["x"] - b["x"], W["z"] - b["z"])
            if d > TR_JOIN_M or (best is not None and d >= best[2]) or self.person_drives(W): continue
            dr = self.driver_of(W); free, kind, _n, cd = self._ride_free(W)
            if free <= 0 or (dr is None and not cd) or (dr is not None and self.team(dr) != t) or self.own_team(W) not in (None, t): continue
            tcp = (self.vs.get(W["root"]) or {}).get("cp") if dr is not None else next(((p.get("ride_cp")) for p in self.ctx.plan.values() if p and p.get("state") == "BOARD" and p.get("root") == W["root"] and p.get("seat") == "driver"), None)
            if tcp is not None and not self._goes_my_way(b["x"], b["z"], cp, tcp): continue
            best = (W, kind, d)
        return best
    def _ride_order(self, i, v, st, t, x, z, now, rmax, fwd=None):
        """s8t429 TRUCKRIDE: men on foot within rmax (fwd = the hull's heading: only beside / ahead of it) that go the same way are ordered aboard -> how many"""
        free, kind, _c, _d = self._ride_free(v); tcp = st.get("cp"); out = []; cmd = getattr(self.ctx, "cmd", None); od = st.setdefault("tr_od", {})
        if free <= 0: return 0
        for j, bj in self.ctx.bots.items():
            if j == i or bj.get("kind") != 2 or bj.get("veh") not in (None, "0x00000000", "0") or self.team(j) != t or now - od.get(j, -1e9) < 60.0: continue
            dx, dz = bj["x"] - x, bj["z"] - z; d = math.hypot(dx, dz)
            if d > (rmax if fwd is None else 50.0): continue
            if fwd is not None:
                al = dx * math.sin(math.radians(fwd)) + dz * math.cos(math.radians(fwd)); la = abs(dx * math.cos(math.radians(fwd)) - dz * math.sin(math.radians(fwd)))
                if al < -6.0 or la > rmax: continue
            p = self.ctx.plan.get(j) or {}
            if p.get("state") in TR_BUSY or not self._goes_my_way(bj["x"], bj["z"], p.get("cp"), tcp): continue
            if cmd is not None and ((hasattr(cmd, "ordered") and cmd.ordered(j, now)) or (getattr(cmd, "garrison_keep", None) and cmd.garrison_keep(j))): continue
            if (self.ctx.__dict__.get("field_wait") or {}).get(j) is not None or abs((bj.get("y") or 0.0) - (v.get("y") or 0.0)) > 6.0: continue
            if kind == "gunner" and self.ctx.__dict__.get("kitsel") is not None and not p.get("cp"): continue
            out.append((d, j, p.get("cp")))
        out.sort(); n = 0
        for d, j, cp_ in out[:free]:
            od[j] = now
            if cmd is not None and self.ctx.plan.get(j) and hasattr(cmd, "release"): cmd.release(j)
            self.ctx.plan[j] = dict(state="BOARD", root=v["root"], seat=kind, t0=now, tries=0, tu=0.0, path=None, goal=None, vpos=(v["x"], v["z"]), back=BOARD_REAR_M, tu_wall=1e18, why="truck ride", cp=cp_); n += 1; self.ctx.inc("truck_order")
        if n: self.ctx.log(f"TRUCKRIDE bot{i} {v['name']} at ({x:.0f},{z:.0f}) -> {tcp}: {n} men {[q[1] for q in out[:free]]} ordered aboard ({out[0][0]:.0f} m and on), {free} seats free") if self.ctx.stats["truck_order"] <= 150 else None
        return n
    def ride_wait(self, i, v, st, t, x, z, dcp, now):
        """s8t429 TRUCKRIDE (2), (3) -> True while the driver stands for men on their way to him"""
        if not TRUCKRIDE_ON or len(self.seats(v) or []) < 3: return False
        tr = st.get("tr")
        if tr is None or tr["i"] != i: tr = st["tr"] = dict(i=i, ph="start", t0=now, last=now, n=0, c=-1e9)
        if tr["ph"] == "go":
            if now - tr["c"] < 0.5 or now - tr["last"] < TR_STOP_EVERY_S or dcp < TR_LAST_M: return False
            tr["c"] = now; lim = TR_STOP_S
            if any(math.hypot(e[0] - x, e[1] - z) < TR_ENEMY_M for e in self.known_enemies(t, now)): return False
            if not self._ride_order(i, v, st, t, x, z, now, TR_ROAD_M, math.degrees(math.atan2(v.get("fx") or 0.0, v.get("fz") or 1.0))): return False
            tr.update(ph="stop", t0=now); self.ctx.inc("truck_stop")
        free, _k, coming, _d = self._ride_free(v); w = now - tr["t0"]; lim = TR_WAIT_S if tr["ph"] == "start" else TR_STOP_S
        if tr["ph"] == "start" and now - tr["c"] > 2.0 and free > 0 and dcp > TR_LAST_M:
            tr["c"] = now; coming += self._ride_order(i, v, st, t, x, z, now, TR_START_M)
        near = any(math.hypot(e[0] - x, e[1] - z) < TR_ENEMY_M for e in self.known_enemies(t, now))
        if (coming > 0 or (tr["ph"] == "start" and w < 1.5)) and w < lim and not near: self.ctx.inc("truck_wait"); return True
        n_ = len(v.get("crew") or []) - 1; self.ctx.inc("truck_go_%d" % min(5, n_))
        self.ctx.log(f"TRUCKRIDE bot{i} {v['name']} leaves after {w:.0f} s ({tr['ph']}) with {n_} men aboard -> {st.get('cp')} {dcp:.0f} m") if self.ctx.rn("truck_wait") <= 4000 and (n_ > 0 or w > 2.0) else None
        tr.update(ph="go", last=now); return False
    def jeep_mission(self, i, b, v, st, t, now):
        x, z = v["x"], v["z"]
        pg_ = self.pickup_goal(v, st, x, z, now)
        if pg_ is not None: return pg_
        if FIELDRIDE_ON:   # s8t375 FIELDRIDE: a waiter's ride to his airfield comes before the point
            fg_ = self.field_ride_goal(i, v, st, x, z, now)
            if fg_ is not None: return fg_
        if st["mode"] is None: self.set_mode(st, "flank", now, "start")
        n, cp = self.objective(t, v, "jeep", now)
        if cp is None: return None, True
        if st.get("cp") != n:
            st["cp"] = n; st["goal"] = None; st.pop("amph_done", None); self.ctx.log(f"VJEEP {v['name']} target point {n} ({cp[0]:.0f},{cp[1]:.0f}), {math.hypot(cp[0] - x, cp[1] - z):.0f} m")
        dcp = math.hypot(cp[0] - x, cp[1] - z); bs = self.bs.get(i) or {}
        if bs.get("j0") is None: bs["j0"] = (x, z)
        own = self.cps.owner if self.cps is not None else {}
        if TRUCKRIDE_ON and st["mode"] != "unload":
            try: rw_ = self.ride_wait(i, v, st, t, x, z, dcp, now)
            except Exception as e_: rw_ = False; self.ctx.inc("truck_exc"); self.ctx.log(f"TRUCKRIDE exception {e_!r}") if self.ctx.stats["truck_exc"] <= 3 else None
            if rw_: return None, True
        # v59z31 (USER s8t62: 'Jeep occupants rush to the point ... but they do not get out in time'). FACT [V log 01:26:29-30]: the BlackMedal
        # entered sandBase's drop circle at 24.8 m/s, 'unload' was set, the jeep only coasted (halt = throttle 0) and left the circle 1 s later
        # -> 'unload -> flank: new drive', nobody got out. Now: the drop circle grows by JEEP_LEAD_S x speed (start braking in time), the
        # jeep brakes (reverse throttle) while unloading, and 'unload' holds until it has stopped and is empty, up to JEEP_UNLOAD_MAX_S [D]
        if st["mode"] == "unload" and now - st.get("unload_t", now) < JEEP_UNLOAD_MAX_S and (v["speed"] > 0.5 or len(v.get("crew") or []) + len(v.get("pcrew") or []) > 1):
            if v["speed"] < 2.0 and not self.veh_wet(v): self.request_exit(i, f"jeep at {st.get('cp')}", now)   # v59z135: on land only
            return None, True
        drop_ = dcp < max(cp[2] * 0.8, JEEP_DROP_M) + JEEP_LEAD_S * v["speed"] and own.get(n) != t and math.hypot(x - bs["j0"][0], z - bs["j0"][1]) > JEEP_DROP_M
        if drop_ and st["mode"] != "unload" and self._lane_stop(st, x, z, dcp, now): return (cp[0], cp[1]), False   # s8t435: first clear of the narrow way
        if drop_:
            # s8t50 (USER s8t49: 'Jeep occupants should move quick and quickly get out when at their destinations'): at a point we do not own,
            # everybody gets out (passengers: mode 'unload' + slow -> exit; driver: below 2 m/s) and takes it on foot [D]
            if st["mode"] != "unload": self.set_mode(st, "unload", now, f"at {n}"); st["unload_t"] = now
            self.refused[v["root"]] = now - 30.0   # nobody re-boards it for 30 s (they take the point on foot) [D]
            if v["speed"] < 2.0 and not self.veh_wet(v): self.request_exit(i, f"jeep at {n}", now)   # v59z135: on land only
            return None, True
        if st["mode"] == "unload": self.set_mode(st, "flank", now, "new drive")   # s8t54 audit: 'unload' stayed set for the next driver -> its passengers would get out at every slow-down
        if dcp < cp[2] * 0.5:   # inside the capture radius: hold until it turns
            if own.get(n) == t: st.setdefault("hold_t0", now)   # v59z178: parked at our own point (drive: JEEP_IDLE_EXIT_S)
            return None, True
        st.pop("hold_t0", None)
        if own.get(n) != t and st.get("amph_done") != n:   # v59z125: an amphibious jeep comes in over the water from the flank / rear
            ap_ = self.amph_flank(v, st, n, cp, t, now, max(cp[2], JEEP_DROP_M) + AMPH_STANDOFF_M)
            if ap_ is not None:
                if math.hypot(ap_[0] - x, ap_[1] - z) > AMPH_REACH_M: return self._gs(st, "amph", ap_), False
                st["amph_done"] = n
        return (cp[0], cp[1]), False
    def _arty_thr(self, v, e, x, z):
        """s8t332 (AMPH_REFUGE_ON): known-enemy row e can hurt artillery v at (x, z) - never a plane or a man in one (driving away cannot escape it; FH Iwo: a Zero
        at 96 m sent the LVTa4 to sea); for an amphibious gun a soldier without an AT kit only within ARTY_AMPH_INF_M"""
        if not AMPH_REFUGE_ON: return True
        try:
            if e[2] == "vehicle":
                ev = self.veh.v.get(e[3]); return not (ev is not None and ev.get("vtype") in PLANE_VTS)
            if self.plane_crew(e[3]): return False
            if not e[4] and (self.data(v) or {}).get("amphibious"): return math.hypot(e[0] - x, e[1] - z) < ARTY_AMPH_INF_M
        except Exception: pass
        return True
    def _in_way(self, x, z):
        """s8t428 ARTYROAD: (x, z) has a road within BAT_ROAD_M or lies in a passage less than BAT_PASS_M wide; s8t429: or on a runway / take-off line"""
        vn = self.vn
        if self.gvw is not None and self.gvw.on_strip(x, z, time.time(), 6.0) is not None: return True
        lb_ = getattr(getattr(self, "vdrv", None), "lb", None)
        if lb_ is not None and lb_.near(x, z, LANE_CLEAR_M): return True   # s8t435 LANEBOOK (FACT [V 17:31:09-17:31:33]: an M109 fired from (1146,620), the bridge's mouth, its battery point (1135,628) 'not in the way')
        if not vn.fine_open(x, z):   # (a point on blocked ground is driven to as the open cell nearest it)
            k_ = vn.nearest_open(x, z); x, z = vn.wp(k_) if k_ is not None else (x, z)
        if vn.on_road(x, z) or any(vn.on_road(x + BAT_ROAD_M * math.sin(q * 0.7854), z + BAT_ROAD_M * math.cos(q * 0.7854)) for q in range(8)): return True
        if not vn.fine_open(x, z): return False
        return any(sum(vn.span(x, z, math.sin(q * 0.3927), math.cos(q * 0.3927), BAT_PASS_M, 1.0)) < BAT_PASS_M for q in range(8))
    def _off_road(self, v, x, z):
        """s8t428 ARTYROAD -> the nearest open spot within 45 m of (x, z) that is not in the way, or None (also when (x, z) is clear itself)"""
        vn = self.vn
        if not ARTYROAD_ON or vn is None: return None
        near_ = self._in_way
        if not near_(x, z): return None
        wet_ = self.nav.is_wet if self.nav is not None and hasattr(self.nav, "is_wet") else (lambda a, c: False)
        for r_ in (8.0, 12.0, 16.0, 22.0, 30.0, 45.0):
            c_ = [(x + r_ * math.sin(q * 0.3927), z + r_ * math.cos(q * 0.3927)) for q in range(16)]
            for p in c_:
                if vn.open_soft(vn.k(*p)) and vn.fine_open(*p) and not wet_(*p) and not near_(*p) and min(vn.span(p[0], p[1], 1.0, 0.0, 6.0) + vn.span(p[0], p[1], 0.0, 1.0, 6.0)) >= 2.5 and self._route_ok(v, p): return p
        return None
    def arty_mission(self, i, b, v, st, t, now):
        x, z = v["x"], v["z"]; known = self.known_enemies(t, now)
        kthr = [e for e in known if self._arty_thr(v, e, x, z)]   # s8t332: what can hurt it (the flee rules); the battery placement still keeps clear of every known enemy
        if st["mode"] is None: self.set_mode(st, "battery", now, "start")
        # s8t311 (FACTS [V round 21:44-21:54 VDRV]: the Wespe stood at its spawn (935,1515) in 'flee' for 239 + 181 s, the Priest 216 s, without a shot - an enemy known within 180 m in the last 60 s
        # kept it there, in a base under attack that is always): at its refuge with nobody within ARTY_STAND_M it is a battery again, where it stands, and leaves only for someone that near
        sd_ = st.get("arty_stand")
        if sd_ is not None:
            if any(math.hypot(e[0] - x, e[1] - z) < ARTY_SAFE_M for e in kthr): sd_[2] = now
            if now - sd_[2] > ARTY_STAND_S or math.hypot(sd_[0] - x, sd_[1] - z) > 60.0: st.pop("arty_stand", None); sd_ = None; st["bat"] = None
        close = [e for e in kthr if math.hypot(e[0] - x, e[1] - z) < (120.0 if sd_ is None else ARTY_STAND_M)]
        if close and AMPH_REFUGE_ON and now - st.get("arty_nr", -1e9) < 20.0: close = []; self.ctx.inc("crew_arty_nr_hold")   # s8t332: it found no dry refuge 20 s ago and stands - no flee / stand flip every tick
        if close and sd_ is not None: st.pop("arty_stand", None); sd_ = None
        if close and st["mode"] != "flee":
            st.pop("bat_near", None); self.set_mode(st, "flee", now, f"enemy {close[0][3]} at {math.hypot(close[0][0] - x, close[0][1] - z):.0f} m")
        if st["mode"] == "flee":
            # v59z120 (USER 2026-11-17: tanks / arty drive back and forth. FACT [V log 00:01:46-00:06:03, SdKfz7Flak18 bot58]: 8 flee / battery
            # cycles in 4.3 min, every one 'enemy 55 at 116-120 m' -> 15 s back to the spawn -> 'clear' -> toward the battery -> 118 m again: one
            # threshold (120 m) for going and coming back): back to the battery only when no known enemy is within ARTY_SAFE_M (the 180 m a new
            # battery keeps) [D]
            far_ = not any(math.hypot(e[0] - x, e[1] - z) < ARTY_SAFE_M for e in kthr)
            # v59z156 (USER 2026-11-22: bots 'moving in a continuous circle ... a feedback loop'. FACT [V log 22:06-22:38]: SdKfz7Flak18 bot15 17
            # flee / battery changes, every 'clear' exactly 15 s after the flee (22:09:32 -> 47, 22:11:19 -> 34, 22:11:52 -> 22:12:07 ...), the same
            # enemy again 4-27 s later each time (0x1F03F28C, 0x1EF71DDC, 0x1EE81C34 at 88-118 m); 15 of the 16 goal reversals of artillery in the
            # VDRV samples; the team forgets a vehicle after 6 s and a soldier after 8 s unseen (vehicles.MEM_S / perception.MEM_S), and from its
            # spawn the gun does not see the enemy, so its own retreat cleared the threat that sent it back): the gun keeps every enemy it knew
            # within ARTY_SAFE_M (position, last time known) and goes back to the battery only when none was known in the last ARTY_THREAT_MEM_S;
            # a destroyed vehicle drops out at once [D]
            tm_ = st.setdefault("arty_thr", {})
            for e in kthr:
                if math.hypot(e[0] - x, e[1] - z) < ARTY_SAFE_M: tm_[e[3]] = (e[0], e[1], now, e[2])
            for k_ in [k_ for k_, r_ in tm_.items() if now - r_[2] > ARTY_THREAT_MEM_S or (r_[3] == "vehicle" and not (self.veh.v.get(k_) and self.veh.alive(self.veh.v[k_])))]: tm_.pop(k_, None)
            if far_ and tm_: far_ = False; self.ctx.inc("crew_arty_flee_mem")
            if not far_ and now - st["t_mode"] > 15.0 and not close: self.ctx.inc("crew_arty_flee_hold")
            if far_ and now - st["t_mode"] > 15.0: self.set_mode(st, "battery", now, f"clear (no known enemy within {ARTY_SAFE_M:.0f} m, none in the last {ARTY_THREAT_MEM_S:.0f} s)")
            sp = [s for s in self.mode_spawns() if self.spawner_mine(s, t)]   # v59z230: this layout, not spawners behind the enemy's points
            if (self.data(v) or {}).get("amphibious") and self.nav is not None and hasattr(self.nav, "is_wet"):   # review s8t330: an amphibious gun's refuge is on land when the team has one -
                try:   # a dry spawner, else an own control point (FH Iwo_Jima: every US spawner is at sea, the flee went back into the water)
                    dry_ = (lambda s: self._land_spawn(s)) if AMPH_REFUGE_ON else (lambda s: not self.nav.is_wet(s["pos"][0], s["pos"][2]))   # s8t332: inside the walking map, no ship spawner
                    dsp_ = [s for s in sp if dry_(s)]
                    if not dsp_:
                        own_ = self.cps.owner if self.cps is not None else {}
                        dsp_ = [dict(pos=(c[0], 0.0, c[1]), spawner="cp " + str(n_)) for n_, c in self.cp_list().items() if own_.get(n_) == t and (self._land_xz(c[0], c[1]) if AMPH_REFUGE_ON else not self.nav.is_wet(c[0], c[1]))]
                    thr_ = [(e[0], e[1]) for e in (kthr if AMPH_REFUGE_ON else known)] + [(r_[0], r_[1]) for r_ in tm_.values()]   # review s8t330: a land refuge only AWAY from the threat (a front-line point is none)
                    if thr_:
                        dv_ = min(math.hypot(x - q[0], z - q[1]) for q in thr_)
                        def away_(s):
                            dn_ = min(math.hypot(s["pos"][0] - q[0], s["pos"][2] - q[1]) for q in thr_); return dn_ >= ARTY_SAFE_M or dn_ > dv_ + 30.0
                        n0_ = len(dsp_); dsp_ = [s for s in dsp_ if away_(s)]
                        if n0_ and not dsp_: self.ctx.inc("crew_arty_flee_land_toward")
                    if dsp_: sp = dsp_; self.ctx.inc("crew_arty_flee_land")
                    elif AMPH_REFUGE_ON and not self.veh_wet(v):   # s8t332: ashore with no land refuge away from the threat - never back into the sea (FH Iwo: both LVTa4 lives)
                        sr_ = (self._shore_keep(st, x, z, thr_, now) or self._shore_refuge(x, z, thr_, 30.0)) if thr_ else None   # review s8t332: kept, so the stand below can fire there
                        if sr_ is not None:
                            st["shore_ref"] = (sr_[0], sr_[1], now)
                            sp = [dict(pos=(sr_[0], 0.0, sr_[1]), spawner="shore")]; self.ctx.inc("crew_arty_flee_shore")
                        else:   # nowhere dry to draw back to: it stands and fires where it is (the 'fires from its refuge' rule)
                            st["arty_stand"] = [x, z, now]; st["arty_nr"] = now; st["bat_t"] = now; st.pop("bat_near", None); st["bat"] = (x, z); st["bat_logged"] = None; self.ctx.inc("crew_arty_flee_stand")
                            self.set_mode(st, "battery", now, "ashore, no dry refuge away from the threat - stands and fires (never back into the sea)"); return None, True
                    elif AMPH_REFUGE_ON:   # afloat with no land refuge: the shore battery, else the old spawners without ship decks (FH Iwo: life 1 jammed on the carrier's hull)
                        bq_ = st.get("bat")
                        if bq_ is not None and self._land_xz(bq_[0], bq_[1]): sp = [dict(pos=(bq_[0], 0.0, bq_[1]), spawner="battery")]; self.ctx.inc("crew_arty_flee_wet_bat")
                        else:
                            sea_ = ("carrier", "destroyer", "battleship", "sub")
                            sp = [s for s in sp if not any(k_ in (s.get("spawner") or "").lower() for k_ in sea_)] or sp
                except Exception: self.ctx.inc("crew_arty_flee_land_exc")
            if sp:
                s0 = min(sp, key=lambda s: math.hypot(s["pos"][0] - x, s["pos"][2] - z))
                pe_ = st.get("arty_pe")   # the route to a spawner can end 14 m or more short of it (its cell is blocked)
                if pe_ is None or pe_[0] != (s0["pos"][0], s0["pos"][2]):
                    kq_ = self.vn.nearest_open(s0["pos"][0], s0["pos"][2], 12) if self.vn else None; pe_ = st["arty_pe"] = ((s0["pos"][0], s0["pos"][2]), self.vn.xz(kq_) if kq_ is not None else (s0["pos"][0], s0["pos"][2]))
                if min(math.hypot(pe_[0][0] - x, pe_[0][1] - z), math.hypot(pe_[1][0] - x, pe_[1][1] - z)) < 15.0 and now - st["t_mode"] > 5.0 and not any(math.hypot(e[0] - x, e[1] - z) < ARTY_STAND_M + 15.0 for e in kthr):
                    bs_ = st.get("bat_shifted"); st["arty_stand"] = [x, z, now]; st["bat_t"] = now; st.pop("bat_near", None)
                    st["bat"] = bs_ if bs_ is not None and math.hypot(bs_[0] - x, bs_[1] - z) < 55.0 and any(math.hypot(x - mx, z - mz) < 15.0 for mx, mz in st.get("masked_pts", [])) else (x, z)   # not onto a spot whose fire was masked
                    st["bat_logged"] = None; self.ctx.inc("crew_arty_stand")
                    self.set_mode(st, "battery", now, f"fires from its refuge (nobody within {ARTY_STAND_M:.0f} m)"); return None, True
                return (s0["pos"][0], s0["pos"][2]), False
            return None, True
        nw_ = st.get("bat_noway") if ARTY_NOWAY_ON else None   # s8t340 (ARTY_NOWAY): a battery where it stands, kept
        if nw_ is not None and (math.hypot(nw_[0] - x, nw_[1] - z) > ARTY_NOWAY_M or now - nw_[2] > ARTY_NOWAY_KEEP_S): st.pop("bat_noway", None); nw_ = None
        if nw_ is None and ARTY_NOWAY_ON and self.vn is not None and not (self.data(v) or {}).get("amphibious") and now - st.get("noway_shift_t", -1e9) > ARTY_NOWAY_KEEP_S:   # review s8t340: not again right after a masked-fire shift left it
            try: shut_ = self.vn.nearest_open(x, z) is None
            except Exception: shut_ = False
            if shut_:
                nw_ = st["bat_noway"] = (x, z, now, "map"); self.ctx.inc("crew_arty_noway_map")
                if self.ctx.rn("crew_arty_noway_map") <= 20: self.ctx.log(f"VBATTERY {v['name']} at ({x:.0f},{z:.0f}): the vehicle map has no open cell near it (no route out) - battery here")
        if nw_ is not None:
            if st.get("bat") != (nw_[0], nw_[1]): st["bat"] = (nw_[0], nw_[1]); st["bat_here"] = st["bat"]; st["bat_shifted"] = st["bat"]; st["bat_logged"] = None
            st["bat_t"] = now
        elif ARTY_NOWAY_ON and now - st.get("noway_shift_t", -1e9) < ARTY_NOWAY_KEEP_S and st.get("bat") is not None and st.get("bat") == st.get("bat_shifted"):
            st["bat_t"] = now   # second review s8t340: the masked-fire shift that left a no-way battery is kept (no 45 s re-pick of a battery it has no route to)
        if st.get("bat") is None or (now - st.get("bat_t", 0) > 45.0 and sd_ is None):
            # v53c (s7t2: the Priest drove to the front point FIRSTLINE_middle - when defending, 'own point nearest the objective' WAS the
            # objective): battery on the line objective -> own spawners, ARTY_STANDOFF_M from the objective (or at the spawners when nearer),
            # stepped back until ARTY_SAFE_M from every known enemy [D]
            n, cp = self.objective(t, v, "arty", now)
            sp = [s_["pos"] for s_ in self.mode_spawns() if self.spawner_mine(s_, t)]   # v59z230 (as the flee refuge above)
            if cp is None or not sp: st["bat"] = (x, z)
            else:
                ax, az = sum(p[0] for p in sp) / len(sp), sum(p[2] for p in sp) / len(sp); dd = math.hypot(ax - cp[0], az - cp[1]) or 1.0
                k = min(self.arty_standoff, dd); g = (cp[0] + (ax - cp[0]) / dd * k, cp[1] + (az - cp[1]) / dd * k)   # v59z69: human artillery kill range (all replays), was 300 m
                for _ in range(8):
                    if all(math.hypot(e[0] - g[0], e[1] - g[1]) >= ARTY_SAFE_M for e in known) or math.hypot(ax - g[0], az - g[1]) < 20.0: break
                    g = (g[0] + (ax - cp[0]) / dd * 30.0, g[1] + (az - cp[1]) / dd * 30.0)
                # v59z69 (FACT [V replay d8hmhsud5e]: 349 artillery shots from 66 cells; the Axis battery (1792-1808, 672-720) 96 shots by 3 players,
                # ~240 m west of FIRSTLINE_middle; kills median 187-199 m, shells aimed at the first-line flags): a proven human battery cell of this
                # team near the planned point, in range of the objective and ARTY_SAFE_M from known enemies, is taken (most shots first)
                hb_ = [q for q in self.hbat.get(t, ()) if math.hypot(q[0] - g[0], q[1] - g[1]) <= ARTY_HB_SNAP_M and ARTY_HB_OBJ_M[0] <= math.hypot(q[0] - cp[0], q[1] - cp[1]) <= ARTY_HB_OBJ_M[1]
                       and all(math.hypot(e[0] - q[0], e[1] - q[1]) >= ARTY_SAFE_M for e in known) and not any(math.hypot(q[0] - mx, q[1] - mz) < 15.0 for mx, mz in st.get("masked_pts", []))]
                if hb_: q_ = max(hb_, key=lambda q: q[2]); g = (q_[0], q_[1]); self.ctx.inc("crew_arty_human_bat")
                # v59z78 (USER Tobruk test s8t147: the Wespe 'went up to the sandbags, decided it didn't want to be there ... drove down to the corner of
                # the base and sat there without firing'. FACT [V s8t147 log]: 20:33:45 the Wespe stood 12 m from its battery (1800,710) ('face'); this
                # 45 s re-pick at 20:33:47 gave (1751,804), at 20:34:32 (1800,710) again - the choice follows the known enemies of the moment): the
                # battery it has is KEPT while it still serves - in range of the objective and not a masked spot. An enemy nearer than the 180 m a NEW
                # battery needs does not move it (20:33:42 a Sherman engaged the Wespe from 150 m: with a 180 m rule it would have left all the
                # same); inside 120 m the 'flee' rule above takes over, as before
                o_ = st.get("bat")
                if (o_ is not None and ARTY_HB_OBJ_M[0] <= math.hypot(o_[0] - cp[0], o_[1] - cp[1]) <= ARTY_HB_OBJ_M[1]
                        and not any(math.hypot(o_[0] - mx, o_[1] - mz) < 15.0 for mx, mz in st.get("masked_pts", []))):
                    if math.hypot(o_[0] - g[0], o_[1] - g[1]) > 15.0: self.ctx.inc("crew_arty_bat_kept")
                    g = o_
                if (self.data(v) or {}).get("amphibious"):   # v59z230 (USER 2026-12-02 FH Iwo Jima: 'LVT4A's should try and get to shore as soon as possible as they're more effective from land')
                    gl_ = self.amph_land(g, cp, known)
                    if gl_ is not None and math.hypot(gl_[0] - g[0], gl_[1] - g[1]) > 1.0:
                        self.ctx.inc("crew_arty_bat_landward")
                        if self.ctx.rn("crew_arty_bat_landward") <= 40: self.ctx.log(f"VBATTERY {v['name']} amphibious: ({g[0]:.0f},{g[1]:.0f}) lies in the water - battery on the shore at ({gl_[0]:.0f},{gl_[1]:.0f}), {math.hypot(gl_[0] - cp[0], gl_[1] - cp[1]):.0f} m from {n}")
                        g = gl_
                elif ARTY_REACH_ON and self.vn is not None and g != o_: g = self._bat_reach(v, g, x, z, n)   # s8t420 BATREACH (a kept battery was checked when it was picked)
                if g != o_:
                    gr_ = self._off_road(v, g[0], g[1])   # s8t428 ARTYROAD
                    if gr_ is not None: g = gr_; self.ctx.inc("crew_arty_off_road")
                st["bat"] = g
            if st.get("bat_shifted") and any(math.hypot(st["bat"][0] - mx, st["bat"][1] - mz) < 15.0 for mx, mz in st.get("masked_pts", [])):
                st["bat"] = st["bat_shifted"]   # v57: never back to a spot whose fire was masked
            st["bat_t"] = now
            if st.get("bat_logged") != (st["bat"], n): st["bat_logged"] = (st["bat"], n); self.ctx.log(f"VBATTERY {v['name']} -> ({st['bat'][0]:.0f},{st['bat'][1]:.0f}) for {n}")
        st["face_hd"] = st.get("gun_want_hd") if now - st.get("gun_want_t", -1e9) < GUN_WANT_S else None   # v58r: fresh only (the gunner may have left)
        # v58e (USER 2026-11-02 s7t26: the 2nd Priest at the spawn never moved; FACT s7t25 + s7t26: its gun seat was held by an AI player the DLL maps
        # to no bot (noentry diags: gunner entry dy -0.94 occ 1, occBot -1), every brain gunner was refused, nothing fired from it). A driver whose
        # vehicle has had no brain gunner firing for ARTY_SOLO_S leaves it (E) and fights on foot; the vehicle is refused ARTY_SOLO_REFUSE_S [D]
        if now - st.get("solo_last", -1e9) > 5.0: st["solo0"] = None; st["solo_exit"] = None   # v58r audit: a new seating (same bot re-boarding after the refusal) starts a new count - the old one made it exit at once, then sit halted after 6 presses
        st["solo_last"] = now
        s0 = st.get("solo0")
        if s0 is None or st.get("solo_drv") != i: st["solo0"] = s0 = now; st["solo_drv"] = i
        # v59z78 (FACT [V s8t147]: 20:34:32 'VSOLO bot7 leaves Wespe: no brain gunner firing for 90 s (crew [7, 20])' - bot20 WAS its brain gunner; it had
        # not fired because the Wespe was never in position for ARTY_SETTLE_S (the v59z73 rule) - the driver left and the gun sat masked at the base
        # corner for the rest of the round): the count only runs while NO brain gunner is aboard (the case v58e was written for)
        if any(j != i and (self.bs.get(j) or {}).get("root") == v["root"] and (self.bs.get(j) or {}).get("role") == "gunner" for j in (v.get("crew") or [])):
            st["solo0"] = s0 = now; self.ctx.inc("crew_arty_solo_has_gunner")
        if now - max(s0, st.get("gun_t", -1e9)) > ARTY_SOLO_S:
            ex = st.get("solo_exit")
            if not ex or ex[0] != i:
                st["solo_exit"] = [i, now, 0]; self.refused[v["root"]] = now - 60.0 + ARTY_SOLO_REFUSE_S; self.ctx.inc("crew_arty_solo_exit")
                self.ctx.log(f"VSOLO bot{i} leaves {v['name']}: no brain gunner firing for {now - max(s0, st.get('gun_t', -1e9)):.0f} s (crew {v.get('crew')}) - refused {ARTY_SOLO_REFUSE_S:.0f} s")
            if now - st["solo_exit"][1] >= 1.2 * st["solo_exit"][2] and st["solo_exit"][2] < 6:
                st["solo_exit"][2] += 1; self.ctx.send(f"use {i}")   # E while seated = exit (game Use, 1 s cool-down)
            return None, True
        db_ = math.hypot(st["bat"][0] - x, st["bat"][1] - z)
        if db_ < ARTY_INPOS_M and ARTYROAD_ON and db_ > 4.0 and self.vn is not None and (st.get("inroad_t") or (None,))[0] != (st["bat"], "ok"):   # s8t428 ARTYROAD: near its point but still in the way
            if (st.get("inroad_t") or (None,))[0] != st["bat"]: st["inroad_t"] = (st["bat"], now)
            if now - st["inroad_t"][1] >= BAT_ROAD_S or not self._in_way(x, z) or self._in_way(*st["bat"]): st["inroad_t"] = ((st["bat"], "ok"), now)
            else: self.ctx.inc("crew_arty_clear_road"); return st["bat"], False
        if db_ < ARTY_INPOS_M: return None, True   # v59z75: = the gunner's 'in position' radius (was 10 m: a Wespe 12 m from its point kept pushing)
        # v59z75 (USER Tobruk test s8t144, pic: a Wespe 'trying to drive through the sandbags'. FACT [V s8t144 VDRV / VSTUCK bot8]: battery = the
        # human cell (1800,712) = the CENTRE of a 16 m cell, inside the sandbag ring of the artillery pit; the Wespe stood at (1810,718), 12 m
        # from it, VSTUCK #1-#5 in 13 s, 2 shells in the round). Stuck twice within ARTY_NEAR_M of the battery point -> the battery is HERE.
        k_ = st.get("bat_near")
        if db_ >= ARTY_NEAR_M + 8.0: st.pop("bat_near", None); k_ = None   # s8t311 (FACTS [V 21:50:13 'not in position after 295 s', sim 22:38:14 92 s]: the clock of an earlier stay near it)
        if db_ < ARTY_NEAR_M and (k_ is None or len(k_) < 3 or k_[0] != st["bat"]): st["bat_near"] = k_ = (st["bat"], st.get("unstick_n", 0), now)
        # v59z79 (s8t148: 21:21:21-21:23:17 the Wespe shuffled 15-16 m from its point, 'battery here' only after the 2nd stuck): ARTY_NEAR_S near the
        # point without getting into position = fire from here as well
        if db_ < ARTY_NEAR_M and (st.get("unstick_n", 0) - k_[1] >= 2 or now - k_[2] > ARTY_NEAR_S) and st.get("bat_here") != st["bat"]:
            gr_ = self._off_road(v, x, z) if st.get("bat_off") != st["bat"] else None   # s8t428 ARTYROAD: never fires from the road while there is ground beside it
            if gr_ is not None:
                st["bat"] = st["bat_off"] = gr_; st["bat_t"] = now; st["bat_logged"] = None; st.pop("bat_near", None); self.ctx.inc("crew_arty_off_road_here")
                if self.ctx.rn("crew_arty_off_road_here") <= 20: self.ctx.log(f"VBATTERY {v['name']} at ({x:.0f},{z:.0f}) in the way, {db_:.0f} m short - battery beside it at ({gr_[0]:.0f},{gr_[1]:.0f})")
                return gr_, False
            self.ctx.inc("crew_arty_bat_here"); self.ctx.log(f"VBATTERY {v['name']} {'stuck' if st.get('unstick_n', 0) - k_[1] >= 2 else 'not in position after %.0f s,' % (now - k_[2])} {db_:.0f} m short of ({st['bat'][0]:.0f},{st['bat'][1]:.0f}) - battery here ({x:.0f},{z:.0f})")
            st["bat"] = (x, z); st["bat_here"] = st["bat"]; st["bat_shifted"] = st["bat"]; return None, True
        if ARTY_NOWAY_ON:   # s8t340 (ARTY_NOWAY): stuck ARTY_NOWAY_N times at one place on the way -> a battery there
            # review s8t340: unstick_n counts the vehicle's whole life - only stucks of this mode's drive to THIS battery within ARTY_NOWAY_WIN_S count
            # (a base gate passed on several trips minutes apart is no battery); a new mode starts the count afresh
            un_ = st.get("unstick_n", 0); bk_ = st.get("bat")
            if st.get("nw_tm") != st.get("t_mode") or "nw_un" not in st: st["nw_tm"] = st.get("t_mode"); st["nw_un"] = un_; st["nw_pts"] = []
            sp_ = [q for q in st.get("nw_pts", ()) if len(q) > 4 and q[4] == bk_ and now - q[3] <= ARTY_NOWAY_WIN_S]
            if un_ != st["nw_un"]: st["nw_un"] = un_; sp_.append((x, z, un_, now, bk_))   # where it stood after each stuck
            del sp_[:-ARTY_NOWAY_N]; st["nw_pts"] = sp_
            if len(sp_) >= ARTY_NOWAY_N and all(math.hypot(q[0] - x, q[1] - z) < ARTY_NOWAY_M for q in sp_) and any(math.hypot(x - mx, z - mz) < 15.0 for mx, mz in st.get("masked_pts", [])):
                sp_.clear()   # second review s8t340: never a battery on a spot whose fire was masked (the unstick / plan go on)
            elif len(sp_) >= ARTY_NOWAY_N and all(math.hypot(q[0] - x, q[1] - z) < ARTY_NOWAY_M for q in sp_):
                sp_.clear(); st["bat_noway"] = (x, z, now, "stuck"); self.ctx.inc("crew_arty_noway_stuck")
                if self.ctx.rn("crew_arty_noway_stuck") <= 20: self.ctx.log(f"VBATTERY {v['name']} stuck {ARTY_NOWAY_N} times within {ARTY_NOWAY_M:.0f} m of ({x:.0f},{z:.0f}), {db_:.0f} m short of ({st['bat'][0]:.0f},{st['bat'][1]:.0f}) - battery here")
                st["bat"] = (x, z); st["bat_here"] = st["bat"]; st["bat_shifted"] = st["bat"]; st["bat_logged"] = None; return None, True
        return st["bat"], False
    # ---------------------------------------------------------------- guns
    def _pdy(self, e):
        """v59z131: a soldier's aim height by pose (pose.GUN_POSE_DY: prone -0.75 - tank MGs / coax aimed at the standing height over a prone man)"""
        ps_ = getattr(self.perc, "poses", None)
        try: return ps_.gun_dy(e) if ps_ is not None else 0.0
        except Exception: return 0.0
    def targets_for(self, i, b, t, now, armour_only=False, known_m=None):
        """-> list of dicts: enemies this bot SAW recently (soldiers: perception; vehicles: own sight) + team-known armour (turn toward)"""
        pc = self.perc; out = []
        for e, ts in (pc.seen_all.get(i) or {}).items():
            if now - ts > SEEN_S or armour_only: continue
            o = pc._obj(e)
            if o: out.append(dict(key=e, x=o["x"], y=o["y"] + GUN_AIM_DY + self._pdy(e), z=o["z"], vx=0.0, vz=0.0, seen=True, armour=False, at=self.is_at_soldier(e), mat=None))
        fu_ = self.__dict__.get("futile") or {}
        for v in self.veh.seen_by(i, t, now, max_age=VEH_SEEN_S):   # v59z129: a vehicle seen within VEH_SEEN_S (its position is the game's own)
            if not (v.get("crew") or v.get("pcrew")): self.ctx.inc("crew_tgt_skip_empty"); continue   # v59z139: empty and unarmed (a tractor); v59z167 (USER 2026-11-22: 'Bots shouldn't target empty enemy vehicles'): any empty one
            if fu_.get((i, v["root"]), 0.0) > now: self.ctx.inc("crew_tgt_skip_futile"); continue   # v59z139
            out.append(dict(key=v["root"], x=v["x"], y=v["y"] + self.aim_dy(v), z=v["z"], vx=v.get("vx", 0.0), vz=v.get("vz", 0.0), seen=True, armour=v.get("vtype") in HUNT_TYPES, at=v.get("vtype") == "VTATGun" and bool(v.get("crew") or v.get("pcrew")), mat=v.get("material"), name=v["name"], t=v.get("t"), vt=v.get("vtype")))   # v58r: AT guns aimed at the middle of their collision box
        # v59z31: soldiers the TEAM reported (memory < KNOWN_SOL_S) within KNOWN_SOL_M -> 'known' targets (the turret turns toward them; it
        # fires only once the crew sees them) - tanks reacted only to what their own crew saw [D]
        if not armour_only:
            have_ = {o["key"] for o in out}
            for e, m in (pc.mem.get(t) or {}).items():
                if isinstance(e, tuple) or e in have_ or now - m[3] > KNOWN_SOL_S: continue
                if math.hypot(m[0] - b["x"], m[2] - b["z"]) > (_pm_view_cap(known_m) if known_m else KNOWN_SOL_M): continue   # s8t364 FOGCAP: SHORE_R capped at the view distance
                o = pc._obj(e)
                if o: out.append(dict(key=e, x=o["x"], y=o["y"] + GUN_AIM_DY + self._pdy(e), z=o["z"], vx=0.0, vz=0.0, seen=False, armour=False, at=self.is_at_soldier(e), mat=None))
        for v in self.veh.known_for(t, now):
            if v.get("vtype") in HUNT_TYPES and not any(o["key"] == v["root"] for o in out) and (v["crew"] or v.get("pcrew")):
                out.append(dict(key=v["root"], x=v["x"], y=v["y"] + self.aim_dy(v), z=v["z"], vx=v.get("vx", 0.0), vz=v.get("vz", 0.0), seen=False, armour=True, at=False, mat=v.get("material"), name=v["name"]))
        return out
    def aim_dy(self, v):
        """s8t434 HULLAIM (rules at vehicles.HULLAIM_ON): the height over the position point a vehicle gun aims at"""
        return AT_GUN_AIM_DY if v.get("vtype") == "VTATGun" else _gun_aim_y(v)
    # ---- v53k armour sectors ----
    def aspect(self, tv, sx, sz):
        """sector of vehicle tv facing a shooter at (sx, sz): 'front' / 'side' / 'rear' (ASPECT_COS on its forward from the vehicle list)"""
        n = math.hypot(tv.get("fx", 0.0), tv.get("fz", 1.0)) or 1.0; ux, uz = sx - tv["x"], sz - tv["z"]; L = math.hypot(ux, uz) or 1.0
        c = (tv.get("fx", 0.0) * ux + tv.get("fz", 1.0) * uz) / (n * L)
        return "front" if c > ASPECT_COS else "rear" if c < -ASPECT_COS else "side"
    def face_dmg(self, att, vname, sector):
        """damage modifier of attack group att on vehicle template vname's sector: area-weighted over that sector's hull materials (armorfaces.py);
        the template's single material when the data has no sectors"""
        d = self.vdata.get((vname or "").lower()) or {}; ar = ((d.get("armor") or {}).get("area") or {}).get(sector)
        if not ar: return self.dmg(att, d.get("material", 50))
        tot = sum(ar.values()) or 1.0
        return sum(a * self.dmg(att, m) for m, a in ar.items()) / tot
    def main_att(self, vname):
        d = self.vdata.get((vname or "").lower()) or {}
        w = next((w for s_ in (d.get("seats") or [])[:1] for w in (s_.get("weapons") or []) if w.get("fire_slot") == 8), None)
        return w.get("att_direct") if w else None
    def threat_bearing(self, v, x, z, t, now):
        """v53k: bearing to the most dangerous known enemy armour (its main gun's damage on OUR side sector / range) or AT soldier within 80 m [D]"""
        best = None
        for r, k in (self.veh.known.get(t) or {}).items():
            ev = self.veh.v.get(r)
            if not ev or not (ev["crew"] or ev.get("pcrew")) or now - k[0] > TEAM_MEM_S or not self.veh.alive(ev): continue
            att = self.main_att(ev["name"]); d = math.hypot(ev["x"] - x, ev["z"] - z)
            if att is None or d > ENGAGE_M + 40.0: continue
            w = self.face_dmg(att, v["name"], "side") / (1.0 + d / 100.0)
            if best is None or w > best[0]: best = (w, hd_of(ev["x"] - x, ev["z"] - z), ev["name"])
        for e in self.known_enemies(t, now):
            if e[2] == "soldier" and e[4]:
                d = math.hypot(e[0] - x, e[1] - z)
                if d < 80.0:
                    w = self.face_dmg(226, v["name"], "side") / (1.0 + d / 100.0)
                    if best is None or w > best[0]: best = (w, hd_of(e[0] - x, e[1] - z), f"AT soldier {e[3]}")
        return best
    def urban(self, cp):
        k = (round(cp[0]), round(cp[1]))
        if k not in self._urban:
            if not self.vn: self._urban[k] = False
            else:
                n = b_ = 0
                for dx in range(-int(URBAN_R), int(URBAN_R) + 1, 2):
                    for dz in range(-int(URBAN_R), int(URBAN_R) + 1, 2):
                        if dx * dx + dz * dz > URBAN_R * URBAN_R: continue
                        n += 1; b_ += not self.vn.fine_open(cp[0] + dx, cp[1] + dz)
                self._urban[k] = n > 0 and b_ / n >= URBAN_FRAC
        return self._urban[k]
    def atg_goal(self, i, v, st, t, now, x, z, tgt):
        """v58u: approach / flank spot against a crewed enemy AT gun this tank sees beyond ATG_FIRE_M -> goal or None (see ATG_* constants)"""
        a = st.get("atg")
        if a:
            ev = self.veh.v.get(a["root"]); d = math.hypot(ev["x"] - x, ev["z"] - z) if ev else 0.0
            why = ("gone" if not ev or not self.veh.alive(ev) else "unmanned" if not (ev["crew"] or ev.get("pcrew")) else "time" if now - a["t0"] > ATG_KEEP_S
                   else "reached" if self.at_goal(st, a["goal"], x, z, 10.0) else "in range" if d <= ATG_FIRE_M else None)
            if why is None and self.flank_risk(t, now, x, z, x, z) >= FLANK_ABORT_RISK: why = "infantry risk"
            if why:
                st["atg"] = None; st["atg_t"] = now; self.ctx.inc("crew_atg_end_" + why.split()[0])
                self.ctx.log(f"VATG {v['name']} end: {why} at ({x:.0f},{z:.0f}), gun {d:.0f} m"); return None
            return self.flank_step(x, z, a["goal"])
        if tgt is None or not tgt.get("seen") or tgt.get("vt") != "VTATGun" or tgt["key"] not in self.veh.v or now - st.get("atg_t", -1e9) < ATG_RETRY_S: return None
        ev = self.veh.v[tgt["key"]]
        if not (ev.get("crew") or ev.get("pcrew")) or not self.veh.alive(ev): return None
        d = math.hypot(ev["x"] - x, ev["z"] - z)
        if d <= ATG_FIRE_M: return None
        st["atg_t"] = now
        ylim = (self.seats(ev)[0].get("yaw") or {}) if self.seats(ev) else {}; arc = max(abs(ylim.get("min", -30.0)), abs(ylim.get("max", 30.0)))
        eh = hd_of(ev.get("fx", 0.0), ev.get("fz", 1.0)); gy = ev.get("y") or (self.vn.height(ev["x"], ev["z"]) if self.vn else 0.0)
        friends = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if bj["kind"] == 2 and bj.get("veh") in (None, "0x00000000", "0") and self.team(j) == t]
        best = None; nrej = {"deep": 0, "risk": 0, "blind": 0, "closed": 0}
        for R in ATG_RINGS:
            for k in range(18):
                brg = 20.0 * k; gx, gz = ev["x"] + math.sin(math.radians(brg)) * R, ev["z"] + math.cos(math.radians(brg)) * R
                k_ = self.vn.nearest_open(gx, gz, 5) if self.vn else None
                if self.vn and k_ is None: nrej["closed"] += 1; continue
                if k_ is not None: gx, gz = self.vn.xz(k_)
                fd = min((math.hypot(gx - fx_, gz - fz_) for fx_, fz_ in friends), default=1e9)
                if fd > FLANK_INF_MAX_M: nrej["deep"] += 1; continue
                rk = self.flank_risk(t, now, gx, gz, x, z)
                if rk >= FLANK_RISK_MAX: nrej["risk"] += 1; continue
                sc = rk * 20.0 + math.hypot(gx - x, gz - z) * 0.3
                off = abs(wrap(hd_of(gx - ev["x"], gz - ev["z"]) - eh)); sc += 0.0 if off > arc + ATG_ARC_MARGIN else 120.0   # inside its traverse = it can shoot back
                if self.vn:
                    hy = self.vn.height(gx, gz); gun_ = self.vn.terrain_los((gx, gz), hy + 2.3, (ev["x"], ev["z"]), gy + 0.5); hull_ = self.vn.terrain_los((gx, gz), hy + 1.0, (ev["x"], ev["z"]), gy + 1.0)
                    if not gun_: nrej["blind"] += 1; continue   # our gun could not see it from there
                    sc += 0.0 if not hull_ else 40.0   # hull-down on terrain
                if best is None or sc < best[0]: best = (sc, (gx, gz), off, R)
        if not best:
            self.ctx.inc("crew_atg_nospot"); self.ctx.log(f"VATG {v['name']} no spot vs {ev['name']} {d:.0f} m (rejected {nrej})"); return None
        st["atg"] = dict(root=ev["root"], goal=best[1], t0=now); self.ctx.inc("crew_atg_start" + ("_flank" if best[2] > arc + ATG_ARC_MARGIN else "_front"))
        self.ctx.log(f"VATG {v['name']} -> ({best[1][0]:.0f},{best[1][1]:.0f}) vs {ev['name']} at {d:.0f} m: {best[3]:.0f} m ring, {best[2]:.0f} deg off its barrel (arc {arc:.0f}), score {best[0]:.0f}, rejected {nrej}")
        return self.flank_step(x, z, best[1])
    def flank_goal(self, i, v, st, t, now, x, z):
        """v53k (FM 18-5 3.a(4): tanks are far more vulnerable from the flank / rear): the nearest known enemy armour shows us its FRONT and its side takes
        >= FLANK_GAIN x more from our gun -> a point beside it (enemy heading +-80 deg, radius = range clamped FLANK_R_MIN..MAX), the side nearer to us,
        open on the vehicle map; kept FLANK_MAX_S; ends when its side / rear faces us or it is gone. -> goal or None"""
        fl = st.get("flank")
        if fl:
            ev = self.veh.v.get(fl["root"])
            if not ev or not (ev["crew"] or ev.get("pcrew")) or now - fl["t0"] > FLANK_MAX_S or self.aspect(ev, x, z) != "front" or math.hypot(fl["goal"][0] - x, fl["goal"][1] - z) < 10.0:
                st["flank"] = None; self.ctx.inc("crew_flank_end"); return None
            # v53p (USER 2026-11-01: flanking tanks drove recklessly into enemy lines, leaving their cover - easy prey for infantry):
            # abort when the tank itself gets exposed to enemy infantry / AT on the way; move by bounds with a halt at each bound
            rk = self.flank_risk(t, now, x, z, x, z)
            if rk >= FLANK_ABORT_RISK:
                st["flank"] = None; st["flank_t"] = now; self.ctx.inc("crew_flank_abort")
                self.ctx.log(f"VFLANK {v['name']} abort at ({x:.0f},{z:.0f}): enemy infantry risk {rk:.1f} around the tank"); return None
            b0 = fl.setdefault("b0", (x, z))
            if math.hypot(x - b0[0], z - b0[1]) >= FLANK_BOUND_M:   # FM 17-10 bounding: stop at the end of each bound, look, then go on
                fl["b0"] = (x, z); st["halt_until"] = now + FLANK_HALT_S; self.ctx.inc("crew_flank_bound"); return None
            return self.flank_step(x, z, fl["goal"])
        if now - st.get("flank_t", 0.0) < 10.0: return None
        st["flank_t"] = now; att = self.main_att(v["name"])
        if att is None: return None
        best = None
        for r, k in (self.veh.known.get(t) or {}).items():
            ev = self.veh.v.get(r)
            if not ev or not (ev["crew"] or ev.get("pcrew")) or now - k[0] > TEAM_MEM_S or not self.veh.alive(ev) or ev.get("vtype") not in HUNT_TYPES: continue
            d = math.hypot(ev["x"] - x, ev["z"] - z)
            if d < 60.0 or d > ENGAGE_M + 60.0 or self.aspect(ev, x, z) != "front": continue
            fr, sd = self.face_dmg(att, ev["name"], "front"), self.face_dmg(att, ev["name"], "side")
            if sd < FLANK_GAIN * max(fr, 0.01): continue
            if best is None or d < best[0]: best = (d, ev, fr, sd)
        if not best: return None
        d, ev, fr, sd = best; R = max(FLANK_R_MIN, min(FLANK_R_MAX, d)); eh = hd_of(ev["fx"], ev["fz"]); cands = []
        friends = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if bj["kind"] == 2 and bj.get("veh") in (None, "0x00000000", "0") and self.team(j) == t]
        for off in (80.0, -80.0):
            gx, gz = ev["x"] + math.sin(math.radians(eh + off)) * R, ev["z"] + math.cos(math.radians(eh + off)) * R
            k_ = self.vn.nearest_open(gx, gz, 6) if self.vn else None
            if self.vn and k_ is None: continue
            if k_ is not None: gx, gz = self.vn.xz(k_)
            # v53p: not past our own infantry (a lone tank deep in enemy lines dies to AT), not into known enemy infantry / AT on the way
            fd = min((math.hypot(gx - fx_, gz - fz_) for fx_, fz_ in friends), default=1e9)
            if fd > FLANK_INF_MAX_M: self.ctx.inc("crew_flank_rej_deep"); continue
            rk = self.flank_risk(t, now, gx, gz, x, z)
            if rk >= FLANK_RISK_MAX: self.ctx.inc("crew_flank_rej_risk"); continue
            cands.append((rk, math.hypot(gx - x, gz - z), (gx, gz)))
        if not cands: return None
        rk, _, g = min(cands); st["flank"] = dict(root=ev["root"], goal=g, t0=now, b0=(x, z)); self.ctx.inc("crew_flank")
        self.ctx.log(f"VFLANK {v['name']} enemy {ev['name']} {d:.0f} m shows its front (our gun front {fr:.1f} / side {sd:.1f}) -> flank point ({g[0]:.0f},{g[1]:.0f}) risk {rk:.1f}")
        return self.flank_step(x, z, g)
    def at_goal(self, st, goal, x, z, r):
        """v58r audit (s7t40: the M10's ambush point (654,889) was moved 46 m by spread_goal to (618,918); td_ambush tested arrival against the
        original point, so the M10 sat at the spread spot with no ambush facing for the rest of the round): within r of the goal, or at the
        spread spot chosen for this goal (spread_goal keeps st['spread'] = (original goal, spot, time))"""
        if math.hypot(goal[0] - x, goal[1] - z) < r: return True
        sp = st.get("spread")
        return bool(sp and sp[1] != sp[0] and math.hypot(sp[0][0] - goal[0], sp[0][1] - goal[1]) < 6.0 and math.hypot(sp[1][0] - x, sp[1][1] - z) < max(r, ARRIVE_M))
    def spread_goal(self, v, st, t, goal, now):
        """v53u (USER 2026-11-01: tanks too bunched up; FM 17-10 / FM 18-5: tanks move and fight with intervals so one shell / one AT team cannot
        hit several, and they do not mask each other's fire): a goal within VEH_SPACING_M of another friendly vehicle (its position or its goal)
        is moved to the open point on a ring around it that keeps the most distance; the choice is kept SPREAD_KEEP_S per original goal."""
        sp = st.get("spread")
        others = []
        for r, ov in self.veh.v.items():
            if r == v["root"] or not (ov.get("crew") or ov.get("pcrew")) or self.veh.vteam(ov) != t or not self.veh.alive(ov) or not ov.get("mobile", True): continue
            others.append((ov["x"], ov["z"])); og = (self.vs.get(r) or {}).get("goal")
            if og: others.append((og[0], og[1]))
        def clear(px, pz): return min((math.hypot(px - ox, pz - oz) for ox, oz in others), default=1e9)
        # v53y (s7t17: a Panzer IV's goal moved 5x in 60 s - the spot was re-chosen every 10 s from moving neighbours -> replans, stops, turns):
        # keep the chosen spot while the original goal stays (< 6 m) and the spot keeps at least half the spacing
        if sp and math.hypot(sp[0][0] - goal[0], sp[0][1] - goal[1]) < 6.0 and clear(*sp[1]) >= VEH_SPACING_M * 0.5: return sp[1]
        if clear(*goal) >= VEH_SPACING_M: st["spread"] = (goal, goal, now); return goal
        best = (clear(*goal), goal, 1e9)
        for R in (VEH_SPACING_M, VEH_SPACING_M * 1.5):
            for k in range(8):
                a_ = math.radians(45.0 * k); px, pz = goal[0] + math.sin(a_) * R, goal[1] + math.cos(a_) * R
                kk = self.vn.nearest_open(px, pz, 4) if self.vn else None
                if self.vn and kk is None: continue
                if kk is not None: px, pz = self.vn.xz(kk)
                c = clear(px, pz); det = math.hypot(px - v["x"], pz - v["z"])   # v53y: among spots with the full spacing, the one nearest the tank (least detour)
                if c >= VEH_SPACING_M and (best[0] < VEH_SPACING_M or det < best[2]): best = (c, (px, pz), det)
                elif best[0] < VEH_SPACING_M and c > best[0]: best = (c, (px, pz), det)
        cc_ = self._cap_r(t, goal)   # v59z53 (USER s8t99: 'The tank ... stopped beside the cap outside of the radius ... should get within the cap
        # radius'. FACT [V s8t99 log]: Sherman bot47's goal BigBASE (1101.5,918.2) was spread 52.5 m (1.5 x VEH_SPACING_M) to (1078,966); at_goal
        # counts the spread spot as arrived -> 52 m from a 25 m point for 2 min): a goal inside a point to capture keeps its spot within CAP_SPREAD_F x radius
        if cc_ is not None and math.hypot(best[1][0] - cc_[0], best[1][1] - cc_[1]) > CAP_SPREAD_F * cc_[2]:
            dd_ = math.hypot(best[1][0] - cc_[0], best[1][1] - cc_[1]) or 1.0; k_ = CAP_SPREAD_F * cc_[2] / dd_
            px, pz = cc_[0] + (best[1][0] - cc_[0]) * k_, cc_[1] + (best[1][1] - cc_[1]) * k_
            kk = self.vn.nearest_open(px, pz, 4) if self.vn else None
            if kk is not None: px, pz = self.vn.xz(kk)
            best = (best[0], (px, pz) if math.hypot(px - cc_[0], pz - cc_[1]) <= cc_[2] else goal, best[2]); self.ctx.inc("crew_spread_cap")
        if best[1] != goal: self.ctx.inc("crew_spread")
        st["spread"] = (goal, best[1], now); return best[1]
    def _cap_r(self, t, goal):
        """v59z53: (x, z, radius) of the point to capture (not the team's own) whose capture radius holds the goal; else None"""
        own = self.cps.owner if self.cps is not None else {}
        for n, c in self.cp_list().items():
            if own.get(n) != t and math.hypot(c[0] - goal[0], c[1] - goal[1]) < c[2]: return c
        return None
    def flank_risk(self, t, now, gx, gz, x, z):
        """v53p: enemy infantry the team knows near the flank point (FLANK_INF_R) or near the straight route to it (FLANK_PATH_R); AT soldiers
        count FLANK_AT_W; friendly infantry within FLANK_SUPPORT_R of the point each take FLANK_SUPPORT_W off (supported flank) [D, doctrine]."""
        r = 0.0; L = math.hypot(gx - x, gz - z)
        for ex, ez, kind, key, at in self.known_enemies(t, now):
            if kind != "soldier": continue
            dp = math.hypot(ex - gx, ez - gz)
            if L > 1.0:
                u = max(0.0, min(1.0, ((ex - x) * (gx - x) + (ez - z) * (gz - z)) / (L * L)))
                dl = math.hypot(ex - (x + u * (gx - x)), ez - (z + u * (gz - z)))
            else: dl = dp
            if dp < FLANK_INF_R or dl < FLANK_PATH_R: r += FLANK_AT_W if at else 1.0
        for j, bj in self.ctx.bots.items():
            if bj["kind"] == 2 and bj.get("veh") in (None, "0x00000000", "0") and self.team(j) == t and math.hypot(bj["x"] - gx, bj["z"] - gz) < FLANK_SUPPORT_R: r -= FLANK_SUPPORT_W
        return max(0.0, r)
    def flank_step(self, x, z, g):
        """v53p: the next bound toward the flank point g (at most FLANK_BOUND_M + 10 m ahead), snapped to open ground on the tank map"""
        d = math.hypot(g[0] - x, g[1] - z)
        if d <= FLANK_BOUND_M + 10.0: return g
        f = (FLANK_BOUND_M + 10.0) / d; bx, bz = x + (g[0] - x) * f, z + (g[1] - z) * f
        k_ = self.vn.nearest_open(bx, bz, 6) if self.vn else None
        return self.vn.xz(k_) if k_ is not None else g
    def cover_goal(self, i, v, st, tp, now, want="hull"):
        """v53k (FM 18-5 6.b hull defilade; USER: terrain + structures as cover): async game-ray search around the vehicle for a spot whose HULL
        (HULL_Y above the terrain) is hidden from the threat point tp by terrain or an object within COVER_NEAR_V of the spot while the GUN (GUN_Y)
        sees it (want 'hull'), or both hidden (want 'full'). Candidates: the current spot + COVER_RINGS x COVER_DIRS, open + straight-line reachable on
        the tank map, not behind our own hull. -> goal (x, z) to move to, None = stay (current spot is as good / nothing better / pending)."""
        if not self.vn: return None
        x, z = v["x"], v["z"]; cj = st.get("cjob"); res = st.get("cover")
        if cj:
            if not (self.ctx.ray_ready(cj["gm"]) or now - cj["t"] > 0.5): return res[0] if res else None
            rr = self.ctx.ray_take(cj["gm"]); st["cjob"] = None; best = None
            from .core import BODY_VT
            for n_, (cx, cz, dist_) in enumerate(cj["cands"]):
                h, g = rr.get(f"h{n_}"), rr.get(f"g{n_}")
                if h is None or g is None: continue
                hid = h[0] != 0 and h[1] <= COVER_NEAR_V and (len(h) < 3 or h[2] != BODY_VT)
                gsee = g[0] == 0 or g[1] >= cj["L"][n_] - 3.0
                gh = g[0] != 0 and g[1] <= COVER_NEAR_V
                ok = (hid and gsee) if want == "hull" else (hid and gh)
                if ok and (best is None or dist_ < best[0]): best = (dist_, (cx, cz), "terrain" if len(h) > 2 and h[2] == "0x00000000" else "object")
            if best is None: st["cover"] = (None, now, (x, z), tp); self.ctx.inc(f"crew_cover_{want}_none"); return None
            if best[0] < 2.0: st["cover"] = (None, now, (x, z), tp); self.ctx.inc(f"crew_cover_{want}_here"); st["cover_at"] = (x, z, hd_of(tp[0] - x, tp[2] - z), now); return None
            st["cover"] = (best[1], now, (x, z), tp); self.ctx.inc(f"crew_cover_{want}_{best[2]}")
            if self.n_log < 600: self.n_log += 1; self.ctx.log(f"VCOVER {v['name']} {want}-down spot {best[0]:.0f} m away at ({best[1][0]:.0f},{best[1][1]:.0f}) behind {best[2]}, threat ({tp[0]:.0f},{tp[2]:.0f})")
            return best[1]
        # v54b (USER: tanks stop and face random directions; s7t20 VDRV: a Sherman took 9 cover goals 6-50 m apart in 60 s, the hull swinging
        # 89 -> 147 -> -155 -> 138 -> 36 -> 130 -> 176 deg - every target switch (threat point moved > 30 m) or 8 s started a new search from the
        # new spot) -> a spot reached is HELD for COVER_HOLD_S while the threat bearing stays within COVER_HOLD_DEG of the one it was chosen for [D]
        ch = st.get("cover_at"); tb_ = hd_of(tp[0] - x, tp[2] - z)
        if ch and now - ch[3] < COVER_HOLD_S and math.hypot(ch[0] - x, ch[1] - z) < 6.0 and abs(wrap(tb_ - ch[2])) < COVER_HOLD_DEG:
            self.ctx.inc("crew_cover_hold"); return None
        if res and now - res[1] < COVER_EVERY_S and math.hypot(res[2][0] - x, res[2][1] - z) < COVER_MOVE_M and math.hypot(res[3][0] - tp[0], res[3][2] - tp[2]) < 30.0:
            g = res[0]
            if g is not None and math.hypot(g[0] - x, g[1] - z) < 4.0: st["cover_at"] = (x, z, tb_, now); return None
            return g
        cands = [(x, z, 0.0)]
        for r in COVER_RINGS:
            for j in range(COVER_DIRS):
                a = 2 * math.pi * j / COVER_DIRS; cx, cz = x + r * math.sin(a), z + r * math.cos(a)
                k_ = self.vn.k(cx, cz)
                if not self.vn.open_soft(k_): continue   # (spots next to buildings stay candidates: structure cover; line_wide keeps 1.5 m clearance)
                if not self.vn.line_wide((x, z), (cx, cz)): continue
                L = math.hypot(tp[0] - cx, tp[2] - cz) or 1.0; ux, uz = (tp[0] - cx) / L, (tp[2] - cz) / L   # not behind our own hull (rays would hit it)
                tt = (x - cx) * ux + (z - cz) * uz
                if 0.0 < tt < L and math.hypot(cx + ux * tt - x, cz + uz * tt - z) < 4.0: continue
                cands.append((cx, cz, r))
        reqs = {}; Ls = []
        for n_, (cx, cz, _) in enumerate(cands):
            hy = self.vn.height(cx, cz)
            for key, yy in (("h", HULL_Y), ("g", GUN_Y)):
                sx, sy, sz = cx, hy + yy, cz; dx, dy, dz = tp[0] - sx, tp[1] - sy, tp[2] - sz; L = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0; k2 = max(L - 2.0, 0.5) / L
                reqs[f"{key}{n_}"] = (i, (sx, sy, sz), (dx * k2, dy * k2, dz * k2))
                if key == "g": Ls.append(L - 2.0)
        st["cjob"] = dict(gm=self.ctx.ray_submit(reqs), t=now, cands=cands, L=Ls); self.ctx.inc("crew_cover_jobs"); self.ctx.inc("rays", len(reqs))
        return res[0] if res and res[0] is not None and math.hypot(res[0][0] - x, res[0][1] - z) >= 4.0 else None
    def dmg(self, att, dfn):
        try: return float(((self.veh.data.get("damage") or {}).get(str(att)) or {}).get(str(dfn)) or 0.0)
        except (TypeError, ValueError): return 0.0
    def weapon_vs(self, w, tg):
        """damage potential of seat weapon w against target tg from the damage table (direct + splash groups) [V data]"""
        dfn = tg["mat"] if tg.get("mat") is not None else 40
        return max(self.dmg(w.get("att_direct"), dfn), self.dmg(w.get("att_splash"), dfn) if w.get("att_splash", -1) >= 0 else 0.0)
    def _arm_hold(self, i, v, s, tl_, cands_, main, bx, bz, hit_recent, now, elc=None):
        """s8t362 ARMHOLD (rule at ARMHOLD_ON) -> (score, target, distance) keeping the current armour target that is no candidate this tick
        (its last pick's score, its live position from the vehicle list), or None. s8t362 review: elc = (by_, mvel, mgm, hp_, tg_grad_, up_lim,
        dn_lim) from turret() - the held target must lie inside the gun's arc (or outside it only for the hull's tilt while the tank drives);
        a vehicle of our own team (crew bailed, one of ours got in) is never held"""
        k_ = s.get("tgt")
        if tl_ is None or main is None or k_ is None or now - tl_[0] >= ARMHOLD_S: return None
        old_ = tl_[1][1]
        if old_.get("key") != k_ or not old_.get("armour") or old_.get("ship"): return None
        ev = self.veh.v.get(k_)
        if ev is None or not self.veh.alive(ev) or not (ev.get("crew") or ev.get("pcrew")): self.ctx.inc("crew_armhold_gone"); return None
        ot_ = self.team(i)
        if ot_ not in (1, 2): ot_ = self.veh.vteam(v)
        if ot_ in (1, 2) and self.veh.vteam(ev) == ot_: self.ctx.inc("crew_armhold_own"); return None   # s8t362 review: now one of ours
        if (self.__dict__.get("futile") or {}).get((i, k_), 0.0) > now: return None
        d = math.hypot(ev["x"] - bx, ev["z"] - bz)
        if d > ARMHOLD_M: return None
        tg = dict(old_); tg.pop("etilt", None)
        tg.update(x=ev["x"], y=ev["y"] + self.aim_dy(ev), z=ev["z"], vx=ev.get("vx", 0.0), vz=ev.get("vz", 0.0),
                  t=ev.get("t"), seen=bool(self.veh.sees(i, k_, now, VEH_SEEN_S)))
        if self.weapon_vs(main, tg) <= 0: return None
        if elc is not None and not self._arm_hold_arc(v, tg, d, bx, bz, elc): self.ctx.inc("crew_armhold_elev"); return None
        thr_ = next((c for c in cands_ if not c[1]["armour"] and not c[1].get("ship") and (c[2] < CLOSE_INF_M or (c[1].get("at") and c[2] < KEEP_AT_M and (c[1]["seen"] or hit_recent)))), None)
        if thr_ is not None: self.ctx.inc("crew_armhold_threat"); return None
        self.ctx.inc("crew_armhold")
        if s.get("armhold_t") != tl_[0]:
            s["armhold_t"] = tl_[0]; self.ctx.inc("crew_armhold_start")
            if self.ctx.rn("crew_armhold_start") <= ARMHOLD_LOG_N:
                bc_ = min(cands_, key=lambda c: c[0], default=None)
                self.ctx.log(f"ARMHOLD bot{i} {v.get('name')}: keeps {tg.get('name', k_)} {d:.0f} m ({'SEEN' if tg['seen'] else 'known'}) - no candidate this tick, last picked {now - tl_[0]:.1f} s ago"
                             f"{(' (not ' + ('soldier ' + str(bc_[1]['key']) + ' %.0f m' % bc_[2]) + ')') if bc_ is not None else ''}")
        return (tl_[1][0], tg, d)
    def _arm_hold_arc(self, v, tg, d, bx, bz, elc):
        """s8t362 review (ARMHOLD): True when the main gun can elevate / depress to held target tg - the same ballistic elevation and tilt toward
        the target as turret()'s candidate loop; outside the arc only for the tilt (untilted inside) counts while the tank drives (_tank_moving)"""
        by_, mvel, mgm, hp_, tg_grad_, up_lim, dn_lim = elc
        if up_lim >= 89.0: return True
        dh_ = tg["y"] - (by_ + 0.6)
        el_r = ballistic_el(d, dh_, mvel, rocket_g(self.ctx) * mgm) if mgm > 0 else math.degrees(math.atan2(dh_, d))
        if el_r is None: return False
        tilt_ = hp_
        if tg_grad_ is not None and d > 1.0: tilt_ = math.degrees(math.atan(tg_grad_[0] * (tg["x"] - bx) / d + tg_grad_[1] * (tg["z"] - bz) / d)) + tg_grad_[2]
        el_r -= tilt_
        if -dn_lim - 1.0 <= el_r <= up_lim + 1.0: return True
        return -dn_lim - 1.0 <= el_r + tilt_ <= up_lim + 1.0 and self._tank_moving(v)
    def turret(self, i, b, v, s, now, role):
        """driver-seat turret: choose target + weapon, aim the gun (yaw: input 4, pitch: input 5) with a P controller on the B gun fields,
        lead + ballistic elevation for the main gun, fire when on target (main gun: one 0.15 s pulse per reload; coax: held)."""
        t = self.team(i); ws = self.seats(v)[0].get("weapons") or []
        main = next((w for w in ws if w.get("fire_slot") == 8), None); coax = next((w for w in ws if w.get("fire_slot") == 23 and (w.get("projectile") or "").lower() != "depthcharge"), None)   # v59z62h
        if main is not None and coax is None and (main.get("rof") or 0.0) >= AUTO_ROF_MIN: coax, main = main, None   # v59z129: an automatic weapon in the main slot and no cannon (FlakPanzer driver MG42, 12 /s) = a held-trigger MG, not one pulse per reload: a destroyer's AltFire = depth charges [V vehicles data] - never a 'coax' (naval ASW drops them)
        g = b.get("gun"); bx, by_, bz = (float(q) for q in b["bpos"]) if b.get("bpos") and b["bpos"][0] != "-" else (b["x"], b["y"], b["z"])
        tg_all = [q for q in self.targets_for(i, b, t, now, armour_only=False, known_m=(SHORE_R if role in SHORE_ROLES else None)) if (self.veh.v.get(q["key"]) or {}).get("vtype") not in PLANE_VTS and not self.plane_crew(q["key"])]   # v59z62d: + plane crews   # s8t51 (USER s8t50: 'Tank main guns should not engage planes either'): no driver / main-gun turret takes a plane
        hp_now = v.get("hp")   # s8t50 (USER s8t49 pic 1 'this tank was very slow to react'; FACT: Sherman bot19 took 3 Panzershreck hits from bot17 at 33 m,
        if hp_now is not None and s.get("hp_prev") is not None and hp_now < s["hp_prev"] - 0.5: s["hit_t"] = now   # 20:30:15-25, while its coax
        s["hp_prev"] = hp_now                                                                              # kept on a soldier 20 m the other way)
        hit_recent = now - s.get("hit_t", -1e9) < HIT_REACT_S
        if hit_recent:   # + AT soldiers the TEAM knows nearby (not only the ones this crew saw) - the turret turns onto them, fires once seen
            have_ = {q["key"] for q in tg_all}
            for e, m in (self.perc.mem.get(t) or {}).items():
                if isinstance(e, tuple) or e in have_ or now - m[3] > HIT_REACT_S or not self.is_at_soldier(e): continue
                if math.hypot(m[0] - v["x"], m[2] - v["z"]) < HIT_REACT_M: tg_all.append(dict(key=e, x=m[0], y=m[1] + 0.3, z=m[2], vx=0.0, vz=0.0, seen=False, armour=False, at=True, mat=None)); self.ctx.inc("crew_hit_react_tgt")
        if CREWVEH_ON and main is not None and role in ("tank", "td"):   # s8t428 CREWVEH (rule at CREWVEH_ON)
            try: tg_all = self._crew_as_vehicle(i, v, tg_all, main, t)
            except Exception as e_:
                self.ctx.inc("crew_crewveh_exc")
                if self.ctx.rn("crew_crewveh_exc") <= 3: self.ctx.log(f"CREWVEH exception bot{i} {e_!r}")
        if self.naval is not None and self.naval.is_ship(v):   # v59z16 USER s8t45: 'The cannons on the destroyers should primarily fire at enemy ships ... After that,
            tg_all = [q for q in tg_all if (self.veh.v.get(q["key"]) or {}).get("vtype") not in PLANE_VTS]   # land vehicles and infantry. They should not be firing at planes'
            have = {q["key"] for q in tg_all}
            for S_ in self.naval.known_enemy_ships(t, now) + [q for q in self.naval.team_ships(t, now, True) if math.hypot(q["x"] - v["x"], q["z"] - v["z"]) < SHIP_SEE_M]:
                if S_["root"] in have: continue
                have.add(S_["root"]); tg_all.append(dict(key=S_["root"], x=S_["x"], y=S_["y"] + SHIP_AIM_DY, z=S_["z"], vx=S_.get("vx", 0.0), vz=S_.get("vz", 0.0), seen=True, armour=True, at=False, mat=S_.get("material"), name=S_["name"], t=S_.get("t"), vt=S_.get("vtype"), ship=True))
            for q in tg_all:
                if q["key"] in self.veh.v and self.naval.is_ship(self.veh.v[q["key"]]): q["ship"] = True; q["armour"] = True
            if SHIPCTR_ON and role in SHORE_ROLES and now - s.get("hit_t", -1e9) < SHIPCTR_HIT_S:   # s8t368 SHIPCOUNTER (rule at SHIPCTR_ON): the gun / armour shooting the ship
                try:
                    have = {q["key"]: q for q in tg_all}
                    for g_ in self.naval.shore_guns(t, now):
                        k_ = g_.get("veh"); W_ = self.veh.v.get(k_) if k_ else None
                        if g_.get("w") != _NV_GUN_HOT_W or W_ is None or not self.naval.gun_sees(g_, v["x"], v["z"]): continue
                        if k_ in have: have[k_]["ctr"] = True; continue
                        have[k_] = q_ = dict(key=k_, x=W_["x"], y=W_["y"] + self.aim_dy(W_), z=W_["z"], vx=0.0, vz=0.0, seen=False, armour=True, at=False, mat=W_.get("material"), name=W_.get("name"), t=W_.get("t"), vt=W_.get("vtype"), ctr=True)
                        tg_all.append(q_); self.ctx.inc("crew_ship_counter_gun")
                    for q in tg_all:
                        if q.get("armour") and not q.get("ship") and not q.get("ctr") and q["key"] in self.veh.v and self.armed_at(self.veh.v[q["key"]], v): q["ctr"] = True; self.ctx.inc("crew_ship_counter_armour")
                except Exception as e_:
                    self.ctx.inc("crew_ship_counter_exc")
                    if self.ctx.rn("crew_ship_counter_exc") <= 3: self.ctx.log(f"CREWCTR bot{i} {v.get('name')} exception {e_!r}")
        best = None; matt = main.get("att_direct") if main else None; cands_ = []; band_ = []; band_drop_ = False   # v59z193 ARMOUR_KEEP_M
        ydps_ =((self.seats(v)[0].get("yaw") or {}).get("max_speed") or 0.0)   # v59z139: turret traverse deg/s (data)
        # v56b (s7t22 Cassino: an M10 held a target 211 m away and ~70 m up the hill for 2 min, GATE elevation error +11.4 deg, gun not moving =
        # at its elevation limit; no main-gun shot all round): skip targets the main gun cannot elevate / depress to. Limits from the data
        # (vehcrew seat pitch: Sherman / M10 gun -20..5, Priest -40..0 = up to 40 deg) - min = the UP limit [U sign rule from these cannons]
        plim = self.seats(v)[0].get("pitch") or {}; up_lim = -plim.get("min", -90.0); dn_lim = plim.get("max", 90.0)
        if plim.get("min", 0.0) == 0.0 and plim.get("max", 0.0) == 0.0: up_lim, dn_lim = 90.0, 90.0
        mvel = (main or {}).get("velocity") or 100.0; mgm = (main or {}).get("gravity_mod"); mgm = GM_DEFAULT if mgm is None else mgm
        # v58j (USER 2026-11-02 s7t33: StuG / M10 on Cassino's slopes; FACT s7t33: the StuG skipped targets needing -7 .. -11 deg world elevation
        # against a 6 deg depression limit while driving down a steep road): hull pitch = gun world elevation - gun elevation relative to its
        # mount (B 'gpitch' = the pitch bundle angle, min = UP [V t98f MG bundles; same rule as the limits]) - used when |hp_| <= HULL_PITCH_MAX [D]
        hp_ = 0.0
        if g is not None and b.get("gpitch") is not None:
            hp0_ = math.degrees(math.asin(max(-1.0, min(1.0, g[1])))) - (-b["gpitch"])
            if abs(hp0_) <= HULL_PITCH_MAX: hp_ = hp0_; s["hull_pitch"] = hp_
        # v59z122 TILT TOWARD EACH TARGET (USER 2026-11-17, XPack2 Hellendoorn: 'the base game tanks were not firing their main guns'. FACTS [V log
        # 01:38-01:43]: 18 main-gun rounds in 4 min from 7 tanks; crew_tgt_elev_skip 45661 against crew_tgt_front 6196; ELEVSKIP e.g. 'PanzerIV ->
        # armour d 149 m dh +5 m needs el -13.9' - targets ABOVE the tank skipped for depression; [V vnav.bin] the logged hull pitch matched the
        # terrain slope along the hull heading in 29 of 34 cases (+10..+19 deg on Hellendoorn's slopes). [V code]: hp_ is the tilt along the
        # direction the GUN points now (gun world elevation - mount elevation), and it was taken off every target's elevation - a target to the
        # side of a tank nose-up on a slope meets the side tilt (about the roll), not the nose-up pitch): the tilt toward each target is the
        # terrain slope under the tank along the target's bearing (vnav heights +-TILT_PROBE_M, the same surface the hull rests on), corrected by
        # how far the measured pitch along the gun differs from the terrain along the gun; hp_ when the terrain is unknown [D]
        tg_grad_ = None
        if self.vn is not None and hasattr(self.vn, "height"):
            try:
                hx1, hx0 = self.vn.height(bx + TILT_PROBE_M, bz), self.vn.height(bx - TILT_PROBE_M, bz)
                hz1, hz0 = self.vn.height(bx, bz + TILT_PROBE_M), self.vn.height(bx, bz - TILT_PROBE_M)
                if None not in (hx1, hx0, hz1, hz0):
                    gx_, gz_ = (hx1 - hx0) / (2.0 * TILT_PROBE_M), (hz1 - hz0) / (2.0 * TILT_PROBE_M); off_ = 0.0; gn_ = 0.0
                    if g is not None and b.get("gpitch") is not None and abs(hp_) > 0.0:
                        gn_ = math.hypot(g[0], g[2])
                        if gn_ > 1e-3: off_ = hp_ - math.degrees(math.atan(gx_ * g[0] / gn_ + gz_ * g[2] / gn_))
                    h0_ = self.vn.height(bx, bz)   # v59z214: 00:27:04 the StuG on the canal bridge (1036,1597) 'needs el +41.3 (tilt toward it -35.0)' - the canal bank's slope under the deck
                    if h0_ is not None and v.get("y") is not None and v["y"] - h0_ > CAS_BRIDGE_M: gx_, gz_, off_ = 0.0, 0.0, (2.0 * TILT_OFF_MAX if gn_ > 1e-3 else 0.0); self.ctx.inc("crew_tilt_bridge")
                    if abs(off_) > TILT_OFF_MAX and gn_ > 1e-3:   # the hull is not resting on this terrain (a quay, a building, a wreck): v59z214 the measured pitch along the gun only (was: the terrain only - 00:31:11 the StuG flat on the canal quay (971,1596), y 31.0, the bank beside it 33-38 deg: 'needs el +41.2 (tilt toward it -37.7)')
                        tp_ = math.tan(math.radians(hp_)); gx_, gz_, off_ = tp_ * g[0] / gn_, tp_ * g[2] / gn_, 0.0; self.ctx.inc("crew_tilt_measured")
                    tg_grad_ = (gx_, gz_, off_)
            except Exception: tg_grad_ = None
        inf_ = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if bj["kind"] == 2 and bj.get("veh") in (None, "0x00000000", "0") and self.team(j) == t] + self.human_pts(t)   # v59z70: + human team mates
        eskip_ = []   # v59z39: targets skipped for elevation (d, tg, raw elevation needed, weapon velocity, gravity) -> reposition below
        shore_ = role in SHORE_ROLES and self.naval is not None and self.naval.is_ship(v)   # v59z53e shore bombardment by the ship's main guns
        # v59z170 (USER 2026-11-22 19:40 notes: 'tank destroyers should use their main guns against infantry if there is no tank that it is actively
        # engaging' - replaces the 'infantry only in self-defence' rule of USER 2026-11-01 for the M10): a TD skips soldiers only while it SEES armour
        # within reach of its gun
        siege_ = role == "td" and main is not None and self.siege(v)   # v59z189
        td_armour_ = role == "td" and any(tg_.get("armour") and tg_.get("seen") and math.hypot(tg_["x"] - bx, tg_["z"] - bz) <= ENGAGE_M for tg_ in tg_all)
        from . import perception as _pm_   # s8t364 FOGCAP (rules at perception.FOGCAP_ON): ship / shore ranges capped at the map view distance
        for tg in tg_all:
            d = math.hypot(tg["x"] - bx, tg["z"] - bz)
            r0_ = SHIP_GUN_R if tg.get("ship") else (SHORE_R if shore_ else ENGAGE_M); r_ = _pm_.view_cap(r0_)
            if d > r_ or d < 3.0:
                if r_ < d <= r0_: self.ctx.inc("crew_fogcap_skip")
                continue
            if shore_ and not tg.get("ship"):
                # v59z53e (USER s8t102: 'is the battleship using its main guns on enemy ground forces? I haven't noticed it'. FACT [V s8t102 log]: the
                # PrinceOW driver (bot2) fired 0 main-gun rounds in 11.4 min: ground targets counted only within ENGAGE_M 260 m and only SEEN ones,
                # while the bombard stand-off is BOMBARD_M 450 m; its one engagement (01:41, a soldier ~190 m away, 190 m up Suribachi) needed el +44
                # against the +10 limit): ground targets the TEAM knows within SHORE_R, no friendly soldier within SHORE_FRIEND_M of the target [D]
                fr_ = self.__dict__.get("_shore_fr")
                if fr_ is None or fr_[0] != now:   # own soldiers AND the player (any kind) on foot or in vehicles, once per tick
                    fr_ = self._shore_fr = (now, [(bj["x"], bj["z"], j) for j, bj in self.ctx.bots.items() if bj.get("x") is not None and self.team(j) == t])
                nf_ = min(fr_[1], key=lambda q: math.hypot(tg["x"] - q[0], tg["z"] - q[1]), default=None)
                if nf_ is not None and math.hypot(tg["x"] - nf_[0], tg["z"] - nf_[1]) < SHORE_FRIEND_M:
                    self.ctx.inc("crew_shore_friend_skip")
                    # v59z110 SHOREDIAG (FACT [V three Guadalcanal rounds]: crew_shore_shots 0, crew_shore_friend_skip 43285-94538): who is the friend?
                    if self.ctx.stats.get("crew_shore_friend_skip", 0) % 500 == 1 and self.ctx.stats.get("shorediag", 0) < 40:
                        self.ctx.inc("shorediag"); bf_ = self.ctx.bots.get(nf_[2]) or {}
                        self.ctx.log(f"SHOREDIAG bot{i} {v['name']}: target {tg['key']} at ({tg['x']:.0f},{tg['z']:.0f}) {d:.0f} m away skipped - own bot{nf_[2]} is {math.hypot(tg['x'] - nf_[0], tg['z'] - nf_[1]):.0f} m from it"
                                     f" (that bot: veh {bf_.get('veh')}, kind {bf_.get('kind')}, self {nf_[2] == i}); own men listed {len(fr_[1])}")
                    continue
                tg["shore"] = True; self.ctx.inc("crew_shore_cand")   # v59z17 (s8t46 FACT: Hatsuzuki shot soldiers / boats while the Fletcher was ~300 m away - ENGAGE_M 260 dropped it)
            if role == "td" and not tg["armour"] and d > 40.0 and td_armour_: self.ctx.inc("crew_td_inf_skip_armour"); continue   # TD: armour first; infantry when no armour is seen (v59z170)
            if siege_ and not tg["armour"] and not tg.get("at") and d > SIEGE_SELF_M and not (isinstance(tg.get("key"), str) and tg["key"] in self.veh.v):
                # v59z189: a stand-off gun spends its few rounds on armour, crewed guns / nests, AT soldiers and groups (CLUSTER_N within CLUSTER_R),
                # a lone soldier only inside SIEGE_SELF_M (facts at siege_pos); a group = SIEGE_GROUP_N within SIEGE_GROUP_R (its blast is 20 m)
                if sum(1 for q in tg_all if not q["armour"] and math.hypot(q["x"] - tg["x"], q["z"] - tg["z"]) <= SIEGE_GROUP_R) < SIEGE_GROUP_N:
                    self.ctx.inc("crew_siege_skip_single"); continue
            if not tg["armour"] and not tg.get("ship") and not shore_ and not (coax is not None and d <= COAX_M) and self._tgt_airborne(tg):
                # v59z188: a man in the air (paratrooper, the C47's crew) is no main-gun target and no reason to reposition (facts at _elev_goal);
                # within COAX_M the coax may still take him
                self.ctx.inc("crew_tgt_air_skip"); continue
            if main is not None and up_lim < 89.0:
                # v59z36 (USER s8t68: 'the Shermans on the beach of Iwo Jima are too ineffective ... not actively engaging'). FACT [V log]:
                # crew_tgt_elev_skip 65727, 0 main-gun shots, coax 284 ticks; Japanese 88-123 m away and 24-30 m up the slope 'needs el +21.0'
                # against the +20 limit - computed with the MAIN gun's 100 m/s arc although soldiers within COAX_M are shot with the coax (1000 m/s,
                # ~17-18 deg there). Soldiers within COAX_M are now checked with the coax's own arc [D]
                if not tg["armour"] and coax is not None and d <= COAX_M:
                    cv_ = coax.get("velocity") or 1000.0; cgm_ = coax.get("gravity_mod"); cgm_ = GM_DEFAULT if cgm_ is None else cgm_
                    el_r = ballistic_el(d, tg["y"] - (by_ + 0.6), cv_, rocket_g(self.ctx) * cgm_) if cgm_ > 0 else math.degrees(math.atan2(tg["y"] - (by_ + 0.6), d))
                else:
                    el_r = ballistic_el(d, tg["y"] - (by_ + 0.6), mvel, rocket_g(self.ctx) * mgm) if mgm > 0 else math.degrees(math.atan2(tg["y"] - (by_ + 0.6), d))
                tilt_ = hp_
                if tg_grad_ is not None and d > 1.0:   # v59z122: the tilt along THIS target's bearing
                    tilt_ = math.degrees(math.atan(tg_grad_[0] * (tg["x"] - bx) / d + tg_grad_[1] * (tg["z"] - bz) / d)) + tg_grad_[2]
                    if abs(tilt_ - hp_) > 3.0: self.ctx.inc("crew_tilt_target")
                if el_r is not None: el_r -= tilt_   # v58j: limits are relative to the HULL - remove the hull's tilt toward the target
                if CREWVEH_ON and el_r is not None and el_r < -dn_lim and tg["armour"] and not tg.get("ship") and d < CREWVEH_HI_D:   # s8t428: higher on the hull of a vehicle close by
                    tg["y"] += CREWVEH_HI_M; el_r += math.degrees(math.atan2(CREWVEH_HI_M, d)); self.ctx.inc("crew_tgt_aim_high")
                if el_r is None or el_r > up_lim + 1.0 or el_r < -dn_lim - 1.0:
                    sv_ = (cv_, rocket_g(self.ctx) * cgm_) if (not tg["armour"] and coax is not None and d <= COAX_M) else (mvel, rocket_g(self.ctx) * mgm)
                    eskip_.append((d, tg, el_r, sv_))
                    if ELEVTILT_ON: tg["etilt"] = tilt_   # s8t362 ELEVTILT: the tilt taken off (_elev_tilt)
                    self.ctx.inc("crew_tgt_elev_skip"); ek_ = (v.get("name"), tg.get("key"))   # v58: one line per vehicle / target (USER: is the 'pitch min = up' rule right?)
                    es_ = self.__dict__.setdefault("_elevlog", set())
                    if ek_ not in es_ and len(es_) < 120:
                        es_.add(ek_); self.ctx.log(f"ELEVSKIP bot{i} {v.get('name')} -> {'armour' if tg.get('armour') else 'soldier'} {tg.get('key')} d {d:.0f} m dh {tg['y'] - (by_ + 0.6):+.1f} m "
                                                    f"needs el {'none' if el_r is None else '%+.1f' % el_r} (tilt toward it {tilt_:+.1f}; hull pitch along the gun {hp_:+.1f} removed = gun world el {math.degrees(math.asin(max(-1.0, min(1.0, g[1])))) if g is not None else float('nan'):+.1f} - mount el {(-b['gpitch']) if b.get('gpitch') is not None else float('nan'):+.1f}) | limits up {up_lim:+.1f} down {dn_lim:+.1f} (seat pitch data {self.seats(v)[0].get('pitch')})")
                    continue
                if SHIPCTR_ON and shore_ and (el_r > up_lim - SHIPCTR_PITCH_PAD or el_r < -dn_lim + SHIPCTR_PITCH_PAD): self.ctx.inc("crew_ship_pitchskip"); continue   # s8t368 SHIPCOUNTER: a ship gun at its stop never comes on (GUNSIGN flip-flops)
            # v53k: armour -> the target whose facing sector takes the most damage from our main gun first (flank / rear shots, game damage tables);
            # soldiers -> AT soldiers and soldiers within INF_NEAR_M of friendly infantry (supporting fire for the infantry) before the rest
            ed = 0.0; tg["sector"] = None
            if tg["armour"] and matt is not None and tg["key"] in self.veh.v:
                ev = self.veh.v[tg["key"]]; tg["sector"] = self.aspect(ev, bx, bz); ed = self.face_dmg(matt, ev["name"], tg["sector"])
            sup = (not tg["armour"]) and any(math.hypot(tg["x"] - px, tg["z"] - pz) < INF_NEAR_M for px, pz in inf_)
            hot = hit_recent and (tg["at"] or tg["armour"]) and d < HIT_REACT_M   # s8t50: just hit -> a known AT soldier / armour nearby comes first, seen or not (the turret turns onto it)
            atm_ = AT_CLOSE_M + AT_CLOSE_HYST_M if tg["key"] == s.get("tgt") else AT_CLOSE_M   # v59z193 AT_CLOSE_HYST_M
            close_ = (not tg["armour"]) and not tg.get("ship") and (d < CLOSE_INF_M or (bool(tg["at"]) and d < atm_))   # v59z56: a soldier at the hull first; v59z90: an AT soldier within AT_CLOSE_M too
            if close_ and d >= CLOSE_INF_M: self.ctx.inc("crew_tgt_at_close")
            if close_ and d >= AT_CLOSE_M: self.ctx.inc("crew_tgt_at_hyst")
            tg["cluster"] = 0
            if not tg["armour"] and main is not None and d >= CLUSTER_MIN_M:   # v59z56: bunched soldiers -> main gun
                cn_ = sum(1 for q in tg_all if not q["armour"] and math.hypot(q["x"] - tg["x"], q["z"] - tg["z"]) <= CLUSTER_R)
                if cn_ >= CLUSTER_N: tg["cluster"] = cn_
            # v59z123 (USER Hellendoorn: 'Tanks were very ineffective when fighting each-other in close ranges'. FACT [V CREWTGT]: bot34's Sherman
            # hit a PanzerIV at 27 m (hp 67 -> 18) and then turned to a soldier 22 m away; bot2's PanzerIV hit a Sherman at 10 m (100 -> 60) and turned
            # to a soldier 9 m away - a soldier within CLOSE_INF_M ranked before every vehicle): an enemy vehicle that can kill us (a gun firing
            # explosive rounds), seen or this close, within TANK_DUEL_M and hurt by our main gun now ranks before the close soldiers (coax still on them
            # when the main gun cannot bear) [D]
            # v59z125 (USER Hellendoorn round 2: 'Tanks were better at close range against other tanks, but now they ignored infantry right next to
            # them ... vehicles take priority if they're in the line of sight'. FACT [V CREWTGT]: 314 armour picks 'known' vs 115 'SEEN' - an enemy
            # tank only KNOWN within ARMOUR_KNOWN_M outranked soldiers at the hull): the duel rank needs the enemy vehicle SEEN - a clear sight ray of
            # this crew within DUEL_SEEN_S (rays come every few ticks; the sim's tank_duel showed 12 soldier picks with the 'seen this tick' flag) -
            # or it just hit us
            duel_ = (tg["armour"] and not tg.get("ship") and d < TANK_DUEL_M and (tg["seen"] or hot or self.veh.sees(i, tg["key"], now, DUEL_SEEN_S)) and main is not None
                     and tg["key"] in self.veh.v and self.weapon_vs(main, tg) > 0 and self.armed_at(self.veh.v[tg["key"]], v))
            if duel_: self.ctx.inc("crew_tgt_duel")
            cls2_ = -2 if duel_ else -1 if close_ else 0 if tg["armour"] else (1 if (tg["at"] or tg["cluster"]) else 2 if sup else 3)
            near_arm = tg["armour"] and not tg.get("ship") and d < ARMOUR_KNOWN_M   # v59z62g (USER s8t126 pic 2: 'The Japanese tank drove straight past the US half
            # track without destroying it'; FACT [V s8t126 CREWTGT bot60 Chi-ha]: M3A1 'armour 87 / 81 / 65 m known' (engine-heard, not SEEN) lost to soldiers 200+ m
            # away 'SEEN' - its sight rays need it inside the turret's view cone, so a known vehicle beside the tank never got seen): enemy armour this close counts as seen
            if (tg["armour"] and not tg.get("ship") and not near_arm and not (tg["seen"] or hot or close_) and d < ARMOUR_KEEP_M
                    and tg["key"] == s.get("tgt")):
                near_arm = True; band_.append(tg["key"])   # v59z193: the current armour target, 150..175 m - held unless a threat soldier appears (after the loop)
            tm_ = 0.0
            if ydps_ and g is not None and math.hypot(g[0], g[2]) > 1e-3:   # v59z139 slow turrets: the target the gun reaches sooner (TURN_M_PER_S)
                tm_ = abs(wrap(hd_of(tg["x"] - bx, tg["z"] - bz) - hd_of(g[0], g[2]))) / ydps_ * TURN_M_PER_S
            score = (-1 if tg.get("ship") else (0 if tg["seen"] or hot or close_ or near_arm else 2), cls2_, -round(ed * 2) / 2.0 - tg["cluster"], d + tm_)   # v59z16: ships first
            if SHIPCTR_ON and tg.get("ctr") and not tg.get("ship"): score = (-0.5, -3, 0.0, d + tm_); self.ctx.inc("crew_ship_counter_cand")   # s8t368 SHIPCOUNTER: after enemy ships, before every soldier
            cands_.append((score, tg, d))
            if best is None or score < best[0]: best = (score, tg, d)
        if band_:   # v59z193: the held armour target (150..175 m) gives way to a threat soldier - ranked as plain known armour again, no 'seen' memory
            thr_ = next((c for c in cands_ if not c[1]["armour"] and not c[1].get("ship") and (c[2] < CLOSE_INF_M or (c[1].get("at") and c[2] < KEEP_AT_M
                                                                                                                      and (c[1]["seen"] or hit_recent)))), None)
            if thr_ is not None:
                cands_ = [((2,) + c[0][1:], c[1], c[2]) if c[1]["key"] in band_ else c for c in cands_]
                best = min(cands_, key=lambda c: c[0]); band_drop_ = True; self.ctx.inc("crew_tgt_keep_threat")
                if self.ctx.rn("crew_tgt_keep_threat") <= 20:
                    self.ctx.log(f"CREWKEEP bot{i} {v.get('name')}: held armour {band_[0]} gives way to threat soldier {thr_[1]['key']} {thr_[2]:.0f} m ({'AT' if thr_[1].get('at') else 'close'}, {'SEEN' if thr_[1]['seen'] else 'known'})")
            else: self.ctx.inc("crew_tgt_keep_band")
        # v53r target stickiness (s7t12: 2000+ CREWTGT switches per run - the turret chased a new target about every second, GATE yaw errors mostly 5-90 deg):
        # keep the current target while it is still a candidate for TGT_KEEP_S after the switch, unless the new one is a better CLASS (armour / AT /
        # support before others, seen before known) or TGT_KEEP_M closer
        cur = next((c for c in cands_ if c[1]["key"] == s.get("tgt")), None) if best is not None else None
        # v59z74 (USER tests s8t142 / s8t143; FACTS [V s8t143]: 1114 target switches in 9 min = 2 per second over all tanks, 163 of them back to
        # the target left less than 1 s before; of the 30 logged: 14 'the target between was no candidate this tick', 11 a KNOWN-not-seen tank
        # (class 2,0) that lost to a seen soldier / tank, i.e. the 'seen' bit of a target flickers and candidates drop out for single ticks;
        # Tiger 32 shots / 2 hits, PanzerIV 64 / 8, Sherman 77 / 14). NOW [D]: a current target that is no candidate keeps the turret for
        # TGT_GRACE_S on its last data (crew_tgt_grace); a current target that was seen within TGT_SEEN_MEM_S still counts as seen when another
        # target's class is compared with it.
        tl_ = s.get("tgt_last")
        if cur is None and best is not None and tl_ is not None and tl_[1][1]["key"] == s.get("tgt") and now - tl_[0] < TGT_GRACE_S:
            cur = best = tl_[1]; self.ctx.inc("crew_tgt_grace")
        hold_ = False
        if ARMHOLD_ON and cur is None and (best is None or not (best[1]["armour"] or best[1].get("ship"))):   # s8t362 ARMHOLD (rule at ARMHOLD_ON)
            ah_ = self._arm_hold(i, v, s, tl_, cands_, main, bx, bz, hit_recent, now, elc=(by_, mvel, mgm, hp_, tg_grad_, up_lim, dn_lim))
            if ah_ is not None: cur = best = ah_; hold_ = True
        if cur is not None and best[1]["key"] != cur[1]["key"]:
            ts_ = s.get("tgt_seen"); c0_ = 0 if (ts_ is not None and ts_[0] == cur[1]["key"] and now - ts_[1] < TGT_SEEN_MEM_S and cur[0][0] > 0 and not band_drop_) else cur[0][0]
            # v59z193 (s8t284 FACTS [V]: real last 8 rounds 155 of 641 switches went back within 3 s, 44 of them known -> SEEN -> the known one
            # again ('ak>sS>ak' 19, 'sk>sS>sk' 25); the sim's v193 threat swaps came back within 1-4 s): the class test was not lexicographic -
            # 'best[0][1] < cur[0][1]' let a KNOWN target of a better cls2_ beat a current target the seen memory still counts as SEEN. Now
            # (seen class, cls2_) compares as a pair and the TGT_KEEP_M distance rule only applies within the same pair.
            kb_, kc_ = (best[0][0], best[0][1]), (c0_, cur[0][1])
            cls_better = kb_ < kc_   # v58r audit: a better CLASS switches at once (the comment's rule; the code also held it TGT_KEEP_S)
            better = cls_better or (kb_ == kc_ and best[2] < cur[2] - TGT_KEEP_M)
            if not better or (now - s.get("tgt_t", 0.0) < TGT_KEEP_S and not cls_better): best = cur; self.ctx.inc("crew_tgt_keep")
        pk_ = s.get("tgt")   # v59z193 CREWWHY (s8t284: roundreport 'duel drops' - why an armour target was left for a soldier): counters crew_why_*
        if best is not None and not best[1]["armour"] and pk_ is not None and pk_ != best[1]["key"] and pk_ in self.veh.v and main is not None:
            pa_ = next((c for c in cands_ if c[1]["key"] == pk_), None)
            c_ = "nocand" if pa_ is None else ("duel" if pa_[0][1] == -2 else "noduel"); self.ctx.inc(f"crew_why_{c_}")
            if self.ctx.stats.get("crew_why_log", 0) < 60:
                self.ctx.inc("crew_why_log")
                if pa_ is None: why_ = "armour no candidate"
                else:
                    a_ = pa_[1]
                    why_ = (f"armour cand {pa_[0][:2]} {pa_[2]:.0f} m seen {a_['seen']} sight{DUEL_SEEN_S:.0f}s {self.veh.sees(i, pk_, now, DUEL_SEEN_S)} "
                            f"gun_hurts {self.weapon_vs(main, a_) > 0} it_armed {self.armed_at(self.veh.v[pk_], v)}")
                self.ctx.log(f"CREWWHY bot{i} {v.get('name')}: {why_} -> soldier {best[1]['key']} {best[0][:2]} {best[2]:.0f} m at {bool(best[1].get('at'))} "
                             f"seen {best[1]['seen']} | held {now - s.get('tgt_t', now):.1f} s")
        if best is not None and (tl_ is None or best is not tl_[1]) and not hold_:   # fresh data this tick (a grace tick keeps its old time stamp; s8t362: so does an ARMHOLD tick)
            s["tgt_last"] = (now, best)
            if best[0][0] <= 0: s["tgt_seen"] = (best[1]["key"], now)
        if SHIPCTR_ON and best is not None and best[1].get("ctr") and best[1]["key"] != s.get("tgt"):   # s8t368 SHIPCOUNTER (rule at SHIPCTR_ON)
            self.ctx.inc("crew_ship_counter_pick")
            if self.ctx.rn("crew_ship_counter_pick") <= SHIPCTR_LOG_N: self.ctx.log(f"CREWCTR bot{i} {v.get('name')}: hit - turns on {best[1].get('name') or best[1]['key']} {best[2]:.0f} m (shooting the ship)")
        if best is not None and best[1].get("shore") and self.naval is not None:   # s8t368 FSSTATION (rule at naval.FSSTATION_ON): the ship's gun has a ground target
            fn_ = getattr(self.naval, "fs_note", None)
            if fn_ is not None: fn_(v, now)
        if best is None and eskip_ and main is not None and role in ("tank", "td"): self._elev_goal(i, v, eskip_, bx, by_, bz, up_lim, dn_lim, now)
        if best is not None and not best[1]["armour"] and best[0][1] == 2: self.ctx.inc("crew_tgt_support")
        if best is not None and best[1].get("sector"): self.ctx.inc("crew_tgt_" + best[1]["sector"])
        s["coax"] = 0; s["look"] = 0.0; s["ly"] = 0.0
        hd_gun = hd_of(g[0], g[2]); el_gun = math.degrees(math.asin(max(-1.0, min(1.0, g[1]))))
        b["hd"] = hd_gun   # perception looks along the gun (gunner.py rule)
        if best is None:   # v58j (USER s7t33: guns left pointing at the sky): no target -> bring the gun back to level (world elevation 0)
            s["tgt"] = None
            if abs(el_gun) > 2.0: s["ly"] = max(-1.0, min(1.0, -el_gun / (s.get("ry", 47) * TURRET_TAU))) * s.get("ysign", -1.0); self.ctx.inc("crew_gun_level")
            if role in ("tank", "td", "apc") and (v.get("fx") or v.get("fz")):   # v59z73: no target -> the gun comes back to the front
                e0_ = wrap(hd_of(v["fx"], v["fz"]) - hd_gun)
                if abs(e0_) > IDLE_FWD_DEG:
                    s["look"] = self._slew(s, e0_, s.get("rx", 40.0)) * self._tsign(v); self.ctx.inc("crew_gun_forward")
                else: s["slew_dir"] = None
            return None
        _, tg, d = best
        use = main
        bl_ok = False
        try: bl_ok = self._blast_cover(i, b, v, s, tg, d, main, inf_, role, now, bx, by_, bz)   # v59z98
        except Exception as e_:
            self.ctx.inc("crew_blast_exc")
            if self.ctx.rn("crew_blast_exc") <= 3: self.ctx.log(f"CREWBLAST exception {e_!r}")
        # v59z63 (USER s8t132: 'rampages with the sherman ... tweak AI tanks versus infantry'). FACT [V s8t132 HUMANTANK]: the human's Sherman kills lay
        # 24-378 m, 15 of 20 at 50-100 m (main gun splash); bot Shermans aimed the coax at 508 of 676 soldier targets, 0-150 m (COAXIMPACT: 6 of 7 off
        # the aim line), crew_main_shots 88 in 18 min for all tanks. A soldier standing still (< MAIN_INF_V) at MAIN_INF_M or more -> the main gun [D]
        still_ = (not tg["armour"]) and self.sol_speed(tg["key"], tg["x"], tg["z"], now) < MAIN_INF_V   # soldier targets carry no velocity (vx 0): own estimate
        main_inf_ = main is not None and not tg["armour"] and d >= MAIN_INF_M and still_ and role in ("tank", "td") and self.weapon_vs(main, tg) > 0 \
            and not any(math.hypot(tg["x"] - px, tg["z"] - pz) < MAIN_INF_FRIEND_M for px, pz in inf_)   # no shell splash on own men
        # v59z63b (USER s8t132 install: 'maybe have them use a mix of both main gun and MG?'): the main gun fires once per reload (1 / rof, ~3.3 s for
        # rof 0.3) and the coax was silent in between - now the coax shoots the same soldier while the main gun reloads; MAIN_PREAIM_S before it is
        # ready the turret takes the main gun's arc again for the shell [D]
        if main_inf_ and coax and d <= COAX_M and self.weapon_vs(coax, tg) > 0:
            per_m_ = max(0.5, 1.0 / (main.get("rof") or 0.3))
            if now - s.get("last_fire", -1e9) < per_m_ - MAIN_PREAIM_S: main_inf_ = False; self.ctx.inc("crew_mix_coax")
        if main_inf_: self.ctx.inc("crew_main_inf")
        if not tg["armour"] and coax and d <= COAX_M and self.weapon_vs(coax, tg) > 0 and not (tg.get("cluster") and main is not None and self.weapon_vs(main, tg) > 0) and not main_inf_: use = coax
        if use is main and tg.get("cluster"): self.ctx.inc("crew_main_cluster")
        if use is None or self.weapon_vs(use, tg) <= 0: use = coax if (coax and self.weapon_vs(coax, tg) > 0) else main
        if bl_ok and main is not None: use = main; self.ctx.inc("crew_blast_ticks")   # v59z98: the shell for the cover he hides behind
        if use is None: return tg
        vel = use.get("velocity") or 100.0; gm = use.get("gravity_mod"); gm_eff = GM_DEFAULT if gm is None else gm
        g_use = weapon_g(self.ctx, use["name"], rocket_g(self.ctx) * gm_eff) if gm_eff > 0 else 0.0   # v59z114: this gun's measured drop (vehicles.weapon_g)
        # v53s: the vehicle list is polled every 0.5 s (vehicles.POLL_S) - a 7 m/s tank is up to 3.5 m from its listed position -> lead by age + flight time
        age_ = max(0.0, min(1.0, now - tg["t"])) if tg.get("t") else 0.0
        if LEADLAG_ON and tg.get("t") and not tg.get("ship"): age_ += LEADLAG_S   # s8t434 LEADLAG: the round trip game -> brain -> trigger
        tof = d / vel; ax, az = tg["x"] + tg.get("vx", 0.0) * (tof + age_), tg["z"] + tg.get("vz", 0.0) * (tof + age_)
        # v59z79 OWN MOTION (USER Tobruk test s8t148: the Tiger 'is aiming too high. It should be easily killing Shermans'). FACTS: the round leaves
        # with the SHOOTER's velocity added [V rounds.py / DLL v79]; [V s8t148 ROCKETLAUNCH] 8 of the Tiger's 10 shells left at 104.8-107.0 m/s
        # (data 100) = fired while driving 5-7 m/s at the target, the elevation solved for 100 m/s: 1.3 m high at 141 m, 2.7 m at 211 m; shells
        # at soldiers landed 30 m and 138 m beyond. [V s8t143-148, 236 main-gun shots at vehicles with a result] shooter moving (launch speed
        # > 1.5 m/s off the data): 7 hits of 53 = 13 %; standing: 58 of 183 = 32 %; Tiger 0 of 7 moving, 9 of 17 standing. In the shooter's frame
        # the round flies at the data speed and the target moves by (its velocity - ours): the aim point steps back by our velocity x flight time
        if OWN_MOTION_LEAD: ax -= v.get("vx", 0.0) * tof; az -= v.get("vz", 0.0) * tof
        ey_ = by_ + 0.6
        if b.get("gpos"): bx, ey_, bz = b["gpos"]   # v53r: launch point = the gun's world position (DLL v102q); s7t10 ROCKETLAUNCH launch y was 0.3-0.5 m above seat + 0.6
        gx0_, gz0_ = bx, bz; gy0_ = ey_ if b.get("gpos") else None
        if MUZZLEY_ON and gy0_ is not None: ey_ += self.launch_h(use)   # s8t429
        if use is coax and coax is not None:   # v59z123: the coax muzzle sits to one side of the main gun - aim from the measured muzzle (coax_lat) [D]
            lat_ = self.coax_lat(coax)
            if lat_ is not None: h_ = math.radians(hd_gun); bx += math.cos(h_) * lat_; bz -= math.sin(h_) * lat_; self.ctx.inc("crew_coax_lat")
        dh = tg["y"] - ey_; dd = math.hypot(ax - bx, az - bz)
        el_t = ballistic_el(dd, dh, vel, g_use) if gm_eff > 0 else math.degrees(math.atan2(dh, dd))
        yaw_t = hd_of(ax - bx, az - bz)
        # v56b (s7t22: the StuG's casemate gun sat at its traverse limit, yaw error +9.6 deg for minutes; the M3 Grant's hull 75 mm the same):
        # a driver gun with limited traverse (data seat yaw min..max; 0/0 = a turret that turns all the way) -> the hull turns toward the target
        ylim = self.seats(v)[0].get("yaw") or {}; ymn, ymx = ylim.get("min", 0.0), ylim.get("max", 0.0); stv = self.vstate(v)
        if not (ymn == 0.0 and ymx == 0.0) and ymx - ymn < 300.0 and b.get("vhd") is not None:
            rel_ = wrap(yaw_t - b["vhd"])
            if not (ymn + 1.0 <= rel_ <= ymx - 1.0): stv["gun_want_hd"] = yaw_t; stv["gun_want_t"] = now; self.ctx.inc("crew_hull_traverse")
            else: stv["gun_want_hd"] = None
        else: stv["gun_want_hd"] = None
        po, yo = self.launch_off(use)   # v53s: the round leaves at (gun reading + offset) -> aim the reading at (target - offset)
        ey = wrap(yaw_t - yo - hd_gun); ep = (el_t - po) - el_gun
        sy = self._tsign(v)
        # v59z159 (USER 2026-11-22: 'Tanks in FH don't seem to engage infantry effectively'. FACTS [V log 00:27-00:34, 6.6 min]: coax 39 fire
        # ticks / 2 bursts from all tanks, crew_ysign_flip 879 (the last full round 5078 in 31 min); [V code] the pitch-sign learner below took
        # the change of the gun's WORLD elevation (asin of the gun direction) per unit lookY, so the hull pitching over the ground while the
        # input was held counted as gun movement - votes for the wrong sign; the YSTUCK check read 'not moving' the same way): learn from the
        # elevation relative to the mount (B 'gpitch', min = UP; the same reading that gives 'mount el' in ELEVSKIP, e.g. +40.0 / +5.0 = the data
        # limits [V log]) once that reading has been seen to move (a gun whose pitch bundle the DLL did not find reads 0 for good - the Browning
        # case in REFERENCE), the world elevation otherwise [D]
        gp_ = b.get("gpitch"); el_m = el_gun
        if gp_ is not None:
            g0_ = s.setdefault("gp0", gp_)
            if not s.get("gp_live") and abs(gp_ - g0_) > 0.5: s["gp_live"] = True; s["prev"] = None   # (no sample mixing the two readings)
            if s.get("gp_live"): el_m = -gp_; self.ctx.inc("crew_ylearn_mount")
        # v59z194 GUN YAW ON ITS MOUNT (USER Anzio 2026-11-27: 'Does the Stug fire it's main gun? ... a stug I rolled up to with my Grant and easily
        # killed without it even firing a shot at me'). FACTS [V bf42brain.log 10:38-10:51]: SturmGeschutz CREWFIRE 5 in 12.7 min (M11-39 turret 71);
        # bot24's StuG saw the player's Grant at 106 m 10:48:58 ('front faces us'), was hit from 100 % to 11 % and left at 10:49:21 with no shot;
        # GATE (bot31's StuG): 'ey -2.68 ... slew 0.0', 'ey -2.53 ... slew 0.0' (the gun not moving 2.5 deg off its target), 'ey -133 / -155' (hull
        # the wrong way); VCAL 'sturmgeschutz turret: +lookX -> heading up (sign +1)' 10:40:02, 'down' 10:40:05, 'up' 10:40:08, 'down' 10:41:55
        # (M3Grant / M3GMC flipped too); crew_hull_traverse 43025 ticks; [V vehicles_XPack1.json] StuG gun yaw -8..+8 deg at 20 deg/s, hull turns
        # 24-40 deg/s (VCAL steer, TURNRATE). The rate / sign learner read the gun's WORLD heading, so a hull turning toward the target (the
        # gun_want_hd rule for limited-traverse guns) counted as gun traverse in the direction of the command - a vote for the commanded sign
        # whatever the true one; a wrong sign then holds the +-8 deg gun against its stop where nothing moves and nothing relearns (the yaw twin of
        # the v59z31 / v59z159 pitch problem). Now: the gun's yaw relative to the hull (gun heading - hull heading) feeds the learner [D], and a
        # limited-traverse gun held at a stop while pushed (>= 0.5) toward a target inside its arc for YSTUCK_S flips the yaw sign [D]
        vh_ = b.get("vhd"); yaw_m = wrap(hd_gun - vh_) if vh_ is not None else hd_gun
        if s["prev"]:   # online rate learning: heading change per unit lookX, elevation change per unit lookY (gunner.py idea)
            pyaw, pel, pt, plx, ply = s["prev"]; dt = now - pt
            if dt > 0.02:
                if abs(plx) >= 0.3:
                    r_ = wrap(yaw_m - pyaw) / dt / plx
                    if 3.0 < abs(r_) < 400.0:
                        s["rx"] = 0.8 * s["rx"] + 0.2 * abs(r_); self._learn_tsign(v, 1.0 if r_ > 0 else -1.0)
                lim_ = not (ymn == 0.0 and ymx == 0.0) and ymx - ymn < 300.0 and vh_ is not None
                if lim_ and abs(plx) >= 0.5 and abs(ey) > XSTUCK_DEG and stv.get("gun_want_hd") is None and min(abs(yaw_m - ymn), abs(yaw_m - ymx)) < XSTOP_DEG \
                        and abs(wrap(yaw_m - pyaw)) < XSTUCK_DPS * dt:
                    s["xstk"] = s.get("xstk", 0.0) + dt
                    if s["xstk"] > YSTUCK_S:
                        s["xstk"] = 0.0; ck_ = ((v.get("name") or "").lower(), "turret"); c_ = self.cal.setdefault(ck_, [1.0, 0, 0])
                        c_[0] = -c_[0]; c_[1] = 0; c_[2] = 0; self.ctx.inc("crew_xsign_stuck")
                        if self.ctx.rn("crew_xsign_stuck") <= 40: self.ctx.log(f"GUNSIGN bot{i} {v.get('name')}: gun at its traverse stop (mount yaw {yaw_m:+.1f}, limits {ymn:+.0f}/{ymx:+.0f}) for {YSTUCK_S:.1f} s at {ey:+.1f} deg error - yaw input sign now {c_[0]:+.0f}")
                else: s["xstk"] = 0.0
                # s8t367 SHIPYSIGN2 (switch shipysign2): FACT [V bf42brain.log 23:49:40-23:56 Wake]: the Hatsuzuki gun's mount pitch reading came alive
                # this round (gp_live; crew_pitch_stop 2491), so s8t365's rule stood aside - the votes set +1 again, the gun drove up to its +60 stop
                # (GATE ep +10.7 -> -16 -> -43 -> -53 deg at 434 m, target +7.8 deg) and 15 GUNSIGN stuck flips put it back to -1 each time. Ships now keep
                # -1 with a live reading too (v51c: lookY + = gun down on every gun type seen); 0 = s8t365 (only without a live reading)
                if YSIGNBOTH_ON and s.get("yhold"): s["yhold"] = max(0.0, s["yhold"] - dt)   # s8t368 YSIGNBOTH (rule at YSIGNBOTH_ON): the hold runs down
                if YSIGNALT_ON:   # s8t369 YSIGNALT (rule at YSIGNALT_ON): its hold runs down too, the last stuck flip ages
                    if not YSIGNBOTH_ON and s.get("yhold"): s["yhold"] = max(0.0, s["yhold"] - dt)
                    if "ystk_age" in s: s["ystk_age"] += dt
                shipfix_ = SHIPYSIGN_ON and (SHIPYSIGN2_ON or not s.get("gp_live")) and self.naval is not None and self.naval.is_ship(v)   # s8t365 SHIPYSIGN (rules at SHIPYSIGN_ON)
                if shipfix_:
                    ys_ = s.get("yship", -1.0) if SHIPFLIP_ON else -1.0   # s8t367 SHIPFLIP (rules at SHIPFLIP_ON): the ship sign this gun has learned
                    if s.get("ysign", -1.0) != ys_: self.ctx.inc("crew_ysign_ship_reset")
                    s["ysign"] = ys_; s["yvote"] = 0
                    if abs(ply) >= 0.3:
                        r2 = (el_m - pel) / dt / ply
                        if 2.0 < abs(r2) < 300.0: s["ry"] = 0.8 * s["ry"] + 0.2 * abs(r2)
                    stop_ = (ep < 0 and el_m <= -dn_lim + 1.0) or (ep > 0 and el_m >= up_lim - 1.0)
                    if SHIPFLIP_ON and s.get("gp_live") and abs(el_m - pel) < 0.02 * dt * 30.0 and abs(ep) > 2.0 and abs(ply) >= 0.5 and not stop_:
                        s["ystk"] = s.get("ystk", 0.0) + dt
                        if s["ystk"] > YSTUCK_S:
                            s["ystk"] = 0.0
                            if ys_ < 0 and s.get("yshipn", 0) >= SHIPFLIP_MAX: self.ctx.inc("crew_ysign_ship_ban")
                            elif YSIGNBOTH_ON and s.get("yhold", 0.0) > 0.0: self.ctx.inc("crew_ysign_hold")   # s8t368 YSIGNBOTH: held after both signs failed
                            elif YSIGNBOTH_ON and s.get("ystkn", 0) + 1 >= YSIGN_BOTH_N:   # s8t368 YSIGNBOTH: -1 and +1 both stuck -> -1 kept, no more +1 trials
                                s["yship"] = s["ysign"] = -1.0; s["yshipn"] = max(s.get("yshipn", 0), SHIPFLIP_MAX); s["ystkn"] = 0; s["yhold"] = YSIGN_HOLD_S; self.ctx.inc("crew_ysign_bothstuck")
                                if self.ctx.rn("crew_ysign_bothstuck") <= 40: self.ctx.log(f"GUNSIGN bot{i} {v.get('name')} (ship): both pitch signs stuck at {ep:+.1f} deg error, mount el {el_m:+.1f} - a stop / no input: sign -1 kept, no more +1 trials")
                            else:
                                if ys_ < 0: s["yshipn"] = s.get("yshipn", 0) + 1
                                s["yship"] = s["ysign"] = -ys_; self.ctx.inc("crew_ysign_ship_stuck")
                                if YSIGNBOTH_ON: s["ystkn"] = s.get("ystkn", 0) + 1
                                if self.ctx.rn("crew_ysign_ship_stuck") <= 40: self.ctx.log(f"GUNSIGN bot{i} {v.get('name')} (ship): gun pitch not moving for {YSTUCK_S:.1f} s at {ep:+.1f} deg error, mount el {el_m:+.1f} - pitch input sign now {s['ysign']:+.0f}")
                    else:
                        s["ystk"] = 0.0
                        if YSIGNBOTH_ON and abs(ply) >= 0.5 and abs(el_m - pel) >= 0.02 * dt * 30.0: s["ystkn"] = 0   # s8t368 YSIGNBOTH: it moved - the count starts again
                elif abs(ply) >= 0.3:
                    r2 = (el_m - pel) / dt / ply
                    if 2.0 < abs(r2) < 300.0:
                        # v59z29 (USER s8t61: 'not sure if the battleship cannons were firing'). FACT [V GATE lines]: the PrinceOW's gun sat 6-13 deg
                        # above its targets with no movement (slew 0.0) for 60 s, 0 shots - one sample on a rolling hull (or at a stop) flipped the
                        # sign and the gun was then driven into its limit, where nothing moves and nothing relearns. Now a new sign needs
                        # YSIGN_VOTES samples in a row, and a gun pushed >= 0.5 for YSTUCK_S without moving while > 2 deg off flips it [D]
                        s["ry"] = 0.8 * s["ry"] + 0.2 * abs(r2); sg_ = 1.0 if r2 > 0 else -1.0
                        if sg_ == s.get("ysign", -1.0):
                            s["yvote"] = 0
                            if YSIGNBOTH_ON: s["ygood"] = sg_   # s8t368 YSIGNBOTH: the last sign the gun's movement confirmed
                        else:
                            s["yvote"] = s.get("yvote", 0) + 1
                            if s["yvote"] >= YSIGN_VOTES:
                                s["ysign"] = sg_; s["yvote"] = 0; self.ctx.inc("crew_ysign_flip")
                                if YSIGNBOTH_ON: s["ygood"] = sg_
                                if YSIGNALT_ON:   # s8t369 YSIGNALT (rule at YSIGNALT_ON): a vote flip undoing a stuck flip = alternation -> hold the voted sign
                                    ag_ = s.get("ystk_age", 1e9); alt_ = ag_ < YSIGN_ALT_S and sg_ == s.get("ystk_from")
                                    if alt_:
                                        s["yaltn"] = s.get("yaltn", 0) + 1; s["yhold"] = min(YSIGN_ALT_MAX_S, YSIGN_HOLD_S * s["yaltn"]); s.pop("ystk_age", None); s["ystk"] = 0.0; self.ctx.inc("crew_ysign_alt")
                                    if self.ctx.rn("crew_ysign_flip") <= YSIGN_ALT_LOG_N:
                                        self.ctx.log(f"GUNSIGN bot{i} {v.get('name')}: vote flip ({YSIGN_VOTES} samples) - pitch input sign now {sg_:+.0f}"
                                                     + (f", undoes the stuck flip {ag_:.1f} s ago (alternation {s['yaltn']}) - held {s['yhold']:.0f} s" if alt_ else ""))
                    stop_ = s.get("gp_live") and ((ep < 0 and el_m <= -dn_lim + 1.0) or (ep > 0 and el_m >= up_lim - 1.0))   # v59z214: 00:28:04 'GUNSIGN ... not moving at -7.5 deg error' - the gun lay on its -6 deg stop (hull nose-up), the sign flipped and drove it up
                    if stop_: self.ctx.inc("crew_pitch_stop")
                    if abs(el_m - pel) < 0.02 * dt * 30.0 and abs(ep) > 2.0 and abs(ply) >= 0.5 and not stop_:
                        s["ystk"] = s.get("ystk", 0.0) + dt
                        if s["ystk"] > YSTUCK_S:
                            if (YSIGNBOTH_ON or YSIGNALT_ON) and s.get("yhold", 0.0) > 0.0: s["ystk"] = 0.0; self.ctx.inc("crew_ysign_hold")   # s8t368 YSIGNBOTH (rule at YSIGNBOTH_ON): held (s8t369 YSIGNALT: its hold too)
                            elif YSIGNBOTH_ON and s.get("ystkn", 0) + 1 >= YSIGN_BOTH_N:   # s8t368 YSIGNBOTH: both signs failed - a stop / no input
                                s["ysign"] = s.get("ygood", -1.0); s["ystk"] = 0.0; s["yvote"] = 0; s["ystkn"] = 0; s["yhold"] = YSIGN_HOLD_S; self.ctx.inc("crew_ysign_bothstuck")
                                if self.ctx.rn("crew_ysign_bothstuck") <= 40: self.ctx.log(f"GUNSIGN bot{i} {v.get('name')}: both pitch signs stuck at {ep:+.1f} deg error - a stop / no input: sign {s['ysign']:+.0f} kept {YSIGN_HOLD_S:.0f} s")
                            else:
                                s["ysign"] = -s.get("ysign", -1.0); s["ystk"] = 0.0; s["yvote"] = 0; self.ctx.inc("crew_ysign_stuck")
                                if YSIGNBOTH_ON: s["ystkn"] = s.get("ystkn", 0) + 1
                                if YSIGNALT_ON: s["ystk_age"] = 0.0; s["ystk_from"] = -s["ysign"]   # s8t369 YSIGNALT: the stuck flip a vote flip may undo
                                if self.ctx.rn("crew_ysign_stuck") <= 40: self.ctx.log(f"GUNSIGN bot{i} {v.get('name')}: gun pitch not moving for {YSTUCK_S:.1f} s at {ep:+.1f} deg error - pitch input sign now {s['ysign']:+.0f}")
                    else:
                        s["ystk"] = 0.0
                        if YSIGNBOTH_ON and abs(ply) >= 0.5 and abs(el_m - pel) >= 0.02 * dt * 30.0: s["ystkn"] = 0   # s8t368 YSIGNBOTH: it moved - the count starts again
        lx = self._slew(s, ey, s["rx"]) * sy   # v59z73: direction kept beyond SLEW_COMMIT_DEG
        lys = s.get("ysign", -1.0)   # v51c FACT: lookY + = gun DOWN on every gun type seen -> raising needs lookY < 0 (sign -1 per +elevation)
        ly = max(-1.0, min(1.0, ep / (s["ry"] * TURRET_TAU))) * lys
        s["look"], s["ly"] = lx, ly; s["prev"] = (yaw_m, el_m, now, lx, ly)   # v59z159: mount elevation (see el_m); v59z194: mount yaw (see yaw_m)
        tol = math.degrees(math.atan2(1.6 if tg["armour"] else 0.6, max(d, 1.0))) + 0.4
        if use is coax and not tg["armour"]: tol = math.degrees(math.atan2(COAX_HALF_M, max(d, 1.0))) + COAX_TOL_DEG * min(1.0, COAX_TOL_FULL_M / max(d, 1.0))   # v59z36: an MG walks its burst onto the target (s8t68: 284 coax ticks all round); v59z41 (USER s8t75: 'coaxial MG is a bit inaccurate, especially at range'): the +1 deg shrinks beyond COAX_TOL_FULL_M (1 deg = 1.7 m at 100 m)
        on = abs(ey) < tol and abs(ep) < tol * 1.5 and (tg["seen"] or tg.get("shore"))
        if on and use is coax and not tg["armour"] and d < CLOSE_INF_M:   # v59z123: no coax round while the turret slews (the gun reading lags)
            cpv_ = s.get("cx_prev")
            if cpv_ and 0.01 < now - cpv_[1] < 0.6 and abs(wrap(hd_gun - cpv_[0])) / (now - cpv_[1]) > COAX_SLEW_DPS: on = False; self.ctx.inc("crew_coax_slew_hold")
        if use is coax: s["cx_prev"] = (hd_gun, now)
        if use is coax and not tg["armour"] and now - s.get("cxg_log", -1e9) > 1.0 and self.__dict__.get("_cxg_n", 0) < 400:   # v59z159 diagnostic (coax 39 fire ticks in 6.6 min [V log 00:27-00:34]): why the MG holds
            s["cxg_log"] = now; self._cxg_n = self.__dict__.get("_cxg_n", 0) + 1
            self.ctx.log(f"COAXGATE bot{i} {v['name']} -> {tg.get('key')} d {d:.0f} {'SEEN' if tg['seen'] else 'unseen'} ey {ey:+.2f}/{tol:.2f} ep {ep:+.2f}/{tol * 1.5:.2f} -> {'ON' if on else 'off'} | gun mount el {el_m:+.1f} "
                         f"(limits +{up_lim:.1f}/-{dn_lim:.1f}, reading {'live' if s.get('gp_live') else 'not seen moving'}) world el {el_gun:+.1f} | pitch sign {s.get('ysign', -1.0):+.0f} ly {ly:+.2f} | yaw sign {sy:+.0f} lx {lx:+.2f}")
        if use is main:   # v53p (USER 2026-11-01 s7t10: tank shells miss a lot) - tighter main-gun gate, see MAIN_* constants
            # [D] the old gate let the elevation be off by 1.5 x tol (1.3 deg at 200 m); at el 9 deg and 100 m/s one degree moves the impact
            # ~21 m in range (R ~ sin 2el). Range tolerance -> elevation tolerance from the same ballistic model; yaw from the target half-width.
            half_w = MAIN_HALF_W_ARM if tg["armour"] else MAIN_HALF_W_INF; rtol_ = MAIN_RANGE_TOL
            # v59z31 (s8t62 FACT [V GATE lines]: the PrinceOW's gun was on target (ey +0.11 / ep 0.00 at 229 m) but never 2 steady 0.2-deg ticks
            # on a rolling hull: 1 main-gun shot all round). Against soldiers a shell's splash counts: half width / range error = SPLASH_FRAC x
            # its radius (data: PrinceOW cannon 20 m) [D fraction]
            sr_ = self.blast_r(use, role) if use is main else (use.get("radius") or 0.0)   # v59z99: a tank gun's blast (measured / the player's 10 m) counts here too - was 0 for Tiger / Sherman / PanzerIV
            if not tg["armour"] and tg.get("cluster"): sr_ = max(sr_, CLUSTER_R)   # v59z56: a shell into a group
            if not tg["armour"] and sr_ > 0: half_w = max(half_w, SPLASH_FRAC * sr_); rtol_ = max(rtol_, SPLASH_FRAC * sr_)
            ytol = max(MAIN_MIN_TOL, math.degrees(math.atan2(half_w, max(dd, 1.0))))
            if gm_eff > 0:
                e_lo = ballistic_el(max(dd - rtol_, 1.0), dh, vel, g_use)
                e_hi = ballistic_el(dd + rtol_, dh, vel, g_use)
                ptol = max(MAIN_MIN_TOL, abs(e_hi - e_lo) / 2.0)
            else: ptol = ytol
            pv = s.get("gprev")   # gun steadiness: the turret must not be slewing when the round leaves (no stabiliser in 1942 tanks / BF42)
            steady = False; ry_ = rp_ = -1.0
            if pv and now - pv[2] > 0.01:
                ry_ = abs(wrap(hd_gun - pv[0])) / (now - pv[2]); rp_ = abs(el_gun - pv[1]) / (now - pv[2])
                steady = ry_ < MAIN_STEADY_DPS and rp_ < MAIN_STEADY_DPS
            s["gprev"] = (hd_gun, el_gun, now)
            fine = abs(ey) < ytol and abs(ep) < ptol and (tg["seen"] or tg.get("shore") or bl_ok)   # v59z98: + an unseen soldier whose cover is within the blast
            if fine and steady: s["steady_n"] = s.get("steady_n", 0) + 1
            else: s["steady_n"] = 0
            ready = now - s["last_fire"] >= max(0.5, 1.0 / (use.get("rof") or 0.3))
            # FM 17-12 / FM 18-5 practice: fire from the short halt - a ready gun on a seen target stops the tank for the shot
            st_ = self.vs.get(v["root"]) or {}
            if ready and tg["seen"] and tg.get("armour") and abs(ey) < 4.0 and st_.get("spd", 0.0) > MAIN_HALT_SPD and now >= st_.get("back_until", 0) and dd > MAIN_HALT_MIN_M:   # v59z129: close armour is fired at on the move   # v59z40: vs soldiers fire on the move (USER s8t74 run: 4-14 m/s, stops <= 3 s)
                if now >= st_.get("fire_halt", 0): self.ctx.inc("crew_fire_halt")
                st_["fire_halt"] = max(st_.get("fire_halt", 0), now + MAIN_HALT_S)
            # v59z180 SHORT HALT FOR ANY SEEN TARGET (USER 2026-11-24: 'apply similar fixes to the tanks regarding reaction time, movement, aim, tactics
            # ... I navigated the terrain much more efficiently than the bot tanks and was more effective in getting kills'. FACTS [V 23:47-00:08 log]:
            # 28 main-gun shots in 20.5 min for all bot tanks (crew_hit 7); GATE samples: SturmTiger (casemate) yaw inside its tolerance 8 of 278,
            # |ey| median 87 deg, moving > 1 m/s in 198; Sherman inside both tolerances 8 of 110, moving in 90; steady_n 0 in 381 of 388; the halt
            # above is armour-only beyond MAIN_HALT_MIN_M; HUMANTANK PanzerIV: 25 hits / 2 kills in 110 s, 11 stops (longest 17 s), moving 58 %):
            # a ready main gun with a SEEN target at >= HALT_MIN_M stops the tank for MAIN_HALT_S when the turret is within HALT_EY_DEG, or for
            # CAS_HALT_S when the gun's traverse needs the hull turned (the halt branch of drive() faces gun_want_hd); not again for HALT_COOL_S after
            # a halt ends (stop-and-go: at most ~1.5 s still per reload - USER s8t74 'stops <= 3 s') [D]
            cas_ = stv.get("gun_want_hd") is not None
            # v59z215 (USER 2026-11-30: vehicles 'pulling off roads to face random directions'. FACTS [V 12:46-12:57 VDRV / CMDORDER]: 89 of 338 tank samples
            # were these halts (57 still, 32 turning the hull - every tank on Anzio has its gun in the hull); 16 of the 17 orders set aside for a soldier
            # were for one 150-260 m away): a soldier farther than HALT_INF_M, or past CAS_INF_M when the hull has to turn more than CAS_INF_DEG for him, does not
            # stop a driving tank (the gun still fires when he is in its arc) [D]
            far_ok_ = bool(tg.get("armour") or tg.get("ship") or (tg.get("at") and dd <= 150.0)) or (dd <= CAS_INF_M if cas_ and abs(ey) > CAS_INF_DEG else dd <= HALT_INF_M)
            if not far_ok_ and ready and tg["seen"]: self.ctx.inc("crew_halt_far_skip")
            if far_ok_ and ready and tg["seen"] and dd >= HALT_MIN_M and (cas_ or abs(ey) < HALT_EY_DEG) and st_.get("spd", 0.0) > MAIN_HALT_SPD \
                    and now >= st_.get("back_until", 0) and now >= st_.get("halt_cool", 0.0) and now >= st_.get("fire_halt", 0):
                st_["fire_halt"] = now + (CAS_HALT_S if cas_ else MAIN_HALT_S); st_["halt_cool"] = st_["fire_halt"] + HALT_COOL_S
                self.ctx.inc("crew_fire_halt_cas" if cas_ else "crew_fire_halt_any")
            # v53q (s7t11: 16 main-gun shots vs 102 in s7t10 with the same 2059 / 2175 targets - the gate was too strict and the fallback
            # needed 4 s of UNBROKEN old-gate time): fallback = cumulative old-gate time while the gun is ready
            if ready and on: s["near_acc"] = s.get("near_acc", 0.0) + (now - s.get("near_lt", now))
            if not ready: s["near_acc"] = 0.0
            s["near_lt"] = now
            # v59z194: GATE lines per crew seat (GATE_SEAT_N) as well as per round (GATE_LOG_N) - s8t286's 400-line round cap was used up by 10:43 of a
            # 12.7 min round, so the StuG that met the player at 10:48:58 left no GATE line; + the gun's mount yaw and the yaw sign in use
            if ready and tg["seen"] and now - s.get("gate_log", 0) > 1.0 and self.ctx.stats.get("crew_gate_log", 0) < GATE_LOG_N and s.get("gate_n", 0) < GATE_SEAT_N:
                s["gate_log"] = now; s["gate_n"] = s.get("gate_n", 0) + 1; self.ctx.inc("crew_gate_log")
                self.ctx.log(f"GATE bot{i} {v['name']} d {dd:.0f} ey {ey:+.2f}/{ytol:.2f} ep {ep:+.2f}/{ptol:.2f} slew {ry_:.1f}/{rp_:.1f} steady_n {s.get('steady_n', 0)} near {s.get('near_acc', 0):.1f} spd {st_.get('spd', 0.0):.1f}"
                             f" | mount yaw {yaw_m:+.1f} sign {sy:+.0f} lx {lx:+.2f}")
            on = s["steady_n"] >= MAIN_STEADY_N or (on and s.get("near_acc", 0.0) > MAIN_FALLBACK_S)   # fallback: the old gate after a long wait
            if on: self.ctx.inc("crew_gate_" + ("fine" if s["steady_n"] >= MAIN_STEADY_N else "fallback"))
        if tg["key"] != s.get("tgt"):
            if tg["key"] == s.get("tgt_prev") and now - s.get("tgt_t", 0.0) < 1.0:   # v59z73 diagnostics: back to the target left less than 1 s ago
                self.ctx.inc("crew_tgt_pingpong")
                if self.ctx.rn("crew_tgt_pingpong") <= 30: self.ctx.log(f"TGTFLIP bot{i} {v['name']}: back to {tg.get('name', tg['key'])} {d:.0f} m after {now - s.get('tgt_t', 0.0):.2f} s; the target between {'was no candidate this tick' if cur is None else 'lost on score ' + str(cur[0]) + ' vs ' + str(best[0])}")
            s["tgt_prev"] = s.get("tgt")
        if isinstance(tg["key"], str) and tg.get("armour"): self.ctx.__dict__.setdefault("crew_tgt", {})[i] = (tg["key"], now)   # v59z129: its sight ray goes first (vehicles.senses)
        if tg["key"] != s.get("tgt"): s["tgt"] = tg["key"]; s["tgt_t"] = now; s["tgt_bearing"] = None; self.ctx.log(f"CREWTGT bot{i} {v['name']} -> {tg.get('name', tg['key'])} {'armour' if tg['armour'] else 'soldier'} {d:.0f} m {'SEEN' if tg['seen'] else 'known'} weapon {use['name']} el {el_t:+.1f}" + (f" its {tg['sector']} faces us" if tg.get("sector") else ""))
        if on and use is coax and d >= CLOSE_INF_M:
            # v59z67 (USER 2026-11-11 'Lets do 1, 2 and 3' - 2 = human firing rhythm). FACT [V replay d8hmhsud5e, 338 coax bursts with an enemy within
            # 12 deg of the aim line]: human tankers fire the coax in bursts - median 5-9 rounds (Coaxial_MG42) / 9-11 (Coaxial_browning) at 20 m+,
            # pause median 1.3-2.8 s; the bots held the trigger while on target. Now: COAX_BURST_N rounds at the weapon's rate, then COAX_PAUSE_S;
            # a soldier within CLOSE_INF_M is still fired at without pause [D]
            if now < s.get("cx_off", 0.0): on = False; self.ctx.inc("crew_coax_pause")
            else:
                if s.get("cx_on") is None or now - s.get("cx_last", -1e9) > 0.5: s["cx_on"] = now
                s["cx_last"] = now
                if now - s["cx_on"] >= COAX_BURST_N / (coax.get("rof") or 12.0): s["cx_off"] = now + COAX_PAUSE_S; s["cx_on"] = None; self.ctx.inc("crew_coax_bursts")
        if COAXHEAT_ON and coax is not None and coax.get("heat_add"): on = self._coax_heat(s, coax, on, use is coax, now)   # s8t428 COAXHEAT
        if on and use is coax:
            s["coax"] = 1; self.ctx.inc("crew_coax_ticks")
            rwd_ = self.ctx.__dict__.setdefault("rocket_watch", {})
            if now - s.get("coax_watch", -1e9) > COAX_WATCH_S and i not in rwd_:   # v59z41: sample a coax round -> its launch yaw / pitch vs the gun (LAUNCHOFF, launch_off) and the impact side (ROCKET line)
                s["coax_watch"] = now; self.ctx.inc("crew_coax_watch")
                rwd_[i] = dict(t=time.time(), tgt=(ax, tg["y"], az), el=el_t, raw=el_gun, d=dd, root=tg["key"], eye=0.6, launch_y=ey_, g=g_use, v=vel,
                               wname=use["name"], pose=None, bx=bx, bz=bz, el_cmd=None, now=now, gm=None, crew=True, raw_yaw=hd_gun, coax=True, yaw_aim=yaw_t, gx=gx0_, gz=gz0_, gy0=gy0_)
        if on and use is main and tg.get("vt") == "VTATGun" and dd > ATG_FIRE_MAX_M:   # v58u: 2 / 29 hits from 234-246 m - close in first (atg_goal)
            on = False; self.ctx.inc("crew_atg_nofire")
        # v59z79: the main gun at armour waits for the halt it asked for (MAIN_HALT_S above) - at most MAIN_HALT_WAIT_S, then it fires on the move
        # with the own-motion lead [D]; soldiers are still fired at on the move (v59z40)
        if on and use is main and tg.get("armour") and (self.vs.get(v["root"]) or {}).get("spd", 0.0) > MAIN_HALT_SPD and dd > MAIN_HALT_MIN_M:
            if s.get("hw0") is None: s["hw0"] = now
            if now - s["hw0"] < MAIN_HALT_WAIT_S: on = False; self.ctx.inc("crew_fire_wait_halt")
            else: self.ctx.inc("crew_fire_moving")
        elif use is main: s["hw0"] = None
        if on and use is main:
            rof = use.get("rof") or 0.3; per = max(0.5, 1.0 / rof)
            if now - s["last_fire"] >= per:
                s["last_fire"] = now; s["fire"] = 1; s["shots"] += 1; self.ctx.inc("crew_main_shots"); st_["main_t"] = now
                if bl_ok and not tg["seen"] and s.get("blast"):   # v59z98
                    s["blast"]["n"] += 1; self.ctx.inc("crew_blast_shots")
                    if self.ctx.rn("crew_blast_shots") <= 60: self.ctx.log(f"CREWBLAST bot{i} {v['name']} {use['name']} -> hidden soldier {tg['key']} {d:.0f} m: cover {'none on the line' if s['blast'].get('gap') is None else '%.1f m in front of him' % s['blast']['gap']}, blast radius {s['blast'].get('R', 0):.1f} m, round {s['blast']['n']} of {BLAST_MAX_N}")
                if tg.get("shore"): self.ctx.inc("crew_shore_shots")   # v59z53f
                st = self.vs.get(v["root"]) or {}
                if self.role(v) == "td" and tg["armour"]: st["scoot_n"] = st.get("scoot_n", 0) + 1
                self.ctx.__dict__.setdefault("rocket_watch", {})[i] = dict(t=time.time(), tgt=(ax, tg["y"], az), el=el_t, raw=el_gun, d=dd, root=tg["key"], eye=0.6,
                                                                           launch_y=ey_, g=g_use, v=vel, wname=use["name"], pose=None, bx=bx, bz=bz, el_cmd=None, now=now, gm=gm,
                                                                           crew=True, raw_yaw=hd_gun, gx=gx0_, gz=gz0_, gy0=gy0_)
                self.ctx.__dict__.setdefault("fired_at", {})[tg["key"]] = (time.time(), i, use["name"], self.role(v) or "veh")   # v59z57: who shot at a vehicle last (humanrec death cause)
                self.ctx.log(f"CREWFIRE bot{i} {v['name']} {use['name']} -> {tg.get('name', tg['key'])} d {dd:.0f} m el {el_t:+.1f} (gun {el_gun:+.1f}) yaw err {ey:+.1f} tof {tof:.2f} s")
                if tg["key"] in self.veh.v:   # v53t: hit check - the target's HP 1 s after the round should have arrived; v58r: every vehicle target (AT guns, MGs), not only armour
                    self.shotq.append(dict(i=i, key=tg["key"], hp=self.veh.v[tg["key"]].get("hp"), t=now + tof + 1.0, d=dd, w=use["name"], arm=bool(tg["armour"]), vt=self.veh.v[tg["key"]].get("vtype")))
        tg["on"] = on; return tg
    def blast_r(self, w, role):
        """v59z99: blast radius (m) of weapon w - game data, else measured (blast.py), else BLAST_SEED_R for a tank / tank destroyer main gun"""
        if w is None: return 0.0
        seed = BLAST_SEED_R if (role in ("tank", "td") and w.get("fire_slot") == 8) else 0.0
        bl = getattr(self, "blast", None)
        if bl is None: return float(w.get("radius") or 0.0) or seed
        return bl.radius(w.get("name"), w.get("radius"), seed)
    def _blast_cover(self, i, b, v, s, tg, d, main, inf_, role, now, bx, by_, bz):
        """v59z98 -> True: fire the main gun at this unseen soldier's known position (rule at BLAST_ON)"""
        if tg["seen"]:
            if s.get("blast") and s["blast"]["key"] == tg["key"]: s["blast"]["n"] = 0   # seen again: a new hide gets its rounds
            return False
        if not BLAST_ON or main is None or tg["armour"] or tg.get("ship") or role not in ("tank", "td"): return False
        bl = getattr(self, "blast", None)
        R = self.blast_r(main, role)
        if R < BLAST_MIN_R: self.ctx.inc("crew_blast_noradius"); return False
        if not (max(BLAST_MIN_M, R + 10.0) <= d <= BLAST_MAX_M): return False
        ls = (self.perc.seen_all.get(i) or {}).get(tg["key"])
        if ls is None or now - ls > BLAST_SEEN_S: return False
        if any(math.hypot(tg["x"] - px, tg["z"] - pz) < R + BLAST_FRIEND_M for px, pz in inf_): self.ctx.inc("crew_blast_friend"); return False
        st = s.get("blast")
        if st is None or st["key"] != tg["key"]: st = s["blast"] = dict(key=tg["key"], t=-1e9, job=None, ok=False, ok_t=-1e9, n=0, gap=None, R=R)
        st["R"] = R
        if st["n"] >= BLAST_MAX_N: return False
        job = st["job"]
        if job is not None and (self.ctx.ray_ready(job[0]) or now - job[1] > 0.6):
            r = self.ctx.ray_take(job[0]).get("b"); st["job"] = None
            st["gap"] = None if (r is None or r[0] == 0) else job[2] - r[1]
            st["ok"] = r is not None and (r[0] == 0 or st["gap"] <= BLAST_REACH * R); st["ok_t"] = now
            self.ctx.inc("crew_blast_ray_ok" if st["ok"] else "crew_blast_ray_far")
        if st["job"] is None and now - st["t"] >= BLAST_RAY_S:
            o = tuple(b["gpos"]) if b.get("gpos") else (bx, by_ + 0.6, bz)
            vx, vy, vz = tg["x"] - o[0], tg["y"] - o[1], tg["z"] - o[2]; L = math.sqrt(vx * vx + vy * vy + vz * vz); ro = b.get("ray_off") or 0.0
            if L > ro + 3.0:
                o2 = (o[0] + vx / L * ro, o[1] + vy / L * ro, o[2] + vz / L * ro); L2 = L - ro
                st["job"] = (self.ctx.ray_submit({"b": (i, o2, (vx / L * L2, vy / L * L2, vz / L * L2))}), now, L2); st["t"] = now; self.ctx.inc("crew_blast_rays"); self.ctx.inc("rays")
        return bool(st["ok"]) and now - st["ok_t"] < BLAST_OK_S
    def has_weapon(self, ev):
        """v59z139: a seat of vehicle ev carries a weapon that fires something (data; horns are dropped at load)"""
        c_ = self.__dict__.setdefault("_hasw", {}); k_ = (ev.get("name") or "").lower()
        if k_ not in c_:
            c_[k_] = any((w.get("att_direct") is not None and w["att_direct"] >= 0) or (w.get("velocity") or 0.0) > 0.0
                         for st in (self.data(ev).get("seats") or []) if isinstance(st, dict) for w in (st.get("weapons") or []))
        return c_[k_]
    def armed_at(self, ev, v):
        """v59z123: True when one of vehicle ev's seat weapons does at least ARMED_DMG_MIN of the game's damage to our vehicle v's front
        (damage table x hull materials, face_dmg) - an MG does ~0.01 to a tank hull, a tank gun far more [D threshold]"""
        c_ = self.__dict__.setdefault("_armed_at", {}); k_ = ((ev.get("name") or "").lower(), (v.get("name") or "").lower())
        if k_ not in c_:
            c_[k_] = any(w.get("att_direct") is not None and w["att_direct"] >= 0 and self.face_dmg(w["att_direct"], v.get("name"), "front") >= ARMED_DMG_MIN
                         for st in (self.data(ev).get("seats") or []) if isinstance(st, dict) for w in (st.get("weapons") or []))
        return c_[k_]
    def _coax_heat(self, s, w, on, mine, now):
        """s8t428 COAXHEAT (rule at COAXHEAT_ON): the coax's modelled heat (no cooling while firing) -> on, or False while it cools down"""
        t0_, h_, fired_, hold_ = s.get("cxh") or (now, 0.0, False, False); dt_ = max(0.0, now - t0_)
        hot_ = min(dt_, 0.3) if fired_ else 0.0
        h_ = min(1.0, h_ + w["heat_add"] * (w.get("rof") or 10.0) * hot_); h_ = max(0.0, h_ - (w.get("heat_cool") or 0.3) * (dt_ - hot_))
        if h_ >= COAX_HEAT_STOP and not hold_: hold_ = True; self.ctx.inc("crew_coax_cool")
        elif h_ <= COAX_HEAT_GO: hold_ = False
        if mine and on and hold_: on = False; self.ctx.inc("crew_coax_cool_ticks")
        s["cxh"] = (now, h_, bool(mine and on), hold_); return on
    def coax_lat(self, w):
        """v59z123: median sideways offset (m, + = right of the gun line) of this coax's launch point from the main gun position (rounds.py LAUNCHLAT), None under COAX_LAT_MIN_N samples"""
        a = sorted((self.ctx.__dict__.get("coax_lat") or {}).get(w.get("name")) or [])
        return a[len(a) // 2] if len(a) >= COAX_LAT_MIN_N else None
    def launch_h(self, w):
        """s8t429 MUZZLEY: metres the round of weapon w leaves above the gun position (median of the measured launches, rounds.py), 0 until measured"""
        q = (self.ctx.__dict__.get("launch_h") or {}).get(w.get("name")) or []
        return sorted(q)[len(q) // 2] if len(q) >= MUZZLEY_MIN_N else 0.0
    def launch_off(self, w):
        """v53s: (pitch, yaw) degrees the round leaves ABOVE / right of the gun reading for weapon w - median of the measured launches (rounds.py
        LAUNCHOFF, last 15), LAUNCH_OFF_DEF until LAUNCH_OFF_MIN_N are measured [D: s7t13 9 shells +0.41..+0.63 pitch]"""
        lo = (self.ctx.__dict__.get("launch_off") or {}).get(w.get("name")) or []
        if len(lo) < LAUNCH_OFF_MIN_N: return (LAUNCH_OFF_DEF if w.get("fire_slot") == 8 else 0.0), 0.0
        ps = sorted(a for a, _ in lo); ys = sorted(c for _, c in lo); return ps[len(ps) // 2], ys[len(ys) // 2]
    def _slew(self, s, ey, rx):
        """v59z73 yaw command -1..1 for the yaw error ey: proportional, but beyond SLEW_COMMIT_DEG the direction first taken is kept (an error
        that flips sign around 180 deg - sensor noise, two targets either side of it - no longer reverses the turret every tick)"""
        if abs(ey) > SLEW_COMMIT_DEG:
            d_ = s.get("slew_dir")
            if d_ is None: d_ = s["slew_dir"] = 1.0 if ey > 0 else -1.0
            elif (ey > 0) != (d_ > 0): self.ctx.inc("crew_slew_commit")
            return d_
        s["slew_dir"] = None
        return max(-1.0, min(1.0, ey / (rx * TURRET_TAU)))
    def _tsign(self, v):
        c = self.cal.get(((v.get("name") or "").lower(), "turret")); return c[0] if c else 1.0
    def _learn_tsign(self, v, obs):
        key = ((v.get("name") or "").lower(), "turret"); c = self.cal.setdefault(key, [1.0, 0, 0])
        # obs = sign of (heading change per unit of the SENT lookX) = the true mapping; agree / disagree with the current belief
        if obs == c[0]: c[1] += 1
        else:
            c[2] += 1
            if c[2] >= 3 and c[2] > c[1]: c[0], c[1], c[2] = obs, c[2], 0; self.ctx.log(f"VCAL {key[0]} turret: +lookX -> heading {'up' if obs > 0 else 'down'} (sign {c[0]:+.0f})"); self.ctx.inc("vcal_tflip")
        if c[1] in (5, 30): self.ctx.log(f"VCAL {key[0]} turret sign {c[0]:+.0f} confirmed {c[1]}x")
    def arty_gunner(self, i, b, v, s, now):
        """artillery gun seat (Wespe / Priest / Katyusha PCO1): shell the enemy concentration the TEAM knows best (splash radius from the
        projectile data), ballistic low arc within the gun's pitch limits; ask the driver to turn the hull when outside the yaw limits."""
        t = self.team(i); g = b.get("gun"); seat = next((q for q in self.seats(v)[1:] if q.get("weapons")), None)
        if g is None or seat is None: return
        w = seat["weapons"][0]; vel = w.get("velocity") or 100.0; gm = w.get("gravity_mod"); gm_eff = GM_DEFAULT if gm is None else gm; R = max(5.0, w.get("radius") or 10.0)
        bx, by_, bz = (float(q) for q in b["bpos"]) if b.get("bpos") and b["bpos"][0] != "-" else (b["x"], b["y"], b["z"])
        known = self.known_enemies(t, now, 15.0); friends = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if bj["kind"] == 2 and self.team(j) == t and bj.get("veh") in (None, "0x00000000", "0")]
        best = None
        # v59z79 (USER Tobruk test s8t148: the Wespe 'is driving everywhere but where it should be and still isn't firing'. FACTS [V s8t148 log]:
        # 21:18:43-21:19:28 it fired 10 shells from its battery (1794,703); the 10th, on a new bearing (108), 'stopped 19 m out of 289' -> VMASK
        # 'battery moves to (1817,723)', 30 m away; the route there was ~400 m (back through the base, round by the west), it arrived 21:21:21,
        # shuffled 15-16 m short of the point until 21:23:17 ('battery here') and never fired again: 10 shells in 7.2 min): a masked BEARING is not
        # a masked battery - targets on a bearing masked from this spot are skipped, the gun takes the next one; the battery only moves after
        # ARTY_MASK_SHIFT_N masks with no shot in between, and only to a spot it can drive straight to
        mk_ = s.get("mask") or {}; pk_ = (round(bx / 4), round(bz / 4))
        bad_ = {k_[2] for k_, c_ in mk_.items() if k_[:2] == pk_ and not c_[1] and now - c_[0] <= ARTY_MASK_KEEP_S}
        direct_ = (w.get("radius") or 0.0) < ARTY_SPLASH_MIN   # v59z144: a flat-shooting gun (see ARTY_SPLASH_MIN)
        if direct_: self.ctx.inc("crew_arty_direct_ticks")
        for e in known:
            dd = math.hypot(e[0] - bx, e[1] - bz)
            if dd < 60.0 or any(math.hypot(f[0] - e[0], f[1] - e[1]) < R + 10.0 for f in friends): continue   # no friendly fire [D]
            if direct_:
                if dd > ARTY_DIRECT_M: continue
                lc_ = s.setdefault("los", {}); lk_ = (e[3], round(bx), round(bz)); lv_ = lc_.get(lk_)
                if lv_ is None or now - lv_[0] > ARTY_LOS_S:
                    from .core import terrain_lip
                    T_ = getattr(self.ctx, "terr", None); h0_ = T_.h_in(bx, bz) if T_ is not None else None
                    ty_ = ((self.vn.height(e[0], e[1]) if self.vn else by_) or 0.0) + 1.0
                    lv_ = (now, terrain_lip(self.ctx, bx, bz, e[0], e[1], max(1.0, (by_ + 1.0) - h0_) if h0_ is not None else 2.5, ty_, dmax=dd) is None); lc_[lk_] = lv_
                if not lv_[1]: self.ctx.inc("crew_arty_direct_nolos"); continue
            if bad_ and int((wrap(hd_of(e[0] - bx, e[1] - bz)) + 180.0) // 10) in bad_: self.ctx.inc("crew_arty_tgt_masked"); continue
            n = sum((3 if q[2] == "vehicle" else 1) for q in known if math.hypot(q[0] - e[0], q[1] - e[1]) <= R)
            rq_ = (self.ctx.__dict__.get("arty_req") or {}).get(t)   # v59z42: a squad / the player asked for artillery there
            if rq_ and now - rq_[2] < 60.0 and math.hypot(e[0] - rq_[0], e[1] - rq_[1]) < 60.0: n += 5
            if best is None or (n, -dd) > (best[0], -best[2]): best = (n, e, dd)
        hd_gun = hd_of(g[0], g[2]); el_gun = math.degrees(math.asin(max(-1.0, min(1.0, g[1])))); b["hd"] = hd_gun
        st = self.vs.get(v["root"]) or {}; s["look"] = s["ly"] = 0.0; fire = 0; reg_ = False
        if best is None and self.htgt.get(t) and not direct_:   # v59z144: no registered-cell fire for a direct-fire gun
            # v59z69 REGISTERED FIRE (FACT [V replay]: 36 human artillery kills, most within 25 m of the three first-line flags): no known target ->
            # a target cell where human gunners of this team killed, near a point we do not hold, 60 m+ away, no own soldier / vehicle / player
            # within ARTY_REG_FRIEND_M; the cell fired at longest ago first, one round per ARTY_REG_S
            cpl_ = self.cp_list(); own_ = self.cps.owner if self.cps is not None else {}
            fr_ = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if bj.get("x") is not None and self.team(j) == t] + self.human_pts(t)   # v59z70: + human team mates
            rt_ = s.setdefault("reg_t", {}); cand_ = []
            for q in self.htgt[t]:
                dd = math.hypot(q[0] - bx, q[1] - bz)
                if dd < 60.0 or not cpl_: continue
                n_ = min(cpl_, key=lambda n: math.hypot(cpl_[n][0] - q[0], cpl_[n][1] - q[1]))
                if own_.get(n_) == t or math.hypot(cpl_[n_][0] - q[0], cpl_[n_][1] - q[1]) > ARTY_REG_CP_M: continue
                if any(math.hypot(f[0] - q[0], f[1] - q[1]) < ARTY_REG_FRIEND_M for f in fr_): continue
                cand_.append((rt_.get((q[0], q[1]), 0.0), -q[2], dd, q))
            if cand_:
                _, _, dd, q = min(cand_); best = (0, (q[0], q[1], "registered", f"cell {q[2]} kills"), dd); reg_ = True; s["reg_cur"] = (q[0], q[1])
        if best:
            _, e, dd = best; ty = (self.vn.height(e[0], e[1]) + 1.0) if self.vn else by_
            el_t = ballistic_el(dd, ty - (by_ + 1.0), vel, rocket_g(self.ctx) * gm_eff); yaw_t = hd_of(e[0] - bx, e[1] - bz)
            lim = seat.get("yaw") or {}; ymin, ymax = lim.get("min", -180.0), lim.get("max", 180.0)
            gy = b.get("gyaw") or 0.0; h0 = hd_gun - gy; rel = wrap(yaw_t - h0)
            if ymax - ymin < 300.0 and not (ymin + 2.0 <= rel <= ymax - 2.0): st["gun_want_hd"] = yaw_t; st["gun_want_t"] = now   # driver turns the hull [D]
            else: st["gun_want_hd"] = None
            ey = wrap(yaw_t - hd_gun); ep = el_t - el_gun
            s["look"] = max(-1.0, min(1.0, ey / (20.0 * TURRET_TAU))) * self._tsign(v); s["ly"] = max(-1.0, min(1.0, ep / (15.0 * TURRET_TAU))) * -1.0
            if (v.get("speed") or 0.0) >= 0.5: st["arty_mv_t"] = now
            bat_ = st.get("bat")
            inpos_ = bat_ is None or (math.hypot(bat_[0] - bx, bat_[1] - bz) <= ARTY_INPOS_M and (v.get("speed") or 0.0) < 1.5) or now - st.get("arty_mv_t", now) > ARTY_SETTLE_S
            if "arty_mv_t" not in st: st["arty_mv_t"] = now
            if not inpos_: self.ctx.inc("crew_arty_enroute")
            clear_ = inpos_ and self.arty_mask(i, b, v, s, st, bx, by_, bz, yaw_t, el_t, now)
            if abs(ey) < 1.0 and abs(ep) < 1.0 and el_t < 44.0 and clear_:
                per = max(ARTY_REG_S if reg_ else 1.0, 1.0 / (w.get("rof") or 0.2))
                if now - s["last_fire"] >= per:
                    s["last_fire"] = now; fire = 1; s["shots"] += 1; self.ctx.inc("crew_arty_shots")
                    if reg_: s.setdefault("reg_t", {})[s["reg_cur"]] = now; self.ctx.inc("crew_arty_registered")
                    if v["root"] in self.vs: self.vs[v["root"]]["gun_t"] = now   # v58e: a brain gunner fires from this vehicle
                    s["mask_cnt"] = 0   # v59z79
                    self.ctx.__dict__.setdefault("rocket_watch", {})[i] = dict(t=time.time(), tgt=(e[0], ty, e[1]), el=el_t, raw=el_gun, d=dd, root=e[3], eye=1.0, launch_y=by_ + 1.0,
                                                                               g=rocket_g(self.ctx) * gm_eff, v=vel, wname=w["name"], pose=None, bx=bx, bz=bz, el_cmd=None, now=now, gm=gm)
                    self.ctx.log(f"ARTYFIRE bot{i} {v['name']} -> {e[2]} {e[3]} ({e[0]:.0f},{e[1]:.0f}) d {dd:.0f} m el {el_t:+.1f} (gun {el_gun:+.1f}) group {best[0]}")
        self.ctx.send(f"ctl {i} 0 {s['look']:.3f} {CTL_MS_V} {fire} {s['ly']:.3f}")
    def arty_mask(self, i, b, v, s, st, bx, by_, bz, yaw_t, el_t, now):
        """v57 (USER 2026-11-02 Cassino: a Priest at the Allied base fired into a building at spawn; s7t22 FACT: bot4's shells hit 22-26 m away
        on targets 250 m off, 46 shots): MASK CLEARANCE before a shot - a game ray along the launch direction (from ARTY_RAY0_M out of the gun
        to ARTY_MASK_M) must be clear for this battery spot / bearing / elevation (kept ARTY_MASK_KEEP_S); a hit, or a shell that stopped
        short (rounds.py impact < ARTY_SHORT_FRAC of the range and < ARTY_MASK_M), masks it and the driver moves the battery
        ARTY_SHIFT_M sideways-forward (doctrine: site the guns with crest / mask clearance) [D]. -> True when the shot may go."""
        mc = s.setdefault("mask", {}); key = (round(bx / 4), round(bz / 4), int((wrap(yaw_t) + 180.0) // 10), int(el_t // 3))
        ri = (self.ctx.__dict__.get("rocket_impact") or {}).get(i)
        if ri and ri[0] > s.get("mask_imp_t", 0.0):
            s["mask_imp_t"] = ri[0]
            if ri[1] < min(ARTY_MASK_M, ARTY_SHORT_FRAC * ri[2]):
                mc[s.get("last_mkey") or key] = (now + ARTY_MASK_SHORT_S - ARTY_MASK_KEEP_S, False); self.ctx.inc("crew_arty_short")   # the ray had called it clear: masked longer
                self._arty_shift(v, st, bx, bz, yaw_t, now, f"shell stopped {ri[1]:.0f} m out of {ri[2]:.0f}", s)
        job = s.get("mask_job")
        if job and (self.ctx.ray_ready(job["gm"]) or now - job["t"] > 0.6):
            h = self.ctx.ray_take(job["gm"]).get("m"); s["mask_job"] = None
            hit = h is not None and h[0] != 0 and h[1] < ARTY_MASK_M - ARTY_RAY0_M - 1.0
            mc[job["key"]] = (now, not hit)
            if hit: self.ctx.inc("crew_arty_masked"); self._arty_shift(v, st, bx, bz, job["yaw"], now, f"launch line blocked {h[1] + ARTY_RAY0_M:.0f} m out", s)
        cl = mc.get(key)
        if (cl is None or now - cl[0] > ARTY_MASK_KEEP_S) and s.get("mask_job") is None:
            gx, gy, gz = b["gpos"] if b.get("gpos") else (bx, by_ + 1.5, bz)
            ce, se = math.cos(math.radians(el_t)), math.sin(math.radians(el_t)); dx, dy, dz = ce * math.sin(math.radians(yaw_t)), se, ce * math.cos(math.radians(yaw_t))
            o = (gx + dx * ARTY_RAY0_M, gy + dy * ARTY_RAY0_M, gz + dz * ARTY_RAY0_M); L = ARTY_MASK_M - ARTY_RAY0_M
            s["mask_job"] = dict(gm=self.ctx.ray_submit({"m": (i, o, (dx * L, dy * L, dz * L))}), t=now, key=key, yaw=yaw_t); self.ctx.inc("crew_arty_maskray")
        ok = cl is not None and cl[1] and now - cl[0] <= ARTY_MASK_KEEP_S
        if ok: s["last_mkey"] = key
        return ok
    def _arty_shift(self, v, st, bx, bz, yaw_t, now, why, s=None):
        if s is not None:   # v59z79: the bearing is masked (arty_gunner skips its targets); the battery stays until ARTY_MASK_SHIFT_N masks without a shot
            s["mask_cnt"] = s.get("mask_cnt", 0) + 1
            if s["mask_cnt"] < ARTY_MASK_SHIFT_N:
                self.ctx.inc("crew_arty_mask_stay")
                if self.n_log < 600: self.n_log += 1; self.ctx.log(f"VMASK {v['name']} at ({bx:.0f},{bz:.0f}) bearing {yaw_t:.0f}: {why} -> that bearing is skipped, the battery stays (mask {s['mask_cnt']} of {ARTY_MASK_SHIFT_N} without a shot)")
                return
            s["mask_cnt"] = 0
        n = st["mask_n"] = st.get("mask_n", 0) + 1; g = None
        for k in range(6):   # alternate sides, a little further each time; open ground on the vehicle map
            a = math.radians(yaw_t + (60.0 if (n + k) % 2 else -60.0)); r = ARTY_SHIFT_M + 10.0 * (k // 2)
            q = (bx + math.sin(a) * r, bz + math.cos(a) * r)
            if self.vn is None or (self.vn.open_soft(self.vn.k(*q)) and self.vn.line_wide((bx, bz), q)): g = q; break   # v59z79: + a straight drive there (the s8t148 shift cost a 400 m detour)
        if g is None:
            self.ctx.inc("crew_arty_shift_none")
            if self.n_log < 600: self.n_log += 1; self.ctx.log(f"VMASK {v['name']} at ({bx:.0f},{bz:.0f}) bearing {yaw_t:.0f}: {why} -> no spot within a straight drive, the battery stays")
            return
        st.setdefault("masked_pts", []).append((bx, bz)); st["bat"] = g; st["bat_shifted"] = g; st["bat_t"] = now; st["goal"] = None
        if st.pop("bat_noway", None) is not None: st["noway_shift_t"] = now; self.ctx.inc("crew_arty_noway_shift")   # review s8t340 (ARTY_NOWAY): the shift is not undone by the kept no-way battery
        if st.get("arty_stand") is not None: st["arty_stand"][0], st["arty_stand"][1] = g   # the stand moves with its battery
        st["path"] = None; st["job"] = None
        if self.n_log < 600: self.n_log += 1; self.ctx.log(f"VMASK {v['name']} at ({bx:.0f},{bz:.0f}) bearing {yaw_t:.0f}: {why} -> battery moves to ({g[0]:.0f},{g[1]:.0f})")
    def passenger(self, i, b, v, s, now):
        st = self.vs.get(v["root"]) or {}; drv = self.driver_of(v); frac = self.veh.frac(v)
        self.ctx.send(f"ctl {i} 0 0 {CTL_MS_V} 0 0")
        afl_ = self.veh_deep(v) if PAX_FIRE_ON else self.veh_wet(v)   # s8t332: men step out in wading depth (an LVT4 grounded in the surf), never in deeper water
        if st.get("mode") == "unload" and v["speed"] < 2.0 and not afl_: return self.request_exit(i, "drop point", now)   # v59z135: a jeep in the water - out on land; v59z230: any vehicle afloat (an LVT4)
        je_ = self.jeep_eject(v["root"], now)   # v59z133; v59z133b: under fire = out at any speed (no braking first); v59z135: not in the water
        if je_ and (v["speed"] < JEEP_EJECT_V or je_[1].startswith("under fire")) and not self.veh_wet(v): return self.request_exit(i, "jeep dismount: " + je_[1], now)
        if frac is not None and frac <= 0.25: return self.request_exit(i, f"vehicle health {frac:.2f}", now)
        so_ = getattr(self, "solo", None)   # s8t333 (rule at soloswap MORT_ON): a passenger of a standing APC to its empty mortar seat (number key)
        if MORT_ON and so_ is not None:
            if i in so_.jobs: so_.step(i, b, now); return
            if self._drv_taken(v) and now - s["t0"] > 1.0 and not afl_ and so_.pax_to_gun(i, b, v, now): so_.step(i, b, now); return   # s8t423 PAXGUN
            if self.role(v) == "apc" and self._drv_taken(v) and st.get("mode") in (None, "support") and now - s["t0"] > 3.0 and not afl_ and so_.pax_to_mortar(i, b, v, self.team(i), now):
                so_.step(i, b, now); return
        if PAX_FIRE_ON:   # s8t332: the player drives -> not 'no driver' (driver_of skips him); never out into deep water
            if not self._drv_taken(v) and now - s["t0"] > NODRV_PAS_S and v["speed"] < 0.5:   # review s8t332: afloat after NODRV_AFLOAT_S (nothing else frees them there)
                s["nodrv"] = s.get("nodrv") or now
                if not afl_: return self.request_exit(i, "no driver", now)
                if now - s["nodrv"] > NODRV_AFLOAT_S: self.ctx.inc("crew_pax_nodrv_afloat"); return self.request_exit(i, f"no driver (afloat {NODRV_AFLOAT_S:.0f} s)", now)
            else: s["nodrv"] = None
            if self.role(v) == "apc": self._hull_dmg(v, now)   # review s8t332: every tick, so damage taken while the player drives is not stamped 'now' at the next stop
        elif drv is None and now - s["t0"] > NODRV_PAS_S and v["speed"] < 0.5: return self.request_exit(i, "no driver", now)   # s8t51: 6 s (was 20)
        if PAX_FIRE_ON and self.role(v) == "apc" and st.get("mode") not in ("load", "return"):   # s8t332 (PAX_FIRE_ON): a stopped APC under fire - out, whoever drives (not while it loads / goes back for men)
            if v["speed"] < PAX_STILL_V and not afl_:
                s["slow"] = s.get("slow") or now
                if now - s["slow"] >= PAX_STILL_S:
                    uf_ = self.pax_under_fire(v, now)
                    if uf_: self.ctx.inc("crew_pax_fire_exit"); self.__dict__.setdefault("bailed", {})[(i, v["root"])] = now; return self.request_exit(i, "under fire: " + uf_, now, root=v["root"])
            else: s["slow"] = None
        if v["speed"] < 0.5:   # [D] a stopped jeep / APC inside (or near) a point we do not own: get out and take it on foot
            s["still"] = s.get("still") or now
            own = self.cps.owner if self.cps is not None else {}
            near = [n for n, c in self.cp_list().items() if own.get(n) != self.team(i) and math.hypot(c[0] - v["x"], c[1] - v["z"]) < max(60.0, c[2])]
            if near and now - s["still"] > (JEEP_STILL_S if self.role(v) == "jeep" else 6.0) and not afl_: return self.request_exit(i, f"stopped at {near[0]}", now)   # s8t50: jeeps 1.5 s; v59z230: not afloat
        else: s["still"] = None
        if b.get("gun") is not None and getattr(self, "gunner", None) is not None:   # v59z230: a passenger seat with personal-weapon fields fires from the vehicle (the gunner module ran it before)
            try: self.gunner.step(i, b, now); self.ctx.inc("crew_pax_fire_ticks")
            except Exception: self.ctx.inc("crew_pax_fire_exc")
