"""v50b WHEN TO TAKE A GUN (step 5, USER 2026-10-31: 'use these weapons when it is of strategic importance - i.e. to defend a point, when they're
being approached and one is nearby. They shouldn't just get in any stationary weapon for the sake of getting in one').
A gun is wanted only when the team KNOWS enemies (team memory, no omniscience) inside that gun's arc at GUN_MIN_M..GUN_MAX_M. Then the nearest
suitable bot walks to it: a holder of a control point within HOLD_CP_M of the gun from up to HOLD_WALK_M, any other free bot from up to NEAR_M.
One bot per gun; no team limit (v59z30): a free bot near the gun, attackers only for ATTACK_GUN_MIN+ enemies in its arc. Walk: 2D field to the open cell nearest the gun's REAR point, then the rear point,
then straight in pressing E every 1.1 s within 1.6 m (t98d/t98f: entered at 0.45-0.67 m). Gun data: Maps/<level>/guns.json + guns_<mod>.json
(tools/guns.py). Thresholds [D]."""
import math
from . import wayin as _wi509   # s8t509 WAYIN
from .core import occupied   # s8t347 (DLL v105s pcrew)
from . import gunner as _G27   # v59z227: the AT gunner's landing-craft reach (AT_CRAFT_MAX_M)
AT_GUN_MAX_M = 400.0                 # [D] v57: enemy vehicles this far from an AT gun make it worth manning (view distance caps sight anyway)
EXPECT_ON, EXPECT_CP_M, EXPECT_MIN_M, EXPECT_MAX_M, EXPECT_WALK_M, GUN_FAIL_N, GUN_UNREACH_S = True, 200.0, 15.0, 250.0, 200.0, 3, 600.0   # v59z80; v59z81 GUN_FAIL_N 2 -> 3 (the 2nd try goes through the building map) [D] (Iwo: the two beach MGs at (880,966) / (938,977) are 167-171 m from BUNKERS, the beach flag 127-175 m from the five MGs that face it)
GUN_MIN_M, GUN_MAX_M = 15.0, 120.0   # [D] known enemies at these distances from the gun, inside its yaw limits (5 deg pad)
HOLD_CP_M, HOLD_WALK_M, NEAR_M = 40.0, 45.0, 25.0   # [D]
# s8t506 GUNJOB. FACTS [V 11 server rounds, audit]: 160 men were spawned for a gun (spawnsel 'gun' job, the gun reserved for them): 53 took it, 34 boarded a vehicle beside the spawn point first (Goodwood gun 8: a Sherman, again and
# again), 40 did nothing toward it - 'on his way to an objective: only for a gun with 2 known enemies in its arc' was asked of them as well. RULE [D] (switch gunjob): that question is not asked of the man spawned for the gun, and for
# JOB_KEEP_S after his spawn he boards nothing else (crew.want_board) while the gun is free. 0 = as before
from . import switches as _sw506j
GUNJOB_ON, JOB_KEEP_S = _sw506j.flag("gunjob", True), 12.0
SPAWN_GUN_M = 130.0   # [D] v59z52: a bot spawned for a gun (spawnsel 'gun' job) walks to it from this far
# s8t506 GUNFLANK. FACTS [V 13 server rounds, audit]: 67 of 398 men left the gun at once ('flanked by ...' 34, 'hit with nothing seen inside the arc' 33), half within 13 s; in 47 cases the next man of the team was on his way
# to the same gun within 15 s; a hit taken on the walk counted as a hit at the gun. RULE [D] (switch gunflank): such a gun gets nobody of that team for GUN_CONTEST_S; gunner.py counts hits since he mounted. 0 = as before
from . import switches as _sw506g
GUNFLANK_ON = _sw506g.flag("gunflank", True)
GUN_CONTEST_S = 30.0                 # [D] v59z30: a gun whose walker met an enemy within 15 m is not assigned again for this long
ATTACK_GUN_MIN = 3                   # [D] v59z30: known enemies in a gun's arc (score: soldier 1, vehicle / ship / plane 3) that draw an attacking bot off its objective
ENEMY_MEM_S = 6.0                    # [D] team memory age that counts
WALK_TIMEOUT_S, FINAL_TIMEOUT_S = 40.0, 15.0   # [D]
WALK3D_TIMEOUT_S = 100.0             # [D] v59z81: a gun reached through the building map (door + inside)
STALL3D_S, STALL3D_M = 20.0, 2.0     # [D] v59z206: a building-map gun walk that moved less than STALL3D_M in STALL3D_S has failed
# s8t342 GWSTILL (USER 2026-12-05 Broodseinde quick test: 'Bots are still routinely getting stuck in trenches'). FACTS [V bf42brain.log 12:37-12:46]: bot32 took
# gun 1 (948,759) at 12:40:27 through the building map, fell off its route in a German trench (N3FALL at (967.4,820.5), 'no start node within 1.5 m' x3) and stood
# at (966.9,802.5) until 'gives up gun 1 after 195 s - timeout' (STILL 20..170 s, N3SPEED down to 0.32 m/s): STALL3D covers only bwalk's street leg, the nav3d
# session inside never gave up; three of the round's six worst stuck cells were GUNWALK - (1156,832) swimming, (612,786) to the British 6in guns, (582,632) to a
# gun raised 17 m - and a 2D walk's own time grows with the REARFB leg. NOW [D]: a gun walk that moved less than GWSTILL_M (and no storey) in GWSTILL_S, the world
# not frozen - on the 2D walk: given up ('stood still ... on the walk', booked in the failure ledger as 'walk stall': before this rule such walks ran on into
# 'walk timeout' bookings); inside the building map: a stall like STALL3D's (a REARFB walk goes back to the open ground, else given up; its nav3d session
# ends). Review s8t342: both clocks restart after a gap of GWGAP_S in step calls (make-way drove him) and while the building walker has him wait or step
# aside. Switch gwstill
GWSTILL_S, GWSTILL_M, GWGAP_S = 30.0, 1.5, 2.0
try:
    from . import switches as _sw42
    GWSTILL_ON = _sw42.flag("gwstill", True)
except Exception: GWSTILL_ON = True
try: FOLLOWSWIM_ON = _sw42.flag("followswim", True)   # s8t436
except Exception: FOLLOWSWIM_ON = True
# s8t476 GUNNOENTRY (saved round 12-19 21:26 FH Alpenfestung, USER: 'bots run circles round a spot 1-2 m away'). FACTS [V bf42brain.log 21:34:36-21:34:57]:
# bot57 walked to vehicle gun 17 (Pak40 at (1167,780)), pressed E from 0.67-1.1 m and got 'use 57 noentry' six times (the only entry listed 8.3 m off and
# occupied) while the final approach (arrive 0.2 m) stepped round the entry - 1300 deg in 12 s within 1.2 m ('CIRCLE bot57', LookX 8, throttle 0) - until
# 'final approach timeout' 21 s after; the 'noentry x ENTRY_NOENTRY_N within reach' rule covered map guns only. RULE: a vehicle gun answering 'noentry'
# ENTRY_NOENTRY_N + 1 times is left as missing (GUN_MISSING_S) at once; within GUNHOLD_M of an entry in reach the man stands still and presses E [D]
try: GUNNOENTRY_ON = _sw42.flag("gunnoentry", True)
except Exception: GUNNOENTRY_ON = True
try: WALKARR_ON = _sw42.flag("walkarr", True)   # s8t506 (rule in step)
except Exception: WALKARR_ON = True
try: GUNFIN_ON = _sw42.flag("gunfin", True)   # s8t494 (rule at _cut_off)
except Exception: GUNFIN_ON = True
GUNHOLD_M = 1.2
# s8t498 GUNSTUCK. FACTS [V Broodseinde server round 2026-12-22 05:15]: 71 of 141 walks to a gun ended in a time-out or a stall (3700 bot-s of 11 min); bot40 took gun 1 (44 m off) and got stuck 38 times in 180 s: jump, free,
# stuck again 3 m on - never still long enough for GWSTILL. Nine recorded rounds: of 322 men who got into their gun ONE had been stuck GUNSTUCK_N times within GUNSTUCK_M on the way, of the walks given up 26. RULE [D]: a walk with
# GUNSTUCK_N new stuck reports (ctx.stuck_at) while the man stays within GUNSTUCK_M of one place is given up (booked as a walk stall) and his team sends nobody else there for a while (_team_block). Switch gunstuck
GUNSTUCK_N, GUNSTUCK_M = 6, 10.0
try: GUNSTUCK_ON = _sw42.flag("gunstuck", True)
except Exception: GUNSTUCK_ON = True
def stuck_walk(w, x, z, t_stuck, frozen=False):
    """counts the stuck reports (t_stuck = time of the man's last one) of walk w while he stays within GUNSTUCK_M of one place -> True = give up"""
    a = w.get("sg")
    if a is None or frozen or math.hypot(x - a[0], z - a[1]) > GUNSTUCK_M: w["sg"] = [x, z, 0, t_stuck]; return False
    if t_stuck is not None and t_stuck != a[3]: a[3] = t_stuck; a[2] += 1
    return a[2] >= GUNSTUCK_N
NOROUTE_S = 2.0                      # [D] v59z206: a 2D gun walk with no route on the walking map this long -> the building map (no building node: given up)
NOROUTE_TEAM_S = 30.0                # [D] v59z206: after a no-route give-up the walker's TEAM sends nobody else to that gun this long (the next nearest man usually stands in the same cut-off area)
# s8t365 NRGROW (USER 2026-12-07 Wake test: 'fix the six now' - Defgun (1117,747) no route). FACTS [V logs/bf42brain_20261207_221658_prev.log.gz
# 21:59:03-22:07:46]: team 1 took gun 1 (Defgun 1117,747) 12 times, 9 of them 'gives up gun 1 after 2 s - no route on the walking map' (bots 7, 48,
# 23, 42, 54, 59, 42, 7 ...), one every ~30 s = NOROUTE_TEAM_S; the walking map has no route to its rear point from where team 1 stands (failaudit
# had already given the spot up). RULE [D] (switch nrgrow): each further no-route give-up on the same gun by the same team within NRGROW_RESET_S of
# the last doubles that team's block (30, 60, 120 ... NRGROW_MAX_S); a man who gets into the gun clears the count. 0 = as before.
try: NRGROW_ON = _sw42.flag("nrgrow", True)
except Exception: NRGROW_ON = True
NRGROW_RESET_S, NRGROW_MAX_S = 300.0, 480.0   # review: the reset clock runs from the END of the last block (a 480 s block must not reset itself)
# v59z208 A GUN ON ANOTHER FLOOR IS AS FAR AS ITS WALK (USER 2026-11-29: 'Yes' to counting the real walk; FACT [V s8t301, Omaha 14:05:41]: 'GUNUSE bot10
# team 2 takes gun 15 at (936,1136) (holder of west_bunker, 3 m to the rear point)' - bot10 stood on the bunker's top floor (floor 40.3), gun 15's MG34
# is on the floor below (entry floor ~31.2): 'NAV3D bot10 PRE plan 152 nodes -> 16 points 46.6 m', down the one-man flight against a dozen men coming
# up - the head-on jam of s8t301): a bot that passes the 2D distance test but stands STOREY_DY or more above / below the gun's entry is measured by
# its building-map walk to the entry (self.walk3d, set by bf42brain: A* on nav_bld, cached, a few per pick); off the building map it costs the 2D
# distance + STOREY_PEN m per metre of height; no route through the building -> not this bot. The walk length is the pick distance (limits, order,
# walk timeout) [D]
STOREY_DY, STOREY_PEN = 2.5, 3.0
GUN_LOST_MAX_S = 300.0; GUNLOST_ON = _sw42.flag("gunlost", True)   # s8t494 (rule at GunUse._miss)
BOT_COOL_S, GUN_MISSING_S = 60.0, 60.0         # [D] a bot that left / gave up a gun; a gun that answered 'noentry' close up (destroyed / not spawned)
BUSY = ("FIGHT", "FMOVE", "HUNT", "GREN", "HEAL", "WIN", "WINHOLD", "STEAL",   # states that keep their bot
        "VFIGHT", "VHUNT", "VCOVER", "REPAIR", "VEXP", "MINE", "DISARM", "HEALGO", "GFLANK")   # v52i (s6t5: gun use took bot48 out of a VFIGHT vs a T34-85)
# s8t450 ATKGUN (USER Tarawa 2026-12-16: 'Allied Bots were getting on emplacements despite said emplacements facing the opposite direction of the
# combat, and despite the fact that they needed to attack ... sitting on AA/Shore guns despite only friendly vehicles coming from the water, and
# there being a low threat aircraft flying around whilst there tickets bled rapidly'). FACTS [V bf42brain.log 01:28-01:35, t2 = the attacker,
# PRESS on, 12-17 tickets/min]: 25 Allied gun takes in 7.6 min, 1441 man-s walking to guns + 1946 man-s in them (~1/4 of the team); takes up to
# 160 m behind the fight (COAST_NEAR_M 80 x2 on 'eager' guns, a coast / AA gun with 3+ - one enemy plane scores 3); the 25mmAA pair at
# (790,627) / (827,687): 125-286 s per man with 0-11 firing lines. RULE [D]: while a team bleeds tickets (commander ATTACKER posture or
# bleeding) its men walk to a gun only from NEAR_M (HOLD_WALK_M for a holder of the point it covers; no coast / AA reach, no 'eager' doubling,
# no expected-approach walk; the support walk keeps its own rules), an enemy plane counts for an AA gun only when one of its crew fired within
# ATK_PLANE_S, and a man in a gun that has seen no target for ATK_IDLE_S since he mounted / last saw one leaves it - that gun rests ATK_REST_S
# for his team (bf42brain _gun_atk_idle). Switch atkgun (0 = as before)
try: ATKGUN_ON = _sw32.flag("atkgun", True)
except Exception: ATKGUN_ON = True
# s8t461 MGNEST (USER 2026-12-18 Tarawa test: 'Make sure the bots use the emplacement MG's such as the Nambu 92. Not sure if they do'). FACTS [V
# bf42brain.log 12:30-12:49 + replay_20261218-123054 + Maps/FH_Tarawa-1943/guns.json]: 25 map MG nests (8 Stationary_Nambu, 17 Stationary_Type99), all
# Japanese; 158 gun takes / 89 mounts in 18 min but 0-1 of the Nambus and 2-3 of the Type 99s manned at any minute; per nest an Allied man / vehicle
# was 15-250 m inside its 120-deg arc in 0-6 % of 2-s samples (3-12 % out to 500 m); 31 men left a nest after 'idle 25 s'. An MG nest is wanted
# only for KNOWN enemy SOLDIERS 15-120 m in its arc - a loaded LVT / landing craft heading for its beach counted for coast / AT guns, never for an
# MG nest, so the beach MGs were empty until the men were ashore. RULE [D] (switch mgnest): a map MG nest (kind 'mg') also counts each crewed
# enemy craft afloat (landing craft, or a vehicle in the water: crew.veh_wet; not a ship) the team knows within NEST_CRAFT_M inside its arc as
# ATTACK_GUN_MIN (a full reason: a spawn job, the pick); free men walk NEST_WALK_M to such a nest (ATKGUN's bleeding-team cap still applies) and
# a man in it stays while such a craft is there (bf42brain _gun_watch). 0 = as before
try: MGNEST_ON = _sw32.flag("mgnest", True)
except Exception: MGNEST_ON = True
NEST_CRAFT_M, NEST_WALK_M = 300.0, 60.0   # [D]
ATK_PLANE_S, ATK_IDLE_S, ATK_REST_S = 30.0, 20.0, 120.0
COAST_SEA_M, COAST_NEAR_M = 1200.0, 80.0   # [D] s8t50: enemy ships / landing craft this far make a coastal gun worth manning; free bots walk this far to one
AA_AIR_M = 600.0                     # [D] s8t50: enemy planes this close make a spawned AA gun worth manning; v59z109 400 -> 600 (a walk of up to COAST_NEAR_M takes ~15 s, a plane covers 600 m in ~12 s)
VGUN_SYNC_S = 5.0                    # [D] s8t50: how often the spawned stationary guns are re-read from the vehicle list
PLANE_VTS = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")
# s8t332 THE GUN'S OWN ENTRY RADIUS (USER 2026-12-02 21:21 FH Iwo Jima: 'The axis couldn't figure out how to get into the Type 92 MG positions - I got into
# both so you can see how to do it'). FACTS [V replay 20261202-212127 + bf42brain.log; scratchpad r332\type92\*.py]: the four Nambu92Tripod guns sit in
# xx_bunker_m1 sandbag mounds - the entry point is at terrain level, the only standing spots (the mound top) 1.0-1.2 m higher, a bot's position 1.0 m over its
# feet: no standing spot comes within 1.92-2.03 m (3D) of the entry, and E was sent only within 1.6 m - 13 Type 92 walks (11 reached the gun, 0.03-0.14 m 2D
# from the entry), 0 'use' commands, every one 'final approach timeout (2.1x / 2.7x m)'; the game takes an entry within the template's setEntryRadius (3.0
# for this gun; the DLL 'use' then tries 5 m in the AI form); the user got in standing at 2.98 / 2.40 m. The guns spawn for the Japanese only (spawner
# teamOnVehicle 1) yet Allied walkers went to them too, and their failures counted against the gun for both teams ('left alone for 600 s'). -> E within
# max(1.6, the template's entryRadius - ENTRY_PAD_M), also on the building-map leg; failures and the 600 s lock-out per team; 'noentry' x ENTRY_NOENTRY_N
# within reach (the game refuses this team) blocks the gun for that team; a gun the data marks team-locked (tools/guns.py 'teamLock') is not offered to
# the other team [D]. Switch gunerad (0 = as before).
try:
    from . import switches as _sw32
    ERAD_ON = _sw32.flag("gunerad", True)   # switch gunerad
except Exception: ERAD_ON = True
ENTRY_PAD_M, ENTRY_NOENTRY_N = 0.25, 3   # [D] s8t332
ENTRY_EXTRA_M, ENTRY_EXPLORE_M = 0.5, 0.25   # [D] s8t339: failaudit 'entry_target' extra reach; limits.py exploring presses beyond the reach
# s8t332 FULL-TURN GUNS (USER 2026-12-02 21:42 FH Battle_Of_Foy: 'Bots did not seem to use the Flak 15'). FACTS [V replay 20261202-214219 + log; scratchpad
# r332foy\foy_flak]: no bot sat in any of the 7 flak guns (Flak18Artillery x3, Flak38 x4) all round; 'GUNUSE vehicle gun 16: Flak18Artillery (coast, 225 m/s,
# yaw 0.0..0.0)' - min = max = 0 is a full traverse in the data and the DLL (bf42ai.c 'min = max = 0 -> no limit, 360 deg'; gunner.step full; the user swung the
# 88 180 -> 304 deg), but info() read lo = hi = 0 and every arc test 'lo + 5 <= rel <= hi - 5' failed: 0 enemies at any bearing (offline repro on this code),
# while Allied soldiers were 15-120 m from the 88 in 193 s and Axis men within 25 m of it in 191 s; a 'coast' gun counted only ships / landing craft (Foy has
# none) and the 88 is a direct-fire cannon (pitch -5..85, level shots) - enemy armour never counted. -> yaw min == max = a full arc (lo/hi -185/185); a
# 'coast' or 'aa' vehicle gun that can fire level ('direct': pitch range holds 0) counts crewed enemy land vehicles like an AT gun and takes the
# defence / support-fire reason (expected(), bf42brain _gun_reason / _gun_watch); mortars (pitch -86..-36) are unchanged [D]. Switch fullarc (0 = as before).
try: VEFIX_ON = _sw32.flag("vefix", True)   # s8t372 VEFIX (rule at GunUse._veh_entry_fix); switch vefix
except Exception: VEFIX_ON = True
try: OBJAA_ON = _sw32.flag("objaa", True)   # s8t372 OBJAA (rule at GunUse.objaa); switch objaa
except Exception: OBJAA_ON = True
OBJAA_M = 150.0   # [D] an AA gun this near an own objective target defends it
import re
try: FULLARC_ON = _sw32.flag("fullarc", True)   # switch fullarc
except Exception: FULLARC_ON = True
# s8t336 (USER 2026-12-04 'Yes, look into them': the Foy stuck spots). FACTS [V r1-r6 logs; scratchpad t336 check:east + check:village]:
#  PICK_OWN  - the east Flak18 pits E11 (1625,1047) / E12 (1660,1040) were filled only by GUNUSE picks on 'the expected approach' (10 / 13 of 10 / 13 entries):
#              the pick asks _gun_reason for ANY squad of the team (i None: 'a squad defends the point'), the gunner watch 25 s later asks for the man's OWN
#              squad - 17 of 19 takers with a known squad were in 'attack' squads, so every one left after IDLE_S (0 rounds fired in 23 leaves, 721 + 756 s seated)
#              and was stuck in the closed sandbag ring (~10 bot-min). An expected-approach-only pick now needs the reason for the candidate's own squad - the
#              test the watch applies (gunuse_exp_own_skip). Switch 'gunpickown'.
#  ENEMY_CP  - gun 20, the Flak38 in a closed sandbag ring 7 m from the Axis base flag (852.96,1024.31): 158 walks in six rounds (138 Allied, deep in the
#              enemy's held point), 0 entries, 'entry not reached 3 times ... left alone for 600 s by team N' 3-4 times a round, the walkers jammed at the
#              ring: no gun walk / spawn job to a gun inside the radius of a point the enemy holds (gunuse_skip_enemycp). Switch 'gunenemycp'.
try: SPOT_ON = _sw32.flag("vgunmulti", True)   # review s8t339: map-gun spotter scopes skipped with the vehicle ones (switch vgunmulti)
except Exception: SPOT_ON = True
try: PICK_OWN = _sw32.flag("gunpickown", True); ENEMY_CP = _sw32.flag("gunenemycp", True)
except Exception: PICK_OWN = ENEMY_CP = True
# s8t344 SUPPORT FIRE FOR AN ATTACK (USER 2026-12-05 FH_Battle_Of_Stalingrad quick test: the two Soviet howitzers at the base were never manned; 'make sure
# the fix is built into the map generator so this doesn't happen again ... Ideally this is fixed so bots automatically recognize any vehicle/emplacement on
# any map automatically'). FACTS [V session scratchpad t344: usage344.py over all 150 brain logs 2026-11-20..12-05; tools/assetaudit.py over the 16 built
# maps]: the Howitzer105mm pair (562,389) / (577,389) - field_gun, data reach 600 m, soldiers 15..300 m, yaw +-20 deg - had 14 crew samples and no man;
# they stand 14 m from the Soviet base (not capturable), every objective lies across the river: stalingrad_docks 202 m off at -7 deg (in the arc, a clear
# line over the water), attack_point 326 m, red_square 435 m. A gun was worth a man only for known enemies in its arc (a free man within 25 m; an
# attacker on his way only for 3+), the commander's threat at the gun's nearest OWN point (the base: none) or a squad defending that point - nothing
# ever said 'this gun can shell the point we are attacking'. Same gap: Broodseinde 6in26cwt / Ger150er_Batterie / L24Fahrpanzer, Foy mortars 8 %, FH
# Omaha Defgun150mm 4.7 %, Mimoyecques Wasserfall 4.2 %. NOW [D]: a gun with fewer than ATTACK_GUN_MIN known enemies in its arc offers SUPPORT when a point
# its team ATTACKS (a commander squad's task, a point the team does not hold) lies within its soldier range (info rmin..rmax, vehlearn REACH) inside its
# arc (the _gun_reason arc test) with a line of fire in the map build's asset audit (assets.json; none / not tested -> allowed) - support_fn, set by
# bf42brain (_gun_support). Takers: any free man not BUSY, attackers on their way included, within SUPPORT_WALK_M of the rear point (x2 on 'eager'), not
# already nearer that point than SUP_AHEAD x the gun is (he would walk back); after the holder / near men (pick key 2); per team at most SUP_SHARE of its
# living men (at least 1) on support walks / guns. The gunner watch keeps him while the support holds and a SEEN target came within SUP_IDLE_S (else he
# leaves and that team's support at that gun rests SUP_COOL_S; s8t344 verify: bf42brain gun_tick checks that every gunner tick for the men sent for
# support - a coast-kind cannon's 'active' is kept fresh by any KNOWN enemy within 300 m it never sees nor fires at, so the idle watch never ran there).
# Guns: land guns (mg / at, level-firing coast / aa) and vehicle mortars (coast, no level fire). Switch gunsupport (0 = as before).
try: SUPPORT_ON = _sw32.flag("gunsupport", True)
except Exception: SUPPORT_ON = True
# s8t344 verify: VEHICLE CANNON SHELL GRAVITY. FACT [V vehicles_<mod>.json seats, session scratchpad t344\rv2\aimfly.py]: the stand-in template of a vehicle
# gun (sync_vehicle_guns) had no gravityModifier, so gunner._target_at aimed every static vehicle cannon with gravity x 1.0 - FH Howitzer105mm /
# Defgun150mm / Flak18Artillery fly with 2.0 (the Stalingrad howitzer 7-8 m short at the docks, the FH Omaha Defgun150mm 47 m instead of 183 m),
# BF1918 6in26cwt / Ger150er_Batterie 0.65, Frz37Inf 0.35 (213 m -> 698 m). NOW: the template carries the seat's fastest weapon's gravity_mod (the weapon
# its velocity comes from; = crew.py / vehlearn / soloswap, which already use it). A template the mod's guns_<mod>.json has keeps its own. Switch vgungm.
try: VGM_ON = _sw32.flag("vgungm", True)
except Exception: VGM_ON = True
# s8t361 FINAL APPROACH FAILS COUNT FOR BOTH TEAMS (USER 2026-12-06 Wake test: 'fix them all'; FACTS [V bf42brain.log 21:45:49-21:51:14 GUNUSE]: gun 5
# AA_Allies (1402,623): bot4 / bot61 / bot49 (team 2) 'final approach timeout (4.33 / 4.06 / 4.23 m from the entry)' -> 21:49:30 'entry not reached 3
# times - left alone for 600 s by team 2', then team 1's bot35 walked there and timed out 4.06 m short again (bot59 met an enemy) - the count is per
# team since s8t332 (the game can refuse one team: noentry / wrongteam stay per team). RULE [D]: a final-approach timeout is the ground round the
# entry (sandbags, a pit), the same for either team: it books both teams' counts, so GUN_FAIL_N of them leave the gun alone for both. Switch
# gunfailboth (0 = per team as before).
try: FAILBOTH_ON = _sw32.flag("gunfailboth", True)
except Exception: FAILBOTH_ON = True
SUPPORT_WALK_M, SUP_SHARE, SUP_AHEAD, SUP_IDLE_S, SUP_COOL_S = 60.0, 0.25, 0.8, 150.0, 180.0   # [D]
# s8t504 ARCWALK (USER 2026-12-22 Amiens: 'Allies didn't seem to use these artillery pieces in their base'). FACTS [V log + replay]: the Frz155er_Halbbatterie (three 155 mm barrels, 24 m blast, 187-600 m) stands at
# (459,891), 135-150 m from the French spawn points: enemies lay in its arc and range the whole round, nobody was ever sent - a free man walks NEAR_M / HOLD_WALK_M (a bleeding team no more than that), a support
# taker SUPPORT_WALK_M, a spawn job needs an own spawn within 120 m. The two howitzers nearer the spawn were manned all round. RULE [D] (switch arcwalk): an artillery piece (inf['arc']: its shells come down from
# above, it fights from the rear) with ATTACK_GUN_MIN known enemies in its reach, or a support reason, draws a man from ARCWALK_M - one with no known enemy within ARCWALK_CALM_M, not farther forward than ARC_AHEAD x
# the gun's distance from the attacked point; a team has ARC_SHARE of its men at most (two at least) in such guns or on the way
try: ARCWALK_ON = _sw32.flag("arcwalk", True)
except Exception: ARCWALK_ON = True
ARCWALK_M, ARCWALK_CALM_M, ARC_AHEAD, ARC_SHARE = 260.0, 100.0, 0.5, 0.2
TRAP_GUN_M = 1.5   # s8t337 [D] a gun this near a position traps.json lists 'shut' is that gun (brainlib/trapuse.py; set by bf42brain: GunUse.shut_pts)
# s8t340 GUNS IN GROUND THE WALKING MAP SHUTS (USER 2026-12-04 'Yes fix the notes you'd change and apply them for every map's vehicles/emplacements').
# FACTS [V Broodseinde round 2026-12-04 23:25-23:33 + Maps/bf1918_broodseinde/nav_*.bin; scratchpad t340 navpatch / navwide / navwhy]: the British
# 6in26cwt (600,820) / (598,840), Stokes (608,867) / (612,840) and FlyingPig (578,624) stand in a dry region of the walking map that is blocked
# from end to end (about x 430-670, z 780-960 - no water, no human walk data; the game's own infantry pathmap never reached it and the slope /
# area openings of tools/navslope.py left it shut); 94 walks ended at once 'no open cell near the rear point' (open cells searched 7 m round the
# rear point only) and the same guns were picked again by the next man 68+ times; vehicle guns (the FlyingPig) never try the building map.
#  REARFB  - no open cell within 7 m of the rear point -> the open cell nearest the gun's ENTRY within REARFB_M (REARFB_FAR_M under the failure
#            ledger's 'entry_target'; among cells within REARFB_TIE_M of the nearest, the one nearest the walker), walked to on the map, then
#            straight at the entry (as 'entry_target'), the final approach longer by the straight metres / REARFB_SPD; a vehicle gun whose rear
#            cell is blocked tries the building map first, like a map gun; nothing open in reach -> this team sends nobody to that gun for
#            REARFB_BLOCK_S (was: the next man at once). Switch gunrearfb (0 = as before).
#            Review s8t340 (FACTS [V rf340.py / rfall.py on the map files]: the nearest open cell to 6in26cwt (600,820) / (598,840) and Stokes
#            (608,867) is a pocket of 2-38 cells no walking field reaches; the nearest REACHABLE open cell lies 44 / 64 / 75 m from those entries
#            (FlyingPig 19 m, Vickers 18 m); British men spawn inside that region (Zonnebeke_Spawn5); no other built map has a gun or gun vehicle
#            whose rear point lacks an open cell within 7 m): only a cell that shares a walking field with the walker's own cell counts (fields
#            finite at both; walker off the map -> any point's field), searched to REARFB_M 80 m (REARFB_FAR_M 100 m under 'entry_target'); a
#            walker who already stands nearer the entry than that cell goes straight in from where he is; a vehicle gun tries the building
#            map only when no open cell lies within 7 m of its rear point (the old 2D start kept). Second review s8t340: the 7 m rear search
#            takes reachable cells only too (Stokes (612,840): its open cell there is a pocket) - but a map gun with a building node at its
#            entry keeps the old search (v59z206 goes on through the building map after 'no route'); a walker off the open map (no open
#            cell within 3 m - Zonnebeke_Spawn5) goes straight in when the entry lies within the search reach; the rings run on until no
#            unseen cell can be nearer, and cells beyond the reach (square corners) are dropped.
#  TRENCH  - the 'other floor' test (STOREY_DY) skipped the trench guns (Ger77er / Frz37Inf picks 'walking to the floor ... estimate'): a walker and
#            a gun entry that both stand within TRENCH_UP_M above the terrain (down to TRENCH_DOWN_M below it - a trench or pit) are on the same
#            ground; the height difference is the ground's, the 2D distance stands. Switch guntrench (0 = as before).
# s8t441 GUNSPOT (USER Essen 2026-12-13 'Three bots couldn't reach one bunker gun near the Wasserfall'). FACTS [V bf42brain.log 21:43-21:48]: bots 35, 39 and 32 stood
# at the bunker's south wall, 2.8-3.6 m from the entry of the gun vehicle on its roof, pushed into the wall until 'final approach timeout' and never pressed E (a
# vehicle gun's E came only inside its own radius); bot39 then got in from 4.4 m away when the boarding code pressed E. RULES [D]: (1) a vehicle gun without open
# ground at its entry but with a man's place in the building is walked to through the building; (2) a man who comes no nearer for GUNSPOT_STILL_S and stands
# within GUNSPOT_E_M presses E from there. Switch gunspot
GUNSPOT_E_M, GUNSPOT_STILL_S = 4.8, 0.8
try: GUNSPOT_ON = _sw32.flag("gunspot", True)
except Exception: GUNSPOT_ON = True
# s8t490 GUNSIDE. FACT [V bf42brain.log soak 12-21 04:09 FH Goodwood]: bot9 came to a Howitzer105mm from the side away from its entry; the walk's goal, the rear point (1.5 m behind the entry), lay beyond the gun: he stood
# 1.2 m from it, pushed against its body for 22 s ('knee 0.86 m' Crouch, no way ahead on the map: guns are not on it) and pressed no E, because E belongs to the final approach. RULE [D]: on the walk to a vehicle gun the
# final approach begins inside its entry radius, or where the man comes no nearer for GUNSPOT_STILL_S within GUNSPOT_E_M of the entry (then gunspot presses E from there). Switch gunside
try: GUNSIDE_ON = _sw32.flag("gunside", True)
except Exception: GUNSIDE_ON = True
# s8t490 GUNNEAR3. FACT [V 8 server rounds 12-21, scratch gfail.py]: every walk to gun 20 of Omaha (8 of 8, bunker Flak at (1140,1296)) and 6 of 6 to gun 11 of Alpenfestung (05:39-05:41) ended 'no route through the building map'
# with the man standing 2.7 m / 1.1 m from the gun: the last leg of the building walk ends in the gun's own body, he stops against it, 'stall again - goal walk given up'. RULE [D]: a building walk that ends within the reach
# of E (a vehicle gun GUNSPOT_E_M, a map gun its reach + GUNNEAR3_M) goes on as the final approach, once per walk. Switch gunnear3
GUNNEAR3_M = 1.5
try: GUNNEAR3_ON = _sw32.flag("gunnear3", True)
except Exception: GUNNEAR3_ON = True
def near_gun(w, inf, b, reach):
    """the building walk w failed: does the man stand at the gun already? (says True once per walk)"""
    if not GUNNEAR3_ON or w.get("near3"): return False
    ex, ey, ez = inf["entry"]; ok = math.hypot(ex - b["x"], ez - b["z"]) < (GUNSPOT_E_M if inf.get("rad") else reach + GUNNEAR3_M) and abs(b["y"] - 1.0 - ey) < 1.6
    if ok: w["near3"] = True
    return ok
def gun_side(w, inf, b, now):
    """GUNSIDE: the walker is at the gun already (see above)"""
    if not GUNSIDE_ON or not inf.get("rad"): return False
    ex, ey, ez = inf["entry"]; d = math.hypot(ex - b["x"], ez - b["z"])
    if d > GUNSPOT_E_M or abs(b["y"] - ey) > 2.0: w.pop("gsd", None); return False
    if d < max(1.2, 0.7 * inf["rad"]): return True
    s = w.get("gsd")
    if s is None or math.hypot(b["x"] - s[0], b["z"] - s[1]) > 0.3: w["gsd"] = (b["x"], b["z"], now); return False
    return now - s[2] > GUNSPOT_STILL_S
try: REARFB_ON = _sw32.flag("gunrearfb", True); TRENCH_ON = _sw32.flag("guntrench", True)
except Exception: REARFB_ON = TRENCH_ON = True
REARFB_M, REARFB_FAR_M, REARFB_TIE_M, REARFB_SPD, REARFB_BLOCK_S = 80, 100, 4.0, 1.5, 300.0   # [D] review s8t340: 30 / 60 -> 80 / 100 (Stokes 75 m)
REARFB_RADII = (8, 12, 16, 22, 30, 40, 50, 60, 70, 80, 90, 100)                              # [D] search rings (m)
# s8t449 TOWERGUN (USER 2026-12-15 Broken Arrow test; FAILAUDIT "final approach" 0/6, 2/6, 0/4, 0/4 at the paired Stationary_Brownings (560,551) /
# (561,549) / (520,505) / (520,507); the s8t447 round had (520,505/507) at 0/3 too). FACTS [V bf42brain 22:52:24-48]: bot9 took gun 14 "(52 m of
# walking to its floor)", walked the 2D map to (518.1,506.9) - 2.2 m from the entry across the ground, 7.99 m in 3D: the gun stands on a tower -
# and gave up "final approach timeout". A VEHICLE gun went through the building map only when the ground at its rear point was shut (REARFB) or
# the man was inside it (GUNSPOT); under a tower that ground is open. RULE [D]: a gun whose entry stands TOWER_DY or more above the terrain under
# it is walked to through the building map when it has a node there (no node: as before). Switch towergun
try: TOWERGUN_ON = _sw32.flag("towergun", True)
except Exception: TOWERGUN_ON = True
TOWER_DY = 4.0
TRENCH_UP_M, TRENCH_DOWN_M = 2.0, 4.0                                                       # [D]
NAV_INF = 65535   # nav.INF: a walking field's 'no route' value
# s8t368 SOLOSKIP (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log 01:36:10-01:36:20]: 'GUNUSE bot62 team 2 takes gun 8 at (898,853)' while bot62
# was in a one-man seat swap of his M3A1 (soloswap job, on foot between its seats) - gun_tick then ran gunuse.mounted for him. RULE [D] (switch soloseat,
# rule at soloswap SOLOSEAT_ON): a man in a running seat swap job (crew.solo.busy, set as self.solo by bf42brain) is no free man for a gun pick. 0 = as before.
try: SOLOSKIP_ON = _sw32.flag("soloseat", True)
except Exception: SOLOSKIP_ON = True
# s8t369 GUNPITCH (USER 2026-12-08 Wake test 13:34). FACTS [V bf42brain.log GUNWATCH 13:45:25 / 13:45:29 bot49 / bot48 'stays on its gun: support fire - 2
# known enemies 190 m off in its arc', 13:47:02 Ho-Ha 265 m / M3A1 249 m; vehicles_bf1942.json AA_Allies pitch -80..+2 (2 deg down at most); FAILAUDIT 3 silent
# gunners, GUNSBLOCK AA_Allies rounds stopped 10 m out at -1.2 deg]: the keep / support rules (bf42brain _gun_reason, _gun_support) tested range and yaw arc
# only. RULE [D] (switch gunpitch): the threat / attacked point (ground + GUN_PITCH_TGT_DY) must lie inside the gun's pitch range seen from its mount
# (gun position + GUN_PITCH_MOUNT_DY), GUN_PITCH_PAD deg inside the limit; only guns whose data pitch range is mostly upward (|min| > max: negative = up,
# no up-positive cannon) and with a known terrain height are tested. Counter gun_pitch_out. 0 = as before.
try: GUNPITCH_ON = _sw32.flag("gunpitch", True)
except Exception: GUNPITCH_ON = True
GUN_PITCH_TGT_DY, GUN_PITCH_MOUNT_DY, GUN_PITCH_PAD = 1.0, 1.0, 0.5   # [D]
from . import howitzer as _how   # s8t502 HOWITZER (rule there)
def wrap(a): return (a + 180.0) % 360.0 - 180.0
PLANEFIRST_M = 150.0   # s8t379 PLANEFIRST: no gun pick for a man with a free own plane this near (objfield.PLANEFIRST_ON sets ctx.plane_free_near)

# s8t430 AAFLIP (USER 2026-12-12 FH_Bombing_The_Reich-1943). FACTS [V vehicles_FH.json]: Flak18/36, Flak18/36AA and the factories' guns have pitch -5..+85,
# Vierling -29..+55 - up is POSITIVE there (every other AA gun: -70..-85 up); [V bf42brain.log 13:53:50]: 'GUNUSE vehicle gun 10: Factory2_Flak18/36 (mg,
# 405 m/s ...)' - kind 'mg', so no plane counted as its target and OBJAA (AA by an own target is manned) skipped it; the gunner itself turns them the
# right way. RULE [D] (s8t431, USER 'they're duel purpose': EVERY round; s8t430 objective rounds only, as with switch dualflak 0): a gun of vtype VTAAGun / AAGun with shells >= 250 m/s whose
# larger pitch limit is >= AAFLIP_DEG either way is kind 'aa'. Switch aaflip.
AAFLIP_DEG = 50.0
try: AAFLIP_ON = _sw32.flag("aaflip", True)
except Exception: AAFLIP_ON = True
def aa_flip(ctx, vtype, seat, vel):
    """s8t430 AAFLIP -> True for an AA gun whose data pitch is up-positive (rule above)"""
    if not AAFLIP_ON or (getattr(ctx, "objmode", None) is None and not _G27.DUAL_ON) or vtype not in ("VTAAGun", "AAGun") or (vel or 0.0) < 250.0: return False
    return float((seat.get("pitch") or {}).get("max") or 0.0) >= AAFLIP_DEG

class GunUse:
    def __init__(self, ctx, perc, hits, gunner, nav, mover, send_stop):
        self.ctx, self.perc, self.hits, self.gunner, self.nav, self.mover, self.stop = ctx, perc, hits, gunner, nav, mover, send_stop
        self.walk = {}; self.cool_bot = {}; self.missing = {}; self.t_pick = 0.0; self.noentry = {}
        self.walk3d = None   # v59z208: (x, y, z, entry x, y, z, team, now) -> building-map walk in m / None (not on the building map) / inf (no route) / 'later'
        # s8t339: listeners f(what, i, walk, outcome, why, now) - outcome pick / mounted / abandon / died (brainlib/vehlearn.py, failaudit.py); vlearn (arms,
        # multi-seat guns, data ranges), fa (failure-ledger remedies) and limits (learned entry reach) are set by bf42brain
        self.listeners = []; self.vlearn = None; self.fa = None; self.limits = None
        self.atk_rest = {}; self._atkc = {}   # s8t450 ATKGUN: (team, gun) -> rest until / team -> (time, bleeding)
        self.support_fn = None; self.sup_by = {}; self.sup_cool = {}   # s8t344 SUPPORT: f(team, inf, now) -> (why, cp, x, z) / None (bf42brain); man -> gun; (team, gun) -> rest until
    def pitch_ok(self, inf, tx, tz, hfn):
        """s8t369 GUNPITCH (rules at GUNPITCH_ON): ground point (tx, tz) + GUN_PITCH_TGT_DY inside the gun's pitch range from its mount -> True / False;
        True when the rule is off, the limits / heights are not known or the gun's pitch data is not mostly upward. hfn(x, z) -> terrain height or None"""
        if not GUNPITCH_ON or not inf: return True
        if inf.get("arc"): return True   # s8t502 HOWITZER: a shell that comes down from above - its range (rmin..rmax) decides, not the straight line
        pl_ = inf.get("plim"); pos = inf.get("pos")
        if not pl_ or not pos or len(pos) < 3 or hfn is None: return True
        try: pmin, pmax = float(pl_[0]), float(pl_[1])
        except (TypeError, ValueError, IndexError): return True
        if not (pmin < 0.0 and abs(pmin) > pmax): return True   # an up-positive or level-only gun: the sign is not sure
        try: th = hfn(tx, tz)
        except Exception: th = None
        if th is None: return True
        d = math.hypot(tx - pos[0], tz - pos[2])
        if d < 1.0: return True
        el = math.degrees(math.atan2(th + GUN_PITCH_TGT_DY - (pos[1] + GUN_PITCH_MOUNT_DY), d))   # up positive
        ok = -pmax + GUN_PITCH_PAD <= el <= -pmin - GUN_PITCH_PAD
        if not ok:
            self.ctx.inc("gun_pitch_out")
            if self.ctx.rn("gun_pitch_out") <= 20: self.ctx.log(f"GUNPITCH gun at ({pos[0]:.0f},{pos[1]:.0f},{pos[2]:.0f}) pitch {pmin:.0f}..{pmax:.0f}: point ({tx:.0f},{th:.0f},{tz:.0f}) {d:.0f} m at {el:+.1f} deg - outside, no keep / support")
        return ok
    def support_gun(self, inf):
        """s8t344 (SUPPORT_ON): a gun that can give an attack support fire - a land gun or a vehicle mortar (coast kind, no level fire)"""
        return self.land_gun(inf) or (bool(inf.get("veh")) and inf.get("kind") == "coast" and not inf.get("direct"))
    def atk_team(self, team, now):
        """s8t450 ATKGUN (rules at ATKGUN_ON): team bleeds tickets - the commander's ATTACKER posture or its bleeding test (cached 1 s)"""
        c_ = self._atkc.get(team)
        if c_ is not None and now - c_[0] < 1.0: return c_[1]
        cmd_ = getattr(self.ctx, "cmd", None); r_ = False
        if cmd_ is not None:
            try: r_ = bool((cmd_.__dict__.get("_atk") or {}).get(team)) or bool(cmd_.bleeding(team))
            except Exception: self.ctx.inc("gunuse_atk_exc"); r_ = False
        self._atkc[team] = (now, r_); return r_
    def _plane_fired(self, v, now):
        """s8t450 ATKGUN: a crew member of plane v fired within ATK_PLANE_S (perception last_shot, wall-clock)"""
        ls_ = getattr(self.perc, "last_shot", None) or {}; t_ = __import__("time").time()
        return any(ls_.get(c) is not None and t_ - ls_[c] < ATK_PLANE_S for c in (v.get("crew") or []))
    def gun_index(self, j):
        """s8t450 ATKGUN: the map / vehicle gun row index man j sits in, else None"""
        for gi in range(len(self.gunner.map)):
            if self._in_gun(j, gi): return gi
        return None
    def _in_gun(self, j, gi):
        """s8t344 review: man j sits in gun gi - a map gun by its row, a vehicle gun by its vehicle root (its row is made again every sync)"""
        s_ = self.gunner.st.get(j); sp_ = s_.get("sp") if s_ else None
        if not sp_ or not 0 <= gi < len(self.gunner.map): return False
        row_ = self.gunner.map[gi]
        return (row_.get("veh") is not None and sp_.get("veh") == row_.get("veh")) or sp_ is row_ or (not row_.get("veh") and sp_ == row_)
    def sup_count(self, team):
        """s8t344: this team's men on a support walk / in the gun they were sent to for support (stale entries dropped)"""
        n = 0
        for j, gi in list(self.sup_by.items()):
            w = self.walk.get(j)
            if (w is not None and w.get("gi") == gi and w.get("why") == "support") or self._in_gun(j, gi):
                if self.hits.team.get(j) == team: n += 1
            else: self.sup_by.pop(j, None)
        return n
    def job_reach(self, gi):
        """s8t504 ARCWALK: a man may spawn this far from gun gi for it"""
        t = (self.gunner.map or [])[gi] if ARCWALK_ON and 0 <= gi < len(self.gunner.map or []) else None
        return ARCWALK_M - 20.0 if t is not None and any((self.info(gi, tm) or {}).get("arc") for tm in (1, 2)) else 0.0
    def arc_far(self, team, j, b, now):
        """s8t504 ARCWALK: man j may leave for an artillery piece far from him: nobody near him, not too many gone already"""
        c = self.__dict__.setdefault("_arcn", {}).get(team)
        if c is None or now - c[0] > 0.9:
            n = sum(1 for w in self.walk.values() if (w.get("inf") or {}).get("arc") and w.get("team_") == team)
            n += sum(1 for k in self.gunner.st if self.hits.team.get(k) == team and (lambda g: g is not None and (self.info(g, team) or {}).get("arc"))(self.gun_index(k)))
            al = sum(1 for k, q in self.ctx.bots.items() if q.get("kind") == 2 and not q.get("person") and self.hits.team.get(k) == team and q.get("dying") in (0, None))
            c = self._arcn[team] = [now, n, max(2, int(ARC_SHARE * al))]
        if c[1] >= c[2]: self.ctx.inc("gunuse_arc_cap"); return False
        for e, v in (self.perc.mem.get(team) or {}).items():
            if not isinstance(e, tuple) and now - v[3] <= ENEMY_MEM_S and math.hypot(v[0] - b["x"], v[2] - b["z"]) < ARCWALK_CALM_M: self.ctx.inc("gunuse_arc_busy"); return False
        return True
    def sup_cap(self, team):
        alive = sum(1 for j, b in self.ctx.bots.items() if b.get("kind") == 2 and not b.get("person") and self.hits.team.get(j) == team and b.get("dying") in (0, None))   # s8t347: brain soldiers only
        return max(1, int(SUP_SHARE * alive))
    def _emit(self, outcome, i, w, why, now):
        for f in self.listeners:
            try: f("gun", i, w, outcome, why, now)
            except Exception: self.ctx.inc("gunuse_listener_exc")
    def _fa_rules(self, team, inf):
        fa = self.fa
        if fa is None or not inf or not inf.get("pos"): return ()
        try: return fa.gun_rules(team, inf["pos"][0], inf["pos"][2])
        except Exception: return ()
    def info(self, gi, team):
        sp = self.gunner.map[gi]; by = sp.get("byTeam", {}); own_ = by.get(str(team)); e = own_ or next(iter(by.values()), None)
        if not e: return None
        lk_ = sp.get("teamLock") or e.get("teamLock")   # s8t332: tools/guns.py - the spawner's teamOnVehicle
        if ERAD_ON and own_ is None and lk_ not in (None, 0, "0") and str(lk_) != str(team): return None
        t = self.gunner.tpl.get(e["pco"]) or {}; b = (t.get("bundles") or [{}])[0]
        if SPOT_ON and t and not sp.get("veh") and (("velocity" in t and not t.get("velocity")) or "marker" in str(t.get("projectile") or "").lower()):
            return None   # review s8t339 (vehlearn MULTI): a MAP gun that fires markers / has no muzzle velocity is a spotter scope, no gun (Broodseinde: 5 Scherenfernrohr in guns.json)
        lo, hi = ((b.get("min") or [-70.0])[0], (b.get("max") or [70.0])[0])
        full_ = FULLARC_ON and b.get("min") is not None and b.get("max") is not None and (abs(hi - lo) < 0.5 or hi - lo >= 359.0)   # s8t332: min = max = no limit
        if full_: lo, hi = -185.0, 185.0
        try: er_ = float(t.get("entryRadius") or 0.0)
        except (TypeError, ValueError): er_ = 0.0
        rng_ = t.get("rng"); arm_ = "normal"   # s8t339 (brainlib/vehlearn.py REACH / TRIAL): the data range of a vehicle gun; this round's arm of its template
        if self.vlearn is not None:
            try: arm_ = self.vlearn.gun_arm(gi, team) or "normal"   # second review: the template of the team that mans it
            except Exception: arm_ = "normal"
        gk_ = ("v:" + str(sp["vname"]).lower()) if sp.get("vname") else ("g:" + str(e.get("pco")).lower() if e.get("pco") else None)   # s8t339: template key (limits)
        pl_ = t.get("pitch")   # s8t369 GUNPITCH: pitch limits (data convention: negative = up) - a vehicle gun's seat, else the first bundle with a pitch range
        if pl_ is None:
            try:
                bp_ = [bd for bd in (t.get("bundles") or []) if isinstance(bd.get("min"), list) and isinstance(bd.get("max"), list) and len(bd["min"]) > 1 and len(bd["max"]) > 1 and abs(bd["max"][1] - bd["min"][1]) > 0.5]
                if bp_: pl_ = (float(bp_[0]["min"][1]), float(bp_[0]["max"][1]))
            except (TypeError, ValueError, AttributeError): pl_ = None
        return dict(plim=pl_,pos=sp["pos"], yaw=sp["yaw"], entry=e["entry"], rear=e["rear"], lo=lo, hi=hi, kind=t.get("kind", "mg"), rad=e.get("rad"), veh=sp.get("veh"), erad=er_,
                    full=full_, direct=bool(FULLARC_ON and t.get("direct")), rmin=(rng_[0] if rng_ else GUN_MIN_M), rmax=(rng_[1] if rng_ else GUN_MAX_M), arm=arm_, gk=gk_, arc=bool(t.get("arc")),
                    rcap=(rng_[2] if rng_ and len(rng_) > 2 else None))
    def land_gun(self, inf):
        """s8t332: a gun that is worth a man against land targets: mg / at, or a level-firing 'coast' / 'aa' vehicle gun (see FULLARC_ON)"""
        k_ = inf.get("kind", "mg")
        if inf.get("arc"): return True   # s8t502 HOWITZER
        return k_ in ("mg", "at") or (k_ in ("coast", "aa") and bool(inf.get("direct")))
    def reach(self, inf):
        """s8t332: the 3D distance from the entry within which a walker presses E at a static map gun (see ERAD_ON); s8t339: or the learned entry
        reach of its template when larger (brainlib/limits.py GUN)"""
        r = max(1.6, (inf.get("erad") or 0.0) - ENTRY_PAD_M) if ERAD_ON else 1.6
        if self.limits is not None and inf.get("gk"):
            try:
                lr = self.limits.gun_reach(inf["gk"])
                if lr and lr > r: r = lr
            except Exception: pass
        return r
    def _fail(self, i, gi, now, both=False):
        """s8t332: one failed walk of bot i to gun gi -> True when that makes GUN_FAIL_N (the gun is then left alone GUN_UNREACH_S - by this team only, ERAD_ON);
        s8t361 both (FAILBOTH_ON, a final-approach timeout): the other team's count is booked too and blocks that team at GUN_FAIL_N"""
        fl_ = self.__dict__.setdefault("fail", {}); tm_ = self.hits.team.get(i) if self.hits is not None else None
        k_ = (tm_, gi) if ERAD_ON else gi; fl_[k_] = fl_.get(k_, 0) + 1
        if both and FAILBOTH_ON and ERAD_ON and tm_ in (1, 2):
            ko_ = (3 - tm_, gi); fl_[ko_] = fl_.get(ko_, 0) + 1
            if fl_[ko_] >= GUN_FAIL_N and not self._blocked(3 - tm_, gi, now):
                self.__dict__.setdefault("tblock", {})[ko_] = now + GUN_UNREACH_S; self.ctx.inc("gunuse_unreach_both")
                self.ctx.log(f"GUNUSE gun {gi}: entry not reached {fl_[ko_]} times (final approach, either team) - left alone for {GUN_UNREACH_S:.0f} s by team {3 - tm_} too")
        if fl_[k_] < GUN_FAIL_N: return False
        if ERAD_ON and tm_ in (1, 2): self.__dict__.setdefault("tblock", {})[(tm_, gi)] = now + GUN_UNREACH_S
        else: self.missing[gi] = now + GUN_UNREACH_S
        self.ctx.inc("gunuse_unreach"); return True
    def fails(self, i, gi):
        fl_ = self.__dict__.get("fail", {}); tm_ = self.hits.team.get(i) if self.hits is not None else None
        return fl_.get((tm_, gi) if ERAD_ON else gi, 0)
    def sync_vehicle_guns(self, now):
        """s8t50 (USER s8t49: 'make sure the bots know how to board and use the coastal guns' - FACT: Midway's two Defgun are SPAWNED vehicles
        [V VEHS log], guns.json has only static map guns, so no bot was ever sent): every live stationary gun VEHICLE (not mobile, no drive, one
        seat with weapons - Defgun, Flak38, AA guns of any mod [V vehicles_bf1942.json]) becomes a gun-map entry: position / heading / entry point
        from the live vehicle and its data. Entries are kept by root (indices stay stable); a dead / gone one is marked missing."""
        if now - self.__dict__.get("_vg_t", -1e9) < VGUN_SYNC_S: return
        self._vg_t = now; veh = getattr(self, "veh", None); c = getattr(self.gunner, "crew", None)
        if veh is None or c is None: return
        idx = self.__dict__.setdefault("_vg_idx", {}); nv = getattr(self.ctx, "naval", None)
        vl_ = self.vlearn
        for v in veh.v.values():
            d = c.data(v); seats = d.get("seats") or []
            multi_ = False   # s8t339 (brainlib/vehlearn.py MULTI, switch vgunmulti): one weapon seat, seat 0, plus other seats (BF1918 MarkIHowitzer + its 'Craner')
            if vl_ is not None and len(seats) > 1 and not v.get("mobile") and d.get("drive") is None and seats[0].get("weapons"):
                try: multi_ = bool(vl_.multi_gun(v.get("name"), d))
                except Exception: multi_ = False
            if v.get("mobile") or d.get("drive") is not None or (len(seats) != 1 and not multi_) or not seats[0].get("weapons") or v.get("vtype") in PLANE_VTS: continue
            if nv is not None and nv.role(v) is not None: continue
            if vl_ is not None:   # s8t339: a marker scope (BF1918 Scherenfernrohr: velocity 0, no damage) is no gun
                try:
                    if vl_.spotter(v.get("name")): self.ctx.inc("gunuse_vgun_spotter"); continue
                except Exception: pass
            if multi_: self.ctx.inc("gunuse_vgun_multi")
            if not d.get("entry_pts") or v.get("fx") is None: continue
            r = v["root"]; st = seats[0]; vel = max((w.get("velocity") or 0.0) for w in st["weapons"]) or 1000.0
            w0_ = max(st["weapons"], key=lambda w: w.get("velocity") or 0.0); gm_ = w0_.get("gravity_mod") if VGM_ON else None   # s8t344 verify (VGM_ON)
            kind = "aa" if vel >= 250.0 and (st.get("pitch") or {}).get("min", 0.0) <= -60.0 else ("coast" if vel < 250.0 else "mg")   # [D] AA: steep up-pitch (flak38 -70, AA -80 [V]), cannon < 250 m/s
            gvt_ = v.get("gun_vt") or v.get("vtype")   # s8t430 OBJGUN: an objective target's own vehicle type
            if kind == "mg" and aa_flip(self.ctx, gvt_, st, vel): kind = "aa"; self.ctx.inc("gunuse_aaflip")
            e = d["entry_pts"][0]; ex, ez = c._ew(v, e["pos"]); ux, uz = ex - v["x"], ez - v["z"]; n = math.hypot(ux, uz) or 1.0
            rear = [ex + ux / n * 1.5, ez + uz / n * 1.5]; hd = math.degrees(math.atan2(v["fx"], v["fz"]))
            ot = c.own_team(v); teams = [str(ot)] if ot in (1, 2) else ["1", "2"]
            ent = dict(entry=[ex, v["y"] + e["pos"][1], ez], rear=rear, pco=st.get("pco"), rad=float(e.get("radius") or 2.0))
            fx_ = (self.__dict__.get("efix") or {}).get((v.get("name"), round(v["x"]), round(v["z"])))   # s8t372 VEFIX: the entry the game reported for this vehicle (rule at _veh_entry_fix)
            if fx_ is not None and math.hypot(fx_[3] - v["x"], fx_[4] - v["z"]) < 1.0:
                ent["entry"] = list(fx_[:3]); ux_, uz_ = fx_[0] - v["x"], fx_[2] - v["z"]; n_ = math.hypot(ux_, uz_) or 1.0
                ent["rear"] = [fx_[0] + ux_ / n_ * 1.5, fx_[2] + uz_ / n_ * 1.5]
            row = {"pos": [v["x"], v["y"], v["z"]], "yaw": hd, "byTeam": {t: dict(ent) for t in teams}, "veh": r, "fwd": (v["fx"] / (math.hypot(v["fx"], v["fz"]) or 1.0), v["fz"] / (math.hypot(v["fx"], v["fz"]) or 1.0)),
                   "vname": v.get("name")}   # s8t339: the template name stays with the row after the vehicle is gone (vehlearn keys)
            y = st.get("yaw") or {}; p_ = st.get("pitch") or {}
            dir_ = p_.get("min") is not None and p_.get("max") is not None and p_["min"] <= 0.0 <= p_["max"] and abs(p_["max"] - p_["min"]) >= 0.5   # s8t332: a level shot is possible (88 -5..85 yes, mortar -86..-36 no)
            tp_ = self.gunner.tpl.setdefault(st.get("pco"), {"pco": st.get("pco"), "vehicleType": gvt_, "velocity": vel, "kind": kind, "direct": dir_,
                                                             "bundles": [{"name": y.get("bundle"), "min": [y.get("min", -70.0), 0, 0], "max": [y.get("max", 70.0), 0, 0]}],
                                                             "gravityModifier": gm_})
            if "pitch" not in tp_ and p_.get("min") is not None and p_.get("max") is not None: tp_["pitch"] = (float(p_["min"]), float(p_["max"])) if kind != "aa" or float(p_["max"]) < AAFLIP_DEG else (-float(p_["max"]), -float(p_["min"]))   # s8t369 GUNPITCH: the seat's pitch limits (s8t431: an up-positive flak gun's turned to up = negative)
            if _G27.GUNMOUNT_ON and p_.get("mount") and kind != "coast" and vel >= _G27.GUNMOUNT_V_MIN and "pitch" in tp_ and not tp_.get("mount_done") and (kind != "aa" or float(p_.get("max") or 0.0) < AAFLIP_DEG):   # s8t468 GUNMOUNT: the barrel's reach, not the mount's
                m_ = float(p_["mount"]); tp_["pitch"] = (tp_["pitch"][0] + m_, tp_["pitch"][1] + m_); tp_["mount_done"] = True; self.ctx.inc("gunuse_mount")
            if _how.HOWITZER_ON and "arc" not in tp_:   # s8t502 HOWITZER: the barrel's true limits (its tilt on the mount)
                h_ = _how.arc_gun(st, gvt_ if (self.gunner.crew.data(v) or {}).get("drive") is None else None) if getattr(self.gunner, "crew", None) is not None else _how.arc_gun(st); tp_["arc"] = h_ is not None; b_ = float(p_.get("base") or 0.0)
                if h_ is not None: tp_["direct"] = dir_ = False; tp_["pitch"] = (-h_["hi"], -h_["lo"]); self.ctx.inc("gunuse_arc")
                elif b_ and "pitch" in tp_ and kind != "aa": tp_["pitch"] = (tp_["pitch"][0] + b_, tp_["pitch"][1] + b_); tp_["direct"] = dir_ = tp_["pitch"][0] <= 0.0 <= tp_["pitch"][1]
            if vl_ is not None and "rng" not in tp_:   # s8t339 (vehlearn REACH): the soldier range from the data reach (mortars 30 m .. reach; flame guns .. their reach)
                try: tp_["rng"] = vl_.range_of(v.get("name"))
                except Exception: tp_["rng"] = None
            if r in idx: self.gunner.map[idx[r]] = row; continue
            if any(not g.get("veh") and math.hypot(g["pos"][0] - v["x"], g["pos"][2] - v["z"]) < 3.0 for g in self.gunner.map): continue   # a static map gun already
            old_ = next((ro for ro, gi_ in idx.items() if ro not in veh.v and math.hypot(self.gunner.map[gi_]["pos"][0] - v["x"], self.gunner.map[gi_]["pos"][2] - v["z"]) < 5.0), None)
            if old_ is not None:   # s8t54 audit: a respawned gun (new root) takes over its dead predecessor's index - the gun map no longer grows with every respawn
                gi_ = idx.pop(old_); idx[r] = gi_; self.gunner.map[gi_] = row; self.missing.pop(gi_, None); continue
            idx[r] = len(self.gunner.map); self.gunner.map.append(row); self.ctx.inc("gunuse_vgun")
            fa_ = FULLARC_ON and y.get("min") is not None and y.get("max") is not None and (abs(y["max"] - y["min"]) < 0.5 or y["max"] - y["min"] >= 359.0)
            rg_ = (self.gunner.tpl.get(st.get("pco")) or {}).get("rng")
            self.ctx.log(f"GUNUSE vehicle gun {idx[r]}: {v.get('name')} ({kind}, {vel:.0f} m/s, yaw {y.get('min')}..{y.get('max')}{' = arc 360' if fa_ else ''}{', level fire' if dir_ and not tp_.get('arc') else ''}{', ARC GUN: %.0f..%.0f deg up' % (-tp_['pitch'][1], -tp_['pitch'][0]) if tp_.get('arc') else ''}"
                         f"{', soldiers %.0f..%.0f m (data reach)' % (rg_[0], rg_[1]) if rg_ else ''}{', multi-seat' if multi_ else ''}) at ({v['x']:.0f},{v['z']:.0f}) teams {teams}")
        for r, gi in idx.items():
            v = veh.v.get(r)
            if v is None or not veh.alive(v): self.missing[gi] = now + VGUN_SYNC_S + 1.0
    def occupied(self, gi):
        gx, gz = self.gunner.map[gi]["pos"][0], self.gunner.map[gi]["pos"][2]
        vr = self.gunner.map[gi].get("veh")
        if vr and getattr(self, "veh", None) is not None and self.veh.occupied(self.veh.v.get(vr) or {}):   # s8t50; s8t347: + other human players (pcrew)
            return "crew " + str(self.veh.v[vr]["crew"] or "-") + (f" players {self.veh.v[vr]['pcrew']}" if self.veh.v[vr].get("pcrew") else "")
        og_ = (self.veh.v.get(vr) or {}) if vr and getattr(self, "veh", None) is not None else {}
        if og_.get("gun_crew") or og_.get("gun_pcrew"): return f"crew {og_.get('gun_crew') or '-'} players {og_.get('gun_pcrew') or '-'} (objective)"   # s8t430 OBJGUN
        for j, b in self.ctx.bots.items():
            if b.get("bseat") == 1 and b.get("bpos"):
                try:
                    if math.hypot(float(b["bpos"][0]) - gx, float(b["bpos"][2]) - gz) < 2.5: return f"bot{j}"
                except (TypeError, ValueError): pass
            if b["kind"] == 1 and math.hypot(b["x"] - gx, b["z"] - gz) < 1.5: return f"native bot{j}"   # vp1: a driver row sits at the PCO position
            if b.get("person") and b.get("veh") not in (None, "0x00000000", "0") and b.get("x") is not None and math.hypot(b["x"] - gx, b["z"] - gz) < 2.5:
                return f"player row {j}"   # s8t347: another human player seated at the gun (the row's x/z = the seat body)
        for j, w in self.walk.items():
            if w["gi"] == gi: return f"walker bot{j}"
        h = getattr(self.perc, "hum", None)
        if h and h.pos and math.hypot(h.pos[0] - gx, h.pos[2] - gz) < 1.5: return "human"
        return None
    def dual_skip(self, inf, v):
        """s8t431 (gunner DUAL_ON): the gun of inf is a dual-purpose flak gun none of whose shells hurts vehicle v"""
        if not _G27.DUAL_ON or not inf.get("veh"): return False
        try:
            D = self.gunner.dual_of(self.veh.v.get(inf["veh"]))
            return D is not None and self.gunner.dual_best(D, v)[0] is None
        except Exception: self.ctx.inc("gunuse_dual_exc"); return False
    def nest_craft(self, inf, team, now):
        """s8t461 MGNEST (rules at MGNEST_ON) -> how many crewed enemy craft afloat the team knows within NEST_CRAFT_M inside this MG nest's arc"""
        if not (MGNEST_ON and inf and inf.get("kind") == "mg") or getattr(self, "veh", None) is None: return 0
        c_ = self.__dict__.setdefault("_nestc", {}); k_ = (team, round(inf["pos"][0], 1), round(inf["pos"][2], 1)); h_ = c_.get(k_)
        if h_ is not None and now - h_[0] < 1.0: return h_[1]
        cr_ = getattr(self.gunner, "crew", None); nv_ = getattr(self.ctx, "naval", None); gx, gz = inf["pos"][0], inf["pos"][2]; n = 0
        for v in self.veh.known_for(team, now):
            if not self.veh.alive(v) or not occupied(v) or self.veh.vteam(v) in (team, None, 0) or v.get("x") is None: continue
            d = math.hypot(v["x"] - gx, v["z"] - gz)
            if not GUN_MIN_M <= d <= NEST_CRAFT_M: continue
            if nv_ is not None and nv_.role(v) is not None: continue   # a ship: the coast guns' business
            if not (v.get("vtype") == "VTLcvp" or (cr_ is not None and cr_.veh_wet(v))): continue
            rel = wrap(math.degrees(math.atan2(v["x"] - gx, v["z"] - gz)) - inf["yaw"])
            if inf["lo"] + 5.0 <= rel <= inf["hi"] - 5.0: n += 1
        c_[k_] = (now, n); return n
    def arc_enemies(self, inf, team, now):
        n = 0; gx, gz = inf["pos"][0], inf["pos"][2]
        inf["craft_n"] = 0
        if MGNEST_ON and inf.get("kind") == "mg":   # s8t461 MGNEST (rules at MGNEST_ON): a loaded craft heading for its beach
            nc_ = self.nest_craft(inf, team, now)
            if nc_: inf["craft_n"] = nc_; n += ATTACK_GUN_MIN * nc_; self.ctx.inc("gunuse_nest_craft")
        if (inf.get("kind") == "at" or (inf.get("kind") in ("coast", "aa") and (inf.get("direct") or inf.get("arc")))) and getattr(self, "veh", None) is not None:   # v57: an AT gun is wanted for enemy vehicles the team knows in its arc; s8t332: + a level-firing cannon (the FH 88); review s8t332: 'aa' too, as the header / land_gun() say
            for v in self.veh.known_for(team, now):
                if self.veh.vteam(v) == team or not self.veh.alive(v): continue
                if inf.get("kind") in ("coast", "aa") and (v.get("vtype") in PLANE_VTS + ("VTLcvp",) or not occupied(v) or (getattr(self.ctx, "naval", None) is not None and self.ctx.naval.role(v) is not None)): continue   # s8t332: crewed land targets only (ships / landing craft: the coast rule below); s8t347: + pcrew
                if inf.get("kind") == "aa" and self.dual_skip(inf, v): self.ctx.inc("gunuse_dual_nohurt"); continue   # s8t431: no man for a Vierling because of a tank
                d = math.hypot(v["x"] - gx, v["z"] - gz)
                if inf.get("arc") and not inf["rmin"] <= d <= inf["rmax"]: continue   # s8t502 HOWITZER
                if not inf.get("arc") and not GUN_MIN_M <= d <= AT_GUN_MAX_M: continue
                if _G27.ATINF and v.get("vtype") in _G27.AT_CRAFT_VTS and d > _G27.AT_CRAFT_MAX_M: continue   # v59z227 (gunner AT_INF_V): the gunner does not fire at landing craft this far - no man for them
                rel = wrap(math.degrees(math.atan2(v["x"] - gx, v["z"] - gz)) - inf["yaw"])
                if inf["lo"] + 5.0 <= rel <= inf["hi"] - 5.0: n += 3
        if inf.get("kind") in ("coast", "aa") and getattr(self, "veh", None) is not None:   # s8t50: coastal gun - enemy ships / landing craft; AA - enemy planes
            nv = getattr(self.ctx, "naval", None); c = getattr(self.gunner, "crew", None)
            for v in self.veh.v.values():
                if not self.veh.alive(v): continue
                vt = v.get("vtype")
                if inf["kind"] == "coast":
                    if not (vt == "VTLcvp" or (nv is not None and nv.role(v) is not None)): continue
                    tm = self.veh.vteam(v) if vt == "VTLcvp" else (c.own_team(v) if c is not None else None); rng = COAST_SEA_M
                else:
                    if vt not in PLANE_VTS or (v.get("y") or 0.0) < inf["pos"][1] + 8.0: continue
                    if ATKGUN_ON and self.atk_team(team, now) and not self._plane_fired(v, now): self.ctx.inc("gunuse_atk_plane_quiet"); continue   # s8t450 ATKGUN
                    tm = self.veh.vteam(v); rng = AA_AIR_M
                if tm not in (1, 2) or tm == team: continue
                d = math.hypot(v["x"] - gx, v["z"] - gz)
                if not GUN_MIN_M <= d <= rng: continue
                rel = wrap(math.degrees(math.atan2(v["x"] - gx, v["z"] - gz)) - inf["yaw"])
                if inf["kind"] == "aa" or inf["lo"] + 5.0 <= rel <= inf["hi"] - 5.0: n += 3
        rmin_, rmax_ = inf.get("rmin", GUN_MIN_M), inf.get("rmax", GUN_MAX_M)   # s8t339 (vehlearn REACH): the data range of a vehicle gun (mortar 30 m .. reach)
        if inf.get("arm") == "eager": rmax_ = max(rmax_, min(rmax_ * 1.5, inf["rcap"])) if inf.get("rcap") else rmax_ * 1.5   # s8t339 (vehlearn TRIAL 'eager'); review: never past the data reach (second review: never shorter than 'normal')
        for e, v in (self.perc.mem.get(team) or {}).items():
            if isinstance(e, tuple) or now - v[3] > ENEMY_MEM_S: continue
            d = math.hypot(v[0] - gx, v[2] - gz)
            if not rmin_ <= d <= rmax_: continue
            rel = wrap(math.degrees(math.atan2(v[0] - gx, v[2] - gz)) - inf["yaw"])
            if inf["lo"] + 5.0 <= rel <= inf["hi"] - 5.0: n += 1
        inf["exp"] = False
        if n == 0 and EXPECT_ON and (self.land_gun(inf) or inf.get("arm") == "eager") and self.expected(inf, team, now): n = 1; inf["exp"] = True   # v59z115: + AT guns; s8t332: + level-firing coast / aa vehicle guns; s8t339: any gun on its 'eager' arm
        return n
    def expected(self, inf, team, now):
        """v59z80 (USER Iwo test s8t150: the defenders are 'not utilizing the bunkers overlooking the base, the MG's in said bunkers'. FACTS [V
        s8t150 GUNUSE]: 11 MG positions on the map; the Japanese mounted ONE (gun 9, 3 times), tried gun 8 ten times ('final approach
        timeout', 3.3-3.5 m from the entry every time), never went near the other nine; [V code] a gun was only wanted with a KNOWN enemy
        15-120 m inside its arc and a free man within 25-45 m): a DEFENDING team mans the MGs whose arc covers the approach it expects - the
        commander's threat point of the gun's nearest own control point (within EXPECT_CP_M), EXPECT_MIN_M..EXPECT_MAX_M from the gun,
        inside the yaw limits. self.expect(team, x, z, now) -> (x, z) or None is set by bf42brain. [D]"""
        f2 = getattr(self, "reason_fn", None)   # v59z115 (bf42brain._gun_reason): support fire / defence of the gun's point, any arc width
        if f2 is not None:
            try: r_ = f2(team, inf, None, now)
            except Exception: r_ = None
            inf["exp_why"] = r_; return bool(r_)
        f = getattr(self, "expect", None)
        if f is None: return False
        gx, gz = inf["pos"][0], inf["pos"][2]
        try: T = f(team, gx, gz, now)
        except Exception: T = None
        if not T: return False
        d = math.hypot(T[0] - gx, T[1] - gz)
        if not EXPECT_MIN_M <= d <= EXPECT_MAX_M: return False
        rel = wrap(math.degrees(math.atan2(T[0] - gx, T[1] - gz)) - inf["yaw"])
        return inf["lo"] + 5.0 <= rel <= inf["hi"] - 5.0
    def wanted(self, team, now):
        """v59z52: map guns of this team worth a spawn job: free, ATTACK_GUN_MIN+ known enemies in the arc, no free team-mate within NEAR_M of its
        rear point -> [(gun index, x, z, enemies score)] (cached 2 s per team)"""
        c = self.__dict__.setdefault("_want", {}).get(team)
        if c and now - c[0] < 2.0: return c[1]
        out = []
        for gi in range(len(self.gunner.map or [])):
            if now < self.missing.get(gi, 0) or self._blocked(team, gi, now) or self.occupied(gi): continue
            inf = self.info(gi, team)
            if not inf: continue
            if self.enemy_cp(team, inf["pos"][0], inf["pos"][2]): continue   # s8t336 (ENEMY_CP)
            if inf.get("arm") == "off" or "off" in self._fa_rules(team, inf): continue   # s8t339 (vehlearn OFF / failaudit gun_off)
            ne = self.arc_enemies(inf, team, now)
            if OBJAA_ON and ne < ATTACK_GUN_MIN and self.objaa(team, inf): ne = ATTACK_GUN_MIN   # s8t372 OBJAA: a spawn job too
            if ne < ATTACK_GUN_MIN - (1 if inf.get("arm") == "eager" else 0): continue
            rx, rz = inf["rear"][0], inf["rear"][1]
            if any(b.get("kind") == 2 and not b.get("person") and self.hits.team.get(j) == team and math.hypot(b["x"] - rx, b["z"] - rz) <= NEAR_M for j, b in self.ctx.bots.items()): continue   # s8t347: a human near it is not sent
            out.append((gi, rx, rz, ne))
        self._want[team] = (now, out); return out
    def tick(self, now, controlled, plan, cp_pos):
        if now - self.t_pick < 1.0: return
        self.t_pick = now
        self.sync_vehicle_guns(now)   # s8t50
        if not self.gunner.map: return
        for team in (1, 2):
            # s8t51 (FACT s8t50: 2 Defgun + 4 AA guns added, 0 picks - ship / vehicle gun seats in gunner.st filled MAX_PER_TEAM): map / vehicle guns only
            # v59z30 (USER 2026-11-06: 'There should be no emplacement limit per team - it should instead come down to the bot deciding if it is
            # strategically beneficial to use any of said guns'): no team cap (was 3, then max(3, bots // 5)). Per gun / per bot instead: the team
            # knows enemies in that gun's arc (arc_enemies), the bot is free and close (holder of a control point the gun covers, or nearby), and
            # a bot on its way to an objective (OBJ) leaves its attack only for a gun with ATTACK_GUN_MIN or more known enemies in its arc [D]
            for gi in range(len(self.gunner.map)):
                if ATKGUN_ON and now < self.atk_rest.get((team, gi), 0.0): self.ctx.inc("gunuse_atk_rest"); continue   # s8t450 ATKGUN: it saw nothing for the last man
                if now < self.missing.get(gi, 0) or self._blocked(team, gi, now) or self.occupied(gi): continue   # v59z206: + a team's no-route block
                inf = self.info(gi, team)
                if not inf: continue
                gx, gz = inf["pos"][0], inf["pos"][2]
                if self.enemy_cp(team, gx, gz): self.ctx.inc("gunuse_skip_enemycp"); continue   # s8t336 (ENEMY_CP)
                if self.trap_shut(gx, gz): self.ctx.inc("gunuse_skip_trap"); continue   # s8t337: the trap audit found no body way to it
                if inf.get("arm") == "off": self.ctx.inc("gunuse_skip_vtrial_off"); continue   # s8t339 (vehlearn OFF: this template kills nothing on this map)
                fa_ = self._fa_rules(team, inf)
                if "off" in fa_: self.ctx.inc("gunuse_skip_failaudit"); continue   # s8t339 (failaudit gun_off: this team's walks there keep failing)
                eag_ = inf.get("arm") == "eager"
                ne = self.arc_enemies(inf, team, now)
                if OBJAA_ON and ne < ATTACK_GUN_MIN and self.objaa(team, inf): ne = ATTACK_GUN_MIN; self.ctx.inc("gunuse_objaa")   # s8t372 OBJAA (rule at objaa)
                sup_ = None   # s8t344 (SUPPORT_ON): fewer known enemies in the arc than draw an attacker off (ATTACK_GUN_MIN) -> a point the team attacks in its range / arc
                if SUPPORT_ON and self.support_fn is not None and ne < ATTACK_GUN_MIN and now >= self.sup_cool.get((team, gi), 0.0) and self.support_gun(inf):
                    try: sup_ = self.support_fn(team, inf, now)
                    except Exception: sup_ = None; self.ctx.inc("gunuse_sup_exc")
                    if sup_ and self.sup_count(team) >= self.sup_cap(team): self.ctx.inc("gunuse_sup_cap"); sup_ = None
                if not ne and not sup_: continue
                rf_own_ = getattr(self, "reason_fn", None) if (PICK_OWN and inf.get("exp")) else None   # s8t336 (PICK_OWN): the reason must hold for the man's own squad
                near_cps = {c for c, p in cp_pos.items() if math.hypot(p[0] - gx, p[1] - gz) <= HOLD_CP_M}   # v58r audit: NAV.cps = (x, z, radius) - p[-1] was the radius
                best = None
                for j, b in self.ctx.bots.items():
                    if b["kind"] != 2 or not controlled(j) or self.hits.team.get(j) != team or j in self.walk or j in self.gunner.st: continue
                    if now < self.cool_bot.get(j, 0) or b.get("bseat") or b.get("seated") == 1 or b.get("dying") not in (0, None): continue
                    so_ = getattr(self, "solo", None)
                    if SOLOSKIP_ON and so_ is not None and so_.busy(j, now): self.ctx.inc("gunuse_skip_solo"); continue   # s8t368 SOLOSKIP
                    pl = plan.get(j) or {}
                    if pl.get("state") in BUSY: continue
                    # v59z166 (sim swim_board 2026-11-22: 'GUNUSE bot1 ... takes gun 15 at (1080,1519) (nearby, 67 m ...)' 20 s into its swim to a
                    # landing craft - the plan was dropped, the walk timed out after 40 s and the bot was sent ashore): a bot on its way into a landing
                    # craft at the shore (crew.shore_craft plan, on foot or swimming) keeps that plan - the craft is its way across the water [D]
                    if pl.get("state") == "BOARD" and pl.get("shore_craft"): continue
                    cmd_ = getattr(self.ctx, "cmd", None)
                    if FOLLOWSWIM_ON and cmd_ is not None and hasattr(cmd_, "following") and (cmd_.following(j, now) or cmd_.awaits_heli(j, now)): self.ctx.inc("gunuse_skip_follow"); continue   # s8t436 FOLLOWSWIM (rule at cmdsupport.FOLLOWSWIM_ON): the player's men stay with him
                    if cmd_ is not None and getattr(cmd_, "garrison_keep", None) and cmd_.garrison_keep(j, gx, gz): self.ctx.inc("gunuse_skip_garrison"); continue   # v59z83
                    pfn_ = getattr(self.ctx, "plane_free_near", None)   # s8t379 PLANEFIRST (rules at brainlib/objfield.py): a free plane near him comes before a gun
                    if pfn_ is not None and pfn_(j, b, team, now, PLANEFIRST_M, False) is not None: self.ctx.inc("gunuse_skip_plane"); continue
                    holder = pl.get("state") == "OBJHOLD" and pl.get("cp") in near_cps
                    d = math.hypot(inf["rear"][0] - b["x"], inf["rear"][1] - b["z"])
                    if self.nav is not None: d = _wi509.walk_m(self.nav, b["x"], b["z"], inf["rear"][0], inf["rear"][1], d)   # s8t509 WAYIN (3)
                    jb_ = (self.ctx.__dict__.get("spawn_job") or {}).get(j)
                    sj_ = bool(jb_ and jb_[2] == "gun" and jb_[0] == f"gun{gi}" and now - jb_[3] < 60.0 and d <= (ARCWALK_M if ARCWALK_ON and inf.get("arc") else SPAWN_GUN_M))   # v59z52: spawned for this gun
                    norm_ = ne > 0 and not (pl.get("state") == "OBJ" and not (sj_ and GUNJOB_ON) and ne < ATTACK_GUN_MIN - (1 if eag_ else 0))   # v59z30: attackers keep attacking unless the gun has a real field of fire; s8t339: one less on 'eager'
                    if norm_:
                        lim_ = max(HOLD_WALK_M if holder else NEAR_M, COAST_NEAR_M if inf.get("kind") in ("coast", "aa") and ne >= 3 else 0.0,   # v59z109: + AA guns (USER 2026-11-15; FACT [V replay 2vbg7sjgfc]: the best human took AA guns for 6 plane kills; [V s8t183]: gun_mount 2 all round)
                                   EXPECT_WALK_M if (inf.get("exp") and pl.get("state") in ("HOLD", "OBJHOLD")) else 0.0, NEST_WALK_M if (MGNEST_ON and inf.get("craft_n")) else 0.0) * (2.0 if eag_ else 1.0)   # s8t50: boats coming -> walk farther; v59z80: a defender walks EXPECT_WALK_M to a gun on the expected approach; s8t339: x2 on 'eager'
                        if ATKGUN_ON and self.atk_team(team, now) and lim_ > (HOLD_WALK_M if holder else NEAR_M):   # s8t450 ATKGUN: a bleeding team walks to a gun only from near it
                            lim_ = HOLD_WALK_M if holder else NEAR_M
                            if d > lim_ and not sj_: self.ctx.inc("gunuse_atk_far")
                        if ARCWALK_ON and inf.get("arc") and ne >= ATTACK_GUN_MIN and lim_ < d <= ARCWALK_M and not sj_ and self.arc_far(team, j, b, now): lim_ = ARCWALK_M; self.ctx.inc("gunuse_arc_walk")   # s8t504 ARCWALK
                        norm_ = sj_ or d <= lim_
                    sup_j = False
                    if not norm_:   # s8t344 (SUPPORT_ON): the support walk - its own reach, never back past the gun from nearer the point
                        if not sup_: continue
                        lim_ = SUPPORT_WALK_M * (2.0 if eag_ else 1.0)
                        far_ = d > lim_ and ARCWALK_ON and inf.get("arc") and d <= ARCWALK_M and self.arc_far(team, j, b, now)   # s8t504 ARCWALK
                        if far_: lim_ = ARCWALK_M
                        if d > lim_: continue
                        if math.hypot(sup_[2] - b["x"], sup_[3] - b["z"]) < (ARC_AHEAD if far_ else SUP_AHEAD) * math.hypot(sup_[2] - gx, sup_[3] - gz): self.ctx.inc("gunuse_sup_ahead"); continue
                        sup_j = True; holder = False
                    if rf_own_ is not None and not sup_j:   # s8t336 (PICK_OWN), after the cheap tests and the walk limit (review: reason_fn only for men in reach)
                        if not (jb_ and jb_[2] == "gun" and jb_[0] == f"gun{gi}" and now - jb_[3] < 60.0):   # a man spawned for this gun keeps his job
                            try: ok_own_ = bool(rf_own_(team, inf, j, now))
                            except Exception: ok_own_ = True
                            if not ok_own_: self.ctx.inc("gunuse_exp_own_skip"); continue
                    d3_ = None
                    ent_ = inf.get("entry")
                    if self.walk3d is not None and ent_ and len(ent_) > 2 and abs(b["y"] - ent_[1]) >= STOREY_DY and not self._same_ground(b, ent_):   # v59z208 (rules at STOREY_DY): a gun on another floor; s8t340 (TRENCH): not when both stand on the ground
                        w3_ = self.walk3d(b["x"], b["y"], b["z"], ent_[0], ent_[1], ent_[2], team, now)
                        if w3_ == "later": self.ctx.inc("gunuse_storey_later"); continue   # this tick's building searches are spent - asked again next pick
                        d3_ = w3_ if w3_ is not None else d + STOREY_PEN * abs(b["y"] - ent_[1])
                        if d3_ == float("inf") or (not sj_ and d3_ > lim_):
                            self.ctx.inc("gunuse_storey_far")
                            if self.ctx.stats.get("gunuse_storey_log", 0) < 60:
                                self.ctx.inc("gunuse_storey_log"); self.ctx.log(f"GUNUSE bot{j} skips gun {gi} at ({gx:.0f},{gz:.0f}): {d:.0f} m on the map but {d3_:.0f} m of walking to the floor {b['y'] - ent_[1]:+.1f} m away ({'building map' if w3_ is not None else 'estimate'}) - over {lim_:.0f} m")
                            continue
                        d = d3_
                    if sj_ and not sup_j: holder = True
                    key = (0 if holder else (2 if sup_j else 1), d)   # s8t344: support takers after the holder / near men
                    if best is None or key < best[0]: best = (key, j, holder, d, d3_, sup_j)
                if best:
                    _, j, holder, d, d3_, sup_j = best
                    self.__dict__.setdefault("_arcn", {}).pop(team, None); self.walk[j] = dict(gi=gi, team_=team, t0=now, phase="2d", k=None, inf=inf, sol=self.ctx.bots[j].get("sol"), tu=0.0, tf=None, rear_ok=False, why="support" if sup_j else ("holder" if holder else "near"),
                                        wt=max(WALK_TIMEOUT_S, d / 3.0 + 15.0) * (2.0 if "more_time" in fa_ else 1.0), fa=tuple(fa_))   # v59z81: a 170 m walk to a gun on the expected approach needs more than 40 s (sim: both first walkers timed out); s8t339: failaudit 'more_time' x2
                    if "entry_target" in fa_: self.walk[j]["rear_ok"] = True   # s8t339 (failaudit 'entry_target'): straight at the entry, no rear point first
                    if sup_j: self.sup_by[j] = gi; self.ctx.inc("gunuse_sup_pick")
                    plan.pop(j, None); self.ctx.inc("gunuse_pick"); self._emit("pick", j, self.walk[j], None, now)
                    why_ = sup_[0] if sup_j else ((inf.get('exp_why') or 'the expected approach is in its arc') if inf.get('exp') else str(ne) + ' known enemies in its arc')
                    self.ctx.log(f"GUNUSE bot{j} team {team} takes gun {gi} at ({gx:.0f},{gz:.0f}) ({'holder of ' + ','.join(sorted(near_cps)) if holder else ('support' if sup_j else 'nearby')}, {d:.0f} m {'of walking to its floor' if d3_ is not None else 'to the rear point'}): {why_}")
                    if d3_ is not None: self.ctx.inc("gunuse_storey_pick")
                    if inf.get("exp") and not sup_j: self.ctx.inc("gunuse_expect_pick")
    def _raised(self, inf):
        """s8t449 TOWERGUN (rules at TOWERGUN_ON): the gun's entry stands TOWER_DY or more above the terrain under it (a tower / platform gun)"""
        if not TOWERGUN_ON: return False
        T = getattr(self.ctx, "terr", None); ent = inf.get("entry")
        if T is None or not ent or len(ent) < 3: return False
        try: he = T.h_in(ent[0], ent[2])
        except Exception: return False
        if he is None or float(ent[1]) - float(he) < TOWER_DY: return False
        self.ctx.inc("gunuse_tower"); return True
    def _same_ground(self, b, ent):
        """s8t340 (TRENCH_ON): walker b and the gun entry ent (x, y, z) both at ground level - the entry TRENCH_DOWN_M below .. TRENCH_UP_M above the
        terrain under it, the walker's feet (position - 1 m) no more than TRENCH_UP_M above the terrain under him (ctx.terr = the vnav.bin heights;
        none there -> False, the storey test as before)"""
        if not TRENCH_ON: return False
        T = getattr(self.ctx, "terr", None)
        if T is None: return False
        try:
            he = T.h_in(ent[0], ent[2]); tb = b.get("terr")
            if tb is None: tb = T.h_in(b["x"], b["z"])
            if he is None or tb is None: return False
            ok_ = -TRENCH_DOWN_M <= float(ent[1]) - he <= TRENCH_UP_M and (float(b["y"]) - 1.0) - float(tb) <= TRENCH_UP_M
        except (TypeError, ValueError, AttributeError): return False
        if ok_: self.ctx.inc("gunuse_trench_ground")
        return ok_
    def _reach_fields(self, bx, bz):
        """review s8t340 (REARFB_ON): the names of the walking fields finite at the walker's cell (open cell within 3 m), sorted; None when he stands
        off the open map or no field reaches him (then any point's field counts - nav.fin_any)"""
        nv = self.nav; fd = getattr(nv, "field", None)
        if not isinstance(fd, dict) or not fd: return None
        kb = nv.open_k(bx, bz, 3)
        if kb is None: return None
        return tuple(sorted(n for n, f in fd.items() if f[kb] != NAV_INF)) or None
    def _miss(self, gi, now):
        """s8t494 GUNLOST: a gun that refuses every man near it (shot up, not respawned) is left alone twice as long each time, GUN_MISSING_S .. GUN_LOST_MAX_S, until somebody sits in it. FACT [V server round 12-21: gun 1 of the
        Lumbermill shot up at 17:17, seven men sent into its room one after the other, every 60 s, each pressed E three times]. -> seconds"""
        n = self.__dict__.setdefault("miss_n", {}); c = n[gi] = n.get(gi, 0) + 1 if GUNLOST_ON else 1
        s = min(GUN_LOST_MAX_S, GUN_MISSING_S * 2 ** (c - 1)); self.missing[gi] = now + s; return s
    def _cut_off(self, f, b):
        """s8t494 GUNFIN: the open ground this man stands on (or beside) has no way to the point of field f: waypoint_f would start from the nearest cell that has one, through the wall between"""
        k = self.nav.open_k(b["x"], b["z"]); return k is not None and f[k] == NAV_INF
    def _bnode_at(self, inf):
        """review s8t340: the building-map node at the gun's entry (bnode), None when there is no building map / node; kept per gun"""
        bn = getattr(self, "bnode", None)
        if bn is None or getattr(self, "bwalk", None) is None or not inf.get("entry"): return None
        c_ = self.__dict__.setdefault("_bn_c", {}); k_ = tuple(round(float(v), 2) for v in inf["entry"])
        if c_.get(k_) is None:   # a missing node is asked again (the building map may still be loading)
            try: c_[k_] = bn(*inf["entry"])
            except Exception: c_[k_] = None
        return c_[k_]
    def _reach_ok(self, fn_):
        """review s8t340: -> test(cell) - the cell is finite in one of the fields fn_ (the walker's, _reach_fields), or with fn_ None in any point's field"""
        nv = self.nav; fd = getattr(nv, "field", None) or {}
        fl = [fd[n] for n in fn_ if n in fd] if fn_ else None
        if fl: return lambda kk: any(f[kk] != NAV_INF for f in fl)
        fa_ = getattr(nv, "fin_any", None)
        return fa_ if fa_ is not None else (lambda kk: True)
    def _inside_gun(self, inf, b):
        """s8t441 GUNSPOT: no open ground a walker reaches within 2 m of the gun's entry, but a building node people can get to within 1.6 m"""
        ex, ey, ez = inf["entry"]; nd = self._bnode_at(inf)
        if nd is None or math.dist((nd[0], nd[1] + 1.0, nd[2]), (ex, ey, ez)) > 1.7: return False
        live_ = getattr(self, "bnode_live", None)
        if live_ is not None and not live_(nd): return False
        nv = self.nav; ok_ = self._reach_ok(self._reach_fields(b["x"], b["z"]))
        for oz in range(-2, 3):
            for ox in range(-2, 3):
                kk = nv._k(ex + ox, ez + oz)
                if kk is None or nv.grid[kk] or not ok_(kk): continue
                if math.hypot(nv.x0 + kk % nv.w + 0.5 - ex, nv.z0 + kk // nv.w + 0.5 - ez) <= 2.0: return False   # open ground a man walks to, beside the entry
        return True
    def _rear_open(self, rx, rz, fn_):
        """review s8t340 (FACT [V Broodseinde nav + fields_clean.bin]: Stokes (612,840)'s rear point (612.1,840.4) has open cell (611,847) within 7 m - a pocket
        no walking field reaches; the walks ended 'no route on the walking map', booked 'no route'): the open cell nearest the rear point within 7 m that
        passes the reach test, else None"""
        nv = self.nav; ok_ = self._reach_ok(fn_); best = None
        for oz in range(-7, 8):
            for ox in range(-7, 8):
                kk = nv._k(rx + ox, rz + oz)
                if kk is None or nv.grid[kk] or not ok_(kk): continue
                d_ = (nv.x0 + kk % nv.w + 0.5 - rx) ** 2 + (nv.z0 + kk // nv.w + 0.5 - rz) ** 2
                if best is None or d_ < best[0]: best = (d_, kk)
        return best[1] if best else None
    def _open_near(self, x, z, rmax, bx, bz, fn_=None):
        """s8t340 (REARFB_ON): the open walking-map cell nearest (x, z) within rmax m, searched in the rings REARFB_RADII; among the cells within
        REARFB_TIE_M of the nearest one the cell nearest the walker (bx, bz) -> (cell index, metres from (x, z)) or (None, None).
        Review s8t340: only cells finite in a walking field that is finite at the walker's cell too (fn_ = _reach_fields; none -> nav.fin_any) - a pocket
        the walking map cannot reach is no way in; the rings go on until every cell nearer than the nearest one found was seen, and cells beyond rmax
        (square corners) are dropped. The candidates are kept per (point, reach, field set, field version)."""
        nv = self.nav
        key = (round(x, 1), round(z, 1), rmax, fn_, getattr(nv, "clean_n", 0), getattr(nv, "fields_ver", 0))
        cc = self.__dict__.setdefault("_rfb_c", {}); cand = cc.get(key)
        if cand is None:
            ok_ = self._reach_ok(fn_); cand = []; r0 = -1
            for r in REARFB_RADII:
                if r > rmax: break
                for oz in range(-r, r + 1):
                    for ox in range(-r, r + 1):
                        if max(abs(ox), abs(oz)) <= r0: continue   # the inner square was searched
                        kk = nv._k(x + ox, z + oz)
                        if kk is None or nv.grid[kk] or not ok_(kk): continue
                        cx_ = nv.x0 + kk % nv.w + 0.5; cz_ = nv.z0 + kk // nv.w + 0.5
                        cand.append((math.hypot(cx_ - x, cz_ - z), cx_, cz_, kk))
                r0 = r
                if cand and r >= min(c[0] for c in cand) + REARFB_TIE_M: break   # no unseen cell is within the tie band of the nearest one found (final review: + REARFB_TIE_M)
            cand = [c for c in cand if c[0] <= rmax]
            if len(cc) > 64: cc.clear()
            cc[key] = cand
        if not cand: return None, None
        dmin = min(c[0] for c in cand)
        pk = min((c for c in cand if c[0] <= dmin + REARFB_TIE_M), key=lambda c: math.hypot(c[1] - bx, c[2] - bz))
        return pk[3], pk[0]
    def trap_shut(self, gx, gz):
        """s8t337 (switch trapuse, brainlib/trapuse.py): the map build's trap audit found no soldier-body way to the gun at (gx, gz) - no room within its entry
        reach and no wall low enough to jump (traps.json 'shut')"""
        for x, z in getattr(self, "shut_pts", None) or ():
            if abs(x - gx) <= TRAP_GUN_M and abs(z - gz) <= TRAP_GUN_M: return True
        return False
    def enemy_cp(self, team, gx, gz):
        """s8t336 (ENEMY_CP): the name of a control point the other team holds whose radius covers (gx, gz), else None (owner_fn set by bf42brain)"""
        f = getattr(self, "owner_fn", None)
        if not ENEMY_CP or f is None or self.nav is None: return None
        try: own = f() or {}
        except Exception: return None
        for c, p in (getattr(self.nav, "cps", None) or {}).items():
            o_ = own.get(c)
            if o_ in (1, 2) and o_ != team and len(p) > 2 and math.hypot(p[0] - gx, p[1] - gz) <= p[2]: return c
        return None
    def _team_block(self, i, gi, now):
        """v59z206: the walker's team sends nobody to gun gi for NOROUTE_TEAM_S (a no-route give-up)"""
        tm_ = self.hits.team.get(i) if self.hits is not None else None
        if tm_ in (1, 2):
            blk_ = NOROUTE_TEAM_S
            if NRGROW_ON:   # s8t365 NRGROW (rules at NRGROW_ON): repeat no-route give-ups on the same gun double the team's block
                c_ = self.__dict__.setdefault("nrcount", {}); k_ = (tm_, gi); n_, t_ = c_.get(k_, (0, -1e9))
                n_ = n_ + 1 if now - t_ < NRGROW_RESET_S else 1
                blk_ = min(NRGROW_MAX_S, NOROUTE_TEAM_S * 2 ** (n_ - 1)); c_[k_] = (n_, now + blk_)   # t_ = when this block ends
                if n_ > 1:
                    self.ctx.inc("gunuse_nrgrow"); self.ctx.inc("gunuse_nrgrow_log")
                    if self.ctx.rn("gunuse_nrgrow_log") <= 20: self.ctx.log(f"GUNUSE t{tm_} gun {gi}: no route {n_} times in a row - team keeps off it {blk_:.0f} s")
            self.__dict__.setdefault("tblock", {})[(tm_, gi)] = now + blk_
    def _blocked(self, team, gi, now): return now < self.__dict__.get("tblock", {}).get((team, gi), 0.0)
    def contested(self, i, now):
        """s8t506 GUNFLANK (rule at GUNFLANK_ON): bot i just left his gun because of an enemy beside / behind it -> his team sends nobody there for GUN_CONTEST_S"""
        gi = self.__dict__.get("last_gi", {}).pop(i, None); tm_ = self.hits.team.get(i) if self.hits is not None else None
        if not GUNFLANK_ON or gi is None or tm_ not in (1, 2): return False
        tb = self.__dict__.setdefault("tblock", {}); tb[(tm_, gi)] = max(tb.get((tm_, gi), 0.0), now + GUN_CONTEST_S); self.ctx.inc("gunuse_flank_block"); return True
    def _n3dwait(self, i):
        """s8t342 review: the building walker has him wait (a stair yield) or step aside (make-way) - no GWSTILL stall"""
        f_ = getattr(self, "n3dwait", None)
        if f_ is None: return False
        try: return bool(f_(i))
        except Exception: return False
    def abandon(self, i, why, now):
        w = self.walk.pop(i, None); self.sup_by.pop(i, None)   # s8t344 review: a given-up support walk no longer counts against the team's share
        if w:
            self.cool_bot[i] = now + BOT_COOL_S; self.ctx.inc("gunuse_abandon"); self.ctx.log(f"GUNUSE bot{i} gives up gun {w['gi']} after {now - w['t0']:.0f} s - {why}"); self.stop(i)
            if w.get("phase") == "3d" and getattr(self, "leave3d", None) is not None:   # s8t342 review: a walk given up inside the building map ends its nav3d session
                try: self.leave3d(i, now, "gunwalk")                                     # (it would carry the gun's goal into the next state)
                except Exception: pass
            if self.limits is not None and w.get("use_d") is not None and str(why).startswith("final approach") and not getattr(self.ctx, "frozen", False):   # s8t339 (limits GUN): E pressed, never in (review: not a time-out the freeze made)
                try: self.limits.gun_entry(w["inf"].get("gk"), w["use_d"], False)
                except Exception: pass
            self._emit("abandon", i, w, why, now)
    def mounted(self, i, now):
        """the walker sits in a gun (B bseat 1). Review s8t339: bf42brain gun_tick sees the seat before the bot loop reaches step(), so both call this -
        the walk ends, the E press that put him in is booked (limits GUN) and the listeners hear 'mounted' (failure ledger / vehicle learner)"""
        w = self.walk.pop(i, None)
        if w is None: return False
        self.__dict__.setdefault("last_gi", {})[i] = w["gi"]   # s8t506 GUNFLANK
        self.__dict__.setdefault("miss_n", {}).pop(w["gi"], None); self.ctx.inc("gunuse_mounted"); self.ctx.log(f"GUNUSE bot{i} in gun {w['gi']} after {now - w['t0']:.0f} s")
        if NRGROW_ON and self.hits is not None: (self.__dict__.get("nrcount") or {}).pop((self.hits.team.get(i), w["gi"]), None)   # s8t365 NRGROW: a man got in - the count starts again
        if self.limits is not None and w.get("use_d") is not None and now - w.get("tu", -1e9) < 4.0:   # s8t339 (limits GUN): the E press that put him in
            try: self.limits.gun_entry(w["inf"].get("gk"), w["use_d"], True)
            except Exception: pass
        self._emit("mounted", i, w, None, now); return True
    def step(self, i, b, now):
        """walk the picked bot to its gun; True while it is handled here."""
        w = self.walk.get(i)
        if w is None: return False
        inf = w["inf"]
        lst_ = w.get("lst"); w["lst"] = now; w["gap_"] = lst_ is not None and now - lst_ > GWGAP_S   # s8t342 review: step not called (make-way drove him) -> GWSTILL clocks restart
        if b.get("sol") != w["sol"]: self.walk.pop(i, None); self.sup_by.pop(i, None); self.ctx.inc("gunuse_died"); self._emit("died", i, w, None, now); return False
        if b.get("bseat") == 1: self.mounted(i, now); return False
        occ = self.occupied(w["gi"])
        if occ and occ != f"walker bot{i}": self.abandon(i, f"gun taken by {occ}", now); return False
        sv = self.perc.seen.get(i)
        if sv and now - sv[1] < 0.5:
            o = self.perc._obj(sv[0])
            if o and math.hypot(o["x"] - b["x"], o["z"] - b["z"]) < 15.0:
                # v59z30 (sim Stalingrad without a team cap: 15 of 17 walks ended 'enemy seen within 15 m' and the same 4 guns were re-picked 6-7x
                # by other bots): the way to a gun with an enemy that close is contested -> nobody is sent to that gun for GUN_CONTEST_S [D]
                self.missing[w["gi"]] = max(self.missing.get(w["gi"], 0), now + GUN_CONTEST_S); self.abandon(i, "enemy seen within 15 m", now); return False
        if now - w["t0"] > (w.get("wt", WALK_TIMEOUT_S) + WALK3D_TIMEOUT_S if w.get("b3") else w.get("wt", WALK_TIMEOUT_S) + FINAL_TIMEOUT_S) and w["phase"] != "final": self.abandon(i, "timeout", now); return False
        if GUNSTUCK_ON and w["phase"] != "final" and stuck_walk(w, b["x"], b["z"], getattr(self.ctx, "stuck_at", {}).get(i), getattr(self.ctx, "frozen", False)):   # s8t498 GUNSTUCK
            self.ctx.inc("gunuse_stuck_walk"); self._team_block(i, w["gi"], now); self.abandon(i, f"stood still, stuck {GUNSTUCK_N} times within {GUNSTUCK_M:.0f} m on the walk ({b['x']:.1f},{b['z']:.1f})", now); return False
        pl = w.setdefault("pl", dict(state="GUNWALK", target=None))
        # v59z81 INSIDE A BUNKER (USER 2026-11-12: 'why is that? If the MG is on the map it should be accessible'. FACTS [V s8t150 + map files]:
        # gun 8 at (874,1214) stands INSIDE the bunker at the Suribachi-bottom flag - its entry AND its rear point lie in blocked cells of the
        # walking map (a 10 x 10 m block), so the walk ended at the nearest open cell outside the wall ('LEARN bot0 wall 0.65 m ahead ...
        # already blocked', 3.3-3.5 m from the entry, 10 of 10 tries); the BUILDING map (nav_bld.bin) has a node 0.2 m from that entry in a
        # walkable piece of 877 nodes at ground level, nodes within 1.4 m of 10 of the 11 MG entries): a gun whose rear point is blocked on the
        # walking map - or whose entry a walker already failed to reach - is walked to through the building map (door, then inside; bwalk,
        # the route the window spots use) to the building node at its entry; then the normal final approach / 'use' [D]
        if self.nav is None and w["phase"] != "final":   # s8t371 NAVLESS (Coral Sea): no walking map - only guns within the final approach are walked to
            if math.hypot(inf["rear"][0] - b["x"], inf["rear"][1] - b["z"]) > 4.0: self.ctx.inc("gunuse_navless_skip"); self.abandon(i, "no walking map", now); return False
            w["k"] = -1; w["ax"], w["az"] = b["x"], b["z"]; w["rear_ok"] = True; w["phase"] = "final"; w["tf"] = now   # as the s8t340 straight-in start (line ~785)
        if w["phase"] == "2d" and "b3" not in w:
            w["b3"] = None; bn = getattr(self, "bnode", None)
            kr = self.nav._k(inf["rear"][0], inf["rear"][1])
            # s8t340 (REARFB): a vehicle gun whose rear point has no open cell within 7 m too (review s8t340: one the old 2D start reached keeps it -
            # Iwo Defgun / AA guns have a blocked rear CELL, an open one within 7 m and a building node at the entry)
            rb_ = REARFB_ON and (kr is None or self.nav.grid[kr]) and self._rear_open(inf["rear"][0], inf["rear"][1], self._reach_fields(b["x"], b["z"])) is None
            rs_ = self._raised(inf)   # s8t449 TOWERGUN (rules at TOWERGUN_ON)
            vok_ = not inf.get("veh") or rb_ or rs_
            in_ = False
            if GUNSPOT_ON and not vok_ and bn is not None:   # s8t441 GUNSPOT (rule at GUNSPOT_ON): a vehicle gun no open ground comes near, but a man's place in the building does
                try: in_ = self._inside_gun(inf, b)
                except Exception: self.ctx.inc("gunspot_exc")
                vok_ = in_
            if bn is not None and getattr(self, "bwalk", None) is not None and vok_ and (kr is None or self.nav.grid[kr] or in_ or rs_ or self.fails(i, w["gi"]) >= 1):
                try: g3 = bn(*inf["entry"])
                except Exception: g3 = None
                if g3:
                    w["b3"] = tuple(g3); w["phase"] = "3d"; w["rb3"] = rb_; self.ctx.inc("gunuse_3d")   # rb3: final review s8t340 (see the FAIL branch)
                    self.ctx.log(f"GUNUSE bot{i} gun {w['gi']}: inside a structure - walking through the building map to ({g3[0]:.1f},{g3[1]:.1f},{g3[2]:.1f})")
        if w["phase"] == "3d":
            if ERAD_ON and not inf.get("rad") and (inf.get("erad") or 0.0) > 1.6 + ENTRY_PAD_M:   # s8t332: within the gun's own entry radius on the building-map leg - E (Iwo Type 92: the mound top)
                ex_, ey_, ez_ = inf["entry"]
                if math.dist((ex_, ey_, ez_), (b["x"], b["y"], b["z"])) < self.reach(inf) and now - w["tu"] > 1.1:
                    w["tu"] = now; w["use_d"] = round(math.dist((ex_, ey_, ez_), (b["x"], b["y"], b["z"])), 2); self.ctx.send(f"use {i}"); self.ctx.inc("gunuse_use"); self.ctx.inc("gunuse_use_3d")
            r3 = self.bwalk(i, b, pl, now, w["b3"])
            if r3 == "FAIL" and (pl.get("bw") or {}).get("noway"): r3 = "STALL"; w["st3s"] = 4.0; w["no_in"] = pl["bw"]["noway"] == "goal"; self.ctx.inc("gunuse_3d_noway")   # s8t509 OTHERWAY: no route; the gun is not marked
            if r3 not in ("DONE", "FAIL") and (pl.get("bw") or {}).get("phase", "2d") == "2d":   # v59z206: bwalk's street leg standing still (no route to the door either - gun 17's node is a door outside; a man spawned inside a bunker for a gun outside) gives up after STALL3D_S, not after 140 s; inside, nav3d rules
                w.pop("ps3", None)   # s8t342: the inside stall clock starts again when the walk comes back in
                p3 = w.get("p3")
                if p3 is None or math.hypot(b["x"] - p3[0], b["z"] - p3[1]) > STALL3D_M or abs(b["y"] - p3[2]) > 1.5 or getattr(self.ctx, "frozen", False): w["p3"] = (b["x"], b["z"], b["y"], now)   # s8t338: + frozen world
                elif now - p3[3] > STALL3D_S: r3 = "STALL"; self.ctx.inc("gunuse_3d_stall")
            elif r3 not in ("DONE", "FAIL") and GWSTILL_ON:   # s8t342 GWSTILL (rule at GWSTILL_S): inside the building map too (bot32: a nav3d session that stood 195 s)
                w.pop("p3", None); ps_ = w.get("ps3")
                if ps_ is None or w.get("gap_") or self._n3dwait(i) or math.hypot(b["x"] - ps_[0], b["z"] - ps_[1]) > GWSTILL_M or abs(b["y"] - ps_[2]) > 1.5 or getattr(self.ctx, "frozen", False): w["ps3"] = (b["x"], b["z"], b["y"], now)
                elif now - ps_[3] > GWSTILL_S: r3 = "STALL"; w["st3s"] = GWSTILL_S; self.ctx.inc("gunuse_3d_still")
            if r3 == "DONE": w["phase"] = "final"; w["tf"] = now; self.ctx.inc("gunuse_3d_done")
            elif r3 in ("FAIL", "STALL") and near_gun(w, inf, b, self.reach(inf)):
                w["phase"] = "final"; w["tf"] = now; w["rear_ok"] = True; w["pl"] = dict(state="GUNWALK", target=None); self.ctx.inc("gunuse_near3")
                if self.ctx.rn("gunuse_near3") <= 30: self.ctx.log(f"GUNNEAR bot{i} gun {w['gi']}: the building walk ends at the gun ({math.hypot(inf['entry'][0] - b['x'], inf['entry'][2] - b['z']):.1f} m from its entry) - in from here")
                if getattr(self, "leave3d", None) is not None:
                    try: self.leave3d(i, now, "gunnear3")
                    except Exception: pass
                self.stop(i); return True
            elif r3 in ("FAIL", "STALL"):
                if w.get("rb3") and not w.get("via_no2d") and not w.get("rfb3"):
                    # final review s8t340 (REARFB): a walk sent through the building map because no reachable open cell lies within 7 m of the rear point
                    # (Broodseinde's British guns once their building map exists - the map build never got that far yet - have terrain nodes at their
                    # entries) gave up there with 'no route', whose only ledger rung is gun_off; the open-ground fallback was never tried -> back to the
                    # 2D phase for REARFB (no building map again for this walk: rfb3), the time spent added to its walk time; the gun is not marked
                    w["rfb3"] = True; w["phase"] = "2d"; w["k"] = None; w["b3"] = None; w["wt"] = w.get("wt", WALK_TIMEOUT_S) + (now - w["t0"])
                    w["pl"] = dict(state="GUNWALK", target=None); w.pop("p3", None); w.pop("ps", None); w.pop("ps3", None); w.pop("noroute_t0", None); self.ctx.inc("gunuse_rearfb_3dback")
                    if getattr(self, "leave3d", None) is not None:   # s8t342 review: the building-map session ends with the 3D leg
                        try: self.leave3d(i, now, "gunrfb")
                        except Exception: pass
                    if self.ctx.rn("gunuse_rearfb_3dback") <= 30: self.ctx.log(f"GUNUSE bot{i} gun {w['gi']}: {'no route' if r3 == 'FAIL' else 'stood still'} on the building map and the walking map is shut round its rear point - the open ground next")
                    self.stop(i); return True
                # v59z206: only a real building-map FAIL of a walk that went 3D for the gun's own reasons marks the gun (fail -> GUN_FAIL_N -> missing for
                # BOTH teams); a stall, or a walk sent here because ITS start had no 2D route (sim 04:01: Allied men on the beach behind the shut wire
                # walked for the Axis beach MG gun 1; a man spawned inside the west bunker for gun 0 outside), only frees the bot
                if r3 == "FAIL" and not w.get("via_no2d"):
                    self.ctx.inc("gunuse_3d_fail"); self._fail(i, w["gi"], now)   # s8t332: per team (ERAD_ON)
                if w.get("via_no2d") or w.get("no_in"): self._team_block(i, w["gi"], now)   # s8t509: + no way into its trench is known
                self.abandon(i, "no route through the building map" if r3 == "FAIL" else f"stood {w.get('st3s', STALL3D_S):.0f} s on the building-map walk{' (no way in known)' if w.get('no_in') else ''} at ({b['x']:.0f},{b['z']:.0f})", now); return False
            else: return True
        if w["phase"] == "2d" and GWSTILL_ON:   # s8t342 GWSTILL (rule at GWSTILL_S)
            ps_ = w.get("ps")
            if ps_ is None or w.get("gap_") or math.hypot(b["x"] - ps_[0], b["z"] - ps_[1]) > GWSTILL_M or abs(b["y"] - ps_[2]) > 1.5 or getattr(self.ctx, "frozen", False): w["ps"] = (b["x"], b["z"], b["y"], now)
            elif now - ps_[3] > GWSTILL_S:
                self.ctx.inc("gunuse_2d_still"); self.abandon(i, f"stood still {GWSTILL_S:.0f} s on the walk ({b['x']:.1f},{b['z']:.1f})", now); return False
        if w["phase"] == "2d":
            if w["k"] is None:
                fn_ = self._reach_fields(b["x"], b["z"]) if REARFB_ON else None
                # review s8t340: a reachable cell only (a pocket is no way in) - except for a map gun with a building node at its entry: its walk keeps the
                # open cell, and 'no route' sends it on through the building map (v59z206: the Omaha bunker MGs' open rear cells no 2D route reaches)
                if REARFB_ON: w["k"] = self._rear_open(inf["rear"][0], inf["rear"][1], fn_)
                if w["k"] is None and (not REARFB_ON or (not inf.get("veh") and not w.get("rfb3") and self._bnode_at(inf) is not None)):   # rfb3: the building map failed this walk
                    for r in range(0, 8):
                        w["k"] = self.nav.open_k(inf["rear"][0], inf["rear"][1], r)
                        if w["k"] is not None: break
                if w["k"] is None and REARFB_ON:   # s8t340 (REARFB): the open ground nearest the entry, then straight in
                    ex_, ez_ = inf["entry"][0], inf["entry"][2]
                    rm_ = REARFB_FAR_M if "entry_target" in (w.get("fa") or ()) else REARFB_M
                    k_, dk_ = self._open_near(ex_, ez_, rm_, b["x"], b["z"], fn_)
                    db_ = math.hypot(ex_ - b["x"], ez_ - b["z"])
                    # review s8t340: a walker off the open map (no field reaches his cell - Zonnebeke_Spawn5 (588,782): no open cell within 8 m) can walk no map
                    # leg at all -> straight in when the entry is within the search reach (or nearer than the open ground)
                    off_ = fn_ is None and self.nav.open_k(b["x"], b["z"], 3) is None
                    if (k_ is not None and db_ <= dk_) or (k_ is None and db_ <= rm_) or (off_ and db_ <= max(rm_, dk_ or 0.0)):
                        # review s8t340: he already stands nearer the entry than the reachable open ground (a man spawned in the shut region -
                        # Broodseinde's Zonnebeke_Spawn5) or off the open map -> straight in from where he is (k -1: no map leg)
                        w["k"] = -1; w["ax"], w["az"] = b["x"], b["z"]; w["rear_ok"] = True; w["fb_d"] = db_; w["phase"] = "final"; w["tf"] = now
                        self.ctx.inc("gunuse_rearfb_here")
                        if self.ctx.rn("gunuse_rearfb_here") <= 30:
                            self.ctx.log(f"GUNUSE bot{i} gun {w['gi']}: the walking map is shut round its rear point - he stands {db_:.0f} m from the entry ({'off the open map' if off_ else 'nearer than the open ground'}; open ground {'%.0f m' % dk_ if k_ is not None else 'none within %d m' % rm_}) - straight in")
                    elif k_ is not None:
                        w["k"] = k_; w["rear_ok"] = True; w["fb_d"] = dk_; self.ctx.inc("gunuse_rearfb")
                        # final review s8t340: the walk time was set at the pick from the straight line to the rear point - the leg round the shut ground
                        # to this cell (44-75 m off at Broodseinde) gets its own (1.4 x the straight line, the pick's 3 m/s + 15 s, 'more_time' x2)
                        dl_ = 1.4 * math.hypot(self.nav.x0 + k_ % self.nav.w + 0.5 - b["x"], self.nav.z0 + k_ // self.nav.w + 0.5 - b["z"])
                        w["wt"] = max(w.get("wt", WALK_TIMEOUT_S), (now - w["t0"]) + max(WALK_TIMEOUT_S, dl_ / 3.0 + 15.0) * (2.0 if "more_time" in (w.get("fa") or ()) else 1.0))
                        if self.ctx.rn("gunuse_rearfb") <= 30:
                            self.ctx.log(f"GUNUSE bot{i} gun {w['gi']}: the walking map is shut round its rear point - to the open ground {dk_:.0f} m from the entry, then straight in")
                    else:
                        tm_ = self.hits.team.get(i) if self.hits is not None else None
                        if tm_ in (1, 2): self.__dict__.setdefault("tblock", {})[(tm_, w["gi"])] = now + REARFB_BLOCK_S
                        self.ctx.inc("gunuse_rearfb_none")
                        self.abandon(i, f"no open cell within {rm_} m of the gun - no walker of this team for {REARFB_BLOCK_S:.0f} s", now); return False
                if w["k"] is None: self.abandon(i, "no open cell near the rear point", now); return False
                if w["k"] >= 0: w["ax"] = self.nav.x0 + w["k"] % self.nav.w + 0.5; w["az"] = self.nav.z0 + w["k"] // self.nav.w + 0.5
            if math.hypot(w["ax"] - b["x"], w["az"] - b["z"]) < 2.5 or math.hypot(inf["rear"][0] - b["x"], inf["rear"][1] - b["z"]) < 1.0:
                w["phase"] = "final"; w["tf"] = now
            elif gun_side(w, inf, b, now):   # s8t490 (rule at gun_side)
                w["phase"] = "final"; w["tf"] = now; self.ctx.inc("gunuse_side")
                if self.ctx.rn("gunuse_side") <= 20: self.ctx.log(f"GUNSIDE bot{i} gun {w['gi']}: at the gun already ({math.hypot(inf['entry'][0] - b['x'], inf['entry'][2] - b['z']):.1f} m from its entry) - in from here")
            elif now - w["t0"] > w.get("wt", WALK_TIMEOUT_S): self.abandon(i, "walk timeout", now); return False
            else:
                rx_ = getattr(self, "roomx", None)   # s8t494 ROOMEXIT (bf42brain.room_exit): out of a closed-off room by its door first
                if rx_ is not None and rx_(i, b, now): w.pop("noroute_t0", None); return True
                pr_ = self.nav.path_to(w, b["x"], b["z"], w["k"], now) if hasattr(self.nav, "path_to") else None   # v53h: coarse-field path instead of a 1 m point field
                if pr_ == "wait": self.stop(i); return True
                if pr_ is not None: wp = pr_[0]; pl["wp2d_pts"] = pr_[1]; self.ctx.inc("gunuse_path")
                else:
                    pl.pop("wp2d_pts", None); f = self.nav.point_field(w["k"])
                    if GUNFIN_ON and f is not None and not inf.get("veh") and self._cut_off(f, b) and self._bnode_at(inf) is not None: f = None; self.ctx.inc("gunuse_cutoff")   # s8t494 GUNFIN
                    elif rx_ is not None and f is not None and self._cut_off(f, b) and rx_(i, b, now, True): w.pop("pk", None); w.pop("pp", None); w.pop("noroute_t0", None); return True   # the gun stands outside, he is in the room
                    wp = self.nav.waypoint_f(f, None, b["x"], b["z"]) if f is not None else None
                if wp is None:
                    # v59z206 NO 2D ROUTE -> THE BUILDING MAP (USER 2026-11-29 03:31 Omaha: 'Axis bots suddenly didn't man the bunker MG's overlooking the
                    # beach?'. FACTS [V replays + brain logs, scratchpad rep_mgman.py / test_gunreach.py]: the bunkers' second MG42s, gun 4 (944,1131)
                    # and gun 3 (1060,1128), were never manned in any Omaha round - 26 'walk timeout's at gun 4 in the kept logs, the walker standing
                    # 40 s at its spawn ('STILL bot13 20 s ... gunwalk True'); their rear cells are OPEN on the walking map, so the walk went 2D, but
                    # no 2D route reaches them from anywhere (path_to None, point-field waypoint None [V offline]) while the building map joins
                    # them to the rooms of guns 5 / 2 (33 nodes), which bots reach through the bunker door; a 2D 'walk timeout' never counted as a
                    # failure, so no walker ever tried the building map. Also gun 15 (936,32,1136) and gun 17 (1129,30,1125)): no 2D route for
                    # NOROUTE_S -> this walk goes on through the building map to the entry node; no building node either -> it gives up at once (was:
                    # 40 s standing still). Per WALK, nothing is marked on the gun: whether a 2D route exists depends on the start (the sim showed
                    # Allied men on the beach behind the shut wire and men spawned inside a bunker with no route to guns others reach) [D]
                    t_nr = w.setdefault("noroute_t0", now)
                    if now - t_nr >= NOROUTE_S:
                        self.ctx.inc("gunuse_no2d")
                        bn = getattr(self, "bnode", None); g3 = None
                        if bn is not None and getattr(self, "bwalk", None) is not None and not inf.get("veh") and not w.get("rfb3"):   # s8t340: not again after rfb3
                            try: g3 = bn(*inf["entry"])
                            except Exception: g3 = None
                        if g3:
                            w["b3"] = tuple(g3); w["phase"] = "3d"; w["via_no2d"] = True; w["pl"] = dict(state="GUNWALK", target=None); self.ctx.inc("gunuse_3d"); self.ctx.inc("gunuse_no2d_3d")
                            self.ctx.log(f"GUNUSE bot{i} gun {w['gi']}: no route on the walking map - walking through the building map to ({g3[0]:.1f},{g3[1]:.1f},{g3[2]:.1f})")
                            self.stop(i); return True
                        self._team_block(i, w["gi"], now); self.abandon(i, "no route on the walking map", now); return False
                    self.stop(i); return True
                w.pop("noroute_t0", None)
                # s8t506 WALKARR. FACT [V audit]: the mover calls 1.0 m 'there' and (ARRHOLD) stands the man still at a point he comes back to; the walk drops a point only within 0.8 m: 19 gun walks of 10 rounds ended 'stood still 30 s'
                # 0.79-1.04 m from such a point, 478 man-seconds. RULE [D] (switch walkarr; also vehicles.steal_step): on such a walk a point is reached at 0.3 m - it is dropped before that
                if WALKARR_ON: pl["arrive_m"] = 0.3
                else: pl.pop("arrive_m", None)
                pl["target"] = (wp[0], wp[1]); self.mover.step(i, b, pl, now); return True
        ex, ey, ez = inf["entry"]
        d = math.hypot(ex - b["x"], ez - b["z"]); d3 = math.dist((ex, ey, ez), (b["x"], b["y"], b["z"]))
        fa_ = w.get("fa") or (); ft_ = FINAL_TIMEOUT_S * (2.0 if "more_time" in fa_ else 1.0) + (w.get("fb_d") or 0.0) / REARFB_SPD   # s8t339 (failaudit 'more_time'); s8t340 (REARFB): + the straight walk from the open ground
        if now - w["tf"] > ft_:
            if self.noentry.get(i, 0) >= 3 and d3 < 1.2: self._miss(w["gi"], now); self.ctx.inc("gunuse_missing")
            if self._fail(i, w["gi"], now, both=d3 > self.reach(inf)):   # (stopped outside the entry reach = the ground; inside it the game refused = this team only)   # v59z80: gun 8 was walked to ten times in s8t150 and never entered; s8t332: per team; s8t361: both teams (FAILBOTH_ON)
                self.ctx.log(f"GUNUSE gun {w['gi']}: entry not reached {GUN_FAIL_N} times ({d3:.2f} m short) - left alone for {GUN_UNREACH_S:.0f} s" + (f" by team {self.hits.team.get(i)}" if ERAD_ON else ""))
            self.abandon(i, f"final approach timeout ({d3:.2f} m from the entry)", now); return False
        rch_ = self.reach(inf) + (ENTRY_EXTRA_M if "entry_target" in fa_ else 0.0)   # s8t339 (failaudit 'entry_target': E from reach + 0.5 m)
        close = d < max(1.2, 0.7 * inf["rad"]) if inf.get("rad") else d3 < rch_   # s8t50: a gun vehicle - E inside its entry radius (crew.board_step rule); s8t332: a map gun - its template's radius
        # s8t339 (limits GUN EXPLORE): in the last half of the final approach E is also pressed from up to EXPLORE_M beyond the reach - an entry from there
        # teaches the template's real entry reach (brainlib/limits.py)
        expl_ = (not close and self.limits is not None and not inf.get("rad") and now - w["tf"] > 0.5 * ft_ and d3 < rch_ + ENTRY_EXPLORE_M)
        if GUNSPOT_ON and not close and not expl_ and inf.get("rad"):   # s8t441 GUNSPOT: he can get no nearer - E from here (the game takes it from metres away)
            fs_ = w.get("fs")
            if fs_ is None or math.hypot(b["x"] - fs_[0], b["z"] - fs_[1]) > 0.3: w["fs"] = (b["x"], b["z"], now)
            elif now - fs_[2] > GUNSPOT_STILL_S and d3 < GUNSPOT_E_M: expl_ = True; self.ctx.inc("gunspot_e")
        if (close or expl_) and now - w["tu"] > (1.1 if close else 2.0):
            w["tu"] = now; w["use_d"] = round(d3, 2); self.ctx.send(f"use {i}"); self.ctx.inc("gunuse_use")
            if expl_: self.ctx.inc("gunuse_use_explore")
        if GUNNOENTRY_ON and close and d < GUNHOLD_M:   # s8t476 GUNNOENTRY: at the entry - stand and press E, no stepping round it
            self.stop(i); self.ctx.inc("gunuse_close_hold"); return True
        tgt = (ex, ez)
        if not w["rear_ok"] and b.get("terr") is not None and (b["y"] - 1.0) - b["terr"] > 3.0 and abs((b["y"] - 1.0) - ey) < 1.2:
            w["rear_ok"] = True; self.ctx.inc("gunuse_raised_level")   # v59z173: up on a raised gun's platform (a ladder climbed) - its rear point is at the ladder below
        if not w["rear_ok"] and not inf.get("rad"):   # s8t50: a gun vehicle's entry radius is metres wide - straight in
            if math.hypot(inf["rear"][0] - b["x"], inf["rear"][1] - b["z"]) < 0.5: w["rear_ok"] = True
            else: tgt = tuple(inf["rear"])
        pl["arrive_m"] = 0.2; pl["target"] = tgt; self.mover.step(i, b, pl, now); return True
    def objaa(self, team, inf):
        """s8t372 OBJAA (USER Battle of Britain test 2026-12-08: 'Bots engineers that spawn on the radar stations should man nearby AA guns/the one in
        the radar station/do something rather than just sit there waiting for a repair'. FACTS [V bf42brain.log]: gun use needs known enemies in a gun's
        arc - the bombers came in waves, so between them nobody walked to the AA; [V replay 8h4sbcea4g]: the human Allies sat 33 min in the radar towers'
        guns (2688 Radar_AA_Allies_GunBarrel shots) and 11 min in AA_Allies). RULE [D]: in an objective round an AA gun (kind 'aa') within OBJAA_M of a
        target its team defends counts as a gun with a field of fire (ATTACK_GUN_MIN) for the pick, and its gunner stays (gunner watch) -> True"""
        if inf.get("kind") != "aa": return False
        om_ = getattr(self.ctx, "objmode", None)
        if om_ is None or team not in (1, 2): return False
        gx, gz = inf["pos"][0], inf["pos"][2]
        try: return any(math.hypot(o[1] - gx, o[2] - gz) <= OBJAA_M for o in om_.own_targets(team))
        except Exception: self.ctx.inc("gunuse_objaa_exc"); return False
    def _veh_entry_fix(self, i, w, d):
        """s8t372 VEFIX (USER Battle of Britain test 2026-12-08: 'Bots engineers that spawn on the radar stations should man nearby AA guns/the one in
        the radar station'. FACTS [V bf42brain.log 20:18-20:21]: 12 walks to the radar towers' own AA seats (vehicle guns 29-32) ended 'final approach
        timeout (1.35-1.48 m from the entry)' - the men stood at the tower wall (STUCKPOS bot57, pathmap blocked ahead 00111); the DLL's refusal (use 14
        noentry) listed the Clacton tower's real entry at (509.15,104.10,1374.63) r 3.2 - 4.6 m NORTH of the root (509,1370), while the brain put it
        4.4 m SOUTH: the tower's V-row forward vector is the reverse of the object's real one, so the entry offset [0.01, 0.898, -4.397] was turned the
        wrong way). RULE [D]: a 'noentry' reply to a walker of a vehicle gun lists the entries near him; one with this gun's entry radius (+-0.05 m), at
        the same distance from the vehicle's root as the data entry (+-1.5 m) and more than 2 m from the brain's entry is that vehicle's real entry ->
        kept for the vehicle (sync_vehicle_guns uses it), the walk restarts at once without a failure. Switch vefix (0 = as before). -> True when fixed"""
        inf = w["inf"]; gi = w["gi"]; sp = self.gunner.map[gi] if 0 <= gi < len(self.gunner.map) else None
        if sp is None or not sp.get("veh"): return False
        px, py, pz = sp["pos"]; ex, ey, ez = inf["entry"]; ne_ = math.hypot(ex - px, ez - pz); best = None
        tm_ = self.hits.team.get(i) if self.hits is not None else None
        E_ = [(float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4)), int(m.group(5)), int(m.group(6)))
              for m in re.finditer(r"E\{d [\d.]+ p (-?[\d.]+),(-?[\d.]+),(-?[\d.]+) dy -?[\d.]+ r ([\d.]+) occ (\d+) team (\d+)", d)]
        if any(math.hypot(q[0] - ex, q[2] - ez) <= 2.0 for q in E_): return False   # review s8t372: the data entry is real (refused for another reason)
        for qx, qy, qz, qr, qo, qt in E_:
            if qo or qt not in (0, tm_): continue   # review s8t372: a taken seat / the other team's entry is not this gun's fix
            if abs(qr - inf["rad"]) > 0.05 or abs(math.hypot(qx - px, qz - pz) - ne_) > 1.5: continue
            dq_ = math.hypot(qx - px, qz - pz)
            if best is None or dq_ < best[0]: best = (dq_, qx, qy, qz)
        if best is None: return False
        _, qx, qy, qz = best
        self.__dict__.setdefault("efix", {})[(sp.get("vname"), round(px), round(pz))] = (qx, qy, qz, px, pz)   # review s8t372: by name + place (a respawn gets a new root)
        n_ = math.hypot(qx - px, qz - pz) or 1.0; rear_ = [qx + (qx - px) / n_ * 1.5, qz + (qz - pz) / n_ * 1.5]
        for e_ in (sp.get("byTeam") or {}).values(): e_["entry"] = [qx, qy, qz]; e_["rear"] = list(rear_)
        self.ctx.inc("gunuse_vefix")
        self.ctx.log(f"GUNUSE gun {gi} ({sp.get('vname')}): the game's entry is at ({qx:.1f},{qy:.1f},{qz:.1f}), {math.hypot(qx - ex, qz - ez):.1f} m from the data entry "
                     f"({ex:.1f},{ez:.1f}) - entry corrected, bot{i} walks again")
        w0_ = self.walk.pop(i, None); self.sup_by.pop(i, None); self.stop(i)   # no cool-down, no failure: the next pick walks to the real entry
        if w0_ and w0_.get("phase") == "3d" and getattr(self, "leave3d", None) is not None:
            try: self.leave3d(i, __import__("time").time(), "gunwalk")
            except Exception: pass
        return True
    def on_use_reply(self, d):
        p = d.split()
        try: i = int(p[1])
        except (IndexError, ValueError): return
        if i in self.walk and "noentry" in d: self.noentry[i] = self.noentry.get(i, 0) + 1
        if i in self.walk and ("wrongteam" in d or "busy" in d) : self.ctx.log(f"GUNUSE bot{i} use reply: {d.strip()}")
        w = self.walk.get(i)
        if VEFIX_ON and w is not None and w["inf"].get("rad") and w["inf"].get("veh") and "noentry" in d:   # s8t372 VEFIX
            try:
                if self._veh_entry_fix(i, w, d): return
            except Exception as e_:
                self.ctx.inc("gunuse_vefix_exc")
                if self.ctx.rn("gunuse_vefix_exc") <= 3: self.ctx.log(f"GUNUSE vehicle entry fix failed {e_!r}")
        if GUNNOENTRY_ON and w is not None and w["inf"].get("rad") and "noentry" in d:   # s8t476 GUNNOENTRY: a vehicle gun that keeps refusing (taken / destroyed / not respawned)
            w["ne_v"] = w.get("ne_v", 0) + 1
            if w["ne_v"] > ENTRY_NOENTRY_N:
                now_ = __import__("time").time(); ms_ = self._miss(w["gi"], now_); self.ctx.inc("gunuse_vnoentry_missing")
                self.abandon(i, f"{w['ne_v']} x noentry at vehicle gun {w['gi']} (taken / destroyed / not respawned) - left for {ms_:.0f} s", now_); return
        if ERAD_ON and w is not None and not w["inf"].get("rad") and ("noentry" in d or "wrongteam" in d):   # s8t332: the game refuses this team's E within the gun's reach
            b = self.ctx.bots.get(i) or {}; ent_ = w["inf"].get("entry")
            try: d3_ = math.dist(tuple(ent_), (b["x"], b["y"], b["z"]))
            except Exception: d3_ = 1e9
            if ("noentry" in d and self.limits is not None and w["inf"].get("gk") and not w.get("ne_far") and d3_ < 1e8
                    and not getattr(self.ctx, "frozen", False)):   # second review s8t339: a refusal past the DATA reach (inside a learned, larger one) is a
                r0_ = max(1.6, (w["inf"].get("erad") or 0.0) - ENTRY_PAD_M) if ERAD_ON else 1.6   # refusal sample (once per walk) - an outlier reach comes back down
                if d3_ > r0_ + 0.1:
                    w["ne_far"] = True; self.ctx.inc("gunuse_noentry_far")
                    try: self.limits.gun_entry(w["inf"]["gk"], d3_, False)
                    except Exception: pass
            if d3_ < self.reach(w["inf"]):
                w["ne_in"] = w.get("ne_in", 0) + 1
                if "wrongteam" in d or w["ne_in"] >= ENTRY_NOENTRY_N:
                    tm_ = self.hits.team.get(i) if self.hits is not None else None
                    # review s8t332: 'noentry' within reach also means destroyed / not respawned / occupied (the DLL filters those) - the 600 s team block only
                    # when the refusal is about the team ('wrongteam', no entry of this team in byTeam, or a teamLock naming the other team); else the old 60 s 'missing'
                    sp_ = self.gunner.map[w["gi"]] if 0 <= w["gi"] < len(self.gunner.map) else {}; by_ = sp_.get("byTeam") or {}; lk_ = sp_.get("teamLock")
                    if "wrongteam" not in d and str(tm_) in by_ and lk_ in (None, 0, "0", tm_, str(tm_)):
                        now_ = __import__("time").time(); ms_ = self._miss(w["gi"], now_); self.ctx.inc("gunuse_noentry_missing")
                        self.abandon(i, f"{w['ne_in']} x noentry {d3_:.2f} m from the entry of gun {w['gi']} (destroyed / not respawned / taken) - left for {ms_:.0f} s", now_)
                        return
                    if tm_ in (1, 2): self.__dict__.setdefault("tblock", {})[(tm_, w["gi"])] = __import__("time").time() + GUN_UNREACH_S
                    self.ctx.inc("gunuse_team_refused")
                    self.abandon(i, f"the game refuses team {tm_} at gun {w['gi']} ({w['ne_in']} x {'wrongteam' if 'wrongteam' in d else 'noentry'} {d3_:.2f} m from the entry) - no walker of this team for {GUN_UNREACH_S:.0f} s", __import__("time").time())
