"""v59z11 AIR - brain plane controller (USER 2026-11-05 step 8: 'Lets do steps 1 & 2 together, and then test' = landing-craft ferry + planes).
USER requirements (HANDOFF_PROMPT_step8c): takeoff from the carrier deck and from runways; 1940s dogfighting; dive bombing (pull-out height
matters); rearm with a low, slow pass over a supply point or a carrier deck; burning over land or within a 90 s swim of land: eject (E) and open
the parachute ('9') at 100-50 m; burning over open water: head for land or a friendly ship, else fight to the end. No native-AI handoff.
FACTS used:
  - DLL v103zi 'fly' = per-frame autopilot (bf42ai.c FLY): the brain only picks the mode and the target; attitude is held in the DLL every frame
    from the live root matrix (the brain's V rows come every 0.5 s and carry no bank).
  - vehcal_bf1942.json (s8t1 CAL, the user flying): liftoff Corsair 30-33 m/s, SBD 27.2; Corsair climb 55-60 m/s, level >= 66, dive 74; SBD
    level 54.5, dive 80; zoom stall 7-13 m/s; dive-bomb runs released at 30-33 m / 64-67 m/s from 17-25 deg dives, a 77 deg dive from 191 m hit
    the water; pull-out 40-60 deg/s. Plane keys: elevator slot 1, ailerons slot 2, rudder slot 0, throttle slot 3, guns LMB (8), bombs RMB (23).
  - vehicles_<mod>.json: plane gun velocity (400 m/s for bf1942 planes), 'critical' HP (20 of 100 / 130) = burning below it [V data rule].
  - naval.json: carrier airplane supply depots (ship-local, along the flight deck centre line) = the rearm pass line.
  - The slot SIGNS are not known [U]: the DLL finds them (pitch on the deck run, roll + yaw at a safe height) and the brain keeps them per
    plane template in learned_calib.json (crew.cal keys '<tpl>|roll' / '|pitch' / '|yaw').
DESIGN [D]: mission per plane class - fighters (VTFighter) pursue the nearest enemy plane their team knows, else fly a combat air patrol over their
carrier / base; dive bombers (VTDiveBomber, VTBomber, VTLevelBomber) dive on the nearest known enemy ship (carrier first), else an enemy-held
control point, then fly a rearm pass over their own carrier deck. AIR TEST (airtest.txt): bots on carriers board planes first and one AIRTEST
line is logged per takeoff / dive / fight / rearm / bail and per sortie, plus an AIRTEST SUM line every 60 s."""
import json, math, os, time
from . import switches as _sw
from .vehicles import rocket_g   # v59z28: measured world gravity for the bomb drop
from .vehicles import HUNT_TYPES, aim_up as _aim_up   # s8t434
from .core import person_row   # s8t347
from . import taxisim   # s8t422 TAXI2
try: from . import strafefit as _sfit   # s8t498 STRAFEFIT
except Exception: _sfit = None
try: from . import speedup as _speedup   # s8t498 SPEEDUP
except Exception: _speedup = None
try: from . import runin as _runin   # s8t498 RUNIN
except Exception: _runin = None

def wrap(a): return (a + 180.0) % 360.0 - 180.0
def hd_of(dx, dz): return math.degrees(math.atan2(dx, dz))
def _clip_x(t, ylo, yhi, zlo, zhi):
    """v59z232 (rule at DECK_OBST): (x0, x1, z0, z1) of triangle t (9 floats, ship-local) cut to ylo <= y <= yhi and zlo <= z <= zhi, else None"""
    P = [(t[0], t[1], t[2]), (t[3], t[4], t[5]), (t[6], t[7], t[8])]
    for ax, lim, up in ((1, ylo, True), (1, yhi, False), (2, zlo, True), (2, zhi, False)):
        out = []
        for k in range(len(P)):
            a, b = P[k], P[(k + 1) % len(P)]
            ia, ib = (a[ax] >= lim) if up else (a[ax] <= lim), (b[ax] >= lim) if up else (b[ax] <= lim)
            if ia: out.append(a)
            if ia != ib:
                f = (lim - a[ax]) / (b[ax] - a[ax]); out.append(tuple(a[j] + f * (b[j] - a[j]) for j in range(3)))
        P = out
        if not P: return None
    return (min(p[0] for p in P), max(p[0] for p in P), min(p[2] for p in P), max(p[2] for p in P))

FLY_MS, FLY_EVERY_S, REP_EVERY_S = 1500, 0.2, 0.25   # [D] fly command hold / resend; flyrep poll
VROT_DEF, VTEST = 28.0, 22.0          # [D] rotation speed when vehcal has no liftoff speed; pitch sign test speed on the deck run - v59z12: 22 (s8t41: at 16-19 m/s the tail
                                      # was still lifting by itself and faked the result [V FLY lines]); the DLL also waits for pitch < 6 deg
TAKEOFF_FAIL_S = 45.0                 # [D] no 'ready' this long after the takeoff start = a failed takeoff
CAP_R, CAP_H, CAP_SPD = 350.0, 90.0, 55.0       # [D] patrol circle radius / height / speed
FIGHT_SPD, BULLET, FIRE_R, GATE_DEG = 70.0, 400.0, 300.0, 5.0   # s8t52: GATE_DEG is now the gate in METRES at the target (DLL v103zp: fire when off < atan(gate / dist); was 3 deg flat = 16 m at 300 m) [D]   # [D] pursuit speed, fire range (MG falloff [U]), fire gate
RUNWAY_M, RUNWAY_HALF_M = 220.0, 7.0   # [D] v59z34: ground take-off run checked on the walking grid (Zero / Corsair airborne after ~11 s)
# v59z105 (FACTS [V Guadalcanal co-op 2026-11-15, 3 rounds]: the Axis never flew its Zero - 8 sorties ended 1 s after boarding, 192 x 'no
# clear 220 m run within +-90 deg', the plane standing ON its spawner (2236,1303) at the spawner's heading 126. [V walking grid + height map
# + StaticObjects.con] the strip is flat, no object stands within 12 m of that line; the blocked cells 4-10 m to its right from 50 to 120 m
# are the foot of the hill beside the strip (steep ground is closed on the WALKING grid), a 6 m lane on the line is clear for 220 m. A wing
# 1.5 m above the ground passes over the foot of a slope; the corridor test cannot tell that from a wall.) A plane within SPAWN_LINE_M
# and SPAWN_LINE_DEG of its spawner pose takes the spawner's own line - the level designer's take-off line - when the lane RUNWAY_LANE_M
# either side of it is clear for RUNWAY_M; a plane anywhere else keeps the full corridor test [D].
SPAWN_LINE_M, SPAWN_LINE_DEG, RUNWAY_LANE_M = 5.0, 15.0, 3.0
SPAWN_TRUST_FAIL_N = 2   # [D] v59z196: failed take-offs from one spawner (terrain rule overridden) before the terrain rule holds again this brain session
TREE_RUN_M, TREE_TURN_DEG, TREE_GAIN_M, TREE_R_M, TREE_H_M, STRAFE_TREE_M, STRAFE_TREE_UP_M = 400.0, 30.0, 30.0, 3.0, 25.0, 150.0, 15.0   # [D] v59z116: see brainlib/tall.py (tree height is an ALLOWANCE [U])
AIR_EDGE_M, AIR_EDGE_S, AIR_EDGE_HOLD_S, AIR_EDGE_IN_M = 120.0, 6.0, 4.0, 300.0   # [D] v59z116: see Air.edge_guard
AIR_EDGE_LAG_S = 2.0       # [D] v59z168 edge_guard: roll-in / response time before the turn bites (the warning also covers the turn radius)
AIR_EDGE_LAG = {"VTLevelBomber": 4.0, "VTBomber": 4.0}   # v59z172 [V BF42AI.log FLY 3, C47 21:23: bank +29 -> -41 in 4.1 s, +45 -> +8 in 2.0 s = 17-19 deg/s,
#   level -> 50 deg ~2.8 s; the heading then lagged the bank ~1.5-2 s (92 -> 91 deg while bank -12..-41, then 7 / 11.5 deg/s); from the turn command
#   (dodge end 21:23:39.5) to a real heading change (21:23:44) ~4.5 s]: heavy types' response time; others AIR_EDGE_LAG_S
AIR_EDGE_BANK = {"VTLevelBomber": 30.0, "VTBomber": 30.0}   # [D] v59z168: bank assumed for the turn radius (heavy types); others AIR_EDGE_BANK_DEF
# v59z172: kept at 30 although the measured C47 radius is ~220-250 m [V s8t258; FLY 3 21:23 11.5 deg/s at bank -49]: in the offline flight sim calibrated
# on the 21:23 replay (DLL FLYTO law, roll inertia, 1.5 s heading lag) 45 left 57 m of margin and put 2 of 5 transport runs outside; 30 = the guard
# distance also covers the response the radius alone does not (scratchpad test_v59z172.py)
AIR_EDGE_BANK_DEF = 50.0   # [D] = the bank limit edge_guard's own FLYTO sends (p3 50)
# s8t372 EDGE TURN (USER Battle of Britain test 2026-12-08: 'The JU88s were not bombing but instead circling at high altitude doing nothing'. FACTS [V
# bf42brain.log 20:18-20:23]: every Ju88 dive on Clacton was cut by 'AIREDGE ... 486-990 m from the edge (crossing in 14-17 s)' - the guard gave the
# armed Ju88 (VTBomber, level-shipped) the C47's heavy turn (30 deg bank, 4 s roll-in = ~520 m radius + 220 m at 54 m/s); [V BF42AI.log FLY rows
# bots 6/7/12/18]: the Ju88s held |bank| p50 46-51 deg, turns at >= 35 deg bank had a radius of 270-281 m at 53-56 m/s). RULE [D]: the heavy model is
# for transports only (no driver weapon + passenger seats, air.is_transport); and every type's turn uses the bank it is SEEN to hold (p75 of
# |bank| above EDGE_LEARN_H, after EDGE_LEARN_N samples, within 30-50 deg). Switch edgelearn (0 = v59z196).
EDGE_LEARN_H, EDGE_LEARN_N = 30.0, 60
# s8t372 DIVEPROF (same test + replay 8h4sbcea4g.ndjson, tools/replaydive.py -> dive_profiles.json): human bombs that hit came from steep dives (Ju88A
# 51 deg / release 163 m / 99 m/s, Stuka 51 deg / 243 m, BF109 21 deg / 47 m / 71 m/s); the bots dived every type at 35 deg (28 under AA) from 80 m at
# 75 m/s and their 4 BF109 dives did no damage, the Ju88s never dived (edge turn). RULE [D]: a dive flies the type's human profile (angle, release
# height over the aim point, speed) - clamped, approach = release + DIVEPROF_RUN_M (under AA + DIVEPROF_RUN_LOW_M); the drop aim (v59z28) is kept.
# Switch diveprof (0 = one profile for every type).
DIVEPROF_MIN = 8; DIVEPROF_DEG = (20.0, 60.0); DIVEPROF_REL = (45.0, 250.0); DIVEPROF_SPD = (60.0, 105.0)
DIVEPROF_RUN_M, DIVEPROF_RUN_LOW_M, DIVEPROF_APP_MAX = 220.0, 120.0, 480.0
# s8t373 FIGHTPROF / FIGHTEVADE (USER 2026-12-08: 'check the fighters. Also, study how they evade when an enemy is attacking them'). FACTS [V replay
# 8h4sbcea4g + local 20:17 Battle of Britain, tools/replayfight.py -> fight_profiles.json]: 175 human bursts on planes, 105 hits - fire from <= 280 m
# (p80 of hit ranges; >= 450 m: 17 % hit), at 58 m/s closing 22 m/s (5 m/s once in range), 2.5 s bursts, 49 deg off the target's tail, 24 m above an
# enemy fighter (BF109 45 m, Mustang 63 m, Spitfire 41 m BELOW), 13 m below a bomber; [V bf42brain.log 20:22-20:23] the bots held 70 m/s whatever the
# range and fired 15 + 0 frames in two 50 s chases (23 plane-gun rounds in the round). 53 attacks on human fighters: after ~1 s (0.5-2) they broke
# hard (70-98 deg bank); level break: hit again 46 %, destroyed 23 %; descending break (-32 m in 4 s, +11 m/s): destroyed 0 %, hit again 82 %;
# climb 25 % / 50 %, no reaction 29 % / 59 %; turning away from the attacker 50 % hit again, into him 71 %.
# RULE [D] FIGHTPROF: a fighter's chase uses its type's attack profile (>= FP_MIN hits, else all fighters): full speed beyond FP_FAR_M, target speed +
# 'clos' (the closing speed of human bursts that hit) + FP_CLOSE_ADD outside the fire range, + 'clos' inside it, + min(clos, clos_lo) within FP_NEAR_M
# (no overshoot); guns from 'fire_r'; beyond FP_SETUP_M it flies to the learned height over /
# under its target first. Switch fightprof (0 = 70 m/s, 300 m, straight chase).
# RULE [D] FIGHTEVADE: an enemy fighter within the human attack range (att_r p90) inside the human angle off our tail (att_aot p75) with its nose on us
# (<= EV_NOSE_DEG), or a hit on our plane with an enemy fighter within EV_HIT_M, is noticed after a human reaction time (react p25-p75); then the plane
# flies the manoeuvre with the lowest 'destroyed + half hit again' (n >= MIN_N; dive needs EV_DIVE_H, climb EV_CLIMB_SPD) for EV_HOLD_S at the human
# bank, turning away from the attacker's side unless 'into' did better; never more than EV_MAX_S in a row (then EV_REST_S of fighting back at that plane).
# Switch fightevade (0 = no evasion).
FP_MIN, FP_FAR_M, FP_SETUP_M, FP_FULL_SPD, FP_MIN_SPD, FP_NEAR_M, FP_CLOSE_ADD = 8, 600.0, 500.0, 95.0, 45.0, 100.0, 15.0
FP_TS_MIN = 0.75   # s8t374: a head-on / crossing target counts at least this share of its speed
EV_NOSE_DEG, EV_HIT_M, EV_DIVE_H, EV_CLIMB_SPD, EV_HOLD_S, EV_MAX_S, EV_REST_S, EV_TURN_DEG, EV_DIVE_M, EV_CLIMB_M = 15.0, 600.0, 150.0, 50.0, 4.0, 12.0, 12.0, 110.0, 35.0, 80.0
EV_CLIMB_CHAIN_SPD = 60.0   # review s8t373: a climb right after another evasion leg needs this speed (humans lose 21 m/s in a 4 s climb)
# s8t374 DIVEAPP (USER Battle of Britain test 2026-12-08 21:26: 'Every plane bomb drop seemed to have missed'). FACTS [V BF42AI.log FLY 5 m4 rows,
# bf42brain.log AIRTEST DIVE ok]: 9 Ju88 dives, target hp unchanged in 8 (one -11 of 600); bot5 sortie 1: the DLL's own approach (mode 4 phase 0)
# climbed at 30-35 m/s, pitch +18 deg, from the airfield 1.1 km away and reached the dive-start height (304 m, target at 106 m) only 120 m short of
# Clacton_RadarTower - the dive needed 64 deg, the profile dives 52, so the plane was 45 m PAST the target when the bombs left at 222 m (pitch -37,
# 50 m/s, heading away); the BF109s reached the target before their height ('AIRRUNIN ... 24 m from it') and the AA killed them on the run-out.
# RULE [D]: the brain flies the dive approach itself (FLYTO, mode 2): an approach line from the plane's side of the target (turned in 20 deg steps
# until its far end lies inside the map); while the height still missing cannot be climbed (80 % of the type's learned climb) before the dive-start
# distance (approach height / tan dive angle), it climbs OUT along the line, then runs IN along it; the DLL dive (mode 4) starts only in the window
# (0.6-DIVEAPP_WIN x the dive-start distance, at most DIVEAPP_TOL_M below the approach height, heading within DIVEAPP_LINE_DEG of the target);
# reaching the window low / off the line = another climb-out, after DIVEAPP_MAX_RUNS the old DLL approach. Switch diveapp (0 = s8t373).
DIVEAPP_TOL_M, DIVEAPP_WIN, DIVEAPP_LINE_DEG, DIVEAPP_PAD_M, DIVEAPP_MAX_RUNS, DIVEAPP_TIMEOUT_S = 40.0, 1.35, 20.0, 150.0, 2, 200.0
DIVEAPP_TURN_M = 350.0
# s8t381 CCIP (USER BoB 23:25: 'every bomber dive and then bomb missed'; facts + DLL rules at v105y CCIP in bf42ai.c: all 20 Ju88 bombs landed 104-130 m
# past the target - the dive began too late to pitch over onto the dive line). RULES [D]: mode 4 sends the target's real height, the bomb gravity
# (rocket_g) and the stick size -> the DLL starts the dive by the pitch-over arc and releases on the solved impact point; the brain's own dive-start
# distance (run-in / approach checks) uses the same arc (dive_start_d); a dive the DLL aborts (phase 3, no bomb) is flown again (CCIP_RETRY dives,
# then the old release); stick = 3 bombs for racks of >= 6, 2 for 4-5, else 1; a stick rack re-arms after mag // stick dives. Switch ccip.
DIVE_PITCH_RAD, CCIP_RETRY = 0.30, 2
# s8t382 CLIMBORBIT (USER quick test 23:55: 'JU88s seem to do a big loop on take off instead of just heading to their targets'. FACT [V bf42brain.log
# 23:56:28-23:58:09, bot6]: lift-off 924 m from Clacton, 65 m below the wanted 383 m -> DIVEAPP climb-out on bearing 189 to 1200 m out = back past the
# Axis field toward the south edge; AIREDGE turned it 5 times; first dive 100 s after take-off). RULE [D]: a dive approach that must climb heads for
# a circle of ORB_R_M on the approach line short of the target (DIVEAPP window + ORB_R_M out, clamped AIR_EDGE_M + ORB_R_M + ORB_EDGE_PAD_M
# inside the map) and climbs round it; the run-in starts from there once the height is makeable (the DIVEAPP rules). Switch climborbit.
ORB_R_M, ORB_EDGE_PAD_M, ORB_LEAD_DEG = 300.0, 100.0, 50.0
# s8t382 ROTATE + DIVEH (USER: 'They loiter above enemy AA for far too long instead of picking a new target'. FACTS [V bf42brain.log 23:56-00:00]: 29
# DIVEAPP climb-outs for 11 dives (the CCIP dive start lies farther out, so planes reached the window 'too low' and went round again near the target);
# every Axis bomber on Clacton (OBJFOCUS nearest, held 240 s; an aborted dive came straight back at it). RULES [D]: a target a plane dived on (or
# aborted on) is skipped in its next picks for ROTATE_S unless it is under ROTATE_FINISH of its hp or is the only one (objmode.bomb_pick); the
# dive approach needs max(release + DIVEH_OVER_M, DIVEH_FRAC x the profile's height) over the target, not the whole profile height (the CCIP dive
# releases on the impact point from any height above relH). Switches rotate / climborbit.
ROTATE_S, DIVEH_OVER_M, DIVEH_FRAC, DIVEH_LINE_DEG = 180.0, 70.0, 0.7, 45.0
# s8t383 DIRECT (USER 2026-12-09 test: 'axis planes, especially bombers, still take off and circle their airfield instead of going straight for enemy
# targets'; 'JU88s wait too long between bombing targets ... as quickly as possible'. FACTS [V bf42brain.log 00:13-00:17]: target pick -> first release
# 80-133 s per Ju88 (bot7 AIRDIVE 00:14:40, release 00:16:53); bot5 AIRCLIMB circle at (520,544) then AIREDGE x4 (out of the map at (-46,1136)) and 'DIVE ->
# map edge' at the target itself (508 m from the north edge, crossing in 10 s); the Axis field is ~900 m from Clacton, a Ju88 gains ~80 m on that line
# (learned climb 0.15) - the profile wants 383 m). RULES [D]: no DIVEAPP climb-out / circle - the dive goes to the DLL at once, its profile cut to the
# height the plane will have at the dive start flying straight in (DLL phase 0 climbs at up to 20 deg): approach = that height (>= DIRECT_MIN_H),
# dive angle x sqrt(height ratio) (>= DIRECT_DEG_MIN), release x ratio (>= DIRECT_REL_MIN) - the CCIP release solves the impact from any of them;
# inside the start distance too low or off line -> straight on PASS_M climbing, then back in (no orbit over the target); the edge guard leaves a
# diving plane alone (DLL phases 1-2) unless it is already inside the edge margin. Switch direct (0 = s8t382 approach).
# + USER 2026-12-09 mid-task: 'Ju88s also dont need as much height all the time. They can bomb from much lower altitudes' (FACT [V dive_profiles.json]: human
#   radar-tower hits from 49-263 m over it at -18..-70 deg): the approach is capped at DIRECT_CAP_H whatever the profile (Ju88 383 -> 200 m: dive 37 deg,
#   release 85 m) and goes as low as DIRECT_MIN_H.
DIRECT_MIN_H, DIRECT_CAP_H, DIRECT_DEG_MIN, DIRECT_REL_MIN, PASS_M, PASS_CLIMB_DEG = 70.0, 150.0, 20.0, 35.0, 700.0, 15.0   # s8t384: was 80 / 200 / 20 / 55
# s8t384 LOWRUN + REATTACK + NOBAIL (USER BoB test 00:23: 'JU88's still missed most of their strikes, and still took too long between targets'; 'I took a JU88
# for a quick run to show how quick and low you can bomb'; 'AI pilots shouldn't bail out on Battle of Britain'. FACTS [V replay_20261209-002326]: the USER's
# Felixstowe run released 28-43 m over the tower in a 19-28 deg dive at 64-66 m/s (fall ~1 s), the tower lost 34 + 10 + 22 hp - the same per bomb as the
# bots' good sticks (32 + 41, 23 + 41); [V vehcal_bf1942.json s8t1 CAL] his carrier runs: 30-33 m / 64-67 m/s from 17-25 deg dives. [V bf42brain.log]: only
# 2 Ju88 sticks in 11 min - 8 CCIP aborts each sent the plane to a far target (ROTATE), most died on the way; [V DLL] dives never started (v106a)).
# RULES [D]: approach capped at 150 m, release down to 35 m (the USER's run); an aborted dive goes straight on PASS_M climbing and comes back in on the SAME
# target (CCIP_RETRY passes, then ROTATE); a ROTATE pick is the damage-weighted NEAREST other target (objmode.bomb_pick), not the team focus; on the
# NOBAIL_KEYS maps a burning plane's pilot stays in and keeps attacking (no bail-out). Switches direct / reattack / nobail.
NOBAIL_KEYS = ("battle_of_britain",)
# s8t390 FIGHTKEEP (USER BoB test 2026-12-10: 'Allied spitfires/fighters in general, do not seem very good at shooting down enemy bombers/enemy planes.
# Majority of allied kills are AA'. FACTS [V bf42brain.log 00:26-00:30]: 2 'AIRTEST FIGHT' Spitfire results, both 'fire frames 0'; bot16 pursued a Ju88
# 168 m -> 'AIRAVOID ... Ju88A 149 m, closest 25 m -> climbs away' = from its OWN target, then from a friendly Spitfire; [V code] avoid() skipped
# nothing, and the DLL gun gate is GATE_DEG 5 m at the target for every class (a Ju88 spans ~20 m)). RULES [D]: (a) a pursuing fighter ignores its
# own target in the collision test while the closest approach stays >= FIGHTKEEP_TGT_R, and friendly planes >= RUNKEEP_AV_R (as a dive);
# (b) the gun gate is FIGHTKEEP_GATE by the target's class (fighters 7 m, bombers 10 m). Switch fightkeep.
FIGHTKEEP_TGT_R = 8.0
FIGHTKEEP_GATE = {"VTFighter": 12.0, "VTDiveBomber": 15.0, "VTBomber": 18.0, "VTLevelBomber": 18.0}   # s8t392 [V replay_20261210-012347]: 46 Spitfire gun bursts in 5 min (56 pursuits), all at 120-300 m, 16 hp on BF109s - wider (was 7 / 9 / 10 m)
try: FIGHTKEEP_ON = _sw.flag("fightkeep", True)
except Exception: FIGHTKEEP_ON = True
# s8t391 SALVO (USER BoB test 2026-12-10: 'I didn't come in on the ideal angle, so I dropped all 6 bombs ... bombers should do this. If they can drop
# multiple bombs, drop them all ... Instead of pulling out of un optimal dives and angles, just drop all your bombs'; 'Some BF109's pulled out of
# their airfield attacks ... just have them drop anyway. They have a lot of ammo - use it' - radar stations, factory, vehicles too; 'BF109's bombed
# already destroyed Spitfires'. FACTS [V bf42brain.log 01:04-01:11]: 19 AIRPASS (lined up 1-12 deg off but 38-45 m over the target, 'dive needs
# 50-70' -> straight on 700 m and back), AIRCCIP 'no bomb solution in the dive' aborts; [V vehicles_bf1942] BF109BombRack mag 15; 4 BF109s took the
# same parked Spitfire in 27 s, the dive kept its point after the plane died). RULES [D]: (a) every CCIP dive sends the bombs left (fly arg 18):
# the DLL (v106d) drops them all, pulling up at once, where it used to abort; (b) a plane inside the dive-start distance, lined up (heading off
# <= SALVO_DEG) but too low for its dive (>= SALVO_MIN_H over the target), runs in with its release height lowered to hT - SALVO_REL_BELOW (>=
# SALVO_REL_MIN) and drops the whole load at its release (arg 19) instead of the climbing pass; (c) a rack the brain counts empty (st bl) re-arms;
# (d) a runway raid's dive ends when its parked plane dies / burns / rolls, and the raid prefers a parked plane no other fighter dives on
# (+SALVO_CLAIM_M). Switch salvo.
SALVO_DEG, SALVO_MIN_H, SALVO_REL_BELOW, SALVO_REL_MIN, SALVO_MAX, SALVO_CLAIM_M = 25.0, 25.0, 12.0, 12.0, 20, 600.0
try: SALVO_ON = _sw.flag("salvo", True)
except Exception: SALVO_ON = True
# s8t392 SITEGRESS (USER BoB test 2026-12-10: 'planes shouldn't have to climb 700 meters after an attack. Ideally, they climb based on their
# situations (i.e. high or low to avoid flak, fighters, lock onto new targets and attack them quicker, etc)'. FACTS [V bf42brain.log 01:24-01:29
# + replay_20261210-012347]: 21 BF109 sorties died, 19 of them before any dive, in phase dive at h 30-118 m and 29-44 m/s - climbing toward
# DIRECT_CAP_H on the approach; damage to BF109s: AA_Allies guns 1263 hp, the radar towers' AA 811 hp, Spitfire guns 16 hp; the pass flew
# RUNKEEP_PASS_M straight ahead and climbed to the full approach height; the egress flew straight ahead >= EGRESS_M climbing). RULES [D], from the
# known enemy AA (aa_map: map guns, guns that fired at the team's planes) and enemy fighters within SIT_FTR_M:
# (a) EGRESS: once the pull-out is done (path >= -2 deg, h >= EG_LOW_H), every SIT_EVERY_S the heading is picked from the plane's heading +-30 deg
#     steps to +-150 (sit_heading: SIT_LOOK_S s flown at SIT_BANK, cost = AA seconds x SIT_AA_W + turn / 90 x SIT_TURN_W + map edge + distance to
#     the next attack's set-up ring x SIT_GOAL_W); with fighters near or AA on that path it holds SIT_LOW_H over the ground (low, fast), else it
#     climbs as before; it ends after SIT_EG_MIN_M when the path ahead is clear of AA and fighters (was EGRESS_M);
# (b) PASS: the go-round point lies on the sit_heading pick (goal = the same target's set-up ring), SIT_PASS_MIN..RUNKEEP_PASS_M out, and climbs
#     only to the release + SIT_PASS_UP (threatened) or + SIT_PASS_UP_FREE (clear), never above the approach height;
# (c) APPROACH: a straight-in dive whose line to the target crosses known AA (or a plane slower than SIT_SPD_MIN) climbs to SIT_AA_CAP_H at most.
# Switch sitegress.
SIT_LOOK_S, SIT_BANK, SIT_AA_W, SIT_TURN_W, SIT_GOAL_W, SIT_EVERY_S = 8, 50.0, 1.5, 1.0, 1.0, 2.0
SIT_FTR_M, SIT_LOW_H, SIT_EG_MIN_M, SIT_PASS_MIN, SIT_PASS_UP, SIT_PASS_UP_FREE, SIT_AA_CAP_H, SIT_SPD_MIN = 700.0, 45.0, 250.0, 250.0, 45.0, 100.0, 90.0, 50.0
try: SITEGRESS_ON = _sw.flag("sitegress", True)
except Exception: SITEGRESS_ON = True
# s8t393 ESCORT (USER BoB 2026-12-10: 'the BF109s on this map should be engaging in aerial combat to defend themselves, those bombing, the JU88s,
# etc.' FACTS [V code]: OBJPRESS cleared the foe list of an attacking fighter that still had bombs ('the bomb first: no chase'), and a fighter in
# phase 'dive' (the whole run-in, up to ~1200 m) never looked at enemy planes; only fight_evade reacted, to an attacker on its own tail).
# RULES [D] for a fighter: (a) with bombs, the foe list keeps the enemy planes within ESC_SELF_M of it, or within ESC_GUARD_M of a friendly
# airborne bomber / diving or bombing plane and ESC_REACH_M of it, nearest to it or to that friend first - it fights them, then bombs;
# (b) on a dive's run-in (no release yet, DLL not diving) farther than ESC_COMMIT_M from its target, every ESC_EVERY_S such a foe ends the
# run-in (AIRESCORT) - the next mission choice pursues it; inside ESC_COMMIT_M it drops first (salvo), the egress fights. Switch escort.
ESC_SELF_M, ESC_GUARD_M, ESC_REACH_M, ESC_COMMIT_M, ESC_EVERY_S = 500.0, 600.0, 1500.0, 450.0, 2.0
try: ESCORT_ON = _sw.flag("escort", True)
except Exception: ESCORT_ON = True
# s8t394 EDGEHARD (USER BoB 2026-12-10: Ju88s 'would fly toward the factory, and then peel off to the right before reaching the factory or
# dropping bombs nearly every run'; 'The edge guard should be more liberal - just make the planes slow down, bank, and turn harder to get out of
# the map boundary. They shouldn't be as conservative with their avoidance distances'. FACTS [V bf42brain.log 01:44-01:49]: OBJPLAN factory;
# every Ju88 run 'AIREDGE ... 537-559 m from the edge of the map (crossing in 10 s), was DIVE (dive on Factory) -> back to (1200,1139)' ~200 m
# short of the Factory (1228,1728) = 320 m from the north edge; the turn model: RUNKEEP bank 35 at full speed (55 m/s: radius ~440 m) + 2 s lag +
# AIR_EDGE_M 120). RULES [D] for every non-transport plane: the edge turn is flown at EDGEHARD_SPD with EDGEHARD_BANK (was CAP_SPD, bank 50); the
# warning distance assumes that turn (radius at the mean of the speed and EDGEHARD_SPD), EDGEHARD_LAG roll-in and an EDGEHARD_M margin; a dive's
# run-in (DLL phase 0) at a target >= the margin inside goes on while the edge lies more than EDGEHARD_POST_M beyond the target and the plane heads
# within 30 deg of it. Switch edgehard.
EDGEHARD_BANK, EDGEHARD_SPD, EDGEHARD_LAG, EDGEHARD_M, EDGEHARD_POST_M = 60.0, 45.0, 1.0, 60.0, 150.0
# s8t440 REALBORDER (USER Essen 2026-12-13: 'the C47 flew out of bounds and blew up, despite being able to turn sharper and avoid that'). FACTS [V
# bf42brain.log + FLY lines, brainlib/bounds.py]: (1) the game's border is not the combat area rectangle but also all ground painted with material 7
# (Essen 72 % of the map) - three C47 crews died in unhurt planes 14-16 s after crossing it, 130-300 m inside the rectangle the guard knew; (2) C47
# bot22 was banked 41 deg left toward the factory at (404,1026) when the guard, whose turn model starts wings level, turned it right: 6 s of roll
# reversal straight at the border (simulated from the real bank: left keeps 142 m, right goes 78 m out for 9 s). RULES [D] with a known border
# (self.bnd): the guard asks every tick whether a turn begun BND_LOOK_S from now, either way, from the bank the plane has, still keeps BND_M inside;
# while one does, the mission flies on (late, steep turns - USER 2026-12-10); else it turns the side that stays inside (the side it already banks to
# costs no reversal) at BND_SPD; a turn that would go out gets the steeper BND_STEEP bank above BND_STEEP_H. Attack runs (modes 4 / 5) and chases
# may cross the border for BND_OUT_S / BND_OUT_CHASE_S: the game counts 10 s before it hurts anybody. Routes, pass ends, entries and escapes are
# kept inside the same border. Switch realborder (0 = the rectangle and the old turn model).
BND_M, BND_PT_M, BND_LOOK_S, BND_STEEP_H, BND_OUT_S, BND_OUT_CHASE_S = 30.0, 120.0, 1.0, 60.0, 5.0, 3.0
BND_BANK, BND_STEEP, BND_ROLL, BND_SPD = (50.0, 60.0), (62.0, 70.0), (18.0, 40.0), (42.0, 45.0)   # (transport, other): bank / steep bank (deg), roll rate (deg/s; C47 17-23 [V FLY]), speed (C47 held bank 50 at 36 m/s [V FLY])
try: REALBORDER_ON = _sw.flag("realborder", True)
except Exception: REALBORDER_ON = True
# s8t441 BORDERVIA (switch bordervia): a goal behind out-of-bounds ground is flown round it (bounds.via) instead of straight on until the guard turns the plane
try: BORDERVIA_ON = _sw.flag("bordervia", True)
except Exception: BORDERVIA_ON = True
try: EDGEHARD_ON = _sw.flag("edgehard", True)
except Exception: EDGEHARD_ON = True
# s8t394 VARYPATH (USER BoB 2026-12-10: 'Axis planes seem to come in on the same predictable path everytime, making them easy targets especially
# for flak'. FACT [V code]: a dive flew straight from wherever the plane was (the airfield) at the target - the same line through the same flak).
# RULES [D]: at a dive's start the run-in entry is picked on a ring of VP_RIN (>= VP_RIN_MIN, the DLL start distance + VP_RIN_ADD) round the target,
# every 30 deg: cost = known-AA seconds on the run-in + VP_EXIT_M exit x VP_AA_W + on the leg there x VP_LEG_AA_W + leg length / VP_LEN_M + exit
# beyond the map 6 + a leg passing within 0.8 ring of the target 8 + VP_REPEAT_W per entry of the team on this target within VP_MEM_S (the same bearing) +
# random 0..VP_RAND; the plane flies there (mode 2, SIT_AA_CAP_H high when AA is on the way, else the approach height capped at DIRECT_CAP_H), then
# runs in; the leg ends within VP_DONE_M of the entry or after VP_MAX_S. Switch varypath.
VP_RIN_MIN, VP_RIN_ADD, VP_EXIT_M, VP_AA_W, VP_LEG_AA_W, VP_LEN_M, VP_REPEAT_W, VP_MEM_S, VP_RAND, VP_DONE_M, VP_MAX_S = 400.0, 200.0, 300.0, 1.0, 0.5, 500.0, 3.0, 120.0, 3.0, 150.0, 60.0
try: VARYPATH_ON = _sw.flag("varypath", True)
except Exception: VARYPATH_ON = True
# s8t395 VARYPATH (b) (USER 2026-12-10: 'Make sure this applies to C47/transport plane logic as well, and fighters for that matter'). FACTS [V code]:
# fighters' bomb dives already took path_entry (any dive); their STRAFE runs flew straight at the target; the transport route (trans_route) took
# the cheapest of TRANS_ENTRY_N entries round the drop point every time. RULES [D]: (1) a strafe run flies a path_entry leg first (ring from the
# strafe profile; the run's STRAFE_MAX_S clock starts at the entry); (2) a transport's FIRST route plan of a sortie adds to each entry's run cost
# VP_TR_REPEAT_M per entry of its team at that drop point within VP_MEM_S (same entry) + random 0..VP_TR_RAND_M, kept for the sortie's re-plans.
VP_TR_REPEAT_M, VP_TR_RAND_M = 400.0, 300.0
# s8t396 FROLE (USER BoB 2026-12-10: 'The axis seem quite ineffective - they didnt take out a single target nor did a BF109 get a kill'. FACTS
# [V bf42brain.log 13:34-13:43 + replay_20261210-133329]: Felixstowe hit 8 times (35-250 hp) and repaired back to 600 between single Ju88s;
# BF109s: 115 AIRRUNWAY-HIT starts, 109 AIRESCORT run breaks, 120 pursuits with 0 gun frames (FIGHT 'fire frames 0'), BF109BombRack fired twice,
# 34 BF109 sorties dead; within 280 m of a Spitfire the BF109's nose was within 10 deg of it in 3 % of samples (median 104 deg) - the
# Spitfire usually behind it). RULES [D] for the attacking team's fighters on an objective map: every FROLE_ESCORT_EVERY-th bot (bot index) is
# an ESCORT - guards the bombers (escort rules), strafes the repairers, flies the runway raids, keeps its bombs for those; the others are
# BOMBERS - they bomb the focus target and break a run (or skip it) only for an enemy plane within FROLE_SELF_M of them; no runway raids.
# Switch frole.
FROLE_ESCORT_EVERY, FROLE_SELF_M = 3, 250.0
try: FROLE_ON = _sw.flag("frole", True)
except Exception: FROLE_ON = True
# s8t396 INTRUDER (USER BoB 2026-12-10: 'If Axis players parachute onto the allied island, allied infantry/planes should target them I.e. if they
# man an AA gun and start shooting down spitfires. This same behavior should be replicated on the axis island'). FACT [V replay]: a team-1
# soldier fired the Allied AA gun at (1716,1683) 340 times at Spitfires; no Allied bot went for him. RULE (fighter side) [D]: a fighter with no
# enemy plane to fight strafes an intruder on its own team's ground (objmode.intruder_target, rules there), checked every INTR_AIR_EVERY_S.
INTR_AIR_EVERY_S = 6.0
try: INTRUDER_FL = _sw.flag("intruder", True)
except Exception: INTRUDER_FL = True
# s8t397 RWYKEEP (USER BoB 2026-12-10: 'BF109s would come in on runway raids and pull up without firing or dropping a bomb'. FACT [V bf42brain.log
# 13:34-13:43]: 108 of 115 AIRRUNWAY-HIT runs ended in 'AIRESCORT ... leaves its run on parked Spitfire - fights Spitfire 1048 m away (542 m from
# our Ju88A)', most within 2 s of the start). RULES [D]: a runway raid's run breaks only for an enemy plane within FROLE_SELF_M of the raider;
# an escort starts a raid only while no enemy plane threatens it or a friendly bomber (esc_foes empty). Switch rwykeep.
try: RWYKEEP_ON = _sw.flag("rwykeep", True)
except Exception: RWYKEEP_ON = True
# s8t397 BNZ (USER BoB 2026-12-10: 'Yes add it' - boom-and-zoom for the BF109s. FACT [V replay_20261210-133329]: within 280 m of a Spitfire the
# BF109's nose was on it (< 10 deg) 3 % of the time, median 104 deg - out-turned in every fight, 0 gun frames in 120 pursuits). RULES [D] for a
# BNZ_TYPES fighter chasing an enemy plane: (1) below BNZ_ALT over it -> no turning fight: climb (full speed, BNZ_CLIMB_DEG, flatter under
# BNZ_MIN_SPD) - away from it when it is within BNZ_NEAR_M, else toward its position BNZ_ALT + 40 m up; (2) at or above BNZ_ALT - 20 m (or
# already lined up close: < 150 m, nose < 30 deg) -> ATTACK: the normal pursuit dives on it with the guns; (3) the attack ends - closer than
# BNZ_BREAK_M, nose more than 100 deg off it (overshot), BNZ_ATTACK_S long, or 30 m+ below it within 300 m - in a ZOOM: straight on along
# the own heading, climbing BNZ_ZOOM_UP over the higher of the two, BNZ_ZOOM_S, then (1) again. fight_evade (an enemy on the tail) comes first.
# Switch bnz.
BNZ_TYPES = ("bf109",)
# s8t429 NOSEAIM + HELISLASH (USER 2026-12-12: 'Planes don't seem able to shoot enemy helicopters. They miss nearly every shot'). FACTS [V replay
# 20261212-112636 + FLY lines]: 25 s of plane fire at helicopters all round in 0.1-0.6 s bursts, median miss ~10 m; the one steady burst (6.2 s from behind,
# 2.3 m) took 227 of 355 hp; the gun gate on a helicopter was 18 m (its type is VTBomber); the jets chased a 25 m/s target at 45 m/s in 60-75 deg of bank.
# RULES [D]: (a) NOSEAIM - every pursuit (fly mode 3) sends stk 1: the DLL (v106k) steers the nose onto the lead point; the lead uses the plane's own
# gun's muzzle speed. (b) HELISLASH - a plane attacks a helicopter in straight runs: in at HS_SPD, guns from HS_FIRE_M with a gate of HS_GATE_M, off at
# HS_BREAK_M climbing over it, straight on to HS_OUT_M (HS_OUT_S at most), turn back. Offline model with the real DLL code: hits a minute 0.2 -> ~100.
# s8t434 STRAFEAIM / FWDWPN / SNAPSHOT / PARAKEEP (USER 2026-12-12: 'Most tanks still seem to miss their targets, same with planes'). FACTS [V replay
# 20261212-172633, 20 min EoD_Operation_Hastings; DLL v106l notes at flyLead]: (a) 6 of 10 gun runs on ground targets fired nothing, all three of the
# Skyraider's; MiG bursts at planes passed a median 1-5 m off, about 1 m LOW; (b) fire slot 23 was always taken for a bomb rack: 16 planes / helicopters of EoD, 24 of
# FH, 2 of XPack2 have rockets or cannons there - 'dropped' MiG-21 / MiG-17R rockets landed 24-86 m off, the MiG-17's 37 mm shells 94-112 m; the F4 of the USAF
# carries no bomb at all and flew only 'dive attacks' with it; (c) F4 / Skyraider (VTDiveBomber) never shot at an enemy plane; (d) four fighters of the
# round were thrown away for paratrooper drops (map record 4 captures of 20). RULES [D]: (1) STRAFEAIM: a gun run steers the nose onto a led aim point,
# AIM_UP_AIR m high; offline flight model: runs without a shot 30 of 40 -> 0 of 40 (30 deg off at the start), rounds within 1.5 m 20 -> 93 %. (2) FWDWPN: a
# slot 23 weapon of FWD_MIN_V m/s or more with at least 2 rounds shoots forward: fired by its own lead and gate in fights and gun runs, no dive bombing
# with it; a plane with no real bomb fights like a fighter; rockets / cannons that hurt armour are flown at tanks too. (3) SNAPSHOT: a dive / torpedo bomber
# with guns takes an enemy plane or helicopter SNAP_M ahead within SNAP_DEG for SNAP_S, then goes on. (4) PARAKEEP: on a map with a poor drop record an
# armed plane makes one paratrooper drop per team and round. Switches strafeaim, fwdwpn, snapshot, parakeep.
STRAFEAIM_ON = _sw.flag("strafeaim", True); FWDWPN_ON = _sw.flag("fwdwpn", True); SNAPSHOT_ON = _sw.flag("snapshot", True); PARAKEEP_ON = _sw.flag("parakeep", True)
AIM_UP_AIR, FWD_MIN_V, SNAP_M, SNAP_DEG, SNAP_S, SNAP_PAUSE_S, SNAP_H, SNAP_DIVE_M = 0.9, 60.0, 450.0, 45.0, 8.0, 10.0, 45.0, 550.0
# s8t436 DOGAIM (USER 2026-12-13, Op Hastings: 'AI Planes still seem to struggle to hit air targets ... I went in a straight line a couple of times and the Mig's on
# my tail couldn't hit me'). FACTS [V replay of that round, 150 shots of the MiGs behind the player]: the rounds leave exactly along the nose, the nose stayed
# 0.7-2.6 deg beside the led aim point for 2-3 s at a time; the real C law flown offline behind the recorded track shows the same: in a 50 deg bank the fine
# aim asked the elevator alone and left 2-3 deg sideways (25 % hits on the track, 14 % behind a gentle turn). RULE (DLL v106m, fly field 'dog', switch
# dogaim): the bank takes the error above / below the nose too, half the target's acceleration x time^2 goes into the lead, the rudder closes the rest
# (offline: 43 % and 89 %). 0 = the s8t434 law.
DOGAIM_ON = _sw.flag("dogaim", True)
NOSEAIM_ON = _sw.flag("noseaim", True); HELISLASH_ON = _sw.flag("helislash", True)
HS_SPD, HS_FIRE_M, HS_GATE_M, HS_BREAK_M, HS_HARD_S, HS_OUT_M, HS_OUT_S, HS_RUN_S, HS_UP_M = 70.0, 380.0, 6.0, 140.0, 2.2, 600.0, 9.0, 20.0, 35.0
# s8t444 HELICLOSE (USER 2026-12-14 Charlie Don't Surf: 'Planes still can't seem to hit helicopters'). FACTS [V replays 20261212-112636, 20261212-233200,
# 20261214-205457 - session scratchpad hitgeo.py / planelead.py / migdmg.py]: every plane-gun hit on a helicopter that did real damage (15, 107, 50, 30,
# 13.6 hp) came from 30-134 m; every one from 150-285 m did 0.1-1.9 hp (37 mm proximity bursts beside it); in the 20:54 round 286 MiG rounds passed within
# 3 m of the led point (mostly 160-300 m) for 3.7 hp in all, while the same planes' rounds at planes hit (~24 hits for 232 such rounds). The HELISLASH run
# fired from HS_FIRE_M 380 m and broke off at HS_BREAK_M 140 m - all its fire in the band that never hit, none in the band that did. RULE [D] (switch
# heliclose): fire from 170 m, break at 60 m (climbing over it, as before), in at 55 m/s (longer in the hit band); 0 = the s8t429 numbers.
if _sw.flag("heliclose", True): HS_SPD, HS_FIRE_M, HS_BREAK_M = 55.0, 170.0, 60.0
BNZ_ALT, BNZ_CLIMB_DEG, BNZ_MIN_SPD, BNZ_NEAR_M, BNZ_BREAK_M, BNZ_ATTACK_S, BNZ_ZOOM_UP, BNZ_ZOOM_S = 80.0, 15.0, 50.0, 400.0, 80.0, 8.0, 120.0, 6.0
# s8t398 (r1 14:23:06 'attack from -30 m, 74 m, nose 21 deg off' -> 'passed him' the same second): 'passed' = within BNZ_BREAK_M AND the foe
# more than 60 deg off the nose (a close attack that is still lined up keeps firing). The air INTRUDER strafe is not for 'bomber' role fighters.
# s8t399 (BoB 14:55-15:12: 56 BNZ attacks, BF109Guns 70 bursts all round, FIGHT 'fire frames 0'; 14:57:24 'attack from +90 m, 571 m, nose 84 deg
# off' - begun far out and ended by the 8 s limit before the guns came to bear): the attack begins only within BNZ_START_M (above it: the
# climb leg keeps it over the foe), limit BNZ_ATTACK_S 10.
BNZ_START_M = 400.0; BNZ_ATTACK_S = 10.0
# s8t399 FLAKSUP (same round: Allied AA guns did 5522 hp to Ju88s, 1976 to BF109s - most from the ring round the Factory (1300,1800) 1183,
# (1250,1700) 1093, (1150,1700) 843; 27 of 34 Ju88 sorties ended in the dive). RULES [D]: an ESCORT (frole) fighter, every OP_REP_EVERY_S, strafes
# the gunner of an enemy gun that fired at its team's planes within FLAKSUP_S, within FLAKSUP_M of the team's focus target (any enemy target
# when there is none), the nearest one no other escort took in the last FLAKSUP_CLAIM_S - before the repairers. Switch flaksup.
FLAKSUP_S, FLAKSUP_M, FLAKSUP_CLAIM_S = 60.0, 600.0, 20.0
try: FLAKSUP_ON = _sw.flag("flaksup", True)
except Exception: FLAKSUP_ON = True
# s8t401 REPAIRSUP (BoB 15:34-15:51: Clacton down 15:36, West Harwick 15:40, then East Harwick took 49 dives in 11 min and never fell - hp
# 600 -> 303 -> 581 in a minute, 20 'REPAIR end ... full', 8 repair-engineer spawns there; only 16 strafes on soldiers, 1 flak strafe: the
# escorts' guard list fell back to every enemy plane ('esc_foes(...) or foes'), so an escort never had a free moment). RULES [D]: (a) an escort
# with an empty guard list has no foes (it strafes flak / repairers); (b) a fighter or dive bomber whose egress after a release on an objective
# target ends while that target is damaged, with gun ammo and no enemy plane within FROLE_SELF_M, strafes the nearest known soldier at a target
# (the repairers) before it flies home (AIRREPSUP). Switch repairsup.
try: REPAIRSUP_ON = _sw.flag("repairsup", True)
except Exception: REPAIRSUP_ON = True
# s8t402 BIGRACK (USER 2026-12-10: 'the bf109 shouldn't return to rearm as it has like 15 bombs' ... 'a bf109 can only drop 1 at a time, and
# JU88 6 at a time'. FACTS [V replays 20261210-145519 / -153432]: every BF109BombRack release was ONE bomb (19 + 13, no plane ever 2 in a pass);
# Ju88ABombRack sticks of 3-6 bombs 0.26 s apart; vehicles_bf1942.json BF109BombRack mag 15 rof 0.2 (one bomb per 5 s), Ju88 rof 4; the DLL
# 'bombs' counter counts button presses. The brain booked a BF109 run as a stick of 3 and a salvo as all 15 -> 'rack empty', home to rearm
# with 14 bombs). RULES [D] for a SLOW rack (rof < SLOWRACK_ROF bombs/s): one bomb per run and per salvo, runs per load = the magazine (the
# rearm after the last bomb only). Faster racks as before. Switch bigrack.
SLOWRACK_ROF = 1.0
# s8t403 RELOADRACK (USER 2026-12-10: 'The JU88 is like the BF109 where it carries more bombs than the 6 it has armed, so after a pass it
# shouldn't head back to rearm'. FACTS [V Maps/Battle_of_Britain/vehicles_level.json]: Ju88ABombRack mag 6, reload 10 s, rof 4; [V replays
# 20261210-141509 .. -153432]: Ju88s dropped 12 bombs in 2 passes 20-40 s apart with no landing (planes 4952, 5377, 3139, 4001, 1450) - the
# magazine refills in flight; 22 of 114 Ju88 lives made a second pass, most went home after their 6). RULES [D] for a rack whose magazine
# reloads (reload >= RELOADRACK_MIN_S): every pass drops the whole magazine (the stick = mag: Ju88 6), the magazine counts as full again at
# the next pass, and an empty magazine never sends the plane home to rearm. Switch reloadrack.
RELOADRACK_MIN_S = 1.0
# s8t404 AAHIGH (USER 3 BoB rounds 16:08-16:59: Axis lost all three on tickets, 1 / 2 / 3 towers destroyed; 59 of 98 Ju88 and 164 of 190 BF109
# sorties made no complete dive - Ju88s mostly died IN the dive ~40 s after spawning. FACTS [V replay_20261210-160842]: radar-tower AA did
# ~14400 hp to Ju88s, AA_Allies ~6700, Spitfires ~3100; AA damage to Ju88s within 300 m of a gun per 100 position samples by height over the
# ground: 0-50 m 162, 50-100 m 64, 100-150 m 77 (none flown higher) - the lowest band is 2.5x deadlier, and the planes spent 9051 samples
# there: the 'low and fast' egress (SIT_LOW_H 45), releases at 35-50 m, pull-outs to 20-37 m). RULES [D]: (a) an egress away from AA flies
# at AAH_EG_H or higher (SIT_LOW_H only when the threat is fighters alone); (b) an approach across AA is capped at AAH_APP_CAP_H (was
# SIT_AA_CAP_H 90); (c) a bomber's (not fighter / dive bomber) release is no lower than AAH_BOMBER_REL (below the approach by 20 m at least).
# Switch aahigh.
AAH_EG_H, AAH_APP_CAP_H, AAH_BOMBER_REL = 90.0, 140.0, 70.0
# s8t405 (BoB 17:05-17:38 on s8t404: worse - 50 of 58 Ju88 sorties no completed dive, 1 tower per round; near AA the Ju88s still flew 0-100 m
# (9491 of 11122 samples), AA damage per 100 samples 0-50 m 227. CAUSES [V logs]: (1) the run-in leg still flew SIT_AA_CAP_H 90 ('AIRENTRY ...
# 90 m over it'); (2) (c) raised the release to 70 m, which raised the LOWRUN trigger (height < release + 32) to 102 m, and LOWRUN releases
# at LOWRUN_REL_MIN 20 m ('AIRLOWRUN bot2 Ju88A ... only 67 m over it - shallow run ... release down to 20 m') - into the deadliest band).
# RULES [D] under AAHIGH: the run-in leg flies AAH_APP_CAP_H over AA; a bomber's LOWRUN releases at min(AAH_BOMBER_REL, its height - 15 m),
# never below LOWRUN_REL_MIN; the LOWRUN trigger uses the release before (c).
try: AAHIGH_ON = _sw.flag("aahigh", True)
except Exception: AAHIGH_ON = True
try: RELOADRACK_ON = _sw.flag("reloadrack", True)
except Exception: RELOADRACK_ON = True
try: BIGRACK_ON = _sw.flag("bigrack", True)
except Exception: BIGRACK_ON = True
try: BNZ_ON = _sw.flag("bnz", True)
except Exception: BNZ_ON = True
# s8t389 RUNWAYHIT (USER BoB test 2026-12-10: 'Axis 109's should bomb and target re-spawned spitfires that are on the runway, so the allies cant take
# off'). RULE [D]: on an objective round a fighter (VTFighter) of the ATTACKING team (no own objective targets: the defenders' fighters stay home) with no enemy plane within RUNWAYHIT_FOE_M looks every RUNWAYHIT_EVERY_S for the nearest
# enemy plane parked on the ground within RUNWAYHIT_R (parked_enemy_plane: speed < 3, <= 6 m over the ground, team its own or its home field's): with
# a bomb load it dive-bombs it (the dive code, root = the plane), else it strafes it (strafe_start tg). Switch runwayhit.
RUNWAYHIT_R, RUNWAYHIT_FOE_M, RUNWAYHIT_EVERY_S = 2500.0, 120.0, 8.0   # s8t389c USER 2026-12-10: no enemy plane within 120 m (s8t389b 100, s8t389 600)
try: RUNWAYHIT_ON = _sw.flag("runwayhit", True)
except Exception: RUNWAYHIT_ON = True
# s8t388 RUNKEEP (USER BoB test 23:22, riding as a Ju88 gunner: 'the wait between bombing runs seemed way too high ... a good 2 minutes to make maybe 3
# passes on the first radar station and didn't even end up dropping'. FACTS [V bf42brain.log bot5 23:22:39-23:24:25]: 0 releases in 120 s - AIREDGE
# 3x at 319-481 m from the edge ('crossing in 9-33 s': the learned Ju88 bank is shallow, so the guard assumed a ~1 km turn), AIRAVOID 4x (friendly
# BF109 / Ju88 / Spitfire, closest 11-39 m) each a 1.5 s climb-away mid-run, 2 AIRPASS 'heading off 38-67 deg' after those, the pass lines 700 m
# straight on toward the north edge (Clacton z 1370)). RULES [D]: (a) the edge guard's turn assumes at least RUNKEEP_BANK deg of bank (it commands
# 50 itself); (b) a diving plane (phase dive) ignores a FRIENDLY plane whose closest approach stays >= RUNKEEP_AV_R m; (c) the pass point is RUNKEEP_PASS_M
# ahead, kept RUNKEEP_PASS_IN m inside the map box. Switch runkeep.
RUNKEEP_BANK, RUNKEEP_AV_R, RUNKEEP_PASS_M, RUNKEEP_PASS_IN = 35.0, 12.0, 400.0, 250.0
try: RUNKEEP_ON = _sw.flag("runkeep", True)
except Exception: RUNKEEP_ON = True
# s8t387 OBJGONE (USER BoB test 23:10: 'Axis bots seem to be bombing targets that are already destroyed'. FACT [V bf42brain.log]: Clacton destroyed
# 23:11:32, then AIRLOWRUN / AIRCCIP / AIRDIRECT on it by bot13 and bot5 until 23:12:00 - a dive keeps its target to the end). RULE [D]: a dive whose
# objective target is marked gone (objmode) before its release is dropped and the plane picks again. Switch objgone.
try: OBJGONE_ON = _sw.flag("objgone", True)
except Exception: OBJGONE_ON = True
# s8t385 LOWRUN (USER BoB test 00:43: 'Axis Bots were flying directly over targets without dropping their bombs'; the USER's second Ju88 run.
# FACTS [V bf42brain.log]: 13 AIRPASS, 'DIVE ok' once - straight in, 0-1 deg off, 106-183 m out but 54-63 m over the target, the DLL dive needs rel + 30
# = 65; [V replay_20261209-004321 pid 255]: the USER dropped near level (-8..+6 deg) 20 m over Clacton at 60-65 m/s (fall 0.9-1.4 s, -12 / -19 hp)
# and level 40 m over the factory at 66 m/s (-41 / -42 hp)). RULE [D]: a dive bomber in its approach that is LOWRUN_MIN_H..rel + 32 m over the
# target within 1.5 x the start distance + 250 m takes a shallow run from its height: release down to LOWRUN_REL_MIN, aim raised by the bomb's fall
# 0.5 g (rel / (v sin dive))^2 capped at LOWRUN_DROP_F x rel, dive
# max(LOWRUN_DEG_MIN, min(profile, 0.35 x h)) deg, approach height = its height (frozen per target; dropped on a re-attack); DLL v106b starts a CCIP
# dive at rel + 10 (was rel + 30), its late fallback floor is pull-out loss + 12 (was + 30) and it releases down to 10 m over the target (was 20).
# [V offline sim ccip_lr2.py] 40-65 m runs release 21-29 m at -12..-22 deg, sticks -9..+8 m; 30 m runs overshoot (hence the 35 m minimum). Switch lowrun.
LOWRUN_MIN_H, LOWRUN_REL_MIN, LOWRUN_DEG_MIN, LOWRUN_DROP_F = 35.0, 20.0, 8.0, 0.7   # s8t386: release floor 12 -> 20 (crashes into the towers; DLL v106c pulls up at a low release)
try: LOWRUN_ON = _sw.flag("lowrun", True)
except Exception: LOWRUN_ON = True
try: REATTACK_ON = _sw.flag("reattack", True)
except Exception: REATTACK_ON = True
try: NOBAIL_ON = _sw.flag("nobail", True)
except Exception: NOBAIL_ON = True
try: DIRECT_ON = _sw.flag("direct", True)
except Exception: DIRECT_ON = True
# s8t382 BOMBG (USER: 'JU88s/other planes look to still be missing their bomb drops'. FACTS [V replay_20261208-235534, 13 releases]: 5 releases damaged the
# target 20-45 hp each (human radar hits [V 8h4sbcea4g]: direct 80-170, 15-25 m off 20-60); the DLL released when its model (rocket_g that round ~10)
# put the impact on the target, but the fall times to the damage (2.9 / 3.0 / 2.2 / 3.5 / 3.3 s) fit g 14-16 and with g 15 the impacts lay 16-24 m SHORT;
# human radar hits fit g 16-19.6 best (median 'ahead' error 14 m). RULE [D]: the dive aim and the CCIP solve use BOMB_G (15) - the world g sampled from
# rockets / shells (rocket_g) is not the bombs'. Switch bombg (0 = rocket_g).
BOMB_G = 15.0
try: BOMBG_ON = _sw.flag("bombg", True)
except Exception: BOMBG_ON = True
try: ROTATE_ON = _sw.flag("rotate", True)
except Exception: ROTATE_ON = True
try: CLIMBORBIT_ON = _sw.flag("climborbit", True)
except Exception: CLIMBORBIT_ON = True
try: CCIP_ON = _sw.flag("ccip", True)
except Exception: CCIP_ON = True
# s8t380 OBJPRESS (USER BoB 23:25 test: 'Axis don't seem aggressive enough attacking the bombing targets'. FACTS [V bf42brain.log 23:25-23:35]: 7 dives
# in 9.5 min (6 Ju88, 1 Bf109) - 21 of 22 Bf109 sorties ended 'dives 0, fights 1' (PURSUE Spitfire right after take-off, then shot down); the
# hits that landed (Clacton 600 -> 443, West Harwick -> 499) were back at 600 within a minute - 112 Allied REPAIR starts on the targets; objmode.bomb_pick
# spread the bombers over the targets (SPREAD_M 350 per-bot offset)). RULES [D] on objective rounds while the enemy has targets: a fighter that
# still carries its bomb (dives <= rearms) does not chase enemy planes (fight_evade still answers an attacker on its tail) - it bombs; after the
# bomb, every OP_REP_EVERY_S, a gun run on an enemy soldier the team knows within OP_REP_M of an enemy target (the repairers) comes before a chase;
# bombers share one FOCUS target per team (objmode.bomb_pick: the most damaged target, else the current focus for FOCUS_KEEP_S, else the nearest).
# Switch objpress.
OP_REP_M, OP_REP_EVERY_S = 45.0, 6.0
try: OBJPRESS_ON = _sw.flag("objpress", True)
except Exception: OBJPRESS_ON = True   # review s8t374: a run-in starts at least this far beyond the window (~2 turn radii at 60-75 m/s)
try: DIVEAPP_ON = _sw.flag("diveapp", True)
except Exception: DIVEAPP_ON = True
try: FIGHTPROF_ON = _sw.flag("fightprof", True); FIGHTEVADE_ON = _sw.flag("fightevade", True)
except Exception: FIGHTPROF_ON = FIGHTEVADE_ON = True
try: DIVEPROF_ON = _sw.flag("diveprof", True)   # review s8t372: _sw372 was not imported yet here (switch ignored)
except Exception: DIVEPROF_ON = True
try:
    from . import switches as _sw372; EDGE_LEARN_ON = _sw372.flag("edgelearn", True)
except Exception: EDGE_LEARN_ON = True
AV_LOOK_S, AV_R, AV_NEAR_M, AV_ESC_M, AV_DY, AV_HOLD_S, AV_MIN_H, AV_FLOOR_M = 4.0, 25.0, 40.0, 300.0, 60.0, 1.5, 15.0, 40.0   # [D] v59z168: see Air.avoid
# v59z123 (USER Hellendoorn 2026-11-17: 'Bots were not using the planes. They'd get out and then instantly bail out.'). FACTS [V log]: 363
# AIRRUNWAY 'no clear 220 m run within +-90 deg - getting out' (Goblin at (291,837) hd -180, Natter at (642,414-427) hd -0), 6 / 6 sorties
# ended after 1 s; the human took the same Goblin from the same spot on heading 180 and was 5 m up 92 m out (HUMANVEH 01:58:27-31).
# RUNWAY_M came from the Zero / Corsair (~11 s roll); it is now the default only: the run a plane type needs is LEARNED from every ground
# take-off (bot or human: ground distance from the standstill to 3 m above the start = the DLL's own 'airborne' test [V bf42ai.c]) and kept in
# learned_calib.json as '<type>|run'; the corridor test asks for that run x RUN_MARGIN (RUN_MIN_M..RUNWAY_M). A plane whose nose points
# LAUNCH_PITCH_DEG or more up at the start (ramp / vertical launch; DLL V row m[9]) needs no runway: no corridor test, the DLL take-off as is [D]
LAUNCH_PITCH_DEG, RUN_MARGIN, RUN_MIN_M, RUN_RISE_M = 40.0, 1.5, 60.0, 3.0
AIR_VWAIT_SPD, AIR_VWAIT_MAX_S, RUNWAY_VEH_R, RUNWAY_VEH_SPD, RUNWAY_AIR_H, RUNWAY_VEH_MIN_M = 3.0, 30.0, 4.0, 0.5, 15.0, 150.0   # [D] v59z164 runway_vehicle: wait only before the roll, at most; vehicle radius; moving above; airborne above; corridor at least
RUN_MARGIN_TIGHT, RUN_TIGHT_N = 1.08, 3   # [D] v59z162: no RUN_MARGIN line -> the longest clear one when >= this x a run learned from >= N take-offs (single runs <= 6.5 % over the mean [V Ho 229])
# v59z125 (USER 2026-11-17 Hellendoorn round 2: the Goblins could not take off; the Germans never used their plane). FACTS [V replay
# 20261117-121210 + Maps vnav.bin + level files]: 8 of 8 Goblin take-offs lifted off after 85-89 m on heading 180 and were destroyed 230 m from
# the spawner at y 86-89 m where the ground rises to 90 m (a ridge at z ~600; terrain 62 m at z 620) - the take-off check looked only at the run
# on the walking grid; they climbed at a gradient of 0.12 (11.7 m over 100 m) under the DLL's take-off control; the human took the same spot,
# turned east early (ground 53-74 m there) and climbed away. The Natter spawner is pitched -11.7 deg on a launch ramp (natter_ramp_m1): the
# plane sits nose 9 deg up ON a structure, so every heading was 'blocked 0 m' and all 13 Natter sorties were refused.
# Now: (1) a take-off heading must also CLEAR THE TERRAIN after lift-off: from the learned run (else LIFT_DEF_M) the plane climbs at the learned
# gradient (else CLIMB_GRAD0) and must stay TERR_CLEAR_M above the ground (vnav heights, water level) until it is TERR_H_DONE up; the gradient
# per type is learned from each take-off ('<type>|climb'); (2) a plane that is blocked at 0 m in every direction with its nose RAMP_NOSE_DEG
# or more up stands on a launch ramp: no runway test, the terrain test along its own heading from the ramp (gradient = its nose angle at
# least) [D values]
# v59z128 DEPARTURE CLIMB (USER Hellendoorn 14:25: 'Bots were not boarding the allied plane this round'. FACTS [V log + replays]: 346 AIRRUNWAY
# refusals at the Goblin spawner (291,837) - the only corridor-clear headings (-185..-175) 'climb into the ground' 154-246 m out with the
# learned climb 0.117; in the round before (no terrain rule) 11 of 11 bot Goblins died 7 s after lift-off at h 6-15 m (replay 121210: TAKEOFF
# mode climbs ~0.13 after lift-off) while the human climbed 0.35 on the same line (rise 33 m in 94 m) and lived; the TAKEOFF mode only holds
# the nose at vrot, FLYTO flies a commanded path angle (REFERENCE PLANE AUTOPILOT)): a ground take-off whose plane type has all three control
# signs learned switches to FLYTO at lift-off with DEP_CLIMB_DEG climb (= the DLL's own ground-guard climb) and DEP_BANK_DEG bank on the
# take-off heading, and counts as done at DEP_READY_H (the DLL's 'ready' height); the runway search then plans with that climb (learned per
# type as '<tpl>|climb2' once flown) [D]
DEP_CLIMB_DEG, DEP_BANK_DEG, DEP_READY_H, DEP_MIN_H = 15.0, 30.0, 30.0, 45.0
LINE_START_M, LINE_HD_DEG, LINE_TURN_DEG = 8.0, 15.0, 45.0   # [D] v59z129 proven take-off lines: same start within / same heading within / usable when the plane faces within
# s8t445 OWNLINE (USER 2026-12-14 Charlie Don't Surf: 'I noticed the F105 attempting to take off by turning right and flying off the runway, despite being
# perfectly lined up for the take off prior. As a result, he crashed.'). FACTS [V bf42brain.log 22:53:44 / 22:57:28 + replay 20261214-225052 + Maps
# takeoff_lines.json]: both F105 sorties from (611,1483) took 'proven line heading 118 (6 take-offs, bot19)' over the plane's own heading 91 - the runway,
# clear for the F105's learned run (sortie 8 took off on it at 22:51:43); the 118 roll turned to 124-130, left the strip and ran down 4 m (y 40.8 -> 37.0)
# and sortie 34 died 11 s in at h 2 m, 28 m/s. The file had F105 118 (n 7, run 97 m) and 91 (n 2, run 175 m): ground falling away off the strip counted
# as lift-off, so the off-runway line looked short and got used most. RULES [D] (switch ownline): (1) a proven line more than LINE_OWN_DEG off the plane's
# own heading is taken only when the own heading is not clear for the run (corridor, parked vehicles, the climb); (2) proven_line() ranks lines within
# LINE_OWN_DEG of the own heading first; (3) a take-off whose ground drops more than LINE_DROP_M under the start along its run is not learned as a line.
OWNLINE_ON = _sw.flag("ownline", True)
LINE_OWN_DEG, LINE_DROP_M = 8.0, 3.0   # [V vnav.bin, scratchpad t445 rwyground.py]: CDS F105 91 line drops 1.9 m at its 175 m end, the 118 line 3.8 m, the F4 line 0.9
# s8t445 TAXISTART (same round, found in the log): the rear F105 (589,1483) taxied 'to bot32's f4usaf line at (590,1466)' - the F4usaf parked exactly ON
# that line's start (VEHS: F4usaf (590,1466)); line_vehicle() counted only vehicles AHEAD of a line start (0 < along), the guard braked 13 m short at 8 m/s
# and the pilot died 1 s later. RULE [D] (switch taxistart): a taxi target line counts a vehicle standing on its start too (along > -(both halves + LINE_VEH_M)).
TAXISTART_ON = _sw.flag("taxistart", True)
LIFT_DEF_M, CLIMB_GRAD0, TERR_CLEAR_M, TERR_H_DONE, TERR_STEP_M, TERR_MAX_M, RAMP_NOSE_DEG = 120.0, 0.10, 10.0, 30.0, 4, 900.0, 5.0
RUNWAY_REFUSE_S = 600.0   # [D] v59z152: a plane with no take-off line from its spot is left alone this long (see the AIRRUNWAY refusal)
PLANEAHEAD_ON, PLANEAHEAD_M = _sw.flag("planeahead", True), 60.0   # s8t444 PLANEAHEAD (rule at the AIRRUNWAY refusal): a plane / parked vehicle this near on the nose line -> refused 60 s only
HALF_SPAN_M = 7.0   # [D] v59z33: half wing span for the take-off lane (SBD 12.7 m, Corsair 12.5 m [U per type] + margin)
RUNIN_OUT = 1.8   # [D] v59z31: dive run-in - fly out to this many dive-start distances before turning in
DECK_CLEAR_LX, DECK_EMPTY_WAIT_S = 12.0, 25.0   # [D] v59z29 take-off queue on a carrier deck
# v59z232 CARRIER TAKE-OFF LANE (USER 2026-12-02 FH Iwo Jima 21:21: 'Planes were crashing during takeoff. Most notably, on the allied carrier.').
# FACTS: [V r332 analysis: wedge.py - airframes_FH.json triangles posed with the 14:02 + 21:21 replay quaternions] 4 of 11 bot Corsair-R take-offs
# from Bunker_Hill (spawner 7.2,19.63,-95, lane lx -2.5) died at lz +2..+6 where the right wing (tip lx ~5, 2.8-3.1 m up) met a sloped blade on the
# island's inboard face in the co-op hull's FIRST collision mesh (triangle (7.01,16.06,-15.82) (1.96,30.06,33.29) (7.01,16.06,33.29), deck 18.62);
# all 7 good runs passed 3.4 m+ below it; the deck graph (walking mesh of the non-co-op hull) showed nothing there; [V airframes_FH.json] Corsair-R
# wing x -5.97..+5.76, SBD -6.34..+6.34 (HALF_SPAN_M was 7.0 for every type); [V r332] the failing runs tracked 1.4-1.8 m right of the lane;
# [V scratchpad b332 navalgen build of FH_Iwo_Jima] the co-op vehicle deck spans lx -16.36..+17.08 (the walking deck -22.0..+21.7).
# RULE [D] (switch deckobst): with Maps/<level>/veh_obst.json (tools/navalgen.py v59z232) a lane is refused when its wing corridor - the plane
# type's own wing extents (airframes_<mod>.json, else HALF_SPAN_M) + DECK_TRACK_M either side - overlaps the x range of an obstacle triangle cut to
# the band deck + DECK_SURF_H .. deck + DECK_BAND_M and to the run (DECK_BACK_M behind the plane to the bow); the lane stays DECK_EDGE_M inside the
# vehicle deck; of the clear lanes the old order (fewest deck-graph holes, then nearest the centre); none clear -> the least-overlapping lane (USER
# rule: planes always take off from their spawners). A ship without the data keeps the old lane rule. Low parts: [V scratchpad planes332 + b332
# veh_obst.json] a port deck-edge part (x -13.82, lz -53, 0.48 m over the deck) cut 0.02 m into the SBD corridor and left it no clear lane; [V
# airframes_FH.json] the outer wing (|x| > DECK_GEAR_M) of the Corsair-R / SBD / Hellcat / Zero / Aichi Val / N1K1 / Kate stands 1.80-2.49 m over its
# wheels -> outside +-(DECK_GEAR_M + DECK_TRACK_M) of the lane only parts reaching above the type's outer-wing height - DECK_WING_DROP_M count [D].
DECK_OBST = _sw.flag("deckobst", True)
DECK_TRACK_M = 1.5    # [D] lateral tracking margin each side (failing runs tracked 1.4-1.8 m off the lane [V r332])
DECK_BAND_M = 12.0    # [D] climb envelope over the deck along the run (the blade's underside reaches 11.4 m over the deck at its bow end [V r332])
DECK_SURF_H = 0.3     # [D] obstacle parts lower than this over the deck are the deck itself (hull sides end at the deck edge)
DECK_BACK_M = 2.0     # [D] obstacles from this far behind the plane's start on
DECK_EDGE_M = 3.0     # [D] lane centre this far inside the vehicle deck's edges (main gear half track ~2.4 m [U] + margin)
DECK_GEAR_M = 2.5     # [D] inner part of the corridor (gear, fuselage, propeller): every part above DECK_SURF_H counts there
DECK_WING_DROP_M = 0.8   # [D] outer-wing height allowance for roll / bounce on the run (5 deg of roll lowers a 6 m tip ~0.5 m)
DECK_CONV_M = 60.0    # [D] this far into the run the plane may still be anywhere between its start lx and its lane ([V r332] the Corsair runs from
                      # lx +7.2 reached lane -2.5 by lz ~-40 = 55 m): an empty plane's box starting closer is tested against that whole sweep
                      # (rule at DECK_BLOCK; the ship's own parts keep the lane corridor: their lane order is the same either way)
# v59z232 DECK-RUN TRACKING (facts above; [V bf42ai.c 2625] TAKEOFF steers the rudder at the aim point only while not 'air' (P.y <= start y + 3 m),
# then holds the wings level; the brain aimed at (lane, lz + DECK_LOOK_M) and, once the DLL said airborne, sent its own-heading point (p3 0)).
# RULE [D] (switch decktrack): aim lx = lane - DECK_XTRACK_K x (lx - lane), the correction capped at DECK_XTRACK_MAX_M; after lift-off the deck aim
# (p3 1) stays while the plane is over the ship less than DECK_LOW_H above its start (the DLL steers at it again whenever the plane sinks back under
# its 3 m 'air' line - no DLL change); AIRTRACK lines every DECK_TRACK_LOG_S for the first DECK_TRACK_LOG_FOR_S of each deck run [U why ~1 run in 3
# drifts right: these lines are to show it]
DECK_TRACK = _sw.flag("decktrack", True)
DECK_XTRACK_K = 0.5       # [D] cross-track gain on the aim point (r332 proposal)
DECK_XTRACK_MAX_M = 3.0   # [D] cap of that correction (from the spawner the plane is ~13 m off its lane)
DECK_LOW_H = 15.0         # [D] 'still low over the ship' = less than this above the deck-run start
DECK_TRACK_LOG_S, DECK_TRACK_LOG_FOR_S = 0.5, 10.0   # [D] AIRTRACK line rate / time from the roll's start
# v59z232 EMPTY PLANE ON THE DECK (FACTS [V r332 replay + bf42brain_212127.log]: the human's bailed SBD stopped against the blade at lz +6.5, lx -0.9 for
# the rest of the round; bot9's Corsair (sortie 17) and bot42's SBD (sortie 19) waited DECK_EMPTY_WAIT_S and got out; bot42's exit line was logged
# ~100 times 21:29:46-21:29:55 - the game had closed (recv errors from 21:29:45), the 'use' never landed and every tick re-ran the exit branch).
# RULE [D] (switch deckblock): an EMPTY plane in the way -> deck_lane with the airframe boxes (airframes_<mod>.json, turned to their headings on the
# deck) of every empty plane ahead as more obstacles (ships with veh_obst data); a clear lane -> taken at once (crewed planes still queue); none -> the
# pilot gets out once (one AIRWAIT line, the sortie ends 'failed' with no sign blame); a ship without the data: the old DECK_EMPTY_WAIT_S wait, then out
# once; no command and no line while the game sends no state. With the data (switch deckobst, as the wider lanes come from it) the queue test is
# wing-aware too: a plane ahead also blocks when its airframe box reaches into the lane's wing corridor (lanes now run further out than DECK_CLEAR_LX assumed)
DECK_BLOCK = _sw.flag("deckblock", True)
DECK_STALE_S = 0.5    # [D] = human.STALE_S: no state packet for this long = the game is not answering
# s8t348 THE PLANE AHEAD HAS A PILOT COMING (USER Iwo Jima co-op test 2026-12-06: 'Allied bots seem to not take the planes as frequently as they
# should'). FACTS [V bf42brain.log 01:31-01:38]: the Enterprise Corsair spawns at lz -111 behind the SBD (lz -95); US sorties: Corsair 1 (bot21) 'SBD empty
# ahead - waiting' 01:31:29, out after 25 s at 01:31:54 while bot27 walked the 28 m deck route to that SBD (seated 01:31:56, airborne 01:32:22); Corsair 8
# (bot26) out at 01:36:47, the second bot16 sat in the SBD; the Corsair flew once (01:37:14, 7 s before the round end) in 6.8 min; the same 3 times in the
# 2026-12-02 Iwo round. The SBD then waited up to 25 s for its gunner ('nobody coming') with the Corsair queued behind. RULE [D] (switch deckclaim):
# an empty plane ahead that an own bot is boarding as its pilot (BOARD plan, driver seat, walking - moved or started within DECK_CLAIM_IDLE_S) is waited
# for up to DECK_CLAIM_MAX_S from the first wait (no exit, no 'no lane' exit either); a pilot whose plane holds up another own pilot's queued take-off
# skips the gunner wait ('plane behind').
DECK_CLAIM = _sw.flag("deckclaim", True)
DECK_CLAIM_MAX_S, DECK_CLAIM_IDLE_S = 60.0, 8.0   # [D]
# s8t364 DECKSEAT (USER 2026-12-07 Wake test: 'Planes still feel a little slow to take off from the carriers.'). FACTS [V logs/bf42brain_20261207_221658_prev
# 21:56:12-13]: 'AIRWAIT bot7 Zero ... bot44 is boarding it as its pilot - waits for him' 21:56:12; 21:56:13 'BOARD bot44 IN AichiVal' + 'sortie 6 START' and
# the same second 'AIRWAIT bot7 Zero ... empty AichiVal ahead on the deck - no lane clears it ... getting out (plane refused 60 s)': the claim ended with his
# BOARD plan while the V row did not list him yet - the Zero pilot (29 s walk) left a plane that could have rolled 11 s later. RULE [D] (switch deckseat):
# a plane on the deck counts as crewed (queue, no lane past it, no exit) while an own bot sits in its driver seat by his B row or an air sortie runs on it.
DECK_SEAT = _sw.flag("deckseat", True)
# s8t364 DECKPILOT (USER 2026-12-07 Wake test: 'Planes still feel a little slow to take off from the carriers.'). FACTS [V same log]: the Shokaku Zero
# (lz -47) stands behind the AichiVal (lz -30) and no lane passes it ('no lane clears it', airframe lx -1.0..+16.0); a Val holding only its rear gunner
# kept a seated Zero pilot waiting 'crewed ahead': 22:00:11-22:01:22 71 s (gunner bot32 seated 21:59:39), 22:11:05-22:11:36 31 s (bot18 since 22:09:41),
# 22:14:25-22:16:21 116 s (bot54 since 22:14:22) - 218 of the 239 s of deck queueing in the round; the gunner-only Val itself stood 92 / 104 / 108 s
# (and bot19 22:06:11-22:07:45 94 s) until a pilot walked up. RULE [D] (switch deckpilot): a plane standing on a ship deck with no pilot and a seated
# bot gunner (no human aboard, not a transport) whose pilot seat no own bot walks to (deck_claimed) - its lowest gunner takes the pilot seat by the
# seat key ('seat <i> 1', as naval LCVPWHEEL) once another own pilot has queued behind it DECK_PILOT_WAIT_S, or after DECK_SOLO_S alone; at most
# DECK_PILOT_TRIES keys DECK_PILOT_EVERY_S apart, then the old wait. The new pilot's gunner wait then runs as before ('plane behind' -> at once).
DECK_PILOT = _sw.flag("deckpilot", True)
DECK_PILOT_WAIT_S, DECK_SOLO_S, DECK_PILOT_EVERY_S, DECK_PILOT_TRIES = 3.0, 20.0, 3.0, 3   # [D]
# s8t364 DECKGRACE (USER 2026-12-07 Wake test: 'Planes still feel a little slow to take off from the carriers.'). FACTS [V same log 21:53:05]: 'AIRWAIT bot7
# Zero ... empty AichiVal ahead ... no lane clears it - getting out' and the same second 'BOARD bot20 -> AichiVal ... as driver, 93 m' (seated 21:53:35,
# airborne 21:53:49): the Zero left 0 s into its wait, the next Zero sortie started 21:54:18. RULE [D] (switch deckgrace): an empty plane ahead with no
# lane past it and no pilot coming is waited DECK_EXIT_GRACE_S from the first wait (a claim seen meanwhile -> the deckclaim wait), then the old exit.
DECK_GRACE = _sw.flag("deckgrace", True)
DECK_EXIT_GRACE_S = 3.0   # [D]
# s8t364 GUNFREE (USER 2026-12-07 Wake test: 'Planes still feel a little slow to take off from the carriers.'). FACTS [V same log 22:04:20-22:04:46]: the
# AichiVal pilot bot29 sat 26 s in 'gunner' ('takeoff after 26 s (plane behind)'): his gunner bot4 (BOARD 22:03:54, 33 m) never moved ('DECKBLOCK bot4
# ... moved 0.00 m' 22:03:56-22:07:40 at local (-18.5,6.2,-50.5)) and free_on_ship counts any team bot on the deck without a BOARD plan (men waiting for a
# Daihatsu) every tick. RULE [D] (switch gunfree): free teammates on the ship keep the gunner wait alive only for its first GW_FREE_S (a man who wants
# the gun seat starts his BOARD plan by then); walkers boarding it count as before.
GUN_FREE = _sw.flag("gunfree", True)
GW_FREE_S = 6.0   # [D]
# v59z232 AIRFIELD LINES AND PARKED PLANES (FACTS [V r332, 21:21 round]: 4 of 5 N1K1 sorties from (1009.1,927.4) ran into the Zero at its spawner
# (998.6,959.2) 25-27 m into the roll at 6-14 m/s, on the proven line (heading -6) turned to -12 by the trees rule; the Zero stands 3.7 m left of the
# -12 line, 7.1 m left of -6 (N1K1 / Zero half span 6.2 [V airframes_FH.json]); runway_vehicle skips parked empty planes by design and took the
# crewed Zero (y ~79) for airborne - floor() without a terrain height is the water level 50).
# RULE [D] (switch rwyplanes): runway_vehicle's airborne test uses the ground height (vnav, else sea.bin); every take-off line candidate (proven line,
# spawner line, corridor search, tight strip, trees rule) is refused while another plane (any team, empty or crewed, not airborne) or a parked
# vehicle stands within own half span + its half span + LINE_VEH_M of the line, 0 to the ground roll (run_need) ahead; none clear for that reason
# alone -> the plane waits (LINE_VEH_WAIT_S at most, re-checked every LINE_VEH_EVERY_S), then takes the candidate with the most room (USER rule:
# planes always take off from their spawners)
RWY_PLANES = _sw.flag("rwyplanes", True)
LINE_VEH_M = 1.5          # [D] room between the wing tips
LINE_VEH_WAIT_S = 30.0    # [D] = AIR_VWAIT_MAX_S
LINE_VEH_EVERY_S = 1.0    # [D] line search repeated this often while waiting
# s8t502 CROSSROLL. FACTS [V FH_Crete server rounds 2026-12-22, AIRROLL / AIRTEST]: the Ju87B (925,1955) and the BF110 (894,1974) got their pilots within 4 s of each other at every round start; their lines (heading -96 / -112) cross
# 60-70 m out: 16:42:16-20 both dead on the run, 22:24:35 the Ju87B at 42 % health at 20 m/s, straight and level. Every line check looks at what stands or drives on the line NOW. RULE [D]: a plane that has not been told to roll waits
# (the take-off clock with it, AIR_VWAIT_MAX_S at most) while another one is on its run and the rest of that run comes nearer to its own than both half spans + LINE_VEH_M. Off the ground = out of the way. Switch crossroll; stat air_crossroll_wait
CROSSROLL_ON = _sw.flag("crossroll", True)
# s8t503 RWYMAP. FACTS [V bf1918_amiens, map files + the game's own path maps]: FokkerStreifen (1693,1151) and AlbatrossC3 (1693,1138) were refused in every round ('no clear 220 m run ... longest clear 54 m'). The walking map is cut
# to the control points + 150 m (tools/buildnav3.py), here at x 1759 with a closed fringe of 18-30 m before it; the German runway goes on beyond it, flat (79.8 m) and empty, open on the vehicle map to x 1990 and more. The end of the
# walking map counted as a wall. RULE [D]: at most RWYMAP_EDGE_M from its edge and outside it the vehicle map decides (it covers the level), with the water level, the slope and the buildings' tops. Switch rwymap; stat air_rwymap
FLOATPLANE_ON, FLOAT_DEEP_M = _sw.flag("floatplane", True), 0.8   # s8t504 (rules at crew.FLOATPLANE_ON)
RWYMAP_ON, RWYMAP_EDGE_M, RWYMAP_SLOPE, RWYMAP_TOP_M = _sw.flag("rwymap", True), 40, 0.35, 0.5
# the headings tried from the stand: steps of 5 deg, then (s8t503) the ones between them - the Fokker's line passes between two shell holes at 97 deg, 95 and 100 deg each touch one
RWY_OFFS = [0] + [s_ * k_ for k_ in range(5, 95, 5) for s_ in (1, -1)] + ([s_ * (k_ + 2.5) for k_ in range(0, 90, 5) for s_ in (1, -1)] if RWYMAP_ON else [])
# s8t420 TAXI (USER 2026-12-11: 'A US bot got in a plane and crashed it into the plane in front of him, instead of maneuvering around it and taking
# off. I also did a little showcase with an American fighter jet showing how to taxi to the runway and then take off'). FACTS [V bf42brain.log
# 13:39:xx]: 'AIRWAIT bot49 F4usaf at (1388,99) ... EoD_Skyraider 23-26 m along 7-9 m off, wings need 15.5' for 31 s, then 'AIRRUNWAY ... waited
# 31 s, no take-off line clear ... heading 63 leaves the most room - taking it' -> dead 4 s later; [V replay 20261211-133625, the human's F4
# 270-288 s]: from its stand (1410,67) north 8-10 m/s for ~35 m, a right turn 0 -> 90 deg in ~5.5 s onto the strip at (1441,139), then full
# throttle, lift-off ~42 m/s 130 m on. RULE [D]: a plane whose take-off lines all have a plane / parked vehicle on them TAXIS (DLL fly mode 7)
# along a route to the start of a clear take-off line - a proven line of any type (takeoff_lines.json, the human's first) or another plane
# spawner's line - within TAXI_MAX_M, arriving along it; it never takes off through a blocked line any more (no taxi and still blocked after
# LINE_VEH_WAIT_S -> gets out, plane refused). s8t422 TAXI2: the route is simulated with the airframes (brainlib/taxisim.py; was: straight
# vehicle-map segments kept 2 m + wing half-spans clear, which cut corners into the Skyraider)
TAXI_ON = _sw.flag("taxi", True)   # switch taxi: 0 = the old wait-then-most-room take-off
# s8t478 FRONTFIRST (USER 2026-12-19 23:44 Alpenfestung: 'I caught a b25 idling at base for way too long'. FACTS [V bf42brain.log 23:45:58-23:46:35,
# replay pid 229 / 233]: the B26 at (1356,272) stood 25 m behind the EMPTY B26 at (1331,272) on its take-off heading -92; 'AIRTAXI ... no route in 286
# tries (first failure: rolls into B26)', 30 s 'AIRWAIT ... B26 on the take-off line', then 'getting out (plane refused 600 s)' - its two gunners sat in
# it from 97 s to 382 s, no pilot came (refused) while the front B26 was flown off at 124 s. The s8t430 rule 'the front plane first' ran only on
# no-taxi maps). RULE: with no taxi way, an empty plane of its team in the way -> its pilot gets out at once and takes that one (this plane refused 60 s),
# on every map; a take-off line still blocked by a PLANE after the wait refuses this one 60 s (planes are flown away), not RUNWAY_REFUSE_S [D]
FRONTFIRST_ON = _sw.flag("frontfirst", True)
TAXIMEMO_ON = _sw.flag("taximemo", True)   # s8t498 (rule at Air.TAXIMEMO_S)
TAXI_MODE = 7             # DLL v106g fly mode 7
RWYEDGE_ON = _sw.flag("rwyedge", True)     # s8t430 (rule at taxisim.EDGE_MIN_M)
CURVE_ON = _sw.flag("curveline", True)     # s8t430 (rule at taxisim.CURVE_DEG)
# s8t430 FLYSTART (FACT [V bf42brain.log 13:53:45]: the game's own AI flew the planes while the map was built; at the take-over bot20's Hurricane flew 180 m
# over the ground, its speed was not known yet -> 'no clear 220 m run ... getting out'; seven more were booked as take-offs after 30-90 m of 'run' and as
# proven take-off lines in the middle of the map). RULE [D] (switch flystart): a plane more than FLYSTART_H over the ground when its pilot's sortie starts
# is flying, whatever its speed reads; it goes on as 'mission', no runway check, nothing learned from it
FLYSTART_ON, FLYSTART_H = _sw.flag("flystart", True), 40.0
TAXI_SPD = 9.0            # [D] the human taxied 8-10 m/s
TAXI_MAX_M = 450.0        # [D] line starts farther than this (straight) are not taxied to
TAXI_ALIGN_DEG = 10.0     # = taxisim.ALIGN
TAXI_STALL_S, TAXI_MAX_S = 15.0, 120.0   # [D] no 3 m of progress in 15 s, or 2 min in all -> give up (out, refused)
TAXI_ROOM_GO_M = -1.0     # [D] after the wait, a blocked line is still taken when the wings miss by less than this (room >= -1 m)
# s8t422 TAXI2 (rules and facts: brainlib/taxisim.py; DLL v106i back-up / leading throttle; switch taxi as before)
TAXI_STAND_M, TAXI_STAND_DEG = 9.0, 15.0   # [V s8t422: the F4 stands at (1392,101), its spawner point (1388,98) is 4.4 m off - was 4 m, the map route was never used] a stored route (the human's demo / the map build's) belongs to a stand this close (position, heading)
TAXI_LINES_MAX = 16       # [D] candidate lines handed to taxisim.plan (cheapest-first order of the list above)
TAXI_BUDGET_S = 0.2 if taxisim.ROOM2 else 0.15      # [V offline EoD: 853 tries / 75 ms from the F4 stand at (1388,98)] live search time per plan
TAXI_GUARD_S, TAXI_GUARD_M = 0.3, 14.0   # [D] the guard re-simulates the rest of the route this often, at least this far (2.5 s of roll + 8 m)
TAXI_REPLAN_N, TAXI_HOLD_S = 2, 20.0     # [D] guard hits re-planned from where it stands; holding longer than this for one in the way -> out
TAXI_BACK_SPD = 3.0       # [V the human backed his F4 at 2.5-4.6 m/s]
TAXI_LINE_SPD = 7.0       # [D] slower while turning onto the line
# s8t429 TAXILONG (USER 2026-12-12: 'bots were taking this plane, taxiing onto the runway, and then bailing out and not taking off'). FACTS [V log +
# replay]: four F4 pilots from the stand (1392,101) took the same route to the line at (1426,123) heading 72; each swung past it and was lined up 42-48 m
# past its start - 'lined up' counted to taxisim.LEAD (40 m) only, at +60 m 'passed its line not lined up - getting out'; the run needs 155 m, 175 m were left.
# RULES [D] (switch taxilong): (1) lined up counts anywhere along the line if the run still fits ahead of the plane; (2) lined up without room, or past
# the line by LEAD + 20 m and within TAXI_BACK_DEG of its heading -> back up along it once (was: runways.json lines only); (3) past it otherwise -> a new route
# from here (TAXI_REPLAN_N); (4) a route that failed from a stand costs TAXI_BAD_PEN more there for TAXI_BAD_S (a stored one is skipped).
LINE_HOLD_S = 45.0   # [D] s8t429 TAXILONG (5)
# s8t434 TAXIROOM (USER 2026-12-12: 'these planes got stuck taxiing'; 'Allies are still moving their planes up the runway and abandoning them'). FACTS [V log +
# replay 20261212-172633]: (a) 17:34 bot42's F4 braked for the Quad50 while it taxied, the new route lost the 'go' mark: it 'waited at its stand' for bot52's
# Skyraider, which rolled up to 1 m behind it - both stood until bot42 got out; (b) 17:41-17:42 bot4's F4 was lined up 38 m past the line start with 176 m clear
# ahead, its runs are 137-151 m (learned 150 from 9; the player took off 2 m further up), 220 m were asked for: it backed up toward the parked Skyraider, braked
# and rolled on 16 times, then 'no room for the run' and out, the plane left on the runway. RULES [D]: (1) a plane under way keeps 'go' over every new route;
# (2) lined up past the start, a type with ROOM_N learned runs goes when ROOM_F x its run + ROOM_M is clear, and else backs up only as far as that needs;
# (3) something in the way while backing up the line -> no more backing: it goes if the learned run x ROOM_LAST_F + ROOM_LAST_M is clear, else a new route;
# (4) a plane given up after it rolled is refused TAXI_REFUSE_S only the first TAXI_REFUSE_N times (it stands elsewhere now). Switch taxiroom.
ROOM_N, ROOM_F, ROOM_M, ROOM_LAST_F, ROOM_LAST_M, TAXI_REFUSE_S, TAXI_REFUSE_N = 3, 1.12, 5.0, 1.02, 3.0, 90.0, 2
TAXIROOM_ON = _sw.flag("taxiroom", True)
TAXILONG_ON = _sw.flag("taxilong", True); TAXI_BACK_DEG, TAXI_BAD_PEN, TAXI_BAD_S = 35.0, 200.0, 1800.0
TAXI_ONE_M, TAXI_ONE_WAIT_S = 150.0, 40.0   # [D] s8t422 TAXIONE: one taxi at a time per airfield (rule in taxi_step)
VEH_HALF_DEF = 3.0        # [D] = crew.VEH_SIZE_DEFAULT: a vehicle with no footprint data
# v59z232 SIGNS (FACTS [V r332]: learned_calib.json holds no n1k1 roll / pitch / yaw; no departure-climb success stored its signs (only the DLL 'ready'
# path calls learn_signs); the 2 N1K1 take-offs that ended against the parked Zero counted as failures of the prior signs ('AIRSIGN n1k1 prior signs
# (1, -1, 1): take-off failed (1/2)' / '(2/2)') -> sorties 14 / 18 flew [0,0,0], the DLL deck test said pitch +1 (every learned plane is -1) and
# sortie 14 dived into the ground). RULE [D] (switch signfix): a departure-climb success stores the signs it flew (learn_signs ok=True); a take-off
# that ended in a collision - the plane hit (hp down / gone) while a vehicle (not a ship) within COLL_R_M lost hp / went in the same vehicle poll, or
# hit while under vrot and below COLL_LOW_H with such a vehicle within COLL_R_M - is not counted against the prior signs
SIGN_FIX = _sw.flag("signfix", True)
COLL_R_M = 15.0      # [D] r332 proposal
COLL_LOW_H = 3.0     # [D] = the DLL's 'airborne' rise
COLL_HP_EPS = 0.5    # [D] hp points (vehicle rows carry points; egress uses the same 0.5)
PLANE_TYPES = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")
DROP_MAX_M = 60.0   # [D] v59z28: cap of the bomb-drop aim offset
# s8t406 CCIPDROP (BoB 18:36-18:53 on s8t405: Ju88 survival up (26 completed dives, AA damage per 100 samples 0-50 m 227 -> 42) but 20 hp
# per dive (65-117 before), 33 of 34 Ju88 drops 'no clean bomb solution' (DLL salvo at the floor); replay impacts [V imp405]: bombs a
# median 88-175 m LONG, nose 10-22 deg down at release (earlier rounds 45-100 m releases ~20 m from the target). CAUSE: the drop formula
# took the release height as the height ABOVE the raised aim point, but with CCIP args the DLL's heights are over the REAL target (v106a)
# -> at 70-80 m releases the offset fed back to the 60 m cap: the nose aimed 60 m over the target, the impact was long from the start,
# never seen short -> no CCIP crossing -> salvo at the floor during the pull-out. RULE [D] with CCIP args: the drop solves d = g/2 t^2 with
# t = (release + CCIPDROP_ABOVE_M - d) / (speed sin(path)) (crossing just above the floor; a little low is safe - the DLL drops within 20 m),
# damped iteration; LOWRUN the same over its release.
# s8t407 PRESSON + BNZCAP + STRAFEROOM (USER 2026-12-10: 'address this now' - Bf109s completed 4 dives in 68 sorties. FACTS [V replay
# _20261210-183654 kill406.py]: 66 Bf109 deaths, last hit field AA 30 / tower AA 25 / Spitfire 7; 49 within 250 m of their target, 54 within 200 m
# of an AA gun; first hit within 400 m of the target in 59, 50-150 m over it; first hit -> death median 15.5 s, 45 still >= 60 % hp 3 s after it;
# [V bf42brain.log 18:36]: 27 'AIRESCORT ... leaves its run' (a Spitfire within 250 m), 167 AIREVADE breaks - the bombers turned and dodged INSIDE
# the target's flak instead of finishing the dive (bot13: dive started, left it for a Spitfire 244 m away, burning 4 s later, dead). BF109Guns 213
# shots all round, no damage to Spitfires / gunners / AA guns; AIRBNZ 325 'climbs for height first' vs 70 attacks (the climb restarts with every new
# foe, no limit). Strafes on a given target (flak gunner / repairer / intruder) skipped STRAFE_MIN_M: 'run-in from 222-241 m, fire frames 0').
# RULES [D]: (a) PRESSON - a bomb run on an objective target within PRESSON_M of it does not leave the run for fighters; (b) BNZCAP - after
# BNZ_CLIMB_MAX_S of climbing (any foe) the fighter pursues directly for BNZ_DIRECT_S; (c) STRAFEROOM - a given strafe target closer than
# STRAFE_GIVEN_MIN_M is not started (picked again when there is room). Switches presson / bnzcap / straferoom.
PRESSON_M = 1000.0
# s8t408 BNZAIM (BoB 20:20-20:53 FACTS [V logs]: BF109 20 'AIRTEST FIGHT', 5 fire frames in all (Spitfires 15 fights, 2714 frames); AIRBNZ attacks
# started 'attack from +63 m, 230 m, nose 124 deg off' (+76 / 164, +73 / 148, +68 / 157) - the start test had no nose condition, so the next tick
# said 'overshot - zoom climb' (36 of 65 attacks); above him and inside BNZ_NEAR_M the climb point lay 500 m AWAY from him). RULES [D]: an
# attack from above starts only with the nose within BNZ_ATT_OFF of him; once above (dh >= BNZ_ALT - 20) the plane turns onto him at his height +
# BNZ_ALT + 40 instead of extending away. Switch bnzaim.
BNZ_ATT_OFF = 60.0
# s8t506 (audit; 13 server rounds). BNZNEAR. FACTS [V Bocage, Kharkov, Weiss]: BF109 25 sorties, mean life 67 s, 21 shot down burning; 25 attacks: 11 'overshot', 8 'passed him'; 0 fire frames in 131 s of fights (Yak9 336,
# Mustang 505 without the climb rule): with an enemy 123 m off and 29 m above it he 'climbs for height first', and an attack began up to 60 deg off his nose. RULE [D] (switch bnznear): an enemy within BNZ_DOG_M that he is
# not clearly above is fought at once (BNZ_DOG_S of normal pursuit); an attack from above starts with the nose within BNZ_ATT_OFF2.
# PASSROOM. FACT [V 6 rounds]: 73 of 141 dive go-rounds were back in the dive within 4 s and out again (Kharkov bot1 43 in 157 s): the point lies 250 m out, counted as reached 120 m before it, and there the plane was still
# nearer than a dive needs. RULE [D] (switch passroom): the go-round goes on until the target is PASSROOM_M more than that away (at most PASSROOM_N points, not over the map's edge).
# GUNPLANE. FACT [V Amiens]: HansaW29 (type VTBomber, one Maxim) flew 9 'bomb runs' and dropped nothing; FH's Ju87G (two cannons) is the same case. RULE [D] (switch gunplane): a bomber type without a bomb for its pilot but
# with forward guns fights and strafes. 0 = as before.
BNZ_DOG_M, BNZ_DOG_S, BNZ_ATT_OFF2, PASSROOM_M, PASSROOM_N = 500.0, 8.0, 30.0, 60.0, 4
# SNAPNEAR. FACT [V Alpen, Amiens, Kharkov]: 18 of 22 snap shots of bombers at planes fired nothing: they began up to 450 m off and 45 deg off the nose and cost 2-8 s of the attack run each. RULE [D] (switch snapnear):
# only within SNAP_M2 and SNAP_DEG2 of the nose.
SNAPNEAR_ON, SNAP_M2, SNAP_DEG2 = _sw.flag("snapnear", True), 320.0, 22.0
BNZNEAR_ON, PASSROOM_ON, GUNPLANE_ON = _sw.flag("bnznear", True), _sw.flag("passroom", True), _sw.flag("gunplane", True)
try: BNZAIM_ON = _sw.flag("bnzaim", True)
except Exception: BNZAIM_ON = True
BNZ_CLIMB_MAX_S, BNZ_DIRECT_S = 20.0, 12.0
STRAFE_GIVEN_MIN_M = 360.0
try: PRESSON_ON = _sw.flag("presson", True)
except Exception: PRESSON_ON = True
try: BNZCAP_ON = _sw.flag("bnzcap", True)
except Exception: BNZCAP_ON = True
try: STRAFEROOM_ON = _sw.flag("straferoom", True)
except Exception: STRAFEROOM_ON = True
CCIPDROP_ABOVE_M, CCIPDROP_PATH_F = 10.0, 0.75   # the path angle used is at least 75 % of the dive angle (the DLL needs that to release; a flat path
# fed the old offset to the 60 m cap)
try: CCIPDROP_ON = _sw.flag("ccipdrop", True)
except Exception: CCIPDROP_ON = True
# s8t411 STICKFIT + SALVOKEEP + TGTKEEP (BoB test 21:16, s8t410: 4 towers destroyed, the Factory took 1951 hp and was repaired 1914 hp; Axis lost
# on tickets). FACTS [V replay 211628 + BF42AI.log 'ccip release' positions, impact sim from the track velocity]: (a) the Ju88A drops its whole
# 6-bomb magazine per pass (RELOADRACK), 0.27 s apart; aimed sticks: bomb 1..6 long by 8 / 16 / 27 / 50 / 79 / 113 m (median), path 47 -> 28 deg,
# 81 -> 40 m over the target - the stick began ~80 m up in a 45-deg dive at 87 m/s (63 m/s down: 79 m for the stick) and the DLL's pull-out
# (stick done at h < loss + 15, ground guard under rel / 2) started at bomb 3: the rest was thrown long; (b) 9 'ccip salvo' (no clean
# solution at the floor) = 52 bombs median 144 m long, 0 within 15 m - for a rack that reloads in flight a dumped load buys nothing; (c) BF109
# boom-and-zoom: the target was foes[0] (the nearest) every tick - two Spitfires 391 / 608 m swapped within a second and reset the attack
# ('attack from +82 m, 391 m' then '+37 m over it at 608 m - climbs' in the same second). RULES [D]: (a) a CCIP stick of n > 1 bombs: the dive
# angle is capped (1-deg steps, >= DIRECT_DEG_MIN) so that the stick's height s sin(a) (n-1) STICKFIT_GAP_S plus the DLL's pull-out floor
# max(loss(a) + STICKFIT_MARGIN_M, rel / 2) fits under the release height (rel + CCIPDROP_ABOVE_M), s = max(STICKFIT_SPD_MIN, speed); frozen
# once the DLL dives; (b) a plane whose rack reloads in flight sends no salvo (a) - the DLL aborts and the brain attacks again (the salvo run
# from too low (b) stays); (c) the fighter keeps its current target while it is no farther than TGTKEEP_F x the nearest + TGTKEEP_M.
STICKFIT_GAP_S, STICKFIT_SPD_MIN, STICKFIT_MARGIN_M, STICKFIT_QRAD = 0.27, 80.0, 15.0, 0.7
TGTKEEP_F, TGTKEEP_M = 1.5, 150.0
try: STICKFIT_ON = _sw.flag("stickfit", True)
except Exception: STICKFIT_ON = True
# s8t491 PULLCURVE (DLL v107a, the rule and its facts at bf42ai.c PC_K): the height a pull-out needs = v / rate (1 - cos a) + PC_LAG_S of sink, rate = k v - g cos(a) / v; k = the lift the plane has shown (flyrep 'lk'), PC_K
# until then. The DLL keeps that height in bomb dives and gun runs; STICKFIT reckons with the same, so a heavy bomber dives flatter instead of dropping its stick early (47 deg from 158 m up: 34 deg with the old
# formula, a B-26 pulled up 78 m up at -40 deg and needed 90 m [V r18 bot18]). Used only when the DLL reports 'lk'. Switch pullcurve (brain and DLL)
PC_K, PC_LAG_S, PC_WMIN, PC_SPD_MIN, PC_MARGIN_M = 0.0064, 0.55, 0.10, 60.0, 15.0
try: PULLCURVE_ON = _sw.flag("pullcurve", True)
except Exception: PULLCURVE_ON = True
def pull_need(v, a_deg, k=PC_K):
    """s8t491 PULLCURVE -> height (m) a plane at speed v on a path a_deg below level loses until it flies level (bf42ai.c pullCurve)"""
    a = math.radians(min(85.0, max(0.0, a_deg))); v = max(20.0, v); w = max(PC_WMIN, k * v - 9.8 * math.cos(a) / v)
    return v / w * (1.0 - math.cos(a)) + PC_LAG_S * v * math.sin(a)
try: SALVOKEEP_ON = _sw.flag("salvokeep", True)
except Exception: SALVOKEEP_ON = True
try: TGTKEEP_ON = _sw.flag("tgtkeep", True)
except Exception: TGTKEEP_ON = True
# s8t412 FACSUP (USER 2026-12-10: 'a big reason why the axis lose trying to take the factory, is that they don't take out the AA guns and engineers'.
# FACTS [V BoB 21:16 replay 211628]: field AA (AA_Allies) last-hit 45 of 71 BF109 and 18 of 27 Ju88 deaths, 41 + 15 of them by the Factory; the 3
# guns within 100 m of it fired 819 / 839 / 798 times and were never destroyed (one hit to 63/100 hp); the Factory was repaired 1914 hp by
# rotating engineers; only 4 AIRFLAKSUP and ~8 repairer strafes in 18 min - an escort strafed only with NO enemy plane near any bomber
# ('not (role_ == "escort" and foes)'), a bomb-carrying fighter only ever dived on the objective.) RULES [D]: (a) a fighter whose bomb target
# is an objective target dives instead on an enemy AA gun that fired at our planes within FACSUP_FIRE_S, alive, within FACSUP_M of that target
# (nearest to it first, one plane per gun for FACSUP_CLAIM_S; the radar towers / objective rows are not 'guns'), and presses that run on like an
# objective run; (b) an escort strafes flak / repairers unless an enemy plane is near IT (ESC_SELF_M), not near any bomber; (c) while the focus
# target is being repaired (hp rose within FACSUP_REP_S) the repairers come before the flak gunners. Switch facsup.
FACSUP_M, FACSUP_FIRE_S, FACSUP_CLAIM_S, FACSUP_REP_S = 200.0, 60.0, 90.0, 30.0
# s8t413 FACSYNC [V BoB ObjectSpawnTemplates: AlliesAASpawner MinSpawnDelay 5 / MaxSpawnDelay 10 - a bombed AA gun is back, empty, in 5-10 s;
# what stays down is its gunner, who must respawn and walk back]. RULE [D]: a gun whose level spawner (level.spawn_delays) respawns it within
# FACSUP_FAST_S is bombed only while a friendly bomber (not a fighter) is airborne within FACSUP_SYNC_M of the same objective - the gap falls
# into their run; a slow / unknown respawn: whenever (s8t412). Switch facsync.
FACSUP_FAST_S, FACSUP_SYNC_M = 60.0, 1500.0
# s8t414 TURNROOM (USER BoB test 22:07: 'when attacking the factory, the JU88s circled a lot without dropping bombs. They're not quick enough and
# stall/take too many passes far to often'. FACTS [V log z2 + BF42AI.log]: every Ju88 that hit the Factory did it on its FIRST dive with no abort
# or pass (7 of 7); the 15 failed attacks had 10 'no bomb solution' aborts (0 the round before) and 13 go-rounds; FLY 5 two seconds before its
# abort: bank -31, 170 m out and 130 m over the Factory (line of sight 37 deg) with a 27-deg stick dive -> the target passed under the nose;
# then 'straight on 700 m climbing, then back in' -> back 118 m out, 58 m up, 66 deg off -> another pass -> shot down 107 s after take-off,
# no bomb. The VARYPATH entry ring was dive start + 200 m and a pass ended at dive start x 1.2 + 200 m - a Ju88 at 60-70 m/s turns on a
# ~400-500 m radius, so it reached the dive start still banked.) RULES [D], planes in TR_VT (bombers): (a) the entry ring adds the turn radius
# spd^2 / (g tan TR_BANK_DEG) (TR_MIN_M..TR_MAX_M); (b) a go-round (pass) or a CCIP abort flies a NEW entry leg (path_entry, also when close;
# it keeps off the map edge) instead of the straight pass; (c) not yet diving and already steeper above the target than the stick dive: the
# dive angle is the line of sight (<= the profile), not the stick angle. Switch turnroom.
TR_VT, TR_BANK_DEG, TR_G, TR_MIN_M, TR_MAX_M, TR_MAX_RE = ("VTBomber", "VTLevelBomber"), 40.0, 9.81, 250.0, 700.0, 3   # after TR_MAX_RE new legs on one target: the old pass
try: TURNROOM_ON = _sw.flag("turnroom", True)
except Exception: TURNROOM_ON = True
# s8t415 AGGRO (USER BoB test 22:32: 'The JU88 change made them worse. Instead of circling longer and waiting for the perfect angle, they should
# circle more aggressively and be okay with their bombs falling slightly off target (instead of holding and waiting for another pass), and should be
# less cautious regarding colliding with another plane and instead put more priority on bombing the target ... We need to make it so the Axis can
# actually win'. FACTS [V z3 log / replay 223245 / level spawners]: the Axis bleed ~16 tickets/min whatever stands (round ~17 min); BoB has only
# 2 Ju88A spawners (+ 7 BF109, one bomb each) - the damage rate is the 2 Ju88s' attack rate; Ju88 sorties lived a median 84 s, 24 of 26 ended
# dead; crew waits 19-31 s 'nobody coming'; go-rounds fly at bank 35 (pass, p3 = 35) / 50 (run-in legs) - a 600 m turn at 65 m/s; 33 AIRAVOID
# breaks by Ju88s; 15 re-entry legs (turnroom) and only 2 drops in 10 Factory attacks.) RULES [D], planes in TR_VT (bombers): (a) every mode-2
# leg of a dive (set-up, run-in, pass, re-entry) banks up to AGGRO_BANK; (b) on the dive (DLL mode 4, before the release) the dive angle follows
# the line of sight to the target when that is steeper (+2, <= AGGRO_MAX_DEG): the plane noses down onto the target instead of overshooting into an
# abort / pass (the DLL floor already grows with the dive); (c) on the dive the collision break waits for a closest approach under AGGRO_AV_R
# within AGGRO_AV_T; (d) the gunner wait ends with one gunner aboard or AGGRO_IDLE_S with nobody coming. Switch aggro (turnroom now 0).
AGGRO_BANK, AGGRO_MAX_DEG, AGGRO_AV_R, AGGRO_AV_T, AGGRO_IDLE_S = 60.0, 60.0, 10.0, 2.0, 3.0
try: AGGRO_ON = _sw.flag("aggro", True)
except Exception: AGGRO_ON = True
# s8t415 STRAFECLAIM (USER: 'Three spitfires attempted to strafe the same soldier I killed, and they all collided on the same building object (and
# missed as they didn't account for the river bank)'). RULES [D]: (a) one plane per strafe target (key) for STRAFE_CLAIM_S - others pick another
# or do something else; (b) the break-off height is at least the highest ground within STRAFE_TERR_R of the target (12 bearings x 4 rings, the
# floor incl. water) above the target + STRAFE_TERR_UP_M. Switch strafeclaim.
STRAFE_CLAIM_S, STRAFE_TERR_R, STRAFE_TERR_UP_M = 25.0, 160.0, 15.0
# s8t415 STRAFELOS (USER BoB test: 'the planes strafing during the last round couldn't hit the enemy because he was behind an embankment about 50
# meters lower than the spitfires could target, yet instead of attacking from a different angle to hit the soldier, they shot into the ground').
# FACT [V code]: the run came from wherever the plane was (or the VARYPATH leg), at the slope of strafe_prof, with no check that the gun line
# from the run to the target clears the ground. RULES [D]: at the strafe start the line from the target up the run (STRAFE_LOS_STEP_M samples
# out to the approach point) must clear the floor by STRAFE_LOS_CLR_M; blocked -> the cheapest clear run among 24 bearings x slopes up to
# STRAFE_LOS_MAX_DEG (cost: bearing change + 2 x steepening; the start point inside the map box), flown to first (mode 2 leg, VP_DONE_M /
# STRAFE_LOS_LEG_S); none clear -> no strafe on that target for STRAFE_BAD_S; checked again once just before the DLL run starts. Switch strafelos.
STRAFE_LOS_STEP_M, STRAFE_LOS_CLR_M, STRAFE_LOS_MAX_DEG, STRAFE_LOS_LEG_S, STRAFE_BAD_S = 8.0, 1.5, 40.0, 35.0, 30.0
try: STRAFELOS_ON = _sw.flag("strafelos", True)
except Exception: STRAFELOS_ON = True
# s8t417 BLDHEIGHTS (USER 2026-12-10: three Spitfires 'all collided on the same building object'; 'at 3AM tomorrow, can we implement this'). FACTS: the
# brain knew no building heights (data rule and facts: brainlib/bldheights.py; [V Battle_of_Britain] 116 objects >= 4 m of 714, a 37.5 m crane
# 40 m from the Factory). [V code] FIX: Air.floor(x, z) with no terrain argument is the WATER level - s8t415 STRAFECLAIM (b) and STRAFELOS read it
# as the ground, so neither ever saw a bank or a hill (the stubs mocked floor) -> both now read gfloor() (ground_h: vehicle map / sea.bin).
# RULES [D] (self.bld = the level's buildings): (a) strafe_prof(pt, b): the break-off clears the highest building (and ground) beyond the target on
# the run (within BLDH_SECTOR_DEG of the overrun bearing, BLDH_STRAFE_R; all round when the run's bearing is not known) + STRAFE_TERR_UP_M;
# (b) strafe_los_clear: a building blocks the gun line like the ground (STRAFELOS then re-angles or skips the target); (c) terrain_block (the
# take-off climb check): a building within HALF_SPAN_M + BLDH_TO_PAD_M of the line is ground; (d) a dive's release height is at least the highest
# building within BLDH_DIVE_R beyond the aim point on the dive's bearing (BLDH_SECTOR_DEG) over the aim + BLDH_DIVE_UP_M. Switch bldheights
# (also tools/mapbuild.py step 'buildings', MAPGEN_VER 30).
BLDH_STRAFE_R, BLDH_SECTOR_DEG, BLDH_TO_PAD_M, BLDH_DIVE_R, BLDH_DIVE_UP_M = 160.0, 70.0, 2.0, 120.0, 40.0
try: BLDH_ON = _sw.flag("bldheights", True)
except Exception: BLDH_ON = True
# s8t419 BLDTREES (USER 2026-12-11: 'Make sure this also covers trees as well'). FACTS: brainlib/tall.py knew tree positions only and allowed
# every tree TREE_H_M 25 m; strafe_prof raised the break-off to 40 m all round when any tree stood within STRAFE_TREE_M 150 m of the target;
# [V treeMesh.rfa .tm boxes] trees are 4-31 m (median 12.9; BoB 194 trees >= 4 m, pines to 29.7 m; FH Fall_Weiss 1308, aspens to 23.9 m).
# RULES [D]: the building data carries every tree's real box (brainlib/bldheights.py, kind 1); trees count wherever buildings do for flight -
# the strafe break-off beyond the target, the take-off climb check, the dive release - but not for the strafe gun line; with tree rows the
# old all-round TREE_H strafe rule is off (the real heights on the run's side replace it). Switch bldtrees (0: no tree rows, the old rule).
try: BLDTREES_ON = _sw.flag("bldtrees", True)
except Exception: BLDTREES_ON = True
# s8t465 STRAFECORR (USER 2026-12-18: 'planes were crashing into trees/the ground/buildings whilst trying to strafe'). FACTS [V replay
# 20261218-230324 + DLL FLY lines, FH Tarawa]: bot10's Zero broke off its run at 33 m and bottomed out of the pull-out 7 m over the ground in a
# palm grove 21 m SHORT of its target (soldier at (1214,64,843); pacif_palm_burnt2 top 74 m, burnt3 85 m within 6 m of the wreck); strafe_prof
# raised the break-off only for what stands BEYOND the target (top_sector on b + pi) - a run breaks off 85-165 m short of the target and its
# pull-out bottoms out 20-130 m short of it [V 8 pull-outs: 1.1-1.4 s, 55-75 m/s]. RULE [D]: the break-off also clears the highest tree /
# building within STRAFE_CORR_HALF_M of the run-in line (from the target toward the plane, out to STRAFE_CORR_M) by STRAFE_TERR_UP_M.
# The DLL (v106t PULLSAFE) adds the pull-out's own loss on top. Switch strafecorr (0: beyond the target only, as s8t417).
try: STRAFECORR_ON = _sw.flag("strafecorr", True)
except Exception: STRAFECORR_ON = True
STRAFE_CORR_M, STRAFE_CORR_HALF_M, STRAFE_CORR_STEP_M = 160.0, 15.0, 8.0
# s8t467 JUMPLIGHT (USER 2026-12-19 FH Crete quick test: 'Why are axis bots spawning and trying to swim across the body of water? ... unless an allied
# point is captured, axis bots should only spawn on the JU52 or spawn in sufficient numbers to man the planes on their spawn island'). FACTS [V
# bf42brain.log 01:36-01:39, vehicles_FH.json, FH Objects.rfa Vehicles/Air/Ju52/Objects.con + Vehicles/Air/Common/Weapons.con]: the FH Ju-52 ('Ju52
# with spawner': SpawnPoint Ju52_SoldierSpawn01 group 77, setAIEnterOnSpawn 1) and every FH C-47 have 5-6 passenger seats and, on the pilot seat,
# Jumplight (JumperProjectile: no collision physics, lives 0.01 s, material 500 = no row in the damage table) + SupplyboxGun (AirAmmoboxProjectile = a
# supply crate on a parachute, explosionDamage 0, material 70 = 0 against every material). is_transport wanted an UNARMED pilot seat, so no FH plane
# was a transport: 'TRANSPORT spawn groups none', the gated Axis team found 'no transport plane seat' (HOLD while group 77 = the Ju-52 stood
# ready), wet_hold saw no ride for t1 (0 WETHOLD lines; SCORECARD t1 men avg swim 11.6, ashore 4.6), and both Ju-52 sorties flew as level bombers
# with an '8-bomb stick' of supply crates. RULE [D, data]: a pilot-seat weapon whose projectile material is known (att_direct >= 0) and does no
# damage to any material in the mod's damage table, direct or splash, with no blast radius and a launch speed under TOOL_WPN_V, is a tool, not a
# weapon - has_guns / has_bombs / is_transport skip it (FH: Jumplight, SupplyboxGun; the bf1942 / XPack1 / XPack2 pilot weapons: none; EoD / bf1918
# bomb racks read att_direct -1 = unknown and stay weapons). AIRTOOL line once per weapon. Switch jumplight (0 = as v59z356).
from . import rocketplane as _rp   # s8t494 ROCKETPLANE / NOLIFT
from . import bomblearn as _bomblearn   # s8t508 BOMBLEARN
try: JUMPLIGHT_ON = _sw.flag("jumplight", True)
except Exception: JUMPLIGHT_ON = True
TOOL_WPN_V = 5.0
# s8t467 LOWTURN (USER 2026-12-19 FH Crete quick test: 'the JU52 was crashing from banking too hard whilst flying too low during its turns'). FACTS [V
# replay_20261219-013608 + DLL 'FLY 20' / 'FLY 58' lines]: both Ju-52 sorties died the same way 8 s after the departure climb ended: FLYTO (mode 2)
# toward their dive entry with p3 60 (s8t415 AGGRO (a) for VTLevelBomber legs) at h 41-44 m and 33-43 m/s - bank -32 -> -63 within 2 s, the nose fell
# from +8 to -16 deg, sink 18-19 m/s, into the sea (water 20) at (200-205,1815) 6 s later; the DLL ground guard (h < 20 or 2.5 s of sink to 10 m)
# came at h 26 with the wings still at 59 deg. The Ju-52's own trace at 33-36 m/s, pulling: bank 20-50 still climbed 1.7-3.6 m/s, 55-60 held level,
# 62+ sank. The s8t465 LOWBANK cap (DLL) covers only the gun-aim (NOSE) law. RULE [D]: a FLYTO under LOWTURN_H over the ground / water (the DLL's
# h) banks at most LOWTURN_HEAVY_DEG for heavy planes (VTBomber / VTLevelBomber / transports) and LOWTURN_SLOW_DEG for other planes slower than
# LOWTURN_SPD; any plane there sinking faster than LOWTURN_SINK while its target height is not below it banks at most LOWTURN_SINK_DEG (rolls
# toward level until the wings lift again). Counters air_lowturn_cap / air_lowturn_sink, AIRLOWTURN lines (a plane each LOWTURN_LOG_S, at most
# LOWTURN_LOG_N a round). Switch lowturn (0 = as v59z356).
try: LOWTURN_ON = _sw.flag("lowturn", True)
except Exception: LOWTURN_ON = True
LOWTURN_H, LOWTURN_HEAVY_DEG, LOWTURN_SLOW_DEG, LOWTURN_SPD, LOWTURN_SINK, LOWTURN_SINK_DEG, LOWTURN_LOG_S, LOWTURN_LOG_N = 120.0, 35.0, 45.0, 45.0, 4.0, 20.0, 20.0, 40
# s8t469 TURNWELL (USER 2026-12-19 FH Alpenfestung: 'Your bank limits broke the planes again and now they're flying out of bounds and dying again. They
# don't need strict bank limits - they just need to know how to turn better. I do a quick run with a b25 and showed you how easy it is to turn tightly
# in planes'). FACTS [V replay_20261219-184625 (scratchpad alpen\flights.py / oob.py) + bf42brain.log AIREDGE / AIRDEPART]: all three bot planes that
# took off from the Allied field (P47D x2, B26) died the same way: lift-off 58-82 m from the real border on the take-off line (-112..-124), 'AIREDGE
# ... turns right at 30 deg' at once (keeps -2..-24 m by its own reckoning) - the v59z196 departure rule flies every edge turn of a departure climb at
# DEP_BANK_DEG 30, and the turn kept that bank to its end: bank +30 for 16-20 s at h 50-90 m, 9-11 deg/s, out to 94-185 m past the border, pilot
# killed after 15-16 s outside, plane down. LOWTURN (s8t467) fired once all round (the Cub). The user's B-26 on the same field: bank 40-62 (once 94),
# nose up 10-36 deg while banking - climbing turns, vy +5..+26 - 19-30 deg/s; out at most 26 m / 74 m for 4 s / 8 s. Offline (bounds.turn from the
# three lift-off states at h ~20 m): bank 30 -> 15-173 m and 5-24 s outside, 50-70 -> inside or 10-14 m for 2-3 s. The DLL FLYTO pulls 0.9 x |sin
# bank| plus the path term x cos bank, and levels the wings itself under 20 m (ground guard). RULES [D] (switch turnwell): (1) a departure edge turn
# banks DEP_BANK_DEG only under TW_H0 over the ground, the type's edge bank (BND_BANK) from TW_H1, in between pro rata, and the steep bank when the
# turn is needed (as other edge turns, from TW_STEEP_H instead of BND_STEEP_H 60) - worked out again every tick while the turn holds, so a turn begun
# at lift-off steepens as the plane climbs; (2) an edge turn under TW_CLIMB_H at TW_CLIMB_V or faster aims TW_CLIMB_M above the plane (a climbing
# turn, the user's way: the DLL then pulls full elevator in the bank; its own guards push the nose down under 28 m/s); (3) LOWTURN keeps only real
# limits: heavy planes LOWTURN_HEAVY_TW (the Ju-52 held level at 55-60 while pulling, s8t467 FLY), no cap for slow light planes, and the sink rule
# only when the ground is under TW_SINK_T s away at that sink rate. Counters air_tw_*.
# s8t490 HARDTURN (DLL v106x; facts and law at hardTurn in bf42ai.c): a border turn is flown with full elevator at the bank the plane can carry, measured in flight, and full throttle (the ordered 45-57 m/s cut it: 62 -> 37 m/s in 4 s,
# and lift falls with the square of the speed). The brain sends 'stk 2' with its border turns when the DLL's flyrep line has the word 'hard'; HARD_BANK is only a ceiling. LOWTURN's sink rule (bank 20 deg) stays out: the DLL
# watches the ground itself. Switch hardturn (brain and DLL)
# (2) FACTS [V soak 12-21 05:05, server FLY lines]: the first Go-229 flown that way never came nearer to the border than 21 m, but its turn never ended: 50 s of circles of 150 m radius in the corner (32 deg/s at 88 m/s) until it met the hill - the
# reckoning still asked whether a 50-deg textbook turn at 90 m/s (radius 690 m) keeps clear, which is true nowhere on a 1500 m map. RULE: the reckoning (when a turn must begin, when it may end) uses the ceiling bank with HARD_SURE of the turn rate
# the plane has shown in this sortie, or its type this round (hard_note: heading change at 60 deg of bank and more), from HARD_REACH_V m/s and HARD_REACH_H m of height on: border turns begin late and end as soon as the way ahead is clear.
# s8t490 EDGEWAY. FACTS [V Maps/FH_Alpenfestung-1945 border + the same round]: planes may use only a strip 600 m wide from south to north there; the border guard asked whether a turn of 200 deg to one side stays inside (radius 150-190 m
# and the roll-in: hardly anywhere), so all planes flew border turns nearly all the time (P47D: 4 in 40 s, 113 s in the air, never at its goal; 5552 edge ticks in 90 s). RULE: the reckoned turn is over as soon as the way ahead is inside for
# EDGEWAY_S seconds of flight (bounds.turn need) - along the strip a turn of 30-60 deg does; a turn still begins when the last such way out is about to close. Switch edgeway
try: EDGEWAY_ON = _sw.flag("edgeway", True)
except Exception: EDGEWAY_ON = True
EDGEWAY_S = 5.5   # [D] = the clear way that ends a held turn
# s8t508 EDGELEAVE. FACTS [V Amiens server rounds w541-w548, FLY lines against Maps/bf1918_amiens/bounds.bin]: planes flew one steady circle for 40-308 s at a time, 8-21 % of all flying time (HansaW29 bot13: 75 s from the lift-off, h 26 -> 514 m;
# Caudron bot11: 126 + 65 + 203 s, its dive 'timeout: DLL phase 0 after 200 s'). A held border turn could end only at a spot 55 m (BND_M + 25) + the margin its type has learned (BorderLearn.extra: up to 60 m more) inside the border, and its aim stays 120 deg round for ever: a slow plane at bank 70-80 turns on a
# radius of 25-40 m, so its whole circle fits into that strip (62 of 91 ticks under 55 m) or even outside (89 of 99), and nothing ended it; every such circle taught 'went outside' = a wider margin still. RULE: nearer than that to the border (or outside) the turn rolls out towards the inside (Bounds.pull)
# once that heading is less than EDGEL_DEG away on the turn's side (EDGEL_BACK on the other), and the plane is free as soon as the way ahead is inside for EDGEWAY_S and leads away from the border (EDGEL_T s ahead: EDGEL_GAIN m farther in,
# at least BND_M). Farther in nothing changes. Switch edgeleave, counters air_edge_leave (turn over), air_edge_home (ticks rolled out)
try: EDGELEAVE_ON = _sw.flag("edgeleave", True)
except Exception: EDGELEAVE_ON = True
EDGEL_DEG, EDGEL_BACK, EDGEL_T, EDGEL_GAIN, EDGEL_IN = 120.0, 75.0, 3.0, 15.0, 90.0   # [D]
HARD_SPD, HARD_BANK, HARD_BANK_HEAVY = 90.0, 75.0, 65.0   # [D]
HARD_SURE, HARD_REACH_V, HARD_REACH_H = 0.8, 40.0, 30.0   # [D]
try: HARDTURN_ON = _sw.flag("hardturn", True)
except Exception: HARDTURN_ON = True
try: TURNWELL_ON = _sw.flag("turnwell", True)
except Exception: TURNWELL_ON = True
TW_H0, TW_H1, TW_STEEP_H, TW_CLIMB_H, TW_CLIMB_V, TW_CLIMB_M, LOWTURN_HEAVY_TW, TW_SINK_T, TW_FLOOR_M = 20.0, 30.0, 35.0, 250.0, 38.0, 60.0, 55.0, 4.0, 10.0
# s8t470 TURNLEARN (USER 2026-12-19: 'is there anyway for the AI in the mod to learn as it plays regarding flying habits/movement?' -> 'Build it').
# brainlib/turnlearn.py learns per mod and plane type, from every bot turn (DLL FLY reports) and the player's turns (tools/turnlearn.py on each round's
# replay): turn rate and climb / sink per speed and bank band, the lift-off-to-bank delay, and a bank lesson from border turns that still went out.
# USE RULES [D]: (1) the border turn reckoning (bounds.turn, the 'far' check) runs at the learned turn rate (kf: measured / g tan(bank) / v; the bots
# turned x 1.3 the textbook rate at 30 deg on Alpenfestung); (2) a departure turn's reckoning waits out the type's learned lift-off delay (the DLL
# keeps the wings level under 20 m: ~3.5 s); (3) border banks + more(type) (a turn that went outside -> steeper next time, not wider; BORDERLEARN's
# extra margin waits until the lesson is at its top), steep turns up to the steepest band this type held its height in (hold_top), never over
# turnlearn.BANK_TOP; (4) the heavy-plane low-turn cap = hold_top when steeper than LOWTURN_HEAVY_TW (learned banks only RAISE a limit: the bots
# fly 30-40 deg mostly, so their steepest held band says nothing against 55); (5) a plain FLYTO (no bank limit asked) at
# EXPLORE_H+ banks up to EXPLORE_BANK while that band is still unmeasured. Counters turnlearn_* / air_tl_*.
try:
    from . import turnlearn as _tlm
    TURNLEARN_ON = bool(_tlm.ON)
except Exception: _tlm = None; TURNLEARN_ON = False
# s8t468 BOMBAIM + BOMBFALL (USER FH Crete 2026-12-19: 'I don't think a single axis plane hit their targets with their bombs ... a system built so
# the mod can figure out the ideal dive angles and when to drop their bombs mod to mod'). FACTS [V replay 20261219-101712 (bomb 'f' rows = the DLL's
# 'ccip release' positions to 0.01 m) + bf42brain.log AIRDIVE targets, scratchpad bombtgt.py]: 34 releases; the Ju87B single bombs fell within 5 m
# of their aim point by any gravity 9.8-15 (31 deg dives, 35-45 m releases) - the release worked; but at the impact no enemy stood within 20 m of the
# aim point (nearest 29-52 m) in 8 of 10 squad-request runs: a request's aim = the MEAN of the squad's known foes within 150 m, taken when the
# squad asked (cmdsupport), kept 60 s and frozen at the dive pick - spread infantry leaves the mean on empty ground, and 20-60 s later they moved;
# the request height = the lowest own-soldier ground within 60 m (cp_ground): Hill 107 requests at y 23 and y 44 for the same hilltop (flag y 43)
# -> sticks solved for ground 20 m too low land short. Only 3 releases damaged anything (2 AA guns with their gunners near the aim point, 1 tractor).
# Bomb fall [V damage times]: 3 clean single hits fit g 10-12.6 (FH 250 / 500 kg bombs: drag 0.08 + Bomb_wing), the CCIP solves with BOMB_G 15
# (measured on base BoB, s8t382) - the shallow BF110 sticks land ~5-10 m long of their solve.
# RULES [D]: (BOMBAIM, switch bombaim) a dive on a squad request / an enemy-held point aims at the known enemy (seen within BA_AGE_S, team memory)
# whose BA_R_F x bomb-radius circle holds the most known enemies (their centre), inside BA_PICK_M of the asked point, none of our men within that
# radius + BA_OWN_PAD_M; re-picked every BA_EVERY_S until the release (a more crowded circle wins, at most BA_HOLD_S apart; within BA_NEAR_M of the
# aim or in the dive only inside BA_DIVE_M of it); aim height = the enemies' own (median), else the ground (gfloor) - not cp_ground.
# (BOMBFALL, switch bombfall) every bot bomb's real fall is measured (rounds.py: the DLL's launch record + impact record): g_eff = the gravity that
# puts the no-drag fall (the DLL's CCIP model) on the real impact - kept per bomb weapon per mod (vehicles.weapon_g, weapon_g_learned.json) and used
# by the dive aim and the CCIP solve once WG_MIN_N bombs agree; until then BOMB_G. Each impact is logged (BOMBFALL: g_eff, metres long / right of
# the aim point).
try: BOMBAIM_ON = _sw.flag("bombaim", True)
except Exception: BOMBAIM_ON = True
RACKSPEED_ON, RACK_MIN_V = _sw.flag("rackspeed", True), 15.0   # s8t509 (rule at Air.rack_speed)
try: BOMBFALL_ON = _sw.flag("bombfall", True)
except Exception: BOMBFALL_ON = True
BA_AGE_S, BA_PICK_M, BA_DIVE_M, BA_NEAR_M, BA_EVERY_S, BA_HOLD_S, BA_OWN_PAD_M, BA_R_F, BA_R_MIN = 12.0, 150.0, 25.0, 450.0, 1.0, 4.0, 10.0, 0.8, 10.0
try: STRAFECLAIM_ON = _sw.flag("strafeclaim", True)
except Exception: STRAFECLAIM_ON = True
try: FACSYNC_ON = _sw.flag("facsync", True)
except Exception: FACSYNC_ON = True
try: FACSUP_ON = _sw.flag("facsup", True)
except Exception: FACSUP_ON = True
DIVE_APP_H, DIVE_DEG, DIVE_REL_H, DIVE_SPD = 220.0, 35.0, 80.0, 75.0   # v59z17: release 45 -> 60 m (s8t46: pull-out low points 17-19 m after 44-47 m releases)
#   # v59z16 (USER s8t45: 'not bombing the ships aggressively enough'; FACT: 3 dives / 10 sorties,
# 1 hit, releases at 77-93 m; CAL hits came from 30-33 m in 17-25 deg dives): approach 350 -> 220 m (shorter climb), 45 -> 35 deg, release 80 -> 45 m
# (pull-out loss at 35 deg, 75 m/s, 40 deg/s = 18 m; the DLL keeps loss + 30 m as the floor)
CARRIER_BONUS_M = 400.0               # [D] v59z17: a carrier is preferred over a land target up to this much farther
# v59z102 (USER Market Garden test 8: 'Planes pitch up too aggressively after dropping a bomb, leading to stalling'; 'Planes should fly lower in
# general when under the threat of AA fire'; a pilot tried the fly-over-and-bail move over the uncapturable Axis base). FACTS [V test 8 logs]:
# 11 Mustang sorties; all 9 with a dive ended 'SEATEXIT ... vehicle health 15.6 % (burning below 20 %)' 3-5 s after the first or a later
# 'DIVE ok', the DLL's last report h 120-161 m at 7-16 m/s (one 43). BF42AI.log FLY trace of sortie 3: 'pulled out' at h 57 m, 51 m/s, pitch
# 16 deg; 1.3 s later in FLYTO (the next dive's set-up, its point 220 m straight above the target just bombed) 28 m/s, h 95 m, PITCH 70 deg;
# 2 s later 7 m/s at h 125 m. The FLYTO climb limit sent was 20 deg of flight path - the nose runs far ahead of the path. Two Axis flak38
# were crewed 200-290 m from the dive targets (VEHS: crew at (1070,964) and (1172,940)). Paratrooper sorties: 2, both to
# OpenSpawnPoint_axisside_ironbrdgbunker - cp_capturable false in the map data; para_target() did not ask. RULES [D]:
#   - EGRESS: after a release the plane flies straight on (its heading) to a point EGRESS_AHEAD_M away with a climb limit of CLIMB_SOFT_DEG
#     until it is EGRESS_M from the release point or EGRESS_S have passed - only then the next attack / the rearm pass is set up; dive set-up
#     and run-in climb at CLIMB_DEG at most (was 20) [V CAL: a Corsair climbs at pitch 5-7 deg, 55-60 m/s];
#   - AA: a plane that loses AA_DMG of its health in the air puts its team's planes on the LOW profile for AA_LOW_S: patrol LOW_CAP_H
#     (was CAP_H 180 m), dive approach LOW_APP_H at LOW_DIVE_DEG (was 220 m, 35 deg), minimum height LOW_MIN_H (was 80 m). [U: the DLL
#     knows the terrain, not buildings or the bridge arch - the low heights stay above 50 m for that reason];
#   - paratrooper sorties go to capturable points only (crew.capturable).
EGRESS_M, EGRESS_S, EGRESS_AHEAD_M, EGRESS_UP_M, CLIMB_SOFT_DEG, CLIMB_DEG = 450.0, 12.0, 700.0, 40.0, 8.0, 10.0
# v59z103 (USER Market Garden test 9: 'planes still pitched up and put themselves into a stall after bombing a target'). FACTS [V test 9
# BF42AI.log FLY traces, 5 releases]: the v59z102 egress (FLYTO, climb limit 8 deg) took over 0.1-0.3 s after the DLL's 'pulled out' and
# changed nothing - pitch +15..+17 deg at 'pulled out' (from -43 a second earlier: about 60-90 deg/s), then +59..+82 deg 0.8-2 s later at
# 20-42 m/s, lowest speed 8-16 m/s at h 137-179 m. The DLL's pull-out holds FULL elevator until the FLIGHT PATH points 5 deg up; by then the
# nose is far ahead of the path and still turning. Its FLYTO controller steers the flight path only (wanted path angle - path angle) - it
# does not look at the nose, so a path that already reads 8 deg up gets no push while the nose goes on to 80. The climb limit was never
# the cause; my v59z102 reading of it was wrong. NOW [D - cannot be flown offline, UNTESTED]: the brain takes the plane the moment the
# bomb counter rises (flyrep every REP_FAST_S in a dive / egress) and flies the pull-out through FLYTO with a wanted path angle it sets
# itself every tick, aim point EG_AIM_M ahead on the plane's own heading, the DLL's minimum height set to 6 m so it cannot bend the aim:
#   - path angle wanted = the path angle now + EG_RAMP_DEG, up to CLIMB_SOFT_DEG (the DLL allows 20 deg down at most: full pull while
#     steeper than that, then a damped, shrinking pull);
#   - the nose more than EG_AOA_MAX above the path and above EG_PIT_ARREST: 20 deg DOWN is wanted until it is not (the push the DLL lacks);
#   - below EG_LOW_H over the ground: EG_LOW_CLIMB_DEG up, whatever the nose does.
# The gentler pull-out needs room: DIVE_REL_H 60 -> 80 m. 'AIRTEST DIVE ok' is logged when the egress ends, with the highest pitch and the
# lowest speed of the pull-out.
# v59z104 + DLL v104h (USER 2026-11-15: 'lets do it' - the fix where it belongs, the DLL can be built in the session): the PULL-OUT is the
# DLL's again - its dive phases 2 / 3 now command a pitch rate toward a nose attitude (bf42ai.c 'v104h PULL-OUT BY NOSE ATTITUDE'). The
# brain no longer takes the plane at the release; it waits for the DLL's phase 3 ('pulled out', PULL_WAIT_S at the latest), then flies the
# egress below as before (path-angle ramp, push when the nose runs ahead - now backed by the DLL's nose guard in FLYTO). The v59z103
# take-over at the release never flew in a game. 'AIRTEST DIVE ok' adds the DLL pull-out time; highest pitch / lowest speed count from
# the release on.
EG_RAMP_DEG, EG_AOA_MAX, EG_PIT_ARREST, EG_LOW_H, EG_LOW_CLIMB_DEG, EG_AIM_M, REP_FAST_S = 5.0, 15.0, 0.0, 35.0, 6.0, 150.0, 0.1
PULL_WAIT_S = 5.0
AA_DMG, AA_LOW_S = 0.04, 120.0
LOW_APP_H, LOW_DIVE_DEG, LOW_CAP_H, LOW_MIN_H, MIN_H = 130.0, 28.0, 60.0, 35.0, 45.0   # v59z109 (USER 2026-11-15 'implement them all'; FACT [V replay
# 2vbg7sjgfc]: human fighters cruise at a median 37-52 m over the ground): patrol 180 -> 90 m over the water and at least 45 m over the ground
# (was 80; DLL v104l looks 3 s ahead for that floor); under AA threat 60 / 35 (was 70 / 50) [D]
# v59z109 STRAFING (same request; FACTS [V replay]: 39 of 229 kills from planes, fighters 27, from a median 18 m height at a median 85 m range, 14
# on infantry and 7 on jeeps; the bots' planes: air_fire_ticks 0 on ground targets in every round). DLL v104l mode 5: approach STRAFE_APP_H over
# the target, run in at STRAFE_DEG with the guns on inside 350 m, break off STRAFE_BREAK_H over it, then the v104h pull-out. Targets: enemy
# soldiers and unarmoured land vehicles the TEAM knows (team memory, STRAFE_AGE_S), none within STRAFE_FRIEND_M of own men [D values]
STRAFE_APP_H, STRAFE_DEG, STRAFE_BREAK_H, STRAFE_SPD = 70.0, 12.0, 18.0, 55.0
STRAFE_PICK_M, STRAFE_AGE_S, STRAFE_FRIEND_M, STRAFE_MAX_S, STRAFE_AMMO_FRAC = 1500.0, 8.0, 35.0, 75.0, 0.2
STRAFE_BREAK_D = 85.0   # v59z130: break-off this far from the target (human gun kills, median 85 m [V replay 2vbg7sjgfc]); see Air.strafe_prof
STRAFE_RUN_M = (STRAFE_APP_H - STRAFE_BREAK_H) / math.tan(math.radians(STRAFE_DEG))   # v59z130: 245 m of run-in ground (the pre-v59z116 runs that fired)
STRAFE_MIN_M = 300.0   # [D] the run-in needs room: at STRAFE_DEG from STRAFE_APP_H the run starts ~330 m out
REARM_EVERY = 3                       # [D] v59z16: re-attack at once after a dive; the rearm pass only every this many dives (one took 139 s)   # [D] approach height over the target, dive angle, release height, dive speed
# dive angle / release [D]: pull-out loss = v / q x (1 - cos dive): 75 m/s / 0.7 rad/s (40 deg/s, the low end of the CAL pull-out rates) x
# (1 - cos 45) = 31 m -> release at 80 m keeps ~50 m spare; the DLL raises the release height when its own estimate is higher.
DECK_LOOK_M = 50.0                    # [D] s8t53: carrier take-off - steer at the deck centre line this far ahead
REARM_MIN_H = 22.0                    # [D] s8t54: rearm-pass points at least this high over water / ground (DLL ground guard: 20 m)
WP_STALL_S = 15.0                     # [D] s8t52: a waypoint not approached 15 m closer in this long is skipped (orbit guard)
REARM_SPD, REARM_DH = 38.0, 6.0       # [D] rearm pass speed, height over the depot line
REARM_FAR, REARM_NEAR, REARM_OVER = 700.0, 300.0, 250.0   # [D] pass waypoints: astern far / astern near / beyond the bow
SWIM_MS = 1.5                         # [U] swimming speed (not measured) -> 'within a 90 s swim' = 135 m
SWIM_S = 90.0                         # USER
PARA_LO = 50.0                        # bail / fall-check height floor (v59z178: no longer the opening height - see para_step)
FREE_A, FREE_T1, PARA_CARRY_F, PARA_CHUTE_M = 19.0, 2.6, 0.8, 10.0   # [D] v59z178 land_xz: free fall 0 -> ~50 m/s in 2.6 s, ~80 % of the plane's speed kept [V replay pid 255]
TRANS_DEF_W, TRANS_DEF_CAP, TRANS_REAR_W, TRANS_REAR_M, TRANS_SWITCH_D = 0.15, 6, 0.4, 600.0, 0.25   # [D] v59z180 trans_score / target hysteresis
TRANS_VIA_N, TRANS_VIA_R, TRANS_VIA_GAIN, TRANS_VIA_MIN, TRANS_LEN_W = 8, 600.0, 0.7, 0.3, 0.4         # [D] v59z180 trans_via (flank route)
TRANS_DET_W, TRANS_DET_M, TRANS_VIA_REACH_M, TRANS_VIA_S = 0.1, 250.0, 200.0, 60.0                     # [D] v59z180 detection weight / radius, via reached / leg time limit
TRANS_LAND_M, TRANS_LAND_MAX_M, TRANS_SPAWN_LAND_M = 40.0, 120.0, 200.0   # [D] v59z178: predicted landing within these of the point (bail / best on a pass / air spawn)
PARA_OPEN_H, PARA_LAT_S, PARA_RETRY_S, PARA_TRIES, PARA_RAY_S = 18.0, 0.5, 0.6, 6, 0.1   # [D] v59z178 USER 'open 10-20 m above the ground / objects' (para_step)
PARA_RAY_AFTER_S = 1.5   # [D] v59z183: no roof ray this long after leaving the plane (it hit the C47 itself)
PARA_RETRY_FAST_S = 0.1  # [D] v59z183: next '9' this soon when the DLL says the press set no chute flag
UA_EVERY_S, UA_REC_S, UA_NEAR_M = 1.5, 10.0, 80.0   # [D] v59z186 ua_tick: one 'ejair' per plane per this long / an eject's point is handed to falls this long / this near (+60 m/s)
PARA_STEER_M = 12.0   # [D] v59z186 para_step: steer the fall toward the drop point until this near it (horizontal)
BURN_BAIL_S = 2.5     # [D] v59z188: a burning plane still over the sea with this little burn time left -> out anyway (burn_stay / pilot 'burnhome')
PARA_RELINK_H, PARA_RELINK_M, PARA_RELINK_V = 5.0, 30.0, 80.0   # [D] v59z185 para_step: a soldier change this high up, within M + V x (time since the last tracked fall position) = the DLL's relink, not a death
CHUTE_BLOCK = _sw.flag("chuteblock", True)   # v59z183 + DLL v105i: keep the native AI's instant key-9 press off the bots para_step opens (switch chuteblock)
# v59z58b PARATROOPER SORTIES (USER s8t112: 'When I steal enemy planes and take them behind enemy lines (fly, bail, cap) - this could be a good AI
# strategy'; 'Why not build and then test all 3?'). FACT s8t112 [V humans_round / HUMANVEH]: the player flew a Zero / AichiVal / SBD, bailed and took
# TopBASE (495 s) - the point the US ground push never reached. DESIGN [D]: when a brain pilot starts a sortie and its team has no paratrooper op
# running (and PARA_COOLDOWN_S has passed), the op picks an enemy / neutral point at least PARA_BEHIND_M from every own point with at most
# PARA_MAX_DEF known enemy soldiers within its radius + 40 m (fewest defenders, then farthest behind the front); after the take-off the plane
# flies there PARA_ALT high and the pilot bails PARA_DROP_M short of it (the chute rule above); on the ground its objective is that point
# (bf42brain objective_pick: ctx.para_obj) for PARA_HOLD_S. Ops and captures per map in Maps/<level>/para_learn.json; a map where >= PARA_LEARN_N
# ops captured less than PARA_MIN_RATE waits PARA_COOLDOWN_S x PARA_SLOW_F between ops.
PARA_ALT, PARA_DROP_M, PARA_BEHIND_M, PARA_MAX_DEF, PARA_COOLDOWN_S, PARA_HOLD_S = 170.0, 100.0, 150.0, 2, 150.0, 240.0
# v59z59 (s8t115 FACTS [V PARA / PARAOP lines]: SBD bot35 bailed 59 m short of TopBASE at h 104, chute open at 66 m, landed (570,1449) 90 m BEYOND
# the point below the summit cliff = 141 m of forward drift; AichiVal bot17 bailed 57 m short at h 93, chute at 51 m, landed 23 m from it):
# PARA_DROP_M 60 -> 100 m, only while still flying TOWARD the point; the bail point is kept and PARAOP 'landed' logs the drift [D]
PARA_LEARN_N, PARA_MIN_RATE, PARA_SLOW_F = 3, 0.25, 3.0
# v59z136 TRANSPORT PLANES (USER 2026-11-19, XPack2 Mimoyecques: 'The big thing about this map, is the C47's. They act as mobile air spawns. The
# pilots want to fly over and circle cap points that are important to the team to capture, whilst attempting to avoid enemy fire such as flak.
# The passengers want to bail out over said cap points and parachute down to engage the enemy/capture the points. So, whenever a plane is over a
# prioritized cap point, the passengers want to bail out and parachute down.'). FACTS [V vehicles_XPack2.json]: C47 = VTLevelBomber, seats:
# driver (no weapons), one Browning gunner, four passenger seats (C47_Passenger_PCO1-4), ai_max_speed 45; [V log s8t115 PARA lines] a bail-out
# carries the plane's speed: bailed 57-59 m short at h 93-104 m, landed 23 m / 90 m beyond the point (PARA_DROP_M 100 m 'toward' rule).
# RULES [D]: a TRANSPORT = a plane whose driver seat has no weapon and that has >= TRANS_PAX_MIN passenger seats (data, any mod). Its pilot:
# the team's attack point (commander priorities, capturable, not ours) with the best priority minus TRANS_AA_W x the AA danger at it; flies
# straight passes over it at TRANS_H above the ground along the line through it that passes farthest from known enemy AA (crewed AA guns /
# flak vehicles TRANS_AA_W 1.0, uncrewed enemy ones 0.3, danger falls to 0 at TRANS_AA_M), turning back TRANS_PASS_M beyond it - circling the
# point. Its passengers (and any passenger of a plane over such a point, a player's too): out when the plane is within PARA_DROP_M of a top
# TRANS_TOP_N attack point (or its pilot's point) and flying toward it, or within TRANS_OVER_M of it, at least PARA_LO + 30 m up, with a chute
# in the kit -> parachute (para_step) -> that point is their objective (para_obj) for PARA_HOLD_S
TRANS_PAX_MIN, TRANS_H, TRANS_PASS_M, TRANS_TURN_M, TRANS_AA_M, TRANS_AA_W, TRANS_TOP_N, TRANS_OVER_M = 2, 170.0, 450.0, 150.0, 450.0, 1.0, 2, 40.0
TRANS_THRU_M, TRANS_LEG_S, TRANS_LA_M, TRANS_ALIGN_W = 300.0, 90.0, 300.0, 0.5   # [D] v59z172 (see transport_fly): run-in aim beyond the drop point /
#   longest run-in / pass-line pursuit lookahead / weight of the turn onto a pass line vs its AA exposure
TRANS_JUMP_M = 150.0   # [D] v59z172: a transport passenger bails within this of the point while flying toward it (was PARA_DROP_M 100): on Mimoyecques
#   the edge guard keeps C47 run-ins near the south-edge points 100-130 m off in the offline sim; a bail-out drifts 80-150 m along the track (PARA logs)
# v59z136 BOARDING / SPAWNING [D]: the transport pilot waits on the ground (the rear-gunner wait, gunner_wait) until every seat is taken, or nobody
# has walked to it for TRANS_IDLE_S, or TRANS_WAIT_S; own bots on foot within crew.BOARD_BASE_M of a crewed transport standing still take its
# passenger seats (any kit with a parachute). FACTS [V XPack2 Objects.rfa C47]: the plane carries its own SpawnPoint C47_SoldierSpawn01
# (setGroup 100, setEnterOnSpawn 1, setAIEnterOnSpawn 1, offset 0/0/0); [V REFERENCE v103o] the DLL forces setAIEnterOnSpawn 0, and [V static
# 0x4AE3B2] a soldier is created at the spawn point's position + 1 m with the parent's velocity -> an AI that spawns on a flying C47 is NOT
# seated: it is out in the air at the plane [U: what the game does with a soldier made inside a flying fuselage - the SPAWNAIR / PARAFALL lines
# show it]. So: a soldier on foot falling faster than FALL_VY m/s at least PARA_LO m above the ground gets the parachute routine (para_step,
# PARAFALL); spawnsel offers the group of an own transport flying within TRANS_SPAWN_M of the bot's task point (cost = plane-to-point metres +
# TRANS_SPAWN_OVER_M) to bots with a parachute, and stops for the round after TRANS_SPAWN_TRY air spawns with no soldier seen falling or seated
PARK_H_M = 6.0   # [D] v59z162: a transport this close to the ground (origin above the floor) counts as parked (park_pilot_opt; C47 origin ~3.5 m up)
TRANS_SPAWN_HOLD_S = 45.0   # [D] v59z160: a pending air spawn holds its seat this long (the respawn wave)
TRANS_WAIT_S, TRANS_IDLE_S, FALL_VY, TRANS_SPAWN_M, TRANS_SPAWN_OVER_M, TRANS_SPAWN_TRY = 60.0, 12.0, 8.0, 600.0, 150.0, 3
TRANS_COMING_S = 60.0   # [D] v59z190: a land walker to a waiting transport counts as coming this long after it set off (see gunner_wait)
# v59z190 DROPS OVER LAND (USER 2026-11-25 09:21 test: 'Make sure when bots paradrop from the C47, they do it over land if possible. I noticed a few times
# they jumped over water and landed in the water'). FACTS [V replay 20261125-092152, scratchpad rep_paraland.py]: 31 of 80 parachute landings in the
# sea; the C47 drops for calais_neutral left at (1123-1132,1021-1040), h 123-127 m, 130-147 m before the point (sea.bin: open sea, the coast near
# z 990) on 'predicted landing 17-37 m from it' (land_xz carries ~110 m) - the men landed 22-136 m from the bail point, in the sea at (1088,1008),
# (1141,1053), (1150,1058); axis_beach drops left at (931-937,1085-1087) and landed at (927,1028) / (971,1041) / (982,1042) [D]: a planned drop
# (passenger, ua_tick) for a point on land waits until the plane is over land and was over land PARA_COAST_M back along its track
PARA_COAST_M = 30.0
# v59z58c PLANE STEALING (USER s8t114: 'No plane stealing ... build this before the next test and add it to the next test'). FACT s8t112 [V HUMANVEH]:
# the player flew a Zero and an AichiVal (Japanese planes) on the US side. FACT [V code]: crew.want_board offered a parked plane only when its team
# (own_team: crew / last crew / the spawner's template) was the bot's - an enemy-template plane, even on an airfield we hold, never. DESIGN [D]:
# every STEAL_EVAL_S, a team with no paratrooper op / steal job, past the op cooldown and with a paratrooper target picks the nearest pair of an
# EMPTY ENEMY plane parked on land (not on a ship, speed < 1, <= STEAL_MAX_GUARD known enemy soldiers within STEAL_GUARD_M) and a free brain bot
# of its team on foot within STEAL_M; that bot gets a BOARD plan for it (crew.want_board tier -5, team check skipped); its sortie becomes the
# paratrooper op at once. Also: an empty enemy plane parked within 150 m of a point we hold is free to take like our own (crew.want_board).
STEAL_EVAL_S, STEAL_M, STEAL_GUARD_M, STEAL_MAX_GUARD, STEAL_JOB_S = 10.0, 350.0, 120.0, 1, 170.0   # v59z60: guard radius 50 -> 120 m
# v59z60 (s8t130 FACT [V STEALOP]: 11 Japanese steal jobs on the US-held airfield's SBD / Corsair - 6 thieves dead 2-21 s after the job, 4 planes
# taken by US bots / the player first, 0 stolen): no steal from an airfield (a point within STEAL_CP_M) the enemy holds [D]
STEAL_CP_M = 150.0
# s8t374 OBJSTEAL (USER Battle of Britain test 2026-12-08: bailed Axis men on the English island should '... steal enemy spitfires'). FACT [V code]:
# steal_tick started a job only for a team with a paratrooper target (para_target) - none on a round with no point to take - and only for a man with
# a parachute. RULE [D]: on an objective round (objmode) neither is asked (the stolen plane flies the team's normal sorties - para_claim finds no
# paratrooper target there); a man on a demo job (VEXP) is not taken off it. Switch objsteal.
try: OBJSTEAL_ON = _sw.flag("objsteal", True)
except Exception: OBJSTEAL_ON = True
STEAL_BUSY = ("BOARD", "VFIGHT", "FIGHT", "FMOVE", "UNDERFIRE", "HEAL", "HEALGO", "REPAIR", "GREN", "SWIM", "VHUNT")
GUNNER_MAX_S = 60.0                   # [D] v59z13: longest wait for the rear gunner
GUN_COMING_S = 30.0                   # [D] s8t372 BOMBER GUNNERS: a land walker to a plane's gun seat (no deck mv_t) counts as coming this long (90 m walk + E)
try: PLANEGUN_WAIT = _sw.flag("planegun", True)   # same switch as crew.PLANEGUN_ON
except Exception: PLANEGUN_WAIT = True
SIGN_PRIOR_FAIL_N = 2   # [D] v59z160: failed take-offs on the prior pitch sign before the DLL deck test decides instead (this round)
SIGN_PRIOR_CONF, SIGN_PRIOR_N = 3, 3   # [D] v59z160: stored confidence / planes needed for the sign prior (sign_prior)
SIGN_FLIP_N = 2                       # [D] disagreeing flights before a stored sign flips
# v59z226 / s8t326 TRANSPORT ROUTES ROUND KNOWN AA (USER 2026-12-01: 'the C47's don't actively avoid flying over routes with less known AA/avoiding
# AA'). FACTS [V replays 12-01 23:06, 11-25 00:14 / 09:21, 11-30 23:41 / 23:50 + the brain logs, scratchpad p326\aa_c47\ana c47ana.py / rtest.py]:
# 41 C47 lives, all shot down; every bot sortie flew the same line - the departure climb east to ~(1390,1330), then straight SW across the coast at
# x 1100-1290, 110-145 m up, 200-330 m from the flak38 at (1094,919) and the FlakPanzer that parks at (1082,870) by calais_neutral (that flak38 is in the
# reach list of 33 of the 41 lives); the 23:06 round's bot C47s spent 15-42 s inside crewed enemy AA reach. C47 damage by shooter (5 rounds): flak38
# 3849 hp at 144-342 m (p10-max), Stationary_mg42 3130 hp at 244-588 m (median 428 m), FlakPanzer 851 hp at 162-342 m. Of the 7 bot C47s of the 23:06
# round 4 died at their drop point (0-12 s after it), 2 circling it empty 34-40 s after the drop, 1 before it. [V log + code] the v59z180 flank leg
# never flew (0 'flank route via' lines: the AA at the drop point counts on every route, so no 8-point via leg got below 0.7 x the straight run); the
# target flipped 2-4 times in a sortie's first 15 s ('-> V3_Complex', '-> axis_airport', '-> V3_Complex' 23:07:25-41); aa_threats knew every flak
# vehicle wherever it was (no sighting needed), with a 450 m linear fall-off instead of the guns' reach.
# RULES [D]: (1) AA MAP (Air.aa_map): map AA guns / MG nests (aa_threats' gun rule) at their place; flak vehicles only where team t last SAW them
# (vehicles.known, kept TRANS_AA_MEM_S) or where they FIRED at its planes (gunner.py ctx.aa_fire, TRANS_AA_FIRE_S); weight 1.0 crewed, 0.3 an empty enemy
# gun, MG nests x TRANS_MG_W; reach = the slant reach (flak: shell speed x its longest life + TRANS_FLAK_FUSE_M = 370 m flak38 / FlakPanzer, 430 m
# AA_Allies; MG nests TRANS_MG_REACH) cut to the horizontal reach at TRANS_RT_DH above the gun; aa_threats (target score, pass lines) takes its flak
# vehicles from this map too. (2) ROUTE (Air.trans_route / trans_plan): Dijkstra on a TRANS_GRID_M grid over the edge box, step cost = metres x (1 +
# TRANS_RT_W x the weights of the guns whose reach covers the cell, TRANS_RT_SOFT of it within TRANS_RT_PAD_M outside; cells nearer than
# TRANS_EDGE_KEEP_M to the box edge + TRANS_RT_BAND_ADD - s8t326 review, see below); the goal is the best of TRANS_ENTRY_N entry points TRANS_ENTRY_R m round the drop point,
# counting the straight run-in from it through the point TRANS_THRU_M beyond (TRANS_RT_EDGE_PEN when the edge guard would cut that run); the cell path
# is cut to straight legs while a cut costs <= (1 + TRANS_RT_SLACK) x the cells'. Flown leg by leg (a waypoint is reached within TRANS_VIA_REACH_M or
# passed), then the v59z172 run-in along the planned entry line; re-planned every TRANS_RT_REPLAN_S when the AA map changed (taken when TRANS_RT_HYST
# cheaper than the rest of the old one on the new map) or the plane is TRANS_RT_OFF_M off its leg (edge guard / collision turns); time limit =
# planned length / TRANS_RT_MIN_V + 30 s. (3) a new transport target is kept
# TRANS_KEEP_S. Test (rtest.py: 15 bot sorties of 3 rounds with logged targets, the replay's crewed guns at each moment): exposure until 400 m from the
# target 164 s -> 18 s; sorties that reached the target, whole run in 102 s -> 64-69 s (the drop point's own guns remain); median +600 m flown;
# plan 4-5 ms. Edge guard, collision avoidance, take-off and the pass logic are not changed. Switch transroute (0 = the v59z180 flank leg).
import heapq
TRANS_ROUTE = _sw.flag("transroute", True)   # switch transroute
TRANS_GRID_M, TRANS_EDGE_KEEP_M, TRANS_RT_W, TRANS_RT_SOFT, TRANS_RT_PAD_M, TRANS_RT_SLACK, TRANS_RT_BLOCK_F = 64.0, 400.0, 6.0, 0.3, 60.0, 0.08, 30.0   # [D] grid cell / closed edge band (a C47 turns in ~170-360 m) / cost of a metre inside a gun's reach per weight (rtest: 3-10 give the same routes) / soft share + band / leg-cut slack / edge band factor
TRANS_ENTRY_N, TRANS_ENTRY_R, TRANS_RT_EDGE_PEN = 16, 450.0, 3000.0   # [D] run-in entry points / their distance from the point (~10 s at 45 m/s to line up) / an entry whose run the edge guard would cut
TRANS_RT_DH, TRANS_MG_REACH, TRANS_MG_W, TRANS_FLAK_FUSE_M = 110.0, 450.0, 0.5, 10.0   # [V c47ana: C47s cross the coast 110-145 m up / MG42 hp on C47s median 428 m, p90 546 m / per gun 3130 hp from 11 MG nests vs 3849 from 5 flak38 ~ 0.5 / Weapons.con explodeNearEnemyDistance 10]
TRANS_AA_MEM_S, TRANS_AA_FIRE_S = 120.0, 120.0   # [D] a seen flak vehicle / a gun that fired at the team's planes stays on the map this long at that place
TRANS_RT_REPLAN_S, TRANS_RT_OFF_M, TRANS_RT_MIN_V, TRANS_KEEP_S, TRANS_RT_HYST = 10.0, 400.0, 35.0, 20.0, 0.15   # [D] re-plan check period / off-leg distance / slowest speed for the route's time limit / a new target is kept this long / a changed AA map swaps the route only when the new one is this much cheaper
# s8t326 REVIEW (flown checks rv_keep.py / rv_fly.py, real fly -> avoid -> edge_guard): (a) the x TRANS_RT_BLOCK_F edge band also covered the run-in
# of drop points near an edge (V3_Complex 443 m from the south edge, axis_airport 526 m) and its cost swamped the AA -> the band now ADDS
# TRANS_RT_BAND_ADD per metre (one crewed gun's worth; the edge guard stays the safety layer, entries stay outside the band); (b) a route that
# saves little made long detours that traded flak time for MG time (axis_beach: cost 0.85 x straight, flown 58 s vs 30 s, flak 30.9 vs 31.4 s,
# MG 76.9 vs 52.3 s) -> a route is flown only when it costs <= TRANS_RT_TAKE x the straight run (V3 0.76 / airport 0.78 kept; beach / calais /
# mimoyecques -> the v59z172 run-in); (c) the route phase ends TRANS_RT_CAP_F x the first plan's time limit after the target was taken (re-plans
# after edge / collision turns no longer extend it); (d) grid cell = max(TRANS_GRID_M, box side / TRANS_GRID_N) - plan time stays ~5 ms on 4 km maps.
TRANS_RT_BAND_ADD, TRANS_RT_TAKE, TRANS_RT_CAP_F, TRANS_GRID_N = 6.0, 0.8, 2.0, 40   # [D] review fixes above
# s8t326 SIM s326_mimo1 (guarded, 600 s): bot3 C47 after a pass over axis_beach at (797,744) planned to V3_Complex (350 m away; its east entry 714 m)
# via [(480,1184), (608,1312), (992,1376), (1312,1312), (1568,992), (1504,480)] = 2440 m round the whole AA ring, got two edge-guard turns and missed
# the point by 254 m -> a route longer than TRANS_RT_LEN_F x the straight distance to its entry + TRANS_RT_LEN_ADD is not flown (the v59z172 run-in)
# [D: the routes that cut the real sorties' exposure (V3 / airport from the north-east, test_route_exposure) are 1.6-2.0 x]
TRANS_RT_LEN_F, TRANS_RT_LEN_ADD = 2.5, 400.0
TRANS_AA_TICK_S = 2.0   # [D] review: Air.tick refreshes both teams' aa_map this often, so a flak vehicle seen while no transport flies is remembered (vehicles.known keeps 6 s)
# v59z227 / s8t327 C47 PASSENGERS JUMP IN TIME AND OVER LAND (USER 2026-12-02 after the 02:00 Mimoyecques round: 'Allied AI a few times stayed in the C47
# a bit too long, and then were forced to bail out over sea when the aircraft was too damaged, despite having plenty of chances to jump out over any cap
# points'). FACTS [V replays 12-02 02:00, 12-01 23:06, 11-30 23:41 / 23:50 (seat rows, plane / soldier tracks, hp rows) + brain logs; scratchpad
# p327\air327\ana c47pax.py, paraland.py, fit_carry.py, hploss.py]: (1) WHERE A JUMPER LANDS: 114 jumps from C47 passenger seats (bots, fall steered
# by para_step) landed along the plane's ground track +13 m (exit 40-90 m over the ground, n 35, median 66 m), -35 m (90-130, n 51, 112 m), -65 m (130-170,
# n 14, 160 m), -109 m (170+, n 14, 179 m) from the exit point, |across| p50 3-5 m - BEHIND the exit; land_xz puts them 87-196 m AHEAD (error p50 155 m,
# p90 286 m; this table left-one-round-out: p50 14 m, p90 39 m). E.g. 02:08:15 'PARADROP bot1 out of C47 over axis_beach (121 m from it, predicted landing
# 31 m from it)' - the 5 men drifted 27-36 m BACK to (962-968,988-997), into the sea; 38 of the 114 landed in the sea; the replay track of one (obj 2923):
# forward speed gone 2 s after the exit (the DLL's relink), then 28 m/s straight back along the track. The 17 unsteered pilots carried FORWARD 1.2-1.65 x
# land_xz (gunners: forward 26-87 m and 68-198 m to the side). (2) DAMAGE: 27 of 27 flown C47 lives burned; from the first 10 hp lost within 10 s to the
# burning mark p25 5.5 s, p50 8.9 s; from 75 % hp p50 ~5 s; hp/s in 5 s windows with a loss p50 9, p75 17. (3) 02:00 round: 4 sorties rode men past
# capturable points with the plane at 23-62 % hp (C47 #1388 132 m from calais_neutral at 29 %, #5970 143 m from mimoyecques at 23 %, #7703 95 m from
# mimoyecques at 62 % and 104 m from calais_neutral at 52 %) to the burning bail over the sea: 14 passengers + 3 pilots in the water; the rule looked only
# at the top-2 points + the pilot's target with land_xz's landing; the burning pilot bails with land within a 135 m swim and his passengers follow.
# RULES [D] (switch paxjump; transports only - other planes and the v59z186 'ejair' passengers unchanged):
#  - landing of a transport passenger = the plane (its row moved on to now) + pax_carry(height over the ground: sea.bin terrain / water) along its track
#    (+ the median residual of this round's landed passengers once TRANS_CARRY_LEARN_N landed: PARACARRY lines); 'dry' = that point and
#    TRANS_LAND_PAD_M before / after it on land. Every passenger jump is steered (to its point, else to that landing) as the jumps the table was measured on.
#  - healthy plane: the old rule (top-2 points + the pilot's target, landing within max(TRANS_LAND_M, r) or closest on the pass) on the new landing;
#    (a) any point the team can take once the pilot's target is more than TRANS_ANY_FAR_M away or he has made a pass;
#  - hit (lost >= TRANS_FIRE_F within TRANS_FIRE_S, kept TRANS_FIRE_KEEP_S): out over any point the team can take (own ones too when 'bail');
#    (b) 'bail' (hp <= TRANS_DMG_F, or hit with the burning mark <= TRANS_BAIL_TLEFT_S away at the measured loss rate): out at the first dry landing,
#    waiting up to TRANS_SEEK_S for a point to take the landing is about to reach while the time left allows (not below TRANS_DMG_LOW_F); the gunner too;
#  - (c) 'bail' with men aboard and their landing in the sea (unless over land heading inland): the pilot flies straight for the point on land nearest by
#    distance + TRANS_TURN_COST_M per degree of turn within TRANS_DMG_PT_M (own points + TRANS_OWN_PEN_M), else TRANS_INLAND_M past the nearest land;
#  - (d) burning: the pilot does not bail while their landing (alone: his own, land_xz x TRANS_PILOT_CARRY_F) is wet, the plane is no longer being
#    hit (loss rate <= TRANS_BURN_HIT_F x the data's burn rate), more than BURN_BAIL_S + 1 s of burn is left and that goal is in reach incl. the turn -
#    he flies on to it (AIRBURN '... flies on to'); the late bail is unchanged. The passengers are NOT kept seated at the burning mark: seat_exit_tick
#    runs before pilot() [V r327 02:04:10 SEATEXIT bot1/3/31/49/60 'leaves' before 'AIRTEST BAIL bot21'], so they leave as before; burn_stay keeps
#    only those still aboard once the pilot is in 'burnhome'.
#  Edge guard, collision avoidance, take-off, the pass / route logic and the drop-point choice are not changed.
PAX_JUMP = _sw.flag("paxjump", True)   # switch paxjump
# s8t440 DROPSIDE (USER Essen 2026-12-13: 'Passengers in the C47 were bailing out before the closest axis point, which is fine. However, they were
# bailing out on their side of the river every time as opposed to the axis side of the river, making their attacks much more difficult'). FACTS [V
# bf42brain.log, 6 drops]: 4 x 'over essen_front (closest on this pass)' with the landing 99-123 m SHORT of the point on the Allied bank, the plane
# still flying at it: 'closest' was one tick with a larger landing distance than the tick before - the carry depends on the height over the ground
# and that jumps at the river bank, and a new vehicle row corrects the extrapolated place; 2 x 'on damage' at hp 0.79-0.86, 5-7 s before the river
# (that plane still flew 13-60 s). RULES [D]: 'closest' = the point lies abeam of / behind the landing along the track; a landing with more than
# DROPSIDE_WET_M of water deeper than DROPSIDE_DEPTH on the straight line to the point does not count for that point until the plane has made a whole
# pass over it (an islet with no dry landing: the old rule then); hit passengers stay in while a landing on the point's side comes up within
# DROPSIDE_SEEK_S and the plane has hp DROPSIDE_HP_F or the time for it. Switch dropside.
DROPSIDE_ON = _sw.flag("dropside", True)
DROPSIDE_WET_M, DROPSIDE_DEPTH, DROPSIDE_SEEK_S, DROPSIDE_HP_F = 12.0, 0.5, 9.0, 0.6
# s8t361 BAIL WHERE THE FALL LANDS (USER 2026-12-06 Wake test, 'fix them all'; FACT [V bf42brain.log 21:43:11]: 'AIRTEST BAIL bot7 Zero ... land 48 m
# at h 124 m (1502,978)' - he came down at (1710,882), 241 m from land, and swam 100 s: the plane's speed carries the fall ~230 m along its track,
# and the burning rule measured land from the plane): a fighter / bomber pilot (not a transport - PAX_JUMP's trans_hold_burn has the same rule)
# whose own landing (land_xz x TRANS_PILOT_CARRY_F: his fall is not steered) would be in the sea more than a swim (SWIM_MS x SWIM_S) from land
# and from a friendly ship flies on (burnhome) toward a dry goal (trans_land_goal, within 0.8 x burn left x speed) while more than BURN_BAIL_S + 1 s
# of burn is left and the plane is not still being hit; he bails as soon as his landing is dry or a swim from land (the late bail at BURN_BAIL_S
# as before). A rear gunner over land stays aboard while his landing is wet and the pilot flies on (burn_stay). 0 = as before [D]
BAIL_CARRY = _sw.flag("bailcarry", True)   # switch bailcarry
# s8t368 SPAWNSHORT (USER 2026-12-08 Wake quick test; USER rule: planes always take off from their spawners). FACTS [V bf42brain.log 01:29:16]: 'AIRRUNWAY
# bot50 SBD at (1461,753) hd -117 ...: no clear 220 m run within +-90 deg (run not learned yet - default; longest clear 158 m at heading -117) - getting out
# (plane refused 600 s)', then STUCKPOS at the plane x4; the same refusal in every Wake log since 2026-12-06, 0 SBD take-offs; [V learned_calib.json] no
# 'sbd|run' (corsair 180.6 m x7, aichival 183.4 m x5); [V code] an unlearned type needs RUNWAY_M on the spawner lane and the TIGHT STRIP rule needs a run
# learned from RUN_TIGHT_N take-offs - it can never learn one. RULE [D] (switch spawnshort): a plane with no learned run still on its spawner (heading
# within SPAWN_LINE_DEG of the spawner's) takes the spawner's line when its RUNWAY_LANE_M lane is clear for max(LIFT_DEF_M, SPAWN_SHORT_F x the longest
# run learned by a plane of its vtype on this map, else by any plane on this map) and the climb clears the terrain; the take-off is a trusted spawner
# line, so SPAWN_TRUST_FAIL_N failed take-offs from that spawner bring the old refusal back (counter air_runway_spawn_short). Review: once its type has
# a learned run the rule still holds on every spawner, the lane then = max(LIFT_DEF_M, its own learned run) (air_runway_spawn_short_own). 0 = as before.
SPAWN_SHORT_ON = _sw.flag("spawnshort", True)
SPAWN_SHORT_F = 0.85
BAIL_TURN_DPS = 40.0   # [D] s8t361: a fighter / dive bomber's turn rate for the way back to land (the low end of the CAL pull-out rates, 40-90 deg/s)
TRANS_PAX_CARRY = ((66.0, 13.0), (112.0, -35.0), (160.0, -65.0), (179.0, -109.0))   # [V fit_carry.py, 114 jumps] (median exit height over the ground, median metres along the track to the landing) per band
TRANS_PAX_MIN_H = 50.0   # [D] lowest passenger jump over the ground [V 02:03:04 jumps 61-62 m up: '9' at 31-33 m, all landed; ordered bails go from 28 m] (was PARA_LO + 30 = 80 m over the water level)
TRANS_LAND_PAD_M = 40.0   # [V p10-p90 of the carry per band: -53..-17 m at 90-130 m, -128..-52 m at 170+] the landing +- this along the track must be land
TRANS_CARRY_LEARN_N, TRANS_CARRY_LEARN_MAX, TRANS_CARRY_KEEP = 4, 80.0, 40   # [D] landed passengers before their median residual corrects the table / cap (m) / residuals kept
TRANS_FIRE_S, TRANS_FIRE_F, TRANS_FIRE_KEEP_S = 6.0, 0.06, 12.0   # [D] 15 hp of a C47 in 6 s = 2 flak hits (median 11.8 hp a hit) or 2-3 MG hits (4.5-7.5) [V hploss / c47pax]; kept 12 s
TRANS_DMG_F, TRANS_DMG_LOW_F, TRANS_BAIL_TLEFT_S, TRANS_RATE_MIN, TRANS_RATE_SPAN_S = 0.5, 0.4, 15.0, 3.0, 2.0   # [V review burn2.py, 27 lives: <= 0.75 -> burning p25/50/75 3.6/6.4/32.4 s, 10 lives >= 20 s; <= 0.5 -> 1.7/4.0/19.6 s; replay harness 0.75 -> 0.5: dry within 150 m of a point 83 -> 89, > 300 m 18 -> 11, sea 12 = 12] bail at or below / no more seeking below / bail when the burning mark is this near / hp/s floor / shortest span of the loss rate (one burst of 2 flak hits is not 24 hp/s for long)
TRANS_SEEK_S, TRANS_SEEK_CROSS_M, TRANS_SEEK_MARGIN_S = 4.0, 120.0, 2.0   # [D] a point to take the landing reaches within 4 s and 120 m of the track is waited for, with 2 s to spare
TRANS_ANY_FAR_M = 500.0   # [D] the pilot's target this far away -> any point to take (C47 46 m/s: > 10 s)
TRANS_DMG_PT_M, TRANS_TURN_COST_M, TRANS_OWN_PEN_M, TRANS_INLAND_M = 600.0, 5.0, 150.0, 150.0   # [D] damaged goal reach (~13 s of burn x 46 m/s) / m per degree of turn (C47 radius ~370 m at 30 deg bank: 180 deg ~ 1170 m) / own-point penalty / inland push
TRANS_PILOT_CARRY_F = 1.4   # [V 17 pilot bails: real along / land_xz p50 1.23-1.65 by height band]
TRANS_BURN_HIT_F = 1.5   # [V review burn.py, 27 C47 lives: burning mark -> destroyed p50 0.4 s, 21/27 < 1 s, burn_left p50 11.5 s] loss rate above this x crit_loss = still being hit: burn_left is no guide, no burning hold
def pax_carry(h):
    """v59z227: metres along the plane's ground track from the exit to a transport passenger's landing, by the exit height over the ground (TRANS_PAX_CARRY, linear, clamped)"""
    T = TRANS_PAX_CARRY
    if h <= T[0][0]: return T[0][1]
    for (h0, a0), (h1, a1) in zip(T, T[1:]):
        if h <= h1: return a0 + (a1 - a0) * (h - h0) / max(1e-6, h1 - h0)
    return T[-1][1]
def aa_reach_h(slant, dh):
    """v59z226: horizontal reach of a gun whose rounds reach slant metres, against a plane dh metres above it"""
    return math.sqrt(max(0.0, slant * slant - dh * dh))
def aa_sig(th):
    """v59z226: a coarse signature of an AA map (50 m places, weights) - a route is re-planned when it changes"""
    return tuple(sorted((round(q[0] / 50.0), round(q[1] / 50.0), round(q[3], 1)) for q in th))
def trans_cost_grid(box, threats, grid=None, keep=None, bnd=None):
    """v59z226: per-cell cost factor over the edge box: 1 + TRANS_RT_W x the weights of the guns whose horizontal reach covers the cell (TRANS_RT_SOFT x
    within TRANS_RT_PAD_M beyond it); cells nearer than keep to the box edge + TRANS_RT_BAND_ADD (s8t326 review; was x TRANS_RT_BLOCK_F).
    grid / keep None = max(TRANS_GRID_M, box side / TRANS_GRID_N) / TRANS_EDGE_KEEP_M at call time. threats [(x, z, reach_h, weight)] -> (x0, z0, grid, nx, nz, F)"""
    x0, z0, x1, z1 = box
    if grid is None: grid = max(TRANS_GRID_M, max(x1 - x0, z1 - z0) / TRANS_GRID_N)
    if keep is None: keep = TRANS_EDGE_KEEP_M
    nx = max(2, int((x1 - x0) / grid)); nz = max(2, int((z1 - z0) / grid)); F = [1.0] * (nx * nz)
    for k in range(nx * nz):
        cx, cz = x0 + (k % nx + 0.5) * grid, z0 + (k // nx + 0.5) * grid; f = 1.0
        for tx, tz, rh, w in threats:
            d = math.hypot(cx - tx, cz - tz)
            if d <= rh: f += TRANS_RT_W * w
            elif d <= rh + TRANS_RT_PAD_M: f += TRANS_RT_W * w * TRANS_RT_SOFT
        if bnd is not None:   # s8t440 REALBORDER: the game's own border (bounds.py)
            q_ = bnd.dist(cx, cz)
            if q_ < 0.0: f += TRANS_RT_BLOCK_F
            elif q_ < BND_PT_M: f += TRANS_RT_BAND_ADD
        elif min(cx - x0, cz - z0, x1 - cx, z1 - cz) < keep: f += TRANS_RT_BAND_ADD   # s8t326 review: added, not x TRANS_RT_BLOCK_F
        F[k] = f
    return (x0, z0, grid, nx, nz, F)
def trans_seg_cost(G, ax, az, bx, bz):
    """v59z226: metres x the cell factors along a straight segment (sampled every half cell)"""
    x0, z0, g, nx, nz, F = G; L = math.hypot(bx - ax, bz - az); n = max(1, int(L / (0.5 * g))); c = 0.0
    for s in range(n):
        u = (s + 0.5) / n; px, pz = ax + (bx - ax) * u, az + (bz - az) * u
        i = min(nx - 1, max(0, int((px - x0) / g))); j = min(nz - 1, max(0, int((pz - z0) / g))); c += F[j * nx + i]
    return L * c / n
def trans_plan(G, src, entries):
    """v59z226 TRANSPORT ROUTE: Dijkstra over the cost grid G from src (x, z) to the best entry; entries [(x, z, run cost)] (the run-in from that entry,
    priced by the caller) -> (waypoints [(x, z)] ending at the entry, entry index, route cost incl. the run, the best straight src -> entry cost) or None"""
    x0, z0, g, nx, nz, F = G
    def cell(x, z): return min(nz - 1, max(0, int((z - z0) / g))) * nx + min(nx - 1, max(0, int((x - x0) / g)))
    def cen(k): return (x0 + (k % nx + 0.5) * g, z0 + (k // nx + 0.5) * g)
    s0 = cell(*src); dist = {s0: 0.0}; par = {s0: None}; pq = [(0.0, s0)]; done = set()
    D8 = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.41421356), (1, -1, 1.41421356), (-1, 1, 1.41421356), (-1, -1, 1.41421356))
    while pq:
        d, k = heapq.heappop(pq)
        if k in done: continue
        done.add(k); i, j = k % nx, k // nx
        for di, dj, ln in D8:
            ii, jj = i + di, j + dj
            if ii < 0 or jj < 0 or ii >= nx or jj >= nz: continue
            kk = jj * nx + ii; nd = d + ln * g * 0.5 * (F[k] + F[kk])
            if nd < dist.get(kk, 1e18): dist[kk] = nd; par[kk] = k; heapq.heappush(pq, (nd, kk))
    best = None; bestd = None
    for n, (ex, ez, rc) in enumerate(entries):
        ke = cell(ex, ez)
        if ke not in dist: continue
        c = dist[ke] + rc
        if best is None or c < best[0]: best = (c, n, ke)
        cd = trans_seg_cost(G, src[0], src[1], ex, ez) + rc
        if bestd is None or cd < bestd: bestd = cd
    if best is None: return None
    path = []; k = best[2]
    while k is not None: path.append(k); k = par[k]
    path.reverse(); pts = [src] + [cen(k) for k in path[1:-1]] + [(entries[best[1]][0], entries[best[1]][1])]
    cum = [0.0]
    for a, b in zip(pts, pts[1:]): cum.append(cum[-1] + trans_seg_cost(G, a[0], a[1], b[0], b[1]))
    out = [pts[0]]; a = 0
    while a < len(pts) - 1:
        b = len(pts) - 1
        while b > a + 1 and trans_seg_cost(G, pts[a][0], pts[a][1], pts[b][0], pts[b][1]) > (1.0 + TRANS_RT_SLACK) * (cum[b] - cum[a]): b -= 1
        out.append(pts[b]); a = b
    return out[1:], best[1], best[0], bestd


def seg_dist(a, b, c, d):
    """the least distance between the segments a-b and c-d in the plane (0 when they cross)"""
    def side(p, q, r): return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    if side(a, b, c) * side(a, b, d) < 0.0 and side(c, d, a) * side(c, d, b) < 0.0: return 0.0
    def pt(p, q, r):
        ux, uz = q[0] - p[0], q[1] - p[1]; n = ux * ux + uz * uz; t = max(0.0, min(1.0, ((r[0] - p[0]) * ux + (r[1] - p[1]) * uz) / n)) if n > 0.0 else 0.0
        return math.hypot(p[0] + ux * t - r[0], p[1] + uz * t - r[1])
    return min(pt(a, b, c), pt(a, b, d), pt(c, d, a), pt(c, d, b))


class Air:
    def __init__(self, ctx, naval, here, level):
        self.ctx, self.nv, self.crew, self.veh = ctx, naval, naval.crew, naval.veh
        self.here = here   # v59z232: airframes_<mod>.json (af_box)
        self.st = {}; self.rep = {}; self.sent = {}; self.repq = {}; self.para = {}; self.sorties = []; self.nsort = 0; self.sum_t = 0.0
        self.land = None
        self.chute_rep = 0
        if hasattr(ctx, "on"): ctx.on("chute ", self._on_chute)   # v59z183: DLL v105i 'chute i 1|0' replies (native / blocked counts)
        try:
            import numpy as np
            if naval.sea is not None:
                jj, ii = np.where(naval.sea <= 0.0)
                self.land = np.stack([(ii + 0.5) * naval.cell, (jj + 0.5) * naval.cell], 1).astype("f4") if len(ii) else None
        except Exception as e: ctx.log(f"AIR land cells failed {e!r}")
        self.test = self.load_test(here, level)
        self.tall = None   # v59z116: the level's trees (brainlib/tall.py)
        try:
            from . import tall as _tall, level as _lv
            self.tall = _tall.load(here, level, list(_lv.CURRENT.get("chain") or []), ctx.log)
        except Exception as e: ctx.log(f"TALL load failed {e!r} - planes know no trees")
        self.bld = None   # s8t417 BLDHEIGHTS: the level's buildings (brainlib/bldheights.py)
        if BLDH_ON:
            try:
                from . import bldheights as _bh; self.bld = _bh.load(here, level, ctx.log, trees=BLDTREES_ON)
            except Exception as e: ctx.log(f"BLDHEIGHTS load failed {e!r} - planes know no buildings")
        self._edge_log = {}; self._hardw = {}   # s8t490 HARDTURN (2): plane type -> shown turn rate, deg/s at 55 m/s
        # v59z167 COMBAT AREA (USER 2026-11-22: 'Planes occasionally kill themselves flying out of bounds and not getting back in bounds within the 9
        # second count down'. FACTS [V Maps/*/map.json 'combat_area' from the levels' Init.con game.setActiveCombatArea]: LD_Omaha_Day1 (935,850,800,800),
        # Omaha_Beach (512,512,1024,1024), Market_Garden (256,256,1792,1792), Stalingrad (320,52,416,416), XPack1_cassino (128,128,896,896), XPack1_Anzio,
        # Tobruk, FH_Omaha - smaller than the world; edge_guard knew only the world square (naval.json 'world'); the 17:00 Mimoyecques round (no combat
        # area: its Init.con line is 'rem') had 0 AIREDGE 'outside' and every pilot death 435-919 m inside. Argument order: min x, min z, size x, size z
        # [V LD_Omaha 935 850 800 800 - a max smaller than the min otherwise]): the guard's box = the combat area clipped to the world, else the world
        W_ = float(getattr(naval, "world", 0.0) or 0.0); self.box = (0.0, 0.0, W_, W_) if W_ else None
        try:
            ca_ = json.load(open(os.path.join(here, "Maps", level, "map.json"))).get("combat_area")
            if ca_ and len(ca_) == 4 and float(ca_[2]) > 100.0 and float(ca_[3]) > 100.0:
                x0_, z0_, x1_, z1_ = float(ca_[0]), float(ca_[1]), float(ca_[0]) + float(ca_[2]), float(ca_[1]) + float(ca_[3])
                if W_: x0_, z0_, x1_, z1_ = max(0.0, x0_), max(0.0, z0_), min(W_, x1_), min(W_, z1_)
                if x1_ - x0_ > 100.0 and z1_ - z0_ > 100.0: self.box = (x0_, z0_, x1_, z1_)
        except (OSError, ValueError, TypeError, AttributeError): pass
        ctx.log(f"AIR edge box {tuple(round(q) for q in self.box) if self.box else None} ({'combat area' if self.box and W_ and self.box != (0.0, 0.0, W_, W_) else 'world'}, world {W_:.0f} m)")
        self.bnd = None   # s8t440 REALBORDER (rules at REALBORDER_ON): the game's own border, painted ground included
        if REALBORDER_ON:
            try:
                from . import bounds as _bd; self.bnd = _bd.load(here, level, ctx.log)
            except Exception as e: ctx.log(f"BOUNDS load failed {e!r} - the combat area rectangle is used")
            if self.bnd is not None:
                b_ = self.bnd.box; self.bnd_pt = min(BND_PT_M, 0.4 * max(self.bnd.D))
                if b_[2] - b_[0] > 100.0 and b_[3] - b_[1] > 100.0: self.box = b_
                m_ = self.bnd.meta; ctx.log(f"AIR real border: {m_['out']:.0f} % of the map is out of bounds (painted ground {m_['m7']:.0f} %), the rest lies inside {tuple(round(q) for q in b_)}, points kept {self.bnd_pt:.0f} m inside")
        ctx.bounds = self.bnd; self.blearn = None
        if self.bnd is not None:   # s8t441 BORDERLEARN (brainlib/borderlearn.py)
            try:
                from . import borderlearn as _bl; self.blearn = _bl.BorderLearn(ctx, self.veh, os.path.join(here, "Maps", level), self.bnd) if _bl.ON else None
            except Exception as e: ctx.log(f"BORDERLEARN not used: {e!r}")
        self.tlearn = None
        if TURNLEARN_ON:   # s8t470 TURNLEARN
            try:
                from . import level as _lv_tl; self.tlearn = _tlm.TurnLearn(ctx, here, _lv_tl.CURRENT.get("mod"))
                if self.blearn is not None: self.blearn.on_loss = lambda tpl, out_s, what: self.tlearn.lesson(tpl, None, out_s, BND_M, f"{what} after {out_s:.0f} s out of bounds")
            except Exception as e: ctx.log(f"TURNLEARN not used: {e!r}")
        self.bordervia = BORDERVIA_ON
        self.pops = {}; self.pop_t = {1: -1e9, 2: -1e9}   # v59z58b paratrooper ops per team
        self.steal = {}; self.steal_t = 0.0                 # v59z58c plane-steal jobs per team
        self.notaxi = taxisim.notaxi(level); self.lines_path = os.path.join(here, "Maps", level, "takeoff_lines.json")   # v59z129: proven ground take-off lines (learn_line)
        try: import json as _j; self.lines = [q for q in (_j.load(open(self.lines_path)) or []) if isinstance(q, dict)]
        except (OSError, ValueError, TypeError): self.lines = []
        self.plearn_path = os.path.join(here, "Maps", level, "para_learn.json")
        try: import json as _j; self.plearn = _j.load(open(self.plearn_path))
        except (OSError, ValueError): self.plearn = {"ops": 0, "caps": 0, "landed": 0}
        ctx.on("flyrep ", self._rep)
        ctx.on("fly ", lambda m: (m.startswith("fly err") and ctx.log(f"FLY reply {m.strip()}")))
        ctx.log(f"AIR on: land cells {0 if self.land is None else len(self.land)}, test {self.test or 'off'}")
    # ------------------------------------------------------------------ test mode
    def load_test(self, here, level):
        """airtest.txt: 'level <key>', 'pilots <n>' (bots in planes at once, both teams), 'dogfight 1' (fighters pursue any enemy plane, no sight
        limit), 'mission cap|dive|auto'. Off when missing / empty / another level."""
        try: rows = _sw.rows("airtest")
        except OSError: return None
        if not rows: return None
        lv = [r[1] for r in rows if r[0].lower() == "level" and len(r) > 1]
        if lv and lv[0].lower() != str(level).lower(): return None
        t = dict(pilots=4, dogfight=0, mission="auto")
        for r in rows:
            if r[0].lower() == "pilots" and len(r) > 1: t["pilots"] = int(r[1])
            elif r[0].lower() == "dogfight" and len(r) > 1: t["dogfight"] = int(r[1])
            elif r[0].lower() == "mission" and len(r) > 1: t["mission"] = r[1].lower()
        return t
    def test_slots(self):
        """airtest: how many more bots may board planes now"""
        if not self.test: return 0
        n = sum(1 for p in self.ctx.plan.values() if p and p.get("state") == "BOARD" and p.get("craft") and (self.veh.v.get(p["craft"]) or {}).get("vtype") in PLANE_VT)
        n += sum(1 for s in self.st.values() if (self.ctx.bots.get(s["i"]) or {}).get("veh") == s["root"])
        return max(0, self.test["pilots"] - n)
    # ------------------------------------------------------------------ DLL state
    def _rep(self, m):
        p = m.split()
        try:
            i = int(p[1])
            if p[2] == "off": self.rep[i] = dict(off=True, t=time.time()); return
            k = {p[j]: j for j in range(2, len(p))}
            g = lambda key, n=0: float(p[k[key] + 1 + n])
            pv_ = self.rep.get(i)   # s8t369 (USER 2026-12-08 Wake test: rounds.jsonl air_fire_ticks 0 in 37 sorties - counted nowhere): a report whose DLL fire-frame count rose = one fire tick
            if pv_ is not None and not pv_.get("off") and "fire" in k and int(g("fire")) > int(pv_.get("fire") or 0): self.ctx.inc("air_fire_ticks")
            self.rep[i] = dict(off=False, t=time.time(), m=int(g("m")), ph=int(g("ph")), x=g("pos"), y=g("pos", 1), z=g("pos", 2), vx=g("v"), vy=g("v", 1), vz=g("v", 2),
                               spd=g("spd"), h=g("h"), bank=g("bank"), pitch=g("pitch"), gam=g("gam"), hd=g("hd"), signs=(int(g("signs")), int(g("signs", 1)), int(g("signs", 2))),
                               fire=int(g("fire")), bombs=int(g("bombs")), noplane=int(g("noplane")), salvo=(int(g("salvo")) if "salvo" in k else 0), hard="hard" in k, lk=(g("lk") / 1e4 if "lk" in k else None), rk=(g("rk") / 10.0 if "rk" in k else None))
        except (ValueError, IndexError, KeyError): self.ctx.inc("flyrep_bad")
    def signs(self, tpl):
        out = []
        for ax in ("roll", "pitch", "yaw"):
            c = self.crew.cal.get((tpl, ax)); out.append(int(c[0]) if c and c[1] >= 1 else 0)
        # v59z160: unknown pitch sign -> the sign every learned plane shares (sign_prior), until it failed SIGN_PRIOR_FAIL_N take-offs.
        # v59z196 (USER Anzio 2026-11-28: 'The BF110 can and should take off. Any placed empty plane on any map can easily take off'. FACTS [V
        # learned_calib.json]: all 17 learned plane types store roll +1 / pitch -1 / yaw +1, 13 of them at confidence 5; [V bf42brain.log] the BF110
        # started every sortie with signs [0, -1, 0], so dep_ok was False: no FLYTO departure climb, the take-off test planned with CLIMB_GRAD0 0.10,
        # and its only clear line ran into the hill): roll and yaw take the shared sign the same way [D]
        if (self.__dict__.get("_pfail") or {}).get(tpl, 0) < SIGN_PRIOR_FAIL_N:
            for k_, ax in enumerate(("roll", "pitch", "yaw")):
                if out[k_] == 0: out[k_] = self.sign_prior(ax)
        return out
    def sign_prior(self, ax):
        """v59z160 (USER Mimoyecques 2026-11-22: 'AW-52 pilots don't pitch up and crash on take off'. FACTS [V log + learned_calib.json]: 3 of 3 AW-52
        and 4 of 4 Ho 229 sorties died 9 s in, still on the runway ('takeoff NO', last h 0.8-5.5 m, 44-61 m/s); both stored pitch +1, learned on the
        first sortie of each - a crashed one (DLL deck test) - then confirmed by every crash (end_sortie learned the sign the brain itself had sent);
        BF42AI.log FLY row 1 (AW-52, sign +1): nose-up commanded past vrot, pitch +2.0 -> -1.3 -> -2.8 -> -11.8 deg, q to -24 deg/s; the 11 other
        planes (Aichi Val, SBD(-T), Zero, Corsair, Mustang, PZL P.11, Bf 109, Ju 87, Goblin, Natter, C47) all store pitch -1 at confidence 5; [V XPack2
        Physics.con / Objects.con] the AW-52 and Ho 229 pitch surfaces are the Goblin's copies (RudderBackLeft/Right, c_PIPitch, at z -5.306, same
        rotation and lift), only their engines sit at z +4, y +0.5): an axis with no stored sign starts with the sign that every plane stored at
        SIGN_PRIOR_CONF or more agrees on (at least SIGN_PRIOR_N planes); otherwise 0 (the DLL tests it) [D]"""
        # s8t463: crew.cal also holds 3-part keys (s8t461 STEERVOTE (name, 'steer+', 'water')) - unpacking them as pairs threw in every plane tick (AIRFIGHT failed 254x)
        kv_ = [(k_[0], c) for k_, c in self.crew.cal.items() if isinstance(k_, tuple) and len(k_) == 2 and k_[1] == ax and c and c[1] >= SIGN_PRIOR_CONF and isinstance(k_[0], str)]
        vals = {int(c[0]) for _, c in kv_}
        n = len(kv_)
        return vals.pop() if (len(vals) == 1 and n >= SIGN_PRIOR_N) else 0
    def prior_failed(self, st):
        """v59z160: a take-off that failed on a prior sign (no stored sign for the template; v59z196: any axis) counts toward SIGN_PRIOR_FAIL_N"""
        r_ = self.rep.get(st["i"]) or {}
        if not (st.get("air_t") or (r_.get("spd") or 0.0) > 15.0): return   # no take-off roll (sim s8t244: a Ho 229 with no clear runway left its seat after 1 s)
        sg0_ = st.get("sg0") or (0, 0, 0)   # v59z196: any axis flown on a prior (roll / yaw too) counts
        if any(sg0_[k_] != 0 and not ((self.crew.cal.get((st["tpl"], ax_)) or [0, 0])[1] >= 1) for k_, ax_ in enumerate(("roll", "pitch", "yaw"))):
            c_ = self.takeoff_collided(st) if SIGN_FIX else None   # v59z232 (rule at SIGN_FIX): a collision says nothing about the signs
            if c_:
                self.ctx.inc("air_sign_coll_skip"); self.ctx.log(f"AIRSIGN {st['tpl']} prior signs {tuple(sg0_)}: take-off ended in a collision ({c_}) - not counted against them"); return
            pf = self.__dict__.setdefault("_pfail", {}); pf[st["tpl"]] = pf.get(st["tpl"], 0) + 1
            self.ctx.log(f"AIRSIGN {st['tpl']} prior signs {tuple(sg0_)}: take-off failed ({pf[st['tpl']]}/{SIGN_PRIOR_FAIL_N})")
    def learn_signs(self, tpl, sg, ok=True, sg0=None):
        """a flight's DLL-found signs -> crew.cal (kept in learned_calib.json); a stored sign flips after SIGN_FLIP_N disagreeing flights [D].
        v59z160: ok = the take-off succeeded. A flight that never finished its take-off teaches no pitch sign (its deck test is unproven - the AW-52 /
        Ho 229 +1 came from one) and no axis the brain itself gave it (sg0 = the signs sent at the sortie start: the DLL only echoes them)"""
        for k_, (ax, s) in enumerate(zip(("roll", "pitch", "yaw"), sg)):
            if s == 0: continue
            if not ok and (ax == "pitch" or (sg0 is not None and sg0[k_] != 0)): continue
            c = self.crew.cal.get((tpl, ax))
            if c is None or c[1] == 0: self.crew.cal[(tpl, ax)] = [float(s), 1, 0]; self.ctx.log(f"AIRSIGN {tpl} {ax} {s:+d} (new)"); continue
            if int(c[0]) == s: c[1] = min(c[1] + 1, 20); c[2] = 0
            else:
                c[2] += 1; self.ctx.log(f"AIRSIGN {tpl} {ax}: flight found {s:+d}, stored {int(c[0]):+d} (disagree {c[2]})")
                if c[2] >= SIGN_FLIP_N: c[0], c[1], c[2] = float(s), 1, 0; self.ctx.inc("airsign_flip")
    def tk_watch(self, st, W, r, h):
        """v59z232 (rule at SIGN_FIX): once per vehicle poll during the take-off - the plane's hp, the hp of every vehicle within COLL_R_M and the last
        speed / height; the snapshot of the poll BEFORE the current one is kept too (a collision shows in the poll that also drops the plane)"""
        vv_ = self.veh.v
        if r is not None or W.get("speed") is not None: st["tk_sh"] = (r["spd"] if r else (W.get("speed") or 0.0), h)
        if st.get("tk_src") is vv_: return
        near_ = {}
        for o_ in vv_.values():   # ships left out [D]: a deck crash always dents the plane's own ship - that says nothing about another vehicle in the way
            if o_.get("root") == W.get("root") or o_.get("x") is None or not self.veh.alive(o_) or self.nv.is_ship(o_): continue
            if abs(o_["x"] - W["x"]) < COLL_R_M and abs(o_["z"] - W["z"]) < COLL_R_M and math.dist((o_["x"], o_.get("y") or 0.0, o_["z"]), (W["x"], W.get("y") or 0.0, W["z"])) < COLL_R_M:
                near_[o_["root"]] = (o_.get("hp"), o_.get("name"))
        st["tk_prev"] = st.get("tk_cur"); st["tk_cur"] = (W.get("hp"), near_); st["tk_src"] = vv_
    def takeoff_collided(self, st):
        """v59z232 (rule at SIGN_FIX): why this take-off ended in a collision (text), else None"""
        snap_ = st.get("tk_prev") if st.get("tk_src") is self.veh.v else st.get("tk_cur")   # the poll before the one that shows the hit
        if snap_ is None: snap_ = st.get("tk_cur")
        if snap_ is None: return None
        W = self.veh.v.get(st["root"]); hp0_, near_ = snap_
        hit_ = W is None or not self.veh.alive(W) or (hp0_ is not None and W.get("hp") is not None and W["hp"] < hp0_ - COLL_HP_EPS)
        if not hit_: return None
        for root_, (hp1_, nm_) in near_.items():
            o_ = self.veh.v.get(root_)
            if o_ is None or not self.veh.alive(o_) or (hp1_ is not None and o_.get("hp") is not None and o_["hp"] < hp1_ - COLL_HP_EPS):
                return f"{nm_} within {COLL_R_M:.0f} m lost health / went in the same vehicle poll"
        sp_, h_ = st.get("tk_sh") or (None, None)
        if near_ and sp_ is not None and h_ is not None and sp_ < self.vrot(st["tpl"]) and h_ < COLL_LOW_H:   # a wrong yaw prior can also run a plane off its line: only with a vehicle at hand
            return f"hit on the ground roll at {sp_:.0f} m/s (vrot {self.vrot(st['tpl']):.0f}), {h_:.1f} m up, {', '.join(sorted({str(n_) for _, n_ in near_.values()}))[:60]} within {COLL_R_M:.0f} m"
        return None
    def dep_bank(self, h, k):
        """s8t469 TURNWELL (1): a departure edge turn's bank at h m over the ground - DEP_BANK_DEG under TW_H0, BND_BANK[k] from TW_H1, pro rata between"""
        if h <= TW_H0: return DEP_BANK_DEG
        if h >= TW_H1: return BND_BANK[k]
        return DEP_BANK_DEG + (BND_BANK[k] - DEP_BANK_DEG) * (h - TW_H0) / (TW_H1 - TW_H0)
    def bnd_spd(self, st, k):
        """s8t490 EDGEHOLD (rule at turnlearn.EDGEHOLD): the speed a border turn is flown at - BND_SPD[k], or the speed this type holds its height at when that is faster"""
        hs = self.tlearn.hold_spd(st.get("tpl")) if self.tlearn is not None else None
        if hs is not None and hs > BND_SPD[k]: self.ctx.inc("air_edgehold_spd"); return hs
        return BND_SPD[k]
    def best_bank(self, tpl, v, b, h):
        """s8t490 EDGEHOLD: turnlearn.best_bank with a counter"""
        q = self.tlearn.best_bank(tpl, v, b, h) if self.tlearn is not None else b
        if q < b: self.ctx.inc("air_edgehold_bank")
        return q
    def steep_bank(self, k, tpl, v, more, h=None):
        """s8t469 / s8t470: the bank of a needed steep border turn - BND_STEEP[k]; TURNLEARN: at least the steepest band this type held its height in at
        about speed v (hold_top), + its border lesson (more), at most turnlearn.BANK_TOP"""
        tl = self.tlearn
        if tl is None: return BND_STEEP[k]
        ht = tl.hold_top(tpl, v); b = max(BND_STEEP[k], ht if ht is not None else 0.0) + more
        if b > BND_STEEP[k]: self.ctx.inc("air_tl_steeper")
        return self.best_bank(tpl, v, min(_tlm.BANK_TOP, b), h)   # s8t490 EDGEHOLD
    def learned_bank(self, st, r):
        """s8t372 EDGE TURN: the 75th percentile of |bank| this plane type held above EDGE_LEARN_H (DLL FLY 'bank'), from EDGE_LEARN_N samples on
        (all sorties of the game); clamped to [AIR_EDGE_BANK 30, AIR_EDGE_BANK_DEF 50]; None before that"""
        tp = (st.get("tpl") or "").lower(); B = self.__dict__.setdefault("_bank_l", {}); s = B.setdefault(tp, [])
        b_, h_ = r.get("bank"), r.get("h")
        if b_ is not None and h_ is not None and h_ > EDGE_LEARN_H and len(s) < 4000 and time.time() - st.get("_bl_t", 0.0) >= 0.5:
            st["_bl_t"] = time.time(); s.append(abs(b_))
        if len(s) < EDGE_LEARN_N: return None
        c = self.__dict__.setdefault("_bank_c", {})
        if c.get(tp, (0,))[0] != len(s) // 50:
            q = sorted(s)[int(0.75 * len(s))]; c[tp] = (len(s) // 50, min(AIR_EDGE_BANK_DEF, max(30.0, q)))
            if not self.__dict__.setdefault("_bank_logged", set()) & {tp}: self._bank_logged.add(tp); self.ctx.log(f"AIREDGE {tp}: learned turn bank {c[tp][1]:.0f} deg (p75 of {len(s)} airborne samples) - the edge turn uses it")
        return c[tp][1]
    def pass_pt(self, x, z, hr_):
        """s8t388 RUNKEEP (c): the dive-pass point straight ahead (PASS_M, RUNKEEP_PASS_M with the switch), kept RUNKEEP_PASS_IN inside the map box"""
        d_ = RUNKEEP_PASS_M if RUNKEEP_ON else PASS_M; px, pz = x + math.sin(hr_) * d_, z + math.cos(hr_) * d_
        bx = getattr(self, "box", None)
        if RUNKEEP_ON and bx:
            m_ = min(RUNKEEP_PASS_IN, 0.3 * min(bx[2] - bx[0], bx[3] - bx[1])); px, pz = self.keep_in(px, pz, m_)
        return (px, pz)
    def pass_more(self, dv, x, z, tx, tz, dh, dstart):
        """s8t506 PASSROOM (rule at PASSROOM_ON): the go-round's point is reached, but the plane is still too near for a dive -> a point farther out (x, z), None = turn in now"""
        need = 0.8 * dstart + PASSROOM_M
        if dh >= need or dv.get("pass_n", 0) >= PASSROOM_N: dv["pass_n"] = 0; return None
        ux, uz = (x - tx) / max(1.0, dh), (z - tz) / max(1.0, dh); d_ = need + 125.0; px, pz = tx + ux * d_, tz + uz * d_; bx = getattr(self, "box", None)
        if bx: px, pz = self.keep_in(px, pz, min(RUNKEEP_PASS_IN, 0.3 * min(bx[2] - bx[0], bx[3] - bx[1])))
        if math.hypot(px - x, pz - z) < 125.0 or math.hypot(px - tx, pz - tz) < dh + 60.0: dv["pass_n"] = 0; return None   # the map's edge
        dv["pass_n"] = dv.get("pass_n", 0) + 1; self.ctx.inc("air_pass_more"); return (px, pz)
    def inb(self, x, z, m):
        """s8t440: (x, z) at least m metres inside the border (real border: at most self.bnd_pt is asked for)"""
        if self.bnd is not None: return self.bnd.dist(x, z) >= min(m, self.bnd_pt)
        bx = getattr(self, "box", None)
        return (not bx) or (bx[0] + m <= x <= bx[2] - m and bx[1] + m <= z <= bx[3] - m)
    def keep_in(self, x, z, m):
        """s8t440: (x, z) moved at least m metres inside the border (real border: at most self.bnd_pt)"""
        if self.bnd is not None: return self.bnd.pull(x, z, min(m, self.bnd_pt))
        bx = getattr(self, "box", None)
        return (min(bx[2] - m, max(bx[0] + m, x)), min(bx[3] - m, max(bx[1] + m, z))) if bx else (x, z)
    def hard_reckon(self, i, st, r, v, h, dep):
        """s8t490 HARDTURN (2): (bank, turn rate / textbook rate) the border reckoning uses for a plane whose DLL flies hard turns, from the rate it showed in this sortie or its type this round; None = the old reckoning"""
        if not HARDTURN_ON or not r.get("hard") or dep or v < HARD_REACH_V or h < HARD_REACH_H: return None
        w = st.get("hard_w") or self._hardw.get(st.get("tpl"))
        if w is None: return None
        b = HARD_BANK_HEAVY if st.get("vt") in ("VTBomber", "VTLevelBomber") else HARD_BANK; self.ctx.inc("air_hardturn_reckon")
        return b, max(0.3, min(2.0, HARD_SURE * w * v / 55.0 / math.degrees(9.81 * math.tan(math.radians(b)) / v)))
    def hard_note(self, st, r, now):
        """s8t490 HARDTURN (2): the heading rate of a hard turn (deg/s at 55 m/s: it grows with the speed), measured between two reports at 60 deg of bank and more"""
        v = math.hypot(r["vx"], r["vz"]); p = st.get("hard_p"); c = (now, math.degrees(math.atan2(r["vx"], r["vz"])), abs(r.get("bank") or 0.0)); 
        if v < HARD_REACH_V or c[2] < 60.0: st["hard_p"] = None; return
        if p is None or now - p[0] > 1.5: st["hard_p"] = c; return
        if now - p[0] < 0.4: return
        w = abs(wrap(c[1] - p[1])) / (now - p[0]) / (v / 55.0); st["hard_p"] = c; o = st.get("hard_w"); st["hard_w"] = w if o is None else 0.7 * o + 0.3 * w
        self._hardw[st.get("tpl")] = st["hard_w"]
    def edge_cls(self, st):
        """s8t440: 0 = transport (heavy turn model), 1 = any other plane"""
        if st.get("edge_vt") is None:
            W_ = self.veh.v.get(st.get("root")) or {"name": st.get("tpl")}
            st["edge_vt"] = st.get("vt") if (st.get("vt") in ("VTBomber", "VTLevelBomber") and self.is_transport(W_)) else "light"
        return 1 if st["edge_vt"] == "light" else 0
    def edge_leaving(self, x, z, ux, uz, v, d_in, mg):
        """s8t508 EDGELEAVE (rule at EDGELEAVE_ON): in the strip along the border - does the way ahead (unit vector ux, uz) lead away from it and stay inside?"""
        if not EDGELEAVE_ON or d_in <= 0.0 or d_in >= mg + 25.0: return False
        B = self.bnd; d_ = B.dist(x + ux * EDGEL_T * v, z + uz * EDGEL_T * v)
        return d_ >= max(BND_M, min(mg + 25.0, d_in + EDGEL_GAIN)) and B.ray(x, z, ux, uz, EDGEWAY_S * v) >= EDGEWAY_S * v
    def edge_home(self, x, z, vx, vz, d_in, mg, side):
        """s8t508 EDGELEAVE: the heading (rad) towards the inside a held turn rolls out on, None = the turn goes on round"""
        if not EDGELEAVE_ON or d_in >= mg + 25.0: return None
        q = self.bnd.pull(x, z, mg + EDGEL_IN); dx, dz = q[0] - x, q[1] - z
        if math.hypot(dx, dz) < 10.0: return None
        h_ = math.atan2(dx, dz); a_ = wrap(math.degrees(h_ - math.atan2(vx, vz)))
        return h_ if abs(a_) <= (EDGEL_DEG if a_ * side >= 0.0 else EDGEL_BACK) else None
    def edge_guard_b(self, i, st, mode, tgt, now):
        """s8t440 REALBORDER (rules at REALBORDER_ON): edge_guard against the game's own border -> (mode, target) to fly instead, or None"""
        B = self.bnd; r = self.rep.get(i)
        if mode < 2 or r is None or r.get("off") or now is None or time.time() - r.get("t", 0) > 2.0: return None
        x, z, vx, vz = r["x"], r["z"], r["vx"], r["vz"]; v = math.hypot(vx, vz); d_in = B.dist(x, z); bank = r.get("bank") or 0.0; h = r.get("h") or 0.0
        dep = st.get("phase") == "takeoff" and st.get("dep_t") is not None; k = self.edge_cls(st)
        tl = self.tlearn; tp_ = st.get("tpl"); more_ = tl.more(tp_) if tl is not None else 0.0   # s8t470 TURNLEARN (3)
        hold = st.get("edge_dir") is not None; bl = self.blearn
        mg = BND_M + (bl.extra(tp_) if bl is not None and not dep and (tl is None or more_ >= _tlm.MORE_MAX) else 0.0)   # s8t441: + what this type's turns need more (s8t470: once steeper turns are used up)
        er_ = st.get("edge_rec")
        if er_ is not None: er_[1] = min(er_[1], d_in); er_[2] += max(0.0, min(0.5, now - er_[3])) if d_in < 0.0 else 0.0; er_[3] = now
        if v > 5.0:
            bm = (self.dep_bank(h, k) if TURNWELL_ON else DEP_BANK_DEG) if dep else BND_BANK[k]; rr = BND_ROLL[k]; es_ = self.bnd_spd(st, k); vt = v if (dep or v <= es_) else 0.5 * (v + es_); f = vt / v
            kf_, lag_ = 1.0, 0.0
            if tl is not None:   # s8t470 TURNLEARN (1)-(3)
                bm = self.best_bank(tp_, vt, min(_tlm.BANK_TOP, bm + more_), h); kf_ = tl.kf(tp_, vt, bm)   # s8t490 EDGEHOLD
                lg_ = tl.lag(tp_) if dep else None
                if lg_ is not None: lag_ = max(0.0, lg_ - (now - st["dep_t"]))
            hb_ = self.hard_reckon(i, st, r, v, h, dep)   # s8t490 HARDTURN (2)
            if hb_ is not None: bm, kf_ = hb_; vt = v; f = 1.0; lag_ = 0.0
            far = 2.0 * vt * vt / (9.81 * math.tan(math.radians(bm))) / kf_ + v * (BND_LOOK_S + 0.5 + 2.0 * bm / rr + lag_) + BND_M
            if d_in > far: free = True; hold = False
            else:
                c = st.get("edge_c")
                if c is None or now - c[0] > 0.12 or c[2] != (mode in (4, 5), dep):
                    o = {s: B.turn(x, z, vx * f, vz * f, bank, s, bm, rr, lag=max(BND_LOOK_S, lag_), kf=kf_, need=EDGEWAY_S * v if EDGEWAY_ON else None) for s in (1, -1)}
                    c = st["edge_c"] = (now, o, (mode in (4, 5), dep))
                o = c[1]; lim = BND_OUT_S if mode in (4, 5) else (BND_OUT_CHASE_S if mode == 3 and k == 1 else 0.0)
                if lim > 0.0 and bl is not None: lim = max(0.0, lim - bl.out_cut(st.get("tpl")))   # s8t441
                st["edge_may"] = lim if er_ is None else max(lim, st.get("edge_may", 0.0))   # s8t509 TURNTEACH
                def ok(m): return any(q[0] >= m or (lim > 0.0 and q[1] <= lim) for q in o.values())
                free = ok(mg)
                if hold:   # the turn goes on until the way ahead is clear again
                    ray = B.ray(x, z, vx / v, vz / v, 2000.0); tq = None if tgt is None or mode != 2 else (tgt[0], tgt[2]) if B.dist(tgt[0], tgt[2]) > 0.0 else B.pull(tgt[0], tgt[2], 60.0)
                    if now >= st.get("edge_min", 0.0) and ok(mg + 25.0) and (ray >= 5.5 * v or (tq is not None and ray > min(math.hypot(tq[0] - x, tq[1] - z), 3.0 * v)
                            and abs(wrap(math.degrees(math.atan2(tq[0] - x, tq[1] - z) - math.atan2(vx, vz)))) < 60.0)): hold = False
                    else: free = False
                if (hold or not free) and (not hold or now >= st.get("edge_min", 0.0)) and self.edge_leaving(x, z, vx / v, vz / v, v, d_in, mg):   # s8t508 EDGELEAVE
                    if hold: self.ctx.inc("air_edge_leave")
                    free = True; hold = False
        else: free = d_in > BND_M; bm = min(_tlm.BANK_TOP, BND_BANK[k] + more_) if tl is not None else BND_BANK[k]; hold = hold and not free; kf_, lag_ = 1.0, 0.0; hb_ = None
        if free and not hold:
            st["edge_dir"] = None; st["edge_b"] = None
            if er_ is not None:
                st["edge_rec"] = None
                if bl is not None and not er_[4]: bl.note_turn(st.get("tpl"), er_[0], er_[1], er_[2])
                if tl is not None: tl.lesson(tp_, er_[1], er_[2], mg, f"border turn {'went %.0f m outside' % -er_[1] if er_[1] < 0 else 'kept %.0f m' % er_[1]}{', %.0f s out' % er_[2] if er_[2] > 0 else ''}", st.get("edge_may", 0.0))   # s8t470 TURNLEARN (3)
            if mode != 2 or dep or tgt is None: return None
            if B.dist(tgt[0], tgt[2]) >= 40.0:
                if not BORDERVIA_ON or v <= 5.0: return None
                vc = st.get("via_c"); kv = (round(tgt[0]), round(tgt[2]))
                if vc is None or vc[1] != kv or now - vc[0] > 0.4: vc = st["via_c"] = (now, kv, B.via(x, z, tgt[0], tgt[2], now, m=60.0))
                if vc[2] is None or vc[2] == (tgt[0], tgt[2]): return None
                self.ctx.inc("air_border_via"); return 2, (vc[2][0], tgt[1], vc[2][1])
            # a goal beyond the border: straight on when it lies ahead (the turn comes at the last safe moment), else a point inside
            L = math.hypot(tgt[0] - x, tgt[2] - z)
            if v > 5.0 and L > 1.0 and abs(wrap(math.degrees(math.atan2(tgt[0] - x, tgt[2] - z) - math.atan2(vx, vz)))) < 25.0:
                ux, uz = (tgt[0] - x) / L, (tgt[2] - z) / L; L2 = min(L, max(60.0, B.ray(x, z, ux, uz) - 20.0)); return 2, (x + ux * L2, tgt[1], z + uz * L2)
            q = B.pull(tgt[0], tgt[2], 60.0); return 2, (q[0], tgt[1], q[1])
        if not hold:
            if v > 5.0:
                o = {s: B.turn(x, z, vx * f, vz * f, bank, s, bm, rr, lag=max(0.3, lag_), kf=kf_, need=EDGEWAY_S * v if EDGEWAY_ON else None) for s in (1, -1)}
                want = 0.0 if tgt is None else wrap(math.degrees(math.atan2(tgt[0] - x, tgt[2] - z) - math.atan2(vx, vz)))
                s = max((1, -1), key=lambda q: (-o[q][1], min(o[q][0], 5.0), q * want)); mn, to = o[s]   # both stay inside: the goal's side
                st["edge_b"] = self.steep_bank(k, tp_, vt, more_, h) if (mn < mg and (TURNWELL_ON or not dep) and h >= (TW_STEEP_H if TURNWELL_ON else BND_STEEP_H)) else bm
                st["edge_need"] = mn < mg   # s8t469 TURNWELL (1): the bank is worked out again each tick
            else: s, mn, to = 1, d_in, 0.0; st["edge_b"] = bm
            st["edge_rec"] = [mn, d_in, 0.0, now, dep or v <= 5.0 or st["edge_b"] != bm or hb_ is not None]   # s8t441: reckoned least distance, the real one, seconds outside; a steeper turn than reckoned teaches nothing
            st["edge_dir"] = float(s); st["edge_min"] = now + 1.5; self.ctx.inc("air_edge_turn_right" if s > 0 else "air_edge_turn_left")
            if st.get("phase") == "strafe" and st.get("strafe"): st["strafe"]["edges"] = st["strafe"].get("edges", 0) + 1   # s8t498 STRAFEFIT
            if now - self._edge_log.get(i, -1e9) > 5.0:
                self._edge_log[i] = now; self.ctx.inc("air_edge_turn")
                self.ctx.log(f"AIREDGE bot{i} {st['tpl']} at ({x:.0f},{z:.0f}) {d_in:.0f} m from the real border{' (outside)' if d_in < 0 else ''}, {v:.0f} m/s, bank {bank:.0f}: turns {'right' if s > 0 else 'left'} at {st['edge_b']:.0f} deg"
                             f" (keeps {mn:.0f} m{', %.0f s outside' % to if to else ''}), was {('off', 'TAKEOFF', 'FLYTO', 'PURSUE', 'DIVE', 'STRAFE')[mode] if mode < 6 else mode} ({st.get('why', '')})")
        st["edge_until"] = now + 0.3; self.ctx.inc("air_edge_ticks")
        if TURNWELL_ON and hold and st.get("edge_dir") is not None:   # s8t469 TURNWELL (1): a held turn's bank from the height now (a departure turn steepens as it climbs)
            nb_ = self.steep_bank(k, tp_, v, more_, h) if (st.get("edge_need") and h >= TW_STEEP_H) else bm
            if nb_ != st.get("edge_b"): st["edge_b"] = nb_; self.ctx.inc("air_tw_rebank")
        if d_in < 0: self.ctx.inc("air_edge_outside")
        ha = math.atan2(vx, vz) + st["edge_dir"] * math.radians(120.0) if v > 5.0 else math.atan2(0.5 * (B.box[0] + B.box[2]) - x, 0.5 * (B.box[1] + B.box[3]) - z)
        hq_ = self.edge_home(x, z, vx, vz, d_in, mg, st["edge_dir"]) if v > 5.0 else None   # s8t508 EDGELEAVE
        if hq_ is not None: ha = hq_; self.ctx.inc("air_edge_home")
        gx, gz = x + math.sin(ha) * 400.0, z + math.cos(ha) * 400.0   # a carrot 120 deg round on the chosen side (the DLL turns the short way to it), never reached
        if TURNWELL_ON and not dep and h < TW_CLIMB_H and v >= TW_CLIMB_V:   # s8t469 TURNWELL (2): a climbing turn
            self.ctx.inc("air_tw_climb"); return 2, (gx, max(r["y"] + TW_CLIMB_M, self.floor(gx, gz) + MIN_H), gz)
        return 2, (gx, max(r["y"], self.floor(gx, gz) + MIN_H), gz)
    def edge_guard(self, i, st, mode, tgt, now):
        """v59z116 MAP EDGE (USER quick test 2026-11-16: 'the axis planes flying out of bounds and subsequentially killing themselves'. FACTS [V
        BF42AI.log FLY lines, FH Fall_Weiss-1939, world 1024 m, no combat area in the level files]: 8 of 11 sorties left the map - by 160-230 m
        (Ju 87 last at (663,1225), Bf 109 at (1088,995), PZL P.11 at (842,-230) and (758,-190)), 4 ended 'plane destroyed / gone' out there;
        air.py knew no map edge: the patrol circle is 350 m round a point, the dive run-in flies 1.8 dive distances out). Rule [D]: a plane in
        the air that is within AIR_EDGE_M of the world's edge, or will cross it within AIR_EDGE_S at its present velocity, flies to a point
        AIR_EDGE_IN_M inside the map for at least AIR_EDGE_HOLD_S, whatever its mission wanted; FLYTO targets are kept AIR_EDGE_M inside.
        -> (mode, target) to fly instead, or None"""
        if self.bnd is not None: return self.edge_guard_b(i, st, mode, tgt, now)   # s8t440
        bx = getattr(self, "box", None); r = self.rep.get(i)   # v59z167: the combat area (else the world square) - see __init__
        if not bx or mode < 2 or r is None or r.get("off") or now is None or time.time() - r.get("t", 0) > 2.0: return None
        x0, z0, x1, z1 = bx; cx, cz = (x0 + x1) / 2.0, (z0 + z1) / 2.0
        mi_ = min(AIR_EDGE_IN_M, 0.4 * min(x1 - x0, z1 - z0)); me_ = min(AIR_EDGE_M, 0.3 * min(x1 - x0, z1 - z0))   # small areas (Stalingrad 416 m): margins scaled down
        x, z, vx, vz = r["x"], r["z"], r["vx"], r["vz"]
        d_in = min(x - x0, z - z0, x1 - x, z1 - z)
        if DIRECT_ON and mode == 4 and r.get("ph") in (1, 2) and d_in > me_: return None   # s8t383: a diving plane pulls out on its own
        # per side: (distance in, closing speed, inward normal) - the side crossed first (or the nearest one when outside) is the one to turn from
        sides_ = [(x - x0, -vx, (1.0, 0.0)), (x1 - x, vx, (-1.0, 0.0)), (z - z0, -vz, (0.0, 1.0)), (z1 - z, vz, (0.0, -1.0))]
        tts_ = [(0.0 if d_ <= 0 else (d_ / c_ if c_ > 1 else 1e9)) for d_, c_, _ in sides_]
        tt = min(tts_) if d_in > 0 else 0.0
        ks_ = min(range(4), key=lambda k: (tts_[k], sides_[k][0]))
        # v59z168 TURN RADIUS (18:52 test FACT [V log]: C47 bot53 told to turn at (538,289) 'crossing in 6 s' at 19:03:56, still crossed - (634,-4)
        # 'outside' 19:04:02, back in by 19:04:05, air_edge_outside 95 ticks; 6 s at 50 m/s = 300 m, a 50 m/s turn at 30 deg bank has a radius of
        # ~440 m): the warning time also covers the turn - (radius v^2 / (g tan bank) + AIR_EDGE_LAG_S of roll-in) / v, never less than AIR_EDGE_S [D]
        # v59z169 (19:40 test FACTS [V BF42AI.log FLY lines + bf42brain.log]: C47 bot46 'crossing in 11 s' at (621,446) 20:01:33, then a LEFT turn at
        # bank -44..-50 through south: (546,297) (535,194) (567,94) (638,18) (735,-19) (838,-8) (927,50) - radius ~220 m, it went the short way to the
        # NE back point (907,856), i.e. THROUGH the edge; AW-52 bot23 the same at (240,183) -> (289,-8) (385,-57) (489,-50), out ~6 s, then dead; AW-52
        # bot35 warned at 353 m, hold over after 4 s, back to 'pursue HO229' toward the west edge, out at (-6,1482) 13 s later): (a) the warning
        # distance also holds the edge margin; (b) the turn direction is chosen, not left to the DLL's short way to a back point: a full-bank turn
        # (radius, roll-in) is simulated both ways over 200 deg and the one keeping farthest from EVERY edge is held by commanding a point 120 deg
        # round in that direction (first try with an inward + along-the-edge point failed a corner case in the offline flight sim); (c) the hold lasts
        # until the plane no longer closes on any edge within its turn-around distance (not a fixed 4 s); (d) no PURSUE of a target within the
        # margin of the edge / outside it [D]
        # v59z196 (USER Anzio 2026-11-28: 'The bots are not using the planes as intended on this map'. FACTS [V replay 20261127-234207 + BF42AI.log
        # FLY rows + bf42brain.log]: all 3 bot Mosquito sorties flew one steady right-hand circle (bank 50.4 deg, ~51 m/s, radius ~196 m, centre
        # ~(1205,925)) from the take-off until the pilot was gone 72-73 s in, crossing the combat area's south edge (z 768) on every lap; the same
        # in the 10:38 and 11:45 rounds (6 sorties, 'left the seat' / 'pilot gone' 53-73 s in, dives 0); the Mosquito is a VTLevelBomber, so the
        # guard assumed the C47's 30 deg bank and 4 s lag: a 459 m radius and a 783 m turn-around distance at 51 m/s - more than half the 1280 m
        # box, so (c) 'closing on an edge within its turn-around distance' was true at every point of the circle and the hold never ended;
        # [V vehicles_XPack1.json] Mosquito / BF110 carry weapons in the driver seat - not transports): (1) the heavy turn model (AIR_EDGE_BANK /
        # AIR_EDGE_LAG) is for VTBomber and transport planes only, armed level bombers turn like the rest (AIR_EDGE_BANK_DEF = the bank the DLL
        # holds in the turn); (2) the hold ends when the time to the first edge crossing along the plane's own velocity is at least its turn-around
        # time again (the test that starts a turn), not when no edge it closes on lies within that distance sideways [D]
        ek_ = st.get("edge_vt")
        if ek_ is None:
            W_ = self.veh.v.get(st.get("root")) or {"name": st.get("tpl")}
            if EDGE_LEARN_ON:   # s8t372 EDGE TURN (rule at EDGE_LEARN_ON): the heavy model for transports only
                ek_ = st["edge_vt"] = st.get("vt") if (st.get("vt") in ("VTBomber", "VTLevelBomber") and self.is_transport(W_)) else "light"
            else: ek_ = st["edge_vt"] = st.get("vt") if (st.get("vt") == "VTBomber" or (st.get("vt") == "VTLevelBomber" and self.is_transport(W_))) else "light"
        vh_ = math.hypot(vx, vz); lag_ = AIR_EDGE_LAG.get(ek_, AIR_EDGE_LAG_S)   # v59z172: per type
        dep_ = st.get("phase") == "takeoff" and st.get("dep_t") is not None   # v59z196: a departure-climb edge turn banks DEP_BANK_DEG (fly)
        lb_ = self.learned_bank(st, r) if EDGE_LEARN_ON else None   # s8t372: the bank this type really holds in its turns
        if vh_ > 5.0:
            bk0_ = lb_ if lb_ is not None else AIR_EDGE_BANK.get(ek_, AIR_EDGE_BANK_DEF)
            if RUNKEEP_ON and ek_ == "light": bk0_ = max(bk0_, RUNKEEP_BANK)   # s8t388 RUNKEEP (a)
            hard_ = EDGEHARD_ON and ek_ == "light" and not dep_   # s8t394 EDGEHARD (rules at EDGEHARD_ON)
            if hard_: bk0_ = max(bk0_, EDGEHARD_BANK); me_ = min(me_, EDGEHARD_M)
            bk_ = math.radians(min(bk0_, DEP_BANK_DEG) if dep_ else bk0_)
            vt_ = 0.5 * (vh_ + min(vh_, EDGEHARD_SPD)) if hard_ else vh_
            need_ = (vt_ * vt_ / (9.81 * math.tan(bk_)) + vh_ * (min(lag_, EDGEHARD_LAG) if hard_ else lag_) + me_) / vh_
            if tt < need_ and not tt < AIR_EDGE_S and now >= st.get("edge_until", 0.0): self.ctx.inc("air_edge_turn_early")
        else: need_ = AIR_EDGE_S
        if EDGEHARD_ON and mode == 4 and r.get("ph") == 0 and tgt is not None and d_in > me_ and vh_ > 5.0 and st.get("edge_dir") is None:   # s8t394 EDGEHARD: the run-in goes on
            tin_ = min(tgt[0] - x0, tgt[2] - z0, x1 - tgt[0], z1 - tgt[2]); dt_ = math.hypot(tgt[0] - x, tgt[2] - z)
            if tin_ >= me_ and dt_ + EDGEHARD_POST_M < tt * vh_ and abs(wrap(math.degrees(math.atan2(tgt[0] - x, tgt[2] - z)) - math.degrees(math.atan2(vx, vz)))) < 30.0:
                self.ctx.inc("air_edge_run_ok"); return None
        tgt_near_ = (mode == 3 and tgt is not None and min(tgt[0] - x0, tgt[2] - z0, x1 - tgt[0], z1 - tgt[2]) < me_
                     and (vh_ <= 5.0 or d_in < 2.0 * vh_ * need_))   # (d) a chase toward the edge from within twice the turn-around distance
        if tgt_near_: self.ctx.inc("air_edge_no_chase")
        closing_near_ = d_in > 0 and tt < need_   # v59z196: still crossing an edge sooner than it can turn round (was: any edge closer than need_m sideways while closing at > 0.5 m/s)
        hold_ = st.get("edge_dir") is not None and (st.get("edge_until", 0.0) > now or closing_near_ or d_in < me_)
        if d_in < me_ or tt < max(AIR_EDGE_S, need_) or tgt_near_:
            if not hold_:
                # (b) the turn direction: a full-bank turn each way (radius, roll-in) simulated over 200 deg - the one keeping farthest from every edge
                R_ = (vh_ * vh_ / (9.81 * math.tan(bk_))) if vh_ > 5.0 else 150.0
                h0_ = math.atan2(vx, vz); best_ = None
                for dr_ in (1.0, -1.0):   # +1 = right (heading grows)
                    px_, pz_ = x + vx * lag_, z + vz * lag_; h_ = h0_; mn_ = min(px_ - x0, pz_ - z0, x1 - px_, z1 - pz_)
                    for _ in range(20):
                        hm_ = h_ + dr_ * math.radians(5.0); px_ += math.sin(hm_) * R_ * math.radians(10.0); pz_ += math.cos(hm_) * R_ * math.radians(10.0); h_ += dr_ * math.radians(10.0)
                        mn_ = min(mn_, px_ - x0, pz_ - z0, x1 - px_, z1 - pz_)
                    if best_ is None or mn_ > best_[0]: best_ = (mn_, dr_)
                st["edge_dir"] = best_[1]; self.ctx.inc("air_edge_turn_right" if best_[1] > 0 else "air_edge_turn_left")
            st["edge_until"] = now + AIR_EDGE_HOLD_S; hold_ = True
        elif hold_ and st.get("edge_until", 0.0) <= now: self.ctx.inc("air_edge_hold_inward")   # (c) still closing on a near edge after the minimum hold
        if not hold_: st["edge_dir"] = None
        if hold_ and st.get("edge_dir") is not None:
            # a point 120 deg round in the chosen direction, 400 m out: the DLL turns the short way to it = that way, and keeps turning while held
            ha_ = math.atan2(vx, vz) + st["edge_dir"] * math.radians(120.0) if vh_ > 5.0 else math.atan2(cx - x, cz - z)
            g = (x + math.sin(ha_) * 400.0, z + math.cos(ha_) * 400.0)
            g = (min(x1 - me_, max(x0 + me_, g[0])), min(z1 - me_, max(z0 + me_, g[1])))
            self.ctx.inc("air_edge_ticks")
            if d_in < 0: self.ctx.inc("air_edge_outside")
            if now - self._edge_log.get(i, -1e9) > (5.0 if d_in < 0 else 15.0):
                self._edge_log[i] = now; self.ctx.inc("air_edge_turn"); self.ctx.log(f"AIREDGE bot{i} {st['tpl']} at ({x:.0f},{z:.0f}) {d_in:.0f} m from the edge of the {'combat area' if bx != (0.0, 0.0, getattr(self.nv, 'world', 0.0), getattr(self.nv, 'world', 0.0)) else 'map'} ({'outside' if d_in < 0 else 'crossing in %.0f s' % tt if tt < 1e8 else 'near'}), was {('off', 'TAKEOFF', 'FLYTO', 'PURSUE', 'DIVE', 'STRAFE')[mode]} ({st.get('why', '')}) -> back to ({g[0]:.0f},{g[1]:.0f})")
            return 2, (g[0], max(r["y"], self.floor(g[0], g[1]) + MIN_H), g[1])
        if mode == 2: return 2, (min(x1 - me_, max(x0 + me_, tgt[0])), tgt[1], min(z1 - me_, max(z0 + me_, tgt[2])))
        return None
    def avoid(self, i, st, now):
        """v59z168 MID-AIR COLLISIONS (USER 2026-11-22 after the 18:52 test: 'Yes, fix both' - the edge turn and planes ramming). FACTS [V 18:52
        log]: pilot deaths in the same second within 25 m: Ho 229 bot45 (PURSUE AW52 553 m since 18:55:31) + C47 bot2 (climbing out, h 53) at
        (1394,1353) 18:55:49 - not even its target; AW-52 bot26 (PURSUE HO229 since 18:54:53) + Ho 229 bot5 at (1036,555) 18:56:08, both ~67 m/s,
        h 96-103; [V 17:00 log] 4 more such pairs; [V air.py] no plane had any collision test (FLYTO / PURSUE steer straight at points / targets).
        RULE [D]: an airborne brain pilot (FLY report fresh, h >= AV_MIN_H) predicts the closest approach to every other airborne plane over AV_LOOK_S
        (constant velocities: FLY report of a brain pilot, else the V row moved on by its age); closest < AV_R m, or already within AV_NEAR_M and
        closing -> for AV_HOLD_S it flies (FLYTO) AV_ESC_M away from where the other will be, and AV_DY up when it is the higher one (tie: the
        lower bot number) else down (never below AV_FLOOR_M over the ground / water); dead ahead -> both turn right. -> escape point or None"""
        av_ = st.get("av")
        if av_ is not None and now < av_[0]: return av_[1]
        r = self.rep.get(i)
        if r is None or r.get("off") or time.time() - r.get("t", 0.0) > 1.0 or (r.get("h") or 0.0) < AV_MIN_H: return None
        P = (r["x"], r["y"], r["z"]); Vo = (r["vx"], r["vy"], r["vz"]); best = None; wall = time.time()
        ag_ = AGGRO_ON and st.get("phase") == "dive" and (self.veh.v.get(st.get("root")) or {}).get("vtype") in TR_VT   # s8t415 AGGRO (c)
        for W in self.veh.v.values():
            if W.get("vtype") not in PLANE_VT or W.get("root") == st.get("root") or not self.veh.alive(W) or W.get("x") is None: continue
            d_ = self.crew.driver_of(W); rr = self.rep.get(d_) if d_ is not None else None
            if rr and not rr.get("off") and wall - rr.get("t", 0.0) < 0.5: Q = (rr["x"], rr["y"], rr["z"]); Vq = (rr["vx"], rr["vy"], rr["vz"])
            else:
                age = max(0.0, min(1.0, wall - (W.get("t") or wall))); Vq = (W.get("vx") or 0.0, W.get("vy") or 0.0, W.get("vz") or 0.0)
                Q = (W["x"] + Vq[0] * age, (W.get("y") or 0.0) + Vq[1] * age, W["z"] + Vq[2] * age)
            if (W.get("speed") or 0.0) < 15.0 and Q[1] < self.floor(Q[0], Q[2]) + 8.0: continue   # parked / rolling on the ground
            rel = (Q[0] - P[0], Q[1] - P[1], Q[2] - P[2]); rv = (Vq[0] - Vo[0], Vq[1] - Vo[1], Vq[2] - Vo[2])
            d0 = math.sqrt(sum(c * c for c in rel)); vv = sum(c * c for c in rv)
            if d0 > AV_LOOK_S * 260.0: continue   # two planes closing at most ~260 m/s
            tca = max(0.0, min(AV_LOOK_S, -sum(rel[k] * rv[k] for k in range(3)) / vv)) if vv > 1e-6 else 0.0
            cpa = tuple(rel[k] + rv[k] * tca for k in range(3)); dmin = math.sqrt(sum(c * c for c in cpa))
            closing = sum(rel[k] * rv[k] for k in range(3)) < 0.0
            if FIGHTKEEP_ON and st.get("fight_t") is not None and W.get("root") == st.get("fight_root") and dmin >= FIGHTKEEP_TGT_R: continue   # s8t390 FIGHTKEEP (a): not away from the plane we attack
            if RUNKEEP_ON and (st.get("phase") == "dive" or (FIGHTKEEP_ON and st.get("fight_t") is not None)) and dmin >= RUNKEEP_AV_R and self.veh.v.get(st.get("root")) is not None and self.veh.vteam(W) in (1, 2) and self.veh.vteam(W) == self.veh.vteam(self.veh.v[st["root"]]): continue   # s8t388 RUNKEEP (b): a friend passing clear of a bomb run
            if ag_ and (dmin >= AGGRO_AV_R or tca > AGGRO_AV_T): self.ctx.inc("air_aggro_noavoid"); continue   # s8t415 AGGRO (c): the bomb run first
            if dmin < AV_R or (d0 < AV_NEAR_M and closing):
                if best is None or tca < best[0]: best = (tca, dmin, d0, W, cpa, Q)
        if best is None: return None
        tca, dmin, d0, W, cpa, Q = best
        hx, hz = -cpa[0], -cpa[2]; hn = math.hypot(hx, hz)
        if hn < 5.0:   # dead ahead / behind: turn right (the other does the same)
            vh = math.hypot(Vo[0], Vo[2]) or 1.0; hx, hz = Vo[2] / vh, -Vo[0] / vh; hn = 1.0
        hx, hz = hx / hn, hz / hn
        up = P[1] > Q[1] + 3.0 or (abs(P[1] - Q[1]) <= 3.0 and i < (self.crew.driver_of(W) if isinstance(self.crew.driver_of(W), int) else 10 ** 6))
        ex, ez = P[0] + hx * AV_ESC_M, P[2] + hz * AV_ESC_M
        bx_ = getattr(self, "box", None)
        if bx_: m_ = min(AIR_EDGE_M + 30.0, 0.3 * min(bx_[2] - bx_[0], bx_[3] - bx_[1])); ex, ez = self.keep_in(ex, ez, m_)   # v59z169: never an escape over the edge
        ey = P[1] + AV_DY if up or (r.get("h") or 0.0) - AV_DY < AV_FLOOR_M else P[1] - AV_DY   # h = the FLY report's height over ground / water
        pt = (ex, ey, ez); st["av"] = (now + AV_HOLD_S, pt); self.ctx.inc("air_avoid")
        lg_ = self.__dict__.setdefault("_av_log", {})
        if now - lg_.get(i, -1e9) > 5.0:
            lg_[i] = now
            self.ctx.log(f"AIRAVOID bot{i} {st.get('tpl')} at ({P[0]:.0f},{P[1]:.0f},{P[2]:.0f}): {W.get('name')} {d0:.0f} m, closest {dmin:.0f} m in {tca:.1f} s"
                         f" -> {'climbs' if ey > P[1] else 'dives'} away to ({ex:.0f},{ey:.0f},{ez:.0f}) for {AV_HOLD_S:.1f} s (was {st.get('why', '')})")
        return pt
    def dive_start_d(self, app_h, ddeg, spd):
        """s8t381 CCIP: the DLL's dive-start distance (v105y: early by the pitch-over arc) for a plane app_h over the target"""
        tg_ = max(0.1, math.tan(math.radians(ddeg)))
        if not CCIP_ON: return app_h / tg_
        R_ = max(30.0, spd or 60.0) / DIVE_PITCH_RAD; dr_ = R_ * (1.0 - math.cos(math.radians(ddeg)))
        return R_ * math.sin(math.radians(ddeg)) + max(0.0, app_h - dr_) / tg_
    def direct_prof(self, i, st, W, dv, r, x, y, z, app_h, ddeg, rel):
        """s8t383 DIRECT -> (approach height, dive deg, release height) for the height the plane will have at the dive start when it flies straight
        at the target climbing; the profile itself when that is enough; frozen once the DLL dives"""
        ad_ = dv.get("adapt")
        if ad_ is not None and r is not None and r.get("m") == 4 and r.get("ph", 0) >= 1: return ad_
        tx, ty, tz = dv["pt"]; spd = (r or {}).get("spd") or 60.0
        cg_ = min(0.35, max(0.05, 0.8 * self.climb_grad(st.get("tpl") or (W.get("name") or "").lower())))
        dh = math.hypot(tx - x, tz - z); he = (y - ty) + cg_ * max(0.0, dh - self.dive_start_d(app_h, ddeg, spd))
        cap_ = min(app_h, DIRECT_CAP_H)   # USER 2026-12-09: 'They can bomb from much lower altitudes' - never climb past DIRECT_CAP_H for a dive
        if SITEGRESS_ON:   # s8t392 SITEGRESS (c): through known AA (or slow) - a low, fast approach
            aa_ = self.sit_aa(st["team"], time.time()) if st.get("team") is not None else []
            n_ = max(1, int(dh // 100.0)); thr_ = spd < SIT_SPD_MIN or any(math.hypot(ax - (x + (tx - x) * k / n_), az - (z + (tz - z) * k / n_)) < rh for k in range(n_ + 1) for ax, az, rh, w in aa_)
            capaa_ = AAH_APP_CAP_H if AAHIGH_ON else SIT_AA_CAP_H   # s8t404 AAHIGH (b)
            if thr_ and cap_ > capaa_:
                cap_ = capaa_
                if not dv.get("sit_log"): dv["sit_log"] = True; self.ctx.inc("air_sit_lowapp"); self.ctx.log(f"AIRSIT bot{i} {W['name']} on {dv['name']}: " + ("slow" if spd < SIT_SPD_MIN else "the run crosses known AA") + f" - approach at most {capaa_:.0f} m over it")
        if he >= app_h - DIVEAPP_TOL_M and cap_ >= app_h: ad_ = (app_h, ddeg, rel)
        else:
            a2 = min(cap_, max(DIRECT_MIN_H, he)); k_ = min(1.0, a2 / max(1.0, app_h))
            ad_ = (round(a2 / 10.0) * 10.0, float(round(max(DIRECT_DEG_MIN, min(ddeg, ddeg * math.sqrt(k_))))), round(max(DIRECT_REL_MIN, min(rel, rel * k_)) / 5.0) * 5.0)
        if AAHIGH_ON and W.get("vtype") in ("VTBomber", "VTLevelBomber") and ad_[2] < AAH_BOMBER_REL:   # s8t404 AAHIGH (c): a bomber releases above the deadly band
            rl_ = min(AAH_BOMBER_REL, ad_[0] - 20.0)
            if rl_ > ad_[2]: dv["rel_pre_aah"] = ad_[2]; ad_ = (ad_[0], ad_[1], float(round(rl_ / 5.0) * 5.0)); self.ctx.inc("air_aahigh_rel")
        if ad_ != dv.get("adapt"):
            if ad_[0] < app_h and not dv.get("adapt_log"):
                dv["adapt_log"] = True; self.ctx.inc("air_direct_low")
                self.ctx.log(f"AIRDIRECT bot{i} {W['name']} on {dv['name']}: straight in, {he:.0f} m over it expected at the dive start - dive {ad_[1]:.0f} deg from {ad_[0]:.0f} m, release {ad_[2]:.0f} m (profile {ddeg:.0f} deg / {app_h:.0f} / {rel:.0f})")
            dv["adapt"] = ad_
        return ad_
    def trans_vary(self, st, t, now, cx, cz, k):
        """s8t395 VARYPATH (b)(2) -> extra run cost (m) of transport entry k at drop point (cx, cz): the team's recent uses + a per-sortie random part"""
        import random as _rnd
        jit_ = st.setdefault("vp_tr_jit", {})
        if (round(cx), round(cz), k) not in jit_:
            h_ = (self.__dict__.get("_vp_tr") or {}).get((t, round(cx / 50.0), round(cz / 50.0))) or []
            jit_[(round(cx), round(cz), k)] = VP_TR_REPEAT_M * sum(1 for tq, kq in h_ if now - tq < VP_MEM_S and kq == k) + _rnd.uniform(0.0, VP_TR_RAND_M)
        return jit_[(round(cx), round(cz), k)]
    def seg_expo(self, aa, p, q, spd):
        """s8t394 -> known-AA seconds (x weight) flying from p to q (x, z) at spd"""
        L_ = math.hypot(q[0] - p[0], q[1] - p[1]); n_ = max(1, int(L_ // 50.0)); dt_ = L_ / n_ / max(30.0, spd); e_ = 0.0
        for k in range(1, n_ + 1):
            px, pz = p[0] + (q[0] - p[0]) * k / n_, p[1] + (q[1] - p[1]) * k / n_
            e_ += dt_ * sum(w for ax, az, rh, w in aa if math.hypot(ax - px, az - pz) < rh)
        return e_
    def turn_r(self, W, spd):
        """s8t414 TURNROOM -> turn radius (m) a slow-turning plane (TR_VT) needs at speed spd, else 0"""
        if not TURNROOM_ON or W.get("vtype") not in TR_VT: return 0.0
        return max(TR_MIN_M, min(TR_MAX_M, spd * spd / (TR_G * math.tan(math.radians(TR_BANK_DEG)))))
    def reentry(self, i, st, W, dv, x, z, app_h, ddeg, r, now, why, minh_):
        """s8t414 TURNROOM (b) -> True: a new run-in leg is flown (mode 2) instead of the straight pass; False = no leg found"""
        if dv.get("reentries", 0) >= TR_MAX_RE: return False
        try: en_ = self.path_entry(i, st, W, dv, x, z, app_h, ddeg, r, now, force=True)
        except Exception as e_: en_ = None; self.ctx.inc("air_reentry_exc"); (self.ctx.stats.get("air_reentry_exc", 0) <= 3) and self.ctx.log(f"AIRREENTRY failed {e_!r}")
        if en_ is None: return False
        for k_ in ("adapt", "adapt_log", "lowrun", "stickfit", "stickfit_log", "pass"): dv.pop(k_, None)
        dv["entry"] = en_; dv["vp_t"] = now; dv["entered"] = False; dv["reentries"] = dv.get("reentries", 0) + 1; self.ctx.inc("air_reentry")
        self.ctx.log(f"AIRREENTRY bot{i} {W['name']} on {dv['name']}: {why} - a new run-in leg from {math.hypot(en_[0] - dv['pt'][0], en_[1] - dv['pt'][2]):.0f} m out (turn radius {self.turn_r(W, (r or {}).get('spd') or 60.0):.0f} m), not a straight pass")
        st["why"] = f"run-in leg to {dv['name']}"; self.fly(i, st, 2, (en_[0], dv["pt"][1] + en_[3], en_[1]), DIVE_SPD, minh_, CLIMB_DEG, 50.0, now=now)
        return True
    def path_entry(self, i, st, W, dv, x, z, app_h, ddeg, r, now, force=False):
        """s8t394 VARYPATH (rules at VARYPATH_ON) -> (x, z, ring, height over the target) of the run-in entry, None = straight in"""
        import random as _rnd
        t = st["team"]; tx, ty, tz = dv["pt"]; spd = (r or {}).get("spd") or 60.0
        Rin = max(VP_RIN_MIN, self.dive_start_d(app_h, ddeg, spd) + VP_RIN_ADD + self.turn_r(W, spd))   # s8t414 TURNROOM (a)
        if not force and math.hypot(tx - x, tz - z) < Rin * 1.1: return None   # already close: no leg
        aa = self.sit_aa(t, now); bx = getattr(self, "box", None); me_ = AIR_EDGE_M
        ins_ = self.inb   # s8t440
        hist = self.__dict__.setdefault("_vp_hist", {}).setdefault((t, dv.get("name")), [])
        best = None
        for k in range(12):
            b = 30.0 * k; ex, ez = tx + math.sin(math.radians(b)) * Rin, tz + math.cos(math.radians(b)) * Rin
            if not ins_(ex, ez, me_): continue
            ux, uz = (tx - ex) / Rin, (tz - ez) / Rin; xx, xz = tx + ux * VP_EXIT_M, tz + uz * VP_EXIT_M
            run_ = self.seg_expo(aa, (ex, ez), (tx, tz), spd) + self.seg_expo(aa, (tx, tz), (xx, xz), spd)
            leg_ = self.seg_expo(aa, (x, z), (ex, ez), spd); L_ = math.hypot(ex - x, ez - z)
            c = run_ * VP_AA_W + leg_ * VP_LEG_AA_W + L_ / VP_LEN_M + (0.0 if ins_(xx, xz, 0.0) else 6.0)
            lx, lz = ex - x, ez - z; s_ = max(0.0, min(1.0, ((tx - x) * lx + (tz - z) * lz) / max(1.0, L_ * L_)))
            if math.hypot(x + lx * s_ - tx, z + lz * s_ - tz) < 0.8 * Rin: c += 8.0
            c += VP_REPEAT_W * sum(1 for tq, bq in hist if now - tq < VP_MEM_S and abs(wrap(bq - b)) < 20.0) + _rnd.uniform(0.0, VP_RAND)
            if best is None or c < best[0]: best = (c, b, ex, ez, run_, leg_, L_)
        if best is None: return None
        c, b, ex, ez, run_, leg_, L_ = best; hist.append((now, b)); del hist[:-12]
        h_ = (AAH_APP_CAP_H if AAHIGH_ON else SIT_AA_CAP_H) if (run_ > 0 or leg_ > 0) else min(app_h, DIRECT_CAP_H)   # s8t405: the leg high too
        sb_ = math.degrees(math.atan2(x - tx, z - tz)) % 360.0
        self.ctx.inc("air_varypath"); self.ctx.log(f"AIRENTRY bot{i} {W['name']} on {dv['name']}: runs in from bearing {b:.0f} (straight in would be {sb_:.0f}), leg {L_:.0f} m, AA {leg_:.0f} s on the leg / {run_:.0f} s on the run, {h_:.0f} m over it")
        return (ex, ez, Rin, h_)
    def bnz_step(self, i, st, W, E, x, y, z, now):
        """s8t397 BNZ (rules at BNZ_ON) -> True while this tick is flown here (climb / zoom), None = the normal pursuit (attack)"""
        if not any(k in (st.get("tpl") or W.get("name") or "").lower() for k in BNZ_TYPES): return None
        r = self.rep.get(i)
        if r is None or r.get("off") or "vx" not in r: return None
        if BNZCAP_ON and now < st.get("bnz_direct", -1e9): return None   # s8t407 BNZCAP: the direct pursuit time
        bz = st.get("bnz")
        if bz is None or bz.get("root") != E["root"]: bz = st["bnz"] = dict(root=E["root"], ph=None, t0=now)
        d = math.dist((x, y, z), (E["x"], E["y"], E["z"])); dh = y - E["y"]; spd = r.get("spd") or 60.0
        vh_ = math.hypot(r["vx"], r["vz"]) or 1.0; hd_ = math.atan2(r["vx"], r["vz"])
        D_ = (E["x"] - x, E["y"] - y, E["z"] - z); V_ = (r["vx"], r["vy"], r["vz"]); vn_ = math.sqrt(sum(c * c for c in V_)) or 1.0
        off = math.degrees(math.acos(max(-1.0, min(1.0, sum(D_[k] * V_[k] for k in range(3)) / ((d or 1.0) * vn_)))))
        def zoom(why):
            pt = (x + math.sin(hd_) * 500.0, max(y, E["y"]) + BNZ_ZOOM_UP, z + math.cos(hd_) * 500.0)
            bz.update(ph="zoom", until=now + BNZ_ZOOM_S, pt=pt); self.ctx.inc("air_bnz_zoom")
            self.ctx.log(f"AIRBNZ bot{i} {W['name']} vs {E['name']}: {why} - zoom climb {BNZ_ZOOM_S:.0f} s")
        if bz["ph"] == "zoom":
            if now < bz["until"]:
                st["why"] = f"zoom away from {E['name']}"; self.fly(i, st, 2, bz["pt"], FP_FULL_SPD, MIN_H, BNZ_CLIMB_DEG if spd >= BNZ_MIN_SPD else 3.0, 30.0, now=now); return True
            bz["ph"] = None
        if bz["ph"] == "attack":
            why_ = ("passed him" if (d < BNZ_BREAK_M and off > 60.0) else "overshot" if off > 100.0 else "attack too long" if now - bz["t0"] > BNZ_ATTACK_S
                    else "below him" if (dh < -30.0 and d < 300.0) else None)
            if why_: zoom(why_); st["why"] = f"zoom away from {E['name']}"; self.fly(i, st, 2, bz["pt"], FP_FULL_SPD, MIN_H, BNZ_CLIMB_DEG, 30.0, now=now); return True
            return None
        if BNZNEAR_ON and d < BNZ_DOG_M and dh < BNZ_ALT - 20.0:   # s8t506: he is here already - no climb under his guns
            st["bnz_direct"] = now + BNZ_DOG_S; bz["ph"] = None; st["bnz_c0"] = None; self.ctx.inc("air_bnz_near"); return None
        if (dh >= BNZ_ALT - 20.0 and d <= BNZ_START_M and (off <= (BNZ_ATT_OFF if not BNZNEAR_ON else BNZ_ATT_OFF2) or not BNZAIM_ON)) or (d < 150.0 and off < 30.0):   # s8t408 BNZAIM: nose on him
            bz.update(ph="attack", t0=now); self.ctx.inc("air_bnz_attack")
            self.ctx.log(f"AIRBNZ bot{i} {W['name']} vs {E['name']}: attack from {dh:+.0f} m, {d:.0f} m, nose {off:.0f} deg off"); return None
        if BNZCAP_ON:   # s8t407 BNZCAP (rules at PRESSON_ON): climbing time over every foe
            if st.get("bnz_c0") is None or now - st.get("bnz_cl", -1e9) > 3.0: st["bnz_c0"] = now
            st["bnz_cl"] = now
            if now - st["bnz_c0"] > BNZ_CLIMB_MAX_S:
                st["bnz_direct"] = now + BNZ_DIRECT_S; st["bnz_c0"] = None; bz["ph"] = None; self.ctx.inc("air_bnz_cap")
                self.ctx.log(f"AIRBNZ bot{i} {W['name']} vs {E['name']}: {BNZ_CLIMB_MAX_S:.0f} s of climbing, {dh:+.0f} m over it at {d:.0f} m - pursues directly {BNZ_DIRECT_S:.0f} s"); return None
        if d < BNZ_NEAR_M and not (BNZAIM_ON and dh >= BNZ_ALT - 20.0):   # s8t408 BNZAIM: above him -> turn onto him (the else)
            ux, uz = (x - E["x"]) / max(1.0, math.hypot(x - E["x"], z - E["z"])), (z - E["z"]) / max(1.0, math.hypot(x - E["x"], z - E["z"]))
            pt = (x + ux * 500.0, E["y"] + BNZ_ALT + 40.0, z + uz * 500.0)
        else: pt = (E["x"], E["y"] + BNZ_ALT + 40.0, E["z"])
        if bz.get("ph") != "climb": bz["ph_log"] = now; self.ctx.inc("air_bnz_climb"); self.ctx.log(f"AIRBNZ bot{i} {W['name']} vs {E['name']}: {dh:+.0f} m over it at {d:.0f} m - {'stays above it, closes to ' + format(BNZ_START_M, '.0f') + ' m' if dh >= BNZ_ALT - 20.0 else 'climbs for height first'}, no turning fight")
        bz["ph"] = "climb"
        st["why"] = f"climb above {E['name']}"; self.fly(i, st, 2, pt, FP_FULL_SPD, MIN_H, BNZ_CLIMB_DEG if spd >= BNZ_MIN_SPD else 3.0, 45.0, now=now); return True
    def bullet_v(self, W):
        """s8t429 NOSEAIM -> the muzzle speed of plane W's own gun (BULLET when unknown)"""
        if not NOSEAIM_ON or W is None: return BULLET
        for w in ((self.crew.seats(W) or [{}])[0].get("weapons") or []):
            if w.get("fire_slot") not in (None, 23) and 150.0 <= (w.get("velocity") or 0.0) <= 1500.0: return float(w["velocity"])
        return BULLET
    def heli_slash(self, i, st, W, E, x, y, z, now):
        """s8t429 HELISLASH (rules at NOSEAIM_ON) -> True (flown: a straight gun run on helicopter E, or the way out of it), None = not a helicopter"""
        if not HELISLASH_ON or not self.is_heli(E): return None
        r = self.rep.get(i)
        if r is None or r.get("off") or "vx" not in r: return None
        hs = st.get("hs")
        if hs is None or hs["root"] != E["root"]: hs = st["hs"] = dict(root=E["root"], ph="run", t=now, n=1); self.ctx.inc("air_hs_run")
        d = math.dist((x, y, z), (E["x"], E["y"], E["z"])); vx, vz = r["vx"], r["vz"]; vh = math.hypot(vx, vz) or 1.0; dh = math.hypot(E["x"] - x, E["z"] - z)
        off = math.degrees(math.acos(max(-1.0, min(1.0, ((E["x"] - x) * vx + (E["z"] - z) * vz) / (vh * max(1.0, dh))))))
        if hs["ph"] == "out" and (d > HS_OUT_M or now - hs["t"] > HS_OUT_S): hs.update(ph="run", t=now, n=hs["n"] + 1); self.ctx.inc("air_hs_run")
        if hs["ph"] == "run" and (d < HS_BREAK_M or (d < 260.0 and off > 55.0) or now - hs["t"] > HS_RUN_S):
            hs.update(ph="out", t=now, p0=(x + vx / vh * 220.0, E["y"] + 90.0, z + vz / vh * 220.0), p1=(x + vx / vh * 900.0, E["y"] + HS_UP_M, z + vz / vh * 900.0))
            self.ctx.inc("air_hs_pass"); self.ctx.log(f"AIRSLASH bot{i} {W['name']} on {E['name']}: run {hs['n']} over at {d:.0f} m, nose {off:.0f} deg off, fire frames {r.get('fire', 0) - st.get('fire0', 0)}, its hp {E.get('hp')}")
        if hs["ph"] == "out":
            hard = now - hs["t"] < HS_HARD_S; st["why"] = f"past {E['name']}"
            self.fly(i, st, 2, hs["p0"] if hard else hs["p1"], FP_FULL_SPD, 25.0, 28.0 if hard else 15.0, 30.0 if hard else 20.0, now=now); return True
        st["why"] = f"gun run on {E['name']} {d:.0f} m"
        self.fly(i, st, 3, (E["x"], E["y"], E["z"]), HS_SPD, self.bullet_v(W), HS_FIRE_M, HS_GATE_M, E["root"], now=now); return True
    def press_on(self, dv, x, z):
        """s8t407 PRESSON (rules at PRESSON_ON) -> True: a bomb run on an objective target inside PRESSON_M keeps going (no break for fighters)"""
        if not PRESSON_ON or str(dv.get("name", "")).startswith("parked "): return False
        if FACSUP_ON and str(dv.get("name", "")).startswith("flak ") and math.hypot(dv["pt"][0] - x, dv["pt"][2] - z) < PRESSON_M: self.ctx.inc("air_presson"); return True   # s8t412 FACSUP (a)
        om_ = getattr(self.ctx, "objmode", None)
        if om_ is None or not hasattr(om_, "_tgt"): return False
        try: T_ = om_._tgt(dv.get("name"))
        except Exception: T_ = None
        if not T_ or math.hypot(dv["pt"][0] - x, dv["pt"][2] - z) >= PRESSON_M: return False
        self.ctx.inc("air_presson"); return True
    def sead_target(self, i, t, tgt, now):
        """s8t412 FACSUP (a) (rules at FACSUP_ON) -> bomb target (name, pt, root, dy, hp) of an enemy AA gun near objective target tgt, or None"""
        om_ = getattr(self.ctx, "objmode", None)
        obj_ = [(q[1][0], q[1][2], q[2]) for q in (om_.enemy_targets(t) if om_ is not None else [])]
        cl = self.__dict__.setdefault("_sead_claim", {}); best = None; ox, oz = tgt[1][0], tgt[1][2]
        for r, q in list((getattr(self.ctx, "aa_fire", None) or {}).items()):
            if q[1] != 3 - t or now - q[0] > FACSUP_FIRE_S or isinstance(r, tuple): continue
            V = self.veh.v.get(r)
            if V is None or not self.veh.alive(V) or V.get("vtype") in PLANE_VT: continue
            if any(r == k_ or math.hypot(V["x"] - ax, V["z"] - az) < 5.0 for ax, az, k_ in obj_): continue   # a radar tower is an objective, not a gun
            d = math.hypot(V["x"] - ox, V["z"] - oz)
            if d > FACSUP_M: continue
            c_ = cl.get(r)
            if c_ is not None and c_[0] != i and now - c_[1] < FACSUP_CLAIM_S: continue
            if best is None or d < best[0]: best = (d, r, V)
        if best is None: return None
        d, r, V = best
        if FACSYNC_ON:   # s8t413 FACSYNC (rules at FACSUP_FAST_S)
            try:
                from . import level as _lv413
                sd_ = _lv413.spawn_delays(self.ctx.log).get((V.get("name") or "").lower())
            except Exception: sd_ = None; self.ctx.inc("air_facsync_exc")
            if sd_ and sd_.get("max") is not None and sd_["max"] < FACSUP_FAST_S:
                lg_ = self.__dict__.setdefault("_facsync_log", set())
                if V.get("name") not in lg_:
                    lg_.add(V.get("name")); self.ctx.log(f"AIRFACSUP {V.get('name')} respawns {sd_['min']:.0f}-{sd_['max']:.0f} s after it is destroyed (level spawner) - bombed only with our bombers within {FACSUP_SYNC_M:.0f} m of the objective")
                fl_ = getattr(self, "floor", None)
                near_ = any(v.get("vtype") in PLANE_VT and v.get("vtype") != "VTFighter" and self.veh.alive(v) and v.get("x") is not None and self.veh.vteam(v) == t
                            and (v.get("speed") or 0.0) > 20.0 and (fl_ is None or (v.get("y") or 0.0) > fl_(v["x"], v["z"]) + 15.0)
                            and math.hypot(v["x"] - ox, v["z"] - oz) < FACSUP_SYNC_M for v in self.veh.v.values())
                if not near_: self.ctx.inc("air_facsync_wait"); return None
        cl[r] = (i, now)
        return (f"flak {V.get('name')} by {tgt[0]}", (V["x"], (V.get("y") or self.cp_ground(V["x"], V["z"])) + 1.0, V["z"]), r, 1.0, V.get("hp"))
    def focus_repairing(self, t):
        """s8t412 FACSUP (c) -> True while team t's focus target was repaired within FACSUP_REP_S"""
        om_ = getattr(self.ctx, "objmode", None)
        fc_ = (om_.__dict__.get("_focus") or {}).get(t) if om_ is not None else None
        if not fc_ or not hasattr(om_, "_tgt"): return False
        T_ = om_._tgt(fc_[0]) or {}
        return time.time() - T_.get("rep_t", -1e9) < FACSUP_REP_S
    def flak_target(self, i, t, x, z, now):
        """s8t399 FLAKSUP (rules at FLAKSUP_ON) -> strafe target (name, key, 'soldier', (x, y, z)) of an enemy AA gunner near the focus target"""
        om_ = getattr(self.ctx, "objmode", None)
        if om_ is None: return None
        tg_ = om_.enemy_targets(t)
        if not tg_: return None
        fc_ = (om_.__dict__.get("_focus") or {}).get(t)
        pts = [(q[1][0], q[1][2]) for q in tg_ if fc_ is None or q[0] == fc_[0]] or [(q[1][0], q[1][2]) for q in tg_]
        cl = self.__dict__.setdefault("_flak_claim", {}); best = None
        for r, q in list((getattr(self.ctx, "aa_fire", None) or {}).items()):
            if q[1] != 3 - t or now - q[0] > FLAKSUP_S: continue
            if not any(math.hypot(q[2] - px, q[3] - pz) <= FLAKSUP_M for px, pz in pts): continue
            c_ = cl.get(r)
            if c_ is not None and c_[0] != i and now - c_[1] < FLAKSUP_CLAIM_S: continue
            d = math.hypot(q[2] - x, q[3] - z)
            if best is None or d < best[0]: best = (d, r, q)
        if best is None: return None
        d, r, q = best; cl[r] = (i, now); key = q[5] if len(q) > 5 else r
        return (f"{q[4]} gun gunner", key, "soldier", (q[2], self.cp_ground(q[2], q[3]) + 1.5, q[3]))
    def fighter_role(self, i, t):
        """s8t396 FROLE (rules at FROLE_ON) -> 'escort' / 'bomber' for a fighter of the attacking team on an objective map, else None"""
        om_ = getattr(self.ctx, "objmode", None)
        if not FROLE_ON or om_ is None or om_.own_targets(t) or not om_.enemy_targets(t): return None
        return "escort" if int(i) % FROLE_ESCORT_EVERY == 0 else "bomber"
    def esc_foes(self, i, t, x, y, z, now, foes, self_m=None):
        """s8t393 ESCORT (rules at ESCORT_ON) -> the enemy planes in foes that threaten this fighter (ESC_SELF_M) or a friendly bomber / diving
        plane (ESC_GUARD_M of it, ESC_REACH_M of us), nearest (to us or to that friend) first; each gets '_esc' = why"""
        if not foes: return []
        if self_m is not None:   # s8t396 FROLE: a bomber defends itself only
            return [E for E in foes if math.dist((x, y, z), (E["x"], E["y"], E["z"])) <= self_m]
        fr_ = []
        for v in self.veh.v.values():
            if v.get("vtype") not in PLANE_VT or not self.veh.alive(v) or v.get("x") is None or self.veh.vteam(v) != t: continue
            if v.get("y") is None or v["y"] < self.floor(v["x"], v["z"]) + 15.0 or (v.get("speed") or 0.0) < 20.0: continue
            k_ = next((j for j, s_ in self.st.items() if s_ is not None and s_.get("root") == v["root"]), None)
            if v.get("vtype") != "VTFighter" or (k_ is not None and (self.st[k_] or {}).get("phase") in ("dive", "egress")): fr_.append(v)
        out = []
        for E in foes:
            d0 = math.dist((x, y, z), (E["x"], E["y"], E["z"]))
            if d0 <= ESC_SELF_M: E["_esc"] = "near us"; out.append((d0, E)); continue
            if d0 > ESC_REACH_M: continue
            g_ = min(((math.dist((v["x"], v["y"], v["z"]), (E["x"], E["y"], E["z"])), v) for v in fr_), default=None, key=lambda q: q[0])
            if g_ is not None and g_[0] <= ESC_GUARD_M: E["_esc"] = f"{g_[0]:.0f} m from our {g_[1].get('name')}"; out.append((g_[0], E))
        return [E for _, E in sorted(out, key=lambda q: q[0])]
    def sit_aa(self, t, now):
        """s8t392 SITEGRESS -> [(x, z, horizontal reach, weight)] of the AA team t knows (aa_map)"""
        try: return [(q[0], q[1], q[2], q[3]) for q in self.aa_map(t, now)]
        except Exception as e_:   # (s8t506: 2 x in the Tarawa round t532, cause unknown: named in the log from now on)
            self.ctx.inc("air_sit_aa_exc")
            if self.ctx.rn("air_sit_aa_exc") <= 3: self.ctx.log(f"AIR aa_map failed {e_!r} at line {e_.__traceback__.tb_next.tb_lineno if e_.__traceback__ is not None and e_.__traceback__.tb_next is not None else '?'}")
            return []
    def sit_foes(self, i, t, x, y, z, now):
        try: return [f for f in self.enemy_planes(i, t, x, y, z, now) if math.dist((x, y, z), (f["x"], f["y"], f["z"])) < SIT_FTR_M]
        except Exception: return []
    def sit_heading(self, aa, x, z, hd, spd, goal=None, goal_r=0.0):
        """s8t392 SITEGRESS -> (heading deg, AA seconds on it, end point): the cheapest of hd + 30 k (k = -5..5) flown SIT_LOOK_S s at spd with
        a SIT_BANK turn (rules at SITEGRESS_ON)"""
        spd = max(30.0, spd); rate = math.degrees(9.81 * math.tan(math.radians(SIT_BANK)) / spd); bx = getattr(self, "box", None); best = None
        for k in range(-5, 6):
            h1 = hd + 30.0 * k; hh = hd; px, pz = x, z; ex = 0.0; pen = 0.0
            for _ in range(int(SIT_LOOK_S)):
                hh += max(-rate, min(rate, wrap(h1 - hh))); px += math.sin(math.radians(hh)) * spd; pz += math.cos(math.radians(hh)) * spd
                ex += sum(w for ax, az, rh, w in aa if math.hypot(ax - px, az - pz) < rh)
                if bx and not self.inb(px, pz, AIR_EDGE_M): pen += 3.0
            c = ex * SIT_AA_W + abs(30.0 * k) / 90.0 * SIT_TURN_W + pen
            if goal is not None: c += SIT_GOAL_W * abs(math.hypot(goal[0] - px, goal[1] - pz) - goal_r) / 300.0
            if best is None or c < best[0]: best = (c, h1 % 360.0, ex, (px, pz))
        return best[1], best[2], best[3]
    def sit_pass(self, i, st, dv, r, x, y, z, tx, tz, dstart, rel, app_h, now):
        """s8t392 SITEGRESS (b) -> the go-round point (x, z); sets dv pass_h (height over the target to climb to)"""
        t_ = st["team"]; aa_ = self.sit_aa(t_, now); nf_ = len(self.sit_foes(i, t_, x, y, z, now))
        hs_, ex_, _ = self.sit_heading(aa_, x, z, r["hd"], r.get("spd") or 60.0, (tx, tz), dstart)
        L_ = max(SIT_PASS_MIN, min(RUNKEEP_PASS_M, 0.8 * dstart)); hr_ = math.radians(hs_)
        px, pz = x + math.sin(hr_) * L_, z + math.cos(hr_) * L_; bx = getattr(self, "box", None)
        if bx:
            m_ = min(RUNKEEP_PASS_IN, 0.3 * min(bx[2] - bx[0], bx[3] - bx[1])); px, pz = self.keep_in(px, pz, m_)
        thr_ = nf_ > 0 or ex_ > 0; dv["pass_h"] = min(app_h, rel + (SIT_PASS_UP if thr_ else SIT_PASS_UP_FREE))
        self.ctx.inc("air_sit_pass"); self.ctx.log(f"AIRSIT bot{i} pass: turn {wrap(hs_ - r['hd']):+.0f} deg, {L_:.0f} m out, up to {dv['pass_h']:.0f} m over the target (AA {ex_:.0f} s, {nf_} fighter(s) near)")
        return (px, pz)
    def sit_goal(self, t, dv):
        """s8t392 SITEGRESS -> (x, z) of the nearest other live enemy objective target (the next attack), else None"""
        om_ = getattr(self.ctx, "objmode", None)
        if om_ is None or dv is None: return None
        try: tg_ = [q for q in om_.enemy_targets(t) if q[0] != dv.get("name")]
        except Exception: return None
        if not tg_: return None
        p0 = dv.get("pt") or (0.0, 0.0, 0.0); q = min(tg_, key=lambda q: math.hypot(q[1][0] - p0[0], q[1][2] - p0[2]))
        return (q[1][0], q[1][2])
    def bomb_mag(self, W):
        """s8t391 SALVO -> the bomb rack's magazine of plane W (fire slot 23), 0 when unknown"""
        return int(max([w.get("mag") or 0 for w in ((self.crew.seats(W) or [{}])[0].get("weapons") or []) if w.get("fire_slot") == 23] or [0]))
    def slow_rack(self, W):
        """s8t402 BIGRACK -> True when plane W's bomb rack (fire slot 23) releases slower than SLOWRACK_ROF bombs/s (BF109 rof 0.2)"""
        r_ = [w.get("rof") for w in ((self.crew.seats(W) or [{}])[0].get("weapons") or []) if w.get("fire_slot") == 23 and w.get("rof")]
        return bool(r_) and max(r_) < SLOWRACK_ROF
    def bombs_left(self, W, st):
        """s8t403 -> True while plane W still carries bombs: a reloading rack (Ju88) always, a slow rack (BF109) while its counted bombs last, else the old
        one-run-per-load rule (dives since the last rearm)"""
        if RELOADRACK_ON and self.reload_rack(W): return True
        if BIGRACK_ON and self.slow_rack(W): return st.get("bl") is None or st["bl"] > 0
        return len(st["dives"]) <= len(st.get("rearms") or [])
    def reload_rack(self, W):
        """s8t403 RELOADRACK -> True when plane W's bomb magazine (fire slot 23) reloads in flight (reload >= RELOADRACK_MIN_S: Ju88A 10 s)"""
        r_ = [w.get("reload") for w in ((self.crew.seats(W) or [{}])[0].get("weapons") or []) if w.get("fire_slot") == 23 and w.get("reload")]
        return bool(r_) and max(r_) >= RELOADRACK_MIN_S
    def stick_deg(self, n, s, rel, ddeg, lk=None, spd=None):
        """s8t411 STICKFIT (rules at STICKFIT_ON) -> the steepest dive angle <= ddeg at which a stick of n bombs falls before the DLL pulls out; lk = the plane's
        lift as the DLL reports it (s8t491 PULLCURVE; None = the old pull-out height), spd = its speed now"""
        a_ = float(ddeg); h_ = rel + CCIPDROP_ABOVE_M
        while a_ > DIRECT_DEG_MIN:
            r_ = math.radians(a_)
            ls_ = (s / STICKFIT_QRAD) * (1.0 - math.cos(r_)) + STICKFIT_MARGIN_M if not (PULLCURVE_ON and lk) else pull_need(max(PC_SPD_MIN, spd or 0.0), a_, lk) + PC_MARGIN_M
            if s * math.sin(r_) * (n - 1) * STICKFIT_GAP_S + max(ls_, 0.5 * rel) <= h_: return a_
            a_ -= 1.0
        return float(min(ddeg, DIRECT_DEG_MIN))
    def salvo_n(self, W, st):
        """s8t391 SALVO -> bombs to drop in a salvo: the counted bombs left (st bl), else the full rack; 6 when the rack is unknown"""
        mg_ = self.bomb_mag(W)
        if mg_ <= 0: return 6
        bl_ = st.get("bl") if st.get("bl") is not None else mg_
        if BIGRACK_ON and self.slow_rack(W): return 1   # s8t402 BIGRACK: a slow rack (BF109) drops one bomb per press, however long it is held
        return max(1, min(SALVO_MAX, bl_))
    def bomb_stick(self, W):
        """s8t381 CCIP -> (bombs per dive, dives per load) of the plane's bomb rack"""
        mag = max([w.get("mag") or 0 for w in ((self.crew.seats(W) or [{}])[0].get("weapons") or []) if w.get("fire_slot") == 23] or [0])
        n_ = 3 if mag >= 6 else (2 if mag >= 4 else 1)
        if BIGRACK_ON and mag > 0 and self.slow_rack(W): return 1, max(1, int(mag))   # s8t402 BIGRACK: one bomb per run, every bomb before the rearm
        if RELOADRACK_ON and mag > 0 and self.reload_rack(W): return max(1, int(mag)), 999   # s8t403 RELOADRACK: the whole magazine each pass, no rearm for bombs
        return n_, (max(1, min(REARM_EVERY, int(mag // n_))) if n_ > 1 else REARM_EVERY)
    def fly(self, i, st, mode, tgt=(0.0, 0.0, 0.0), spd=55.0, p1=0.0, p2=0.0, p3=0.0, root="0", now=None, extra=""):
        if AGGRO_ON and mode == 2 and st.get("phase") == "dive" and 10.0 < p3 < AGGRO_BANK and (self.veh.v.get(st.get("root")) or {}).get("vtype") in TR_VT: p3 = AGGRO_BANK   # s8t415 AGGRO (a)
        av_ = self.avoid(i, st, now) if now is not None and mode >= 2 and mode != TAXI_MODE else None   # v59z168: a collision course beats every mission and the map edge (s8t420: not on the ground)
        if av_ is not None:
            mode, tgt, spd, p1, p2, p3, root = 2, av_, CAP_SPD, MIN_H, CLIMB_DEG, 60.0, "0"; st["why"] = "collision avoid"; self.ctx.inc("air_avoid_ticks")
        # v59z172 (USER 21:24 quick test: 'the C47 out of bounds bug still exists - killed the entire C47 crew'. FACTS [V bf42brain.log + BF42AI.log
        # FLY 3]: C47 bot3 at (1438,569) heading east 48 m/s, 'AIREDGE ... crossing in 13 s ... back to (1254,930)' 21:23:35 (a left turn); 21:23:38
        # 'AIRAVOID ... HO229 39 m ... climbs away to (1854,274,489)' - avoid skipped the edge guard, its escape lay toward the edge: bank +8 -> -11
        # -> +29 (right, the dodge) -> -12 -> -41 -> -50 only at x 1827, out at (2063,737), crew dead at 21:23:53): while the edge guard HOLDS a turn
        # (st edge_dir), a collision escape is vertical only - the edge turn's point at the escape height; otherwise the escape is kept inside the
        # margins and the guard still starts a turn when the plane closes on an edge [D]
        eg_ = self.edge_guard(i, st, mode, tgt, now) if mode != TAXI_MODE else None
        if eg_ is not None and av_ is not None:
            if st.get("edge_dir") is not None: tgt = (eg_[1][0], av_[1], eg_[1][2]); p3 = st.get("edge_b") or 50.0; st["why"] = "collision avoid (height only) in a map-edge turn"; self.ctx.inc("air_avoid_edge")
            else: tgt = (eg_[1][0], av_[1], eg_[1][2])
        elif eg_ is not None:
            if eg_[0] != mode or now < st.get("edge_until", 0.0):
                mode, tgt, spd, p1, p2, p3, root = 2, eg_[1], CAP_SPD, MIN_H, CLIMB_DEG, 50.0, "0"; st["why"] = "map edge"
                if EDGEHARD_ON and st.get("edge_vt") == "light" and not (st.get("phase") == "takeoff" and st.get("dep_t")): spd, p3 = EDGEHARD_SPD, EDGEHARD_BANK   # s8t394 EDGEHARD: slow, steep turn
                if self.bnd is not None and st.get("edge_b"): spd, p3 = self.bnd_spd(st, self.edge_cls(st)), st["edge_b"]   # s8t440 REALBORDER
            else: tgt = eg_[1]
            if st.get("phase") == "takeoff" and st.get("dep_t"):
                # v59z196 (sim s8t288 Anzio, fakedll.log 'PLANECRASH BF110 flew into the ground at (1359,102,1672) speed 56' x2: the edge turn took the
                # departure climb at h ~5 m over the hill east of the strip and flew it with the cruise limits - climb CLIMB_DEG 10, bank 50, height
                # kept at the plane's own): an edge turn during the departure keeps the departure's climb (DEP_CLIMB_DEG, aim 400 m up) and bank
                # (DEP_BANK_DEG; edge_guard plans the turn with that bank) [D]
                y_ = (self.rep.get(i) or {}).get("y")
                tgt = (tgt[0], max(tgt[1], (y_ if y_ is not None else tgt[1]) + 400.0), tgt[2]); p2 = DEP_CLIMB_DEG; p3 = DEP_BANK_DEG; self.ctx.inc("air_edge_departure")
                if TURNWELL_ON:   # s8t469 TURNWELL (1): the bank grows with the height (edge_guard_b's, else the same ramp here)
                    h_ = (self.rep.get(i) or {}).get("h"); p3 = st.get("edge_b") if (self.bnd is not None and st.get("edge_b")) else self.dep_bank(h_ if h_ is not None else 0.0, self.edge_cls(st))
                    if p3 > DEP_BANK_DEG: self.ctx.inc("air_tw_dep_steep")
        hard_ = HARDTURN_ON and mode == 2 and eg_ is not None and av_ is None and st.get("edge_dir") is not None and bool((self.rep.get(i) or {}).get("hard"))   # s8t490 HARDTURN (rule at HARD_SPD)
        if hard_: spd, p3 = HARD_SPD, HARD_BANK_HEAVY if st.get("vt") in ("VTBomber", "VTLevelBomber") else HARD_BANK; self.ctx.inc("air_hardturn"); self.hard_note(st, self.rep[i], now)
        if LOWTURN_ON and mode == 2 and now is not None and not hard_: p3 = self.low_turn(i, st, tgt, p1, p3, now, edge=eg_ is not None)   # s8t467 LOWTURN (rule at LOWTURN_ON)
        if self.tlearn is not None and mode == 2 and eg_ is None and p3 <= 10.0:   # s8t470 TURNLEARN (5): a plain FLYTO high up measures a steeper band
            r_ = self.rep.get(i)
            if r_ and not r_.get("off") and (r_.get("h") or 0.0) >= _tlm.EXPLORE_H and self.tlearn.explore(st.get("tpl"), r_.get("spd") or 0.0): p3 = _tlm.EXPLORE_BANK; self.ctx.inc("air_tl_explore")
        if mode == 3 and NOSEAIM_ON: extra = self.aim_extra(self.veh.v.get(st.get("root")), True); extra += " 1" if DOGAIM_ON and extra.count(" ") >= 13 else ""   # s8t429 NOSEAIM: DLL v106k steers the nose, not the path; s8t434: + aim fields
        elif mode not in (4, 5): extra = " 0 0 2" if hard_ else ""   # s8t381: the CCIP args belong to the dive only (an avoid / edge turn replaced it)
        mo_ = self.motor(self.veh.v.get(st.get("root")) or {}) if _rp.ON else None
        if mo_: extra = _rp.args(extra, mo_)   # s8t494
        sg = self.signs(st["tpl"]); key = (mode, round(tgt[0]), round(tgt[1]), round(tgt[2]), round(spd), round(p1), round(p2), round(p3), root, tuple(sg), extra)
        last = self.sent.get(i)
        if last and last[0] == key and now - last[1] < FLY_EVERY_S: return
        self.sent[i] = (key, now); fl = self.nv.water if self.nv.ok else -9999.0
        self.ctx.send(f"fly {i} {mode} {FLY_MS} {tgt[0]:.1f} {tgt[1]:.1f} {tgt[2]:.1f} {spd:.1f} {p1:.1f} {p2:.1f} {p3:.1f} {root} {sg[0]} {sg[1]} {sg[2]} {fl:.1f}{extra}")
        if mode != st.get("mode_sent"): st["mode_sent"] = mode; self.ctx.log(f"AIRMODE bot{i} {st['tpl']} -> {('off', 'TAKEOFF', 'FLYTO', 'PURSUE', 'DIVE', 'STRAFE', 'HELI', 'TAXI')[mode] if 0 <= mode <= 7 else mode} ({st.get('why', '')})")
    def low_turn(self, i, st, tgt, p1, p3, now, edge=False):
        """s8t467 LOWTURN (rule at LOWTURN_ON) -> the FLYTO bank limit p3 for bot i's plane, capped while it flies under LOWTURN_H over the ground / water
        (the DLL's own height report, at most 1 s old); p3 <= 10 means the DLL's 60. edge: a map-edge turn (edge_guard planned its radius with its own
        bank) - only the sinking rule applies"""
        r = self.rep.get(i)
        if not r or r.get("off") or time.time() - r.get("t", 0.0) > 1.0: return p3
        h, v, vy = r.get("h"), r.get("spd") or 0.0, r.get("vy") or 0.0
        if h is None or h >= LOWTURN_H: return p3
        b0 = p3 if p3 > 10.0 else 60.0; W = self.veh.v.get(st.get("root")); vt = st.get("vt") or (W or {}).get("vtype")
        heavy = vt in ("VTBomber", "VTLevelBomber") or (W is not None and self.is_transport(W))
        ht_ = self.tlearn.hold_top(st.get("tpl"), v) if (self.tlearn is not None and heavy and not edge) else None   # s8t470 TURNLEARN (4)
        if ht_ is not None: self.ctx.inc("air_tl_lowcap")
        cap, why = (None, "") if edge else ((max(LOWTURN_HEAVY_TW if TURNWELL_ON else LOWTURN_HEAVY_DEG, min(_tlm.BANK_TOP, ht_)), "heavy plane, the steepest bank it held its height in") if ht_ is not None else ((LOWTURN_HEAVY_TW if TURNWELL_ON else LOWTURN_HEAVY_DEG), "heavy plane")) if heavy else ((LOWTURN_SLOW_DEG, f"slower than {LOWTURN_SPD:.0f} m/s") if (v < LOWTURN_SPD and not TURNWELL_ON) else (None, ""))   # s8t469 TURNWELL (3)
        floor_y = (r.get("y") or 0.0) - h; want_y = max(tgt[1], floor_y + (p1 if p1 > 5.0 else 60.0))   # the DLL lifts the target to its floor + p1
        if vy < -LOWTURN_SINK and want_y >= (r.get("y") or 0.0) - 2.0 and (not TURNWELL_ON or (h - TW_FLOOR_M) / -vy < TW_SINK_T):   # s8t469 TURNWELL (3): only with the ground near
            cap, why = (min(cap, LOWTURN_SINK_DEG) if cap is not None else LOWTURN_SINK_DEG), f"sinking {-vy:.1f} m/s while it should climb"; self.ctx.inc("air_lowturn_sink")
        if cap is None or b0 <= cap: return p3
        self.ctx.inc("air_lowturn_cap")
        lg_ = self.__dict__.setdefault("_lowturn_log", {})
        if now - lg_.get(i, -1e9) > LOWTURN_LOG_S and self.ctx.rn("air_lowturn_log") <= LOWTURN_LOG_N:
            lg_[i] = now; self.ctx.inc("air_lowturn_log")
            self.ctx.log(f"AIRLOWTURN bot{i} {st.get('tpl')} h {h:.0f} m {v:.0f} m/s vy {vy:+.1f} bank {r.get('bank', 0.0):+.0f}: bank limit {b0:.0f} -> {cap:.0f} deg ({why}; {st.get('why', '')})")
        return cap
    def tool_wpn(self, w):
        """s8t467 JUMPLIGHT (rule at JUMPLIGHT_ON) -> True for a seat weapon that is a tool (jump light, supply drop): its projectile material is known and
        does no damage to any material (direct or splash), no blast radius, launch speed under TOOL_WPN_V"""
        if not JUMPLIGHT_ON or not w: return False
        c = self.__dict__.setdefault("_toolw", {}); k = (w.get("name"), w.get("projectile"))
        if k in c: return c[k]
        out = False
        try:
            a = w.get("att_direct"); s = w.get("att_splash")
            if a is not None and int(a) >= 0 and (w.get("radius") or 0.0) <= 0.0 and (w.get("velocity") or 0.0) < TOOL_WPN_V:
                dm = (getattr(self.veh, "data", None) or {}).get("damage") or {}
                if dm:
                    mx = lambda m: max((float(x) for x in (dm.get(str(int(m))) or {}).values()), default=0.0)
                    out = mx(a) <= 0.0 and (s is None or int(s) < 0 or mx(s) <= 0.0)
        except (TypeError, ValueError): out = False
        c[k] = out
        if out: self.ctx.inc("air_tool_wpn"); self.ctx.log(f"AIRTOOL {w.get('name')} ({w.get('projectile')}, material {w.get('att_direct')}): no damage to any material - a tool, not a weapon (jump light / supply drop)")
        return out
    def pilot_wpns(self, W):
        """s8t467: the pilot seat's weapons without tools (tool_wpn)"""
        m_ = _rp.of(self, W)   # s8t494: a rocket plane's motor is no weapon
        return [w for w in ((self.crew.seats(W) or [{}])[0].get("weapons") or []) if not self.tool_wpn(w) and not (m_ and w.get("name") == m_["name"])]
    def motor(self, W):
        return _rp.of(self, W)   # s8t494 ROCKETPLANE
    def bomb_wpn(self, W):
        """s8t468: the pilot seat's bomb weapon (fire slot 23; the slowest launch when there are more - a dropped bomb leaves at 0 m/s), else None"""
        return min((w for w in self.pilot_wpns(W) if w.get("fire_slot") == 23), key=lambda w: float(w.get("velocity") or 0.0), default=None)
    def rack_speed(self, W):
        """s8t509 RACKSPEED (FACT [V w541]: a Le Prieur rocket of the Spad left the rack at 45 m/s along the nose and burst 54 m behind its target - it was reckoned as a
        bomb that only falls): the launch speed (data) of what the pilot drops from fire slot 23, 0 for bombs"""
        if not RACKSPEED_ON: return 0.0
        w = self.bomb_wpn(W); v = float((w or {}).get("velocity") or 0.0); return v if v >= RACK_MIN_V else 0.0
    def bomb_g(self, W):
        """s8t468 BOMBFALL (rules at BOMBAIM_ON): this plane's bombs' learned fall (vehicles.weapon_g 'bomb <weapon>', per mod), else BOMB_G"""
        if not BOMBFALL_ON: return BOMB_G
        try:
            w = self.bomb_wpn(W)
            if not w or not w.get("name"): return BOMB_G
            bl_ = _bomblearn.of(self.ctx); g_ = bl_.g(str(w["name"])) if bl_ is not None else None   # s8t508 BOMBLEARN: measured over all rounds
            if g_ is not None: return g_
            from .vehicles import weapon_g
            return weapon_g(self.ctx, "bomb " + str(w["name"]), BOMB_G)
        except Exception as e_:
            self.ctx.inc("air_bombg_exc"); (self.ctx.stats.get("air_bombg_exc", 0) <= 3) and self.ctx.log(f"AIRBOMBFALL g failed {e_!r}"); return BOMB_G
    def bomb_arm(self, i, W, dv, r):
        """s8t468 BOMBFALL: tells rounds.py that bot i's slow rounds now are bombs aimed at the dive's point (ctx.bomb_arm, BOMBARM_S)"""
        w = self.bomb_wpn(W)
        if not w or not r: return
        T = self.veh.v.get(dv.get("root")) if dv.get("root") else None
        aim = (T["x"], T["y"] + (dv.get("dy") or 0.0), T["z"]) if (T is not None and T.get("y") is not None) else tuple(dv["pt"])
        A = self.ctx.__dict__.setdefault("bomb_arm", {})
        A[i] = dict(wname=str(w.get("name")), aim=aim, spd=float(r.get("spd") or 60.0), until=time.time() + 1.5, g=self.bomb_g(W),
                    rb=max(BA_R_MIN, float(w.get("radius") or 0.0)), tgt=str(dv.get("name")), sh=dv.get("bl_sh"), mv=float((T or {}).get("speed") or 0.0),   # sh, mv: s8t508 BOMBLEARN
                    rv=self.rack_speed(W))   # s8t509 OWNIMPACT: its launch speed from the rack
    def area_y(self, x, z):
        """s8t468 BOMBAIM: aim height of a point on the ground = the ground (gfloor) + 1, else the old cp_ground + 1"""
        try: g = self.ground_h(x, z)
        except Exception: g = None
        if g is None: return self.cp_ground(x, z) + 1.0
        return self.floor(x, z, g) + 1.0
    def bomb_cluster(self, t, cx, cz, R, now, rb, cur=None):
        """s8t468 BOMBAIM -> (x, y, z, n, n_cur) or None: inside R of (cx, cz) the aim point whose rb circle holds the most enemies the team knows
        (seen within BA_AGE_S; no planes / ships), none of our men within rb + BA_OWN_PAD_M; n_cur = the known enemies within rb of cur"""
        ke = []
        for ex, ez, kind, key, at in self.crew.known_enemies(t, now, BA_AGE_S):
            if math.hypot(ex - cx, ez - cz) > R + rb: continue
            if kind == "vehicle":
                v = self.veh.v.get(key) or {}
                if v.get("vtype") in PLANE_TYPES or (self.nv.ok and self.nv.is_ship(v)) or not self.veh.alive(v): continue
            ke.append((ex, ez, kind, key))
        n_cur = sum(1 for q in ke if math.hypot(q[0] - cur[0], q[1] - cur[2]) <= rb) if cur is not None else 0
        if not ke: return None
        own = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if bj.get("x") is not None and self.crew.team(j) == t]
        best = None
        for q0 in ke:
            if math.hypot(q0[0] - cx, q0[1] - cz) > R: continue
            mem = [q for q in ke if math.hypot(q[0] - q0[0], q[1] - q0[1]) <= rb]
            mx, mz = sum(q[0] for q in mem) / len(mem), sum(q[1] for q in mem) / len(mem)
            mem2 = [q for q in ke if math.hypot(q[0] - mx, q[1] - mz) <= rb]
            ax, az, M = (mx, mz, mem2) if len(mem2) >= len(mem) else (q0[0], q0[1], mem)
            if any(math.hypot(ax - px, az - pz) < rb + BA_OWN_PAD_M for px, pz in own): self.ctx.inc("air_bombaim_own"); continue
            sc = (len(M), -math.hypot(ax - cx, az - cz))
            if best is None or sc > best[0]: best = (sc, ax, az, M)
        if best is None: return None
        _, ax, az, M = best
        ys = sorted(p_[1] for p_ in (self.strafe_xyz(t, q[3], q[2]) for q in M) if p_ is not None)
        ay = ys[len(ys) // 2] if ys else self.area_y(ax, az)
        return (ax, ay, az, len(M), n_cur)
    def bomb_reaim(self, i, st, W, t, x, z, r, now):
        """s8t468 BOMBAIM (rules at BOMBAIM_ON): moves the dive's aim point onto the most crowded known enemies near the asked point"""
        dv = st["dive"]; dv["ba_t"] = now; c0 = dv["area"]; cur = dv["pt"]
        w = self.bomb_wpn(W); rb = max(BA_R_MIN, BA_R_F * float((w or {}).get("radius") or 0.0))
        diving = bool(r and r.get("m") == 4 and r.get("ph", 0) >= 1)
        near = diving or (bool(dv.get("ba_n")) and math.hypot(cur[0] - x, cur[2] - z) < BA_NEAR_M)   # the first pick looks over the whole asked area
        cx, cz, R = (cur[0], cur[2], BA_DIVE_M) if near else (c0[0], c0[1], BA_PICK_M)
        c = self.bomb_cluster(t, cx, cz, R, now, rb, cur=cur)
        if c is None: self.ctx.inc("air_bombaim_none"); return
        ax, ay, az, n, n_cur = c
        if n <= n_cur or (dv.get("ba_set") is not None and now - dv["ba_set"] < BA_HOLD_S and n_cur > 0): return
        mv = math.hypot(ax - cur[0], az - cur[2])
        if mv < 1.0 and abs(ay - cur[1]) < 1.0: return
        dv["pt"] = (ax, ay, az); dv["ba_set"] = now; dv.pop("drop", None); self.ctx.inc("air_bombaim_move" if dv.get("ba_n") else "air_bombaim_first"); dv["ba_n"] = dv.get("ba_n", 0) + 1
        if dv["ba_n"] <= 4 and self.ctx.stats.get("air_bombaim_log", 0) < 80:
            self.ctx.inc("air_bombaim_log")
            self.ctx.log(f"AIRBOMBAIM bot{i} {W['name']} on {dv['name']}: aims at {n} known enemies within {rb:.0f} m at ({ax:.0f},{ay:.0f},{az:.0f}) - {mv:.0f} m from the old aim "
                         f"({cur[0]:.0f},{cur[1]:.0f},{cur[2]:.0f}, {n_cur} there){' in the dive' if diving else ''}")
    def fwd_weapon(self, W):
        """s8t434 FWDWPN (rules at STRAFEAIM_ON) -> the pilot's slot 23 weapon when it shoots forward (rockets, cannon), else None"""
        if not FWDWPN_ON or W is None: return None
        return next((w for w in ((self.crew.seats(W) or [{}])[0].get("weapons") or []) if w.get("fire_slot") == 23 and (w.get("velocity") or 0.0) >= FWD_MIN_V and (w.get("mag") or 0.0) >= 2.0), None)
    def fwd_fighter(self, W):
        """s8t434 FWDWPN: a plane that is no fighter by its type but has guns / forward weapons and not one bomb -> it fights and strafes like one"""
        if GUNPLANE_ON and W.get("vtype") in ("VTDiveBomber", "VTTorpedoBomber", "VTBomber") and not self.has_bombs(W) and any(w.get("fire_slot") not in (None, 23) and (w.get("velocity") or 0.0) >= FWD_MIN_V for w in self.pilot_wpns(W)): return True   # s8t506
        return FWDWPN_ON and W.get("vtype") in ("VTDiveBomber", "VTTorpedoBomber") and self.fwd_weapon(W) is not None and not self.has_bombs(W)
    def _wdrop(self, w):
        """the drop (m/s2) of weapon w's round"""
        from .vehicles import rocket_g, weapon_g
        gm = w.get("gravity_mod"); gm = 1.0 if gm is None else gm
        return weapon_g(self.ctx, w.get("name"), rocket_g(self.ctx) * gm) if gm > 0.0 else 0.0
    def aim_extra(self, W, air, T=None, up=0.0):
        """s8t434: the optional 'fly' fields of modes 3 / 5 (DLL v106l): tgy gg stk sal sfo | mv mg ay av ag agate arng amode. T = the ground target's vehicle"""
        if W is None or not (STRAFEAIM_ON or FWDWPN_ON): return " 0 0 1" if air else ""
        if not air and not STRAFEAIM_ON: return ""
        ws = (self.crew.seats(W) or [{}])[0].get("weapons") or []
        g = next((w for w in ws if w.get("fire_slot") not in (None, 23) and 50.0 <= (w.get("velocity") or 0.0) <= 1500.0), None); f = self.fwd_weapon(W); am = 0; av = ag = gt = rg = 0.0
        if f is not None:
            av = float(f["velocity"]); ag = self._wdrop(f); rad = f.get("radius") or 0.0; px = f.get("prox") or 0.0
            if air: gt, rg = (3.0, 350.0) if rad <= 0.0 else (px + 1.0, min(450.0, 1.5 * av)) if px > 0.0 else (2.5, 180.0); am = 1 if g is None else 0
            else:
                gt, rg = max(4.0, 0.6 * rad), min(400.0, 1.4 * (av + 50.0)); arm_ = T is not None and T.get("vtype") in HUNT_TYPES
                am = 1 if g is None or (arm_ and self.crew.weapon_vs(f, dict(mat=T.get("material"))) > 0) or rad >= 8.0 else 0
        return f" 0 0 1 0 0 {float(g['velocity']) if g else 0.0:.0f} {self._wdrop(g) if g else 0.0:.1f} {(AIM_UP_AIR if STRAFEAIM_ON else 0.0) + up:.2f} {av:.0f} {ag:.1f} {gt:.1f} {rg:.0f} {am}"
    # ------------------------------------------------------------------ facts
    def floor(self, x, z, terr=None):
        w = self.nv.water if self.nv.ok else -9999.0
        return max(w, terr) if terr is not None else w
    def gfloor(self, x, z):
        """s8t417: the ground or water height at (x, z) (floor() alone is the water level)"""
        try: g = self.ground_h(x, z)
        except Exception: g = None
        return self.floor(x, z, g)
    def flying_high(self, W):
        """s8t430 FLYSTART: W is more than FLYSTART_H over the ground (known ground only; a plane on a ship is not)"""
        try: g = self.ground_h(W["x"], W["z"])
        except Exception: g = None
        return g is not None and W.get("y") is not None and W["y"] - self.floor(W["x"], W["z"], g) > FLYSTART_H
    def frac(self, b, W):
        f = b.get("vhp")
        return f if f is not None else self.veh.frac(W)
    def crit(self, W):
        d = self.crew.data(W); hp = d.get("hp") or 0
        return (d.get("critical") or 0) / hp if hp else 0.2
    def vrot(self, tpl):
        c = (self.nv.vcal.get(tpl) or {}).get("deck_run") or {}; ls = c.get("liftoff_speed")
        if isinstance(ls, list) and ls: return min(ls) - 1.0
        if isinstance(ls, (int, float)): return ls - 1.0
        return VROT_DEF
    def own_carrier(self, t):
        cs = [s for s in self.nv.team_ships(t, time.time(), False) if self.nv.role(s) == "carrier"]
        return cs[0] if cs else None
    def land_dist(self, x, z):
        """-> (distance, (lx, lz)) to the nearest land cell (sea.bin depth <= 0), or (1e9, None)"""
        if self.land is None: return 1e9, None
        import numpy as np
        d2 = (self.land[:, 0] - x) ** 2 + (self.land[:, 1] - z) ** 2; j = int(np.argmin(d2))
        return float(math.sqrt(d2[j])), (float(self.land[j, 0]), float(self.land[j, 1]))
    def enemy_planes(self, i, t, x, y, z, now):
        import brainlib.perception as P_; sight = float(getattr(P_, "VIS_VEH_M", 500.0) or 500.0)   # v58y: vehicle sight = the map view distance
        kn = {v["root"] for v in self.veh.known_for(t, now)} if hasattr(self.veh, "known_for") else set()
        out = []
        for v in self.veh.v.values():
            if v.get("vtype") not in PLANE_VT or not self.veh.alive(v) or not (v.get("crew") or v.get("pcrew")): continue
            if self.crew.own_team(v) in (None, 0, t): continue
            if v["y"] < self.floor(v["x"], v["z"]) + 8.0 and v.get("speed", 0.0) < 15.0: continue   # parked / on deck
            d = math.dist((x, y, z), (v["x"], v["y"], v["z"]))
            if not (self.test and self.test.get("dogfight")) and d > sight and v["root"] not in kn: continue
            out.append((d, v))
        return [v for d, v in sorted(out, key=lambda q: q[0])]
    # ------------------------------------------------------------------ pilot
    def is_heli(self, W):
        """s8t418: W is a helicopter (vehphys 'heli', switch heli) - flown by brainlib/heli.py with DLL fly mode 6"""
        from . import heli as _heli
        return _heli.is_heli(self, W)
    def pilot(self, i, b, W, now):
        """one brain tick for the pilot (driver seat) of plane W -> True (the bot is handled)"""
        if self.is_heli(W):   # s8t418 HELI: no runway, no plane sortie - brainlib/heli.py
            from . import heli as _heli
            return _heli.pilot(self, i, b, W, now)
        tpl = (W.get("name") or "").lower(); st = self.st.get(i)
        if st is None or st["root"] != W["root"]:
            if st is not None: self.end_sortie(st, "new plane", now)
            self.nsort += 1
            st = self.st[i] = dict(i=i, root=W["root"], tpl=tpl, vt=W.get("vtype"), team=self.crew.team(i), t0=now, phase="gunner" if (self.gun_seats(W) or self.is_transport(W)) else "takeoff", why="takeoff",
                                   n=self.nsort, p0=(W["x"], W["y"], W["z"]), sg0=tuple(self.signs(tpl)), takeoff=None, dives=[], fights=0, fire0=0, rearms=[], minh=None, gun0=b.get("gammo"), hp0=self.frac(b, W), wp=0, fight_t=None)
            self.ctx.log(f"AIRTEST sortie {st['n']} START bot{i} {W['name']} ({W.get('vtype')}) team {st['team']} at ({W['x']:.0f},{W['y']:.1f},{W['z']:.0f}) signs {self.signs(tpl)}")
            self.ctx.inc("air_start")   # s8t369: rounds.jsonl air_start (roundsum DELTA_KEYS) - counted nowhere before
            h0_ = (W.get("y") or 0.0) - self.floor(W["x"], W["z"])
            if FLYSTART_ON and self.flying_high(W): h0_ = W["y"] - self.gfloor(W["x"], W["z"]); self.ctx.inc("air_flystart"); fl_ = True   # s8t430
            else: fl_ = False
            if fl_ or h0_ > 20.0 and (W.get("speed") or 0.0) > 25.0:   # v59z136: a pilot seat taken in a plane already flying (no take-off run / runway check)
                st["phase"] = "mission"; st["takeoff"] = 0.0; self.ctx.inc("air_start_airborne")
                self.ctx.log(f"AIRTEST sortie {st['n']} bot{i} {W['name']}: already flying (h {h0_:.0f} m, {W.get('speed', 0.0):.0f} m/s) - mission")
            try: self.para_claim(i, st, W, now)   # v59z58b
            except Exception as e: self.ctx.inc("para_claim_exc"); self.ctx.log(f"PARAOP claim failed {e!r}") if self.ctx.stats["para_claim_exc"] <= 3 else None
        if now - self.repq.get(i, -1e9) > (REP_FAST_S if st.get("phase") in ("dive", "egress", "strafe") else REP_EVERY_S): self.repq[i] = now; self.ctx.send(f"flyrep {i}")   # v59z103: the pull-out is flown on these
        r = self.rep.get(i) if (self.rep.get(i) or {}).get("t", 0) > now - 1.5 and not (self.rep.get(i) or {}).get("off") else None
        x, y, z = (r["x"], r["y"], r["z"]) if r else (W["x"], W["y"], W["z"])
        h = r["h"] if r else y - self.floor(x, z)
        t = st["team"]
        # ---- burning: eject / head for land or a friendly ship (USER)
        fr = self.frac(b, W); cr = self.crit(W)
        fp_ = st.get("fr_prev")   # v59z102: hit in the air -> the team's planes fly low (rule at AA_DMG)
        if fr is not None:
            if fp_ is None or fr > fp_: st["fr_prev"] = fr
            elif fp_ - fr >= AA_DMG:
                st["fr_prev"] = fr
                if h > 15.0 and st["phase"] not in ("takeoff", "gunner", "failed"):
                    was_ = self.aa_low(t, now); self.aa_t[t] = now; self.ctx.inc("air_aa_hit")
                    if not was_: self.ctx.log(f"AIRAA t{t}: bot{i} {W['name']} lost {100.0 * (fp_ - fr):.0f} % health in the air at h {h:.0f} m ({x:.0f},{z:.0f}) -> the team's planes fly low for {AA_LOW_S:.0f} s (patrol {LOW_CAP_H:.0f} m, dive approach {LOW_APP_H:.0f} m at {LOW_DIVE_DEG:.0f} deg)")
        ks_ = getattr(self.ctx, "kitsel", None)
        if fr is not None and fr <= cr + 1e-3 and h > 15.0 and ks_ is not None and ks_.can_chute(i) is False:
            # v59z112 (USER 2026-11-16: the FH Chutedisabler 'disables parachutes'): this pilot's kit has no parachute [V kit files] - a
            # bail-out is a fall to his death, so he stays with the burning plane and fights on (the open-water rule 'else fight to the end')
            if not st.get("nochute_log"):
                st["nochute_log"] = True; self.ctx.inc("air_burn_nochute")
                self.ctx.log(f"AIRBURN bot{i} {W['name']}: burning hp {fr:.2f} <= {cr:.2f} at h {h:.0f} m - kit {(ks_.bot_kit(i) or (0, '?'))[1]} has no parachute: no bail-out, fights on")
        elif NOBAIL_ON and fr is not None and fr <= cr + 1e-3 and h > 15.0 and str(getattr(getattr(self.ctx, "objmode", None), "map_key", "") or "").lower() in NOBAIL_KEYS:
            if not st.get("nobail_log"):   # s8t384 NOBAIL (rules at NOBAIL_ON): the pilot stays in and fights on
                st["nobail_log"] = True; self.ctx.inc("air_burn_nobail")
                self.ctx.log(f"AIRBURN bot{i} {W['name']}: burning hp {fr:.2f} <= {cr:.2f} at h {h:.0f} m - no bail-out on this map: keeps attacking")
        elif fr is not None and fr <= cr + 1e-3 and st["phase"] not in ("takeoff", "bail") and h > 15.0:
            over_land = self.nv.depth(x, z) <= 0.0; dl, lp = self.land_dist(x, z)
            fs = [s for s in self.nv.team_ships(t, now, False)]; ds = min(((math.hypot(s["x"] - x, s["z"] - z), s) for s in fs), default=(1e9, None), key=lambda q: q[0])
            reach = SWIM_MS * SWIM_S
            hold_ = None
            if PAX_JUMP and self.is_transport(W):   # v59z227 (rules at PAX_JUMP (d)): no bail while the men's landing (alone: his own) would be in the sea and land is in reach
                try: hold_ = self.trans_hold_burn(i, b, W, t, x, y, z, now)
                except Exception as e: hold_ = None; self.ctx.inc("air_burn_hold_exc"); self.ctx.log(f"AIRBURN hold failed {e!r}") if self.ctx.stats["air_burn_hold_exc"] <= 3 else None
            elif BAIL_CARRY and (over_land or dl <= reach or ds[0] <= reach):   # s8t361 (rules at BAIL_CARRY): judged where his fall lands, not under the plane
                try: hold_ = self.bail_carry_hold(i, b, W, st, t, x, y, z, now, reach, fs)
                except Exception as e: hold_ = None; self.ctx.inc("air_bail_carry_exc"); self.ctx.log(f"AIRBURN carry hold failed {e!r}") if self.ctx.stats["air_bail_carry_exc"] <= 3 else None
            if hold_ is None and (over_land or dl <= reach or ds[0] <= reach):
                cp_ = st.get("carry_p") if (BAIL_CARRY and st.get("carry_t") == now) else None
                return self._bail(i, b, W, st, h, x, z, f"burning hp {fr:.2f} <= {cr:.2f}, {'over land' if over_land else f'land {dl:.0f} m' if dl <= reach else 'friendly ship ' + str(round(ds[0])) + ' m'}"
                                  + (f", his landing ~({cp_[0]:.0f},{cp_[1]:.0f}) {cp_[2]}" if cp_ else ""), now)
            bl_ = self.burn_left(b, W)   # v59z188: the plane is about to blow up short of land -> out now (a swim beats the explosion)
            if bl_ is not None and bl_ <= BURN_BAIL_S:
                self.ctx.inc("air_burn_bail_late")
                return self._bail(i, b, W, st, h, x, z, f"burning hp {fr:.2f}, {bl_:.1f} s of burn left, land {dl:.0f} m - out over the sea", now)
            if hold_ is not None:   # v59z227 (d): fly on (height kept) to the dry-landing goal; the men stay seated meanwhile (burn_stay: pilot in 'burnhome')
                if st.get("hold_g") != hold_[2]:
                    st["hold_g"] = hold_[2]; self.ctx.inc("air_burn_hold")
                    self.ctx.log(f"AIRBURN bot{i} {W['name']}: burning hp {fr:.2f}, {bl_ or 0.0:.0f} s of burn left - {'the landing of the men aboard' if any(c_ != i for c_ in (W.get('crew') or [])) else 'his landing'} would be in the sea: flies on to {hold_[2]} ({hold_[0]:.0f},{hold_[1]:.0f}), {math.hypot(hold_[0] - x, hold_[1] - z):.0f} m")
                st["phase"] = "burnhome"; hy_ = max(y, self.floor(hold_[0], hold_[1]) + 110.0)
                st["why"] = f"burning: on to {hold_[2]} (a dry landing)"; self.fly(i, st, 2, (hold_[0], hy_, hold_[1]), 60.0, 80.0, 10.0, 45.0, now=now); return True
            if st["phase"] != "burnhome": st["phase"] = "burnhome"; self.ctx.log(f"AIRBURN bot{i} {W['name']}: burning over open water (land {dl:.0f} m, friendly ship {ds[0]:.0f} m) - heading there")
            tgt = (lp[0], 0.0, lp[1]) if (lp and dl <= ds[0]) else ((ds[1]["x"], 0.0, ds[1]["z"]) if ds[1] else (x, 0.0, z))
            st["why"] = "burning: to land / friendly ship"; self.fly(i, st, 2, (tgt[0], self.floor(tgt[0], tgt[2]) + 60.0, tgt[2]), 60.0, 40.0, 10.0, 45.0, now=now); return True
        if st["phase"] == "bail":
            if now - self.para.get(i, {}).get("use_t", now) > 1.2: self.para.setdefault(i, {})["use_t"] = now; self.ctx.send(f"use {i}")
            return True
        if _rp.fuel(self, i, b, W, st, r, h, x, y, z, now): return True   # s8t494
        # ---- takeoff
        if st["phase"] == "gunner":   # v59z13 USER s8t42: 'dive bombers should wait for their rear gunner before taking off'
            if self.gunner_wait(i, W, st, now): self.nv.hold_ctl(i, now); return True
            st["phase"] = "takeoff"; st["t0"] = now
            if (FLYSTART_ON and self.flying_high(W)) or (W.get("y") or 0.0) - self.floor(W["x"], W["z"]) > 20.0 and (W.get("speed") or 0.0) > 25.0: st["phase"] = "mission"; st["takeoff"] = 0.0; self.ctx.inc("air_start_airborne")   # v59z136: already flying
        if st["phase"] == "takeoff":
            sg = r["signs"] if r else (0, 0, 0)
            if r and not st.get("dep_t") and now - st.get("roll_t", -1e9) >= 1.0 and len(st.setdefault("roll", [])) < 60:   # s8t502 AIRROLL: written only when the take-off fails
                st["roll_t"] = now; st["roll"].append((now - st["t0"], W["x"], W["z"], r.get("spd") or 0.0, r.get("hd") or 0.0, r.get("bank") or 0.0, r.get("pitch") or 0.0, h))
            if SIGN_FIX: self.tk_watch(st, W, r, h)   # v59z232: the poll-by-poll hp picture a collision verdict needs (prior_failed)
            # s8t422 TAXIPH (FACT [V 15:57 round, bf42brain.log 16:01:20 + replay obj 643]: the taxi guard's hold set the DLL's mode-7 phase 1 ('hold'),
            # read here as 'airborne' -> AIRDEPART 'lift-off at h 1.5 m', full-throttle climb-out from the taxiway at 3.6 m/s into the parked Quad50):
            # the lift-off is the take-off mode's phase only (mode 7 phases mean taxi there / back there / hold)
            if r and r["ph"] >= 1 and r.get("m") != TAXI_MODE and st.get("air_t") is None:
                st["air_t"] = now; st["air_p"] = (x, y, z); _rp.lifted(self, tpl)
                if not st.get("deck") and not st.get("vlaunch") and st.get("p0"):
                    self.learn_run(tpl, math.hypot(x - st["p0"][0], z - st["p0"][2]), f"bot{i}")   # v59z123
                    self.learn_line(tpl, st["p0"][0], st["p0"][2], x, z, f"bot{i}")   # v59z129
            ap_ = st.get("air_p")   # v59z125: the climb gradient of this type, 4 s after lift-off (before 'ready' turns it away)
            if ap_ and not st.get("climb_done") and st.get("air_t") and now - st["air_t"] >= 4.0:
                st["climb_done"] = True; dd_ = math.hypot(x - ap_[0], z - ap_[2])
                if dd_ > 60.0 and not st.get("deck") and not st.get("vlaunch"): self.learn_climb(tpl, (y - ap_[1]) / dd_, f"bot{i}", "climb2" if st.get("dep_t") else "climb")
            if st.get("air_t") and not st.get("deck") and not st.get("vlaunch") and not st.get("dep_t") and self.dep_ok(tpl):   # v59z128: departure climb
                st["dep_t"] = now; self.ctx.inc("air_dep_climb")
                dh_ = st.get("dep_hd")
                if dh_ is None: dh_ = math.degrees(math.atan2(W["fx"], W["fz"]))
                st["dep_pt"] = (x + math.sin(math.radians(dh_)) * 3000.0, z + math.cos(math.radians(dh_)) * 3000.0)
                self.ctx.log(f"AIRDEPART bot{i} {W['name']}: lift-off at h {h:.1f} m - FLYTO climb {DEP_CLIMB_DEG:.0f} deg on heading {dh_:.0f} until h {DEP_READY_H:.0f} m")
            if st.get("dep_t") and h >= DEP_READY_H:   # v59z128: the departure climb reached the 'ready' height
                st["takeoff"] = now - st["t0"]; st["phase"] = "mission"; st["minh"] = None; self.ctx.inc("airtest_takeoff_ok"); self.ctx.inc("air_dep_ok")
                if SIGN_FIX:   # v59z232 (rule at SIGN_FIX): the signs this take-off flew - the DLL's echo when it has all three, else the ones the brain sent
                    sgf_ = tuple(r["signs"]) if (r and all(r["signs"])) else tuple(self.signs(tpl))
                    self.learn_signs(tpl, sgf_, ok=True); self.ctx.inc("air_dep_signs")
                if ap_ and not st.get("climb_done"):   # the climb to the ready height (the 4 s sample above may not have come yet)
                    st["climb_done"] = True; dd_ = math.hypot(x - ap_[0], z - ap_[2])
                    if dd_ > 60.0: self.learn_climb(tpl, (y - ap_[1]) / dd_, f"bot{i}", "climb2")
                self.ctx.log(f"AIRTEST TAKEOFF ok bot{i} {W['name']} sortie {st['n']}: airborne after {(st.get('air_t') or now) - st['t0']:.1f} s, departure climb to h {h:.0f} m after {st['takeoff']:.1f} s spd {r['spd'] if r else 0:.0f}")
            elif st.get("dep_t") and now - st["t0"] <= TAKEOFF_FAIL_S:
                dp_ = st["dep_pt"]; st["why"] = "takeoff (departure climb)"
                self.fly(i, st, 2, (dp_[0], y + 400.0, dp_[1]), 60.0, DEP_MIN_H, DEP_CLIMB_DEG, DEP_BANK_DEG, now=now); return True
            elif r and r["ph"] >= 2 and r["m"] == 1:
                st["takeoff"] = now - st["t0"]; self.learn_signs(tpl, sg); st["phase"] = "mission"; st["minh"] = None
                self.ctx.inc("airtest_takeoff_ok")
                self.ctx.log(f"AIRTEST TAKEOFF ok bot{i} {W['name']} sortie {st['n']}: airborne after {(st.get('air_t') or now) - st['t0']:.1f} s, ready after {st['takeoff']:.1f} s at h {h:.0f} m spd {r['spd']:.0f} signs roll {sg[0]:+d} pitch {sg[1]:+d} yaw {sg[2]:+d}")
            elif now - st["t0"] > TAKEOFF_FAIL_S:
                if r: self.learn_signs(tpl, sg, ok=False, sg0=st.get("sg0"))
                self.prior_failed(st); st["pf_done"] = True
                self.ctx.inc("airtest_takeoff_fail"); st["phase"] = "failed"; _rp.stood(self, st, now)
                self.ctx.log(f"AIRTEST TAKEOFF FAIL bot{i} {W['name']} sortie {st['n']}: no 'ready' in {TAKEOFF_FAIL_S:.0f} s - DLL phase {r['ph'] if r else '?'} h {h:.1f} spd {r['spd'] if r else W.get('speed', 0):.1f} signs {sg}"
                              f" airborne {'yes' if st.get('air_t') else 'no'}")
                self.ctx.send(f"fly {i} 0 0"); self.ctx.send(f"use {i}"); return True
            else:
                fx, fz = W["fx"], W["fz"]; n_ = math.hypot(fx, fz) or 1.0
                cv_ = self.nv.craft_ship(W) if not st.get("air_t") else None
                if cv_ is None and DECK_TRACK and st.get("air_t") and st.get("deck") and st.get("rolled") and st.get("deck_ly0") is not None:
                    cs_ = self.nv.craft_ship(W)   # v59z232 (rule at DECK_TRACK): airborne but still low over the ship - the deck line stays
                    if cs_ is not None and (cs_.get("name") or "").lower() == st.get("deck_ship") and self.nv.to_local(cs_, x, y, z)[1] - st["deck_ly0"] < DECK_LOW_H: cv_ = cs_
                if cv_ is not None:   # s8t52 (USER s8t51: planes crashed into the carrier's island on take-off while it turned): steer along the DECK - a point 150 m ahead on the plane's own deck lane (lateral offset at the start), recomputed every tick as the ship turns [D]
                    # s8t53 FIX (USER: two planes crashed taking off from the Shokaku; FACT [V s8t53 FLY lines + naval.json]: holding the PARKED lane kept
                    # the AichiVal at lx +7.2 into the island (died at lz ~20, island / driver entry at lx +12.4, lz 38) and the Zero at lx -7.9 into
                    # AA battery 3 (lx -14.5, lz 53.7; died at lz ~45-50) - wing tips at |lx| 13-14): steer onto the flight-deck CENTRE line (middle of
                    # the hull extent x, [V] -21.17..20.96 = 0) with a DECK_LOOK_M look-ahead, so the offset halves about every 35 m of run [D]
                    lx, ly_, lz = self.nv.to_local(cv_, x, y, z); ex_ = (self.nv.sd(cv_).get("extent") or {}).get("x") or [0.0, 0.0]; cx_ = 0.5 * (ex_[0] + ex_[1])
                    ln_ = st.get("lane") or self.deck_lane(cv_, lx, ly_, lz, tpl)   # v59z232: + the plane type (wing extents, rule at DECK_OBST)
                    if ln_ is not None: st["lane"] = ln_; cx_ = ln_[0]
                    st["deck"] = True
                    if st.get("deck_ly0") is None: st["deck_ly0"] = ly_; st["deck_ship"] = (cv_.get("name") or "").lower()   # v59z232: the deck-run start height (DECK_LOW_H)
                    vo_s_ = (' - vehicle obstacles: ' + ('lane clear' if st['lane'][3] else 'NO clear lane, least overlap')) if (st.get('lane') and len(st['lane']) > 3 and st['lane'][3] is not None) else ''   # v59z232
                    if st.get("deck_log") is None: st["deck_log"] = 1; self.ctx.log(f"AIRDECK bot{i} {W['name']} take-off from {cv_['name']}: start lane lx {lx:+.1f} m lz {lz:+.1f} m -> lane lx {cx_:+.1f}{(' (deck graph: %d obstacle cells on the centre line, %d on this lane)' % (st['lane'][2], st['lane'][1])) if st.get('lane') else ' (centre, no deck graph)'}{vo_s_} (look-ahead {DECK_LOOK_M:.0f} m){'' if self.signs(tpl)[2] else ' - RUDDER SIGN NOT LEARNED YET: no steering this run'}")   # s8t54 audit: the DLL multiplies the rudder by the learned yaw sign (0 = none)
                    if not st.get("rolled"):
                        # v59z29 (USER s8t61 Iwo Jima: '2 US planes collided taking off from the carrier'). FACT [V AIRDECK lines]: the Corsair
                        # started at lz -111 (lx -5.0) 3 s before the SBD at lz -84.9 (lx +4.5) began its own roll; both steer onto the centre
                        # line -> the Corsair ran into the SBD, both pilots dead 6-7 s later. Now a take-off starts only when no other plane on
                        # this deck stands ahead within DECK_CLEAR_LX of the centre line (wing spans ~12.5 m [U per type]); the plane behind
                        # waits; a blocking EMPTY plane for DECK_EMPTY_WAIT_S -> the pilot gets out, this plane is refused 60 s (he boards another) [D]
                        dob_ = DECK_OBST and self.veh_obst(cv_) is not None   # v59z232 (rules at DECK_OBST / DECK_BLOCK): wing-aware queue with the wider lanes
                        blk = self.deck_blocker(W, cv_, lz, cx_, tpl if dob_ else None)
                        if blk is not None and DECK_BLOCK and self.game_stale(): return True   # v59z232 (rule at DECK_BLOCK): the game sends no state - no command, no line
                        emp_ = blk is not None and (self.deck_empty(blk) if DECK_BLOCK else not (blk.get("crew") or blk.get("pcrew")))   # s8t364 deck_empty (rule at DECK_SEAT)
                        if emp_ and dob_ and DECK_BLOCK:
                            # v59z232 (rule at DECK_BLOCK): an empty plane in the way on a ship with vehicle-obstacle data - a lane round the airframes of
                            # every empty plane ahead, else out once; crewed planes still queue
                            pbs_ = [q_ for q_ in (self.plane_box(o_, cv_) for _, o_ in self.deck_planes(W, cv_, lz) if self.deck_empty(o_)) if q_ is not None]
                            ln2_ = self.deck_lane(cv_, lx, ly_, lz, tpl, extra=pbs_)
                            pb_ = self.plane_box(blk, cv_)
                            if ln2_ is None or not ln2_[4]:   # no lane clears the empty planes (static parts alone never stop a take-off: USER rule)
                                if not (DECK_CLAIM and self.deck_claimed(blk, i, now) is not None and (st.get("blk_t") is None or now - st["blk_t"] <= DECK_CLAIM_MAX_S)):   # s8t348: its pilot is coming -> the wait below
                                    if DECK_GRACE and (st.get("blk_t") is None or now - st["blk_t"] < DECK_EXIT_GRACE_S): self.ctx.inc("air_deck_grace")   # s8t364 (rule at DECK_GRACE): the wait below first
                                    else: return self.deck_exit(i, st, W, cv_, blk, lz, "no lane clears it" + (f" (its airframe lx {pb_[0]:+.1f}..{pb_[1]:+.1f}, lz {pb_[2]:+.1f}..{pb_[3]:+.1f})" if pb_ else ""), now)
                            else:
                                if ln2_[0] != cx_:
                                    st["lane"] = ln2_; cx_ = ln2_[0]; self.ctx.inc("air_deck_pass")
                                    self.ctx.log(f"AIRWAIT bot{i} {W['name']} on {cv_['name']} (lz {lz:+.0f}): empty {blk['name']} ahead" + (f" (airframe lx {pb_[0]:+.1f}..{pb_[1]:+.1f}, lz {pb_[2]:+.1f}..{pb_[3]:+.1f})" if pb_ else "") + f" - lane lx {cx_:+.1f} passes {len(pbs_)} empty plane(s)")
                                blk = self.deck_blocker(W, cv_, lz, cx_, tpl, crewed_only=True); emp_ = False
                        if blk is not None:
                            st["t0"] = now; self.ctx.inc("air_deck_wait"); st["blk_root"] = blk.get("root")   # s8t348: the plane that holds this one up (gunner_wait 'plane behind')
                            if st.get("blk_t") is None:
                                st["blk_t"] = now; self.ctx.send(f"fly {i} 0 0"); self.sent.pop(i, None); st["mode_sent"] = 0
                                self.ctx.log(f"AIRWAIT bot{i} {W['name']} on {cv_['name']} (lz {lz:+.0f}): {blk['name']} {'empty' if emp_ else 'crewed'} ahead on the deck - waiting")
                            cl_ = self.deck_claimed(blk, i, now) if (emp_ and DECK_CLAIM) else None
                            if cl_ is not None and now - st["blk_t"] <= DECK_CLAIM_MAX_S:   # s8t348 (rule at DECK_CLAIM): its pilot is on the way
                                self.ctx.inc("air_deck_claim_wait")
                                if st.get("claim_log") != cl_:
                                    st["claim_log"] = cl_
                                    self.ctx.log(f"AIRWAIT bot{i} {W['name']} on {cv_['name']} (lz {lz:+.0f}): empty {blk['name']} ahead - bot{cl_} is boarding it as its pilot - waits for him (up to {DECK_CLAIM_MAX_S:.0f} s, {now - st['blk_t']:.0f} s so far)")
                                return True
                            if emp_ and now - st["blk_t"] > DECK_EMPTY_WAIT_S:
                                if DECK_BLOCK: return self.deck_exit(i, st, W, cv_, blk, lz, f"still ahead after {now - st['blk_t']:.0f} s", now)   # v59z232: out once
                                self.crew.refused[W["root"]] = now; self.ctx.inc("air_deck_exit")
                                self.ctx.log(f"AIRWAIT bot{i} {W['name']}: empty {blk['name']} still ahead after {now - st['blk_t']:.0f} s - getting out (plane refused 60 s)")
                                self.ctx.send(f"fly {i} 0 0"); self.ctx.send(f"use {i}")
                            return True
                        if st.get("blk_t") is not None: self.ctx.log(f"AIRWAIT bot{i} {W['name']}: deck clear after {now - st['blk_t']:.0f} s - take-off")
                        st["rolled"] = True; st["trk_t0"] = now
                    alx_ = cx_
                    if DECK_TRACK:   # v59z232 (rule at DECK_TRACK): cross-track correction on the aim point + AIRTRACK lines
                        alx_ = cx_ - max(-DECK_XTRACK_MAX_M, min(DECK_XTRACK_MAX_M, DECK_XTRACK_K * (lx - cx_)))
                        tt0_ = st.get("trk_t0")
                        if tt0_ is not None and now - tt0_ <= DECK_TRACK_LOG_FOR_S and now - st.get("trk_log", -1e9) >= DECK_TRACK_LOG_S:
                            st["trk_log"] = now; hd_ = r["hd"] if r else hd_of(fx, fz); spd_ = r["spd"] if r else (W.get("speed") or 0.0)
                            self.ctx.log(f"AIRTRACK bot{i} {W['name']} t+{now - tt0_:.1f} s lz {lz:+.1f} lx {lx:+.2f} lane {cx_:+.1f} xtrack {lx - cx_:+.2f} aim lx {alx_:+.2f}"
                                         f" hd rel {wrap(hd_ - hd_of(cv_['fx'], cv_['fz'])):+.1f} spd {spd_:.1f} up {ly_ - st['deck_ly0']:.1f} m {'air' if st.get('air_t') else 'deck'}")
                    ax, az = self.nv.to_world(cv_, alx_, lz + DECK_LOOK_M)
                    if self.crew.vwake_on and now - st.get("wake_t", 0) > 0.5: st["wake_t"] = now; self.ctx.send(f"vwake {i}")
                    st["why"] = "takeoff (deck line)"; self.fly(i, st, 1, (ax, y + 150.0, az), 60.0, self.vrot(tpl), VTEST, 1.0, now=now)
                    return True
                if self.crew.vwake_on and now - st.get("wake_t", 0) > 0.5: st["wake_t"] = now; self.ctx.send(f"vwake {i}")   # [D] as crew.drive: a parked plane's bodies may sleep
                # v59z34 (s8t67 Iwo Jima FACT [V FLY lines + walking grid]: a Zero that stood 12 m from its spawner turned 47 deg (moved by an earlier
                # occupant) rolled straight at its own heading and died at 27 m/s, 93 m out - the walking grid has a structure across that line
                # 92-128 m ahead; from the spawners their own headings are clear for 220 m). A ground take-off now checks the wing corridor
                # (RUNWAY_HALF_M either side, RUNWAY_M long) on the walking grid (blocked = static objects / steep ground): blocked -> the clear
                # heading nearest the current one (5 deg steps, +-90) and the DLL steers at a far point on it (p3 = 1); none -> get out [D]
                if st.get("vlaunch") is None:   # v59z123: nose pitch at the start (ramp / vertical launch)
                    fy_ = W.get("fy"); pn_ = math.degrees(math.atan2(fy_, math.hypot(W["fx"], W["fz"]))) if fy_ is not None else None
                    st["vlaunch"] = pn_ is not None and pn_ >= LAUNCH_PITCH_DEG; st["nose"] = pn_
                    if st["vlaunch"]: self.ctx.inc("air_vlaunch"); self.ctx.log(f"AIRLAUNCH bot{i} {W['name']} at ({x:.0f},{z:.0f}): nose {pn_:.0f} deg up (>= {LAUNCH_PITCH_DEG:.0f}) - ramp / vertical launch, no runway test")
                if st.get("taxi") is not None and st.get("land_pt") is None and not st.get("air_t"):   # s8t420 TAXI (rule at TAXI_ON)
                    if self.taxi_step(i, st, W, tpl, x, y, z, fx, fz, r, now): return True
                if st.get("land_pt") is None and not st.get("air_t") and not st.get("vlaunch"):
                    if RWY_PLANES and st.get("lv_w0") is not None and now - st.get("lv_t", -1e9) < LINE_VEH_EVERY_S:   # v59z232 (rule at RWY_PLANES): waiting - the search runs again every LINE_VEH_EVERY_S
                        st["t0"] = now; self.fly(i, st, 0, now=now); return True
                    h0 = math.degrees(math.atan2(fx, fz)); pick = None; need_l_ = self.run_need(tpl); need_ = RUNWAY_M
                    c0_ = self.crew.cal.get((tpl, "run")); lift_ = c0_[0] if c0_ and c0_[1] > 0 else LIFT_DEF_M; grad_ = self.climb_grad(tpl); tfail_ = {}
                    vrej_ = {}; half_ = self.veh_half(W)   # v59z232 (rule at RWY_PLANES): lines refused for a plane / parked vehicle on them -> (room, heading, run, name, along, off)
                    def vchk_(hd_, nd_):
                        if not RWY_PLANES: return False
                        lv_ = self.line_vehicle(x, z, hd_, need_l_, W["root"], half_)
                        if lv_ is not None: vrej_[round(hd_)] = (lv_[0], hd_, nd_, lv_[2].get("name"), lv_[1], lv_[3], bool(lv_[2].get("crew"))); self.ctx.inc("air_line_veh_reject")
                        return lv_ is not None
                    pl_ = self.proven_line(tpl, x, z, h0)   # v59z129: a line someone already took off on - no corridor test, the climb test stays
                    if pl_ is not None and OWNLINE_ON and abs((pl_["hd"] - h0 + 180.0) % 360.0 - 180.0) > LINE_OWN_DEG and not st.get("vlaunch"):   # s8t445 OWNLINE (1)
                        nd_o_ = max(RUN_MIN_M, need_l_)
                        if self.runway_blocked(x, z, h0, None, nd_o_) is None and self.terrain_block(x, z, y, h0, lift_, grad_) is None and not vchk_(h0, nd_o_):
                            self.ctx.inc("air_ownline"); self.ctx.log(f"AIRLINE bot{i} {W['name']} at ({x:.0f},{z:.0f}): own heading {h0:.0f} is clear for {nd_o_:.0f} m - keeps it over the proven line {pl_['hd']:.0f} ({pl_['n']} take-off(s))")
                            pl_ = None; pick = h0; need_ = nd_o_
                    if pl_ is not None:
                        tb_ = self.terrain_block(x, z, y, pl_["hd"], lift_, grad_)
                        if tb_ is None and vchk_(pl_["hd"], max(RUN_MIN_M, pl_["run"])): pass   # v59z232: a plane / parked vehicle on the proven line
                        elif tb_ is None:
                            pick = pl_["hd"]; need_ = max(RUN_MIN_M, pl_["run"]); self.ctx.inc("air_line_use")
                            self.ctx.log(f"AIRLINE bot{i} {W['name']} at ({x:.0f},{z:.0f}): proven line heading {pick:.0f} (run {pl_['run']:.0f} m, {pl_['n']} take-off(s), {pl_.get('who')}) - taking it")
                        else: tfail_[round(pl_["hd"])] = tb_; self.ctx.inc("air_line_terrain")
                    # v59z105 (rule at SPAWN_LINE_M): a plane still on its spawner takes the spawner's own line when its lane is clear
                    sp_ = self.crew.spawn_of(W, SPAWN_LINE_M); yw_ = sp_.get("yaw") if sp_ else None
                    if pick is None and yw_ is not None and abs((h0 - yw_ + 180.0) % 360.0 - 180.0) <= SPAWN_LINE_DEG and self.runway_blocked(sp_["pos"][0], sp_["pos"][2], yw_, RUNWAY_LANE_M, need_) is None \
                            and not vchk_(h0 if abs((h0 - yw_ + 180.0) % 360.0 - 180.0) <= 2.0 else yw_, need_):   # v59z232: and no plane / parked vehicle on it
                        pick = h0 if abs((h0 - yw_ + 180.0) % 360.0 - 180.0) <= 2.0 else yw_; self.ctx.inc("air_runway_spawn_line")
                        tb_ = self.terrain_block(x, z, y, pick, lift_, grad_)
                        if tb_ is not None:   # v59z125: the spawner's line runs into the ground
                            # v59z196 (USER Anzio 2026-11-28: 'The BF110 can and should take off. Any placed empty plane on any map can easily take
                            # off'. FACTS [V bf42brain.log 4 Anzio rounds]: 'AIRRUNWAY ... BF110 at (877,1759) hd 90 ... climb into the ground on 2
                            # clear heading(s), e.g. 90 at 184 m' - refused 600 s at the first boarding of every round, never flown; [V vnav.bin,
                            # scratchpad bf110rw.py] its spawner line (heading 90) is the only clear corridor (400+ m), flat for 160 m, then a hill
                            # +7 m at 200 m, +30 m at 320 m): a plane on its spawner takes the level's own line even when the planned straight climb
                            # meets rising ground - the departure climb (FLYTO, DLL ground guard DEP_MIN_H) has to clear it; after SPAWN_TRUST_FAIL_N
                            # failed take-offs from that spawner in this brain session the terrain rule refuses it again [D]
                            tk_ = (tpl, round(sp_["pos"][0]), round(sp_["pos"][2]))
                            if (self.__dict__.get("_trustfail") or {}).get(tk_, 0) < SPAWN_TRUST_FAIL_N:
                                st["spawn_trust"] = tk_; self.ctx.inc("air_spawn_line_trust")
                                if now - self.__dict__.setdefault("_trlog", {}).get(W["name"], -1e9) > 300.0:
                                    self._trlog[W["name"]] = now
                                    self.ctx.log(f"AIRTERRAIN bot{i} {W['name']} at ({x:.0f},{z:.0f}) on its spawner: the straight climb (lift-off {lift_:.0f} m, gradient {grad_:.3f}) meets rising ground {tb_:.0f} m out on the spawner's heading {pick:.0f} - taking the level's line anyway ({'FLYTO departure climb %.0f deg' % DEP_CLIMB_DEG if self.dep_ok(tpl) else 'DLL take-off climb (signs not known)'}, signs {self.signs(tpl)})")
                            else: tfail_[round(pick)] = tb_; pick = None; self.ctx.inc("air_terrain_spawn_line")
                        if self.runway_blocked(x, z, h0, None, need_) is not None and now - self.__dict__.setdefault("_rwlog", {}).get(W["name"], -1e9) > 600.0:
                            self._rwlog[W["name"]] = now; self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}) on its spawner: the {2 * RUNWAY_HALF_M:.0f} m corridor is blocked {self.runway_blocked(x, z, h0, None, need_):.0f} m ahead, the spawner's line (heading {yw_:.0f}, lane {2 * RUNWAY_LANE_M:.0f} m) is clear for {need_:.0f} m - taking it")
                    best_run_ = (-1.0, h0)
                    for run_ in ([RUNWAY_M] if need_l_ >= RUNWAY_M else [RUNWAY_M, need_l_]):   # v59z123: a full RUNWAY_M line first; the learned run only when none is clear
                        for off in ([] if pick is not None else RWY_OFFS):
                            rb2_ = self.runway_blocked(x, z, h0 + off, None, run_)
                            if rb2_ is None:
                                tb_ = self.terrain_block(x, z, y, h0 + off, lift_, grad_)   # v59z125: and the climb clears the ground
                                if tb_ is None and vchk_(h0 + off, run_): continue   # v59z232: a plane / parked vehicle on it
                                if tb_ is None: pick = h0 + off; break
                                tfail_[round(h0 + off)] = tb_; continue
                            if rb2_ > best_run_[0]: best_run_ = (rb2_, h0 + off)
                        if pick is not None:
                            if run_ < RUNWAY_M: self.ctx.inc("air_runway_learned"); self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}): no {RUNWAY_M:.0f} m line within +-90 deg - heading {pick:.0f} is clear for the learned run x {RUN_MARGIN:.1f} = {run_:.0f} m")
                            need_ = run_; break
                    if tfail_ and pick is not None and now - self.__dict__.setdefault("_tlog", {}).get(W["name"], -1e9) > 300.0:
                        self._tlog[W["name"]] = now; self.ctx.inc("air_terrain_turn")
                        self.ctx.log(f"AIRTERRAIN bot{i} {W['name']} at ({x:.0f},{z:.0f}): climb (lift-off {lift_:.0f} m, gradient {grad_:.3f}) would hit the ground on " + ", ".join(f"heading {h_} at {d_:.0f} m" for h_, d_ in list(tfail_.items())[:4]) + f" - heading {pick:.0f} clears it")
                    nose_ = st.get("nose")
                    if pick is None and best_run_[0] <= 0.0 and not tfail_ and nose_ is not None and nose_ >= RAMP_NOSE_DEG:   # v59z125: a launch ramp
                        g_r_ = max(math.tan(math.radians(nose_)), grad_); tb_ = self.terrain_block(x, z, y, h0, 0.0, g_r_, ramp=True)
                        if tb_ is None:
                            st["vlaunch"] = True; self.ctx.inc("air_ramp_launch")
                            self.ctx.log(f"AIRLAUNCH bot{i} {W['name']} at ({x:.0f},{z:.0f}) hd {h0:.0f}: nose {nose_:.0f} deg up and blocked at 0 m every way = a launch ramp - launching along it (climb {g_r_:.2f} clears the ground)")
                            self.fly(i, st, 1, (x + fx / n_ * 2000.0, y + 150.0, z + fz / n_ * 2000.0), 60.0, self.vrot(tpl), VTEST, 0.0, now=now); st["why"] = "takeoff (ramp)"
                            return True
                        tfail_[round(h0)] = tb_
                    if pick is None and SPAWN_SHORT_ON and yw_ is not None and abs((h0 - yw_ + 180.0) % 360.0 - 180.0) <= SPAWN_LINE_DEG:
                        tks_ = (tpl, round(sp_["pos"][0]), round(sp_["pos"][2]))   # s8t368 SPAWNSHORT (rule at SPAWN_SHORT_ON): a plane on its spawner
                        if (self.__dict__.get("_trustfail") or {}).get(tks_, 0) < SPAWN_TRUST_FAIL_N:
                            if c0_ and c0_[1] > 0: sn_, sw_ = max(LIFT_DEF_M, float(c0_[0])), f"own learned run {c0_[0]:.0f} m, {int(c0_[1])} take-off(s)"   # review: its own run once learned (no other spawner trapped)
                            else: sn_, sw_ = self.short_need(W, tpl)
                            hs_ = h0 if abs((h0 - yw_ + 180.0) % 360.0 - 180.0) <= 2.0 else yw_
                            rbs_ = self.runway_blocked(sp_["pos"][0], sp_["pos"][2], yw_, RUNWAY_LANE_M, need_l_); clr_ = need_l_ if rbs_ is None else rbs_
                            if clr_ >= sn_:
                                tbs_ = self.terrain_block(x, z, y, hs_, lift_, grad_)
                                if tbs_ is None and not vchk_(hs_, sn_):
                                    pick = hs_; need_ = sn_; st["spawn_trust"] = tks_; self.ctx.inc("air_runway_spawn_short")
                                    if c0_ and c0_[1] > 0: self.ctx.inc("air_runway_spawn_short_own")
                                    self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}): {'plane' if c0_ and c0_[1] > 0 else 'untried plane'} on its spawner, line heading {hs_:.0f} clear {clr_:.0f} m >= {sn_:.0f} m ({sw_}) - trying it"
                                                 f" ({(self.__dict__.get('_trustfail') or {}).get(tks_, 0)}/{SPAWN_TRUST_FAIL_N} failed take-offs from this spawner)")
                                elif tbs_ is not None: tfail_[round(hs_)] = tbs_
                    c_run_ = self.crew.cal.get((tpl, "run"))
                    if pick is None and c_run_ and int(c_run_[1]) >= RUN_TIGHT_N and best_run_[0] >= c_run_[0] * RUN_MARGIN_TIGHT:
                        # v59z162 TIGHT STRIP (USER Mimoyecques 2026-11-22: 'Germans on this map are not boarding or taking off with their plane'. FACTS [V log
                        # 03:28:32]: 'AIRRUNWAY bot50 HO229 at (880,484) ... no clear 207 m run within +-90 deg (learned run 138 m x 1.5; longest clear 150 m at
                        # heading 5) - getting out (plane refused 600 s)' - the same in the 03:12 round (bot5, 'left the seat after 1 s'); [V learned_calib.json]
                        # ho229|run 137.6 over 5 runs, single runs 136-147 m (AIRRUN lines: max 6.5 % over the mean); the Ho 229 at (1055,854) took off the
                        # same round): the longest clear line is taken when it is at least RUN_MARGIN_TIGHT x a run learned from RUN_TIGHT_N+ take-offs and
                        # the climb after it clears the terrain [D]
                        tb_ = self.terrain_block(x, z, y, best_run_[1], lift_, grad_)
                        if tb_ is None and vchk_(best_run_[1], best_run_[0]): pass   # v59z232: a plane / parked vehicle on it
                        elif tb_ is None:
                            pick = best_run_[1]; need_ = best_run_[0]; self.ctx.inc("air_runway_tight")
                            self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}): tight strip - longest clear {best_run_[0]:.0f} m at heading {pick:.0f} >= learned run {c_run_[0]:.0f} m x {RUN_MARGIN_TIGHT} ({int(c_run_[1])} runs) - taking it")
                        else: tfail_[round(best_run_[1])] = tb_
                    tkc_ = (tpl, 5 * round(x / 5.0), 5 * round(z / 5.0), "curve")
                    def curve_():   # s8t430 CURVELINE: -> heading or None (not after SPAWN_TRUST_FAIL_N failed take-offs from this stand)
                        if (self.__dict__.get("_trustfail") or {}).get(tkc_, 0) >= SPAWN_TRUST_FAIL_N: return None
                        h_ = self.curve_line(W, tpl, x, z, h0, max(LIFT_DEF_M, lift_), grad_, bad=lambda q: vchk_(q, need_l_))
                        if h_ is None: self.ctx.inc("air_curve_none"); return None
                        st["spawn_trust"] = tkc_; self.ctx.inc("air_curve_line")
                        self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}) heading {h0:.0f}: no straight line (longest {best_run_[0]:.0f} m) - turns onto heading {h_:.0f} while it rolls (clear along the curve)")
                        return h_
                    if pick is None and vrej_ and self.notaxi: pick = curve_()
                    if pick is None and vrej_:   # v59z232 (rule at RWY_PLANES): every usable line has a plane / parked vehicle on it - wait, then the most room
                        w0_ = st.setdefault("lv_w0", now); st["lv_t"] = now; b_ = max(vrej_.values(), key=lambda q: q[0])
                        # s8t420 TAXI (rule at TAXI_ON): an empty plane / parked vehicle in the way -> taxi to a clear line now; a crewed one
                        # may roll away -> half the wait first; one plan per sortie
                        if TAXI_ON and not self.notaxi and not st.get("taxi_tried") and (not any(q[6] for q in vrej_.values()) or now - w0_ >= 0.5 * LINE_VEH_WAIT_S):
                            st["taxi_tried"] = True; t0_ = time.perf_counter(); tp_ = self.taxi_plan(W, tpl, x, z, h0, need_l_, half_); ms_ = (time.perf_counter() - t0_) * 1000.0
                            if tp_ is not None:
                                tp_.update(t0=now, half=half_, li=0, k=0); st["taxi"] = tp_; self.ctx.inc("air_taxi_plan")
                                self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}) heading {h0:.0f}: {b_[3]} {b_[4]:.0f} m along {b_[5]:.1f} m off the best line (wings need {b_[5] - b_[0]:.1f})"
                                             f" - taxis ({tp_['desc']}) to {tp_['label']} at ({tp_['line'][0]:.0f},{tp_['line'][1]:.0f}) heading {tp_['line'][2]:.0f}, run {tp_['need']:.0f} m{' (its own type took off there)' if tp_['own'] else ' clear'} (plan {ms_:.0f} ms)")
                                self.taxi_step(i, st, W, tpl, x, y, z, fx, fz, r, now); return True   # (lined up at once: the next tick rolls)
                            self.ctx.inc("air_taxi_none"); self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}): no clear take-off line within {TAXI_MAX_M:.0f} m it can roll to (plan {ms_:.0f} ms) - waits for {b_[3]} to clear")
                        if (self.notaxi or (FRONTFIRST_ON and TAXI_ON and st.get("taxi_tried") and st.get("taxi") is None)) and b_[0] < TAXI_ROOM_GO_M and not b_[6]:   # s8t478 FRONTFIRST: every map with no taxi way
                            # s8t430 FRONT PLANE FIRST (sim run3: bot45 sat 30 s in the rear Swordfish (1568,1940), the empty one 22 m ahead, then got out):
                            # an empty plane of his team is in the way -> he gets out at once and may take that one (this plane refused 60 s)
                            fv_ = (self.line_vehicle(x, z, b_[1], need_l_, W["root"], half_) or (0, 0, None))[2]
                            if fv_ is not None and fv_.get("vtype") in PLANE_TYPES and not fv_.get("crew") and not fv_.get("pcrew") and self.crew.own_team(fv_) in (None, 0, st["team"]) and self.crew.refused.get(fv_["root"], -1e9) <= now:   # (refused later than now = no take-off line of its own)
                                st["phase"] = "failed"; self.crew.refused[W["root"]] = now; self.crew.refused.pop(fv_["root"], None); self.ctx.inc("air_front_plane")   # (another man's blocked way to it does not count for him)
                                self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}): empty {fv_.get('name')} parked {b_[4]:.0f} m ahead - gets out, the front plane goes first (this one refused 60 s)")
                                self.ctx.send(f"fly {i} 0 0"); self.ctx.send(f"use {i}"); return True
                        go_ = self.notaxi and b_[0] >= TAXI_ROOM_GO_M and not b_[6]   # s8t430 NOTAXI: the wings pass a parked neighbour -> straight on, no wait
                        if now - w0_ < LINE_VEH_WAIT_S and not go_:
                            st["t0"] = now; st["why"] = f"waiting: {b_[3]} on the take-off line"; self.fly(i, st, 0, now=now); self.ctx.inc("air_line_veh_wait")
                            if now - st.get("lv_log", -1e9) > 5.0:
                                st["lv_log"] = now
                                self.ctx.log(f"AIRWAIT bot{i} {W['name']} at ({x:.0f},{z:.0f}) heading {h0:.0f}: {len(vrej_)} take-off line(s) have a plane / parked vehicle on them (most room: heading {b_[1]:.0f},"
                                             f" {b_[3]} {b_[4]:.0f} m along {b_[5]:.1f} m off, wings need {b_[5] - b_[0]:.1f}) - waits (at most {LINE_VEH_WAIT_S:.0f} s)")
                            return True
                        if TAXI_ON and b_[0] < TAXI_ROOM_GO_M:   # s8t420: never through a plane / parked vehicle (the F4 into the Skyraider)
                            bp_ = False   # s8t478 FRONTFIRST: a plane on the line is flown away - 60 s
                            if FRONTFIRST_ON:
                                try: bp_ = ((self.line_vehicle(x, z, b_[1], need_l_, W["root"], half_) or (0, 0, None))[2] or {}).get("vtype") in PLANE_TYPES
                                except Exception: bp_ = False; self.ctx.inc("air_frontfirst_exc")
                            ref_s_ = 60.0 if (self.notaxi or bp_) else RUNWAY_REFUSE_S
                            st["phase"] = "failed"; self.crew.refused[W["root"]] = now + ref_s_ - 60.0; self.ctx.inc("air_line_veh_refuse"); self.ctx.inc("air_line_plane_refuse60") if bp_ and not self.notaxi else None   # s8t430: 60 s there - the plane in front is flown away
                            self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}): waited {now - w0_:.0f} s, every take-off line still has a plane / parked vehicle on it ({b_[3]} {b_[4]:.0f} m along"
                                         f" {b_[5]:.1f} m off, wings need {b_[5] - b_[0]:.1f}) and no taxi way - getting out (plane refused {ref_s_:.0f} s)")
                            self.ctx.send(f"fly {i} 0 0"); self.ctx.send(f"use {i}"); return True
                        pick = b_[1]; need_ = b_[2]; self.ctx.inc("air_line_veh_go")
                        self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}): waited {now - w0_:.0f} s, no take-off line clear of planes / parked vehicles - heading {pick:.0f} leaves the most room"
                                     f" ({b_[3]} {b_[4]:.0f} m along {b_[5]:.1f} m off, wings need {b_[5] - b_[0]:.1f}) - taking it")
                    if pick is None:
                        # v59z152 (FH Fall Weiss full round 09:13-09:37 [V log]: 'AIRRUNWAY bot29 Pzl11 at (172,709) ... no clear 220 m run within
                        # +-90 deg (longest clear 150 m ...; climb into the ground on 4 clear headings)' - the same parked plane refused 20 times, a new
                        # bot walked to it and got in about every 60 s (the refusal window); 20 of 34 sorties 'left the seat after 1 s'): a plane that
                        # has no take-off line from where it stands is refused RUNWAY_REFUSE_S - trees and terrain do not move [D]
                        if TAXI_ON and not self.notaxi and not st.get("taxi_tried"):   # s8t420 TAXI: no line from its stand - taxi to one first (the human's F4 showcase)
                            st["taxi_tried"] = True; t0_ = time.perf_counter(); tp_ = self.taxi_plan(W, tpl, x, z, h0, need_l_, half_); ms_ = (time.perf_counter() - t0_) * 1000.0
                            if tp_ is not None:
                                tp_.update(t0=now, half=half_, li=0, k=0); st["taxi"] = tp_; self.ctx.inc("air_taxi_plan_noline")
                                self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}) heading {h0:.0f}: no clear {need_l_:.0f} m run from its stand (longest {best_run_[0]:.0f} m at heading {best_run_[1]:.0f})"
                                             f" - taxis ({tp_['desc']}) to {tp_['label']} at ({tp_['line'][0]:.0f},{tp_['line'][1]:.0f}) heading {tp_['line'][2]:.0f}, run {tp_['need']:.0f} m (plan {ms_:.0f} ms)")
                                self.taxi_step(i, st, W, tpl, x, y, z, fx, fz, r, now); return True
                        pick = curve_()   # s8t430 CURVELINE: the last way before getting out
                    if pick is None:
                        old_ = now - self.crew.refused.get(W["root"], -1e9) < 60.0   # v59z156: already refused (the exit takes a few ticks) - log once [V log: 12-20 equal lines per refusal]
                        # s8t444 PLANEAHEAD (USER 2026-12-14 Charlie Don't Surf pic 4: 'bots didn't seem to be taking this plane'). FACTS [V round 20:54 log]: the two
                        # F105 at the US base stand one behind the other, both heading 91 (611,1483) / (589,1483); 'AIRRUNWAY bot33 F105 at (589,1483) ... no clear 220 m
                        # run within +-90 deg (... longest clear 196 m at heading 91 ...) - getting out (plane refused 600 s)' with 'AIRTAXI ... first failure: rolls into
                        # F105' (the front one 22 m ahead); the front F105 took off 35 s later (proven line heading 118) and the rear one stayed refused until 21:06.
                        # RULE [D] (switch planeahead): a plane with another plane / parked vehicle on its nose line within PLANEAHEAD_M is refused 60 s only (the one
                        # ahead may fly / drive off), counter air_runway_none_ahead. 0 = as before.
                        try: pa_ = self.line_vehicle(x, z, h0, PLANEAHEAD_M, W["root"], half_) if PLANEAHEAD_ON else None
                        except Exception: pa_ = None
                        rs_ = 60.0 if pa_ is not None else RUNWAY_REFUSE_S
                        if pa_ is not None: self.ctx.inc("air_runway_none_ahead")
                        self.crew.refused[W["root"]] = now + rs_ - 60.0; self.ctx.inc("air_runway_none")
                        c_ = self.crew.cal.get((tpl, "run"))
                        if not old_: self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}) hd {h0:.0f} nose {st.get('nose') if st.get('nose') is None else round(st['nose'])} deg: no clear {need_l_:.0f} m run within +-90 deg ("
                                     f"{'learned run %.0f m x %.1f' % (c_[0], RUN_MARGIN) if c_ else 'run not learned yet - default'}; longest clear {best_run_[0]:.0f} m at heading {best_run_[1]:.0f}"
                                     + (f"; climb into the ground on {len(tfail_)} clear heading(s), e.g. " + ", ".join(f"{h_} at {d_:.0f} m" for h_, d_ in list(tfail_.items())[:3]) if tfail_ else "")
                                     + (f"; {pa_[2].get('name')} parked {pa_[1]:.0f} m ahead on its nose line" if pa_ is not None else "") + f") - getting out (plane refused {rs_:.0f} s)")
                        self.ctx.send(f"fly {i} 0 0"); self.ctx.send(f"use {i}"); return True
                    # v59z116 TREES ON THE TAKE-OFF LINE (facts in brainlib/tall.py; [V StaticObjects.con] the line of the Bf 109 that died on all 3
                    # take-offs - spawner (767,234), heading 10 - has a bush 186 m out 4.8 m off the line, aspens at 199 / 219 m and a spruce ON it at
                    # 230 m; headings 0 and 5 deg left of it are free for 258 / 250 m): of the headings within TREE_TURN_DEG of the one picked whose
                    # corridor is clear on the walking grid, the one with the longest run free of trees and bushes (within HALF_SPAN_M + TREE_R of
                    # the line, up to TREE_RUN_M) is taken when it is TREE_GAIN_M or more longer [D]
                    if self.tall is not None and self.tall.trees:
                        tl_ = HALF_SPAN_M + TREE_R_M; d0_ = self.tall.on_line(x, z, pick, TREE_RUN_M, tl_); f0_ = TREE_RUN_M if d0_ is None else d0_; best_ = (f0_, pick)
                        for off in [s_ * k_ for k_ in range(5, int(TREE_TURN_DEG) + 5, 5) for s_ in (1, -1)]:
                            h_ = pick + off
                            if self.runway_blocked(x, z, h_, None, need_) is not None: continue
                            if vchk_(h_, need_): continue   # v59z232: a plane / parked vehicle on it
                            d_ = self.tall.on_line(x, z, h_, TREE_RUN_M, tl_); f_ = TREE_RUN_M if d_ is None else d_
                            if f_ > best_[0] + 1.0: best_ = (f_, h_)
                        self.ctx.inc("air_runway_tree_check")
                        if best_[1] != pick and best_[0] >= f0_ + TREE_GAIN_M:
                            self.ctx.inc("air_runway_tree_turn"); self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}): trees - heading {pick:.0f} is free for {f0_:.0f} m, heading {best_[1]:.0f} for {best_[0]:.0f} m - taking it")
                            pick = best_[1]
                        elif f0_ < TREE_RUN_M and now - self._edge_log.get(("rw", W["name"]), -1e9) > 300.0:
                            self._edge_log[("rw", W["name"])] = now; self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}): heading {pick:.0f} has its first tree {f0_:.0f} m out; no better line within {TREE_TURN_DEG:.0f} deg")
                    st["land_pt"] = (x + math.sin(math.radians(pick)) * 2000.0, z + math.cos(math.radians(pick)) * 2000.0); st["land_turn"] = pick != h0; st["dep_hd"] = pick
                    rb_ = self.runway_blocked(x, z, h0, None, need_) if pick != h0 else None   # v59z115 (FACT [V FH rounds 1 + 2 + the 1.8 min run on v59z114]: 'CREW exception ... NoneType.__format__ ... air.py line 370' 4 / 4 / 2 times - the spawner-line branch picks another heading while h0 itself is NOT blocked, and this line formatted None)
                    if pick != h0: self.ctx.inc("air_runway_turn"); self.ctx.log(f"AIRRUNWAY bot{i} {W['name']} at ({x:.0f},{z:.0f}): heading {h0:.0f} {('blocked %.0f m ahead' % rb_) if rb_ is not None else 'off the spawner line'} - take-off heading {pick:.0f}")
                if (W.get("speed") or 0.0) < AIR_VWAIT_SPD and now - st.setdefault("vw0", now) < AIR_VWAIT_MAX_S:
                    hd_w = st.get("dep_hd", math.degrees(math.atan2(fx, fz)))
                    bv_ = self.runway_vehicle(x, z, hd_w, max(self.run_need(tpl), RUNWAY_VEH_MIN_M), W["root"])
                    if bv_ is not None:   # v59z164: a moving / crewed vehicle in the take-off corridor -> wait (the take-off clock restarts)
                        st["t0"] = now; st["why"] = f"waiting: {bv_[1].get('name')} on the runway"; self.fly(i, st, 0, now=now); self.ctx.inc("air_runway_vwait")
                        if now - st.get("vw_log", -1e9) > 5.0: st["vw_log"] = now; self.ctx.log(f"AIRWAIT bot{i} {W['name']} at ({x:.0f},{z:.0f}) heading {hd_w:.0f}: {bv_[1].get('name')} {bv_[0]:.0f} m along the take-off line ({bv_[2]:.1f} m off it, spd {bv_[1].get('speed') or 0.0:.1f}) - waits")
                        return True
                if CROSSROLL_ON and st.get("go_t") is None:
                    cr_ = self.crossing_roll(i, x, z, st.get("dep_hd", math.degrees(math.atan2(fx, fz))), W, tpl) if now - st.setdefault("cr0", now) < AIR_VWAIT_MAX_S else None
                    if cr_ is not None:
                        st["t0"] = now; st["why"] = f"waiting: {cr_[1]} rolls across its line"; self.fly(i, st, 0, now=now); self.ctx.inc("air_crossroll_wait")
                        if not st.get("cr_log"): st["cr_log"] = True; self.ctx.log(f"AIRWAIT bot{i} {W['name']} at ({x:.0f},{z:.0f}) heading {st.get('dep_hd', math.degrees(math.atan2(fx, fz))):.0f}: bot{cr_[0]}'s {cr_[1]} is on its run, {cr_[2]:.0f} m from this line at the nearest - waits until it is off the ground")
                        return True
                    st["go_t"] = now
                lp_ = st.get("land_pt")
                if lp_ is not None and st.get("land_turn"):
                    st["why"] = "takeoff (clear heading)"; self.fly(i, st, 1, (lp_[0], y + 150.0, lp_[1]), 60.0, self.vrot(tpl), VTEST, 1.0, now=now); return True
                st["why"] = "takeoff"; self.fly(i, st, 1, (x + fx / n_ * 2000.0, y + 150.0, z + fz / n_ * 2000.0), 60.0, self.vrot(tpl), VTEST, 0.0, now=now)
                return True
        if st["phase"] == "failed":
            if st.get("blk_exit") is not None and self.game_stale(): return True   # v59z232 (rule at DECK_BLOCK): no 'use' into a game that sends no state
            if now - self.sent.get(("use", i), 0) > 1.2: self.sent[("use", i)] = now; self.ctx.send(f"use {i}")
            return True
        if r is not None and st["phase"] in ("mission", "rearm", "dive", "egress", "strafe"):
            st["minh"] = h if st["minh"] is None else min(st["minh"], h)
        # ---- egress after the DLL's pull-out (v59z104; rule at EG_RAMP_DEG)
        if st["phase"] == "egress":
            eg = st["egress"]; dv = eg.get("dv")
            if r is not None:
                eg["pmax"] = max(eg.get("pmax", -99.0), r.get("pitch") if r.get("pitch") is not None else -99.0); eg["vmin"] = min(eg.get("vmin", 1e9), r["spd"])
                if dv is not None: dv["pull_min"] = min(dv.get("pull_min", h), h)
            gam_ = (r.get("gam") if r else None); pit_ = (r.get("pitch") if r else None)
            far_ = math.hypot(x - eg["x0"], z - eg["z0"]) >= EGRESS_M and (gam_ is None or gam_ > -2.0)
            sit_ = None
            if SITEGRESS_ON and r is not None and r.get("hd") is not None and gam_ is not None and gam_ > -2.0 and h >= EG_LOW_H:   # s8t392 SITEGRESS (a)
                if now - eg.get("sit_t", -1e9) >= SIT_EVERY_S:
                    t_ = st["team"]; aa_ = self.sit_aa(t_, now); nf_ = len(self.sit_foes(i, t_, x, y, z, now))
                    gl_ = self.sit_goal(t_, dv) if eg.get("next") != "rearm" else None
                    hs_, ex_, _ = self.sit_heading(aa_, x, z, r["hd"], r["spd"], gl_, 350.0)
                    if eg.get("sit") is None:
                        self.ctx.inc("air_sit_egress"); self.ctx.log(f"AIRSIT bot{i} {W['name']} egress: turn {wrap(hs_ - r['hd']):+.0f} deg (AA {ex_:.0f} s ahead, {nf_} fighter(s) near"
                                                                    + (f", next target at ({gl_[0]:.0f},{gl_[1]:.0f})" if gl_ else "") + ") - " + ("low and fast" if (nf_ or ex_ > 0) else "climbing to the next attack"))
                    eg["sit"] = (hs_, ex_, nf_); eg["sit_t"] = now
                sit_ = eg.get("sit")
                if sit_ and sit_[1] <= 0 and not sit_[2] and math.hypot(x - eg["x0"], z - eg["z0"]) >= SIT_EG_MIN_M: far_ = True
            if now - eg["t0"] > EGRESS_S or far_:
                if dv is not None:
                    T = self.veh.v.get(dv["root"]) if dv.get("root") else None
                    hit = (T is not None and dv.get("hp0") is not None and T.get("hp") is not None and T["hp"] < dv["hp0"] - 0.5)
                    st["dives"].append(dv); self.ctx.inc("airtest_dive_ok")
                    if ROTATE_ON: st.setdefault("avoid_tg", {})[dv.get("name")] = now   # s8t382 ROTATE: the next attack goes elsewhere
                    self.ctx.log(f"AIRTEST DIVE ok bot{i} {W['name']} sortie {st['n']} on {dv['name']}: released at {dv['rel_h']:.0f} m {dv.get('rel_spd', 0):.0f} m/s (aim {dv.get('drop', 0.0):.0f} m above for the drop), pull-out low point {dv['pull_min']:.0f} m,"
                                 f" DLL pull-out {eg.get('pull_s', 0.0):.1f} s, highest pitch {eg.get('pmax', -99.0):+.0f} deg, lowest speed {eg.get('vmin', 0.0):.0f} m/s, nose pushed down {eg.get('arrest', 0)} ticks,"
                                 f" target hp {dv.get('hp0')} -> {T.get('hp') if T else 'gone'} ({'HIT' if hit else 'no damage seen'}), {now - dv['t0']:.0f} s")
                if REPAIRSUP_ON and dv is not None and W.get("vtype") in ("VTFighter", "VTDiveBomber") and getattr(self.ctx, "objmode", None) is not None:   # s8t401 REPAIRSUP (b)
                    try:
                        T_ = self.ctx.objmode._tgt(dv.get("name")) or {}
                        dmg_ = (not T_.get("gone")) and T_.get("hp") is not None and T_.get("hpmax") and T_["hp"] < T_["hpmax"] - 0.5
                        t_ = st["team"]
                        if dmg_ and not any(math.dist((x, y, z), (E["x"], E["y"], E["z"])) <= FROLE_SELF_M for E in self.enemy_planes(i, t_, x, y, z, now)):
                            rt_ = self.repairer_target(t_, x, z, now)
                            if rt_ is not None and self.strafe_start(i, b, W, st, t_, x, z, now, tg=rt_):
                                self.ctx.inc("air_repsup"); self.ctx.log(f"AIRREPSUP bot{i} {W['name']}: after the release on {dv['name']} (hp {T_['hp']:.0f}/{T_['hpmax']:.0f}) strafes the {rt_[0]} before going home"); return True
                    except Exception as e_:
                        self.ctx.inc("air_repsup_exc")
                        if self.ctx.stats.get("air_repsup_exc", 0) <= 3: self.ctx.log(f"AIRREPSUP failed {e_!r}")
                st["phase"] = eg["next"]
                if eg["next"] == "rearm": st["wp"] = 0; st["rearm_t0"] = now; st["gun_pre"] = b.get("gammo")
                else: self.ctx.inc("air_reattack")
            else:
                if gam_ is None or pit_ is None: want = 3.0
                elif h < EG_LOW_H: want = EG_LOW_CLIMB_DEG                                   # near the ground: up first
                elif pit_ - gam_ > EG_AOA_MAX and pit_ > EG_PIT_ARREST: want = -20.0; eg["arrest"] = eg.get("arrest", 0) + 1; self.ctx.inc("air_egress_arrest")   # the nose runs ahead of the path: push
                else: want = min(CLIMB_SOFT_DEG, gam_ + EG_RAMP_DEG)                         # raise the path a few degrees at a time
                hr_ = math.radians(r["hd"]) if (r and r.get("hd") is not None) else eg["hr"]
                if sit_ is not None:   # s8t392 SITEGRESS (a): the picked heading; low and fast under a threat
                    hr_ = math.radians(sit_[0])
                    if (sit_[1] > 0 or sit_[2]) and h >= EG_LOW_H and not (pit_ is not None and gam_ is not None and pit_ - gam_ > EG_AOA_MAX and pit_ > EG_PIT_ARREST):
                        egh_ = AAH_EG_H if (AAHIGH_ON and sit_[1] > 0) else SIT_LOW_H   # s8t404 AAHIGH (a): out of the 0-50 m band when the threat is AA
                        want = max(-6.0, min(CLIMB_SOFT_DEG, math.degrees(math.atan2(egh_ - h, EG_AIM_M))))
                px_, pz_ = x + math.sin(hr_) * EG_AIM_M, z + math.cos(hr_) * EG_AIM_M; py_ = y + math.tan(math.radians(max(-25.0, want))) * EG_AIM_M
                st["why"] = "egress after the release"; self.fly(i, st, 2, (px_, py_, pz_), DIVE_SPD, 6.0, max(2.0, want), 20.0, now=now); return True
        # ---- dive in progress
        if st["phase"] == "strafe":
            sf = st["strafe"]; pt = self.strafe_point(sf, t, now)
            if not sf.get("armed"):   # as the dive: mode 2 first, so that the mode change resets the DLL's phase
                if r and r["m"] == 2: sf["armed"] = True; sf["fire0"] = r["fire"]
                else:
                    st["why"] = f"strafe set-up on {sf['name']}"; self.fly(i, st, 2, (pt[0], pt[1] + self.strafe_prof(pt)[2], pt[2]), STRAFE_SPD, MIN_H, CLIMB_DEG, 50.0, now=now); return True
            if STRAFELOS_ON and sf.get("los_leg") and not sf.get("los_in") and not (r and r["m"] == 5):   # s8t415 STRAFELOS: to the clear run's start
                lg_ = sf["los_leg"]
                if math.hypot(lg_[0] - x, lg_[1] - z) < VP_DONE_M or now - sf.get("los_t", now) > STRAFE_LOS_LEG_S: sf["los_in"] = True; sf["entered"] = True; sf["t0"] = now
                else: st["why"] = f"strafe: to a clear run on {sf['name']}"; self.fly(i, st, 2, lg_, STRAFE_SPD, MIN_H, CLIMB_DEG, 50.0, now=now); return True
            if VARYPATH_ON and not sf.get("entered") and not (r and r["m"] == 5):   # s8t395 VARYPATH (b)(1): the strafe's run-in leg first
                if "entry" not in sf:
                    try: sf["entry"] = self.path_entry(i, st, W, dict(name=sf["name"], pt=pt), x, z, self.strafe_prof(pt)[2], STRAFE_DEG, r, now); sf["vp_t"] = now
                    except Exception as e_: sf["entry"] = None; self.ctx.inc("air_varypath_exc"); (self.ctx.stats.get("air_varypath_exc", 0) <= 3) and self.ctx.log(f"AIRENTRY failed {e_!r}")
                en_ = sf["entry"]
                if en_ is None or math.hypot(en_[0] - x, en_[1] - z) < VP_DONE_M or now - sf.get("vp_t", now) > VP_MAX_S: sf["entered"] = True; sf["t0"] = now
                else:
                    st["why"] = f"strafe run-in leg to {sf['name']}"; self.fly(i, st, 2, (en_[0], pt[1] + min(en_[3], self.strafe_prof(pt)[2] + 30.0), en_[1]), STRAFE_SPD, MIN_H, CLIMB_DEG, 50.0, now=now); return True
            if r and r["m"] == 5:
                sf["minh"] = min(sf.get("minh", h), h)
                if r["ph"] == 1 and sf.get("run_t") is None: sf["run_t"] = now; sf["run_d"] = math.dist((x, y, z), pt); sf["run_h"] = y - pt[1]; b_ = math.atan2(x - pt[0], z - pt[2]); sf["run_p"] = self.strafe_geo(sf, pt, b_) if STRAFELOS_ON else self.strafe_prof(pt)   # s8t498: heights for the log line
            done = bool(r and r["m"] == 5 and r["ph"] >= 3)
            if not done and _sfit is not None and _sfit.FIT_ON and sf.get("edges", 0) >= _sfit.FIT_EDGES:   # s8t498 STRAFEFIT: the border keeps breaking this run off
                self.ctx.inc("air_strafefit_quit"); st["last_atk"] = "strafe"; st["phase"] = "mission"; self.__dict__.setdefault("_strafe_bad", {})[sf["key"]] = now
                self.ctx.log(f"AIRTEST STRAFE border bot{i} {W['name']} sortie {st['n']} on {sf['name']}: {sf['edges']} border turns in {now - sf['t0']:.0f} s - given up"); return True
            if done or now - sf["t0"] > STRAFE_MAX_S:
                fr_ = (r["fire"] - sf.get("fire0", 0)) if (r and sf.get("armed")) else 0
                T = self.veh.v.get(sf["key"]) if sf["kind"] == "vehicle" else None
                st["last_atk"] = "strafe"; st.setdefault("strafes", []).append(fr_); self.ctx.inc("air_strafe_runs" if done else "air_strafe_timeout")
                if fr_ > 0: self.ctx.inc("air_strafe_fired"); self.ctx.inc("air_strafe_fire_frames", fr_)
                self.ctx.log(f"AIRTEST STRAFE {'ok' if done else 'timeout'} bot{i} {W['name']} sortie {st['n']} on {sf['name']}: run-in from {sf.get('run_d', 0.0):.0f} m, fire frames {fr_}, lowest {sf.get('minh', h):.0f} m over the ground,"
                             f" target {'hp ' + str(sf.get('hp0')) + ' -> ' + str(T.get('hp') if T else 'gone') if sf['kind'] == 'vehicle' else ('still known' if sf.get('known') else 'no longer known')}, {now - sf['t0']:.0f} s"
                             + (f" | run began {sf['run_h']:.0f} m over the target, break-off {sf['run_p'][0]:.0f} m, approach {sf['run_p'][2]:.0f} m, order given at {sf.get('h_start', 0.0):.0f} m" if sf.get("run_h") is not None else ""))
                if done:
                    hr_ = math.radians(r["hd"]) if r.get("hd") is not None else math.atan2(W.get("fx", 0.0), W.get("fz", 1.0))
                    st["egress"] = dict(next="mission", t0=now, x0=x, z0=z, y0=y, hr=hr_, dv=None, pull_s=0.0); st["phase"] = "egress"
                else: st["phase"] = "mission"
                return True
            if STRAFELOS_ON and not (r and r["m"] == 5) and not sf.get("los_chk2"):   # s8t415 STRAFELOS: once more just before the run starts
                sf["los_chk2"] = True
                try:
                    bb_ = math.atan2(x - pt[0], z - pt[2]); b2_, d2_, a2_ = self.strafe_geo(sf, pt, bb_)
                    if not self.strafe_los_clear(pt, bb_, d2_, a2_):
                        lp_ = self.strafe_los_plan(pt, x, z)
                        if lp_ is None:
                            self.__dict__.setdefault("_strafe_bad", {})[sf["key"]] = now; self.ctx.inc("air_strafe_los_none")
                            self.ctx.log(f"AIRSTRAFELOS bot{i} {W['name']}: no run reaches {sf['name']} over the ground - breaks off"); st["phase"] = "mission"; return True
                        if lp_[0] == "turn": self.strafe_los_set(i, W, sf, lp_, pt, now); return True
                except Exception as e_: self.ctx.inc("air_strafe_los_exc"); (self.ctx.stats.get("air_strafe_los_exc", 0) <= 3) and self.ctx.log(f"AIRSTRAFELOS failed {e_!r}")
            brk_, deg_, app_ = self.strafe_geo(sf, pt, math.atan2(x - pt[0], z - pt[2])) if STRAFELOS_ON else self.strafe_prof(pt)
            if _runin is not None and _runin.ON and r and r["m"] == 5 and r["ph"] == 0 and r.get("vx") is not None:   # s8t498 RUNIN (rules in runin.py): the pitch-over begins earlier; no run that cannot fire
                if _runin.late(r, pt, deg_, brk_):
                    self.ctx.inc("air_runin_late"); st["phase"] = "mission"; st["sfit_t"] = now + _runin.AGAIN_S
                    if self.ctx.rn("air_runin_log") < 12: self.ctx.inc("air_runin_log"); self.ctx.log(f"AIRRUNIN bot{i} {W['name']}: {math.hypot(pt[0] - x, pt[2] - z):.0f} m from {sf['name']}, {y - pt[1]:.0f} m over it, not lined up - no room for a shot any more, another target")
                    return True
                d2_ = _runin.slope(math.hypot(pt[0] - r["x"], pt[2] - r["z"]), r["y"] - pt[1], math.hypot(r["vx"], r["vz"]), r.get("pitch") or 0.0, deg_)
                if d2_ < deg_: deg_ = d2_; self.ctx.inc("air_runin_early")
            st["why"] = f"strafe {sf['name']}"; T_ = self.veh.v.get(sf["key"]) if sf["kind"] == "vehicle" and sf.get("known") else None; xr_ = self.aim_extra(W, False, T_, up=_aim_up(T_) if T_ is not None else 0.0)   # s8t434 STRAFEAIM
            self.fly(i, st, 5, (pt[0], pt[1] + (AIM_UP_AIR if xr_ else 0.0), pt[2]), STRAFE_SPD, brk_, deg_, app_, T_["root"] if (T_ is not None and xr_) else "0", now=now, extra=xr_); return True
        if st["phase"] == "dive":
            dv = st["dive"]; T = self.veh.v.get(dv["root"]) if dv.get("root") else None
            if SNAPSHOT_ON and W.get("vtype") in ("VTDiveBomber", "VTTorpedoBomber") and not self.test and dv.get("pt") is not None and dv.get("rel_h") is None and not (r and r.get("m") == 4 and r.get("ph", 0) >= 1) \
                    and math.hypot(dv["pt"][0] - x, dv["pt"][2] - z) > SNAP_DIVE_M:   # s8t434 SNAPSHOT (3): on the way to its bomb run
                try:
                    if self.snap_shot(i, st, W, t, x, y, z, h, now):
                        if dv.get("t0") is not None: dv["t0"] += max(0.0, min(0.5, now - st.get("snap_tick", now)))   # the bomb run's clock waits
                        st["snap_tick"] = now; return True
                    st.pop("snap_tick", None)
                except Exception as e_: self.ctx.inc("air_snap_exc"); (self.ctx.stats.get("air_snap_exc", 0) <= 3) and self.ctx.log(f"AIRSNAP failed {e_!r}")
            if dv.get("pt") is not None and dv.get("rel_h") is None:   # s8t416 RAIDCOVER (rule at engineer.RAIDCOVER_ON): the bomb run, for the target's engineers
                R_ = getattr(self.ctx, "air_raids", None)
                if R_ is None: R_ = {}; self.ctx.air_raids = R_
                R_[i] = (dv["pt"][0], dv["pt"][2], time.time(), x, z, st.get("team"))
            if ESCORT_ON and W.get("vtype") == "VTFighter" and dv.get("rel_h") is None and not (r and r.get("m") == 4 and r.get("ph", 0) >= 1) and not self.press_on(dv, x, z) \
                    and now - st.get("esc_t", -1e9) >= ESC_EVERY_S and math.hypot(dv["pt"][0] - x, dv["pt"][2] - z) > ESC_COMMIT_M:   # s8t393 ESCORT (b)
                st["esc_t"] = now; ef_ = self.esc_foes(i, t, x, y, z, now, self.enemy_planes(i, t, x, y, z, now), self_m=(FROLE_SELF_M if (self.fighter_role(i, t) == "bomber" or (RWYKEEP_ON and str(dv.get("name", "")).startswith("parked "))) else None))   # s8t397 RWYKEEP: a runway raid defends itself only
                if ef_:
                    E_ = ef_[0]; self.ctx.inc("air_escort_break")
                    self.ctx.log(f"AIRESCORT bot{i} {W['name']}: leaves its run on {dv['name']} - fights {E_['name']} {math.dist((x, y, z), (E_['x'], E_['y'], E_['z'])):.0f} m away ({E_.get('_esc', 'near us')})")
                    st.pop("dive", None); st["phase"] = "mission"; return True
            if OBJGONE_ON and dv.get("rel_h") is None:   # s8t387 OBJGONE (rule at OBJGONE_ON): its objective target was destroyed -> a new pick now
                om_ = getattr(self.ctx, "objmode", None)
                if om_ is not None and any(T_.get("gone") and T_.get("name") == dv.get("name") for T_ in (getattr(om_, "T", None) or ())):
                    self.ctx.inc("air_objgone"); self.ctx.log(f"AIROBJGONE bot{i} {W['name']}: {dv.get('name')} is destroyed - new target")
                    st.pop("dive", None); st["phase"] = "mission"; return True
            if SALVO_ON and dv.get("rel_h") is None and str(dv.get("name", "")).startswith("parked "):   # s8t391 SALVO (d): the parked plane died / burns / rolls
                P_ = self.veh.v.get(dv.get("root")); fr_ = self.veh.frac(P_) if P_ is not None else None
                if P_ is None or not self.veh.alive(P_) or (fr_ is not None and fr_ < self.crit(P_)) or (P_.get("speed") or 0.0) > 8.0:
                    self.ctx.inc("air_runway_gone"); self.ctx.log(f"AIRRUNWAY-GONE bot{i} {W['name']}: {dv.get('name')} is destroyed or gone - new target")
                    st.pop("dive", None); st["phase"] = "mission"; return True
            if BOMBAIM_ON and dv.get("area") is not None and dv.get("rel_h") is None and now - dv.get("ba_t", -1e9) >= BA_EVERY_S:   # s8t468 BOMBAIM
                try: self.bomb_reaim(i, st, W, t, x, z, r, now)
                except Exception as e_: dv["ba_t"] = now; self.ctx.inc("air_bombaim_exc"); (self.ctx.stats.get("air_bombaim_exc", 0) <= 3) and self.ctx.log(f"AIRBOMBAIM failed {e_!r}")
            if BOMBFALL_ON and dv.get("armed") and (dv.get("rel_t") is None or now - dv["rel_t"] < 4.0):   # s8t468 BOMBFALL: rounds.py marks this plane's bombs
                try: self.bomb_arm(i, W, dv, r)
                except Exception as e_: self.ctx.inc("air_bombarm_exc"); (self.ctx.stats.get("air_bombarm_exc", 0) <= 3) and self.ctx.log(f"AIRBOMBFALL arm failed {e_!r}")
            if "prof" not in dv: dv["prof"] = self.dive_prof(st, t, now, dv)   # s8t372 DIVEPROF: the plane type's human dive (rule at DIVEPROF_ON)
            app_h, ddeg, _, minh_ = dv["prof"]   # v59z102: one profile per dive
            dspd_, drel_ = dv.get("spd", DIVE_SPD), dv.get("rel", DIVE_REL_H)
            if DIRECT_ON and dv.get("rel_h") is None:   # s8t383 DIRECT (rules at DIRECT_ON): the dive from the height the plane will have
                app_h, ddeg, drel_ = self.direct_prof(i, st, W, dv, r, x, y, z, app_h, ddeg, drel_)
            if LOWRUN_ON and CCIP_ON and r is not None and r.get("m") == 4 and dv.get("aborts", 0) < CCIP_RETRY:   # s8t385 LOWRUN (rules at LOWRUN_ON)
                lr_ = dv.get("lowrun")
                if lr_ is None and r.get("ph") == 0:
                    pt0_ = dv["pt"]; hT0_ = y - pt0_[1]; dh0_ = math.hypot(pt0_[0] - x, pt0_[2] - z)   # the aim point is set further down
                    bomber_ = AAHIGH_ON and W.get("vtype") in ("VTBomber", "VTLevelBomber")   # s8t405
                    trig_ = (min(drel_, dv.get("rel_pre_aah", drel_)) if bomber_ else drel_) + 32.0
                    if LOWRUN_MIN_H <= hT0_ < trig_ and dh0_ < self.dive_start_d(app_h, ddeg, r.get("spd")) * 1.5 + 250.0:
                        rl_ = max(LOWRUN_REL_MIN, min(AAH_BOMBER_REL, hT0_ - 15.0)) if bomber_ else LOWRUN_REL_MIN
                        lr_ = dv["lowrun"] = (rl_, max(LOWRUN_DEG_MIN, min(ddeg, round(0.35 * hT0_))), max(25.0, round(hT0_)))
                        self.ctx.inc("air_lowrun")
                        self.ctx.log(f"AIRLOWRUN bot{i} {W['name']} on {dv['name']}: {dh0_:.0f} m out only {hT0_:.0f} m over it - shallow run from here: dive {lr_[1]:.0f} deg, release down to {lr_[0]:.0f} m")
                if lr_: drel_, ddeg, app_h = lr_
            if SALVO_ON and dv.get("salvo_rel") is not None: drel_ = dv["salvo_rel"]   # s8t391 SALVO (b)
            if STICKFIT_ON and CCIP_ON and dv.get("aborts", 0) < CCIP_RETRY and not dv.get("salvo_run"):   # s8t411 STICKFIT (rules at STICKFIT_ON)
                try:
                    n_sf = self.bomb_stick(W)[0]
                    if n_sf > 1:
                        if dv.get("stickfit") is None or not (r is not None and r.get("m") == 4 and r.get("ph", 0) >= 1):
                            dv["stickfit"] = self.stick_deg(n_sf, max(STICKFIT_SPD_MIN, (r or {}).get("spd") or 0.0), drel_, ddeg, (r or {}).get("lk"), (r or {}).get("spd"))
                            if TURNROOM_ON or AGGRO_ON:   # s8t414 TURNROOM (c) (s8t415: also under aggro): already steeper above the target than the stick dive -> the line it has
                                tp_ = dv["pt"]; los_ = math.degrees(math.atan2(y - tp_[1], max(1.0, math.hypot(tp_[0] - x, tp_[2] - z))))
                                if los_ > dv["stickfit"] + 3.0: dv["stickfit"] = max(dv["stickfit"], min(float(ddeg), los_)); self.ctx.inc("air_turnroom_los")
                        if dv["stickfit"] < ddeg:
                            if not dv.get("stickfit_log"):
                                dv["stickfit_log"] = True; self.ctx.inc("air_stickfit")
                                self.ctx.log(f"AIRSTICKFIT bot{i} {W['name']} on {dv['name']}: {n_sf}-bomb stick from {drel_ + CCIPDROP_ABOVE_M:.0f} m - dive {ddeg:.0f} -> {dv['stickfit']:.0f} deg so the stick falls before the pull-out")
                            ddeg = dv["stickfit"]
                except Exception as e_: self.ctx.inc("air_stickfit_exc"); (self.ctx.stats.get("air_stickfit_exc", 0) <= 3) and self.ctx.log(f"AIRSTICKFIT failed {e_!r}")
            if AGGRO_ON and W.get("vtype") in TR_VT and r is not None and r.get("m") == 4 and dv.get("rel_h") is None:   # s8t415 AGGRO (b)
                tp_ = dv["pt"]; los_ = math.degrees(math.atan2(y - tp_[1], max(1.0, math.hypot(tp_[0] - x, tp_[2] - z))))
                if los_ > ddeg + 3.0 and los_ + 2.0 > dv.get("aggro_deg", 0.0): dv["aggro_deg"] = min(AGGRO_MAX_DEG, los_ + 2.0)
                if dv.get("aggro_deg", 0.0) > ddeg:
                    if not dv.get("aggro_log"):
                        dv["aggro_log"] = True; self.ctx.inc("air_aggro_steep")
                        self.ctx.log(f"AIRAGGRO bot{i} {W['name']} on {dv['name']}: the target is {los_:.0f} deg below - dives {ddeg:.0f} -> {dv['aggro_deg']:.0f} deg onto it, no pass")
                    ddeg = dv["aggro_deg"]
            # v59z17 (s8t46 FACT: every dive logged 3x, two '0 s' - a re-attack resent mode 4 to a DLL still in its last dive's phase 3 (same mode =
            # no phase reset)): a new dive first flies mode 2 until the DLL reports it (mode change = phase reset), and a release counts only
            # when the DLL's bomb counter rises
            if not dv.get("armed"):
                if r and r["m"] == 2: dv["armed"] = True; dv["bombs0"] = r["bombs"]; dv["salvo0"] = r.get("salvo", 0)
                else:
                    tx0, ty0, tz0 = dv["pt"]; st["why"] = f"dive set-up on {dv['name']}"
                    self.fly(i, st, 2, (tx0, ty0 + app_h, tz0), DIVE_SPD, minh_, CLIMB_DEG, 50.0, now=now); return True
            if VARYPATH_ON and dv.get("rel_h") is None and not dv.get("entered"):   # s8t394 VARYPATH (rules at VARYPATH_ON): the run-in leg first
                if "entry" not in dv:
                    try: dv["entry"] = self.path_entry(i, st, W, dv, x, z, app_h, ddeg, r, now); dv["vp_t"] = now
                    except Exception as e_: dv["entry"] = None; self.ctx.inc("air_varypath_exc"); (self.ctx.stats.get("air_varypath_exc", 0) <= 3) and self.ctx.log(f"AIRENTRY failed {e_!r}")
                en_ = dv["entry"]
                if en_ is None or math.hypot(en_[0] - x, en_[1] - z) < VP_DONE_M or now - dv.get("vp_t", now) > VP_MAX_S: dv["entered"] = True
                else:
                    st["why"] = f"run-in leg to {dv['name']}"; self.fly(i, st, 2, (en_[0], dv["pt"][1] + en_[3], en_[1]), DIVE_SPD, minh_, CLIMB_DEG, 50.0, now=now); return True
            if r and r["m"] == 4 and r["bombs"] > dv.get("bombs0", 0) and dv.get("rel_h") is None:
                dv["rel_h"] = h; dv["rel_t"] = now; dv["rel_spd"] = r["spd"]; dv["pull_min"] = h; dv["pmax"] = -99.0; dv["vmin"] = r["spd"]
                if SALVO_ON:   # s8t391 SALVO (c): count the rack
                    mg_ = self.bomb_mag(W); bl_ = st.get("bl") if st.get("bl") is not None else mg_
                    if r.get("salvo", 0) > dv.get("salvo0", 0) or dv.get("salvo_run"):
                        sn_ = self.salvo_n(W, st) if BIGRACK_ON else bl_   # s8t402 BIGRACK: a big rack keeps the rest
                        dv["salvoed"] = True; st["bl"] = max(0, bl_ - sn_); self.ctx.inc("air_salvo")
                        self.ctx.log(f"AIRSALVO bot{i} {W['name']} on {dv['name']}: " + ("a run from too low" if dv.get("salvo_run") else "no clean bomb solution") + f" - dropped {sn_} bombs at {h:.0f} m, {st['bl']} left")
                    else: st["bl"] = max(0, bl_ - self.bomb_stick(W)[0])
            if dv.get("rel_h") is not None and r:
                dv["pull_min"] = min(dv["pull_min"], h); dv["vmin"] = min(dv["vmin"], r["spd"])
                if r.get("pitch") is not None: dv["pmax"] = max(dv["pmax"], r["pitch"])
            # v59z104 + DLL v104h: the DLL flies the pull-out itself (pitch-rate law, phases 2 / 3); the brain takes the plane back when the
            # DLL reports phase 3 (PULL_WAIT_S after the release at the latest) and flies the egress; 'DIVE ok' is logged when the egress ends
            if CCIP_ON and r and r["m"] == 4 and r["ph"] >= 2 and dv.get("rel_h") is None and dv.get("armed") and r["bombs"] <= dv.get("bombs0", 0):   # s8t381: the DLL aborted (no impact solution)
                dv["aborts"] = dv.get("aborts", 0) + 1; dv["t0"] = now; dv["armed"] = False; dv["app_ok"] = False; dv["app_runs"] = 0; dv["runin"] = False; dv.pop("prof", None)
                self.ctx.inc("air_ccip_abort"); self.ctx.log(f"AIRCCIP bot{i} {W['name']} on {dv['name']}: no bomb solution in the dive (abort {dv['aborts']}) - attacking again" + (" (old release next)" if dv["aborts"] >= CCIP_RETRY else ""))
                if VARYPATH_ON and dv["aborts"] < CCIP_RETRY and self.turn_r(W, r.get("spd") or 60.0) > 0.0 and self.reentry(i, st, W, dv, x, z, app_h, ddeg, r, now, f"no bomb solution (abort {dv['aborts']})", minh_): return True   # s8t414 TURNROOM (b)
                if DIRECT_ON and REATTACK_ON and dv["aborts"] < CCIP_RETRY and r.get("hd") is not None:   # s8t384 REATTACK: straight on, climbing, and back in on the same target
                    hr_ = math.radians(r["hd"]); dv["pass"] = self.pass_pt(x, z, hr_); dv.pop("adapt", None); dv.pop("adapt_log", None); dv.pop("lowrun", None)
                    st["why"] = f"dive pass on {dv['name']}"; self.fly(i, st, 2, (dv["pass"][0], dv["pt"][1] + app_h, dv["pass"][1]), DIVE_SPD, minh_, PASS_CLIMB_DEG, 35.0, now=now); return True
                if ROTATE_ON:   # s8t382: no second pass over the same AA - a new target pick (the aborted one is avoided for ROTATE_S)
                    st.setdefault("avoid_tg", {})[dv.get("name")] = now; st["phase"] = "mission"; return True
                st["why"] = f"dive set-up on {dv['name']}"; self.fly(i, st, 2, (dv["pt"][0], dv["pt"][1] + app_h, dv["pt"][2]), DIVE_SPD, minh_, CLIMB_DEG, 50.0, now=now); return True
            if (r and r["m"] == 4 and r["ph"] >= 3 and dv.get("rel_h") is not None) or (dv.get("rel_t") and now - dv["rel_t"] > PULL_WAIT_S):
                hr_ = math.radians(r["hd"]) if (r and r.get("hd") is not None) else math.atan2(W.get("fx", 0.0), W.get("fz", 1.0))
                re_ = self.bomb_stick(W)[1] if CCIP_ON else REARM_EVERY   # s8t381: a stick rack empties sooner
                nx_ = "rearm" if (len(st["dives"]) + 1) % re_ == 0 else "mission"
                if SALVO_ON and self.bomb_mag(W) > 0 and st.get("bl") is not None: nx_ = "rearm" if st["bl"] <= 0 else "mission"   # s8t391 SALVO (c): the counted rack
                if RELOADRACK_ON and self.reload_rack(W): nx_ = "mission"; st["bl"] = None; self.ctx.inc("air_reloadrack_stay")   # s8t403 RELOADRACK: the magazine refills on the way round
                if nx_ == "rearm": st["bl"] = None
                st["egress"] = dict(next=nx_, t0=now, x0=x, z0=z, y0=y, hr=hr_, dv=dv,
                                    pmax=dv.get("pmax", -99.0), vmin=dv.get("vmin", 1e9), pull_s=now - dv["rel_t"])
                st["phase"] = "egress"; self.ctx.inc("air_egress"); return True
            elif now - dv["t0"] > (DIVEAPP_TIMEOUT_S if DIVEAPP_ON else 120.0):   # s8t374: the approach climb-out takes longer
                self.ctx.inc("airtest_dive_timeout"); self.ctx.log(f"AIRTEST DIVE timeout bot{i} {W['name']} sortie {st['n']} on {dv['name']}: DLL phase {r['ph'] if r else '?'} after {now - dv['t0']:.0f} s"); st["phase"] = "mission"
            else:
                tx, ty, tz = dv["pt"]
                if T is not None:   # lead a moving ship by the time to reach it [D]
                    tt = math.dist((x, y, z), (T["x"], T["y"], T["z"])) / max(30.0, r["spd"] if r else 60.0)
                    tx, ty, tz = T["x"] + T.get("vx", 0.0) * tt, T["y"] + dv["dy"], T["z"] + T.get("vz", 0.0) * tt
                # v59z28 (USER s8t59: 'Planes were very inaccurate with their bombs'; FACT s8t59: 2 of 9 dives hit). FACTS [V Objects.rfa]:
                # DiveBomberBomb / FighterBomb have no gravityModifier (= 1 -> world gravity, measured 13.9-19.6, vehicles.rocket_g) and keep
                # the plane's velocity (addRootSpeed 1, REFERENCE 9 'OFFLINE AIM TESTS'); the DLL points the nose AT the target point, so the
                # bomb fell below that line by g/2 t^2 (~15-30 m at 55-70 m/s from 60 m). The DLL releases when the plane is relH above the
                # point it is sent -> with that point raised by the drop d, the bomb travels the line for t = relH / (s sin theta) and falls d
                # = g/2 t^2 by the time it reaches the raised point = onto the target (theta = the dive line angle, relH = the DLL's
                # max(rel, pull-out loss + 30)). [D] drag ignored (0.08 in the data, model U).
                rv_ = self.rack_speed(W); s_ = max(30.0, r["spd"] if r else dspd_) + rv_; g_ = (self.bomb_g(W) if BOMBG_ON else rocket_g(self.ctx)) if CCIP_ON else rocket_g(self.ctx); drop = dv.get("drop", 0.0)   # s8t382 BOMBG
                ccd_ = CCIPDROP_ON and CCIP_ON and dv.get("aborts", 0) < CCIP_RETRY   # s8t406 CCIPDROP (rules at CCIPDROP_ON)
                for _ in range(8 if ccd_ else 3):
                    dh_ = math.hypot(tx - x, tz - z); th_ = math.degrees(math.atan2(y - (ty + drop), max(1.0, dh_))) if (r and r["m"] == 4 and r["ph"] >= 1) else ddeg
                    th_ = max(20.0, min(80.0, th_)); sn_ = math.sin(math.radians(th_))
                    if ccd_:
                        d_ = min(DROP_MAX_M, 0.5 * g_ * (max(5.0, drel_ + CCIPDROP_ABOVE_M - drop) / (s_ * max(sn_, math.sin(math.radians(CCIPDROP_PATH_F * ddeg))))) ** 2); drop = 0.5 * (drop + d_)
                    else:
                        rel_ = max(drel_, (s_ / 0.7) * (1.0 - math.cos(math.radians(th_))) + 30.0)
                        drop = min(DROP_MAX_M, 0.5 * g_ * (rel_ / (s_ * sn_)) ** 2)
                lr_ = dv.get("lowrun") if LOWRUN_ON else None
                if lr_ and ccd_:
                    sl_ = s_ * math.sin(math.radians(lr_[1])); d_ = 0.0
                    for _ in range(8): d_ = 0.5 * (d_ + min(LOWRUN_DROP_F * lr_[0], 0.5 * g_ * (max(5.0, lr_[0] + CCIPDROP_ABOVE_M - d_) / sl_) ** 2))
                    drop = d_
                elif lr_: drop = min(LOWRUN_DROP_F * lr_[0], 0.5 * g_ * (lr_[0] / (s_ * math.sin(math.radians(lr_[1])))) ** 2)   # s8t385 LOWRUN: aim just above the target
                dv["drop"] = drop; ty += drop
                # v59z31 (s8t62 Iwo Jima FACT [V AIRTEST / FLY lines]: 4 of 4 dives 'timeout: DLL phase 0 after 120 s' - the Corsair circled 180 m
                # from the Defgun at 350 m, bank -60, for 2 min. The DLL starts a dive only when the plane heads at the target (|e| < 25 deg)
                # inside hT / tan(dive angle); a target near the carrier is reached on the climb -> the plane orbits above it, e ~ 90 deg).
                # Now: in the approach phase, closer than that start distance and not lined up -> fly out to RUNIN_OUT x it on the far side
                # (mode 2), then the dive approach again from there, heading in [D]
                if DIVEAPP_ON and not DIRECT_ON and dv.get("rel_h") is None and not dv.get("app_ok") and r is not None and (r["m"] != 4 or r["ph"] == 0):   # s8t374 DIVEAPP (rule at DIVEAPP_ON)
                    try: ap_ = self.dive_app(i, st, W, dv, r, x, y, z, tx, ty, tz, app_h, ddeg, minh_, now)
                    except Exception as e_: ap_ = None; dv["app_ok"] = True; self.ctx.inc("air_diveapp_exc"); (self.ctx.stats.get("air_diveapp_exc", 0) <= 3) and self.ctx.log(f"AIRDIVEAPP failed {e_!r}")
                    if ap_: return True
                if r is not None and r["m"] in (2, 4) and r["ph"] == 0 and dv.get("rel_h") is None:
                    dh_ = math.hypot(tx - x, tz - z); dstart = self.dive_start_d(app_h, ddeg, r.get("spd"))   # s8t381: the DLL's start distance
                    e_ = abs(wrap(math.degrees(math.atan2(tx - x, tz - z)) - r["hd"]))
                    if DIRECT_ON:   # s8t383 DIRECT: too low or off line inside the start distance -> straight on past it, climbing, then the DLL turns back in
                        hT_ = y - (ty - dv.get("drop", 0.0)); ps_ = dv.get("pass")
                        if SALVO_ON and ps_ is None and r["m"] == 4 and not dv.get("salvo_run") and dh_ < dstart * 0.8 and hT_ < drel_ + 35.0 and e_ <= SALVO_DEG and hT_ >= SALVO_MIN_H and self.has_bombs(W):   # s8t391 SALVO (b)
                            dv["salvo_run"] = True; drel_ = dv["salvo_rel"] = max(SALVO_REL_MIN, hT_ - SALVO_REL_BELOW); self.ctx.inc("air_salvo_run")
                            self.ctx.log(f"AIRSALVO-RUN bot{i} {W['name']} on {dv['name']}: {dh_:.0f} m from it, {hT_:.0f} m above it, heading off {e_:.0f} deg - no pass: runs in, release down to {drel_:.0f} m, drops {self.salvo_n(W, st)} bombs")
                        if ps_ is None and not dv.get("salvo_run") and r["m"] == 4 and dh_ < dstart * 0.8 and (hT_ < drel_ + 35.0 or e_ > 25.0) and VARYPATH_ON and self.turn_r(W, r.get("spd") or 60.0) > 0.0:   # s8t414 TURNROOM (b)
                            dv["passes"] = dv.get("passes", 0) + 1
                            if self.reentry(i, st, W, dv, x, z, app_h, ddeg, r, now, f"{dh_:.0f} m from it, {hT_:.0f} m above it (dive needs {drel_ + 30:.0f}), heading off {e_:.0f} deg", minh_): return True
                        if ps_ is None and not dv.get("salvo_run") and r["m"] == 4 and dh_ < dstart * 0.8 and (hT_ < drel_ + 35.0 or e_ > 25.0):
                            hr_ = math.radians(r["hd"]); ps_ = dv["pass"] = self.pass_pt(x, z, hr_); dv["passes"] = dv.get("passes", 0) + 1; self.ctx.inc("air_direct_pass")
                            if SITEGRESS_ON:   # s8t392 SITEGRESS (b): the go-round by the situation
                                ps_ = dv["pass"] = self.sit_pass(i, st, dv, r, x, y, z, tx, tz, dstart, drel_, app_h, now)
                            self.ctx.log(f"AIRPASS bot{i} {W['name']} on {dv['name']}: {dh_:.0f} m from it, {hT_:.0f} m above it (dive needs {drel_ + 30:.0f}), heading off {e_:.0f} deg - straight on {PASS_M:.0f} m climbing, then back in")
                        if ps_ is not None:
                            if dh_ > dstart * 1.2 + 200.0: ps_ = dv["pass"] = None
                            elif math.hypot(ps_[0] - x, ps_[1] - z) < 120.0: ps_ = dv["pass"] = self.pass_more(dv, x, z, tx, tz, dh_, dstart) if PASSROOM_ON else None   # s8t506
                            if ps_ is not None:
                                st["why"] = f"dive pass on {dv['name']}"; self.fly(i, st, 2, (ps_[0], ty + (dv.get("pass_h") or app_h), ps_[1]), DIVE_SPD, minh_, PASS_CLIMB_DEG, 35.0, now=now); return True
                    elif not dv.get("runin") and dh_ < dstart * 1.1 and e_ > 25.0:
                        dv["runin"] = True; dv["runins"] = dv.get("runins", 0) + 1; self.ctx.inc("air_dive_runin")
                        self.ctx.log(f"AIRRUNIN bot{i} {W['name']} on {dv['name']}: {dh_:.0f} m from it, heading off by {e_:.0f} deg - flying out {dstart * RUNIN_OUT:.0f} m to line up")
                    if dv.get("runin"):
                        if dh_ > dstart * RUNIN_OUT: dv["runin"] = False
                        else:
                            ux, uz = (x - tx) / max(1.0, dh_), (z - tz) / max(1.0, dh_); ro = dstart * RUNIN_OUT * 1.15
                            st["why"] = f"dive run-in on {dv['name']}"; self.fly(i, st, 2, (tx + ux * ro, ty + app_h, tz + uz * ro), DIVE_SPD, minh_, CLIMB_DEG, 50.0, now=now)
                            return True
                ex_ = f" {ty - dv.get('drop', 0.0):.1f} {g_:.2f} {self.bomb_stick(W)[0]}" if (CCIP_ON and dv.get("aborts", 0) < CCIP_RETRY) else ""   # s8t381 CCIP
                if ex_ and SALVO_ON:   # s8t391 SALVO (a) + (b): DLL v106d args 18-19
                    keep_ = SALVOKEEP_ON and not dv.get("salvo_run") and self.reload_rack(W)   # s8t411 SALVOKEEP: a rack that reloads in flight attacks again
                    if keep_ and not dv.get("salvokeep_n"): dv["salvokeep_n"] = 1; self.ctx.inc("air_salvokeep")
                    ex_ += f" {0 if keep_ else self.salvo_n(W, st)} {1 if dv.get('salvo_run') else 0}"
                    if rv_ > 0.0: ex_ += f" {rv_:.0f}"; self.ctx.inc("air_rackspeed")   # s8t509 RACKSPEED (DLL v107i arg mv in mode 4)
                bl_ = getattr(self, "bld", None) if BLDH_ON else None
                if bl_ is not None and bl_.rows:   # s8t417 BLDHEIGHTS (d): the pull-out clears the buildings beyond the aim point
                    if "bld_rel" not in dv:
                        bt_ = bl_.top_sector(tx, tz, BLDH_DIVE_R, math.atan2(tx - x, tz - z), BLDH_SECTOR_DEG)
                        dv["bld_rel"] = (bt_[0] - ty + BLDH_DIVE_UP_M, bt_[1], bt_[0] - ty) if bt_ is not None and bt_[0] - ty > 5.0 else None
                    br_ = dv["bld_rel"]
                    if br_ is not None and drel_ < br_[0]:
                        if not dv.get("bld_log"):
                            dv["bld_log"] = True; self.ctx.inc("air_bld_rel")
                            self.ctx.log(f"AIRBLD bot{i} {W['name']} on {dv['name']}: {br_[1]} stands {br_[2]:.0f} m over the aim point within {BLDH_DIVE_R:.0f} m beyond it - releases at {br_[0]:.0f} m (was {drel_:.0f})")
                        drel_ = br_[0]
                if ex_:   # s8t508 BOMBLEARN: the aim moves by what this plane's bombs were measured to fall beside it
                    try:
                        bl_ = _bomblearn.of(self.ctx); bw_ = self.bomb_wpn(W) if bl_ is not None else None
                        if bw_ and bw_.get("name"): tx, tz, dv["bl_sh"] = bl_.shift(str(bw_["name"]), x, z, tx, tz, time.time())
                    except Exception as e_: self.ctx.inc("bomblearn_exc"); (self.ctx.stats.get("bomblearn_exc", 0) <= 3) and self.ctx.log(f"BOMBLEARN aim failed {e_!r}")
                st["why"] = f"dive on {dv['name']}"; self.fly(i, st, 4, (tx, ty, tz), dspd_, drel_, ddeg, app_h, now=now, extra=ex_)
            return True
        # ---- rearm pass
        if st["phase"] == "rearm":
            if self.rearm(i, b, W, st, x, y, z, now): return True
            st["phase"] = "mission"
        # ---- v59z58b paratrooper op: fly to the point and bail over it
        if st.get("para") is not None:
            r_ = self.para_fly(i, b, W, st, x, y, z, h, now)
            if r_ is not None: return r_
        # ---- v59z136 transport plane (C47): circle the team's attack point, passengers jump over it
        if self.is_transport(W) and not (self.test or {}).get("mission"):
            r_ = self.transport_fly(i, b, W, st, x, y, z, t, now)
            if r_ is not None: return r_
        if _speedup is not None and st["phase"] == "mission" and not st.get("su_done"):   # s8t498 SPEEDUP (rules in speedup.py): speed first, then the first job
            try:
                if _speedup.tick(self, i, st, r, W, x, y, z, h, now): return True
            except Exception as e_: st["su_done"] = True; self.ctx.inc("air_speedup_exc"); (self.ctx.stats.get("air_speedup_exc", 0) <= 3) and self.ctx.log(f"AIRSPEEDUP failed {e_!r}")
        # ---- mission choice
        role = W.get("vtype"); forced = (self.test or {}).get("mission", "auto")
        if SNAPSHOT_ON and role in ("VTDiveBomber", "VTTorpedoBomber") and forced == "auto" and not self.fwd_fighter(W):   # s8t434 SNAPSHOT (3)
            try:
                if self.snap_shot(i, st, W, t, x, y, z, h, now): return True
            except Exception as e_: self.ctx.inc("air_snap_exc"); (self.ctx.stats.get("air_snap_exc", 0) <= 3) and self.ctx.log(f"AIRSNAP failed {e_!r}")
        if (role == "VTFighter" or self.fwd_fighter(W)) and forced != "dive":
            try: ev_ = self.fight_evade(i, st, W, t, x, y, z, now)   # s8t373 FIGHTEVADE: an enemy on our tail first
            except Exception as e_:
                ev_ = None; self.ctx.inc("air_evade_exc")
                if self.ctx.stats.get("air_evade_exc", 0) <= 3: self.ctx.log(f"AIREVADE failed {e_!r}")
            if ev_: return True
            foes = self.enemy_planes(i, t, x, y, z, now)
            if foes and NOSEAIM_ON and not self.has_guns(W): foes = []; self.ctx.inc("air_unarmed_nochase")   # s8t429 (the SR71 'pursued' MiGs all round without a gun)
            role_ = self.fighter_role(i, t)   # s8t396 FROLE
            if RUNWAYHIT_ON and forced == "auto" and W.get("vtype") == "VTFighter" and role_ != "bomber" and getattr(self.ctx, "objmode", None) is not None and not self.ctx.objmode.own_targets(t) and st.get("phase") not in ("strafe", "dive") \
                    and now - st.get("rwy_t", -1e9) >= RUNWAYHIT_EVERY_S and not any(math.dist((x, y, z), (f_["x"], f_["y"], f_["z"])) < RUNWAYHIT_FOE_M for f_ in foes):   # s8t389 RUNWAYHIT (rules at RUNWAYHIT_ON)
                st["rwy_t"] = now; pk_ = None if (RWYKEEP_ON and ESCORT_ON and role_ == "escort" and self.esc_foes(i, t, x, y, z, now, list(foes))) else self.parked_enemy_plane(t, x, z, now)   # s8t397 RWYKEEP: guard duty first
                if pk_ is not None:
                    P_ = pk_; tg_ = (f"parked {P_['name']}", P_["root"], "vehicle", (P_["x"], (P_.get("y") or self.cp_ground(P_["x"], P_["z"])) + 1.0, P_["z"]))
                    if self.has_bombs(W) and self.bombs_left(W, st):   # s8t403: bombs left, not one run per load
                        st["last_atk"] = "dive"; st["dive"] = dict(name=tg_[0], pt=tg_[3], root=P_["root"], dy=1.0, hp0=P_.get("hp"), t0=now); st["phase"] = "dive"; st["minh"] = None
                        self.ctx.inc("air_runway_bomb"); self.ctx.log(f"AIRRUNWAY-HIT bot{i} {W['name']} -> bombs the parked {P_['name']} at ({P_['x']:.0f},{P_['z']:.0f}), {math.hypot(P_['x'] - x, P_['z'] - z):.0f} m"); return True
                    if self.strafe_start(i, b, W, st, t, x, z, now, tg=tg_): self.ctx.inc("air_runway_strafe"); return True
            if OBJPRESS_ON and forced == "auto" and getattr(self.ctx, "objmode", None) is not None and self.ctx.objmode.enemy_targets(t):   # s8t380 OBJPRESS (rules at OBJPRESS_ON)
                if role_ == "escort" and ESCORT_ON: foes = self.esc_foes(i, t, x, y, z, now, foes) if REPAIRSUP_ON else (self.esc_foes(i, t, x, y, z, now, foes) or foes)   # s8t396 FROLE: the escort guards first; s8t401 (a): an empty guard list = free
                if self.has_bombs(W) and self.bombs_left(W, st) and role_ != "escort":   # s8t403: bombs left, not one run per load
                    if foes: self.ctx.inc("air_objpress_bombfirst")
                    foes = (self.esc_foes(i, t, x, y, z, now, foes, self_m=(FROLE_SELF_M if role_ == "bomber" else None)) if ESCORT_ON else [])   # the bomb first: no chase (an attacker on our tail was handled by fight_evade above); s8t393 ESCORT (a): threats to us / our bombers first
                elif st.get("phase") != "strafe" and now - st.get("rep_t", -1e9) >= OP_REP_EVERY_S and not (role_ == "escort" and ((any(f_.get("_esc") == "near us" for f_ in foes) if FACSUP_ON else foes))):   # s8t412 FACSUP (b): only a threat to us
                    st["rep_t"] = now; fk_ = None
                    if FACSUP_ON and self.focus_repairing(t):   # s8t412 FACSUP (c): the engineers first while they repair the focus target
                        rt0_ = self.repairer_target(t, x, z, now)
                        if rt0_ is not None and self.strafe_start(i, b, W, st, t, x, z, now, tg=rt0_):
                            self.ctx.inc("air_facsup_rep"); self.ctx.log(f"AIRFACSUP bot{i} {W['name']}: the focus target is being repaired - strafes the {rt0_[0]}"); return True
                    if FLAKSUP_ON and role_ == "escort":
                        try: fk_ = self.flak_target(i, t, x, z, now)
                        except Exception: fk_ = None; self.ctx.inc("air_flaksup_exc")
                    if fk_ is not None and self.strafe_start(i, b, W, st, t, x, z, now, tg=fk_):
                        self.ctx.inc("air_flaksup"); self.ctx.log(f"AIRFLAKSUP bot{i} {W['name']}: strafes the {fk_[0]} at ({fk_[3][0]:.0f},{fk_[3][2]:.0f})"); return True
                    rt_ = self.repairer_target(t, x, z, now)
                    if rt_ is not None and self.strafe_start(i, b, W, st, t, x, z, now, tg=rt_): self.ctx.inc("air_objpress_strafe_rep"); return True
            om_i = getattr(self.ctx, "objmode", None)
            if INTRUDER_FL and forced == "auto" and not foes and om_i is not None and role_ != "bomber" and st.get("phase") != "strafe" and now - st.get("intr_t", -1e9) >= INTR_AIR_EVERY_S:   # s8t396 INTRUDER: strafe intruders
                st["intr_t"] = now
                try: it_ = om_i.intruder_target(t, x, z)
                except Exception: it_ = None; self.ctx.inc("air_intruder_exc")
                if it_ is not None and self.strafe_start(i, b, W, st, t, x, z, now, tg=it_):
                    self.ctx.inc("air_intruder_strafe"); self.ctx.log(f"AIRINTRUDER bot{i} {W['name']} strafes {it_[0]} on our ground at ({it_[3][0]:.0f},{it_[3][2]:.0f})"); return True
            if foes and forced != "cap":
                E = next((f_ for f_ in foes if f_["root"] == st.get("ev_att")), None) if FIGHTEVADE_ON else None   # review s8t373: fight back against the plane we evaded
                if E is None:
                    E = foes[0]
                    if TGTKEEP_ON and st.get("tk_root") is not None and E["root"] != st["tk_root"]:   # s8t411 TGTKEEP (rules at STICKFIT_ON)
                        k_ = next((f_ for f_ in foes if f_["root"] == st["tk_root"]), None)
                        if k_ is not None and math.dist((x, y, z), (k_["x"], k_["y"], k_["z"])) <= TGTKEEP_F * math.dist((x, y, z), (E["x"], E["y"], E["z"])) + TGTKEEP_M: E = k_; self.ctx.inc("air_tgtkeep")
                st["tk_root"] = E["root"]
                if st.get("fight_t") is None: st["fight_t"] = now; st["fights"] += 1; st["fire0"] = r["fire"] if r else 0; st["fight_tgt"] = E["name"]; st["fight_root"] = E["root"]; st["fight_hp0"] = E.get("hp")   # s8t52: + target HP (hit check)
                try: hs_ = self.heli_slash(i, st, W, E, x, y, z, now)   # s8t429 HELISLASH
                except Exception as e_:
                    hs_ = None; self.ctx.inc("air_hs_exc")
                    if self.ctx.stats.get("air_hs_exc", 0) <= 3: self.ctx.log(f"AIRSLASH failed {e_!r}")
                if hs_: return True
                if BNZ_ON:   # s8t397 BNZ (rules at BNZ_ON)
                    try: bz_ = self.bnz_step(i, st, W, E, x, y, z, now)
                    except Exception as e_:
                        bz_ = None; self.ctx.inc("air_bnz_exc")
                        if self.ctx.stats.get("air_bnz_exc", 0) <= 3: self.ctx.log(f"AIRBNZ failed {e_!r}")
                    if bz_: return True
                try: fp_ = self.fight_pursue(i, st, E, x, y, z, t, now)   # s8t373 FIGHTPROF
                except Exception as e_:
                    fp_ = None; self.ctx.inc("air_fight_exc")
                    if self.ctx.stats.get("air_fight_exc", 0) <= 3: self.ctx.log(f"AIRFIGHT failed {e_!r}")
                if fp_: return True
                st["why"] = f"pursue {E['name']} {math.dist((x, y, z), (E['x'], E['y'], E['z'])):.0f} m"
                self.fly(i, st, 3, (E["x"], E["y"], E["z"]), FIGHT_SPD, self.bullet_v(W), FIRE_R, self.fight_gate(E), E["root"], now=now); return True
            if st.get("fight_t") is not None:
                fr_ = (r["fire"] if r else 0) - st["fire0"]; self.ctx.inc("airtest_fight")
                E0 = self.crew.veh.v.get(st.get("fight_root")) or {}
                self.ctx.log(f"AIRTEST FIGHT bot{i} {W['name']} sortie {st['n']} vs {st.get('fight_tgt')}: {now - st['fight_t']:.0f} s, fire frames {fr_}, target hp {st.get('fight_hp0')} -> {E0.get('hp', 'gone')}"); st["fight_t"] = None
            g = (b.get("gammo"), (self.crew.seats(W) or [{}])[0].get("weapons") or [])
            mag = (g[1][0].get("mag") if g[1] else None) or 0
            if g[0] is not None and g[0] >= 0 and mag and g[0] < 0.2 * mag and self.own_carrier(t) is not None:
                st["phase"] = "rearm"; st["wp"] = 0; st["rearm_t0"] = now; st["gun_pre"] = g[0]; return True
            if forced == "cap" or not self.has_bombs(W):
                if forced == "auto" and self.strafe_start(i, b, W, st, t, x, z, now): return True
                return self.cap(i, st, x, y, z, t, now)
            # v59z17 (USER s8t46: 'Planes should bomb ground targets as well as enemy ships'): a fighter with a bomb rack and no enemy plane to
            # fight dive-bombs like the dive bombers (Corsair / Zero carry fighter bombs [V data: fire slot 23]) [D]
        st["avoid_tg"] = {k_: v_ for k_, v_ in (st.get("avoid_tg") or {}).items() if now - v_ < ROTATE_S} if ROTATE_ON else {}
        self.ctx.__dict__["_bomb_avoid"] = set(st["avoid_tg"])   # s8t382 ROTATE: read by objmode.bomb_pick for this pick only
        try: tgt = self.bomb_target(t, x, z, now, salt=i)
        finally: self.ctx.__dict__["_bomb_avoid"] = set()
        if FACSUP_ON and tgt is not None and W.get("vtype") == "VTFighter" and getattr(self.ctx, "objmode", None) is not None:   # s8t412 FACSUP (a)
            try:
                if any(q[0] == tgt[0] for q in self.ctx.objmode.enemy_targets(t)):
                    sd_ = self.sead_target(i, t, tgt, now)
                    if sd_ is not None:
                        self.ctx.inc("air_facsup_flak"); self.ctx.log(f"AIRFACSUP bot{i} {W['name']}: {sd_[0]} - the AA gun at ({sd_[1][0]:.0f},{sd_[1][2]:.0f}) fired at our planes: bombs it first"); tgt = sd_
            except Exception as e_: self.ctx.inc("air_facsup_exc"); (self.ctx.stats.get("air_facsup_exc", 0) <= 3) and self.ctx.log(f"AIRFACSUP failed {e_!r}")
        # v59z109: guns on soldiers / unarmoured vehicles unless the bombs have a vehicle, a ship or a requested point to hit and the last
        # attack was not a dive (a bomber alternates; an enemy-held point alone is no reason to hold the guns back) [D]
        real_ = tgt is not None and (tgt[2] is not None or str(tgt[0]).startswith("request"))
        if forced == "auto" and (not real_ or st.get("last_atk") == "dive") and self.strafe_start(i, b, W, st, t, x, z, now): return True
        if tgt is not None and forced != "cap":
            name, pt, root, dy, hp0 = tgt; st["last_atk"] = "dive"
            st["dive"] = dict(name=name, pt=pt, root=root, dy=dy, hp0=hp0, t0=now); st["phase"] = "dive"; st["minh"] = None
            if BOMBAIM_ON and root is None and (str(name).startswith("request ") or str(name).startswith("CP ")):   # s8t468 BOMBAIM (rules at BOMBAIM_ON)
                st["dive"]["area"] = (pt[0], pt[2])
                try: self.bomb_reaim(i, st, W, t, x, z, None, now)
                except Exception as e_: self.ctx.inc("air_bombaim_exc"); (self.ctx.stats.get("air_bombaim_exc", 0) <= 3) and self.ctx.log(f"AIRBOMBAIM failed {e_!r}")
                pt = st["dive"]["pt"]
            self.ctx.log(f"AIRDIVE bot{i} {W['name']} -> {name} at ({pt[0]:.0f},{pt[1]:.0f},{pt[2]:.0f})")
            return True
        return self.cap(i, st, x, y, z, t, now)
    def run_need(self, tpl):
        """v59z123: take-off run (m) the corridor must be clear for: the learned run of this type x RUN_MARGIN, else RUNWAY_M [D]"""
        c = self.crew.cal.get((tpl, "run"))
        return max(RUN_MIN_M, min(RUNWAY_M, c[0] * RUN_MARGIN)) if c and c[1] > 0 else RUNWAY_M
    def short_need(self, W, tpl):
        """s8t368 SPAWNSHORT (rule at SPAWN_SHORT_ON) -> (lane metres an untried plane needs, why): max(LIFT_DEF_M, SPAWN_SHORT_F x the longest run learned
        by another plane template of W's vtype on this map, else by any plane on this map)"""
        same_, any_ = [], []
        for V in self.veh.v.values():
            n_ = (V.get("name") or "").lower()
            if not n_ or n_ == tpl or V.get("vtype") not in PLANE_TYPES: continue
            c_ = self.crew.cal.get((n_, "run"))
            if not (c_ and c_[1] > 0): continue
            any_.append((c_[0], n_))
            if V.get("vtype") == W.get("vtype"): same_.append((c_[0], n_))
        b_ = max(same_ or any_, default=None)
        if b_ is None: return LIFT_DEF_M, f"lift-off default {LIFT_DEF_M:.0f} m, no run learned on this map"
        n_ = max(LIFT_DEF_M, b_[0] * SPAWN_SHORT_F)
        return n_, f"{b_[1]} run {b_[0]:.0f} m x {SPAWN_SHORT_F} ({'same type' if same_ else 'any plane'})" + (f", lift-off floor {LIFT_DEF_M:.0f} m" if n_ == LIFT_DEF_M else "")
    def learn_run(self, tpl, m, who):
        """v59z123: one measured ground take-off run -> crew.cal[(type, 'run')] = [mean, n] (n capped by learnstore at load) [D]"""
        if not tpl or not (10.0 <= m <= 2000.0): return
        c = self.crew.cal.get((tpl, "run")); n = int(c[1]) if c else 0; v = (c[0] * n + m) / (n + 1) if n > 0 else m
        self.crew.cal[(tpl, "run")] = [round(v, 1), min(n + 1, 20)]; self.ctx.inc("air_run_learn")
        self.ctx.log(f"AIRRUN {tpl}: {who} take-off run {m:.0f} m -> learned {v:.0f} m over {n + 1} run(s), corridor needed {self.run_need(tpl):.0f} m")
    def learn_line(self, tpl, x0, z0, x1, z1, who):
        """v59z129 PROVEN TAKE-OFF LINES (USER Hellendoorn 21:19, pic: 'bots were not boarding this plane that spawned after the allies took this
        point'. FACTS [V log + replay 20261117-211903]: 65 AIRRUNWAY refusals of the Goblin at (637,442) - 'longest clear 30 m'; a blocked strip
        (a structure, walking grid) runs 4-6 m east of it, so the 7 m half-corridor (RUNWAY_HALF_M, a 14 m wing span for every type) failed on
        every heading at 0 m; the human took that Goblin off straight north from there (lift-off ~72 m out, climb ~0.45): a ground take-off that
        WORKED (the human's or a bot's: standstill point -> lift-off point) is kept per map (Maps/<level>/takeoff_lines.json: type, start,
        heading, run, count); one within LINE_START_M / LINE_HD_DEG of an earlier one of the same type merges into it [D]"""
        run = math.hypot(x1 - x0, z1 - z0)
        if not tpl or not (10.0 <= run <= 2000.0): return
        hd = math.degrees(math.atan2(x1 - x0, z1 - z0))
        if OWNLINE_ON:   # s8t445 OWNLINE (3): the ground fell away under the run - the 'lift-off' may be the drop, not flight
            try:
                g0_ = self.ground_h(x0, z0); gs_ = [self.ground_h(x0 + (x1 - x0) * f_ / 10.0, z0 + (z1 - z0) * f_ / 10.0) for f_ in range(1, 11)]
                gs_ = [g for g in gs_ if g is not None]
                if g0_ is not None and gs_ and g0_ - min(gs_) > LINE_DROP_M:
                    self.ctx.inc("air_line_skip_drop"); self.ctx.log(f"AIRLINE {tpl}: {who} took off from ({x0:.0f},{z0:.0f}) heading {hd:.0f}, run {run:.0f} m - the ground drops {g0_ - min(gs_):.1f} m under the run: not learned as a line"); return
            except Exception: self.ctx.inc("air_line_drop_exc")
        ln = next((q for q in self.lines if q.get("tpl") == tpl and math.hypot(q["x"] - x0, q["z"] - z0) <= LINE_START_M and abs((q["hd"] - hd + 180.0) % 360.0 - 180.0) <= LINE_HD_DEG), None)
        if ln is None: ln = dict(tpl=tpl, x=round(x0, 1), z=round(z0, 1), hd=round(hd, 1), run=round(run, 1), n=0, who=who); self.lines.append(ln)
        n = ln["n"]; ln["run"] = round((ln["run"] * n + run) / (n + 1), 1); ln["n"] = min(n + 1, 50)
        if who == "human": ln["who"] = "human"
        try:
            import json as _j; tmp = self.lines_path + ".tmp"; _j.dump(self.lines, open(tmp, "w"), indent=0); os.replace(tmp, self.lines_path)
        except OSError as e_: self.ctx.log(f"AIRLINE save failed {e_!r}")
        self.ctx.inc("air_line_learn"); self.ctx.log(f"AIRLINE {tpl}: {who} took off from ({x0:.0f},{z0:.0f}) heading {hd:.0f}, run {run:.0f} m -> proven line x{ln['n']} ({len(self.lines)} lines on this map)")
    def proven_line(self, tpl, x, z, h0):
        """v59z129: the proven take-off line of this type starting within LINE_START_M of (x, z) whose heading is within LINE_TURN_DEG of the
        plane's own (the roll can steer onto it) - most used first; None when there is none"""
        c = [q for q in self.lines if q.get("tpl") == tpl and math.hypot(q["x"] - x, q["z"] - z) <= LINE_START_M and abs((q["hd"] - h0 + 180.0) % 360.0 - 180.0) <= LINE_TURN_DEG]
        if OWNLINE_ON:   # s8t445 OWNLINE (2): lines along the plane's own heading first
            return max(c, key=lambda q: (q.get("who") == "human", abs((q["hd"] - h0 + 180.0) % 360.0 - 180.0) <= LINE_OWN_DEG, q.get("n", 0))) if c else None
        return max(c, key=lambda q: (q.get("who") == "human", q.get("n", 0))) if c else None
    def climb_grad(self, tpl):
        if self.dep_ok(tpl):   # v59z128: FLYTO departure climb
            c = self.crew.cal.get((tpl, "climb2")); return c[0] if c and c[1] > 0 else math.tan(math.radians(DEP_CLIMB_DEG))
        c = self.crew.cal.get((tpl, "climb")); return c[0] if c and c[1] > 0 else CLIMB_GRAD0
    def dep_ok(self, tpl):
        """v59z128: all three control signs of this plane type are learned -> FLYTO may fly it right after lift-off"""
        return all(self.signs(tpl))
    def terrain_block(self, x, z, y0, hd, lift, grad, ramp=False):
        """v59z125: distance (m) along heading hd where the climb path (lift-off at 'lift' m 3 m up, then 'grad'; a ramp: from 0 m at y0)
        comes closer than TERR_CLEAR_M to the ground / water, else None; no terrain data -> None"""
        vn = getattr(self.crew, "vn", None)
        if vn is None: return None
        hx, hz = math.sin(math.radians(hd)), math.cos(math.radians(hd)); g_ = max(grad, 0.02)
        end = min(TERR_MAX_M, lift + (TERR_H_DONE + TERR_CLEAR_M) / g_)
        bl_ = getattr(self, "bld", None) if BLDH_ON else None; bl_ = bl_ if (bl_ is not None and bl_.rows) else None
        try: g0_ = self.floor(x + hx * lift, z + hz * lift, vn.height(x + hx * lift, z + hz * lift))
        except Exception: g0_ = None
        h0_ = (y0 - g0_) if (ramp and g0_ is not None) else RUN_RISE_M   # height over the ground where the climb starts
        for s_ in range(int(lift) + TERR_STEP_M, int(end) + 1, TERR_STEP_M):
            px, pz = x + hx * s_, z + hz * s_
            try: gh = vn.height(px, pz)
            except Exception: gh = None
            if gh is None: continue
            if bl_ is not None:   # s8t417 BLDHEIGHTS (c): a building under the climb path is ground
                bt_ = bl_.top_at(px, pz, HALF_SPAN_M + BLDH_TO_PAD_M)
                if bt_ is not None and bt_ > gh: gh = bt_
            # v59z128c (sim on XPack2_Hellendoorn: the Goblin parked 0.9 m lower than in the game was refused 94 m out - the start height of the
            # climb came from the parked root, so the root's offset over the ground decided the test): a ground run lifts off RUN_RISE_M over
            # the ground AT the lift-off point (g0_), whatever the parked height or the runway's slope [D]
            py = (y0 + s_ * g_) if ramp else ((g0_ if g0_ is not None else y0) + RUN_RISE_M + (s_ - lift) * g_)
            # the plane must keep at least half its nominal climb over the ground until it has TERR_CLEAR_M: flat ground always passes, a rise
            # that eats more than half the climb (the Hellendoorn ridge: +28 m in 20 m) does not [D]
            if py - self.floor(px, pz, gh) < min(TERR_CLEAR_M, max(0.5, h0_) + 0.5 * (s_ - lift) * g_): return float(s_)
        return None
    def learn_climb(self, tpl, g, who, kind="climb"):
        if not tpl or not (0.02 <= g <= 1.5): return
        c = self.crew.cal.get((tpl, kind)); n = int(c[1]) if c else 0; v = (c[0] * n + g) / (n + 1) if n > 0 else g
        self.crew.cal[(tpl, kind)] = [round(v, 3), min(n + 1, 20)]; self.ctx.inc("air_climb_learn")
        self.ctx.log(f"AIRCLIMB {tpl}: {who} climb after lift-off {g:.3f} ({math.degrees(math.atan(g)):.1f} deg) -> learned {kind} {v:.3f} over {n + 1}")
    def runway_vehicle(self, x, z, hd, run, skip):
        """v59z164 (USER Mimoyecques 2026-11-22: 'some collisions on the runway where planes collide with vehicles as they attempt to take off'. FACTS
        [V log 15:51:33-41]: Ho 229 bot56 took the proven line heading 0 from (1055,855) while the brain-driven FlakPanzer (bot0) manoeuvred at
        (1044-1052,946-960) beside it; both died in the same second, the plane at (1055,949) spd 34, bot0 at (1046,947); 03:12 round: the C47 (spd 19)
        and a Goblin (spd 43) pilot died in the same second 16 m apart on their take-off rolls; [V code] runway_blocked looks at walking-grid cells
        only and a proven line skips it): -> (metres along, vehicle, metres off the line) for the nearest vehicle other than skip that MOVES or is
        CREWED (a parked empty one is part of the field, as before) within RUNWAY_HALF_M + RUNWAY_VEH_R of the line from 0 to run m ahead, an
        airborne plane excepted; None when clear [D]"""
        hx, hz = math.sin(math.radians(hd)), math.cos(math.radians(hd)); best = None
        for v in self.veh.v.values():
            if v.get("root") == skip or v.get("x") is None or not self.veh.alive(v): continue
            if not ((v.get("speed") or 0.0) > RUNWAY_VEH_SPD or [c for c in (v.get("crew") or []) if c is not None] or v.get("pcrew")): continue
            if v.get("vtype") in PLANE_TYPES and (v.get("y") or 0.0) - self.floor(v["x"], v["z"], self.ground_h(v["x"], v["z"]) if RWY_PLANES else None) > RUNWAY_AIR_H: continue   # v59z232: over the GROUND (was the water level)
            dx, dz = v["x"] - x, v["z"] - z; a = dx * hx + dz * hz; o = abs(-dx * hz + dz * hx)
            if -RUNWAY_VEH_R < a < run and o < RUNWAY_HALF_M + RUNWAY_VEH_R and (best is None or a < best[0]): best = (a, v, o)
        return best
    def runway_blocked(self, x, z, hd, half=None, run=None):
        """v59z34: distance (m) to the first blocked walking-grid cell in the wing corridor along hd, or None when clear for run (default RUNWAY_M)"""
        half = RUNWAY_HALF_M if half is None else half; run = RUNWAY_M if run is None else run
        nav = getattr(self.crew, "nav", None)
        if nav is None: return None
        hx, hz = math.sin(math.radians(hd)), math.cos(math.radians(hd))
        vn_ = getattr(self.crew, "vn", None); bld_ = getattr(self, "bld", None); hf_ = vn_.height if vn_ is not None else None; g0_ = None
        tp_ = (lambda u, w: bld_.top_at(u, w, 1.0)) if (bld_ is not None and bld_.rows) else None
        wet_ = self.on_water(x, z)   # s8t504 FLOATPLANE (rules at crew.FLOATPLANE_ON)
        for a in range(0, int(run), 2):
            for s_ in range(-int(half), int(half) + 1):
                px_, pz_ = x + hx * a - hz * s_, z + hz * a + hx * s_
                if wet_:
                    if self.water_run(px_, pz_): continue
                    return float(a)
                k = nav._k(px_, pz_)
                if k is None or nav.grid[k]:
                    if RWYMAP_ON and self.map_end_free(px_, pz_): continue
                    if RWYEDGE_ON and k is not None and a >= taxisim.EDGE_MIN_M and hf_ is not None and tp_ is not None:   # s8t430: the field's edge falling away
                        if g0_ is None: g0_ = float(hf_(x, z))
                        if taxisim.edge_free(hf_, tp_, g0_, hd, px_, pz_): self.ctx.inc("air_rwy_edge"); continue
                    return float(a)
        return None
    def water_run(self, x, z):
        """s8t504 FLOATPLANE: (x, z) is water a seaplane can run on: deep enough, nothing built in it"""
        c = self.__dict__.setdefault("_wrun", {}); u, w = int(x), int(z); r = c.get((u, w))
        if r is None:
            vn = getattr(self.crew, "vn", None); wl = getattr(self.crew.nav, "wl", None); bld = getattr(self, "bld", None)
            try:
                g = vn.height(u, w); t = bld.top_at(u, w, 1.0) if bld is not None and bld.rows else None
                r = g is not None and wl is not None and g < wl - FLOAT_DEEP_M and (t is None or t < wl - FLOAT_DEEP_M)
            except (AttributeError, TypeError, ValueError, IndexError): r = False   # no data / the end of the level
            c[(u, w)] = r
        return r
    def on_water(self, x, z):
        """s8t504 FLOATPLANE: a seaplane lies on the water at (x, z) (a land plane's taxi lines never lead into the sea)"""
        am = getattr(self.crew, "amphibious", None); vs = getattr(getattr(self, "veh", None), "v", None)
        if not FLOATPLANE_ON or am is None or not vs: return False
        return any(abs(v.get("x", 1e9) - x) < 8.0 and abs(v.get("z", 1e9) - z) < 8.0 and v.get("vtype") in PLANE_TYPES and am(v) for v in list(vs.values())) and self.water_run(x, z)
    def map_end_free(self, x, z):
        """s8t503 RWYMAP (facts at RWYMAP_ON): a cell the walking map calls closed, at its edge or outside it -> True when a plane can roll there all the same"""
        nav = self.crew.nav; vn = getattr(self.crew, "vn", None); u, w = int(x), int(z); gx, gz = u - nav.x0, w - nav.z0
        if vn is None or min(gx, gz, nav.w - 1 - gx, nav.h - 1 - gz) > RWYMAP_EDGE_M: return False
        c = self.__dict__.setdefault("_mapend", {}); r = c.get((u, w))
        if r is None:
            try:
                g = vn.height(u, w); wl = getattr(nav, "wl", None); bld = getattr(self, "bld", None); t = bld.top_at(u, w, 1.0) if bld is not None and bld.rows else None
                r = bool(vn.open_c(vn.k(u, w)) and g is not None and (wl is None or g > wl) and (t is None or t < g + RWYMAP_TOP_M)
                         and max(abs(vn.height(u + 2, w) - vn.height(u - 2, w)), abs(vn.height(u, w + 2) - vn.height(u, w - 2))) < 4.0 * RWYMAP_SLOPE)
            except (TypeError, ValueError, IndexError): r = False   # the end of the level
            c[(u, w)] = r
            if r: self.ctx.inc("air_rwymap")
        return r
    def curve_line(self, W, tpl, x, z, h0, lift, grad, bad=None):
        """s8t430 CURVELINE: the heading nearest to h0 the plane can turn onto while it rolls (clear for every radius; one whose neighbours 5 deg either side
        are clear too is taken first) -> heading or None. bad(hd): a vehicle on that line"""
        nav = getattr(self.crew, "nav", None); vn = getattr(self.crew, "vn", None); bld = getattr(self, "bld", None)
        if not CURVE_ON or nav is None or vn is None or bld is None or not bld.rows: return None
        wet_ = self.on_water(x, z)   # s8t504 FLOATPLANE
        def cell(u, w):
            if wet_: return not self.water_run(u, w)
            k = nav._k(u, w); return False if RWYMAP_ON and (k is None or nav.grid[k]) and self.map_end_free(u, w) else None if k is None else bool(nav.grid[k])
        top = lambda u, w: bld.top_at(u, w, 1.0)
        offs = [0] + [s_ * k_ for k_ in range(5, taxisim.CURVE_DEG + 5, 5) for s_ in (1, -1)]
        for pad_ in (1.0, 0.4):   # m beside the wing tips (the Spitfire at (1008,1974) passes its hangar door with 0.4 m on the walking grid)
            half = self.veh_half(W) + pad_; ok = {}
            def clear(off):
                if off not in ok: ok[off] = all(taxisim.curve_run(x, z, h0, h0 + off, R, half, lift, grad, cell, vn.height, top, RWYEDGE_ON) is None for R in taxisim.CURVE_R)
                return ok[off]
            good = [o for o in offs if clear(o) and not (bad and bad(h0 + o))]
            if good: return h0 + next((o for o in good if clear(o - 5) and clear(o + 5)), good[0])
        return None
    def deck_lane(self, cv_, lx0, ly0, lz0, ptpl=None, extra=None):
        """v59z33 (USER s8t66 Iwo Jima: 'planes were still crashing on takeoff from the US carrier'). FACT [V AIRTEST / FLY lines]: 3 of 3 SBDs
        died 8 s into the roll at the same point (world 345, 987 = Enterprise local lz ~-15, lx ~+1.5) while the Corsairs on the same centre line
        lived; [V naval.json / deck_enterprise.bin] an ammo-box supply crate stands at local (6.7, 18.6, -8.4) - with a 7 m half span the centre
        line crosses it (46 deck cells without a flight-deck node in the wing corridor, all at lx 6.5-7.0, lz -8.5..-8.0); lane -2.5 has none.
        -> take-off lane = the lx (0.5 m steps, |lx| <= 12) whose wing corridor (HALF_SPAN_M either side, from the start to the bow) crosses the
        fewest holes in the flight-deck floor (deck graph nodes at the flight-deck height = the highest node level within 2 m below the plane;
        cells outside the row's floor = overhang, allowed), then the one nearest the centre -> (lx, holes on it, holes on the centre line)
        v59z232 (rule at DECK_OBST): ptpl = the plane template (its wing extents); extra = more ship-local (x0, x1, z0, z1) obstacles (an empty plane
        on the deck, rule at DECK_BLOCK); with the ship's veh_obst data -> (lx, holes, holes on the centre line, True = the lane's wing corridor is
        clear / False = no lane is: the least overlap, True = clear of the extra boxes); without it the old lane and None"""
        tpl = (cv_.get("name") or "").lower(); key = (tpl, round(lz0))
        vo_ = self.veh_obst(cv_) if (DECK_OBST and ptpl is not None) else None
        ck_ = key + ((ptpl,) if vo_ is not None else ())
        c_ = self.__dict__.setdefault("_lanes", {})
        if not extra and ck_ in c_: return c_[ck_]
        r_ = None
        try:
            hf_ = self._lane_base(cv_, tpl, key, lx0, ly0, lz0)
            if vo_ is None:
                if hf_ is not None:
                    best = min((hf_(L / 2.0), abs(L / 2.0), L / 2.0) for L in range(-24, 25))
                    r_ = (best[2], best[0], hf_(0.0), None)
            else: r_ = self._lane_obst(cv_, tpl, vo_, hf_, lx0, lz0, ptpl, extra)
        except Exception as e_: self.ctx.log(f"AIRLANE {tpl}: {e_!r}")
        if not extra: c_[ck_] = r_
        return r_
    def _lane_base(self, cv_, tpl, key, lx0, ly0, lz0):
        """the deck-graph part of deck_lane (v59z33 rule unchanged; v59z232: kept per (ship, start lz), holes memoised) -> holes(L) or None"""
        bc_ = self.__dict__.setdefault("_lane_b", {})
        if key in bc_: return bc_[key]
        f_ = None
        d = self.nv.deck(tpl)
        if d is not None:
            N = d[0]; near = N[(abs(N[:, 0] - lx0) < 4.0) & (abs(N[:, 2] - lz0) < 4.0) & (N[:, 1] <= ly0 + 0.5) & (N[:, 1] >= ly0 - 4.0)]
            if not len(near):
                nn_ = N[(abs(N[:, 0] - lx0) < 4.0) & (abs(N[:, 2] - lz0) < 4.0)]
                self.ctx.log(f"AIRLANE {tpl}: no deck node level 0-4 m below the plane (local y {ly0:.2f}); node levels there {sorted(set(round(float(q), 1) for q in nn_[:, 1]))[-6:]}")
            else:
                dy = float(near[:, 1].max()); m = abs(N[:, 1] - dy) < 0.3
                xs = [int(round(v / 0.5)) for v in N[m, 0]]; zs = [int(round(v / 0.5)) for v in N[m, 2]]
                cells = set(zip(xs, zs)); rows = {}
                for cx, cz in cells:
                    rr = rows.get(cz)
                    if rr is None: rows[cz] = [cx, cx]
                    else: rr[0] = min(rr[0], cx); rr[1] = max(rr[1], cx)
                zmax = ((self.nv.sd(cv_).get("extent") or {}).get("z") or [0.0, 140.0])[1]; memo_ = {}
                def holes(L):
                    if L in memo_: return memo_[L]
                    n_ = 0
                    for cz in range(int(round((lz0 + 3.0) / 0.5)), int(round(zmax / 0.5))):
                        rr = rows.get(cz)
                        if not rr: continue
                        for cx in range(max(rr[0] + 1, int(round((L - HALF_SPAN_M) / 0.5))), min(rr[1], int(round((L + HALF_SPAN_M) / 0.5)) + 1)):
                            if (cx, cz) not in cells: n_ += 1
                    memo_[L] = n_; return n_
                f_ = holes
        bc_[key] = f_; return f_
    def _obst_iv(self, tpl, vo_, kz, zlo, zhi, ylo):
        """v59z232 (rule at DECK_OBST): x ranges of the ship's obstacle triangles cut to the band deck + ylo .. deck + DECK_BAND_M and to the run
        zlo..zhi, kept per (ship, start lz, ylo) -> [(x0, x1, z0, z1)]"""
        oc_ = self.__dict__.setdefault("_obst_c", {}); k_ = (tpl, kz, round(ylo, 2))
        if k_ in oc_: return oc_[k_]
        dy_ = float(vo_["deck_y"]); out = []
        for t_ in vo_.get("tris") or []:
            q_ = _clip_x(t_, dy_ + ylo, dy_ + DECK_BAND_M, zlo, zhi)
            if q_ is not None: out.append(q_)
        oc_[k_] = out; return out
    def _lane_obst(self, cv_, tpl, vo_, hf_, lx0, lz0, ptpl, extra):
        """v59z232 (rule at DECK_OBST): lanes DECK_EDGE_M inside the vehicle deck in 0.5 m steps, ordered (corridor blocked, overlap, deck-graph holes,
        |lx|); with extra boxes (rule at DECK_BLOCK) first by their overlap -> (lx, holes, holes on the centre line, clear of everything, clear of
        the extra boxes)"""
        dx0_, dx1_ = float(vo_["deck_x"][0]), float(vo_["deck_x"][1]); zlo_ = lz0 - DECK_BACK_M; zhi_ = float(vo_["deck_z"][1])
        wl_, wr_ = self.wing_ext(ptpl); b_ = self.af_box(ptpl); wh_ = max(DECK_SURF_H, (b_[4] - DECK_WING_DROP_M) if (b_ and b_[4] is not None) else DECK_SURF_H)
        ivi_ = self._obst_iv(tpl, vo_, round(lz0), zlo_, zhi_, DECK_SURF_H)   # inner corridor: every part above the deck surface
        ivo_ = self._obst_iv(tpl, vo_, round(lz0), zlo_, zhi_, wh_)           # whole corridor: parts the outer wing can meet
        ex_ = [tuple(e_) for e_ in extra or [] if e_ is not None and e_[3] >= zlo_ and e_[2] <= zhi_]
        lo_, hi_ = dx0_ + DECK_EDGE_M, dx1_ - DECK_EDGE_M
        cands = [k_ / 2.0 for k_ in range(int(math.ceil(lo_ * 2.0)), int(math.floor(hi_ * 2.0)) + 1)] or [round(0.5 * (dx0_ + dx1_) * 2.0) / 2.0]
        def ov(L, ivo, ivi, sweep=False):
            o_ = 0.0; s0_, s1_ = min(L, lx0), max(L, lx0)
            for iv_, dl_, dr_ in ((ivo, wl_ - DECK_TRACK_M, wr_ + DECK_TRACK_M), (ivi, -DECK_GEAR_M - DECK_TRACK_M, DECK_GEAR_M + DECK_TRACK_M)):
                for q_ in iv_:
                    a_, b2_ = ((s0_, s1_) if (sweep and q_[2] < lz0 + DECK_CONV_M) else (L, L))   # a parked plane near the start: the whole sweep
                    a_ += dl_; b2_ += dr_
                    if q_[1] > a_ and q_[0] < b2_: o_ = max(o_, min(q_[1], b2_) - max(q_[0], a_))
            return o_
        sl_ = [(ov(L, ivo_, ivi_), ov(L, ex_, (), True) if ex_ else 0.0, L) for L in cands]; s0_ = min(q_[0] for q_ in sl_)
        # with extra boxes a lane must clear them AND be no worse on the ship's own parts than the best lane without them (else a lane 'round' an
        # empty plane could run through the island)
        rk_ = [(eo_ > 0.0 or so_ > s0_ + 0.01, so_ > 0.0, eo_, so_, hf_(L) if hf_ else 0, abs(L), L) for so_, eo_, L in sl_]
        best = min(rk_); r_ = (best[6], best[4], hf_(0.0) if hf_ else 0, not (best[0] or best[1]), not best[0])
        if not extra:
            old_ = min((hf_(L / 2.0), abs(L / 2.0), L / 2.0) for L in range(-24, 25))[2] if hf_ else None
            self.ctx.log(f"AIRLANE {tpl} {ptpl} from lx {lx0:+.1f} lz {lz0:+.1f}: lane lx {best[6]:+.1f} - {'wing corridor clear' if r_[3] else 'NO clear lane, least overlap %.2f m' % best[3]}"
                         f" (wings {wl_:+.2f}..{wr_:+.2f} + {DECK_TRACK_M:.1f} m: {len(ivo_)} obstacle parts {wh_:.2f}-{DECK_BAND_M:.0f} m over the deck; +-{DECK_GEAR_M + DECK_TRACK_M:.1f} m: {len(ivi_)} parts from {DECK_SURF_H:.1f} m;"
                         f" lanes {lo_:+.1f}..{hi_:+.1f}, {sum(1 for q_ in rk_ if not q_[1])} clear; deck-graph rule alone: {'%+.1f' % old_ if old_ is not None else 'no deck graph'})")
        return r_
    def veh_obst(self, cv_):
        """v59z232 (rule at DECK_OBST): the ship's vehicle deck + obstacle triangles (Maps/<level>/veh_obst.json, tools/navalgen.py) or None"""
        vo_ = self.__dict__.get("_vobst")
        if vo_ is None:
            vo_ = self._vobst = {}; md_ = getattr(self.nv, "md", None)
            if md_:
                try: vo_.update(json.load(open(os.path.join(md_, "veh_obst.json"))).get("ships") or {})
                except (OSError, ValueError, AttributeError, TypeError): pass
            self.ctx.log(f"AIR veh_obst: {len(vo_)} ship(s) with vehicle obstacles {sorted(vo_)}")
        return vo_.get((cv_.get("name") or "").lower())
    def af_box(self, ptpl):
        """v59z232: (x0, x1, z0, z1, outer-wing height over the wheels or None) of a plane template's own collision triangles (airframes_<mod>.json,
        tools/airframe.py; +x = right wing, +z = nose, outer wing = |x| > DECK_GEAR_M), else None"""
        af_ = self.__dict__.get("_afb")
        if af_ is None:
            af_ = self._afb = {}
            try:
                from . import level as _lv
                for k_, v_ in (json.load(open(_lv.data_path(self.here, "airframes"))).get("planes") or {}).items():
                    T_ = v_.get("tris") or []
                    if T_:
                        V_ = [(t_[j_], t_[j_ + 1], t_[j_ + 2]) for t_ in T_ for j_ in (0, 3, 6)]; ow_ = [p_[1] for p_ in V_ if abs(p_[0]) > DECK_GEAR_M]
                        af_[k_.lower()] = (min(p_[0] for p_ in V_), max(p_[0] for p_ in V_), min(p_[2] for p_ in V_), max(p_[2] for p_ in V_),
                                           (min(ow_) - min(p_[1] for p_ in V_)) if ow_ else None)
                        self.__dict__.setdefault("_afs", {})[k_.lower()] = T_   # s8t422 TAXI2: the shape is cut on first use (taxi_box)
            except (OSError, ValueError, TypeError, AttributeError, ImportError, IndexError) as e_: self.ctx.log(f"AIR airframes unreadable {e_!r} - wing half span {HALF_SPAN_M} m for every plane")
        return af_.get(ptpl) if ptpl else None
    def wing_ext(self, ptpl):
        """v59z232: (left, right) wing tip x of a plane template (airframes), else -+HALF_SPAN_M"""
        b_ = self.af_box(ptpl)
        return (b_[0], b_[1]) if b_ else (-HALF_SPAN_M, HALF_SPAN_M)
    def plane_box(self, o, cv_):
        """v59z232 (rule at DECK_BLOCK): ship-local (x0, x1, z0, z1) of plane o's airframe box turned to its heading on ship cv_, else None"""
        if o.get("x") is None or o.get("z") is None: return None
        b_ = self.af_box((o.get("name") or "").lower()) or (-HALF_SPAN_M, HALF_SPAN_M, -HALF_SPAN_M, HALF_SPAN_M)
        lx2, _, lz2 = self.nv.to_local(cv_, o["x"], o.get("y") if o.get("y") is not None else cv_["y"], o["z"])
        n_ = math.hypot(o.get("fx") or 0.0, o.get("fz") or 0.0); a_, c_ = 0.0, 1.0   # the plane's forward in ship-local (x, z)
        if n_ > 1e-6:
            sfx, sfz, srx, srz = self.nv.axes(cv_); ofx, ofz = o["fx"] / n_, o["fz"] / n_; a_, c_ = ofx * srx + ofz * srz, ofx * sfx + ofz * sfz
        P_ = [(lx2 + px * c_ + pz * a_, lz2 - px * a_ + pz * c_) for px in (b_[0], b_[1]) for pz in (b_[2], b_[3])]   # right = (c, -a)
        return (min(p_[0] for p_ in P_), max(p_[0] for p_ in P_), min(p_[1] for p_ in P_), max(p_[1] for p_ in P_))
    def game_stale(self):
        """v59z232 (rule at DECK_BLOCK): no state packet from the game for DECK_STALE_S (the round is over / the game closed)"""
        ts_ = getattr(self.ctx, "t_state", None)
        return ts_ is not None and time.time() - ts_ > DECK_STALE_S
    def deck_claimed(self, blk, i, now):
        """s8t348 (rule at DECK_CLAIM): -> the own bot (not i) walking to empty plane blk to fly it (BOARD plan for its driver seat that started or moved
        within DECK_CLAIM_IDLE_S), else None"""
        r_ = blk.get("root") if blk else None
        if r_ is None: return None
        for j, p in self.ctx.plan.items():
            if j == i or not p or p.get("state") != "BOARD" or p.get("root") != r_ or p.get("seat") != "driver": continue
            if now - max(p.get("t0", 0.0), p.get("mv_t") or 0.0) < DECK_CLAIM_IDLE_S: return j
        return None
    def deck_exit(self, i, st, W, cv_, blk, lz, why, now):
        """v59z232 (rule at DECK_BLOCK): the pilot leaves a plane whose deck run an empty plane blocks - one line, one 'use'; the sortie ends 'failed'
        with no sign blame (the 'failed' phase repeats the 'use' every 1.2 s while he is still seated and the game answers)"""
        self.crew.refused[W["root"]] = now; self.ctx.inc("air_deck_exit")
        self.ctx.log(f"AIRWAIT bot{i} {W['name']} on {cv_['name']} (lz {lz:+.0f}): empty {blk.get('name')} ahead on the deck - {why} - getting out (plane refused 60 s)")
        self.ctx.send(f"fly {i} 0 0"); self.sent.pop(i, None); st["mode_sent"] = 0; self.ctx.send(f"use {i}"); self.sent[("use", i)] = now
        st["phase"] = "failed"; st["pf_done"] = True; st["blk_exit"] = now; st["why"] = "deck blocked by an empty plane"
        return True
    def ground_h(self, x, z):
        """v59z232 (rule at RWY_PLANES): the ground height at (x, z) - the vehicle-map terrain (vnav), else sea.bin (gnd)"""
        vn = getattr(self.crew, "vn", None)
        if vn is not None:
            try: return float(vn.height(x, z))
            except Exception: pass
        return self.gnd(x, z)
    def veh_half(self, v):
        """v59z232 (rule at RWY_PLANES): half width of a vehicle for the take-off line - planes their airframe's larger wing, others crew.veh_size,
        else VEH_HALF_DEF"""
        if v.get("vtype") in PLANE_TYPES:
            b_ = self.af_box((v.get("name") or "").lower())
            if b_: return max(-b_[0], b_[1])
        try: return float(self.crew.veh_size(v))
        except Exception: return VEH_HALF_DEF
    def line_vehicle(self, x, z, hd, run, skip, half, start=False):
        """v59z232 (rule at RWY_PLANES): -> (room, metres along, vehicle, metres off) for the vehicle leaving the least room on the take-off line from
        (x, z) on heading hd, 0 to run m ahead - another plane not airborne (any team, empty or crewed) or a land vehicle standing still (moving ones:
        runway_vehicle; ships skipped); room = off - (half + its half + LINE_VEH_M) < 0; None when the line is clear. start (s8t445 TAXISTART): a
        vehicle standing ON the start counts too (a taxi target line)"""
        hx, hz = math.sin(math.radians(hd)), math.cos(math.radians(hd)); worst = None
        for v in self.veh.v.values():
            if v.get("root") == skip or v.get("x") is None or v.get("z") is None or not self.veh.alive(v): continue
            if v.get("vtype") in PLANE_TYPES:
                if (v.get("y") or 0.0) - self.floor(v["x"], v["z"], self.ground_h(v["x"], v["z"])) > RUNWAY_AIR_H: continue
            elif self.nv.is_ship(v) or (v.get("speed") or 0.0) > RUNWAY_VEH_SPD: continue
            dx, dz = v["x"] - x, v["z"] - z; a = dx * hx + dz * hz
            lo_ = -(half + self.veh_half(v) + LINE_VEH_M) if (start and TAXISTART_ON) else 0.0
            if not (lo_ < a <= run): continue
            o = abs(-dx * hz + dz * hx); room = o - (half + self.veh_half(v) + LINE_VEH_M)
            if room < 0.0 and (worst is None or room < worst[0]): worst = (room, a, v, o)
        return worst
    def crossing_roll(self, i, x, z, hd, W, tpl):
        """s8t502 CROSSROLL -> (bot, plane name, metres between the runs) of a plane already on its take-off run that comes too near this plane's run from (x, z) on hd, else None"""
        def run_(t):
            c = self.crew.cal.get((t, "run")); return 1.1 * c[0] if c and c[1] > 0 else RUNWAY_M
        def end_(ax, az, h, m): return ax + math.sin(math.radians(h)) * m, az + math.cos(math.radians(h)) * m
        a, b = (x, z), end_(x, z, hd, run_(tpl)); half = self.veh_half(W); worst = None
        for j, s in self.st.items():
            if j == i or s.get("go_t") is None or s.get("phase") != "takeoff" or s.get("dep_t") or s.get("air_t") or s.get("root") == W["root"]: continue
            v = self.veh.v.get(s.get("root"))
            if not v or v.get("x") is None or v.get("z") is None or not self.veh.alive(v) or math.hypot(v["x"] - x, v["z"] - z) > 2.0 * RUNWAY_M: continue
            if (v.get("y") or 0.0) - self.floor(v["x"], v["z"], self.ground_h(v["x"], v["z"])) > RUNWAY_AIR_H: continue
            p0 = s.get("p0"); done = math.hypot(v["x"] - p0[0], v["z"] - p0[2]) if p0 else 0.0
            h = s.get("dep_hd"); h = math.degrees(math.atan2(v.get("fx") or 0.0, v.get("fz") or 1.0)) if h is None else h
            c = (v["x"], v["z"]); d = seg_dist(a, b, c, end_(c[0], c[1], h, max(20.0, run_(s.get("tpl")) - done)))
            if d < half + self.veh_half(v) + LINE_VEH_M and (worst is None or d < worst[2]): worst = (j, v.get("name"), d)
        return worst
    def taxi_box(self, tpl):
        """s8t422 TAXI2: a plane template's taxisim shape (bounding box, slices of its top view: airframes_<mod>.json), else a HALF_SPAN_M square"""
        b_ = self.af_box(tpl)
        if not b_: return (-HALF_SPAN_M, HALF_SPAN_M, -HALF_SPAN_M, HALF_SPAN_M)
        sh_ = self.__dict__.setdefault("_afsh", {})
        if tpl not in sh_:
            T_ = (self.__dict__.get("_afs") or {}).get(tpl)
            try: sh_[tpl] = (taxisim.shape_from_tris(T_) if T_ else None) or (b_[0], b_[1], b_[2], b_[3])
            except (TypeError, IndexError, ValueError): sh_[tpl] = (b_[0], b_[1], b_[2], b_[3])
        return sh_[tpl]
    def taxi_obstacles(self, W, moving=False, rng=250.0):
        """s8t422 TAXI2: other planes on the ground (any team, empty or crewed) and land vehicles standing still (moving=True: moving ones
        too - the guard) within rng m -> taxisim obstacles (their airframe / hull boxes at their headings)"""
        out = []
        for v in self.veh.v.values():
            if v.get("root") == W["root"] or v.get("x") is None or v.get("z") is None or not self.veh.alive(v): continue
            if abs(v["x"] - W["x"]) > rng or abs(v["z"] - W["z"]) > rng: continue
            if v.get("vtype") in PLANE_TYPES:
                if (v.get("y") or 0.0) - self.floor(v["x"], v["z"], self.ground_h(v["x"], v["z"])) > RUNWAY_AIR_H: continue
                b_ = self.taxi_box((v.get("name") or "").lower())
            else:
                if self.nv.is_ship(v) or (not moving and (v.get("speed") or 0.0) > RUNWAY_VEH_SPD): continue
                h_ = max(1.5, self.veh_half(v)); b_ = (-h_, h_, -1.8 * h_, 1.8 * h_)
            fz_ = v.get("fz"); hd_ = math.degrees(math.atan2(v.get("fx") or 0.0, 1.0 if fz_ is None else fz_))
            out.append(taxisim.obstacle(v["x"], v["z"], hd_, b_, v.get("name") or "vehicle"))
        return out
    def taxi_blocked(self):
        """s8t422 TAXI2: the ground test for the roll - the walking grid (the vehicle map blocks whole aprons: EoD Ca Lu z < 121 [V])"""
        nav = getattr(self.crew, "nav", None)
        if nav is None: return None
        def bl(x, z, nav=nav):
            k = nav._k(x, z); return (k is None or bool(nav.grid[k])) and not (RWYMAP_ON and self.map_end_free(x, z))
        return bl
    def taxi_db(self):
        """s8t422 TAXIMAP: stored routes [(source, tpl, x, z, hd, legs, label)] - the human's taxi demos (Maps/<level>/human_taxi.json) first, then
        the map build's (taxi_routes.json, tools/taximap.py)"""
        db = self.__dict__.get("_taxidb")
        if db is None:
            db = self._taxidb = []; md_ = os.path.dirname(self.lines_path)
            for fn, src in (("human_taxi.json", "human"), ("taxi_routes.json", "map")):
                try: d_ = json.load(open(os.path.join(md_, fn)))
                except (OSError, ValueError): continue
                for e in (d_.get("stands") or []):
                    if src == "map" and e.get("kind") != "taxi": continue
                    try: lg_ = taxisim.legs_from_json(e.get("legs")); db.append((src, (e.get("tpl") or "").lower(), float(e["x"]), float(e["z"]), float(e["hd"]), lg_, e.get("label") or src))
                    except (KeyError, TypeError, ValueError, IndexError): self.ctx.inc("air_taxidb_bad")
        return db
    def taxi_rwys(self):
        """s8t422 RUNWAYS: Maps/<level>/runways.json (tools/taximap.py, taxisim.find_runways) -> [dict(x0, z0, x1, z1, hd, len, width, y)]"""
        rw = self.__dict__.get("_rwys")
        if rw is None:
            try: rw = list((json.load(open(os.path.join(os.path.dirname(self.lines_path), "runways.json"))) or {}).get("runways") or [])
            except (OSError, ValueError, AttributeError): rw = []
            self._rwys = rw
            if rw: self.ctx.log("AIRTAXI runways: " + "; ".join(f"({q['x0']:.0f},{q['z0']:.0f})->({q['x1']:.0f},{q['z1']:.0f}) {q['len']} m" for q in rw))
        return rw
    # s8t498 TAXIMEMO. FACTS [V soaks 2026-12-22]: two Mustangs of Bocage stand side by side 12 m apart: the left one's pilot searched a taxi way for the whole 0.2 s budget ('no route in 540-654
    # tries / 201 ms'), found none and got out until the other plane was gone - 6 times in 12 minutes, a standstill of 0.25 s for every bot each time; Goodwood's B26 the same. RULE [D] (switch
    # taximemo): a stand that had no way with the planes / vehicles round it where they are now has none the next time either (TAXIMEMO_S; a new proven line or a moved vehicle asks again)
    TAXIMEMO_S, TAXIMEMO_M = 900.0, 90.0
    def _taxi_sig(self, W, tpl, x, z, h0):
        o = sorted((round(v["x"] / 2.0), round(v["z"] / 2.0)) for r, v in self.crew.veh.v.items() if r != W["root"] and v.get("x") is not None and math.hypot(v["x"] - x, v["z"] - z) < self.TAXIMEMO_M)
        return (tpl, round(x / 2.0), round(z / 2.0), round(wrap(h0) / 6.0), len(self.lines), len(self.__dict__.get("_taxibad") or ()), tuple(o))
    def taxi_plan(self, W, tpl, x, z, h0, need, half):
        if not TAXIMEMO_ON: return self._taxi_plan(W, tpl, x, z, h0, need, half)
        m = self.__dict__.setdefault("_taxino", {}); k = self._taxi_sig(W, tpl, x, z, h0); now = time.time()
        if now - m.get(k, -1e9) < self.TAXIMEMO_S: self.ctx.inc("air_taxi_known_none"); return None
        p = self._taxi_plan(W, tpl, x, z, h0, need, half)
        if p is None:
            if len(m) > 400: m.clear()
            m[k] = now
        return p
    def _taxi_plan(self, W, tpl, x, z, h0, need, half):
        """s8t422 TAXI2 (rules in brainlib/taxisim.py; s8t420 TAXI before it) -> dict(legs, line=(sx, sz, shd), label, need, own, desc) for a route
        from where the plane stands to a take-off line that is clear for `need` m (walking grid + planes / parked vehicles + the climb): a stored
        route of this stand (the human's demo, then the map build's) that is still clear, else the cheapest taxisim.plan route; None when none"""
        c0_ = self.crew.cal.get((tpl, "run")); lift_ = c0_[0] if c0_ and c0_[1] > 0 else LIFT_DEF_M; grad_ = self.climb_grad(tpl)
        box_ = self.taxi_box(tpl); obs_ = self.taxi_obstacles(W); bl_ = self.taxi_blocked()
        def desc(legs):
            b_ = sum(lg[1] for lg in legs if lg[0] == "back"); n_ = sum(len(lg[1]) for lg in legs if lg[0] == "roll")
            return (f"back {b_:.0f} m, " if b_ else "") + (f"{n_} turning point(s), " if n_ else "") + ("onto the line" if legs and legs[-1][0] == "line" else "the stored track")
        for src, t_, sx_, sz_, sh_, legs, lab in self.taxi_db():   # stored routes first
            if (t_ and t_ != tpl) or math.hypot(sx_ - x, sz_ - z) > TAXI_STAND_M or abs(wrap(sh_ - h0)) > TAXI_STAND_DEG: continue
            if legs and legs[-1][0] == "line" and self.taxi_bad(tpl, x, z, legs[-1][1]): self.ctx.inc("air_taxidb_bad"); continue   # s8t429 TAXILONG (4)
            r_ = taxisim.sim(x, z, h0, legs, box_, obs_, bl_)
            if not r_["ok"]: self.ctx.inc(f"air_taxidb_{src}_blocked"); self.ctx.log(f"AIRTAXI {W['name']} at ({x:.0f},{z:.0f}): the {src} route ({lab}) is blocked now - {r_['why']}"); continue
            if legs[-1][0] == "line":
                ln_ = legs[-1][1]; why_ = self.line_vehicle(ln_[0], ln_[1], ln_[2], need, W["root"], half, start=True)
                if why_ is None and src == "map":   # the human took off along his own line; the map build checked the ground run only
                    why_ = self.runway_blocked(ln_[0], ln_[1], ln_[2], None, need)
                    if why_ is None:
                        try: gy_ = self.ground_h(ln_[0], ln_[1])
                        except Exception: gy_ = None
                        if gy_ is not None: why_ = self.terrain_block(ln_[0], ln_[1], gy_, ln_[2], lift_, grad_)
                if why_ is not None: self.ctx.inc(f"air_taxidb_{src}_line_blocked"); continue
            else:   # the human's track ends somewhere: on from there to a line
                p2_ = self.taxi_plan_from(W, tpl, r_["x"], r_["z"], r_["hd"], need, half, lift_, grad_, box_, obs_, bl_, backs=(0.0,))
                if p2_ is None: self.ctx.inc("air_taxidb_human_noline"); continue
                legs = legs + p2_["legs"]; ln_ = p2_["line"]; lab = f"{lab} + {p2_['label']}"
            self.ctx.inc(f"air_taxidb_{src}_used")
            return dict(legs=legs, line=tuple(ln_), label=f"the {src} route ({lab})", need=need, own=False, desc=desc(legs), stand=(x, z), pad=taxisim.PAD)
        p_ = self.taxi_plan_from(W, tpl, x, z, h0, need, half, lift_, grad_, box_, obs_, bl_)
        if p_ is not None: p_["desc"] = desc(p_["legs"]); p_["stand"] = (x, z)
        return p_
    def taxi_bad(self, tpl, x, z, ln, mark=None):
        """s8t429 TAXILONG (4): the route from the stand at (x, z) to line ln failed within TAXI_BAD_S (mark = now: note it)"""
        if not TAXILONG_ON: return False
        bd_ = self.__dict__.setdefault("_taxibad", []); now_ = time.time()
        if mark is not None: bd_.append((tpl, x, z, ln[0], ln[1], ln[2], now_)); del bd_[:-40]; return True
        return any(q[0] == tpl and math.hypot(q[1] - x, q[2] - z) < 10.0 and math.hypot(q[3] - ln[0], q[4] - ln[1]) < 8.0 and abs(wrap(q[5] - ln[2])) < 8.0 and now_ - q[6] < TAXI_BAD_S for q in bd_)
    def taxi_plan_from(self, W, tpl, x, z, h0, need, half, lift_, grad_, box_, obs_, bl_, backs=None):
        """s8t422 TAXI2: the candidate lines (proven lines of any type, the human's first; plane spawners' own lines, also 25-75 m along them) that
        are clear for the run and the climb, within TAXI_MAX_M -> taxisim.plan -> dict(legs, line, label, need, own) or None. s8t422 RUNWAYS: the
        runway centre lines of runways.json come first; a line off the runway of its airfield costs taxisim.RWY_PREF more"""
        cand = []; rw_ = self.taxi_rwys()
        for sx, sz, shd, lab, pen, av_ in taxisim.runway_lines(rw_, max(RUN_MIN_M, lift_ * 1.05)):
            cand.append((sx, sz, shd, lab, pen, None, av_))
        for q in self.lines:
            own_ = q.get("tpl") == tpl
            for k_ in range(0, 1 if own_ else 4):
                sx, sz = q["x"] + math.sin(math.radians(q["hd"])) * 25.0 * k_, q["z"] + math.cos(math.radians(q["hd"])) * 25.0 * k_
                cand.append((sx, sz, q["hd"], f"{q.get('who')}'s {q.get('tpl')} line" + (f" +{25 * k_} m" if k_ else ""), (0.0 if q.get("who") == "human" else 15.0) + (0.0 if own_ else 10.0) + 10.0 * k_
                             + taxisim.off_runway_pen(rw_, sx, sz, q["hd"]), max(RUN_MIN_M, float(q.get("run") or need)) if own_ else None, None))
        for s in (getattr(self.crew, "spawns", None) or []):
            p_ = s.get("pos"); yw_ = s.get("yaw")
            if not p_ or yw_ is None: continue
            try: vt_ = (self.crew.data({"name": str(s.get("template") or "")}) or {}).get("vtype")
            except Exception: vt_ = None
            if vt_ not in PLANE_TYPES: continue
            for k_ in range(0, 4):
                sx, sz = p_[0] + math.sin(math.radians(float(yw_))) * 25.0 * k_, p_[2] + math.cos(math.radians(float(yw_))) * 25.0 * k_
                cand.append((sx, sz, float(yw_), f"{s.get('template')} spawner line" + (f" +{25 * k_} m" if k_ else ""), 30.0 + 10.0 * k_ + taxisim.off_runway_pen(rw_, sx, sz, float(yw_)), None, None))
        lines = []; info = {}
        for sx, sz, shd, lab, pen, own_run, av_ in cand:
            if not 8.0 <= math.hypot(sx - x, sz - z) <= TAXI_MAX_M: continue
            nd_ = need if own_run is None else own_run
            if av_ is not None: nd_ = min(nd_, av_)   # a runway line: the strip is checked (past its end the ground falls away), the climb by terrain_block
            if own_run is None and self.runway_blocked(sx, sz, shd, None, nd_) is not None: continue
            if self.line_vehicle(sx, sz, shd, nd_, W["root"], half, start=True) is not None: self.ctx.inc("air_taxi_line_taken"); continue
            try: gy_ = self.ground_h(sx, sz)
            except Exception: gy_ = None
            if gy_ is not None and self.terrain_block(sx, sz, gy_, shd, lift_, grad_) is not None: continue
            if self.taxi_bad(tpl, x, z, (sx, sz, shd)): pen += TAXI_BAD_PEN; self.ctx.inc("air_taxi_badline")   # s8t429
            lines.append((sx, sz, shd, lab, pen)); info[(round(sx, 1), round(sz, 1), round(shd, 1))] = (nd_, own_run is not None)
            if len(lines) >= TAXI_LINES_MAX: break
        if not lines: self.ctx.inc("air_taxi_nolines"); return None
        p_ = taxisim.plan(x, z, h0, box_, lines, obs_, bl_, budget_s=TAXI_BUDGET_S, **({"backs": backs} if backs is not None else {}))
        self.ctx.inc("air_taxi_sims", taxisim.plan.last[0])
        if p_ is None:
            self.ctx.log(f"AIRTAXI {W['name']} at ({x:.0f},{z:.0f}) heading {h0:.0f}: {len(lines)} clear line(s), no route in {taxisim.plan.last[0]} tries / {taxisim.plan.last[2] * 1000:.0f} ms (first failure: {taxisim.plan.last[1]})"); return None
        nd_, own_ = info.get((round(p_["line"][0], 1), round(p_["line"][1], 1), round(p_["line"][2], 1)), (need, False))
        return dict(legs=p_["legs"], line=p_["line"], label=p_["label"], need=nd_, own=own_, pad=p_.get("pad", taxisim.PAD))
    def taxi_step(self, i, st, W, tpl, x, y, z, fx, fz, r, now):
        """s8t422 TAXI2 (rules in brainlib/taxisim.py): one tick of the taxi -> True (handled: rolling / backing / holding / given up), False = lined
        up, st land_pt set (the take-off below rolls along the line). Legs: 'back' (DLL v106i spd < 0, straight), 'roll' (route points), 'line'
        (a point TAXI_CARROT m ahead of the plane's projection on the line). GUARD every TAXI_GUARD_S: the rest of the route simulated
        max(TAXI_GUARD_M, 2.5 s of roll) ahead against every plane / vehicle on the ground (moving ones too) - a hit -> brake and hold
        (p2 & 4), re-plan from here (TAXI_REPLAN_N times), else wait for it to clear (TAXI_HOLD_S) and get out"""
        tx_ = st["taxi"]; legs = tx_["legs"]; li = tx_.get("li", 0); sx, sz, shd = tx_["line"]
        h0 = r["hd"] if r and r.get("hd") is not None else hd_of(fx, fz); spd_ = abs((r or {}).get("spd", W.get("speed") or 0.0) or 0.0)
        st["t0"] = now
        # s8t422 TAXIONE (USER 2026-12-11 'some bots colliding on the tarmac when attempting to taxi'. FACT [V 16:14:37-46]: bot3's F4 taxied from
        # stand 2 across stand 1's way while bot2's F4 there started its own taxi 4 s later - both dead): a plane that has not rolled yet waits at its
        # stand while another plane within TAXI_ONE_M is taxiing (at most TAXI_ONE_WAIT_S; the guard still holds for whatever is in the way)
        if not tx_.get("go"):
            w_ = next((j for j, s_ in self.st.items() if j != i and s_.get("taxi") is not None and (s_["taxi"].get("go")) and now - (s_.get("t0") or -1e9) < 3.0
                       and math.hypot(((self.veh.v.get(s_.get("root")) or {}).get("x") or 1e9) - x, ((self.veh.v.get(s_.get("root")) or {}).get("z") or 1e9) - z) < TAXI_ONE_M), None)
            tx_.setdefault("w0", now)
            if w_ is not None and now - tx_["w0"] < TAXI_ONE_WAIT_S:
                tx_["t0"] = now; tx_["pt"] = now; st["why"] = f"waits for bot{w_}'s taxi"; self.fly(i, st, TAXI_MODE, (x, y, z), TAXI_SPD, 6.0, 4.0, 0.0, now=now)
                if not tx_.get("w_log"): tx_["w_log"] = True; self.ctx.inc("air_taxi_one_wait"); self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}): waits at its stand for bot{w_}'s taxi (at most {TAXI_ONE_WAIT_S:.0f} s)")
                return True
            tx_["go"] = True
        if math.hypot(x - tx_.get("px", 1e9), z - tx_.get("pz", 1e9)) > 3.0: tx_["px"], tx_["pz"], tx_["pt"] = x, z, now
        why_ = None
        if tx_.get("hold_t") is None and now - tx_.get("pt", now) > TAXI_STALL_S: why_ = f"no progress in {TAXI_STALL_S:.0f} s"
        elif now - tx_["t0"] > TAXI_MAX_S: why_ = f"not lined up after {TAXI_MAX_S:.0f} s"
        if why_ is None and tx_.get("hold_t") is not None and now - tx_["hold_t"] > TAXI_HOLD_S: why_ = f"{tx_.get('hold_by')} still in the way after {TAXI_HOLD_S:.0f} s"
        # advance the legs
        while li < len(legs):
            lg = legs[li]
            if lg[0] == "back":
                b0 = tx_.get("b0")
                if b0 is None or b0[3] != li: b0 = tx_["b0"] = (x, z, h0, li)
                bx_, bz_ = b0[0] - math.sin(math.radians(b0[2])) * lg[1], b0[1] - math.cos(math.radians(b0[2])) * lg[1]
                if (bx_ - x) * math.sin(math.radians(h0)) + (bz_ - z) * math.cos(math.radians(h0)) > -0.8: li += 1; tx_["k"] = 0; continue
                break
            if lg[0] == "roll":
                k = tx_.get("k", 0)
                while k < len(lg[1]) and math.hypot(lg[1][k][0] - x, lg[1][k][1] - z) < taxisim.reach_at(lg[1], k, li < len(legs) - 1): k += 1
                tx_["k"] = k
                if k >= len(lg[1]): li += 1; tx_["k"] = 0; continue
                break
            break
        tx_["li"] = li
        if why_ is None and li >= len(legs): why_ = "the route ended off the line"
        lined_ = False
        if why_ is None and legs[li][0] == "line":
            ux, uz = math.sin(math.radians(shd)), math.cos(math.radians(shd)); a_ = (x - sx) * ux + (z - sz) * uz; off_ = (x - sx) * uz - (z - sz) * ux
            if abs(wrap(h0 - shd)) <= TAXI_ALIGN_DEG and abs(off_) <= taxisim.LINE_OFF and -taxisim.LINE_BEHIND <= a_ <= (1e9 if TAXILONG_ON else taxisim.LEAD):   # s8t429 TAXILONG (1)
                need_ = tx_["need"]; rc_ = self.crew.cal.get((tpl, "run")) if TAXIROOM_ON and a_ > 5.0 else None
                if rc_ is not None and rc_[1] >= ROOM_N: need_ = min(need_, rc_[0] * ROOM_LAST_F + ROOM_LAST_M if tx_.get("rw_tight") else rc_[0] * ROOM_F + ROOM_M)   # s8t434 TAXIROOM (2)
                rb_ = None if (tx_.get("own") and a_ <= taxisim.LEAD) else self.runway_blocked(x, z, shd, None, need_); lv_ = self.line_vehicle(x, z, shd, need_, W["root"], tx_["half"]) if rb_ is None else None
                if TAXILONG_ON and lv_ is not None and now - tx_.setdefault("lv_t", now) < LINE_HOLD_S:   # s8t429 TAXILONG (5): only a vehicle / another plane stands ahead on the line - stand and wait, it drives off or takes off
                    if tx_["lv_t"] == now: self.ctx.inc("air_taxi_line_hold"); self.ctx.log(f"AIRTAXI bot{i} {W['name']} lined up at ({x:.0f},{z:.0f}) on {tx_['label']}: {lv_[2].get('name')} stands {lv_[1]:.0f} m ahead, {lv_[3]:.1f} m off the line - waits for it")
                    tx_["pt"] = now; st["why"] = f"waits on the line for {lv_[2].get('name')}"; self.fly(i, st, TAXI_MODE, (x, y, z), TAXI_SPD, 6.0, 4.0, 0.0, now=now); return True
                if rb_ is None and lv_ is None:
                    st["taxi"] = None; st["land_pt"] = (x + ux * 2000.0, z + uz * 2000.0); st["land_turn"] = True; st["dep_hd"] = shd
                    st["p0"] = (x, y, z)   # s8t422: the run starts here, not at the stand (bot27's taxi was learned as a 221 m line from the stand heading 70)
                    self.ctx.inc("air_taxi_lined_up")
                    self.ctx.log(f"AIRTAXI bot{i} {W['name']} lined up at ({x:.0f},{z:.0f}) heading {h0:.0f} on {tx_['label']} (heading {shd:.0f}, {off_:+.1f} m off) after {now - tx_['t0']:.0f} s - take-off")
                    return False
                if (TAXILONG_ON or "runway " in str(tx_.get("label"))) and a_ > 5.0 and not tx_.get("rw_back"):
                    # s8t422 RUNWAYS [offline ttaxi_live: an F4 from stand 2 lines up 38 m past the runway line start - 135 m of strip left, its run
                    # needs ~170 m]: lined up on the runway but short of run -> straight back up along the centre line to the line start, once
                    bk_ = min(a_ + 3.0, max(6.0, need_ - rb_ + 5.0)) if TAXIROOM_ON and rb_ is not None else a_ + 3.0   # s8t434 TAXIROOM (2)
                    tx_["rw_back"] = True; tx_["legs"] = legs = legs[:li] + [("back", bk_)] + legs[li:]; tx_["b0"] = (x, z, h0, li); tx_["pt"] = now
                    self.ctx.inc("air_taxi_rw_back"); self.ctx.log(f"AIRTAXI bot{i} {W['name']} lined up on {tx_['label']} {a_:.0f} m past its start, too little runway ahead ({'a vehicle on it' if rb_ is None else f'{rb_:.0f} of {need_:.0f} m'}) - backs up {bk_:.0f} m along it")
                elif TAXILONG_ON and lv_ is not None: why_ = f"{lv_[2].get('name')} in the way {lv_[1]:.0f} m ahead on its line for {LINE_HOLD_S:.0f} s"
                elif TAXIROOM_ON and (a_ > taxisim.LEAD + 20.0 or tx_.get("rw_tight")) and tx_.get("replans", 0) < TAXI_REPLAN_N + 1:   # s8t434 TAXIROOM (3)
                    self.taxi_bad(tpl, *(tx_.get("stand") or (x, z)), tx_["line"], mark=now); np_ = self.taxi_plan(W, tpl, x, z, h0, tx_["need"], tx_["half"])
                    if np_ is None: why_ = "no room for the run on its line, no other route"
                    else:
                        np_.update(t0=tx_["t0"], half=tx_["half"], li=0, k=0, replans=tx_.get("replans", 0) + 1, go=True, stand=tx_.get("stand")); st["taxi"] = np_; self.ctx.inc("air_taxi_line_replan")
                        self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}) hd {h0:.0f}: no room for the run on {tx_['label']} - new route {np_['desc']} to {np_['label']}"); return True
                elif TAXILONG_ON and a_ > taxisim.LEAD + 20.0: why_ = "no room for the run on its line"
                lined_ = True
            elif a_ > taxisim.LEAD + 20.0:
                if TAXILONG_ON and not tx_.get("rw_back") and abs(wrap(h0 - shd)) <= TAXI_BACK_DEG:   # s8t429 TAXILONG (2)
                    tx_["rw_back"] = True; tx_["legs"] = legs = legs[:li] + [("back", a_ + 12.0)] + legs[li:]; tx_["b0"] = (x, z, h0, li); tx_["pt"] = now; self.ctx.inc("air_taxi_line_back")
                    self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}) hd {h0:.0f}: {a_:.0f} m along {tx_['label']}, {off_:+.1f} m off it, not lined up - backs up {a_ + 12.0:.0f} m")
                elif TAXILONG_ON and tx_.get("replans", 0) < TAXI_REPLAN_N:   # (3)
                    self.taxi_bad(tpl, *(tx_.get("stand") or (x, z)), tx_["line"], mark=now); np_ = self.taxi_plan(W, tpl, x, z, h0, tx_["need"], tx_["half"])
                    if np_ is None: why_ = "passed its line not lined up, no other route"
                    else:
                        np_.update(t0=tx_["t0"], half=tx_["half"], li=0, k=0, replans=tx_.get("replans", 0) + 1, go=True, stand=tx_.get("stand")); st["taxi"] = np_; self.ctx.inc("air_taxi_line_replan")
                        self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}) hd {h0:.0f}: passed {tx_['label']} not lined up - new route {np_['desc']} to {np_['label']}"); return True
                else: why_ = "passed its line not lined up"
        # GUARD: the rest of the route against everything on the ground now
        if why_ is None and not lined_ and now - tx_.get("g_t", -1e9) >= TAXI_GUARD_S:
            tx_["g_t"] = now; rest_ = list(legs[li:])
            if rest_ and rest_[0][0] == "roll": rest_[0] = ("roll", rest_[0][1][tx_.get("k", 0):])
            if rest_ and rest_[0][0] == "back": b0 = tx_["b0"]; rest_[0] = ("back", max(0.0, rest_[0][1] - math.hypot(x - b0[0], z - b0[1])))
            g_ = taxisim.sim(x, z, h0, rest_, self.taxi_box(tpl), self.taxi_obstacles(W, moving=True, rng=120.0), None, limit=max(TAXI_GUARD_M, spd_ * 2.5 + 8.0), skip0=0.0, pad=0.5 * tx_.get("pad", taxisim.PAD) if taxisim.ROOM2 else taxisim.PAD)   # s8t436 TAXIROOM2 (5)
            if TAXIROOM_ON and not g_["ok"] and g_.get("hit") and legs[li][0] == "back" and tx_.get("rw_back") and li + 1 < len(legs) and legs[li + 1][0] == "line":   # s8t434 TAXIROOM (3)
                tx_["legs"] = legs = legs[:li] + legs[li + 1:]; tx_["rw_tight"] = True; tx_["b0"] = None; tx_["hold_t"] = None; tx_["pt"] = now; self.ctx.inc("air_taxi_back_stop")
                self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}) hd {h0:.0f}: {g_['hit']} behind it - stops backing up, takes the run from here"); return True
            if not g_["ok"] and g_.get("hit"):
                if tx_.get("hold_t") is None:
                    tx_["hold_t"] = now; tx_["hold_by"] = g_["hit"]; self.ctx.inc("air_taxi_guard")
                    self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}) hd {h0:.0f} spd {spd_:.1f}: guard - {g_['why']} {g_['len']:.0f} m ahead - brakes and holds")
                if tx_.get("replans", 0) < TAXI_REPLAN_N and spd_ < 1.0:
                    tx_["replans"] = tx_.get("replans", 0) + 1; t0_ = time.perf_counter(); np_ = self.taxi_plan(W, tpl, x, z, h0, tx_["need"], tx_["half"]); ms_ = (time.perf_counter() - t0_) * 1000.0
                    if np_ is not None:
                        np_.update(t0=tx_["t0"], half=tx_["half"], li=0, k=0, replans=tx_["replans"], **(dict(go=True, stand=tx_.get("stand")) if TAXIROOM_ON else {})); st["taxi"] = np_; self.ctx.inc("air_taxi_replan")   # s8t434 TAXIROOM (1)
                        self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}) hd {h0:.0f}: new route round {g_['hit']} - {np_['desc']} to {np_['label']} (plan {ms_:.0f} ms, {np_.get('pad', taxisim.PAD):.1f} m of room)"); return True
                    self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}): no route round {g_['hit']} (plan {ms_:.0f} ms) - holds")
            elif tx_.get("hold_t") is not None:
                self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}): {tx_.get('hold_by')} clear after {now - tx_['hold_t']:.0f} s - rolls on"); tx_["hold_t"] = None
        if why_ is not None:
            rn_ = self.__dict__.setdefault("taxi_given_up", {}); rn_[W["root"]] = rn_.get(W["root"], 0) + 1
            rs_ = TAXI_REFUSE_S if TAXIROOM_ON and tx_.get("stand") is not None and math.hypot(tx_["stand"][0] - x, tx_["stand"][1] - z) > 8.0 and rn_[W["root"]] <= TAXI_REFUSE_N else RUNWAY_REFUSE_S   # s8t434 TAXIROOM (4)
            st["taxi"] = None; st["phase"] = "failed"; self.crew.refused[W["root"]] = now + rs_ - 60.0; self.ctx.inc("air_taxi_fail")
            if "in the way" not in why_: self.taxi_bad(tpl, *(tx_.get("stand") or (x, z)), tx_["line"], mark=now)   # s8t429 TAXILONG (4)
            self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}): {why_} on the way to {tx_['label']} - getting out (plane refused {rs_:.0f} s)")
            self.ctx.send(f"fly {i} 0 0"); self.ctx.send(f"use {i}"); return True
        st["why"] = f"taxi to {tx_['label']} ({math.hypot(sx - x, sz - z):.0f} m)"
        lg = legs[li]
        if tx_.get("hold_t") is not None: self.fly(i, st, TAXI_MODE, (x, y, z), TAXI_SPD, 6.0, 4.0, 0.0, now=now); what_ = f"holds for {tx_.get('hold_by')}"
        elif lg[0] == "back":
            b0 = tx_["b0"]; bx_, bz_ = b0[0] - math.sin(math.radians(b0[2])) * lg[1], b0[1] - math.cos(math.radians(b0[2])) * lg[1]
            self.fly(i, st, TAXI_MODE, (bx_, y, bz_), -TAXI_BACK_SPD, 1.0, 0.0, 0.0, now=now); what_ = f"backs up to ({bx_:.0f},{bz_:.0f})"
        elif lg[0] == "roll":
            tp_ = lg[1][tx_.get("k", 0)]; self.fly(i, st, TAXI_MODE, (tp_[0], y, tp_[1]), TAXI_SPD, 6.0, 2.0, 0.0, now=now); what_ = f"rolls to ({tp_[0]:.0f},{tp_[1]:.0f})"
        else:
            ux, uz = math.sin(math.radians(shd)), math.cos(math.radians(shd)); a_ = (x - sx) * ux + (z - sz) * uz; c_ = max(a_, -taxisim.APPROACH) + taxisim.CARROT
            self.fly(i, st, TAXI_MODE, (sx + ux * c_, y, sz + uz * c_), TAXI_LINE_SPD, 6.0, 2.0, 0.0, now=now); what_ = f"turns onto the line ({a_:+.0f} m along)"
        if now - tx_.get("log_t", -1e9) > 5.0:
            tx_["log_t"] = now; self.ctx.log(f"AIRTAXI bot{i} {W['name']} at ({x:.0f},{z:.0f}) hd {h0:.0f} spd {spd_:.1f}: leg {li + 1}/{len(legs)} {what_}, line start {math.hypot(sx - x, sz - z):.0f} m")
        return True
    def deck_blocker(self, W, cv_, lz, cx_, ptpl=None, crewed_only=False):
        """v59z29: the nearest other plane parked / rolling on the same ship ahead of W (local z > W's + 3 m) within DECK_CLEAR_LX of the
        deck centre line, else None. v59z232 (rule at DECK_BLOCK): ptpl given (a ship with veh_obst data) -> also a plane whose airframe box
        reaches into the lane's wing corridor (ptpl's wings + DECK_TRACK_M; the new lanes run further out - an SBD on lane -6.0 would pass a
        Corsair standing at its spawner 13.2 m away, less than their 6.34 + 5.97 m of wing + DECK_TRACK_M); crewed_only -> empty planes left out
        (the lane already clears them)"""
        best = None; wl_, wr_ = self.wing_ext(ptpl) if ptpl else (0.0, 0.0)
        for lz2, o in self.deck_planes(W, cv_, lz):
            if crewed_only and self.deck_empty(o): continue   # s8t364 deck_empty (rule at DECK_SEAT)
            lx2 = self.nv.to_local(cv_, o["x"], o["y"], o["z"])[0]; inl_ = abs(lx2 - cx_) < DECK_CLEAR_LX
            if not inl_ and ptpl:
                pb_ = self.plane_box(o, cv_); inl_ = pb_ is not None and pb_[1] > cx_ + wl_ - DECK_TRACK_M and pb_[0] < cx_ + wr_ + DECK_TRACK_M
            if inl_ and (best is None or lz2 < best[0]): best = (lz2, o)
        return best[1] if best else None
    def deck_planes(self, W, cv_, lz):
        """v59z29 / v59z232: the other planes on ship cv_ ahead of W (local z > W's + 3 m) -> [(local z, row)]"""
        out = []
        for o in self.crew.veh.v.values():
            if o is W or o["root"] == W["root"] or o.get("vtype") not in PLANE_TYPES or not self.crew.veh.alive(o) or o.get("y") is None: continue
            if abs(o["x"] - cv_["x"]) > 200 or abs(o["z"] - cv_["z"]) > 200: continue
            if self.nv.craft_ship(o) is not cv_: continue
            lz2 = self.nv.to_local(cv_, o["x"], o["y"], o["z"])[2]
            if lz2 > lz + 3.0: out.append((lz2, o))
        return out
    @staticmethod
    def plane_empty(o):
        """v59z232: nobody aboard (crew lists hold None for free seats)"""
        return not [c_ for c_ in (o.get("crew") or []) if c_ is not None] and not o.get("pcrew")
    def deck_empty(self, o):
        """s8t364 (rule at DECK_SEAT): plane_empty, and no own bot in its driver seat by his B row and no live air sortie on it (switch off = plane_empty)"""
        if not self.plane_empty(o): return False
        r_ = o.get("root")
        if not DECK_SEAT or r_ is None: return True
        if any(s_ and s_.get("root") == r_ and s_.get("phase") != "failed" for s_ in self.st.values()): self.ctx.inc("air_deck_seat_live"); return False
        if any(bj and bj.get("veh") == r_ for bj in self.ctx.bots.values()): self.ctx.inc("air_deck_seat_brow"); return False
        return True
    def deck_pilot_tick(self, now):
        """s8t364 (rules at DECK_PILOT): a pilot-less plane on a ship deck with a seated bot gunner -> that gunner takes the pilot seat by its key"""
        if not DECK_PILOT or now - self.__dict__.get("_dpt", -1e9) < 0.5: return
        self._dpt = now; mem = self.__dict__.setdefault("_dpil", {}); seen = set()
        for W in list(self.crew.veh.v.values()):
            if W.get("vtype") not in PLANE_TYPES or W.get("x") is None or not self.crew.veh.alive(W): continue
            cr_ = W.get("crew") or []
            if not cr_ or "H" in cr_ or W.get("pcrew") or (W.get("speed") or 0.0) > 1.0 or self.crew.driver_of(W) is not None or self.is_transport(W): continue
            S = self.nv.craft_ship(W)
            if S is None: continue
            gs_ = sorted(c for c in cr_ if isinstance(c, int) and c in self.ctx.bots and not person_row(c, self.ctx.bots.get(c))
                         and (self.ctx.bots.get(c) or {}).get("veh") not in (None, "0x00000000", "0", W["root"]) and self.crew.seat_role(c, self.ctx.bots[c], W) == "gunner")
            if not gs_: continue
            r_ = W["root"]; seen.add(r_); m_ = mem.get(r_)
            if m_ is None or m_["g"] not in gs_: m_ = mem[r_] = dict(t0=now, g=gs_[0], n=0, last=-1e9, claim_t=-1e9)
            cl_ = self.deck_claimed(W, None, now)
            if cl_ is not None: m_["claim_t"] = now; continue   # an own pilot walks to it: his plane
            bh_ = any(s2 and s2.get("blk_root") == r_ and s2.get("blk_t") is not None and now - s2.get("t0", -1e9) < 3.0 and now - s2["blk_t"] >= DECK_PILOT_WAIT_S
                      for s2 in self.st.values())   # another own pilot's take-off has queued behind it (the deck wait resets his t0 every tick)
            if not (bh_ or now - max(m_["t0"], m_["claim_t"]) >= DECK_SOLO_S): continue
            if m_["n"] >= DECK_PILOT_TRIES or now - m_["last"] < DECK_PILOT_EVERY_S: continue
            g = m_["g"]; m_["n"] += 1; m_["last"] = now
            self.ctx.send(f"seat {g} 1"); self.ctx.inc("air_deck_pilot_key")
            self.ctx.log(f"DECKPILOT bot{g} gunner of {W['name']} on {S.get('name')}: no pilot for {now - m_['t0']:.0f} s and no own pilot walking to it, "
                         f"{'an own plane queued behind it' if bh_ else 'alone %.0f s' % (now - max(m_['t0'], m_['claim_t']))} - takes the pilot seat by its key (try {m_['n']})")
        for r_ in [k_ for k_ in mem if k_ not in seen]:
            m_ = mem.pop(r_)
            if not m_["n"]: continue
            W = self.crew.veh.v.get(r_); ok_ = W is not None and self.crew.driver_of(W) == m_["g"]
            self.ctx.inc("air_deck_pilot_ok" if ok_ else "air_deck_pilot_gone")
            self.ctx.log(f"DECKPILOT bot{m_['g']} {(W or {}).get('name', 'plane')}: {'in the pilot seat' if ok_ else 'not in the pilot seat (gunner gone / plane gone / another pilot)'} after {m_['n']} key(s), {now - m_['t0']:.0f} s")
    def gun_seats(self, W):
        if FLOATPLANE_ON and self.crew.afloat_plane(W): return 0   # s8t504: nobody reaches them from the water (crew.want_board)
        return sum(1 for s_ in (self.crew.seats(W) or [])[1:] if s_.get("role") == "gunner")
    def gunner_wait(self, i, W, st, now):
        """-> True while the pilot waits for the rear gunner [D rule as the landing craft (USER s8t10/s8t11)]: go when every gunner seat is taken,
        or when nobody is walking to this plane (BOARD plan moving within BOAT_GRACE_S) and no free teammate stands on its ship for that long,
        or after GUNNER_MAX_S"""
        crew = [c for c in (W.get("crew") or []) if c != i]
        st.setdefault("gw_t0", now)
        if self.is_transport(W):   # v59z136: a transport waits for its paratroopers (every seat), TRANS_IDLE_S with nobody coming, TRANS_WAIT_S at most
            h_ = (W.get("y") or 0.0) - self.floor(W["x"], W["z"])
            # v59z190 (09:21 test FACT: 'air_trans_go_nobody 8' while 10-15 t2 men waited on the island 126-194 m away; a land walker never gets mv_t
            # (deck walks only), so it counted 6 s after its start): a walker with no mv_t counts while its plan is under TRANS_COMING_S old [D]
            coming = sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"]
                         and (now - max(p.get("t0", 0.0), p.get("mv_t", 0.0)) < 6.0 or (p.get("mv_t") is None and now - p.get("t0", 0.0) < TRANS_COMING_S)))
            if coming: st["gw_last"] = now
            waited = now - st["gw_t0"]; idle = now - st.get("gw_last", st["gw_t0"]); ns_ = len(self.crew.seats(W)) - 1
            go = (h_ > 20.0 and (W.get("speed") or 0.0) > 25.0 and "airborne") or (len(crew) + len(W.get("pcrew") or []) >= ns_ and "full") or (idle > TRANS_IDLE_S and "nobody coming") or (waited > TRANS_WAIT_S and f"{TRANS_WAIT_S:.0f} s limit")
            if go:
                self.ctx.inc("air_trans_go_" + go.split()[0])
                self.ctx.log(f"TRANSPORT bot{i} {W['name']} takeoff after {waited:.0f} s ({go}): {len(crew)} of {ns_} seats taken, crew {W.get('crew')}")
                return False
            if now - st.get("gw_log", -1e9) > 10.0: st["gw_log"] = now; self.ctx.log(f"TRANSPORT bot{i} {W['name']} waits for paratroopers: {len(crew)} of {ns_} seats, boarding {coming}, waited {waited:.0f} s")
            return True
        S = self.nv.craft_ship(W)   # review s8t372: before coming - the land-walker grace is for a plane on land only
        coming = sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"]
                     and (now - max(p.get("t0", 0.0), p.get("mv_t", 0.0)) < 6.0
                          or (PLANEGUN_WAIT and S is None and p.get("mv_t") is None and now - p.get("t0", 0.0) < GUN_COMING_S)))   # s8t372: a land walker to a gun seat (crew.gun_plane_seats) counts as coming GUN_COMING_S (as v59z190 for transports)
        free = self.nv.free_on_ship(S, st["team"], i) if S is not None else 0
        if free and not coming and GUN_FREE and now - st["gw_t0"] > GW_FREE_S: free = 0; self.ctx.inc("air_gunner_free_late")   # s8t364 (rule at GUN_FREE)
        if coming or free: st["gw_last"] = now
        waited = now - st["gw_t0"]; idle = now - st.get("gw_last", st["gw_t0"])
        bh_ = DECK_CLAIM and S is not None and any(j != i and s2 and s2.get("blk_root") == W["root"] and s2.get("blk_t") is not None and now - s2.get("t0", -1e9) < 3.0
                                                     for j, s2 in self.st.items())   # s8t348 (rule at DECK_CLAIM): another own pilot's take-off waits behind this plane
        go = len(crew) + len(W.get("pcrew") or []) >= self.gun_seats(W) and "gunner aboard" or (bh_ and "plane behind") or (idle > 6.0 and "nobody coming") or (waited > GUNNER_MAX_S and f"{GUNNER_MAX_S:.0f} s limit")
        if not go and AGGRO_ON and W.get("vtype") in TR_VT and (len(crew) >= 2 or idle > AGGRO_IDLE_S): go = "aggro go (" + ("a gunner aboard" if len(crew) >= 2 else "nobody coming") + ")"   # s8t415 AGGRO (d)
        if go:
            self.ctx.inc("air_gunner_" + go.split()[0])
            self.ctx.log(f"AIRTEST GUNNER bot{i} {W['name']} sortie {st['n']}: takeoff after {waited:.0f} s ({go}), crew {W.get('crew')}")
            return False
        return True
    def unarmed_tick(self, now):
        """s8t429: a fighter-type plane nobody aboard can fight with (EoD SR71: no pilot weapon, seat 2 = the off-map artillery radio; no passenger seat) is
        not worth a pilot: kept under a long refusal (FACT [V log 20261212-112636]: three bots flew it, spawn jobs and a pilot-kit walk included)"""
        if not NOSEAIM_ON or now - self.__dict__.get("_una_t", -1e9) < 10.0: return
        self._una_t = now; c = self.__dict__.setdefault("_una", {})
        for W in self.veh.v.values():
            if W.get("vtype") != "VTFighter": continue
            n = (W.get("name") or "").lower()
            if n not in c:
                ss = self.crew.seats(W) or []
                c[n] = bool(ss) and not self.has_guns(W) and not any(q.get("role") == "passenger" for q in ss) and not any((w.get("velocity") or 0.0) >= 200.0 for q in ss for w in (q.get("weapons") or [])) and not self.has_bombs(W)
                if c[n]: self.ctx.inc("air_unarmed_type"); self.ctx.log(f"AIR {W.get('name')}: no weapon for anybody aboard - bots leave it alone")
            if c[n] and not (W.get("crew") or W.get("pcrew")): self.crew.refused[W["root"]] = max(self.crew.refused.get(W["root"], -1e9), now + 120.0)
    def snap_shot(self, i, st, W, t, x, y, z, h, now):
        """s8t434 SNAPSHOT (rules at STRAFEAIM_ON) -> True while a bomber turns its guns on an enemy plane / helicopter just ahead"""
        sn = st.get("snap")
        if h < SNAP_H or (sn is not None and sn["end"] is not None and now - sn["end"] < SNAP_PAUSE_S) or not (self.has_guns(W) or self.fwd_weapon(W) is not None): return False
        r = self.rep.get(i) or {}; hd = r.get("hd"); hd = math.degrees(math.atan2(W.get("fx", 0.0), W.get("fz", 1.0))) if hd is None else hd; E = None
        if sn is not None and sn["end"] is None:
            E = self.veh.v.get(sn["root"])
            if E is None or not self.veh.alive(E) or now - sn["t"] > SNAP_S or math.dist((x, y, z), (E["x"], E["y"], E["z"])) > SNAP_M * 1.3 or abs(wrap(hd_of(E["x"] - x, E["z"] - z) - hd)) > 100.0:
                sn["end"] = now; self.ctx.log(f"AIRSNAP bot{i} {W['name']} on {sn['name']}: over after {now - sn['t']:.0f} s, fire frames {r.get('fire', 0) - sn['f0']}, its hp {sn['hp']} -> {E.get('hp') if E else 'gone'}"); return False
        else:
            for F_ in self.enemy_planes(i, t, x, y, z, now):
                if math.dist((x, y, z), (F_["x"], F_["y"], F_["z"])) > (SNAP_M2 if SNAPNEAR_ON else SNAP_M): break
                if abs(wrap(hd_of(F_["x"] - x, F_["z"] - z) - hd)) <= (SNAP_DEG2 if SNAPNEAR_ON else SNAP_DEG) and F_["y"] - self.gfloor(F_["x"], F_["z"]) > 15.0: E = F_; break
            if E is None: return False
            st["snap"] = dict(root=E["root"], name=E["name"], t=now, end=None, f0=r.get("fire", 0), hp=E.get("hp")); self.ctx.inc("air_snapshot"); self.ctx.log(f"AIRSNAP bot{i} {W['name']} turns its guns on {E['name']} {math.dist((x, y, z), (E['x'], E['y'], E['z'])):.0f} m ahead")
        st["why"] = f"guns on {E['name']}"; self.fly(i, st, 3, (E["x"], E["y"], E["z"]), FIGHT_SPD, self.bullet_v(W), FIRE_R, self.fight_gate(E), E["root"], now=now); return True
    def has_guns(self, W):
        return any(w.get("fire_slot") not in (None, 23) for w in self.pilot_wpns(W))   # s8t467 JUMPLIGHT: no tools
    def fight_gate(self, E):
        """s8t390 FIGHTKEEP (b) -> the DLL gun gate (m at the target) for enemy plane E: FIGHTKEEP_GATE by its class, GATE_DEG without the switch"""
        return FIGHTKEEP_GATE.get(E.get("vtype"), GATE_DEG) if FIGHTKEEP_ON else GATE_DEG
    def parked_enemy_plane(self, t, x, z, now):
        """s8t389 RUNWAYHIT -> the nearest enemy plane (of team t) standing on the ground (speed < 3 m/s, within 6 m of the ground, not on a ship),
        whose team is its own / its home field's (crew.plane_home_team), within RUNWAYHIT_R of (x, z), or None"""
        crew = self.crew; cpd = crew.cp_list() or {}; own = crew.cps.owner if getattr(crew, "cps", None) is not None else {}; best = None
        for W in self.veh.v.values():
            if W.get("vtype") not in PLANE_TYPES or W.get("x") is None or not self.veh.alive(W) or (W.get("speed") or 0.0) > 3.0: continue
            if W.get("y") is not None and W["y"] - self.ground_h(W["x"], W["z"]) > 6.0: continue   # s8t390: over the LAND (floor() is the sea level without terr: every cliff-top Spitfire looked 51 m up; ground_h = v59z232 vnav terrain)
            if self.nv.ok and self.nv.craft_ship(W) is not None: continue
            ot = self.veh.vteam(W)
            if ot not in (1, 2): ot = crew.own_team(W) or crew.plane_home_team(W, own, cpd)
            if ot in (None, 0, t): continue
            d = math.hypot(W["x"] - x, W["z"] - z)
            if d > RUNWAYHIT_R: continue
            if SALVO_ON:   # s8t391 SALVO (d): not a burning wreck; one fighter per parked plane first
                fr_ = self.veh.frac(W)
                if fr_ is not None and fr_ < self.crit(W): continue
                if any(str((s_.get("dive") or {}).get("name", "")).startswith("parked ") and (s_.get("dive") or {}).get("root") == W["root"] for s_ in self.st.values() if s_ is not None): d += SALVO_CLAIM_M
            if best is None or d < best[0]: best = (d, W)
        return best[1] if best else None
    def repairer_target(self, t, x, z, now):
        """s8t380 OBJPRESS -> strafe target (name, key, 'soldier', (x, y, z)) of the enemy soldier the team knows within OP_REP_M of an enemy objective
        target (its repairers / guards), nearest to the plane, or None"""
        om_ = getattr(self.ctx, "objmode", None)
        if om_ is None: return None
        tg_ = [(q[1][0], q[1][2]) for q in om_.enemy_targets(t)]
        best = None
        for ex, ez, kind, key, at in self.crew.known_enemies(t, now, STRAFE_AGE_S):
            if kind != "soldier" or not any(math.hypot(ex - gx, ez - gz) <= OP_REP_M for gx, gz in tg_): continue
            o_ = self.ctx.bots.get(key) if isinstance(key, int) else None
            if o_ is not None and (o_.get("veh") not in (None, "0x00000000", "0")): continue
            d = math.hypot(ex - x, ez - z)
            if best is None or d < best[0]: best = (d, (f"soldier {key} at the target", key, "soldier", (ex, self.cp_ground(ex, ez) + 1.0, ez)))
        return best[1] if best else None
    def strafe_start(self, i, b, W, st, t, x, z, now, tg=None):
        """v59z109: start a gun run on the nearest strafe target -> True (phase 'strafe'); s8t380: tg = a given target (OBJPRESS repairers)"""
        if self.test or not self.has_guns(W): return False
        ws = (self.crew.seats(W) or [{}])[0].get("weapons") or []; mag = (ws[0].get("mag") if ws else None) or 0; ga = b.get("gammo")
        if ga is not None and ga >= 0 and mag and ga < STRAFE_AMMO_FRAC * mag: self.ctx.inc("air_strafe_noammo"); return False
        if tg is None:
            if now < st.get("sfit_t", 0.0): return False   # s8t498 STRAFEFIT: nobody fitted just now
            tg = self.strafe_target(t, x, z, now, W, self.rep.get(i))
            if tg is None: st["sfit_t"] = now + 0.6
        elif STRAFEROOM_ON and math.hypot(tg[3][0] - x, tg[3][2] - z) < STRAFE_GIVEN_MIN_M: self.ctx.inc("air_strafe_given_close"); return False   # s8t407 STRAFEROOM
        if tg is None: return False
        lp_ = None
        if STRAFELOS_ON:   # s8t415 STRAFELOS: a run whose gun line clears the ground, else no strafe on it
            try: lp_ = self.strafe_los_plan(tg[3], x, z)
            except Exception as e_: lp_ = ("clear", 0.0, 0.0, None); self.ctx.inc("air_strafe_los_exc"); (self.ctx.stats.get("air_strafe_los_exc", 0) <= 3) and self.ctx.log(f"AIRSTRAFELOS failed {e_!r}")
            if lp_ is None:
                self.__dict__.setdefault("_strafe_bad", {})[tg[1]] = now; self.ctx.inc("air_strafe_los_none")
                self.ctx.log(f"AIRSTRAFELOS bot{i} {W['name']}: no run reaches {tg[0]} at ({tg[3][0]:.0f},{tg[3][1]:.0f},{tg[3][2]:.0f}) over the ground (24 bearings, up to {STRAFE_LOS_MAX_DEG:.0f} deg) - not strafed for {STRAFE_BAD_S:.0f} s")
                return False
        if STRAFECLAIM_ON:   # s8t415 STRAFECLAIM (a): one plane per target
            if self.strafe_claimed(tg[1], i, now): self.ctx.inc("air_strafe_claimed"); return False
            self.__dict__.setdefault("_strafe_claim", {})[tg[1]] = (i, now)
        name, key, kind, pt = tg; T = self.veh.v.get(key) if kind == "vehicle" else None
        st["strafe"] = dict(name=name, key=key, kind=kind, pt=pt, t0=now, hp0=(T or {}).get("hp"), known=True, h_start=(b.get("y") or 0.0) - pt[1]); st["phase"] = "strafe"; st["minh"] = None
        if lp_ is not None and lp_[0] == "turn": self.strafe_los_set(i, W, st["strafe"], lp_, pt, now)
        self.ctx.inc("air_strafe_start"); self.ctx.log(f"AIRSTRAFE bot{i} {W['name']} -> {name} at ({pt[0]:.0f},{pt[1]:.0f},{pt[2]:.0f}), {math.hypot(pt[0] - x, pt[2] - z):.0f} m")
        return True
    def strafe_los_clear(self, pt, b, dg, app):
        """s8t415 STRAFELOS -> True when the line up from the target pt along bearing b (rad, from the target) at dg deg to height app clears the floor"""
        tn_ = math.tan(math.radians(dg)); D_ = app / max(0.05, tn_); sb, cb = math.sin(b), math.cos(b); d_ = 10.0
        bl_ = getattr(self, "bld", None) if BLDH_ON else None; bl_ = bl_ if (bl_ is not None and bl_.rows) else None
        while d_ <= D_:
            px_, pz_ = pt[0] + sb * d_, pt[2] + cb * d_; ly_ = pt[1] + 1.0 + d_ * tn_
            if self.gfloor(px_, pz_) + STRAFE_LOS_CLR_M > ly_: return False   # s8t417: the ground (was the water level)
            if bl_ is not None:   # s8t417 BLDHEIGHTS (b): a building in the gun line
                bt_ = bl_.top_at(px_, pz_, 1.0, trees=False)   # s8t419: foliage does not stop the guns [U]
                if bt_ is not None and bt_ + STRAFE_LOS_CLR_M > ly_: return False
            d_ += STRAFE_LOS_STEP_M
        return True
    def strafe_los_plan(self, pt, x, z):
        """s8t415 STRAFELOS -> ('clear', b, deg, None) when the run from the plane's side clears the ground, ('turn', b, deg, (ex, ez, h)) for the
        cheapest clear run (24 bearings x slopes to STRAFE_LOS_MAX_DEG, the start point inside the map box), or None when no run clears it"""
        b0 = math.atan2(x - pt[0], z - pt[2]); brk, deg0, app0 = self.strafe_prof(pt, b0)
        if self.strafe_los_clear(pt, b0, deg0, app0): return ("clear", b0, deg0, None)
        bx_ = getattr(self, "box", None); m_ = (min(AIR_EDGE_M + 30.0, 0.3 * min(bx_[2] - bx_[0], bx_[3] - bx_[1])) if bx_ else 0.0); best = None
        for k in range(24):
            b = b0 + math.radians(15.0 * k); df = 15.0 * min(k, 24 - k)
            if best is not None and df >= best[0]: continue
            brk_b, dg, app_b = self.strafe_prof(pt, b)   # s8t417: the run's own break-off (buildings / ground beyond the target on this bearing)
            while dg <= max(STRAFE_LOS_MAX_DEG, deg0) + 0.01:
                c_ = df + 2.0 * max(0.0, dg - deg0)
                if best is not None and c_ >= best[0]: break
                app = max(app_b, brk_b + STRAFE_RUN_M * math.tan(math.radians(dg)))
                if self.strafe_los_clear(pt, b, dg, app):
                    D_ = app / math.tan(math.radians(dg)) + 200.0; ex, ez = pt[0] + math.sin(b) * D_, pt[2] + math.cos(b) * D_
                    if not bx_ or self.inb(ex, ez, m_): best = (c_, b, dg, (ex, ez, pt[1] + app))
                    break
                dg += 4.0
        return None if best is None else ("turn", best[1], best[2], best[3])
    def strafe_los_set(self, i, W, sf, lp_, pt, now):
        """s8t415 STRAFELOS: fly the clear run - a leg to its start point, then the DLL run at its slope"""
        sf["los_leg"] = lp_[3]; sf["los_deg"] = lp_[2]; sf["los_b"] = lp_[1]; sf["los_t"] = now; sf["los_in"] = False; self.ctx.inc("air_strafe_los_turn")
        self.ctx.log(f"AIRSTRAFELOS bot{i} {W['name']} on {sf['name']}: the ground blocks the run from its side - attacks from bearing {math.degrees(lp_[1]) % 360.0:.0f} at {lp_[2]:.0f} deg (start ({lp_[3][0]:.0f},{lp_[3][1]:.0f},{lp_[3][2]:.0f}))")
    def strafe_geo(self, sf, pt, b=None):
        """s8t415 STRAFELOS: strafe_prof with the clear run's steeper slope -> (break-off height, slope deg, approach height); s8t417: b = the run's bearing from the target"""
        brk_, deg_, app_ = self.strafe_prof(pt, b); d2 = sf.get("los_deg") if STRAFELOS_ON else None
        if d2 and d2 > deg_: deg_ = d2; app_ = max(app_, brk_ + STRAFE_RUN_M * math.tan(math.radians(d2)))
        return brk_, deg_, app_
    def strafe_claimed(self, key, i, now):
        """s8t415 STRAFECLAIM (a) -> True when another plane (not bot i) claimed strafe target key within STRAFE_CLAIM_S and is still on that run"""
        c_ = (self.__dict__.get("_strafe_claim") or {}).get(key)
        if c_ is None or c_[0] == i or now - c_[1] >= STRAFE_CLAIM_S: return False
        s_ = (self.st.get(c_[0]) or {}) if hasattr(self, "st") else {}
        return not s_ or (s_.get("phase") == "strafe" and (s_.get("strafe") or {}).get("key") == key)
    def strafe_prof(self, pt, b=None):
        """v59z130 (USER 2026-11-18: 'Make sure planes are still strafing - I haven't noticed it since one of our Forgotten Hope changes ... If
        they're doing it, make them more accurate'). FACTS [V logs]: AIRTEST STRAFE fire frames > 0 in 11 of 13 runs on 2026-11-16 00:56 / 02:12
        (lowest 5-9 m, run-in 240-275 m), 0 of 19 runs since 2026-11-16 21:54 (FH 7, Hellendoorn 12: lowest 32-79 m, run-in 115-320 m) - from
        v59z116, which raised the break-off over trees to TREE_H_M + STRAFE_TREE_UP_M (40 m) and the approach to break + 40 m on the same
        12 deg slope: the run then ends ~190 m short of the target (40 m / tan 12) instead of 85 m, and lasts 40 m of height instead of 52,
        too short and too far for the DLL's gun gate (nose within 5 m at the target - 1.5 deg at 190 m). NOW [D]: break-off height as v59z116;
        the slope steepens so the break-off comes STRAFE_BREAK_D (85 m, the human gun kills' median range [V replay 2vbg7sjgfc]) from the
        target, and the approach rises so the run keeps STRAFE_RUN_M of ground (the pre-v59z116 run that fired). No trees: 12 deg, 70 m,
        18 m - unchanged. -> (break-off height, slope deg, approach height)"""
        brk_ = STRAFE_BREAK_H   # v59z116: trees round the target -> break off above them ([V] 3 PZL P.11 died in the run 9-22 m above the ground; break-off was 18 m)
        bt0_ = getattr(self, "bld", None) if (BLDH_ON and BLDTREES_ON) else None
        if self.tall is not None and not (bt0_ is not None and bt0_.ntrees) and self.tall.near(pt[0], pt[2], STRAFE_TREE_M): brk_ = max(brk_, TREE_H_M + STRAFE_TREE_UP_M); self.ctx.inc("air_strafe_trees")   # s8t419: not with real tree heights (BLDTREES)
        bl_ = getattr(self, "bld", None) if BLDH_ON else None; bl_ = bl_ if (bl_ is not None and bl_.rows) else None
        if STRAFECLAIM_ON or bl_ is not None:   # s8t415 STRAFECLAIM (b): rising ground round the target (river banks, hills) - the break-off clears it; s8t417 BLDHEIGHTS (a): + buildings, beyond the target on the run
            ck_ = (round(pt[0] / 5.0), round(pt[2] / 5.0), round(pt[1]), None if b is None else int(round(math.degrees(b) / 30.0)) % 12)
            tc_ = self.__dict__.setdefault("_strafe_terr", {})
            if ck_ not in tc_:
                try:
                    an_ = [30.0 * k for k in range(12)] if b is None else [math.degrees(b) + 180.0 + a_ for a_ in (-60.0, -30.0, 0.0, 30.0, 60.0)]
                    ut_ = (max(self.gfloor(pt[0] + math.sin(math.radians(a_)) * rr, pt[2] + math.cos(math.radians(a_)) * rr) for rr in (40.0, 80.0, 120.0, STRAFE_TERR_R) for a_ in an_) - pt[1]) if STRAFECLAIM_ON else None
                    bt_ = bl_.top_sector(pt[0], pt[2], BLDH_STRAFE_R, None if b is None else b + math.pi, BLDH_SECTOR_DEG) if bl_ is not None else None
                    tc_[ck_] = (ut_, (bt_[0] - pt[1]) if bt_ is not None else None)
                except Exception: tc_[ck_] = (None, None); self.ctx.inc("air_strafe_terr_exc")
                if len(tc_) > 400: tc_.clear()
            ut_, ub_ = tc_.get(ck_) or (None, None)
            if ut_ is not None and ut_ + STRAFE_TERR_UP_M > brk_: brk_ = ut_ + STRAFE_TERR_UP_M; self.ctx.inc("air_strafe_terrain")
            if ub_ is not None and ub_ + STRAFE_TERR_UP_M > brk_: brk_ = ub_ + STRAFE_TERR_UP_M; self.ctx.inc("air_strafe_bld")
        if STRAFECORR_ON and bl_ is not None and b is not None:   # s8t465 STRAFECORR: the run-in line, where the pull-out bottoms out
            cr_ = self.strafe_corr(bl_, pt, b)
            if cr_ is not None and cr_[0] + STRAFE_TERR_UP_M > brk_:
                brk_ = cr_[0] + STRAFE_TERR_UP_M; self.ctx.inc("air_strafe_corr")
                n_ = self.__dict__.get("_strafe_corr_n", 0)
                if n_ < 12: self.__dict__["_strafe_corr_n"] = n_ + 1; self.ctx.log(f"AIRSTRAFECORR target ({pt[0]:.0f},{pt[1]:.0f},{pt[2]:.0f}) from bearing {math.degrees(b) % 360.0:.0f}: {cr_[1]} stands {cr_[0]:.0f} m over the target {cr_[2]:.0f} m out on the run-in - break-off {brk_:.0f} m")
        deg_ = max(STRAFE_DEG, math.degrees(math.atan2(brk_, STRAFE_BREAK_D)))
        app_ = max(STRAFE_APP_H, brk_ + STRAFE_RUN_M * math.tan(math.radians(deg_)))
        return brk_, deg_, app_
    def strafe_corr(self, bl_, pt, b):
        """s8t465 STRAFECORR -> (top over the target's height, template, distance out) of the highest tree / building within STRAFE_CORR_HALF_M of
        the run-in line from target pt on bearing b (rad, sin = x; toward the plane) out to STRAFE_CORR_M, or None (cached per 5 m cell / 5 deg)"""
        ck_ = (round(pt[0] / 5.0), round(pt[2] / 5.0), round(pt[1]), int(round(math.degrees(b) / 5.0)) % 72)
        cc_ = self.__dict__.setdefault("_strafe_corr", {})
        if ck_ in cc_: return cc_[ck_]
        best = None
        try:
            sx, sz = math.sin(b), math.cos(b); d = 0.0
            while d <= STRAFE_CORR_M:
                tp_ = bl_.top_near(pt[0] + sx * d, pt[2] + sz * d, STRAFE_CORR_HALF_M)
                if tp_ is not None and (best is None or tp_[0] - pt[1] > best[0]): best = (tp_[0] - pt[1], tp_[1], d)
                d += STRAFE_CORR_STEP_M
        except Exception: best = None; self.ctx.inc("air_strafe_corr_exc")
        if len(cc_) > 600: cc_.clear()
        cc_[ck_] = best
        return best
    def strafe_target(self, t, x, z, now, W=None, rep=None):
        """-> (name, key, 'soldier' / 'vehicle', (x, y, z)) or None: the nearest enemy soldier / unarmoured land vehicle the team knows"""
        own = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if bj.get("x") is not None and self.crew.team(j) == t]
        best = None; fw_ = self.fwd_weapon(W) if STRAFEAIM_ON else None   # s8t434 FWDWPN: rockets / cannons go for armour too
        fit_ = [] if (_sfit is not None and _sfit.FIT_ON and rep is not None and rep.get("vx") is not None) else None   # s8t498 STRAFEFIT (rules in strafefit.py)
        for ex, ez, kind, key, at in self.crew.known_enemies(t, now, STRAFE_AGE_S):
            d = math.hypot(ex - x, ez - z)
            if d < STRAFE_MIN_M: self.ctx.inc("air_strafe_too_close"); continue   # no room for a run-in (sim: a target under the plane = break-off at once, 0 fire frames)
            if d > STRAFE_PICK_M or (fit_ is None and best is not None and d >= best[0]): continue
            if kind == "vehicle":
                v = self.veh.v.get(key) or {}
                if at and fw_ is not None and v.get("vtype") in HUNT_TYPES and self.crew.weapon_vs(fw_, dict(mat=v.get("material"))) > 0: at = False; self.ctx.inc("air_strafe_armour")
                if at or v.get("vtype") in PLANE_TYPES or (self.nv.ok and self.nv.is_ship(v)) or not self.veh.alive(v): continue
            if any(math.hypot(ex - px, ez - pz) < STRAFE_FRIEND_M for px, pz in own): self.ctx.inc("air_strafe_friend_skip"); continue
            if STRAFECLAIM_ON and self.strafe_claimed(key, None, now): self.ctx.inc("air_strafe_claimed"); continue   # s8t415 STRAFECLAIM (a)
            if STRAFELOS_ON and now - (self.__dict__.get("_strafe_bad") or {}).get(key, -1e9) < STRAFE_BAD_S: self.ctx.inc("air_strafe_los_bad"); continue   # s8t415 STRAFELOS
            pt = self.strafe_xyz(t, key, kind)
            if pt is None or pt[1] < self.floor(ex, ez) - 0.5: continue   # swimmers / unknown height
            best = (d, ((self.veh.v.get(key) or {}).get("name") if kind == "vehicle" else f"soldier {key}"), key, kind, pt)
            if fit_ is not None: fit_.append(best)
        if fit_:
            try:
                kf_ = self.tlearn.kf(((W or {}).get("name") or "").lower(), math.hypot(rep["vx"], rep["vz"]), _sfit.FIT_BANK) if self.tlearn is not None else 1.0
                k_, n_ = _sfit.pick(fit_, rep, self.bnd, kf_)
                if k_ is None: self.ctx.inc("air_strafefit_none"); return None
                if fit_[k_][0] > min(q[0] for q in fit_): self.ctx.inc("air_strafefit_other")
                return fit_[k_][1:]
            except Exception as e_: best = min(fit_, key=lambda q: q[0]); self.ctx.inc("air_strafefit_exc"); (self.ctx.stats.get("air_strafefit_exc", 0) <= 3) and self.ctx.log(f"STRAFEFIT failed {e_!r}")
        return best[1:] if best else None
    def strafe_xyz(self, t, key, kind):
        if kind == "vehicle":
            v = self.veh.v.get(key)
            return (v["x"], v["y"] + 1.0, v["z"]) if v and v.get("y") is not None else None
        pc = self.crew.perc; m = (pc.mem.get(t) or {}).get(key); o = pc._obj(key)
        if o is not None and o.get("y") is not None: return (o["x"], o["y"] + 1.0, o["z"])
        return (m[0], m[1] + 1.0, m[2]) if m else None
    def strafe_point(self, sf, t, now):
        """the run's aim point: the target's place while the team still knows it (STRAFE_AGE_S), else the last one"""
        pc = self.crew.perc; known = False
        if sf["kind"] == "vehicle":
            k = (self.veh.known.get(t) or {}).get(sf["key"]); known = bool(k and now - k[0] <= STRAFE_AGE_S and self.veh.v.get(sf["key"]))
        else:
            m = (pc.mem.get(t) or {}).get(sf["key"]); known = bool(m and now - m[3] <= STRAFE_AGE_S)
        sf["known"] = known
        if known:
            p = self.strafe_xyz(t, sf["key"], sf["kind"])
            if p is not None: sf["pt"] = p
        return sf["pt"]
    def has_bombs(self, W):
        if self.fwd_weapon(W) is not None: return False   # s8t434 FWDWPN: one weapon per fire slot - rockets / a cannon, no bombs
        return any(w.get("fire_slot") == 23 for w in self.pilot_wpns(W))   # s8t467 JUMPLIGHT: a supply-crate drop is no bomb
    def bomb_target(self, t, x, z, now, salt=None):
        """-> (name, (x, y, z), root or None, height offset, hp): the nearest of the known enemy ships (a carrier counts CARRIER_BONUS_M nearer) and
        (v59z17 USER s8t46) the enemy LAND vehicles the team knows (tanks, APCs, guns, AA ...; crewed or a recent report), else an enemy-held
        control point"""
        kl_ = getattr(self.crew, "killers", None)   # s8t498 TOPKILLER: before a request - that one stands nearly always on a contested map
        if kl_ is not None and not self.test and salt is not None:
            v_ = kl_.bomb(salt, t, now)
            if v_ is not None: return v_["name"], (v_["x"], v_["y"] + 1.0, v_["z"]), v_["root"], 1.0, v_.get("hp")
        rq = (self.ctx.__dict__.get("air_req") or {}).get(t)   # v59z42: air support requested by a squad / the player (cmdsupport)
        if rq and now - rq[2] < 60.0 and not self.test:
            self.ctx.inc("air_req_target"); return f"request {rq[3]}", (rq[0], (self.area_y(rq[0], rq[1]) if BOMBAIM_ON else self.cp_ground(rq[0], rq[1]) + 1.0), rq[1]), None, 1.0, None
        om_ = getattr(self.ctx, "objmode", None)   # s8t371 OBJECTIVE MAPS (brainlib/objmode.py): a live enemy target first (radar / factory / carrier)
        if om_ is not None and not self.test:
            try: ot_ = om_.bomb_pick(t, x, z, salt or 0)
            except Exception as e_: ot_ = None; self.ctx.inc("air_objmode_exc"); (self.ctx.stats.get("air_objmode_exc", 0) <= 3) and self.ctx.log(f"AIR objective pick failed {e_!r}")
            if ot_ is not None: self.ctx.inc("air_objmode_target"); return ot_
        foes = self.nv.known_enemy_ships(t, now) if self.nv.ok else []
        if self.test: foes = foes or self.nv.team_ships(t, now, True)   # [D] air test: every enemy ship is a target (repetitions)
        cands = []
        for S in foes:
            dy = 8.0 if self.nv.role(S) != "carrier" else 15.0   # [D] deck height over the root (carrier depots at local y 15 [V naval.json])
            cands.append((math.hypot(S["x"] - x, S["z"] - z) - (CARRIER_BONUS_M if self.nv.role(S) == "carrier" else 0.0), (S["name"], (S["x"], S["y"] + dy, S["z"]), S["root"], dy, S.get("hp"))))
        kn = self.veh.known_for(t, now) if hasattr(self.veh, "known_for") else []
        for v in kn:
            vt = v.get("vtype")
            if vt in PLANE_VT or vt in ("VTLcvp", "VTCarrier", "VTDestroyer", "VTBattleship", "VTSubmarine") or not self.veh.alive(v): continue
            if self.crew.own_team(v) in (None, 0, t): continue
            cands.append((math.hypot(v["x"] - x, v["z"] - z), (v["name"], (v["x"], v["y"] + 1.0, v["z"]), v["root"], 1.0, v.get("hp"))))
        if cands: return min(cands, key=lambda c: c[0])[1]
        cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}
        cps = [(n, c) for n, c in cpd.items() if own.get(n) not in (t,)]
        if cps:
            n, c = min(cps, key=lambda nc: math.hypot(nc[1][0] - x, nc[1][1] - z))
            th = self.cp_ground(c[0], c[1])   # [D] the lowest brain soldier height near the point, else the water / floor
            return f"CP {n}", (c[0], (self.area_y(c[0], c[1]) if BOMBAIM_ON else th + 1.0), c[1]), None, 1.0, None
        return None
    # ------------------------------------------------------------------ v59z58b paratrooper ops
    def _bail(self, i, b, W, st, h, x, z, why, now):
        st["phase"] = "bail"; st["why"] = why
        self.ctx.send(f"fly {i} 0 0"); self.ctx.send(f"use {i}"); self.ctx.inc("air_bail")
        self.para[i] = dict(t0=now, sol=b.get("sol"), opened=None, tries=0, y=None, vy=0.0, tl=now, use_t=now, h0=h, root=W["root"], tpl=st["tpl"], n=st["n"], op=st.get("para"))
        self.ctx.log(f"AIRTEST BAIL bot{i} {W['name']} sortie {st['n']}: {why} at h {h:.0f} m ({x:.0f},{z:.0f})")
        return True
    def aa_low(self, t, now):
        """v59z102 -> True while team t's planes fly the low profile (one of them was hit in the air within AA_LOW_S)"""
        return now - self.__dict__.setdefault("aa_t", {}).get(t, -1e9) < AA_LOW_S
    def fight_data(self):
        F = self.__dict__.get("_fprof")
        if F is None:
            try: F = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fight_profiles.json")))
            except (OSError, ValueError): F = {}
            F = self._fprof = {"attack": F.get("attack") or {}, "evade": F.get("evade") or {}, "min_n": F.get("min_n", 5)}
        return F
    def fight_attack(self, tpl):
        """s8t373 FIGHTPROF -> the attack profile of this fighter type (>= FP_MIN hits) else of all fighters, or None"""
        A = self.fight_data()["attack"]; q = A.get((tpl or "").lower())
        if not q or (q.get("hits") or 0) < FP_MIN: q = A.get("_fighters")
        return q if q and (q.get("hits") or 0) >= FP_MIN else None
    def fight_pursue(self, i, st, E, x, y, z, t, now):
        """s8t373 FIGHTPROF (rule at FIGHTPROF_ON): the chase of enemy plane E with the type's human attack profile -> True (flown) or None (no profile)"""
        q = self.fight_attack(st.get("tpl")) if FIGHTPROF_ON else None
        if q is None: return None
        def g(k, dflt): v_ = q.get(k); return dflt if v_ is None else v_   # review s8t373: a real 0.0 is kept
        los = (E["x"] - x, E["y"] - y, E["z"] - z); d = math.sqrt(sum(c * c for c in los)) or 1.0
        if E.get("vx") is not None:   # review s8t373: the target's speed ALONG the line of sight (a crossing / head-on target adds no closing speed)
            ts_ = ((E.get("vx") or 0.0) * los[0] + (E.get("vy") or 0.0) * los[1] + (E.get("vz") or 0.0) * los[2]) / d
            # s8t374 (FACT [V bf42brain.log 21:27:43]: 'pursue Spitfire 498 m at 45 m/s' - a head-on target gave a negative closing speed, the chase
            # crawled at the stall floor): never less than FP_TS_MIN of the target's own speed [D]
            ts_ = max(ts_, FP_TS_MIN * (E.get("speed") or 0.0))
        else: ts_ = E.get("speed") or 0.0
        fr_ = min(450.0, max(150.0, g("fire_r", FIRE_R))); clos_ = g("clos", 20.0)
        if d > FP_FAR_M: spd = FP_FULL_SPD
        elif d > fr_: spd = ts_ + clos_ + FP_CLOSE_ADD   # closing in: faster than while shooting
        elif d > FP_NEAR_M: spd = ts_ + clos_   # in gun range: the closing speed of the bursts that hit
        else: spd = ts_ + min(clos_, g("clos_lo", 5.0))   # very close: no overshoot (a target slower than FP_MIN_SPD is still flown at FP_MIN_SPD - no stall; avoid() handles the ram)
        spd = min(FP_FULL_SPD, max(FP_MIN_SPD, spd))
        fv_ = E.get("vtype") == "VTFighter"; dy_ = q.get("dy_fighter" if fv_ else "dy_bomber")
        if dy_ is not None and abs(dy_) >= 15.0 and d > FP_SETUP_M:   # the learned approach height first
            pr_ = self.prof(t, now); ey_ = E["y"] + dy_
            st["why"] = f"set up {dy_:+.0f} m on {E['name']} {d:.0f} m"; self.ctx.inc("air_fight_setup")
            self.fly(i, st, 2, (E["x"], ey_, E["z"]), FP_FULL_SPD, pr_[3], 25.0, 60.0, now=now); return True
        st["why"] = f"pursue {E['name']} {d:.0f} m at {spd:.0f} m/s (human profile, guns <= {fr_:.0f} m)"; self.ctx.inc("air_fight_prof")
        lg_ = self.__dict__.setdefault("_fp_log", set())
        if (st.get("tpl") or "") not in lg_:
            lg_.add(st.get("tpl") or ""); self.ctx.log(f"AIRFIGHT {st.get('tpl')}: human attack profile - guns from {fr_:.0f} m, closing {q.get('clos')} / {q.get('clos_lo')} m/s, "
                                                       f"height {q.get('dy_fighter')} m on fighters / {q.get('dy_bomber')} m on bombers (was {FIGHT_SPD:.0f} m/s, {FIRE_R:.0f} m)")
        self.fly(i, st, 3, (E["x"], E["y"], E["z"]), spd, self.bullet_v(self.veh.v.get(st["root"])), fr_, self.fight_gate(E), E["root"], now=now); return True
    def fight_evade(self, i, st, W, t, x, y, z, now):
        """s8t373 FIGHTEVADE (rule at FIGHTEVADE_ON) -> True while the plane flies an evasion (flown here), else None"""
        if not FIGHTEVADE_ON: return None
        hpn = W.get("hp"); hit_ = hpn is not None and st.get("ev_hp") is not None and hpn < st["ev_hp"] - 0.5; st["ev_hp"] = hpn   # review s8t373: read on every call
        F = self.fight_data(); G_ = F["evade"].get("_fighters") or {}; T_ = F["evade"].get((st.get("tpl") or "").lower()) or {}; mn_ = F.get("min_n", 5)
        if (G_.get("n") or 0) < 10 and (T_.get("n") or 0) < 10: return None
        P_ = T_ if (T_.get("n") or 0) >= 10 else G_   # reaction / attack range / angle: the type's when it has 10 episodes
        r = self.rep.get(i); ev = st.get("ev")
        if ev is not None and now < ev["until"]:
            if ev["kind"] == "climb" and r is not None and math.sqrt(r["vx"] ** 2 + r["vy"] ** 2 + r["vz"] ** 2) < EV_CLIMB_SPD - 10.0:   # review s8t373: no stall in a climb
                ev["kind"] = "break"; ev["pt"] = (ev["pt"][0], r["y"], ev["pt"][2]); self.ctx.inc("air_evade_climb_cut")
            self.fly(i, st, 2, ev["pt"], FP_FULL_SPD, ev["minh"], 25.0, ev["bank"], now=now); return True
        if r is None or r.get("off") or time.time() - r.get("t", 0.0) > 1.0 or (r.get("h") or 0.0) < 30.0: return None
        if ev is not None and ev.get("chain_t") is not None and ev["until"] - ev["chain_t"] >= EV_MAX_S:   # EV_MAX_S of evasion -> EV_REST_S of fighting back
            if now - ev["until"] < EV_REST_S and not hit_: return None
            ev["chain_t"] = None; st.pop("ev_seen", None); st.pop("ev_att", None)
        Vo = (r["vx"], r["vy"], r["vz"]); vh = math.hypot(Vo[0], Vo[2])
        if vh < 20.0: return None
        ar_ = P_.get("att_r") or [None, None, 400.0]; ao_ = P_.get("att_aot") or [None, 80.0]
        rmax = min(600.0, max(250.0, ar_[2] if ar_[2] is not None else 400.0)); aotmax = min(120.0, max(30.0, ao_[1] if ao_[1] is not None else 80.0))
        import brainlib.perception as P2_; sight = float(getattr(P2_, "VIS_VEH_M", 500.0) or 500.0)   # review s8t373: as enemy_planes - seen or known only
        kn = {v["root"] for v in self.veh.known_for(t, now)} if hasattr(self.veh, "known_for") else None
        best = None
        for E in self.veh.v.values():
            if E.get("vtype") not in ("VTFighter", "VTDiveBomber") or not self.veh.alive(E) or not (E.get("crew") or E.get("pcrew")) or E.get("x") is None: continue
            if self.crew.own_team(E) in (None, 0, t) or ((E.get("speed") or 0.0) < 15.0 and E["y"] < self.floor(E["x"], E["z"]) + 8.0): continue
            rel = (E["x"] - x, E["y"] - y, E["z"] - z); d = math.sqrt(sum(c * c for c in rel)) or 1.0
            if d > max(rmax, EV_HIT_M if hit_ else 0.0) or (d > sight and kn is not None and E["root"] not in kn): continue
            aot = math.degrees(math.acos(max(-1.0, min(1.0, -(rel[0] * Vo[0] + rel[1] * Vo[1] + rel[2] * Vo[2]) / (d * math.sqrt(sum(c * c for c in Vo)) + 1e-6)))))
            fx_, fy_, fz_ = E.get("fx") or 0.0, E.get("fy") or 0.0, E.get("fz") or 0.0; fn_ = math.sqrt(fx_ * fx_ + fy_ * fy_ + fz_ * fz_) or 1.0
            nose = math.degrees(math.acos(max(-1.0, min(1.0, -(rel[0] * fx_ + rel[1] * fy_ + rel[2] * fz_) / (d * fn_ + 1e-6)))))
            if (d <= rmax and aot <= aotmax and nose <= EV_NOSE_DEG) or (hit_ and nose <= 45.0):
                if best is None or d < best[0]: best = (d, E, aot, nose, rel)
        if best is None: st.pop("ev_seen", None); return None
        d, E, aot, nose, rel = best
        sn_ = st.get("ev_seen")
        if sn_ is None:   # review s8t373: one reaction time per threat period, whichever attacker is nearest
            rc_ = [v for v in (P_.get("react") or []) if v is not None] or [1.0]; lo_, hi_ = rc_[0], rc_[-1]
            st["ev_seen"] = sn_ = (now, lo_ + (hi_ - lo_) * ((i * 7919 + int(now)) % 100) / 100.0)   # a human reaction time
        if now - sn_[0] < sn_[1] and not hit_: return None
        h_ = r.get("h") or 0.0; sp_ = math.sqrt(sum(c * c for c in Vo))
        chaining_ = ev is not None and ev.get("chain_t") is not None and now - ev["until"] < 2.0
        def kd(k):   # review s8t373: per manoeuvre - the type's record when it has min_n, else the pool's
            v_ = (T_.get("kinds") or {}).get(k)
            if not v_ or (v_.get("n") or 0) < mn_: v_ = (G_.get("kinds") or {}).get(k)
            return v_ if v_ and (v_.get("n") or 0) >= mn_ else None
        def sc(v_): return (v_.get("killed") if v_.get("killed") is not None else 1.0) + 0.5 * (v_.get("hit_again") if v_.get("hit_again") is not None else 1.0)
        ok_ = [(k, kd(k)) for k in ("break", "dive", "climb") if kd(k) is not None and not (k == "dive" and h_ < EV_DIVE_H)
               and not (k == "climb" and sp_ < (EV_CLIMB_CHAIN_SPD if chaining_ else EV_CLIMB_SPD))]
        kind, kv = min(ok_, key=lambda q_: sc(q_[1])) if ok_ else ("break", kd("break") or {})
        rb_ = math.degrees(math.atan2(rel[0], rel[2])) - math.degrees(math.atan2(Vo[0], Vo[2])); rb_ = (rb_ + 180.0) % 360.0 - 180.0   # attacker bearing (+ right)
        src_ = T_ if ((T_.get("into") or {}).get("n") or 0) >= mn_ and ((T_.get("away") or {}).get("n") or 0) >= mn_ else G_
        inn_, awy_ = src_.get("into") or {}, src_.get("away") or {}
        into_ = ((inn_.get("n") or 0) >= mn_ and (awy_.get("n") or 0) >= mn_ and inn_.get("hit_again") is not None and awy_.get("hit_again") is not None
                 and inn_["hit_again"] < awy_["hit_again"])
        sg_ = (1.0 if rb_ > 0 else -1.0) * (1.0 if into_ else -1.0)
        hd_ = math.atan2(Vo[0], Vo[2]) + sg_ * math.radians(EV_TURN_DEG); run_ = sp_ * EV_HOLD_S
        ex, ez = x + math.sin(hd_) * run_, z + math.cos(hd_) * run_
        bx_ = getattr(self, "box", None)
        if bx_: m_ = min(AIR_EDGE_M + 30.0, 0.3 * min(bx_[2] - bx_[0], bx_[3] - bx_[1])); ex, ez = self.keep_in(ex, ez, m_)
        ey = y - EV_DIVE_M if kind == "dive" else (y + EV_CLIMB_M if kind == "climb" else y)
        pr_ = self.prof(t, now); bank_ = min(85.0, max(60.0, kv.get("bank") if kv.get("bank") is not None else 70.0))
        chain_ = ev["chain_t"] if chaining_ else now
        st["ev"] = dict(until=now + EV_HOLD_S, pt=(ex, ey, ez), minh=pr_[3], bank=bank_, chain_t=chain_, kind=kind); st["ev_att"] = E["root"]
        st["why"] = f"evade {E['name']} {d:.0f} m ({kind})"; self.ctx.inc("air_evade_" + kind)
        self.ctx.log(f"AIREVADE bot{i} {st.get('tpl')}: {E['name']} {d:.0f} m, {aot:.0f} deg off our tail, nose {nose:.0f} deg{' (hit)' if hit_ else ''} -> {kind} "
                     f"{'right' if sg_ > 0 else 'left'} ({'into' if into_ else 'away from'} him) {EV_HOLD_S:.0f} s at {bank_:.0f} deg bank (human: destroyed {kv.get('killed')}, hit again {kv.get('hit_again')}, n {kv.get('n')})")
        self.fly(i, st, 2, st["ev"]["pt"], FP_FULL_SPD, pr_[3], 25.0, bank_, now=now); return True
    def dive_app(self, i, st, W, dv, r, x, y, z, tx, ty, tz, app_h, ddeg, minh_, now):
        """s8t374 DIVEAPP (rule at DIVEAPP_ON) -> True while the brain flies the dive approach (mode 2), None = hand the dive to the DLL now"""
        dh_ = math.hypot(tx - x, tz - z); dstart = self.dive_start_d(app_h, ddeg, r.get("spd") if r else None); hT_ = y - ty   # s8t381: the DLL's start distance
        e_ = abs(wrap(math.degrees(math.atan2(tx - x, tz - z)) - r["hd"])) if r.get("hd") is not None else 0.0
        hneed_ = min(app_h - DIVEAPP_TOL_M, max(dv.get("rel", DIVE_REL_H) + DIVEH_OVER_M, DIVEH_FRAC * app_h)) if CLIMBORBIT_ON else app_h - DIVEAPP_TOL_M   # s8t382 DIVEH
        if hT_ >= hneed_ and dstart * 0.6 <= dh_ <= dstart * DIVEAPP_WIN and e_ <= (DIVEH_LINE_DEG if CLIMBORBIT_ON else DIVEAPP_LINE_DEG):   # s8t382: the DLL turns the last 45 deg itself (it starts only within 25)
            dv["app_ok"] = True; self.ctx.inc("air_diveapp_ok")
            self.ctx.log(f"AIRDIVEAPP bot{i} {W['name']} on {dv['name']}: in position {dh_:.0f} m out (dive start {dstart:.0f} m), {hT_:.0f} m above it (want {app_h:.0f}), "
                         f"heading off {e_:.0f} deg after {now - dv['t0']:.0f} s, {dv.get('app_runs', 0)} climb-out(s) -> dive")
            return None
        if dv.get("app_runs", 0) > DIVEAPP_MAX_RUNS: dv["app_ok"] = True; self.ctx.inc("air_diveapp_giveup"); return None
        tpl_ = st.get("tpl") or (W.get("name") or "").lower()
        cg_ = min(0.35, max(0.05, 0.8 * self.climb_grad(tpl_)))   # [D] 80 % of the type's learned climb
        need_ = max(0.0, hneed_ + DIVEAPP_TOL_M - hT_); rn_ = dstart + need_ / cg_ + DIVEAPP_PAD_M   # how far out the climb has to start
        bx_ = getattr(self, "box", None)
        def inside(px, pz):
            if not bx_: return True
            m_ = min(AIR_EDGE_M + 30.0, 0.3 * min(bx_[2] - bx_[0], bx_[3] - bx_[1]))
            return self.inb(px, pz, m_)
        b_ = dv.get("app_brg")
        if b_ is None:   # the approach line: from the plane's side of the target, turned in 20 deg steps until its far end lies inside the map
            b0 = math.atan2(x - tx, z - tz); b_ = b0
            for k_ in (0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7, 8, -8, 9):
                bb_ = b0 + math.radians(20.0 * k_)
                if inside(tx + math.sin(bb_) * max(rn_, dstart * DIVEAPP_WIN), tz + math.cos(bb_) * max(rn_, dstart * DIVEAPP_WIN)): b_ = bb_; break
            dv["app_brg"] = b_
        ux, uz = math.sin(b_), math.cos(b_)
        lim_ = dv.get("app_lim")
        if lim_ is None:   # review s8t374 [4]: the climb-out never leaves the map - the farthest in-map point along the line (50 m steps, <= 5 km)
            lim_ = 0.0
            for q_ in range(1, 101):
                if not inside(tx + ux * 50.0 * q_, tz + uz * 50.0 * q_): break
                lim_ = 50.0 * q_
            dv["app_lim"] = lim_
        turn_ = dstart * DIVEAPP_WIN + DIVEAPP_TURN_M   # a run-in starts at least this far out (room to turn onto the line before the window)
        if lim_ < turn_: dv["app_ok"] = True; self.ctx.inc("air_diveapp_nolim"); return None   # no room on any line: the DLL's own approach
        rn_ = min(rn_, lim_)
        s_ = (x - tx) * ux + (z - tz) * uz   # how far out along the approach line
        out_ = dv.get("app_out")
        if out_ is None: out_ = need_ > max(0.0, s_ - dstart) * cg_ + DIVEAPP_TOL_M or s_ < turn_ * 0.8
        elif out_:   # review s8t374 [2]: back in only from beyond the turn distance, with the height makeable (or at the climb-out's end)
            if s_ >= turn_ and (s_ >= rn_ - 60.0 or need_ <= 0.7 * max(0.0, s_ - dstart) * cg_): out_ = False
        elif dh_ <= dstart * DIVEAPP_WIN or s_ < dstart * 0.6:   # reached the window (or passed the target) but too low / not lined up: out again
            out_ = True; dv["app_runs"] = dv.get("app_runs", 0) + 1
        if out_ != dv.get("app_out"):
            self.ctx.inc("air_diveapp_out" if out_ else "air_diveapp_in")
            self.ctx.inc("air_diveapp_log")
            if self.ctx.rn("air_diveapp_log") <= 60:
                self.ctx.log(f"AIRDIVEAPP bot{i} {W['name']} on {dv['name']}: {'climb-out' if out_ else 'run-in'} on bearing {math.degrees(b_) % 360:.0f} - {dh_:.0f} m from it, "
                             f"{hT_:.0f} m above it, want {app_h:.0f} m from {dstart:.0f} m out (climb {cg_:.2f} -> start {rn_:.0f} m out)")
        dv["app_out"] = out_
        cr_ = min(rn_, max(s_, 0.0) + 300.0) if out_ else max(dstart * 1.05, s_ - 300.0)   # a carrot on the line 300 m ahead of him
        st["why"] = f"dive {'climb-out' if out_ else 'run-in'} on {dv['name']}"
        cd_ = min(15.0, max(6.0, math.degrees(math.atan(cg_ / 0.8))))
        if out_ and CLIMBORBIT_ON:   # s8t382 CLIMBORBIT (rules at CLIMBORBIT_ON): climb in circles short of the target, not out along the line
            oc_ = dv.get("orb_c")
            if oc_ is None:
                mg_ = AIR_EDGE_M + ORB_R_M + ORB_EDGE_PAD_M; d_ = max(turn_, dstart * DIVEAPP_WIN + ORB_R_M)
                cx_, cz_ = tx + ux * d_, tz + uz * d_
                if bx_:   # kept mg_ inside the map (clamped; a box too small for that -> its middle)
                    cx_ = min(max(cx_, bx_[0] + mg_), bx_[2] - mg_) if bx_[2] - bx_[0] > 2 * mg_ else 0.5 * (bx_[0] + bx_[2])
                    cz_ = min(max(cz_, bx_[1] + mg_), bx_[3] - mg_) if bx_[3] - bx_[1] > 2 * mg_ else 0.5 * (bx_[1] + bx_[3])
                    if self.bnd is not None: cx_, cz_ = self.bnd.pull(tx + ux * d_, tz + uz * d_, ORB_R_M + BND_M)   # s8t440: the circle inside the real border
                oc_ = (cx_, cz_); d_ = math.hypot(cx_ - tx, cz_ - tz); dv["orb_c"] = oc_; self.ctx.inc("air_climborbit")
                self.ctx.log(f"AIRCLIMB bot{i} {W['name']} on {dv['name']}: {app_h - hT_:.0f} m to climb - circling up {d_:.0f} m short of it at ({oc_[0]:.0f},{oc_[1]:.0f})")
            ox_, oz_ = x - oc_[0], z - oc_[1]; do_ = math.hypot(ox_, oz_)
            if do_ > ORB_R_M + 100.0: gx_, gz_ = oc_   # on the way: straight at the circle, climbing
            else:
                a_ = math.atan2(ox_, oz_) - math.radians(ORB_LEAD_DEG)   # a point ORB_LEAD_DEG further round (left-hand circle)
                gx_, gz_ = oc_[0] + math.sin(a_) * ORB_R_M, oc_[1] + math.cos(a_) * ORB_R_M
            self.fly(i, st, 2, (gx_, ty + app_h, gz_), DIVE_SPD, minh_, cd_, 50.0, now=now); return True
        self.fly(i, st, 2, (tx + ux * cr_, ty + app_h, tz + uz * cr_), DIVE_SPD, minh_, cd_, 50.0, now=now); return True
    def dive_prof(self, st, t, now, dv):
        """s8t372 DIVEPROF -> (approach height, dive angle, patrol height, minimum height) for this dive; sets dv['rel'] / dv['spd'] (release height
        over the aim point, dive speed) from the plane type's human dive (dive_profiles.json, tools/replaydive.py) - its own template with >=
        DIVEPROF_MIN hits, else the hit-weighted mean of the templates of its vtype, else as before"""
        base = self.prof(t, now)
        if not DIVEPROF_ON: return base
        P = self.__dict__.get("_dprof")
        if P is None:
            try: P = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dive_profiles.json"))).get("profiles") or {}
            except (OSError, ValueError): P = {}
            self._dprof = P
        tp = (st.get("tpl") or "").lower(); q = P.get(tp)
        if not q or (q.get("hits") or 0) < DIVEPROF_MIN:   # by vtype: the templates of the same vtype in the vehicle data
            vt = st.get("vt"); pool = []
            for n_, p_ in P.items():
                if (p_.get("hits") or 0) < DIVEPROF_MIN: continue
                d_ = self.crew.data({"name": n_}) if hasattr(self.crew, "data") else {}
                if (d_ or {}).get("vtype") == vt: pool.append(p_)
            if not pool: return base
            w_ = sum(p_["hits"] for p_ in pool); q = {k: sum(p_[k] * p_["hits"] for p_ in pool) / w_ for k in ("rel_h", "spd", "dive_deg")}; src = f"{vt} mean of {len(pool)}"
        else: src = tp
        deg = min(DIVEPROF_DEG[1], max(DIVEPROF_DEG[0], q["dive_deg"])); rel = min(DIVEPROF_REL[1], max(DIVEPROF_REL[0], q["rel_h"]))
        spd = min(DIVEPROF_SPD[1], max(DIVEPROF_SPD[0], q["spd"]))
        app = min(DIVEPROF_APP_MAX, max(base[0], rel + DIVEPROF_RUN_M))   # the dive needs room: release height + a dive run, never lower than before
        if self.aa_low(t, now): app = max(rel + DIVEPROF_RUN_LOW_M, base[0])   # under AA: a shorter run, the same angle / release
        dv["rel"], dv["spd"] = rel, spd; self.ctx.inc("air_diveprof")
        if not self.__dict__.setdefault("_dprof_log", set()) & {tp}:
            self._dprof_log.add(tp); self.ctx.log(f"AIRDIVE {tp}: human dive profile ({src}) - approach {app:.0f} m, dive {deg:.0f} deg, release {rel:.0f} m, {spd:.0f} m/s (was {base[0]:.0f} m / {base[1]:.0f} deg / {DIVE_REL_H:.0f} m / {DIVE_SPD:.0f} m/s)")
        return (app, deg, base[2], base[3])
    def prof(self, t, now):
        """v59z102 -> (dive approach height, dive angle, patrol height, minimum height) for team t now"""
        return (LOW_APP_H, LOW_DIVE_DEG, LOW_CAP_H, LOW_MIN_H) if self.aa_low(t, now) else (DIVE_APP_H, DIVE_DEG, CAP_H, MIN_H)
    def is_transport(self, W):
        """v59z136: the driver seat has no weapon (s8t467: tools - jump light, supply drop - do not count) and the plane has >= TRANS_PAX_MIN passenger seats (vehicles_<mod>.json)"""
        c = self.__dict__.setdefault("_trans", {}); n = (W.get("name") or "").lower()
        if n not in c:
            ss = self.crew.seats(W) or []
            c[n] = bool(ss) and not self.pilot_wpns(W) and sum(1 for q in ss if q.get("role") == "passenger") >= TRANS_PAX_MIN   # s8t467 JUMPLIGHT: tools (FH Jumplight / SupplyboxGun) are no arms
        return c[n]
    def aa_threats(self, t, now):
        """v59z136: [(x, z, weight)] enemy AA of team t's foes: map AA guns (one gun seat, round speed >= 250 m/s, pitch to -60 deg or steeper -
        the gunuse rule) and flak vehicles (crew.flak_carrier); crewed by the enemy 1.0, empty and the enemy's 0.3. Cached 2 s"""
        ca = self.__dict__.setdefault("_aat", {})
        if t in ca and now - ca[t][0] < 2.0: return ca[t][1]
        out = []; veh = self.crew.veh
        from .gunuse import aa_flip as _aa_flip
        for v in veh.v.values():
            if not veh.alive(v) or v.get("vtype") in PLANE_TYPES: continue
            d = self.crew.data(v); ss = d.get("seats") or []
            aa_ = False
            if not v.get("mobile") and d.get("drive") is None and len(ss) == 1 and ss[0].get("weapons"):
                vel = max((w.get("velocity") or 0.0) for w in ss[0]["weapons"]); aa_ = vel >= 250.0 and ((ss[0].get("pitch") or {}).get("min", 0.0)) <= -60.0
                if not aa_: aa_ = _aa_flip(self.ctx, v.get("gun_vt") or v.get("vtype"), ss[0], vel)   # s8t430 AAFLIP (rule in brainlib/gunuse.py)
            elif self.crew.flak_carrier((v.get("name") or "").lower()): aa_ = not TRANS_ROUTE   # v59z226: under transroute the flak vehicles come from aa_map (seen / fired), below
            if not aa_: continue
            if v.get("crew") or v.get("pcrew") or v.get("gun_crew") or v.get("gun_pcrew"):   # s8t430 OBJGUN: + a manned objective target
                if veh.vteam(v) not in (0, t): out.append((v["x"], v["z"], 1.0))
            elif self.crew.own_team(v) == 3 - t: out.append((v["x"], v["z"], 0.3))
        if TRANS_ROUTE: out = out + [(q[0], q[1], q[3]) for q in self.aa_map(t, now) if q[6] and q[4] == "flak"]   # v59z226: known flak vehicles at the known place
        ca[t] = (now, out); return out
    def aa_danger(self, t, now, x, z):
        return sum(w * max(0.0, 1.0 - math.hypot(ax - x, az - z) / TRANS_AA_M) for ax, az, w in self.aa_threats(t, now))
    def aa_map(self, t, now):
        """v59z226 KNOWN AA of team t's foes (rules at TRANS_ROUTE) -> [(x, z, horizontal reach at TRANS_RT_DH, weight, 'flak' | 'mg', key, dynamic)]:
        map guns at their place; flak vehicles where team t last saw them (vehicles.known, kept TRANS_AA_MEM_S) or where they fired at its planes
        (ctx.aa_fire, TRANS_AA_FIRE_S) - nothing about a vehicle nobody saw or heard fire. Cached 2 s"""
        ca = self.__dict__.setdefault("_aam", {})
        if t in ca and now - ca[t][0] < 2.0: return ca[t][1]
        from . import gunner as _gn
        out = []; veh = self.crew.veh; stat = set(); seen = self.__dict__.setdefault("_aa_seen", {}).setdefault(t, {})
        def slant_(ws):
            fl_ = next((w for w in ws if float(w.get("radius") or 0.0) >= 10.0 and 0.0 < float(w.get("velocity") or 0.0) <= 400.0), None)
            if fl_ is None: return None
            return float(fl_.get("velocity") or 300.0) * (_gn.AA_SHELL_TTL.get(str(fl_.get("name") or "").lower()) or (0.8, 1.4))[1] + TRANS_FLAK_FUSE_M
        for v in veh.v.values():
            if not veh.alive(v) or v.get("vtype") in PLANE_TYPES: continue
            d = self.crew.data(v); ss = d.get("seats") or []
            if not v.get("mobile") and d.get("drive") is None and len(ss) == 1 and ss[0].get("weapons"):
                ws = ss[0]["weapons"]
                if max((w.get("velocity") or 0.0) for w in ws) < 250.0 or ((ss[0].get("pitch") or {}).get("min", 0.0)) > -60.0: continue
                w_ = (1.0 if veh.vteam(v) not in (0, t) else 0.0) if (v.get("crew") or v.get("pcrew")) else (0.3 if self.crew.own_team(v) == 3 - t else 0.0)
                stat.add(v["root"])
                if w_ <= 0.0: continue
                sl_ = slant_(ws)
                if sl_ is None: out.append((v["x"], v["z"], aa_reach_h(TRANS_MG_REACH, TRANS_RT_DH), w_ * TRANS_MG_W, "mg", v["root"], False))
                else: out.append((v["x"], v["z"], aa_reach_h(sl_, TRANS_RT_DH), w_, "flak", v["root"], False))
            elif self.crew.flak_carrier((v.get("name") or "").lower()):
                k = ((getattr(veh, "known", None) or {}).get(t) or {}).get(v["root"])
                if k is not None and now - k[0] <= 6.0 and (((v.get("crew") or v.get("pcrew")) and veh.vteam(v) not in (0, t)) or (not (v.get("crew") or v.get("pcrew")) and self.crew.own_team(v) == 3 - t)):
                    seen[v["root"]] = (k[0], k[1], k[3], bool(v.get("crew") or v.get("pcrew")), slant_([w for q in ss for w in (q.get("weapons") or [])]) or 370.0)
        dyn = {}
        for r, q in list(seen.items()):
            v = veh.v.get(r)
            if now - q[0] > TRANS_AA_MEM_S or v is None or not veh.alive(v): seen.pop(r, None); continue
            dyn[r] = (q[0], q[1], q[2], 1.0 if q[3] else 0.3, "flak", q[4])
        for r, q in list((getattr(self.ctx, "aa_fire", None) or {}).items()):
            if q[1] != 3 - t or now - q[0] > TRANS_AA_FIRE_S or r in stat: continue
            if not isinstance(r, tuple):   # s8t326 review: a destroyed flak vehicle leaves the map at once (keys can be ('bot', i))
                v_ = veh.v.get(r)
                if v_ is None or not veh.alive(v_): continue
            if r not in dyn or q[0] > dyn[r][0]: dyn[r] = (q[0], q[2], q[3], 1.0, q[4], 370.0 if q[4] == "flak" else TRANS_MG_REACH)
        for r, q in dyn.items():
            out.append((q[1], q[2], aa_reach_h(q[5], TRANS_RT_DH), q[3] * (TRANS_MG_W if q[4] == "mg" else 1.0), q[4], r, True))
        ca[t] = (now, out); return out
    def trans_route(self, i, st, t, now, x, z, cx, cz, take=None):
        """v59z226 TRANSPORT ROUTE (rules at TRANS_ROUTE): waypoints from (x, z) round team t's known AA to the best run-in entry of the drop point
        (cx, cz) -> dict(wps, k, t0, tc, sig, dir, cost, straight, nth, need, tmax, p0) or None (no box / no entry / cost > take x straight;
        take None = TRANS_RT_TAKE for the first plan, re-plans pass 1.0: once on a route, any cheaper-than-straight route from here is flown)"""
        take = TRANS_RT_TAKE if take is None else take
        bx = getattr(self, "box", None)
        if not bx: return None
        th = self.aa_map(t, now); sig = aa_sig(th); gc = self.__dict__.setdefault("_rtg", {})
        if t not in gc or gc[t][0] != sig: gc[t] = (sig, trans_cost_grid(bx, [(q[0], q[1], q[2], q[3]) for q in th], bnd=self.bnd))
        G = gc[t][1]; r_ = self.rep.get(i)
        vh_ = math.hypot(r_["vx"], r_["vz"]) if r_ and not r_.get("off") and "vx" in r_ else 45.0
        need_ = self.edge_need_m(st, max(45.0, vh_)); ent = []
        for k in range(TRANS_ENTRY_N):
            a = 2.0 * math.pi * k / TRANS_ENTRY_N; ex, ez = cx + math.sin(a) * TRANS_ENTRY_R, cz + math.cos(a) * TRANS_ENTRY_R
            if not self.inb(ex, ez, TRANS_EDGE_KEEP_M): continue
            ux, uz = (cx - ex) / TRANS_ENTRY_R, (cz - ez) / TRANS_ENTRY_R
            ent.append((ex, ez, trans_seg_cost(G, ex, ez, cx, cz) + trans_seg_cost(G, cx, cz, cx + ux * TRANS_THRU_M, cz + uz * TRANS_THRU_M) + (TRANS_RT_EDGE_PEN if self.box_ray(cx, cz, ux, uz) < need_ + 50.0 else 0.0)
                        + (self.trans_vary(st, t, now, cx, cz, k) if VARYPATH_ON else 0.0)))   # s8t395 VARYPATH (b)(2)
        res = trans_plan(G, (x, z), ent) if ent else None
        if res is None: self.ctx.inc("air_trans_route_none"); return None
        wps, ke, cost, straight = res; ex, ez = ent[ke][0], ent[ke][1]; ln = 0.0; p = (x, z)
        if VARYPATH_ON and not st.get("vp_tr_logged"):   # s8t395: the team remembers the entry it used at this drop point
            st["vp_tr_logged"] = True; k_ = int(round(math.degrees(math.atan2(ex - cx, ez - cz)) % 360.0 / (360.0 / TRANS_ENTRY_N))) % TRANS_ENTRY_N
            self.__dict__.setdefault("_vp_tr", {}).setdefault((t, round(cx / 50.0), round(cz / 50.0)), []).append((now, k_))
            self.ctx.inc("air_varypath_trans"); self.ctx.log(f"AIRENTRY bot{i} {st.get('tpl')} transport to ({cx:.0f},{cz:.0f}): enters from bearing {k_ * 360.0 / TRANS_ENTRY_N:.0f}")
        if cost > take * straight: self.ctx.inc("air_trans_route_skip"); return None   # s8t326 review (b): not worth the detour -> the v59z172 run-in
        for q in wps: ln += math.hypot(q[0] - p[0], q[1] - p[1]); p = q
        if ln > TRANS_RT_LEN_F * math.hypot(ex - x, ez - z) + TRANS_RT_LEN_ADD: self.ctx.inc("air_trans_route_long"); return None   # s8t326 sim: no 2.4 km loop to an entry 700 m away
        self.ctx.inc("air_trans_route")
        return dict(wps=[(round(q[0], 1), round(q[1], 1)) for q in wps], k=0, t0=now, tc=now, sig=sig, dir=((cx - ex) / TRANS_ENTRY_R, (cz - ez) / TRANS_ENTRY_R), cost=cost, straight=straight,
                    nth=len(th), need=need_, tmax=ln / TRANS_RT_MIN_V + 30.0, p0=(x, z))
    def trans_score(self, t, now, q):
        """v59z180: -> (score, known defenders, metres behind our nearest point) of drop point q = (name, (x, z, r), prio) - see transport_fly"""
        nm, c, pr = q; cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}
        perc = getattr(self.crew, "perc", None); mem = (perc.mem.get(t) or {}) if perc is not None else {}
        r_ = (c[2] if len(c) > 2 else 15.0) + 40.0
        dfn = sum(1 for e, m in mem.items() if not isinstance(e, tuple) and now - m[3] < 30.0 and math.hypot(m[0] - c[0], m[2] - c[1]) < r_)
        mine = [cc for n, cc in cpd.items() if own.get(n) == t]
        behind = min((math.hypot(c[0] - m[0], c[1] - m[1]) for m in mine), default=0.0)
        s = pr - TRANS_AA_W * self.aa_danger(t, now, c[0], c[1]) - TRANS_DEF_W * min(dfn, TRANS_DEF_CAP) + TRANS_REAR_W * min(1.0, behind / TRANS_REAR_M)
        return s, dfn, behind
    @staticmethod
    def _seg_d(px, pz, ax, az, bx, bz):
        dx, dz = bx - ax, bz - az; L2 = dx * dx + dz * dz
        u = 0.0 if L2 < 1e-6 else max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / L2))
        return math.hypot(px - ax - u * dx, pz - az - u * dz)
    def _route_exp(self, t, now, legs, foes):
        """v59z180: exposure of a flight path (list of (ax, az, bx, bz) legs): AA guns (aa_threats weights, TRANS_AA_M fall-off) + TRANS_DET_W per known
        enemy within TRANS_DET_M of a leg (seen / detected on the way)"""
        e = 0.0
        for ax, az, w in self.aa_threats(t, now): e += w * max(0.0, 1.0 - min(self._seg_d(ax, az, *L) for L in legs) / TRANS_AA_M)
        e += TRANS_DET_W * sum(1 for fx, fz in foes if min(self._seg_d(fx, fz, *L) for L in legs) < TRANS_DET_M)
        return e
    def trans_via(self, i, st, t, now, x, z, cx, cz):
        """v59z180 FLANK ROUTE (USER 2026-11-24, see transport_fly): -> (vx, vz, exposure, straight exposure) when a leg via one of TRANS_VIA_N entry
        points TRANS_VIA_R m round the point (inside the combat box by the edge guard's distance) lowers the route's exposure (_route_exp + TRANS_LEN_W
        per extra km) below TRANS_VIA_GAIN of the straight run, and the straight run is exposed (>= TRANS_VIA_MIN); else None [D]"""
        foes = [(e[0], e[1]) for e in self.crew.known_enemies(t, now, 30.0)]
        d0 = math.hypot(cx - x, cz - z); e0 = self._route_exp(t, now, [(x, z, cx, cz)], foes)
        if e0 < TRANS_VIA_MIN: return None
        bx = getattr(self, "box", None); m_ = min(self.edge_need_m(st, 50.0), 0.35 * min(bx[2] - bx[0], bx[3] - bx[1])) if bx else 0.0
        best = None
        for k in range(TRANS_VIA_N):
            a = 2.0 * math.pi * k / TRANS_VIA_N; vx, vz = cx + math.sin(a) * TRANS_VIA_R, cz + math.cos(a) * TRANS_VIA_R
            if bx and not self.inb(vx, vz, m_): continue
            ln = math.hypot(vx - x, vz - z) + TRANS_VIA_R
            e = self._route_exp(t, now, [(x, z, vx, vz), (vx, vz, cx, cz)], foes) + TRANS_LEN_W * max(0.0, ln - d0) / 1000.0
            if best is None or e < best[2]: best = (vx, vz, e)
        if best is None or best[2] > TRANS_VIA_GAIN * e0: self.ctx.inc("air_trans_via_none"); return None
        self.ctx.inc("air_trans_via"); return (best[0], best[1], best[2], e0)
    def drop_points(self, t, now, n=TRANS_TOP_N):
        """v59z136: [(name, (x, z, r), prio)] team t's top attack points it can capture (commander priorities, best first)"""
        ap = (getattr(self.ctx, "att_prio", None) or {}).get(t)
        if not ap or now - ap[0] > 60.0: return []
        cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}
        only_ = getattr(self.ctx, "cp_only", None) or {}; cap_ = getattr(self.crew, "capturable", None)
        out = [(nm, cpd[nm], pr) for nm, pr in ap[1].items() if nm in cpd and own.get(nm) != t and only_.get(nm) in (None, 0, t) and (cap_ is None or nm in cap_)]
        return sorted(out, key=lambda q: -q[2])[:n]
    def box_ray(self, x, z, ux, uz):
        """v59z172: metres from (x, z) along the unit vector (ux, uz) to the edge guard's box (the combat area, else the world); 1e9 without a box"""
        bx = getattr(self, "box", None)
        if self.bnd is not None: return self.bnd.ray(x, z, ux, uz)   # s8t440
        if not bx: return 1e9
        d = 1e9
        if ux > 1e-6: d = min(d, (bx[2] - x) / ux)
        elif ux < -1e-6: d = min(d, (x - bx[0]) / -ux)
        if uz > 1e-6: d = min(d, (bx[3] - z) / uz)
        elif uz < -1e-6: d = min(d, (z - bx[1]) / -uz)
        return max(0.0, d)
    def edge_need_m(self, st, vh):
        """v59z172: edge_guard's turn-around distance at speed vh for this plane type (radius at AIR_EDGE_BANK + AIR_EDGE_LAG roll-in + margin)"""
        if self.bnd is not None:   # s8t440: the turn edge_guard_b flies
            k = self.edge_cls(st); v_ = vh if vh <= BND_SPD[k] else 0.5 * (vh + BND_SPD[k])
            return v_ * v_ / (9.81 * math.tan(math.radians(BND_BANK[k]))) + vh * (BND_LOOK_S + 0.5 * BND_BANK[k] / BND_ROLL[k]) + BND_M
        bx = getattr(self, "box", None); me_ = min(AIR_EDGE_M, 0.3 * min(bx[2] - bx[0], bx[3] - bx[1])) if bx else AIR_EDGE_M
        bk_ = math.radians(AIR_EDGE_BANK.get(st.get("vt"), AIR_EDGE_BANK_DEF))
        return vh * vh / (9.81 * math.tan(bk_)) + vh * AIR_EDGE_LAG.get(st.get("vt"), AIR_EDGE_LAG_S) + me_
    def trans_turn(self, i, st, x, z, tx, tz):
        """v59z172 TURN-BACK SIDE (offline sim trace_v3.py, V3_Complex from the east: at a pass end the run-in point lay 180 deg behind, the DLL turned
        the short way - right, toward the south edge 456 m off - the guard's left turn then came through a roll reversal and the plane passed 59 m from
        the edge; the 21:23 game crash was such a reversal too). RULE [D]: while the target is more than 100 deg off the flight path, the transport
        turns the side a simulated full-bank turn (edge_guard's radius + response) keeps farther from every edge, by flying at a point 100 deg round
        on that side; the side is held until the target is within 60 deg. -> the point to fly at"""
        r = self.rep.get(i); bx = getattr(self, "box", None)
        if not r or r.get("off") or "vx" not in r or not bx: return tx, tz
        vx, vz = r["vx"], r["vz"]; vh = math.hypot(vx, vz)
        if vh < 5.0: return tx, tz
        h0 = math.atan2(vx, vz); err = abs(((math.degrees(math.atan2(tx - x, tz - z) - h0)) + 180.0) % 360.0 - 180.0)
        if err < 60.0: st.pop("trans_side", None); return tx, tz
        if err <= 100.0 and st.get("trans_side") is None: return tx, tz
        if st.get("trans_side") is None:
            R = vh * vh / (9.81 * math.tan(math.radians(AIR_EDGE_BANK.get(st.get("vt"), AIR_EDGE_BANK_DEF)))); lag = AIR_EDGE_LAG.get(st.get("vt"), AIR_EDGE_LAG_S); best = None
            for dr in (1.0, -1.0):
                px, pz = x + vx * lag, z + vz * lag; h = h0; mn = min(px - bx[0], pz - bx[1], bx[2] - px, bx[3] - pz)
                for _ in range(20):
                    hm = h + dr * math.radians(5.0); px += math.sin(hm) * R * math.radians(10.0); pz += math.cos(hm) * R * math.radians(10.0); h += dr * math.radians(10.0)
                    mn = min(mn, px - bx[0], pz - bx[1], bx[2] - px, bx[3] - pz)
                if self.bnd is not None:   # s8t440: from the bank it has, against the real border; both ways clear -> the short way
                    k_ = self.edge_cls(st); mn = min(BND_PT_M, self.bnd.turn(x, z, vx, vz, r.get("bank") or 0.0, int(dr), BND_BANK[k_], BND_ROLL[k_])[0]) + 0.1 * dr * wrap(math.degrees(math.atan2(tx - x, tz - z) - h0)) / 180.0
                if best is None or mn > best[0]: best = (mn, dr)
            st["trans_side"] = best[1]; self.ctx.inc("air_trans_turn_right" if best[1] > 0 else "air_trans_turn_left")
        ha = h0 + st["trans_side"] * math.radians(100.0)
        return x + math.sin(ha) * 400.0, z + math.cos(ha) * 400.0
    def pass_len(self, cx, cz, ux, uz):
        """v59z136: pass length beyond the point along (ux, uz): TRANS_PASS_M, shortened to stay AIR_EDGE_M + TRANS_TURN_M inside the world (edge_guard)"""
        bx = getattr(self, "box", None)   # v59z167: the combat area (else the world square)
        if not bx: return TRANS_PASS_M
        lim = TRANS_PASS_M; m_ = AIR_EDGE_M + TRANS_TURN_M
        if self.bnd is not None: return max(TRANS_TURN_M + 80.0, min(lim, self.bnd.ray(cx, cz, ux, uz) - BND_M - TRANS_TURN_M))   # s8t440
        for p_, u_, lo_, hi_ in ((cx, ux, bx[0], bx[2]), (cz, uz, bx[1], bx[3])):
            if u_ > 1e-6: lim = min(lim, (hi_ - m_ - p_) / u_)
            elif u_ < -1e-6: lim = min(lim, (p_ - lo_ - m_) / -u_)
        return max(TRANS_TURN_M + 80.0, lim)   # never shorter than the turn-back distance + 80 m (a point near the edge: edge_guard takes the end)
    def transport_fly(self, i, b, W, st, x, y, z, t, now, _d=0):
        """v59z136: the transport pilot's mission step -> True (handled) or None (no attack point: normal mission)"""
        if PAX_JUMP and _d == 0:   # v59z227 (rules at PAX_JUMP (c)): about to burn with men aboard whose landing would be in the sea -> land / the nearest useful point
            try:
                g_ = self.trans_dmg_goal(i, b, W, st, x, y, z, t, now)
                if g_ is not None: return g_
            except Exception as e: self.ctx.inc("air_trans_dmg_exc"); self.ctx.log(f"TRANSPORT damaged-goal failed {e!r}") if self.ctx.stats["air_trans_dmg_exc"] <= 3 else None
        pts = self.drop_points(t, now, 99)
        if not pts: return None
        # v59z180 UNDEFENDED / REAR POINTS FIRST + KEEP THE TARGET (USER 2026-11-24: 'The C47 should target flanks harder/points that are less likely
        # to be defended (as I did when I took a C47 around the outer flank of the map to avoid flak and detection and captured the back point that
        # had no defenders)'. FACT [V 23:54 log]: 'TRANSPORT bot59 C47 -> V3_Complex ... -> calais_neutral ... -> V3_Complex' within 10 s - the pick
        # was priority - AA only, re-made every tick): score = priority - TRANS_AA_W x AA danger - TRANS_DEF_W x known defenders (team memory, 30 s,
        # within its radius + 40 m, capped at TRANS_DEF_CAP) + TRANS_REAR_W x (distance from our nearest point / TRANS_REAR_M, capped at 1); the
        # target changes only for TRANS_SWITCH_D more [D]
        sc_ = {q[0]: self.trans_score(t, now, q) for q in pts}
        best = max(pts, key=lambda q: sc_[q[0]][0]); tr0_ = st.get("trans")
        if tr0_ is not None and tr0_["cp"] in sc_ and tr0_["cp"] != best[0] and sc_[best[0]][0] - sc_[tr0_["cp"]][0] < TRANS_SWITCH_D:
            best = next(q for q in pts if q[0] == tr0_["cp"]); self.ctx.inc("air_trans_target_kept")
        if TRANS_ROUTE and tr0_ is not None and tr0_["cp"] in sc_ and best[0] != tr0_["cp"] and now - tr0_.get("t0", now) < TRANS_KEEP_S:   # v59z226: a new target is kept TRANS_KEEP_S (its route was planned for it)
            best = next(q for q in pts if q[0] == tr0_["cp"]); self.ctx.inc("air_trans_target_keep_t")
        nm, c = best[0], best[1]; tr = st.get("trans")
        if tr is None or tr["cp"] != nm:
            tr = st["trans"] = dict(cp=nm, c=(c[0], c[1]), sign=1.0, dir=None, passes=0, t0=now)
            self.ctx.inc("air_trans_target"); s_ = sc_[nm]
            tr["via"] = None if TRANS_ROUTE else self.trans_via(i, st, t, now, x, z, c[0], c[1])   # v59z180: a flank leg first when the straight run is exposed (v59z226: the planned route instead)
            if TRANS_ROUTE:
                tr["route"] = self.trans_route(i, st, t, now, x, z, c[0], c[1])   # v59z226 (rules at TRANS_ROUTE)
                if tr["route"] is not None: tr["rt_cap"] = now + TRANS_RT_CAP_F * tr["route"]["tmax"]   # s8t326 review (c)
            self.ctx.log(f"TRANSPORT bot{i} {W['name']} -> {nm} ({c[0]:.0f},{c[1]:.0f}) prio {best[2]:.2f}, AA danger {self.aa_danger(t, now, c[0], c[1]):.2f}, defenders known {s_[1]}, "
                         f"{s_[2]:.0f} m behind our nearest point, score {s_[0]:.2f}, {math.hypot(c[0] - x, c[1] - z):.0f} m, aboard besides the pilot {max(0, len(W.get('crew') or []) - 1)}"
                         + (f" | flank route via ({tr['via'][0]:.0f},{tr['via'][1]:.0f}): exposure {tr['via'][2]:.2f} vs straight {tr['via'][3]:.2f}" if tr.get("via") else "")
                         + (f" | route round known AA ({tr['route']['nth']} guns) via {[(round(q[0]), round(q[1])) for q in tr['route']['wps']]}: cost {tr['route']['cost']:.0f} vs straight {tr['route']['straight']:.0f}" if tr.get("route") else ""))
        cx, cz = tr["c"]
        ro_ = tr.get("route")
        if ro_ is not None and not tr.get("route_done"):   # v59z226 ROUTE LEGS round known AA (rules at TRANS_ROUTE), then the v59z172 run-in along the planned entry line
            if now - ro_["tc"] >= TRANS_RT_REPLAN_S:
                ro_["tc"] = now; k0_ = ro_["k"]; pa_ = ro_["wps"][k0_ - 1] if k0_ > 0 else ro_["p0"]; pb_ = ro_["wps"][min(k0_, len(ro_["wps"]) - 1)]
                ch_ = aa_sig(self.aa_map(t, now)) != ro_["sig"]; off_ = self._seg_d(x, z, pa_[0], pa_[1], pb_[0], pb_[1]) > TRANS_RT_OFF_M
                if ch_ or off_:
                    nr_ = self.trans_route(i, st, t, now, x, z, cx, cz, take=1.0)
                    if nr_ is not None and ch_ and not off_:   # the AA map changed: keep the current route unless the new one is TRANS_RT_HYST cheaper on the new map (no side flips)
                        G_ = self._rtg[t][1]; pts_ = [(x, z)] + list(ro_["wps"][ro_["k"]:]); ex_, ez_ = ro_["wps"][-1]; ux_, uz_ = ro_["dir"]
                        oc_ = sum(trans_seg_cost(G_, a_[0], a_[1], b_[0], b_[1]) for a_, b_ in zip(pts_, pts_[1:])) + trans_seg_cost(G_, ex_, ez_, cx, cz) + trans_seg_cost(G_, cx, cz, cx + ux_ * TRANS_THRU_M, cz + uz_ * TRANS_THRU_M) + (TRANS_RT_EDGE_PEN if self.box_ray(cx, cz, ux_, uz_) < ro_["need"] + 50.0 else 0.0)
                        if nr_["cost"] > (1.0 - TRANS_RT_HYST) * oc_: ro_["sig"] = nr_["sig"]; nr_ = None; self.ctx.inc("air_trans_replan_kept")
                    elif nr_ is None:   # s8t326 review: no route worth flying from here (or no entry)
                        if off_: tr["route_done"] = True; tr["dir"] = None; self.ctx.inc("air_trans_replan_none_off")   # pushed off its leg -> the v59z172 run-in from here
                        else: ro_["sig"] = aa_sig(self.aa_map(t, now)); self.ctx.inc("air_trans_replan_none_kept")   # AA changed but no better route: keep this one
                    if tr.get("route_done"): pass
                    elif nr_ is not None:
                        tr["route"] = ro_ = nr_; self.ctx.inc("air_trans_replan_" + ("aa" if ch_ else "off"))
                        if self.ctx.stats.get("trans_leg_log", 0) < 40:
                            self.ctx.inc("trans_leg_log"); self.ctx.log(f"TRANSPORT bot{i} {W['name']} re-plans its route to {nm} ({'the AA it knows changed' if ch_ else 'off its leg'}): via {[(round(q[0]), round(q[1])) for q in ro_['wps']]}, known AA {ro_['nth']}")
            r_ = self.rep.get(i); vx_, vz_ = (r_["vx"], r_["vz"]) if r_ and not r_.get("off") and "vx" in r_ else (W.get("vx") or 0.0, W.get("vz") or 0.0)
            while ro_["k"] < len(ro_["wps"]):
                wx_, wz_ = ro_["wps"][ro_["k"]]; dw_ = math.hypot(wx_ - x, wz_ - z)
                if dw_ < TRANS_VIA_REACH_M or (dw_ < 2.0 * TRANS_VIA_REACH_M and vx_ * (wx_ - x) + vz_ * (wz_ - z) < 0.0): ro_["k"] += 1; self.ctx.inc("air_trans_wp")
                else: break
            if tr.get("route_done") or ro_["k"] >= len(ro_["wps"]) or now - ro_["t0"] > ro_["tmax"] or now > tr.get("rt_cap", 1e18):   # s8t326 review: rt_cap / ended by the re-plan
                ended_ = tr.get("route_done"); tr["route_done"] = True; ux_, uz_ = ro_["dir"]
                if ended_: pass   # the re-plan above already set the v59z172 run-in (dir None)
                elif ro_["k"] >= len(ro_["wps"]): tr["dir"] = (ux_, uz_); tr["sign"] = 1.0; tr["ray"] = self.box_ray(cx, cz, ux_, uz_); tr["need"] = ro_["need"]; self.ctx.inc("air_trans_route_done")
                else: tr["dir"] = None; self.ctx.inc("air_trans_route_timeout" if now - ro_["t0"] > ro_["tmax"] else "air_trans_route_cap")
            else:
                wx_, wz_ = ro_["wps"][ro_["k"]]; hy = max(self.floor(wx_, wz_), self.floor(x, z)) + TRANS_H
                st["why"] = f"transport route to {nm} waypoint {ro_['k'] + 1}/{len(ro_['wps'])} ({wx_:.0f},{wz_:.0f})"; gx_, gz_ = self.trans_turn(i, st, x, z, wx_, wz_)
                self.fly(i, st, 2, (gx_, hy, gz_), CAP_SPD, 80.0, CLIMB_DEG, 50.0, now=now); self.ctx.inc("air_trans_route_ticks"); return True
        vi_ = tr.get("via")
        if vi_ is not None and not tr.get("via_done"):   # v59z180 FLANK LEG: to the via point first, then the run-in from there
            dv_ = math.hypot(vi_[0] - x, vi_[1] - z)
            if dv_ < TRANS_VIA_REACH_M or now - tr["t0"] > TRANS_VIA_S:
                tr["via_done"] = True; tr["dir"] = None; self.ctx.inc("air_trans_via_" + ("reached" if dv_ < TRANS_VIA_REACH_M else "timeout"))
            else:
                hy = max(self.floor(vi_[0], vi_[1]), self.floor(x, z)) + TRANS_H
                st["why"] = f"transport flank leg to {nm} via ({vi_[0]:.0f},{vi_[1]:.0f}) ({dv_:.0f} m)"; gx_, gz_ = self.trans_turn(i, st, x, z, vi_[0], vi_[1])
                self.fly(i, st, 2, (gx_, hy, gz_), CAP_SPD, 80.0, CLIMB_DEG, 50.0, now=now); self.ctx.inc("air_trans_via_ticks"); return True
        if tr["dir"] is None:
            # v59z172 PASS LINE vs THE EDGE GUARD (sim 21:39 FACT [V sim log]: 'AIREDGE bot9 c47 at (998,834) 834 m from the edge ... (crossing in 16 s), was
            # FLYTO (transport run-in to axis_airport (320 m))' -> 'MISSED axis_airport: closest 240 m': a heavy plane's guard distance (turn radius at 30 deg
            # + AIR_EDGE_LAG + margin, ~760 m at 50 m/s) exceeds the distance of V3_Complex 443 m / axis_airport 526 m from the south edge, so a run-in
            # toward that edge is turned away before the point; [V code] the old 'end too near the edge' +10 never applied - pass_len is >= 230 > 210).
            # RULE [D]: the pass DIRECTION d (start side -> point -> end) is one of 24 headings whose ray from the point to the guard box is at least the
            # guard distance + TRANS_TURN_M + 30 m (the plane reaches its pass end before the guard would turn it) and with TRANS_LA_M + AIR_EDGE_M of
            # room on the start side; among those the least AA exposure + TRANS_ALIGN_W x (1 - cos) of the turn from the plane's bearing to the point
            # (already lined up = on the start side); none -> the longest ray. [offline sim: an entry point at the guard distance inside every edge
            # found none for most lines on Mimoyecques (2 of 5 cases never got a good pass) - not used]
            aa = self.aa_threats(t, now); bh = None
            r_ = self.rep.get(i); vh0_ = math.hypot(r_["vx"], r_["vz"]) if r_ and not r_.get("off") and "vx" in r_ else (W.get("speed") or 0.0)
            need_ = self.edge_need_m(st, max(45.0, vh0_)); px_, pz_ = cx - x, cz - z; pn_ = math.hypot(px_, pz_) or 1.0
            for k in range(24):
                a = math.radians(15.0 * k); ux, uz = math.sin(a), math.cos(a); ex = 0.0
                for ax, az, w in aa:
                    px, pz = ax - cx, az - cz; s_ = max(-TRANS_PASS_M, min(TRANS_PASS_M, px * ux + pz * uz))
                    ex += w * max(0.0, 1.0 - math.hypot(px - s_ * ux, pz - s_ * uz) / TRANS_AA_M)
                ray_ = self.box_ray(cx, cz, ux, uz)
                if ray_ < need_ + TRANS_TURN_M + 30.0: ex += 100.0 + (need_ + TRANS_TURN_M + 30.0 - ray_) / 10.0   # the guard would turn it before the end
                if self.box_ray(cx, cz, -ux, -uz) < TRANS_LA_M + (AIR_EDGE_M if self.bnd is None else -50.0): ex += 50.0   # no room on the start side to line up
                ex += TRANS_ALIGN_W * (1.0 - (ux * px_ + uz * pz_) / pn_)
                if bh is None or ex < bh[0]: bh = (ex, (ux, uz), ray_)
            tr["dir"] = bh[1]; tr["sign"] = 1.0; tr["ray"] = bh[2]; tr["need"] = need_
            if bh[0] >= 50.0: self.ctx.inc("air_trans_line_tight")
        ux, uz = tr["dir"]; sg = tr["sign"]
        L_ = max(TRANS_TURN_M + 30.0, min(TRANS_PASS_M, tr.get("ray", 1e9) - tr.get("need", 0.0))); ex_, ez_ = cx + sg * ux * L_, cz + sg * uz * L_   # v59z172: the end before the guard distance
        dpt = math.hypot(cx - x, cz - z)
        # v59z172 THROUGH THE POINT (USER 21:24 quick test: 'The passengers did not seem to be paradropping despite making a couple passes over the map
        # and capturable flags'. FACTS [V bf42brain.log]: 'TRANSPORT bot3 C47 pass 1 over V3_Complex done' 21:22:52 at (598,482) = 388 m from the point,
        # pass 2 at (1259,596) = 315 m; no PARADROP line (passengers bail within PARA_DROP_M 100 m flying toward the point, or TRANS_OVER_M 40 m);
        # [V code] each pass flew straight at the pass END beyond the point - from the side (after the climb-out, a turn-back or an AIRAVOID dodge) that
        # line cuts the corner, ~300 m past the point on pass 1). RULE [D]: a pass has an 'in' leg first - straight at the point, aiming TRANS_THRU_M
        # beyond it (no arrival behaviour at the target), when the edge guard leaves room past the point that way; else pursuit of the pass line
        # TRANS_LA_M ahead (a straight run would be turned away before the point) - until the plane is over the point (TRANS_OVER_M) or the point
        # falls behind after it had turned toward it (a miss, logged); then the 'out' leg to the pass end (or a guard turn begun on it = the end).
        # A target > 100 deg behind is turned toward on the side away from the edges (trans_turn). Passengers bail within TRANS_JUMP_M toward it.
        if tr.get("leg", "in") == "in":
            r_ = self.rep.get(i)
            vx_, vz_ = (r_["vx"], r_["vz"]) if r_ and not r_.get("off") and "vx" in r_ else (W.get("vx") or 0.0, W.get("vz") or 0.0)
            vh_ = math.hypot(vx_, vz_); dot_ = vx_ * (cx - x) + vz_ * (cz - z)
            qx_, qz_ = (cx - x) / max(1.0, dpt), (cz - z) / max(1.0, dpt)
            direct_ = self.box_ray(cx, cz, qx_, qz_) >= tr.get("need", 0.0) + 50.0   # straight through from here leaves the guard room past the point
            if vh_ > 5.0 and dot_ > 0.7 * vh_ * dpt: tr["appr"] = True   # running in (a miss counts only after this; offline sim: direct-only left a 46 m line pass
            #   unrecognised and the run-in then aimed back at the point behind the plane - a short-way turn toward the edge)
            tr["dmin"] = min(tr.get("dmin", 1e9), dpt); tr.setdefault("leg_t", now)
            if dpt <= TRANS_OVER_M or (tr.get("appr") and vh_ > 5.0 and dot_ <= 0.0) or now - tr["leg_t"] > TRANS_LEG_S:
                over_ = tr["dmin"] <= TRANS_JUMP_M; self.ctx.inc("air_trans_over" if over_ else "air_trans_miss")
                if self.ctx.stats.get("trans_leg_log", 0) < 40:
                    self.ctx.inc("trans_leg_log")
                    self.ctx.log(f"TRANSPORT bot{i} {W['name']} {'over' if over_ else 'MISSED'} {nm}: closest {tr['dmin']:.0f} m"
                                 f"{'' if now - tr['leg_t'] <= TRANS_LEG_S else ' (leg time limit)'}, aboard besides the pilot {max(0, len(W.get('crew') or []) - 1)}")
                tr["leg"] = "out"; tr["eg0"] = st.get("edge_dir") is not None   # a guard turn already running does not end the pass
            else:
                s_p = (x - cx) * ux + (z - cz) * uz   # along the pass direction (negative = before the point)
                if direct_: gx_, gz_ = cx + qx_ * TRANS_THRU_M, cz + qz_ * TRANS_THRU_M; self.ctx.inc("air_trans_direct_ticks")
                else:   # that way the guard would turn it before the point: pursue the pass line, TRANS_LA_M ahead of the plane's place on it
                    if s_p > 0.0 and not tr.get("redir"):   # beyond the point on this line (a dodge / guard turn): pick the line again once
                        tr["redir"] = True; tr["dir"] = None; self.ctx.inc("air_trans_redir")
                        return self.transport_fly(i, b, W, st, x, y, z, t, now, _d) if _d < 1 else True
                    ls_ = max(0.0, self.box_ray(cx, cz, -ux, -uz) - AIR_EDGE_M)
                    s_t = max(-ls_, min(TRANS_THRU_M, s_p + TRANS_LA_M)) if s_p <= 0.0 else -min(ls_, TRANS_LA_M)   # still beyond: back to the start side
                    gx_, gz_ = cx + ux * s_t, cz + uz * s_t; self.ctx.inc("air_trans_line_ticks")
                hy = max(self.floor(cx, cz), self.floor(x, z)) + TRANS_H
                st["why"] = f"transport run-in to {nm} ({dpt:.0f} m)"; gx_, gz_ = self.trans_turn(i, st, x, z, gx_, gz_)
                self.fly(i, st, 2, (gx_, hy, gz_), CAP_SPD, 80.0, CLIMB_DEG, 50.0, now=now); return True
        if tr.get("leg") == "out" and tr.get("eg0") and st.get("edge_dir") is None: tr["eg0"] = False   # that turn is over
        eg_turn_ = tr.get("leg") == "out" and st.get("edge_dir") is not None and not tr.get("eg0")   # v59z172: a guard turn begun on the way out = the pass end
        if eg_turn_: self.ctx.inc("air_trans_pass_edge")
        if math.hypot(ex_ - x, ez_ - z) < TRANS_TURN_M or eg_turn_:   # end of a pass: turn back over the point (the line is re-chosen: AA may have moved)
            tr["sign"] = -sg; tr["passes"] += 1; tr["dir"] = None; self.ctx.inc("air_trans_pass")
            for k_ in ("leg", "appr", "dmin", "leg_t", "eg0", "redir"): tr.pop(k_, None)   # v59z172: the next pass starts with its run-in
            if tr["passes"] <= 20 or tr["passes"] % 10 == 0: self.ctx.log(f"TRANSPORT bot{i} {W['name']} pass {tr['passes']} over {nm} done, AA danger {self.aa_danger(t, now, cx, cz):.2f}, aboard besides the pilot {max(0, len(W.get('crew') or []) - 1)}")
            if _d < 1: return self.transport_fly(i, b, W, st, x, y, z, t, now, _d + 1)
        hy = max(self.floor(cx, cz), self.floor(ex_, ez_), self.floor(x, z)) + TRANS_H
        st["why"] = f"transport pass over {nm} ({dpt:.0f} m)"; ex_, ez_ = self.trans_turn(i, st, x, z, ex_, ez_)
        self.fly(i, st, 2, (ex_, hy, ez_), CAP_SPD, 80.0, CLIMB_DEG, 50.0, now=now); return True
    def trans_groups(self):
        """v59z136: {spawn group id: transport template} from the vehicles' own SpawnPoints (the mod chain's Objects.rfa, read by the sub module)"""
        if "_tg" in self.__dict__: return self._tg
        out = {}; sb = getattr(self.nv, "sub", None); ot = getattr(sb, "ot", None) or {}; lv = getattr(sb, "lv", None) or {}
        for k, d in (self.crew.vdata or {}).items():
            if (d or {}).get("vtype") not in PLANE_TYPES or not self.is_transport({"name": k}): continue
            seen = set(); stack = [(k, 0)]
            while stack:
                n, dp = stack.pop(); t_ = ot.get(n)
                if t_ is None or dp > 10 or n in seen: continue
                seen.add(n)
                if t_["type"] == "spawnpoint":
                    for g in ([t_["group"]] if t_["group"] is not None else []) + list((lv.get(n) or {}).values()): out[g] = k
                stack.extend((c, dp + 1) for c in t_["kids"])
        self._tg = out; self.ctx.log(f"TRANSPORT spawn groups {out or 'none'} ({len(ot)} templates read)"); return out
    def spawn_opt(self, i, t, cp, groups, now):
        """v59z136 spawnsel: -> (cost m, group, (x, z), why) for bot i spawning on an own transport flying near point cp, else None"""
        tg = self.trans_groups()
        if not tg or cp is None: return None
        if self.__dict__.get("_as_off"): return None
        park_ = self.park_pilot_opt(i, t, tg, groups, now)   # v59z162: a parked transport with nobody in it -> spawn as its pilot
        c = (self.crew.cp_list() or {}).get(cp)
        if c is None or not self.chute_ok(i, t): return park_
        best = None
        for W in self.veh.v.values():
            n_ = (W.get("name") or "").lower()
            g = next((g_ for g_, k_ in tg.items() if k_ == n_ and (groups.get(g_) or {}).get("team") == t and (groups.get(g_) or {}).get("ok")), None)
            if g is None or not self.veh.alive(W) or W.get("vtype") not in PLANE_TYPES: continue
            if self.crew.own_team(W) != t or (W.get("speed") or 0.0) < 15.0: continue
            h_ = (W.get("y") or 0.0) - self.floor(W["x"], W["z"])
            if h_ < PARA_LO + 40.0: continue
            lx_, lz_ = self.land_xz(W, h_); dd = math.hypot(lx_ - c[0], lz_ - c[1])   # v59z178: where a man spawned now would land (was the plane's own position)
            # v59z160 (USER Mimoyecques 2026-11-22: 'Bots don't seem to spawn into the C47 whilst it is in the air'. FACTS [V log]: the C47 flew
            # 00:40:19-00:42:46 with passes over axis_airport / calais_neutral; 2 air-drop picks in 31 Allied spawn picks, both in the last 40 s
            # (outcome not seen: the brain stopped 00:42:46); vehicle spawns cost 67-82 against an air drop's >= TRANS_SPAWN_OVER_M): the point
            # the pilot circles (transport_fly 'trans' cp) is reached on every pass -> distance 0 for it, and that drop beats vehicle options
            # (spawnsel 'tgt'); pending air spawns per transport are capped at its free seats (players spawn seated) [D]
            tcp_ = next((sp_.get("trans", {}).get("cp") for sp_ in self.st.values() if sp_.get("root") == W["root"]), None)
            tgt_ = tcp_ == cp
            # v59z178 (FACT [V log]: 17 of 19 air spawns fell out at once - 'SPAWNAIR ... in the air' 13-58 s after the pick - wherever the plane was:
            # landed 102-654 m from the point; v59z160's 'distance 0 for the point the pilot circles' assumed seated spawns): offered only while a
            # man spawned now would land within TRANS_SPAWN_LAND_M of the point; spawnsel drops a standing air pick that stops being so (air_pick_good)
            if dd > TRANS_SPAWN_LAND_M: continue
            pend_ = sum(1 for aj_ in (self.__dict__.get("_aj") or {}).values() if aj_.get("root") == W["root"] and now - aj_["t"] < TRANS_SPAWN_HOLD_S)
            if pend_ + len(W.get("crew") or []) + len(W.get("pcrew") or []) >= len(self.crew.seats(W)): self.ctx.inc("trans_spawn_full"); continue
            if best is None or (not best[3] and tgt_) or (best[3] == tgt_ and dd < best[0]): best = (dd, g, W, tgt_)
        if best is None: return park_
        dd, g, W, tgt_ = best
        return (dd + TRANS_SPAWN_OVER_M, g, (W["x"], W["z"]), f"air drop from {W['name']} {dd:.0f} m from {cp}{' (its target point)' if tgt_ else ''} at h {(W.get('y') or 0.0) - self.floor(W['x'], W['z']):.0f} m", tgt_, W["root"])
    def park_pilot_opt(self, i, t, tg, groups, now):
        """v59z162 (USER Mimoyecques 2026-11-22 03:12 test: 'The first C47 took off. the second did not seem to take off'. FACTS [V bf42brain.log]: the
        first C47 crew spawned seated, linked by DLL v105c SEATLINK, sortie START 03:12:31; its pilot died 03:12:38 at (1054,1620) spd 19 in the same
        second as the Goblin pilot bot1 16 m away at spd 43 (collision on the take-off roll). The respawned C47 stood empty at (1010,1645) until the end
        (03:15:05), no BOARD for it: every Allied respawn picked land group 9, 750+ m away, and spawn_opt offered a transport only while flying
        (speed >= 15, drop height). [V v59z160 notes]: a dead bot that respawned at the C47 group took its cockpit; DLL v105c/d link a bot seated at
        spawn as a brain bot): an own transport plane parked (speed < 1, near the ground) with nobody aboard and nobody walking to its driver seat
        -> (cost TRANS_SPAWN_OVER_M, its spawn group, position, why, True, root) for ONE bot at a time (pending pilot jobs held TRANS_SPAWN_HOLD_S) [D]"""
        for W in self.veh.v.values():
            n_ = (W.get("name") or "").lower()
            g = next((g_ for g_, k_ in tg.items() if k_ == n_ and (groups.get(g_) or {}).get("team") == t and (groups.get(g_) or {}).get("ok")), None)
            if g is None or not self.veh.alive(W) or W.get("vtype") not in PLANE_TYPES or not self.is_transport(W): continue
            if W.get("crew") or W.get("pcrew") or (W.get("speed") or 0.0) > 1.0 or self.crew.own_team(W) not in (t, None): continue
            if (W.get("y") or 0.0) - self.floor(W["x"], W["z"]) > PARK_H_M: continue
            if any(aj_.get("root") == W["root"] and now - aj_["t"] < TRANS_SPAWN_HOLD_S for aj_ in (self.__dict__.get("_aj") or {}).values()): continue
            if any(p_ and p_.get("state") == "BOARD" and p_.get("root") == W["root"] and p_.get("seat") == "driver" for p_ in self.ctx.plan.values()): continue
            self.ctx.inc("trans_spawn_park_pilot")
            return (TRANS_SPAWN_OVER_M, g, (W["x"], W["z"]), f"pilot spawn into the parked {W['name']} (nobody aboard)", True, W["root"])
        return None
    def trans_seat_opt(self, i, t, groups, now):
        """v59z173 (spawnsel, island base cut off by water and no free ride there): an own transport plane, alive, with a free seat after the pending
        air spawns - flying first, then parked - and its usable spawn group -> (group, W) or None (the game seats a soldier spawned at that group)"""
        tg = self.trans_groups()
        if not tg or self.__dict__.get("_as_off"): return None
        best = None
        for W in self.veh.v.values():
            n_ = (W.get("name") or "").lower()
            g = next((g_ for g_, k_ in tg.items() if k_ == n_ and (groups.get(g_) or {}).get("team") == t and (groups.get(g_) or {}).get("ok")), None)
            if g is None or not self.veh.alive(W) or W.get("vtype") not in PLANE_TYPES or self.crew.own_team(W) not in (t, None): continue
            pend_ = sum(1 for aj_ in (self.__dict__.get("_aj") or {}).values() if aj_.get("root") == W["root"] and now - aj_["t"] < TRANS_SPAWN_HOLD_S)
            if pend_ + len(W.get("crew") or []) + len(W.get("pcrew") or []) >= len(self.crew.seats(W)): continue
            fly_ = (W.get("speed") or 0.0) >= 15.0
            if best is None or (fly_ and not best[2]): best = (g, W, fly_)
        return (best[0], best[1]) if best else None
    def air_pick_good(self, i, now):
        """v59z178: -> False when bot i's standing air-spawn pick (air_job) would now drop it more than TRANS_SPAWN_LAND_M from its point (plane gone,
        landed, parked, or elsewhere on its circuit); True otherwise (no air pick, a parked-pilot pick, or still good)"""
        aj = (self.__dict__.get("_aj") or {}).get(i)
        if aj is None or aj.get("root") is None or now - aj["t"] < 1.0: return True
        W = self.veh.v.get(aj["root"]); c = (self.crew.cp_list() or {}).get(aj.get("cp"))
        if W is None or not self.veh.alive(W): return False
        if (W.get("speed") or 0.0) < 15.0: return (W.get("y") or 0.0) - self.floor(W["x"], W["z"]) <= PARK_H_M   # a parked-pilot pick stays; a slow plane in the air does not
        if c is None: return True
        h_ = (W.get("y") or 0.0) - self.floor(W["x"], W["z"]); lx_, lz_ = self.land_xz(W, h_)
        return h_ >= PARA_LO + 40.0 and math.hypot(lx_ - c[0], lz_ - c[1]) <= TRANS_SPAWN_LAND_M
    def air_job(self, i, cp, sol, now, root=None):
        self.__dict__.setdefault("_aj", {})[i] = dict(cp=cp, sol=sol, t=now, root=root); self.ctx.inc("trans_spawn_pick")
    def fall_check(self, i, b, now):
        """v59z136: every brain bot each tick - the outcome of an air spawn; a soldier on foot falling > FALL_VY m/s, >= PARA_LO m up -> para_step"""
        aj = (self.__dict__.get("_aj") or {}).get(i); sol = b.get("sol"); seated = b.get("veh") not in (None, "0x00000000", "0")
        if aj is not None and sol is not None and sol != aj["sol"]:   # this bot's first sight after the air-spawn pick
            self._aj.pop(i, None); x_, y_, z_ = b.get("x"), b.get("y"), b.get("z")
            h_ = (y_ - self.floor(x_, z_, b.get("terr"))) if (x_ is not None and y_ is not None) else -1.0
            W_ = self.crew.vehicle_of_bot(i) if seated else None
            ok_ = (W_ is not None and W_.get("vtype") in PLANE_TYPES and "seated in " + W_["name"]) or (not seated and h_ >= 20.0 and f"in the air h {h_:.0f} m")
            a_ = self.__dict__.setdefault("_as", [0, 0]); a_[0] += 1; a_[1] += 1 if ok_ else 0
            self.ctx.inc("trans_spawn_" + ("ok" if ok_ else "bad"))
            self.ctx.log(f"SPAWNAIR bot{i} spawned for {aj['cp']} {now - aj['t']:.0f} s after the pick: {ok_ or ('seated in ' + str(b.get('veh')) if seated else f'on foot h {h_:.0f} m')} at ({x_ or 0:.0f},{y_ or 0:.0f},{z_ or 0:.0f}) - air spawns {a_[1]}/{a_[0]} good")
            if ok_ and not seated: self.__dict__.setdefault("_fcp", {})[i] = (aj["cp"], now)
            if a_[0] >= TRANS_SPAWN_TRY and a_[1] == 0 and not self.__dict__.get("_as_off"):
                self._as_off = True; self.ctx.log(f"SPAWNAIR off for this round: {a_[0]} air spawns, none seen in the air or seated")
        fy = self.__dict__.setdefault("_fy", {})
        if seated or i in self.para or b.get("y") is None: fy.pop(i, None); return
        p = fy.get(i); fy[i] = (now, b["y"], sol)
        if p is None or p[2] != sol or not (0.05 <= now - p[0] <= 3.0): return   # (a far bot may be ticked < 1 /s)
        vy = (b["y"] - p[1]) / (now - p[0])
        if vy > -FALL_VY: return
        hh = b["y"] - self.floor(b["x"], b["z"], b.get("terr")); t = self.crew.team(i)
        if hh < PARA_LO or t not in (1, 2): return
        if not self.chute_ok(i, t):
            self.ctx.inc("para_fall_nochute"); nf_ = self.__dict__.setdefault("_nfl", {})
            if i not in nf_ and len(nf_) < 20: nf_[i] = now; self.ctx.log(f"PARAFALL bot{i} falling {vy:.0f} m/s at h {hh:.0f} m - its kit has no parachute")
            return
        fc = (self.__dict__.get("_fcp") or {}).pop(i, None); cpd = self.crew.cp_list() or {}
        nm = fc[0] if (fc and now - fc[1] < 30.0 and fc[0] in cpd) else None
        if nm is None:   # v59z186: just out of an 'ejair' plane -> that drop's point
            up_ = self.ua_point(b, now)
            if up_ is not None and up_[0] in cpd: nm = up_[0]; self.ctx.inc("para_fall_ua")
        if nm is None:
            pts = [q for q in self.drop_points(t, now, 99) if math.hypot(q[1][0] - b["x"], q[1][1] - b["z"]) < TRANS_SPAWN_M]
            nm = min(pts, key=lambda q: math.hypot(q[1][0] - b["x"], q[1][1] - b["z"]))[0] if pts else None
        self.para[i] = dict(t0=now, sol=sol, opened=None, tries=0, y=None, vy=vy, tl=now, use_t=now, h0=hh, root=None, tpl="fall", n=0, op=None)
        if nm is not None:
            c = cpd[nm]; self.para[i].update(cp=nm, c=(c[0], c[1]), bail_xz=(b["x"], b["z"])); self.ctx.__dict__.setdefault("para_obj", {})[i] = (nm, now + PARA_HOLD_S)
        self.ctx.inc("para_fall")
        self.ctx.log(f"PARAFALL bot{i} on foot falling {vy:.0f} m/s at h {hh:.0f} m ({b['x']:.0f},{b['y']:.0f},{b['z']:.0f}) -> parachute" + (f", objective {nm}" if nm else ""))
    def passenger(self, i, b, W, now):
        """v59z136: a bot in a plane's passenger seat -> True when it bails out now over a prioritized point (para_step does the rest)"""
        if i in self.para: return True
        if self.is_heli(W):   # s8t418 HELI: men leave a helicopter on the ground, never by parachute
            from . import heli as _heli
            return _heli.passenger(self, i, b, W, now)
        if (self.__dict__.get("_aj") or {}).get(i): self.fall_check(i, b, now)   # the air-spawn outcome of a bot the game seated
        t = self.crew.team(i)
        if t not in (1, 2) or W.get("vtype") not in PLANE_TYPES: return False
        if PAX_JUMP and self.is_transport(W): return self.pax_jump(i, b, W, t, now)   # v59z227 (rules at PAX_JUMP)
        x, z = W["x"], W["z"]; h = (W.get("y") or 0.0) - self.floor(x, z)
        if h < PARA_LO + 30.0 or (W.get("speed") or 0.0) < 15.0: return False
        pts = self.drop_points(t, now)
        drv = self.crew.driver_of(W); tst = self.st.get(drv) if drv is not None else None
        if tst and tst.get("trans") and all(q[0] != tst["trans"]["cp"] for q in pts):
            cpd = self.crew.cp_list() or {}; nm_ = tst["trans"]["cp"]
            if nm_ in cpd: pts.append((nm_, cpd[nm_], 0.0))
        # v59z178 (USER 2026-11-24: 'Bots should prioritize bailing out over enemy/contested points and be less likely to bail out over uncontested
        # ground. A number of times, bots bailed out long distances away from enemy points'. FACT [V log]: 16 PARADROP landings 88-195 m from the
        # point (drift 52-140 m under an early chute), air spawns 102-654 m): out when the PREDICTED landing spot (land_xz: free fall with the
        # plane's speed, chute at PARA_OPEN_H) is within max(TRANS_LAND_M, the point's radius) of a top attack point, or at its closest to it on
        # this pass (moving away again) within TRANS_LAND_MAX_M [D]
        lx, lz = self.land_xz(W, h); dl_ = self.__dict__.setdefault("_dl", {})
        for nm, c, pr in pts:
            dh = math.hypot(c[0] - x, c[1] - z); dl = math.hypot(c[0] - lx, c[1] - lz)
            pv_ = dl_.get((i, nm)); dl_[(i, nm)] = (dl, now)
            past_ = pv_ is not None and now - pv_[1] < 1.0 and dl > pv_[0] + 0.5 and pv_[0] <= TRANS_LAND_MAX_M
            if DROPSIDE_ON: past_ = dl <= TRANS_LAND_MAX_M and self.abeam(W, c, lx, lz)   # s8t440
            if not (dl <= max(TRANS_LAND_M, c[2] if len(c) > 2 else 0.0) or past_): continue
            if not self.side_ok(lx, lz, c): self.ctx.inc("trans_pax_wait_side"); continue
            if not self.drop_dry(W, c, lx, lz): self.ctx.inc("trans_pax_wait_land"); continue   # v59z190: over land only (facts at PARA_COAST_M)
            if not self.chute_ok(i, t): self.ctx.inc("trans_pax_nochute"); return False
            self.ctx.send(f"use {i}"); self.ctx.inc("trans_pax_bail")
            self.para[i] = dict(t0=now, sol=b.get("sol"), opened=None, tries=0, y=None, vy=0.0, tl=now, use_t=now, h0=h, root=W["root"], tpl=W.get("name"), n=0, op=None, cp=nm, c=(c[0], c[1]), bail_xz=(x, z))
            self.ctx.__dict__.setdefault("para_obj", {})[i] = (nm, now + PARA_HOLD_S)
            self.ctx.log(f"PARADROP bot{i} out of {W['name']} over {nm} ({dh:.0f} m from it, predicted landing {dl:.0f} m from it{' - closest on this pass' if past_ else ''}) at h {h:.0f} m, speed {W.get('speed', 0.0):.0f} m/s - its objective for {PARA_HOLD_S:.0f} s")
            return True
        return False
    def bail_now(self, i, b, W, now, why):
        """v59z187 ORDERED BAIL-OUT (USER 2026-11-25 00:14 test: 'Bots don't bail out when I tell them to bail out. This is especially noticeable on the
        C47'. FACTS [V bf42brain.log]: 00:19:16 'CMD PLAYER BAIL_OUT: 4 bot(s) [12, 20, 36, 41] leave the player's C47' -> no 'use' for them; they left
        at 00:19:18 by the burning rule (SEATEXIT 'vehicle health 5.4 %'); 00:21:02 BAIL_OUT for bots 3 / 8 / 28 / 30 -> they jumped at 00:21:07 by
        the brain's own drop plan (PARADROP 'closest on this pass'). [V code]: crew.request_exit is served only by crew.step (land vehicle seats);
        plane and landing-craft seats run in naval's craft step, which never read it). Bot i leaves plane W now: 'use', then para_step (low chute,
        fall steered) toward the own drop point nearest the predicted landing within TRANS_SPAWN_M, if any -> True when it jumped [D]"""
        if i in self.para: return True
        t = self.crew.team(i)
        if not self.chute_ok(i, t): self.ctx.inc("para_order_nochute"); return False
        x, z = W["x"], W["z"]; h = (W.get("y") or 0.0) - self.floor(x, z)
        pax_ = PAX_JUMP and self.is_transport(W) and self.crew.driver_of(W) != i   # v59z227: a transport passenger lands where the measured carry puts him (land_pax)
        if pax_: hg_ = (W.get("y") or 0.0) - self.gnd(x, z); L_ = self.land_pax(W, hg_, now); lx, lz = L_[0], L_[1]
        else: lx, lz = self.land_xz(W, h)
        cpd = self.crew.cp_list() or {}
        pts = [q for q in self.drop_points(t, now, 99) if q[0] in cpd and math.hypot(q[1][0] - lx, q[1][1] - lz) < TRANS_SPAWN_M]
        nm = min(pts, key=lambda q: math.hypot(q[1][0] - lx, q[1][1] - lz))[0] if pts else None
        self.ctx.send(f"use {i}"); self.ctx.inc("para_order_bail")
        self.para[i] = dict(t0=now, sol=b.get("sol"), opened=None, tries=0, y=None, vy=0.0, tl=now, use_t=now, h0=h, root=W["root"], tpl=W.get("name"), n=0, op=None, bail_xz=(x, z))
        if pax_: self.para[i].update(c=(lx, lz), pax=(hg_, L_[2], L_[3]))   # v59z227: steered (to its point below, else to that landing) as the jumps the carry was measured on
        if nm is not None:
            c = cpd[nm]; self.para[i].update(cp=nm, c=(c[0], c[1])); self.ctx.__dict__.setdefault("para_obj", {})[i] = (nm, now + PARA_HOLD_S)
        self.ctx.log(f"PARADROP bot{i} out of {W['name']} on {why} at h {h:.0f} m, speed {W.get('speed', 0.0):.0f} m/s"
                     + (f" - predicted landing {math.hypot(cpd[nm][0] - lx, cpd[nm][1] - lz):.0f} m from {nm}, its objective for {PARA_HOLD_S:.0f} s" if nm else " - no own drop point near the landing"))
        return True
    def burn_left(self, b, W):
        """v59z188: seconds until burning plane W is destroyed = HP left / the data's hpLostWhileCriticalDamage (crit_loss), None when unknown"""
        d = self.crew.data(W) or {}; hp = d.get("hp"); cl = d.get("crit_loss"); fr = self.frac(b, W)
        if not hp or not cl or fr is None: return None
        return max(0.0, fr * hp / cl)
    def burn_stay(self, i, b, W, now):
        """v59z188 SHOT-DOWN PLANES HEAD FOR LAND (USER 2026-11-25: fix 'Shot-down pilots bail out over the sea instead of steering for land first'.
        FACTS [V bf42brain.log 00:15:55]: 'SEATEXIT bot5 leaves .. vehicle health 17.0 % (burning below 26 %)' - the Ho229 pilot left at h 64 m over the
        sea, swam 101 s; bot20 (AW52) the same at h 52 m; [V code] bf42brain seat_exit_tick fires at critical / hp + 0.5 % for every vehicle, BEFORE
        pilot()'s own burning rule (critical / hp: bail over land / near land, else 'burnhome' toward land or a friendly ship) could act; [V
        vehicles_XPack2.json] burn time from the critical mark 10-13 s (ho229 15 of 60 HP, aw52 / c47 20 of 160 / 250, all 1.5 HP/s)) -> a reason
        string when bot i stays in its burning plane for now (seat_exit_tick skips it), else None: the brain pilot always (pilot() bails / heads for
        land); others while the plane flies over the sea, a jump now would land in the sea, more than BURN_BAIL_S + 1 s of burn is left, and the plane
        is flown home (the player, or the brain pilot in 'burnhome') [D]"""
        if W.get("vtype") not in PLANE_TYPES: return None
        h = (W.get("y") or 0.0) - self.floor(W["x"], W["z"])
        if h < 15.0 or (W.get("speed") or 0.0) < 15.0: return None
        drv = self.crew.driver_of(W)
        if drv == i and i in self.st: return "its brain pilot flies a burning plane to land before the bail"
        tp_ = PAX_JUMP and self.is_transport(W)   # v59z227: a transport passenger's landing = land_pax (the measured carry), not the plane's place / land_xz
        if tp_ and self.pax_dry(self.land_pax(W, (W.get("y") or 0.0) - self.gnd(W["x"], W["z"]), now)): return None
        if tp_ and self.trans_dmg(W, b, now)["rate"] > TRANS_BURN_HIT_F * float((self.crew.data(W) or {}).get("crit_loss") or 1.5): return None   # still being hit: burn_left is no guide
        if not tp_ and self.nv.depth(W["x"], W["z"]) <= 0.0 and not BAIL_CARRY: return None   # s8t361 BAIL_CARRY: over land too, his landing (below) decides
        bl = self.burn_left(b, W)
        if bl is None or bl <= BURN_BAIL_S + 1.0: return None
        lx, lz = self.land_xz(W, h)
        if not tp_ and self.nv.depth(lx, lz) <= 0.0: return None
        pst = self.st.get(drv) if isinstance(drv, int) else None
        hum_ = drv is None and ("H" in (W.get("crew") or []) or self.crew.person_drives(W))   # s8t347 final review: a human player AT THE STICK (not one in the back)   # crew.driver_of never names the player: aboard with no bot driver = he flies it
        if not (hum_ or (pst is not None and pst.get("phase") == "burnhome")): return None
        return f"burning over the sea, {bl:.0f} s of burn left - its pilot heads for land"
    def side_ok(self, lx, lz, c):
        """s8t440 DROPSIDE: no river / inlet between the landing (lx, lz) and the point c (rules at DROPSIDE_ON); s8t441: nor ground that leads nowhere"""
        wo_ = getattr(self.ctx, "wayout", None)
        if wo_ is not None and wo_.bad_landing(lx, lz) and not wo_.bad_landing(c[0], c[1]): self.ctx.inc("trans_pax_wait_shut"); return False
        if not DROPSIDE_ON or getattr(self.nv, "sea", None) is None or self.nv.depth(c[0], c[1]) > 0.0: return True
        d = math.hypot(c[0] - lx, c[1] - lz); n = int(d / 4.0); wet = 0.0
        for k in range(1, n):
            f = k / n
            if self.nv.depth(lx + (c[0] - lx) * f, lz + (c[1] - lz) * f) > DROPSIDE_DEPTH:
                wet += d / n
                if wet > DROPSIDE_WET_M: return False
        return True
    def abeam(self, W, c, lx, lz):
        """s8t440 DROPSIDE: the point c is abeam of / behind the landing (lx, lz) along plane W's track"""
        return (c[0] - lx) * (W.get("vx") or 0.0) + (c[1] - lz) * (W.get("vz") or 0.0) <= 0.0
    def drop_dry(self, W, c, lx, lz):
        """v59z190: a drop for point c may start now - c in the sea (none on land to aim for), or the plane over land and PARA_COAST_M back along its
        track over land too, and the predicted landing (lx, lz) on land"""
        if self.nv.depth(c[0], c[1]) > 0.0: return True
        x, z = W["x"], W["z"]
        if self.nv.depth(x, z) > 0.0 or self.nv.depth(lx, lz) > 0.0: return False
        vx, vz = W.get("vx") or 0.0, W.get("vz") or 0.0; v = math.hypot(vx, vz)
        return v < 1.0 or self.nv.depth(x - vx / v * PARA_COAST_M, z - vz / v * PARA_COAST_M) <= 0.0
    def land_xz(self, W, h):
        """v59z178: where a soldier who leaves plane W (h m up) now lands - free fall carrying PARA_CARRY_F of the plane's ground speed down to
        PARA_OPEN_H (FREE_A m/s2 for FREE_T1 s, then that speed: the player's 2026-11-23 jumps), then PARA_CHUTE_M under the chute [D] [U one jump]"""
        vx, vz = W.get("vx", 0.0) or 0.0, W.get("vz", 0.0) or 0.0; v = math.hypot(vx, vz)
        if v < 1.0: return W["x"], W["z"]
        dz = max(0.0, h - PARA_OPEN_H); d1 = 0.5 * FREE_A * FREE_T1 * FREE_T1
        tf = math.sqrt(2.0 * dz / FREE_A) if dz <= d1 else FREE_T1 + (dz - d1) / (FREE_A * FREE_T1)
        s = PARA_CARRY_F * v * tf + PARA_CHUTE_M
        return W["x"] + vx / v * s, W["z"] + vz / v * s
    # ------------------------------------------------------------------ v59z227 transport passengers (rules at PAX_JUMP)
    def on_map(self, x, z):
        """v59z227: (x, z) inside sea.bin's square - naval.depth answers -99 off the map, but -99 is also land 115 m up (Mimoyecques' V3 hill reads
        -99.7, the lowest -120.8 [V sea.bin]), so the sentinel cannot tell them apart"""
        sd_, ce_ = getattr(self.nv, "side", None), getattr(self.nv, "cell", None)
        w_ = float(sd_ * ce_) if (sd_ and ce_) else float(getattr(self.nv, "world", 0.0) or 0.0)
        return (0.0 <= x < w_ and 0.0 <= z < w_) if w_ > 0.0 else True
    def gnd(self, x, z):
        """v59z227: the ground under (x, z) - the water level, or the terrain where sea.bin says land (depth <= 0: terrain = water - depth)"""
        w = self.nv.water if getattr(self.nv, "ok", False) else 0.0
        if getattr(self.nv, "sea", None) is None or not self.on_map(x, z): return w
        d = self.nv.depth(x, z)
        return w - d if d < 0.0 else w
    def carry_corr(self):
        """v59z227: this round's correction of TRANS_PAX_CARRY - the median (real - table) carry of landed passengers once TRANS_CARRY_LEARN_N have
        landed, capped at +-TRANS_CARRY_LEARN_MAX"""
        c = self.__dict__.get("_carry") or []
        if len(c) < TRANS_CARRY_LEARN_N: return 0.0
        v = sorted(c); return max(-TRANS_CARRY_LEARN_MAX, min(TRANS_CARRY_LEARN_MAX, v[len(v) // 2]))
    def land_pax(self, W, hg, now=None):
        """v59z227: where a transport passenger who jumps now lands -> (lx, lz, ux, uz): the plane (its row moved on by its velocity to now, at most
        1 s) + pax_carry(hg = height over the ground) + carry_corr along its ground track (ux, uz)"""
        vx, vz = W.get("vx") or 0.0, W.get("vz") or 0.0; v = math.hypot(vx, vz)
        if v > 1.0: ux, uz = vx / v, vz / v
        else:
            fx, fz = W.get("fx") or 0.0, W.get("fz") or 0.0; n = math.hypot(fx, fz); ux, uz = (fx / n, fz / n) if n > 1e-6 else (0.0, 1.0)
        dt = min(1.0, max(0.0, now - W["t"])) if (now is not None and W.get("t") is not None) else 0.0
        s = pax_carry(hg) + self.carry_corr()
        return (W["x"] + vx * dt + ux * s, W["z"] + vz * dt + uz * s, ux, uz)
    def pax_dry(self, L):
        """v59z227: the landing L = (x, z, ux, uz) and TRANS_LAND_PAD_M before / after it along the track are land (sea.bin depth <= 0; off the map
        is not; no sea.bin = dry)"""
        if getattr(self.nv, "sea", None) is None: return True
        return all(self.on_map(L[0] + L[2] * k, L[1] + L[3] * k) and self.nv.depth(L[0] + L[2] * k, L[1] + L[3] * k) <= 0.0 for k in (-TRANS_LAND_PAD_M, 0.0, TRANS_LAND_PAD_M))
    def trans_dmg(self, W, b, now):
        """v59z227: transport W's damage state, once per plane and tick -> dict(mode 'ok' | 'fire' (lost >= TRANS_FIRE_F within TRANS_FIRE_S, kept
        TRANS_FIRE_KEEP_S) | 'dmg' (hp <= TRANS_DMG_F), bail (dmg, or fire with the burning mark <= TRANS_BAIL_TLEFT_S away), fr, lost, rate hp/s,
        tleft s, why)"""
        H = self.__dict__.setdefault("_dmgh", {}); rt = W["root"]; q = H.get(rt)
        if q is not None and q["t"] == now: return q["st"]
        if q is None:
            if len(H) > 24:
                for k_ in [k_ for k_, v_ in H.items() if now - (v_["t"] or 0.0) > 60.0]: H.pop(k_, None)
            q = H[rt] = dict(t=None, h=[], fire_t=-1e9, st=None)
        fr = self.frac(b, W) if b is not None else self.veh.frac(W)
        if fr is None: st = dict(mode="ok", bail=False, fr=1.0, lost=0.0, rate=0.0, tleft=1e9, why="hp unknown")
        else:
            h = q["h"]
            if h and fr > h[-1][1] + 0.02: del h[:]; q["fire_t"] = -1e9   # repaired / another plane on this root (roots are reused)
            h.append((now, fr))
            while h and now - h[0][0] > TRANS_FIRE_S: h.pop(0)
            tm_, fm_ = max(h, key=lambda q_: (q_[1], q_[0])); lost = fm_ - fr   # the window's highest hp (its latest time): the loss and how fast it came
            if lost >= TRANS_FIRE_F: q["fire_t"] = now
            hp = float((self.crew.data(W) or {}).get("hp") or 250.0); rate = lost * hp / max(TRANS_RATE_SPAN_S, now - tm_)
            tleft = max(0.0, fr - self.crit(W)) * hp / max(TRANS_RATE_MIN, rate)
            mode = "dmg" if fr <= TRANS_DMG_F else ("fire" if now - q["fire_t"] <= TRANS_FIRE_KEEP_S else "ok")
            st = dict(mode=mode, bail=mode == "dmg" or (mode == "fire" and tleft <= TRANS_BAIL_TLEFT_S), fr=fr, lost=lost, rate=rate, tleft=tleft,
                      why=f"hp {fr:.2f}" + (f", lost {100.0 * lost:.0f} % in {TRANS_FIRE_S:.0f} s" if lost > 0.005 else ""))
        q["t"] = now; q["st"] = st; return st
    def trans_bail_mode(self, W, b, now):
        """v59z227: True while everyone aboard transport W leaves at the first dry landing (trans_dmg 'bail') - naval lets the gunner go too"""
        return bool(PAX_JUMP and self.is_transport(W) and self.trans_dmg(W, b, now)["bail"])
    def trans_pts(self, t, now, own_too=True):
        """v59z227: [(name, (x, z, r), 'cap' | 'own')] every point team t can take (capturable, cp_only) and, own_too, its own points - no commander
        priority needed"""
        cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}
        only_ = getattr(self.ctx, "cp_only", None) or {}; cap_ = getattr(self.crew, "capturable", None); out = []
        for nm, c in cpd.items():
            if own.get(nm) == t:
                if own_too: out.append((nm, c, "own"))
            elif only_.get(nm) in (None, 0, t) and (cap_ is None or nm in cap_): out.append((nm, c, "cap"))
        return out
    def pax_jump(self, i, b, W, t, now):
        """v59z227 TRANSPORT PASSENGER (rules at PAX_JUMP) -> True when bot i jumps now (para_step does the rest)"""
        x, z = W["x"], W["z"]; hg = (W.get("y") or 0.0) - self.gnd(x, z)
        if hg < TRANS_PAX_MIN_H or (W.get("speed") or 0.0) < 15.0: return False
        L = self.land_pax(W, hg, now); dry = self.pax_dry(L); dm = self.trans_dmg(W, b, now)
        drv = self.crew.driver_of(W); tst = self.st.get(drv) if drv is not None else None; tr = (tst or {}).get("trans")
        dl_ = self.__dict__.setdefault("_dl", {})
        def near_(pts):   # the nearest point whose landing distance is within its radius / TRANS_LAND_M, or at its closest on this pass within TRANS_LAND_MAX_M
            best = None
            for nm, c, k in pts:
                d = math.hypot(c[0] - L[0], c[1] - L[1]); pv_ = dl_.get((i, nm)); dl_[(i, nm)] = (d, now)
                past_ = pv_ is not None and now - pv_[1] < 1.0 and d > pv_[0] + 0.5 and pv_[0] <= TRANS_LAND_MAX_M
                if DROPSIDE_ON:   # s8t440
                    past_ = d <= TRANS_LAND_MAX_M and self.abeam(W, c, L[0], L[1])
                    if k == "cap" and not (tr is not None and tr.get("passes", 0) >= 1) and d <= TRANS_LAND_MAX_M and not self.side_ok(L[0], L[1], c): self.ctx.inc("trans_pax_wait_side"); continue
                if (d <= max(TRANS_LAND_M, c[2] if len(c) > 2 else 0.0) or past_) and (best is None or d < best[0]): best = (d, nm, c, k, past_)
            return best
        if dm["mode"] != "ok":   # (b) hit / damaged
            pts = self.trans_pts(t, now, own_too=dm["bail"]); hit = near_(pts)
            if hit is not None and (dry or self.nv.depth(hit[2][0], hit[2][1]) > 0.0):
                return self._pax_out(i, b, W, t, now, hit[1] if hit[3] == "cap" else None, hit[2], L, hg,
                                     f"over {hit[1]} ({'damaged' if dm['bail'] else 'under fire'}: {dm['why']}{' - closest on this pass' if hit[4] else ''})", hit[0])
            if not dm["bail"]: self.ctx.inc("trans_pax_fire_wait"); return False   # hit, burning mark still far: a point's landing only
            if not dry: self.ctx.inc("trans_pax_dmg_wet"); return False   # (d) not into the sea - the pilot turns for land (trans_dmg_goal)
            if DROPSIDE_ON:   # s8t440: a landing on the far side of the water, next to a point to take, comes up in a few seconds
                v_ = max(1.0, math.hypot(W.get("vx") or 0.0, W.get("vz") or 0.0)); tm_ = None
                for nm, c, k in pts:
                    if k != "cap" or self.side_ok(L[0], L[1], c): continue
                    for q_ in range(1, int(DROPSIDE_SEEK_S * 2.0) + 1):
                        t_ = 0.5 * q_
                        if tm_ is not None and t_ >= tm_: break
                        lx_, lz_ = L[0] + L[2] * v_ * t_, L[1] + L[3] * v_ * t_
                        if math.hypot(c[0] - lx_, c[1] - lz_) <= TRANS_LAND_MAX_M and self.side_ok(lx_, lz_, c) and self.pax_dry((lx_, lz_, L[2], L[3])): tm_ = t_; break
                if tm_ is not None and (dm["fr"] >= DROPSIDE_HP_F or dm["tleft"] > tm_ + 1.5): self.ctx.inc("trans_pax_seek_side"); return False
            if dm["fr"] > TRANS_DMG_LOW_F:   # a point to take the landing is about to reach, with time to spare
                v_ = max(1.0, math.hypot(W.get("vx") or 0.0, W.get("vz") or 0.0))
                for nm, c, k in pts:
                    if k != "cap": continue
                    s_ = (c[0] - L[0]) * L[2] + (c[1] - L[1]) * L[3]; cr_ = abs((c[1] - L[1]) * L[2] - (c[0] - L[0]) * L[3])
                    if 0.0 < s_ <= v_ * TRANS_SEEK_S and cr_ <= TRANS_SEEK_CROSS_M and dm["tleft"] > s_ / v_ + TRANS_SEEK_MARGIN_S:
                        self.ctx.inc("trans_pax_seek"); return False
            caps = [(math.hypot(c[0] - L[0], c[1] - L[1]), nm, c) for nm, c, k in pts if k == "cap"]
            ob = min(caps, key=lambda q: q[0]) if caps else None
            if ob is not None and ob[0] > TRANS_SPAWN_M: ob = None
            return self._pax_out(i, b, W, t, now, ob[1] if ob else None, None, L, hg, f"on damage ({dm['why']}) over land", ob[0] if ob else None)
        pts = [(nm, c, "cap") for nm, c, pr in self.drop_points(t, now)]
        if tr is not None and (tr.get("passes", 0) >= 1 or (math.hypot(tr["c"][0] - x, tr["c"][1] - z) > TRANS_ANY_FAR_M
                                                            and not (tr.get("route") is not None and not tr.get("route_done")))):   # (a) the target is far (not while a route round AA is flown) / was passed
            pts = self.trans_pts(t, now, own_too=False); self.ctx.inc("trans_pax_any_ticks")
        if tr is not None and all(q[0] != tr["cp"] for q in pts):
            cpd = self.crew.cp_list() or {}
            if tr["cp"] in cpd: pts.append((tr["cp"], cpd[tr["cp"]], "cap"))
        hit = near_(pts)
        if hit is None: return False
        if self.nv.depth(hit[2][0], hit[2][1]) <= 0.0 and not dry: self.ctx.inc("trans_pax_wait_land"); return False   # v59z190 rule on the new landing
        return self._pax_out(i, b, W, t, now, hit[1], hit[2], L, hg, f"over {hit[1]}" + (" (closest on this pass)" if hit[4] else ""), hit[0])
    def _pax_out(self, i, b, W, t, now, nm, c, L, hg, why, d=None):
        """v59z227: bot i jumps from transport W now - 'use', para_step (low chute; the fall steered to the point c, else to the predicted landing: the
        carry was measured on steered falls); nm (a point to take) is its objective for PARA_HOLD_S; 'pax' feeds the carry learning (_para_end)"""
        if not self.chute_ok(i, t): self.ctx.inc("trans_pax_nochute"); return False
        dt = min(1.0, max(0.0, now - W["t"])) if W.get("t") is not None else 0.0
        x0, z0 = W["x"] + (W.get("vx") or 0.0) * dt, W["z"] + (W.get("vz") or 0.0) * dt
        cpd = self.crew.cp_list() or {}
        tc = (c[0], c[1]) if c is not None else ((cpd[nm][0], cpd[nm][1]) if (nm in cpd and d is not None and d <= TRANS_LAND_MAX_M) else (L[0], L[1]))
        k_ = "dmg" if (why.startswith("on damage") or "(damaged" in why) else ("fire" if "under fire" in why else "pt")
        self.ctx.send(f"use {i}"); self.ctx.inc("trans_pax_bail"); self.ctx.inc("trans_pax_bail_" + k_)
        self.para[i] = dict(t0=now, sol=b.get("sol"), opened=None, tries=0, y=None, vy=0.0, tl=now, use_t=now, h0=hg, root=W["root"], tpl=W.get("name"), n=0, op=None,
                            cp=nm, c=tc, bail_xz=(x0, z0), pax=(hg, L[2], L[3]))
        if nm is not None: self.ctx.__dict__.setdefault("para_obj", {})[i] = (nm, now + PARA_HOLD_S)
        fr_ = self.frac(b, W)
        self.ctx.log(f"PARADROP bot{i} out of {W['name']} {why} at h {hg:.0f} m over the ground, speed {W.get('speed', 0.0):.0f} m/s, hp {fr_ if fr_ is not None else -1.0:.2f}"
                     f" - predicted landing ({L[0]:.0f},{L[1]:.0f}){f' {d:.0f} m from it' if (d is not None and c is not None) else ''}"
                     + (f", objective {nm} for {PARA_HOLD_S:.0f} s" if nm is not None else ", no point near"))
        return True
    def trans_land_goal(self, t, now, x, z, W, dmax=None, turn_m=None):
        """v59z227 (c): where a hit transport with men aboard (or a burning one whose landing would be wet) flies - the point on land team t can take
        (else its own, + TRANS_OWN_PEN_M) nearest by distance + TRANS_TURN_COST_M per degree of turn within dmax (None = TRANS_DMG_PT_M), else
        TRANS_INLAND_M past the nearest land cell (within dmax too) -> (gx, gz, label) or None. s8t361: turn_m = the turn's path per degree for this
        plane (None = TRANS_TURN_COST_M, the C47's)"""
        dm_ = TRANS_DMG_PT_M if dmax is None else dmax; tcm_ = TRANS_TURN_COST_M if turn_m is None else turn_m
        vx, vz = W.get("vx") or 0.0, W.get("vz") or 0.0; hd = hd_of(vx, vz) if math.hypot(vx, vz) > 5.0 else None; best = None
        for nm, c, k in self.trans_pts(t, now):
            if self.nv.depth(c[0], c[1]) > 0.0: continue
            d = math.hypot(c[0] - x, c[1] - z)
            tc_ = tcm_ * abs(wrap(hd_of(c[0] - x, c[1] - z) - hd)) if hd is not None else 0.0
            if d + (tc_ if dmax is not None else 0.0) > dm_: continue   # the burning hold: a goal behind needs the turn's path too (C47 180 deg ~ 1170 m)
            sc = d + tc_ + (TRANS_OWN_PEN_M if k == "own" else 0.0)
            if best is None or sc < best[0]: best = (sc, c[0], c[1], nm)
        if best is not None: return best[1], best[2], best[3]
        dl, lp = self.land_dist(x, z)
        tl_ = tcm_ * abs(wrap(hd_of(lp[0] - x, lp[1] - z) - hd)) if (dmax is not None and hd is not None and lp is not None) else 0.0   # s8t327 review: the burning hold - land behind needs the turn too
        if lp is None or dl < 30.0 or dl + TRANS_INLAND_M + tl_ > dm_: return None
        return lp[0] + (lp[0] - x) / dl * TRANS_INLAND_M, lp[1] + (lp[1] - z) / dl * TRANS_INLAND_M, "land"
    def trans_dmg_goal(self, i, b, W, st, x, y, z, t, now):
        """v59z227 (c): a transport in 'bail' (trans_dmg) with men aboard whose jump would land in the sea flies straight to trans_land_goal (no pass)
        -> True when it flew this tick, None to carry on (no bail, nobody aboard, a dry landing, or over land heading inland)"""
        ab = [c_ for c_ in (W.get("crew") or []) if c_ != i]
        dm = self.trans_dmg(W, b, now)   # s8t327 review: sampled every tick, also with nobody aboard - trans_hold_burn's hit test needs the loss before the burning mark
        if not ab: return None
        if not dm["bail"]: return None   # healthy, or hit with the burning mark still far: the mission goes on
        L = self.land_pax(W, y - self.gnd(x, z), now)
        if self.pax_dry(L): return None
        if self.nv.depth(x, z) <= 0.0 and self.nv.depth(x + L[2] * TRANS_INLAND_M, z + L[3] * TRANS_INLAND_M) <= 0.0: return None   # over land heading inland: dry in a moment
        g = self.trans_land_goal(t, now, x, z, W)
        if g is None: return None
        if st.get("dmg_g") != g[2]:
            st["dmg_g"] = g[2]; self.ctx.inc("air_trans_dmg_land")
            if self.ctx.stats.get("trans_dmg_log", 0) < 40:
                self.ctx.inc("trans_dmg_log"); self.ctx.log(f"TRANSPORT bot{i} {W['name']} {dm['mode']} ({dm['why']}), {len(ab)} aboard, their landing would be in the sea - turns for {g[2]} ({g[0]:.0f},{g[1]:.0f}), {math.hypot(g[0] - x, g[1] - z):.0f} m")
        hy = max(self.floor(g[0], g[1]), self.floor(x, z)) + TRANS_H
        st["why"] = f"transport hit with {len(ab)} aboard: to {g[2]}"; gx_, gz_ = self.trans_turn(i, st, x, z, g[0], g[1])
        self.fly(i, st, 2, (gx_, hy, gz_), CAP_SPD, 80.0, CLIMB_DEG, 50.0, now=now); self.ctx.inc("air_trans_dmg_ticks"); return True
    def bail_carry_hold(self, i, b, W, st, t, x, y, z, now, reach, ships):
        """s8t361 (rules at BAIL_CARRY): a burning non-transport plane whose pilot's landing would be in the sea beyond a swim of land and of a
        friendly ship flies on -> (gx, gz, label) toward a dry goal, else None (he bails now). st['carry_p'] / st['carry_t'] = his predicted
        landing (x, z, 'dry' | 'land N m' | 'ship N m' | 'sea N m') this tick, for the bail line"""
        if getattr(self.nv, "sea", None) is None: return None
        hg = y - self.gnd(x, z); lx, lz = self.land_xz(W, hg)
        px, pz = x + (lx - W["x"]) * TRANS_PILOT_CARRY_F, z + (lz - W["z"]) * TRANS_PILOT_CARRY_F
        st["carry_t"] = now
        if not self.on_map(px, pz): st["carry_p"] = (px, pz, "off the map"); return None   # naval.depth's -99 off the map reads as land: no verdict there
        if self.nv.depth(px, pz) <= 0.0: st["carry_p"] = (px, pz, "dry"); return None
        dlp, _ = self.land_dist(px, pz)
        if dlp <= reach: st["carry_p"] = (px, pz, f"land {dlp:.0f} m"); return None
        dsp = min((math.hypot(s["x"] - px, s["z"] - pz) for s in ships), default=1e9)
        if dsp <= reach: st["carry_p"] = (px, pz, f"ship {dsp:.0f} m"); return None
        st["carry_p"] = (px, pz, f"sea, land {dlp:.0f} m")
        bl = self.burn_left(b, W)
        if bl is None or bl <= BURN_BAIL_S + 1.0: return None
        cl_ = float((self.crew.data(W) or {}).get("crit_loss") or 1.5)
        if self.trans_dmg(W, b, now)["rate"] > TRANS_BURN_HIT_F * cl_: self.ctx.inc("air_bail_carry_hit"); return None   # still being hit: burn_left is no guide
        # the turn [D]: heavy types (AIR_EDGE_LAG) turn like the C47 (TRANS_TURN_COST_M); the rest at BAIL_TURN_DPS (the low end of the CAL pull-out
        # rates, see the dive notes) after AIR_EDGE_LAG_S of roll-in (taken off the reach)
        v_ = max(20.0, W.get("speed") or 0.0); vt_ = W.get("vtype")
        tm_ = TRANS_TURN_COST_M if vt_ in AIR_EDGE_LAG else v_ / BAIL_TURN_DPS
        g = self.trans_land_goal(t, now, x, z, W, dmax=min(TRANS_DMG_PT_M, 0.8 * bl * v_ + TRANS_INLAND_M) - AIR_EDGE_LAG.get(vt_, AIR_EDGE_LAG_S) * v_, turn_m=tm_)
        if g is None: self.ctx.inc("air_bail_carry_nogoal"); return None
        if not st.get("carry_hold"):
            st["carry_hold"] = True; self.ctx.inc("air_bail_carry")
            if self.ctx.rn("air_bail_carry_log") <= 20:
                self.ctx.log(f"AIRBURN bot{i} {W['name']}: near land ({x:.0f},{z:.0f}) h {hg:.0f} m at {W.get('speed', 0.0):.0f} m/s - a bail now lands ~({px:.0f},{pz:.0f}) in the sea "
                             f"{dlp:.0f} m from land: flies on to {g[2]} ({g[0]:.0f},{g[1]:.0f}), {bl:.0f} s of burn left")
        return g
    def trans_hold_burn(self, i, b, W, t, x, y, z, now):
        """v59z227 (d): a burning transport flies on (burnhome) while the landing of the men aboard (land_pax) - with nobody aboard the pilot's own
        (land_xz x TRANS_PILOT_CARRY_F: his fall is not steered) - would be in the sea, more than BURN_BAIL_S + 1 s of burn is left and a
        trans_land_goal is within 0.8 x burn left x speed + TRANS_INLAND_M -> (gx, gz, label) or None (the old rule decides)"""
        bl = self.burn_left(b, W)
        if bl is None or bl <= BURN_BAIL_S + 1.0: return None
        dm_ = self.trans_dmg(W, b, now); cl_ = float((self.crew.data(W) or {}).get("crit_loss") or 1.5)
        if dm_["rate"] > TRANS_BURN_HIT_F * cl_: self.ctx.inc("air_burn_hold_hit"); return None   # still being hit: burn_left is no guide [V review burn.py: mark -> destroyed p50 0.4 s, 21/27 < 1 s]
        hg = y - self.gnd(x, z); ab = [c_ for c_ in (W.get("crew") or []) if c_ != i]
        if ab: dry = self.pax_dry(self.land_pax(W, hg, now))
        elif getattr(self.nv, "sea", None) is None: dry = True
        else:
            lx, lz = self.land_xz(W, hg); dry = self.nv.depth(W["x"] + (lx - W["x"]) * TRANS_PILOT_CARRY_F, W["z"] + (lz - W["z"]) * TRANS_PILOT_CARRY_F) <= 0.0
        if dry: return None
        return self.trans_land_goal(t, now, x, z, W, dmax=min(TRANS_DMG_PT_M, 0.8 * bl * max(20.0, W.get("speed") or 0.0) + TRANS_INLAND_M))
    def ua_tick(self, now):
        """v59z186 AIR-SPAWNED PASSENGERS JUMP WHEN THE BRAIN SAYS SO (USER 2026-11-24: 'Every action an AI in game takes should be a result of the
        brain'; facts at DLL v105j g_airP: bots seated in a flying transport at spawn were thrown out by the DLL census 10-40 s later wherever the plane
        was). The V row's 'ua N' = such passengers (not yet the brain's rows). The passenger rule (predicted landing within max(TRANS_LAND_M, the
        point's radius) of a top attack point, or at its closest on this pass within TRANS_LAND_MAX_M) -> 'ejair <root> N'; the DLL ejects them,
        relinks them and holds the native chute; fall_check / PARAFALL takes each one over with this drop's point (self._ejr) [D]"""
        ej = self.__dict__.setdefault("_ejt", {}); dl_ = self.__dict__.setdefault("_ejdl", {}); rec = self.__dict__.setdefault("_ejr", [])
        rec[:] = [q for q in rec if now - q[0] < UA_REC_S]
        for W in self.veh.v.values():
            n_ = W.get("ua") or 0
            if n_ <= 0 or W.get("vtype") not in PLANE_TYPES or not self.veh.alive(W) or now - ej.get(W["root"], -1e9) < UA_EVERY_S: continue
            t = self.crew.own_team(W)
            if t not in (1, 2): self.ctx.inc("ua_noteam"); continue
            x, z = W["x"], W["z"]; h = (W.get("y") or 0.0) - self.floor(x, z)
            if h < PARA_LO + 30.0 or (W.get("speed") or 0.0) < 15.0: self.ctx.inc("ua_low_slow"); continue
            pts = self.drop_points(t, now); lx, lz = self.land_xz(W, h)
            for nm, c, pr in pts:
                dl = math.hypot(c[0] - lx, c[1] - lz); pv_ = dl_.get((W["root"], nm)); dl_[(W["root"], nm)] = (dl, now)
                past_ = pv_ is not None and now - pv_[1] < 1.0 and dl > pv_[0] + 0.5 and pv_[0] <= TRANS_LAND_MAX_M
                if DROPSIDE_ON: past_ = dl <= TRANS_LAND_MAX_M and self.abeam(W, c, lx, lz)   # s8t440
                if not (dl <= max(TRANS_LAND_M, c[2] if len(c) > 2 else 0.0) or past_): continue
                if not self.side_ok(lx, lz, c): self.ctx.inc("ua_wait_side"); continue
                if not self.drop_dry(W, c, lx, lz): self.ctx.inc("ua_wait_land"); continue   # v59z190: over land only
                ej[W["root"]] = now; rec.append((now, W["root"], nm, (c[0], c[1]), (x, z))); self.ctx.send(f"ejair {W['root']} {n_}"); self.ctx.inc("ua_eject")
                self.ctx.log(f"AIREJECT {W.get('name')} {W['root']}: {n_} air-spawned passenger(s) out over {nm} (predicted landing {dl:.0f} m from it{' - closest on this pass' if past_ else ''}) at h {h:.0f} m, speed {W.get('speed', 0.0):.0f} m/s")
                break
    def ua_point(self, b, now):
        """v59z186: the drop point of an 'ejair' within UA_REC_S whose plane was within UA_NEAR_M of this falling bot -> (cp, (x, z)) or None"""
        for q in reversed(self.__dict__.get("_ejr") or []):
            if now - q[0] < UA_REC_S and math.hypot(q[4][0] - b["x"], q[4][1] - b["z"]) < UA_NEAR_M + 60.0 * (now - q[0]): return q[2], q[3]
        return None
    def para_target(self, t, now):
        """-> (name, (x, z, r), defenders, behind_m) or None: an enemy / neutral point far behind the front with few known defenders"""
        cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}
        mine = [c for n, c in cpd.items() if own.get(n) == t]
        if not mine: return None
        perc = getattr(self.crew, "perc", None); mem = (perc.mem.get(t) or {}) if perc is not None else {}
        best = None
        only_ = getattr(self.ctx, "cp_only", None) or {}; cap_ = getattr(self.crew, "capturable", None)
        for n, c in cpd.items():
            if own.get(n) == t or only_.get(n) not in (None, t): continue   # not ours; capturable by us (Iwo sandBase: US only)
            if cap_ is not None and n not in cap_: self.ctx.inc("para_skip_uncapturable"); continue   # v59z102: nothing to capture there
            behind = min(math.hypot(c[0] - m[0], c[1] - m[1]) for m in mine)
            if behind < PARA_BEHIND_M: continue
            r_ = (c[2] if len(c) > 2 else 15.0) + 40.0
            dfn = sum(1 for e, m in mem.items() if not isinstance(e, tuple) and now - m[3] < 30.0 and math.hypot(m[0] - c[0], m[2] - c[1]) < r_)
            if dfn > PARA_MAX_DEF: continue
            key = (dfn, -behind)
            if best is None or key < best[0]: best = (key, n, c, dfn, behind)
        return (best[1], best[2], best[3], best[4]) if best else None
    def chute_ok(self, i, t):
        """v59z112 -> may bot i be sent on a jump (paratrooper drop, plane-steal job)? By its kit's files (kitsel.can_chute); a bot whose
        kit the DLL has not reported jumps only where no spawn kit of its team lacks the parachute"""
        ks = getattr(self.ctx, "kitsel", None)
        if ks is None: return True
        c = ks.can_chute(i)
        return (not ks.team_nochute(t)) if c is None else c
    def para_claim(self, i, st, W, now):
        t = st["team"]
        if t not in (1, 2) or W.get("vtype") not in PLANE_TYPES or self.test: return
        if self.is_transport(W): return   # v59z136: a transport's pilot flies its paratroopers over the point (transport_fly), it does not jump itself
        sj = self.steal.get(t); stolen = bool(sj and sj["i"] == i and sj["root"] == W["root"])
        if stolen:   # v59z58c: the steal job's pilot is in its plane -> the paratrooper op starts now (the cooldown was checked when the job started)
            self.steal.pop(t, None); self.ctx.inc("steal_ok")   # review s8t374 [6]: closed before the parachute / op checks (an objective-round thief has no chute)
            self.ctx.log(f"STEALOP t{t} bot{i} took the enemy {W['name']} after {now - sj['t0']:.0f} s")
            self.pop_t[t] = -1e9
        if not self.chute_ok(i, t): self.ctx.inc("para_skip_nochute"); return   # v59z112: no paratrooper drop without a parachute
        if any(o["team"] == t for o in self.pops.values()): return
        pl = self.plearn; slow = pl.get("ops", 0) >= PARA_LEARN_N and (pl.get("caps", 0) / max(1, pl.get("ops", 0))) < PARA_MIN_RATE
        # v59z110 (USER 2026-11-15: 'Were the Japanese bots taking the planes?' FACT [V log 22:34:47-22:35:42]: the Axis bots' one sortie of the
        # round was a paratrooper drop - the AichiVal was thrown away after 49 s; map record 2 of 14 drops captured): on a map with a poor
        # record the wait also runs from the round's first look, so a team's first plane flies an attack sortie
        p0_ = self.__dict__.setdefault("_pop0", now)
        pk_ = self.__dict__.get("_pkeep"); rb_ = self.ctx.__dict__.get("rbase")   # s8t434 PARAKEEP (4): the teams that gave up an armed plane this round (roundsum puts a new rbase there at each round start)
        if pk_ is None or pk_[0] is not rb_: pk_ = self._pkeep = (rb_, set())
        armed_ = bool(self.has_guns(W) or self.has_bombs(W) or self.fwd_weapon(W))
        if PARAKEEP_ON and slow and not stolen and t in pk_[1] and armed_: self.ctx.inc("para_skip_armed"); return
        if now - self.pop_t.get(t, p0_ if slow else -1e9) < PARA_COOLDOWN_S * (PARA_SLOW_F if slow else 1.0):
            if slow and t not in self.pop_t: self.ctx.inc("air_para_slow_wait")
            return
        tg = self.para_target(t, now)
        if tg is None: return
        n, c, dfn, behind = tg
        op = dict(team=t, cp=n, c=(c[0], c[1]), t0=now, pilot=i, state="fly", landed=None, stolen=stolen)
        self.pops[i] = op; self.pop_t[t] = now; st["para"] = op; self.ctx.inc("para_op_start")
        if armed_ and not stolen: pk_[1].add(t)   # s8t434 PARAKEEP
        self.ctx.log(f"PARAOP t{t} bot{i} {W['name']}: paratrooper sortie to {n} ({c[0]:.0f},{c[1]:.0f}) - {dfn} known defenders, {behind:.0f} m behind our nearest point (map record {pl.get('caps', 0)}/{pl.get('ops', 0)} captured)")
    def para_fly(self, i, b, W, st, x, y, z, h, now):
        """mission step of a paratrooper sortie -> True (handled) or None (op dropped -> normal mission)"""
        op = st["para"]; t = st["team"]; own = self.crew.cps.owner if self.crew.cps is not None else {}
        if own.get(op["cp"]) == t:
            self._para_op_end(i, op, "point already ours", now); st["para"] = None; return None
        cx, cz = op["c"]; dh = math.hypot(cx - x, cz - z)
        pp_ = st.get("para_prev"); st["para_prev"] = (x, z)
        toward = pp_ is None or ((x - pp_[0]) * (cx - x) + (z - pp_[1]) * (cz - z)) > 0.0
        if dh <= PARA_DROP_M and h >= PARA_LO + 30.0 and toward:
            op["state"] = "bailed"; op["bail_xz"] = (x, z); self.ctx.__dict__.setdefault("para_obj", {})[i] = (op["cp"], now + PARA_HOLD_S)
            return self._bail(i, b, W, st, h, x, z, f"paratrooper drop over {op['cp']} ({dh:.0f} m from it)", now)
        st["why"] = f"paratrooper run to {op['cp']} {dh:.0f} m"
        self.fly(i, st, 2, (cx, self.floor(cx, cz) + PARA_ALT, cz), CAP_SPD, 80.0, 20.0, 50.0, now=now); return True
    def _para_op_end(self, i, op, why, now):
        if self.pops.get(i) is not op: return
        self.pops.pop(i, None); self.ctx.inc("para_op_" + why.split()[0])
        pl = self.plearn
        if op["state"] != "fly": pl["ops"] = pl.get("ops", 0) + 1   # the learning counts drops only (a failed take-off says nothing about paratroopers)
        if op.get("landed"): pl["landed"] = pl.get("landed", 0) + 1
        if why.startswith("captured"): pl["caps"] = pl.get("caps", 0) + 1
        try:
            import json as _j; tmp = self.plearn_path + ".tmp"; _j.dump(pl, open(tmp, "w")); os.replace(tmp, self.plearn_path)
        except OSError: pass
        self.ctx.log(f"PARAOP t{op['team']} bot{i} {op['cp']}: {why} after {now - op['t0']:.0f} s (map record {pl.get('caps', 0)}/{pl.get('ops', 0)} captured, {pl.get('landed', 0)} landed)")
    def steal_tick(self, now):
        """v59z58c: start / watch the plane-steal jobs (see STEAL_*)"""
        crew = self.crew; veh = self.veh
        for t, sj in list(self.steal.items()):
            W = veh.v.get(sj["root"]); b = self.ctx.bots.get(sj["i"])
            why = None
            if now - sj["t0"] > STEAL_JOB_S: why = "time limit"
            elif W is None or not veh.alive(W): why = "plane gone"
            elif b is None or (sj.get("sol") and b.get("sol") != sj["sol"]): why = "thief dead"
            elif any(c != sj["i"] for c in (W.get("crew") or [])) or W.get("pcrew"): why = f"plane taken by {(W.get('crew') or []) + (W.get('pcrew') or [])}"
            elif W.get("speed", 0.0) > 3.0 and sj["i"] not in (W.get("crew") or []): why = "plane moving"
            if why:
                self.steal.pop(t, None); self.ctx.inc("steal_fail"); self.ctx.log(f"STEALOP t{t} bot{sj['i']} {sj['name']}: given up - {why} after {now - sj['t0']:.0f} s")
        if now - self.steal_t < STEAL_EVAL_S: return
        self.steal_t = now
        pm = getattr(crew, "perc", None); naval = self.nv; cpd = crew.cp_list() or {}; own = crew.cps.owner if crew.cps is not None else {}
        obj_ = OBJSTEAL_ON and getattr(self.ctx, "objmode", None) is not None   # s8t374 OBJSTEAL (rule at OBJSTEAL_ON)
        for t in (1, 2):
            if t in self.steal or any(o["team"] == t for o in self.pops.values()): continue
            pl = self.plearn; slow = pl.get("ops", 0) >= PARA_LEARN_N and (pl.get("caps", 0) / max(1, pl.get("ops", 0))) < PARA_MIN_RATE
            if not obj_ and now - self.pop_t.get(t, -1e9) < PARA_COOLDOWN_S * (PARA_SLOW_F if slow else 1.0): continue
            if not obj_ and self.para_target(t, now) is None: continue
            mem = (pm.mem.get(t) or {}) if pm is not None else {}
            planes = []
            for W in veh.v.values():
                if W.get("vtype") not in PLANE_TYPES or not veh.alive(W) or W.get("crew") or W.get("pcrew") or (W.get("speed") or 0.0) > 1.0: continue
                if naval.craft_ship(W) is not None: continue
                if now - crew.refused.get(W["root"], -1e9) < 60.0: continue
                ot = crew.own_team(W)
                if ot is None: ot = crew.plane_home_team(W, own, cpd)   # s8t372 PLANETEAM: CP within 150 m, else its spawner's team
                if ot == t: continue
                nr_ = [n for n, c in cpd.items() if math.hypot(c[0] - W["x"], c[1] - W["z"]) < STEAL_CP_M]
                if any(own.get(n) not in (None, 0, t) for n in nr_): self.ctx.inc("steal_skip_enemy_field"); continue
                guard = sum(1 for e, m in mem.items() if not isinstance(e, tuple) and now - m[3] < 30.0 and math.hypot(m[0] - W["x"], m[2] - W["z"]) < STEAL_GUARD_M)
                if guard > STEAL_MAX_GUARD: continue
                planes.append(W)
            if not planes: continue
            best = None
            for j, bj in self.ctx.bots.items():
                if bj.get("kind") != 2 or bj.get("veh") not in (None, "0x00000000", "0") or crew.team(j) != t or bj.get("x") is None: continue
                if person_row(j, bj): continue   # s8t347: a human player's row is never given the steal job
                if naval.on_ship(bj) is not None: continue
                pj = self.ctx.plan.get(j)
                if pj and (pj.get("state") in STEAL_BUSY or (obj_ and pj.get("state") == "VEXP")): continue
                if j in self.para: continue
                if not obj_ and not self.chute_ok(j, t): self.ctx.inc("steal_skip_nochute"); continue   # v59z112: the steal job ends in a jump (s8t374: not on an objective round)
                for W in planes:
                    d = math.hypot(W["x"] - bj["x"], W["z"] - bj["z"])
                    if d <= STEAL_M and (best is None or d < best[0]): best = (d, j, W)
            if best is None: continue
            d, j, W = best
            self.steal[t] = dict(i=j, root=W["root"], name=W.get("name"), t0=now, sol=self.ctx.bots[j].get("sol")); self.ctx.inc("steal_start")
            crew.board_t[j] = -1e9   # want_board looks at once
            self.ctx.log(f"STEALOP t{t} bot{j} -> enemy {W.get('name')} parked at ({W['x']:.0f},{W['z']:.0f}), {d:.0f} m away - steal it for a paratrooper sortie")
    def para_ops_tick(self, now):
        own = self.crew.cps.owner if self.crew.cps is not None else {}
        for i, op in list(self.pops.items()):
            if own.get(op["cp"]) == op["team"] and op["state"] != "fly": self._para_op_end(i, op, "captured", now); continue
            if op["state"] == "fly" and now - op["t0"] > 300.0: self._para_op_end(i, op, "timeout before the drop", now); continue
            if op["state"] != "fly" and now - op["t0"] > PARA_HOLD_S + 120.0: self._para_op_end(i, op, "not captured in time", now); continue
            b = self.ctx.bots.get(i)
            if op["state"] == "landed" and (b is None or (op.get("sol") and b.get("sol") != op["sol"])): self._para_op_end(i, op, "paratrooper killed", now)
    def cp_ground(self, x, z):
        ys = [b["terr"] for b in self.ctx.bots.values() if b.get("terr") is not None and math.hypot(b["x"] - x, b["z"] - z) < 60.0]
        return min(ys) if ys else self.floor(x, z)
    def cap(self, i, st, x, y, z, t, now):
        """combat air patrol: circle CAP_R around the own carrier (else the first own control point, else the takeoff point), CAP_H high"""
        cv = self.own_carrier(t); om_ = getattr(self.ctx, "objmode", None); oc_ = None
        if cv is None and om_ is not None:   # s8t371 OBJECTIVE MAPS: over the own target nearest an enemy plane, else the most damaged one
            try: oc_ = om_.cap_centre(t, [(E["x"], E["z"]) for E in (self.enemy_planes(i, t, x, y, z, now) or [])])
            except Exception as e_: oc_ = None; self.ctx.inc("air_objmode_exc"); (self.ctx.stats.get("air_objmode_exc", 0) <= 3) and self.ctx.log(f"AIR objective patrol failed {e_!r}")
        if cv is not None: c = (cv["x"], cv["z"])
        elif oc_ is not None: c = oc_
        else:
            cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}
            mine = [c_ for n, c_ in cpd.items() if own.get(n) == t]
            c = (mine[0][0], mine[0][1]) if mine else st.setdefault("home", (x, z))
        a = math.atan2(x - c[0], z - c[1]) + math.radians(50.0)   # [D] aim 50 deg ahead on the circle (clockwise)
        gx, gz = c[0] + CAP_R * math.sin(a), c[1] + CAP_R * math.cos(a)
        pr_ = self.prof(t, now)   # v59z102
        st["why"] = "patrol" + (" (low: AA)" if pr_[2] != CAP_H else ""); self.fly(i, st, 2, (gx, self.floor(gx, gz) + pr_[2], gz), CAP_SPD, pr_[3], CLIMB_DEG, 50.0, now=now); return True
    def rearm(self, i, b, W, st, x, y, z, now):
        """low, slow pass along the own carrier's airplane supply depots (USER) -> True while the pass runs"""
        cv = self.own_carrier(st["team"])
        if cv is None: return False
        dp = [s["pos"] for s in (self.nv.sd(cv).get("supply") or []) if "airplane" in (s.get("name") or "")]
        if not dp: return False
        zs = [p[2] for p in dp]; ly = max(p[1] for p in dp)
        fx, fz, _, _ = self.nv.axes(cv)
        def W_(lz, dh):
            wx, wz = self.nv.to_world(cv, 0.0, lz); return (wx, max(cv["y"] + ly + dh, self.floor(wx, wz) + REARM_MIN_H), wz)   # s8t54 audit (review [V arithmetic]): the Shokaku pass was 17 m over the water, under the DLL ground guard (< 20 m: wings level + climb) - the plane bobbed; never below the guard
        pts = [W_(min(zs) - REARM_FAR, 60.0), W_(min(zs) - REARM_NEAR, REARM_DH + 15.0), W_(min(zs), REARM_DH), W_(max(zs), REARM_DH), W_(max(zs) + REARM_OVER, 40.0)]
        k = st.get("wp", 0)
        if k >= len(pts) or now - st.get("rearm_t0", now) > 150.0:
            g0, g1 = st.get("gun_pre"), b.get("gammo"); ok = k >= len(pts); st.setdefault("rearms", []).append((now, ok))   # s8t54 audit: the END line always said 'rearms 0' (list never filled)
            self.ctx.inc("airtest_rearm_" + ("done" if ok else "timeout"))
            self.ctx.log(f"AIRTEST REARM {'done' if ok else 'timeout'} bot{i} {W['name']} sortie {st['n']} over {cv['name']}: {now - st.get('rearm_t0', now):.0f} s, low point {st.get('minh') or 0:.0f} m, gun rounds {g0} -> {g1}")
            st["wp"] = 0; return False
        P = pts[k]; d = math.hypot(P[0] - x, P[2] - z)
        along = (x - P[0]) * fx + (z - P[2]) * fz   # past the point along the deck axis
        wb = st.get("wp_best")   # s8t52 (USER s8t51: a plane circled a carrier without attacking; FACT: bot55 / bot27 / bot6 sat 70-115 s in FLYTO 'rearm pass wp 1/5' - orbiting a waypoint of the MOVING carrier, never inside 80 m)
        if not wb or wb[0] != k or d < wb[1] - 15.0: wb = st["wp_best"] = (k, d, now)
        if now - wb[2] > WP_STALL_S:
            self.ctx.inc("air_wp_stall"); self.ctx.log(f"AIRWP bot{i} {W['name']} rearm wp {k + 1}/{len(pts)}: no closer than {wb[1]:.0f} m for {WP_STALL_S:.0f} s - next point"); st["wp"] = k + 1; st["wp_best"] = None; return True
        if d < (150.0 if k < 2 else 25.0) or (k >= 2 and along > 0.0): st["wp"] = k + 1; return True   # s8t52: 150 m (was 80) - a 50 m/s turn at 60 deg bank is ~100 m radius (g ~14)
        fl = self.floor(P[0], P[2]); minh = max(10.0, P[1] - fl - 2.0) if k >= 2 else 40.0
        st["why"] = f"rearm pass wp {k + 1}/{len(pts)}"; self.fly(i, st, 2, P, REARM_SPD if k >= 1 else 50.0, minh, 15.0, 30.0, now=now); return True
    # ------------------------------------------------------------------ parachute (on foot after the bail-out)
    def _on_chute(self, d):
        if self.chute_rep < 12: self.chute_rep += 1; self.ctx.log("CHUTE " + d.strip())
    def para_step(self, i, b, now):
        """-> True while bot i falls after a bail-out (the main loop leaves it alone); '9' (DLL 'sel i 9' = the game's item event for key 9 [U for
        the parachute]) timed to open PARA_OPEN_H above the ground / water / a roof (v59z178)"""
        p = self.para.get(i)
        if p is None: return False
        # v59z183 NATIVE CHUTE BLOCK (USER 2026-11-24 quick test: 'the bots were still deploying their parachutes at high altitude'. FACTS [V log
        # 11:05:02-08]: bots left the C47 at h 83 m and fell 60 m in 6.3 s (a chute) before this code's '9' at 23 m; [V static] the native AI
        # (0x74414C) presses key 9 for any airborne bot more than 5 m up): 'chute i 1' asks DLL v105i to keep the native press off this bot while
        # its fall is tracked here; _para_end sends 'chute i 0' [D]
        if not p.get("mk") and CHUTE_BLOCK: p["mk"] = True; self.ctx.send(f"chute {i} 1"); self.ctx.inc("para_chute_mine")
        if b.get("sol") != p.get("sol") and p.get("sol") is not None and now - p["t0"] > 2.0:
            # v59z185 RELINK IS NOT A DEATH (USER 2026-11-24 16:50 test: 'The bots Parachuting seemingly went back to the older version where they were
            # deploying their chutes high in the air' + 'Bots were deciding to parachute into the ocean'). FACTS [V BF42AI.log RELINK lines 1506-1508
            # + bf42brain.log 16:44:47-50]: the DLL re-points a bot to its soldier object as it leaves the C47 ('RELINK bot 12 soldier 0x27F2A6A0 ->
            # 0x2BA3E650'); 2 s after E this test ended the drop ('soldier changed (dead / respawned)'), _para_end sent 'chute i 0', the native AI opened
            # the chute (PARAFALL 1 s later: bot12 falling 24 m/s at h 119 m, '9' at 23 m found it falling 11 m/s = already open); bots 56 / 58 out
            # 179 m from calais_neutral (predicted landing 40 m) landed 348-370 m away in the sea; [V 13 logs] 33 C47 drops ended so at exactly 2 s.
            # Now: a bot not dying, still PARA_RELINK_H above the ground and near its tracked fall keeps the drop under the new soldier [D]
            lx_ = p.get("lxz"); fl_ = self.floor(b["x"], b["z"], b.get("terr")) if b.get("x") is not None else None
            near_ = lx_ is None or (b.get("x") is not None and math.hypot(b["x"] - lx_[0], b["z"] - lx_[1]) <= PARA_RELINK_M + PARA_RELINK_V * min(3.0, max(0.0, now - lx_[2])))   # (a row gone for longer = a respawn)
            if b.get("dying") != 1 and fl_ is not None and b.get("y") is not None and b["y"] - fl_ > PARA_RELINK_H and near_:
                p["sol"] = b.get("sol"); self.ctx.inc("para_sol_relink")
                self.ctx.log(f"PARA bot{i} soldier relinked at h {b['y'] - fl_:.0f} m, {now - p['t0']:.1f} s after E - keeps the drop")
            else: self._para_end(i, p, "soldier changed (dead / respawned)", now); return False
        if b.get("veh") not in (None, "0x00000000", "0"):
            if now - p.get("use_t", now) > 1.2: p["use_t"] = now; self.ctx.send(f"use {i}")
            if now - p["t0"] > 6.0: self._para_end(i, p, "still seated after 6 s of E", now); return False
            return True
        y = b["y"]; fl = self.floor(b["x"], b["z"], b.get("terr")); hh = y - fl
        if p["y"] is not None and now > p["tl"]: p["vy"] = 0.3 * p["vy"] + 0.7 * (y - p["y"]) / max(1e-3, now - p["tl"])
        p["y"] = y; p["tl"] = now; p["lxz"] = (b["x"], b["z"], now)   # v59z185: last tracked fall position (relink test)
        if p.get("out_t") is None: p["out_t"] = now; self.ctx.log(f"PARA bot{i} out of the plane at h {hh:.0f} m ({b['x']:.0f},{y:.0f},{b['z']:.0f}) {now - p['t0']:.1f} s after E")
        # v59z178 LOW OPENING (USER 2026-11-24: 'Bots bailing out and parachuting should deploy their chutes much lower. Currently, they eject and
        # instantly press E to deploy ... as low to the ground/objects on the ground as reasonably possible (10-20 meters above said ground or
        # object)' - replaces 'open the parachute at 100-50 m' (PARA_HI / PARA_LO). FACTS [V replay 23:47:53 pid 255]: the player free-fell to
        # 45-50 m/s in 2.6 s, opened ~17-22 m up, was at -11 m/s 1 s later and landed 2 s after the opening; [V replay obj 5603 + log 00:00:47]
        # bot46 pressed '9' at h 96, sank at 9.4 m/s for 10 s and drifted 80 m off the walking map; its 2nd / 3rd press came because the open
        # check ran after the press in the same tick - the chute stayed open through them): free fall; '9' when the height above what lies
        # below - terrain / water (floor) or a roof / bunker (a ray straight down every PARA_RAY_S) - minus the fall speed x PARA_LAT_S is
        # <= PARA_OPEN_H; the open check runs first; no slowdown PARA_RETRY_S after a press -> again [D] [U the press-to-open delay at 45 m/s]
        hd_ = hh; rg_ = p.get("rg")
        if rg_ is not None and now - p["rg_t"] > 0.02:
            res_ = self.ctx.ray_take(rg_).get("d"); p["rg"] = None
            if res_ is not None: p["obj"] = (res_[1], p["rg_y"]) if res_[0] != 0 else None
        # v59z183: no roof ray for PARA_RAY_AFTER_S after leaving the plane. FACT [V log 11:07:13]: bot3 0.4 s out at h 86 m read 'h 1 m' (the ray
        # hit the C47 just under it) and opened at once [D]
        early_ = now - p["out_t"] < PARA_RAY_AFTER_S
        if early_: p["obj"] = None
        if p.get("obj") is not None: hd_ = min(hh, p["obj"][0] - (p["obj"][1] - y))
        if p.get("rg") is None and now - p.get("rg_t", -1e9) >= PARA_RAY_S and hh > 2.0 and not early_:
            p["rg_y"] = y - 0.3; p["rg_t"] = now; p["rg"] = self.ctx.ray_submit({"d": (i, (b["x"], y - 0.3, b["z"]), (0.0, -(hh + 3.0), 0.0))})
        v_ = max(0.0, -p["vy"])
        # v59z183: the DLL's reply to 'sel i 9' (v105i; before it every press was 'sel err args' - [V log 11:05:08]) says whether the game set the
        # chute flag (chute=1 -> open now) or not (chute=0 -> the next press after PARA_RETRY_FAST_S, not PARA_RETRY_S: 5 m per 0.1 s at 50 m/s)
        cr_ = (self.ctx.__dict__.get("chute_rep") or {}).pop(i, None) if p.get("sel_t") else None
        if cr_ is not None and p["opened"] is None:
            if cr_[1] == "1":
                p["opened"] = now; self.ctx.inc("para_open"); self.ctx.inc("para_open_flag")
                self.ctx.log(f"PARA bot{i} OPEN (game flag): h {hd_:.0f} m, falling {v_:.0f} m/s ({now - p['sel_t']:.1f} s after '9' at {p['sel_h']:.0f} m)")
            elif cr_[1] == "0": p["sel_t"] = now - PARA_RETRY_S + PARA_RETRY_FAST_S; self.ctx.inc("para_sel_noopen" + ("_nofall" if cr_[0] == "0" else ""))
        if p["opened"] is None and p.get("sel_t") and now - p["sel_t"] >= 0.1 and (v_ < 15.0 or v_ < p["sel_v"] - 5.0) and hh > 1.5:   # a free fall never slows: 5 m/s less = the chute
            p["opened"] = now; self.ctx.inc("para_open")
            self.ctx.log(f"PARA bot{i} OPEN: vy {p['vy']:.1f} m/s at h {hd_:.0f} m ({now - p['sel_t']:.1f} s after '9' at {p['sel_h']:.0f} m, {p['sel_v']:.0f} m/s then)")
        if p["opened"] is None and p["tries"] < PARA_TRIES and hd_ - v_ * PARA_LAT_S <= PARA_OPEN_H and (p["tries"] == 0 or now - p["sel_t"] >= PARA_RETRY_S):
            p["tries"] += 1; p["sel_t"] = now; p["sel_h"] = hd_; p["sel_v"] = v_; self.ctx.send(f"sel {i} 9"); self.ctx.inc("para_sel9")
            self.ctx.log(f"PARA bot{i} '9' try {p['tries']} at h {hd_:.0f} m (terrain {hh:.0f} m), falling {v_:.1f} m/s, {now - p['out_t']:.1f} s after leaving the plane")
        if min(hh, hd_) < 2.5 and abs(p["vy"]) < 1.5 and now - p["out_t"] > 1.0: self._para_end(i, p, f"landed ({'chute open' if p['opened'] else 'NO chute'})", now); return False   # v59z178: + on a roof
        if now - p["t0"] > 60.0: self._para_end(i, p, "timeout 60 s", now); return False
        # v59z186 STEER THE FALL TO THE DROP POINT (USER 2026-11-24: 'Bots were deciding to parachute into the ocean ... not the caps'). FACTS [V replay
        # 20261124-172033 + bf42brain.log 17:26:47]: 4 jumpers left the C47 at 41 m/s 142 m from calais_neutral (predicted landing 32 m from it); within
        # 1.5 s their forward speed fell to 2 m/s, then they sped 35-44 m/s horizontally while falling - three back toward the bail point (landed 24-32 m
        # from it, in the sea, 'NAV3D .. out (swim)'), one west; [V code] the objective sweeps after the main loop (own_fallback / obj_stale_drive) drove
        # every planless or stale-OBJ bot - the falling ones too (N3SCAN / WETHOLD lines mid-fall). The game lets a falling soldier move fast: the sweeps
        # now skip para bots and the fall is steered toward its drop point (DLL omni move 'mv', refreshed every 0.25 s) until PARA_STEER_M from it [D]
        c_ = p.get("c") or ((p.get("op") or {}).get("c"))
        wo_ = getattr(self.ctx, "wayout", None)
        if wo_ is not None and hh > 3.0 and now - p.get("wo_t", -1e9) > 0.4 and not p.get("wo_c"):   # s8t441 WAYOUT (Essen: bot2 came down behind a closed fence, good ground 16 m away): the fall is steered to ground that leads somewhere
            p["wo_t"] = now
            if wo_.bad_landing(b["x"], b["z"]) and (c_ is None or wo_.bad_landing(c_[0], c_[1])):
                g_ = wo_.good_near(b["x"], b["z"], 90.0)
                if g_ is not None:
                    p["c"] = c_ = g_; p["wo_c"] = True; self.ctx.inc("para_wayout")
                    self.ctx.log(f"PARA bot{i} over ground that leads nowhere ({b['x']:.0f},{b['z']:.0f}) at h {hh:.0f} m - steers to ({g_[0]:.0f},{g_[1]:.0f}), {math.hypot(g_[0] - b['x'], g_[1] - b['z']):.0f} m")
        if c_ is not None and math.hypot(c_[0] - b["x"], c_[1] - b["z"]) > PARA_STEER_M:
            # v59z197 (s8t289 FACT [V bf42brain.log 11:19:22]: 'PARA exception TypeError ... float - NoneType' x5 for bot27: the stop branch below
            # leaves st_t None, and get('st_t', -1e9) returns that None once the jumper drifts back out past PARA_STEER_M)
            if p.get("st_t") is None or now - p["st_t"] >= 0.25: p["st_t"] = now; self.ctx.send(f"mv {i} {c_[0]:.2f} {c_[1]:.2f} 1 400"); self.ctx.inc("para_steer")
        elif p.get("st_t") is not None or not p.get("mv0"): p["st_t"] = None; p["mv0"] = True; self.ctx.send(f"mv {i} 0 0 0 0")
        self.nv.hold_ctl(i, now); return True
    def _para_end(self, i, p, why, now):
        self.para.pop(i, None); self.ctx.inc("airtest_bail_" + why.split()[0])
        pk_ = p.get("pax")   # v59z227: a landed transport passenger corrects this round's carry table (carry_corr)
        if pk_ is not None and why.startswith("landed"):
            b_ = self.ctx.bots.get(i) or {}; bx_ = p.get("bail_xz")
            if b_.get("x") is not None and bx_:
                al_ = (b_["x"] - bx_[0]) * pk_[1] + (b_["z"] - bx_[1]) * pk_[2]; cl_ = self.__dict__.setdefault("_carry", [])
                cl_.append(al_ - pax_carry(pk_[0])); del cl_[:-TRANS_CARRY_KEEP]; self.ctx.inc("trans_carry_learn")
                self.ctx.log(f"PARACARRY bot{i}: landed {al_:+.0f} m along the track from an exit {pk_[0]:.0f} m up (table {pax_carry(pk_[0]):+.0f} m), correction now {self.carry_corr():+.0f} m ({len(cl_)} landed)")
        if p.get("mk"): self.ctx.send(f"chute {i} 0")   # v59z183: the native AI may press 9 for this bot again
        if p.get("st_t") is not None: self.ctx.send(f"mv {i} 0 0 0 0")   # v59z186: the fall steering stops
        op = p.get("op")
        if op is not None and self.pops.get(i) is op:   # v59z58b
            if why.startswith("landed"):
                b_ = self.ctx.bots.get(i) or {}; op["state"] = "landed"; op["landed"] = now; op["sol"] = b_.get("sol")
                d_ = math.hypot(op["c"][0] - b_.get("x", 0.0), op["c"][1] - b_.get("z", 0.0)) if b_.get("x") is not None else -1
                self.ctx.__dict__.setdefault("para_obj", {})[i] = (op["cp"], now + PARA_HOLD_S); self.ctx.inc("para_op_landed")
                pl_ = self.ctx.plan.get(i)
                if pl_ and pl_.get("state") in ("OBJ", "OBJHOLD") and pl_.get("cp") != op["cp"]: self.ctx.plan.pop(i, None)   # re-pick -> the drop point
                bx_ = op.get("bail_xz"); dr_ = math.hypot(b_.get("x", 0.0) - bx_[0], b_.get("z", 0.0) - bx_[1]) if (bx_ and b_.get("x") is not None) else -1
                self.ctx.log(f"PARAOP t{op['team']} bot{i} landed {d_:.0f} m from {op['cp']} ({dr_:.0f} m from the bail point) - capturing it")
            else: self._para_op_end(i, op, f"drop failed ({why})", now)
        elif p.get("cp") is not None:   # v59z136 transport paratrooper
            b_ = self.ctx.bots.get(i) or {}
            if why.startswith("landed") and b_.get("x") is not None:
                pl_ = self.ctx.plan.get(i)
                if pl_ and pl_.get("state") in ("OBJ", "OBJHOLD") and pl_.get("cp") != p["cp"]: self.ctx.plan.pop(i, None)   # re-pick -> the drop point
                self.ctx.inc("trans_pax_landed")
                self.ctx.log(f"PARADROP bot{i} landed {math.hypot(p['c'][0] - b_['x'], p['c'][1] - b_['z']):.0f} m from {p['cp']} ({math.hypot(p['bail_xz'][0] - b_['x'], p['bail_xz'][1] - b_['z']):.0f} m from the bail point, {why}) - capturing it")
            else: self.ctx.inc("trans_pax_fail"); self.ctx.log(f"PARADROP bot{i} drop over {p['cp']} failed: {why}")
        self.ctx.log(f"AIRTEST PARA bot{i} sortie {p.get('n')} {p.get('tpl')}: {why}, '9' tries {p['tries']}, {now - p['t0']:.0f} s after E")
    # ------------------------------------------------------------------ bookkeeping
    def end_sortie(self, st, why, now):
        r = self.rep.get(st["i"]) or {}
        if r.get("signs") and st["takeoff"] is None: self.learn_signs(st["tpl"], r["signs"], ok=False, sg0=st.get("sg0"))
        if st["takeoff"] is None and st.get("phase") in ("takeoff", "failed") and not st.get("pf_done"): self.prior_failed(st)   # v59z12: keep what a crashed flight found; v59z160: not its pitch, not what the brain sent
        if st.get("spawn_trust") and st["takeoff"] is None and (st.get("air_t") or (r.get("spd") or 0.0) > 15.0):   # v59z196: a take-off on a trusted spawner line failed
            tf_ = self.__dict__.setdefault("_trustfail", {}); k_ = st["spawn_trust"]; tf_[k_] = tf_.get(k_, 0) + 1; self.ctx.inc("air_spawn_line_trust_fail")
            self.ctx.log(f"AIRTERRAIN {st['tpl']} spawner line at ({k_[1]},{k_[2]}): take-off failed ({why}, airborne {'yes' if st.get('air_t') else 'no'}, last h {r.get('h', '?')}) - {tf_[k_]}/{SPAWN_TRUST_FAIL_N}{' - the terrain rule refuses it from now on' if tf_[k_] >= SPAWN_TRUST_FAIL_N else ''}")
        self.sorties.append(dict(n=st["n"], tpl=st["tpl"], takeoff=st["takeoff"], dives=len(st["dives"]), fights=st["fights"], why=why, dur=now - st["t0"]))
        if not st["takeoff"] and len(st.get("roll") or []) > 3 and max(q[3] for q in st["roll"]) > 5.0:
            self.ctx.inc("air_roll_lost"); self.ctx.log(f"AIRROLL bot{st['i']} {st['tpl']} (s: x,z m/s heading lean + right pitch height): " + " | ".join("%.0f: %.0f,%.0f %.1f %.0f %+.0f %+.0f %.1f" % q for q in st["roll"]))
        dv_ = st.get("dive") if st.get("phase") == "dive" else None
        if dv_ is not None and "dead" in str(why) and dv_.get("rel_h") is None and not str(dv_.get("name", "")).startswith("parked ") and getattr(self.ctx, "objmode", None) is not None:   # s8t394 REPLAN
            try: self.ctx.objmode.note_loss(st["team"], dv_.get("name"))
            except Exception: self.ctx.inc("air_replan_exc")
        self.ctx.log(f"AIRTEST sortie {st['n']} END bot{st['i']} {st['tpl']}: {why} after {now - st['t0']:.0f} s - takeoff {'%.1f s' % st['takeoff'] if st['takeoff'] else 'NO'}, dives {len(st['dives'])},"
                      f" fights {st['fights']}, rearms {len(st['rearms'])}, last phase {st['phase']}, last DLL h {r.get('h', '?')} spd {r.get('spd', '?')}")
    def tick(self, now):
        """once per loop: sorties whose pilot left the plane / died / the plane is gone; AIRTEST SUM every 60 s"""
        _rp.refuse(self, now)
        for i, st in list(self.st.items()):
            b = self.ctx.bots.get(i); W = self.veh.v.get(st["root"])
            why = None
            if b is None: why = "pilot gone (dead)"
            elif W is None: why = "plane destroyed / gone"
            elif b.get("veh") != st["root"]: why = "bailed" if st["phase"] == "bail" else "left the seat"
            if why:
                op_ = st.get("para")
                if op_ is not None and op_.get("state") == "fly" and why != "bailed": self._para_op_end(i, op_, f"sortie ended before the drop ({why})", now)   # v59z58b
                self.end_sortie(st, why, now); self.st.pop(i, None); self.sent.pop(i, None)
                if why != "bailed" and b is not None: self.ctx.send(f"fly {i} 0 0")
        try:
            from . import heli as _helic   # s8t424: was the undefined name _heli (NameError every tick - no bot ever self-called)
            _helic.calls_tick(self, now)   # s8t423 HELICALL (brainlib/heli.py)
        except Exception as e_:
            self.ctx.inc("heli_call_exc")
            if self.ctx.stats.get("heli_call_exc", 0) <= 3: self.ctx.log(f"HELICALL tick exception {e_!r}")
        if self.blearn is not None:   # s8t441 BORDERLEARN
            try: self.blearn.tick(now, self.st, getattr(getattr(self.ctx, "health", None), "hp", {}), getattr(getattr(self.ctx, "hits", None), "last_hit", {}))
            except Exception as e_:
                self.ctx.inc("border_learn_exc")
                if self.ctx.stats.get("border_learn_exc", 0) <= 3: self.ctx.log(f"BORDERLEARN tick exception {e_!r}")
        if self.tlearn is not None:   # s8t470 TURNLEARN
            try: self.tlearn.tick(now, self.st, self.rep)
            except Exception as e_:
                self.ctx.inc("turnlearn_exc")
                if self.ctx.stats.get("turnlearn_exc", 0) <= 3: self.ctx.log(f"TURNLEARN tick exception {e_!r}")
        try: self.unarmed_tick(now)   # s8t429
        except Exception as e: self.ctx.inc("air_unarmed_exc"); self.ctx.log(f"AIR unarmed tick failed {e!r}") if self.ctx.stats["air_unarmed_exc"] <= 3 else None
        try: self.steal_tick(now)   # v59z58c
        except Exception as e: self.ctx.inc("steal_tick_exc"); self.ctx.log(f"STEALOP tick failed {e!r}") if self.ctx.stats["steal_tick_exc"] <= 3 else None
        try: self.ua_tick(now)   # v59z186
        except Exception as e: self.ctx.inc("ua_tick_exc"); self.ctx.log(f"AIREJECT tick failed {e!r}") if self.ctx.stats["ua_tick_exc"] <= 3 else None
        try: self.para_ops_tick(now)   # v59z58b
        except Exception as e: self.ctx.inc("para_tick_exc"); self.ctx.log(f"PARAOP tick failed {e!r}") if self.ctx.stats["para_tick_exc"] <= 3 else None
        if DECK_PILOT:   # s8t364 (rules at DECK_PILOT)
            try: self.deck_pilot_tick(now)
            except Exception as e: self.ctx.inc("air_deck_pilot_exc"); self.ctx.log(f"DECKPILOT tick failed {e!r}") if self.ctx.stats["air_deck_pilot_exc"] <= 3 else None
        if TRANS_ROUTE and now - self.__dict__.get("_aam_t", -1e9) >= TRANS_AA_TICK_S:   # s8t326 review: remember flak vehicles seen while no transport flies
            self._aam_t = now
            try: self.aa_map(1, now); self.aa_map(2, now)
            except Exception as e: self.ctx.inc("air_aa_map_exc"); self.ctx.log(f"AIRAA aa_map failed {e!r}") if self.ctx.stats["air_aa_map_exc"] <= 3 else None
        if self.test and now - self.sum_t > 60.0:
            self.sum_t = now; S = self.ctx.stats
            n = len(self.sorties); tk = sum(1 for s in self.sorties if s["takeoff"])
            self.ctx.log(f"AIRTEST SUM sorties ended {n} (active {len(self.st)}): takeoff ok {S.get('airtest_takeoff_ok', 0)} fail {S.get('airtest_takeoff_fail', 0)}; dives ok {S.get('airtest_dive_ok', 0)}"
                          f" timeout {S.get('airtest_dive_timeout', 0)}; fights {S.get('airtest_fight', 0)}; rearm done {S.get('airtest_rearm_done', 0)} timeout {S.get('airtest_rearm_timeout', 0)};"
                          f" bails {S.get('air_bail', 0)} chute open {S.get('para_open', 0)}; ended sorties with a takeoff {tk}/{n}")

PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")
