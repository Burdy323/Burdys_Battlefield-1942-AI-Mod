"""v59 NAVAL - brain-driven ships (step 8, USER 2026-11-03: "make sure they do not ground themselves ... Battleships are the heavy offensive
ships, Aircraft carriers are the HQ of naval units, and cruisers [= destroyers, user confirmed] defend/screen both. Both sides should under all
circumstances try and keep their aircraft carriers alive"; ship decks walkable like buildings; bots reach every seat - driver, guns, AA).
FACTS used:
  - Maps/<key>/naval.json + deck_<tpl>.bin + sea.bin (tools/navalgen.py, every map): water level, sea depth (water - terrain), hull extent /
    keel_y per ship template (ship-local, lowest hull point), SHIP-LOCAL seat entries per seat PCO, deck graph (building-nav rules), soldier
    spawn points on the ship.
  - vehcal_<mod>.json (s8t1 calibration, DLL v103k CAL): Fletcher top 16.2 m/s, full-rudder circle radius 119 m (7.0 deg/s at 14.5 m/s), the rudder
    bites only after ~3 s, S stops it 15.7 -> 0.8 m/s in ~12 s; Enterprise 9.3 m/s, ~5 s before it moves, turn 1.0-1.6 deg/s (radius 330-490 m);
    a ship turns only while moving; releasing W coasts down (16.2 -> 11.7 m/s in 6 s). Float height live = the V row's root y (Fletcher water + 0.3,
    Enterprise water - 0.78) -> keel depth = water - (root y + keel_y).
  - Controls (REFERENCE 3.1 + vehphys): ships steer on slot 0 (rudder c_PIYaw) and throttle on slot 3 (c_PIThrottle) like land vehicles ->
    crew.ctl_drive. The slot-0 sign is LEARNED (SCAL lines, crew.cal key 'steer+'; prior +1 = every land vehicle's learned forward sign [V
    learned_calib.json]) with a ship-sized rule: |steer| >= 0.8 held >= SCAL_HOLD_S, speed > 3 m/s, |rate| > 0.4 deg/s.
DESIGN [D] (WWII carrier task-force practice as rules): the carrier (HQ, keep alive) holds its station near its spawn and runs from any known
enemy surface ship inside DANGER_M, away from the threat and behind its screen; destroyers take a screen station SCREEN_M from their carrier toward
the threat axis (nearest known enemy ship, else the enemy carrier's spawn) and close to ENGAGE_M of a known enemy ship inside ATTACK_M of the
screen point, then turn broadside (both turrets bear); battleships (heavy offence) close to ENGAGE_M of the nearest known enemy ship, else
stand off BOMBARD_M from the nearest enemy-held control point. Every ship: never toward water shallower than its keel + DEPTH_MARGIN_M (probe fan
over headings), routes around land on a coarse sea grid (A*), slows to stop at its goal. Driver-seat guns (destroyer / battleship turrets) use the
tank turret code (crew.turret) unchanged.
Not yet: landing-craft ferry, crew repair rotation, submarines, planes (next stages)."""
import json, math, os, struct, zlib, heapq, time, sys, traceback, collections
from .core import occupied   # s8t347 (DLL v105s pcrew)
from .core import person_row   # s8t347
from . import switches as _sw
from . import vehicles as _vh498   # s8t498 HULLHDSEA
# v59b FIX (s8t2 FACT: the brain stopped after its 'LEARNED start' line - 'from brainlib.crew import Crew' -> this module's 'import numpy' raised:
# the PC's Python has no numpy [V brainlib/mapauto.py note, site-packages: pip only]; numpy 2.5.4 for cp314 lives in BF42AI/pylib (installed by the
# map builder) - the brain never had pylib on its path). pylib is APPENDED (never shadows the standard library); no numpy -> np None, ships stay
# with the game's own AI and the brain runs on.
try:
    import numpy as np
except ImportError:
    _pl = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pylib")
    if os.path.isdir(_pl) and _pl not in sys.path: sys.path.append(_pl)
    try: import numpy as np
    except ImportError: np = None
try:   # v59h2: deck paths by scipy's C Dijkstra (scipy 1.18.1 cp314 in BF42AI/pylib [V folder listing]); missing -> the Python A* below
    from scipy.sparse import csr_matrix as _csr
    from scipy.sparse.csgraph import dijkstra as _dijkstra
except Exception: _csr = _dijkstra = None

def wrap(a): return (a + 180.0) % 360.0 - 180.0
def hd_of(dx, dz): return math.degrees(math.atan2(dx, dz))
def seg_closest(px, pz, ax, az, bx, bz):
    """v59z63: closest point to (px, pz) on the segment a-b"""
    dx, dz = bx - ax, bz - az; L2 = dx * dx + dz * dz
    u = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / L2))
    return ax + dx * u, az + dz * u
def seg_seg(a, b):
    """v59z63: least distance between segments a = (ax, az, bx, bz) and b (2D; they never cross for two hulls apart)"""
    def _o(p, q, r): return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    A, B, C, D = (a[0], a[1]), (a[2], a[3]), (b[0], b[1]), (b[2], b[3])
    if _o(A, B, C) * _o(A, B, D) < 0 and _o(C, D, A) * _o(C, D, B) < 0: return 0.0   # crossing keel lines
    best = 1e18
    for (px, pz), s in (((a[0], a[1]), b), ((a[2], a[3]), b), ((b[0], b[1]), a), ((b[2], b[3]), a)):
        qx, qz = seg_closest(px, pz, s[0], s[1], s[2], s[3]); best = min(best, math.hypot(px - qx, pz - qz))
    return best

HOLD_CTL_S = 0.3   # [D] s8t54: zero-input hold resend period for seated craft bots (hold 400 ms)
SHIP_ROLE = {"VTCarrier": "carrier", "VTDestroyer": "destroyer", "VTBattleship": "battleship"}
SHIP_ASTERN_S = 15.0      # [D] v59z31: astern time before a big turn with shallows ahead
ASTERN_CD_S, ASTERN_MAX_V = 20.0, 4.0   # [D] v59z63: no new astern turn for this long after one; astern speed cap (m/s)
ASW_SEE_M, ASW_SONAR_M, ASW_GUARD_M, ASW_SELF_M, ASW_LEAD_S, ASW_OVERRUN_M, ASW_DROP_M = 900.0, 300.0, 1500.0, 1000.0, 20.0, 60.0, 25.0   # [D] v59z62h destroyer ASW
DEPTH_MARGIN_M = 3.0      # [D] water kept under the keel
PROBE_STEP_M = 12.0       # [D] probe point spacing along a candidate heading
FAN_DEG = (0, 10, -10, 20, -20, 35, -35, 50, -50, 70, -70, 90, -90, 120, -120)   # [D] candidate headings around the wanted one
GRID_M = 16.0             # [D] coarse sea grid for routes
REPLAN_S = 10.0           # [D]
STEER_FULL_DEG = 30.0     # [D] heading error for full rudder
LEAD_S = 4.0              # [D] rudder lead: heading rate x this is taken off the error (the rudder bites after ~3 s [V CAL])
STOP_M = 60.0             # [D] goal reached
SLOW_M = 300.0            # [D] full speed beyond this, then down to 3 m/s
SCAL_HOLD_S = 5.0         # [D] steer held this long before its heading rate counts for the sign
SCREEN_M = 350.0          # [D] destroyer screen distance ahead of its carrier toward the threat
ATTACK_M = 900.0          # [D] a known enemy ship this close to the screen point -> the destroyer attacks
ENGAGE_M = 420.0          # [D] stand-off from an enemy ship (inside the 500 m view of Midway [V map.json]; guns 160 m/s [V data])
DANGER_M = 1100.0         # [D] carrier runs from known enemy surface ships closer than this
RUN_M = 600.0             # [D] carrier run distance
CLEAR_HYST_M = 400.0      # [D] the carrier stays at its run point until the threat is DANGER_M + this away
BOMBARD_M = 450.0         # [D] battleship stand-off from an enemy control point
# v59z110 OFF AGAIN (USER 2026-11-15: 'I didnt notice the destroyers shelling the shore'. FACTS [V log, the round on v59z109]: all four
# destroyers left for 'bombard openbase4' in the first 35 s, met at sea ('engage' / 'hunt sub'), both Fletchers were gone by 22:35:41 and the
# Hatsuzuki2 by 22:36:48 - with them their teams' ship spawns and landing craft; crew_shore_shots 0. And [V three rounds] the shore fire itself
# never fired, also from the home stations: crew_shore_shots 0 with crew_shore_friend_skip 55862 / 94538 / 43285. The shore fire has to work
# before a destroyer is sent closer - SHOREDIAG (crew.py) counts why it does not.
DESTROYER_BOMBARD = False
# s8t361 DSTATION (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39:07 CMD 't1 ATTACKER posture for the round: bleeding with 0 points vs 5';
# 21:39:23 SHIP 'Hatsuzuki destroyer t1 pos (1119,377) ... hold for the landing craft (6 loading)'; 21:39:28 SHIPMODE 'Hatsuzuki (destroyer) team 1: screen carrier
# (moved clear of Shokaku) -> goal (538,1412)'; 21:40:04 SHIPHOLD 'bot3 on Hatsuzuki: nothing free to board ... entry unreachable 1']: the Japanese (the attacker,
# no point on land) lost their best boat base - the destroyer's start station is ~390 m off The_Beach; the findings (round 1, held near (1010,407)): boat transits
# 9-29 s; round 2 (screening ~1 km away) Shokaku -> The_Beach transits 94-111 s; no US ship on the map, so the screen guarded nothing. The screen station
# itself (v59 design) is kept for a known enemy ship / sub. RULE [D] (switch dstation): a destroyer that carries soldier spawn points (not only its driver's)
# or landing-craft spawners (naval.json) for a team that started with fewer points than the enemy (commander.started_behind) or holds no point now, while
# no enemy ship and no enemy sub is KNOWN to the team, keeps its start station (first seen this life) when that lies within DSTATION_MAX_M of the target
# beach, else closes to DSTATION_OFF_M off it (on the line beach -> start station) [review: (b) / (c) / (d) below replace the start station, this
# offset and the gun fallbacks]; the target point = the commander's main effort, else the attack task
# of most squad members, else the nearest point to take, kept DSTATION_KEEP_S; the beach = the shore cell nearest that point (+ DSTATION_BOAT_W x its
# distance from the start station, ferry.pick_beach's near-side rule); a station in the field of a MANNED enemy coastal gun (shore_guns w GUN_HOT_W, gun_sees)
# moves to the ring DSTATION_MIN_M .. max(DSTATION_MAX_M, start-station distance) round the beach clear of them (gun_station), else back to the start
# station when that is less exposed. The 'hold for the landing craft' rule comes first as before; screen / engage / ASW unchanged with a known enemy ship /
# sub. SHIPMODE names the rule ('landing station: ...', capped DSTATION_LOG_N per round).
# s8t361 review DSTATION (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39:24 'GUNUSE bot20 in gun 1 after 17 s'; 21:39:28 SHIPGUNS
# 'team 1: 6 hostile coastal guns (1117,747) ... MANNED, (1346,765) ... MANNED, ...'; 21:39:29 SHIP 'Hatsuzuki ... pos (1119,377) ... hp 280.816' (300.0 at
# 21:39:26); 21:39:43 'GUNNER bot5 target ('v', '0x1BF300F8') SEEN 511 m']; review offline checks with the real Wake sea.bin / naval.json: the first rule kept
# (1119,377) 'open to manned coastal guns' (exposure 3) when no ring spot 300-400 m off the beach was clear - the nearest gun-clear safe water was ~620 m off;
# 'closes to 350 m' on the straight line beach -> start station put the goal on the atoll / in the shallows (snapped back next to the start); the beach was
# taken from every shore cell (lagoon / far side); an enemy fleet on the map but not yet seen (Midway, Guadalcanal) let the destroyer leave its carrier (the
# v59z110 failure above); the start station was never reset between rounds. RULES [D] (switch dstation, as before): (a) no landing station while the map
# has an enemy surface ship / sub (naval.json ships_on_map, any mode, or alive in the vehicle list with an enemy team) -> the old screen (SHIPSTATION line);
# (b) the start station = the map's spawn of its template within DSTATION_HOME_M, else its position at rest, kept per round, dropped when the ship is gone;
# (c) the beach = the cheapest shore cell (as before) that has a station: the start station within DSTATION_MAX_M of it with open water between (no land on
# the straight line, sea.bin), else the point of the ship's OWN safe water (safe_grid cells joined to the ship's) on rings DSTATION_MIN_M..DSTATION_MAX_M
# (DSTATION_RING_M apart) round it with open water to it, nearest the start station; DSTATION_BEACH_N candidates (DSTATION_BEACH_SEP_M apart), none ->
# the start station; (d) coastal guns: a gun counts as manned while an enemy sits in it and DSTATION_GUN_KEEP_S after (the station no longer flips each time
# gunuse mans / leaves it), every gun while the ship lost health within SHIP_HIT_S; a station one of them can fire on moves to the spot clear of them on
# rings from DSTATION_MIN_M out to their reach + DSTATION_WIDE_PAD_M (DSTATION_WIDE_MAX_M at most) nearest the beach (the start station when it is clear and
# nearer), least weight of ALL coastal guns, then nearest the ship; no clear spot -> no landing station (the old screen, which has its own gun rule).
DSTATION_ON = _sw.flag("dstation", True)
DSTATION_OFF_M, DSTATION_MIN_M, DSTATION_MAX_M, DSTATION_KEEP_S, DSTATION_BOAT_W, DSTATION_LOG_N = 350.0, 300.0, 400.0, 120.0, 0.3, 40   # (DSTATION_OFF_M unused since the review: ring station)
DSTATION_RING_M, DSTATION_BEACH_N, DSTATION_BEACH_SEP_M, DSTATION_BEACH_SCAN = 50.0, 12, 50.0, 4000   # [D] s8t361 review (c)
DSTATION_HOME_M, DSTATION_REST_V = 150.0, 1.5   # [D] s8t361 review (b): map spawn match radius / 'at rest' speed (m/s)
DSTATION_GUN_KEEP_S, DSTATION_WIDE_PAD_M, DSTATION_WIDE_MAX_M = 120.0, 200.0, 2000.0   # [D] s8t361 review (d)
DRIFT_ON, DRIFT_DEG, DRIFT_BAND_M, DRIFT_CHECK_S, DRIFT_MIN_M = True, 25.0, 120.0, 25.0, 40.0   # [D] v59z109 a bombarding ship stays under way (naval.bombard)
# s8t368 FSSTATION (USER 2026-12-08 Wake quick test: 'Destroyers / battleships / cruisers ... should support the landings from their teammates with their
# guns. They should only retreat when they're about to be sunk / are at risk of being flanked / attacked from an enemy ship'). FACTS [V bf42brain.log
# 01:29:10-01:31:37 14 CREWFIRE from the Hatsuzuki at its start (1119,377) / (902,442), 400-460 m, 6 hits, the M3A1 killed; 01:30:03 SHIPMODE 'landing
# station: closes to 400 m off the ALLIES_north_village beach (main effort)' -> an 8-leg route round the atoll, the nearest point 742-769 m away, MAPVIEW
# 500 m, 0 shots for 4.5 min; 01:35:11-01:35:23 'hold for the landing craft (1 loading)' ~345 m from the coastal gun bot56 had manned at 01:34:55; 01:35:26
# 'clear of the coastal guns (under fire) 540 m off'; hp 300 -> 62.5 in 66 s, driver bailed at 14 %]; [V code]: dstation_target takes the boats' beachhead
# (cmd_main), dstation_ring only needs connected water (no sea-route length, no 'already in range'), the coastal-gun rings go out to the gun's reach + 200 m
# (no cap at the ship's own fire range), one hit counts every gun, the hold stops anywhere; bombard's gun_station goes out to BOMBARD_FAR_M 700 m.
# RULE [D] (switch fsstation) for every warship that shells the shore (destroyer DSTATION, battleship / destroyer bombard; no cruiser vtype exists - user:
# cruisers = destroyers): fire range R = FS_RANGE_F x min(map view distance, main gun reach); (a) KEEP: the ship keeps its station while its gun had a ground
# target within FS_KEEP_S (crew fs_note) or a known enemy ground target / enemy-held point lies within R; (b) else the station = a point of its own water
# within R of a point to take (rings DSTATION_MIN_M .. R - FS_STN_PAD_M), priced by SEA-ROUTE length (Dijkstra over the safe grid): the main effort /
# squads' attack only when its route <= FS_ROUTE_MAX_M or <= FS_ROUTE_F x the straight line, else the nearest by route; a route through a manned gun's
# field loses to one that is not (FS_ROUTE_CHECK_N candidates); the boats keep the commander's beachhead (decoupled); (c) coastal guns: only MANNED ones
# (DSTATION_GUN_KEEP_S memory) move the station, to the clearest spot within R of the target (never beyond it, never back to the screen); (d) RETREAT
# only when about to sink (hp <= FS_RETREAT_HP_F of max, or hp above the burning line / its loss in the last FS_RATE_S < FS_SINK_S), flanked (2+ manned
# guns cover even the best in-range spot), or an enemy ship / sub is known (the old rules) - to the nearest water out of every manned gun's field, else
# its start station; kept FS_RETREAT_HOLD_S; (e) the 'hold for the landing craft' only within FS_HOLD_NEAR_M of its goal or start station and never
# inside a manned gun's field. Review: the hp trigger only while it lost hp within FS_RATE_S (no repairs by itself - no retreat for good); bombard's flank
# test also runs on the default stand-off when no ring spot beats it (ship_fs_flank_default). 0 = as before
FSSTATION_ON = _sw.flag("fsstation", True)
FS_KEEP_S, FS_RANGE_F, FS_STN_PAD_M, FS_ROUTE_MAX_M, FS_ROUTE_F, FS_ROUTE_CHECK_N, FS_ROUTE_STEP_M = 30.0, 0.9, 40.0, 700.0, 1.5, 3, 50.0   # [D]
FS_HOLD_NEAR_M, FS_KP_DRIFT_M, FS_DIST_KEEP_S, FS_RETREAT_MAX_M, FS_LOG_N = 80.0, 150.0, 20.0, 800.0, 30   # [D]
# s8t368 part 2 FSFLANK (USER 2026-12-08 "Do the 3 Not Done fixes as well": retreat only when "at risk from being flanked"). FACT [V code]: the s8t368 flank
# test counted manned guns covering the best spot, never where the fire comes from (no shooter id per hit). RULE [D] (switch fsflank): while the ship
# loses hp (a drop in its last FS_RATE_S), the shooters that can be on it - manned (or recently manned) hostile coastal guns that see it and known
# crewed enemy land vehicles within R whose weapons can hurt it (crew.armed_at) - are taken by bearing from the ship; 2+ of them more than FS_FLANK_DEG
# apart = flanked -> the s8t368 retreat (ship_fs_flankbrg). 0 = as before (cover count only)
FSFLANK_ON = _sw.flag("fsflank", True)
FS_FLANK_DEG = 90.0   # [D] the user's "flanked": fire from two sides
# s8t368 part 2 FSDRIFT (same USER message). FACT [V code]: bombard() keeps a battleship under way along its stand-off (v59z109 DRIFT: spoils the coastal
# guns' aim), a destroyer on its s8t368 fire-support station sat still. RULE [D] (switch fsdrift): a destroyer at its fire-support station (within
# FS_HOLD_NEAR_M) with a point to shell (anchor) drifts DRIFT_DEG along the arc round it at its own distance (kept rmin..rmax, i.e. inside its fire
# range), turning back when it made no way in DRIFT_CHECK_S (the bombard rule); never onto a spot a manned gun sees when its station is clear; the
# landing-craft hold still applies near the undrifted station point (st fs_base) (ship_fs_drift). 0 = as before (sits still)
FSDRIFT_ON = _sw.flag("fsdrift", True)
FS_RETREAT_HP_F, FS_RETREAT_HYST, FS_BURN_F, FS_RATE_S, FS_SINK_S, FS_RETREAT_HOLD_S = 0.35, 0.15, 0.17, 30.0, 45.0, 60.0   # [D] burning starts at 17 % [V SEATEXIT]
# s8t369 FSCOMMIT (USER 2026-12-08 Wake test 13:34: warships support the landings from within range, retreat only when about to sink / flanked /
# threatened by an enemy ship). FACTS [V bf42brain.log SHIPFS 13:37:33-13:55:08]: the Hatsuzuki re-picked its fire-support station 12 times (every
# DSTATION_KEEP_S): north_village 1850 m by sea, north_base 1858 m, The_Beach, southbase ... while stations off The_Beach / southbase were 264-272 m away
# (13:37:33) - the '<= FS_ROUTE_F x straight' clause passed the 1850 m trip, it never arrived, 5 main-gun shots all round; [V code] fs_station re-picks
# from scratch every DSTATION_KEEP_S and fs_dstation drops the station whenever a target is in range. RULE [D] (switch fscommit): a picked station is
# kept until reached (within FS_HOLD_NEAR_M of it or of its goal) plus FS_DWELL_S, or until FS_STALL_S pass with no FS_PROG_M of sea-route progress
# (that point is then passed over FS_FAIL_S), or its point is no longer one to take; a station within range of known targets / an enemy-held point
# ranks first, then the main effort, then the sea route; no station farther than FS_ROUTE_CAP_M by sea counts as acceptable (the 1.5 x clause
# included); after the dwell another station replaces the old one only when it is worth more than its extra sea route (FS_PRIO_M for the main
# effort, FS_TGT_M for targets). 0 = as before
FSCOMMIT_ON = _sw.flag("fscommit", True)
FS_ROUTE_CAP_M, FS_DWELL_S, FS_STALL_S, FS_PROG_S, FS_PROG_M, FS_FAIL_S, FS_PRIO_M, FS_TGT_M, FS_COMMIT_LOG_N = 900.0, 120.0, 120.0, 10.0, 50.0, 300.0, 400.0, 400.0, 30   # [D]
# s8t369 FSDRIFTARC (same USER test). FACTS [V bf42brain.log SHIPMODE 13:35:22-13:36:48]: fsdrift carried the Hatsuzuki west along the arc round its
# target, goals (960,432) -> (834,545) -> (671,605) - fs_drift steps DRIFT_DEG on from wherever the ship is, so it walks round the target for good and
# the kept spot follows the ship. RULE [D] (switch fsdriftarc): the drift swings between the two points FS_DRIFT_ARC_DEG either side of the station's
# bearing from the target at the station's own distance (never farther from the target than the station), the other point once within
# FS_DRIFT_REACH_M of one or after DRIFT_CHECK_S without DRIFT_MIN_M of way; a point not in the ship's safe water / too near the map edge is not
# used. 0 = as before (fsdrift's open arc)
FSDRIFTARC_ON = _sw.flag("fsdriftarc", True)
KPBACK_ON, KPBACK_S = _sw.flag("kpback", True), 120.0   # s8t506 (rule in fs_dstation)
FS_DRIFT_ARC_DEG, FS_DRIFT_REACH_M = 15.0, 80.0   # [D] (FS_DRIFT_REACH_M > STOP_M: it swings before it stops)
# s8t369 SHIPARC (same USER test). FACTS [V bf42brain.log SHIP bot0 13:42:30-13:45:04]: the Hatsuzuki ran east along the map edge at z 11-12 with
# 'route | arc guard -1.0->+0.0' (171 of its 317 SHIP lines, 105 'back off ground'): arc_safe_s held the rudder the whole 45 s - a 270-360 deg circle
# that ends off the map (depth -99) - so every turn failed and only 'straight' passed; [V code] arc_guard tried only (steer, 0, +1, -1); depth() used
# int(x / cell), so -cell < x < 0 read as cell 0. RULE [D] (switch shiparc): the predicted track turns only until the wanted heading change is made
# (the far way round for the opposite rudder), then rudder 0; half and quarter rudder the wanted way are tried before straight; when the guard has
# held a wanted turn straight for ARC_ZERO_S the way is taken off (brake) so the turn passes at low speed (SHIPLONGTURN line, ship_arc_zero);
# depth() floors the cell index (off the map = -99). 0 = as before
SHIPARC_ON = _sw.flag("shiparc", True)
ARC_ZERO_S, ARC_LOG_N = 20.0, 20   # [D]
# s8t369 SHIPEDGE (same USER test). FACTS [V bf42brain.log SHIP bot0 13:42:30-13:45:04 pos (1483..1814, 11-12) 'route 4-5']: the sea route to the
# north_base station ran along the map edge; [V code] naval.route / safe_grid know no map edge. RULE [D] (switch shipedge): sea routes
# (naval.route, every ship) pay EDGE_COST_F per cell within SHIP_EDGE_M of the map edge - they keep off it where the sea allows; fire-support
# stations, gun-clear spots and drift points lie at least SHIP_EDGE_M inside the map (EDGE_M before). 0 = as before
SHIPEDGE_ON = _sw.flag("shipedge", True)
SHIP_EDGE_M, EDGE_COST_F = 150.0, 4.0   # [D]
REL_BLEED_PM, REL_MARGIN, REL_OFF_S, REL_KEEP_GUNS = 15.0, 0.25, 60.0, 1   # [D] v59z55b ship post release: bleed per minute / ticket-share margin / hold-off / gunners kept per ship
EDGE_M = 120.0            # [D] goals kept this far inside the map square
LOG_S = 3.0
RCHECK_S = 60.0           # [D] longest rudder check
CARRIER_AA_BASE = 2        # USER 2026-11-03: driver + 2 AA baseline
CARRIER_AA_HEAVY = 4       # USER: 4 AA under heavier threat
CARRIER_AIR_M = 800.0      # [D] known enemy plane this close = heavier threat
CARRIER_HP_HEAVY = 0.75    # [D] carrier health below this = heavier threat
CARRIER_HEAVY_HOLD_S = 60.0   # [D] stays 'heavier' this long after the last trigger
CRAFT_VT = {"VTFighter": "plane", "VTDiveBomber": "plane", "VTBomber": "plane", "VTLevelBomber": "plane", "VTLcvp": "lcvp"}   # v59e: boarded from a ship deck
AVOID_R, AVOID_T, AVOID_M = 600.0, 25.0, 40.0   # [D] v59z16: other ships checked within this / look-ahead s / clearance between hull ends
CONTACT_BOW_DEG, CONTACT_BACK_S, CONTACT_CD_S = 60.0, 8.0, 10.0   # [D] v59z70: at rest with another hull this close to the bow line -> 8 s astern, the next one 10 s later at the earliest
CONTACT_M = 30.0          # [D] v59z63: hull gap (keel lines minus half beams) under which a ship stops and turns away from another ship ahead or abeam
LCVP_WAIT_S = 30.0         # [D] v59e: (unused since v59z48 - the first man in drives)
STERN_GAP_M = 1.0   # [D] v59z51 driver_stern: the driver uses this far astern of the stern-most driver entry
LCVP_FREE_WAIT_S, LCVP_HOLD_MAX_S, SPAWN_COMING_S = 15.0, 40.0, 20.0   # [D] v59z48: the driver waits this long for free men on deck; never longer than this from the first man in; a spawn job for the boat counts as coming this long
SHORE_COMING_S, SHORE_HOLD_MAX_S = 45.0, 60.0   # [D] v59z190: a shore-craft walker counts as coming this long after it set off; a shore boat holds at most this long
# v59z196 (sim s8t288 Anzio: the harbour Lcvp taken by crew.shore_craft's time rule - 'boat 90 s vs dry walk 100 s' - held 'BOATHOLD ... boarding 1'
# 49 s for a third man walking 154 m, so the ride came later than the walk): a shore boat with a man aboard who chose it for its time (ferry.want_cp
# timed) holds at most TIMED_HOLD_S [D]
TIMED_HOLD_S = 15.0
SWS_HOLD_ON = _sw.flag("swimside", True)   # s8t328 (switch swimside, as crew.SWS_ON): the timed go waits for boarders swimming round the hull / in the water at it
SWS_AT_HULL_M = 12.0   # [D] s8t328: swimmers hold 3.5-4.1 m off a moored Lcvp's side [V replay 12-02 02:00], the ends are ~7.5 m from its centre
LCVP_EXIT_DEPTH_M = 2.5    # [D] v59e: brain passengers leave a landing craft stopped in water this shallow (or grounded)
LCVP_EXIT_STILL_S = 2.0    # [D] ... stopped (< 1.5 m/s) this long
LCVP_STRAND_S = 40.0       # [D] ... or stopped this long anywhere off its ship (driverless / stuck)
SPAWN_FIX_OFFGRAPH_S = 3.0  # [D] v59q: an 'off the deck graph' (not in the water) spawn fix only this soon after the spawn
DECK_SPAWN_S, DECK_PT_M, DECK_MOVE_HOLD_S, WET_ROUTE_DECK_M = 2.0, 2.0, 20.0, 8.0   # [D] v59z162 deck_spawn: fresh-spawn window, at a group point, a move holds a seat, water on the way
DECK_GONE_FREE_M = 20.0    # [D] v59z166 deck_spawn: a spawn over water with no live vehicle this close = its craft has left (Lcvp ~11 m long)
# v59z198 (FH Omaha Charlie co-op 2026-11-28, facts at craft_tick 'SEA-SPAWN CREWS' / deck_spawn 'WADING SPAWNS'): a landing craft on no ship whose
# crew spawned into its seats holds SEA_HOLD_S after the first man sat while nobody else is coming (spawn jobs), SEA_HOLD_MAX_S at most [D: the
# round-start crews of all three boats were seated within 3.5 s - replay t 25.5-29.0]; a 'craft gone' deck spawn needs water deeper than
# DECK_WADE_M (the infantry search map's own waterDepth 1.5, AIpathFinding.con) - shallower, the man wades ashore
SEA_HOLD_S, SEA_HOLD_MAX_S = 6.0, 25.0
# v59z201 BEACHED SPAWNS GET OUT AT ONCE (USER 2026-11-28 Omaha quick test: 'the bots arent bailing out of the landing crafts fast enough causing the allies
# attack to stall and not cap the beach'; then 'When bots spawn on an already beached landing craft they shouldn't move it, they should instead just
# instantly get out and go'). FACTS [V bf42brain.log 16:38-16:43 + replay_20261128-163801, scratchpad rep_seat.py / rep_hull.py]: 216 Allied stays in
# landing craft - spawned at sea median 23.7 s inside (max 77 s), spawned on the beach median 2.8 s (34 over 10 s); after leaving the seat on the
# beach a man needed a median 8.0 s (75 % 20 s) to get 9 m clear of the craft, 52 of 219 were not clear within 60 s. Causes: (1) the craft ground
# where sea.bin reads ~5 m ('BEACHED at depth 4.9-5.9 m, 28-33 m from the beach cell'), the 'stranded boat' rule wants < 1.3 m, so a man spawned
# into the driver seat of a beached craft started a normal trip (transit to the approach point at sea and back) after the BOATHOLD wait; (2) a
# craft with nobody in the driver seat had its passengers sit (Lcvp_Omaha_2 at its sea spawn: 'trip 22 START ... after 44 s loading', bot56 a
# passenger 43 s) or stand up in the closed hull - the stranded takeover ('use i root driver') failed 3 tries for bot26 at 16:40:05-10.
# RULES [D]: a craft on no ship, slower than BEACHED_V, in water under BEACHED_DEPTH_M with sea.bin land (depth <= 0.3) within BEACHED_LAND_M is
# BEACHED: whoever sits in its driver seat drops the ramp where it is (ferry ramp phase, no throttle - no trip) and gets out; its gunner and
# passengers get out at once (a ramp-down trip under way: when the ramp is down, <= 2.5 s); a craft with nobody driving (no player, no driver
# walking to it): the lowest bot passenger takes the driver seat by its seat key ('seat i 1', DLL v105h - no exit + enter) after PAX_WHEEL_BEACH_S
# on the beach / PAX_WHEEL_SEA_S at sea, PAX_WHEEL_TRIES tries PAX_WHEEL_EVERY_S apart - LCVPWHEEL lines
BEACHED_V, BEACHED_DEPTH_M, BEACHED_LAND_M = 1.5, 7.0, 60.0
# s8t343 MOORED IS NOT BEACHED (USER 2026-12-05 FH Battle of Stalingrad quick test, pic: 'all the allied soldiers are sitting idle in spawn despite the
# brain loading'). FACTS [V bf42brain.log 14:17-14:29]: 180 'WETHOLD bot.. t2 ... crosses 168-192 m of deep water' at the Soviet pier (566-610,385-407),
# board_start 0 all round, the 4 RiverboatTransport (VTLcvp, 5 seats) empty at their spawners (587-614,402) the whole round; [V sea.bin, scratchpad
# sea343.py] every spawn spot reads 4.3 m with sea.bin land 12 m off -> beached() (under BEACHED_DEPTH_M, land within BEACHED_LAND_M) for all four, so
# crew.shore_craft passed them over ('shore_craft_beached') and craft_tick would have put a driver out at once (LCVPBEACH); [V scratchpad moor343.py, every
# map's naval.json] of 29 landing-craft spawn spots on 5 maps only Stalingrad's 8 (co-op + conquest) are beached() - Omaha 17 m, Anzio 7.4-7.9 m,
# Mimoyecques 11-16 m, Iwo's LCT 45 m. RULE [D]: a craft within MOOR_M of a spawner that makes its template, in water at least MOOR_DEPTH_M deep there,
# lies at its own mooring - not beached (a craft on the bank beside its spawner reads shallower and stays beached). Review s8t343: MOOR_DEPTH_M = ferry
# GROUND_DEPTH + 1 (a launch shallower is a stranded ramp in ferry.drive) and above LCVP_EXIT_DEPTH_M (passengers leave a craft stopped shallower) - a
# mooring in 1.5-3 m would bring back the in / out loop; Stalingrad's spawn spots read 4.3 m
MOOR_FLOAT_ON = _sw.flag("moorfloat", True)   # switch moorfloat
MOOR_M, MOOR_DEPTH_M = 8.0, 3.0
GETIN_STAY_S = 30.0   # [D] v59z219: a man who boarded on the player's GET IN order is not sent out of the craft the player drives for this long
PAX_WHEEL_BEACH_S, PAX_WHEEL_SEA_S, PAX_WHEEL_EVERY_S, PAX_WHEEL_TRIES = 0.3, 2.0, 1.5, 3
# v59z202 RAMP MEMORY (USER 2026-11-28 17:00 Omaha test: 'Bots are still sitting idle in the landing crafts getting slaughtered by the MG's').
# FACTS [V replay_20261128-170008 'j' Lcvp_Ramp rotations, scratchpad rep_ramp2.py / rep_lcout.py / rep_seat.py + bf42brain.log 17:00-17:07]: the
# ramp of Lcvp_Omaha_3 went down at t 47.5 (the player beached it) and stayed down until that craft respawned at t 212 (every craft the same: one
# lowering per life); yet 4 LCVPBEACH ramp trips (10 / 11 / 14 / 18: 2.5 s ramp + unload each), LCVPWHEEL seat-key tries and 'stranded ... takes the
# driver seat to drop the ramp' takeovers ran on it - a man stalled 3 s at the ramp tip ('3.6 m to go') was put BACK into the driver seat; 47 stays
# begun on the beach: median 4.6 s, 17 over 10 s, max 72 s; 11 'LCEXIT ... still at the boat after 20 s'; men who left the seat with no exit walk
# stood in the hull with no plan (bot16 / bot57 17:01:47-53, killed there); 4 men spawned together at t 98.8 died on the ramp tip 5-7 s later.
# RULES [D]: a landing craft's ramp is DOWN once a ferry trip reached its unload or a man walked out past its bow, while the craft stays within
# RAMP_MEM_M of that spot; a resting craft (no ship, < BEACHED_V) with its ramp down -> everyone aboard (driver and gunner too) presses E at once and
# walks out (ferry exit walk) - no ramp trip, no seat key, no stranded takeover; a man on foot in its hull gets the exit walk after TRAP_RAMP_S
RAMP_MEM_M = 6.0
# v59z202 NEAR-SHORE CRAFT (same test, FACTS [V log 17:02:24-30 + replay]: Lcvp_Omaha_3 slid 18 m off the beach in 4 s with nobody in the driver
# seat [cause U]; bot10 then took it at (936,889) depth 6.7 m, 'BOATHOLD ... waited 4 s', 'trip 20 START ... transit: approach (968,840)' - 45 s of
# loops at sea with men aboard): a craft on no ship within NEAR_LAND_M of sea.bin land in water under NEAR_DEPTH_M leaves at once (no BOATHOLD
# wait) and its trip runs straight at the beach (ferry 'NEAR-SHORE RUN', no approach point)
NEAR_LAND_M, NEAR_DEPTH_M = 60.0, 12.0
# v59z249 PIER BOATS (s8t351, USER FH Stalingrad 14:30 test: 'Look at Near Empty' - 7 of 18 trips left with 0-1 man). FACTS [V bf42brain.log 14:30-14:36]:
# (1) a boarder whose seat had gun fields lost his BOARD plan before craft_tick saw him seated (the gunner branch, 'GUNNER bot24 ... leaves after 0 s - native
# seat class'), so craft_tick adopted him as 'landing craft on no ship, seated without a plan - spawned in' (sea_spawn); with nobody driving he took the
# wheel 2 s later (LCVPWHEEL) and the BOATHOLD for a craft on no ship and no shore launch went at once - the boat at its pier reads near_land (4.3 m deep,
# land 12 m off) = the v59z202 NEAR-SHORE go meant for a craft that slid off the ENEMY beach: trips 55 / 62 / 63 'crew [one man] after 2 s loading';
# (2) the wait clock lcvp_t of a boat restarted by a CRAFTSEAT change during its own trip (after the START pop) and was never cleared: trip 63 'after
# 122 s loading' (> SHORE_HOLD_MAX_S = at once); (3) boarders took the driver seat of an EMPTY boat before a passenger seat of one already loading
# (want_board key: driver seat first), so the four boats 9 m apart each got 1-2 men and left 6 s (BOAT_GRACE_S) after the last.
# RULES [D] (switch pierhold): a craft on no ship floating at its own mooring near land (home_afloat + near_land) is a SHORE boat - a man seated in it
# without a plan is a shore boarding (shore_launch, never sea_spawn), its driver holds with the shore rules (no near-shore go), and while under half
# its seats are taken it holds at least PIER_FILL_S from the first man in (full / the timed go / SHORE_HOLD_MAX_S unchanged). (switch lcvpclock): no wait
# clock starts while the craft's trip runs, and a trip's end clears it. (crew.py switch fillboat): a landing craft already loading at the shore is
# offered before an empty one within FILL_EXTRA_M of the nearest.
PIER_HOLD_ON = _sw.flag("pierhold", True)
LCVP_CLOCK_ON = _sw.flag("lcvpclock", True)
PIER_FILL_S = 20.0
# s8t361 SHIPFILL (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39-21:45 BOATHOLD / FERRY START]: team-1 Daihatsu left their ships
# with one man after the BOAT_GRACE_S go - 21:40:44 'BOATHOLD bot13 Daihatsu: crew 0/6, boarding 1, free on deck 0, waited 0 s' -> 21:40:50 'FERRY trip 5
# START ... from Shokaku with crew [13] after 6 s loading', trips 6 / 8 / 9 / 15 / 17 the same 'after 6 s loading', trip 16 'crew [55] after 40 s'; meanwhile
# 21:39:32 CENSUS t1 'deck_walk 13, boat_wait 5' (men on the decks walking to seats); the findings: 8 of 18 ship departures with 1 man, the one-man
# boats the ones lost at sea; deck walks median 41 s (Shokaku) / 22 s (Hatsuzuki) - 'coming' counted only BOARD plans that moved within 6 s and free men
# without a plan. RULE [D] (switch shipfill): a landing craft moored at a SHIP, under half its seats taken (crew + human players + released men), no human
# aboard, where the old rules would let it go (the grace go / the free-men wait), holds while men of its team who spawned less than SHIP_FILL_SPAWN_S ago
# stand on that ship on foot and can board it (deck_coming); full / LCVP_HOLD_MAX_S unchanged. Spawns are never held (user rule): only the boat waits.
# s8t361 review SHIPFILL (USER 2026-12-06 Wake test: fix them all; USER rule 2026-12-06: 'a fill wait may only wait for men who can actually reach a free seat
# of that craft (alive, on its ship / pier, not committed elsewhere), never for a seat count in the abstract'). FACTS [review runs of the first rule: nobody on
# deck held 7 / 12 / 19.5 s, went 20.5 s (a 20 s floor for nobody); one fresh man with the craft in crew._craft_unr / naval.nogo held it to 41 s; V bf42brain.log
# 21 SHIPHOLD lines on the Hatsuzuki ('nothing free to board ... entry unreachable'); 21:39:24 the manned Defgun's target the trip-1 Daihatsu 0x1C02CA90 at
# 342 m, its men died in it 21:39:42-45]. RULES [D]: no floor - the hold lasts only while deck_coming counts someone: a man walking a BOARD plan for this craft,
# or a man with no BOARD plan who has a free seat of it (craft_seat) with a deck route to its entry (craft_entry) - the latter only for SHIP_FILL_S from the first
# man in (he would have a plan by then); never a man for whom this craft is unreachable (crew._craft_unr), whose walk to it failed within 30 s (naval.nogo), a
# craft refused within 60 s or burning (crew.refused / crew.burning), nor a pilot-kit man while an empty plane stands on that ship (he takes the plane first);
# no hold at all while the craft lost health within SHIP_HIT_S or its ship did (st 'hit_t').
SHIP_FILL_ON = _sw.flag("shipfill", True)
SHIP_FILL_S, SHIP_FILL_SPAWN_S = 20.0, 60.0   # [D] s8t361 review: SHIP_FILL_S = how long a man with no BOARD plan still counts (from the first man in)
# s8t361 SHIPELIG (USER 2026-12-06 Wake test: fix them all; USER 2026-12-06: 'in cases like this, it may be because there are no eligible passengers that
# can board - which in this case, it is okay they leave without passengers'; USER v59i: 'the boat leaves when it is full or when no more bots are moving
# to get in'). FACTS [V bf42brain.log round 2, the 8 'crew [one man]' ship departures]: trips 1 / 9 were no one-man trips - the START line reads the V-row
# crew list, which lagged the seating: 3 s later 'crew [28, 35, 40, 46]' (21:39:21) / 'crew [1, 35, 40]' (21:41:41); trips 5 / 8 / 15 / 17: nobody on that
# ship could board (21:40:44 no other man on the Shokaku deck; 21:41:24 bot33 / bot55 walking to the AichiVal; 21:43:30 / 21:44:08 nobody on the Hatsuzuki
# deck); trip 6: the Hatsuzuki deck men (bots 1 / 3 / 19 / 35 / 40) were bound for its other Daihatsu, loading ('BOATHOLD bot46 ... boarding 4' 21:40:55);
# trip 16 held the full 40 s ('after 40 s loading') for bot53 (walking 28 s, 47 m off, going the wrong way after a re-plan) and bots 18 / 19 / 31 who
# spawned 85 m off 9 s before the cap - all four 'craft entry not reachable' when it left (21:44:14). The shipfill rule above held for any walker with a
# plan, moving or not, and the old free-men wait (LCVP_FREE_WAIT_S) waited for any man without a plan on the ship (SHIPHOLD men who can board nothing too).
# RULES [D] (switch shipelig), a craft moored at a ship: 'boarding' (coming) and 'free on deck' count only ELIGIBLE men - alive on foot (not seated /
# dying), of the driver's team, the craft neither refused nor burning nor in crew._craft_unr / naval.nogo for him, able to get there before its hold ends
# (straight-line distance / SHIP_FILL_MS <= LCVP_HOLD_MAX_S - waited + SHIP_FILL_ETA_PAD_S); a walker with a BOARD plan for this craft while he moved within
# BOAT_GRACE_S (plan start / deck progress / his own ship-local position - a ladder climb moves); a man with no plan when he spawned on this ship within
# SHIP_FILL_SPAWN_S, stands on it, would pick this craft (crew.want_board order among the ship's craft: tier, then distance; a pilot kit takes an empty
# plane first at tier -4, another kit its pilot seat at tier 2 once crew.kit_gate allows - 21:44:03 'free on deck 2': most likely bots 59 / 46 [U], who took the
# AichiVal as pilot / gunner 0-1 s later) and has a free seat of it with a deck route to its entry - no more of them than its free seats; the shipfill hold uses the
# same counts.
# Spawn jobs into the boat still count (no spawn is held). Nobody eligible -> the old 6 s grace go (a driver-only departure).
SHIP_ELIG_ON = _sw.flag("shipelig", True)
SHIP_FILL_MS, SHIP_FILL_ETA_PAD_S = 2.5, 5.0   # [D] deck walk speed (straight line): DECKWALK walks 21:39-21:43 made 3.0-4.4 m/s, 2.5 with a DECKBLOCK
# s8t361 PIERELIG (the same USER rule, 2026-12-06: 'a fill wait may only wait for men who can actually reach a free seat of that craft ... never for a seat
# count in the abstract'): the pier boat's fill floor (PIER_FILL_S while under half full, v59z249) holds only while someone is coming or free at the shore
# (the shore go's own 'coming' / free_at_shore counts); nobody -> the old 6 s grace go (switch pierelig)
PIER_ELIG_ON = _sw.flag("pierelig", True)
# s8t361 DECKPICK (USER 2026-12-06 Wake test: fix them all; finding 'Deck walk and boat loading on the carrier take a large share of time': 'let deck walkers
# pick the nearest craft with a free seat'). FACTS [V crew.want_board + craft_seat; bf42brain.log 21:44:05-14]: a deck man takes the craft with the lowest
# (tier, distance) and a full craft is never offered, but a craft whose ferry trip already runs (still in its ship's hull box while it detaches) and a
# loading craft whose hold ends before he can walk there were offered - bots 18 / 19 / 31 took trip 16's Daihatsu 85-87 m off at 21:44:05, 8 s before its
# 40 s cap (it left 21:44:13, all three 'craft entry not reachable' 21:44:14); a landing craft's gunner seat (tier 5) lost to a farther craft's passenger
# seat (tier 4). RULES [D] (switch deckpick), a craft at a ship: no seat in a landing craft whose ferry trip runs; for a man alive on foot on that ship no
# seat in a loading one (men aboard, no human) whose hold (LCVP_HOLD_MAX_S from the first man in) ends before he gets there (SHIP_FILL_MS, SHIP_FILL_ETA_PAD_S);
# its gunner seat ranks as a passenger seat (tier 4) - the nearest craft with a free seat wins. s8t361 review: the late test only while the craft has a
# driver (never for its driver seat - with no driver no hold ends in a departure); the BOATHOLD eligibility reads call craft_seat quiet (no counters / lines)
DECK_PICK_ON = _sw.flag("deckpick", True)
DECK_WADE_M = 1.5
TRANS_GUN_AIR_S, TRANS_GUN_AIR_M = 3.0, 800.0   # [D] v59z170: a transport's gunner stays aboard while its gun holds an enemy plane seen this recently / this close
SPAWN_FIX_S = 20.0        # [D] v59f: a bot this new (first seen / new soldier) found in the water inside a ship hull is put on the deck
SPAWN_FIX_R = 60.0        # [D] v59g: ... within this of one of a ship's soldier spawn points (s8t6 SPAWNY: AI appeared up to ~46 m off the spawn point, in the water)
DECK_STUCK_S = 2.5        # [D] v59g: a deck walker that moved < DECK_STUCK_M in this long blocks the deck nodes just ahead of it and re-plans
DECK_STUCK_M = 0.5
DECK_BLOCK_S = 90.0       # [D] ... for this long (parked planes leave)
DECK_CLR_MUL = (6.0, 3.0, 1.6)   # [D] v59h: deck-path cost x this on nodes 0 / 1 / 2 grid steps (0.5 m) from a wall, rail or edge (s8t7 USER + screenshots: bots clip every wall)
DECK_BLOCK_S2 = 45.0      # [D] v59h: learned blocks expire sooner (s8t7: 113 DECKBLOCKs, up to 176 nodes on the Shokaku -> 27 'no deck path')
DECK_TREE_S = 15.0        # [D] v59h2: a goal's shortest-path tree is reused this long (same block set)
DECK_BLOCKED_W = 1e6      # [D] v59h2: blocked nodes cost this per metre - avoided, still usable when nothing else connects
DECK_STUCK_TICKS = 8      # [D] v59h2: ... and at least this many brain ticks walked (s8t8: 3.5-4 s loops made every walker 'stuck')
# s8t361 DECKLEARN (USER 2026-12-06 Wake test: fix them all; finding 'Deck stuck spots ... come back every round'). FACTS [V bf42brain.log 21:39:11-21:52:11,
# 29 DECKBLOCK lines; round 1 log 21:33:53-21:34:20]: the same deck spots stopped men round after round - Shokaku ship-local (-5.5,3.5,-122.5) toward
# (-6.5,-118.0) bots 43 / 59 / 39 (21:39:11 / 21:39:28 / 21:46:27; bot60 in round 1), (-7.0,11.7,-50.5) toward (-7.0,-51.5) bots 57 / 13 / 55 (21:39:31 /
# 21:45:10 / 21:46:30; bot13 in round 1), (-13.6,11.6,-48.0) toward (-13.5,-47.0) bots 7 / 28 / 23 (21:42:27 / 21:45:12 / 21:46:48; bot11 in round 1),
# (-3.7,11.7,-48.2) / (-2.4,11.7,-48.0) toward (-2.5,-49.5) bot51 round 1 / bot18 round 2 (1.3 m apart, headings 47 deg apart); Hatsuzuki (-4.5,9.3,-47)
# bots 21 / 29 - a DECKBLOCK lives DECK_BLOCK_S2 (45 s) in memory only, so every round met them again. RULE [D] (switch deckblocklearn): a DECKBLOCK spot
# (ship template, ship-local start, heading; the same spot = start within DECK_LEARN_R_M, floor within DECK_LEARN_DY, heading cos >= DECK_LEARN_COS) seen
# for DECK_LEARN_MEN different men in a round or in DECK_LEARN_ROUNDS rounds is a learned bad deck link, kept with its candidates in
# Maps/<level>/deck_learned.json (by template, ship-local) and from then on blocked like a DECKBLOCK (the nodes 0.4-1.6 m ahead, none within 3 m of the
# walk's goal; x DECK_BLOCKED_W - still usable when nothing else connects, the v59h3 detour refusal unchanged); a man who walks it fine (from within
# DECK_LEARN_AT_M of its start DECK_LEARN_PASS_M along it within DECK_LEARN_PASS_S) drops it; DECK_LEARN_MAX links / DECK_CAND_MAX candidates per ship
# (the oldest go). A round = the brain's own round (ctx.rbase) - a fresh brain is a new round.
DECK_LEARN_ON = _sw.flag("deckblocklearn", True)
DECK_LEARN_FILE = "deck_learned.json"
DECK_LEARN_MEN, DECK_LEARN_ROUNDS, DECK_LEARN_MAX, DECK_CAND_MAX = 3, 2, 24, 60
DECK_LEARN_R_M, DECK_LEARN_DY, DECK_LEARN_COS = 1.5, 0.6, 0.5   # [D] round 1 bot51 / round 2 bot18: 1.3 m apart, 47 deg - one spot
DECK_LEARN_AT_M, DECK_LEARN_PASS_M, DECK_LEARN_PASS_S, DECK_LEARN_LOG_N = 0.8, 2.0, 8.0, 40
# s8t362 RELSTRAND (USER 2026-12-07 Wake / Iwo / Tobruk / Stalingrad test: fix all 4). FACTS [V logs/bf42brain_20261207_185628_prev.log.gz 18:49:21
# 'CREWEXIT bot1: release Shokaku (driver) - team t1 losing, go ashore' -> 18:49:49 'DECKWALK bot1 Shokaku local (15.2,17.5,35.8) ... pts 122' and
# 121 DECKBLOCKs 'moved 0.00 m' at that spot to the round end 18:56:07 ('STUCK bot1: moved 0.00 m ... slots Throttle=0.00'); bot10 (18:49:15 'GUNRELEASE
# bot10 leaves the Shokaku gun') 83 DECKBLOCKs at local (-18,-50) 18:49:51-18:56:07; logs/bf42brain_20261207_190223_prev.log.gz: bot8 (released
# 18:57:07) Enterprise (21,-104) 18:57:19-19:02:01, bot6 (driver, released 18:57:25) Enterprise (5,10) 18:57:45-19:01:52, bot3 (18:58:50) PrinceOW
# (0,-53) 18:58:59-19:01:50, bot51 (19:00:19) Enterprise (-19,-104) 19:00:30-19:02:02 = 6 of the ~10 released men stood frozen at their seat's exit
# until the round ended (Wake ~800 man-s = 1.75 men of 7.6 min, Iwo ~1000 man-s = 3 men of 5.6 min); the earlier rounds' released drivers walked
# off the same exit spots (logs/bf42brain_20261206_215357_prev.log.gz 21:39:55 bot1 Shokaku (15.2,17.5,35.8) -> 21:40:00 (13.6,14.6,31.1)); their
# DECKBLOCKs closed 7-10 deck nodes each 2.5 s round the exits ('52 on this ship'). Cause of the freeze not found [U] (inputs not applied: the
# other STUCK lines read 'Throttle=1.00'). RULE [D] (switch relstrand): a man naval.release_tick sent out of a ship post is watched; on foot on
# that ship, still within REL_STRAND_OK_M of where he first stood, after REL_STRAND_FZ deck-walk checks that moved < REL_STRAND_FROZEN_M he is
# stranded: his DECKBLOCKs stop (nothing to learn from a frozen man), that post (ship, driver / seat) is not released again this round, he is
# put ('place', as SPAWNFIX) on the next deck node of his walk 1-4 m off (else the most open one; never at a ship root, never within SPAWN_EXIT_S
# of a seat); still not walking REL_STRAND_PLACE_S later -> 'use' (up to REL_STRAND_USE_N tries) puts him back in his post - a manned gun / a
# driven ship beats a frozen man. A man who walks REL_STRAND_OK_M, leaves the ship, dies / respawns, or is watched REL_STRAND_WIN_S is let go.
# s8t498 RELCANCEL. FACTS [V Wake soak 2026-12-22 01:32:51-01:34:37]: bot51 released from a Shokaku gun ('release Shokaku (extra post)'), frozen at the exit (planCalls 0),
# RELSTRAND's E seated him again 8 s later - and gunner.release_check, whose order lives GUN_REL_ORDER_S 12 s (rel_go), sent him out 1 s after that ('use 51 exited'); the
# watch was gone by then, he stood frozen 95 s through 7 BOARD plans (21 stucks). RULE [D] (switch relcancel): the E back into the post ends the order that put him out.
REL_CANCEL_ON = _sw.flag("relcancel", True)
REL_STRAND_ON = _sw.flag("relstrand", True)
REL_STRAND_OK_M, REL_STRAND_FROZEN_M, REL_STRAND_FZ, REL_STRAND_PLACE_S, REL_STRAND_USE_N, REL_STRAND_WIN_S, REL_STRAND_LOG_N = 1.5, 0.1, 2, 6.0, 5, 150.0, 40
# s8t362 review RELSTRAND (same switch relstrand). FACTS [V logs/bf42brain_20261207_190223_prev.log.gz 18:57:44 'botrep 6 ext=1 kind=2 planCalls=0
# skips=0 ... thr=0.000' (every botrep of bot6 to 18:59:46), 19:00:29 'botrep 51 ... planCalls=0'; the walking men's botreps read planCalls 19-42]: a
# frozen released man gets NO native plan calls, and the DLL writes the brain's inputs only inside that hook (bf42ai.c onPlan -> ctlWrite), so no
# walk command reaches him ('slots Throttle=0.00 LookX=0.00') - a 'place' cannot make him walk; 'use' calls the game's enterVehicle directly and
# works from that state (logs/bf42brain_20261207_185628_prev.log.gz 18:52:13 'BOARDSEAT bot10 ... entered seated=1' from his frozen spot); a place
# 1-4 m off can also put him outside his seat's entry radius (Shokaku AA 3.2 m). RULE [D]: a stranded man with that signature (move.py records
# ctx.inp_dead from the STUCK peek 'Throttle 0 / LookX 0' or a botrep 'ext=1 planCalls=0', REL_STRAND_DEAD_S fresh) gets no place - straight to E,
# aimed at his post ('use i <ship root> driver|gunner', 5 m reach); 5 E that did not seat him -> 'failed': still watched (no DECKBLOCK from him
# while he stands frozen there), one E every REL_STRAND_RETRY_S, let go when he walks / dies / respawns / leaves the ship; only checks that moved
# < REL_STRAND_FROZEN_M are held back (a man jittering against a real obstacle gets the old DECKBLOCK); kept posts / watches reset each round
# (ctx.rbase); the fallback deck node prefers the largest deck piece.
REL_STRAND_DEAD_S, REL_STRAND_RETRY_S = 15.0, 20.0
# s8t364 RELDEAD (USER 2026-12-07 Wake test: 'run your tests and fix any findings'). FACTS [V logs/bf42brain_20261207_221658_prev.log.gz]: 21:58:51
# 'GUNRELEASE bot4 leaves the Shokaku gun: release Shokaku (extra post)', then 21:59:01 / 21:59:04 'DECKBLOCK bot4 Shokaku: moved 0.00 m ... at local
# (-18.5,6.2,-50.5)' + 'DECKLEARN Shokaku: LEARNED bad deck link at local (-18.5,6.2,-50.5)' (saved to Maps/Wake/deck_learned.json - the same spot
# bot10 froze at in the 18:49 round), 21:59:03 'STUCK bot4: moved 0.00 m ... slots Throttle=0.00 LookX=0.00', DECKBLOCKs every 2.5 s for 4+ min; no
# RELSTRAND line for him - his watch never set 'foot' (the cause in _rs_one is not in the log [U]; a stale seat flag is the likely one), so its
# DECKBLOCK hold never applied. RULE [D] (switch reldead): a deck-walk check that moved < REL_STRAND_FROZEN_M by a man released from a post of this
# ship within REL_STRAND_WIN_S (watch still stage 0) or with fresh dead input (ctx.inp_dead, REL_STRAND_DEAD_S) blocks and teaches nothing; the deck
# walker starts the watch's on-foot count itself (and its seat flag is ignored from then on). 0 = as before.
REL_DEAD_ON = _sw.flag("reldead", True)
# s8t368 ROWGAP (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log 01:30:57-01:31:02]: 'GUNRELEASE bot4 leaves the Hatsuzuki gun', the same second
# 'VANISH bot4' (a seat exit drops the B row ~2 s), 01:30:59 'SPAWNSEL bot4 t1 dead' (he stood on deck: LADTRACE same spot 01:30:59-01:31:09), 01:31:02
# 'DECKBLOCK bot4 Hatsuzuki: moved 0.00 m' + 'DECKLEARN ... LEARNED bad deck link at local (2.9,12.4,-12.2)'; reldead_noblock_rel=0 [V code] _rs_one
# dropped his RELSTRAND watch on the missing row, so the RELDEAD guard found no watch. RULE [D] (switch rowgap): a missing row keeps the watch up to
# REL_ROW_GAP_S (counter relstrand_rowgap_keep); dropped after that, or at once when health reads dead. 0 = as before.
REL_ROW_GAP_ON = _sw.flag("rowgap", True)
REL_ROW_GAP_S = 5.0
# s8t368 DECKFRESH (same test). FACTS [V log]: bot4's 0.00 m DECKBLOCK came 3-5 s after his seat exit (above); on the Shokaku spawn point men spawned /
# SPAWNFIX-placed hit DECKBLOCK at local (-7.0,11.7,-50.5) within 1-6 s (bot25 01:28:40, bot57 01:28:59, bot2 01:33:40, bot58 01:35:41), the link was
# LEARNED 01:33:40 and dropped 10 s later ('walked the learned bad deck link ... fine'). RULE [D] (switch deckfresh): a deck-walk check of a man whose row
# (re)appeared (ctx.row_back from spawnsel, or a new soldier object here), who was SPAWNFIX-placed or who sat in a seat within DECK_FRESH_S blocks
# nothing and teaches nothing (counter decklearn_fresh_skip). 0 = as before.
DECK_FRESH_ON = _sw.flag("deckfresh", True)
DECK_FRESH_S = 6.0
# s8t368 DECKVEH (same test). FACTS [V log]: the Shokaku spawn-point DECKBLOCKs above stop beside a parked plane (a vehicle, not static deck) - learned
# then dropped 10 s later, three times (01:32:15/16, 01:33:40/50, 01:33:58/59). RULE [D] (switch decklearnveh): a DECKBLOCK whose blocked step ends
# inside a parked vehicle's footprint + DECK_VEH_PAD_M (the AIR lane veh_obst boxes) still blocks the nodes for DECK_BLOCK_S2, but is not learned
# (counter decklearn_veh_skip). 0 = as before.
DECK_VEH_ON = _sw.flag("decklearnveh", True)
DECK_VEH_PAD_M, DECK_VEH_R_M = 1.0, 3.0
# s8t369 RELNOLEARN (USER 2026-12-08 Wake test 13:34, 'Yes, fix all.'). FACTS [V bf42brain.log 13:45:28-13:47:14]: 'GUNRELEASE bot44 leaves the Hatsuzuki
# gun: release Hatsuzuki (extra post)' 13:45:28 (MG42 post 0x1C08B404), then DECKBLOCKs every 2.5 s at local (3.0-3.1, 12.3, -9.0..-12.0) moving 0.11-0.44 m
# per check (the moving ship's row jitter), 13:45:36 'LEARNED bad deck link at local (3.1,12.4,-10.3)' and 13:46:09 'LEARNED ... (3.8,12.4,-12.8)' (saved:
# men 1, n 16); no RELSTRAND / RELDEAD hold - [V code] both test moved < REL_STRAND_FROZEN_M 0.1 m, the jitter is more. RULE [D] (switch relnolearn): a
# DECKBLOCK of a man released from a post of this ship within REL_NOLEARN_S, still within REL_NOLEARN_M (xz) of that post (his seat spot at the
# release, else his first deck-walk spot), still blocks for the round's DECK_BLOCK_S2 but teaches DECKLEARN nothing (counter decklearn_relpost_skip);
# the RELSTRAND / RELDEAD frozen test uses the DECKBLOCK threshold DECK_STUCK_M (a check that blocks at all) instead of REL_STRAND_FROZEN_M. 0 = as before.
REL_NOLEARN_ON = _sw.flag("relnolearn", True)
REL_NOLEARN_S, REL_NOLEARN_M = 150.0, 2.0
# s8t369 DECKSTALL (USER 2026-12-08 Wake test 13:34, 'Yes, fix all.'). FACTS [V bf42brain.log]: bot61 on the Hatsuzuki at local (0.1-0.3, 9.2, -37.7..-41.2)
# 13:41:25-13:55:43 - 83 DECKBLOCKs, BOARD plans flipping Daihatsu driver / Hatsuzuki gunner every 5-40 s, SHIPHOLD 'nogo 2', STUCK 13:42:08 / 13:47:12
# 'Throttle=0.00 LookX=0.00'; bot55 at (3.6,12.4,-10.5) 13:47-13:56 (461 LADTRACE, 57 DECKBLOCK); DECKLEARN needs 3 men or 2 rounds, so one man learns
# nothing in a round. RULES [D] (switch deckstall):
#  ROUND - one man's DS_ROUND_N DECKBLOCKs on one spot (DECKLEARN's same-spot test) make a block for the rest of this round (not saved; the file rules
#          are unchanged) - counter deckstall_round;
#  STALL - a man walking a ship deck who has not moved DS_PROG_M (xz) for DS_STALL_S (gaps up to DS_GAP_S between his deck walks keep the clock): the
#          deck nodes DS_RING_M0..DS_RING_M1 round him on his floor (none within 3 m of the goal) are blocked DECK_BLOCK_S, his path is re-planned, and
#          he is placed on the most open free node 1-4 m off when no input reaches him (ctx.inp_dead), else jumps and walks there DS_BACK_S;
#          DS_POST_S later still stalled: E at a ship post ('use i ship gunner', 5 m reach); DS_OUT_S after that: the deck walk fails and he gets no
#          deck boarding on that ship for DS_OUT_KEEP_S - ship_hold sends him over the side (crew.py);
#  PUSH  - at the STALL step a next path point within DS_SELF_M of him (a kept point on another floor) is dropped.
# s8t455 LCTWALK. FACTS [V replay_20261217-014943 + log 01:54:44-01:55:21, FH Tarawa LCT_Mk5]: one of its two spawn points is the raised stern (local y 3.75); bot37 started there,
# walked straight at his goal into the side wall (STUCK x5, 'moved 0.00 m') and stood there for the rest of the ride: the deck graph (2619 nodes, both spawn points joined to both
# tanks and the wheel, down the ladder at x +-4.7 z -12) was used on ships only. NOW: a man on a landing craft of at least LCTW_MIN_W_M x LCTW_MIN_L_M walks to a vehicle on its deck /
# its wheel along that graph (round the other vehicles on it), and off a landed craft over the bow when there is nothing to board. lctwalk 0 = straight as before
# s8t457 (USER 2026-12-17 FH Tarawa 17:51 round: 'bots getting stuck on objects on the LCT5'; 'Make sure the Destroyers are shelling the enemy emplacements').
# DECKTIGHT. FACTS [V bf42brain.log 17:54:51-17:57:28, tools/decktight.py]: men stood still beside the LCT's two 20 mm guns, a locker and a post on its stern; the deck
# graph's nodes and links are tested on their centre lines only, thin_path keeps a path point every 1.5 m and the walker cuts the corner between them (the chord from
# (2.5,-14.5) to (4.0,-14.0) passes 1 cm behind the gun). RULE [D] (switch decktight): nodes the map build flagged 32 (a pinch a body does not pass) cost
# DECK_TIGHT_MUL x - used only when no other way exists; a path keeps every point that lies within one grid step of a wall, rail or object (clearance <= 1), so
# the man follows the tested links there instead of a chord. 0 = as before
# FLEETREAL. FACTS [V bf42brain.log 17:51:40 / 17:52:47 + Maps/FH_Tarawa-1943/naval.json]: 'SHIPSTATION Fletcher2 team 2: landing station: enemy fleet on the map
# (type94) -> screen (the old rules)' - the map's co-op 'truckspawner' gives team 2 an LVT4 and team 1 a Type94 TRUCK; navalgen lists a spawner when any of its
# templates is a sea vehicle, dstation_fleet took the owner's template for an enemy ship. Both destroyers stayed in the screen 400-900 m out and fired 10 shells all
# round [V replay: fletcher_GunBarrel 10 'f' records] while the Type88 guns fired 355. RULE [D] (switch fleetreal): a map spawner counts as an enemy fleet only when
# the template it gives the enemy is a warship (vehicle data vtype in SHIP_ROLE) or a submarine. 0 = as before
# SHIPEMPL. FACTS [V same log + guns_FH / vehicles_FH]: 'SHIPGUNS team 2: 0 hostile coastal guns' - gunuse calls a gun 'coast' only under 250 m/s (FH 5inch_CoastalGun
# 551, 8in_CoastalGun 420 = 'mg', Type88DPGun / 25mmAA = 'aa'); a ship's guns took soldiers and vehicles the team knows, and a gun emplacement only while it hit
# the ship (SHIPCOUNTER, 'coast' guns only). A Type88 at (1285,881) killed the first Sherman off the LCT 2 s after it left the ramp [V replay 17:55:07-08].
# RULE [D] (switch shipempl): emplacements() = every hostile gun emplacement (a gunuse gun that is a vehicle, any kind, not at a point the team holds); a ship of
# SHORE_ROLES takes a MANNED one within its fire range as a target right after enemy ships (as a counter target), an empty one last (after every soldier and
# vehicle) - it is wrecked before the next crew comes; a manned one within range is also a reason to keep a fire-support station, and of the spots round a point
# to take the fire-support station is the one with the most emplacements in its fire range (FS_EMPL_M of sea route each, a manned one twice, FS_EMPL_N at most). 0 = as before
DECKTIGHT_ON = _sw.flag("decktight", True); DECK_TIGHT_MUL = 30.0   # [D]
def _crew_mod_flags():
    from . import crew as _c; return _c
FLEETREAL_ON = _sw.flag("fleetreal", True)
SHIPEMPL_ON = _sw.flag("shipempl", True); EMPL_KEEP_S, FS_EMPL_M, FS_EMPL_N = 2.0, 60.0, 8   # [D]
# s8t457 part 2 EMPLRANGE (USER 2026-12-17 19:26 round: 'Not sure if the destroyers were firing at emplacements/enemy tanks. If they were they weren't effective'). FACTS [V replay_20261217-
# 192643 + bf42brain_20261217_194057_prev.log]: in 14 min the Fletcher fired 18 shells (9 two-gun salvos) and they WERE effective - 5inch_CoastalGun 553 / 2261 / 3477 and Type88 556
# destroyed, two Type99 MGs hurt; Fletcher2 fired none ('keeps its start station (no station in range of a point to take)' x10, ship_fs_nocand 118); the fire range is 0.9 x the map
# view distance (MAPVIEW 350 m -> 315 m, crew_fogcap_skip 855992): the Fletcher could not keep within it ('no way made toward its station off Pier ... 120 s' twice; it stood 300-430 m
# from the guns). RULE [D] (switch emplrange): a gun emplacement is a map object whose place every player knows - a ship's guns fire at one out to EMPL_FIRE_M (and the gun's own
# reach) without the view-distance cap; the fire-support station's ring round a point to take reaches FS_RANGE_F x that range when it has emplacements in it (counted at that range).
# 0 = as before
EMPLRANGE_ON = _sw.flag("emplrange", True); EMPL_FIRE_M = 650.0   # [D]
LCTWALK_ON = _sw.flag("lctwalk", True); LCTW_MIN_W_M, LCTW_MIN_L_M, LCTW_PAD_M, LCTW_OFF_S, LCTW_WAIT_S = 4.4, 14.0, 0.45, 60.0, 25.0   # [D] size as crew.LCT_MIN_*; WAIT: a lost tank stands on the deck again ~20 s later [V same replay]
DECK_STALL_ON = _sw.flag("deckstall", True)
# s8t453 TRAPFIX (USER 2026-12-16: an FHSW tester's US troops 'stuck inside the aircraft carrier ... stuck in the carrier object i.e. clipping'; 'is
# there anyway for the map generator to find out ... with a new mod it's never been tested on'). FACTS [V tools/navalgen.py walk_check, 9 ship
# maps offline]: the map build now marks deck nodes from which no way off (net, ladder to the water, open side, a hung landing craft) is reached
# with flag 8 - the hull bottom inside the Shokaku (y -9, 12421 nodes), the Hatsuzuki's interior decks (y 0-5), pieces inside turrets; every
# stock / FH spawn point lands on a free floor (0 of 151 on 11 ship maps, 24 ship types). Maps built before MAPGEN 42 have no flag 8: nothing changes there. RULES [D]:
#  SPAWNFIX - a fresh spawn standing on a flag-8 node is placed like one in the water (its whole SPAWN_FIX_S window, not only the off-graph 3 s);
#  spawn_node / DECKSTALL back-step / free_node choose no flag-8 node;
#  STUCK    - a bot (not seated, not on a ladder, not a human) on a flag-8 node of a ship TRAP_FIX_S after his spawn window is placed on the
#             nearest free node (a piece of SPAWN_PIECE_MIN nodes, above the waterline) within TRAP_FIX_M, at most TRAP_FIX_TRIES times a life;
#             under the waterline + 1 m (the Shokaku's hull bottom is 9 m under it; a man there reads 'in the water') only after TRAP_FIX_WET_S
#             within TRAP_FIX_STILL_M of one spot (a swimmer passing the hull moves on).
TRAP_FIX_ON = _sw.flag("trapfix", True)
TRAP_FIX_S, TRAP_FIX_TRIES, TRAP_FIX_M, TRAP_FIX_WET_S, TRAP_FIX_STILL_M = 6.0, 2, 40.0, 12.0, 3.0
TRAP_NEAR_M = 0.8   # [D] trapped = every floor node within this of him is flag 8 (deck grid 0.5 m: a man just inside a wall is not 'trapped')
# s8t447 DECKPROG (USER 2026-12-15 FH Tarawa: "Bots seemed to get stuck on the allied Destroyer"). FACTS [V bf42brain 02:55 round]: bot4 spent the
# whole round (02:56:21-03:03:04, replay soldier 778) on Fletcher2: released from the aft gun post at local (0, 3.7, -36.5) he rocked between
# z -35.3 and -38.2 beside the mount, never reaching the next node 1.5-2 m away (74 DECKWALK lines, 11 boarding tries of the stern Lcvps, BOARD
# end "time limit" 5x / "craft entry not reachable" 4x); STALL counted any 2 m from its start point as progress, so it fired once, at 03:03:02.
# RULE [D] (switch deckprog): a move counts as progress only when his deck path left got DS_PROG_M shorter (same goal) or, for a new goal, he
# stands DS_PROG_M nearer to it than at the stall start point
DECKPROG_ON = DECK_STALL_ON and _sw.flag("deckprog", True)
DS_ROUND_N, DS_PROG_M, DS_STALL_S, DS_GAP_S, DS_RING_M0, DS_RING_M1 = 5, 2.0, 60.0, 30.0, 0.6, 1.5
DS_BACK_S, DS_POST_S, DS_OUT_S, DS_OUT_KEEP_S, DS_SELF_M, DS_LOG_N = 3.0, 20.0, 10.0, 90.0, 0.6, 40
DS_RING_S, DS_LANE_M = 40.0, 0.6   # s8t369 review DECKSTALL HALF RING: block time of the half ring (the stall steps last 33 s), lane half width to the back-step node
# s8t362 RELSETTLE (USER 2026-12-07 Wake / Iwo / Tobruk / Stalingrad test: fix all 4). FACTS [V logs/bf42brain_20261207_185628_prev.log.gz /
# _190223_prev.log.gz, seat entry (BOARDSEAT 'entered') -> SHIPRELEASE exit]: the released men who froze had sat 0-7 s - Wake bot1 Shokaku driver
# 18:49:20 -> 18:49:21, bot10 Shokaku AA 18:49:08 -> 18:49:15; Iwo bot6 Enterprise driver 18:57:25 -> 18:57:25, bot8 Enterprise AA 18:57:01 ->
# 18:57:07, bot51 Enterprise AA 19:00:16 -> 19:00:19 (5 of the 6 releases under 8 s froze; bot37 PrinceOW 2 s walked); none of the releases after
# 8 s or more froze (Iwo bot19 8 s 39 m walked, bot9 11 s 13 m, bot13 24 s 70 m, bot44 24 s 52 m, bot23 81 s 28 m). They were men who walked to a
# post as SHIPRELEASE came on (18:49:13 / 18:57:07) or were seated during it (bot51 BOARD 19:00:03). The 12-06 rounds' short releases walked
# (21:39:41 Wake bot1 2 s, 12:01:21 Iwo bot4 2 s) - the cause in the game is not known [U]. RULE [D] (switch relsettle): release_tick tracks
# when each man got into his ship post (every post tick, first seen = seated; a ship seen for the first time counts as long manned) and
# releases nobody who has been in his post less than REL_SETTLE_S; the release itself and its rules are unchanged.
REL_SETTLE_ON = _sw.flag("relsettle", True)
REL_SETTLE_S, REL_SETTLE_LOG_N = 20.0, 40
# s8t362 HOLDSTRETCH (USER 2026-12-07 Wake / Iwo test: fix all 4). FACTS [V logs/bf42brain_20261207_185628_prev.log.gz]: Shokaku men spawn
# mid-deck (local z -45) and walk 30-35 s to the stern Daihatsus (DECKWALK 'bot31 ... t 35 s', 'bot19 ... t 32 s'); a boat's hold ends
# LCVP_HOLD_MAX_S 40 s after its first man sat, so walkers were refused or left behind: 18:49:26 'BOATELIG bot20 Daihatsu at Shokaku: goes at 35 s
# (... free on deck 7; eligible: walkers 0 ...) - left out: too far for the hold left 7' -> 'FERRY trip 2 START ... with crew [20]'; the 6 BOATELIG
# departures left out 19 men 'too far for the hold left'; DECKPICK refusals 'its hold ends in 20-26 s, his walk takes ~27-37 s' (18:49:09-18:49:23,
# 18:55:57-18:56:03); deckpick_late 237; the SCORECARD 'deck_wait 3.0, deck_walk 4.9' (21:53 round: 0.7 / 1.8). RULE [D] (switch holdstretch): a
# landing craft moored at a ship, under half its seats taken, not under fire (its own or its ship's hits within SHIP_HIT_S), holds past
# LCVP_HOLD_MAX_S up to LCVP_HOLD_STRETCH_S while an ELIGIBLE walker (shipelig: a BOARD plan for it, moving) can get there by then; DECKPICK and the
# eligibility ETA test use that longer hold for such a craft. Free men / spawn jobs never stretch it; half full or more = the old 40 s.
HOLD_STRETCH_ON = _sw.flag("holdstretch", True)
LCVP_HOLD_STRETCH_S = 65.0   # [D] the 30-37 s Shokaku walks + the 20-26 s already waited when they were refused
# s8t362 review HOLDSTRETCH (same switch): once a trip has stretched (its wait clock lcvp_t) the longer hold stays until the craft is full - the
# walker who makes it half full must not send it off from under the next one DECKPICK offered a seat under that hold [D]; 'under fire' also reads
# the craft's and its ship's health drops itself (_hs_fire: the SHIPFILL hit memory exists only with shipfill on, a ship's hit_t only for a ship
# with a brain driver); DECKPICK uses the longer hold only with shipelig on (craft_tick stretches only then); one HOLDSTRETCH line per trip.
PLANE_MARGIN_X = 1.2      # [D] v59i: parked-plane obstacle box = wing / engine part positions (vehicles_<mod>.json phys) + this to the side
PLANE_MARGIN_Z = 1.5      # [D] ... and fore / aft (SBD parts x +-5.2 -> +-6.4 m vs its 12.7 m span)
TRANS_PLAYER_WAIT_S = 5.0   # [D] v59z178: the player sits in a parked transport's back this long with no pilot -> a bot may take its cockpit (crew.player_pax_waits)
TRANS_NOPILOT_S = 8.0    # [D] v59z160: a paratrooper waits this long in a parked transport with no pilot before it gets out (v59z178: 25 -> 8 s, USER '5-10 s')
BOAT_GRACE_S = 6.0        # [D] v59i: a boarder counts as 'coming' while its BOARD started or it last moved within this
GUNSAFE_ON = True          # switch shipguns (v59z84)
GUN_LOS_STEP_M, GUN_MUZZLE_M, GUN_SHIP_UP_M, GUN_NEAR_SKIP_M, GUN_ARC_PAD = 16.0, 3.0, 6.0, 24.0, 5.0   # [D] v59z84 line of sight gun -> ship over the terrain heights (sea.bin)
GUN_HOT_W, GUN_COLD_W = 3, 1   # [D] exposure weight of a manned / an unmanned hostile coastal gun
GUN_RING_M, GUN_BRG_DEG, GUN_FILL_S = 80.0, 15, 0.004   # [D] station candidates: rings / bearings around the anchor; seconds of line-of-sight work per call
BOMBARD_FAR_M, CARRIER_SHIFT_M, SCREEN_SHIFT_M, STATION_CP_M, STATION_SEP_M = 700.0, 800.0, 400.0, 300.0, 300.0   # [D] how far a station may move for cover; least distance from a point the enemy holds
SHIP_HIT_S = 30.0          # [D] a ship that lost health within this long is 'under fire' (no halt for its landing craft)
SHIP_LOAD_MAX_S = 90.0    # [D] v59k: a destroyer / battleship holds still at most this long while its landing craft load
# s8t453 FERRY (rules at crew.SHIPSTRAND_ON, switch shipstrand): a ship whose deck holds STRANDED men (crew.ship_hold -> strand_note: no ride for their
# team on the map, too much deep water to swim) gets, while a note is fresher than FERRY_KEEP_S, the goal of a FERRY STATION: along the straight line
# from the ship to the men's point, the first cell that is not deep water (nav.in_water, FERRY_STEP_M steps) is the shore spot P; the station is
# the nearest water deep enough for this ship (safe_point) to P, kept when the deep water from it to P is FERRY_SWIM_M or less (under crew.STRAND_SWIM_M,
# the men's own swim test); else the same for the lines to the other points (the cheapest: ship travel + P to the men's point); none -> no ferry
# (SHIPSTRAND line, vehaudit 'no ferry station'). The station is worked out again every FERRY_RECALC_S. A carrier that reached its station keeps it
# as its HQ station (no sailing back out between waves); a carrier with an enemy surface ship within DANGER_M runs first (mission's old rules);
# ships under fire (GUNSAFE) keep the old missions. Maps where every team keeps a ride never get a note.
FERRY_ON = _sw.flag("shipstrand", True)
FERRY_KEEP_S, FERRY_RECALC_S, FERRY_SWIM_M, FERRY_STEP_M = 120.0, 30.0, 120.0, 8.0   # [D] FERRY_SWIM_M [V sim s453d Wake: water deep enough for the
                                                                                     # Hatsuzuki began 116-148 m off the shore - 80 m found no station]; men
                                                                                     # on a ship at its station swim up to crew.STRAND_AT_STATION_M 170 m
FERRY_AT_M = 30.0             # [D] s8t453: a ship within this of its ferry station is AT it (ferry_at)
FERRY_HOLD_S = 180.0          # [D] s8t453: a found ferry station is kept this long (then looked at again: the ship may be blocked)
SPAWN_PIECE_MIN = 200     # [D] v59f: deck pieces smaller than this are ledges / bits (s8t4 bridge piece 67 nodes)
SPAWN_FIX_TRIES = 3       # [D] ... at most this many 'place' commands per soldier (SPAWNFIX logs whether it stays up)
SPAWN_EXIT_S = 6.0         # [D] v59z63: no spawn-fix place within this of the bot sitting in a vehicle (an exiting bot still carries the vehicle matrix)
# s8t466 SPAWNVEH (USER 2026-12-19 200-player FH Tarawa: 'a lot of allied bots clipping on one of the destroyers seemingly unable to leave'). FACTS
# [V replay_20261219-001503 + bf42brain 00:15-00:29]: bots that spawned INTO the co-op LVT4 at its lvtspawner (390.2,61.2,834.5) - Fletcher2's spawn
# group, 41.6 m off its side - were SPAWNFIX 'in the water' at 0.0 s (the seat shows in the state a tick later, so the seated skip above missed them);
# DLL 'place' moved the SEATED soldier's vehicle: the LVT4 jumped onto the bow spawn point (18 times), threw the men standing there into the sea
# (2-5 at a time, hp 30 -> 5-23), blocked the bow pocket's deck walk ('knee ray hit 0.44 m' vt 0x8F8670) and stuck at the bow (VSTUCK x24); the
# thrown men swam into the hull and were placed back on the bow (82 'in the water' fixes at local x 4.4). RULE [D] (switch spawnveh): a fresh bot
# within SPAWN_VEH_M (x / z) and SPAWN_VEH_DY of a non-ship vehicle's root is in that vehicle -> no place, and the SPAWN_EXIT_S clock starts.
# DLL v106u PLACEBODY refuses to move anything but a soldier body ('place err seated') whatever the brain asks.
SPAWN_VEH_ON = _sw.flag("spawnveh", True)
SPAWN_VEH_M, SPAWN_VEH_DY = 2.0, 2.0   # [D] the LVT4 spawns: bot vs vehicle root 0.0 m x / z, 0.2 m y
# s8t466 SWIMHULL (USER 2026-12-19 'Add hull swimming now', after the Fletcher2 jam). FACTS [V bf42brain 00:15-00:29 FH Tarawa]: men in the water by
# Fletcher2's bow (local x 4.4, y -1, z 29-31) swam their swim-exit straight at land 424-441 m away on the far side of the ship ('SWIM ... only 2.1 m
# nearer in 10 s - slides along something', 'exit stalled (1..4)', 'escape 0 deg 25 m' after 3 stalls, ~40-60 s each, bot193 dead in the water at 00:18:12);
# the swim lane (nav.swim_via) rounds walls of the map only, ships are not in it; v59z51 (Enterprise gunners, every exit through the hull) got only
# the 3-stall escape. RULE [D] (switch swimhull): a swim-exit plan whose straight way to its target runs into a ship's hull box (naval.json extent
# + HULL_SWIM_M) steers over legs round it - first straight out sideways when he is in the box, then the shortest way over the corners of the box grown
# HULL_SWIM_D more (bow or stern), re-planned every HULL_SWIM_S; a leg within HULL_SWIM_NEAR_M is done. The other swim rules (exit choice, stalls,
# lanes, climb points) keep working on the real target (pl['sx_hgoal'], hull_restore / hull_apply). Ships = carriers / destroyers / battleships
# (ships_now) within HULL_SWIM_R; a target on the ship itself is left alone.
HULL_SWIM_ON = _sw.flag("swimhull", True)
HULL_SWIM_M, HULL_SWIM_D, HULL_SWIM_R, HULL_SWIM_S, HULL_SWIM_NEAR_M = 2.0, 2.0, 250.0, 0.5, 3.0   # [D] m, m, m, s, m
CRAFT_USE_M = 1.5          # [D] v59o USER: landing-craft 'use' only this close (xz) to the entry ('close to the center')
# s8t348 ONE FLOOR ABOVE THE BOAT SPOT IS NOT THE BOAT SPOT (USER Iwo Jima co-op test 2026-12-06: 'often times they were jumping into the water and
# subsequently drowning trying to enter a landing craft'). FACTS [V bf42brain.log 01:31-01:34 + Maps/Iwo_Jima/deck_enterprise.bin]: the Enterprise's starboard
# Lcvp is boarded from the hangar deck node (16.0, 12.0, -69.5/-71.5); men spawned on the flight deck walk the gallery at y 17.4 (edge nodes, flag 4) that
# runs right over it - its deck route goes on 20 m aft, down the stairs at z -88..-93 and back along the hangar (131 m, no link drops more than 1 m);
# bot41 / bot54 / bot50 stood on the gallery at (15.2, 17.4, -70.2), 1.06 m (xz) from that node, and board_walk's landing-craft step-in ('craft_step_in':
# the walk node within 1.0 m in x / z) and its 'use' distance (CRAFT_USE_M in x / z) looked at x / z only -> they walked at the boat's entry 16 m below,
# 'STUCK ... knee ray hit 0.42 m' at the gallery rail (293.9, 67.6, 967.0), JUMPSTUCK jumped it, fell to the sea (y 66.9 -> 54.9), 'BOARD end: craft
# entry not reachable', 'SWIM ... no objective -> land 494 m' - dead after ~2 min in the water (01:33:52 / 01:34:07 / 01:34:11 / 01:34:38). RULE [D]
# (switch craftlevel): a man whose floor is more than CRAFT_LEVEL_DY ABOVE the walk node's floor (the deck node by the boat) neither steps in nor
# presses 'use' - he walks the deck route to that node first (also at the driver's stern point and inside an entry's 3D radius). Below it is fine:
# after the step-in he stands in the boat, ~1.5 m under the deck node (review s8t348: a two-sided test would have stopped men in the boat). A man
# standing on ship deck nodes none of which is within CRAFT_LEVEL_DY of that node's floor (a lower sponson) walks there too (craft_offlevel); in the
# boat he stands on no ship node. No straight-line fallback on that walk: without a deck path the boarding fails.
CRAFT_LEVEL = _sw.flag("craftlevel", True)
CRAFT_LEVEL_DY = 1.0       # [D] floor difference (m) that still counts as the walk node's floor (deck links rise at most 1 m)
LADDER_PITCH_S = 3.0       # [D] v59o descent mode 2 (USER s8t20: 'looking straight down and pressing W'): look down this long, then W + look down.
                           # lookY +1 = 30 deg/s [V REFERENCE 3.2] -> level to straight down ~3 s (the old mode 0 pressed W at once = barely tilted)
LADTRACE_S, LADTRACE_MAX = 0.5, 1500   # [D] v59s ladder approach trace (per bot near a ladder, every 0.5 s, capped per run)
LADDER_ROSE_M = 1.0        # [D] v59q: a descent counts as rising only above this (was 0.4)
LADDER_BAD_N = 2           # [D] v59q: rises of one mode on one ladder before it is not used there
# v59x LADDER FACE (USER s8t28: 'lets go back to Midway and the ladder issue'). FACTS [V standardMesh.rfa + deck_shokaku.bin + tools/ladderaxis.py]: a
# ship ladder's collision mesh is one vertical plane 0.62 m wide, 0.04 m thick; on all 18 Shokaku ladders the UPPER floor lies on the +normal side
# and (where only one side has floor at the foot) the foot floor on the -normal side; #5 / #6 / #12 / #15 / #16 / #17 have foot floor on both
# sides. Bots aimed at the centre from wherever the path arrived (s8t23 #12: 1.4-2.3 m off, no latch). [D]: an UP climb first walks to the point
# LADDER_FRONT_M in front of the plane on the -normal side (within LADDER_ALIGN_M, at most LADDER_ALIGN_S), then faces +normal and presses W with
# the view up; a back-off re-aligns. Ladders without 'normal' (naval.json before ladderaxis) keep the old centre aim.
LADDER_FRONT_M, LADDER_ALIGN_M, LADDER_ALIGN_S = 0.6, 0.3, 8.0   # v59z5: 8 s for the follower approach (was 6)
# v59z2 (USER s8t32: 'They still pause for a second or two before going down - they should go straight down the ladder. no bot should idle on a
# ladder' + screenshot: a bot that came down then ran into the wall and in a circle). FACTS s8t32: 6 descents, each 3.3-3.6 s, the bot motionless
# at the top for the 3 s look-down (LADDER_PITCH_S; the view pitch rate is clamped to 30 deg/s [V REFERENCE body+0x2B8]); bot57 after #12 down:
# heading -66 -> -102 -> -111 at the foot of #11, moved 0.03 m in 2.5 s (DECKBLOCK) - it came off the ladder facing it and turned while
# pushing. [D]: the look-down happens WHILE walking the last PREPITCH_M of the deck path to a down ladder (W + view down toward the next path
# point), the descent waits only for what is left of LADDER_PITCH_S; after a descent the bot first turns in place toward its next path point
# (POST_TURN_DEG, at most POST_TURN_S) with the view coming up.
PREPITCH_M, POST_TURN_DEG, POST_TURN_S = 6.0, 35.0, 1.2
# v59z3 (USER s8t33 + screenshot: 'The climb up fails because the bot is moving too fast past the ladder, and turns into it's direction past the
# ladder'). FACTS s8t33 bot62 Shokaku #12: 'aligned 0.24 m from the front point after 0.2 s' - 0.2 s later it was 1.06 m off heading -102
# (running past), then circled to the plane's +normal side (off +1.03 m, i.e. BEHIND the ladder) and pushed there 8 s toward the aim point
# centre + 2 m * normal (FAILED after 12 s; same after the back-off). [D]: inside LADDER_APPROACH_M of the front point the bot walks (Walk key,
# ctlx 12/13), turning before moving; it starts climbing only when within LADDER_ALIGN_M, slower than LADDER_STILL_MS and facing the plane
# within LADDER_FACE_DEG (else it stands and turns); a climbing bot that is not rising and is past the plane (> LADDER_PAST_M along the normal) or
# more than LADDER_SIDE_M to the side goes back to the front point instead of walking round the ladder.
LADDER_APPROACH_M, LADDER_STILL_MS, LADDER_FACE_DEG, LADDER_PAST_M, LADDER_SIDE_M = 1.5, 0.8, 20.0, 0.05, 0.7
# v59z4 (USER s8t34 + screenshot: 'this bot went down, back up, back down, paused, then back up the ladder. Another bot has joined him as well.
# They're in a loop'). FACTS s8t34: (1) Shokaku #10 bot1 / bot25: 'up: 8.5 -> 12.5' then at once 'on the ladder at floor 12.5 -> DOWN' -
# the up test passes at the path's top floor (11.8) - 0.6 while the bot still hangs on the ladder (mesh top 13.56); its plan changed (the
# 4 s 'lad_cd' lived in the plan dict), the new plan's goal (11.8) lay below the bot's floor -> DOWN the whole ladder, then up again;
# (2) my own approach / face turning (s8t33 change) SPUN in place: bot34 Fletcher #1 stood 0.5-1.4 m from the front point, 0.0 m/s, heading
# sweeping -1 -> -45 -> -93 -> +169 deg, 'align timeout' x10 (60 s), then up in 0.7 s; #12 bot25 the same 3x. [D]: after an UP the bot STEPS
# OFF (W toward LADDER_STEP_M beyond the ladder, view level) until it is off the ladder zone (max LADDER_STEP_S); the ladder cool-down is kept
# per bot; on a ladder with the goal at the top floor (within 0.6 m) and the bot at / above it -> up (step off), never down; the last 1.5 m are
# walked by the normal mover with the Walk key (no own turning); at the front point a fast bot only stops; aim point centre + LADDER_AIM_M.
LADDER_STEP_M, LADDER_STEP_S, LADDER_AIM_M = 1.0, 1.5, 0.5
# s8t363 LADFLOOR (USER 2026-12-07 Wake test: 'a ladder loop on the Shokaku carrier'). FACTS [V Wake log 18:51:20-18:51:47]: bot36 (BOARD
# Daihatsu) walked 27 s on the top deck (floor 11.6) round the tops of #12 (8.64..13.04) and #11 (6.26..10.23, floor 8.6 deck): DECKWALK
# 'next (-13.0,8.6,-64.5)' / '(-13.5,8.6,-63.0)' = points of the 8.6 deck BELOW him, CIRCLE -547 deg in 12 s, DECKBLOCK, BOARD re-plans; LADTRACE
# #11 65 + #12 63 (bot29 37 + 41, bot37 34 + 21); never 'on the ladder -> DOWN' until 18:51:47. Cause [V naval.json + deck_shokaku.bin]: #12's
# foot node (-13.50,8.62,-60.00) lies 0.50 m (xz) from its top node (-13.00,11.57,-60.00); walk_deck's reached-point rule popped points by xz
# alone (< 0.9 m) -> at the top the foot was 'reached' at once, then every 8.6-deck point under him -> no walk-pitch into the hatch, a plain
# walk on the top deck toward points below. RULE [D]: a path point is reached only on the bot's own floor (|point y - floor| <= LADFLOOR_DY;
# deck floors joined by ladders are >= 1.2 m apart - ladder_links) -> the foot stays the target and the walk-pitch walk drops into the hatch
# (switch ladfloor; 0 = as before)
LADFLOOR_ON = _sw.flag("ladfloor", True)
LADFLOOR_DY = 1.0
# v59z5 (USER s8t35: 'Lets do it' - the plan: precise positioning with the DLL per-frame follower, one controller owns the bot, give-up rule, a
# ladder test). FACT s8t35: v59z4 handed the last 1.5 m to the brain mover, which stops within ARRIVE_M 1.0 m (move.py) -> bot33 (Fletcher #1)
# and bot9 (Shokaku #12) stood 0.5-0.9 m short, 0.0 m/s, 'align timeout' every 6 s for 60+ s. DLL 'wp' (REFERENCE 5): per-frame follower, turns
# from the body heading, throttle only when facing the point, advances on reaching a point (r >= 0.05), stops at the end of the list. [D]: from
# LAD_WP_NEAR_M the bot gets wp [front point, P1 = centre - LAD_P1_M * normal] (r LAD_WP_R, Walk key in the last 1.5 m): it stops on the front
# point, turns to P1 and walks square-on into the plane; contact = LAD_TOUCH_A along the normal and |side| < LAD_TOUCH_LAT -> wp off, W + view
# up; no rise in LAD_RISE_S or no contact in LADDER_ALIGN_S = a failure: the first -> again from the front point, the second (same bot, same
# ladder) bans the ladder's deck link team-wide for LAD_BAN_S (the deck path then uses another ladder / stairs).
LAD_WP_NEAR_M, LAD_P1_M, LAD_WP_R, LAD_TOUCH_A, LAD_TOUCH_LAT, LAD_RISE_S = 3.0, 0.15, 0.15, (-0.5, 0.05), 0.2, 3.0   # v59z6: lateral 0.3 -> 0.2
# v59z6 (s8t36 LADDER TEST, 4.3 min, 9 bots): Shokaku 15 ladders first-try 69 of 84 (#3 6/6, #9 6/6, #16 2/2, #17 1/1, #4 / #7 / #13 / #14 5-6 of
# 6-7, #8 6/9, #11 7/11, #12 4/7, #15 3/5, #5 1/5); destroyers poor (Fletcher #1 7/32, Hatsuzuki #0 5/60, #1 3/18 incl. bans). Failures: 'off the
# ladder line' 113 (e.g. Shokaku #8: contact at side -0.28, then side +0.74 within 1 s = the bot slid along the 0.62 m plane: the climb aimed at
# the ladder centre + 0.5 m, a diagonal push from an edge contact), 'no contact in 8 s' 7 (Hatsuzuki #0 bot32: 6 s motionless 0.45 m from the
# front point, 0.98 m in front of the plane, heading constant - the follower did not drive it). [D]: contact needs |side| < 0.2 m; the climb
# heading is the plane normal with half the side offset corrected (aim = the bot's own line + 2 m along the normal); a bot that stands still
# (< LAD_STILL_MS) for LAD_STALL_S within 1.5 m of the front point and in front of the plane (side < 0.45 m) pushes straight in from there.
LAD_STILL_MS, LAD_STALL_S = 0.2, 1.5
# v59z7 (s8t37 LADDER TEST 2): Shokaku 67/78 first try (86 %; #12 8/8, #3 #7 #8 #9 #10 #13 #16 all 100 %, #5 0/3, #4 4/6, #11 6/9); destroyers
# Fletcher #1 7/30, Hatsuzuki #0 3/36, #1 2/26 - 'off the ladder line' right after contact (e.g. bot31 Hatsuzuki #0: contact side +0.08, within
# 1 s side +0.83). The destroyers stood still (SHIP spd 0.0, held for the landing craft) -> not pose lag. [V deck_*.bin]: every destroyer ladder
# and Shokaku #5 has foot floor on BOTH sides (a free-standing ladder, nothing behind it); the one-sided (against a wall) ladders pass. [D]: until
# the bot rises, the push into the plane is done by the DLL per-frame follower (wp to centre + LAD_PUSH_M * normal on the centre line, Walk key
# held, view up via ctl lookY) instead of the brain's 10 Hz heading loop at run speed; on the first rise the follower stops and W + view up go on.
LAD_PUSH_M = 0.6
LATCH_XZ, LATCH_DY = 0.7, 0.3
# v59z9 (s8t39 LADDER TEST 4, 6.8 min): Shokaku 100/104 first try (96 %: 15 ladders 100 %, #12 6/9, #5 1/2) - meets the bar; destroyers
# Fletcher #1 40/76, Hatsuzuki #0 5/49, #1 6/33, but 12/13 in test 3 when they stood still. FACT: the destroyers drove from ~01:42 (SHIP spd up
# to 27 m/s, rate up to 10.8 deg/s); failures peaked in that minute (52 failed tries vs 9 ups). On a moving ship the world points sent to the
# DLL follower and the ship-local positions from the brain's ship pose are off by speed x latency (27 m/s x 0.1 s = 2.7 m). [D]: on a ship moving
# faster than MOVE_SHIP_MS or turning faster than MOVE_SHIP_DPS no position-based ladder steps: the mover walks to within LAD_MOVE_NEAR_M of the
# front point, then W + view up along the ladder normal (a heading from the ship's own heading - correct whatever the position lag), no
# contact / 'off the line' tests; a failure = no rise in LAD_MOVE_RISE_S.
MOVE_SHIP_MS, MOVE_SHIP_DPS, LAD_MOVE_NEAR_M, LAD_MOVE_RISE_S = 1.0, 1.5, 1.2, 5.0   # [D] v59z8: a bot this close to a ladder centre, off every deck floor by more than LATCH_DY, hangs on it
LAD_FAILS_BAN, LAD_BAN_S = 2, 60.0
# s8t364 LADROUND + LADBAN (USER 2026-12-07 Wake test, findings sweep). FACTS [V log bf42brain_20261207_221658]: bot29 came up Shokaku #11 at
# 21:59:18, walked along x -13.0 to #12's foot and started 'climb 8.6 -> 11.6: to the front point (-13.97,-60.00)' standing at +0.42 along the
# normal (BEHIND the ladder plane, normal (+1,0)); the follower pushed him straight at the front point through the ladder: 'up try 1 failed: no
# contact in 8 s (1.02 m from the front point, +0.42 along, +0.01 side)' every 8 s from 21:59:28 to 22:00:48, 'LADDER BAN Shokaku #12 for 60 s'
# 5x, STILL 20 / 50 / 80 s, BOARD 'time limit after 99.8 s'. The ban blocked #12's link nodes, but the re-plan's detour refusal ('deck_detour_refused':
# blocked path > 2 x + 15 m of the free one) took the free path through #12 again at once. (#12 itself works: 10 of 16 climbs this round, 11 of 11
# at 18:48.) RULES [D]: LADROUND - an up approach that starts more than LAD_ROUND_A behind the plane first walks to a deck point beside the ladder
# (half its width + LAD_ROUND_M to the side with deck under it), then the old front-point approach with a fresh align clock (switch ladround);
# LADBAN - the detour refusal never brings back a path that climbs a ladder banned now (switch ladban); 0 = as before
LADROUND_ON = _sw.flag("ladround", True)
LADBAN_ON = _sw.flag("ladban", True)
LAD_ROUND_A, LAD_ROUND_M, LAD_ROUND_REACH = 0.05, 0.6, 0.45
LT_REACH_M, LT_LEG_S, LT_START_S = 0.8, 45.0, 15.0   # [D] v59z5 ladder test: goal reached within (xz, same floor) / leg time limit / start after the brain start
LCL_KEEP_S = 3.0   # [D] v59z: a ladder climb state is kept this long for the same soldier across plan changes
LADDER_LY = -1.0          # [U] lookY while climbing (pitch up = negative, by the 'gun down = +' rule of gunner.py)

# s8t382 PLANEGUNAIM (USER BoB quick test 23:55: 'JU88 gunners don't seem to be shooting'. FACTS [V bf42brain.log]: bot50 'SEATED Ju88A: wanted gunner, game gave gunner (gun yes)' at the Axis runway, then no line for him at all; 0 CRAFTGUN lines this round and the round before; [V code] craft_tick adopted a seated man only with a craft BOARD plan, a craft on a ship, a plane's PILOT or any seat of a transport - a bomber gunner who boarded on a runway (crew.py board path) went to pull_tick 'native_seat_idle', i.e. the game's AI ran his gun until s8t379 OBJNONATIVE took the game AI off BoB / Coral Sea). RULE [D]: a brain bot in a plane's gun seat (gun fields + limits) is adopted too, so the craft-gun branch (gunner.py: enemy planes in reach first, lead) aims and fires it. Switch planegunaim.
try:
    from . import switches as _swpg
    PLANEGUNAIM_ON = _swpg.flag("planegunaim", True)
except Exception: PLANEGUNAIM_ON = True
class Naval:
    def __init__(self, ctx, crew, here, level):
        if np is None: raise ImportError("numpy not found (Python site-packages nor BF42AI/pylib)")
        self.ctx, self.crew, self.veh = ctx, crew, crew.veh
        md = os.path.join(here, "Maps", level); self.ok = False
        self._lcl = {}; self._gpl = {}; self._pd = {}; self._post = {}; self._lcd = {}; self._step = {}; self._lfail = {}
        # v59z: kept climb states, ladder_guard scratch plans; v59z2: pre-pitch start, post-descent turn; v59z4: cool-down, step-off; v59z5: failures per (ship, ladder, bot)
        self.ladtest_load(here, level)
        try:
            self.nd = json.load(open(os.path.join(md, "naval.json"))); self.ok = True
        except (OSError, ValueError) as e:
            self.nd = {"ships": {}, "ships_on_map": []}; ctx.log(f"NAVAL no naval.json for {level} ({e!r}) - ships not brain-driven")
        self.water = float(self.nd.get("water_level") or 0.0); self.world = float(self.nd.get("world") or 1024.0)
        self.sea = None
        try:
            b = zlib.decompress(open(os.path.join(md, "sea.bin"), "rb").read())
            if b[:6] == b"BFSEA1":
                side, cell, wl = struct.unpack_from("<iff", b, 6)
                self.sea = np.frombuffer(b, "<f4", side * side, 18).reshape(side, side); self.cell = cell; self.side = side
        except (OSError, ValueError, zlib.error) as e: ctx.log(f"NAVAL no sea.bin ({e!r})")
        self.md = md; self.decks = {}; self.grids = {}; self.st = {}; self.nogo = {}   # nogo: (bot, root) -> time a deck walk failed
        self.reach = {}; self.pulled = {}; self.pull_for = {}; self.post_t = 0.0; self.out_log = set()   # v59c ship posts
        self.lctwalk = LCTWALK_ON   # s8t455
        self.craft_board = {}; self.released = {}; self.aa_quota = {}; self.lcvp_t = {}; self.still = {}; self.watch = {}   # v59e craft boarding
        self.plane_team = {}; self.sp_sol = {}; self.sp_fix = {}; self.sp_used = []; self.blk = {}   # blk: ship root -> {deck node: expiry} (v59g learned obstacles)   # v59f spawn fix: bot -> (soldier, first seen) / (tries, last t, target) / recent targets
        cal = {}
        for nm in ("vehcal_bf1942.json",):
            try: cal = json.load(open(os.path.join(here, nm)))
            except (OSError, ValueError): pass
        self.vcal = cal
        ctx.naval = self   # gunner / crew lookups
        self.air = self.ferry = None   # v59z11 step 8 planes + landing-craft ferry (brainlib/air.py, brainlib/ferry.py)
        self.sub = None   # v59z60 submarines (brainlib/sub.py, attached by bf42brain.py once the level / mod is known)
        try:
            from brainlib.air import Air; self.air = Air(ctx, self, here, level)
        except Exception as e_: ctx.log(f"AIR init failed {e_!r} - planes hold")
        try:
            from brainlib.ferry import Ferry; self.ferry = Ferry(ctx, self, here, level)
        except Exception as e_: ctx.log(f"FERRY init failed {e_!r} - landing craft hold")
        self.wfall = None   # v59z190 Wasserfall launcher + rocket (brainlib/wfall.py)
        try:
            from brainlib.wfall import Wasserfall; self.wfall = Wasserfall(ctx, self)
        except Exception as e_: ctx.log(f"WFALL init failed {e_!r}")
        def _sw(m):   # v59m: DLL v103w (armed / busy / err); v59n: a busy / err reply gives the try back (s8t17: 2 of 3 tries were 'busy')
            ctx.log(f"SEATWATCH reply {m.strip()}")
            if "busy" in m or "err" in m: ctx.stats["seatwatch_sent"] = max(0, ctx.stats.get("seatwatch_sent", 0) - 1)
        ctx.on("seatwatch ", _sw)
        ctx.on("place ", lambda m: ctx.log(f"SPAWNFIX reply {m.strip()}"))   # v59f: DLL v103p place reply (path 1 physics / 2 matrix, from -> now)
        if self.ok:   # v59e: load every on-map ship deck now (components ~0.05 s each), not in the middle of a tick
            for s_ in self.nd.get("ships_on_map") or []:
                t0_ = time.perf_counter(); d_ = self.deck(s_["tpl"])
                if d_ is not None and _csr is not None: self.deck_csr(s_["tpl"])   # v59h2: path graph built now, not mid-tick
                if d_ is not None: ctx.log(f"NAVAL deck {s_['tpl']}: {len(d_[0])} nodes, {len(np.unique(d_[5]))} pieces, loaded in {time.perf_counter() - t0_:.2f} s{' (C Dijkstra)' if _csr is not None else ' (Python A*)'}")
        if self.ok:
            ctx.log(f"NAVAL {level}: water {self.water} world {self.world} sea {'%dx%d cells of %.0f m' % (self.side, self.side, self.cell) if self.sea is not None else 'none'}"
                    f" ships {sorted(self.nd['ships'])} on map {[(s['mode'], s['team'], s['tpl']) for s in self.nd.get('ships_on_map') or []]}")
        if DECK_LEARN_ON and self.ok:   # s8t361 DECKLEARN (rules at DECK_LEARN_ON): the learned bad deck links of earlier rounds
            try:
                D_ = self._dl_data(); nl_ = {k: len(s_.get("links") or []) for k, s_ in D_["ships"].items() if s_.get("links")}
                ctx.log(f"DECKLEARN {sum(nl_.values())} learned bad deck links {nl_}, {sum(len(s_.get('cand') or []) for s_ in D_['ships'].values())} candidates ({DECK_LEARN_FILE})")
            except Exception as e_: ctx.log(f"DECKLEARN load failed {e_!r}")
    # ------------------------------------------------------------------ facts
    def role(self, v): return SHIP_ROLE.get(v.get("vtype"))
    def is_ship(self, v): return bool(v) and self.role(v) is not None
    def sd(self, v): return (self.nd.get("ships") or {}).get((v.get("name") or "").lower()) or {}
    def depth(self, x, z):
        if self.sea is None: return 99.0
        i, j = (math.floor(x / self.cell), math.floor(z / self.cell)) if SHIPARC_ON else (int(x / self.cell), int(z / self.cell))   # s8t369 SHIPARC: floor (off the map = -99)
        if i < 0 or j < 0 or i >= self.side or j >= self.side: return -99.0   # off the map = never go
        return float(self.sea[j, i])
    def draft(self, v):
        k = self.sd(v).get("keel_y")
        if k is None: return 6.0   # [D] unknown hull
        if v.get("vtype") == "VTSubmarine": return max(0.5, -k + 1.2)   # v59z62 (sim: a Gato at 10.5 m 'needed' 20 m of water -> GROUND GUARD circling): a sub's
        # routes / ground guard use its SURFACED draft (root 1.2 m down [V s8t120]); sub.post keeps the keel off the floor when submerged
        y = v.get("y")
        return max(0.5, self.water - (y + k)) if y is not None else max(0.5, -k)
    def need(self, v): return self.draft(v) + DEPTH_MARGIN_M
    def axes(self, v):
        n = math.hypot(v["fx"], v["fz"]) or 1.0; fx, fz = v["fx"] / n, v["fz"] / n
        return fx, fz, fz, -fx   # forward, right = (fz, -fx) (REFERENCE 3.2 / crew.entry_point)
    def to_local(self, v, x, y, z):
        fx, fz, rx, rz = self.axes(v); dx, dz = x - v["x"], z - v["z"]
        return (dx * rx + dz * rz, y - v["y"], dx * fx + dz * fz)
    def to_world(self, v, lx, lz):
        fx, fz, rx, rz = self.axes(v)
        return (v["x"] + rx * lx + fx * lz, v["z"] + rz * lx + fz * lz)
    def ships_now(self):
        """v59z14: the ships of the current vehicle list (rebuilt when vehicles.py replaces the list, every 0.5 s) - s8t43 profile: on_ship ran
        118x per tick over every vehicle (5.0 M is_ship calls in 82 s)"""
        vv = self.veh.v
        if getattr(self, "_ships_src", None) is not vv: self._ships_src = vv; self._ships = [v for v in vv.values() if self.is_ship(v) and v.get("y") is not None]
        return self._ships
    # ------------------------------------------------------------------ s8t466 SWIMHULL: swim round a ship's hull (rules at HULL_SWIM_ON)
    @staticmethod
    def _seg_box(ax, az, bx, bz, x0, x1, z0, z1):
        """t (0..1) where segment a->b enters the open box, or None when it misses it (0 when a is inside)"""
        t0, t1 = 0.0, 1.0
        for p, q0, q1, d in ((ax, x0, x1, bx - ax), (az, z0, z1, bz - az)):
            if abs(d) < 1e-9:
                if p <= q0 or p >= q1: return None
                continue
            ta, tb = (q0 - p) / d, (q1 - p) / d
            if ta > tb: ta, tb = tb, ta
            t0, t1 = max(t0, ta), min(t1, tb)
            if t0 >= t1: return None
        return t0
    def hull_detour(self, x, z, gx, gz):
        """-> (ship, [(wx, wz), ...] legs before the goal) for the first ship hull (naval.json extent + HULL_SWIM_M) the straight swim x,z -> gx,gz runs
        into, or None. The legs: out of the box sideways when he is inside it, then the shortest way over the corners of the box grown HULL_SWIM_D more"""
        best = None
        for v in self.ships_now():
            if abs(v["x"] - x) > HULL_SWIM_R or abs(v["z"] - z) > HULL_SWIM_R or not self.veh.alive(v): continue
            e = self.sd(v).get("extent")
            if not e or not e.get("x") or not e.get("z"): continue
            M = HULL_SWIM_M; x0, x1, z0, z1 = e["x"][0] - M, e["x"][1] + M, e["z"][0] - M, e["z"][1] + M
            p = self.to_local(v, x, 0.0, z); g = self.to_local(v, gx, 0.0, gz)
            if x0 < g[0] < x1 and z0 < g[2] < z1: continue   # the goal is at / on this ship: not this rule's business
            t = self._seg_box(p[0], p[2], g[0], g[2], x0, x1, z0, z1)
            if t is not None and (best is None or t < best[0]): best = (t, v, (x0, x1, z0, z1), (p[0], p[2]), (g[0], g[2]))
        if best is None: return None
        _, v, (x0, x1, z0, z1), (px, pz), (gx_, gz_) = best; D = HULL_SWIM_D; e_ = 0.01
        lead = []
        if x0 < px < x1 and z0 < pz < z1:   # in the box (pressed to the hull): straight out to the nearest side of the corner box first
            s_ = min((px - x0, 0), (x1 - px, 1), (pz - z0, 2), (z1 - pz, 3))[1]
            px, pz = (x0 - D, pz) if s_ == 0 else (x1 + D, pz) if s_ == 1 else (px, z0 - D) if s_ == 2 else (px, z1 + D)
            lead = [(px, pz)]
        nodes = [(px, pz), (x0 - D, z0 - D), (x1 + D, z0 - D), (x1 + D, z1 + D), (x0 - D, z1 + D), (gx_, gz_)]
        vis = lambda a, b: self._seg_box(a[0], a[1], b[0], b[1], x0 + e_, x1 - e_, z0 + e_, z1 - e_) is None
        dist = {0: 0.0}; prev = {}; todo = set(range(len(nodes)))
        while todo:
            k = min((k for k in todo if k in dist), key=lambda k: dist[k], default=None)
            if k is None or k == 5: break
            todo.discard(k)
            for j in todo:
                if vis(nodes[k], nodes[j]):
                    d = dist[k] + math.hypot(nodes[j][0] - nodes[k][0], nodes[j][1] - nodes[k][1])
                    if d < dist.get(j, 1e18): dist[j] = d; prev[j] = k
        if 5 not in dist: return None
        legs, k = [], prev.get(5)
        while k is not None and k != 0: legs.append(nodes[k]); k = prev.get(k)
        legs = lead + legs[::-1]
        if not legs: return None
        return v, [self.to_world(v, lx, lz) for lx, lz in legs]
    def hull_restore(self, pl):
        """the real swim target back in pl['target'] (the other swim rules work on it), unless something else set a new target meanwhile"""
        if pl.get("sx_hull"):
            if pl.get("target") == pl.get("sx_hwp"): pl["target"] = pl["sx_hgoal"]
            pl["sx_hull"] = False
    def hull_apply(self, i, b, pl, now):
        """steer a swim-exit plan round a ship's hull: pl['target'] = the next leg, the real target kept in pl['sx_hgoal'] (hull_restore)"""
        if not HULL_SWIM_ON or not pl.get("target"): return
        g = tuple(pl["target"]); c = pl.get("sx_hpath")
        if c is None or c[2] != g or now - c[0] >= HULL_SWIM_S:
            try: r = self.hull_detour(b["x"], b["z"], g[0], g[1])
            except Exception as e_:
                r = None; self.ctx.inc("swim_hull_exc")
                if self.ctx.rn("swim_hull_exc") <= 3: self.ctx.log(f"SWIMHULL exception {e_!r}")
            c = pl["sx_hpath"] = [now, list(r[1]) if r else [], g]
            if r is not None and not pl.get("sx_hlog"):
                pl["sx_hlog"] = True; self.ctx.inc("swim_hull_route")
                if self.ctx.rn("swim_hull_route") <= 40:
                    lz_ = self.to_local(r[0], r[1][-1][0], 0.0, r[1][-1][1])[2]
                    self.ctx.log(f"SWIMHULL bot{i} at ({b['x']:.1f},{b['z']:.1f}): {r[0].get('name')} lies between him and ({g[0]:.1f},{g[1]:.1f}) -> {len(r[1])} leg(s) round its "
                                 + ("bow" if lz_ > 0 else "stern") + " by " + " ".join(f"({q[0]:.0f},{q[1]:.0f})" for q in r[1]))
        while c[1] and math.hypot(c[1][0][0] - b["x"], c[1][0][1] - b["z"]) < HULL_SWIM_NEAR_M: c[1].pop(0)   # a leg reached: on to the next
        if not c[1]: return
        wp = c[1][0]
        pl["sx_hgoal"] = pl["target"]; pl["target"] = pl["sx_hwp"] = wp; pl["sx_hull"] = True; self.ctx.inc("swim_hull_ticks")
    def on_ship(self, b):
        """the ship whose hull box (ship-local, +2 m) contains this bot, else None. v59z14: cached in the row dict (bot rows are rebuilt every state
        packet, vehicle rows every vehicle poll) for the current ship list"""
        if b.get("x") is None: return None
        c_ = b.get("_onship")
        if c_ is not None and c_[0] is self.veh.v and c_[1] == (b["x"], b.get("y"), b["z"]): return c_[2]
        r_ = self._on_ship(b); b["_onship"] = (self.veh.v, (b["x"], b.get("y"), b["z"]), r_); return r_
    def _on_ship(self, b):
        for v in self.ships_now():
            if abs(b["x"] - v["x"]) > 160 or abs(b["z"] - v["z"]) > 160: continue
            ex = self.sd(v).get("extent")
            if not ex: continue
            lx, ly, lz = self.to_local(v, b["x"], b.get("y", v["y"]), b["z"])
            if ex["x"][0] - 2 <= lx <= ex["x"][1] + 2 and ex["z"][0] - 2 <= lz <= ex["z"][1] + 2 and ex["y"][0] - 1 <= ly <= ex["y"][1] + 2: return v
        return None
    def ship_of_seated(self, i):
        for v in self.veh.v.values():
            if self.is_ship(v) and i in (v.get("crew") or []): return v
        return None
    # ------------------------------------------------------------------ deck graph (boarding walks)
    def deck(self, tpl):
        if tpl in self.decks: return self.decks[tpl]
        d = None
        try:
            b = zlib.decompress(open(os.path.join(self.md, f"deck_{tpl}.bin"), "rb").read())
            if b[:5] == b"BFDK1":
                n, g, ni = struct.unpack_from("<ifI", b, 5); o = 17
                N = np.frombuffer(b, "<f4", 3 * n, o).reshape(n, 3); o += 12 * n
                F = np.frombuffer(b, np.uint8, n, o); o += n
                P = np.frombuffer(b, "<i4", n + 1, o); o += 4 * (n + 1)
                I = np.frombuffer(b, "<i4", ni, o)
                LL = self.ladder_links(tpl, N); C = self.components(N, P, I, LL); d = (N, F, P, I, LL, C, np.bincount(C, minlength=len(N))[C], self.clearance(P, I), self.grid(N))
        except (OSError, ValueError, zlib.error) as e: self.ctx.log(f"NAVAL deck {tpl}: {e!r}")
        self.decks[tpl] = d; return d
    def clearance(self, P, I):
        """v59h: grid steps (0.5 m, capped 3) from each deck node to the nearest node with fewer than 8 deck links (a wall, rail, gun or deck edge
        next to it: the 0.5 m grid links all 8 neighbours on open floor [V navalgen / worldnav.Zone.graph]). FACT s8t7: the deck graph puts nodes
        right against walls (nodes need only headroom; links only fail where a ray crosses a face), so shortest paths hug walls and the soldier
        body (radius > 0) catches them - DECKBLOCK at points 2.5 m+ from any floor edge (Shokaku 40 of 63)."""
        n = len(P) - 1; deg = np.diff(P); dist = np.where(deg < 8, 0, 3).astype(np.int8)
        src = np.repeat(np.arange(n), deg); dst = I.astype(np.int64)
        for k in (1, 2):
            near = np.zeros(n, bool); near[dst[dist[src] == k - 1]] = True
            dist[near & (dist > k)] = k
        return dist
    def components(self, N, P, I, LL):
        """v59e: connected-component label per deck node (deck links + ladder links; min-label propagation with root hooking, ~0.05 s for 78k
        nodes) - s8t4 FACT: the Enterprise driver entry's NEAREST node lies in a 67-node bridge piece with no link to the 51k-node deck every soldier
        spawn point stands on, while deck nodes of that big piece lie inside the entry's 9 m radius -> walk targets are chosen per component"""
        n = len(N); src = np.repeat(np.arange(n, dtype=np.int64), np.diff(P).astype(np.int64)); dst = I.astype(np.int64)
        ex = [(a, w) for a, l in LL.items() for w, _ in l]
        if ex: src = np.concatenate([src, np.array([a for a, _ in ex], np.int64)]); dst = np.concatenate([dst, np.array([w for _, w in ex], np.int64)])
        lab = np.arange(n, dtype=np.int64)
        for _ in range(200):
            m = lab.copy(); a = lab[src]; c = lab[dst]
            np.minimum.at(m, c, a); np.minimum.at(m, a, c); np.minimum.at(m, dst, a); np.minimum.at(m, src, c)
            for _ in range(6): m = m[m]
            if np.array_equal(m, lab): break
            lab = m
        return lab
    def grid(self, N):
        """v59k: 2 m x / z buckets of deck nodes -> {(ix, iz): node array} (s8t12 FACT [V bf42profile.txt]: entry_node 48559 calls 35.5 s and
        bot_node 52229 calls 7.8 s of 73 s brain time - full scans of up to 78k nodes; the brain process took a CPU core -> game stutter)"""
        ix = np.floor(N[:, 0] / 2.0).astype(np.int64); iz = np.floor(N[:, 2] / 2.0).astype(np.int64); g = {}
        order = np.lexsort((iz, ix)); ks = np.stack([ix[order], iz[order]], 1)
        if len(order):
            cut = np.nonzero(np.any(ks[1:] != ks[:-1], axis=1))[0] + 1
            for a, b in zip(np.concatenate([[0], cut]), np.concatenate([cut, [len(order)]])): g[(int(ks[a, 0]), int(ks[a, 1]))] = order[a:b]
        return g
    def near_idx(self, d, x, z, r):
        """deck node indices within the 2 m buckets covering a circle of radius r around ship-local (x, z) (a superset - callers test distance)"""
        g = d[8]; out = [g[k] for k in ((i, j) for i in range(int(math.floor((x - r) / 2.0)), int(math.floor((x + r) / 2.0)) + 1)
                                       for j in range(int(math.floor((z - r) / 2.0)), int(math.floor((z + r) / 2.0)) + 1)) if k in g]
        return np.concatenate(out) if out else np.zeros(0, np.int64)
    def bot_node(self, d, p):
        """deck node a soldier at ship-local p (floor = y - 1) stands on: among the nodes within 1.5 m the one of the LARGEST piece (sim: walking the
        Enterprise hangar the nearest node flipped to a 1-node piece and the walk failed), else the nearest within 3 m -> index or None"""
        mk = (id(d), round(p[0] * 4), round(p[1] * 4), round(p[2] * 4)); bm = self.__dict__.setdefault("_bnode", {}); tn = time.time()   # s8t53 audit (FACT s8t53 profile: bot_node 26785 calls / 201 ticks = 1.19 s of 6.98 s, mostly the same bot position re-tested for every craft / seat entry in want_board): memo per 0.25 m position for 0.5 s
        if bm.get("_t", 0.0) < tn - 0.5: bm.clear(); bm["_t"] = tn
        if mk in bm: self.ctx.inc("bot_node_memo"); return bm[mk]
        bm[mk] = r_ = self._bot_node(d, p); return r_
    def _bot_node(self, d, p):
        N, Z = d[0], d[6]; cand = self.near_idx(d, p[0], p[2], 3.0)   # v59k: bucket lookup instead of a full scan
        if not len(cand): return None
        q = N[cand]; dd = (q[:, 0] - p[0]) ** 2 + (q[:, 2] - p[2]) ** 2 + 4.0 * (q[:, 1] - (p[1] - 1.0)) ** 2
        near = np.nonzero(dd <= 2.25)[0]
        if len(near): return int(cand[near[np.argmax(Z[cand[near]] * 1000.0 - dd[near])]])
        k = int(np.argmin(dd)); return int(cand[k]) if dd[k] <= 9.0 else None
    def entry_node(self, tpl, bl, epos, rad):
        """v59e: ship-local walk target for an entry: the deck node in the bot's OWN component (bl = the bot's ship-local position) whose standing
        point (floor + 1 m, the soldier height the 'use' check compares [V board_walk]) is nearest the entry, if inside 0.85 x radius - 0.4 m [D]
        -> (x, floor y, z) or None"""
        d = self.deck(tpl)
        if d is None: return None
        N, F, P, I, LL, C = d[:6]
        k = self.bot_node(d, bl)
        if k is None: self.ctx.inc("deck_far"); return None
        ck = (tpl, int(C[k]), round(epos[0] * 2) / 2, round(epos[1] * 2) / 2, round(epos[2] * 2) / 2, rad)   # v59k: per piece + entry (0.5 m)
        ec = self.__dict__.setdefault("_ecache", {}); hit = ec.get(ck)
        if hit is not None and time.time() - hit[0] < 10.0: self.ctx.inc("entry_cache_hit"); return hit[1]
        lim0 = max(0.5, 0.85 * rad - 0.4)
        cand = self.near_idx(d, epos[0], epos[2], lim0 + 0.5); sel = cand[C[cand] == C[k]] if len(cand) else cand
        if not len(sel): ec[ck] = (time.time(), None); return None
        q = N[sel]; de = np.sqrt((q[:, 0] - epos[0]) ** 2 + (q[:, 1] + 1.0 - epos[1]) ** 2 + (q[:, 2] - epos[2]) ** 2)
        lim = max(0.5, 0.85 * rad - 0.4)
        de2 = de + np.where(F[sel] & 4, 0.5, 0.0) + np.where(d[7][sel] == 0, 1.5, 0.0)   # v59h3: edge / wall nodes worse (USER s8t9: a bot ran to a landing-craft spot and fell into the water)
        de2 = np.where(de <= lim, de2, 1e9); j = int(np.argmin(de2))
        res = None if de[j] > lim else tuple(float(x) for x in q[j])
        if len(ec) > 2000: ec.clear()
        ec[ck] = (time.time(), res); return res
    def deck_edge_ahead(self, b, hd_deg, obs_m=None):
        """s8t348 (rule at move.JUMP_SHIPEDGE): True when soldier b stands on a ship's deck graph and no deck node lies ahead along world heading
        hd_deg - from max(0.8, obstacle distance obs_m + 0.5) (1.5 m when obs_m is None) to 2.5 m out, within 0.35 m of that line - at his floor -1.2..+1.6 m: a jump there leaves
        the deck. False off a ship / no deck data / not on the graph / deck ahead. (review s8t348: the corridor starts beyond the obstacle and is narrow,
        so the man's own deck beside an oblique rail is not taken for deck beyond it - synthetic rail, 0-60 deg off its normal: edge missed 0-1 %)"""
        v = self.on_ship(b)
        if v is None or v.get("y") is None or b.get("x") is None: return False
        d = self.deck((v.get("name") or "").lower())
        if d is None: return False
        bl = self.to_local(v, b["x"], b.get("y", v["y"]), b["z"])
        if self.bot_node(d, bl) is None: return False
        a0_ = 1.5 if obs_m is None else min(2.0, max(0.8, obs_m + 0.5)); am_ = 0.5 * (a0_ + 2.5)   # review s8t348: obstacle unknown (wedge jump) -> from 1.5 m
        a_ = math.radians(hd_deg); wx_, wz_ = math.sin(a_), math.cos(a_)
        fx, fz, rx, rz = self.axes(v); lx_, lz_ = wx_ * rx + wz_ * rz, wx_ * fx + wz_ * fz
        cand = self.near_idx(d, bl[0] + lx_ * am_, bl[2] + lz_ * am_, 2.5 - am_ + 0.5)
        if not len(cand): return True
        q = d[0][cand]; ox_, oz_ = q[:, 0] - bl[0], q[:, 2] - bl[2]
        al = ox_ * lx_ + oz_ * lz_; sd = np.abs(ox_ * lz_ - oz_ * lx_); dy = q[:, 1] - (bl[1] - 1.0)
        return not bool(np.any((al >= a0_) & (al <= 2.5) & (sd <= 0.35) & (dy >= -1.2) & (dy <= 1.6)))   # +1.6 = what the stuck jump clears (move.JUMP_TOP_M): a deck ramp ahead
    def ladder_links(self, tpl, N):
        """ladders (naval.json, *_lad_* meshes) as extra deck links: the node nearest the foot (<= 1.0 m) <-> the node nearest the top - 1.5 m
        (<= 3.5 m; ladder meshes reach ~1.5-2 m over the upper floor [V naval.json vs deck nodes]) -> {node: [(node, ladder index)]} [D]"""
        L = {}; sd = (self.nd.get("ships") or {}).get(tpl) or {}
        for k, l in enumerate(sd.get("ladders") or []):
            cx, cz = l["centre"][0], l["centre"][2]
            def near(y, lim):
                dd = (N[:, 0] - cx) ** 2 + (N[:, 2] - cz) ** 2 + 4.0 * (N[:, 1] - y) ** 2; j = int(np.argmin(dd))
                return j if dd[j] <= lim * lim else None
            a = near(l["bottom_y"], 1.0); b = near(l["top_y"] - 1.5, 3.5)
            if a is None or b is None or a == b or abs(float(N[b][1] - N[a][1])) < 1.2: continue
            L.setdefault(a, []).append((b, k)); L.setdefault(b, []).append((a, k))
        if L: self.ctx.log(f"NAVAL {tpl}: {sum(len(x) for x in L.values()) // 2} ladder links in the deck graph")
        return L
    def deck_csr(self, tpl):
        """v59h2: the deck graph as a symmetric sparse matrix, weight = length x (wall-clearance multiplier of both ends) / 2 [D], ladders x3"""
        if tpl in self.__dict__.setdefault("_csr", {}): return self._csr[tpl]
        d = self.deck(tpl); N, P, I, LL, CL = d[0], d[2], d[3], d[4], d[7]; n = len(N)
        mul = np.array([DECK_CLR_MUL[c] if c < 3 else 1.0 for c in range(4)])[np.minimum(CL, 3)]
        if DECKTIGHT_ON and len(d[1]) == n and ((d[1] & 32) > 0).any(): mul = np.where((d[1] & 32) > 0, DECK_TIGHT_MUL, mul); self.ctx.inc("deck_tight_ships")   # s8t457 DECKTIGHT
        src = np.repeat(np.arange(n), np.diff(P)); dst = I.astype(np.int64)
        w = np.linalg.norm(N[src] - N[dst], axis=1) * (mul[src] + mul[dst]) / 2.0
        la = [(a, b) for a, l in LL.items() for b, _ in l]
        if la:
            la = np.array(la, np.int64); src = np.concatenate([src, la[:, 0]]); dst = np.concatenate([dst, la[:, 1]])
            w = np.concatenate([w, np.linalg.norm(N[la[:, 0]] - N[la[:, 1]], axis=1) * 3.0])
        G = _csr((np.maximum(w, 1e-3), (src, dst)), shape=(n, n)); G.sum_duplicates()
        G = G.maximum(G.T).tocsr(); self._csr[tpl] = G; return G
    def deck_tree(self, tpl, t, blk, bkey):
        """v59h2: predecessors of every node toward goal node t (one C Dijkstra from t, cached DECK_TREE_S per goal + block set) - s8t8 FACT
        [V bf42profile.txt]: the Python A* took 35.6 of 43.0 s of brain time (109 calls, 0.33 s each) -> 3.5-4 s brain loops, bots barely moved"""
        now = time.time(); c = self.__dict__.setdefault("_trees", {}); key = (tpl, int(t), bkey)
        e = c.get(key)
        if e is not None and now - e[0] < DECK_TREE_S: self.ctx.inc("deck_tree_hit"); return e[1]
        G = self.deck_csr(tpl)
        if blk:
            G = G.copy(); bn = np.fromiter((k for k in blk if k != t), np.int64)
            if len(bn):
                m = np.isin(G.indices, bn); G.data = np.where(m, G.data * DECK_BLOCKED_W, G.data)
                for k in bn: G.data[G.indptr[k]:G.indptr[k + 1]] *= DECK_BLOCKED_W
        _, pred = _dijkstra(G, directed=False, indices=int(t), return_predecessors=True)
        if len(c) > 48:
            for k in sorted(c, key=lambda k_: c[k_][0])[:16]: c.pop(k)
        c[key] = (now, pred); self.ctx.inc("deck_tree_new"); return pred
    def deck_path(self, tpl, a, g, max_exp=60000, blk=None, bkey=None):
        """a, g = ship-local (x, floor y, z) -> list of local (x, y, z) along the deck graph, or None"""
        d = self.deck(tpl)
        if d is None: return None
        N, F, P, I, LL, C = d[:6]; CL = d[7]
        def near(p, piece=None):
            c_ = self.near_idx(d, p[0], p[2], 3.0)   # v59k: buckets first (a node > 3 m away is 'far' anyway)
            if piece is not None and len(c_): c_ = c_[C[c_] == piece]   # v59e: start in the goal's own piece
            if not len(c_): return 0, 1e9
            q_ = N[c_]; dd = (q_[:, 0] - p[0]) ** 2 + (q_[:, 2] - p[2]) ** 2 + 4.0 * (q_[:, 1] - p[1]) ** 2
            k = int(np.argmin(dd)); return int(c_[k]), float(dd[k])
        t, dt_ = near(g); s, ds = near(a, C[t])
        if ds > 9.0 or dt_ > 9.0: self.ctx.inc("deck_far"); return None   # > 3 m from any node
        if s == t: return [tuple(float(q) for q in N[t]) + (None,)]
        if _dijkstra is not None:   # v59h2
            pred = self.deck_tree(tpl, t, blk, bkey); out = []; u = s; k_ = 0
            while u >= 0 and k_ < len(N):
                out.append(u)
                if u == t: break
                u = int(pred[u]); k_ += 1
            if not out or out[-1] != t: self.ctx.inc("deck_nopath"); return None
            pts = []
            for j, u in enumerate(out):
                lad = None
                if j + 1 < len(out): lad = next((k for w, k in LL.get(u, []) if w == out[j + 1]), None)   # the step u -> next climbs ladder k
                pts.append((u, lad))
            res = [tuple(float(q) for q in N[pts[0][0]]) + (None,)]
            for j in range(1, len(pts)): res.append(tuple(float(q) for q in N[pts[j][0]]) + (pts[j - 1][1],))   # as the A*: ladder index on the node it climbs TO
            return self.thin_path(res, [bool(CL[u] <= 1) for u, _ in pts] if DECKTIGHT_ON else None)   # s8t457 DECKTIGHT
        gx, gy, gz = N[t]; op = [(0.0, s)]; came = {s: -1}; cost = {s: 0.0}; n = 0
        while op and n < max_exp:
            _, u = heapq.heappop(op); n += 1
            if u == t: break
            ux, uy, uz = N[u]
            nb = [(int(w), DECK_CLR_MUL[CL[int(w)]] if CL[int(w)] < 3 else 1.0) for w in I[P[u]:P[u + 1]]] + [(w, 3.0) for w, _ in LL.get(u, [])]   # v59h: wall clearance cost; ladders x3
            for w, mul in nb:
                if blk and w in blk and w != t: continue   # v59g: learned obstacle (parked plane, gun, crate)
                wx, wy, wz = N[w]
                c = cost[u] + math.sqrt((wx - ux) ** 2 + (wy - uy) ** 2 + (wz - uz) ** 2) * mul
                if c < cost.get(w, 1e18):
                    cost[w] = c; came[w] = u
                    heapq.heappush(op, (c + math.sqrt((gx - wx) ** 2 + (gy - wy) ** 2 + (gz - wz) ** 2), w))
        if t not in came: self.ctx.inc("deck_nopath"); return None
        out = []; u = t
        while u != -1:
            pu = came[u]; lad = next((k for w, k in LL.get(pu, []) if w == u), None) if pu != -1 else None   # this step climbs ladder k
            out.append(tuple(float(q) for q in N[u]) + (lad,)); u = pu
        out.reverse(); return self.thin_path(out)
    def thin_path(self, out, cr=None):
        keep = [out[0]]
        for k_, p in enumerate(out[1:], 1):   # a point every ~1.5 m, where the floor height changes, and both ends of every ladder
            nxt_lad = k_ + 1 < len(out) and out[k_ + 1][3] is not None
            if cr is not None and cr[k_]: keep.append(p); self.ctx.inc("deck_path_cramped"); continue   # s8t457 DECKTIGHT: beside a wall / an object - no chord
            if p[3] is not None or nxt_lad or math.hypot(p[0] - keep[-1][0], p[2] - keep[-1][2]) >= 1.5 or abs(p[1] - keep[-1][1]) > 0.4: keep.append(p)
        if keep[-1] != out[-1]: keep.append(out[-1])
        self.ctx.inc("deck_path_ok"); return keep
    def seat_entry(self, v, seat, b):
        """ship-local entry point for the wanted seat kind: driver = the root PCO's entries, gunner = the nearest gunner PCO entry with no crew
        bot standing in its radius (an occupied gun's gunner sits there) -> ((x, y, z) entry, radius, (x, floor y, z) walk target or None when
        already inside) or None. v59e: reachable = inside the radius now, or a deck node of the bot's own component inside it (entry_node)"""
        sd = self.sd(v); root = (v.get("name") or "").lower(); ents = sd.get("seat_entries") or []
        if seat == "driver": cand = [e for e in ents if e.get("pco") == root]
        else:
            occ = []
            for c in (v.get("crew") or []) + (v.get("pcrew") or []):
                bc = self.ctx.bots.get(c)
                if bc and bc.get("x") is not None: occ.append(self.to_local(v, bc["x"], bc.get("y", v["y"]), bc["z"]))
            cand = [e for e in ents if e.get("pco") not in (root, None) and not any(math.hypot(o[0] - e["pos"][0], o[2] - e["pos"][2]) < max(1.5, (e.get("radius") or 2.0)) for o in occ)]
        if not cand: return None
        bl = self.to_local(v, b["x"], b.get("y", v["y"]), b["z"])
        cand.sort(key=lambda e_: math.hypot(e_["pos"][0] - bl[0], e_["pos"][2] - bl[2]) + 2.0 * abs(e_["pos"][1] - (bl[1] - 1.0)))
        for e in cand[:6]:
            rad = float(e.get("radius") or 2.0)
            if math.dist(e["pos"], (bl[0], bl[1], bl[2])) < max(0.8, rad * 0.85): return tuple(e["pos"]), rad, None
            tg = self.entry_node(root, bl, e["pos"], rad)
            if tg is not None: return tuple(e["pos"]), rad, tg
        self.ctx.inc("seat_unreachable"); return None
    def _ladder_blocks(self, i, b, pl, v, bl, now, ey):
        """v59z (USER s8t31 + screenshot: 'they sometimes stall out on the top of the ladder ... primarily when bots are trying to go down'). FACT
        s8t31 bot59 (Shokaku #12): stepped onto the ladder from the top deck (floor 11.6 -> 9.9), DOWN mode 2 started 3x - its BOARD target changed
        at 00:55:22 / 00:55:23 (new plan = climb state gone, the 3 s look-down restarted), at 00:55:27 the plan ended (OBJNONE) and nothing drove
        it: 10 s motionless at floor 10.0-10.2; the next BOARD plan descended in 3.4 s. Now the climb state lives per bot (self._lcl, same
        soldier, LCL_KEEP_S) and survives plan changes; ladder_guard() drives bots on a ship ladder that have no BOARD plan. -> (r, a) or None"""
        cl = pl.get("climb")
        if not cl:
            sv_ = self._lcl.get(i)
            if sv_ and sv_[0] == b.get("sol") and now - sv_[1] < LCL_KEEP_S: cl = pl["climb"] = sv_[2]; self.ctx.inc("ladder_state_kept")
        r_ = self._ladder_blocks0(i, b, pl, v, bl, now, ey, cl)
        if pl.get("climb"): self._lcl[i] = (b.get("sol"), now, pl["climb"])
        else: self._lcl.pop(i, None); self.walk_off(i)   # v59z3: no climb -> the Walk key of a slow approach is released
        return r_
    def _ladder_blocks0(self, i, b, pl, v, bl, now, ey, cl):
        st_ = self._step.get(i)
        if st_ is not None:   # v59z4: stepping off the top of a ladder
            if now > st_[0] or self.on_ladder(v, bl) is None:
                self._step.pop(i, None); self.ctx.inc("ladder_stepoff_done" if now <= st_[0] else "ladder_stepoff_timeout")
            else: return "climb", (self.to_world(v, st_[1], st_[2]), {"stepoff": True})
        if not cl and now >= max(pl.get("lad_cd", 0.0), self.__dict__.setdefault("_lcd", {}).get(i, 0.0)):   # v59j (USER s8t11 + screenshot: Japanese bots hang on the Shokaku ladders; FACT: bot32 66-71 s and bot60 35-40 s at local
            lad = self.on_ladder(v, bl) or self.latched(v, bl)   # (-13.8, floor 10.0, -60.1) = mid-way up ladder #12 (8.64..13.04) with the next waypoint BELOW them); v59z8 + low rungs
            if lad is not None:
                k_, L_ = lad; tgt_y = (pl.get("deck_path") or [(0, ey, 0)])[0][1]
                up_ = tgt_y > bl[1] - 1.0 + 0.3
                # v59z10 (s8t40 FACT: Fletcher #0 - bots near its foot were caught 'on the ladder at floor 4.3-4.4 -> DOWN' 36 times: the next path
                # point was the foot node (3.9) just below, the path's next step goes UP this very ladder; 'down' ended at once, then again): the
                # deck path climbs this ladder within its next points -> up
                if not up_ and any(p_[3] == k_ and p_[1] > bl[1] - 1.0 + 0.5 for p_ in (pl.get("deck_path") or [])[:4]): up_ = True; self.ctx.inc("ladder_mid_pathup")
                tf_ = L_["top_y"] - 1.5   # v59z4: the upper floor of this ladder (ladder_links: top node = top - 1.5)
                if not up_ and abs(tgt_y - tf_) < 0.6 and bl[1] - 1.0 >= tf_ - 0.6 and L_.get("normal"):   # goal on the top floor, bot at / above it -> step off, not down
                    self._step[i] = (now + LADDER_STEP_S, L_["centre"][0] + LADDER_STEP_M * L_["normal"][0], L_["centre"][2] + LADDER_STEP_M * L_["normal"][1], k_)
                    self.ctx.inc("ladder_top_stepoff"); self.ctx.log(f"LADDER bot{i} {v['name']} #{k_} at floor {bl[1] - 1.0:.1f} on the ladder, goal on the top floor {tf_:.1f} -> step off")
                    return "climb", (self.to_world(v, self._step[i][1], self._step[i][2]), {"stepoff": True})
                pl["climb"] = cl = dict(k=k_, x=L_["centre"][0], z=L_["centre"][2], top=(L_["top_y"] - 1.5 if up_ else None), bot=(None if up_ else L_["bottom_y"]),
                                        y0=bl[1] - 1.0, t0=now, down=not up_, mode=0)
                if not up_:   # v59n: descent mode per ladder, learned for everyone: a mode that ROSE is not used again on that ladder; backward first
                    bad_ = self.__dict__.setdefault("lad_bad", {}).get((v.get("name"), k_), set())
                    cl["mode"] = next((m_ for m_ in (2, 0) if m_ not in bad_), 2)   # v59o: mode 2 (look down, then W) first; v59p: backward (mode 1) dropped -
                    # FACT [V s8t21 CAL, USER ran many ladders + destroyer ropes]: all 13 human ladder / rope moves, up AND down, used W only (no S);
                    # down 2.4-2.8 m/s, up 1.9-4.2 m/s; bots: mode 2 descended 5 of 6 tries
                if not up_:   # v59z2: the view went down while walking here -> only the rest of LADDER_PITCH_S
                    pd_ = self._pd.pop(i, None); cl["pw"] = max(0.0, LADDER_PITCH_S - (now - pd_)) if pd_ is not None else LADDER_PITCH_S
                self.ctx.inc("ladder_mid_" + ("up" if up_ else "down")); self.ctx.log(f"LADDER bot{i} {v['name']} #{k_} on the ladder at floor {bl[1] - 1.0:.1f} -> {'up' if up_ else 'DOWN'}"
                                                                              + ("" if up_ else f" (look-down left {cl['pw']:.1f} s)"))
        if cl and cl.get("down"):   # v59j: descending; v59n (USER s8t16 pics 2/3: a bot keeps getting on and off a ladder / bots stuck on ladders).
            # FACT [V s8t19]: 16 of 16 'down' runs on Shokaku #11 in mode 0 (forward + look down) ROSE 7.2 -> 9.1 in 0.1-0.2 s and were logged as
            # 'down' because on_deck_node() is also true on the deck at the TOP; the re-plan led back down the same ladder -> on/off every ~4 s.
            # Now: success needs a real drop; a rise of 0.4 m flips the mode at once (backward first); both modes rising = jump off.
            fl_ = bl[1] - 1.0
            if fl_ > cl["y0"] + LADDER_ROSE_M:   # the mode climbs this ladder: count it (team-wide), end this try, walk back on
                # v59q FACT [V s8t22]: bot47 'ROSE 9.7 -> 10.1' (0.4 m drift while looking down) marked mode 2 bad for #12 for everyone; real rises were
                # ~2 m in ~0.2 s -> threshold LADDER_ROSE_M, and a mode is 'bad' on a ladder only after LADDER_BAD_N rises there
                rc_ = self.__dict__.setdefault("lad_rise", {}); key_ = (v.get("name"), cl["k"], cl["mode"]); rc_[key_] = rc_.get(key_, 0) + 1
                bad_ = self.__dict__.setdefault("lad_bad", {}).setdefault((v.get("name"), cl["k"]), set())
                if rc_[key_] >= LADDER_BAD_N: bad_.add(cl["mode"])
                self.ctx.inc("ladder_down_rose")
                self.ctx.log(f"LADDER bot{i} {v['name']} #{cl['k']} down in mode {cl['mode']} ROSE {cl['y0']:.1f} -> {fl_:.1f} - modes that rise here {sorted(bad_)}")
                pl["climb"] = None; pl["deck_path"] = None; pl["lad_cd"] = self._lcd[i] = now + (4.0 if len(bad_) >= 2 else 1.0)   # both modes rise: [U] - logged, slower retry
                return "walk", self.to_world(v, bl[0], bl[2])
            if fl_ <= cl["bot"] + 0.6 or (fl_ < cl["y0"] - 0.8 and self.on_deck_node(v, bl)):
                self.ctx.inc("ladder_down_ok"); self.ctx.log(f"LADDER bot{i} {v['name']} #{cl['k']} down: floor {cl['y0']:.1f} -> {fl_:.1f} in {now - cl['t0']:.1f} s (mode {cl['mode']})")
                self._post[i] = now + POST_TURN_S   # v59z2: turn toward the next path point before walking
                pl["climb"] = None; pl["deck_path"] = None; pl["lad_cd"] = self._lcd[i] = now + 4.0; return "walk", self.to_world(v, bl[0], bl[2])
            if now - cl["t0"] > 3.0 and cl["mode"] == 0 and fl_ > cl["y0"] - 0.3: cl["mode"] = 2; cl["t0"] = now; self.ctx.inc("ladder_down_mode2")   # v59p: W at once did not drop -> look down first
            if now - cl["t0"] > 10.0:
                self.ctx.inc("ladder_fail"); self.ctx.log(f"LADDER bot{i} {v['name']} #{cl['k']} DOWN FAILED: floor {cl['y0']:.1f} -> {fl_:.1f} after 10 s - jump off"); pl["climb"] = None
                self.ctx.send(f"jump {i} 200"); return "fail", "ladder descent failed"
            return "climb", (self.to_world(v, cl["x"], cl["z"]), cl)
        lp_ = self.__dict__.setdefault("_lp", {}).get(i); sp_ = 99.0   # v59z3: speed from the last two ticks
        if lp_ and 0.02 < now - lp_[0] < 1.0: sp_ = math.hypot(bl[0] - lp_[1], bl[2] - lp_[2]) / (now - lp_[0])
        self._lp[i] = (now, bl[0], bl[2])
        mv_ = self.ship_moving(v)
        if cl and cl.get("phase") == "align" and mv_ and cl.get("n"):   # v59z9: moving ship - walk near, then push along the normal
            da_ = math.hypot(cl["ax"] - bl[0], cl["az"] - bl[2])
            if now - cl["ta"] > LADDER_ALIGN_S * 2: return self._lad_fail(i, v, pl, cl, bl, now, f"moving ship: front point not reached ({da_:.2f} m)")
            if da_ > LAD_MOVE_NEAR_M: return "walk", self.to_world(v, cl["ax"], cl["az"])
            cl.update(phase="climb", t0=now, y0=min(cl["y0"], bl[1] - 1.0), pushing=False, mvpush=True); self.ctx.send(f"wp {i} 0 0"); self.walk_off(i); self.ctx.inc("ladder_move_push")
            self.ctx.log(f"LADDER bot{i} {v['name']} #{cl['k']} moving ship ({self.st[v['root']]['spd']:.1f} m/s) - push along the normal from {da_:.2f} m")
        if cl and cl.get("phase") == "align":   # v59z5: the DLL per-frame follower ('wp') puts the bot on the front point, turns it and walks it into the plane
            da_ = math.hypot(cl["ax"] - bl[0], cl["az"] - bl[2]); in_t = now - cl["ta"] < LADDER_ALIGN_S
            nx_, nz_ = cl["n"]; dx_, dz_ = bl[0] - cl["cx"], bl[2] - cl["cz"]; a_ = dx_ * nx_ + dz_ * nz_; lat_ = -dx_ * nz_ + dz_ * nx_
            if not in_t: return self._lad_fail(i, v, pl, cl, bl, now, f"no contact in {LADDER_ALIGN_S:.0f} s ({da_:.2f} m from the front point, {a_:+.2f} along, {lat_:+.2f} side)")
            if LADROUND_ON and not cl.get("rounded") and (cl.get("rp") is not None or a_ > LAD_ROUND_A):   # s8t364 LADROUND (rules at LADROUND_ON)
                rp_ = cl.get("rp")
                if rp_ is None:
                    rp_ = self._lad_round_pt(v, cl, bl, lat_)
                    if rp_ is None: cl["rounded"] = True; self.ctx.inc("ladround_nopt")
                    else:
                        cl["rp"] = rp_; self.ctx.send(f"wp {i} 0 0"); self.ctx.inc("ladround_start")
                        self.ctx.log(f"LADDER bot{i} {v['name']} #{cl['k']} behind the plane ({a_:+.2f} along, {lat_:+.2f} side) -> round the ladder via ({rp_[0]:.2f},{rp_[1]:.2f}) first")
                if rp_ is not None and not cl.get("rounded"):
                    if math.hypot(rp_[0] - bl[0], rp_[1] - bl[2]) > LAD_ROUND_REACH: return "walk", self.to_world(v, rp_[0], rp_[1])
                    cl["rounded"] = True; cl["ta"] = now; self.ctx.inc("ladround_done")   # beside the ladder: the front-point approach with a fresh clock
                    return "walk", self.to_world(v, cl["ax"], cl["az"])
            if da_ > LAD_WP_NEAR_M and not (LAD_TOUCH_A[0] < a_ < LAD_TOUCH_A[1] and abs(lat_) < LAD_TOUCH_LAT): return "walk", self.to_world(v, cl["ax"], cl["az"])
            if sp_ < LAD_STILL_MS and da_ < 1.5: cl.setdefault("still_t", now)
            else: cl.pop("still_t", None)
            stall_ = cl.get("still_t") is not None and now - cl["still_t"] > LAD_STALL_S and -1.3 < a_ < 0.0 and abs(lat_) < 0.45
            if stall_: self.ctx.inc("ladder_stall_push"); self.ctx.log(f"LADDER bot{i} {v['name']} #{cl['k']} follower stalled {da_:.2f} m from the front point ({a_:+.2f} along, {lat_:+.2f} side) -> straight push")
            if stall_ or (LAD_TOUCH_A[0] < a_ < LAD_TOUCH_A[1] and abs(lat_) < LAD_TOUCH_LAT) or bl[1] - 1.0 > cl["y0"] + 0.3:   # at the plane, square on (or already rising)
                cl.update(phase="climb", t0=now, y0=min(cl["y0"], bl[1] - 1.0), pushing=True); self.ctx.inc("ladder_contact")   # v59z7: the follower keeps pushing (Walk key held)
                self.ctx.log(f"LADDER bot{i} {v['name']} #{cl['k']} at the plane ({a_:+.2f} along, {lat_:+.2f} side) after {now - cl['ta']:.1f} s -> W + view up")
            else:
                if da_ < 1.5: self.walk_on(i)   # slow last metres
                p0 = self.to_world(v, cl["ax"], cl["az"]); p1 = self.to_world(v, cl["cx"] - LAD_P1_M * nx_, cl["cz"] - LAD_P1_M * nz_)
                return "climb", (p1, {"wpgo": (p0, p1)})
        if cl and cl.get("n") and not cl.get("down") and cl.get("phase") == "climb" and bl[1] - 1.0 < cl["y0"] + 0.3 and not mv_ and not cl.get("mvpush"):   # v59z3: off the ladder line
            dx_, dz_ = bl[0] - cl["cx"], bl[2] - cl["cz"]; nx_, nz_ = cl["n"]; a_ = dx_ * nx_ + dz_ * nz_; lat_ = -dx_ * nz_ + dz_ * nx_
            if a_ > LADDER_PAST_M or abs(lat_) > LADDER_SIDE_M:
                return self._lad_fail(i, v, pl, cl, bl, now, f"off the ladder line ({a_:+.2f} along, {lat_:+.2f} side)")
        if cl:   # a ladder climb in progress
            if bl[1] - 1.0 >= cl["top"] - 0.6:
                if cl.get("n"):   # v59z4: step off onto the upper deck before anything else decides
                    self._step[i] = (now + LADDER_STEP_S, cl["cx"] + LADDER_STEP_M * cl["n"][0], cl["cz"] + LADDER_STEP_M * cl["n"][1], cl["k"])
                self._lfail.pop((v["root"], cl["k"], i), None)
                if cl.get("pushing"): self.ctx.send(f"wp {i} 0 0"); self.walk_off(i)   # v59z7
                self.ctx.inc("ladder_up"); self.ctx.log(f"LADDER bot{i} {v['name']} #{cl['k']} up: floor {cl['y0']:.1f} -> {bl[1] - 1.0:.1f} in {now - cl['t0']:.1f} s (approach {cl['t0'] - cl.get('ta0', cl['t0']):.1f} s)"); pl["climb"] = None; pl["deck_path"] = None; pl["lad_cd"] = self._lcd[i] = now + 4.0
            elif now - cl["t0"] > (LAD_MOVE_RISE_S if cl.get("mvpush") else LAD_RISE_S) and bl[1] - 1.0 < cl["y0"] + 0.3:   # v59z5: pushing into the plane without rising
                return self._lad_fail(i, v, pl, cl, bl, now, f"no rise in {LAD_RISE_S:.0f} s at the plane")
            elif now - cl["t0"] > 12.0: return self._lad_fail(i, v, pl, cl, bl, now, f"floor {cl['y0']:.1f} -> {bl[1] - 1.0:.1f} after 12 s")
            else:
                cl["backing"] = False
                if cl.get("mvpush"):   # v59z9: moving ship - heading = the ladder normal from the ship's heading
                    nx_, nz_ = cl["n"]; w0 = self.to_world(v, cl["cx"], cl["cz"]); w1 = self.to_world(v, cl["cx"] + nx_, cl["cz"] + nz_)
                    return "climb", ((b["x"] + 3.0 * (w1[0] - w0[0]), b["z"] + 3.0 * (w1[1] - w0[1])), cl)
                if cl.get("n") and cl.get("pushing"):   # v59z7: follower push until the first rise
                    if bl[1] - 1.0 > cl["y0"] + 0.3:
                        cl["pushing"] = False; self.ctx.send(f"wp {i} 0 0"); self.walk_off(i); self.ctx.inc("ladder_push_rise")
                    else:
                        nx_, nz_ = cl["n"]; p2 = self.to_world(v, cl["cx"] + LAD_PUSH_M * nx_, cl["cz"] + LAD_PUSH_M * nz_)
                        return "climb", (p2, {"wppush": p2})
                if cl.get("n"):   # v59z6: heading = the normal, half the side offset corrected (no diagonal push from an edge)
                    nx_, nz_ = cl["n"]; dx_, dz_ = bl[0] - cl["cx"], bl[2] - cl["cz"]; a_ = dx_ * nx_ + dz_ * nz_; lat_ = -dx_ * nz_ + dz_ * nx_
                    al_, la_ = a_ + 2.0, lat_ * 0.5
                    return "climb", (self.to_world(v, cl["cx"] + nx_ * al_ - nz_ * la_, cl["cz"] + nz_ * al_ + nx_ * la_), cl)
                return "climb", (self.to_world(v, cl["x"], cl["z"]), cl)
        return None
    # ------------------------------------------------------------------ v59z5 LADDER TEST (USER s8t35: 'Lets do it')
    def ladtest_load(self, here, level):
        """ladtest.txt: 'level <key>', 'bots <n>' (per ship, default 3), then '<ship template> <ladder index> [...]' lines. Test bots walk each listed
        ladder's deck link foot -> top -> foot (one leg each way), then the next ladder, round and round; LADTEST lines per leg. Off when the file
        is missing / empty / for another level."""
        self.lt = {}; self.lt_n = 3; self.lt_bot = {}; self.lt_t0 = None
        try: rows = _sw.rows("ladtest")
        except OSError: return
        lv = [r[1] for r in rows if r[0].lower() == "level" and len(r) > 1]
        if lv and lv[0].lower() != str(level).lower(): return
        for r in rows:
            if r[0].lower() == "bots" and len(r) > 1: self.lt_n = int(r[1])
            elif r[0].lower() not in ("level", "bots") and len(r) > 1: self.lt[r[0].lower()] = [int(x) for x in r[1:]]
        if self.lt: self.ctx.log(f"LADTEST on: {self.lt} ({self.lt_n} bots per ship)")
    def _lt_ends(self, tpl, k):
        d = self.deck(tpl)
        if d is None: return None
        for u, lst in d[4].items():
            for w, kk in lst:
                if kk == k:
                    pu, pw = tuple(float(q) for q in d[0][u]), tuple(float(q) for q in d[0][w])
                    return (pu, pw) if pu[1] < pw[1] else (pw, pu)   # (foot node, top node)
        return None
    def ladtest_step(self, i, b, now):
        """-> True when the ladder test drives this bot"""
        if not getattr(self, "lt", None) or b.get("x") is None or b.get("seated") == 1: return False
        if self.lt_t0 is None: self.lt_t0 = now
        st = self.lt_bot.get(i)
        if st is not None and st["sol"] != b.get("sol"): self.ctx.log(f"LADTEST bot{i} died / respawned - released"); self.lt_bot.pop(i, None); st = None; return False
        if st is None:
            if now - self.lt_t0 < LT_START_S or b.get("kind") != 2: return False
            v = self.on_ship(b); tpl = (v or {}).get("name", "").lower()
            if not v or tpl not in self.lt or sum(1 for q in self.lt_bot.values() if q["tpl"] == tpl) >= self.lt_n: return False
            legs = []
            for k in self.lt[tpl]:
                e = self._lt_ends(tpl, k)
                if e: legs += [(k, "foot", e[0]), (k, "up", e[1]), (k, "down", e[0])]
            if not legs: return False
            off = sum(1 for q in self.lt_bot.values() if q["tpl"] == tpl) * 3   # bots start on different ladders
            st = self.lt_bot[i] = dict(sol=b.get("sol"), tpl=tpl, root=v["root"], legs=legs, j=off % len(legs), t=now, pl=None)
            self.ctx.log(f"LADTEST bot{i} on {v['name']}: {len(legs)} legs, first ladder #{legs[st['j']][0]}")
        v = self.veh.v.get(st["root"])
        if v is None or self.on_ship(b) is not v: return False
        k, kind, goal = st["legs"][st["j"]]
        if st["pl"] is None: st["pl"] = dict(state="LADTEST", test_goal=goal, t0=now, seat=None); st["t"] = now
        pl = st["pl"]; self.ctx.plan[i] = pl
        r_, a_ = self.board_walk(i, b, pl, v, now)
        done = None
        if r_ == "use": done = "reached"
        elif r_ == "fail": done = f"fail ({a_})"
        elif now - st["t"] > LT_LEG_S: done = "timeout"
        if done:
            bl = self.to_local(v, b["x"], b["y"], b["z"])
            self.ctx.inc("ladtest_" + done.split()[0] + ("_" + kind if kind != "foot" else "_walk"))
            self.ctx.log(f"LADTEST bot{i} {v['name']} #{k} {kind}: {done} in {now - st['t']:.1f} s at floor {bl[1] - 1.0:.1f} (goal floor {goal[1]:.1f})")
            st["j"] = (st["j"] + 1) % len(st["legs"]); st["pl"] = None; self.ctx.send(f"ctl {i} 0 0 400 0 0"); return True
        if r_ == "climb": self.climb_step(i, b, a_)
        else: pl["target"] = a_; pl["wp2d_pts"] = [a_]; self.crew.mover.step(i, b, pl, now)
        return True
    def _lad_fail(self, i, v, pl, cl, bl, now, why):
        """v59z5 give-up rule: a failed up try -> back to the front point once; the 2nd failure of this bot on this ladder bans the ladder's deck
        link for the team (LAD_BAN_S) -> the deck path uses another route. -> a board_walk result"""
        key = (v["root"], cl["k"], i); n_ = self._lfail[key] = self._lfail.get(key, 0) + 1
        self.ctx.send(f"wp {i} 0 0"); self.walk_off(i); self.ctx.inc("ladder_fail")
        if n_ < LAD_FAILS_BAN and cl.get("n"):
            cl.update(phase="align", ta=now, t0=now); self.ctx.inc("ladder_retry")
            self.ctx.log(f"LADDER bot{i} {v['name']} #{cl['k']} up try {n_} failed: {why} - again from the front point")
            return "walk", self.to_world(v, cl["ax"], cl["az"])
        self._lfail.pop(key, None); d = self.deck((v.get("name") or "").lower()); nb_ = 0
        if d is not None:
            bk = self.blk.setdefault(v["root"], {})
            for u, lst in d[4].items():
                for w, k in lst:
                    if k == cl["k"]: bk[int(u)] = now + LAD_BAN_S; bk[int(w)] = now + LAD_BAN_S; nb_ += 1
            bv = self.__dict__.setdefault("_bver", {}); bv[v["root"]] = bv.get(v["root"], 0) + 1
        self.__dict__.setdefault("_lban", {})[(v["root"], cl["k"])] = now + LAD_BAN_S   # s8t364 LADBAN: read by the detour refusal
        self.ctx.inc("ladder_ban"); self.ctx.log(f"LADDER BAN {v['name']} #{cl['k']} for {LAD_BAN_S:.0f} s (bot{i} failed {n_}x, last: {why}; {nb_} link(s)) - deck paths use another route")
        pl["climb"] = None; pl["deck_path"] = None; pl["lad_cd"] = self._lcd[i] = now + 2.0
        return "walk", self.to_world(v, bl[0], bl[2])
    def ladder_guard(self, i, b, now):
        """v59z: a bot on a ship ladder whose plan is not a BOARD walk (no plan, a fight, ...): finish the ladder move - a kept climb, else DOWN
        to the foot [D, as land ladders: goals are on decks below]. -> True when it drove the bot this tick"""
        pl0 = self.ctx.plan.get(i)
        if pl0 is not None and pl0.get("state") == "BOARD": self._gpl.pop(i, None); return False
        v = self.on_ship(b)
        if v is None or v.get("y") is None or b.get("x") is None: return False
        bl = self.to_local(v, b["x"], b["y"], b["z"]); gp = self._gpl.setdefault(i, {})
        sv_ = self._lcl.get(i)
        if not gp.get("climb") and not (sv_ and sv_[0] == b.get("sol") and now - sv_[1] < LCL_KEEP_S) and self.on_ladder(v, bl) is None and self.latched(v, bl) is None: return False
        r_ = self._ladder_blocks(i, b, gp, v, bl, now, -1e9)
        if r_ is None: return False
        if r_[0] == "climb": self.climb_step(i, b, r_[1]); self.ctx.inc("ladder_guard_ticks"); return True
        self.ctx.send(f"ctl {i} 0 0 400 0 0"); self._gpl.pop(i, None); return r_[0] != "fail"
    def board_walk(self, i, b, pl, v, now):
        """crew.board_step for a ship: -> ('use', None) at the entry, ('walk', world xz target), or ('fail', why)"""
        if self.on_ship(b) is not v: return "fail", "not on this ship"
        if pl.get("test_goal") is not None:   # v59z5 ladder test: a deck point instead of a seat entry
            ex, ey, ez = pl["test_goal"]; rad = 0.0; tg = (ex, ey, ez); bl = self.to_local(v, b["x"], b.get("y", v["y"]), b["z"])
            if not pl.get("climb") and i not in self._step and math.hypot(ex - bl[0], ez - bl[2]) < LT_REACH_M and abs(ey - (bl[1] - 1.0)) < 0.8: return "use", None
            return self._board_walk2(i, b, pl, v, now, ex, ey, ez, bl)
        if pl.get("craft"):   # v59e: a plane parked on / landing craft hanging from this ship: its own entry, walked to on the ship's deck
            se = self.craft_entry(v, self.veh.v.get(pl["craft"]), pl["seat"], b)
            if se is None: return "fail", "craft entry not reachable"
        else: se = self.seat_entry(v, pl["seat"], b)
        if se is None: return "fail", "no free seat entry"
        (ex, ey, ez), rad, tg = se; bl = self.to_local(v, b["x"], b.get("y", v["y"]), b["z"])
        if pl.get("craft") and CRAFT_VT.get((self.veh.v.get(pl["craft"]) or {}).get("vtype")) == "lcvp":
            # v59o (USER s8t20 + screenshot: 'they don't press board close enough to the center of the transport ship'). FACT [V s8t20]: 87 'noentry'
            # with the bot on the ship deck 4.2-5.6 m (xz) from the boat's entries (stop rule 0.85 x radius 6); the game's entry points lie on the
            # boat floor ~1.5 m below the deck. Now: 'use' only within CRAFT_USE_M (xz) of the entry; from the deck spot nearest the boat the
            # bot steps into the boat toward the entry.
            dg_ = math.hypot(ex - bl[0], ez - bl[2])
            if CRAFT_LEVEL and tg is not None and self.craft_offlevel(v, bl, tg):   # s8t348 (rule at CRAFT_LEVEL): not on the walk node's floor
                self.ctx.inc("craft_level_walk"); return self._board_walk2(i, b, pl, v, now, tg[0], tg[1], tg[2], bl, nostraight=True)
            if CRAFT_LEVEL and tg is None:   # s8t348: inside the entry's 3D radius - from a deck above it / another deck the walk node decides
                fl_ = self.deck_floor_here(v, bl)
                if bl[1] - ey > CRAFT_LEVEL_DY + 1.0 or len(fl_):
                    tg2_ = self.entry_node((v.get("name") or "").lower(), bl, (ex, ey, ez), rad)
                    if tg2_ is not None and self.craft_offlevel(v, bl, tg2_, fl_):
                        self.ctx.inc("craft_level_walk"); return self._board_walk2(i, b, pl, v, now, tg2_[0], tg2_[1], tg2_[2], bl, nostraight=True)
            if dg_ < CRAFT_USE_M: return "use", None
            if tg is None or math.hypot(tg[0] - bl[0], tg[2] - bl[2]) < 1.0:
                self.ctx.inc("craft_step_in"); return "walk", self.to_world(v, ex, ez)
        if tg is None: return "use", None   # inside the seat's own entry radius (spawns sit 1-5 m from the driver entry, radius 6-9 m [V naval.json])
        dg = math.hypot(ex - bl[0], ez - bl[2])
        if math.sqrt(dg * dg + (ey - bl[1]) ** 2) < max(0.8, rad * 0.85): return "use", None
        ex, ey, ez = tg   # v59e: walk to the in-radius deck node of the bot's own deck piece (not the entry itself: s8t4 Enterprise bridge)
        return self._board_walk2(i, b, pl, v, now, ex, ey, ez, bl)
    def deck_floor_here(self, v, bl):
        """s8t348 (rule at CRAFT_LEVEL): floors of the ship's deck nodes the man at ship-local bl stands on (within 0.8 m in x / z, his floor +-0.5 m) -
        empty when he stands on none (in a boat beside / under the deck, off the graph)"""
        d = self.deck((v.get("name") or "").lower())
        if d is None: return np.zeros(0)
        cand = self.near_idx(d, bl[0], bl[2], 0.8)
        if not len(cand): return np.zeros(0)
        q = d[0][cand]; m = (np.hypot(q[:, 0] - bl[0], q[:, 2] - bl[2]) <= 0.8) & (np.abs(q[:, 1] - (bl[1] - 1.0)) <= 0.5)
        return q[m, 1]
    def craft_offlevel(self, v, bl, tg, fl=None):
        """s8t348 (rule at CRAFT_LEVEL): True when the man at ship-local bl is not on walk node tg's floor - more than CRAFT_LEVEL_DY above it, or standing on
        ship deck nodes none of which is within CRAFT_LEVEL_DY of tg's floor (review s8t348: a lower sponson); standing in the boat (no ship node) is on it"""
        if (bl[1] - 1.0) - tg[1] > CRAFT_LEVEL_DY: return True
        fl = self.deck_floor_here(v, bl) if fl is None else fl
        return bool(len(fl)) and bool(np.all(np.abs(fl - tg[1]) > CRAFT_LEVEL_DY))
    def _board_walk2(self, i, b, pl, v, now, ex, ey, ez, bl, nostraight=False):
        """v59z5: the deck walk part of board_walk (ladders, deck path) toward ship-local (ex, ey, ez) - shared with the ladder test. s8t348: nostraight
        (the CRAFT_LEVEL walk to a boat's deck spot on another floor) = no straight-line fallback without a deck path"""
        dg = math.hypot(ex - bl[0], ez - bl[2])
        cl = pl.get("climb")
        # v59s LADTRACE (USER s8t23 + screenshot: bots still struggle at ladders). FACT [V s8t23]: Shokaku #12 climbs 2x 'no rise in 4 s' /
        # FAILED after 12 s, started 1.4-2.3 m from the ladder centre (-x side); descents in mode 2 all succeeded. Unknown: why no latch [U].
        # Every LADTRACE_S per bot within 3 m (xz) of a ladder of this ship: offset from the ladder centre, floor vs foot / top, climb state.
        lt_ = self.__dict__.setdefault("_ltr", {})
        if now - lt_.get(i, -1e9) > LADTRACE_S and self.ctx.stats.get("ladtrace", 0) < LADTRACE_MAX:
            for k_, L_ in enumerate(self.sd(v).get("ladders") or []):
                dx_, dz_ = bl[0] - L_["centre"][0], bl[2] - L_["centre"][2]
                if math.hypot(dx_, dz_) < 3.0:
                    lt_[i] = now; self.ctx.inc("ladtrace")
                    self.ctx.log(f"LADTRACE bot{i} {v['name']} #{k_} off ({dx_:+.2f},{dz_:+.2f}) d {math.hypot(dx_, dz_):.2f} floor {bl[1] - 1.0:.2f} (ladder {L_['bottom_y']:.2f}..{L_['top_y']:.2f})"
                                 f" hd {b.get('hd', 0):+.0f} climb {('down m%s' % cl.get('mode') if cl.get('down') else 'up' + (' backing' if cl.get('backing') else '') + (' ' + cl['phase'] if cl.get('phase') else '')) if cl else '-'} t {now - cl['t0']:.1f}" if cl else
                                 f"LADTRACE bot{i} {v['name']} #{k_} off ({dx_:+.2f},{dz_:+.2f}) d {math.hypot(dx_, dz_):.2f} floor {bl[1] - 1.0:.2f} (ladder {L_['bottom_y']:.2f}..{L_['top_y']:.2f}) hd {b.get('hd', 0):+.0f} walking")
                    break
        r_lad = self._ladder_blocks(i, b, pl, v, bl, now, ey)   # v59z: ladder detection / descent / ascent (also used by ladder_guard)
        if r_lad is not None: return r_lad
        if DECK_STALL_ON:   # s8t369 review DECKSTALL (rules at DECK_STALL_ON): the back-step walk runs before the re-plan round the fresh blocks
            db_ = pl.get("ds_back")
            if db_ is not None:
                if now < db_[1] and math.hypot(db_[0][0] - bl[0], db_[0][2] - bl[2]) > 0.5: self.ctx.inc("deckstall_back_ticks"); return "walk", self.to_world(v, db_[0][0], db_[0][2])
                pl.pop("ds_back", None)
        key = (round(ex, 1), round(ez, 1))
        if pl.get("deck_goal") != key or not pl.get("deck_path") or now - pl.get("deck_t", 0) > 8.0:
            bk_ = self.blocked(v["root"], now); bkey = (v["root"], self.__dict__.get("_bver", {}).get(v["root"], 0)) if bk_ else None
            pn_, psig = self.plane_nodes(v, pl.get("craft")) if not pl.get("lw_tgt") and not pl.get("lg") else self._lct_nodes(v, pl.get("lw_tgt"))   # v59i: parked planes (not the one boarded) are obstacles
            if pn_:
                bk_ = dict(bk_ or {}); bk_.update({k: 1e18 for k in pn_ if k not in bk_}); bkey = (bkey, psig); self.ctx.inc("deck_plane_obst")
            if DECK_LEARN_ON:   # s8t361 DECKLEARN (rules at DECK_LEARN_ON): learned bad deck links block like a DECKBLOCK (not within 3 m of the goal)
                try:
                    tl_ = (v.get("name") or "").lower(); ln_, lv_ = self._dl_nodes(tl_)
                    if ln_:
                        N_ = self.deck(tl_)[0]; ln_ = [k for k in ln_ if k not in (bk_ or {}) and (float(N_[k][0]) - ex) ** 2 + (float(N_[k][2]) - ez) ** 2 > 9.0]
                        if ln_: bk_ = dict(bk_ or {}); bk_.update({k: 1e18 for k in ln_}); bkey = (bkey, ("dl", lv_)); self.ctx.inc("decklearn_walk")
                except Exception as e_:
                    self.ctx.inc("decklearn_exc")
                    if self.ctx.rn("decklearn_exc") <= 3: self.ctx.log(f"DECKLEARN walk exception bot{i} {e_!r}")
            pth = self.deck_path((v.get("name") or "").lower(), (bl[0], bl[1] - 1.0, bl[2]), (ex, ey, ez), blk=bk_, bkey=bkey)
            if pth is not None and bk_ and _dijkstra is not None:   # v59h3 s8t9 FACT: bot58 6 points from its Shokaku post re-planned to 113 points
                p0 = self.deck_path((v.get("name") or "").lower(), (bl[0], bl[1] - 1.0, bl[2]), (ex, ey, ez))   # (~170 m round the ship) after blocks
                if p0 is not None:                                                                                 # near the post ('running in circles')
                    l1 = sum(math.dist(pth[k][:3], pth[k + 1][:3]) for k in range(len(pth) - 1)); l0 = sum(math.dist(p0[k][:3], p0[k + 1][:3]) for k in range(len(p0) - 1))
                    if l1 > 2.0 * l0 + 15.0:
                        if LADBAN_ON and self._lad_banned(v, p0, now): self.ctx.inc("ladban_keep_detour")   # s8t364 LADBAN (rules at LADBAN_ON): not back through a banned ladder
                        else: pth = p0; self.ctx.inc("deck_detour_refused")
            if pth is None and bk_ and _dijkstra is None: pth = self.deck_path((v.get("name") or "").lower(), (bl[0], bl[1] - 1.0, bl[2]), (ex, ey, ez)); self.ctx.inc("deck_path_noblk")   # v59h
            if pth is not None and "tmax" not in pl:   # v59h: time limit from the walk length (s8t7: 11 'time limit after 45 s' on 100-150 m carrier walks)
                ln = sum(math.dist(pth[k][:3], pth[k + 1][:3]) for k in range(len(pth) - 1)); pl["tmax"] = max(45.0, 20.0 + 0.6 * ln)
            if pth is None and dg < 12.0: self.ctx.inc("deck_nopath_near")
            if pth is None:
                if DECK_STALL_ON and self._ds_active(i, v, pl, now): pth = [(ex, ey, ez, None)]; self.ctx.inc("deckstall_nofail")   # s8t369 review DECKSTALL: no fail while a stall step runs (post / out come from it)
                elif dg < 12.0 and not nostraight: pth = [(ex, ey, ez, None)]; self.ctx.inc("deck_straight")
                elif nostraight: self.ctx.inc("craft_level_nopath"); return "fail", "no deck path to the boat's deck spot on another floor"   # review s8t348
                else: return "fail", "no deck path"
            pl["deck_goal"], pl["deck_path"], pl["deck_t"] = key, pth, now
        pth = pl["deck_path"]
        if b.get("pose") in (1, 2) and now - pl.get("st_t", -9.0) > 1.0: pl["st_t"] = now; self.ctx.set_pose(i, "stand"); self.ctx.inc("deck_walk_stand")   # v59i USER: no crouch-walking on ships
        self.deck_progress(i, v, pl, bl, pth, now)
        if DECK_STALL_ON:   # s8t369 DECKSTALL (rules at DECK_STALL_ON): out after the post try / the back-step walk
            if pl.get("ds_fail"): return "fail", pl.pop("ds_fail")
            db_ = pl.get("ds_back")   # set by this tick's stall step - walked from here on before the re-plan (above)
            if db_ is not None:
                if now < db_[1] and math.hypot(db_[0][0] - bl[0], db_[0][2] - bl[2]) > 0.5: self.ctx.inc("deckstall_back_ticks"); return "walk", self.to_world(v, db_[0][0], db_[0][2])
                pl.pop("ds_back", None)
        if pl.get("deck_path") is None: return "walk", self.to_world(v, bl[0], bl[2])   # v59g: re-planned next tick around the learned block
        while len(pth) > 1 and math.hypot(pth[0][0] - bl[0], pth[0][2] - bl[2]) < 0.9 and pth[1][3] is None:
            if LADFLOOR_ON and abs(pth[0][1] - (bl[1] - 1.0)) > LADFLOOR_DY and not (DECK_STALL_ON and now < pl.get("ds_push", 0.0) and math.hypot(pth[0][0] - bl[0], pth[0][2] - bl[2]) < DS_SELF_M):   # s8t369 DECKSTALL PUSH
                self.ctx.inc("ladfloor_keep"); break   # s8t363 LADFLOOR (rules at LADFLOOR_ON): another floor's point is not reached
            if DECK_STALL_ON and LADFLOOR_ON and abs(pth[0][1] - (bl[1] - 1.0)) > LADFLOOR_DY: self.ctx.inc("deckstall_push")
            pth.pop(0)
        if len(pth) > 1 and pth[1][3] is not None and math.hypot(pth[0][0] - bl[0], pth[0][2] - bl[2]) < 1.2:   # at a ladder foot / top
            lad = (self.sd(v).get("ladders") or [])[pth[1][3]]; up = pth[1][1] > pth[0][1]
            if up:
                pl["climb"] = dict(k=pth[1][3], x=lad["centre"][0], z=lad["centre"][2], top=pth[1][1], y0=bl[1] - 1.0, t0=now); pth.pop(0)
                if lad.get("normal"):   # v59x: stand in front of the plane on the climbing (-normal) side, then walk into it along +normal
                    nx_, nz_ = lad["normal"]; c_ = pl["climb"]
                    c_.update(ta0=now, n=(nx_, nz_), cx=lad["centre"][0], cz=lad["centre"][2], ax=lad["centre"][0] - LADDER_FRONT_M * nx_, az=lad["centre"][2] - LADDER_FRONT_M * nz_, phase="align", ta=now,
                              x=lad["centre"][0] + LADDER_AIM_M * nx_, z=lad["centre"][2] + LADDER_AIM_M * nz_)
                    self.ctx.inc("ladder_start"); self.ctx.log(f"LADDER bot{i} {v['name']} #{pth[0][3]} climb {bl[1] - 1.0:.1f} -> {pth[0][1]:.1f}: to the front point ({c_['ax']:.2f},{c_['az']:.2f}) first")
                    return "walk", self.to_world(v, c_["ax"], c_["az"])
                self.ctx.inc("ladder_start"); self.ctx.log(f"LADDER bot{i} {v['name']} #{pth[0][3]} climb {bl[1] - 1.0:.1f} -> {pth[0][1]:.1f}")
                return "climb", (self.to_world(v, lad["centre"][0], lad["centre"][2]), pl["climb"])
            pth.pop(0); self.ctx.inc("ladder_down")   # going down: walk off the top onto the ladder (falls / slides [U])
        if now < self._post.get(i, 0.0):   # v59z2: just off a ladder - turn in place toward the next point first
            q_ = self.to_world(v, pth[0][0], pth[0][2])
            if abs(wrap(hd_of(q_[0] - b["x"], q_[1] - b["z"]) - b.get("hd", 0.0))) > POST_TURN_DEG:
                self.ctx.inc("ladder_post_turn"); return "climb", (q_, {"turn": True})
            self._post.pop(i, None)
        # v59z2: a DOWN ladder within PREPITCH_M along the path -> walk there with the view going down (climb_step 'walkpitch')
        dacc = math.hypot(pth[0][0] - bl[0], pth[0][2] - bl[2]); pre = pth[0][3] is not None and pth[0][1] < bl[1] - 1.0 - 0.5
        for j in range(len(pth) - 1):
            if pre or dacc > PREPITCH_M: break
            if pth[j + 1][3] is not None and pth[j + 1][1] < pth[j][1] - 0.5: pre = True; break
            dacc += math.dist(pth[j][:3], pth[j + 1][:3])
        if pre and dacc <= PREPITCH_M:
            self._pd.setdefault(i, now); self.ctx.inc("ladder_prepitch_ticks")
            return "climb", (self.to_world(v, pth[0][0], pth[0][2]), {"walkpitch": True})
        self._pd.pop(i, None)
        return "walk", self.to_world(v, pth[0][0], pth[0][2])
    def plane_box(self, W):
        """v59i: plane-local (x0, x1, z0, z1, y0, y1) from its physics part positions (wings / control surfaces / engines), cached per template"""
        c = self.__dict__.setdefault("_pbox", {}); nm = (W.get("name") or "").lower()
        if nm in c: return c[nm]
        ph = self.crew.data(W).get("phys"); box = None
        if isinstance(ph, str):
            try: import ast; ph = ast.literal_eval(ph)
            except (ValueError, SyntaxError): ph = None
        if isinstance(ph, dict):
            P = [w.get("pos") for w in ph.get("wings") or []] + [e.get("pos") for e in ph.get("engines") or []]
            P = [p for p in P if p and len(p) == 3]
            if P:
                xs = [p[0] for p in P]; ys = [p[1] for p in P]; zs = [p[2] for p in P]
                box = (min(xs) - PLANE_MARGIN_X, max(xs) + PLANE_MARGIN_X, min(zs) - PLANE_MARGIN_Z, max(zs) + PLANE_MARGIN_Z, min(ys) - 2.5, max(ys) + 1.0)
        c[nm] = box; return box
    def _lct_deck_vehs(self, S, excl):
        """s8t455 LCTWALK: land vehicles standing on landing craft S except root excl -> [(root, local x, local z, box, forward on S)]"""
        S = self.veh.v.get(S["root"]) or S   # (craft_walk passes a copy moved on to this tick; the vehicles' rows are of the same list as the craft's)
        out = []; crew = self.crew; sfx, sfz, srx, srz = self.axes(S)
        for W in self.veh.v.values():
            if W is S or W.get("root") == excl or W.get("y") is None or W.get("fx") is None or abs(W["x"] - S["x"]) > 30.0 or abs(W["z"] - S["z"]) > 30.0: continue
            if not self.veh.alive(W) or CRAFT_VT.get(W.get("vtype")) is not None or crew._veh_craft(W) is not S: continue
            f_ = (crew.data(W) or {}).get("footprint") or [-1.6, 1.6, -3.0, 3.0]; lx, _, lz = self.to_local(S, W["x"], W["y"], W["z"]); n_ = math.hypot(W["fx"], W["fz"]) or 1.0
            a_, b_ = W["fx"] / n_, W["fz"] / n_; out.append((W["root"], lx, lz, [float(q) for q in f_[:4]], (a_ * srx + b_ * srz, a_ * sfx + b_ * sfz)))
        return out
    def _lct_nodes(self, S, excl):
        """s8t455 LCTWALK: plane_nodes() for a landing craft: the deck nodes under the vehicles it carries (+ LCTW_PAD_M, half a man) -> (frozenset, signature)"""
        d = self.deck((S.get("name") or "").lower()); vs = self._lct_deck_vehs(S, excl)
        if d is None or not vs: return None, None
        sig = tuple(sorted((r, round(x * 2), round(z * 2), round(f[0] * 5), round(f[1] * 5)) for r, x, z, _, f in vs)); pc = self.__dict__.setdefault("_pncache", {})
        if (S["root"], sig) in pc: return pc[(S["root"], sig)], sig
        N = d[0]; out = set()
        for r, x, z, bx, (fx, fz) in vs:
            dx, dz = N[:, 0] - x, N[:, 2] - z; u = dx * fz - dz * fx; w = dx * fx + dz * fz
            out.update(np.flatnonzero((u > bx[0] - LCTW_PAD_M) & (u < bx[1] + LCTW_PAD_M) & (w > bx[2] - LCTW_PAD_M) & (w < bx[3] + LCTW_PAD_M)).tolist())
        if len(pc) > 200: pc.clear()
        pc[(S["root"], sig)] = frozenset(out); return pc[(S["root"], sig)], sig
    def on_lct_deck(self, W, b):
        """s8t455 LCTWALK: man b stands ON landing craft W (its well deck, stern, ladder or ramp) - not in the water / on the sand beside or under its hull; True without a
        deck graph. Sim s455c: men wading beside the landed LCT were offered its tank and walked the hull's bottom nodes"""
        d = self.deck((W.get("name") or "").lower())
        if d is None or b.get("y") is None: return True
        c = self.__dict__.setdefault("_lctfl", {}); t = (W.get("name") or "").lower(); lo = float(self.sd(W).get("keel_y") or -1.0) + 1.0; ok = (d[1] & 8) == 0
        if t not in c: m = ok & (d[0][:, 1] > lo); c[t] = float(np.median(d[0][m, 1])) if m.any() else None
        if c[t] is None: return True
        bl = self.to_local(W, b["x"], b["y"], b["z"]); fl = bl[1] - 1.0
        if fl >= c[t] - 0.5: return True
        q = self.near_idx(d, bl[0], bl[2], 1.0)
        return bool(len(q)) and bool(np.any(ok[q] & (d[0][q, 1] > lo) & (np.abs(d[0][q, 1] - fl) < 0.5)))
    def _craft_live(self, W):
        """s8t455 LCTWALK: craft W as it lies now - the vehicle list is up to 0.5 s old (4 m at 8 m/s): its driver's own row (x, z, heading; B rows give a driver the
        vehicle's place), or the list's row moved on along its heading by its speed; W itself at rest"""
        sp = W.get("speed") or 0.0
        if sp < 0.6: return W
        d = self.crew.driver_of(W); q = self.ctx.bots.get(d) if d is not None else None
        if q and q.get("x") is not None and q.get("hd") is not None and math.hypot(q["x"] - W["x"], q["z"] - W["z"]) < (40.0 if hasattr(self.veh, "drv_xz") else 12.0):
            h = math.radians(_vh498.sea_hd(q, W, time.time(), self.ctx)); px, pz = self.veh.drv_xz(d, q, W) if hasattr(self.veh, "drv_xz") else (q["x"], q["z"])   # s8t457 ROWXZ: his place less his offset (was his body: 13.5 m astern on the LCT)
            if math.hypot(px - W["x"], pz - W["z"]) < 12.0: return dict(W, x=px, z=pz, fx=math.sin(h), fz=math.cos(h))
        a = min(0.5, max(0.0, time.time() - (getattr(self.veh, "t", None) or time.time()))); fx, fz, _, _ = self.axes(W); return dict(W, x=W["x"] + fx * sp * a, z=W["z"] + fz * sp * a)
    def craft_walk(self, i, b, pl, v, now):
        """s8t455 LCTWALK (rules at LCTWALK_ON): man i, on foot on a large landing craft, boards v = a vehicle on its deck / its own wheel -> a board_walk()
        result along the craft's deck graph, or None = not such a case (walks as before)"""
        W = self.crew.craft_under(b.get("x"), b.get("y"), b.get("z"), skip=None if CRAFT_VT.get(v.get("vtype")) == "lcvp" else v)
        if W is None or self.is_ship(W) or not self._lct_big(W) or self.deck((W.get("name") or "").lower()) is None or self.crew.bot_swimming(b) or not self.on_lct_deck(W, b):
            if pl.get("lw_tgt") is not None:   # s8t457: he was on its deck a moment ago - say why the deck walk lets go (sim s457b: 'no path' every second, no reason logged)
                why_ = "no craft under him" if W is None else "a ship" if self.is_ship(W) else "craft too small" if not self._lct_big(W) else "no deck graph" if self.deck((W.get("name") or "").lower()) is None else "swimming" if self.crew.bot_swimming(b) else "not on its deck"
                self.ctx.inc("lctwalk_lost"); (self.ctx.rn("lctwalk_lost") <= 12) and self.ctx.log(f"LCTWALK bot{i} -> {v.get('name')}: deck walk ends - {why_} (he at ({b.get('x', 0):.1f},{b.get('y', 0):.1f},{b.get('z', 0):.1f}))")
            return None
        own = v.get("root") == W["root"]
        if own and pl.get("seat") != "driver": return None
        if not own and self.crew._veh_craft(v) is not W:   # a vehicle ashore: off the landed craft first
            if pl.get("lw_tgt") == v.get("root"):
                self.ctx.inc("lctwalk_tgt_off"); (self.ctx.rn("lctwalk_tgt_off") <= 12) and self.ctx.log(f"LCTWALK bot{i} -> {v.get('name')}: it no longer stands on {W.get('name')} (row at ({v.get('x', 0):.1f},{v.get('y') or 0:.1f},{v.get('z', 0):.1f}), craft at ({W['x']:.1f},{W.get('y') or 0:.1f},{W['z']:.1f}))")
            return self.craft_off(i, b, now)
        L = self._craft_live(W); bl = self.to_local(L, b["x"], b["y"], b["z"]); tpl = (W.get("name") or "").lower(); best = None; pl["lw_tgt"] = v["root"]
        for wx, wy, wz, rad in self.craft_entries(v, pl.get("seat") or "driver") or self.craft_entries(v, "driver"):
            lp = self.to_local(W, wx, wy, wz)
            if math.dist(lp, bl) < max(0.8, rad * 0.85): return "use", None
            tg = self.entry_node(tpl, bl, lp, rad)
            if tg is not None and (best is None or math.dist(tg, bl) < math.dist(best, bl)): best = tg
        self.ctx.inc("lctwalk_ticks")
        if best is None:
            self.ctx.inc("lctwalk_noentry"); (self.ctx.rn("lctwalk_noentry") <= 12) and self.ctx.log(f"LCTWALK bot{i} -> {v.get('name')} {pl.get('seat')}: no deck node of his piece at one of its entries (he at local ({bl[0]:.1f},{bl[1] - 1.0:.1f},{bl[2]:.1f}), craft speed {W.get('speed') or 0.0:.1f})")
            return ("walk", (b["x"], b["z"])) if (W.get("speed") or 0.0) >= 0.6 and now - pl.get("t0", now) < 30.0 else None   # under way: stands and looks again (the land planner knows no deck)
        if not pl.get("lw_log"):
            pl["lw_log"] = True; self.ctx.inc("lctwalk")
            if self.ctx.rn("lctwalk") <= 40: self.ctx.log(f"LCTWALK bot{i} on the deck of {W.get('name')} at local ({bl[0]:.1f},{bl[1] - 1.0:.1f},{bl[2]:.1f}) -> {'its wheel' if own else v.get('name')} {pl.get('seat')} at ({best[0]:.1f},{best[1]:.1f},{best[2]:.1f})")
        return self._board_walk2(i, b, pl, L, now, best[0], best[1], best[2], bl, nostraight=True)
    def _lct_big(self, W):
        ex = (self.sd(W) or {}).get("extent") or {"x": [0.0, 0.0], "z": [0.0, 0.0]}
        return ex["x"][1] - ex["x"][0] >= LCTW_MIN_W_M and ex["z"][1] - ex["z"][0] >= LCTW_MIN_L_M
    def craft_off(self, i, b, now, wait=False):
        """s8t455 LCTWALK: man i, on foot on the deck of a large landing craft that has landed, with nothing to board there, leaves it over the bow.
        -> a board_walk() result or None"""
        if b.get("x") is None or b.get("y") is None: return None
        W = self.crew.craft_under(b["x"], b["y"], b["z"], skip=None)
        if W is None or self.is_ship(W) or not self._lct_big(W) or self.crew.bot_swimming(b) or not self.on_lct_deck(W, b): return None
        d = self.deck((W.get("name") or "").lower())
        if d is None or not self.crew.craft_landed(W, now): return None
        bl = self.to_local(W, b["x"], b["y"], b["z"]); bow = self.sd(W)["extent"]["z"][1]; O = self.__dict__.setdefault("_lwo", {}); pl = O.get(i)
        if pl is None or pl["root"] != W["root"] or now - pl["seen"] > 3.0: pl = O[i] = dict(root=W["root"], t0=now, seen=now, seat="driver")
        pl["seen"] = now
        if wait and self.sd(W).get("spawners") and now - pl["t0"] < LCTW_WAIT_S: self.ctx.inc("lctoff_man_wait"); return "hold", None   # its next tank may come
        if now - pl["t0"] > LCTW_OFF_S + (LCTW_WAIT_S if wait else 0.0): self.ctx.inc("lctoff_man_giveup"); return None
        g_ = self.__dict__.setdefault("_lwg", {}); tpl = (W.get("name") or "").lower()
        if tpl not in g_:   # the foremost floor of the largest walkable piece nearest the keel line
            N, C = d[0], d[5]; ok = (N[:, 1] > float(self.sd(W).get("keel_y") or -1.0) + 1.0) & (np.abs(N[:, 0]) < 1.5) & ((d[1] & 8) == 0); g_[tpl] = None
            if ok.any(): m = ok & (C == np.bincount(C[ok]).argmax()) & (N[:, 1] < np.median(N[ok, 1]) + 0.6); k = int(np.flatnonzero(m)[np.argmax(N[m, 2] - 0.5 * np.abs(N[m, 0]))]); g_[tpl] = tuple(float(q) for q in N[k])
        g = g_[tpl]
        if g is None: return None
        self.ctx.inc("lctoff_man_ticks")
        if not pl.get("lg"):
            pl["lg"] = True; self.ctx.inc("lctoff_man")
            if self.ctx.rn("lctoff_man") <= 30: self.ctx.log(f"LCTWALK bot{i} on the landed {W.get('name')} at local ({bl[0]:.1f},{bl[1] - 1.0:.1f},{bl[2]:.1f}) with nothing to board -> over the bow")
        if bl[2] >= g[2] - 1.5 and abs(bl[1] - 1.0 - g[1]) < 1.2: return "walk", self.to_world(W, max(-1.0, min(1.0, bl[0])), bow + 6.0)
        return self._board_walk2(i, b, pl, W, now, g[0], g[1], g[2], bl, nostraight=True)
    def plane_nodes(self, S, excl):
        """v59i (USER s8t10: bots clip the planes spawned on the carrier deck - the deck graph is the ship mesh only): deck nodes under every plane
        parked on ship S (craft_ship, speed < 1 m/s) except the one being boarded -> (frozenset of nodes, signature) """
        tpl = (S.get("name") or "").lower(); d = self.deck(tpl)
        if d is None: return None, None
        N = d[0]; sig = []; sel = []; todo = []
        sfx, sfz, srx, srz = self.axes(S)
        for W in self.veh.v.values():
            if CRAFT_VT.get(W.get("vtype")) != "plane" or W.get("y") is None or not self.veh.alive(W): continue
            if (W.get("speed") or 0.0) > 1.0 or self.craft_ship(W) is not S: continue
            box = self.plane_box(W)
            if box is None: continue
            lx, ly, lz = self.to_local(S, W["x"], W["y"], W["z"])
            n = math.hypot(W["fx"], W["fz"]) or 1.0; wfx, wfz = W["fx"] / n, W["fz"] / n
            fx, fz = wfx * srx + wfz * srz, wfx * sfx + wfz * sfz   # plane forward in ship-local (x = right, z = forward)
            rx, rz = fz, -fx
            sig.append((W["root"], round(lx), round(lz), round(math.degrees(math.atan2(fx, fz)) / 5), W["root"] == excl))
            todo.append((W, lx, ly, lz, fx, fz, rx, rz, box))
        if not todo: return None, None
        sig = tuple(sorted(sig)); pc = self.__dict__.setdefault("_pncache", {})
        if (S["root"], sig) in pc: return pc[(S["root"], sig)], sig   # v59k: same planes, same places -> same nodes
        for W, lx, ly, lz, fx, fz, rx, rz, box in todo:
            r_ = math.hypot(max(abs(box[0]), abs(box[1])), max(abs(box[2]), abs(box[3]))); c_ = self.near_idx(d, lx, lz, r_)
            if not len(c_): continue
            q = N[c_]; dx, dz = q[:, 0] - lx, q[:, 2] - lz; u = dx * rx + dz * rz; w = dx * fx + dz * fz; dy = q[:, 1] - ly
            m = (u > box[0]) & (u < box[1]) & (w > box[2]) & (w < box[3]) & (dy > box[4]) & (dy < box[5])
            if W["root"] == excl:   # v59k USER s8t12 (screenshot: bots clip the Zero they board): the boarded plane blocks too, except within 4 m of its entries
                for ex_, ey_, ez_, er_ in self.craft_entries(W, "driver") + self.craft_entries(W, "gunner"):
                    elx, _, elz = self.to_local(S, ex_, ey_, ez_); m &= np.hypot(q[:, 0] - elx, q[:, 2] - elz) > 4.0
            sel.append(c_[m])
        res = frozenset(int(k) for a in sel for k in a) if sel else None
        if len(pc) > 200: pc.clear()
        pc[(S["root"], sig)] = res; return res, sig
    def blocked(self, root, now):
        d = self.blk.get(root)
        if not d: return None
        old = [k for k, t in d.items() if t < now]
        for k in old: d.pop(k)
        if old: bv = self.__dict__.setdefault("_bver", {}); bv[root] = bv.get(root, 0) + 1   # v59h2: new tree for the new block set
        return d or None
    def deck_progress(self, i, v, pl, bl, pth, now):
        """v59g (s8t6 FACT: 12 deck-walk STUCK events 'wall 0.5 m ahead vt 0x8F8670' = a seat object: parked planes beside the carrier aircraft spawn
        points; the deck graph is the ship mesh only): no progress -> block the deck nodes 0.4-1.6 m ahead toward the next waypoint (ship-local, not
        the goal) for DECK_BLOCK_S and re-plan. DECKWALK logs the walk every 5 s."""
        if DECK_LEARN_ON:   # s8t361 DECKLEARN (rules at DECK_LEARN_ON): a learned link walked fine is dropped
            try: self._dl_pass(i, v, pl, bl, now)
            except Exception as e_:
                self.ctx.inc("decklearn_exc")
                if self.ctx.rn("decklearn_exc") <= 3: self.ctx.log(f"DECKLEARN pass exception bot{i} {e_!r}")
        if DECK_STALL_ON:   # s8t369 DECKSTALL STALL (rules at DECK_STALL_ON): no deck progress for DS_STALL_S -> block round him, back-step / place, post, out
            try:
                if self._ds_stall(i, v, pl, bl, pth, now) is not None: return
            except Exception as e_:
                self.ctx.inc("deckstall_exc")
                if self.ctx.rn("deckstall_exc") <= 3: self.ctx.log(f"DECKSTALL stall exception bot{i} {e_!r}")
        dw = pl.get("dw"); pl["dw_n"] = pl.get("dw_n", 0) + 1
        if dw is None or now - dw[0] > DECK_STUCK_S * 3: pl["dw"] = (now, bl[0], bl[2]); pl["dw_n"] = 0; return
        tpl = (v.get("name") or "").lower()
        if now - pl.get("dw_log", 0.0) > 5.0:
            pl["dw_log"] = now; g = pth[-1]
            self.ctx.log(f"DECKWALK bot{i} {v['name']} local ({bl[0]:.1f},{bl[1] - 1.0:.1f},{bl[2]:.1f}) next ({pth[0][0]:.1f},{pth[0][1]:.1f},{pth[0][2]:.1f}) goal ({g[0]:.1f},{g[1]:.1f},{g[2]:.1f})"
                          f" pts {len(pth)} blocked {len(self.blk.get(v['root']) or {})} t {now - pl['t0']:.0f} s")
        if now - dw[0] < DECK_STUCK_S or pl["dw_n"] < DECK_STUCK_TICKS: return
        moved = math.hypot(bl[0] - dw[1], bl[2] - dw[2]); pl["dw"] = (now, bl[0], bl[2]); pl["dw_n"] = 0
        if moved >= DECK_STUCK_M or pl.get("climb"): pl["mv_t"] = now; return
        fzm_ = DECK_STUCK_M if REL_NOLEARN_ON else REL_STRAND_FROZEN_M   # s8t369 RELNOLEARN (rules at REL_NOLEARN_ON): frozen = a check that blocks at all
        if REL_STRAND_ON and moved < fzm_ and self._rs_frozen(i, bl):   # s8t362 RELSTRAND (rules at REL_STRAND_ON): a released man frozen at his seat's exit blocks / teaches nothing; review: a jittering man (>= REL_STRAND_FROZEN_M) gets the old DECKBLOCK
            e_ = self._rs[i]
            if e_["stage"] == 0: e_["fz"] += 1
            self.ctx.inc("relstrand_noblock"); return
        if REL_DEAD_ON and moved < fzm_:   # s8t364 RELDEAD (rules at REL_DEAD_ON): a frozen man with dead input / just released teaches nothing
            e_ = (self.__dict__.get("_rs") or {}).get(i) if REL_STRAND_ON else None
            rel_ = e_ is not None and e_["stage"] == 0 and now - e_["t"] < REL_STRAND_WIN_S and e_["S"] == v["root"]
            dead_ = now - (getattr(self.ctx, "inp_dead", None) or {}).get(i, -1e9) <= REL_STRAND_DEAD_S
            if rel_ or dead_:
                if rel_ and e_["foot"] is None:   # review: a deck walker is on foot - start the RELSTRAND count here (the watch saw a stale seat flag)
                    b_ = self.ctx.bots.get(i) or {}
                    e_["foot"] = now; e_["p0"] = bl; e_["fsol"] = b_.get("sol"); e_["dwfoot"] = True; self.ctx.inc("reldead_foot")
                if rel_: e_["fz"] += 1
                self.ctx.inc("reldead_noblock_rel" if rel_ else "reldead_noblock_dead"); return
        if DECK_FRESH_ON and self._deck_fresh(i, now): self.ctx.inc("decklearn_fresh_skip"); return   # s8t368 DECKFRESH (rule at DECK_FRESH_ON)
        d = self.deck(tpl)
        if d is None or not pth: return
        N = d[0]; q = pth[1] if len(pth) > 1 and math.hypot(pth[0][0] - bl[0], pth[0][2] - bl[2]) < 0.6 else pth[0]
        dx, dz = q[0] - bl[0], q[2] - bl[2]; n = math.hypot(dx, dz)
        if n < 0.3: return
        dx, dz = dx / n, dz / n; g = pth[-1]; fl = bl[1] - 1.0
        if math.hypot(g[0] - bl[0], g[2] - bl[2]) < 4.0: self.ctx.inc("deck_stuck_neargoal"); return   # v59h3: at the post - the bot waits there, nothing to learn
        pxw, pzw = self.to_world(v, bl[0] + dx * 1.0, bl[2] + dz * 1.0)   # v59h3: a soldier just ahead (s8t9 screenshots: bots queued along a wall)
        oth = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if j != i and bj.get("x") is not None and bj.get("veh") in (None, "0x00000000", "0")]
        hp_ = getattr(self.ctx, "human_pos", None)
        if hp_: oth.append((hp_[0], hp_[2]))
        if any(math.hypot(ox - pxw, oz - pzw) < 1.5 for ox, oz in oth): self.ctx.inc("deck_stuck_crowd"); return
        rel_x, rel_z = N[:, 0] - bl[0], N[:, 2] - bl[2]; along = rel_x * dx + rel_z * dz; side = np.abs(rel_x * dz - rel_z * dx)
        sel = np.nonzero((along > 0.4) & (along < 1.6) & (side < 0.8) & (np.abs(N[:, 1] - fl) < 1.0) & (np.hypot(N[:, 0] - g[0], N[:, 2] - g[2]) > 3.0))[0]
        if not len(sel): self.ctx.inc("deck_stuck_noblock"); return
        bk = self.blk.setdefault(v["root"], {})
        for k in sel: bk[int(k)] = now + DECK_BLOCK_S2
        bv = self.__dict__.setdefault("_bver", {}); bv[v["root"]] = bv.get(v["root"], 0) + 1
        pl["deck_path"] = None; pl["deck_t"] = 0.0; self.ctx.inc("deck_block")
        self.ctx.log(f"DECKBLOCK bot{i} {v['name']}: moved {moved:.2f} m in {DECK_STUCK_S:.1f} s at local ({bl[0]:.1f},{fl:.1f},{bl[2]:.1f}) heading to ({q[0]:.1f},{q[2]:.1f})"
                     f" -> {len(sel)} nodes blocked for {DECK_BLOCK_S2:.0f} s ({len(bk)} on this ship), re-plan")
        vh_ = None
        if DECK_LEARN_ON and DECK_VEH_ON:   # s8t368 DECKVEH (rule at DECK_VEH_ON): the step ends at a parked vehicle - blocked, not learned
            try: vh_ = self._deck_veh_at(v, pxw, pzw)
            except Exception: vh_ = None; self.ctx.inc("decklearn_veh_exc")
            if vh_ is not None:
                self.ctx.inc("decklearn_veh_skip")
                if self.ctx.rn("decklearn_veh_skip") <= DECK_LEARN_LOG_N: self.ctx.log(f"DECKLEARN {v['name']}: bot{i}'s block at local ({bl[0]:.1f},{fl:.1f},{bl[2]:.1f}) ends at the {vh_.get('name')} (a vehicle, not the deck) - not learned")
        if DECK_LEARN_ON and vh_ is None and REL_NOLEARN_ON and self._rel_nolearn(i, v, bl, now):   # s8t369 RELNOLEARN (rules at REL_NOLEARN_ON): a man just out of his post here teaches nothing
            vh_ = False; self.ctx.inc("decklearn_relpost_skip")
            if self.ctx.rn("decklearn_relpost_skip") <= DECK_LEARN_LOG_N:
                self.ctx.log(f"DECKLEARN {v['name']}: bot{i}'s block at local ({bl[0]:.1f},{fl:.1f},{bl[2]:.1f}) - released from a post of this ship < {REL_NOLEARN_S:.0f} s ago, within {REL_NOLEARN_M:.0f} m of it - not learned")
        if DECK_LEARN_ON and vh_ is None and DECK_STALL_ON:   # s8t369 DECKSTALL ROUND (rules at DECK_STALL_ON): one man's repeated blocks -> a block for this round
            try: self._ds_round(i, v, tpl, bl[0], fl, bl[2], dx, dz, now)
            except Exception as e_:
                self.ctx.inc("deckstall_exc")
                if self.ctx.rn("deckstall_exc") <= 3: self.ctx.log(f"DECKSTALL round exception bot{i} {e_!r}")
        if DECK_LEARN_ON and vh_ is None:   # s8t361 DECKLEARN (rules at DECK_LEARN_ON): a spot that repeats becomes a learned bad deck link
            try: self._dl_event(i, v, pl, tpl, bl[0], fl, bl[2], dx, dz)
            except Exception as e_:
                self.ctx.inc("decklearn_exc")
                if self.ctx.rn("decklearn_exc") <= 3: self.ctx.log(f"DECKLEARN event exception bot{i} {e_!r}")
    def _deck_fresh(self, i, now):
        """s8t368 DECKFRESH (rule at DECK_FRESH_ON): True when man i's row (re)appeared (spawnsel ctx.row_back / a new soldier object in spawn_tick),
        he was SPAWNFIX-placed or he sat in a seat within DECK_FRESH_S"""
        if now - (getattr(self.ctx, "row_back", None) or {}).get(i, -1e9) < DECK_FRESH_S: return True
        s0 = self.sp_sol.get(i)
        if s0 is not None and now - s0[1] < DECK_FRESH_S: return True
        f = self.sp_fix.get(i)
        if f and now - f[1] < DECK_FRESH_S: return True
        return now - (self.__dict__.get("_sp_veh_t") or {}).get(i, -1e9) < DECK_FRESH_S
    # ------------------------------------------------------------------ s8t369 RELNOLEARN (rules at REL_NOLEARN_ON)
    def _rl_note(self, S, c, now):
        """man c is released from his post on ship S now: the post spot (his seat row, ship-local) for _rel_nolearn - None = his first deck-walk spot"""
        b_ = self.ctx.bots.get(c) or {}
        p_ = self.to_local(S, b_["x"], b_.get("y", S.get("y") or 0.0), b_["z"]) if b_.get("x") is not None and b_.get("z") is not None else None
        d_ = self.__dict__.setdefault("_rlp", {}); d_[c] = [S["root"], p_, now]
        if len(d_) > 300:
            for k_ in [k_ for k_, e_ in d_.items() if now - e_[2] > REL_NOLEARN_S]: d_.pop(k_, None)
    def _rel_nolearn(self, i, v, bl, now):
        """True while man i was released from a post of ship v less than REL_NOLEARN_S ago and stands within REL_NOLEARN_M (xz) of that post"""
        e_ = (self.__dict__.get("_rlp") or {}).get(i)
        if e_ is None or e_[0] != v.get("root") or now - e_[2] > REL_NOLEARN_S: return False
        if e_[1] is None: e_[1] = bl
        return math.hypot(bl[0] - e_[1][0], bl[2] - e_[1][2]) < REL_NOLEARN_M
    # ------------------------------------------------------------------ s8t369 DECKSTALL (rules at DECK_STALL_ON)
    def _ds_links(self, tpl):
        """the per-round blocks (ROUND) of ship template tpl; a new round (ctx.rbase) drops them all"""
        D = self.__dict__.get("_dsr")
        if D is None: return []
        if D["rb"] is not self.ctx.__dict__.get("rbase"):
            self._dsr = None
            if D["links"]: self._dl_ver = self.__dict__.get("_dl_ver", 0) + 1
            return []
        return D["links"].get(tpl) or []
    def _ds_round(self, i, v, tpl, ax, fy, az, dx, dz, now):
        """ROUND: a DECKBLOCK of man i at ship-local (ax, fy, az) heading (dx, dz) - his DS_ROUND_N-th on that spot this round makes it a round block"""
        self._ds_links(tpl)
        rb = self.ctx.__dict__.get("rbase"); D = self.__dict__.get("_dsr")
        if D is None: D = self._dsr = {"rb": rb, "c": {}, "links": {}}
        lst = D["c"].setdefault((tpl, i), [])
        c = self._dl_match(lst, ax, fy, az, dx, dz)
        if c is None:
            c = {"a": [round(ax, 2), round(fy, 2), round(az, 2)], "d": [round(dx, 3), round(dz, 3)], "n": 0}; lst.append(c)
            if len(lst) > 40: lst.pop(0)
        c["n"] += 1
        if c["n"] != DS_ROUND_N: return None
        L = D["links"].setdefault(tpl, [])
        if self._dl_match(L, ax, fy, az, dx, dz) is not None: return None
        L.append({"a": list(c["a"]), "d": list(c["d"]), "i": i, "t": now}); self._dl_ver = self.__dict__.get("_dl_ver", 0) + 1; self.ctx.inc("deckstall_round")
        if self.ctx.rn("deckstall_round") <= DS_LOG_N:
            self.ctx.log(f"DECKSTALL {v.get('name')}: bot{i} blocked {DS_ROUND_N}x at local ({c['a'][0]:.1f},{c['a'][1]:.1f},{c['a'][2]:.1f}) heading ({c['d'][0]:+.2f},{c['d'][1]:+.2f})"
                         f" -> blocked for the rest of this round ({len(L)} on this ship, not saved)")
        return L[-1]
    def deck_out(self, i, S, now):
        """True while man i's deck walk on ship S failed by STALL less than DS_OUT_KEEP_S ago (no deck boarding there: crew.want_board / ship_hold)"""
        if not DECK_STALL_ON or S is None: return False
        e_ = (self.__dict__.get("_dso") or {}).get(i)
        return e_ is not None and e_[0] == S.get("root") and now - e_[1] < DS_OUT_KEEP_S
    def _ds_active(self, i, v, pl, now):
        """s8t369 review: True while man i's back-step walk or stall step 1 / 2 runs on ship v (his deck walk does not fail by 'no deck path' then)"""
        db_ = pl.get("ds_back")
        if db_ is not None and now < db_[1]: return True
        e_ = (self.__dict__.get("_dks") or {}).get(i)
        return e_ is not None and e_["S"] == v.get("root") and e_["st"] in (1, 2) and now - e_["seen"] <= DS_GAP_S
    def _ds_log(self, msg):
        self.ctx.inc("deckstall_log")
        if self.ctx.rn("deckstall_log") <= DS_LOG_N: self.ctx.log(msg)
    @staticmethod
    def _ds_rem(bl, pth):
        """s8t447 DECKPROG: metres of deck path left from bl along pth (xz)"""
        r = math.hypot(pth[0][0] - bl[0], pth[0][2] - bl[2])
        for a, b in zip(pth, pth[1:]): r += math.hypot(b[0] - a[0], b[2] - a[2])
        return r
    def _ds_stall(self, i, v, pl, bl, pth, now):
        """STALL: man i's deck progress on ship v (any deck walk, kept across plans) -> block round him / back-step or place, then E at a post, then out"""
        ds = self.__dict__.setdefault("_dks", {}); e = ds.get(i); root = v["root"]
        if e is not None and e["st"] == 3 and e["S"] == root and now - e["t3"] < DS_OUT_KEEP_S: e["seen"] = now; return None
        mv_ = math.hypot(bl[0] - e["p"][0], bl[2] - e["p"][2]) >= DS_PROG_M if e is not None else True
        if DECKPROG_ON and mv_ and e is not None and pth and e.get("rem") is not None and e["S"] == root and abs(bl[1] - e["p"][1]) <= 1.0:   # s8t447 DECKPROG (rule at DECKPROG_ON)
            g_ = pth[-1]; rem_ = self._ds_rem(bl, pth)
            if math.hypot(g_[0] - e["g"][0], g_[2] - e["g"][2]) < 1.0: ok_ = rem_ <= e["rem"] - DS_PROG_M
            else: ok_ = math.hypot(g_[0] - bl[0], g_[2] - bl[2]) <= math.hypot(g_[0] - e["p"][0], g_[2] - e["p"][2]) - DS_PROG_M
            if not ok_: mv_ = False; self.ctx.inc("deckstall_rock")
        if (e is None or e["S"] != root or now - e["seen"] > DS_GAP_S or e["st"] == 3 or mv_
                or abs(bl[1] - e["p"][1]) > 1.0):
            if e is not None and 0 < e["st"] < 3 and e["S"] == root and now - e["seen"] <= DS_GAP_S:
                self.ctx.inc("deckstall_moved"); self._ds_log(f"DECKSTALL bot{i} {v.get('name')}: walks again after step {e['st']} ({now - e['t']:.0f} s)")
            ds[i] = {"S": root, "p": bl, "t": now, "seen": now, "st": 0, "g": pth[-1] if pth else None, "rem": self._ds_rem(bl, pth) if pth else None}
            if len(ds) > 200:
                for k_ in [k_ for k_, q_ in ds.items() if now - q_["seen"] > 120.0]: ds.pop(k_, None)
            return None
        e["seen"] = now; T = now - e["t"]; tpl = (v.get("name") or "").lower(); fl = bl[1] - 1.0
        if e["st"] == 0 and T >= DS_STALL_S:
            e["st"] = 1; e["t1"] = now; nb_ = 0; g = pth[-1] if pth else None
            # s8t369 review DECKSTALL HALF RING (USER 2026-12-08 Wake test 13:34). FACTS [V naval.py deck_tree / _ds_stall]: the full ring of nodes
            # 0.6-1.5 m round him (0.5 m grid) made every way out cost DECK_BLOCKED_W alike (no deck path at all without scipy), so the re-plan kept the
            # stuck way, and the 90 s block hit every man of the ship. RULE [D] (switch deckstall): only the half ring toward his next path point is blocked,
            # for DS_RING_S, never his own node, and the nodes on the lane to his back-step node are freed again. 0 = as before (the switch off = no stall rule).
            hx_ = hz_ = None; q0_ = None
            if pth:
                q0_ = pth[1] if len(pth) > 1 and math.hypot(pth[0][0] - bl[0], pth[0][2] - bl[2]) < 0.6 else pth[0]
                n0_ = math.hypot(q0_[0] - bl[0], q0_[2] - bl[2])
                if n0_ >= 0.3: hx_, hz_ = (q0_[0] - bl[0]) / n0_, (q0_[2] - bl[2]) / n0_
            d = self.deck(tpl); new_ = []
            if d is not None:
                N = d[0]; bk = self.blk.setdefault(root, {})
                c_ = self.near_idx(d, bl[0], bl[2], DS_RING_M1); own_ = None
                if len(c_):
                    own_ = int(c_[int(np.argmin(np.hypot(N[c_, 0] - bl[0], N[c_, 2] - bl[2]) + 4.0 * np.abs(N[c_, 1] - fl)))])
                for k in c_:
                    q = N[int(k)]; dd = math.hypot(float(q[0]) - bl[0], float(q[2]) - bl[2])
                    if int(k) == own_ or (hx_ is not None and (float(q[0]) - bl[0]) * hx_ + (float(q[2]) - bl[2]) * hz_ < 0.0): continue
                    if DS_RING_M0 <= dd <= DS_RING_M1 and abs(float(q[1]) - fl) < 1.0 and (g is None or math.hypot(float(q[0]) - g[0], float(q[2]) - g[2]) > 3.0):
                        if int(k) not in bk: new_.append(int(k))
                        bk[int(k)] = now + DS_RING_S; nb_ += 1
                if nb_: bv = self.__dict__.setdefault("_bver", {}); bv[root] = bv.get(root, 0) + 1
            pl["deck_path"] = None; pl["deck_t"] = 0.0; pl["ds_push"] = now + DS_BACK_S
            dead_ = now - (getattr(self.ctx, "inp_dead", None) or {}).get(i, -1e9) <= REL_STRAND_DEAD_S
            nd = self._rs_node(v, bl, i); how_ = "no free deck node 1-4 m off"
            if nd is not None and new_ and d is not None:   # s8t369 review DECKSTALL HALF RING: the lane to his back-step node stays open
                lx_, lz_ = nd[0] - bl[0], nd[2] - bl[2]; ln_ = math.hypot(lx_, lz_) or 1.0; lx_, lz_ = lx_ / ln_, lz_ / ln_; fr_ = 0
                for k in new_:
                    q = d[0][k]; rx_, rz_ = float(q[0]) - bl[0], float(q[2]) - bl[2]
                    if -0.3 <= rx_ * lx_ + rz_ * lz_ <= ln_ + 0.3 and abs(rx_ * lz_ - rz_ * lx_) < DS_LANE_M: self.blk[root].pop(k, None); nb_ -= 1; fr_ += 1
                if fr_: self.ctx.inc("deckstall_lane"); bv = self.__dict__.setdefault("_bver", {}); bv[root] = bv.get(root, 0) + 1
            if nd is not None and dead_:
                wx, wz = self.to_world(v, nd[0], nd[2]); wy = (v.get("y") or 0.0) + nd[1] + 1.3   # floor + 1.3 m as SPAWNFIX / RELSTRAND
                self.ctx.send(f"place {i} {wx:.2f} {wy:.2f} {wz:.2f}"); self.ctx.inc("deckstall_place"); how_ = f"no input reaches him - placed on ({nd[0]:.1f},{nd[1]:.1f},{nd[2]:.1f})"
            elif nd is not None:
                self.ctx.send(f"jump {i} 200"); pl["ds_back"] = (nd, now + DS_BACK_S); self.ctx.inc("deckstall_back"); how_ = f"jumps and steps to ({nd[0]:.1f},{nd[1]:.1f},{nd[2]:.1f})"
            self.ctx.inc("deckstall_stall")
            self._ds_log(f"DECKSTALL bot{i} {v.get('name')}: {T:.0f} s without {DS_PROG_M:.0f} m of deck progress at local ({bl[0]:.1f},{fl:.1f},{bl[2]:.1f}) -> {nb_} nodes round him"
                         f" blocked {DECK_BLOCK_S:.0f} s, re-plan, {how_}")
            return 1
        if e["st"] == 1 and now - e["t1"] >= DS_POST_S:
            e["st"] = 2; e["t2"] = now; self.ctx.inc("deckstall_post")
            if str(root).startswith("0x"): self.ctx.send(f"use {i} {root} gunner")
            self._ds_log(f"DECKSTALL bot{i} {v.get('name')}: still stalled {T:.0f} s at local ({bl[0]:.1f},{fl:.1f},{bl[2]:.1f}) -> E at a ship post (5 m reach)")
            return 2
        if e["st"] == 2 and now - e["t2"] >= DS_OUT_S:
            e["st"] = 3; e["t3"] = now; self.__dict__.setdefault("_dso", {})[i] = (root, now); self.ctx.inc("deckstall_out")
            pl["ds_fail"] = f"deck stall: {T:.0f} s without {DS_PROG_M:.0f} m of progress - no deck boarding here for {DS_OUT_KEEP_S:.0f} s (over the side)"
            self._ds_log(f"DECKSTALL bot{i} {v.get('name')}: no post took him, {T:.0f} s stalled -> deck walk fails, no deck boarding on this ship for {DS_OUT_KEEP_S:.0f} s (ship_hold: over the side)")
            return 3
        return None
    def _deck_veh_at(self, S, wx, wz):
        """s8t368 DECKVEH (rule at DECK_VEH_ON) -> the plane / craft parked on ship S whose footprint + DECK_VEH_PAD_M holds world (wx, wz), else None
        (footprint = the plane template's collision box from airframes (air.af_box), else a DECK_VEH_R_M circle)"""
        air_ = self.air
        for W in self.veh.v.values():
            if W is S or W.get("x") is None or W.get("z") is None: continue
            if abs(wx - W["x"]) > 20.0 or abs(wz - W["z"]) > 20.0: continue
            if self.craft_ship(W) is not S: continue
            ex_, ez_ = wx - W["x"], wz - W["z"]
            bx_ = air_.af_box((W.get("name") or "").lower()) if air_ is not None else None
            fx_, fz_ = W.get("fx"), W.get("fz")
            n_ = math.hypot(fx_ or 0.0, fz_ or 0.0)
            if bx_ is not None and n_ > 1e-6:
                fx_, fz_ = fx_ / n_, fz_ / n_
                lz_ = ex_ * fx_ + ez_ * fz_; lx_ = ex_ * fz_ - ez_ * fx_   # +x right wing (rx, rz = fz, -fx), +z nose
                if bx_[0] - DECK_VEH_PAD_M <= lx_ <= bx_[1] + DECK_VEH_PAD_M and bx_[2] - DECK_VEH_PAD_M <= lz_ <= bx_[3] + DECK_VEH_PAD_M: return W
            elif math.hypot(ex_, ez_) <= DECK_VEH_R_M + DECK_VEH_PAD_M: return W
        return None
    # ------------------------------------------------------------------ s8t361 DECKLEARN (rules at DECK_LEARN_ON)
    def _dl_data(self):
        """the learned bad deck links + candidates {'ships': {tpl: {'links': [...], 'cand': [...]}}}, read once from Maps/<level>/deck_learned.json"""
        D = self.__dict__.get("_dl")
        if D is not None: return D
        D = self._dl = {"ships": {}}; md = self.__dict__.get("md")
        if not md: return D
        try:
            with open(os.path.join(md, DECK_LEARN_FILE)) as f_: j_ = json.load(f_)
        except (OSError, ValueError): return D
        sh_ = j_.get("ships") if isinstance(j_, dict) else None
        if not isinstance(sh_, dict): return D
        def ok(e):
            try: return isinstance(e, dict) and len(e["a"]) == 3 and len(e["d"]) == 2 and all(isinstance(q, (int, float)) for q in list(e["a"]) + list(e["d"]))
            except (KeyError, TypeError): return False
        for k, s_ in sh_.items():
            if isinstance(s_, dict):
                D["ships"][str(k)] = {"links": [e for e in (s_.get("links") or []) if ok(e)][-DECK_LEARN_MAX:], "cand": [e for e in (s_.get("cand") or []) if ok(e)][-DECK_CAND_MAX:]}
        return D
    def _dl_tok(self):
        """this brain's round token: its start time + the rounds it saw (ctx.rbase - roundsum puts a new dict there at each round start)"""
        rb = self.ctx.__dict__.get("rbase")
        if "_dl_rbo" not in self.__dict__ or self._dl_rbo is not rb: self._dl_rbo = rb; self._dl_rn = self.__dict__.get("_dl_rn", 0) + 1
        return f"{self.__dict__.setdefault('_dl_t0', time.time()):.0f}.{self._dl_rn}"
    def _dl_match(self, lst, ax, fy, az, dx, dz):
        for e in lst:
            a, d = e["a"], e["d"]
            if math.hypot(ax - a[0], az - a[2]) <= DECK_LEARN_R_M and abs(fy - a[1]) <= DECK_LEARN_DY and dx * d[0] + dz * d[1] >= DECK_LEARN_COS: return e
        return None
    def _dl_log(self, key, msg):
        self.ctx.inc(key)
        if self.ctx.rn(key) <= DECK_LEARN_LOG_N: self.ctx.log(msg)
    def _dl_event(self, i, v, pl, tpl, ax, fy, az, dx, dz):
        """a DECKBLOCK of bot i at ship-local (ax, floor fy, az) heading (dx, dz) on ship v (template tpl) -> the learned link hit again, the candidate, or
        the link it became"""
        pl.pop("dl_at", None)
        D = self._dl_data(); sh = D["ships"].setdefault(tpl, {"links": [], "cand": []}); now_ = round(time.time())
        L = self._dl_match(sh["links"], ax, fy, az, dx, dz)
        if L is not None:   # walked into again (nothing else connected / started on it): counted
            L["n"] = int(L.get("n", 0)) + 1; L["t"] = now_; self.ctx.inc("decklearn_link_hit"); self._dl_save(); return L
        tok = self._dl_tok(); c = self._dl_match(sh["cand"], ax, fy, az, dx, dz)
        if c is None:
            c = {"a": [round(ax, 2), round(fy, 2), round(az, 2)], "d": [round(dx, 3), round(dz, 3)], "n": 0, "rounds": 0, "rtok": None, "men": 0, "t": now_}
            sh["cand"].append(c); self.ctx.inc("decklearn_cand_new")
            while len(sh["cand"]) > DECK_CAND_MAX: sh["cand"].remove(min(sh["cand"], key=lambda e: e.get("t", 0)))
        else:   # the spot = the mean of its events (start, heading)
            n_ = max(1, int(c.get("n", 1)))
            c["a"] = [round((c["a"][k] * n_ + q) / (n_ + 1), 2) for k, q in enumerate((ax, fy, az))]
            dx2, dz2 = c["d"][0] * n_ + dx, c["d"][1] * n_ + dz; dn_ = math.hypot(dx2, dz2) or 1.0; c["d"] = [round(dx2 / dn_, 3), round(dz2 / dn_, 3)]
        if c.get("rtok") != tok: c["rtok"] = tok; c["rounds"] = int(c.get("rounds", 0)) + 1; c["_men"] = set()
        men = c.setdefault("_men", set()); men.add(i); c["men"] = len(men); c["n"] = int(c.get("n", 0)) + 1; c["t"] = now_
        nm_ = v.get("name") or tpl
        if c["men"] >= DECK_LEARN_MEN or c["rounds"] >= DECK_LEARN_ROUNDS:
            sh["cand"].remove(c); L = {k: q for k, q in c.items() if not k.startswith("_")}
            L["why"] = f"{c['men']} men in a round" if c["men"] >= DECK_LEARN_MEN else f"{c['rounds']} rounds"
            sh["links"].append(L)
            while len(sh["links"]) > DECK_LEARN_MAX: sh["links"].remove(min(sh["links"], key=lambda e: e.get("t", 0)))
            self._dl_ver = self.__dict__.get("_dl_ver", 0) + 1; self.ctx.inc("decklearn_learned"); fp_ = self._dl_save()
            self._dl_log("decklearn_log2", f"DECKLEARN {nm_}: LEARNED bad deck link at local ({L['a'][0]:.1f},{L['a'][1]:.1f},{L['a'][2]:.1f}) heading ({L['d'][0]:+.2f},{L['d'][1]:+.2f})"
                         f" - {L['why']} (bot{i}, {L['n']} DECKBLOCKs) -> blocked like a DECKBLOCK from now on ({len(sh['links'])} on this ship, {'saved' if fp_ else 'NOT saved'})")
            return L
        self._dl_save()
        self._dl_log("decklearn_log", f"DECKLEARN {nm_}: deck stuck spot local ({c['a'][0]:.1f},{c['a'][1]:.1f},{c['a'][2]:.1f}) heading ({c['d'][0]:+.2f},{c['d'][1]:+.2f}) - bot{i},"
                     f" {c['men']} men this round, {c['rounds']} round(s), {c['n']} DECKBLOCKs: candidate (learned at {DECK_LEARN_MEN} men in a round or {DECK_LEARN_ROUNDS} rounds)")
        return c
    def _dl_nodes(self, tpl):
        """-> (frozenset of the deck nodes the learned links of ship template tpl block - as DECKBLOCK: 0.4-1.6 m ahead, < 0.8 m aside, floor +-1 m - or
        None, version)"""
        rl_ = self._ds_links(tpl) if DECK_STALL_ON else []   # s8t369 DECKSTALL ROUND: this round's one-man blocks too (read before the version: a new round bumps it)
        ver = self.__dict__.get("_dl_ver", 0); c = self.__dict__.setdefault("_dl_nc", {}); e = c.get(tpl)
        if e is not None and e[1] == ver: return e
        lk = list((self._dl_data()["ships"].get(tpl) or {}).get("links") or []) + list(rl_)
        d = self.deck(tpl) if lk else None; res = None
        if d is not None:
            N = d[0]; sel = set()
            for L in lk:
                (ax, fy, az), (dx, dz) = L["a"], L["d"]
                rx, rz = N[:, 0] - ax, N[:, 2] - az; al = rx * dx + rz * dz; sd = np.abs(rx * dz - rz * dx)
                sel.update(int(k) for k in np.nonzero((al > 0.4) & (al < 1.6) & (sd < 0.8) & (np.abs(N[:, 1] - fy) < 1.0))[0])
            res = frozenset(sel) or None
        c[tpl] = (res, ver); return c[tpl]
    def _dl_pass(self, i, v, pl, bl, now):
        """a deck walker who walks a learned link fine - from within DECK_LEARN_AT_M of its start DECK_LEARN_PASS_M along it within DECK_LEARN_PASS_S, on
        its floor, no DECKBLOCK meanwhile (_dl_event clears the mark) - drops it"""
        sh = ((self.__dict__.get("_dl") or {}).get("ships") or {}).get((v.get("name") or "").lower())
        lk = (sh or {}).get("links")
        if not lk: return
        fl = bl[1] - 1.0; at = pl.get("dl_at")
        if at is not None:
            L = next((e for e in lk if (tuple(e["a"]), tuple(e["d"])) == at[0]), None)
            if L is None or now - at[1] > DECK_LEARN_PASS_S: pl.pop("dl_at", None)
            else:
                (ax, fy, az), (dx, dz) = L["a"], L["d"]; rx, rz = bl[0] - ax, bl[2] - az
                if rx * dx + rz * dz >= DECK_LEARN_PASS_M and abs(rx * dz - rz * dx) < 1.0 and abs(fl - fy) < 1.0:
                    lk.remove(L); pl.pop("dl_at", None); self._dl_ver = self.__dict__.get("_dl_ver", 0) + 1; self.ctx.inc("decklearn_drop"); fp_ = self._dl_save()
                    self._dl_log("decklearn_log2", f"DECKLEARN {v.get('name')}: bot{i} walked the learned bad deck link at local ({ax:.1f},{fy:.1f},{az:.1f}) heading ({dx:+.2f},{dz:+.2f})"
                                 f" fine -> dropped ({len(lk)} left on this ship, {'saved' if fp_ else 'NOT saved'})")
                    return
        for L in lk:
            ax, fy, az = L["a"]
            if math.hypot(bl[0] - ax, bl[2] - az) < DECK_LEARN_AT_M and abs(fl - fy) < 1.0: pl["dl_at"] = ((tuple(L["a"]), tuple(L["d"])), now); break
    def _dl_save(self):
        """-> the file written (Maps/<level>/deck_learned.json, via .tmp) or None"""
        md = self.__dict__.get("md"); D = self.__dict__.get("_dl")
        if not md or D is None: return None
        fp = os.path.join(md, DECK_LEARN_FILE)
        out = {"note": "s8t361 DECKLEARN (brainlib/naval.py): learned bad deck links per ship template - 'a' ship-local [x, floor y, z] start, 'd' [dx, dz] heading;"
                       " 'cand' = seen, not learned yet", "ver": 1,
               "ships": {k: {kk: [{a: q for a, q in e.items() if not a.startswith("_")} for e in (s_.get(kk) or [])] for kk in ("links", "cand")} for k, s_ in D["ships"].items()}}
        try:
            tmp = fp + ".tmp"
            with open(tmp, "w", newline="\n") as f_: json.dump(out, f_, indent=0)
            os.replace(tmp, fp); return fp
        except OSError as e_:
            self.ctx.inc("decklearn_save_fail")
            if self.ctx.rn("decklearn_save_fail") <= 3: self.ctx.log(f"DECKLEARN save failed {e_!r}")
            return None
    def _lad_round_pt(self, v, cl, bl, lat):
        """s8t364 LADROUND: a point beside ladder cl['k'] on its plane (half its width + LAD_ROUND_M to the side) with a deck node at the bot's floor
        within 0.5 m - the bot's own side first; None = neither side has deck there"""
        L = (self.sd(v).get("ladders") or [])[cl["k"]]; w = 0.5 * float(L.get("width") or 1.0) + LAD_ROUND_M
        nx, nz = cl["n"]; tx, tz = -nz, nx; d = self.deck((v.get("name") or "").lower()); fl = bl[1] - 1.0
        for s in ((1.0, -1.0) if lat >= 0.0 else (-1.0, 1.0)):
            x, z = cl["cx"] + s * w * tx, cl["cz"] + s * w * tz
            if d is None: return (x, z)
            c = self.near_idx(d, x, z, 0.5)
            if len(c) and bool(np.any(np.abs(d[0][c][:, 1] - fl) < 0.6)): return (x, z)
        return None
    def _lad_banned(self, v, pth, now):
        """s8t364 LADBAN: True when deck path pth climbs a ladder of ship v that is banned now (_lad_fail)"""
        lb = self.__dict__.get("_lban") or {}
        return any(p[3] is not None and lb.get((v["root"], p[3]), 0.0) > now for p in pth or [])
    def on_ladder(self, v, bl):
        """v59j: (index, ladder) when the bot stands within 1.2 m (x / z) of a ladder of this ship with its floor between the ladder's foot + 0.5 m
        and top - 1.0 m and no deck node at that height (it hangs on the rungs), else None"""
        fl = bl[1] - 1.0
        for k, L in enumerate(self.sd(v).get("ladders") or []):
            if math.hypot(bl[0] - L["centre"][0], bl[2] - L["centre"][2]) < 1.2 and L["bottom_y"] + 0.5 < fl < L["top_y"] - 1.0 and not self.on_deck_node(v, bl): return k, L
        return None
    def ship_moving(self, v):
        """v59z9: the ship drives / turns (SHIP controller state: spd m/s, rate deg/s)"""
        st = self.__dict__.get("st", {}).get(v.get("root")) if isinstance(self.__dict__.get("st"), dict) else None
        if st and time.time() - st.get("drv_t", 0.0) > 2.0: return False   # s8t54 audit: no driver ticks for 2 s -> the last speed is stale (ladders used the moving-ship push on a stopped ship) [D]
        return bool(st) and (st.get("spd", 0.0) > MOVE_SHIP_MS or abs(st.get("rate", 0.0)) > MOVE_SHIP_DPS)
    def latched(self, v, bl):
        """v59z8 (s8t38 FACT: bot33 Fletcher #0 stood 45 s at (+0.47, +0.09) from the ladder centre, floor 4.35 = 0.45 m above the foot floor 3.9,
        motionless - it had walked into the ladder on its deck path and hung on the lowest rung; on_ladder() missed it (a deck node 0.45 m below
        counts as 'on a deck' within 0.6 m) and the deck-walk stuck rule skips blocks within 4 m of the goal (the top node above it)): -> (k, L)
        when the bot is within LATCH_XZ of a ladder centre, its floor more than 0.3 m above the ladder foot and below top - 1.0, and no deck node
        within 0.8 m (xz) at its own floor height (+-LATCH_DY)"""
        fl = bl[1] - 1.0; d = self.deck((v.get("name") or "").lower())
        for k, L in enumerate(self.sd(v).get("ladders") or []):
            if math.hypot(bl[0] - L["centre"][0], bl[2] - L["centre"][2]) < LATCH_XZ and L["bottom_y"] + 0.3 < fl < L["top_y"] - 1.0:
                if d is not None:
                    c = self.near_idx(d, bl[0], bl[2], 0.8)
                    if len(c) and bool(np.any(np.abs(d[0][c][:, 1] - fl) < LATCH_DY)): continue
                return k, L
        return None
    def on_deck_node(self, v, bl):
        d = self.deck((v.get("name") or "").lower())
        if d is None: return True
        c = self.near_idx(d, bl[0], bl[2], 1.2)
        if not len(c): return False
        q = d[0][c]; m = (q[:, 0] - bl[0]) ** 2 + (q[:, 2] - bl[2]) ** 2 < 1.2 ** 2   # v59k: 1.2 m, |dy| < 0.6 (s8t12: 2083 false 'on the ladder' at #11's top)
        return bool(np.any(np.abs(q[m, 1] - (bl[1] - 1.0)) < 0.6))
    def walk_on(self, i):
        """v59z4: Walk key for the slow last metres to a ladder"""
        if i not in self.__dict__.setdefault("_walkon", set()): self._walkon.add(i); self.ctx.send(f"ctlx {i} 12 1"); self.ctx.send(f"ctlx {i} 13 0")
    def walk_off(self, i):
        """v59z3: release the Walk key set for the slow ladder approach"""
        if i in self.__dict__.get("_walkon", set()): self._walkon.discard(i); self.ctx.send(f"ctlx {i} 12 0"); self.ctx.send(f"ctlx {i} 13 1")
    def climb_step(self, i, b, tgt):
        """[U - first version, LADDER lines measure it] USER: ladders / ropes = run up, look up, move forward. Face the ladder centre, throttle
        forward, pitch up: lookY -1 (soldier lookY +1 = pitch -30 deg/s [V REFERENCE 3.2]; 'up' = which sign [U])"""
        (wx, wz), cl = tgt; e = wrap(hd_of(wx - b["x"], wz - b["z"]) - b.get("hd", 0.0))
        if math.hypot(wx - b["x"], wz - b["z"]) < 0.4: e = 0.0
        look = max(-1.0, min(1.0, e / 90.0))   # lookX +1 ~ 85-93 deg/s [V REFERENCE 3.3]
        if cl.get("wppush"):   # v59z7: per-frame push into the plane, Walk key, view up
            self.walk_on(i); x2, z2 = cl["wppush"]
            self.ctx.send(f"ctl {i} 1.00 0.000 700 0 {LADDER_LY:.2f}"); self.ctx.send(f"wp {i} 700 0.10 {x2:.2f} {z2:.2f}"); self.ctx.inc("ladder_push_ticks"); return
        if cl.get("wpgo"):   # v59z5: DLL per-frame follower to the front point, then square-on into the plane
            (x0, z0), (x1, z1) = cl["wpgo"]
            self.ctx.send(f"ctl {i} 1.00 0.000 700"); self.ctx.send(f"wp {i} 700 {LAD_WP_R:.2f} {x0:.2f} {z0:.2f} {x1:.2f} {z1:.2f}"); self.ctx.inc("ladder_wp_ticks"); return
        if cl.get("stepoff"):   # v59z4: at the top - W toward the upper deck beyond the ladder, view level
            self.ctx.send(f"ctl {i} 1 {look:.3f} 400 0 0"); return
        if cl.get("walkpitch"):   # v59z2: walk on toward the down ladder, view going down (same sign as the descent)
            self.ctx.send(f"ctl {i} {1 if abs(e) < 60.0 else 0} {look:.3f} 400 0 {-LADDER_LY:.2f}"); return
        if cl.get("turn"):   # v59z2: off a ladder - turn in place toward the next point, view coming back up
            self.ctx.send(f"ctl {i} 0 {max(-1.0, min(1.0, e / 45.0)):.3f} 400 0 {LADDER_LY:.2f}"); return
        if cl.get("backing"):   # v59k: set by board_walk from the brain clock
            self.ctx.send(f"ctl {i} -1 {look:.3f} 400 0 0"); self.ctx.inc("ladder_back_ticks"); return
        if cl.get("down"):   # v59j: mode 0 = forward + look down, mode 1 = backward + look down; v59o mode 2 = look down LADDER_PITCH_S first, then forward
            md = cl.get("mode", 0)
            thr = 0 if (md == 2 and time.time() - cl.get("t0", 0.0) < cl.get("pw", LADDER_PITCH_S)) else (-1 if md == 1 else 1)
            self.ctx.send(f"ctl {i} {thr} {look:.3f} 400 0 {-LADDER_LY:.2f}"); self.ctx.inc("ladder_down_ticks"); return
        self.ctx.send(f"ctl {i} 1 {look:.3f} 400 0 {LADDER_LY:.2f}"); self.ctx.inc("ladder_ticks")
    # ------------------------------------------------------------------ v59c ship posts
    # USER 2026-11-03: AI that spawns on ships goes straight into the landing craft / planes (FACT: every ship SpawnPoint has setAIEnterOnSpawn 1
    # [V Objects.rfa: Enterprise / Shokaku / Fletcher / Hatsuzuki / PrinceOW]) - nobody stands on deck, so the carrier never gets a crew. DLL v103m
    # leaves those seats native (the native AI keeps flying / steering them); here: a ship with unmanned REACHABLE posts pulls bots out of the
    # planes parked on it / the landing craft hanging on it ('pull' = adopt, then E) and they walk to the posts (want_board). Order [D]: plane
    # gunner / passenger seats, landing-craft passengers, landing-craft gunners, plane pilots; never a landing-craft driver (the ferry).
    def reach_pcos(self, tpl):
        """seat PCOs of this ship template a bot standing at one of its soldier spawn points can reach (inside the entry radius or a deck path)"""
        if tpl in self.reach: return self.reach[tpl]
        sd = (self.nd.get("ships") or {}).get(tpl) or {}; out = set()
        for e in sd.get("seat_entries") or []:
            if e.get("pco") in out: continue
            rad = float(e.get("radius") or 2.0)
            for sp in sd.get("spawnpoints") or []:
                p = sp["pos"]
                if math.dist(e["pos"], p) < max(0.8, rad * 0.85) or self.entry_node(tpl, tuple(p), tuple(e["pos"]), rad) is not None:   # v59e: component rule
                    out.add(e.get("pco")); break
        self.reach[tpl] = out; self.ctx.log(f"NAVAL {tpl}: posts reachable from its spawn points {sorted(out)}"); return out
    def posts_tick(self, now):
        self.watch_tick(now)
        for m_ in (self.air, self.ferry):   # v59z11
            if m_ is not None:
                try: m_.tick(now)
                except Exception as e_:
                    self.ctx.inc("airferry_tick_exc")
                    if self.ctx.rn("airferry_tick_exc") <= 5: self.ctx.log(f"AIR/FERRY tick exception {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-400:])
        self.spawn_tick(now)   # v59f
        if TRAP_FIX_ON:   # s8t453 TRAPFIX STUCK
            try: self.trap_tick(now)
            except Exception as e_:
                self.ctx.inc("trapfix_exc")
                if self.ctx.rn("trapfix_exc") <= 3: self.ctx.log(f"TRAPFIX exception {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-600:])
        if REL_STRAND_ON:   # s8t362 RELSTRAND (rules at REL_STRAND_ON): released ship-post men frozen at their seat's exit
            try: self.strand_tick(now)
            except Exception as e_:
                self.ctx.inc("relstrand_exc")
                if self.ctx.rn("relstrand_exc") <= 3: self.ctx.log(f"RELSTRAND exception {e_!r}")
        for d_ in (self.craft_board, self.released):   # v59e: forget bots out of their craft
            for i in [i for i in d_ if i in self.ctx.bots and self.ctx.bots[i].get("veh") in (None, "0x00000000", "0")]: d_.pop(i, None)   # v59j: a released bot has no B row - keep it
        if now - self.post_t < 2.0: return
        self.post_t = now; crew = self.crew; bots = self.ctx.bots
        self.release_tick(now)   # v59z55b
        for W in self.veh.v.values():   # v59j: a plane's team = the team owning the ship it stands on (the native pilots have no B row, VEHS team -1)
            if CRAFT_VT.get(W.get("vtype")) == "plane" and W.get("y") is not None:
                S_ = self.craft_ship(W); t_ = crew.own_team(S_) if S_ is not None else (crew.own_team(W) if (W.get("speed") or 0.0) < 1.0 else None)
                if t_ in (1, 2): self.plane_team[W["root"]] = t_   # parked on a carrier, or at a land spawner (own_team: spawner template per team)
        for i in [i for i, t0 in self.pulled.items() if now - t0 > 25.0]: self.pulled.pop(i, None); self.pull_for.pop(i, None)
        for S in self.veh.v.values():
            if not self.is_ship(S) or not self.veh.alive(S): continue
            t = crew.own_team(S); tpl = (S.get("name") or "").lower()
            if t not in (1, 2): continue
            if self.rel_on(t):   # v59z55b: a team in RELEASE mans only the essential posts and pulls nobody out of landing craft / planes
                if self.role(S) == "carrier": self.aa_quota[S["root"]] = REL_KEEP_GUNS
                continue
            reach = self.reach_pcos(tpl)
            if not reach: continue
            has_drv = crew.driver_of(S) is not None or "H" in (S.get("crew") or []) or any((bots.get(p) or {}).get("veh") == S["root"] for p in S.get("pcrew") or [])
            guns = [p for p in reach if p != tpl]
            gun_crew = sum(1 for c in S.get("crew") or [] if isinstance(c, int) and (bots.get(c) or {}).get("gun") is not None and (bots.get(c) or {}).get("veh") != S["root"]) + sum(1 for p in S.get("pcrew") or [] if (bots.get(p) or {}).get("veh") != S["root"])
            n_guns = len(guns)
            if self.role(S) == "carrier":   # USER 2026-11-03: 'driver plus two AA guns is a good baseline, and if the carrier is under heavier threat, bump it to four AA'
                heavy, why_h = self.carrier_threat(S, t, now)
                n_guns = min(len(guns), CARRIER_AA_HEAVY if heavy else CARRIER_AA_BASE); self.aa_quota[S["root"]] = n_guns
                if heavy != self.__dict__.setdefault("_heavy_log", {}).get(S["root"]):
                    self._heavy_log[S["root"]] = heavy; self.ctx.log(f"CARRIERAA {S['name']} t{t}: {n_guns} AA posts ({'heavier threat: ' + why_h if heavy else 'baseline'})")
            need = (0 if has_drv or tpl not in reach else 1) + max(0, n_guns - gun_crew)
            coming = sum(1 for p in self.ctx.plan.values() if p and p.get("state") == "BOARD" and p.get("root") == S["root"])
            coming += sum(1 for j, bj in bots.items() if bj.get("kind") == 2 and not person_row(j, bj) and bj.get("veh") in (None, "0x00000000", "0") and crew.team(j) == t and self.on_ship(bj) is S)   # s8t347
            coming += sum(1 for j, r in self.pull_for.items() if r == S["root"])
            k = need - coming
            if k <= 0: continue
            cands = []
            for W in self.veh.v.values():
                if crew.role(W) is not None or not W.get("crew") or W.get("vtype") not in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTLcvp"): continue
                if self.on_ship(W) is not S: continue   # parked on / hanging from THIS ship (hull box)
                for c in W["crew"]:
                    if not isinstance(c, int) or c in self.pulled or c in self.craft_board or c in self.released: continue   # v59e: never pull a bot the brain put there
                    b = bots.get(c)
                    if not b or crew.team(c) not in (t, None): continue
                    drv = b.get("veh") == W["root"] or b.get("kind") == 1
                    lcvp = W.get("vtype") == "VTLcvp"
                    if lcvp and drv: continue
                    pr = (2 if b.get("gun") is not None else 1) if lcvp else (3 if drv else 0)
                    cands.append((pr, c, W))
            cands.sort(key=lambda q: q[0])
            for pr, c, W in cands[:k]:
                self.pulled[c] = now; self.pull_for[c] = S["root"]; self.ctx.send(f"pull {c}"); self.ctx.inc("post_pull")
                self.ctx.log(f"POSTPULL bot{c} out of {W['name']} ({['plane seat', 'lcvp passenger', 'lcvp gunner', 'plane pilot'][pr]}) for {S['name']}: "
                             f"posts reachable {len(reach)}, driver {'yes' if has_drv else 'no'}, gun crew {gun_crew}/{len(guns)}, coming {coming}")
    def rel_guns(self, S, t, now):
        """v59z109: gunners a released ship keeps - REL_KEEP_GUNS while an enemy plane / ship threatens it (carrier_threat's test), else none"""
        return REL_KEEP_GUNS if self.carrier_threat(S, t, now)[0] else 0
    def rel_on(self, t):
        return bool((self.__dict__.get("rel") or {}).get(t, {}).get("on"))
    def release_tick(self, now):
        """v59z55b SHIP POST RELEASE (USER s8t108: 'if a team is bleeding tickets at an unsustainable rate / losing a round by a lot of tickets, the
        losing team ejects bots from unnecessary positions (i.e. the driver on a carrier, the 2nd aa gun, etc) so they can come to the island and
        assist. Ultimately there still is a value to defending the ships on these maps as they provide planes, alternate spawns and naval gunfire.'
        FACT [V overnight s8t105 CENSUS]: US ship_post 7-9 of ~31 men on average). Live tickets: a team bleeding >= REL_BLEED_PM per minute, or
        running out first with REL_MARGIN less of its starting tickets left than the enemy, is in RELEASE (off after REL_OFF_S without it): per ship
        it keeps a battleship / destroyer driver (naval gunfire) and REL_KEEP_GUNS gunner(s); a carrier driver and the other gunners get out (they
        go ashore by landing craft); crew.wants_seat / spawn jobs stop filling those posts; no bots are pulled from craft to man ships [D]."""
        tk = getattr(self, "tk", None); R = self.__dict__.setdefault("rel", {})
        if REL_SETTLE_ON:   # s8t362 RELSETTLE (rules at REL_SETTLE_ON): when each man got into his ship post
            try: self._rel_settle_track(now)
            except Exception as e_:
                self.ctx.inc("relsettle_exc")
                if self.ctx.rn("relsettle_exc") <= 3: self.ctx.log(f"RELSETTLE exception {e_!r}")
        if REL_STRAND_ON: self._rs_round()   # s8t362 review RELSTRAND: kept posts reset each round
        if tk is None or not tk.ready(): return
        for t in (1, 2):
            r = R.setdefault(t, {"on": False, "t_bad": -1e9}); bp = tk.bleed_pm(t); lt = tk.losing_team()
            fo, fe = tk.frac(t), tk.frac(3 - t)
            bad = bp >= REL_BLEED_PM or (lt == t and fo is not None and fe is not None and fe - fo >= REL_MARGIN)
            # v59z109 (USER 2026-11-15 'implement them all'. FACTS [V s8t183 log]: the Axis bleed began 20:54:45, SHIPRELEASE t1 ON 20:55:09 -
            # in time - but ship_post stayed 6 of ~31 men to the end (2 exits; the rule kept a driver AND a gunner on each destroyer): a
            # released ship now keeps a gunner only while an enemy plane or ship threatens it (rel_guns); the driver stays for the shore fire [D]
            own_ = (self.crew.cps.owner if self.crew.cps is not None else {}) or {}
            mine_ = sum(1 for o in own_.values() if o == t); theirs_ = sum(1 for o in own_.values() if o == 3 - t)
            if bad: r["t_bad"] = now
            on = bad or (r["on"] and now - r["t_bad"] < REL_OFF_S)
            if on != r["on"]:
                r["on"] = on; self.ctx.inc("ship_release_" + ("on" if on else "off"))
                self.ctx.log(f"SHIPRELEASE t{t} {'ON' if on else 'off'}: points {mine_} vs {theirs_}, bleed {bp:.1f}/min, tickets left {100 * (fo or 0):.0f}% vs {100 * (fe or 0):.0f}%, runs out {'first' if lt == t else 'last' if lt else 'level'}")
            if not on: continue
            ej = self.__dict__.setdefault("_rel_ej", {})
            for S in self.veh.v.values():
                if not self.is_ship(S) or not self.veh.alive(S) or self.crew.own_team(S) != t: continue
                men = [c for c in (S.get("crew") or []) if isinstance(c, int) and c in self.ctx.bots and self.crew.team(c) == t]
                drv = self.crew.driver_of(S); keep = set()
                if drv is not None and self.role(S) in ("battleship", "destroyer"): keep.add(drv)
                guns = [c for c in men if c != drv and (self.ctx.bots.get(c) or {}).get("gun") is not None]
                keep.update(guns[:self.rel_guns(S, t, now)])
                for c in men:
                    if c in keep or now - ej.get(c, -1e9) < 30.0: continue
                    if REL_STRAND_ON and (S["root"], self._rs_post(c, drv)) in self.__dict__.get("_rs_keep", ()):   # s8t362 RELSTRAND (rules at REL_STRAND_ON): a post that stranded its man stays manned
                        self.ctx.inc("relstrand_keep_post"); continue
                    if REL_SETTLE_ON:   # s8t362 RELSETTLE (rules at REL_SETTLE_ON): nobody out of a post he got into less than REL_SETTLE_S ago
                        e_ = (self.__dict__.get("_rlst") or {}).get(c)
                        if e_ is not None and e_[0] == S["root"] and now - e_[2] < REL_SETTLE_S:
                            self.ctx.inc("relsettle_wait"); w_ = self.__dict__.setdefault("_rlsl", {})
                            if w_.get(c) != e_[2]:
                                w_[c] = e_[2]; self.ctx.inc("relsettle_log")
                                if len(w_) > 200: w_.clear(); w_[c] = e_[2]
                                if self.ctx.rn("relsettle_log") <= REL_SETTLE_LOG_N:
                                    self.ctx.log(f"RELSETTLE bot{c} {S['name']} ({'driver' if c == drv else 'extra post'}): in the post {now - e_[2]:.0f} s - released once he has sat {REL_SETTLE_S:.0f} s"
                                                 f" (the releases 0-7 s after the seat froze the man at the exit)")
                            continue
                    ej[c] = now; self.ctx.inc("ship_release_exit")
                    self.crew.request_exit(c, f"release {S['name']} ({'driver' if c == drv else 'extra post'}) - team t{t} losing, go ashore", now)
                    if REL_STRAND_ON: self._rs_note(S, c, drv, now)   # s8t362 RELSTRAND: watch where he stands once out
                    if REL_NOLEARN_ON: self._rl_note(S, c, now)   # s8t369 RELNOLEARN: his post spot - no deck lesson from him near it
    def _rel_settle_track(self, now):
        """s8t362 RELSETTLE (rules at REL_SETTLE_ON): _rlst {man: (ship root, post key, time he was first seen in it)} for every man in a ship post; a ship
        tracked for the first time (_rlss) counts as long manned (its men get -1e9); men no longer in a post are dropped"""
        st_ = self.__dict__.setdefault("_rlst", {}); ss_ = self.__dict__.setdefault("_rlss", set()); seen_ = set()
        for S in list(self.veh.v.values()):
            if not self.is_ship(S) or not self.veh.alive(S): continue
            first_ = S["root"] not in ss_; ss_.add(S["root"]); drv = self.crew.driver_of(S)
            for c in S.get("crew") or []:
                if not isinstance(c, int) or c not in self.ctx.bots: continue
                k_ = (S["root"], self._rs_post(c, drv)); e_ = st_.get(c); seen_.add(c)
                if e_ is None or (e_[0], e_[1]) != k_: st_[c] = (k_[0], k_[1], -1e9 if first_ else now)
        for c in [c for c in st_ if c not in seen_]: st_.pop(c, None)
        if len(ss_) > 400: ss_.clear()
    # ------------------------------------------------------------------ s8t362 RELSTRAND (rules at REL_STRAND_ON)
    def _rs_round(self):
        """s8t362 review RELSTRAND: the kept posts (_rs_keep) and watches (_rs) live one round (ctx.rbase - roundsum puts a new dict there at each round start)"""
        rb_ = self.ctx.__dict__.get("rbase")
        if "_rs_rb" in self.__dict__ and self._rs_rb is rb_: return
        if "_rs_rb" in self.__dict__ and (self.__dict__.get("_rs_keep") or self.__dict__.get("_rs")): self.ctx.inc("relstrand_round_reset")
        self._rs_rb = rb_; self.__dict__.pop("_rs_keep", None); self.__dict__.pop("_rs", None)
    def _rs_post(self, c, drv):
        """the post key of man c on a ship: 'driver', else his seat object (B-row veh)"""
        return "driver" if c == drv else str((self.ctx.bots.get(c) or {}).get("veh"))
    def _rs_note(self, S, c, drv, now):
        rs = self.__dict__.setdefault("_rs", {})
        e = rs.get(c)
        if e is not None and e["S"] == S["root"] and e["stage"] > 0: return   # already being helped
        rs[c] = {"S": S["root"], "name": S.get("name"), "post": self._rs_post(c, drv), "t": now, "foot": None, "p0": None, "fsol": None, "fz": 0, "stage": 0, "t_st": None, "t_use": -1e9, "tries": 0}
    def _rs_frozen(self, i, bl):
        """True while released man i stands (stage 0) within REL_STRAND_OK_M of his first on-foot spot, or is being helped (stage 1 / 2)"""
        e = (self.__dict__.get("_rs") or {}).get(i)
        if e is None or e.get("foot") is None: return False
        if e["stage"] > 0: return True
        return e["p0"] is not None and math.hypot(bl[0] - e["p0"][0], bl[2] - e["p0"][2]) < REL_STRAND_OK_M
    def _rs_log(self, msg):
        self.ctx.inc("relstrand_log")
        if self.ctx.rn("relstrand_log") <= REL_STRAND_LOG_N: self.ctx.log(msg)
    def _rs_node(self, S, bl, i):
        """a deck node 1-4 m from ship-local bl on his floor: his deck walk's next point, else the most open free one (deck clearance), else None"""
        tpl = (S.get("name") or "").lower(); d = self.deck(tpl)
        if d is None: return None
        fl = bl[1] - 1.0
        pth = (self.ctx.plan.get(i) or {}).get("deck_path") or []
        if pth:
            q = pth[0]
            if 1.0 <= math.hypot(q[0] - bl[0], q[2] - bl[2]) <= 4.0 and abs(q[1] - fl) < 0.8: return (float(q[0]), float(q[1]), float(q[2]))
        c_ = self.near_idx(d, bl[0], bl[2], 4.0)
        if not len(c_): return None
        N = d[0]; q = N[c_]; dd = np.hypot(q[:, 0] - bl[0], q[:, 2] - bl[2])
        m = (dd >= 1.0) & (dd <= 4.0) & (np.abs(q[:, 1] - fl) < 0.8)
        if TRAP_FIX_ON: m &= (d[1][c_] & 8) == 0   # s8t453 TRAPFIX: never step onto a piece with no way off
        bk_ = self.blk.get(S["root"]) or {}
        if bk_: m &= np.array([int(k) not in bk_ for k in c_], dtype=bool)
        if not m.any(): return None
        cl_ = d[7][c_] if len(d) > 7 and d[7] is not None else np.zeros(len(c_))
        Z_ = d[6][c_] if len(d) > 6 and d[6] is not None else np.zeros(len(c_))   # s8t362 review: the largest deck piece first (as _bot_node; s8t4 bridge piece)
        sc = np.where(m, Z_ * 1000.0 + cl_ * 10.0 - dd, -1e9); k = int(np.argmax(sc))
        return (float(q[k, 0]), float(q[k, 1]), float(q[k, 2]))
    def _rs_use(self, c, e, S):
        """s8t362 review RELSTRAND: E aimed at his post - 'use i <ship root> driver|gunner' (5 m reach) when the root is a game address, else plain 'use i'"""
        kd_ = "driver" if e["post"] == "driver" else "gunner"
        if REL_CANCEL_ON:   # s8t498 (rule at REL_CANCEL_ON)
            a_ = (getattr(getattr(self, "gunner", None), "rel_go", None) or {}).pop(c, None); b_ = (getattr(getattr(self, "crew", None), "exit_req", None) or {}).pop(c, None)
            if a_ is not None or b_ is not None: self.ctx.inc("relstrand_order_cancel")
        self.ctx.send(f"use {c} {S['root']} {kd_}" if str(S["root"]).startswith("0x") else f"use {c}")
    def strand_tick(self, now):
        """s8t362 RELSTRAND (rules at REL_STRAND_ON): the released ship-post men -> stranded at the exit: post kept, place (not for a man no input reaches),
        then E back in; 'failed' men stay watched (no DECKBLOCK) with an E every REL_STRAND_RETRY_S"""
        if not REL_STRAND_ON: return
        self._rs_round()
        rs = self.__dict__.get("_rs")
        if not rs: return
        hl_ = getattr(self.ctx, "health", None)
        for c in list(rs):
            try: self._rs_one(c, rs, hl_, now)
            except Exception as e_:   # review: one bad row must not stop the others
                rs.pop(c, None); self.ctx.inc("relstrand_exc")
                if self.ctx.rn("relstrand_exc") <= 3: self.ctx.log(f"RELSTRAND exception bot{c} {e_!r}")
    def _rs_one(self, c, rs, hl_, now):
        e = rs[c]; b = self.ctx.bots.get(c)
        if REL_ROW_GAP_ON and (b is None or b.get("x") is None) and not (hl_ is not None and hl_.dead(c)):   # s8t368 ROWGAP (rule at REL_ROW_GAP_ON): a seat exit's row gap keeps the watch
            g_ = e.setdefault("gap_t", now)
            if now - g_ < REL_ROW_GAP_S: self.ctx.inc("relstrand_rowgap_keep"); return
            rs.pop(c, None); self.ctx.inc("relstrand_rowgap_drop"); return
        if b is None or b.get("x") is None or (hl_ is not None and hl_.dead(c)): rs.pop(c, None); return
        if REL_ROW_GAP_ON: e.pop("gap_t", None)
        S = self.veh.v.get(e["S"])
        if S is None or S.get("x") is None: rs.pop(c, None); return
        seated_ = b.get("veh") not in (None, "0x00000000", "0") or ((b.get("bseat") == 1 or b.get("seated") == 1) and not (REL_DEAD_ON and e.get("dwfoot")))   # s8t364 RELDEAD: a deck walker's seat flag is stale
        if seated_:
            if e["stage"] >= 2 and e["tries"] > 0:
                self.ctx.inc("relstrand_reseat_ok"); rs.pop(c, None)
                self._rs_log(f"RELSTRAND bot{c} {e['name']}: back in his post ({e['post']}) after {e['tries']} E - a manned post, not a frozen man; this post stays manned this round")
                return
            if e["foot"] is None:
                if now - e["t"] > 75.0: rs.pop(c, None)   # never got out (GUNRELEASE keeps a gun with a live target up to 60 s)
            else: rs.pop(c, None)   # in a seat again (a boat, a plane, the post): fine
            return
        if now - e["t"] > REL_STRAND_WIN_S and e["stage"] == 0: rs.pop(c, None); return
        if self.on_ship(b) is not S: self.ctx.inc("relstrand_off_ship"); rs.pop(c, None); return
        bl = self.to_local(S, b["x"], b.get("y", S["y"]), b["z"])
        at_root_ = any(math.hypot(b["x"] - o["x"], b["z"] - o["z"]) < 3.0 and abs(b.get("y", o["y"]) - o["y"]) < 2.0 for o in self.ships_now())
        if at_root_ and e["stage"] == 0: return   # just out: the row still carries the ship's matrix (SPAWNFIX 'at a ship ROOT')
        if e["foot"] is None: e["foot"] = now; e["p0"] = bl; e["fsol"] = b.get("sol"); return
        if b.get("sol") != e["fsol"] and e["stage"] in (0, 3): rs.pop(c, None); return   # a new soldier (respawned)
        if e["p0"] is None:   # just placed: measure from where the place left him
            if now - e["t_st"] >= 1.0: e["p0"] = bl
            return
        disp = math.hypot(bl[0] - e["p0"][0], bl[2] - e["p0"][2])
        if e["stage"] == 0:
            if disp >= REL_STRAND_OK_M: self.ctx.inc("relstrand_ok"); rs.pop(c, None); return
            if e["fz"] < REL_STRAND_FZ: return
            self.__dict__.setdefault("_rs_keep", set()).add((e["S"], e["post"])); self.ctx.inc("relstrand_stranded")
            dead_ = now - (getattr(self.ctx, "inp_dead", None) or {}).get(c, -1e9) <= REL_STRAND_DEAD_S   # review: no input reaches him (move.py: STUCK peek / botrep)
            nd = None if dead_ else self._rs_node(S, bl, c)
            fresh_ = now - (self.__dict__.get("_sp_veh_t") or {}).get(c, -1e9) < SPAWN_EXIT_S
            if nd is not None and not at_root_ and not fresh_:
                wx, wz = self.to_world(S, nd[0], nd[2]); wy = S["y"] + nd[1] + 1.3   # floor + 1.3 m as SPAWNFIX
                self.ctx.send(f"place {c} {wx:.2f} {wy:.2f} {wz:.2f}"); self.ctx.inc("relstrand_place")
                e["stage"] = 1; e["t_st"] = now; e["p0"] = None
                self._rs_log(f"RELSTRAND bot{c} {e['name']}: released from {e['post']} {now - e['t']:.0f} s ago, on foot {now - e['foot']:.0f} s at local ({bl[0]:.1f},{bl[1] - 1.0:.1f},{bl[2]:.1f}), moved {disp:.1f} m,"
                             f" {e['fz']} frozen deck-walk checks -> stranded: post kept this round, placed on deck node ({nd[0]:.1f},{nd[1]:.1f},{nd[2]:.1f})")
            else:
                e["stage"] = 2; e["t_st"] = now; self.ctx.inc("relstrand_noplace")
                if dead_: self.ctx.inc("relstrand_dead_input")
                self._rs_log(f"RELSTRAND bot{c} {e['name']}: released from {e['post']} {now - e['t']:.0f} s ago, frozen at local ({bl[0]:.1f},{bl[1] - 1.0:.1f},{bl[2]:.1f}) -> stranded: post kept this round,"
                             f" no place ({'no input reaches him (planCalls 0 / slots 0)' if dead_ else 'no free deck node 1-4 m off' if nd is None else 'at a ship root' if at_root_ else 'just out of a seat'}) - E back into his post")
            return
        if e["stage"] == 1:
            if disp >= REL_STRAND_OK_M:
                self.ctx.inc("relstrand_place_ok"); rs.pop(c, None)
                self._rs_log(f"RELSTRAND bot{c} {e['name']}: walks again after the place ({disp:.1f} m)"); return
            if now - e["t_st"] >= REL_STRAND_PLACE_S: e["stage"] = 2; e["t_st"] = now; self.ctx.inc("relstrand_place_fail")
            return
        if disp >= REL_STRAND_OK_M:   # stage 2 / 3: walking after all
            self.ctx.inc("relstrand_walk_late" if e["stage"] == 3 else "relstrand_place_ok"); rs.pop(c, None); return
        if e["stage"] == 3:   # review: failed - still watched (no DECKBLOCK from him), one E now and then
            if now - e["t_use"] > REL_STRAND_RETRY_S: e["t_use"] = now; e["tries"] += 1; self._rs_use(c, e, S); self.ctx.inc("relstrand_retry")
            return
        if e["tries"] < REL_STRAND_USE_N:
            if now - e["t_use"] > 1.2:
                e["t_use"] = now; e["tries"] += 1; self._rs_use(c, e, S); self.ctx.inc("relstrand_use")
        elif now - e["t_use"] > 2.5:
            self.ctx.inc("relstrand_fail"); e["stage"] = 3
            self._rs_log(f"RELSTRAND bot{c} {e['name']}: {REL_STRAND_USE_N} E did not seat him - still watched (no DECKBLOCK while he stands there), one E every {REL_STRAND_RETRY_S:.0f} s")
    def carrier_threat(self, S, t, now):
        """[D] heavier threat (USER rule, thresholds mine): an enemy plane the team knows within CARRIER_AIR_M, a known enemy destroyer /
        battleship within DANGER_M, or the carrier below CARRIER_HP_HEAVY health; kept CARRIER_HEAVY_HOLD_S after the last trigger -> (bool, why)"""
        why = None
        for v in self.veh.known_for(t, now):
            if self.crew.own_team(v) in (None, 0, t) or not self.veh.alive(v): continue
            d = math.hypot(v["x"] - S["x"], v["z"] - S["z"])
            if v.get("vtype") in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber") and d < CARRIER_AIR_M: why = f"enemy {v['name']} {d:.0f} m"; break
            if self.role(v) in ("destroyer", "battleship") and d < DANGER_M: why = f"enemy {v['name']} {d:.0f} m"; break
        fr = self.veh.frac(S)
        if why is None and fr is not None and fr < CARRIER_HP_HEAVY: why = f"health {fr:.2f}"
        h = self.__dict__.setdefault("_heavy_t", {})
        if why: h[S["root"]] = (now, why)
        last = h.get(S["root"])
        return (last is not None and now - last[0] < CARRIER_HEAVY_HOLD_S), (last[1] if last else "")
    # ------------------------------------------------------------------ v59e craft boarded from a ship deck (planes / landing craft)
    # USER 2026-11-03: "have the AI spawn where the players spawn (on the ship) and then make them have to manually navigate to the ship stations,
    # transport ships, and planes" (DLL v103o forces setAIEnterOnSpawn 0). Order [D]: ship posts (driver, guns; carrier AA quota) first, then plane
    # pilots, plane rear gunners (plane still parked), landing-craft passengers, its gunner, its driver LAST (the boat leaves full). Seated plane crew
    # and landing-craft driver / gunner are handed to the game's AI ('release' = DLL v103o, kind 1) until the brain has plane / ferry controllers;
    # brain passengers stay and get out when the boat stops in shallow water.
    def craft_ship(self, W):
        """the ship a plane / landing craft is parked on or hangs from (hull box), else None"""
        if W is None or W.get("vtype") not in CRAFT_VT or W.get("y") is None: return None
        return self.on_ship(W)
    def craft_entries(self, W, seat):
        """world (x, y, z, radius) entry points of one seat kind of a craft (vehicles_<mod>.json; entry positions taken vehicle-local [D, as crew._ew])"""
        d = self.crew.data(W); out = []
        if seat == "driver": src = d.get("entry_pts") or []
        else: src = [e for st in (d.get("seats") or [])[1:] if st.get("role") == seat for e in (st.get("entries") or [])]
        for e in src:
            wx, wz = self.crew._ew(W, e["pos"]); out.append((wx, W["y"] + e["pos"][1], wz, float(e.get("radius") or 3.0)))
        return out
    def craft_entry(self, S, W, seat, b):
        """-> ((x, y, z) ship-local entry, radius, ship-local walk target or None when inside) like seat_entry, or None"""
        if S is None or W is None or not self.veh.alive(W) or self.craft_ship(W) is not S: return None
        bl = self.to_local(S, b["x"], b.get("y", S["y"]), b["z"]); tpl = (S.get("name") or "").lower(); best = None
        if seat == "driver" and CRAFT_VT.get(W.get("vtype")) == "lcvp":
            r_ = self.driver_stern(S, W, b, bl, tpl)
            if r_ is not None: return r_
            self.ctx.inc("craft_driver_stern_none")   # no deck spot astern -> the old entries (the game picks the nearest free seat)
        ents = self.craft_entries(W, seat) + (self.craft_entries(W, "driver") if seat != "driver" else [])   # + the craft's own (plain 'use' = nearest free seat in range; a boat driver who got in early holds the boat, craft_tick)
        for wx, wy, wz, rad in ents:
            lp = self.to_local(S, wx, wy, wz)
            if math.dist(lp, bl) < max(0.8, rad * 0.85): return lp, rad, None
            tg = self.entry_node(tpl, bl, lp, rad)
            if tg is not None:
                dd = math.hypot(tg[0] - bl[0], tg[2] - bl[2])
                if best is None or dd < best[0]: best = (dd, (lp, rad, tg))
        if best is None: self.ctx.inc("craft_unreachable")
        return best[1] if best else None
    def driver_stern(self, S, W, b, bl, tpl):
        """v59z51 (USER s8t95: 'Allies still way too slow'. FACT [V s8t95 log]: 15 of 15 landing-craft driver requests 'want driver seen 0 occ 0
        untargeted' - the DLL's targeted entry search never finds an Lcvp DRIVER entry (Lcvp_Entry sits under the LodObject lodLcvp -> LcvpComplex
        [V Objects.rfa]; why its parent walk misses the root [U]) - so the game's own E rule picked the seat: 12 of 15 got a gunner / passenger seat
        and the boats sat without a driver (men in boats 5.4 on average, bot58 281 s, trip 8 loading 232 s). The game's E rule = the NEAREST free
        entry closer than ITS OWN radius [V DLL v102n trace]. Lcvp entries [V Objects.rfa]: driver (0,2,0) / (0,2,-3) r 6, gunner (0,2.3,-1.1) r 1,
        passengers (+-0.65,2.9,0 / 1.8) r 3; Daihatsu: driver (0,0,-2.5) / (0,0,0.5) r 6, passengers (+-1,0.3,2 / 3) r 5 - the driver entry nearest
        the STERN is far from every other one. The driver now uses at a point STERN_GAP_M astern of the stern-most driver entry (board_walk lcvp
        rule: within CRAFT_USE_M xz, stepping into the boat from the nearest deck spot) -> (point ship-local, radius, deck walk target or None) [D]"""
        ep = self.crew.data(W).get("entry_pts") or []
        if not ep: return None
        e = min(ep, key=lambda q: q["pos"][2]); rad = float(e.get("radius") or 6.0)
        pos = (e["pos"][0], e["pos"][1], e["pos"][2] - STERN_GAP_M)
        wx, wz = self.crew._ew(W, pos); tl = self.to_local(S, wx, W["y"] + pos[1], wz)
        if math.hypot(tl[0] - bl[0], tl[2] - bl[2]) < CRAFT_USE_M:
            if CRAFT_LEVEL:   # review s8t348 (rule at CRAFT_LEVEL): at the stern point in x / z but on a deck above its walk node -> the walk node first
                tg_ = self.entry_node(tpl, bl, tl, rad)
                if tg_ is not None and self.craft_offlevel(S, bl, tg_): self.ctx.inc("craft_driver_stern_level"); return tl, rad, tg_
            self.ctx.inc("craft_driver_stern_at"); return tl, rad, None
        tg = self.entry_node(tpl, bl, tl, rad)
        if tg is None: return None
        self.ctx.inc("craft_driver_stern_walk"); return tl, rad, tg
    def craft_seat(self, W, S, t, i, now, quiet=False):
        """-> ('driver' | 'gunner' | 'passenger', tier) bot i should take in craft W on ship S, or None [D order above]; quiet (s8t361 review: the BOATHOLD
        eligibility reads - ship_elig / _elig_pick / deck_coming - offer nothing): the same answer without DECKPICK counters / lines"""
        seats = self.crew.seats(W)
        if not seats: return None
        claims = [p.get("seat") for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"]]
        crew = [c for c in W.get("crew") or []]
        rel = [j for j, r_ in self.released.items() if r_[0] == W["root"] and j not in crew and now - r_[2] < 120.0]   # AUDIT v59l: released crew have no B row
        if len(crew) + len(rel) + len(claims) + len(W.get("pcrew") or []) >= len(seats): return None                                                 # (not in the crew list) - they hold seats
        dp_ = DECK_PICK_ON and S is not None and CRAFT_VT.get(W.get("vtype")) == "lcvp"
        if dp_ and W["root"] in (getattr(self.__dict__.get("ferry"), "st", None) or {}):   # s8t361 DECKPICK (rules at DECK_PICK_ON): no seat in a departing craft
            if not quiet: self.ctx.inc("deckpick_departing")
            return None
        drv = self.crew.driver_of(W) is not None or "driver" in claims or any((self.released.get(c) or (None, None))[:2] == (W["root"], "driver") for c in list(crew) + rel)   # AUDIT: was a 3-tuple == 2-tuple compare (never true)
        ss_ = getattr(self, "seatswap", None)
        if not drv and "H" in crew and ss_ is not None and ss_.human_drives(W, now): drv = True   # v59z58: the player drives it - bots take the other seats
        if not drv and any((self.ctx.bots.get(p) or {}).get("veh") == W["root"] for p in W.get("pcrew") or []): drv = True   # s8t347: another human player drives it
        # s8t361 DECKPICK review (USER 2026-12-06 Wake test: fix them all). FACTS [V review stub rv_deckpick_nodriver.py, real craft_seat]: passengers
        # [31, 57] aboard, no driver, a deck man 30 m off - 10 / 30 s -> ('driver', 1), 60 / 300 s -> None ('its hold ends in -20 s'): the wait clock
        # (lcvp_t) runs from the first man of ANY seat, and with no driver no BOATHOLD ever ends in a departure, so the craft never got its driver.
        # RULE [D] (switch deckpick): the late test only for a craft with a driver (seated / walking to it / released / a human) whose hold ends in a
        # departure - never for the driver seat; a departing craft stays refused (above)
        if dp_ and drv:   # s8t361 DECKPICK (rules at DECK_PICK_ON): no seat in a loading craft that leaves before this deck man gets there
            lt_ = self.deck_pick_late(W, S, i, crew, rel, now)
            if lt_ is not None:
                if not quiet:   # s8t361 review: only real offers count / log (deckpick_late = refusals, not BOATHOLD ticks x men)
                    self.ctx.inc("deckpick_late"); h_ = self.__dict__.setdefault("_dpl", {})
                    if (i, W["root"]) not in h_:
                        if len(h_) > 400: h_.clear()
                        h_[(i, W["root"])] = now; self.ctx.inc("deckpick_log")
                        if self.ctx.rn("deckpick_log") <= 40: self.ctx.log(f"DECKPICK bot{i} {W.get('name')} at {S.get('name')}: not offered - its hold ends in {lt_[1] - SHIP_FILL_ETA_PAD_S:.0f} s, his walk takes ~{lt_[0]:.0f} s ({lt_[2]:.0f} m)")
                return None
        n_gun_seats = sum(1 for s_ in seats[1:] if s_.get("role") == "gunner"); n_pas_seats = sum(1 for s_ in seats[1:] if s_.get("role") == "passenger")
        def taken(kind): return sum(1 for c in crew if (self.craft_board.get(c) or (None, None))[1] == kind) + claims.count(kind)
        if CRAFT_VT[W["vtype"]] == "plane":
            if not drv: return "driver", 2
            if n_gun_seats and taken("gunner") < n_gun_seats and W.get("speed", 0.0) < 1.0: return "gunner", 1   # rear gunner while it is still parked; v59z13: tier 3 -> 1 (the pilot now waits for it, so it must come before ship posts)
            return None
        # v59z48 (USER s8t91: 'too many men sitting idle in the landing crafts and on the carrier destroyer and battleships'. FACT [V s8t91 log]: a
        # boat only leaves once a bot sits in its DRIVER seat, and the driver seat came last (full - 1, or 30 s with nobody free on deck): bot39 sat
        # alone in a PrinceOW Lcvp 20:46:01-20:48:25 (144 s), bot51 in an Enterprise Lcvp 20:46:59-20:50:40 (221 s); trip loading 16-239 s, mean 77 s,
        # vs 40-60 s for the whole ride). Now the FIRST man in takes the driver seat; the driver holds the boat for the others (craft_tick BOATHOLD:
        # until full, or nobody walking to it and no free man on deck, at most LCVP_HOLD_MAX_S) [D]
        if not drv: return "driver", (1 if crew or claims or W.get("pcrew") else 4)   # men already waiting inside -> the driver seat is urgent
        if taken("passenger") < n_pas_seats: return "passenger", 4   # v59z48: the wait clock (lcvp_t) starts when the first man SITS (craft_tick), not when a seat is offered
        if n_gun_seats and taken("gunner") < n_gun_seats: return "gunner", (4 if dp_ else 5)   # s8t361 DECKPICK: a seat is a seat - the nearest craft wins
        return None
    def deck_pick_late(self, W, S, i, crew, rel, now):
        """s8t361 DECKPICK (rules at DECK_PICK_ON): (walk s, hold s left + pad, metres) when man i, alive on foot on ship S, cannot reach loading landing craft W
        (men aboard, its wait clock running, no human aboard) before its LCVP_HOLD_MAX_S hold ends, else None"""
        bj = self.ctx.bots.get(i)
        if not bj or bj.get("x") is None or bj.get("kind") != 2 or bj.get("dying") == 1 or bj.get("veh") not in (None, "0x00000000", "0") or bj.get("seated") == 1 or bj.get("bseat") == 1: return None
        if "H" in crew or W.get("pcrew") or not (crew or rel): return None   # empty (no clock yet) / a human decides when it goes
        t0_ = (self.__dict__.get("lcvp_t") or {}).get(W["root"])
        if t0_ is None: return None
        hl_ = getattr(self.ctx, "health", None)
        if hl_ is not None and hl_.dead(i): return None
        if self.on_ship(bj) is not S: return None
        cap_ = self._hold_cap(W, S, len(crew) + len(rel) + len(W.get("pcrew") or []), now) if (HOLD_STRETCH_ON and SHIP_ELIG_ON) else LCVP_HOLD_MAX_S   # s8t362 HOLDSTRETCH (rules at HOLD_STRETCH_ON); review: craft_tick stretches only with shipelig
        d_ = math.hypot(bj["x"] - W["x"], bj["z"] - W["z"]); left_ = cap_ - (now - t0_) + SHIP_FILL_ETA_PAD_S
        return (d_ / SHIP_FILL_MS, left_, d_) if d_ / SHIP_FILL_MS > left_ else None
    def _hold_cap(self, W, S, n_in, now):
        """s8t362 HOLDSTRETCH (rules at HOLD_STRETCH_ON): the longest hold of landing craft W moored at ship S with n_in seats taken -
        LCVP_HOLD_STRETCH_S under half full and not under fire, else LCVP_HOLD_MAX_S"""
        if not HOLD_STRETCH_ON or S is None: return LCVP_HOLD_MAX_S
        fire_ = self._hs_fire(W, S, now)   # review: the craft's / ship's own health drops (kept up to date on every call)
        ns_ = len(self.crew.seats(W) or [])
        tr_ = (self.__dict__.get("_hstt") or {}).get(W["root"])
        kept_ = tr_ is not None and tr_ == (self.__dict__.get("lcvp_t") or {}).get(W["root"]) and n_in < ns_   # review: this trip stretched -> until full
        if not ns_ or (2 * n_in >= ns_ and not kept_): return LCVP_HOLD_MAX_S
        if fire_ or now - ((self.__dict__.get("_sfhp") or {}).get(W["root"]) or (0.0, -1e9))[1] < SHIP_HIT_S or now - ((self.__dict__.get("st") or {}).get(S["root"]) or {}).get("hit_t", -1e9) < SHIP_HIT_S:
            return LCVP_HOLD_MAX_S
        return LCVP_HOLD_STRETCH_S
    def _hs_fire(self, W, S, now):
        """s8t362 review HOLDSTRETCH: True when craft W or its ship S lost health within SHIP_HIT_S (_hshp {root: (hp, time of the last drop)}, updated here)"""
        hm_ = self.__dict__.setdefault("_hshp", {}); out = False
        if len(hm_) > 300: hm_.clear()
        for o_ in (W, S):
            hp_ = o_.get("hp") if o_ is not None else None
            if hp_ is None: continue
            h0_ = hm_.get(o_["root"])
            hm_[o_["root"]] = (hp_, now if (h0_ is not None and hp_ < h0_[0] - 0.5) else (h0_[1] if h0_ is not None else -1e9))
            if now - hm_[o_["root"]][1] < SHIP_HIT_S: out = True
        return out
    def loading(self, S, now):
        """v59k: bots walking to (BOARD plan moving within BOAT_GRACE_S) or waiting in (brain crew, not released) a landing craft hanging on S"""
        n = sum(1 for j, p in self.ctx.plan.items() if p and p.get("state") == "BOARD" and p.get("ship") == S["root"] and p.get("craft")
                and CRAFT_VT.get((self.veh.v.get(p["craft"]) or {}).get("vtype")) == "lcvp" and now - max(p.get("t0", 0.0), p.get("mv_t", 0.0)) < BOAT_GRACE_S)
        for j, cb in self.craft_board.items():
            W = self.veh.v.get(cb[0])
            if W is not None and CRAFT_VT.get(W.get("vtype")) == "lcvp" and j not in self.released and self.craft_ship(W) is S: n += 1
        return n
    def free_at_shore(self, W, t, skip, now):
        """v59z160: brain bots of team t on foot within crew.SHORE_CRAFT_M of shore craft W, with no BOARD plan, whose way to their point crosses
        water (crew.wet_route) - the ones the shore BOATHOLD waits for (LCVP_FREE_WAIT_S at most)"""
        n = 0; rng = getattr(sys.modules.get(type(self.crew).__module__), "SHORE_CRAFT_M", 250.0)
        for j, bj in self.ctx.bots.items():
            if j == skip or bj.get("kind") != 2 or bj.get("veh") not in (None, "0x00000000", "0") or self.crew.team(j) != t or bj.get("x") is None: continue
            p = self.ctx.plan.get(j)
            if p and p.get("state") == "BOARD": continue
            if math.hypot(bj["x"] - W["x"], bj["z"] - W["z"]) > rng: continue
            # v59z162: a man on dry ground out of reach never comes (crew.shore_craft). v59z167 (17:00 test: 17 of 20 trips sailed with the driver
            # alone, BOATHOLD 'free on deck 0' while 150 WETHOLD lines came from men waiting on the island): a dry man with a short-swim point to this
            # craft (crew.swim_point - shore_craft offers it to him) counts too; free entries only (a driver aboard)
            if not self.crew.bot_swimming(bj) and not self.crew.reach_any(W, bj, free_only=True) and self.crew.swim_point(W, bj) is None: continue
            try:
                if self.crew.wet_route(j, bj, p, now): n += 1
            except Exception: pass
        return n
    def free_on_ship(self, S, t, skip):
        """brain bots of team t standing on ship S with no BOARD plan (the ones still to come)"""
        n = 0
        for j, bj in self.ctx.bots.items():
            if j == skip or bj.get("kind") != 2 or person_row(j, bj) or bj.get("veh") not in (None, "0x00000000", "0") or self.crew.team(j) != t: continue   # s8t347
            p = self.ctx.plan.get(j)
            if p and p.get("state") == "BOARD": continue
            if self.on_ship(bj) is S: n += 1
        return n
    def deck_coming(self, S, W, t, skip, crew_, now, free_ok=True):
        """s8t361 SHIPFILL (rules at SHIP_FILL_ON): brain bots of team t on foot on ship S, spawned less than SHIP_FILL_SPAWN_S ago (sp_sol; a soldier
        object spawn_tick has not seen yet counts as new), with a BOARD plan for craft W, or (free_ok) with no BOARD plan and a free seat of W they can walk
        to (craft_seat + craft_entry) - the men the ship's boat waits for. s8t361 review (rules at SHIP_FILL_ON): never a man for whom W is unreachable
        (crew._craft_unr) or whose walk to it failed within 30 s (nogo), nobody for a craft refused within 60 s or burning, no pilot-kit man without a plan
        while an empty plane stands on S"""
        rf_ = getattr(self.crew, "refused", None) or {}
        if now - rf_.get(W["root"], -1e9) < 60.0: self.ctx.inc("lcvp_shipfill_refused"); return 0
        bf_ = getattr(self.crew, "burning", None)
        if bf_ is not None and bf_(W): self.ctx.inc("lcvp_shipfill_burning"); return 0
        unr_ = getattr(self.crew, "_craft_unr", None) or {}; ng_ = self.__dict__.get("nogo") or {}
        ks_ = getattr(self.ctx, "kitsel", None); pl_ = None; n = 0
        for j, bj in self.ctx.bots.items():
            if j == skip or j in crew_ or bj.get("kind") != 2 or person_row(j, bj) or bj.get("x") is None or bj.get("veh") not in (None, "0x00000000", "0") or self.crew.team(j) != t: continue
            s0 = self.sp_sol.get(j)
            if s0 is None or (s0[0] == bj.get("sol") and now - s0[1] > SHIP_FILL_SPAWN_S): continue
            p = self.ctx.plan.get(j)
            if p and p.get("state") == "BOARD" and p.get("root") != W["root"]: continue   # on his way to another seat (a ship post, a plane, the other boat)
            if W["root"] in unr_.get(j, ()) or now - ng_.get((j, W["root"]), -1e9) < 30.0: self.ctx.inc("lcvp_shipfill_unreach"); continue
            if self.on_ship(bj) is not S: continue
            if not (p and p.get("state") == "BOARD"):   # no plan for this craft yet: only a man with a free seat of it he can walk to
                if not free_ok: continue
                if ks_ is not None and ks_.kit_class(j) == "pilot":
                    if pl_ is None:
                        vv_ = getattr(self, "veh", None)
                        pl_ = bool(vv_ is not None and any(CRAFT_VT.get(P.get("vtype")) == "plane" and vv_.alive(P) and not P.get("crew") and not P.get("pcrew") and self.craft_ship(P) is S for P in list(vv_.v.values())))
                    if pl_: self.ctx.inc("lcvp_shipfill_pilot"); continue
                cs_ = self.craft_seat(W, S, t, j, now, quiet=True)
                if cs_ is None or self.craft_entry(S, W, cs_[0], bj) is None: self.ctx.inc("lcvp_shipfill_noseat"); continue
            n += 1
        return n
    def ship_elig(self, S, W, t, skip, crew_, now, waited, n_in, cap=None):
        """s8t361 SHIPELIG (rules at SHIP_ELIG_ON): the eligible men for craft W moored at ship S -> (walkers to it, free men who would board it, {why: n} of
        the men left out). Walkers: a BOARD plan for W, moved within BOAT_GRACE_S; free men: no plan, fresh on S, W is their pick, a free seat + a deck route.
        s8t362 HOLDSTRETCH: cap = the craft's longest hold (_hold_cap; None = LCVP_HOLD_MAX_S) for the ETA test"""
        why = {}
        def _w(k): why[k] = why.get(k, 0) + 1
        rf_ = getattr(self.crew, "refused", None) or {}
        if now - rf_.get(W["root"], -1e9) < 60.0: _w("craft refused"); return 0, 0, why
        bf_ = getattr(self.crew, "burning", None)
        if bf_ is not None and bf_(W): _w("craft burning"); return 0, 0, why
        unr_ = getattr(self.crew, "_craft_unr", None) or {}; ng_ = self.__dict__.get("nogo") or {}; sp_ = self.__dict__.get("sp_sol") or {}
        left_ = LCVP_HOLD_MAX_S - waited + SHIP_FILL_ETA_PAD_S; mk_ = self.__dict__.setdefault("_elmv", {}); ew = ef = 0
        leftw_ = left_ if cap is None else cap - waited + SHIP_FILL_ETA_PAD_S   # s8t362 HOLDSTRETCH: walkers only (free men keep the 40 s test)
        for j, bj in list(self.ctx.bots.items()):
            if j == skip or j in crew_ or bj.get("kind") != 2 or person_row(j, bj) or bj.get("x") is None: continue
            if bj.get("veh") not in (None, "0x00000000", "0") or bj.get("seated") == 1 or bj.get("bseat") == 1 or bj.get("dying") == 1: continue
            if self.crew.team(j) != t: continue
            p = self.ctx.plan.get(j); brd_ = bool(p) and p.get("state") == "BOARD"
            if brd_ and p.get("root") != W["root"]: continue   # bound for another seat (the other boat, a plane, a ship post)
            onS_ = self.on_ship(bj) is S
            if not brd_ and not onS_: continue
            if not brd_:
                s0 = sp_.get(j)
                if s0 is None or (s0[0] == bj.get("sol") and now - s0[1] > SHIP_FILL_SPAWN_S): continue   # on deck a while (SHIPHOLD / other work): no boarder
            if W["root"] in unr_.get(j, ()) or now - ng_.get((j, W["root"]), -1e9) < 30.0: _w("unreachable"); continue
            if math.hypot(bj["x"] - W["x"], bj["z"] - W["z"]) / SHIP_FILL_MS > (leftw_ if brd_ else left_): _w("too far for the hold left"); continue
            if brd_:   # moving: plan start / deck progress (mv_t) / his own position (ship-local on S, 3D: ladders move him)
                yb_ = bj.get("y"); yb_ = (S.get("y") or 0.0) if yb_ is None else yb_
                pos_ = tuple(self.to_local(S, bj["x"], yb_, bj["z"])) if onS_ else (bj["x"], yb_, bj["z"])
                fr_ = S["root"] if onS_ else None; m0 = mk_.get(j); mt_ = -1e9
                if m0 is None or m0[0] != bj.get("sol") or m0[1] != fr_: mk_[j] = (bj.get("sol"), fr_, pos_, -1e9)
                elif math.dist(pos_, m0[2]) >= DECK_STUCK_M: mk_[j] = (m0[0], fr_, pos_, now); mt_ = now
                else: mt_ = m0[3]
                if now - max(p.get("t0", 0.0), p.get("mv_t", 0.0), mt_) >= BOAT_GRACE_S: _w("walker stalled"); continue
                ew += 1; continue
            pk_ = self._elig_pick(S, j, bj, t, now)
            if pk_ is not None and pk_ != W["root"]: _w("takes another seat first"); continue
            cs_ = self.craft_seat(W, S, t, j, now, quiet=True)
            if cs_ is None: _w("no free seat for him"); continue
            if self.craft_entry(S, W, cs_[0], bj) is None: _w("no deck route"); continue
            ef += 1
        if len(mk_) > 256: mk_.clear()
        nf_ = max(0, len(self.crew.seats(W) or []) - n_in - ew)
        if ef > nf_: why["over the free seats"] = ef - nf_; ef = nf_
        return ew, ef, why
    def _elig_pick(self, S, j, bj, t, now):
        """s8t361 SHIPELIG: the root of the craft on ship S that man j would take now (crew.want_board order: tier, then distance; a plane's pilot seat only
        for a pilot kit, tier -4), None when none / no vehicle table"""
        vv_ = self.__dict__.get("veh")
        if vv_ is None: return None
        ks_ = getattr(self.ctx, "kitsel", None); pilot_ = None; best = None
        rf_ = getattr(self.crew, "refused", None) or {}; bf_ = getattr(self.crew, "burning", None); ng_ = self.__dict__.get("nogo") or {}
        un_ = (getattr(self.crew, "_craft_unr", None) or {}).get(j, ())   # s8t361 review: crew.want_board's 'entry unreachable' craft are no pick of his either
        for P in list(vv_.v.values()):
            k_ = CRAFT_VT.get(P.get("vtype"))
            if k_ is None or P.get("x") is None or not vv_.alive(P) or self.craft_ship(P) is not S: continue
            if (bf_ is not None and bf_(P)) or now - rf_.get(P["root"], -1e9) < 60.0 or now - ng_.get((j, P["root"]), -1e9) < 30.0 or P["root"] in un_: continue
            cs = self.craft_seat(P, S, t, j, now, quiet=True)
            if cs is None: continue
            tier = cs[1]
            if k_ == "plane" and cs[0] == "driver":   # crew.want_board: a pilot kit at tier -4; another kit at its tier once crew.kit_gate lets him (read here, not called)
                if pilot_ is None: pilot_ = bool(ks_ is not None and ks_.kit_class(j) == "pilot")
                if pilot_: tier = min(tier, -4)
                elif not self._elig_kit(j, t, P, now, ks_): continue
            key = (tier, math.hypot(P["x"] - bj["x"], P["z"] - bj["z"]))
            if best is None or key < best[0]: best = (key, P["root"])
        return best[1] if best else None
    def _elig_kit(self, j, t, P, now, ks_):
        """s8t361 SHIPELIG: crew.kit_gate(j, t, P, 'pilot', now) read without its side effects (no free clock started, no counters)"""
        hc_ = getattr(ks_, "has_class", None)
        if hc_ is None or not hc_(t, "pilot"): return True
        mine = ks_.kit_class(j)
        if mine is None or mine == "pilot": return True
        cm_ = sys.modules.get(type(self.crew).__module__); t0 = (getattr(self.crew, "_kit_free", None) or {}).get(P["root"], now)
        if now - t0 < getattr(cm_, "KIT_WAIT_S", 20.0): return False
        if now - t0 < getattr(cm_, "KIT_DEFER_S", 60.0):
            for q, bq in self.ctx.bots.items():
                if q == j or bq.get("kind") != 2 or bq.get("veh") not in (None, "0x00000000", "0") or bq.get("x") is None: continue
                if self.crew.team(q) == t and ks_.kit_class(q) == "pilot" and math.hypot(bq["x"] - P["x"], bq["z"] - P["z"]) < getattr(cm_, "KIT_NEAR_M", 150.0): return False
        return True
    def craft_tick(self, i, b, now):
        """seated brain bot in a craft: plane crew / boat driver / boat gunner hold (v59m: no game-AI handoff, no controller yet); passengers leave in shallow water"""
        ss_ = getattr(self, "seatswap", None)
        if ss_ is not None and ss_.step(i, b, now): return True   # v59z49: a bot leaving the driver seat for the player (seatswap.py)
        cb = self.craft_board.get(i)
        W = self.crew.vehicle_of_bot(i)
        if cb is None and W is not None and W.get("vtype") in CRAFT_VT:   # v59f s8t5 FACT: board_in 0 / no CRAFTSEAT - a seated bot (bseat 1) takes the
            pl = self.ctx.plan.get(i)                                       # native-seat branch of the main loop before board_step, so the BOARD plan never
            if pl and pl.get("state") == "BOARD" and (pl.get("craft") == W["root"] or pl.get("shore_craft") == W["root"]):   # saw it get in: the craft never got its driver released
                cb = self.craft_board[i] = (W["root"], pl.get("seat")); self.ctx.plan.pop(i, None); self.ctx.inc("board_in"); self.ctx.inc("board_in_craft")
                if pl.get("shore_craft"): self.note_shore_board(i, W, pl, now)   # v59z160 (sim s8t244: 18 men seated in the island Lcvp, none adopted - the plan had no 'craft')
                self.ctx.log(f"BOARD bot{i} IN {W['name']} (craft, seated path{', shore' if pl.get('shore_craft') else ''}) wanted {pl.get('seat')}")
            elif i not in self.pulled and ((self.__dict__.get("strand_adopt") or {}).get(i, (None, 0))[0] == W["root"] and now - self.strand_adopt[i][1] < 15.0):   # v59z45: stranded man took the driver seat (ferry.exit_step)
                cb = self.craft_board[i] = (W["root"], "driver"); self.strand_adopt.pop(i, None); self.ctx.inc("craft_adopt_stranded"); self.ctx.log(f"BOARD bot{i} IN {W['name']} (stranded boat: driver seat taken to drop the ramp)")
                if self.home_afloat(W, now) and now - self.ferry.nogo.get(W["root"], -1e9) > 300.0 and self.ferry.trip_possible(W, self.crew.team(i), now):   # v59z219: at its own mooring, afloat -> a fresh launch, the ramp stays up
                    self.__dict__.setdefault("shore_launch", {})[W["root"]] = (now, self.crew.team(i)); self.ctx.inc("craft_adopt_home")
                else: self.__dict__.setdefault("strand_drv", {})[W["root"]] = now   # v59z194: ferry.drive starts this boat in the ramp phase at any depth (no new trip)
            elif i not in self.pulled and (self.craft_ship(W) is not None or (CRAFT_VT[W["vtype"]] == "plane" and (b.get("veh") == W["root"]
                    or (self.air is not None and self.air.is_transport(W)) or (PLANEGUNAIM_ON and b.get("gun") is not None and b.get("glim") is not None)))):   # s8t382 PLANEGUNAIM   # v59z136: + any seat of a transport plane (paratroopers boarded on land)   # [D] any other brain bot seated in a craft parked on / hanging from a ship; v59z11: + a plane's pilot anywhere (runways)
                cb = self.craft_board[i] = (W["root"], "?"); self.ctx.inc("craft_adopt_seated"); self.ctx.log(f"BOARD bot{i} IN {W['name']} (craft, no plan)")
            elif i not in self.pulled and CRAFT_VT[W["vtype"]] == "lcvp":
                # v59z198 SEA-SPAWN CREWS (USER 2026-11-28 FH Omaha Charlie co-op test: 'Bots were not using the landing craft nor bailing out of them when I
                # drove one up to the beach'. FACTS [V replay_20261128-125328 + bf42brain.log]: the Allies spawn INTO the seats of three Lcvp_Omaha floating at
                # z ~700 (no ship); bot1 / bot7 took the driver seats of Lcvp_Omaha / _3 at replay t 26 s and those boats never moved all round (5 men aboard
                # each), the respawned Lcvp_Omaha_2 (t 151) the same; 0 BOARD / CRAFTSEAT / FERRY / LCVPOUT lines - this method adopted a seated bot only with
                # a BOARD plan, a stranded takeover or a craft on a ship, so pull_tick counted 'native_seat_idle' and nothing drove; the 5 men the player drove
                # to the beach were never adopted either, so neither the beach exit nor his BAIL OUT order (CREWEXIT 12:54:51, out 11-41 s later) reached
                # them): any brain bot seated in a landing craft on no ship is adopted; the driver holds SEA_HOLD_S for the crew still spawning in (BOATHOLD
                # below), then the ferry drives; passengers follow the passenger rules (beach exit, ordered exit, ferry unload) [D]
                cb = self.craft_board[i] = (W["root"], "?")
                if PIER_HOLD_ON and self.home_pier(W, now):   # v59z249 PIER BOATS: at its own mooring by the shore = a boarding at the shore, not a sea spawn
                    self.__dict__.setdefault("shore_launch", {}).setdefault(W["root"], (now, self.crew.team(i))); self.ctx.inc("craft_adopt_pier")
                    self.ctx.log(f"BOARD bot{i} IN {W['name']} (landing craft at its own mooring, seated without a plan - a boarding at the shore: the driver holds for more men)")
                else:
                    self.ctx.inc("craft_adopt_sea")
                    self.__dict__.setdefault("sea_spawn", {})[W["root"]] = now
                    self.ctx.log(f"BOARD bot{i} IN {W['name']} (landing craft on no ship, seated without a plan - spawned in / boarded on its own)")
        if cb is None or W is None: return False
        if W.get("vtype") not in CRAFT_VT: self.craft_board.pop(i, None); return False
        wf_ = getattr(self, "wfall", None)
        if wf_ is not None and wf_.is_rocket(W) and b.get("veh") == W["root"]:   # v59z190: a Wasserfall rocket is flown by wfall.py, not air.pilot
            try:
                if wf_.rocket_step(i, b, W, now): return True
            except Exception as e_:
                self.ctx.inc("wfall_exc")
                if self.ctx.stats["wfall_exc"] <= 3: import traceback; self.ctx.log(f"WFALL exception bot{i} {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-500:])
        role = "driver" if b.get("veh") == W["root"] else ("gunner" if b.get("gun") is not None else "passenger")
        if role == "gunner" and CRAFT_VT[W["vtype"]] == "lcvp":   # v59j s8t11 FACT: 4 bots in one Lcvp were all 'gunner' (B gun fields on passenger seats) and all
            gun_ = [j for j in set(self.craft_board) | set(self.released) if j != i and ((self.craft_board.get(j) or (None, None))[:2] == (W["root"], "gunner")
                    or (self.released.get(j) or (None, None))[:2] == (W["root"], "gunner"))]   # released -> no B row, not in the crew list, never 'full'
            if gun_: role = "passenger"; self.ctx.inc("lcvp_second_gunner_as_passenger")
        # v59z83 (USER Iwo test s8t155: 'landing craft MG's don't seem to be firing at the enemy'. FACTS [V s8t154 + s8t155 logs]: 17 of 17
        # SEATMATCH lines of Lcvp 'gunners' read 'limits (-90, 90, -80, 80) -> no match' - passenger seats (the MG seat is yaw -60..60, pitch
        # -40..10 [V vehicles_bf1942.json]); 0 CRAFTGUN lines for a landing craft; the FIRST man with gun fields was called the gunner (rule
        # above) and every later one a passenger, so a man in the real MG seat was a 'passenger' too and never got the gun controller):
        # the gunner of a landing craft is the man whose seat limits match a seat WITH weapons, whoever came first
        gm_ = getattr(self, "gunner", None)
        if CRAFT_VT[W["vtype"]] == "lcvp" and gm_ is not None and b.get("gun") is not None and b.get("glim") is not None and b.get("veh") != W["root"]:
            real_ = gm_.seat_of(i)[1] is not None
            if real_ and role != "gunner": role = "gunner"; self.ctx.inc("lcvp_gunner_by_seat")
            elif not real_ and role == "gunner": role = "passenger"; self.ctx.inc("lcvp_gunfields_passenger")
        if role == "gunner" and CRAFT_VT[W["vtype"]] == "lcvp" and ss_ is not None and ss_.human_drives(W, now):   # v59z49: the player drives -> out at the beach like a passenger
            role = "passenger"; self.ctx.inc("lcvp_gunner_as_passenger_player")
        if role == "gunner" and CRAFT_VT[W["vtype"]] == "lcvp" and self.crew.driver_of(W) is None and not (ss_ is not None and ss_.human_drives(W, now)):
            # v59z58 (USER s8t112 pic: US bots stuck in a beached landing craft all round. FACT [V log]: bot38 sat in the Lcvp the player drove to the
            # beach (799,1017) as its 'gunner' (a passenger seat with gun fields, no weapons matched) 5+ min after the player got out - 'CRAFTHOLD ...
            # no brain controller for this class yet - holds'; bots 30, 39, 42, 44, 45, 47 the same): a landing craft with nobody driving -> its gunners
            # follow the passenger rules (out at the beach, or after the stopped-boat timeout) [D]
            role = "passenger"; self.ctx.inc("lcvp_gunner_as_passenger_nodrv")
        if cb != (W["root"], role):
            self.ctx.log(f"CRAFTSEAT bot{i} in {W['name']} as {role} (wanted {cb[1]}{'' if cb[0] == W['root'] else ' in ' + str(cb[0])})"); self.craft_board[i] = (W["root"], role)
            if CRAFT_VT[W["vtype"]] == "lcvp" and not (LCVP_CLOCK_ON and self.ferry is not None and W["root"] in self.ferry.st): self.lcvp_t.setdefault(W["root"], now)   # v59z249: no wait clock during its own trip
        er_ = self.crew.exit_req.get(i)
        if er_ is not None:   # v59z187 ORDERED EXIT in a plane / landing craft (player BAIL OUT; air.bail_now has the facts)
            r_ = self._order_exit(i, b, W, role, er_, now)
            if r_: return True
        bch_ = False
        if CRAFT_VT[W["vtype"]] == "lcvp":   # v59z201 BEACHED SPAWNS (rules at BEACHED_V)
            # v59z219 (USER 2026-12-01 Mimoyecques pic 2: 'Allied bots were continually getting in and out of the two landing crafts on the west end of
            # the allied spawn island'. FACTS [V replay_20261130-235034 + bf42brain.log]: both craft floated at their own moorings (893,1532) / (896,1511)
            # in 11.3 / 16.0 m of water; men who had spawned inside dropped the ramps 23:51:09-11 (LCTRAP -> 'stranded' takeover), 'RAMPMEM ... walked out
            # past the bow' 23:51:11 / :15, and from then on this rule put every man out the moment he sat ('LCVPRAMP bot4 ... 574 s ago'): 410 of 420
            # exits there, 323 by a man in the DRIVER seat, median 4 s from seat to water, 43 % of the Allies at the tip all round; in round 1 the same
            # craft sailed): the rule is for a LANDED craft - beached() or a trip's own unload. [V logs 28-30 Nov]: 1395 of 1399 ramp exits and 160 of
            # 161 memories on FH Omaha were at beached() craft
            bch_ = self.beached(W, now); rd_ = self.ramp_down(W)
            if rd_ and not (bch_ or self.unloading(W)): rd_ = False; self.ctx.inc("lcvp_ramp_mem_afloat_skip")
            if rd_ and self.getin_stays(i, W, now): rd_ = False   # the player at the wheel called GET IN
            if (W.get("speed") or 0.0) < BEACHED_V and self.craft_ship(W) is None and rd_:   # v59z202 RAMP MEMORY: everyone out at once
                self.hold_ctl(i, now); pe_ = self.__dict__.setdefault("_pe", {})
                if now - pe_.get(i, -1e9) > 1.1:
                    pe_[i] = now; self.ctx.send(f"use {i}"); self.ctx.inc("lcvp_rampdown_use_" + role)
                    if self.ferry is not None: self.ferry.note_exit(i, W, now)
                    lg_ = self.__dict__.setdefault("_rdlog", {})
                    if (i, W["root"]) not in lg_ and len(lg_) < 400:
                        lg_[(i, W["root"])] = now; r_ = self._rampdn.get(W["root"]) or (0, 0, now, "?")
                        self.ctx.log(f"LCVPRAMP bot{i} ({role}) leaves {W['name']} at ({W['x']:.0f},{W['z']:.0f}): its ramp is down ({r_[3]}, {now - r_[2]:.0f} s ago) - out at once")
                return True
            if bch_ and role == "gunner": role = "passenger"; self.ctx.inc("lcvp_beached_gunner_out")
            if bch_ and role == "driver" and self.ferry is not None and W["root"] not in self.ferry.st and i not in self.released:
                self.__dict__.setdefault("strand_drv", {})[W["root"]] = now; self.ctx.inc("lcvp_beached_driver")
                lg_ = self.__dict__.setdefault("_bchlog", {})
                if now - lg_.get(i, -1e9) > 20.0: lg_[i] = now; self.ctx.log(f"LCVPBEACH bot{i} in the driver seat of beached {W['name']} at ({W['x']:.0f},{W['z']:.0f}) depth {self.depth(W['x'], W['z']):.1f} m - drops the ramp where it is and gets out (no trip)")
                return self.ferry.drive(i, b, W, now)
            if role == "passenger" and self._pax_wheel(i, b, W, now, bch_): return True
            if role == "passenger" and hasattr(self.crew, "seat_shift"): self.crew.seat_shift(i, b, W, now, bch_)   # s8t355 SEATSHIFT: a pier-side seat freed for the next man (crew.py)
        if role == "driver" and CRAFT_VT[W["vtype"]] == "plane" and self.air is not None:   # v59z11: the brain flies it (DLL v103zi 'fly')
            return self.air.pilot(i, b, W, now)
        if role == "driver" and CRAFT_VT[W["vtype"]] == "lcvp" and self.ferry is not None and W["root"] in self.ferry.st:   # v59z11: a trip under way never goes back to BOATHOLD
            return self.ferry.drive(i, b, W, now)
        if role == "driver" and CRAFT_VT[W["vtype"]] == "lcvp" and i not in self.released:   # USER: the driver keeps the boat attached until all available bots are aboard
            S = self.craft_ship(W); crew_ = W.get("crew") or []
            rel_ = sum(1 for j, r_ in self.released.items() if r_[0] == W["root"] and j not in crew_ and now - r_[2] < 120.0)   # v59j: released crew have no B row
            full = len(crew_) + len(W.get("pcrew") or []) + rel_ >= len(self.crew.seats(W))   # USER s8t11: the human took the 6th seat -> full -> go
            self.lcvp_t.setdefault(W["root"], now)   # v59z162 (03:27 test: 'BOATHOLD ... waited 0 s' 12x over 70 s - set only on a CRAFTSEAT change, never for a shore-boarded driver)
            waited = now - self.lcvp_t.get(W["root"], now); free = self.free_on_ship(S, self.crew.team(i), i) if S is not None else 0
            shore_ = S is None and W["root"] in (self.__dict__.get("shore_launch") or {})   # v59z160: boarded at a shore (crew.shore_craft) - hold there too
            pier_ = PIER_HOLD_ON and S is None and self.home_pier(W, now)   # v59z249 PIER BOATS: a driver at the craft's own mooring holds like a shore launch
            if pier_ and not shore_:
                shore_ = True; self.__dict__.setdefault("shore_launch", {})[W["root"]] = (now, self.crew.team(i)); self.ctx.inc("lcvp_pier_shore")
            if shore_: free = self.free_at_shore(W, self.crew.team(i), i, now)
            # v59i USER: the boat leaves when it is full or when no more bots are moving to get in. 'coming' = BOARD plans for it that started or
            # moved within BOAT_GRACE_S (s8t10 FACT: boats held 207-218 s 'boarding 2-5' by walkers that never arrived)
            # v59z190 (USER 09:21 test, island idlers. FACT [V bf42brain.log 09:31:25-55]: bots 11 / 9 / 13 / 31 / 57 set off for the island Lcvp
            # 136-182 m away; bot31 sat 09:31:49 -> 'BOATHOLD ... boarding 0' and trip 15 left 6 s later with crew [31] - mv_t is set only by deck walks,
            # so a shore walker counted as coming for BOAT_GRACE_S 6 s after its start): a shore-craft walker counts while its plan is under SHORE_COMING_S
            # old; a shore boat holds up to SHORE_HOLD_MAX_S [D]
            # s8t328 (USER 2026-12-02: '"Men drop into the island basin to board the moored landing craft from the water and often can't get in." can you
            # fix this now?'; crew.SWS_ON): a swimmer going round the hull to a free seat (crew._sws_retarget: plan 'sws_eta' = when he should be in reach)
            # counts as coming until then, and the timed boat's TIMED_HOLD_S go waits for him - FACT [V sim s328_fix, before this]: 9 of 29 swims round
            # the hull ended 'vehicle left'; SHORE_HOLD_MAX_S still ends every hold. And a boarder of this shore craft in the water at its hull (within
            # SWS_AT_HULL_M of its centre, on foot) counts as coming too - FACTS [V 12-02 02:00 round: 'the ferry leaving after 25 s with men 4 m off the
            # hull'; sim s328_fix2: trip 1 'after 25 s loading' left five boarders, one pressing E at the hull 1 s before his switch]; review 3: also in
            # 'coming' (a plan older than SHORE_COMING_S at the hull otherwise left the coming == 0 go open). The player aboard keeps the TIMED_HOLD_S go.
            sw_set_ = set()
            if SWS_HOLD_ON and shore_:
                for j, p in self.ctx.plan.items():
                    if j == i or not p or p.get("state") != "BOARD" or p.get("root") != W["root"] or not p.get("shore_craft"): continue
                    if p.get("sws_eta", 0.0) > now: sw_set_.add(j); continue
                    bj_ = self.ctx.bots.get(j)
                    if bj_ and bj_.get("x") is not None and bj_.get("veh") in (None, "0x00000000", "0") and math.hypot(bj_["x"] - W["x"], bj_["z"] - W["z"]) < SWS_AT_HULL_M \
                            and self.crew.bot_swimming(bj_): sw_set_.add(j)
            coming = sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"]
                         and (now - max(p.get("t0", 0.0), p.get("mv_t", 0.0)) < BOAT_GRACE_S or (p.get("shore_craft") and now - p.get("t0", 0.0) < SHORE_COMING_S) or j in sw_set_))
            sj_ = sum(1 for j, jb in (self.ctx.__dict__.get("spawn_job") or {}).items() if jb[0] == W["root"] and now - jb[3] < SPAWN_COMING_S and j not in crew_)   # v59z48: dead men spawning into this boat (spawnsel job) count as coming
            coming += sj_; el_ = None; c0_, f0_ = coming, free; st_ = False
            cap_ = self._hold_cap(W, S, len(crew_) + len(W.get("pcrew") or []) + rel_, now) if (HOLD_STRETCH_ON and S is not None and not shore_) else None   # s8t362 HOLDSTRETCH (rules at HOLD_STRETCH_ON)
            if SHIP_ELIG_ON and S is not None:   # s8t361 SHIPELIG (rules at SHIP_ELIG_ON, switch shipelig): a ship's boat counts only the men who can board it
                try:
                    el_ = self.ship_elig(S, W, self.crew.team(i), i, crew_, now, waited, len(crew_) + len(W.get("pcrew") or []) + rel_, cap=cap_)
                    coming, free = el_[0] + sj_, el_[1]
                except Exception as e_:
                    el_ = None; coming, free = c0_, f0_; self.ctx.inc("lcvp_shipelig_exc")
                    if self.ctx.rn("lcvp_shipelig_exc") <= 3: self.ctx.log(f"BOATHOLD shipelig exception bot{i} {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-300:])   # (craft_tick's own 'import traceback' makes the name local)
            swh_ =bool(sw_set_) and "H" not in crew_   # s8t328: the timed go waits for them (not with the player aboard)
            timed_ = shore_ and waited > TIMED_HOLD_S and not swh_ and hasattr(self.ferry, "timed_crew") and self.ferry.timed_crew(W, now)   # v59z196 (TIMED_HOLD_S); s8t328: not while a man swims round / is at the hull
            if timed_: self.ctx.inc("lcvp_timed_go")
            sea_ = S is None and not shore_ and W["root"] in (self.__dict__.get("sea_spawn") or {})   # v59z198: crew spawned into a boat on no ship (craft_tick)
            if sea_: go_ = full or waited > SEA_HOLD_MAX_S or (waited > SEA_HOLD_S and coming == 0)
            else:
                hm_ = SHORE_HOLD_MAX_S if shore_ else LCVP_HOLD_MAX_S; st_ = False
                if cap_ is not None and cap_ > LCVP_HOLD_MAX_S and el_ is not None and el_[0] > 0 and waited > LCVP_HOLD_MAX_S:   # s8t362 HOLDSTRETCH: eligible walkers on their way
                    hm_ = cap_; st_ = waited <= cap_
                go_ = full or timed_ or (S is None and not shore_) or (waited > BOAT_GRACE_S and coming == 0 and (free == 0 or waited > LCVP_FREE_WAIT_S)) or waited > hm_
                if st_ and not go_:
                    self.ctx.inc("lcvp_holdstretch"); hs_ = self.__dict__.setdefault("_hst", {}); tk_ = (W["root"], self.lcvp_t.get(W["root"]))   # review: per trip (its wait clock)
                    self.__dict__.setdefault("_hstt", {})[W["root"]] = tk_[1]   # review: this trip keeps the longer hold until full (_hold_cap)
                    if tk_ not in hs_:
                        if len(hs_) > 200: hs_.clear()
                        hs_[tk_] = now; self.ctx.inc("lcvp_holdstretch_trip"); self.ctx.inc("lcvp_holdstretch_log")
                        if self.ctx.rn("lcvp_holdstretch_log") <= 40:
                            self.ctx.log(f"HOLDSTRETCH bot{i} {W['name']} at {S.get('name')}: {len(crew_) + len(W.get('pcrew') or []) + rel_}/{len(self.crew.seats(W))} aboard at {waited:.0f} s"
                                         f" - holds up to {cap_:.0f} s for {el_[0]} walker(s) on their way (not under fire; under half full when it began, kept until full)")
            if not go_ and S is None and not shore_ and self.near_land(W, now): go_ = True; self.ctx.inc("lcvp_near_go")   # v59z202 NEAR-SHORE CRAFT: no wait under the guns
            if sea_ and go_: self.ctx.inc("lcvp_sea_go")
            if el_ is not None:   # s8t361 SHIPELIG: where the eligible count changed the old go / hold - counted, one capped line per boat and verdict
                try:
                    g0_ = full or (waited > BOAT_GRACE_S and c0_ == 0 and (f0_ == 0 or waited > LCVP_FREE_WAIT_S)) or waited > (cap_ if st_ else LCVP_HOLD_MAX_S)   # s8t362 review: a HOLDSTRETCH hold is not a BOATELIG verdict
                    if g0_ != go_:
                        self.ctx.inc("lcvp_shipelig_go" if go_ else "lcvp_shipelig_hold"); h_ = self.__dict__.setdefault("_bel", {})
                        if (i, W["root"], go_) not in h_:
                            if len(h_) > 400: h_.clear()
                            h_[(i, W["root"], go_)] = now; self.ctx.inc("lcvp_shipelig_log")
                            if self.ctx.rn("lcvp_shipelig_log") <= 40:
                                wy_ = ", ".join(f"{k} {n}" for k, n in sorted(el_[2].items())) or "none"
                                self.ctx.log(f"BOATELIG bot{i} {W['name']} at {S.get('name')}: {'goes' if go_ else 'holds'} at {waited:.0f} s (old count: boarding {c0_}, free on deck {f0_};"
                                             f" eligible: walkers {el_[0]}, spawning in {sj_}, free {el_[1]}) - left out: {wy_}")
                except Exception: self.ctx.inc("lcvp_shipelig_exc")
            n_in_ = len(crew_) + len(W.get("pcrew") or []) + rel_; fill_ = False
            if go_ and pier_ and not full and not timed_ and waited < PIER_FILL_S and 2 * n_in_ < len(self.crew.seats(W)):   # v59z249: under half full - the next men get PIER_FILL_S
                if PIER_ELIG_ON and coming == 0 and free == 0:   # s8t361 PIERELIG (rules at PIER_ELIG_ON, switch pierelig): nobody who can board -> no fill floor
                    self.ctx.inc("lcvp_pierelig_go"); h_ = self.__dict__.setdefault("_bel", {})
                    if ("pier", i, W["root"]) not in h_:
                        h_[("pier", i, W["root"])] = now; self.ctx.inc("lcvp_pierelig_log")
                        if self.ctx.rn("lcvp_pierelig_log") <= 40: self.ctx.log(f"PIERELIG bot{i} {W['name']}: goes at {waited:.0f} s with {n_in_} aboard - nobody walking to it, nobody free in reach (no {PIER_FILL_S:.0f} s fill wait)")
                else: go_ = False; fill_ = True; self.ctx.inc("lcvp_pier_fill_hold")
            shf_ = False; dk_ = 0
            if SHIP_FILL_ON and S is not None and W.get("hp") is not None:   # s8t361 review SHIPFILL: the craft's own hits (as under_fire keeps a ship's)
                hm_ = self.__dict__.setdefault("_sfhp", {}); h0_ = hm_.get(W["root"])
                hm_[W["root"]] = (W["hp"], now if (h0_ is not None and W["hp"] < h0_[0] - 0.5) else (h0_[1] if h0_ is not None else -1e9))
            if SHIP_FILL_ON and go_ and S is not None and not full and waited <= LCVP_HOLD_MAX_S and "H" not in crew_ and not W.get("pcrew") and 2 * n_in_ < len(self.crew.seats(W)):
                # s8t361 SHIPFILL (USER 2026-12-06 Wake test: fix them all; facts / rule at SHIP_FILL_ON, switch shipfill): a ship's boat under half full waits
                # for the fresh men on its ship's deck who can board it (deck_coming), LCVP_HOLD_MAX_S at most; s8t361 review: no floor, no wait under fire
                fire_ = now - ((self.__dict__.get("_sfhp") or {}).get(W["root"]) or (0.0, -1e9))[1] < SHIP_HIT_S or now - ((self.__dict__.get("st") or {}).get(S["root"]) or {}).get("hit_t", -1e9) < SHIP_HIT_S
                if fire_: self.ctx.inc("lcvp_shipfill_fire")
                else:
                    try: dk_ = (el_[0] + (el_[1] if waited < SHIP_FILL_S else 0)) if el_ is not None else self.deck_coming(S, W, self.crew.team(i), i, crew_, now, free_ok=waited < SHIP_FILL_S)   # s8t361 SHIPELIG: the eligible men only
                    except Exception as e_:
                        dk_ = 0; self.ctx.inc("lcvp_shipfill_exc")
                        if self.ctx.rn("lcvp_shipfill_exc") <= 3: self.ctx.log(f"BOATHOLD shipfill exception bot{i} {e_!r}")
                    if dk_ > 0: go_ = False; shf_ = True; self.ctx.inc("lcvp_shipfill_deck")
            if go_ and getattr(_crew_mod_flags(), "LCTLOAD_ON", False) and self._lct_big(W) and "H" not in crew_ and not W.get("pcrew"):   # s8t457 LCTLOAD (rules at crew.LCTTANK_ON)
                try:
                    lt_ = self.__dict__.setdefault("_lctload", {}); t0_ = lt_.setdefault(W["root"], now)
                    if now - t0_ > 120.0: t0_ = lt_[W["root"]] = now   # a new loading (the craft came back / a new round)
                    nt_ = self.crew.lct_tanks_coming(W, i, now) if now - t0_ < _crew_mod_flags().LCT_LOAD_S else 0
                    if nt_ > 0:
                        go_ = False; self.ctx.inc("lct_load_hold")
                        if not lt_.get(("log", W["root"], int(t0_))):
                            lt_[("log", W["root"], int(t0_))] = True; self.ctx.log(f"LCTLOAD bot{i} {W['name']}: waits for the crew of {nt_} tank(s) on its deck ({_crew_mod_flags().LCT_LOAD_S:.0f} s at most)")
                except Exception as e_:
                    self.ctx.inc("lct_load_exc")
                    if self.ctx.rn("lct_load_exc") <= 3: self.ctx.log(f"LCTLOAD exception bot{i} {e_!r}")
            if not go_:   # v59z48: free men on deck get LCVP_FREE_WAIT_S to come, nobody more than LCVP_HOLD_MAX_S
                self.hold_ctl(i, now); self.ctx.inc("lcvp_driver_hold")
                if sw_set_: self.ctx.inc("lcvp_sws_wait")   # s8t328 review 3: ticks held with a swimmer round the hull / at it
                h = self.__dict__.setdefault("_bh", {})
                sfl_ = shf_ and not h.get(("sfill", i, W["root"]))   # s8t361 SHIPFILL: one line when the fill wait starts (capped per round)
                if sfl_: h[("sfill", i, W["root"])] = True; self.ctx.inc("lcvp_shipfill_log"); sfl_ = self.ctx.rn("lcvp_shipfill_log") <= 40
                if now - h.get(i, -1e9) > 10.0 or (fill_ and not h.get(("fill", i, W["root"]))) or sfl_:
                    h[i] = now
                    if fill_: h[("fill", i, W["root"])] = True
                    self.ctx.log(f"BOATHOLD bot{i} {W['name']}: crew {len(W.get('crew') or [])}/{len(self.crew.seats(W))}, boarding {coming}, free on deck {free}, waited {waited:.0f} s"
                                 + (f", swimmers at / round the hull {len(sw_set_)}" if sw_set_ else "") + (f", at its pier under half full - waits {PIER_FILL_S:.0f} s for the next men" if fill_ else "")
                                 + (f", under half full at its ship - waits for the {dk_} fresh men on its deck who can board it ({LCVP_HOLD_MAX_S:.0f} s at most)" if shf_ else "")
                                 + (f", eligible walkers {el_[0]} / free {el_[1]}" if el_ is not None else ""))
                return True
        if role == "driver" and CRAFT_VT[W["vtype"]] == "lcvp" and self.ferry is not None and i not in self.released:   # v59z11: loaded -> the ferry drives
            return self.ferry.drive(i, b, W, now)
        if role == "gunner" and CRAFT_VT[W["vtype"]] == "lcvp" and self.ferry is not None and self.ferry.passenger_exit(i, W, now):   # v59z11: out with the troops
            if now - self.__dict__.setdefault("_pe", {}).get(i, -1e9) > 1.1: self._pe[i] = now; self.ctx.send(f"use {i}"); self.ctx.inc("lcvp_exit_use_gunner")
            self.hold_ctl(i, now); return True
        if role == "gunner" and CRAFT_VT.get(W.get("vtype")) == "plane" and self.air is not None and self.air.is_heli(W):   # s8t424 HELIGUN: a transport's door-gun man gets out with the riders
            try:
                from . import heli as _hgun
                if _hgun.gunner_out(self.air, i, b, W, now):
                    (self.gunner.st.pop(i, None) if getattr(self, "gunner", None) is not None else None); return True
            except Exception as e:
                self.ctx.inc("heli_gun_out_exc")
                if self.ctx.rn("heli_gun_out_exc") <= 3: self.ctx.log(f"HELI gunner exit exception bot{i} {e!r}")
        if role == "gunner" and CRAFT_VT.get(W.get("vtype")) == "plane" and self.air is not None and self.air.is_transport(W) and not self.air.is_heli(W):   # s8t418: a helicopter's door gunner stays at his gun
            # v59z170 THE TRANSPORT'S GUNNER JUMPS TOO (USER 2026-11-22 19:40 notes: 'The MG position in the C47's should paradrop with the rest of the
            # passengers unless there is an immediate air threat that he is actively engaging'): over the drop point the gunner bails like a passenger
            # (air.passenger) unless its gun holds an enemy aircraft it SAW within TRANS_GUN_AIR_S, closer than TRANS_GUN_AIR_M [D]
            gs_ = (getattr(self, "gunner", None) and self.gunner.st.get(i)) or {}; tg_ = gs_.get("tgt")
            busy_ = False
            if isinstance(tg_, tuple) and len(tg_) == 2:
                tv_ = self.veh.v.get(tg_[1])
                busy_ = (tv_ is not None and tv_.get("vtype") in CRAFT_VT and CRAFT_VT[tv_["vtype"]] == "plane" and now - gs_.get("seen_t", -1e9) < TRANS_GUN_AIR_S
                         and math.hypot(tv_["x"] - W["x"], tv_["z"] - W["z"]) < TRANS_GUN_AIR_M)
            if busy_ and getattr(self.air, "trans_bail_mode", None) is not None:   # v59z227 (air.py PAX_JUMP (b)): a plane about to burn - everyone out over land
                try: dmj_ = self.air.trans_bail_mode(W, b, now)
                except Exception: dmj_ = False; self.ctx.inc("trans_pax_exc")
                if dmj_: busy_ = False; self.ctx.inc("trans_gunner_dmg_jump")
            if busy_: self.ctx.inc("trans_gunner_stays_air")
            else:
                try:
                    if self.air.passenger(i, b, W, now):
                        (self.air.para.get(i) or {}).pop("pax", None)   # v59z227 review: the gunner lands far off the passengers' carry table (forward 26-87 m, 68-198 m aside) - not in the PARACARRY learning
                        self.ctx.inc("trans_gunner_jumps"); (self.gunner.st.pop(i, None) if getattr(self, "gunner", None) is not None else None); return True
                except Exception as e:
                    self.ctx.inc("trans_pax_exc")
                    if self.ctx.rn("trans_pax_exc") <= 3: self.ctx.log(f"PARADROP exception bot{i} (gunner) {e!r}")
        if role == "gunner" and getattr(self, "gunner", None) is not None and b.get("gun") is not None and b.get("glim") is not None:
            # s8t55 (USER 2026-11-06: 'Rear gunners in planes and gunners in landing craft ... can you implement this before we start'): the gun seat of a
            # plane (rear gun) or a landing craft (MG) is aimed and fired by the gunner controller (gunner.py: enemy planes in reach first, then soldiers /
            # vehicles it SAW; lead by the target's velocity; the seat = the vehicle seat whose limits match the DLL's [V seat_of]). Only when the seat
            # matches a seat WITH weapons (s8t11 FACT: passenger seats of a Lcvp can carry gun fields too); the bot stays seated whatever step() says.
            Wg, stg = self.gunner.seat_of(i)
            if stg is not None:
                cg = self.__dict__.setdefault("craft_gun", {})
                if i not in cg: self.ctx.log(f"CRAFTGUN bot{i} aims the {stg.get('pco')} gun of {W['name']} ({W['vtype']}), weapons {[w_.get('velocity') for w_ in stg.get('weapons') or []]} m/s")
                cg[i] = now
                try:
                    self.gunner.step(i, b, now); self.ctx.inc("craft_gun_ticks")
                    if i in self.gunner.st: self.gunner.st[i]["craft"] = True
                except Exception as e:
                    self.ctx.inc("craft_gun_exc")
                    if self.ctx.rn("craft_gun_exc") <= 3: self.ctx.log(f"CRAFTGUN bot{i} exception {e!r}")
                    self.hold_ctl(i, now)
                return True
        (getattr(self, "craft_gun", None) or {}).pop(i, None)
        if role == "passenger" and CRAFT_VT.get(W.get("vtype")) == "plane" and self.air is not None:   # v59z136: paratroopers jump over a prioritized point
            try:
                if self.air.passenger(i, b, W, now): return True
            except Exception as e:
                self.ctx.inc("trans_pax_exc")
                if self.ctx.rn("trans_pax_exc") <= 3: self.ctx.log(f"PARADROP exception bot{i} {e!r}")
        if role == "passenger" and CRAFT_VT.get(W.get("vtype")) == "plane" and self.air is not None and self.air.is_transport(W) and (W.get("speed") or 0.0) < 1.0 \
                and self.crew.driver_of(W) is None and not any((self.ctx.bots.get(p) or {}).get("veh") == W["root"] for p in W.get("pcrew") or []) and ("H" not in (W.get("crew") or []) or self.crew.player_pax_waits(W)) \
                and not any(p_ and p_.get("state") == "BOARD" and p_.get("root") == W["root"] and p_.get("seat") == "driver" for p_ in self.ctx.plan.values()) \
                and i == min([c_ for c_ in (W.get("crew") or []) if isinstance(c_, int) and (self.crew.vehicle_of_bot(c_) or {}).get("root") == W["root"]] or [i]):
            # v59z178 (USER 2026-11-24 'If no bot/player is getting in the pilot seat after 5-10 s, can one of the bots get in the pilot seat?'): ONE
            # passenger (the lowest bot index aboard) gets out after TRANS_NOPILOT_S 8 s (was 25 s, every passenger) and takes the cockpit on foot
            # (crew.trans_needs_pilot); with the player aboard only when he is not in the driver seat (crew.player_pax_waits) [D]
            # v59z160 (Mimoyecques 2026-11-22 FACT [V log]: bots 12 / 22 / 8 sat in the parked, pilotless C47 from 00:37:33 - 'CRAFTHOLD ... holds' - until
            # the player flew it): a paratrooper in a parked transport with no pilot and nobody walking to its cockpit gets out after TRANS_NOPILOT_S;
            # on foot it may take the cockpit itself (crew.trans_needs_pilot) [D]
            np_ = self.__dict__.setdefault("_nopilot", {}); r_ = np_.get(i)
            if r_ is None or r_[0] != W["root"]: r_ = np_[i] = (W["root"], now)
            if now - r_[1] > (TRANS_NOPILOT_S if "H" not in (W.get("crew") or []) else max(1.0, TRANS_NOPILOT_S - TRANS_PLAYER_WAIT_S)):   # v59z178: player_pax_waits already waited
                if now - self.__dict__.setdefault("_npu", {}).get(i, -1e9) > 1.1: self._npu[i] = now; self.ctx.send(f"use {i}"); self.ctx.inc("trans_pax_nopilot_exit")
                if now - r_[1] < TRANS_NOPILOT_S + 1.5: self.ctx.log(f"TRANSPORT bot{i} leaves the parked {W['name']}: no pilot for {now - r_[1]:.0f} s")
                self.hold_ctl(i, now); return True
        else: (self.__dict__.get("_nopilot") or {}).pop(i, None)
        if role != "passenger" or CRAFT_VT.get(W.get("vtype")) == "plane":
            # v59m (USER 2026-11-05: 'Let's entirely remove handoffs. No more Game AI handoffs - everything is controlled by the brain ... the game
            # doesn't have to be fully playable'): was 'release' to the game's AI (CRAFTREL). The brain keeps the crew; with no plane / landing-craft
            # controller yet the craft holds (zero input) - DLL v103x also refuses 'release'.
            self.hold_ctl(i, now); self.ctx.inc("craft_hold_" + role)
            h = self.__dict__.setdefault("_chold", {})
            if now - h.get(i, -1e9) > 30.0:
                h[i] = now; self.ctx.log(f"CRAFTHOLD bot{i} {role} of {W['name']} ({W['vtype']}) at ({W['x']:.0f},{W['y']:.1f},{W['z']:.0f}): no brain controller for this class yet - holds")
            return True
        # brain passenger of a landing craft
        self.hold_ctl(i, now)
        S = self.craft_ship(W); sp = W.get("speed", 0.0) or 0.0
        rec_ = self.still.get(i)   # s8t54 audit (review [V test]: the stop time survived the bot leaving the boat - on its NEXT boat, just after detach, 'stopped 120+ s' fired and the bot pressed E at sea): per boat, and a gap in the ticks (bot left) restarts it
        if rec_ is None or rec_[0] != W["root"] or now - rec_[2] > 2.0 or sp >= 1.5: rec_ = (W["root"], now, now)
        self.still[i] = (rec_[0], rec_[1], now)
        st = now - rec_[1]
        dep = self.depth(W["x"], W["z"])
        why = None
        fx_ = self.ferry.passenger_exit(i, W, now) if self.ferry is not None else False   # v59z11: a ferry-driven boat: out when its ramp is down
        if fx_: why = fx_
        elif fx_ is None and S is None and st > LCVP_STRAND_S * 3: why = f"ferry boat stopped {st:.0f} s at depth {dep:.1f} m"   # [D] fallback
        elif fx_ is not False: why = None
        elif S is None and self.getin_stays(i, W, now): why = None   # v59z219
        elif S is None and bch_: why = f"beached at depth {dep:.1f} m - out at once"   # v59z201
        elif S is None and st > LCVP_EXIT_STILL_S and dep < LCVP_EXIT_DEPTH_M: why = f"shallow {dep:.1f} m"
        elif S is None and st > LCVP_STRAND_S and not bch_ and not (ss_ is not None and ss_.human_drives(W, now)) \
                and ((self.crew.driver_of(W) is not None and W["root"] in (self.__dict__.get("shore_launch") or {})) or (self.home_afloat(W, now) and now - self.ferry.nogo.get(W["root"], -1e9) > 300.0)):   # v59z219
            if self.crew.driver_of(W) is None: self.__dict__.get("_wheel", {}).pop(i, None); self.still[i] = (W["root"], now, now)   # afloat at home with nobody at the wheel: the lowest passenger tries the seat key again
            self.ctx.inc("lcvp_pax_waits_driver")   # ([V Mimoyecques 23:42:31-23:43:11, 23:48:42-52]: 8 men 'LCVPOUT ... stopped 40 s' 1-17 s before their driver sailed - he holds up to SHORE_HOLD_MAX_S 60 s)
        elif S is None and st > LCVP_STRAND_S and not (ss_ is not None and ss_.human_drives(W, now)): why = f"stopped {st:.0f} s at depth {dep:.1f} m"   # v59z198: not while the player drives (sea-spawn passengers sit at the spawner with him)
        if why and now - self.__dict__.setdefault("_pe", {}).get(i, -1e9) > 1.1:
            self._pe[i] = now; self.ctx.send(f"use {i}"); self.ctx.inc("lcvp_exit_use")
            if self.ferry is not None: self.ferry.note_exit(i, W, now)   # v59z15
            if i not in self.out_log: self.out_log.add(i); self.ctx.log(f"LCVPOUT bot{i} leaves {W['name']} at ({W['x']:.0f},{W['z']:.0f}): {why}")
        return True
    def beached(self, W, now):
        """v59z201: landing craft W lies at a beach (rules at BEACHED_V) - cached per craft for 1 s"""
        c_ = self.__dict__.setdefault("_bch", {}); h_ = c_.get(W["root"])
        if h_ and now - h_[0] < 1.0: return h_[1]
        ok = False
        try:
            if self.craft_ship(W) is None and (W.get("speed") or 0.0) < BEACHED_V and W.get("x") is not None:
                if self.depth(W["x"], W["z"]) < BEACHED_DEPTH_M:
                    for a in range(0, 360, 30):
                        sa, ca = math.sin(math.radians(a)), math.cos(math.radians(a)); r = 4.0
                        while r <= BEACHED_LAND_M and not ok:
                            if self.depth(W["x"] + sa * r, W["z"] + ca * r) <= 0.3: ok = True
                            r += 4.0
                        if ok: break
            if ok and MOOR_FLOAT_ON and self.moored(W): ok = False; self.ctx.inc("beached_moor_skip")   # s8t343 (rule at MOOR_FLOAT_ON)
        except Exception: ok = False
        c_[W["root"]] = (now, ok)
        return ok
    def moored(self, W):
        """s8t343 (rule at MOOR_FLOAT_ON) -> True when craft W floats at its own spawn spot: within MOOR_M of a spawner that makes its template, sea.bin depth
        there at least MOOR_DEPTH_M"""
        if W.get("x") is None or self.depth(W["x"], W["z"]) < max(MOOR_DEPTH_M, LCVP_EXIT_DEPTH_M): return False
        n_ = (W.get("name") or "").lower()
        return any(math.hypot(s["pos"][0] - W["x"], s["pos"][2] - W["z"]) <= MOOR_M and any(tp and str(tp).lower() == n_ for tp in (s.get("templates") or {}).values())
                   for s in getattr(self.crew, "spawns", None) or [])
    def unloading(self, W):
        """v59z219: landing craft W is in its trip's own unload phase (ramp down at the place it landed), not a stranded man's ramp drop"""
        f_ = self.ferry
        return f_ is not None and W.get("root") in f_.unload and not (f_.st.get(W["root"]) or {}).get("abort")
    def home_afloat(self, W, now):
        """v59z219: W floats at its own mooring - near a spawner that makes it, not beached, deep enough to sail, no trip of its own under way: a boat
        to ride, not one to get out of"""
        f_ = self.ferry; sh_ = getattr(sys.modules.get(type(self.crew).__module__), "SHORE_AFLOAT_M", 1.5)
        return (f_ is not None and W.get("x") is not None and self.craft_ship(W) is None and W["root"] not in f_.st and W["root"] not in f_.unload
                and not self.beached(W, now) and self.depth(W["x"], W["z"]) >= sh_ and self.crew.craft_home(W))
    def home_pier(self, W, now):
        """v59z249 PIER BOATS (rules at PIER_HOLD_ON): W floats at its own mooring by the shore (home_afloat + near_land) - boarded from the shore"""
        return self.craft_ship(W) is None and self.home_afloat(W, now) and self.near_land(W, now)
    def getin_stays(self, i, W, now):
        """v59z219: bot i boarded W on the player's GET IN order less than GETIN_STAY_S ago and the player drives it"""
        t_ = (self.__dict__.get("getin_t") or {}).get((i, W["root"]))
        if t_ is None or now - t_ > GETIN_STAY_S: return False
        ss_ = getattr(self, "seatswap", None)
        if ss_ is None or not ss_.human_drives(W, now): return False
        self.ctx.inc("lcvp_getin_stays"); return True
    def note_shore_board(self, i, W, pl, now):
        """v59z219: bot i got in W by a shore-craft BOARD plan -> a fresh shore launch (v59z160); a man the player called into the craft he drives starts
        none (only a ferry START clears it: later, at the enemy beach, the next driver would read it as 'launched from the shore')"""
        ss_ = getattr(self, "seatswap", None)
        if pl.get("why") == "player GET IN": self.__dict__.setdefault("getin_t", {})[(i, W["root"])] = now
        if pl.get("why") == "player GET IN" and ss_ is not None and ss_.human_drives(W, now): self.ctx.inc("board_in_getin"); return
        self.__dict__.setdefault("shore_launch", {})[W["root"]] = (now, pl.get("shore_team")); self.ctx.inc("board_in_shore_craft")
    def ramp_down(self, W):
        """v59z202 RAMP MEMORY (rules at RAMP_MEM_M): True while landing craft W's ramp is known down and the craft lies where it went down"""
        rd_ = self.__dict__.setdefault("_rampdn", {}); r_ = rd_.get(W.get("root"))
        if r_ is None: return False
        if W.get("x") is None or math.hypot(W["x"] - r_[0], W["z"] - r_[1]) > RAMP_MEM_M:
            rd_.pop(W["root"], None); self.ctx.inc("lcvp_ramp_mem_moved"); return False
        return True
    def note_ramp(self, W, now, why, proven=False):
        """v59z202: the ramp of landing craft W is down here (ferry unload / a man walked out past its bow). v59z205: proven = a man walked out past
        the bow; a trip's unload alone is unproven (s8t298: trip 7's driver had just spawned in - the ramp key did nothing, replay ramp 87.5 deg)"""
        if W is None or W.get("x") is None: return
        if not (self.beached(W, now) or self.unloading(W) or (proven and self.ramp_down(W))):
            self.ctx.inc("lcvp_ramp_mem_afloat"); return   # v59z219: a man who fell / jumped off a floating craft is no proof (7 of 9 such memories at sea were false [V replay ramp angles])
        rd_ = self.__dict__.setdefault("_rampdn", {}); old_ = rd_.get(W["root"])
        if old_ is None or math.hypot(W["x"] - old_[0], W["z"] - old_[1]) > RAMP_MEM_M:
            self.ctx.inc("lcvp_ramp_mem")
            if self.ctx.rn("lcvp_ramp_mem") <= 60: self.ctx.log(f"RAMPMEM {W['name']} ramp down at ({W['x']:.0f},{W['z']:.0f}) depth {self.depth(W['x'], W['z']):.1f} m: {why}{'' if proven else ' (not yet proven)'}")
            rd_[W["root"]] = (W["x"], W["z"], now, why, proven)
        elif proven and not (len(old_) > 4 and old_[4]):
            rd_[W["root"]] = old_[:4] + (True,); self.ctx.inc("lcvp_ramp_proven")
            if self.ctx.rn("lcvp_ramp_proven") <= 40: self.ctx.log(f"RAMPMEM {W['name']} ramp proven down: {why}")
    def ramp_opening(self, W, now, s):
        """s8t498 RAMPWAIT (rules at ferry.RAMP_OPEN_S): True while W's ramp was dropped less than s seconds ago and nobody walked out over it yet"""
        r_ = (self.__dict__.get("_rampdn") or {}).get(W.get("root"))
        return bool(r_ and now - r_[2] < s and not (len(r_) > 4 and r_[4]))
    def ramp_proven(self, W):
        """v59z205: True when W's remembered ramp was proven down (a man walked out past the bow)"""
        r_ = (self.__dict__.get("_rampdn") or {}).get(W.get("root"))
        return bool(r_ and len(r_) > 4 and r_[4])
    def forget_ramp(self, W, now, why):
        """v59z205: an unproven 'ramp down' turned out wrong (men stuck at the bow) - drop it so the stranded takeover / beached driver drop it again"""
        r_ = (self.__dict__.get("_rampdn") or {}).pop(W.get("root"), None)
        if r_ is not None:
            self.ctx.inc("lcvp_ramp_doubt")
            if self.ctx.rn("lcvp_ramp_doubt") <= 40: self.ctx.log(f"RAMPMEM {W['name']} at ({W['x']:.0f},{W['z']:.0f}): ramp NOT down after all ({r_[3]}, {now - r_[2]:.0f} s ago) - {why}")
    def near_land(self, W, now):
        """v59z202 NEAR-SHORE CRAFT (rules at NEAR_LAND_M): W on no ship, in water under NEAR_DEPTH_M, sea.bin land within NEAR_LAND_M (cached 1 s)"""
        c_ = self.__dict__.setdefault("_nearl", {}); h_ = c_.get(W["root"])
        if h_ and now - h_[0] < 1.0: return h_[1]
        ok = False
        try:
            if self.craft_ship(W) is None and W.get("x") is not None and self.depth(W["x"], W["z"]) < NEAR_DEPTH_M:
                for a in range(0, 360, 30):
                    sa, ca = math.sin(math.radians(a)), math.cos(math.radians(a)); r = 4.0
                    while r <= NEAR_LAND_M and not ok:
                        if self.depth(W["x"] + sa * r, W["z"] + ca * r) <= 0.3: ok = True
                        r += 4.0
                    if ok: break
        except Exception: ok = False
        c_[W["root"]] = (now, ok)
        return ok
    def _pax_wheel(self, i, b, W, now, beached):
        """v59z201: a landing craft with nobody driving - its lowest bot passenger moves into the driver seat by the seat key -> True while it tries"""
        if self.craft_ship(W) is not None or self.crew.driver_of(W) is not None or any((self.ctx.bots.get(p) or {}).get("veh") == W["root"] for p in W.get("pcrew") or []): return False
        if self.ferry is not None and W["root"] in self.ferry.st and not beached: return False   # a trip whose driver just left: its own rules
        ss_ = getattr(self, "seatswap", None)
        if ss_ is not None and ss_.human_drives(W, now): return False
        if any(p_ and p_.get("state") == "BOARD" and p_.get("root") == W["root"] and p_.get("seat") == "driver"
               and math.hypot((self.ctx.bots.get(j_) or {}).get("x", 1e9) - W["x"], (self.ctx.bots.get(j_) or {}).get("z", 1e9) - W["z"]) < 15.0 for j_, p_ in self.ctx.plan.items()): return False   # v59z219: a claim from 150 m off is no driver
        pax = [c for c in (W.get("crew") or []) if isinstance(c, int) and (self.craft_board.get(c) or (None, None))[:2] == (W["root"], "passenger")
               and (self.ctx.bots.get(c) or {}).get("veh") not in (None, "0x00000000", "0")]
        if not pax or i != min(pax): return False
        wh = self.__dict__.setdefault("_wheel", {}); r_ = wh.get(i)
        if r_ is None or r_[0] != W["root"]: r_ = wh[i] = [W["root"], now, 0, -1e9]
        if r_[2] >= PAX_WHEEL_TRIES: return False   # the key never worked here: the normal passenger rules (out at the beach, stranded takeover)
        self.hold_ctl(i, now)
        if now - r_[1] < (PAX_WHEEL_BEACH_S if beached else PAX_WHEEL_SEA_S) or now - r_[3] < PAX_WHEEL_EVERY_S: return True
        r_[2] += 1; r_[3] = now; self.ctx.send(f"seat {i} 1"); self.ctx.inc("lcvp_wheel_key")
        self.ctx.log(f"LCVPWHEEL bot{i} passenger of {W['name']} at ({W['x']:.0f},{W['z']:.0f}) {'beached' if beached else 'at sea'}: nobody drives for {now - r_[1]:.1f} s - takes the driver seat by its key (try {r_[2]})")
        return True
    ORDER_BAIL_MIN_H = 28.0   # [D] v59z187: a man jumps from a flying plane on an order only this high up (para_step opens at PARA_OPEN_H 18 m)
    def _order_exit(self, i, b, W, role, er_, now):
        """v59z187: crew.exit_req for a man in a plane / landing craft (naval runs these seats, crew.step never sees them) -> True when handled this tick.
        A flying plane: passengers / gunners jump (air.bail_now) when >= ORDER_BAIL_MIN_H up; lower, the order waits (12 s like crew._exit_tick); the
        pilot stays at the controls. A plane on the ground or a landing craft: out by 'use' (crew._exit_tick); a landing-craft driver only at rest [D]"""
        if len(er_) < 4 or er_[3] is None: return False   # only an order for THIS craft (crew's own exits are for land seats)
        if now - er_[0] > 12.0 or er_[3] != W["root"]: self.crew.exit_req.pop(i, None); return False   # expired / an order for another vehicle
        lg_ = self.__dict__.setdefault("_oxlog", {}); k_ = (i, er_[0])
        kind_ = CRAFT_VT.get(W.get("vtype")); spd_ = W.get("speed") or 0.0
        if kind_ == "plane" and self.air is not None:
            h_ = (W.get("y") or 0.0) - self.air.floor(W["x"], W["z"])
            if h_ >= 4.0 and spd_ >= 5.0:
                if role == "driver":
                    self.crew.exit_req.pop(i, None); self.ctx.inc("order_exit_pilot_stays")
                    self.ctx.log(f"ORDEREXIT bot{i} pilot of {W['name']} stays at the controls in the air ({er_[2]}, h {h_:.0f} m)"); return False
                if h_ >= self.ORDER_BAIL_MIN_H:
                    ok_ = self.air.bail_now(i, b, W, now, er_[2])
                    self.crew.exit_req.pop(i, None)
                    if ok_:
                        gs_ = getattr(self, "gunner", None)
                        if gs_ is not None: gs_.st.pop(i, None)
                        self.ctx.inc("order_exit_jump"); return True
                    self.ctx.log(f"ORDEREXIT bot{i} stays in {W['name']}: its kit has no parachute ({er_[2]})"); return False
                if k_ not in lg_: lg_[k_] = now; self.ctx.inc("order_exit_low"); self.ctx.log(f"ORDEREXIT bot{i} waits: {W['name']} at h {h_:.0f} m is too low to jump (>= {self.ORDER_BAIL_MIN_H:.0f} m) - {er_[2]}")
                return False
        elif kind_ == "lcvp" and role == "driver" and spd_ > 2.0:
            if k_ not in lg_: lg_[k_] = now; self.ctx.inc("order_exit_driver_moving"); self.ctx.log(f"ORDEREXIT bot{i} drives {W['name']} at {spd_:.0f} m/s - gets out when it stops ({er_[2]})")
            return False
        self.crew._exit_tick(i, b, now); self.ctx.inc("order_exit_use")
        if k_ not in lg_: lg_[k_] = now; self.ctx.log(f"ORDEREXIT bot{i} gets out of {W['name']} ({role}, {er_[2]})")
        return True
    def hold_ctl(self, i, now):
        """s8t54 audit (review: every seated craft bot got a zero 'ctl ... 400' EVERY tick - 25-35 sends per tick at round start): resent every
        HOLD_CTL_S only; the 400 ms hold outlasts it, and an owned AI with no live ctl gets zero input anyway (DLL v103x) [V code]"""
        hc = self.__dict__.setdefault("_hc", {})
        if now - hc.get(i, -1e9) >= HOLD_CTL_S: hc[i] = now; self.ctx.send(f"ctl {i} 0 0 400 0 0")
    def watch_tick(self, now):
        """log what the game AI does with a released craft: PLANEWATCH / BOATWATCH every 10 s for 120 s (does the native AI take off / steer? [U])"""
        for i, w in list(self.watch.items()):
            if now - w["t0"] > 120.0: self.watch.pop(i, None); continue
            if now - w["tl"] < 10.0: continue
            w["tl"] = now; W = self.veh.v.get(w["root"]); b = self.ctx.bots.get(i) or {}
            if W is None: self.ctx.log(f"CRAFTWATCH bot{i} {w['name']}: vehicle gone"); self.watch.pop(i, None); continue
            self.ctx.log(f"CRAFTWATCH bot{i} {w['role']} {w['name']} t+{now - w['t0']:.0f}s at ({W['x']:.0f},{W['y']:.1f},{W['z']:.0f}) dy {W['y'] - (w['y0'] or W['y']):+.1f} spd {W.get('speed', 0):.1f}"
                          f" crew {W.get('crew')} bot kind {b.get('kind')} veh {b.get('veh')} on ship {'yes' if self.craft_ship(W) else 'no'}")
            self.ctx.inc("craftwatch_moving" if (W.get("speed") or 0) > 3 else "craftwatch_still")
    # ------------------------------------------------------------------ v59f spawn fix
    # s8t5 FACT [V bf42brain.log OBJNONE]: 46 of 49 ship-spawned AI stood at y 19.6 (= water 20.0 - 0.4) at ship-local x ~0, under their spawn
    # points (Hatsuzuki bow / stern, Fletcher, Enterprise / Shokaku aircraft + lcvp spawns); USER: 'spawning soldiers under the destroyer'. Every
    # deck walk then failed at once (no deck node within 3 m: 'no free seat entry / craft entry not reachable after 0.0 s'). The game places a
    # spawning soldier at the spawn point + 1 m for players and AI alike [V static 0x4ADBA0 / 0x4AE3B2, BF1942.exe] - why the AI end at the
    # water is [U] (DLL v103p SPAWNY logs the first 4 s of height). Here: such a bot is put back on the deck at its spawn point (DLL 'place').
    def hull_of(self, b):
        """the ship whose hull box (ship-local x / z, +2 m) is over this point, ignoring height, else None"""
        for v in self.veh.v.values():
            if not self.is_ship(v) or v.get("y") is None or not self.veh.alive(v): continue
            if abs(b["x"] - v["x"]) > 160 or abs(b["z"] - v["z"]) > 160: continue
            ex = self.sd(v).get("extent")
            if not ex: continue
            lx, _, lz = self.to_local(v, b["x"], v["y"], b["z"])
            if ex["x"][0] - 2 <= lx <= ex["x"][1] + 2 and ex["z"][0] - 2 <= lz <= ex["z"][1] + 2: return v
        return None
    def spawn_ship(self, b):
        """v59g: the ship with a soldier spawn point (world x / z) within SPAWN_FIX_R of this point, nearest first, else None (s8t6 SPAWNY [V]: the AI
        appears at the water already at t+0 - not a fall - up to ~46 m off its spawn point: Fletcher / Hatsuzuki ahead of the bow, Enterprise /
        Shokaku beside the hull; 29 of 65 stayed in the water because the v59f test wanted them over the hull box)"""
        best = None
        for v in self.veh.v.values():
            if not self.is_ship(v) or v.get("y") is None or not self.veh.alive(v): continue
            if abs(b["x"] - v["x"]) > 250 or abs(b["z"] - v["z"]) > 250: continue
            for e in self.sd(v).get("spawnpoints") or []:
                wx, wz = self.to_world(v, e["pos"][0], e["pos"][2]); dd = math.hypot(wx - b["x"], wz - b["z"])
                if dd < SPAWN_FIX_R and (best is None or dd < best[0]): best = (dd, v)
        return best[1] if best else None
    def on_deck_graph(self, S, b):
        """v59h: a deck node within 3 m of where this bot stands (bot_node) - False when it is not on the ship or stands off the graph"""
        d = self.deck((S.get("name") or "").lower())
        if d is None: return True   # no graph: nothing to fix
        return self.bot_node(d, self.to_local(S, b["x"], b["y"], b["z"])) is not None
    def trap_node(self, S, b):
        """s8t453 TRAPFIX: (deck, nearest node) when EVERY deck node within TRAP_NEAR_M of him (floor = y - 1, +-0.8 m) is flag 8 (map build: no
        way off from it), else None. Not bot_node: it prefers the LARGEST piece within 1.5 m, and a deckhouse / interior deck can be larger than
        the walkway outside its wall [V sim s453i: Fletcher interior y 3.9 beside the free walkway 1 m away]"""
        if not TRAP_FIX_ON or S is None or b.get("y") is None: return None
        d = self.deck((S.get("name") or "").lower())
        if d is None: return None
        p = self.to_local(S, b["x"], b["y"], b["z"]); N, F = d[0], d[1]; c = self.near_idx(d, p[0], p[2], TRAP_NEAR_M)
        if not len(c): return None
        dd = np.hypot(N[c, 0] - p[0], N[c, 2] - p[2]); c = c[(dd <= TRAP_NEAR_M) & (np.abs(N[c, 1] - (p[1] - 1.0)) < 0.8)]
        if not len(c) or not bool(np.all(F[c] & 8)): return None
        return (d, int(c[int(np.argmin(np.hypot(N[c, 0] - p[0], N[c, 2] - p[2]) + np.abs(N[c, 1] - (p[1] - 1.0))))]))
    def free_node(self, d, p, wl, m=TRAP_FIX_M):
        """s8t453 TRAPFIX: the deck node nearest ship-local p (floor = p y - 1; height x2) that is not flag 8, above the waterline + 1 m (wl = water -
        ship y) and in a piece of >= SPAWN_PIECE_MIN nodes, within m -> (x, floor y, z) or None"""
        N, F, Zs = d[0], d[1], d[6]
        sel = np.nonzero(((F & 8) == 0) & (N[:, 1] > wl + 1.0) & (Zs >= SPAWN_PIECE_MIN))[0]
        if not len(sel): return None
        c = np.sqrt((N[sel, 0] - p[0]) ** 2 + (N[sel, 2] - p[2]) ** 2 + 4.0 * (N[sel, 1] - (p[1] - 1.0)) ** 2); k = int(np.argmin(c))
        return (float(N[sel[k], 0]), float(N[sel[k], 1]), float(N[sel[k], 2])) if c[k] <= m else None
    def trap_tick(self, now):
        """s8t453 TRAPFIX STUCK (rules at TRAP_FIX_ON)"""
        tf = self.__dict__.setdefault("_trapfix", {})
        for i, b in self.ctx.bots.items():
            if b.get("kind") != 2 or person_row(i, b) or b.get("x") is None or b.get("y") is None: tf.pop(i, None); continue
            e = tf.get(i)
            if e is None or e["sol"] != b.get("sol"): e = tf[i] = {"sol": b.get("sol"), "since": None, "n": 0, "seat": -1e9, "t0": now}
            if b.get("veh") not in (None, "0x00000000", "0") or b.get("bseat") == 1: e["seat"] = now; e["since"] = None; continue
            if now - e["t0"] < SPAWN_FIX_S or now - e["seat"] < SPAWN_EXIT_S or e["n"] >= TRAP_FIX_TRIES: e["since"] = None; continue
            S = self.hull_of(b); tr_ = self.trap_node(S, b) if S is not None else None
            if tr_ is None: e["since"] = None; continue
            wet_ = b["y"] <= self.water + 1.0; p_ = (b["x"], b["y"], b["z"])
            if e["since"] is None or (wet_ and math.dist(p_, e["p0"]) > TRAP_FIX_STILL_M): e["since"] = now; e["p0"] = p_; continue
            if now - e["since"] < (TRAP_FIX_WET_S if wet_ else TRAP_FIX_S): continue
            bl = self.to_local(S, b["x"], b["y"], b["z"])
            if self.on_ladder(S, bl) is not None or any(abs(b["x"] - o["x"]) < 1.0 and abs(b["z"] - o["z"]) < 1.0 and abs(b["y"] - o["y"]) < 1.5 for o in self.ships_now()): continue
            nd = self.free_node(tr_[0], bl, self.water - S["y"]); e["n"] += 1; held_ = now - e["since"]; e["since"] = None
            q_ = tr_[0][0][tr_[1]]; nm_ = S.get("name") or "?"
            self.trapped_n = getattr(self, "trapped_n", None) or collections.Counter(); self.trapped_n[nm_] += 1
            if nd is None:
                self.ctx.inc("trapfix_nonode"); self.ctx.log(f"TRAPFIX bot{i} {nm_}: on a deck piece with no way off (map build) at local ({bl[0]:.1f},{bl[1]:.1f},{bl[2]:.1f}) - no free node within {TRAP_FIX_M:.0f} m"); continue
            wx, wz = self.to_world(S, nd[0], nd[2]); wy = S["y"] + nd[1] + 1.3   # floor + 1.3 m as SPAWNFIX
            self.ctx.send(f"place {i} {wx:.2f} {wy:.2f} {wz:.2f}"); self.ctx.inc("trapfix_place")
            self.ctx.log(f"TRAPFIX bot{i} #{e['n']} {nm_}: {held_:.0f} s{' under the waterline' if wet_ else ''} on a deck piece with no way off (map build; node ({float(q_[0]):.1f},{float(q_[1]):.1f},{float(q_[2]):.1f}))"
                         f" -> placed on ({nd[0]:.1f},{nd[1]:.1f},{nd[2]:.1f}) = ({wx:.1f},{wy:.1f},{wz:.1f})")
    def spawn_pending(self, i, b, now):
        """v59g: a new bot (spawn-fix window) still in the water near a ship's spawn point - it gets no BOARD plan until it stands on the deck
        (s8t6: the first BOARD of every ship bot failed in the water at t+0 and set the 30 s per-ship 'nogo' -> SHIPHOLD 'nothing free')"""
        s0 = self.sp_sol.get(i)
        if s0 is None or s0[0] != b.get("sol"): s0 = self.sp_sol[i] = (b.get("sol"), now); self.sp_fix.pop(i, None)
        if now - s0[1] > SPAWN_FIX_S or b.get("y") is None: return False
        f = self.sp_fix.get(i)
        if f and f[0] >= SPAWN_FIX_TRIES and now - f[1] > 2.5: return False
        S = self.spawn_ship(b)
        return S is not None and not (b["y"] > self.water + 1.0 and (self.hull_of(b) is not S or self.on_deck_graph(S, b)) and self.trap_node(S, b) is None)
    def spawn_node(self, tpl, sp, avoid, wl):
        """deck node for a soldier spawn point (ship-local): among nodes within 8 m (x / z) of the point, above the waterline + 1 m (wl = water - ship
        y) and in a deck piece of >= SPAWN_PIECE_MIN nodes, the one nearest the floor under the point (position - 1 m [V board_walk]; height x2),
        not within 1.2 m of a recent target -> (x, floor y, z) or None. Offline [V deck_*.bin]: the piece with MOST nodes near a spawn point can be
        the hull bottom inside the hull (Fletcher bow: 456 nodes at y -3.4..-0.1) or a lower interior deck (Hatsuzuki stern: y 0.6..4.6)."""
        d = self.deck(tpl)
        if d is None: return None
        N, Z = d[0], d[6]
        dxz = np.hypot(N[:, 0] - sp[0], N[:, 2] - sp[2])
        sel = np.nonzero((dxz < 8.0) & (N[:, 1] > wl + 1.0) & (Z >= SPAWN_PIECE_MIN) & (((d[1] & 8) == 0) if TRAP_FIX_ON else True))[0]   # s8t453 TRAPFIX
        if not len(sel): return self.free_node(d, (sp[0], sp[1] + 1.0, sp[2]), wl) if TRAP_FIX_ON else None
        cost = np.sqrt(dxz[sel] ** 2 + 4.0 * (N[sel, 1] - (sp[1] - 1.0)) ** 2)
        for k in np.argsort(cost):
            q = N[sel[k]]
            if all(math.hypot(q[0] - a[0], q[2] - a[2]) >= 1.2 for a in avoid): return (float(q[0]), float(q[1]), float(q[2]))
        return None
    def deck_spawn(self, i, b, s0, now):
        """v59z162 DECK SPAWNS (USER Mimoyecques 2026-11-22 03:27 test, pic: 'all the bots decided to loiter off the eastern coast instead of getting into a
        landing craft or boarding a plane'. FACTS [V level files]: SinglePlayer/SoldierSpawns.con group 9 = alliesAILCVPSpawn_9_1 (893,18,1535) / _9_2
        (896,17,1518) ON the landing craft spawned at (893,1532) / (896,1519) (setAIEnterOnSpawn 1 - the designer's way for AI to man them; DLL v103o
        forces it 0 everywhere) + _9_4.._9_7 on land at the base; no pier - quay walls Berlin_waterwall_M1 at (907,1542) / (1059,1487); [V walking map]
        the nearest dry cell is 10-14 m from every island craft. [V bf42brain.log]: CENSUS t2 swim 1 -> 21 in 60 s (03:27:58 -> 03:28:58), 'SWIM ...
        travelling (OBJ)' / 'exit stalled' at the Axis shore; the 6 spawns on the decks boarded at once (in reach), group 9's base spawns never could).
        The game picks the point inside a group, so moving a fresh spawn of a group to another point of the SAME group is what the game could have
        done itself: a fresh spawn (not a man leaving a seat) standing at a point of spawn group g (spawnsel.groups pts = points the DLL learned from
        real spawns), not in reach of any craft, whose way to its spawn target (spawnsel.sent) crosses WET_ROUTE_DECK_M of water, is placed on a point
        of g that lies within the game's reach of an own landing craft at rest (crew.reach_any), not on a ship or a ferry trip, with a free seat
        (crew + walks + moves < seats) [D]"""
        if self.ferry is None or now - s0[1] > DECK_SPAWN_S or b.get("x") is None or b.get("y") is None: return
        if now - self.__dict__.setdefault("_sp_veh_t", {}).get(i, -1e9) < SPAWN_EXIT_S: return   # left a seat (new soldier object) - not a spawn
        dn_ = self.__dict__.setdefault("_deck_done", {})
        if dn_.get(i) == s0: return
        dn_[i] = s0
        ss_ = getattr(self.ctx, "spawnsel", None); t = self.crew.team(i)
        if ss_ is None or t not in (1, 2): self.ctx.inc("deck_spawn_noteam"); return
        gid = next((g for g, v in ss_.groups.items() if v.get("team") == t and any(math.hypot(px - b["x"], pz - b["z"]) < DECK_PT_M for px, _, pz in v.get("pts") or [])), None)
        if gid is None: self.ctx.inc("deck_spawn_nogroup"); return   # v59z166: every early return counted (s8t250: no DECKSPAWN and no counter said why)
        lc_ = [W for W in self.veh.v.values() if CRAFT_VT.get(W.get("vtype")) == "lcvp" and self.veh.alive(W) and self.craft_ship(W) is None
               and (W.get("speed") or 0.0) < 1.5 and W["root"] not in self.ferry.st and self.crew.own_team(W) in (t, None)]
        if any(self.crew.reach_any(W, b) for W in lc_): self.ctx.inc("deck_spawn_on_deck"); return   # already on a deck: crew.shore_craft takes it
        nv = self.crew.nav
        # v59z166 CRAFT GONE FROM ITS DECK SPAWN (USER 'Check bot9 swim'. FACTS [V bf42brain.log 15:50 round]: both island Lcvp left from deck points
        # _9_1 / _9_2 on FERRY trips 1 / 2 at 15:50:58; bot9 spawned 15:51:52 on _9_2 (896.4,18.4,1518.2) - VEHS 15:51:50 had those craft at the
        # Axis beaches - dropped into the sea and swam 173 m south until STUCKPOS in the water; [V SinglePlayer/SoldierSpawns.con] the spawn points
        # are fixed positions, group 9 also has land points _9_4 (967.6,29.0,1608.6) _9_5 (962.3,28.2,1574.3) _9_6 (955.8,28.0,1623.6) _9_7
        # (923.6,28.5,1603.0)): a fresh spawn at a group point over a wet cell with no ship spawn and no live vehicle within DECK_GONE_FREE_M is
        # placed on the group's nearest dry known point - what the game could have picked itself; no dry point known -> it swims (crew.swim_board) [D]
        # v59z198 WADING SPAWNS (FH Omaha Charlie co-op 2026-11-28. FACTS [V Conquest = SinglePlayer/SoldierSpawns.con + Heightmap.raw, water 17]: 9 of the
        # 11 Allied beach spawn points of group 4 stand in 0.3-1.5 m of surf (beach02 0.5 m, beach09 0.4 m, beach10 1.45 m; beach05 2.4 m) - the
        # designer's wade-ashore spawns, no craft; [V bf42brain.log] 12 'DECKSPAWN ... over open water - its craft has left' lines put those men 44-140 m
        # sideways onto beach03 / beach11): 'craft gone' needs water deeper than DECK_WADE_M at the spawn - a man in wading depth walks ashore [D]
        if (nv is not None and hasattr(nv, "is_wet") and nv.is_wet(b["x"], b["z"]) and self.spawn_ship(b) is None and self.depth(b["x"], b["z"]) > DECK_WADE_M
                and not any(self.veh.alive(V) and V.get("x") is not None and math.hypot(V["x"] - b["x"], V["z"] - b["z"]) < DECK_GONE_FREE_M for V in self.veh.v.values())):
            dry_ = [(px, py, pz) for px, py, pz in ss_.groups[gid].get("pts") or [] if not nv.is_wet(px, pz)]
            if not dry_:
                self.ctx.inc("deck_spawn_gone_nodry")
                self.ctx.log(f"DECKSPAWN bot{i} group {gid}: spawned at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) over open water (no craft within {DECK_GONE_FREE_M:.0f} m) - no dry point of the group known yet, it swims")
                return
            px, py, pz = min(dry_, key=lambda q_: math.hypot(q_[0] - b["x"], q_[2] - b["z"]))
            self.ctx.send(f"place {i} {px:.2f} {py + 0.3:.2f} {pz:.2f}"); self.ctx.inc("deck_spawn_gone_land")
            self.ctx.log(f"DECKSPAWN bot{i} group {gid}: spawned at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) over open water - its craft has left (none within"
                         f" {DECK_GONE_FREE_M:.0f} m) -> placed on the group's land point ({px:.1f},{py:.1f},{pz:.1f}), {math.hypot(px - b['x'], pz - b['z']):.0f} m away")
            return
        if not lc_: self.ctx.inc("deck_spawn_nocraft"); return
        sent_ = ss_.sent.get(i)
        if not sent_: self.ctx.inc("deck_spawn_nosent"); return
        tg_ = (sent_[1], sent_[2]); n_ = int(math.hypot(tg_[0] - b["x"], tg_[1] - b["z"]) // 4.0)
        if nv is None or not hasattr(nv, "is_wet") or n_ < 2: self.ctx.inc("deck_spawn_nonav"); return
        wet_ = sum(1 for k_ in range(1, n_) if nv.is_wet(b["x"] + (tg_[0] - b["x"]) * k_ / n_, b["z"] + (tg_[1] - b["z"]) * k_ / n_)) * 4.0
        if wet_ < WET_ROUTE_DECK_M: self.ctx.inc("deck_spawn_dry_way"); return
        mv_ = self.__dict__.setdefault("_deck_mv", {})
        for px, py, pz in ss_.groups[gid].get("pts") or []:
            pt_ = {"x": px, "y": py, "z": pz}
            W = next((W_ for W_ in lc_ if self.crew.reach_any(W_, pt_)), None)
            if W is None: continue
            seats_ = len(self.crew.seats(W)) or 6
            claim_ = sum(1 for p_ in self.ctx.plan.values() if p_ and p_.get("state") == "BOARD" and p_.get("root") == W["root"])
            pend_ = sum(1 for j_, m_ in mv_.items() if j_ != i and m_[0] == W["root"] and now - m_[1] < DECK_MOVE_HOLD_S)
            if len(W.get("crew") or []) + len(W.get("pcrew") or []) + claim_ + pend_ >= seats_: self.ctx.inc("deck_spawn_full"); continue
            mv_[i] = (W["root"], now)
            self.ctx.send(f"place {i} {px:.2f} {py + 0.3:.2f} {pz:.2f}"); self.ctx.inc("deck_spawn_move")
            self.ctx.log(f"DECKSPAWN bot{i} group {gid}: spawned at ({b['x']:.1f},{b['z']:.1f}), its way to ({tg_[0]:.0f},{tg_[1]:.0f}) crosses {wet_:.0f} m of water"
                         f" -> placed on the group's point ({px:.1f},{py:.1f},{pz:.1f}) on the {W['name']} deck, {len(W.get('crew') or [])} aboard")
            return
        self.ctx.inc("deck_spawn_none")
    def spawn_tick(self, now):
        self.sp_used = [u for u in self.sp_used if now - u[3] < 10.0]
        for i, b in self.ctx.bots.items():
            if b.get("kind") != 2 or person_row(i, b) or b.get("x") is None or b.get("y") is None: continue   # s8t347: not a human player's row
            sol = b.get("sol"); s0 = self.sp_sol.get(i)
            if s0 is None or s0[0] != sol: s0 = self.sp_sol[i] = (sol, now); self.sp_fix.pop(i, None)   # v59g: act on the first sight too
            if now - s0[1] > SPAWN_FIX_S + 5.0: continue
            f = self.sp_fix.get(i)
            if f and f[2] is not None and now - f[1] > 2.0 and not f[3]:   # result of the last place, once
                S_ = self.spawn_ship(b); ok = b["y"] > self.water + 1.0 and (S_ is None or (self.on_deck_graph(S_, b) and self.trap_node(S_, b) is None)); f[3] = True; self.ctx.inc("spawnfix_ok" if ok else "spawnfix_fell")
                self.ctx.log(f"SPAWNFIX bot{i} after place: ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) {'ON DECK' if ok else 'STILL LOW'} (target y {f[2]:.1f})")
            if b.get("veh") not in (None, "0x00000000", "0") or b.get("bseat") == 1: self.__dict__.setdefault("_sp_veh_t", {})[i] = now; continue   # v59z63: last seated time
            self.deck_spawn(i, b, s0, now)   # v59z162: landing-craft deck spawn points (learn / move a fresh spawn of the same group there)
            if now - s0[1] > SPAWN_FIX_S: continue
            S = self.spawn_ship(b)
            if S is None: continue
            # v59z63 (USER s8t132: 'The carrier reversed out of bounds and killed itself'). FACT [V s8t132 log 01:40:57-01:41:02]: bot4 left the
            # Enterprise driver seat (CREWEXIT 'team losing, go ashore'); its 'sol' changed -> treated as a new spawn; its position was still the
            # carrier ROOT (local (0,0,0), y 49.25) -> 3 'place' replies 'path 2 from 362.000 49.250 990.000 now 397.680 ...' moved the CARRIER
            # +35 m each (VEHS (362,990) -> (467,973)). No place within SPAWN_EXIT_S of a seat, nor for a bot standing on a vehicle root [D]
            if now - self.__dict__.setdefault("_sp_veh_t", {}).get(i, -1e9) < SPAWN_EXIT_S: self.ctx.inc("spawnfix_skip_exit"); continue
            if any(abs(b["x"] - o["x"]) < 1.0 and abs(b["z"] - o["z"]) < 1.0 and abs(b["y"] - o["y"]) < 1.5 for o in self.ships_now()):
                self.ctx.inc("spawnfix_skip_root")
                if self.ctx.rn("spawnfix_skip_root") <= 5: self.ctx.log(f"SPAWNFIX bot{i}: at a ship ROOT ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) - still attached, no place")
                continue
            vr_ = next((o for o in self.veh.v.values() if o.get("x") is not None and o.get("y") is not None and not self.is_ship(o) and abs(b["x"] - o["x"]) < SPAWN_VEH_M
                        and abs(b["z"] - o["z"]) < SPAWN_VEH_M and abs(b["y"] - o["y"]) < SPAWN_VEH_DY), None) if SPAWN_VEH_ON else None
            if vr_ is not None:   # s8t466 SPAWNVEH (rule at SPAWN_VEH_ON): spawned INTO a vehicle - its seat shows a tick later; as seated from now on
                self._sp_veh_t[i] = now; self.ctx.inc("spawnfix_skip_veh")
                if self.ctx.rn("spawnfix_skip_veh") <= 20: self.ctx.log(f"SPAWNFIX bot{i}: at the root of a {vr_.get('name')} ({vr_['x']:.1f},{vr_['y']:.1f},{vr_['z']:.1f}) - spawned into it, no place")
                continue
            tr_ = self.trap_node(S, b) if b["y"] > self.water + 1.0 else None   # s8t453 TRAPFIX: standing on a deck piece with no way off (map build)
            if tr_ is None and b["y"] > self.water + 1.0 and (self.hull_of(b) is not S or self.on_deck_graph(S, b)): continue   # v59h: in the water, or inside the hull box
            # v59q (USER s8t22: bots ran back and forth at ladders). FACT [V s8t22]: 0 of 26 SPAWNFIX were 'in the water' (DLL v103w fixed the
            # sinking at its source); 'off the deck graph' fired up to 13 s after spawn, e.g. bot47 HANGING ON Shokaku ladder #12 -> 'place'
            # left it there and it stood still ~60 s. Off-graph fixes now only in the first SPAWN_FIX_OFFGRAPH_S, never on a ladder.
            if b["y"] > self.water + 1.0:
                bl_ = self.to_local(S, b["x"], b["y"], b["z"])
                if (tr_ is None and now - s0[1] > SPAWN_FIX_OFFGRAPH_S) or self.on_ladder(S, bl_) is not None: self.ctx.inc("spawnfix_skip_offgraph"); continue
            # but OFF the deck graph (s8t7 bot11: spawned at y 32.0 on the Shokaku, fell 3.2 m into the hull - no deck node within 3 m - idle 3 min)
            if f and (f[0] >= SPAWN_FIX_TRIES or now - f[1] < 2.5): continue
            tpl = (S.get("name") or "").lower(); sps = self.sd(S).get("spawnpoints") or []
            if not sps: continue
            bl = self.to_local(S, b["x"], b["y"], b["z"])
            sp = min(sps, key=lambda e: math.hypot(e["pos"][0] - bl[0], e["pos"][2] - bl[2]))["pos"]
            avoid = [(u[0], u[1], u[2]) for u in self.sp_used if u[4] == S["root"]]
            nd = self.free_node(tr_[0], bl, self.water - S["y"]) if tr_ is not None else None   # s8t453 TRAPFIX: the nearest spot with a way off from
            if nd is None: nd = self.spawn_node(tpl, sp, avoid, self.water - S["y"])            # HIM [V sim s453j: 19 s after spawn, 48 m back to the island]
            if nd is None: self.ctx.inc("spawnfix_nonode"); continue
            wx, wz = self.to_world(S, nd[0], nd[2]); wy = S["y"] + nd[1] + 1.3   # [D] floor + 1.3 m (position point 1.0 m over the floor + 0.3 m drop)
            self.sp_used.append((nd[0], nd[1], nd[2], now, S["root"]))
            n = (f[0] if f else 0) + 1; self.sp_fix[i] = [n, now, wy, False]
            self.ctx.send(f"place {i} {wx:.2f} {wy:.2f} {wz:.2f}"); self.ctx.inc("spawnfix_place")
            if tr_ is not None: self.ctx.inc("spawnfix_trapped"); self.trapped_n = getattr(self, "trapped_n", None) or collections.Counter(); self.trapped_n[S.get("name") or "?"] += 1
            self.ctx.log(f"SPAWNFIX bot{i} #{n} {S['name']}: {'in the water' if b['y'] <= self.water + 1.0 else ('on a deck piece with no way off (map build)' if tr_ is not None else 'off the deck graph')} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) local ({bl[0]:.1f},{bl[1]:.1f},{bl[2]:.1f})"
                         f" -> spawn point {tuple(round(q, 1) for q in sp)} deck node {tuple(round(q, 1) for q in nd)} = ({wx:.1f},{wy:.1f},{wz:.1f}) {now - s0[1]:.1f} s after spawn")
    def pull_tick(self, i, b, now):
        """a bot seated in a class with no brain controller (plane / landing craft): E when the ship-post logic pulled it, else leave it alone"""
        if self.craft_tick(i, b, now): return   # v59e
        if i not in self.pulled: self.ctx.inc("native_seat_idle"); return
        if now - self.__dict__.setdefault("_pull_e", {}).get(i, -1e9) > 1.1: self._pull_e[i] = now; self.ctx.send(f"use {i}"); self.ctx.inc("post_pull_use")
    def post_out(self, i, b):
        """log once where a pulled bot landed after its E (on its ship / elsewhere)"""
        if i not in self.pulled or i in self.out_log or b.get("veh") not in (None, "0x00000000", "0"): return
        self.out_log.add(i); S = self.on_ship(b)
        self.ctx.inc("post_out_onship" if S is not None else "post_out_off"); self.ctx.log(f"POSTOUT bot{i} out at ({b['x']:.0f},{b.get('y', 0):.1f},{b['z']:.0f}) {'on ' + S['name'] if S else 'NOT on a ship'}")
    # ------------------------------------------------------------------ sea routes
    def pad_cells(self, v):
        """coarse cells of clearance kept from shallow water: half beam + 10 m, + a quarter of the turning radius (a carrier turns 330-490 m [V CAL]) [D]"""
        ex = self.sd(v).get("extent") or {"x": [-8, 8]}; hw = max(abs(ex["x"][0]), abs(ex["x"][1]))
        return max(2, int(math.ceil((hw + 10.0 + 0.25 * self.turn_radius(v)) / GRID_M)))
    def safe_grid(self, need, pad=1):
        k = (int(math.ceil(need)), pad)
        if k in self.grids: return self.grids[k]
        if self.sea is None: return None
        f = max(1, int(round(GRID_M / self.cell))); n = self.side // f
        blk = self.sea[: n * f, : n * f].reshape(n, f, n, f).min(axis=(1, 3))
        ok = blk >= k[0]
        bad = ~ok; grown = bad.copy()
        for _ in range(pad):   # 'pad' cells of clearance around unsafe water [D]
            g2 = grown.copy(); g2[1:, :] |= grown[:-1, :]; g2[:-1, :] |= grown[1:, :]; g2[:, 1:] |= grown[:, :-1]; g2[:, :-1] |= grown[:, 1:]; grown = g2
        g = (~grown, f * self.cell, n); self.grids[k] = g; return g
    def safe_point(self, v, gx, gz):
        """nearest point with enough water for this ship (coarse safe grid ring search) -> (x, z) or None"""
        g = self.safe_grid(self.need(v), self.pad_cells(v))
        if g is None: return (gx, gz)
        ok, c, n = g; i0, j0 = int(gx / c), int(gz / c)
        if 0 <= i0 < n and 0 <= j0 < n and ok[j0, i0]: return (gx, gz)
        for r in range(1, 60):
            best = None
            for di in range(-r, r + 1):
                for dj in ((-r, r) if abs(di) != r else range(-r, r + 1)):
                    a, bb = i0 + di, j0 + dj
                    if 0 <= a < n and 0 <= bb < n and ok[bb, a]:
                        q = ((a + 0.5) * c, (bb + 0.5) * c); dq = math.hypot(q[0] - gx, q[1] - gz)
                        if best is None or dq < best[0]: best = (dq, q)
            if best: return best[1]
        return None
    def route(self, v, gx, gz):
        g = self.safe_grid(self.need(v), self.pad_cells(v))
        if g is None: return [(gx, gz)]
        ok, c, n = g
        def ij(x, z): return max(0, min(n - 1, int(x / c))), max(0, min(n - 1, int(z / c)))
        s = ij(v["x"], v["z"]); t = ij(gx, gz)
        if not ok[s[1], s[0]]:   # stress sim: a ship inside the clearance zone found no route (neighbours unsafe) and drove 'direct' onto the reef
            sp_ = self.safe_point(v, v["x"], v["z"])
            if sp_ is None: self.ctx.inc("ship_route_nostart"); return None
            s = ij(*sp_); self.ctx.inc("ship_route_snapstart")
        if not ok[t[1], t[0]]:   # goal cell unsafe -> nearest safe cell to the goal (ring search)
            best = None
            for r in range(1, 40):
                for di in range(-r, r + 1):
                    for dj in (-r, r) if abs(di) != r else range(-r, r + 1):
                        a, bb = t[0] + di, t[1] + dj
                        if 0 <= a < n and 0 <= bb < n and ok[bb, a]: best = (a, bb); break
                    if best: break
                if best: break
            if not best: return None
            t = best; gx, gz = (t[0] + 0.5) * c, (t[1] + 0.5) * c
        op = [(0.0, s)]; came = {s: None}; cost = {s: 0.0}; m = 0
        ne_ = int(math.ceil(SHIP_EDGE_M / c)) if SHIPEDGE_ON else 0   # s8t369 SHIPEDGE (rule at SHIPEDGE_ON): cells this near the map edge cost EDGE_COST_F
        while op and m < 80000:
            _, u = heapq.heappop(op); m += 1
            if u == t: break
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    if not di and not dj: continue
                    w = (u[0] + di, u[1] + dj)
                    if not (0 <= w[0] < n and 0 <= w[1] < n) or (not ok[w[1], w[0]] and w != s): continue
                    cc = cost[u] + (1.4142 if di and dj else 1.0) * (EDGE_COST_F if (ne_ and (w[0] < ne_ or w[1] < ne_ or w[0] >= n - ne_ or w[1] >= n - ne_)) else 1.0)
                    if cc < cost.get(w, 1e18): cost[w] = cc; came[w] = u; heapq.heappush(op, (cc + math.hypot(t[0] - w[0], t[1] - w[1]), w))
        if t not in came: self.ctx.inc("ship_route_fail"); return None
        cells = []; u = t
        while u is not None: cells.append(u); u = came[u]
        cells.reverse()
        pts = [((a + 0.5) * c, (bb + 0.5) * c) for a, bb in cells]; out = [pts[0]]; k = 0
        bd_ = (ne_, set(cells)) if ne_ else None   # s8t369 SHIPEDGE: the string-pull enters no edge cell the path kept off
        while k < len(pts) - 1:   # string-pull on the safe grid
            j = len(pts) - 1
            while j > k + 1 and not self.line_ok(ok, c, n, pts[k], pts[j], bd_): j -= 1
            out.append(pts[j]); k = j
        out[-1] = (gx, gz); self.ctx.inc("ship_route_ok")
        if cells[0] != ij(v["x"], v["z"]): out[0] = pts[0]; return out   # snapped start: go to the safe cell first
        return out[1:] or [(gx, gz)]
    def line_ok(self, ok, c, n, a, b, band=None):
        """the straight line a -> b crosses only safe cells; s8t369 SHIPEDGE band = (edge cells, path cells): no edge cell off the path"""
        L = math.hypot(b[0] - a[0], b[1] - a[1]); k = max(1, int(L / (c * 0.5)))
        for q in range(k + 1):
            x = a[0] + (b[0] - a[0]) * q / k; z = a[1] + (b[1] - a[1]) * q / k
            i, j = int(x / c), int(z / c)
            if not (0 <= i < n and 0 <= j < n) or not ok[j, i]: return False
            if band is not None and (i < band[0] or j < band[0] or i >= n - band[0] or j >= n - band[0]) and (i, j) not in band[1]: return False
        return True
    def probe(self, v, hd, L):
        """minimum depth along heading hd from the bow for L m, hull half-beam + 6 m either side -> (min depth, distance of the first unsafe point or None)"""
        ex = self.sd(v).get("extent") or {"x": [-8, 8], "z": [-60, 60]}
        hw = max(abs(ex["x"][0]), abs(ex["x"][1])) + 6.0; bow = ex["z"][1]
        s, c_ = math.sin(math.radians(hd)), math.cos(math.radians(hd)); need = self.need(v); dmin = 1e9; first = None
        d = 0.0
        while d <= L:
            for lat in (-hw, 0.0, hw):
                x = v["x"] + s * (bow + d) + c_ * lat; z = v["z"] + c_ * (bow + d) - s * lat
                dep = self.depth(x, z); dmin = min(dmin, dep)
                if dep < need and first is None: first = d
            d += PROBE_STEP_M
        return dmin, first
    def astern_ok(self, v, L=60.0):
        """water behind the stern is deep enough for L m (hull half-beam + 6 m either side)"""
        ex = self.sd(v).get("extent") or {"x": [-8, 8], "z": [-60, 60]}
        hw = max(abs(ex["x"][0]), abs(ex["x"][1])) + 6.0; st_ = -ex["z"][0]; need = self.need(v)
        hd = math.radians(hd_of(-v["fx"], -v["fz"])); s, c_ = math.sin(hd), math.cos(hd); d = 0.0
        while d <= L:
            for lat in (-hw, 0.0, hw):
                if self.depth(v["x"] + s * (st_ + d) + c_ * lat, v["z"] + c_ * (st_ + d) - s * lat) < need: return False
            d += PROBE_STEP_M
        return True
    def hull_seg(self, o):
        """v59z63: a ship as its keel line in world x / z (stern end, bow end from extent z along its heading) + its half beam"""
        ex = self.sd(o).get("extent") or {"x": [-8, 8], "z": [-60, 60]}
        fx, fz, _, _ = self.axes(o)
        return (o["x"] + fx * ex["z"][0], o["z"] + fz * ex["z"][0], o["x"] + fx * ex["z"][1], o["z"] + fz * ex["z"][1], max(abs(ex["x"][0]), abs(ex["x"][1])))
    def goal_clear_ships(self, v, gx, gz):
        """v59z63 (s8t132 FACT [V SHIP bot2 01:43-01:44]: the PrinceOW's bombard goal (471,969) lay ON the parked Enterprise (467,973) - it drove
        into the carrier and shoved it ~400 m west): a goal closer than own half length + the other hull's half beam + AVOID_M to another ship's
        keel line moves straight out from that line to that distance -> (x, z, other ship name or None)"""
        myL = max(abs(q) for q in (self.sd(v).get("extent") or {"z": [-60, 60]})["z"])
        for _ in range(3):
            hit = None
            for o in self.ships_now():
                if o["root"] == v["root"] or math.hypot(o["x"] - gx, o["z"] - gz) > AVOID_R: continue
                ax, az, bx_, bz_, hb = self.hull_seg(o); need = myL + hb + AVOID_M
                px, pz = seg_closest(gx, gz, ax, az, bx_, bz_); d = math.hypot(gx - px, gz - pz)
                if d < need: hit = (o, px, pz, d, need); break
            if hit is None: return gx, gz, (None if _ == 0 else self._gcs_name)
            o, px, pz, d, need = hit; self._gcs_name = o.get("name")
            if d < 1.0: fx, fz, rx, rz = self.axes(o); ux, uz = rx, rz   # on the keel line: out to starboard of it
            else: ux, uz = (gx - px) / d, (gz - pz) / d
            gx, gz = self.clip(px + ux * (need + 5.0), pz + uz * (need + 5.0))
        return gx, gz, self._gcs_name
    def brake(self, v, st):
        """throttle that takes way off: S only while moving AHEAD (S at rest = astern), astern only into deep water"""
        vf = st.get("vf", 0.0)
        if vf > 1.0: return -1.0
        if vf < -1.0: return 1.0
        return 0.0
    def rate_max(self, v, st):
        """full-rudder turn rate (deg/s) at the current speed: measured value from vehcal (Fletcher 7.0 at 14.5 m/s, Enterprise ~1.3 at 9 m/s [V CAL])
        or the largest rate seen this round, scaled by speed / reference speed [D]"""
        c = self.vcal.get((v.get("name") or "").lower()) or {}; t_ = c.get("turn") or {}
        r = t_.get("rate_deg_s"); sp = t_.get("speed_mps")
        if isinstance(r, list): r = max(r)
        if isinstance(sp, list): sp = max(sp)
        r = max(float(r or 0.0), st.get("rmax_seen", 0.0)) or 3.0; sp = float(sp or 10.0)
        return r * min(1.2, max(0.15, st["spd"] / sp))
    def arc_safe_s(self, v, st, u, thr, T=45.0, want=None):
        """seconds the predicted track stays in deep water when slot 0 = u is held (rate -> u * sign * rate_max with a 3 s lag [V CAL], speed
        kept; bow, stern and both beams checked every 1 s) [D]. s8t369 SHIPARC: want = the wanted heading change (deg, signed as the heading
        rate): the rudder is held only until that change is made (the far way round, 360 - |want|, for the opposite rudder), then 0"""
        sign = self.crew._sign(v, 1); need = self.need(v); ex = self.sd(v).get("extent") or {"x": [-8, 8], "z": [-60, 60]}
        hw = max(abs(ex["x"][0]), abs(ex["x"][1])) + 4.0; bow, stern = ex["z"][1], ex["z"][0]
        x, z = v["x"], v["z"]; h = hd_of(v["fx"], v["fz"]); r = st["rate"]; sp = max(st.get("vf", 0.0), 2.0 if thr > 0 else 0.0)
        rt = u * sign * self.rate_max(v, st); t = 0.0
        lim_ = None; h0 = h
        if want is not None and abs(want) >= 1.0 and rt != 0.0: lim_ = abs(want) if (rt > 0) == (want > 0) else 360.0 - abs(want)   # s8t369 SHIPARC
        while t < T:
            if lim_ is not None and abs(h - h0) >= lim_: rt = 0.0; lim_ = None   # s8t369 SHIPARC: the wanted heading is made - rudder 0
            r += (rt - r) * (1.0 / 3.0); h += r; hr = math.radians(h); s_, c_ = math.sin(hr), math.cos(hr)
            x += s_ * sp; z += c_ * sp; t += 1.0
            for lz, lx in ((bow, 0.0), (bow * 0.5, -hw), (bow * 0.5, hw), (stern, -hw), (stern, hw)):
                if self.depth(x + s_ * lz + c_ * lx, z + c_ * lz - s_ * lx) < need: return t
        return T
    def arc_guard(self, v, st, steer, thr):
        """stress sim: a carrier (490 m turning circle) on full rudder swept across the reef while every straight probe was clear. Keep the wanted
        rudder if its predicted track is safe for 45 s, else the safe one of straight / full either way nearest to it, else the one safe the
        longest + take the way off -> (steer, brake?)"""
        if st["spd"] < 1.0: return steer, False
        T = 45.0; best = None
        if SHIPARC_ON:   # s8t369 SHIPARC (rule at SHIPARC_ON): the turn ends at the wanted heading, gentler rudder before straight, a long straight hold brakes
            ae_ = st.get("arc_e"); want = ae_[1] if (ae_ is not None and ae_[0] == st.get("arc_now")) else None
            us_ = [steer]
            if abs(steer) > 0.3:
                for f_ in (0.5, 0.25):
                    if abs(steer) > f_ + 0.01: us_.append(math.copysign(f_, steer))
            for u in (0.0, 1.0, -1.0):
                if u not in us_: us_.append(u)
            for u in us_:
                ts_ = self.arc_safe_s(v, st, u, thr, T, want)
                if ts_ >= T:
                    if u != steer:
                        self.ctx.inc("ship_arc_guard")
                        if u != 0.0 and (u > 0) == (steer > 0): self.ctx.inc("ship_arc_soft")
                    zt_ = st.get("arc_z0"); an_ = st.get("arc_now", 0.0)
                    if u == 0.0 and abs(steer) > 0.3 and want is not None and abs(want) > 20.0:   # a wanted turn held straight
                        zl_ = st.get("arc_zl", -1e9); st["arc_zl"] = an_
                        if zt_ is None or an_ - zl_ > 5.0: st["arc_z0"] = an_
                        elif an_ - zt_ >= ARC_ZERO_S:
                            if st.get("arc_zlog") != zt_:   # (once per latch)
                                st["arc_zlog"] = zt_; self.ctx.inc("ship_arc_zero")
                                if self.ctx.rn("ship_arc_zero") <= ARC_LOG_N:
                                    self.ctx.log(f"SHIPLONGTURN {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}): the arc guard held a {want:+.0f} deg turn straight for {an_ - zt_:.0f} s - takes the way off to turn")
                            return 0.0, True
                    else: st.pop("arc_z0", None)
                    return u, False
                if best is None or ts_ > best[0]: best = (ts_, u)
            st.pop("arc_z0", None); self.ctx.inc("ship_arc_brake"); return best[1], True
        for u in (steer, 0.0, 1.0, -1.0):
            ts_ = self.arc_safe_s(v, st, u, thr, T)
            if ts_ >= T:
                if u != steer: self.ctx.inc("ship_arc_guard")
                return u, False
            if best is None or ts_ > best[0]: best = (ts_, u)
        self.ctx.inc("ship_arc_brake"); return best[1], True
    def open_water(self, v):
        """-> 'turn' when BOTH full-rudder circles (radius = turning radius, either side - the rudder sign is not known yet) lie in deep water with
        the half beam + 6 m to spare, 'straight' when the water straight ahead is deep for 2.5 turning radii, else None [D]"""
        R = self.turn_radius(v); fx, fz, rx, rz = self.axes(v); need = self.need(v)
        ex = self.sd(v).get("extent") or {"x": [-8, 8]}; hw = max(abs(ex["x"][0]), abs(ex["x"][1])) + 6.0
        ok = True
        for side in (-1.0, 1.0):
            cx, cz = v["x"] + rx * side * R, v["z"] + rz * side * R
            for k in range(24):
                a = 2 * math.pi * k / 24; rr = R + hw
                for r_ in (R - hw, rr):
                    if self.depth(cx + math.sin(a) * r_, cz + math.cos(a) * r_) < need: ok = False; break
                if not ok: break
            if not ok: break
        if ok: return "turn"
        return "straight" if self.probe(v, hd_of(v["fx"], v["fz"]), 2.5 * R)[1] is None else None
    def turn_radius(self, v):
        c = self.vcal.get((v.get("name") or "").lower()) or {}
        r = (c.get("turn") or {}).get("radius_m")
        if isinstance(r, list): r = max(r)
        if r: return float(r)
        ai = (self.crew.data(v).get("ai_mobile") or {}).get("turn_radius")
        return 2.5 * float(ai) if ai else 200.0   # [D] the AI plug-in radius is ~2.4x too small (Fletcher 50 vs 119 measured)
    # ------------------------------------------------------------------ missions
    def team_ships(self, t, now, enemy):
        out = []
        for v in self.veh.v.values():
            if not self.is_ship(v) or not self.veh.alive(v): continue
            vt = self.crew.own_team(v)
            if enemy and vt not in (None, 0, t): out.append(v)
            if not enemy and vt == t: out.append(v)
        return out
    def asw_target(self, v, t, carriers, now):
        """v59z62h: the enemy sub this destroyer hunts -> (sub, distance, why) or None. Known = surfaced within ASW_SEE_M of the destroyer or an own
        carrier, any within ASW_SONAR_M of the destroyer (it has a sonar-range picture of a close sub [D]), or known to the team (vehicle memory).
        Threat = within ASW_GUARD_M of an own carrier or ASW_SELF_M of the destroyer [D]."""
        best = None; kn = {q["root"] for q in self.veh.known_for(t, now)}; x, z = v["x"], v["z"]
        for w in self.veh.v.values():
            if not self.sub.is_sub(w) or not occupied(w) or not self.veh.alive(w) or self.crew.own_team(w) in (t, None, 0): continue
            dw = math.hypot(w["x"] - x, w["z"] - z); dpw = self.sub.depth_of(w); surf = dpw is not None and dpw < 3.0
            dc = min((math.hypot(w["x"] - c["x"], w["z"] - c["z"]) for c in carriers), default=1e9)
            known = w["root"] in kn or dw < ASW_SONAR_M or (surf and min(dw, dc) < ASW_SEE_M)
            if not known: continue
            why = "near our carrier" if dc < ASW_GUARD_M else "near us" if dw < ASW_SELF_M else None
            if why and (best is None or dw < best[1]): best = (w, dw, why)
        return best
    def known_enemy_ships(self, t, now):
        kn = {v["root"] for v in self.veh.known_for(t, now)}
        return [v for v in self.team_ships(t, now, True) if v["root"] in kn]
    def spawn_pos(self, tpl_team, role_tpls):
        for s in self.nd.get("ships_on_map") or []:
            if s.get("mode") == "coop" and s.get("team") == tpl_team and s.get("tpl") in role_tpls and s.get("pos"): return (s["pos"][0], s["pos"][2])
        return None
    def clip(self, x, z): return (min(self.world - EDGE_M, max(EDGE_M, x)), min(self.world - EDGE_M, max(EDGE_M, z)))
    # ------------------------------------------------------------------ v59z84 coastal guns
    def shore_guns(self, t, now):
        """v59z84 (USER Iwo test s8t156: 'the ships could have went around the island to get out of range of the defgun on the mountain that
        routinely kills them'. FACTS [V s8t156 log]: bot46 sat in the Defgun at (641,1394) from 01:52:05; GUNNER target = the Enterprise
        01:52:12-01:59:02 (hp 600 -> 58.8 at its lowest; it held station at (362,990) all round), then the PrinceOW 02:00:34-02:03:58 (hp 500
        at 02:00:26 -> 109 at 02:03:30, ~13 hp per hit every ~6 s) while it sat inside (483-508, 838-901) 'hold for the landing craft (1
        loading)' / 'bombard BUNKERS at 453-505 m'. [V map data] that gun faces south (yaw -179), turns -90..90: both ships stood inside its arc
        with open water between; shell 125 m/s, barrel up to 30 deg = reach ~1900 m at the measured gravity, so no 'out of range' on this map -
        out of its ARC or behind the terrain is what exists (offline check with sea.bin heights: water north-west of Suribachi, z > 1410, is
        outside this gun's arc and hidden from the other four). NOW [D]: the coastal guns (gunuse 'coast' entries) that are not at a point we
        hold -> [dict(key, x, y, z, yaw, lo, hi, reach, w)], w = GUN_HOT_W when an enemy sits in it; cached 5 s per team"""
        gu = getattr(self.ctx, "gunuse", None)
        if not GUNSAFE_ON or gu is None or self.sea is None or not getattr(gu.gunner, "map", None): return []
        c_ = self.__dict__.setdefault("_sg", {}).get(t)
        if c_ and now - c_[0] < 5.0: return c_[1]
        cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}; out = []
        try: from .vehicles import rocket_g; g_ = rocket_g(self.ctx)
        except Exception: g_ = 9.81
        for gi, sp in enumerate(gu.gunner.map):
            try:
                inf = gu.info(gi, 3 - t)   # a destroyed gun stays in the list (it respawns; sim: the station flipped with every change of the gun set)
                if not inf or inf.get("kind") != "coast": continue
                gx, gy, gz = sp["pos"][0], sp["pos"][1], sp["pos"][2]
                ncp = min(cpd.items(), key=lambda nc: math.hypot(nc[1][0] - gx, nc[1][1] - gz)) if cpd else None
                if ncp is not None and own.get(ncp[0]) == t: continue   # a gun at a point we hold is ours to man
                W = self.veh.v.get(sp.get("veh")) if sp.get("veh") else None
                manned = bool(W and (any(self.crew.team(p) not in (t, None) for p in W.get("pcrew") or []) or any(c == "H" or self.crew.team(c) not in (t, None) for c in (W.get("crew") or []))))   # s8t347 (final review): an ENEMY human player in it mans it
                vel = float((gu.gunner.tpl.get((inf.get("pco") or (sp.get("byTeam") or {}).get(str(3 - t), {}).get("pco")) or "", {}) or {}).get("velocity") or 0.0)
                up = None
                if W is not None:
                    st0 = (self.crew.data(W).get("seats") or [{}])[0]; up = -float((st0.get("pitch") or {}).get("min") or 0.0)
                    vel = vel or max([float(w_.get("velocity") or 0.0) for w_ in st0.get("weapons") or []] or [0.0])
                reach = (vel * vel / g_ * math.sin(math.radians(2.0 * min(45.0, up)))) if (vel and up and up > 0 and g_ > 0) else 1e9
                from . import perception as _pm_; reach = _pm_.view_cap(reach)   # s8t364 FOGCAP (rules at perception.FOGCAP_ON): the gunners fire no farther than the map view distance now (Wake 953 -> 500 m)
                out.append(dict(key=(int(round(gx)), int(round(gz))), x=gx, y=max(gy, self.water - self.depth(gx, gz)) + GUN_MUZZLE_M, z=gz, yaw=inf["yaw"], lo=inf["lo"], hi=inf["hi"], reach=reach, w=GUN_HOT_W if manned else GUN_COLD_W, veh=sp.get("veh")))   # s8t368 shipcounter: + the gun's vehicle key (crew.turret targets it)
            except Exception as e:
                self.ctx.inc("ship_guns_exc")
                if self.ctx.rn("ship_guns_exc") <= 3: self.ctx.log(f"SHIPGUNS gun {gi} skipped: {e!r}")
        self._sg[t] = (now, out)
        sig = tuple(sorted((g["key"], g["w"]) for g in out))
        if self.__dict__.setdefault("_sg_log", {}).get(t) != sig and self.ctx.stats.get("ship_guns_log", 0) < 40:
            self._sg_log[t] = sig; self.ctx.inc("ship_guns_log")
            self.ctx.log(f"SHIPGUNS team {t}: {len(out)} hostile coastal guns " + ", ".join(f"({g['x']:.0f},{g['z']:.0f}) faces {g['yaw']:.0f} arc {g['lo']:.0f}..{g['hi']:.0f} reach {min(g['reach'], 9999):.0f} m{' MANNED' if g['w'] == GUN_HOT_W else ''}" for g in out))
        return out
    def gun_sees(self, g, x, z):
        """v59z84: can coastal gun g fire on a hull at sea point (x, z)? inside its yaw limits (+ GUN_ARC_PAD), within its reach, and no terrain
        (sea.bin heights, GUN_LOS_STEP_M samples, the first GUN_NEAR_SKIP_M at the gun skipped) above the straight line muzzle -> hull.
        Cached per gun and 16 m cell (static). A flat shell path is assumed [D]: a lobbed shell can clear a low rise."""
        k = (g["key"], int(x // GRID_M), int(z // GRID_M)); cc = self.__dict__.setdefault("_gx", {})
        if k in cc: return cc[k]
        dx, dz = x - g["x"], z - g["z"]; d = math.hypot(dx, dz); r = False
        if d <= g["reach"] and g["lo"] - GUN_ARC_PAD <= wrap(hd_of(dx, dz) - g["yaw"]) <= g["hi"] + GUN_ARC_PAD:
            n = max(2, int(d / GUN_LOS_STEP_M)); f = np.arange(1, n, dtype=np.float64) / n
            ii = np.clip(((g["x"] + dx * f) / self.cell).astype(np.int64), 0, self.side - 1); jj = np.clip(((g["z"] + dz * f) / self.cell).astype(np.int64), 0, self.side - 1)
            h = self.water - self.sea[jj, ii]; line = g["y"] + (self.water + GUN_SHIP_UP_M - g["y"]) * f
            r = not bool(np.any((h > line) & (f * d > GUN_NEAR_SKIP_M)))
        self.ctx.inc("ship_gun_los"); cc[k] = r; return r
    def gun_expo(self, guns, x, z, t0=None):
        """summed weight of the hostile coastal guns that can fire on (x, z); None = out of time (t0 = perf_counter at the start of the work)"""
        e = 0
        for g in guns:
            if t0 is not None and (g["key"], int(x // GRID_M), int(z // GRID_M)) not in self.__dict__.get("_gx", {}) and time.perf_counter() - t0 > GUN_FILL_S: return None
            if self.gun_sees(g, x, z): e += g["w"]
        return e
    def bombard(self, v, st, t, x, z, now):
        """-> (goal, heading or None, why) or None: stand off BOMBARD_M from the nearest control point the team does not hold (battleship rule,
        v59z109 also a destroyer without a carrier). v59z109 UNDER WAY: with no coastal gun to avoid, a ship that has reached the stand-off
        keeps sailing along it - the goal lies DRIFT_DEG further round the point (the course is then beam on to it); the direction turns when
        the ship made less than DRIFT_MIN_M in DRIFT_CHECK_S (land or shallows ahead - the drive never enters water too shallow) [D]"""
        cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}   # name -> (x, z, radius); owner name -> team
        cps = [(n, c) for n, c in cpd.items() if own.get(n) != t]
        if not cps: return None
        # s8t368 FSSTATION (rule at FSSTATION_ON): stand-off and gun-cover shift capped at the fire range; the point priced by sea route, kept while in range
        fsr_ = self.fs_range(v) if FSSTATION_ON else None; bm_, bfar_ = BOMBARD_M, BOMBARD_FAR_M
        if fsr_:
            bm_ = min(BOMBARD_M, max(0.6 * fsr_, fsr_ - FS_STN_PAD_M)); bfar_ = max(bm_, min(BOMBARD_FAR_M, fsr_))
            if bm_ < BOMBARD_M or bfar_ < BOMBARD_FAR_M: self.ctx.inc("ship_fs_rangecap_bombard")
            n, c = self.fs_bombard_cp(v, st, t, cps, bm_, fsr_, now)
        else: n, c = min(cps, key=lambda nc: math.hypot(nc[1][0] - x, nc[1][1] - z))
        dc = math.hypot(c[0] - x, c[1] - z) or 1.0
        g0_ = self.clip(c[0] + (x - c[0]) / dc * bm_, c[1] + (z - c[1]) / dc * bm_)
        gs_ = self.gun_station(v, st, t, (c[0], c[1]), bm_, bfar_, g0_, now, f"bombarding {n}") if GUNSAFE_ON else None
        if fsr_ and not st.get("gun_pend"):   # s8t368 FSSTATION (d): 2+ manned guns on even the least open spot in range = flanked
            # s8t368 review: gun_station gives None when no ring spot beats the stand-off g0_ (every spot as open) - the test then runs on g0_
            nh_ = self.fs_hot_cover(st, t, (gs_ or g0_)[0], (gs_ or g0_)[1], now)
            if nh_ >= 2 and gs_ is None: self.ctx.inc("ship_fs_flank_default")
            if nh_ >= 2:
                if (st.get("fs_ret") or (0, None))[1] != "flank": self.ctx.inc("ship_fs_flank")
                st["fs_ret"] = (now, "flank", "flanked", f"{nh_} manned coastal guns cover every spot within {bfar_:.0f} m of {n}")
                return self.fs_retreat_goal(v, st, t, now, "flanked", st["fs_ret"][3])
            fb_ = self.fs_flank_brg(v, st, t, now, fsr_) if FSFLANK_ON else None   # s8t368 part 2 FSFLANK (rule at FSFLANK_ON): fire from two sides
            if fb_ is not None:
                if (st.get("fs_ret") or (0, None))[1] != "flank": self.ctx.inc("ship_fs_flank"); self.ctx.inc("ship_fs_flankbrg")
                st["fs_ret"] = (now, "flank", "flanked", f"{fb_[0]} shooters {fb_[1]:.0f} deg apart ({fb_[2]})")
                return self.fs_retreat_goal(v, st, t, now, "flanked", st["fs_ret"][3])
        if gs_ is not None: return (gs_[0], gs_[1]), wrap(hd_of(c[0] - gs_[0], c[1] - gs_[1]) + 90.0), f"bombard {n} at {dc:.0f} m from water " + ("clear of" if gs_[2] == 0 else "least open to") + " the coastal guns"
        if not DRIFT_ON or st.get("gun_pend") or abs(dc - bm_) > DRIFT_BAND_M:
            st.pop("drift", None); return g0_, wrap(hd_of(c[0] - x, c[1] - z) + 90.0), f"bombard {n} at {dc:.0f} m"
        dr = st.get("drift")
        if dr is None: dr = st["drift"] = dict(s=1, t=now, x=x, z=z)
        if now - dr["t"] > DRIFT_CHECK_S:
            if math.hypot(x - dr["x"], z - dr["z"]) < DRIFT_MIN_M: dr["s"] = -dr["s"]; self.ctx.inc("ship_drift_turn")
            dr.update(t=now, x=x, z=z)
        a = math.atan2(x - c[0], z - c[1]) + dr["s"] * math.radians(DRIFT_DEG)
        self.ctx.inc("ship_drift")
        return self.clip(c[0] + math.sin(a) * bm_, c[1] + math.cos(a) * bm_), None, f"bombard {n} at {dc:.0f} m, under way along the stand-off"
    def gun_station(self, v, st, t, anchor, rmin, rmax, default, now, what, guns=None):
        """v59z84: where a ship does its job with the fewest coastal guns on it. default = the station the mission would take; no hostile gun can
        fire on it -> None (nothing changes). Else the candidates are the ship's own safe-water cells on rings rmin..rmax (GUN_RING_M apart,
        every GUN_BRG_DEG) around the anchor, at least STATION_CP_M from every point the enemy holds; the least exposed one, then the nearest
        to the ship, is kept while nothing is strictly better -> (x, z, exposure) [D]. The line-of-sight work is spread over calls
        (GUN_FILL_S each): None with st['gun_pend'] set until it is done. s8t361 guns = a subset of shore_guns (DSTATION: the manned ones), None = all."""
        guns = self.shore_guns(t, now) if guns is None else guns; st["gun_pend"] = False
        if not guns: st.pop("gstn", None); return None
        t0 = time.perf_counter(); e0 = self.gun_expo(guns, default[0], default[1], t0)
        if e0 is None: st["gun_pend"] = True; return None
        if e0 == 0: st.pop("gstn", None); return None
        g = self.safe_grid(self.need(v), self.pad_cells(v))
        if g is None: return None
        ok, c, n = g; cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}
        foe_cp = [(q[0], q[1]) for nm, q in cpd.items() if own.get(nm) not in (t, 0, None)]
        # stations of two own ships STATION_SEP_M apart (offline, Iwo: the carrier and the battleship both got the pocket north-west of Suribachi,
        # 60 m from each other; sim: the PrinceOW circled 'AVOID / CONTACT Enterprise' beside the carrier): the other ships' stations (their
        # positions when they have none) are kept clear in a first pass; the second pass, without that, only if the first finds nothing better
        oth = []
        for s2 in self.team_ships(t, now, False):
            if s2["root"] != v["root"]: oth.append((self.st.get(s2["root"]) or {}).get("gstn") or (s2["x"], s2["z"]))
        cur = st.get("gstn"); best = None
        if cur is not None and not (rmin - GUN_RING_M <= math.hypot(cur[0] - anchor[0], cur[1] - anchor[1]) <= rmax + GUN_RING_M): cur = None
        ec = self.gun_expo(guns, cur[0], cur[1], t0) if cur is not None else None
        if cur is not None and ec is None: st["gun_pend"] = True; return None
        if cur is not None and ec == 0: return cur[0], cur[1], 0
        lim_ = min(e0, ec) if cur is not None else e0
        for sep_ in (STATION_SEP_M, 0.0):
            r = rmin
            while r <= rmax + 1.0:
                for a in (range(0, 360, GUN_BRG_DEG) if r > 0 else (0,)):
                    px, pz = anchor[0] + r * math.sin(math.radians(a)), anchor[1] + r * math.cos(math.radians(a))
                    if not (EDGE_M <= px <= self.world - EDGE_M and EDGE_M <= pz <= self.world - EDGE_M): continue
                    i_, j_ = int(px / c), int(pz / c)
                    if not (0 <= i_ < n and 0 <= j_ < n and ok[j_, i_]): continue
                    if any(math.hypot(px - fx, pz - fz) < STATION_CP_M for fx, fz in foe_cp): continue
                    if sep_ and any(math.hypot(px - ox, pz - oz) < sep_ for ox, oz in oth): continue
                    e = self.gun_expo(guns, px, pz, t0)
                    if e is None: st["gun_pend"] = True; return None
                    key = (e, math.hypot(px - v["x"], pz - v["z"]))
                    if best is None or key < best[0]: best = (key, px, pz)
                r += GUN_RING_M
            if best is not None and best[0][0] < lim_: break
            if sep_: self.ctx.inc("ship_gun_nosep")
        if best is None or best[0][0] >= e0 or (cur is not None and best[0][0] >= ec):
            if cur is not None and ec < e0: return cur[0], cur[1], ec
            st.pop("gstn", None); self.ctx.inc("ship_gun_nobetter"); return None
        st["gstn"] = (round(best[1], 1), round(best[2], 1)); self.ctx.inc("ship_gun_station")
        self.ctx.log(f"SHIPGUNS {v['name']} team {t} {what}: its station ({default[0]:.0f},{default[1]:.0f}) is open to coastal guns (weight {e0}: " + ", ".join(f"({g_['x']:.0f},{g_['z']:.0f}){' manned' if g_['w'] == GUN_HOT_W else ''}" for g_ in guns if self.gun_sees(g_, default[0], default[1]))
                     + f") -> station ({best[1]:.0f},{best[2]:.0f}), weight {best[0][0]}, {best[0][1]:.0f} m from the ship, {math.hypot(best[1] - anchor[0], best[2] - anchor[1]):.0f} m from its anchor")
        return st["gstn"][0], st["gstn"][1], best[0][0]
    def under_fire(self, v, st, now):
        """v59z84: the ship lost health within SHIP_HIT_S (checked at every mission call)"""
        hp = v.get("hp"); h0 = st.get("hp_m")
        if hp is not None and h0 is not None and hp < h0 - 0.5: st["hit_t"] = now
        if hp is not None: st["hp_m"] = hp
        return now - st.get("hit_t", -1e9) < SHIP_HIT_S
    # ------------------------------------------------------------------ s8t361 DSTATION (facts / rules at DSTATION_ON, switch dstation)
    def dstation_base(self, v, t):
        """s8t361: ship v is a landing base of team t - soldier spawn points other than its driver's, or landing-craft spawners (naval.json), or an own
        landing craft hanging on it now"""
        sd_ = self.sd(v); shp_ = self.nd.get("ships") or {}
        if any("driver" not in (e.get("name") or "").lower() for e in sd_.get("spawnpoints") or []): return True
        for sp in sd_.get("spawners") or []:
            if any(CRAFT_VT.get((shp_.get(str(n_ or "").lower()) or {}).get("vtype")) == "lcvp" for n_ in (sp.get("tpls") or {}).values()): return True
        return any(CRAFT_VT.get(W.get("vtype")) == "lcvp" and self.veh.alive(W) and self.crew.own_team(W) in (t, None) and self.craft_ship(W) is v for W in list(self.veh.v.values()))
    def dstation_team(self, t):
        """s8t361: why team t lands from its ships -> 'started behind' (commander.started_behind: fewer points than the enemy at the first picture),
        'holds no point', or None"""
        cm = getattr(self.ctx, "cmd", None); sb_ = None
        if cm is not None and hasattr(cm, "started_behind"):
            try: sb_ = cm.started_behind(t)
            except Exception: sb_ = None
        if sb_: return "attacker - started behind"
        cpd = self.crew.cp_list() or {}; own = (self.crew.cps.owner if self.crew.cps is not None else {}) or {}
        if cpd and own and not any(own.get(n) == t for n in cpd): return "holds no point"
        return None
    def dstation_target(self, t, home):
        """s8t361 -> (point, why) the destroyer stations off: the commander's main effort, else the attack task of most squad members, else the point to
        take nearest its start station; (None, None) without one"""
        cpd = self.crew.cp_list() or {}; own = (self.crew.cps.owner if self.crew.cps is not None else {}) or {}
        cap = getattr(self.crew, "capturable", None); only_ = getattr(self.ctx, "cp_only", None) or {}
        def ok_(n): return n in cpd and own.get(n) != t and (cap is None or n in cap) and only_.get(n) in (None, 0, t)
        mn_ = (getattr(self.ctx, "cmd_main", None) or {}).get(t)
        if mn_ is not None and ok_(mn_): return mn_, "main effort"
        cm = getattr(self.ctx, "cmd", None); cnt = {}
        for s in (((getattr(cm, "sq", None) or {}).get(t) or {}).values() if cm is not None else ()):
            tk = s.get("task")
            if tk and tk[0] == "attack" and ok_(tk[1]): cnt[tk[1]] = cnt.get(tk[1], 0) + max(1, len(s.get("members") or []))
        if cnt: return max(sorted(cnt), key=lambda n: (cnt[n], -math.hypot(cpd[n][0] - home[0], cpd[n][1] - home[1]))), "squads' attack"
        pool = [n for n in cpd if ok_(n)]
        if pool: return min(pool, key=lambda n: math.hypot(cpd[n][0] - home[0], cpd[n][1] - home[1])), "nearest point to take"
        return None, None
    def dstation_fleet(self, t, now):
        """s8t361 review DSTATION (a) -> the name of an enemy surface ship / sub on this map, else None: map data (naval.json ships_on_map, any game mode -
        a player knows the map's fleets) or alive in the vehicle list with an enemy team (team_ships, subs)"""
        for s in self.nd.get("ships_on_map") or []:
            if s.get("team") not in (t, None, 0):
                if FLEETREAL_ON and not self.warship_tpl(s.get("tpl")): self.ctx.inc("ship_dstation_nofleet"); continue   # s8t457 FLEETREAL: a truck / raft / launch is no fleet
                return str(s.get("tpl") or "?")
        for w in self.team_ships(t, now, True): return str(w.get("name") or "?")
        if self.sub is not None:
            for w in list(self.veh.v.values()):
                if self.sub.is_sub(w) and self.veh.alive(w) and self.crew.own_team(w) not in (t, None, 0): return str(w.get("name") or "?")
        return None
    def warship_tpl(self, tpl):
        """s8t457 FLEETREAL: template name -> it is a warship (vehicle data vtype in SHIP_ROLE) or a submarine; unknown data = True (as before)"""
        d = (getattr(self.crew, "vdata", None) or {}).get((tpl or "").lower())
        if not d: return True
        return d.get("vtype") in SHIP_ROLE or d.get("vtype") == "VTSubmarine"
    def emplacements(self, t, now):
        """s8t457 SHIPEMPL (rules at SHIPEMPL_ON) -> [dict(key = vehicle key, W = its row, manned)] of the hostile gun emplacements alive now; kept EMPL_KEEP_S per team"""
        gu = getattr(self.ctx, "gunuse", None); c = self.__dict__.setdefault("_empl", {}); h = c.get(t)
        if h is not None and now - h[0] < EMPL_KEEP_S: return h[1]
        out = []
        if SHIPEMPL_ON and gu is not None and getattr(gu.gunner, "map", None):
            cpd = self.crew.cp_list() or {}; own = (self.crew.cps.owner if self.crew.cps is not None else {}) or {}; seen = set()
            for sp in gu.gunner.map:
                try:
                    k = sp.get("veh"); W = self.veh.v.get(k) if k else None
                    if W is None or k in seen or not self.veh.alive(W) or W.get("x") is None or self.is_ship(W): continue
                    tm = self.crew.own_team(W); crew = [q for q in (W.get("crew") or [])]; man = bool(W.get("pcrew")) or bool(crew)
                    if man and not (W.get("pcrew") and any(self.crew.team(p) not in (t, None) for p in W.get("pcrew") or [])) and not any(q == "H" or self.crew.team(q) not in (t, None) for q in crew):
                        continue   # our own men sit in it
                    if tm == t: continue
                    if not man:
                        ncp = min(cpd.items(), key=lambda nc: math.hypot(nc[1][0] - W["x"], nc[1][1] - W["z"])) if cpd else None
                        if ncp is None or own.get(ncp[0]) in (t, 0, None): continue   # an empty gun counts as the enemy's only at a point the enemy holds
                    seen.add(k); out.append(dict(key=k, W=W, manned=man))
                except Exception as e:
                    self.ctx.inc("ship_empl_exc")
                    if self.ctx.rn("ship_empl_exc") <= 3: self.ctx.log(f"SHIPEMPL emplacement skipped: {e!r}")
        c[t] = (now, out); sig = (len(out), sum(1 for e in out if e["manned"]))
        if out and self.__dict__.setdefault("_empl_log", {}).get(t) != sig and self.ctx.stats.get("ship_empl_log", 0) < 12:
            self._empl_log[t] = sig; self.ctx.inc("ship_empl_log")
            self.ctx.log(f"SHIPEMPL team {t}: {len(out)} hostile gun emplacements, {sig[1]} manned: " + ", ".join(f"{e['W'].get('name')} ({e['W']['x']:.0f},{e['W']['z']:.0f}){' MANNED' if e['manned'] else ''}" for e in out[:14]))
        return out
    def dstation_home(self, v, t, now):
        """s8t361 review DSTATION (b) -> destroyer v's start station this round (x, z), or None (under way with no map spawn near: not known yet).
        Kept per round (ctx.rbase - roundsum puts a new dict there at each round start); the entries of ships gone / dead are dropped (a reused address
        starts afresh); the map's spawn of its template for team t (ships_on_map, any mode) within DSTATION_HOME_M, else its position at rest"""
        hm = self.__dict__.setdefault("_dhome", {}); rd_ = self.ctx.__dict__.get("rbase")
        for r_ in [r_ for r_ in hm if r_ != v["root"] and not (self.veh.v.get(r_) is not None and self.veh.alive(self.veh.v[r_]))]:
            hm.pop(r_, None); (self.__dict__.get("_dstn") or {}).pop(r_, None); self.ctx.inc("ship_dstation_home_drop")
        h = hm.get(v["root"])
        if h is not None and h[2] is rd_: return (h[0], h[1])
        tpl = (v.get("name") or "").lower(); best = None
        for s in self.nd.get("ships_on_map") or []:
            p = s.get("pos")
            if p and len(p) >= 3 and str(s.get("tpl") or "").lower() == tpl and s.get("team") in (t, None):
                d = math.hypot(p[0] - v["x"], p[2] - v["z"])
                if d < DSTATION_HOME_M and (best is None or d < best[0]): best = (d, (float(p[0]), float(p[2])))
        if best is not None: home = best[1]; self.ctx.inc("ship_dstation_home_map")
        elif (v.get("speed") or 0.0) < DSTATION_REST_V: home = (v["x"], v["z"]); self.ctx.inc("ship_dstation_home_rest")
        else: self.ctx.inc("ship_dstation_home_wait"); return None
        if h is not None: (self.__dict__.get("_dstn") or {}).pop(v["root"], None); self.ctx.inc("ship_dstation_home_round")
        hm[v["root"]] = (home[0], home[1], rd_); return home
    def dstation_comp(self, v):
        """s8t361 review DSTATION (c) -> (ok, cell, n, labels, label of the ship's water): the ship's own safe-water area (safe_grid cells joined 8-way -
        route()'s moves; scipy csgraph connected_components (loaded with the deck Dijkstra; scipy.ndimage would cost a ~0.2 s import in a tick), else a
        Python flood, once per grid); label 0 = not safe water / unknown; None without a sea grid"""
        need, pad = self.need(v), self.pad_cells(v); g = self.safe_grid(need, pad)
        if g is None: return None
        ok, c, n = g; k = (int(math.ceil(need)), pad); cc = self.__dict__.setdefault("_dcomp", {}); lab = cc.get(k)
        if lab is None:
            try:
                if _csr is None: raise ImportError("no scipy")
                from scipy.sparse.csgraph import connected_components as _ccs
                idx = np.arange(n * n).reshape(n, n); src, dst = [], []
                for dj, di in ((0, 1), (1, 0), (1, 1), (1, -1)):
                    i0, i1 = max(0, -di), n - max(0, di)
                    m_ = ok[0:n - dj, i0:i1] & ok[dj:n, i0 + di:i1 + di]
                    src.append(idx[0:n - dj, i0:i1][m_]); dst.append(idx[dj:n, i0 + di:i1 + di][m_])
                src = np.concatenate(src); dst = np.concatenate(dst)
                lab = (_ccs(_csr((np.ones(len(src), dtype=np.int8), (src, dst)), shape=(n * n, n * n)), directed=False)[1].reshape(n, n) + 1).astype(np.int32)
                lab[~ok] = 0
            except Exception:
                okl = ok.tolist(); ll = [[0] * n for _ in range(n)]; m = 0
                for j0 in range(n):
                    for i0 in range(n):
                        if not okl[j0][i0] or ll[j0][i0]: continue
                        m += 1; ll[j0][i0] = m; q = [(j0, i0)]
                        while q:
                            j, i = q.pop()
                            for a in (j - 1, j, j + 1):
                                for b_ in (i - 1, i, i + 1):
                                    if 0 <= a < n and 0 <= b_ < n and okl[a][b_] and not ll[a][b_]: ll[a][b_] = m; q.append((a, b_))
                lab = np.array(ll, dtype=np.int32)
            cc[k] = lab
        i0, j0 = int(v["x"] / c), int(v["z"] / c)
        if not (0 <= i0 < n and 0 <= j0 < n and ok[j0, i0]):
            sp_ = self.safe_point(v, v["x"], v["z"])
            if sp_ is None: return ok, c, n, lab, 0
            i0, j0 = int(sp_[0] / c), int(sp_[1] / c)
        return ok, c, n, lab, int(lab[j0, i0])
    def dstation_wline(self, ax, az, bx, bz):
        """s8t361 review DSTATION (c): True when the straight line a -> b (b a shore cell) crosses no land - sea.bin depth > 0 at every cell along it,
        b's own cell left out (a boat runs straight in from a)"""
        if self.sea is None: return True
        n = max(2, int(math.hypot(bx - ax, bz - az) / self.cell)); f = np.arange(0, n, dtype=np.float64) / n
        ii = np.clip(((ax + (bx - ax) * f) / self.cell).astype(np.int64), 0, self.side - 1); jj = np.clip(((az + (bz - az) * f) / self.cell).astype(np.int64), 0, self.side - 1)
        return bool(np.all(self.sea[jj, ii] > 0.0))
    def dstation_ring(self, v, beach, home, cg):
        """s8t361 review DSTATION (c) -> the landing station for beach: 'home' when the start station lies within DSTATION_MAX_M of it with open water
        between, else the point of the ship's own safe water on the rings DSTATION_MIN_M .. DSTATION_MAX_M (DSTATION_RING_M apart, every GUN_BRG_DEG)
        round it with open water to it, nearest the start station; None when there is none"""
        ok, c, n, lab, l0 = cg
        if math.hypot(home[0] - beach[0], home[1] - beach[1]) <= DSTATION_MAX_M and self.dstation_wline(home[0], home[1], beach[0], beach[1]): return "home"
        best = None; r = DSTATION_MIN_M
        while r <= DSTATION_MAX_M + 1.0:
            for a in range(0, 360, GUN_BRG_DEG):
                px, pz = beach[0] + r * math.sin(math.radians(a)), beach[1] + r * math.cos(math.radians(a))
                if not (EDGE_M <= px <= self.world - EDGE_M and EDGE_M <= pz <= self.world - EDGE_M): continue
                i_, j_ = int(px / c), int(pz / c)
                if not (0 <= i_ < n and 0 <= j_ < n and ok[j_, i_]) or (l0 and int(lab[j_, i_]) != l0): continue
                dh = math.hypot(px - home[0], pz - home[1])
                if (best is None or dh < best[0]) and self.dstation_wline(px, pz, beach[0], beach[1]): best = (dh, (round(px, 1), round(pz, 1)))
            r += DSTATION_RING_M
        return best[1] if best is not None else None
    def dstation_beach(self, v, t, home, now):
        """s8t361 -> (point, why, beach (x, z), station) for destroyer v: the target point kept DSTATION_KEEP_S while not ours; the beach = the shore cell
        (ferry.shore) nearest it + DSTATION_BOAT_W x its distance from the start station, else the point itself; (None, None, None, None).
        s8t361 review (c): the cheapest of DSTATION_BEACH_N shore cells (DSTATION_BEACH_SEP_M apart) that has a station (dstation_ring: 'home' / (x, z));
        station None = none of them has one (the first one is named)"""
        cpd = self.crew.cp_list() or {}; own = (self.crew.cps.owner if self.crew.cps is not None else {}) or {}
        mem = self.__dict__.setdefault("_dstn", {}); m_ = mem.get(v["root"])
        if m_ is not None and m_[0] in cpd and own.get(m_[0]) != t and now - m_[1] < DSTATION_KEEP_S: cp, why_ = m_[0], m_[2]
        else:
            cp, why_ = self.dstation_target(t, home)
            if cp is None: return None, None, None, None
            mem[v["root"]] = (cp, now, why_)
        c = cpd[cp]; bc = self.__dict__.setdefault("_dbeach", {}); k = (cp, int(home[0] // 50.0), int(home[1] // 50.0))
        if k not in bc:
            if len(bc) > 200: bc.clear()
            b_ = (float(c[0]), float(c[1])); stn_ = None; sh = getattr(self.ferry, "shore", None) if self.ferry is not None else None
            if sh is not None and len(sh):
                d_ = np.hypot(sh[:, 0] - c[0], sh[:, 1] - c[1]) + DSTATION_BOAT_W * np.hypot(sh[:, 0] - home[0], sh[:, 1] - home[1])
                order = np.argsort(d_, kind="stable"); b_ = (float(sh[order[0], 0]), float(sh[order[0], 1]))
                cg = self.dstation_comp(v); tried = []
                for j_ in (order[:DSTATION_BEACH_SCAN] if cg is not None else ()):
                    q = (float(sh[j_, 0]), float(sh[j_, 1]))
                    if any(math.hypot(q[0] - p_[0], q[1] - p_[1]) < DSTATION_BEACH_SEP_M for p_ in tried): continue
                    tried.append(q); s_ = self.dstation_ring(v, q, home, cg)
                    if s_ is not None:
                        b_, stn_ = q, s_
                        if len(tried) > 1: self.ctx.inc("ship_dstation_beach_alt")
                        break
                    if len(tried) >= DSTATION_BEACH_N: break
                self.ctx.inc("ship_dstation_beach_pick" if stn_ is not None else "ship_dstation_beach_none")
            bc[k] = (b_, stn_)
        return cp, why_, bc[k][0], bc[k][1]
    def dstation_clear(self, v, st, t, beach, hot, allg, home, db, now):
        """s8t361 review DSTATION (d) -> (x, z, weight of all coastal guns there): the spot no gun of hot can fire on nearest the beach - rings from
        DSTATION_MIN_M (GUN_RING_M apart, every GUN_BRG_DEG) out to the reach of hot + DSTATION_WIDE_PAD_M (DSTATION_WIDE_MAX_M at most) on the ship's own
        safe water, at least STATION_CP_M from points the enemy holds; the start station when it is clear and nearer the beach than the ring; least weight
        of allg, then nearest the ship; the spot kept while it stays clear; None = none. st['gun_pend'] while the line-of-sight work is not done"""
        t0 = time.perf_counter(); bk = (int(beach[0]), int(beach[1])); cur = st.get("dclr")
        if cur is not None and cur[3] == bk:
            e = self.gun_expo(hot, cur[0], cur[1], t0)
            if e is None: st["gun_pend"] = True; return None
            if e == 0: self.ctx.inc("ship_dstation_clear_keep"); return cur[0], cur[1], cur[2]
        st.pop("dclr", None)
        cg = self.dstation_comp(v)
        if cg is None: return None
        ok, c, n, lab, l0 = cg
        cpd = self.crew.cp_list() or {}; own = (self.crew.cps.owner if self.crew.cps is not None else {}) or {}
        foe_cp = [(q[0], q[1]) for nm, q in cpd.items() if own.get(nm) not in (t, 0, None)]
        eh = self.gun_expo(hot, home[0], home[1], t0)
        if eh is None: st["gun_pend"] = True; return None
        hok_ = eh == 0 and self.dstation_wline(home[0], home[1], beach[0], beach[1])   # a clear start station with open water to the beach
        rmax = st["dclr_rmax"] = min(DSTATION_WIDE_MAX_M, max([DSTATION_MAX_M] + [min(float(g["reach"]), 1e6) + DSTATION_WIDE_PAD_M for g in hot]))
        best = None; r = DSTATION_MIN_M
        while r <= rmax + 1.0:
            if hok_ and db < r:   # the clear start station lies nearer the beach than this ring
                et = self.gun_expo(allg, home[0], home[1], t0)
                if et is None: st["gun_pend"] = True; return None
                best = ((et, 0.0), home[0], home[1]); self.ctx.inc("ship_dstation_clear_home"); break
            for a in range(0, 360, GUN_BRG_DEG):
                px, pz = beach[0] + r * math.sin(math.radians(a)), beach[1] + r * math.cos(math.radians(a))
                if not (EDGE_M <= px <= self.world - EDGE_M and EDGE_M <= pz <= self.world - EDGE_M): continue
                i_, j_ = int(px / c), int(pz / c)
                if not (0 <= i_ < n and 0 <= j_ < n and ok[j_, i_]) or (l0 and int(lab[j_, i_]) != l0): continue
                if any(math.hypot(px - fx, pz - fz) < STATION_CP_M for fx, fz in foe_cp): continue
                e = self.gun_expo(hot, px, pz, t0)
                if e is None: st["gun_pend"] = True; return None
                if e: continue
                et = self.gun_expo(allg, px, pz, t0)
                if et is None: st["gun_pend"] = True; return None
                key = (et, math.hypot(px - v["x"], pz - v["z"]))
                if best is None or key < best[0]: best = (key, px, pz)
            if best is not None: break
            r += GUN_RING_M
        if best is None: self.ctx.inc("ship_dstation_clear_none"); return None
        st["dclr"] = (round(best[1], 1), round(best[2], 1), best[0][0], bk); self.ctx.inc("ship_dstation_clear_new")
        return st["dclr"][0], st["dclr"][1], st["dclr"][2]
    def dstation_note(self, v, st, t, why):
        """s8t361 review DSTATION: one SHIPSTATION line when the landing station gives way to the old screen (per ship and reason, DSTATION_LOG_N a round)"""
        if st.get("ds_fb") == why: return
        st["ds_fb"] = why; self.ctx.inc("ship_dstation_fblog")
        if self.ctx.rn("ship_dstation_fblog") <= DSTATION_LOG_N: self.ctx.log(f"SHIPSTATION {v.get('name')} team {t}: landing station: {why} -> screen (the old rules)")
    def dstation(self, v, st, t, foes, now):
        """s8t361 DSTATION -> (goal, None, why) for a landing-base destroyer of a landing team with no enemy ship / sub known, else None (the old
        screen / engage rules). s8t361 review: none with an enemy fleet on the map, the ring station of a beach it can reach, no exposed station"""
        if foes: self.ctx.inc("ship_dstation_foe"); return None
        if self.sub is not None:
            for w in self.veh.known_for(t, now):
                if self.sub.is_sub(w) and self.crew.own_team(w) not in (t, None, 0): self.ctx.inc("ship_dstation_sub"); return None
        fl_ = self.dstation_fleet(t, now)
        if fl_ is not None: self.ctx.inc("ship_dstation_fleet"); self.dstation_note(v, st, t, f"enemy fleet on the map ({fl_})"); return None
        if not self.dstation_base(v, t): self.ctx.inc("ship_dstation_nobase"); return None
        wt_ = self.dstation_team(t)
        if wt_ is None: self.ctx.inc("ship_dstation_noteam"); return None
        home = self.dstation_home(v, t, now)
        if home is None: home = (v["x"], v["z"])   # under way with no map spawn near: its position now (not kept)
        st["gun_pend"] = False   # (as gun_station: set again below while the coastal-gun line-of-sight work is not done)
        if FSSTATION_ON:   # s8t368 FSSTATION (rule at FSSTATION_ON): the fire-support station; False = no fire range known -> the landing station below
            fs_ = self.fs_dstation(v, st, t, home, now, f" ({wt_}, no enemy ship / sub known)")
            if fs_ is not False: return fs_
        cp, wcp_, beach, stn = self.dstation_beach(v, t, home, now)
        tail_ = f" ({wt_}, no enemy ship / sub known)"
        if beach is None:
            st.pop("ds_fb", None); self.ctx.inc("ship_dstation_home"); return (round(home[0], 1), round(home[1], 1)), None, "landing station: keeps its start station (no point to take)" + tail_
        db = math.hypot(home[0] - beach[0], home[1] - beach[1])
        if stn == "home": goal, close_ = home, False; what_ = f"keeps its start station {db:.0f} m off the {cp} beach ({wcp_})"
        elif stn is not None:
            goal, close_ = stn, True
            what_ = f"closes to {math.hypot(stn[0] - beach[0], stn[1] - beach[1]):.0f} m off the {cp} beach ({beach[0]:.0f},{beach[1]:.0f}) ({wcp_}, start station {db:.0f} m off)"
        else:
            goal, close_ = home, False; what_ = f"keeps its start station: no open water {DSTATION_MIN_M:.0f}-{DSTATION_MAX_M:.0f} m off a {cp} beach ({wcp_})"; self.ctx.inc("ship_dstation_nostation")
        allg = self.shore_guns(t, now) if GUNSAFE_ON else []
        if allg:
            dg_ = st.setdefault("dgun", {})
            for g in allg:
                if g.get("w") == GUN_HOT_W: dg_[g["key"]] = now
            uf_ = now - st.get("hit_t", -1e9) < SHIP_HIT_S   # (mission: under_fire just ran)
            hot_ = list(allg) if uf_ else [g for g in allg if now - dg_.get(g["key"], -1e9) < DSTATION_GUN_KEEP_S]
            if hot_:
                e0 = self.gun_expo(hot_, goal[0], goal[1], time.perf_counter())
                cs_ = None
                if e0 is not None and e0 > 0: cs_ = self.dstation_clear(v, st, t, beach, hot_, allg, home, db, now)
                else: st.pop("dclr", None)
                if e0 is None or st.get("gun_pend"):   # the line-of-sight work goes on next call (drive: mission again in 1 s) - the last goal meanwhile
                    st["gun_pend"] = True; self.ctx.inc("ship_dstation_gunpend")
                    g_ = st.get("goal_m") or (v["x"], v["z"])
                    return (round(g_[0], 1), round(g_[1], 1)), None, "landing station: checks the coastal guns" + tail_
                if e0 > 0:
                    if cs_ is None:
                        self.ctx.inc("ship_dstation_gunscreen")
                        self.dstation_note(v, st, t, f"{'under fire - the coastal guns' if uf_ else 'manned coastal guns'} cover the {cp} beach station and every spot {DSTATION_MIN_M:.0f}-{st.get('dclr_rmax', DSTATION_MAX_M):.0f} m off it")
                        return None
                    hm_ = math.hypot(cs_[0] - home[0], cs_[1] - home[1]) < 1.0; goal = (cs_[0], cs_[1]); close_ = not hm_; self.ctx.inc("ship_dstation_gunclear")
                    what_ = (f"{'keeps its start station, ' if hm_ else ''}clear of the {'coastal guns (under fire)' if uf_ else 'manned coastal guns'} {math.hypot(cs_[0] - beach[0], cs_[1] - beach[1]):.0f} m off "
                             f"the {cp} beach ({beach[0]:.0f},{beach[1]:.0f}) ({wcp_}, weight {cs_[2]} of all coastal guns there)")
        st.pop("ds_fb", None)
        self.ctx.inc("ship_dstation_close" if close_ else "ship_dstation_keep")
        return (round(goal[0], 1), round(goal[1], 1)), None, "landing station: " + what_ + tail_
    # ------------------------------------------------------------------ s8t368 FSSTATION (facts / rules at FSSTATION_ON, switch fsstation)
    def fs_note(self, v, now):
        """s8t368 FSSTATION (a): crew.turret calls this when the ship's gun picks a ground target - the station is kept FS_KEEP_S"""
        if not FSSTATION_ON: return
        st = self.st.get(v.get("root"))
        if st is not None: st["fs_t"] = now
    def fs_range(self, v):
        """s8t368 FSSTATION -> fire range R = FS_RANGE_F x min(map view distance (perception.VIEW_M from MAPVIEW: the game draws nothing beyond it),
        main gun reach (seat 0 cannon: velocity, up limit, gravity - the shore_guns formula; cached per template)); None when neither is known"""
        from . import perception as _pm_
        c_ = self.__dict__.setdefault("_fsr", {}); k_ = (v.get("name") or "").lower()
        if k_ not in c_:
            rch = None
            try:
                st0 = (self.crew.data(v).get("seats") or [{}])[0]; pl_ = st0.get("pitch") or {}
                up = 45.0 if (not pl_.get("min") and not pl_.get("max")) else -float(pl_.get("min") or 0.0)   # (crew.turret: no pitch data = no limit)
                ws_ = [w_ for w_ in st0.get("weapons") or [] if w_.get("fire_slot") == 8] or list(st0.get("weapons") or [])
                w_ = max(ws_, key=lambda q: float(q.get("velocity") or 0.0)) if ws_ else {}
                vel = float(w_.get("velocity") or 0.0); gm = w_.get("gravity_mod"); gm = 1.0 if gm is None else float(gm)
                from .vehicles import rocket_g; g_ = rocket_g(self.ctx) * gm
                if vel > 0 and up > 0 and g_ > 0: rch = vel * vel / g_ * math.sin(math.radians(2.0 * min(45.0, up)))
            except Exception: rch = None; self.ctx.inc("ship_fs_reach_exc")
            c_[k_] = rch
        lim_ = [q for q in (_pm_.VIEW_M, c_[k_]) if q]
        return FS_RANGE_F * min(lim_) if lim_ else None
    def fs_range_empl(self, v):
        """s8t457 EMPLRANGE -> the fire range for gun emplacements (FS_RANGE_F x min(EMPL_FIRE_M, the main gun's reach)), None when switched off / unknown"""
        if not (SHIPEMPL_ON and EMPLRANGE_ON): return None
        self.fs_range(v); r = (self.__dict__.get("_fsr") or {}).get((v.get("name") or "").lower())
        return FS_RANGE_F * min(EMPL_FIRE_M, r) if r else FS_RANGE_F * EMPL_FIRE_M
    def fs_targets(self, v, st, t, now, R):
        """s8t368 FSSTATION (a) -> (what, distance, (x, z) or None) of the nearest reason to keep station: its gun had a ground target within FS_KEEP_S
        (position = the nearest enemy-held point within R, if any), else the nearest enemy-held point / enemy soldier the team knows (perception memory,
        FS_KEEP_S) / known crewed enemy vehicle (no plane, no ship) within R of the ship; None"""
        x, z = v["x"], v["z"]; best = None
        cpd = self.crew.cp_list() or {}; own = (self.crew.cps.owner if self.crew.cps is not None else {}) or {}
        for nm, q in cpd.items():
            if own.get(nm) in (t, 0, None): continue
            d = math.hypot(q[0] - x, q[1] - z)
            if d <= R and (best is None or d < best[1]): best = (f"enemy point {nm}", d, (q[0], q[1]))
        if now - st.get("fs_t", -1e9) < FS_KEEP_S: return ("ground target of its gun", 0.0, best[2] if best is not None else None)
        pc = getattr(self.crew, "perc", None)
        for e, m in (((getattr(pc, "mem", None) or {}).get(t) or {}).items() if pc is not None else ()):
            if isinstance(e, tuple) or now - m[3] > FS_KEEP_S: continue
            d = math.hypot(m[0] - x, m[2] - z)
            if d <= R and (best is None or d < best[1]): best = ("enemy soldier", d, (m[0], m[2]))
        for w in self.veh.known_for(t, now):
            if CRAFT_VT.get(w.get("vtype")) == "plane" or self.is_ship(w) or not (w.get("crew") or w.get("pcrew")) or self.crew.own_team(w) in (t, None, 0): continue
            d = math.hypot(w["x"] - x, w["z"] - z)
            if d <= R and (best is None or d < best[1]): best = (f"enemy {w.get('name')}", d, (w["x"], w["z"]))
        if SHIPEMPL_ON:   # s8t457 SHIPEMPL: a manned gun emplacement in range (EMPLRANGE: its own range)
            Re_ = max(R, self.fs_range_empl(v) or 0.0)
            for e in self.emplacements(t, now):
                if not e["manned"]: continue
                d = math.hypot(e["W"]["x"] - x, e["W"]["z"] - z)
                if d <= Re_ and (best is None or d < best[1]): best = (f"enemy gun {e['W'].get('name')}", d, (e["W"]["x"], e["W"]["z"])); self.ctx.inc("ship_fs_empl")
        return best
    def fs_hot(self, st, t, now):
        """s8t368 FSSTATION (c) -> (all hostile coastal guns, those manned now or within DSTATION_GUN_KEEP_S) - the dstation memory st['dgun']"""
        allg = self.shore_guns(t, now) if GUNSAFE_ON else []
        dg_ = st.setdefault("dgun", {})
        for g in allg:
            if g.get("w") == GUN_HOT_W: dg_[g["key"]] = now
        return allg, [g for g in allg if now - dg_.get(g["key"], -1e9) < DSTATION_GUN_KEEP_S]
    def fs_hot_cover(self, st, t, x, z, now):
        """s8t368 FSSTATION (d): how many manned (or recently manned) hostile coastal guns can fire on (x, z)"""
        return sum(1 for g in self.fs_hot(st, t, now)[1] if self.gun_sees(g, x, z))
    def fs_seadist(self, v, now):
        """s8t368 FSSTATION (b) -> (dist (n x n, metres along the ship's safe grid, 8-way - route()'s moves; inf = no sea route), cell, n) from the ship's
        cell, or None; scipy Dijkstra (graph per grid), else a Python heap Dijkstra; kept FS_DIST_KEEP_S per ship and start cell"""
        g = self.safe_grid(self.need(v), self.pad_cells(v))
        if g is None: return None
        ok, c, n = g; i0, j0 = int(v["x"] / c), int(v["z"] / c)
        if not (0 <= i0 < n and 0 <= j0 < n and ok[j0, i0]):
            sp_ = self.safe_point(v, v["x"], v["z"])
            if sp_ is None: return None
            i0, j0 = int(sp_[0] / c), int(sp_[1] / c)
        cc = self.__dict__.setdefault("_fsd", {}); e = cc.get(v["root"])
        if e is not None and e[0] is ok and e[1] == (i0, j0) and now - e[2] < FS_DIST_KEEP_S: return e[3], c, n
        dist = None
        if _csr is not None and _dijkstra is not None:
            try:
                gg = self.__dict__.get("_fsg")
                if gg is None or gg[0] is not ok:
                    idx = np.arange(n * n).reshape(n, n); src, dst, wt = [], [], []
                    for dj, di in ((0, 1), (1, 0), (1, 1), (1, -1)):
                        i_0, i_1 = max(0, -di), n - max(0, di)
                        m_ = ok[0:n - dj, i_0:i_1] & ok[dj:n, i_0 + di:i_1 + di]
                        s_ = idx[0:n - dj, i_0:i_1][m_]; src.append(s_); dst.append(idx[dj:n, i_0 + di:i_1 + di][m_]); wt.append(np.full(len(s_), c * (1.4142 if (di and dj) else 1.0)))
                    gg = self._fsg = (ok, _csr((np.concatenate(wt), (np.concatenate(src), np.concatenate(dst))), shape=(n * n, n * n)))
                dist = np.asarray(_dijkstra(gg[1], directed=False, indices=j0 * n + i0)).reshape(n, n)
            except Exception: dist = None; self.ctx.inc("ship_fs_dist_exc")
        if dist is None:
            okl = ok.tolist(); dist = np.full((n, n), np.inf); dl = {(i0, j0): 0.0}; op = [(0.0, i0, j0)]
            while op:
                d0, i, j = heapq.heappop(op)
                if d0 > dl.get((i, j), 1e18): continue
                for di in (-1, 0, 1):
                    for dj in (-1, 0, 1):
                        a, b_ = i + di, j + dj
                        if (di or dj) and 0 <= a < n and 0 <= b_ < n and okl[b_][a]:
                            d1 = d0 + c * (1.4142 if (di and dj) else 1.0)
                            if d1 < dl.get((a, b_), 1e18): dl[(a, b_)] = d1; heapq.heappush(op, (d1, a, b_))
            for (a, b_), d1 in dl.items(): dist[b_, a] = d1
        cc[v["root"]] = (ok, (i0, j0), now, dist); self.ctx.inc("ship_fs_dist")
        return dist, c, n
    def fs_route_expo(self, v, gx, gz, hot):
        """s8t368 FSSTATION (b) -> the highest weight of the guns in hot that can fire on a point of the planned sea route (route()) to (gx, gz),
        sampled every FS_ROUTE_STEP_M; 0 without guns / route"""
        if not hot: return 0
        px, pz = v["x"], v["z"]; e = 0
        for qx, qz in (self.route(v, gx, gz) or []):
            k = max(1, int(math.hypot(qx - px, qz - pz) / FS_ROUTE_STEP_M))
            for s_ in range(1, k + 1): e = max(e, self.gun_expo(hot, px + (qx - px) * s_ / k, pz + (qz - pz) * s_ / k) or 0)
            px, pz = qx, qz
        return e
    def fs_station(self, v, st, t, home, R, hot, now):
        """s8t368 FSSTATION (b) -> dict(cp, x, z, rl (sea-route m), why, rx (manned-gun weight on the route)) or None: for each point to take, the spot of
        the ship's own water on rings min(DSTATION_MIN_M, 0.6 R) .. R - FS_STN_PAD_M round it nearest by sea route; dstation_target's pick (main effort /
        squads' attack / nearest) when its route <= FS_ROUTE_MAX_M or <= FS_ROUTE_F x the straight line, else the acceptable one nearest by route (none
        acceptable: the nearest by route); of the first FS_ROUTE_CHECK_N the first whose route crosses no manned gun's field (else the least exposed).
        Kept DSTATION_KEEP_S while its point is not ours"""
        cpd = self.crew.cp_list() or {}; own = (self.crew.cps.owner if self.crew.cps is not None else {}) or {}
        cap = getattr(self.crew, "capturable", None); only_ = getattr(self.ctx, "cp_only", None) or {}
        pool = [nm for nm in cpd if own.get(nm) != t and (cap is None or nm in cap) and only_.get(nm) in (None, 0, t)]
        if not pool: return None
        m_ = st.get("fs_stn")
        if FSCOMMIT_ON:   # s8t369 FSCOMMIT (rule at FSCOMMIT_ON): kept until reached + dwell / stalled / its point gone
            st.pop("fs_cwhy", None)
            if m_ is not None and self.fs_commit_keep(v, st, t, m_, pool, now): return m_
        elif m_ is not None and m_["cp"] in pool and now - m_["t"] < DSTATION_KEEP_S: return m_
        sd = self.fs_seadist(v, now); cg = self.dstation_comp(v)
        if sd is None or cg is None: return None
        dist, c, n = sd; ok, _c2, _n2, lab, l0 = cg
        prio, pwhy = self.dstation_target(t, home)
        rmax = max(DSTATION_RING_M, R - FS_STN_PAD_M); rmin = min(DSTATION_MIN_M, 0.6 * R, rmax); cands = []
        em_ = SHIP_EDGE_M if SHIPEDGE_ON else EDGE_M   # s8t369 SHIPEDGE: stations this far inside the map
        el_ = [(e["W"]["x"], e["W"]["z"], 2 if e["manned"] else 1) for e in self.emplacements(t, now)] if SHIPEMPL_ON else []   # s8t457 SHIPEMPL: a spot with gun emplacements in its fire range is worth FS_EMPL_M of sea route each (a manned one twice)
        Re_ = max(R, self.fs_range_empl(v) or 0.0) if el_ else R; rmax2 = max(rmax, Re_ - FS_STN_PAD_M) if el_ else rmax   # s8t457 EMPLRANGE
        for cp in pool:
            q = cpd[cp]; best = None; r = rmin; bk_ = 0.0
            while r <= rmax2 + 1.0:
                for a in range(0, 360, GUN_BRG_DEG):
                    px, pz = q[0] + r * math.sin(math.radians(a)), q[1] + r * math.cos(math.radians(a))
                    if not (em_ <= px <= self.world - em_ and em_ <= pz <= self.world - em_): continue
                    i_, j_ = int(px / c), int(pz / c)
                    if not (0 <= i_ < n and 0 <= j_ < n and ok[j_, i_]) or (l0 and int(lab[j_, i_]) != l0): continue
                    dd = float(dist[j_, i_])
                    if math.isfinite(dd):
                        ne_ = sum(w_ for ex_, ez_, w_ in el_ if (ex_ - px) ** 2 + (ez_ - pz) ** 2 <= Re_ * Re_) if el_ else 0
                        if r > rmax + 1.0 and not ne_: continue   # s8t457 EMPLRANGE: beyond the point's range only for emplacements
                        k_ = dd - FS_EMPL_M * min(FS_EMPL_N, ne_) if el_ else dd
                        if best is None or k_ < bk_: best = (dd, px, pz); bk_ = k_
                r += DSTATION_RING_M
            if best is not None:
                if el_ and bk_ < best[0] - 1.0: self.ctx.inc("ship_fs_empl_spot")
                sl = math.hypot(best[1] - v["x"], best[2] - v["z"])
                cands.append(dict(cp=cp, x=round(best[1], 1), z=round(best[2], 1), rl=best[0], acc=best[0] <= FS_ROUTE_MAX_M or best[0] <= FS_ROUTE_F * max(sl, 1.0),
                                  why=pwhy if cp == prio else "nearest by sea route", rx=0))
                if FSCOMMIT_ON:   # s8t369 FSCOMMIT: no acceptable station beyond FS_ROUTE_CAP_M by sea; targets in range of the spot rank first
                    if cands[-1]["acc"] and best[0] > FS_ROUTE_CAP_M: cands[-1]["acc"] = False; self.ctx.inc("ship_fs_commit_cap")
                    cands[-1]["tg"] = self.fs_targets({"x": best[1], "z": best[2]}, {}, t, now, R) is not None
        if not cands: self.ctx.inc("ship_fs_nocand"); return None
        if prio is not None and not any(q["cp"] == prio and q["acc"] for q in cands): self.ctx.inc("ship_fs_route_far")
        if FSCOMMIT_ON:
            fl_ = st.get("fs_fail") or {}
            pool2 = [q for q in cands if now - fl_.get(q["cp"], -1e9) >= FS_FAIL_S] or cands   # (a stalled point is passed over FS_FAIL_S)
            order = sorted([q for q in pool2 if q["acc"]] or [min(pool2, key=lambda q: q["rl"])], key=lambda q: (not q.get("tg"), q["cp"] != prio, q["rl"]))
        else: order = sorted([q for q in cands if q["acc"]] or [min(cands, key=lambda q: q["rl"])], key=lambda q: (q["cp"] != prio, q["rl"]))
        pick = None
        for q in order[:FS_ROUTE_CHECK_N]:
            q["rx"] = self.fs_route_expo(v, q["x"], q["z"], hot) if hot else 0
            if pick is None or q["rx"] < pick["rx"]: pick = q
            if q["rx"] == 0: break
        if pick["rx"]: self.ctx.inc("ship_fs_route_gun")
        if pick is not order[0]: self.ctx.inc("ship_fs_route_gun_alt"); pick["why"] = "route clear of the manned coastal guns"
        if pick["cp"] != prio: self.ctx.inc("ship_fs_pick_near")
        if FSCOMMIT_ON and m_ is not None and st.get("fs_cwhy") == "dwell" and pick["cp"] != m_["cp"]:   # s8t369 FSCOMMIT: worth more than its extra sea route
            oq = next((q for q in cands if q["cp"] == m_["cp"]), None)
            if oq is not None:
                i_, j_ = int(m_["x"] / c), int(m_["z"] / c)
                rlo = float(dist[j_, i_]) if (0 <= i_ < n and 0 <= j_ < n) else math.inf
                if not math.isfinite(rlo): rlo = oq["rl"]
                vl_ = [(FS_PRIO_M if q["cp"] == prio else 0.0) + (FS_TGT_M if q.get("tg") else 0.0) for q in (pick, oq)]
                gain, extra = vl_[0] - vl_[1], pick["rl"] - rlo
                if gain <= extra:
                    m_["arr"] = now; self.ctx.inc("ship_fs_commit_beat")
                    if self.ctx.rn("ship_fs_commit_beat") <= FS_COMMIT_LOG_N:
                        self.ctx.log(f"SHIPFS {v.get('name')} team {t}: keeps its station off {m_['cp']} - {pick['cp']} is worth {gain:.0f} m more but lies {extra:.0f} m farther by sea")
                    return m_
        pick["t"] = now; st["fs_stn"] = pick; self.ctx.inc("ship_fs_stn_new")
        if FSCOMMIT_ON: pick["pb"], pick["pt"], pick["pc"], pick["arr"] = pick["rl"], now, now, None
        if self.ctx.rn("ship_fs_stn_new") <= FS_LOG_N:
            self.ctx.log(f"SHIPFS {v.get('name')} team {t}: fire-support station ({pick['x']:.0f},{pick['z']:.0f}) off {pick['cp']} ({pick['why']}), sea route {pick['rl']:.0f} m, "
                         f"manned-gun weight on the route {pick['rx']}, range {R:.0f} m | candidates " + ", ".join(f"{q['cp']} {q['rl']:.0f} m{'' if q['acc'] else ' (detour)'}" for q in cands[:8]))
        return pick
    def fs_commit_keep(self, v, st, t, m_, pool, now):
        """s8t369 FSCOMMIT (rule at FSCOMMIT_ON) -> True while the picked station m_ is kept: its point is still one to take and either it was reached
        less than FS_DWELL_S ago or, not reached yet, the sea route to it shrank by FS_PROG_M within FS_STALL_S (checked every FS_PROG_S; the clock
        starts again after a pause - another mode steered). st['fs_cwhy'] = 'gone' / 'dwell' / 'stall' when not kept; a stall passes the point over"""
        if m_["cp"] not in pool: st["fs_cwhy"] = "gone"; return False
        if m_.get("arr") is not None:
            if now - m_["arr"] < FS_DWELL_S: self.ctx.inc("ship_fs_commit_dwell"); return True
            st["fs_cwhy"] = "dwell"; return False
        if now - m_.get("pc", -1e9) > 3.0 * FS_PROG_S: m_["pt"] = now; m_["pc"] = now; m_.pop("pb", None)   # (not steered to it lately)
        elif now - m_["pc"] >= FS_PROG_S:
            m_["pc"] = now; sd = self.fs_seadist(v, now); rem = None
            if sd is not None:
                dist, c, n = sd; i_, j_ = int(m_["x"] / c), int(m_["z"] / c)
                if 0 <= i_ < n and 0 <= j_ < n: rem = float(dist[j_, i_])
            if rem is not None and math.isfinite(rem):
                if "pb" not in m_: m_["pb"] = rem
                elif rem < m_["pb"] - FS_PROG_M: m_["pb"] = rem; m_["pt"] = now
        if now - m_.get("pt", m_["t"]) > FS_STALL_S:
            st.setdefault("fs_fail", {})[m_["cp"]] = now; st["fs_cwhy"] = "stall"; self.ctx.inc("ship_fs_commit_stall")
            if self.ctx.rn("ship_fs_commit_stall") <= FS_COMMIT_LOG_N:
                self.ctx.log(f"SHIPFS {v.get('name')} team {t}: no way made toward its station off {m_['cp']} ({m_['x']:.0f},{m_['z']:.0f}) for {now - m_.get('pt', m_['t']):.0f} s "
                             f"(sea route {m_.get('pb', m_.get('rl', 0.0)):.0f} m) - picks another, {m_['cp']} passed over {FS_FAIL_S:.0f} s")
            return False
        self.ctx.inc("ship_fs_commit_keep"); return True
    def fs_clear(self, v, st, t, anchor, rmin, rmax, goal, hot, allg, now):
        """s8t368 FSSTATION (c) -> (x, z, weight of hot there, weight of allg there): of the goal and the spots on rings rmin..rmax round anchor (GUN_RING_M
        apart, every GUN_BRG_DEG, the ship's own safe water) the one with the least weight of the manned guns, then of all coastal guns, then nearest the
        ship - never beyond rmax (the fire range); a gun-clear spot is kept while it stays clear; None = no water there. st['gun_pend'] while the
        line-of-sight work is not done (gun_expo's time budget, as dstation_clear)"""
        t0 = time.perf_counter(); ak = (int(anchor[0]), int(anchor[1])); cur = st.get("fs_clr")
        if cur is not None and cur[4] == ak:
            e = self.gun_expo(hot, cur[0], cur[1], t0)
            if e is None: st["gun_pend"] = True; return None
            if e == 0: self.ctx.inc("ship_fs_clear_keep"); return cur[:4]
        st.pop("fs_clr", None)
        cg = self.dstation_comp(v)
        if cg is None: return None
        ok, c, n, lab, l0 = cg; best = None; pts = [(goal[0], goal[1])]; r = rmin
        while r <= rmax + 1.0:
            for a in (range(0, 360, GUN_BRG_DEG) if r > 0 else (0,)): pts.append((anchor[0] + r * math.sin(math.radians(a)), anchor[1] + r * math.cos(math.radians(a))))
            r += GUN_RING_M
        em_ = SHIP_EDGE_M if SHIPEDGE_ON else EDGE_M   # s8t369 SHIPEDGE
        for px, pz in pts:
            if not (em_ <= px <= self.world - em_ and em_ <= pz <= self.world - em_): continue
            i_, j_ = int(px / c), int(pz / c)
            if not (0 <= i_ < n and 0 <= j_ < n and ok[j_, i_]) or (l0 and int(lab[j_, i_]) != l0): continue
            eh = self.gun_expo(hot, px, pz, t0)
            if eh is None: st["gun_pend"] = True; return None
            ea = self.gun_expo(allg, px, pz, t0)
            if ea is None: st["gun_pend"] = True; return None
            key = (eh, ea, math.hypot(px - v["x"], pz - v["z"]))
            if best is None or key < best[0]: best = (key, px, pz)
        if best is None: self.ctx.inc("ship_fs_clear_none"); return None
        st["fs_clr"] = (round(best[1], 1), round(best[2], 1), best[0][0], best[0][1], ak); self.ctx.inc("ship_fs_clear_new")
        return st["fs_clr"][:4]
    def fs_dstation(self, v, st, t, home, now, tail_):
        """s8t368 FSSTATION -> (goal, None, why) for a landing-base destroyer (dstation's checks passed: no enemy ship / sub known), or False when no fire
        range is known (the s8t361 landing station then). (a) keep station while targets are in range, (b) else fs_station, (c) a manned gun on the goal
        -> fs_clear within the fire range, (d) 2+ manned guns on even that spot = flanked -> retreat"""
        R = self.fs_range(v)
        if not R: self.ctx.inc("ship_fs_norange"); return False
        x, z = v["x"], v["z"]; allg, hot = self.fs_hot(st, t, now)
        rmax = max(DSTATION_RING_M, R - FS_STN_PAD_M); rmin = min(DSTATION_MIN_M, 0.6 * R, rmax)
        tg_ = self.fs_targets(v, st, t, now, R)
        if tg_ is not None:
            kp = st.get("fs_kp")
            # s8t369 review FSDRIFTARC: the swing never moves the kept spot - 2 x FS_KP_DRIFT_M was passed from r0 ~900 m (chord 0.26 r0 + overshoot), fs_kp
            # moved, the drift key k changed and the drift stepped round the target. fs_drift ends when the ship leaves the station (fs_dstation tail).
            # s8t506 KPBACK. FACT [V audit, Wake 01:30:37-01:31:08]: beyond nr_ the swing was dropped and the goal was the kept spot again; on the next tick there was no fs_drift, the kept spot moved to where the ship lay and a new swing
            # began there: 368 m off its station, 590 m from the point with a 450 m gun, 5 minutes. RULE [D] (switch kpback): the ship on its way back to the kept spot keeps it (KPBACK_S)
            bk_ = st.get("fs_back")
            if bk_ is not None and (kp is None or now - bk_ > KPBACK_S or math.hypot(kp[0] - x, kp[1] - z) <= FS_HOLD_NEAR_M): st.pop("fs_back", None); bk_ = None
            if kp is None or (bk_ is None and not (FSDRIFTARC_ON and st.get("fs_drift")) and math.hypot(kp[0] - x, kp[1] - z) > FS_KP_DRIFT_M): kp = st["fs_kp"] = (round(x, 1), round(z, 1))
            elif FSDRIFTARC_ON and st.get("fs_drift") and math.hypot(kp[0] - x, kp[1] - z) > FS_KP_DRIFT_M: self.ctx.inc("ship_fs_driftarc_kpkeep")
            if FSCOMMIT_ON:   # s8t369 FSCOMMIT: the picked station stays (reached here = its dwell starts) - no fresh pick each time the targets go
                m_ = st.get("fs_stn")
                if m_ is not None and m_.get("arr") is None and math.hypot(m_["x"] - x, m_["z"] - z) <= FS_HOLD_NEAR_M: m_["arr"] = now; self.ctx.inc("ship_fs_commit_arrive")
            else: st.pop("fs_stn", None)
            goal = kp; self.ctx.inc("ship_fs_keep")
            mode = "fire support: keeps station (targets in range)"; det = f"{tg_[0]} {tg_[1]:.0f} m (range {R:.0f} m)"
            anchor = tg_[2]; drift_ok_ = anchor is not None; moved_ = False   # s8t368 part 2 FSDRIFT: round a real point only
            if anchor is None: anchor, rmin, rmax = kp, 0.0, FS_KP_DRIFT_M
        else:
            st.pop("fs_kp", None); pk = self.fs_station(v, st, t, home, R, hot, now)
            if FSCOMMIT_ON and pk is not None and pk.get("arr") is None and math.hypot(pk["x"] - x, pk["z"] - z) <= FS_HOLD_NEAR_M:   # s8t369 FSCOMMIT: reached - the dwell starts
                pk["arr"] = now; self.ctx.inc("ship_fs_commit_arrive")
            if pk is None:
                goal = (round(home[0], 1), round(home[1], 1)); anchor, rmin, rmax = goal, 0.0, FS_KP_DRIFT_M; self.ctx.inc("ship_fs_nostation"); drift_ok_ = False; moved_ = False
                mode = "fire support: keeps its start station (no station in range of a point to take)"; det = f"range {R:.0f} m"
            else:
                cq = (self.crew.cp_list() or {}).get(pk["cp"]) or (pk["x"], pk["z"]); goal = (pk["x"], pk["z"]); anchor = (cq[0], cq[1]); self.ctx.inc("ship_fs_station"); drift_ok_ = True; moved_ = False
                if EMPLRANGE_ON: rmax = max(rmax, math.hypot(goal[0] - anchor[0], goal[1] - anchor[1]) + 20.0)   # s8t457 EMPLRANGE: a station out of the point's range keeps its distance
                mode = f"fire support: station off {pk['cp']} ({pk['why']})"
                det = f"{math.hypot(goal[0] - anchor[0], goal[1] - anchor[1]):.0f} m from it, sea route {pk['rl']:.0f} m{', its route open to a manned coastal gun' if pk.get('rx') else ''} (range {R:.0f} m)"
        if hot:
            e0 = self.gun_expo(hot, goal[0], goal[1], time.perf_counter())
            cs_ = self.fs_clear(v, st, t, anchor, rmin, rmax, goal, hot, allg, now) if (e0 is not None and e0 > 0) else None
            if e0 is None or st.get("gun_pend"):
                st["gun_pend"] = True; self.ctx.inc("ship_fs_gunpend"); g_ = st.get("goal_m") or (x, z)
                return (round(g_[0], 1), round(g_[1], 1)), None, "fire support: checks the coastal guns" + tail_
            if e0 > 0 and cs_ is not None:
                goal = (cs_[0], cs_[1]); moved_ = True
                if cs_[2] == 0: mode += ", clear of the manned coastal guns"; self.ctx.inc("ship_fs_gunclear")
                else: mode += ", least open to the manned coastal guns in range"; self.ctx.inc("ship_fs_rangecap")
                det += f" (spot {math.hypot(goal[0] - anchor[0], goal[1] - anchor[1]):.0f} m from its anchor, gun weight {cs_[2]} manned / {cs_[3]} all)"
            elif e0 == 0: st.pop("fs_clr", None)
            nh_ = sum(1 for g in hot if self.gun_sees(g, goal[0], goal[1])) if e0 > 0 else 0
            if nh_ >= 2:
                if (st.get("fs_ret") or (0, None))[1] != "flank": self.ctx.inc("ship_fs_flank")
                st["fs_ret"] = (now, "flank", "flanked", f"{nh_} manned coastal guns cover every spot within {rmax:.0f} m of its anchor")
                return self.fs_retreat_goal(v, st, t, now, "flanked", st["fs_ret"][3])
        fb_ = self.fs_flank_brg(v, st, t, now, R) if FSFLANK_ON else None   # s8t368 part 2 FSFLANK (rule at FSFLANK_ON)
        if fb_ is not None:
            if (st.get("fs_ret") or (0, None))[1] != "flank": self.ctx.inc("ship_fs_flank"); self.ctx.inc("ship_fs_flankbrg")
            st["fs_ret"] = (now, "flank", "flanked", f"{fb_[0]} shooters {fb_[1]:.0f} deg apart ({fb_[2]})")
            return self.fs_retreat_goal(v, st, t, now, "flanked", st["fs_ret"][3])
        if FSCOMMIT_ON and moved_ and tg_ is None:   # s8t369 FSCOMMIT: the gun-clear spot of the station reached - the dwell starts
            m_ = st.get("fs_stn")
            if m_ is not None and m_.get("arr") is None and math.hypot(goal[0] - x, goal[1] - z) <= FS_HOLD_NEAR_M: m_["arr"] = now; self.ctx.inc("ship_fs_commit_arrive")
        st.pop("fs_base", None)
        nr_ = FS_HOLD_NEAR_M + (2.0 * math.hypot(goal[0] - anchor[0], goal[1] - anchor[1]) * math.sin(math.radians(FS_DRIFT_ARC_DEG) / 2.0) if FSDRIFTARC_ON else 0.0)   # s8t369 FSDRIFTARC: the swing stays 'at the station'
        if FSDRIFT_ON and DRIFT_ON and drift_ok_ and not moved_ and not st.get("gun_pend") and math.hypot(goal[0] - x, goal[1] - z) <= nr_:   # s8t368 part 2 FSDRIFT
            dg_ = self.fs_drift_arc(v, st, goal, anchor, rmin, rmax, now) if FSDRIFTARC_ON else self.fs_drift(v, st, anchor, rmin, rmax, now)   # s8t369 FSDRIFTARC (rule at FSDRIFTARC_ON)
            if dg_ is not None and (not hot or self.gun_expo(hot, dg_[0], dg_[1], time.perf_counter()) == 0):
                st["fs_base"] = (goal[0], goal[1]); goal = dg_; mode += ", under way along it"; self.ctx.inc("ship_fs_drift")
            elif dg_ is not None: self.ctx.inc("ship_fs_drift_gun")
        else:
            if KPBACK_ON and st.get("fs_drift") and tg_ is not None and st.get("fs_kp") == goal and math.hypot(goal[0] - x, goal[1] - z) > nr_ and st.get("fs_back") is None: st["fs_back"] = now; self.ctx.inc("ship_fs_kpback")   # s8t506 KPBACK
            st.pop("fs_drift", None)
        st.pop("ds_fb", None)
        return (round(goal[0], 1), round(goal[1], 1)), None, mode + " at " + det + tail_
    def fs_flank_brg(self, v, st, t, now, R):
        """s8t368 part 2 FSFLANK (rule at FSFLANK_ON) -> (n, widest spread deg, text) when the ship loses hp and 2+ shooters that can be on it lie more than
        FS_FLANK_DEG apart by bearing, else None"""
        h_ = st.get("fs_hph") or []; hp = v.get("hp")
        if hp is None or not h_ or max(q[1] for q in h_) <= float(hp) + 0.5: return None
        x, z = v["x"], v["z"]; th = []
        for g in self.fs_hot(st, t, now)[1]:
            if self.gun_sees(g, x, z): th.append((hd_of(g["x"] - x, g["z"] - z), "coastal gun"))
        for w in self.veh.known_for(t, now):
            if CRAFT_VT.get(w.get("vtype")) == "plane" or self.is_ship(w) or not (w.get("crew") or w.get("pcrew")) or self.crew.own_team(w) in (t, None, 0): continue
            if w.get("x") is None or math.hypot(w["x"] - x, w["z"] - z) > R: continue
            try: ok_ = self.crew.armed_at(w, v)
            except Exception: ok_ = False; self.ctx.inc("ship_fs_flankbrg_exc")
            if ok_: th.append((hd_of(w["x"] - x, w["z"] - z), w.get("name") or "vehicle"))
        if len(th) < 2: return None
        sp_ = max(abs(wrap(th[a][0] - th[b][0])) for a in range(len(th)) for b in range(a + 1, len(th)))
        if sp_ <= FS_FLANK_DEG: return None
        return (len(th), sp_, ", ".join(f"{n_} bearing {h_:+.0f}" for h_, n_ in th[:4]))
    def fs_drift(self, v, st, anchor, rmin, rmax, now):
        """s8t368 part 2 FSDRIFT (rule at FSDRIFT_ON) -> the next point DRIFT_DEG along the arc round anchor at the ship's distance (rmin..rmax), or None"""
        x, z = v["x"], v["z"]; d_ = math.hypot(x - anchor[0], z - anchor[1])
        if d_ < 1.0: return None
        r_ = min(max(d_, rmin), rmax); dr = st.get("fs_drift")
        if dr is None: dr = st["fs_drift"] = dict(s=1, t=now, x=x, z=z)
        if now - dr["t"] > DRIFT_CHECK_S:
            if math.hypot(x - dr["x"], z - dr["z"]) < DRIFT_MIN_M: dr["s"] = -dr["s"]; self.ctx.inc("ship_fs_drift_turn")
            dr.update(t=now, x=x, z=z)
        a_ = math.atan2(x - anchor[0], z - anchor[1]) + dr["s"] * math.radians(DRIFT_DEG)
        return self.clip(anchor[0] + math.sin(a_) * r_, anchor[1] + math.cos(a_) * r_)
    def fs_drift_arc(self, v, st, base, anchor, rmin, rmax, now):
        """s8t369 FSDRIFTARC (rule at FSDRIFTARC_ON) -> the drift point: of the two points FS_DRIFT_ARC_DEG either side of the station base's bearing
        from anchor, at base's distance (at most rmax - never farther out than the station; rmin unused), the one on the current side; the side swaps within FS_DRIFT_REACH_M of it or after DRIFT_CHECK_S
        with < DRIFT_MIN_M of way; a point off the ship's safe water / within SHIP_EDGE_M of the map edge is not used (the other side, else None)"""
        x, z = v["x"], v["z"]; r0 = math.hypot(base[0] - anchor[0], base[1] - anchor[1])
        if r0 < 1.0: return None
        r0 = min(r0, rmax); b0 = math.atan2(base[0] - anchor[0], base[1] - anchor[1]); k_ = (round(base[0] / 10.0), round(base[1] / 10.0))
        dr = st.get("fs_drift")
        if dr is None or dr.get("k") != k_: dr = st["fs_drift"] = dict(s=1, t=now, x=x, z=z, k=k_)
        pt_ = {s_: (anchor[0] + math.sin(b0 + s_ * math.radians(FS_DRIFT_ARC_DEG)) * r0, anchor[1] + math.cos(b0 + s_ * math.radians(FS_DRIFT_ARC_DEG)) * r0) for s_ in (1, -1)}
        p = pt_[dr["s"]]
        if math.hypot(p[0] - x, p[1] - z) < FS_DRIFT_REACH_M: dr["s"] = -dr["s"]; dr.update(t=now, x=x, z=z); self.ctx.inc("ship_fs_driftarc_swap")
        elif now - dr["t"] > DRIFT_CHECK_S:
            if math.hypot(x - dr["x"], z - dr["z"]) < DRIFT_MIN_M: dr["s"] = -dr["s"]; self.ctx.inc("ship_fs_drift_turn")
            dr.update(t=now, x=x, z=z)
        cg = self.dstation_comp(v); em_ = SHIP_EDGE_M if SHIPEDGE_ON else EDGE_M
        for s_ in (dr["s"], -dr["s"]):
            px, pz = pt_[s_]
            if not (em_ <= px <= self.world - em_ and em_ <= pz <= self.world - em_): continue
            if cg is not None:
                ok, c, n, lab, l0 = cg; i_, j_ = int(px / c), int(pz / c)
                if not (0 <= i_ < n and 0 <= j_ < n and ok[j_, i_]) or (l0 and int(lab[j_, i_]) != l0): continue
            if s_ != dr["s"]: dr["s"] = s_; self.ctx.inc("ship_fs_driftarc_side")
            return (px, pz)
        self.ctx.inc("ship_fs_driftarc_none"); return None
    def fs_retreat(self, v, st, t, now):
        """s8t368 FSSTATION (d) -> (goal, None, why) while the ship retreats, else None: hp <= FS_RETREAT_HP_F of max, or the hp left above the burning
        line (FS_BURN_F of max) lasts < FS_SINK_S at its loss over the last FS_RATE_S (loss / FS_RATE_S); a trigger (or a flank from fs_dstation / bombard)
        holds FS_RETREAT_HOLD_S, an hp trigger ends early once hp >= FS_RETREAT_HP_F + FS_RETREAT_HYST (repaired)"""
        hp = v.get("hp"); hpm = v.get("hpmax"); h_ = st.setdefault("fs_hph", [])
        if hp is not None:
            h_.append((now, float(hp)))
            while h_ and now - h_[0][0] > FS_RATE_S: h_.pop(0)
        fr_ = (float(hp) / hpm) if (hp is not None and hpm) else None; trig = None
        # s8t368 review: the hp trigger only while the ship still loses hp (a drop within FS_RATE_S, its own history) - ships do not repair by themselves,
        # so a ship once under FS_RETREAT_HP_F would otherwise retreat for good with nothing shooting; the hold then ends FS_RETREAT_HOLD_S after the last drop
        hit_ = bool(h_) and hp is not None and max(q[1] for q in h_) > float(hp) + 0.5
        if fr_ is not None and fr_ <= FS_RETREAT_HP_F and not hit_: self.ctx.inc("ship_fs_hp_nohit")
        if fr_ is not None and fr_ <= FS_RETREAT_HP_F and hit_: trig = ("hp", f"hp {fr_ * 100:.0f} %")
        elif fr_ is not None and h_:
            rate = (max(q[1] for q in h_) - float(hp)) / FS_RATE_S
            if rate > 0:
                ts_ = (float(hp) - FS_BURN_F * hpm) / rate
                if ts_ < FS_SINK_S: trig = ("sink", f"hp {fr_ * 100:.0f} %, burning in ~{max(0.0, ts_):.0f} s at its loss of the last {FS_RATE_S:.0f} s")
        if trig is not None:
            if (st.get("fs_ret") or (0, None))[1] != trig[0]:
                self.ctx.inc("ship_fs_retreat_" + trig[0]); self.ctx.inc("ship_fs_retreat_log")
                if self.ctx.rn("ship_fs_retreat_log") <= FS_LOG_N: self.ctx.log(f"SHIPFS {v.get('name')} team {t}: retreat - about to sink ({trig[1]})")
            st["fs_ret"] = (now, trig[0], "about to sink", trig[1])
        r_ = st.get("fs_ret")
        if r_ is None: return None
        if now - r_[0] > FS_RETREAT_HOLD_S or (r_[1] == "hp" and fr_ is not None and fr_ >= FS_RETREAT_HP_F + FS_RETREAT_HYST):
            st.pop("fs_ret", None); st.pop("fs_rgoal", None); self.ctx.inc("ship_fs_retreat_end"); return None
        return self.fs_retreat_goal(v, st, t, now, r_[2], r_[3])
    def fs_retreat_goal(self, v, st, t, now, kind, det):
        """s8t368 FSSTATION (d) -> (goal, None, 'retreat: ...'): the nearest water out of every manned coastal gun's field (gun_station on rings round the
        ship out to FS_RETREAT_MAX_M), its start station when the ship is out of them already and the start station is too (its spawn / repairs), else
        where it is; the goal kept while it stays clear"""
        x, z = v["x"], v["z"]; allg, hot = self.fs_hot(st, t, now)
        try: home = self.dstation_home(v, t, now)
        except Exception: home = None
        home = home or st.get("home") or (x, z); rg = st.get("fs_rgoal")
        if not hot: goal = home
        elif rg is not None and self.gun_expo(hot, rg[0], rg[1]) == 0: goal = rg
        elif self.gun_expo(hot, x, z) == 0: goal = home if self.gun_expo(hot, home[0], home[1]) == 0 else (x, z)
        else:
            gs_ = self.gun_station(v, st, t, (x, z), 0.0, FS_RETREAT_MAX_M, (x, z), now, "retreat", guns=hot)
            if st.get("gun_pend"):
                g_ = st.get("goal_m") or (x, z); return (round(g_[0], 1), round(g_[1], 1)), None, f"retreat: {kind}, checks the coastal guns at {det}"
            goal = (gs_[0], gs_[1]) if gs_ is not None else home
        st["fs_rgoal"] = goal; self.ctx.inc("ship_fs_retreat")
        return (round(goal[0], 1), round(goal[1], 1)), None, f"retreat: {kind} (out of the manned coastal guns' fields) at {det}"
    def fs_hold_skip(self, v, st, t, now):
        """s8t368 FSSTATION (e) -> None = the hold for the landing craft may go on (as before), else 'transit' (more than FS_HOLD_NEAR_M from its goal
        and from its start station) / 'gun' (a coastal gun manned now can fire on the ship)"""
        x, z = v["x"], v["z"]; gm_ = st.get("goal_m")
        fb_ = st.get("fs_base") if FSDRIFT_ON else None   # s8t368 part 2 FSDRIFT: near its station point (before the drift) is not transit
        if fb_ is not None and math.hypot(fb_[0] - x, fb_[1] - z) <= FS_HOLD_NEAR_M: gm_ = None
        try: home = self.dstation_home(v, t, now)
        except Exception: home = None
        if not (gm_ is None or math.hypot(gm_[0] - x, gm_[1] - z) <= FS_HOLD_NEAR_M or (home is not None and math.hypot(home[0] - x, home[1] - z) <= FS_HOLD_NEAR_M)): return "transit"
        if GUNSAFE_ON and any(g.get("w") == GUN_HOT_W and self.gun_sees(g, x, z) for g in self.shore_guns(t, now)): return "gun"
        return None
    def fs_bombard_cp(self, v, st, t, cps, bm, R, now):
        """s8t368 FSSTATION (b) for bombard -> (name, (x, z, r)) of the point to shell: the last one while not ours and within R of the ship (or its gun had
        a ground target within FS_KEEP_S), else the one whose stand-off point (bm off it toward the ship, snapped to safe water) is nearest by sea route
        (the nearest in a straight line without a sea grid / route)"""
        x, z = v["x"], v["z"]; dd = dict(cps); k_ = st.get("fs_bcp")
        if k_ in dd and (math.hypot(dd[k_][0] - x, dd[k_][1] - z) <= R or now - st.get("fs_t", -1e9) < FS_KEEP_S): self.ctx.inc("ship_fs_bcp_keep"); return k_, dd[k_]
        near = min(cps, key=lambda nc: math.hypot(nc[1][0] - x, nc[1][1] - z)); pick = near; sd = self.fs_seadist(v, now)
        if sd is not None:
            dist, c, n = sd; best = None
            for nm, q in cps:
                dc = math.hypot(q[0] - x, q[1] - z) or 1.0
                gx, gz = self.clip(q[0] + (x - q[0]) / dc * bm, q[1] + (z - q[1]) / dc * bm); sp_ = self.safe_point(v, gx, gz)
                if sp_ is None: continue
                i_, j_ = int(sp_[0] / c), int(sp_[1] / c)
                if not (0 <= i_ < n and 0 <= j_ < n): continue
                rl = float(dist[j_, i_]) + math.hypot(sp_[0] - gx, sp_[1] - gz)
                if math.isfinite(rl) and (best is None or rl < best[0]): best = (rl, (nm, q))
            if best is not None: pick = best[1]
        if pick[0] != near[0]: self.ctx.inc("ship_fs_bcp_route")
        st["fs_bcp"] = pick[0]; return pick
    def strand_note(self, S, t, cp_name, cp_xy, i, now):
        """s8t453 FERRY (rules at FERRY_ON): man i of team t stands stranded on ship S (crew.ship_hold), bound for point cp_name"""
        e = self.__dict__.setdefault("strand", {}).setdefault(S["root"], {"men": {}})
        e.update(t=t, cp=cp_name, cxy=(float(cp_xy[0]), float(cp_xy[1])), last=now); e["men"][i] = now
    def ferry_at(self, S):
        """s8t453: ship S holds a ferry station and lies within FERRY_AT_M of it (its men may swim crew.STRAND_AT_STATION_M)"""
        fr = (self.st.get(S["root"]) or {}).get("ferry")
        return bool(fr and fr[1] is not None and math.hypot(S["x"] - fr[1][0], S["z"] - fr[1][1]) < FERRY_AT_M)
    def ferry_cp(self, S, t):
        """s8t453: the point of ship S's current ferry station for team t (the men's swim test aims there), else None"""
        fr = (self.st.get(S["root"]) or {}).get("ferry")
        e = (self.__dict__.get("strand") or {}).get(S["root"])
        return fr[5] if (fr and fr[1] is not None and e and e.get("t") == t) else None
    @staticmethod
    def _sea(nav, x, z):
        """s8t453 FERRY: deep water for a swimmer - a deep-water cell, or off the walking map [V sim s453c: Wake's walking map is x 642-1533
        z 565-1394, its ships lie outside, where in_water reads False - the s453b station was the destroyer's own spot]"""
        kf_ = getattr(nav, "_k", None)
        return bool(nav.in_water(x, z)) or (kf_ is not None and kf_(x, z) is None)
    def _deep_m(self, ax, az, bx, bz, step=4.0):
        nav = getattr(self.crew, "nav", None)
        if nav is None or not hasattr(nav, "in_water"): return 0.0
        n = int(math.hypot(bx - ax, bz - az) // step)
        return sum(1 for k in range(1, n) if self._sea(nav, ax + (bx - ax) * k / n, az + (bz - az) * k / n)) * step if n > 1 else 0.0
    def _ferry_station(self, v, e, now):
        """-> (requested point, station (x, z) or None, shore spot, swim m or why, time, chosen point)"""
        nav = getattr(self.crew, "nav", None); cps = self.crew.cp_list() or {}
        if nav is None or not hasattr(nav, "in_water") or not cps: return (e["cp"], None, None, "no walking map / no points", now, None)
        x, z = v["x"], v["z"]; best = None; why = "no shore along the lines to the points"
        for nm in [e["cp"]] + [n for n in cps if n != e["cp"]]:
            cx, cz = (e["cxy"] if nm == e["cp"] else (cps[nm][0], cps[nm][1]))
            L = math.hypot(cx - x, cz - z); n = int(L // FERRY_STEP_M); P = None
            for k in range(1, n):
                px, pz = x + (cx - x) * k / n, z + (cz - z) * k / n
                if not self._sea(nav, px, pz): P = (px, pz); break
            if P is None: continue
            F = self.safe_point(v, P[0], P[1])
            if F is None: why = "no water deep enough for it near the shore"; continue
            sw = self._deep_m(F[0], F[1], P[0], P[1])
            if sw > FERRY_SWIM_M: why = f"water deep enough for it lies {sw:.0f} m of deep water off the shore or more"; continue
            rl_ = math.hypot(F[0] - x, F[1] - z)
            if callable(getattr(self, "route", None)):   # by the sea route [V sim s453f Wake: a station 180 m away in a straight line lay 1.5 km round the atoll]
                rt_ = self.route(v, F[0], F[1])
                if rt_ is None: why = "no sea route to a station"; continue
                q_, rl_ = (x, z), 0.0
                for p_ in rt_: rl_ += math.hypot(p_[0] - q_[0], p_[1] - q_[1]); q_ = p_
            c = rl_ + math.hypot(P[0] - e["cxy"][0], P[1] - e["cxy"][1])
            if best is None or c < best[0]: best = (c, (round(F[0], 1), round(F[1], 1)), (round(P[0], 1), round(P[1], 1)), sw, nm)
        if best is None: return (e["cp"], None, None, why, now, None)
        return (e["cp"], best[1], best[2], best[3], now, best[4])
    def ferry_goal(self, v, st, t, now, foes):
        """s8t453 FERRY (rules at FERRY_ON) -> (goal, None, why) for a ship with stranded men on deck, else None"""
        e = (self.__dict__.get("strand") or {}).get(v["root"])
        if not FERRY_ON or not e or e.get("t") != t or now - e["last"] > FERRY_KEEP_S:
            st.pop("ferry", None); return None
        x, z = v["x"], v["z"]
        if self.role(v) == "carrier" and any(self.role(s) in ("destroyer", "battleship") and math.hypot(s["x"] - x, s["z"] - z) < DANGER_M for s in foes): return None
        fr = st.get("ferry")
        # sticky [V sim s453e Wake: recomputed whenever a man's note named another point, the Hatsuzuki's goal went Airfield -> north base -> south
        # base -> Beach every 5 s and it never arrived]: a found station holds FERRY_HOLD_S unless a note names a point neither asked nor chosen
        if fr is None or e["cp"] not in (fr[0], fr[5]) or now - fr[4] > (FERRY_HOLD_S if fr[1] is not None else FERRY_RECALC_S):
            fr = st["ferry"] = self._ferry_station(v, e, now)
            if (st.get("ferry_log") or "") != f"{fr[0]}/{fr[5]}" or (fr[1] is None and now - st.get("ferry_log_t", -1e9) > 120.0):   # (no-station lines: 2 min)
                st["ferry_log"] = f"{fr[0]}/{fr[5]}"; st["ferry_log_t"] = now
                self.ctx.log(f"SHIPSTRAND {v.get('name')} team {t}: " + (f"ferry station ({fr[1][0]:.0f},{fr[1][1]:.0f}) for point {fr[5]} - shore at ({fr[2][0]:.0f},{fr[2][1]:.0f}), {fr[3]:.0f} m of deep water to swim"
                                                                           if fr[1] is not None else f"no ferry station toward {fr[0]}: {fr[3]}"))
        va_ = getattr(self.ctx, "vehaudit", None)
        if fr[1] is None:
            if va_ is not None: va_.note(v.get("name"), "noferry")
            return None
        if va_ is not None: va_.note(v.get("name"), "ferry_s", 5.0)   # (mission runs every 5 s)
        if self.role(v) == "carrier" and math.hypot(fr[1][0] - x, fr[1][1] - z) < STOP_M * 2: st["home"] = fr[1]   # its HQ station from now on
        self.ctx.inc("ship_ferry")
        n_ = sum(1 for q in e["men"].values() if now - q < FERRY_KEEP_S)
        return (fr[1][0], fr[1][1]), None, f"ferry: {n_} men stranded on deck - station off the shore toward {fr[5]} ({fr[3]:.0f} m swim)"
    def mission(self, i, v, st, t, now):
        """-> (goal x, z or None, broadside heading or None, why)"""
        if self.sub is not None and self.sub.is_sub(v): return self.sub.mission(i, v, st, t, now)   # v59z60
        role = self.role(v); x, z = v["x"], v["z"]
        if DSTATION_ON and role == "destroyer":   # s8t361 DSTATION: the start station (s8t361 review: per round, map spawn / at rest - dstation_home)
            try: self.dstation_home(v, t, now)
            except Exception as e_:
                self.ctx.inc("ship_dstation_exc")
                if self.ctx.rn("ship_dstation_exc") <= 3: self.ctx.log(f"SHIPSTATION {v.get('name')} team {t} home exception {e_!r}")
        foes = self.known_enemy_ships(t, now)
        carriers = [s for s in self.team_ships(t, now, False) if self.role(s) == "carrier"]
        en_carrier_tpls = [s["tpl"] for s in self.nd.get("ships_on_map") or [] if s.get("team") not in (t, None)]
        axis = None
        if foes: f = min(foes, key=lambda s: math.hypot(s["x"] - x, s["z"] - z)); axis = (f["x"], f["z"])
        else: axis = self.spawn_pos(3 - t, en_carrier_tpls)
        uf_ = self.under_fire(v, st, now) if GUNSAFE_ON else False
        fs_ship_ = FSSTATION_ON and role in ("destroyer", "battleship")
        if fs_ship_ and not foes:   # s8t368 FSSTATION (d) (rule at FSSTATION_ON): about to sink / flanked -> retreat (a known enemy ship: the old rules below)
            try: rt_ = self.fs_retreat(v, st, t, now)
            except Exception as e_:
                rt_ = None; self.ctx.inc("ship_fs_exc")
                if self.ctx.rn("ship_fs_exc") <= 3: self.ctx.log(f"SHIPFS {v.get('name')} team {t} retreat exception {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-400:])
            if rt_ is not None: return rt_
        if FERRY_ON and not uf_:   # s8t453 FERRY (rules at FERRY_ON): stranded men on the deck - a station off the shore
            try: fg_ = self.ferry_goal(v, st, t, now, foes)
            except Exception as e_:
                fg_ = None; self.ctx.inc("ship_ferry_exc")
                if self.ctx.rn("ship_ferry_exc") <= 3: self.ctx.log(f"SHIPSTRAND {v.get('name')} ferry exception {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-400:])
            if fg_ is not None: return fg_
        if (role in ("destroyer", "battleship") or (role == "carrier" and st.get("gstn") is not None and math.hypot(st["gstn"][0] - x, st["gstn"][1] - z) > STOP_M)) and not uf_:   # v59z84: not while shells land on it; the carrier on its way to a station too   # v59k USER s8t12 (screenshot: bots at the Hatsuzuki's landing craft never boarded) FACT: 51 'not entered
            ld = self.loading(v, now)               # after 5 tries' - the game's own entry query found no Daihatsu entry within its radius (nearest 17 m)
            sk_ = None
            if ld and fs_ship_:   # s8t368 FSSTATION (e): no hold mid-transit nor inside a manned gun's field
                try: sk_ = self.fs_hold_skip(v, st, t, now)
                except Exception: sk_ = None; self.ctx.inc("ship_fs_exc")
                if sk_: st.pop("load_t0", None); self.ctx.inc("ship_fs_hold_skip_" + sk_)
            if ld and not sk_:                      # while the destroyer was under way (7-12 m/s): the ship stops while its boats load [D]
                st.setdefault("load_t0", now)
                if now - st["load_t0"] < SHIP_LOAD_MAX_S: return (x, z), None, f"hold for the landing craft ({ld} loading)"
            else: st.pop("load_t0", None)
        if role == "carrier":
            home = st.setdefault("home", (x, z))
            surf = [s for s in foes if self.role(s) in ("destroyer", "battleship")]
            if surf:
                f = min(surf, key=lambda s: math.hypot(s["x"] - x, s["z"] - z)); df = math.hypot(f["x"] - x, f["z"] - z)
                if df < DANGER_M:
                    # one run point per threat (sim: re-anchoring it to the moving carrier every 5 s turned the goal faster than a 330-490 m turning
                    # circle follows - the carrier wandered); a new point only when it is reached or the threat moved > 300 m [D]
                    rg = st.get("run")
                    if rg is None or math.hypot(rg[0] - x, rg[1] - z) < STOP_M * 2 or math.hypot(rg[2] - f["x"], rg[3] - f["z"]) > 300.0:
                        ux, uz = (x - f["x"]) / (df or 1.0), (z - f["z"]) / (df or 1.0); g_ = self.clip(x + ux * RUN_M, z + uz * RUN_M)
                        rg = st["run"] = (g_[0], g_[1], f["x"], f["z"])
                    return (rg[0], rg[1]), None, f"run from {f['name']} at {df:.0f} m"
                if st.get("run") and (df < DANGER_M + CLEAR_HYST_M or math.hypot(home[0] - f["x"], home[1] - f["z"]) < DANGER_M):   # home still in danger -> stay out   # sim: home lay toward the threat -> run / return flip-flop at DANGER_M
                    return (st["run"][0], st["run"][1]), None, f"hold clear of {f['name']} at {df:.0f} m"
            st["run"] = None
            gs_ = self.gun_station(v, st, t, home, 0.0, CARRIER_SHIFT_M, home, now, "carrier station") if GUNSAFE_ON else None
            if gs_ is not None: return (gs_[0], gs_[1]), None, "hold station (HQ) " + ("clear of" if gs_[2] == 0 else "least open to") + " the coastal guns"
            return home, None, "hold station (HQ)"
        st.pop("asw", None)
        if role == "destroyer" and self.sub is not None:   # v59z62h (USER s8t127: 'Destroyers should hunt submarines that threaten itself and the carrier')
            sub_ = self.asw_target(v, t, carriers, now)
            if sub_ is not None:
                w, dw, why_ = sub_; st["asw"] = w["root"]
                ux, uz = (w["x"] - x) / (dw or 1.0), (w["z"] - z) / (dw or 1.0)
                lead_ = min(ASW_LEAD_S, dw / 12.0)   # [D] ~12 m/s run-in: aim where the sub will be, and ASW_OVERRUN_M beyond it so the stern passes over it
                gx, gz = w["x"] + (w.get("vx") or 0.0) * lead_ + ux * ASW_OVERRUN_M, w["z"] + (w.get("vz") or 0.0) * lead_ + uz * ASW_OVERRUN_M
                self.ctx.inc("ship_asw_hunt"); return self.clip(gx, gz), None, f"hunt sub {w.get('name')} at {dw:.0f} m ({why_})"
        if role == "destroyer" and DSTATION_ON:   # s8t361 DSTATION (USER 2026-12-06 Wake test: fix them all; facts / rule at DSTATION_ON, switch dstation)
            try: ds_ = self.dstation(v, st, t, foes, now)
            except Exception as e_:
                ds_ = None; self.ctx.inc("ship_dstation_exc")
                if self.ctx.rn("ship_dstation_exc") <= 3: self.ctx.log(f"SHIPSTATION {v.get('name')} team {t} exception {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-400:])
            if ds_ is not None: return ds_
        if role == "destroyer":
            cv = min(carriers, key=lambda s: math.hypot(s["x"] - x, s["z"] - z)) if carriers else None
            base = (cv["x"], cv["z"]) if cv else st.setdefault("home", (x, z))
            if axis:
                dx, dz = axis[0] - base[0], axis[1] - base[1]; L = math.hypot(dx, dz) or 1.0
                scr = self.clip(base[0] + dx / L * SCREEN_M, base[1] + dz / L * SCREEN_M)
            else: scr = base
            near = [s for s in foes if math.hypot(s["x"] - scr[0], s["z"] - scr[1]) < ATTACK_M]
            if near:
                f = min(near, key=lambda s: math.hypot(s["x"] - x, s["z"] - z)); df = math.hypot(f["x"] - x, f["z"] - z) or 1.0
                g = self.clip(f["x"] + (x - f["x"]) / df * ENGAGE_M, f["z"] + (z - f["z"]) / df * ENGAGE_M)
                bs = wrap(hd_of(f["x"] - x, f["z"] - z) + 90.0)   # broadside: beam on to the target
                return g, bs, f"engage {f['name']} at {df:.0f} m"
            # v59z109 (USER 2026-11-15 'implement them all'. FACTS [V replay 2vbg7sjgfc]: human destroyers were under way 71 % of the time at
            # 5-12 m/s and made their kills at 300-550 m - shore fire; [V s8t182 SHIPMODE]: the bots' destroyers' modes were 'hold for the landing
            # craft', 'hunt sub', 'engage', 'screen home'): a destroyer with no carrier to screen and no enemy ship near shells the shore
            # like the battleship (crew.py SHORE_ROLES already lets its guns fire at ground targets the team knows)
            if cv is None and DESTROYER_BOMBARD:
                bm_ = self.bombard(v, st, t, x, z, now)
                if bm_ is not None: return bm_
            gs_ = self.gun_station(v, st, t, scr, 0.0, SCREEN_SHIFT_M, scr, now, "screen") if GUNSAFE_ON else None
            if gs_ is not None: return (gs_[0], gs_[1]), None, f"screen {'carrier' if cv else 'home'} " + ("clear of" if gs_[2] == 0 else "least open to") + " the coastal guns"
            return scr, None, f"screen {'carrier' if cv else 'home'}"
        if role == "battleship":
            if foes:
                f = min(foes, key=lambda s: math.hypot(s["x"] - x, s["z"] - z)); df = math.hypot(f["x"] - x, f["z"] - z) or 1.0
                return self.clip(f["x"] + (x - f["x"]) / df * ENGAGE_M, f["z"] + (z - f["z"]) / df * ENGAGE_M), wrap(hd_of(f["x"] - x, f["z"] - z) + 90.0), f"engage {f['name']} at {df:.0f} m"
            bm_ = self.bombard(v, st, t, x, z, now)
            if bm_ is not None: return bm_
            return st.setdefault("home", (x, z)), None, "hold"
        return None, None, "no mission"
    # ------------------------------------------------------------------ driving
    def drive(self, i, b, v, s, now):
        ctx = self.ctx; crew = self.crew; t = crew.team(i); role = self.role(v)
        sub_ = self.sub is not None and self.sub.is_sub(v)   # v59z60: subs use this driver (sea routes, ground guard, avoidance) + sub.post
        if sub_: role = "submarine"
        st = self.st.get(v["root"])
        if st is not None and now - st.get("drv_t", now) > 5.0: st = None   # s8t54 audit (review [V code]): ship state was never cleared - a new driver inherited the old speed / timers
        if st is None: st = self.st[v["root"]] = dict(t0=now, path=None, goal=None, plan_t=-1e9, last=None, spd=0.0, rate=0.0, hd_prev=None, log_t=0.0, ground_t=None, cmd=(0.0, 0.0), cmd_t=now, why="")
        st["drv_t"] = now
        x, z = v["x"], v["z"]; hull = hd_of(v["fx"], v["fz"])
        # v59z12 (s8t41 FACT: the Fletcher's 'spd' read 2.7 / 15.7 / 0.3 / 72.4 m/s while it moved a steady ~11 m/s - V rows change every 0.5 s,
        # the drive runs every tick): the driver's own B row carries the vehicle matrix every tick (core 'ox' / 'oz', 'hd' as crew.drive uses)
        if b.get("ox") is not None and math.hypot(b["ox"] - x, b["oz"] - z) < 30.0: x, z = self.veh.drv_xz(i, b, v) if hasattr(self.veh, "drv_xz") else (b["ox"], b["oz"]); h498_ = _vh498.sea_hd(b, v, now, ctx); hull = hull if h498_ is None else h498_   # s8t457 ROWXZ; s8t498 HULLHDSEA
        if st["last"] is not None:
            dt = max(1e-3, now - st["last"][2]); fx_, fz_, _, _ = self.axes(v)
            vf_ = ((x - st["last"][0]) * fx_ + (z - st["last"][1]) * fz_) / dt   # signed: + ahead, - astern (sim: unsigned speed backed a Fletcher onto the reef)
            st["vf"] = 0.7 * st.get("vf", 0.0) + 0.3 * vf_; st["spd"] = abs(st["vf"])
            st["rate"] = 0.6 * st["rate"] + 0.4 * wrap(hull - st["hd_prev"]) / dt
        st["last"] = (x, z, now); st["hd_prev"] = hull
        self.learn_sign(v, st, now)
        # driver-seat guns (destroyer / battleship turrets): the tank turret code
        seats = crew.seats(v)
        if seats and seats[0].get("weapons") and b.get("gun") is not None and not sub_:   # v59z60: a sub's torpedo tubes have no turret (sub.post aims the hull)
            try: crew.turret(i, b, v, s, now, crew.role(v) or "tank"); ctx.inc("ship_drv_gun")   # v59z53f: the ship role (was "tank" - the v59z53e shore-fire rule never applied: 0 ship CREWTGT in s8t103)
            except Exception as e:
                ctx.inc("ship_turret_exc")
                if ctx.rn("ship_turret_exc") <= 3: ctx.log(f"SHIP turret exception bot{i} {v['name']}: {e!r}")
        if now - st.get("mis_t", -1e9) > 5.0:
            st["mis_t"] = now; goal, bs, why = self.mission(i, v, st, t, now)
            if st.get("gun_pend"): st["mis_t"] = now - 4.0   # v59z84: the coastal-gun line-of-sight work is not done - again in 1 s
            if goal is not None and not sub_ and role != "carrier" and math.hypot(goal[0] - x, goal[1] - z) > STOP_M:   # v59z63: never a goal on / against another ship's hull (a carrier / a ship holding where it is: the others keep clear)
                gx_, gz_, on_ = self.goal_clear_ships(v, goal[0], goal[1])
                if on_: goal = (gx_, gz_); why += f" (moved clear of {on_})"; ctx.inc("ship_goal_clear")
            if goal is not None:
                sp_ = self.safe_point(v, goal[0], goal[1])
                if sp_ is None: why += " (no safe water near the goal)"; goal = None
                elif sp_ != tuple(goal): goal = (round(sp_[0], 1), round(sp_[1], 1)); why += " (moved to safe water)"
            if goal != st.get("goal_m") or why != st.get("why_m"):
                ds_log_ = (why.startswith("landing station") or (FSSTATION_ON and why.startswith(("fire support", "retreat:")))) and why.split(" at ")[0] != (st.get("why_m") or "").split(" at ")[0]   # s8t361 DSTATION: those SHIPMODE lines capped per round
                if ds_log_: ctx.inc("ship_dstation_log")
                if why.split(" at ")[0] != (st.get("why_m") or "").split(" at ")[0] and (not ds_log_ or ctx.rn("ship_dstation_log") <= DSTATION_LOG_N): ctx.log(f"SHIPMODE {v['name']} ({role}) team {t}: {why} -> goal {tuple(round(q) for q in goal) if goal else None}")
                st["goal_m"], st["why_m"], st["bs"] = goal, why, bs
        goal, bs = st.get("goal_m"), st.get("bs")
        steer, thr, why = 0.0, 0.0, "hold"
        # rudder check (stress sim: with the slot-0 sign wrong the ship turned away from every safe heading and left the map before driving taught
        # it): a ship whose sign has < 3 agreeing samples turns on full raw rudder at speed in open water first, up to RCHECK_S [D]
        c_ = crew.cal.get(((v.get("name") or "").lower(), "steer+"))
        if not st.get("rcheck_done") and (c_ is None or c_[1] < 3) and (st.get("why_m") or "").startswith("hold for the landing craft"): goal = st.get("goal_m")   # AUDIT v59l: no rudder check while boats load
        elif not st.get("rcheck_done") and (c_ is None or c_[1] < 3):
            st.setdefault("rc_t0", now)
            ow_ = self.open_water(v) if now - st["rc_t0"] < RCHECK_S else None
            if ow_ == "turn":
                steer, thr, why = 1.0, 1.0, "rudder check"; ctx.inc("ship_rcheck")
                goal = None   # skip the mission this tick
            elif ow_ == "straight":   # sim: the Fletcher spawn has the reef 130-190 m to the SE - run straight out first (no turn needed)
                steer, thr, why = 0.0, 1.0, "rudder check: to open water"; ctx.inc("ship_rcheck_straight"); goal = None
            else:
                st["rcheck_done"] = True; ctx.log(f"SHIPRCHECK {v['name']}: done after {now - st['rc_t0']:.0f} s, sign {crew._sign(v, 1):+.0f} {c_}")
        elif not st.get("rcheck_done"): st["rcheck_done"] = True
        if goal is not None:
            dg = math.hypot(goal[0] - x, goal[1] - z)
            if st["goal"] is None or math.hypot(goal[0] - st["goal"][0], goal[1] - st["goal"][1]) > 50.0 or now - st["plan_t"] > REPLAN_S * 3 or (st["path"] is None and now - st["plan_t"] > REPLAN_S):
                st["goal"] = goal; st["plan_t"] = now; st["path"] = self.route(v, goal[0], goal[1]) if dg > STOP_M else None
                if st["path"] is None and dg > STOP_M: ctx.log(f"SHIPROUTE {v['name']}: no sea route to ({goal[0]:.0f},{goal[1]:.0f}) need {self.need(v):.1f} m")
            pth = st["path"]
            while pth and len(pth) > 1 and math.hypot(pth[0][0] - x, pth[0][1] - z) < max(60.0, self.turn_radius(v) * 0.5): pth.pop(0)
            if dg < STOP_M:
                want = bs if bs is not None else None; vt = 0.0; why = "at goal"
            else:
                tgt = pth[0] if pth else goal; want = hd_of(tgt[0] - x, tgt[1] - z)
                vt = 99.0 if dg > SLOW_M else 3.0 + 15.0 * (dg - STOP_M) / (SLOW_M - STOP_M); why = "route" if pth else "direct"   # [D] 18 -> 3 m/s over the last 240 m
                if not pth and self.probe(v, want, min(dg, 600.0))[1] is not None:   # no route and the straight line crosses shallow water -> hold
                    want = None; vt = 0.0; why = "no safe route - hold"; ctx.inc("ship_noroute_hold")
            # v59z31 (s8t62 FACT [V SHIP lines 01:26:31-01:27:46]: the PrinceOW wanted to turn 130 deg (bombard broadside / a goal behind it) with
            # the shore ahead: brake -> 0.3 m/s -> full ahead with full rudder -> 1.9 m/s -> brake ..., 4-5 m nearer the shore each cycle while
            # turning ~2 deg; 75 m later aground (16 SHIPGROUND)). A turn of more than 90 deg with shallows inside the stopping + turning room
            # ahead -> go astern SHIP_ASTERN_S first (deep water astern only), then turn [D]
            if want is not None and abs(wrap(want - hull)) > 90.0 and now >= st.get("back_until", 0) and now >= st.get("astern_cd", 0) and \
                    self.probe(v, hull, st["spd"] * 14.0 + self.turn_radius(v) + 40.0)[1] is not None and self.astern_ok(v, 80.0):
                st["back_until"] = now + SHIP_ASTERN_S; st["astern_cd"] = now + SHIP_ASTERN_S + ASTERN_CD_S; ctx.inc("ship_astern_turn")   # v59z63: cool-down (s8t132: 2 chained = 30 s full astern)
                ctx.log(f"SHIPASTERN {v['name']} at ({x:.0f},{z:.0f}) hd {hull:.0f}: wants {want:.0f} with shallows ahead - astern {SHIP_ASTERN_S:.0f} s first")
            if want is not None:
                L = max(150.0, st["spd"] * 14.0 + self.turn_radius(v))   # stopping distance (~12 s to stop [V CAL]) + turning room
                # heading pick: the first heading of the fan that is clear for L m; else the one clear the farthest, if that is at least the
                # stopping distance + 40 m (stress sim: 'all blocked' near the reef left a carrier with no way on - it cannot turn then) [D]
                pick = None; best_ = None; need_clear = st["spd"] * 12.0 + 40.0
                for off in FAN_DEG:
                    h = wrap(want + off); dmin, first = self.probe(v, h, L)
                    if first is None: pick = h; break
                    if first >= need_clear and (best_ is None or first - abs(off) > best_[0]): best_ = (first - abs(off), h)
                if pick is None and best_ is not None: pick = best_[1]; ctx.inc("ship_pick_partial")
                if pick is None:   # shallow on every heading ahead: take the way off; go astern only into deep water
                    thr = self.brake(v, st); steer = 0.0; why = "blocked all headings"; ctx.inc("ship_blocked")
                    if thr == 0.0 and st.get("vf", 0.0) > -1.0 and self.astern_ok(v): thr = -1.0; why += " - astern"
                else:
                    if pick != wrap(want): ctx.inc("ship_depth_turn"); why += " +depth turn"
                    e = wrap(pick - hull)
                    # v59z62 (sim s8t121: the Gato, 240 m from the Midway reef, wanted 139 with hd -130: the short turn (port) swept toward the reef,
                    # GROUND GUARD turned it back to starboard, SHIPASTERN 15 s - the same loop for 3 min). A turn over 90 deg whose near side is
                    # shallow within the turning room while the far side is clear -> turn the far way round, latched 25 s [D]
                    lt = st.get("long_turn")
                    if lt is not None and now < lt[1] and abs(e) > 30.0 and (e > 0) != (lt[0] > 0): e = e - math.copysign(360.0, e)
                    elif abs(e) > 90.0 and (lt is None or now >= lt[1]):
                        Lt = self.turn_radius(v) * 1.5 + 40.0; sg_ = math.copysign(1.0, e)
                        if self.probe(v, wrap(hull + sg_ * 45.0), Lt)[1] is not None and self.probe(v, wrap(hull - sg_ * 45.0), Lt)[1] is None:
                            st["long_turn"] = (-sg_, now + 25.0); e = e - math.copysign(360.0, e); ctx.inc("ship_long_turn")
                            ctx.log(f"SHIPLONGTURN {v['name']} at ({x:.0f},{z:.0f}) hd {hull:.0f} wants {pick:.0f}: shallows on the near side - turns the far way round")
                    e_lead = e - st["rate"] * LEAD_S
                    if SHIPARC_ON: st["arc_e"] = (now, e)   # s8t369 SHIPARC: the wanted heading change for arc_guard's prediction
                    steer = max(-1.0, min(1.0, e_lead / STEER_FULL_DEG)) * crew._sign(v, 1)
                    vf = st.get("vf", 0.0)
                    if vt == 0.0: thr = 1.0 if (abs(e) > 20.0 and vf < 2.0) else (self.brake(v, st) if st["spd"] > 2.5 else 0.0)   # turning needs way on (ships turn only while moving [V CAL])
                    else: thr = 1.0 if vf < vt else (self.brake(v, st) if vf > vt + 2.0 else 0.0)   # sim: coasting alone overshot a carrier's goal by ~100 m
            else:   # v59z29 (s8t61: the PrinceOW held 'at goal' at 1.6-2.0 m/s for 50 s - never braked under 2.5 m/s - and coasted aground): at goal = brake
                thr = self.brake(v, st) if (st["spd"] > 2.5 or why.startswith("at goal")) else 0.0
        elif not why.startswith("rudder check"):
            thr = self.brake(v, st) if st["spd"] > 2.5 else 0.0
        if not why.startswith("rudder check") and thr >= 0:
            st["arc_now"] = now   # s8t369 SHIPARC: st['arc_e'] counts only when set this tick
            steer2, brk = self.arc_guard(v, st, steer, thr)
            if steer2 != steer: why += f" | arc guard {steer:+.1f}->{steer2:+.1f}"
            steer = steer2
            if brk: thr = self.brake(v, st); why += " +brake"
        # v59z12 NEVER AGROUND (USER s8t41: 'the destroyer should never beach itself'). FACT: the Fletcher held 'for the landing craft' with ~11 m/s
        # of way on: goal = its own position -> 'at goal', rudder 0, brake / coast (the noisy speed often said < 2.5 m/s = no brake) -> 106 m
        # straight onto the Midway reef (bowmin 3.7 -> 1.7 m, depth 1.7 at the bow vs draft 2.5). The heading fan / probe ran only while it
        # had a goal heading. Now on EVERY tick with way on: the current heading is probed for the stopping distance (~12 s to stop [V CAL] x
        # speed + 60 m); shallow water there -> turn to the nearest clear fan heading and coast (a ship turns only while moving [V CAL]); no
        # clear heading -> full astern if the water astern is deep, rudder 0 [D].
        if st.get("vf", 0.0) > 1.5 and now >= st.get("back_until", 0) and not why.startswith("rudder check"):   # moving AHEAD
            Lg = st["spd"] * 14.0 + 60.0; first_ = self.probe(v, hull, Lg)[1]
            if first_ is not None:
                pick = None
                for off in FAN_DEG[1:]:
                    if self.probe(v, wrap(hull + off), Lg)[1] is None: pick = wrap(hull + off); break
                if pick is not None:
                    steer = max(-1.0, min(1.0, wrap(pick - hull) / STEER_FULL_DEG)) * crew._sign(v, 1)
                    # v59z29 (USER s8t61 Iwo Jima: 'The battleship seemed to beach itself'). FACT [V SHIP / SHIPGUARD lines]: the PrinceOW, holding for
                    # its landing craft at 1.6-2.0 m/s, got 'GROUND GUARD turn to N' 14x in 45 s with throttle +1 / 0 (this rule: full ahead below
                    # 5 m/s so the rudder bites) - a battleship barely turns at 2 m/s: bow depth 35 -> 2.3 m, then up the beach (hull +3 m, hp 500 ->
                    # 486). Now: holding / at its goal, or the shallows closer than the stopping distance + 30 m -> brake (astern) while the rudder turns [D]
                    if why.startswith("at goal") or first_ < st["spd"] * 14.0 + 30.0: thr = self.brake(v, st); why += f" | GROUND GUARD turn to {pick:.0f} +brake"
                    else: thr = 0.0 if st["spd"] > 5.0 else 1.0; why += f" | GROUND GUARD turn to {pick:.0f}"
                else:
                    steer = 0.0; thr = -1.0 if self.astern_ok(v) else self.brake(v, st); why += " | GROUND GUARD no clear heading - stop"
                ctx.inc("ship_ground_guard"); st["gg_t"] = now
                gg = self.__dict__.setdefault("_gg", {})
                if now - gg.get(v["root"], -1e9) > 5.0: gg[v["root"]] = now; ctx.log(f"SHIPGUARD {v['name']} at ({x:.0f},{z:.0f}) hd {hull:.0f} spd {st['spd']:.1f}: shallow water within {Lg:.0f} m ahead -{why.split('GROUND GUARD')[1]}")
        # v59z16 SHIP AVOID (USER s8t45: 'I noticed two destroyers collide'): closest approach to every other ship over the next AVOID_T s from
        # both velocities (own: the per-tick hull speed along the heading; other: its vehicle-list velocity) - inside half lengths + AVOID_M -> turn
        # away from it (the side it is NOT on) and coast if it lies ahead; stopped ships too (a parked carrier) [D]
        if st.get("vf", 0.0) > 1.0 and now >= st.get("back_until", 0):
            fx_a, fz_a = math.sin(math.radians(hull)), math.cos(math.radians(hull)); ovx, ovz = fx_a * st["vf"], fz_a * st["vf"]
            myL = max(abs(q) for q in (self.sd(v).get("extent") or {"z": [-60, 60]})["z"])
            for o in self.ships_now():
                if o["root"] == v["root"] or math.hypot(o["x"] - x, o["z"] - z) > AVOID_R: continue
                if sub_ and v.get("y") is not None and v["y"] + ((self.sd(v).get("extent") or {}).get("y") or [0, 10.5])[1] < self.water + (self.sd(o).get("keel_y") or -12.0) - 1.0:
                    ctx.inc("sub_under_ship"); continue   # v59z62: a sub whose top (tower) is 1 m below the other ship's keel passes under it
                oL = max(abs(q) for q in (self.sd(o).get("extent") or {"z": [-60, 60]})["z"])
                rx_, rz_ = o["x"] - x, o["z"] - z; rvx, rvz = o.get("vx", 0.0) - ovx, o.get("vz", 0.0) - ovz; rv2 = rvx * rvx + rvz * rvz
                tc = max(0.0, min(AVOID_T, -(rx_ * rvx + rz_ * rvz) / rv2)) if rv2 > 1e-3 else 0.0
                cpa = math.hypot(rx_ + rvx * tc, rz_ + rvz * tc)
                # v59z63 (s8t132 FACT [V SHIP bot2 01:43:49-01:44:49]: 'AVOID Enterprise cpa 131 m' every tick while the PrinceOW kept thr +1 alongside
                # the carrier (side -61..-108 deg: no slow-down) and shoved it west (Enterprise (467,973) -> (339,1030) v 5.0 -> (61,992)): root-to-root
                # cpa ignores the hull shapes. Keel-line gap minus both half beams < CONTACT_M with the other hull not astern -> stop, turn away [D]
                sa_, sb_ = self.hull_seg(v), self.hull_seg(o); gap_ = seg_seg(sa_[:4], sb_[:4]) - sa_[4] - sb_[4]
                qx_, qz_ = seg_closest(x, z, *sb_[:4]); sideq_ = wrap(hd_of(qx_ - x, qz_ - z) - hull)   # bearing of the NEAREST point of the other hull (its root can lie astern while its bow is abeam)
                if gap_ < CONTACT_M and abs(sideq_) < 120.0:
                    steer = -crew._sign(v, 1) if sideq_ > 0 else crew._sign(v, 1); thr = self.brake(v, st)
                    why += f" | CONTACT {o['name']} gap {gap_:.0f} m - stop, turn away"; ctx.inc("ship_contact")
                    gc_ = self.__dict__.setdefault("_gc", {})
                    if now - gc_.get(v["root"], -1e9) > 5.0: gc_[v["root"]] = now; ctx.log(f"SHIPCONTACT {v['name']} at ({x:.0f},{z:.0f}) hd {hull:.0f} spd {st['spd']:.1f}: {o['name']} hull gap {gap_:.0f} m at {sideq_:+.0f} deg - stop, turn {'port' if sideq_ > 0 else 'starboard'}")
                    break
                if cpa < myL + oL + AVOID_M:
                    side = wrap(hd_of(rx_, rz_) - hull)   # + = the other ship is to starboard (heading rises toward it)
                    away_ = wrap(hull + (-45.0 if side > 0 else 45.0)); Lg2 = st["spd"] * 14.0 + 60.0
                    if st.get("gg_t") == now or self.probe(v, away_, Lg2)[1] is not None:   # s8t54 audit (review [V code]): avoidance replaced the NEVER-AGROUND guard's rudder with no depth check - the guard wins; avoidance only slows
                        thr = min(thr, 0.0); why += f" | AVOID {o['name']} blocked by shallows - slow"; ctx.inc("ship_avoid_shallow"); break
                    steer = -crew._sign(v, 1) if side > 0 else crew._sign(v, 1)
                    if abs(side) < 60.0: thr = 0.0 if st["spd"] > 5.0 else 1.0
                    why += f" | AVOID {o['name']} cpa {cpa:.0f} m in {tc:.0f} s"; ctx.inc("ship_avoid")
                    ga = self.__dict__.setdefault("_ga", {})
                    if now - ga.get(v["root"], -1e9) > 5.0: ga[v["root"]] = now; ctx.log(f"SHIPAVOID {v['name']} at ({x:.0f},{z:.0f}) hd {hull:.0f} spd {st['spd']:.1f}: {o['name']} {math.hypot(rx_, rz_):.0f} m at {side:+.0f} deg, closest {cpa:.0f} m in {tc:.0f} s -> turn {'port' if side > 0 else 'starboard'}")
                    break
        st["rmax_seen"] = max(st.get("rmax_seen", 0.0), abs(st["rate"]) / max(0.15, min(1.2, st["spd"] / 10.0))) if st["spd"] > 3.0 and abs(st["cmd"][0]) >= 0.8 else st.get("rmax_seen", 0.0)
        # grounding watch: throttle on, no way on, shallow under the bow
        dmin_here, _ = self.probe(v, hull, 0.0)
        if thr > 0 and st["spd"] < 0.5 and now - st["t0"] > 15.0:
            if st["ground_t"] is None: st["ground_t"] = now
            elif now - st["ground_t"] > 8.0 and dmin_here < self.need(v):
                ctx.inc("ship_grounded"); ctx.log(f"SHIPGROUND {v['name']} at ({x:.0f},{z:.0f}) depth {dmin_here:.1f} draft {self.draft(v):.1f} - backing off"); st["ground_t"] = None; st["back_until"] = now + 10.0
        else: st["ground_t"] = None
        # v59z70 (review of v59z63 [V code]: the CONTACT stop above runs only above 1 m/s ahead - a ship at rest with another hull close ahead got
        # way on again every time it had stopped: ~1 m/s pulses into the other hull, the s8t132 carrier shove in slow motion). At rest, wanting to
        # go ahead, another hull's nearest point within CONTACT_BOW_DEG of the bow and the gap under CONTACT_M -> CONTACT_BACK_S straight astern
        # (the back-off below: only into deep water, astern speed cap), then CONTACT_CD_S before the next one [D, U in a game]
        if not sub_ and thr > 0 and abs(st.get("vf", 0.0)) <= 1.0 and now >= st.get("back_until", 0) and now >= st.get("contact_cd", 0):
            sa_ = self.hull_seg(v)
            for o in self.ships_now():
                if o["root"] == v["root"] or math.hypot(o["x"] - x, o["z"] - z) > AVOID_R: continue
                sb_ = self.hull_seg(o); gap_ = seg_seg(sa_[:4], sb_[:4]) - sa_[4] - sb_[4]
                if gap_ >= CONTACT_M: continue
                qx_, qz_ = seg_closest(x, z, *sb_[:4]); sideq_ = wrap(hd_of(qx_ - x, qz_ - z) - hull)
                if abs(sideq_) < CONTACT_BOW_DEG:
                    st["back_until"] = now + CONTACT_BACK_S; st["contact_cd"] = now + CONTACT_BACK_S + CONTACT_CD_S; ctx.inc("ship_contact_back")
                    ctx.log(f"SHIPCONTACT {v['name']} at ({x:.0f},{z:.0f}) hd {hull:.0f} at rest: {o['name']} hull gap {gap_:.0f} m at {sideq_:+.0f} deg - {CONTACT_BACK_S:.0f} s astern")
                    break
        if now < st.get("back_until", 0):
            # v59z63 (s8t132 FACT [V SHIP bot2 01:44:55-01:45:25]: two chained 15 s astern turns at full astern -> 13.6 m/s astern, ~200 m stern
            # first; astern_ok looked 60 m back): astern only while the water astern is deep for the astern stopping distance, at most ASTERN_MAX_V
            if st.get("vf", 0.0) < -ASTERN_MAX_V: thr = 0.0; steer = 0.0; why = "back off ground (astern speed cap)"; ctx.inc("ship_astern_cap")
            elif self.astern_ok(v, max(60.0, -min(0.0, st.get("vf", 0.0)) * 14.0 + 60.0)): thr = -1.0; steer = 0.0; why = "back off ground"
            else: thr = 0.0; steer = 0.0; why = "aground - no deep water astern"; ctx.inc("ship_aground_stuck")
        if not sub_ and st.get("spd", 0.0) > 2.0 and thr != 0.0: self.mover_ref = (i, now, v.get("name"), st.get("spd", 0.0))   # v59z62c: sub.watch_tick reference
        if sub_:   # v59z60: depth planes, torpedo aim (bow on the intercept heading) and shots
            try: steer, thr, why = self.sub.post(i, b, v, s, st, steer, thr, why, now)
            except Exception as e:
                ctx.inc("sub_post_exc")
                if ctx.rn("sub_post_exc") <= 3: ctx.log(f"SUB post exception bot{i} {v.get('name')}: {e!r} " + traceback.format_exc().replace(chr(10), " | ")[-400:])
        if (round(steer, 1), thr) != st["cmd"]: st["cmd"], st["cmd_t"] = (round(steer, 1), thr), now
        st["why"] = why; ctx.inc("ship_drive")
        if now - st["log_t"] > LOG_S:
            st["log_t"] = now
            ctx.log(f"SHIP bot{i} {v['name']} {role} t{t} pos ({x:.0f},{z:.0f}) y {v.get('y', 0):.2f} hd {hull:.0f} spd {st['spd']:.1f} rate {st['rate']:+.2f} "
                    f"depth {self.depth(x, z):.1f} need {self.need(v):.1f} bowmin {dmin_here:.1f} goal {tuple(round(q) for q in goal) if goal else None} "
                    f"route {len(st['path']) if st['path'] else 0} steer {steer:+.2f} thr {thr:+.0f} sign {crew._sign(v, 1):+.0f} hp {v.get('hp')} {why} | {st.get('why_m')}")
        if st.get("asw"):   # v59z62h: depth charges (AltFire, slot 23 [V vehicles data: DepthChargeLauncher fire_slot 23, mag 10, reload 7 s, rof 0.75]) when the sub is
            w_ = self.veh.v.get(st["asw"]); ex_ = self.sd(v).get("extent") or {"z": [-60, 60]}   # under the stern (launchers at z -57.9 [V Objects.rfa])
            if w_ is not None:
                n_ = math.hypot(v["fx"], v["fz"]) or 1.0; sx_, sz_ = v["x"] - v["fx"] / n_ * abs(ex_["z"][0]), v["z"] - v["fz"] / n_ * abs(ex_["z"][0])
                ds_ = math.hypot(w_["x"] - sx_, w_["z"] - sz_); s["coax"] = 1 if ds_ < ASW_DROP_M else 0
                if s["coax"]: ctx.inc("ship_asw_drop_ticks")
                if s["coax"] and now - st.get("asw_log", -1e9) > 3.0: st["asw_log"] = now; ctx.log(f"ASWDROP bot{i} {v['name']} depth charges: sub {w_.get('name')} {ds_:.0f} m from the stern, depth {self.sub.depth_of(w_)}")
            else: s["coax"] = 0
        crew.ctl_drive(i, s, thr, steer, now)
    def learn_sign(self, v, st, now):
        """ship slot-0 sign: |steer| >= 0.8 held SCAL_HOLD_S, way on, measurable turn -> crew.cal (saved to learned_calib.json at brain stop)"""
        sv, thr = st["cmd"]
        if abs(sv) < 0.8 or thr < 0 or st["spd"] < 3.0 or abs(st["rate"]) < 0.4 or now - st["cmd_t"] < SCAL_HOLD_S: return
        key = ((v.get("name") or "").lower(), "steer+"); c = self.crew.cal.setdefault(key, [1.0, 0, 0])
        raw_obs = 1.0 if (st["rate"] > 0) == (sv > 0) else -1.0   # sv = the slot value sent: + slot raised the heading -> sign +1 (crew._sign convention)
        if raw_obs == c[0]: c[1] += 1
        else:
            c[2] += 1
            if c[2] >= 3 and c[2] > c[1]: c[0], c[1], c[2] = raw_obs, c[2], 0; self.ctx.inc("scal_flip")
        st["cmd_t"] = now   # one sample per hold window
        self.ctx.log(f"SCAL {key[0]}: steer {sv:+.1f} -> rate {st['rate']:+.2f} deg/s at {st['spd']:.1f} m/s; sign {c[0]:+.0f} (agree {c[1]} disagree {c[2]})")
