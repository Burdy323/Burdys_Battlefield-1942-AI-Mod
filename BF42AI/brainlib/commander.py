"""v59z38 TEAM COMMANDER + SQUADS - phase 1 (USER 2026-11-07: 'a strategic layer ... each side has a commander that is analyzing the map, the
game situation, the soldiers, and making higher level decisions for the team ... where bots should spawn ... group bots into 5-8 man squads').
USER choices 2026-11-07: loose squads (same task + route, stay near the leader, regroup before assaults); commander sets tasks / spawns, bots keep
their own self-defence (fights, cover, healing unchanged); phased roll-out (phase 1 = squads, objectives, spawns; phase 2 = reinforcement /
plane / artillery / armour requests); the human's team announces its orders in game chat.
FACTS used [V code]: control point ownership cps.owned_by (None = unknown); team enemy memory perc.mem[team] = {enemy: (x, y, z, t, src)}
(MEM_S 12 s, perception.py); known enemy vehicles veh.known_for(team, now) + crew.own_team(v); walking distance nav.dist(cp, x, z) (m, None =
unreachable); rows ctx.bots kind 2 = soldier, kind 1 = vehicle driver (REFERENCE 'Seated detection'); health.dead(i); ab.controlled(i).
Every number below is [D]."""
import math, time
from . import switches as _sw   # s8t361 BEACHHEAD switch
from .core import occupied   # s8t347 (DLL v105s pcrew)
from . import cmdfront as _CF   # s8t490 CMDFRONT
KZATTACK_ON = _CF._sw490.flag("kzattack", True)   # s8t490 (rule at _plan)
from .core import wrap   # v59z45
from .cmdsupport import CommanderSupport, HELP_S, RAIDHELP_ON   # v59z42 phase 2 + player orders

CMD_S = 5.0                      # re-plan period per team
SQUAD_MIN, SQUAD_MAX, SQUAD_TGT = 5, 8, 6.5
SQUAD_DISSOLVE = 3               # a squad left with fewer members (team shrank) is merged into the others
# v59z219 SQUADS KEEP THEIR DEAD (USER 2026-12-01: 'the bots stop responding sometimes halfway through the match, and the commander remakes their squads'.
# FACTS [V brain logs + DLL bf42ai.c:2206 + replays]: a dead man's row is not in the state packet until he respawns (median 10 s, longest 96 s), so
# _roster lost him, he left his squad and the number of squads followed the number of LIVING men: FH Omaha 23:02 14 Allied squads dissolved (11 of them
# 23:10-23:21, chat 'Squad 11 ... 20'), 22:57 23, 21:25 13; 146 of 184 deaths changed the man's squad; Mimoyecques / Anzio 0 dissolved): a man is in his
# squad while his row was seen in the last ROW_KEEP_S; squads are dissolved only when fewer are wanted for DISSOLVE_S without a break, new ones made
# when more are wanted for GROW_S (at once in the first SQ_START_S); one 'Squad N' chat line / ATTACKING call per squad per SQ_CHAT_S, for a point it
# kept SQ_CHAT_SETTLE_S [D]
ROW_KEEP_S, DISSOLVE_S, GROW_S, SQ_START_S, SQ_CHAT_S, SQ_CHAT_SETTLE_S, REF_R_M = 100.0, 60.0, 10.0, 60.0, 45.0, 6.0, 150.0
CP_NEAR_M = 50.0                 # strength count radius around a control point
ENEMY_PER_SQUAD = 4.0            # known enemies near a point that justify one more squad there
VEH_ENEMY_W = 2.0                # a known enemy vehicle counts as this many soldiers
DIST_NORM_M = 400.0              # 400 m of walking = 1 point of value (v59z39: was 150 - s8t73 Japanese squads 370 m from the beach stayed home)
KEEP_BONUS = 0.6                 # hysteresis: a squad keeps its task unless another is clearly better
# v59z39 (USER s8t73 Iwo Jima: 'the defense orders seem to hamper the axis ... a majority of the bots were just sitting around the points that they
# were defending and letting the allies walk off the beach'; 'the Allies ... too busy flanking around the island'. FACTS [V s8t73 log]: Japanese
# squads got 'defend' (need 0.0, enemies 0) at rear points 150-400 m from the beach while the beach point sandBase was attacked by 1-2 squads; US
# squads switched tasks every 5-30 s (need rose with the enemies seen = the most defended point attracted them) and squads on the ships had distance
# 0 to every point): FRONT-BASED PRIORITY, need = capacity only, overflow to the top priority (concentration), minimum task time.
ATT_PRIO = (1.5, 0.9, 0.5, 0.25)  # attack value by rank of distance from the team's own holdings (own points + own spawn points), nearest first
FRONT_TOL_M = 100.0              # own points within this of the most forward own point (distance to the enemy side) are front points
FRONT_PRIO, REAR_PRIO, THREAT_PRIO = 0.6, -0.6, 0.8   # v59z41: quiet rear 0.0 -> -0.6 (s8t75 offline: 2 Japanese squads stayed at quiet rear points)   # quiet front / quiet rear / + up to this for 4+ known enemies within DEF_THREAT_M
FRONT_CAP = 0.5                  # squads a quiet front point gets (+ enemies/4 within DEF_THREAT_M)
GARRISON_ISO_M = 150.0           # v59z80 [D]
GARRISON_SEA_M = 250.0           # v59z199 [D]: against landing craft / ships only, a rear point this close to the sea gets a garrison (Omaha: commandpost ~300 m inland)
SIEGE_OWN_NEAR_M = 150.0         # v59z199 [D]: no siege of an enemy-only point with an own capturable point this close (Omaha: bunkers 112 / 115 m from the beach)
BACKCAP_VTS = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTLcvp", "VTCarrier", "VTDestroyer", "VTBattleship", "VTSubmarine")   # v59z81
GARRISON_FRONT_MIN, GARRISON_FRONT_SHARE = 2, 0.5   # v59z80 [D]: at least 2 squads and half of the squads stay for the front; the rest garrison rear points, the most isolated first
ARMOUR_PUSH_ON, ARMOUR_PUSH_M, ARMOUR_PUSH_PRIO, ARMOUR_PUSH_NEED = True, 150.0, 0.6, 2.0   # [D] v59z84 (switch tankpush): infantry to the attack point an own tank stands at
GARRISON_KEEP_FOOT, GARRISON_GUN_M = 4, 60.0   # [D] v59z83: a garrison squad keeps this many men on foot (garrison_keep); guns within this of its point are part of the point
GARRISON_FOOT_MIN, GARRISON_FOOT_M = 2, 60.0   # [D] v59z82: a garrison squad needs this many men on foot; missing men on foot count as this much extra walk
GARRISON_PRIO = 1.2              # [D] v59z59: a garrisoned quiet rear point; v59z60: 0.3 -> 1.2 (s8t130 FACT: TopBASE 'own f0' - 0.3 minus 350 m / DIST_NORM_M lost to the overflow at BUNKERS)
# v59z60 (USER s8t130: 'Make sure defenders counter attack (they seemed to sit on capture point 2 whilst the allies close in), and make sure they efficiently cover
# their flanks'. FACT [V s8t130 CMD t1 picture]: the Japanese lost BigBASE (~01:16) and TopBASE (01:18-01:20) and kept 4 of 5 squads on BUNKERS ('own f12-21/e0',
# no known enemy there) until 01:22): a point we lost in the last COUNTER_S gets +COUNTER_PRIO and 2 squads; the keep bonus holds a squad only on a point
# that still needs it (surplus defenders of a quiet point are free to go) [D]
COUNTER_S, COUNTER_PRIO, COUNTER_NEED = 240.0, 0.9, 2.0
DEF_THREAT_M = 150.0             # enemies this close to an own point count for its defence need
OVER_PEN = 0.5                   # value cut for a point whose need is already covered (overflow -> concentration on the best point)
# v59z144 (USER 2026-11-20 FH Fall Weiss pic: 'Axis bots seemed to loiter in a defensive posture on the first capped point ..., despite being on the
# offensive'). FACTS [V log 23:22:22-23:27]: after openbase_lumbermill_Cpoint fell to team 1, sq2 / sq4 / sq1 = 3 of 5 squads got 'defend' /
# 'reinforce' it (prio 1.2, need 1.0, enemies 0-2 within 50 / 150 m) while one squad attacked openbasecammo (prio 0.8); the learned doctrine
# 'evo1' had def_w 1.176 and over_pen 0.437 - the 2nd and 3rd squad on a point whose need was met cost 0.44, less than the gap to the attack.
# RULE [D]: a squad beyond the need of an OWN point (defend / reinforce) costs at least DEF_OVER_MIN, growing with each further squad (as the
# v59z69 attack spread); a threatened point raises its own need (enemies / ENEMY_PER_SQUAD), so real threats still pull squads
DEF_OVER_MIN = 0.8
# v59z145 ATTACKER POSTURE (USER 2026-11-20: 'Attacking Commanders should attack almost all out in this scenario unless there is an immediate
# threat. All polish points are capturable, the Axis are clearly attacking as they start the scenario losing tickets ... They really should only
# pull squads back if the staging point (the cap they just captured) is at immediate risk'). FACTS [V log FH Fall Weiss 23:19:19]: 'CMD t1
# BLEEDING: points 1 vs 3 (no live tickets yet)'; 23:22:27 after the first capture 'not bleeding' (2 vs 2) -> the defence rules took 3 of 5 squads.
# RULE [D]: a team that bleeds while the enemy holds MORE capturable points within ATTACKER_DECIDE_S of its first plan, every enemy point being
# capturable by it, is the ATTACKER for the round (sticky; any map / mod - read from the points and tickets). While an enemy point is still to
# take: own points get squads only under immediate threat (known enemies within CP_NEAR_M: need = their number / ENEMY_PER_SQUAD, at least 1),
# no garrisons, no quiet front defence, a defend task is not kept by MIN_TASK_S once the threat is gone
ATTACKER_DECIDE_S = 60.0
# s8t490 LASTSTAGE (switch laststage; soak round 2, FH Goodwood 12-21 02:49-03:03, Allies 27 : 380 dead, 0 : 768 tickets. FACTS [V log]: they took escoville 02:51:01 = their only point and only spawn but the HQ; the
# 'objective captured' plan of the same second sent all 5 squads to three other points; 1-3 Allies stood within 60 m of it 02:52-02:54, 'reinforce' came 02:53:52 with 4 known enemies within 50 m and 10-16 within 150 m,
# lost 02:55:17; from then on 240 of the 380 died within 45 m of (195,825), the way out of the HQ). RULE [D]: while an all-out attacker (not one landing from the sea) with LAST_SQUADS squads or more owns exactly ONE point
# the enemy can take, and took it itself, one squad holds it (the garrison rules: men on foot stay) and the enemies known within DEF_THREAT_M are its threat (up to LAST_NEED squads); all others attack
LASTSTAGE_ON, LAST_SQUADS, LAST_NEED = _CF._sw490.flag("laststage", True), 4, 3.0
# s8t497 TRUEFOES / LASTNEED (USER 'Trace BroAxis'; FH Alpenfestung, the Allies hold the Lumbermill as their only point and bleed 17 tickets/min until they hold broaxis, 284 m further on, too). FACTS [V soak rounds 12-21
# 22:16 / 23:06, the USER's round 16:03 with its exact replay]: 61 % of the Allied squad time after the capture went to 'defend / reinforce Lumbermill' (4 of 5 squads), practically nobody came within 100 m of broaxis. (1) The
# counts were too high: a tank was 2 (vehicle) + 1 for each man in it, planes overhead 2 each (16:12:16: 1 man + 4 vehicles = 'enemies 0/15'); (2) LASTSTAGE asked for enemies / 4 squads whoever stood there already (23:13:41:
# 'enemies 0/15 ... friends 15' = 4 squads told to defend); (3) even with 'need 1.0' three squads stayed (16:06:57): the penalty for a squad too many (PRESS_DEF_PEN) never applied to an attacker. In the USER's round four
# squads went on to broaxis at 16:08-16:10: 5-12 Allies round it from then on, NO enemy came within 150 m of the mill any more, broaxis fell at 16:19:39. RULE [D]:
#   truefoes: each enemy counts once - a crewed vehicle VEH_ENEMY_W or its known crew if that is more, its men not again; a plane holds nothing and counts nothing;
#   lastneed: the only point calls for more than its garrison when the enemies known round it (DEF_THREAT_M) outnumber the men who stand there (everybody on foot within DEF_THREAT_M, also those on their way), by
#   ENEMY_PER_SQUAD a squad, or 2 squads when more enemies than own men are at the flag; the call stands LAST_KEEP_S; every squad beyond that number goes on to the attack
# s8t497 FLANKKEEP. FACTS [V the same rounds + the one of 23:36, 'CMD t2 sqN' lines]: the squad CMDFRONT sends round the mill to broaxis (1123 m, 4-5 min on foot) kept that order 35, 36, 41, 75, 98 and 171 s: a raid ends with
# RAID_DROP_N known enemies at its point (broaxis is the enemy's forward spawn: always), and the next raid went to the squad NEAREST to it, not to the one on its way (23:39:48: sq2 called back after 171 s, sq5 sent instead,
# called back 41 s later). No flank was ever finished, one or two of five squads were always between the points. RULE [D]: the squad on its way round keeps the order for the time the way takes (FLANK_WAY_F x the shortest
# way at FLANK_MPS + FLANK_GO_S, FLANK_MAX_S at most), whatever is known at the point, unless that attack stalled; a raid goes to the squad that is already on its way there first
# OFF since the first server rounds with it [V ROSTER, Alpenfestung 23:47 and 00:06]: the orders held 6 min, but no Ally came nearer than 243 / 279 m to broaxis (they die between the base and the mill), and one of five
# squads was missing at the mill all that time, which did not fall in either round. A longer order alone does not make a flank: the way itself has to be survivable first
FLANKKEEP_ON, FLANK_WAY_F, FLANK_MPS, FLANK_GO_S, FLANK_MAX_S = _CF._sw490.flag("flankkeep", False), 1.4, 3.5, 60.0, 360.0
TRUEFOES_ON, LASTNEED_ON, LAST_KEEP_S = _CF._sw490.flag("truefoes", True), _CF._sw490.flag("lastneed", True), 30.0
# v59z197 (USER Anzio 2026-11-28, playing the Axis: 'Look at the player log to see how I pretty much single handedly won the game for the Italians
# with my long flank'). FACTS [V bf42brain.log 11:18-11:25, replay_20261128-111801; session scratchpad rep_human.py / rep_near.py / atkpost.py]:
# the player spawned at OpenSpawnPoint_radiobunker (Axis since 11:19:42), drove its Kubelwagen 500 m down the east bank of the harbour channel in
# 37 s and took ALLIES_BASE_harbur 11:21:12-17 alone; at 4 points vs 2 the Allies bled 50-71 tickets/min and lost 0-299 in 4 more minutes.
# (1) 'CMD t2 ATTACKER posture for the round: bleeding with 2 points vs 3' 11:19:23, 50 s in: the Axis had taken the neutral o_bunker 11:18:59.
# Anzio starts level (first picture 2 own / 2 enemy / 2 neutral in all 7 Anzio rounds of the logs); the posture fired in 5 of them, each time for
# the team that lost the race to o_bunker, and that team lost all 5 rounds. Here it sent the harbour garrison (sq4, 6 bots on foot) to o_bunker
# 11:19:28; the Allied picture showed harbur 'own f0/e0' from then to the capture, no Allied soldier within 100 m of it from replay t 130 s on.
# RULE [D]: the posture needs a team that STARTED outnumbered in points (its first picture: own < enemy, as FH Fall Weiss 1 vs 3 and Mimoyecques
# 0 vs 5); a lead the enemy got by a capture leaves the defence rules on.
# (2) the Axis picture showed harbur 'enemy f0/e0' 11:20:28 and 11:20:58, and 11:19:43 'CMD t1 FLANK ALLIES_BASE_harbur ... prio 2.24, 1 squad', but
# no squad took it: 3 of 5 squads stayed on the stalled o_bunker attack (need 1 + 16 known / 4, armour push 2), the flank's ~500 m walk costing
# 1.25 of value (DIST_NORM_M) against ~0.2 at o_bunker. RULE [D]: a FLANK point with NO known enemy near it (DEF_THREAT_M) is a RAID - the nearest
# free squad (walk distance) takes it before the value loop, as FREECAP does for neutral points, while another free squad remains; one raid per
# team at a time; the raid squad keeps the task RAID_KEEP_S unless RAID_DROP_N known enemies (vehicles x VEH_ENEMY_W) gather there
RAID_ON, RAID_KEEP_S, RAID_DROP_N = True, 150.0, 4.0
# ... and only a point the team has LOOKED at: an own soldier on foot within RAID_OBS_M or an own crewed aircraft within RAID_AIR_OBS_M in the
# last RAID_OBS_S (sim Anzio seed 7, v59z197 draft: 'CMD t2 RAID axis_BASE' / 'RAID axis_BASE_trainsation' - points the Axis garrisons held, no
# Allied soldier near them, 'no known enemies' only because nobody had looked; [V replay rep_near.py] the Axis paratrooper bot27 stood 98-115 m from
# harbur 11:19:36-11:20:56, so the real case passes)
RAID_OBS_M, RAID_AIR_OBS_M, RAID_OBS_S = 150.0, 250.0, 30.0
# v59z214 WEAK POINTS, MAIN EFFORT, PRESS (USER 2026-11-30 Anzio: 'AI high level strategy from the commander is inadequate ... once a team starts the
# ticket bleed, said team rarely loses ... a lack of flanking from the AI commander ... a majority of bots sit on the middle point ... and leave the
# other point to the east across the river practically entirely undefended. The AI Commander should know each sides defense weaknesses, and target
# them. If a majority of bots are at one point, attack the other point and vice versa'). FACTS [V bf42brain.log 00:26-00:34, replay_20261130-002544,
# session scratchpad rep_dist.py / rep_lives.py / rep_deathmap.py]: from 00:27:37 the Allies held 4 points to 2, the Axis bled 57-65 tickets/min and lost
# 479 -> 0 in 6.6 min (Allies 419). Allies within 120 m of o_bunker 7-16, of radiobunker 1-5, of ALLIES_BASE 0-4, of the harbour base 0-3. The Axis
# picture had it: o_bunker 14-25 known, radiobunker 2-9 (an MG gunner counted 1 + 2 as a 'vehicle'), both bases 0. Its squads: 2 attacked o_bunker, 1 the
# harbour (RAID, 515-645 m), 2-4 of 5 held the two home points (GARRISON / quiet front) to the end; 12-18 of its ~21 living men stood at home. The
# need rule (1 + enemies / 4) sends MORE squads where MORE enemies are; ARMOUR PUSH (+0.6, 2 squads) did the same for o_bunker. The Allies, with 13
# known enemies 'within 150 m' of o_bunker (the Axis base's men), put 4 of 5 squads on it ('need 3.8'). RULES [D]:
#   INTEL: every enemy the team knows is remembered INTEL_S (weight 1 for INTEL_FULL_S, falling to INTEL_MIN_W; dropped when he dies); each counts at
#     his nearest point within INTEL_R; a crewed tank / gun counts extra (INTEL_TANK_W / INTEL_GUN_W). The enemies nobody has placed (team size x
#     INTEL_ALIVE_F minus the known ones, at least x INTEL_UNK_F - men seen a minute ago may stand elsewhere now) are spread: INTEL_TRANSIT_F between the points, the rest over the enemy's points - a quarter of a share where
#     the team looked in the last RAID_OBS_S. The sum is the point's estimate 'est' (picture line '~N').
#   WEAK POINTS: an attack point's priority x (WEAK_A - WEAK_B x est), WEAK_MIN..WEAK_MAX; squads needed = 1.5 x est / 4; ARMOUR PUSH and COUNTERATTACK
#     scaled by it. Not for the ATTACKER posture (its points lie behind each other: Omaha).
#   MAIN EFFORT: a bleeding team puts MAIN_SHARE of its attacking squads on the point with the best chance (own men / (own men + 1.5 x est)) minus the
#     walk (MAIN_DIST_M per 1.0; less when the tickets run out sooner than the walk of that length), kept MAIN_KEEP_S; tanks prefer it too (crew.objective).
#   RAID also on a point with est <= RAID_EST (most of the enemy is accounted for elsewhere), kept long enough for the walk.
#   PRESS: bleeding PRESS_PM tickets a minute or more (until below PRESS_OFF_PM): one garrison only (none when the tickets last less than PRESS_ALL_MIN
#     minutes), quiet own points no squad, own points under enemies within CP_NEAR_M at most 2.
#   DEFENCE BALANCE: an enemy within DEF_THREAT_M of an own point threatens every own point within DEF_SHARE_M of him, by 1 / distance^2 ('thr'; the
#     Axis men who leave their base walk past o_bunker whether they go for it or for radiobunker); no more than DEF_CAP_SHARE of the squads (at least 2, one
#     more with DEF_CAP_HOT enemies on the point) hold one own point while the team has another.
INTEL_S, INTEL_FULL_S, INTEL_MIN_W, INTEL_R, INTEL_TANK_W, INTEL_GUN_W, INTEL_ALIVE_F, INTEL_TRANSIT_F, INTEL_UNK_F = 60.0, 12.0, 0.25, 120.0, 2.0, 0.5, 0.7, 0.35, 0.25
INTEL_GUN_VT = ("VTStationaryMG", "VTDefGun", "VTAAGun", "AAGun", "VTATGun", "VTScoutCar")
WEAK_ON, WEAK_A, WEAK_B, WEAK_MIN, WEAK_MAX, WEAK_NEED_F, WEAK_NEED_MAX = True, 1.5, 0.08, 0.35, 1.5, 1.5, 3.0
MAIN_ON, MAIN_SHARE, MAIN_DIST_M, MAIN_KEEP_S, MAIN_PRIO, MAIN_BETTER = True, 0.6, 1200.0, 100.0, 0.4, 0.2
RAID_EST, RAID_MPS = 2.5, 3.5
PRESS_DEF_PEN, MAIN_EST_F, MAIN_SQ_MEN = 5.0, 1.5, 5.0   # [D] v59z215: see 'while todo' / the main effort's need
PRESS_ON, PRESS_PM, PRESS_OFF_PM, PRESS_ALL_MIN = True, 12.0, 4.0, 2.0
# s8t364 TICKET PUSH / LAST POINT (USER 2026-12-07 Wake test: 'When a team is losing by tickets, they should push more aggressively to either start
# the enemies ticket bleed, or capture all the points to force a game over once the enemy has no spawns and their entire team is dead'). FACTS [V log
# bf42brain_20261207_221658, t1 Japan]: 21:53:29 'PRESS on: bleeding 57 tickets/min', 21:56:19 'PRESS off: bleeding 3 tickets/min, 231 left' - from
# then t1 ran out first all round (21:57 230 vs 387, 22:09 78 vs 279; loss 8-21/min mostly deaths, bleed 0-6/min) and PRESS (bleed >= 12/min) never
# came back; from 22:07 t1 held 3 points to 2 and lost 400 -> 0 at 22:16:45 (t2 178). RULES [D]: TICKET PUSH while the team's tickets run out in less
# than TKPUSH_F x the enemy's time (off above TKPUSH_OFF_F) with a smaller share of its start left -> PRESS for a non-attacker (one garrison at most,
# none in the last PRESS_ALL_MIN minutes); LAST POINT: while pushing, an enemy holding ONE capturable point and no point this team cannot take
# (its only spawns) -> that point gets top priority + LASTCAP_PRIO and every squad, own points without enemies none (switch tkpush; 0 = as before)
TKPUSH_ON = _sw.flag("tkpush", True)
TKPUSH_F, TKPUSH_OFF_F, LASTCAP_PRIO = 0.6, 0.75, 2.0
# s8t369 TKHYST (USER 2026-12-08 Wake test 13:34, 'Yes, fix all.'). FACTS [V bf42brain.log]: 'CMD t1 TICKET PUSH' on / off 10 times - 13:43:56 off (161 vs 329,
# run out 17.6 vs 20.3 min), 13:44:11 on (13.9 vs 24.8), 13:44:16 off (17.0 vs 21.3), 13:44:41 on, 13:45:41 off (48.0 vs 62.5) - the run-out estimates
# swing with every ticket burst while the share left stayed ~0.45 of the enemy's. RULE [D] (switch tkhyst): once on, the push goes off only after the
# off test held TKP_OFF_HOLD_S without a break, and never while the team's share of its start tickets is below TKP_KEEP_R x the enemy's
# (counters cmd_tkpush_hold / cmd_tkpush_keep). 0 = as before.
TKHYST_ON = _sw.flag("tkhyst", True)
# s8t506 TICKETCALM (audit of 37 logs). FACTS [V]: TICKET PUSH started with the first lost ticket in 17 of 17 rounds (Goodwood 22:34:03: '799 vs 800, run out in 785.7 vs inf min' - the enemy had lost
# none, so his time was 'inf'): quiet own points emptied, LAST POINT on with a neutral point still free (22:34:13 two squads bound for neutral troarn pulled to escoville, troarn neutral 2 min);
# on / off / on / off within 3 min (Hastings). BLEEDING flickered 15-27 times a round (Goodwood 5 x in 38 s), each flip changes the attack weights. RULES [D] (switch ticketcalm): (1) a
# ticket push starts only TKP_BEHIND behind the enemy's share; (2) no LAST POINT while a neutral point can be taken; (3) the bleeding state changes after BLEED_ON_S / BLEED_OFF_S on end. 0 = as before
TICKETCALM_ON = _sw.flag("ticketcalm", True)
# s8t506 RAIDSAME. FACT [V audit]: in 22 of 48 raids another squad was on its way to that point already, 7 times two squads swapped their targets in the same second (g527 03:40:04 sq5 emieville -> troarn, sq3 troarn -> emieville): the raid goes
# to the nearest free squad at each plan. RULE [D] (switch raidsame): first to the one that has the order for it (FLANK_MAX_S at most); it is not kept longer (that was FLANKKEEP, no gain)
# GARKEEP. FACT [V audit]: the garrison was handed on 90 times in 9 rounds, 53 times although the old squad still had the point, 13 times to one more than 50 m away (up to 1132 m): fewer than 2 men on foot for a moment (dead, not yet
# spawned) was enough. RULE [D] (switch garkeep): at a point without known enemies the squad stays its garrison until it had too few men for GARKEEP_S
# LASTBASE. FACT [V audit; k523 03:00:37]: 'LAST POINT' asks whether the enemy holds a point we cannot take, in a list that has only points we can take: all squads went for RUSSIAN_CITY while RUSSIAN_BASE stood. RULE (switch lastbase): his base counts
RAIDSAME_ON, GARKEEP_ON, GARKEEP_S, LASTBASE_ON = _sw.flag("raidsame", True), _sw.flag("garkeep", True), 30.0, _sw.flag("lastbase", True)
TKP_BEHIND, BLEED_ON_S, BLEED_OFF_S = 0.95, 8.0, 30.0
# s8t506 GATEGRP (audit): FH Crete's flying Ju-52 has a spawn group; its place counted as a 'home' of CMDFRONT - the points 'behind' another changed as it flew, all 5 squads were sent to other
# points up to 3 km away three times in a minute (16:44:48, 16:45:18, 16:45:48). RULE [D] (switch gategrp): a transport plane's group is no home (as in spawnsel). 0 = as before
GATEGRP_ON = _sw.flag("gategrp", True)
TKP_OFF_HOLD_S, TKP_KEEP_R = 45.0, 0.6
DEF_SHARE_M, DEF_CAP_SHARE, DEF_CAP_HOT, DEF_CAP_PEN = 300.0, 0.5, 6.0, 1.5
MIN_TASK_S = 30.0               # a squad keeps a still-valid task at least this long
DECK_KEEP_S = 180.0              # [D] v59z100: ... and up to this long while one of its men is on a bridge deck (see _plan)
# v59z40 (USER s8t74: 'a bunch of Japanese soldiers defending a point ... all just sat crouched in a 25m circle around the point. When you defend a
# point, you should be positioned in a defensive posture ... move towards where the combat is relative to their point and defend from said
# direction ... on the ridge firing down on the beach, manning the bunkers'). FACT [V code]: hold.py slots lie on rings 3-11 m inside the capture
# radius. DEFENCE POSITION per defending squad: the threat T = the known enemies nearest the point (team memory < DEF_MEM_S, within DEF_REACH_M),
# else the nearest enemy-side reference (enemy / neutral point, enemy spawn point); candidates on rings 20..DEF_FWD_MAX_M from the point within
# +-60 deg of the bearing to T and DEF_KEEP_M short of it, on open walking cells reachable from the point; score = terrain line of sight to T
# (tank-map heights) + height over T + nearness to DEF_RANGE_M from T - distance from the point. Members hold slots (cover / bunker and window
# spots) around it, facing T; the position moves when T moves.
DEF_MEM_S, DEF_REACH_M, DEF_FWD_MAX_M, DEF_KEEP_M, DEF_RANGE_M = 20.0, 300.0, 150.0, 30.0, 60.0
DEF_VIEW_W, DEF_HEIGHT_MAX, DEF_DIST_W, DEF_RANGE_W = 40.0, 20.0, 0.05, 0.1   # v59z41 (USER s8t75: 'not making enough effort to stop the allies on the beach'):
#   distance weight 0.15 -> 0.05 and preferred range 90 -> 60 m - positions move forward toward the fight
DEF_SQUAD_SEP_M = 35.0           # v59z41 (USER s8t75: 'still bunched up too much'): squads defending the same point stand this far apart along the front
DEF_ANCHOR_S, DEF_MOVE_M, DEF_SLOT_R = 10.0, 30.0, 40.0
# s8t335 (FACT [V r335 analysis A]: commander.tick SLOWCALLs of 101-141 ms every 60 s, the largest loops of round 6 (157-181 ms) - the _wet_way / _los_m memos
# were cleared every 60 s and rebuilt in one tick): MEMO_KEEP - no timed clear; _los_m answers static terrain, _wet_way is keyed by the field object (a
# rebuilt field is a new key); both keep their size bounds. Switch 'cmdmemo' (0 = the 60 s clear as before).
MEMO_KEEP = True
DEF_COMMIT_S, DEF_REPOS_BRG = 60.0, 60.0   # [D] v59z45: a squad keeps its defence position this long unless the threat swings this many degrees
DEF_SWING_S = 12.0   # [D] v59z120: ... and the swing lasts this long (known enemies are remembered DEF_MEM_S 20 s)
# v59z42 free-form vantage positions (positions()) [D]
DEF_FWD_MAX_M = 240.0            # (v59z40-41: 150) farthest vantage position from the point
DEF_RING_STEP, DEF_BRG_STEP, DEF_APP_N, DEF_NPOS, DEF_POS_SEP_M = 20, 30, 10, 4, 70.0
DEF_COVER_W, DEF_SPOT_W = 40.0, 8.0
HSPOT_W = 12.0   # [D] v59z57 (USER s8t110: learn positions from the player, weighted by how well he does): a trusted human firing spot (humanrec.spot_bonus 0..1) adds up to this; the spots are candidates too
DEF_VANT_KEEP_M, DEF_LOW_W = 50.0, 1.0   # offline Iwo: 3rd / 4th picks lay on the beach 25 m BELOW the approach, 39 m from the enemy -> keep 50 m, -1 per m below   # v59z41: slot / bunker-spot radius 20 -> 40 m (hold.DEF_LINE +-40 m)
MEM_S = 12.0
ARMOUR_THREAT_M = 180.0   # [D] v59z52 enemy armour this close to a point is its defence threat
BLEED_ATT_F, FLANK_F, FLANK_MIN_SQ, FLANK_MAIN_W = 1.25, 0.95, 3, 8.0   # [D] v59z52 bleed proxy / flank squad
FOCUS_N, FOCUS_REST_F = 2, 0.4   # [D] v59z55: a bleeding team attacks its 2 best points, the others x0.4
# v59z69 (USER 'Lets do 1-6' - 6 capture groups). FACTS [V replay d8hmhsud5e]: 79 captures, capturing players within 50 m: Axis 1 in 18 of 30, Allies
# 2 in 18 of 49 (medians 1 / 2); 60 of 79 with no defender within 60 m; flags under attack at one time: median 1, two or more 44 % of the time;
# Tobruk game test (bots): 3+ squads (5-8 bots each) on one attack point the whole round, never more than 2 points attacked. Where the humans of
# this level (replay_learned.json 'tactics', SPREAD_MIN_N captures) or of all replays (replay_global.json) capture in groups of SPREAD_CAP_MED or
# fewer, an attack point takes the squads it needs (1 + known enemies / ENEMY_PER_SQUAD) and each squad beyond that costs SPREAD_OVER_PEN more
# than the one before -> the overflow spreads to the next attack points (defended points still draw more: their need rises with the enemies) [D]
SPREAD_CAP_MED, SPREAD_MIN_N, SPREAD_GLOBAL_MIN_N, SPREAD_OVER_PEN = 3, 10, 30, 0.7
FREECAP_ON = True   # [D] v59z53c: an undefended attack point gets the nearest squad first (USER s8t101: airfield left neutral)
TK_BLEED_PM, TK_BLEED_OFF_PM = 2.0, 1.0   # [D] v59z53 live tickets: bleed per minute (losses beyond own deaths) that starts / ends bleeding (hysteresis: the brain counts a death a moment after the game takes the ticket)
UNCAP_PRIO, UNCAP_NEED, UNCAP_OVER_PEN = 0.9, 1.0, 1.0   # v59z48 [D] siege of an enemy-only point: priority (below a front defence 0.6 + threat), 1 squad, a 2nd squad costs +1.0
SIEGE_R, SIEGE_BRG_STEP, SIEGE_PREF_M, SIEGE_HALF_ARC, SIEGE_NPOS, SIEGE_SEP_M, SIEGE_S = (50, 170, 20), 30, 90.0, 80.0, 3, 50.0, 15.0   # [D] siege positions
PICTURE_LOG_S = 30.0
CHAT_GAP_S = 2.5
COH_AHEAD_M, COH_M, COH_WAIT_S, COH_COOL_S = 60.0, 60.0, 5.0, 25.0   # a member this far ahead of the leader (walking, and straight) waits - v59z52 (USER s8t97: 'Remove absolute squad distance boundaries ... ultimately they take their own initiative'): 35 m / 12 s -> 60 m / 5 s, never with an enemy in sight (COH_SEEN_S)
# v59z72 LOOSE SQUADS (USER 2026-11-11: 'squads still exist in the sense that they're a part of groups that get assigned objectives, but they no
# longer stick and move together' - 'Yes lets add that feature'). FACTS: [V s8t134 / s8t141 logs] the leader wait cost < 1 % of bot time
# (cmd_hold_ahead 9659 / 7666 bot-ticks); travelling bots with a team mate within 5 m / 10 m: 17 % / 30 % (scorecard s8t141: bunched 32 %);
# [V replay d8hmhsud5e] players on foot: 4 % / 11 %, no team mate within 15 m 84 % of the time, captures by 1-2 players. With SQUAD_LOOSE
# (switch squadloose): no member waits for its leader; every member picks its OWN approach lane (lanes.choose already charges LANE_SPREAD_M
# per team mate on a lane - bf42brain no longer hands the leader's lane to the squad); a dead member spawns for the squad's task point,
# not at its leader. The squad still gets one objective and the commander's squads-per-point counts are unchanged.
SQUAD_LOOSE = True
COH_SEEN_S, REGROUP_ON = 6.0, False   # [D] v59z52: no cohesion wait within this long of seeing an enemy; no leader regroup wait before assaults
ASSAULT_M, REGROUP_M, REGROUP_FRAC, REGROUP_MAX_S = 90.0, 35.0, 0.5, 15.0   # the leader waits before an attack point for half the squad
#   (waits stay under the STILL watchdog's 20 s, bf42brain STILL_S)
# s8t361 BEACHHEAD (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39:07-21:50:11 CMD t1 / FERRY / CPCAP / CAPOPP lines, Maps/Wake/
# naval.json + vehicles.json]: Japan (t1) held no point (0 vs 5) and spawned only on the Shokaku (446,1516) and the Hatsuzuki ((1119,377) at the start,
# then sailing to the carrier); 21:39:07 'CMD t1 ATTACKER posture ... 0 points vs 5' and 'BLEED FOCUS on The_Beach, The_Airfield' - ranked by d_own from
# own_ref, which holds the learned spawn-group points (stale for a moving ship: SPAWNSEL 21:42:34 'group 71 (398 m from its nearest known point)');
# 0 'CMD t1 MAIN EFFORT' lines (it needs 'not atk_'), 36 'CMD t1 FLANK' lines and 68 squad orders to attack in the round; the FERRY trips 1-35 landed
# for all 5 points (north village 7, The_Beach 6, north base 5, airfield 4, southbase 2: each boat follows its squad's task, ferry.beach_target);
# ALLIES_north_village went neutral 21:41:31 and was retaken by US tanks 21:42:06 (CAPOPP M3A1 / Sherman); deaths by 21:47:09 t1 48 vs t2 13.
# RULE [D]: a team that holds NO control point (capturable or not), has no usable spawn-group point on land (sea.bin depth <= 0,
# more than BH_SRC_NEAR_M from its ships / craft; transport-plane groups aside) and has a live own ship / landing craft carrying soldier spawn points
# (naval.json 'spawnpoints'; none listed: every own ship) is LANDING and picks ONE beachhead among the points it can take (no sieges): least boat
# ETA from the LIVE ship / craft poses (not the learned spawn-group points), weighted by their spawn points - per source the shore cell (ferry.shore)
# with the least straight boat / walk time (BH_BOAT_MS / BH_FOOT_MS), the boat leg measured by naval.route with an own landing craft's draft
# (BH_ROUTE_BUDGET_S of routes per plan, at least one; cached BH_ROUTE_KEEP_S; not measured yet = straight x BH_LAND_F when the line crosses land; no
# route = straight x BH_NOROUTE_F) - + BH_ARMOUR_S per known crewed enemy tank / TD / APC within BH_ARMOUR_M + BH_GUN_S per manned enemy gun within
# BH_GUN_M (known crewed gun vehicles, naval.shore_guns manned). The pick is provisional (another one BH_BETTER_S better takes over) while a route is
# unmeasured, at most BH_PROV_S; then it is kept until the team holds a point (the old rules) or fails at it: BH_MIN_S after the pick, no own man on
# foot within CP_NEAR_M of it for BH_REACH_S, and BH_FAIL_S gone or as many team deaths as the team has men -> barred BH_BAN_S, the next best. The
# beachhead is the team's MAIN EFFORT (ctx.cmd_main, also for the ATTACKER posture): it takes every squad that is not tied down, the other attack
# points x BH_REST_F, no BLEED FOCUS / FLANK / RAID, FREECAP only for it, the keep bonus only on it; ferry.beach_target lands for it
# (beachhead_cp). 'CMD tN BEACHHEAD' lines (BH_LOG_N a round). Men still respawn at once (no spawn hold) - they only go to the same beach.
# A team that holds a point, has a land spawn or no ship / craft keeps every old rule (switch beachhead)
BEACHHEAD_ON = _sw.flag("beachhead", True)
BH_BOAT_MS, BH_FOOT_MS, BH_LAND_F, BH_NOROUTE_F = 12.5, 4.4, 1.6, 3.0   # boat / foot speeds = crew LC_BOAT_MS / LC_FOOT_MS
BH_ARMOUR_S, BH_ARMOUR_M, BH_GUN_S, BH_GUN_M, BH_GUN_SAME_M = 60.0, 180.0, 40.0, 150.0, 8.0
BH_MIN_S, BH_REACH_S, BH_FAIL_S, BH_BAN_S, BH_BETTER_S, BH_PROV_S = 120.0, 90.0, 240.0, 240.0, 20.0, 30.0
BH_REST_F, BH_SRC_NEAR_M, BH_ROUTE_KEEP_S, BH_ROUTE_BUDGET_S, BH_LOG_N, BH_SRC_CELL_M = 0.1, 150.0, 180.0, 0.03, 40, 64.0
# s8t361 BEACHHEAD REVIEW (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39:32 'CMD t1 picture: The_Beach enemy f0/e2~6,
# The_Airfield enemy f0/e0~2, ALLIES_southbase enemy f0/e6~12, ALLIES_north_base enemy f0/e0~1, ALLIES_north_village enemy f0/e0~1'; 39 of the 48 t1
# deaths by 21:47:09 to US infantry; review stubs on the real Maps/Wake sea.bin / naval.json]: (1) the score had no term for enemy infantry - the
# ETAs differed by 2-33 s, so the pick went to the most strongly held point (ALLIES_southbase); (2) picks and bars lived on into the next round (the
# brain and its commander live several rounds - ctx.stats is never reset) - a stale pick 'failed' 45 s into round 2, before any boat could land;
# (3) 5 of 10 (point, ship) boat legs ended with a straight leg over land: naval.route moves a goal in unsafe water to the nearest safe cell (up to
# 640 m, any side) - lagoon cells (depth 0.2-0.4 m, joined to the open sea only by water under 2 m) that ferry._pick never lands at; (4) 'reached'
# = an own man within CP_NEAR_M of the point while the shore cells lie 49-151 m from it, the fail clock ran from the pick (Shokaku -> The_Beach
# transits 94-111 s + deck walk + loading + boat wait); (5) with no live own craft the routes used the ship's own draft / clearance, cached under a
# key without the template; (6) a crewed scout car (INTEL_GUN_VT) counted as a manned gun.
# RULE [D] (switch beachhead): (1) + BH_EST_S per believed defender of the point (pic 'est', the commander estimate MAIN EFFORT / WEAK use; it holds
# known enemy vehicles at the INTEL weights); (2) a new round (ctx.rbase - roundsum puts a new dict there at each round start) clears the picks and
# bars; (3) per (point, source) the shore cell is the first of the BH_CELL_N cheapest (straight boat / walk time, BH_CELL_SEP_M apart) ferry._pick
# could land at: an approach point (ferry APPROACH_DEPTH + 1 m seaward - toward the source first, then away from the point - naval.safe_point for
# the craft) with ferry.run_ok to the beach (the deep run first, then 0.3 m / 8 m), not a bad beach (ferry.bad), not steep (ferry.gentle); the
# route goes to that approach, + the run; none of them: no route (straight x BH_NOROUTE_F); a ferry without those tests: the old cheapest cell,
# and a route whose added last leg crosses land is no route; cached per point / source cell / template; (4) also reached: an own man on foot
# ashore (sea.bin depth <= BH_ASHORE_D) within max(DEF_THREAT_M, the pick's longest walk + BH_WALK_PAD_M) of it (at most BH_REACH_MAX_M: men
# pinned on a beach far below an inland point do not hide a failed landing), and - until the first such man,
# while the team lost fewer men than it has since the pick - an own landing-craft trip for it with men aboard (naval.ferry.st phase BH_TRIP_PH);
# BH_FAIL_S counts from that first man ashore (else from the pick); (5) no live own craft: a stand-in of the team's craft (a landing-craft spawner
# template of its own ships, else naval.json's first landing craft), its name in the cache key; (6) scout cars are no guns here
BH_EST_S, BH_CELL_N, BH_CELL_SEP_M, BH_CELL_SCAN, BH_ASHORE_D, BH_WALK_PAD_M = 15.0, 12, 32.0, 400, 0.5, 30.0
BH_TRIP_PH, BH_REACH_MAX_M = ("transit", "run", "ramp", "unload"), 300.0   # ferry trip phases with the craft on its way to / at its beach; reach radius cap
# s8t369 BHSPLIT (USER 2026-12-08 Wake test 13:34 "fix all"). FACTS [V bf42brain.log 13:35:03-13:36:43 'CMD t1 BEACHHEAD ALLIES_north_village ... from
# Hatsuzuki (1119,377) x3, Shokaku (446,1516) x6', first man ashore 101 s after the pick; Japan bled ~130 tickets before the first landing]: ONE beachhead
# for both ships - the ETA is the spawn-weighted average over the source ships (_bh_score), so the Hatsuzuki's boats (south) sailed round to the north
# beach 70-78 s instead of 45-57 s to the near points. RULE [D] (switch bhsplit): with 2+ source ships, each ship whose own boats reach another point
# to take BH_SPLIT_S sooner than the beachhead (per-source eta of _bh_score) lands its FIRST WAVE there (of those, the least own score: eta + armour /
# guns / defenders terms); ferry.beach_target asks with the craft (its source = the nearest source ship when first asked); the wave ends once an own
# man stands ashore near that point (its reach radius), the point is no longer one to take or BH_SPLIT_MAX_S after the beachhead pick - then the
# ship's boats concentrate on the beachhead; a man of the squads' attack ashore near the first-wave point (nearer it than the beachhead) takes that
# point (commander.task_for) instead of walking to the beachhead. Counters cmd_bhsplit_*, 'CMD tN BEACHHEAD first wave' lines. 0 = as before
BHSPLIT_ON = _sw.flag("bhsplit", True)
BH_SPLIT_S, BH_SPLIT_MAX_S = 40.0, 240.0   # [D]


class Commander(CommanderSupport):
    def load_tactics(self, lvl, here):
        """v59z69: capture-group sizes of this level's replays (per team), else of all replays -> self.spread (see SPREAD_* above)"""
        try:
            from .learnstore import replay_learned, replay_global, median
            lv = (replay_learned(lvl, "tactics").get("cap_att") or {}); gl = replay_global(here, "cap_att") or []; why = {}
            for t in (1, 2):
                a = lv.get(str(t)) or []
                if len(a) >= SPREAD_MIN_N: m = median(a); why[t] = f"level median {m} of {len(a)}"
                elif len(gl) >= SPREAD_GLOBAL_MIN_N: m = median(gl); why[t] = f"all replays median {m} of {len(gl)}"
                else: continue
                self.spread[t] = m <= SPREAD_CAP_MED
            if why: self.ctx.log("CMDLEARN capture groups: " + " | ".join(f"t{t} {why[t]} -> {'spread' if self.spread.get(t) else 'concentrate'}" for t in sorted(why)))
        except Exception as e_: self.ctx.log(f"CMDLEARN tactics load failed {e_!r}")
    def __init__(self, ctx, hits, health, cps, nav, perc, veh, crew, ab, human, capturable, release, chat_on=True):
        self.ctx, self.hits, self.health, self.cps, self.nav, self.perc = ctx, hits, health, cps, nav, perc
        self.veh, self.crew, self.ab, self.human, self.capturable, self.release = veh, crew, ab, human, capturable, release
        self.chat_on = chat_on
        self.sq = {1: {}, 2: {}}          # team -> squad id -> dict(id, members list, leader, task (kind, cp) | None, t_task, why)
        self.spread = {}                  # v59z69: team -> True where humans capture in small groups (load_tactics)
        self.of = {}                      # bot -> (team, squad id)
        self.next_id = {1: 1, 2: 1}
        self.t_plan = {1: -1e9, 2: -1e9}; self.active = {1: False, 2: False}
        from .cmdsettle import Settle; self.settle = Settle(self.ctx)   # s8t490
        self.pic = {1: {}, 2: {}}; self.t_pic_log = -1e9
        self.wait = {}                    # bot -> [t0, until_cool] cohesion wait of a member
        self.chatq = []; self.t_chat = -1e9; self.announced = set()
        self.learn = None; self.uncap_on = False   # v59z48: cmdlearn.CmdLearn (switch cmdlearn); sieges of points only the enemy can take (switch attack_uncap)
        self._siege = {}

    def _k(self, t, name, dflt):
        """v59z48: a commander number through this match's learned doctrine (cmdlearn.py) - dflt when learning is off"""
        L = self.learn
        return L.knob(t, name, dflt) if L is not None else dflt

    def attacker(self, t, now, pic, att, sieg):
        """v59z145: True while team t has the ATTACKER posture (see ATTACKER_DECIDE_S) and an enemy point is still to take. v59z197: only a team
        whose first picture had fewer own points than enemy points (see the v59z197 note at RAID_ON)"""
        st = self.__dict__.setdefault("_atk", {}); t0 = self.__dict__.setdefault("_atk_t0", {}).setdefault(t, now); a = st.get(t)
        o0_ = self.__dict__.setdefault("_atk_own0", {})
        if t not in o0_: o0_[t] = (sum(1 for p in pic.values() if p["owner"] == t), sum(1 for p in pic.values() if p["owner"] == 3 - t))
        self.__dict__.setdefault("_own0", {}).setdefault(t, frozenset(c for c, p in pic.items() if p["owner"] == t))   # s8t490 LASTSTAGE: the points it started with
        if a is None:
            if now - t0 > ATTACKER_DECIDE_S: st[t] = a = False
            else:
                mine = sum(1 for p in pic.values() if p["owner"] == t); en_ = [c for c, p in pic.items() if p["owner"] == 3 - t]
                if en_ and len(en_) > mine and all(c in att and c not in sieg for c in en_) and self.bleeding(t):
                    if o0_[t][0] < o0_[t][1]:
                        st[t] = a = True
                        self.ctx.log(f"CMD t{t} ATTACKER posture for the round: bleeding with {mine} points vs {len(en_)}, every enemy point capturable -> attack all out, own points only under immediate threat (enemies within {CP_NEAR_M:.0f} m)")
                    elif not self.__dict__.setdefault("_atk_nolog", {}).get(t):
                        self._atk_nolog[t] = True; self.ctx.inc("cmd_attacker_level_start")
                        self.ctx.log(f"CMD t{t} no ATTACKER posture: bleeding with {mine} points vs {len(en_)}, but the round started at {o0_[t][0]} vs {o0_[t][1]} - the enemy's lead is a capture, own points keep their defence")
        return bool(a) and any(c not in sieg for c in att)
    def started_behind(self, t):
        """v59z209: team t's first picture had fewer own points than enemy points (the map's attacker: Omaha's Allies 0 vs 5) -> True / False, None
        before the first picture (bf42brain STG_ON: only that team waits at enemy doors / gates)"""
        o0_ = (self.__dict__.get("_atk_own0") or {}).get(t)
        return None if o0_ is None else o0_[0] < o0_[1]
    def _gated(self, t, pic, att):
        """s8t490 CMDFRONT: {point: (the enemy point in its way, the way round, metres)} for team t"""
        if not _CF.ON or self.nav is None or len(att) < 2: return {}
        try:
            if self.__dict__.get("front") is None: self.front = _CF.Front(self.ctx, self.nav); self.ctx.cmd_front = self.front
            grp = getattr(getattr(self, "spawnsel", None), "groups", None) or {}
            tg_ = self.spawnsel._tgroups() if GATEGRP_ON and grp and hasattr(self.spawnsel, "_tgroups") else ()   # s8t506 GATEGRP
            return self.front.gated(t, pic, att, [(q[0], q[2]) for n_, g in grp.items() if g["team"] == t and n_ not in tg_ for q in g["pts"]])
        except Exception as e_:
            self.ctx.inc("cmdfront_exc")
            if self.ctx.rn("cmdfront_exc") <= 3: self.ctx.log(f"CMDFRONT exception t{t}: {e_!r}")
            return {}
    def bleeding(self, t):
        """v59z52 (USER s8t97: 'Do commanders account for ticket counts and ticket bleed? ... ticket bleed should encourage more aggressive pushes and
        spawns'). v59z53 (USER s8t98: live tickets 'similar to how it knows who controls what point instantaneously' / 'on all maps and mods'):
        with live tickets (brainlib/tickets.py, engine memory, every map and mod) the team presses when it bleeds tickets (loss not explained by its
        own deaths >= TK_BLEED_PM per minute, until below TK_BLEED_OFF_PM) or runs out first at the current rates (tickets.losing_team) [D]; v59z53b: never while the enemy clearly runs out first. Without live tickets (or before
        RATE_MIN_S of readings) the old proxy: fewer control points than the enemy [D]. Logged when it changes."""
        own = getattr(self.cps, "owner", {}) or {}
        mine = sum(1 for o in own.values() if o == t); theirs = sum(1 for o in own.values() if o == 3 - t)
        tk = getattr(self, "tk", None)
        if tk is not None and tk.ready():
            bp = tk.bleed_pm(t); lt = tk.losing_team()
            pv0 = (self.__dict__.get("_bleed") or {}).get(t)
            b = lt == t or (lt is None and (bp > TK_BLEED_OFF_PM if pv0 else bp >= TK_BLEED_PM))   # v59z53b (s8t99 FACT: the Japanese, 760+ tickets vs the US losing 60/min, flipped BLEEDING 8x on 2-5/min of losses the brain could not match to deaths): a team the enemy clearly out-bleeds is not 'bleeding'
            why = f"tickets {tk.tickets(t)} vs {tk.tickets(3 - t)}, bleed {bp:.1f}/min, runs out {'first' if lt == t else ('last' if lt else 'level')}"
        else:
            b = mine < theirs; why = f"points {mine} vs {theirs} (no live tickets yet)"
        pv = self.__dict__.setdefault("_bleed", {})
        if TICKETCALM_ON and pv.get(t) is not None:   # s8t506 TICKETCALM (3)
            bt_ = self.__dict__.setdefault("_bleed_t", {})
            if pv[t] == b: bt_.pop(t, None)
            elif time.time() - bt_.setdefault(t, time.time()) < (BLEED_ON_S if b else BLEED_OFF_S): self.ctx.inc("cmd_bleed_calm"); return pv[t]
            else: bt_.pop(t, None)
        if pv.get(t) != b:
            pv[t] = b; self.ctx.log(f"CMD t{t} {'BLEEDING' if b else 'not bleeding'}: {why} -> attacks x{BLEED_ATT_F if b else 1.0}, ship / plane / boat spawns +{150 if b else 0} m")
        return b

    def _gar_stays(self, q, c, pic, now):
        """has the squad the men to hold point c -> bool (s8t506 GARKEEP, rule at GARKEEP_ON)"""
        if sum(1 for m in q["members"] if self._foot(m)) >= GARRISON_FOOT_MIN: q.pop("gar_low", None); return True
        if not GARKEEP_ON or not q["task"] or q["task"][1] != c or q["task"][0] == "attack" or pic[c]["enemy_w"] > 0: return False
        if (q.get("gar_low") or (None,))[0] != c: q["gar_low"] = (c, now)
        ok = now - q["gar_low"][1] < GARKEEP_S
        if ok: self.ctx.inc("cmd_garrison_kept")
        return ok
    def is_siege(self, t, cp):
        """v59z48 (USER s8t91: 'Maybe re-add attacking points that cannot be captured for the AI (i.e. - the japanese attacking the beach point on
        Iwo Jima) ... it can entrap the enemy in said point'): an enemy-owned point only the enemy can take (vehicles.json cp_only_team)"""
        if not self.uncap_on: return False
        only = getattr(self.ctx, "cp_only", None) or {}
        return only.get(cp) == 3 - t and self.cps.owner.get(cp) == 3 - t

    # ---------- helpers ----------
    def _foot(self, i):
        b = self.ctx.bots.get(i)
        return b is not None and b.get("kind") == 2 and b.get("x") is not None and b.get("seated") != 1 and not self.health.dead(i)
    def _roster(self, t):
        return [i for i, b in self.ctx.bots.items() if b.get("kind") in (1, 2) and self.hits.team.get(i) == t and self.ab.controlled(i)]
    def _up(self, m):
        """v59z219: row m is in the game and not dead (on foot or seated)"""
        b = self.ctx.bots.get(m)
        return b is not None and b.get("kind") in (1, 2) and not self.health.dead(m)
    def _men(self, t, now):
        """v59z219: the rows of team t's brain men, the dead ones waiting for their spawn included (ROW_KEEP_S)"""
        sn = self.__dict__.setdefault("_seen", {1: {}, 2: {}})[t]
        for i in self._roster(t): sn[i] = now
        for i in [i for i, x in sn.items() if now - x > ROW_KEEP_S or self.hits.team.get(i) != t]: sn.pop(i)
        return list(sn)
    def _ref(self, s):
        """where squad s is: its leader while at least half of its men on foot are within REF_R_M of him, else (v59z219: a leader on the island moved the
        whole squad's distances) the man on foot nearest to the others"""
        L = s.get("leader")
        po_ = self.__dict__.get("porder") or {}; mf_ = [m for m in s["members"] if self._foot(m)]
        fr_ = [m for m in mf_ if m not in po_] or mf_   # the men who follow the player are not where the squad is
        al = [(self.ctx.bots[m]["x"], self.ctx.bots[m]["z"]) for m in fr_]
        if not al: return None
        if L in fr_:
            b = self.ctx.bots[L]
            if 2 * sum(1 for q in al if math.hypot(q[0] - b["x"], q[1] - b["z"]) <= REF_R_M) >= len(al): return b["x"], b["z"]
        return min(al, key=lambda p: sum(min(400.0, math.hypot(q[0] - p[0], q[1] - p[1])) for q in al))
    def squad_of(self, i):
        k = self.of.get(i)
        return self.sq[k[0]].get(k[1]) if k else None
    def garrison_keep(self, i, gx=None, gz=None):
        """v59z83 (USER Iwo test s8t155: 'I still was able to capture the airfield pretty easily in a Sherman'. FACTS [V s8t155 log]: GARRISON
        BigBASE -> sq4 '7 bots, 7 on foot' 01:07:53; 01:08:12 'sq4 7(3)', 01:08:43 '7(2)' - bots 30 / 36 / 38 took the Chi-ha hull-MG seats, bot40
        a Zero, bot27 an MG 159 m away; one HOLD line for BigBASE in the round (bot42); the picture showed BigBASE 'f1' then 'f0' until the
        player's Sherman took it 01:09:56-01:10:13): a garrison keeps GARRISON_KEEP_FOOT men on foot - True = bot i stays on foot (no vehicle
        seat, no gun farther than GARRISON_GUN_M from the garrisoned point) [D]"""
        k = self.of.get(i); q = self.sq[k[0]].get(k[1]) if k else None
        if not q or not q.get("task") or q["task"][0] == "attack" or q["task"][1] not in (self.__dict__.get("_gar", {}).get(k[0]) or ()): return False
        if gx is not None:
            c = (getattr(self.nav, "cps", None) or {}).get(q["task"][1])
            if c is not None and math.hypot(c[0] - gx, c[1] - gz) <= GARRISON_GUN_M: return False
        return sum(1 for m in q["members"] if m != i and self._foot(m)) < GARRISON_KEEP_FOOT

    # ---------- squads ----------
    def _maintain(self, t, now):
        S = self.sq[t]; ros = self._men(t, now); rs = set(ros)   # v59z219 (was the rows in the game now)
        for s in S.values():
            gone = [m for m in s["members"] if m not in rs]
            for m in gone: s["members"].remove(m); self.of.pop(m, None)
        n = len(ros)
        if n == 0: return
        k = max(math.ceil(n / SQUAD_MAX), min(round(n / SQUAD_TGT), n // SQUAD_MIN), 1)
        free = [i for i in ros if i not in self.of]
        sh_, gr_ = self.__dict__.setdefault("_shrink", {}), self.__dict__.setdefault("_grow", {}); t0_ = self.__dict__.setdefault("_sq0", {}).setdefault(t, now)
        while len(S) > 1 and (len(S) > k + 1 or (len(S) > k and min(len(q["members"]) for q in S.values()) < SQUAD_DISSOLVE)):
            if now - sh_.setdefault(t, now) < DISSOLVE_S: break
            sid = min(S, key=lambda q: len(S[q]["members"]))   # team shrank: dissolve the smallest squad
            for m in S[sid]["members"]: self.of.pop(m, None); free.append(m)
            self.ctx.log(f"SQUAD t{t} sq{sid} dissolved ({len(S[sid]['members'])} left) - members re-assigned"); S.pop(sid)
        else: sh_.pop(t, None)
        if len(S) >= k: gr_.pop(t, None)
        elif not S or now - t0_ < SQ_START_S or now - gr_.setdefault(t, now) >= GROW_S:
            gr_.pop(t, None)
            while len(S) < k:
                sid = self.next_id[t]; self.next_id[t] += 1
                S[sid] = dict(id=sid, members=[], leader=None, task=None, t_task=0.0, why="")
        size = math.ceil(n / max(1, len(S)))
        pos = lambda i: (self.ctx.bots[i]["x"], self.ctx.bots[i]["z"]) if (self.ctx.bots.get(i) or {}).get("x") is not None else None
        for s in S.values():   # empty squad: seed + its nearest free bots (keeps bots that spawned together in one squad)
            if s["members"] or not free: continue
            seed = next((f for f in free if pos(f) is not None), free[0]); free.remove(seed); s["members"].append(seed); self.of[seed] = (t, s["id"])
            p0 = pos(seed)
            near = sorted(free, key=lambda f: math.hypot(pos(f)[0] - p0[0], pos(f)[1] - p0[1]) if (p0 and pos(f)) else 1e9)
            for f in near[:max(0, size - 1)]: free.remove(f); s["members"].append(f); self.of[f] = (t, s["id"])
        for f in free:   # remaining: the squad with the fewest members, nearest leader on a tie
            pf = pos(f)
            def key(s):
                r = self._ref(s); d = math.hypot(r[0] - pf[0], r[1] - pf[1]) if (r and pf) else 0.0
                return (len(s["members"]), d)
            s = min(S.values(), key=key); s["members"].append(f); self.of[f] = (t, s["id"])
        while len(S) > 1:   # balance: sizes differ by 3+ (a new squad when the team grew) -> move a member, a dead one first, else the
            big = max(S.values(), key=lambda q: len(q["members"])); sm = min(S.values(), key=lambda q: len(q["members"]))   # nearest to the small squad
            if len(big["members"]) - len(sm["members"]) < 3: break
            r = self._ref(sm); cand = [m for m in big["members"] if m != big.get("leader") and not self.ordered(m, now)]   # v59z219: not a man under a player's order
            if not cand: break
            m = min(cand, key=lambda q: (self._foot(q), math.hypot(pos(q)[0] - r[0], pos(q)[1] - r[1]) if (r and pos(q)) else 0.0))
            big["members"].remove(m); sm["members"].append(m); self.of[m] = (t, sm["id"]); self.ctx.inc("cmd_balance_move")
            pm = self.ctx.plan.get(m)
            if pm and pm.get("state") in ("OBJ", "OBJHOLD") and sm["task"] and pm.get("cp") != sm["task"][1]: self.release(m)
        for s in S.values():
            L = s.get("leader")
            if L is None or L not in s["members"] or not self._foot(L):
                r = self._ref(s); al = [m for m in s["members"] if self._foot(m)]
                if not al and L in s["members"]: continue   # v59z219: nobody of it lives on foot - its leader stays its leader
                nl = min(al, key=lambda m: math.hypot(self.ctx.bots[m]["x"] - r[0], self.ctx.bots[m]["z"] - r[1])) if (al and r) else None
                if nl != L:
                    s["leader"] = nl
                    if nl is not None: self.ctx.inc("cmd_new_leader")

    # ---------- situation ----------
    def _picture(self, t, now):
        caps = list(self.capturable()); cpd = self.nav.cps or {}
        own = {c: self.cps.owned_by(c) for c in caps if c in cpd}
        if not own or any(v is None for v in own.values()): return None
        mem = (self.perc.mem.get(t) or {}) if self.perc is not None else {}
        foes = []; inv_ = set()   # inv_: the men already counted with their vehicle
        try:
            for v in (self.veh.known_for(t, now) if self.veh is not None else []):
                ot = self.crew.own_team(v) if self.crew is not None else None
                if ot in (None, 0, t) or not occupied(v): continue
                w_ = VEH_ENEMY_W
                if TRUEFOES_ON:   # s8t497 TRUEFOES
                    cr_ = [i for i in v.get("crew") or () if i in mem and i not in inv_ and now - mem[i][3] < MEM_S]; inv_.update(cr_)
                    if v.get("vtype") in BACKCAP_VTS[:4]: self.ctx.inc("cmd_truefoes_plane"); continue
                    w_ = max(VEH_ENEMY_W, float(len(cr_))); self.ctx.inc("cmd_truefoes_crew", len(cr_))
                foes.append((v["x"], v["z"], w_))
        except Exception: pass
        foes += [(v[0], v[2], 1.0) for e, v in mem.items() if now - v[3] < MEM_S and e not in inv_]
        friends = [(self.ctx.bots[i]["x"], self.ctx.bots[i]["z"]) for i in self._roster(t) if self._foot(i)]
        air_ = []   # v59z197: own crewed aircraft (RAID_AIR_OBS_M)
        try:
            for v in (self.veh.v.values() if self.veh is not None and self.crew is not None else ()):
                if v.get("vtype") in BACKCAP_VTS[:4] and occupied(v) and v.get("x") is not None and self.crew.own_team(v) == t: air_.append((v["x"], v["z"]))
        except Exception: air_ = []
        ob_ = self.__dict__.setdefault("_obs", {1: {}, 2: {}})
        pic = {}
        for c, o in own.items():
            x, z = cpd[c][0], cpd[c][1]
            e = sum(w for fx, fz, w in foes if math.hypot(fx - x, fz - z) < CP_NEAR_M)
            ew = sum(w for fx, fz, w in foes if math.hypot(fx - x, fz - z) < DEF_THREAT_M)
            f = sum(1 for fx, fz in friends if math.hypot(fx - x, fz - z) < CP_NEAR_M)
            pic[c] = dict(owner=o, x=x, z=z, enemy=e, enemy_w=ew, friend=f, est=float(e), friend_w=sum(1 for fx, fz in friends if math.hypot(fx - x, fz - z) < DEF_THREAT_M))
            if any(math.hypot(fx - x, fz - z) < RAID_OBS_M for fx, fz in friends) or any(math.hypot(ax - x, az - z) < RAID_AIR_OBS_M for ax, az in air_):
                ob_.setdefault(t, {})[c] = now   # v59z197: the team has looked at this point (RAID_OBS_S)
        ow_ = [c for c, p in pic.items() if p["owner"] == t]   # v59z214 DEFENCE BALANCE
        for p in pic.values(): p["thr"] = 0.0
        for fx, fz, w in foes:
            ds_ = [(c, math.hypot(fx - pic[c]["x"], fz - pic[c]["z"])) for c in ow_]
            if not any(d < DEF_THREAT_M for _, d in ds_): continue
            sh_ = {c: 1.0 / max(d, 30.0) ** 2 for c, d in ds_ if d < DEF_SHARE_M}; tot_ = sum(sh_.values())
            for c, q in sh_.items(): pic[c]["thr"] += w * q / tot_
        try: self._estimate(t, now, pic)   # v59z214
        except Exception as e_:
            self.ctx.inc("cmd_est_exc")
            if self.ctx.rn("cmd_est_exc") <= 3: self.ctx.log(f"CMD estimate exception {e_!r}")
        # v59z39 front geometry: own side = own points + own spawn points; enemy side = points not ours + enemy spawn points + known enemies
        grp = getattr(getattr(self, "spawnsel", None), "groups", None) or {}
        own_ref = [(p["x"], p["z"]) for p in pic.values() if p["owner"] == t] + [(q[0], q[2]) for g in grp.values() if g["team"] == t for q in g["pts"]]
        en_ref = [(p["x"], p["z"]) for p in pic.values() if p["owner"] != t] + [(q[0], q[2]) for g in grp.values() if g["team"] not in (t, 0) for q in g["pts"]] \
                 + [(fx, fz) for fx, fz, w in foes]
        if not own_ref: own_ref = friends
        for p in pic.values():
            p["d_own"] = min((math.hypot(p["x"] - a, p["z"] - b) for a, b in own_ref), default=0.0)
            p["d_en"] = min((math.hypot(p["x"] - a, p["z"] - b) for a, b in en_ref), default=1e9)
        return pic

    def _estimate(self, t, now, pic):
        """v59z214 (INTEL above): pic[c]['est'] = how many enemies the team believes hold / stand at point c"""
        I = self.__dict__.setdefault("_intel", {1: {}, 2: {}})[t]
        for e, v in ((self.perc.mem.get(t) or {}) if self.perc is not None else {}).items():
            o = I.get(e)
            if o is None or v[3] > o[2]: I[e] = (v[0], v[2], v[3], 1.0)
        try:
            for v in (self.veh.known_for(t, now) if self.veh is not None else []):
                ot = self.crew.own_team(v) if self.crew is not None else None
                if ot in (None, 0, t) or not occupied(v): continue
                if v.get("vtype") in INTEL_GUN_VT: w = INTEL_GUN_W
                elif v.get("vtype") in BACKCAP_VTS[:4]: continue   # a plane over a point holds nothing
                else: w = INTEL_TANK_W
                I[("v", v["root"])] = (v["x"], v["z"], now, w)
        except Exception: pass
        for e in [e for e, q in I.items() if now - q[2] > INTEL_S or (isinstance(e, int) and self.health.dead(e))]: I.pop(e)
        W = lambda q: q[3] * (1.0 if now - q[2] <= INTEL_FULL_S else max(INTEL_MIN_W, 1.0 - (1.0 - INTEL_MIN_W) * (now - q[2] - INTEL_FULL_S) / (INTEL_S - INTEL_FULL_S)))
        kn = {c: 0.0 for c in pic}; men = 0.0
        for e, q in I.items():
            w = W(q); men += w / q[3] if q[3] > 0 else 0.0
            if not pic: break
            c = min(pic, key=lambda k: (pic[k]["x"] - q[0]) ** 2 + (pic[k]["z"] - q[1]) ** 2)
            if math.hypot(pic[c]["x"] - q[0], pic[c]["z"] - q[1]) <= INTEL_R: kn[c] += w
        n_e = sum(1 for i, b in self.ctx.bots.items() if b.get("kind") in (1, 2) and self.hits.team.get(i) == 3 - t)
        if self.human is not None and getattr(self.human, "team", None) == 3 - t: n_e += 1
        unk = max(INTEL_UNK_F * n_e, INTEL_ALIVE_F * n_e - men); ob = (self.__dict__.get("_obs") or {}).get(t, {}); foe = [c for c, p in pic.items() if p["owner"] == 3 - t]
        sh = {c: (0.25 if now - ob.get(c, -1e9) < RAID_OBS_S else 1.0) for c in foe}; tot = sum(sh.values())
        for c, p in pic.items(): p["est"] = kn[c] + (unk * (1.0 - INTEL_TRANSIT_F) * sh[c] / max(tot, len(foe)) if c in sh and tot > 0 else 0.0)
        self.__dict__.setdefault("_unk", {})[t] = (unk, men, n_e)
        self.ctx.__dict__.setdefault("cmd_est", {})[t] = {c: p["est"] for c, p in pic.items() if p["owner"] != t}
    def press(self, t, bl):
        """v59z214 PRESS: True while team t bleeds so fast that holding on at home loses the round"""
        tk = getattr(self, "tk", None); st = self.__dict__.setdefault("_press", {}); pv = bool(st.get(t))
        if not PRESS_ON or tk is None or not tk.ready(): on = False; bp = 0.0
        else:
            bp = tk.bleed_pm(t); on = bool(bl) and bp >= (PRESS_OFF_PM if pv else PRESS_PM)
        if on != pv:
            st[t] = on; self.ctx.inc("cmd_press_on" if on else "cmd_press_off")
            self.ctx.log(f"CMD t{t} PRESS {'on' if on else 'off'}: bleeding {bp:.0f} tickets/min" + (f", {tk.tickets(t)} left" if tk is not None and tk.ready() else "") + (" -> one garrison, the other squads attack" if on else ""))
        return on
    def tkpush(self, t):
        """s8t364 TICKET PUSH (rules at TKPUSH_ON): True while team t clearly runs out of tickets first - its minutes left < TKPUSH_F x the enemy's
        (off again above TKPUSH_OFF_F) and a smaller share of its start tickets left"""
        tk = getattr(self, "tk", None); st = self.__dict__.setdefault("_tkp", {}); pv = bool(st.get(t)); on = False; why = "no live tickets"
        try:
            if tk is not None and tk.ready():
                za, ze = tk.ttz(t), tk.ttz(3 - t); fa, fe = tk.frac(t), tk.frac(3 - t)
                on = za < float("inf") and fa is not None and fe is not None and fa < fe and za < (TKPUSH_OFF_F if pv else TKPUSH_F) * ze
                if TICKETCALM_ON and on and not pv and fa >= TKP_BEHIND * fe: on = False; self.ctx.inc("cmd_tkpush_level")   # s8t506 TICKETCALM (1)
                why = f"tickets {tk.tickets(t)} vs {tk.tickets(3 - t)}, run out in {za:.1f} vs {ze:.1f} min"
                if TKHYST_ON and pv and not on:   # s8t369 TKHYST (rules at TKHYST_ON): no off on one noisy estimate
                    ot_ = self.__dict__.setdefault("_tkp_off", {}); t0_ = ot_.setdefault(t, time.time())
                    if fa is not None and fe is not None and fe > 0 and fa < TKP_KEEP_R * fe: on = True; ot_.pop(t, None); self.ctx.inc("cmd_tkpush_keep")
                    elif time.time() - t0_ < TKP_OFF_HOLD_S: on = True; self.ctx.inc("cmd_tkpush_hold")
                    else: ot_.pop(t, None); why += f", off test held {TKP_OFF_HOLD_S:.0f} s"
                elif TKHYST_ON: self.__dict__.setdefault("_tkp_off", {}).pop(t, None)
        except Exception: self.ctx.inc("cmd_tkpush_exc"); on = pv
        if on != pv:
            st[t] = on; self.ctx.inc("cmd_tkpush_on" if on else "cmd_tkpush_off")
            self.ctx.log(f"CMD t{t} TICKET PUSH {'on' if on else 'off'}: {why}" + (" -> PRESS (one garrison at most), all-in on the enemy's last point" if on else ""))
        return on
    def _tickets_min(self, t):
        """v59z214: minutes team t's tickets last at its loss rate (None = unknown)"""
        tk = getattr(self, "tk", None)
        try: r = tk.loss_pm(t) if tk is not None and tk.ready() else 0.0; return tk.tickets(t) / r if r > 1.0 else None
        except Exception: return None

    def _backcap(self, t, now):
        """v59z81: True once an aircraft, landing craft or ship that is not ours has been seen in the vehicle list of this round (kept: wrecks
        respawn); checked every 10 s. No vehicle data -> False. v59z199: the kinds seen are kept in self._bck[t] ('air' / 'sea')."""
        st = self.__dict__.setdefault("_bc", {}); c = st.get(t); kinds = self.__dict__.setdefault("_bck", {}).setdefault(t, set())
        if c and ((c[1] and "air" in kinds) or now - c[0] < 10.0): return c[1]
        ok = False
        try:
            for v in self.veh.v.values():
                if v.get("vtype") not in BACKCAP_VTS: continue
                tm = self.crew.own_team(v) if self.crew is not None else None
                if tm is None: tm = self.veh.vteam(v)
                if tm != t: ok = True; kinds.add("air" if v.get("vtype") in BACKCAP_VTS[:4] else "sea")
        except Exception: ok = bool(c and c[1])
        if ok and not (c and c[1]): self.ctx.log(f"CMD t{t} the enemy has {' + '.join(sorted(kinds))} craft on this map -> isolated own points get garrisons ({'any' if 'air' in kinds else 'only those within %.0f m of the sea' % GARRISON_SEA_M})")
        st[t] = (now, ok); return ok
    def _sea_near(self, c, x, z):
        """v59z199: the point lies within GARRISON_SEA_M of water a landing craft / ship can use (walking-map wet cells); cached per point"""
        sc = self.__dict__.setdefault("_seanear", {})
        if c in sc: return sc[c]
        nv = self.nav; ok = False
        if nv is not None and getattr(nv, "wet", None) is not None:
            for a in range(0, 360, 15):
                ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a)); r = 5.0
                while r <= GARRISON_SEA_M:
                    if nv.is_wet(x + sa * r, z + ca * r): ok = True; break
                    r += 5.0
                if ok: break
        else: ok = True   # no water data: as before (garrison)
        sc[c] = ok
        self.ctx.log(f"CMD point {c}: {'within' if ok else 'more than'} {GARRISON_SEA_M:.0f} m of the sea (landing craft / ships {'can' if ok else 'cannot'} land men at it)")
        return ok

    def _enemy_trans(self, t, now):
        """v59z180: True once a transport plane (air.is_transport: no driver weapon, passenger seats) that is not team t's has been seen this round
        (kept: wrecks respawn); checked every 10 s"""
        st = self.__dict__.setdefault("_etr", {}); c = st.get(t)
        if c and (c[1] or now - c[0] < 10.0): return c[1]
        ok = False
        try:
            air_ = getattr(getattr(self.crew, "naval", None), "air", None) if self.crew is not None else None
            for v in (self.veh.v.values() if air_ is not None else ()):
                if v.get("vtype") not in BACKCAP_VTS or not air_.is_transport(v): continue
                tm = self.crew.own_team(v)
                if tm is None: tm = self.veh.vteam(v)
                if tm not in (t, None, 0): ok = True; break
        except Exception: ok = False
        if ok and not (c and c[1]): self.ctx.log(f"CMD t{t} the enemy has a transport plane -> isolated capturable own points get garrisons (also on maps with uncapturable points)")
        st[t] = (now, ok); return ok

    # ---------- s8t361 BEACHHEAD (facts / rule at BEACHHEAD_ON, switch beachhead) ----------
    def beachhead_cp(self, t, W=None):
        """s8t361 -> the point team t lands for now (its BEACHHEAD: it holds no point and lands from ships / craft), else None (ferry.beach_target).
        s8t369 BHSPLIT: W = the landing craft asking - its source ship's first-wave point while that wave is on"""
        if not BEACHHEAD_ON or not self.active.get(t): return None
        if self.__dict__.get("_bh_rd") is not self.ctx.__dict__.get("rbase"): return None   # s8t361 review (2): a new round's first plan has not picked yet
        c_ = (self.__dict__.get("_bh_cur") or {}).get(t)
        if BHSPLIT_ON and W is not None and c_ is not None:   # s8t369 BHSPLIT (rule at BHSPLIT_ON)
            sp_ = self._bh_split_for(t, W, c_)
            if sp_ is not None: return sp_
        return c_
    def _bh_split_set(self, t, cur, pool, now):
        """s8t369 BHSPLIT -> cur['split'] = {source root: dict(cp, eta, em, walk, wave, t0, name)}: with 2+ source ships, each ship whose own boats reach
        another point BH_SPLIT_S sooner than the beachhead (per-source eta from _bh_score) lands its first wave there (of those, the least own score:
        eta + armour / guns / defenders); an entry whose point is unchanged is kept as it is"""
        ps = (self.__dict__.get("_bh_ps") or {}).get(t) or {}; old = cur.get("split") or {}; sp = {}; main = cur["cp"]
        if len(ps) >= 2:
            for r_, m in ps.items():
                if (old.get(r_) or {}).get("wave") is False: sp[r_] = old[r_]; self.ctx.inc("cmd_bhsplit_keepend"); continue   # s8t369 review BHSPLIT: an ended first wave stays ended (no second one)
                if main not in m: continue
                em = m[main][0]; opts = [c for c in pool if c in m and c != main and m[c][0] <= em - BH_SPLIT_S]
                if not opts: continue
                c = min(opts, key=lambda q: (m[q][1], q)); o_ = old.get(r_)
                if o_ is not None and o_["cp"] == c: sp[r_] = o_; continue
                W_ = self.veh.v.get(r_) if self.veh is not None else None
                sp[r_] = dict(cp=c, eta=m[c][0], em=em, walk=m[c][2], wave=True, t0=now, name=(W_ or {}).get("name") or "?"); self.ctx.inc("cmd_bhsplit_new")
                self._bh_log(f"CMD t{t} BEACHHEAD first wave of {sp[r_]['name']}: lands at {c} (eta {m[c][0]:.0f} s) - {main} would take {em:.0f} s from it; later boats land at {main}")
        cur["split"] = sp
    def _bh_split_tick(self, t, cur, pic, cands, now):
        """s8t369 BHSPLIT: a ship's first wave ends when an own man stands ashore near its point (_bh_ashore), the point is no longer one to take, or
        BH_SPLIT_MAX_S after the beachhead pick - its next boats land at the beachhead"""
        for r_, e in (cur.get("split") or {}).items():
            if not e["wave"]: continue
            why = None
            if e["cp"] not in cands or e["cp"] not in pic: why = "no point to take now"
            elif self._bh_ashore(t, pic[e["cp"]], min(BH_REACH_MAX_M, max(DEF_THREAT_M, e["walk"] + BH_WALK_PAD_M))): why = "ashore"; e["land"] = now
            elif now - cur["t0"] > BH_SPLIT_MAX_S: why = f"{BH_SPLIT_MAX_S:.0f} s gone"
            if why is not None:
                e["wave"] = False; self.ctx.inc("cmd_bhsplit_end")
                self._bh_log(f"CMD t{t} BEACHHEAD first wave of {e['name']} at {e['cp']}: {why} after {now - e['t0']:.0f} s - its next boats land at {cur['cp']}")
    def _bh_split_for(self, t, W, c_):
        """s8t369 BHSPLIT -> the first-wave point of craft W's source ship (the nearest source ship of the plan when W is first asked about), else None"""
        cur = (self.__dict__.get("_bh") or {}).get(t)
        if cur is None or cur.get("cp") != c_ or not cur.get("split") or W.get("root") is None: return None
        ws = cur.setdefault("wsrc", {}); r_ = ws.get(W["root"])
        if r_ is None:
            best = None
            for k_ in (self.__dict__.get("_bh_ps") or {}).get(t) or {}:
                S = self.veh.v.get(k_) if self.veh is not None else None
                if S is None or S.get("x") is None or W.get("x") is None: continue
                d = math.hypot(S["x"] - W["x"], S["z"] - W["z"])
                if best is None or d < best[0]: best = (d, k_)
            if best is None: return None
            r_ = ws[W["root"]] = best[1]
        e = cur["split"].get(r_)
        if e is None or not e["wave"]: return None
        self.ctx.inc("cmd_bhsplit_trip")
        return e["cp"]
    def _bh_split_task(self, t, i):
        """s8t369 BHSPLIT -> the first-wave point for man i on foot ashore within its reach radius of it and nearer it than the beachhead (he landed
        there: he takes it rather than walking to the beachhead), while the beachhead and its split stand and the point is not his team's; else None"""
        cur = (self.__dict__.get("_bh") or {}).get(t)
        if cur is None or not cur.get("split") or cur.get("cp") != (self.__dict__.get("_bh_cur") or {}).get(t) or not self._foot(i): return None
        cpd = self.nav.cps or {}; b = self.ctx.bots.get(i)
        if b is None or b.get("x") is None or cur["cp"] not in cpd: return None
        dm = math.hypot(b["x"] - cpd[cur["cp"]][0], b["z"] - cpd[cur["cp"]][1]); nv = getattr(self.crew, "naval", None) if self.crew is not None else None
        for e in cur["split"].values():
            c = cpd.get(e["cp"])
            if c is None or self.cps.owned_by(e["cp"]) == t: continue
            d = math.hypot(b["x"] - c[0], b["z"] - c[1])
            if d < dm and d <= min(BH_REACH_MAX_M, max(DEF_THREAT_M, e["walk"] + BH_WALK_PAD_M)) and (nv is None or nv.depth(b["x"], b["z"]) <= BH_ASHORE_D):
                self.ctx.inc("cmd_bhsplit_task"); return e["cp"]
        return None
    def _bh_log(self, msg):
        self.ctx.inc("cmd_beachhead_log")
        if self.ctx.rn("cmd_beachhead_log") <= BH_LOG_N: self.ctx.log(msg)
    def _bh_mode(self, t, now):
        """s8t361 -> ([(source vehicle, weight)], '') when team t lands from ships / craft (see BEACHHEAD_ON), else (None, why)"""
        if any(self.cps.owned_by(c) == t for c in (self.nav.cps or {})): return None, "it holds a point"
        nv = getattr(self.crew, "naval", None) if self.crew is not None else None
        if nv is None or getattr(nv, "sea", None) is None or self.veh is None: return None, "no sea data"
        try: from .naval import CRAFT_VT as cv_
        except Exception: cv_ = {"VTLcvp": "lcvp"}
        src, ships, craft = [], [], []
        for v in list(self.veh.v.values()):
            try:
                if v.get("x") is None or not self.veh.alive(v) or self.crew.own_team(v) != t: continue
                if nv.is_ship(v): ships.append(v)
                elif cv_.get(v.get("vtype")) == "lcvp": craft.append(v)
                else: continue
                n_ = len(nv.sd(v).get("spawnpoints") or [])
                if n_ > 0: src.append((v, float(n_)))
            except Exception: continue
        if not src: src = [(v, 1.0) for v in ships]   # no spawn data: every own ship
        if not src: return None, "no own ship / craft with spawn points"
        sp_ = getattr(self, "spawnsel", None); grp = getattr(sp_, "groups", None) or {}
        try: tg_ = sp_._tgroups() if sp_ is not None and hasattr(sp_, "_tgroups") else {}
        except Exception: tg_ = {}
        near_ = [(v["x"], v["z"]) for v in ships + craft]
        for g, q in grp.items():
            if q.get("team") != t or not q.get("ok") or g in (tg_ or {}): continue
            for p in q.get("pts") or ():
                if nv.depth(p[0], p[2]) <= 0.0 and not any(math.hypot(p[0] - a, p[2] - b) < BH_SRC_NEAR_M for a, b in near_):
                    return None, f"spawn group {g} has a point on land ({p[0]:.0f},{p[2]:.0f})"
        return src, ""
    def _bh_threats(self, t, now, pool, pic):
        """s8t361 -> ({point: known crewed enemy tanks / TDs / APCs within BH_ARMOUR_M}, {point: manned enemy guns within BH_GUN_M})"""
        nv = getattr(self.crew, "naval", None); gp, ap = [], []
        try: from .naval import GUN_HOT_W as hot_
        except Exception: hot_ = 3   # (naval.GUN_HOT_W)
        try:
            sg_ = getattr(nv, "shore_guns", None) if nv is not None else None
            for g in ((sg_(t, now) or []) if callable(sg_) else []):
                if (g.get("w") or 0) >= hot_: gp.append((g["x"], g["z"]))
        except Exception: self.ctx.inc("cmd_beachhead_gun_exc")
        try:
            for v in (self.veh.known_for(t, now) if self.veh is not None else []):
                ot = self.crew.own_team(v)
                if ot in (None, 0, t) or not occupied(v) or v.get("x") is None: continue
                vt = v.get("vtype")
                if vt in INTEL_GUN_VT and vt != "VTScoutCar":   # s8t361 review (6): a scout car is no gun
                    if not any(math.hypot(v["x"] - a, v["z"] - b) < BH_GUN_SAME_M for a, b in gp): gp.append((v["x"], v["z"]))
                elif vt not in BACKCAP_VTS and self.crew.role(v) in ("tank", "td", "apc"): ap.append((v["x"], v["z"]))
        except Exception: self.ctx.inc("cmd_beachhead_veh_exc")
        arm = {c: sum(1 for a, b in ap if math.hypot(a - pic[c]["x"], b - pic[c]["z"]) <= BH_ARMOUR_M) for c in pool}
        gun = {c: sum(1 for a, b in gp if math.hypot(a - pic[c]["x"], b - pic[c]["z"]) <= BH_GUN_M) for c in pool}
        return arm, gun
    def _bh_route(self, nv, tpl, sx, sz, bx, bz):
        """s8t361 -> sea route length (m) (sx, sz) -> beach (bx, bz) by naval.route with vehicle tpl's draft; None = no route, -1.0 = failed (not cached)"""
        try:
            pv = dict(tpl); pv["x"], pv["z"] = sx, sz
            rt = nv.route(pv, bx, bz)
        except Exception as e_:
            self.ctx.inc("cmd_beachhead_route_exc")
            if self.ctx.rn("cmd_beachhead_route_exc") <= 3: self.ctx.log(f"CMD BEACHHEAD sea route failed {e_!r}")
            return -1.0
        if not rt: return None
        pts = [(sx, sz)] + [(float(p[0]), float(p[1])) for p in rt] + [(bx, bz)]
        if self._bh_land(nv, pts[-2][0], pts[-2][1], bx, bz):   # s8t361 review (3): the leg added after the route's last (safe) point crosses land - no route to it
            self.ctx.inc("cmd_beachhead_route_land"); return None
        return sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(pts, pts[1:]))
    def _bh_land(self, nv, sx, sz, bx, bz):
        """s8t361: the straight line source -> beach crosses land (sea.bin depth <= 0) before the beach's last 24 m"""
        L = math.hypot(bx - sx, bz - sz); n = int(L / 16.0)
        for k in range(1, n):
            if L * (1.0 - k / n) <= 24.0: break
            if nv.depth(sx + (bx - sx) * k / n, sz + (bz - sz) * k / n) <= 0.0: return True
        return False
    def _bh_tpl(self, t, nv, src):
        """s8t361 -> the vehicle whose draft / clearance the sea routes use: a live own landing craft; s8t361 review (5): none alive -> a stand-in of
        the team's craft (a landing-craft spawner template on its own source ships, else naval.json's first landing craft), else None (the ship)"""
        try: from .naval import CRAFT_VT as cv_
        except Exception: cv_ = {"VTLcvp": "lcvp"}
        for v in list(self.veh.v.values()):
            try:
                if cv_.get(v.get("vtype")) == "lcvp" and self.veh.alive(v) and self.crew.own_team(v) == t: return v
            except Exception: continue
        sh_ = (getattr(nv, "nd", None) or {}).get("ships") or {}; nm_ = None
        for S, _w in src:
            try:
                for sp_ in (nv.sd(S).get("spawners") or []):
                    n_ = str(((sp_.get("tpls") or {}) if isinstance(sp_, dict) else {}).get(str(t)) or "").lower()
                    if n_ and cv_.get((sh_.get(n_) or {}).get("vtype")) == "lcvp": nm_ = n_; break
            except Exception: continue
            if nm_ is not None: break
        if nm_ is None: nm_ = next((n_ for n_ in sorted(sh_) if isinstance(sh_.get(n_), dict) and cv_.get(sh_[n_].get("vtype")) == "lcvp"), None)
        if nm_ is None or not isinstance(sh_.get(nm_), dict): return None
        self.ctx.inc("cmd_beachhead_tpl_stub")
        return dict(name=nm_, vtype=sh_[nm_].get("vtype"), fx=0.0, fz=1.0)   # (no 'y': naval.draft takes the template's keel depth)
    def _bh_cell(self, nv, fe, pv, cx, cz, sx, sz):
        """s8t361 review (3) -> (bx, bz, walk m, approach (x, z)): the first of the BH_CELL_N cheapest shore cells (straight boat / walk time, BH_CELL_SEP_M
        apart) that ferry._pick could land craft pv (standing at the source (sx, sz)) at for the point at (cx, cz); None = none of them"""
        import numpy as np
        try: from .ferry import APPROACH_DEPTH as ad_, BAD_BEACH_R as br_
        except Exception: ad_, br_ = 5.0, 0.0
        sh = fe.shore
        dw = np.sqrt((sh[:, 0] - cx) ** 2 + (sh[:, 1] - cz) ** 2); db = np.sqrt((sh[:, 0] - sx) ** 2 + (sh[:, 1] - sz) ** 2); cand = []
        bad_ = list(getattr(fe, "bad", None) or ())   # (a property: the learned bad beaches)
        for j in np.argsort(dw / BH_FOOT_MS + db / BH_BOAT_MS)[:BH_CELL_SCAN]:
            bx, bz = float(sh[j, 0]), float(sh[j, 1])
            if any(math.hypot(bx - a, bz - b) < BH_CELL_SEP_M for a, b, _w, _a in cand): continue
            if any(math.hypot(bx - q[0], bz - q[1]) < br_ for q in bad_): continue   # = ferry._pick: no bad beach
            aps = []   # (approach, inland ux, uz): the ferry's two directions - toward the boat first, then away from the point
            for ux, uz in ((sx - bx, sz - bz), (bx - cx, bz - cz)):
                L = math.hypot(ux, uz)
                if L <= 1.0: continue
                ux, uz = ux / L, uz / L; app = None
                for s in range(8, 400, 8):
                    if nv.depth(bx + ux * s, bz + uz * s) >= ad_ + 1.0: app = (bx + ux * s, bz + uz * s); break
                if app is None: continue
                sp = nv.safe_point(pv, app[0], app[1])
                if sp is not None: aps.append((sp, ux, uz))
            cand.append((bx, bz, float(dw[j]), aps))
            if len(cand) >= BH_CELL_N: break
        gen_ = getattr(fe, "gentle", None)
        for deep_, free_ in ((None, None), (0.3, 8.0)):   # = ferry.pick_beach: the deep run first, then the s8t41-43 rule
            for bx, bz, walk, aps in cand:
                for sp, ux, uz in aps:
                    if not fe.run_ok(sp, (bx, bz), deep_, free_): continue
                    if callable(gen_) and not gen_(bx, bz, -ux, -uz): continue   # = ferry._pick: no quay / cliff
                    if getattr(fe, "reef_better", None) is not None:   # s8t506 REEFCOST (rule at ferry.REEFCOST_ON): = ferry.pick_beach
                        try: r_ = fe.reef_better(dict(pv, x=sx, z=sz, root=pv.get("root")), dict(cp=None, beach=(bx, bz), app=sp), (cx, cz), walk=False); b_ = r_["beach"]; return b_[0], b_[1], math.hypot(b_[0] - cx, b_[1] - cz), r_["app"]
                        except Exception: self.ctx.inc("ferry_reef_exc")
                    return bx, bz, walk, sp
        return None
    def _bh_trips(self, t, cp):
        """s8t361 review (4) -> own landing-craft trips under way for point cp with men aboard (naval.ferry.st: team t, beach cp, phase BH_TRIP_PH)"""
        fe = getattr(getattr(self.crew, "naval", None), "ferry", None) if self.crew is not None else None; n = 0
        for r_, q in list((getattr(fe, "st", None) or {}).items()):
            if not isinstance(q, dict) or q.get("team") != t or q.get("phase") not in BH_TRIP_PH or (q.get("beach") or {}).get("cp") != cp: continue
            W = self.veh.v.get(r_) if self.veh is not None else None
            if W is not None and self.veh.alive(W) and (W.get("crew") or []): n += 1
        return n
    def _bh_ashore(self, t, p, R):
        """s8t361 review (4) -> True when an own man on foot stands ashore (sea.bin depth <= BH_ASHORE_D: not on a deck at sea) within R m of point p"""
        nv = getattr(self.crew, "naval", None) if self.crew is not None else None
        for i in self._roster(t):
            if not self._foot(i): continue
            b = self.ctx.bots[i]
            if math.hypot(b["x"] - p["x"], b["z"] - p["z"]) <= R and (nv is None or nv.depth(b["x"], b["z"]) <= BH_ASHORE_D): return True
        return False
    def _bh_score(self, t, now, pic, pool, src):
        """s8t361 -> ({point: score s}, {point: (eta s, armour, guns, defenders est, longest walk m)}, provisional = a boat leg not measured yet)"""
        nv = self.crew.naval; fe = getattr(nv, "ferry", None); sh = getattr(fe, "shore", None) if fe is not None else None
        tpl = self._bh_tpl(t, nv, src)   # an own landing craft (s8t361 review (5): else a stand-in): its draft / clearance for the sea routes
        tk_ = (tpl.get("name") or "?").lower() if tpl is not None else None
        fs_ = sh is not None and len(sh) > 0 and callable(getattr(fe, "run_ok", None)) and callable(getattr(nv, "safe_point", None))   # s8t361 review (3)
        rc = self.__dict__.setdefault("_bh_rt", {}); t0 = time.perf_counter(); nr = 0; prov = False
        if len(rc) > 400:
            for k in [k for k, e in rc.items() if now - e[0] > BH_ROUTE_KEEP_S]: rc.pop(k)
        arm, gun = self._bh_threats(t, now, pool, pic); sc, det = {}, {}
        ps_ = {} if BHSPLIT_ON else None   # s8t369 BHSPLIT: per source ship {point: (eta s, score s, walk m)}
        if BHSPLIT_ON: self.__dict__.setdefault("_bh_ps", {})[t] = ps_
        for c in pool:
            cx, cz = pic[c]["x"], pic[c]["z"]; tot = 0.0; ws = 0.0; wmax = 0.0
            pen_ = BH_ARMOUR_S * arm[c] + BH_GUN_S * gun[c] + BH_EST_S * float(pic[c].get("est", pic[c].get("enemy", 0.0)) or 0.0)
            for S, w in src:
                sx, sz = float(S["x"]), float(S["z"])
                if sh is not None and len(sh):
                    dw = ((sh[:, 0] - cx) ** 2 + (sh[:, 1] - cz) ** 2) ** 0.5; db = ((sh[:, 0] - sx) ** 2 + (sh[:, 1] - sz) ** 2) ** 0.5
                    j = int((dw / BH_FOOT_MS + db / BH_BOAT_MS).argmin()); bx, bz, walk = float(sh[j, 0]), float(sh[j, 1]), float(dw[j])
                else: bx, bz, walk = cx, cz, 0.0
                k = (c, int(sx // BH_SRC_CELL_M), int(sz // BH_SRC_CELL_M), tk_ if tk_ is not None else (S.get("name") or "?").lower()); e = rc.get(k)   # s8t361 review: per point / source cell / template
                if e is not None and now - e[0] > BH_ROUTE_KEEP_S: e = None
                if e is None and (nr == 0 or time.perf_counter() - t0 < BH_ROUTE_BUDGET_S):
                    tv_ = tpl if tpl is not None else S; nr += 1; cl_ = False   # (False: the cheapest cell - a ferry without the landing tests)
                    if fs_:   # s8t361 review (3): the shore cell the ferry could land at, the route to its approach point + the run
                        pv_ = dict(tv_); pv_["x"], pv_["z"] = sx, sz
                        try: cl_ = self._bh_cell(nv, fe, pv_, cx, cz, sx, sz)
                        except Exception as e_:
                            cl_ = False; self.ctx.inc("cmd_beachhead_cell_exc")
                            if self.ctx.rn("cmd_beachhead_cell_exc") <= 3: self.ctx.log(f"CMD BEACHHEAD shore cell test failed {e_!r} - the cheapest cell")
                    if cl_ is None: self.ctx.inc("cmd_beachhead_nobeach"); e = rc[k] = (now, None, bx, bz, walk)
                    elif cl_ is not False:
                        bx, bz, walk, ap_ = cl_
                        L_ = self._bh_route(nv, tv_, sx, sz, ap_[0], ap_[1]); self.ctx.inc("cmd_beachhead_route")
                        if L_ is None or L_ >= 0.0: e = rc[k] = (now, None if L_ is None else L_ + math.hypot(bx - ap_[0], bz - ap_[1]), bx, bz, walk)
                    else:
                        L_ = self._bh_route(nv, tv_, sx, sz, bx, bz); self.ctx.inc("cmd_beachhead_route")
                        if L_ is None or L_ >= 0.0: e = rc[k] = (now, L_, bx, bz, walk)
                if e is not None: bx, bz, walk = e[2], e[3], e[4]
                st_ = math.hypot(bx - sx, bz - sz)
                if e is None: prov = True; L = st_ * (BH_LAND_F if self._bh_land(nv, sx, sz, bx, bz) else 1.0)
                elif e[1] is None: L = st_ * BH_NOROUTE_F
                else: L = e[1]
                tot += w * (L / BH_BOAT_MS + walk / BH_FOOT_MS); ws += w; wmax = max(wmax, walk)
                if ps_ is not None and S.get("root") is not None: e_s = L / BH_BOAT_MS + walk / BH_FOOT_MS; ps_.setdefault(S["root"], {})[c] = (e_s, e_s + pen_, walk)   # s8t369 BHSPLIT
            eta = tot / ws if ws > 0 else 0.0
            est_ = float(pic[c].get("est", pic[c].get("enemy", 0.0)) or 0.0)   # s8t361 review (1): the believed defenders of the point
            sc[c] = eta + BH_ARMOUR_S * arm[c] + BH_GUN_S * gun[c] + BH_EST_S * est_; det[c] = (eta, arm[c], gun[c], est_, wmax)
        return sc, det, prov
    def _beachhead(self, t, now, pic, cands):
        """s8t361 BEACHHEAD (rule at BEACHHEAD_ON) -> the one point team t lands for, or None (the old rules); cands = the points it can take"""
        rd_ = self.ctx.__dict__.get("rbase")   # s8t361 review (2): roundsum puts a new dict here at each round start - a new round starts afresh
        if self.__dict__.get("_bh_rd") is not rd_:
            self._bh_rd = rd_; o_ = {k: self.__dict__.pop(k, None) or {} for k in ("_bh", "_bh_ban", "_bh_cur")}   # (the sea-route cache stays)
            pk_ = {t_: q.get("cp") for t_, q in o_["_bh"].items()}; nb_ = sum(len(b_) for b_ in o_["_bh_ban"].values())
            if pk_ or nb_:
                self.ctx.inc("cmd_beachhead_round")
                self._bh_log(f"CMD BEACHHEAD new round: picks {', '.join(f't{t_} {c_}' for t_, c_ in sorted(pk_.items())) or '-'} and {nb_} bars cleared")
        st = self.__dict__.setdefault("_bh", {}); ban = self.__dict__.setdefault("_bh_ban", {}).setdefault(t, {})
        src, why0 = self._bh_mode(t, now) if cands else (None, "no point to take")
        cur = st.get(t)
        if src is None:
            if cur is not None:
                st.pop(t, None); self.ctx.inc("cmd_beachhead_off")
                self._bh_log(f"CMD t{t} BEACHHEAD off ({cur['cp']} for {now - cur['t0']:.0f} s): {why0} - the old rules")
            return None
        D = self.ctx.stats.get(f"deaths_team{t}", 0); drop_ = None
        if cur is not None and cur["cp"] not in cands: drop_ = f"{cur['cp']} is no point to take now"
        elif cur is not None:
            if (pic.get(cur["cp"]) or {}).get("friend", 0) > 0: cur["reach"] = now
            n_ = max(1, sum(len(q["members"]) for q in self.sq[t].values())); dd = D - cur["d0"]
            R_ = min(BH_REACH_MAX_M, max(DEF_THREAT_M, float(cur.get("walk") or 0.0) + BH_WALK_PAD_M))   # s8t361 review (4): men ashore by the beach / boats on the way count
            try:
                if cur["cp"] in pic and self._bh_ashore(t, pic[cur["cp"]], R_):
                    cur["reach"] = now
                    if cur.get("land") is None:
                        cur["land"] = now; self.ctx.inc("cmd_beachhead_land")
                        self._bh_log(f"CMD t{t} BEACHHEAD {cur['cp']}: first man ashore within {R_:.0f} m of it {now - cur['t0']:.0f} s after the pick - the {BH_FAIL_S:.0f} s fail clock starts")
                elif cur.get("land") is None and dd < n_ and self._bh_trips(t, cur["cp"]) > 0:
                    cur["reach"] = now; self.ctx.inc("cmd_beachhead_trip_reach")
            except Exception as e_:
                self.ctx.inc("cmd_beachhead_reach_exc")
                if self.ctx.rn("cmd_beachhead_reach_exc") <= 3: self.ctx.log(f"CMD t{t} BEACHHEAD reach test failed {e_!r}")
            if BHSPLIT_ON and cur.get("split"):   # s8t369 BHSPLIT (rule at BHSPLIT_ON): a ship's first wave ends once ashore / timed out
                try: self._bh_split_tick(t, cur, pic, cands, now)
                except Exception as e_:
                    self.ctx.inc("cmd_bhsplit_exc")
                    if self.ctx.rn("cmd_bhsplit_exc") <= 3: self.ctx.log(f"CMD t{t} BEACHHEAD split test failed {e_!r}")
            if cur["prov"] and now - cur.get("p0", cur["t0"]) >= BH_PROV_S:   # (p0: the first provisional pick - provisional changes do not extend it)
                cur["prov"] = False; self.ctx.inc("cmd_beachhead_fixed")
                self._bh_log(f"CMD t{t} BEACHHEAD {cur['cp']} fixed after {now - cur.get('p0', cur['t0']):.0f} s (sea routes not all measured) - kept until held or failed")
            if not cur["prov"]:
                f0_ = cur["land"] if cur.get("land") is not None else cur["t0"]   # s8t361 review (4): the fail clock from the first man ashore
                if now - cur["t0"] >= BH_MIN_S and now - cur["reach"] >= BH_REACH_S and (now - f0_ >= BH_FAIL_S or dd >= n_):
                    ban[cur["cp"]] = now; self.ctx.inc("cmd_beachhead_fail")
                    drop_ = (f"{cur['cp']} failed after {now - cur['t0']:.0f} s - no man ashore within {R_:.0f} m of it (nor a boat on the way) for {now - cur['reach']:.0f} s, "
                             f"{dd} deaths (team {n_} men){'' if cur.get('land') is None else ', first man ashore %.0f s ago' % (now - cur['land'])}, barred {BH_BAN_S:.0f} s")
                else:
                    self.ctx.inc("cmd_beachhead_keep"); return cur["cp"]
        old_ = cur["cp"] if cur is not None else None
        if drop_ is not None: st.pop(t, None); cur = None
        live_ = {c for c, x in ban.items() if now - x < BH_BAN_S}
        pool = [c for c in cands if c not in live_] or list(cands)
        sc, det, prov = self._bh_score(t, now, pic, pool, src)
        best = min(pool, key=lambda c: (sc[c], c))
        if cur is not None and cur["cp"] in sc and sc[cur["cp"]] <= sc[best] + BH_BETTER_S:   # a provisional pick stays unless another is clearly better
            if cur["prov"] and not prov:
                cur["prov"] = False; self.ctx.inc("cmd_beachhead_fixed")
                self._bh_log(f"CMD t{t} BEACHHEAD {cur['cp']} fixed (every sea route measured: " + "; ".join(f"{c} {sc[c]:.0f}" for c in sorted(pool, key=lambda c: (sc[c], c))) + ") - kept until held or failed")
            cur["walk"] = det[cur["cp"]][4]   # s8t361 review (4): the walk of the cells measured now
            if BHSPLIT_ON: self._bh_split_set(t, cur, pool, now)   # s8t369 BHSPLIT
            return cur["cp"]
        st[t] = dict(cp=best, t0=now, d0=D, reach=now, prov=prov, p0=cur.get("p0", cur["t0"]) if cur is not None else now, walk=det[best][4]); self.ctx.inc("cmd_beachhead_new")
        if BHSPLIT_ON: self._bh_split_set(t, st[t], pool, now)   # s8t369 BHSPLIT
        self._bh_log(f"CMD t{t} BEACHHEAD {best} ({'new' if old_ is None else 'was ' + old_}{', provisional' if prov else ''}{' - ' + drop_ if drop_ else ''}): "
                     f"eta {det[best][0]:.0f} s, armour {det[best][1]}, manned guns {det[best][2]}, defenders ~{det[best][3]:.1f} | "
                     + "; ".join(f"{c} {det[c][0]:.0f} s a{det[c][1]} g{det[c][2]} e{det[c][3]:.1f} = {sc[c]:.0f}" for c in sorted(pool, key=lambda c: (sc[c], c)))
                     + " | from " + ", ".join(f"{S.get('name')} ({S['x']:.0f},{S['z']:.0f}) x{w:.0f}" for S, w in src)
                     + (f" | barred {', '.join(sorted(live_))}" if live_ else "") + " -> main effort, every free squad, the boats land for it")
        if self.chat_on and self.human is not None and getattr(self.human, "team", None) == t: self.chatq.append((None, t, f"Commander: land at {best}"))
        return best

    def _plan(self, t, now, why="periodic"):
        self.t_plan[t] = now; self._maintain(t, now); S = self.sq[t]
        pic = self._picture(t, now); self.pic[t] = pic or {}
        if not pic: self.active[t] = False; return
        self.active[t] = True
        only = getattr(self.ctx, "cp_only", None) or {}   # v59z41: point -> the only team that can take it (Iwo sandBase: US)
        att = [c for c, p in pic.items() if p["owner"] != t and only.get(c) in (None, 0, t)]
        sieg = [c for c in pic if self.is_siege(t, c)]   # v59z48 attack_uncap: one squad presses the enemy's own point from vantage positions
        # v59z199 (USER Omaha Charlie test 2: the Axis should hold the bunkers 'overlooking the beach to prevent the allies from capturing the beach point
        # and getting off the beach'. FACT [V s8t291 log]: 'CMD t1 siege positions for beach: (1017,1081) ... (992,1128)' - an Axis squad walked down
        # to the beach (HOLDSPOT (987,1068)) while west_bunker / east_bunker, 112 / 115 m from the beach point, held 1 man each): no siege of an
        # enemy-only point that an own capturable point stands within SIEGE_OWN_NEAR_M of - defending that point covers it [D]
        if sieg:
            caps_ = set(self.capturable())
            near_own_ = {c: [o for o, p in pic.items() if p["owner"] == t and o in caps_ and only.get(o) in (None, 0, 3 - t)
                             and math.hypot(p["x"] - pic[c]["x"], p["z"] - pic[c]["z"]) < SIEGE_OWN_NEAR_M] for c in sieg}
            for c, no_ in near_own_.items():
                if no_:
                    sieg.remove(c); self.ctx.inc("cmd_siege_covered")
                    if self.__dict__.setdefault("_sc_log", {}).get((t, c)) != tuple(no_):
                        self._sc_log[(t, c)] = tuple(no_); self.ctx.log(f"CMD t{t} no siege of {c}: own {', '.join(no_)} within {SIEGE_OWN_NEAR_M:.0f} m - holding it covers {c}")
        dfd = [c for c, p in pic.items() if p["owner"] == t and only.get(c) in (None, 0, 3 - t)]   # own points the enemy can take (safe ones need no squad)
        prio, need = {}, {}
        atk_ = self.attacker(t, now, pic, att, sieg)   # v59z145
        bh_ = None   # s8t361 BEACHHEAD (rule at BEACHHEAD_ON): the one landing objective of a team that holds no point and lands from ships / craft
        if BEACHHEAD_ON:
            try: bh_ = self._beachhead(t, now, pic, [c for c in att if c not in sieg])
            except Exception as e_:
                bh_ = None; self.ctx.inc("cmd_beachhead_exc")
                if self.ctx.rn("cmd_beachhead_exc") <= 3: self.ctx.log(f"CMD t{t} BEACHHEAD failed {e_!r} - the old rules")
            self.__dict__.setdefault("_bh_cur", {})[t] = bh_
        if bh_ is not None: self.__dict__.setdefault("_bh_ever", set()).add(t)
        self.ctx.__dict__.setdefault("cmd_atk", {})[t] = bool(atk_)   # s8t490 TDFRONT (crew.py)
        # s8t490 KZATTACK (soak round 12-21 03:03 FH Foy [V]: 151 of 220 Allied dead in one 40 x 40 m patch, the Allies 'ATTACKER' - their kill zones did not count): only an attacker that lands from the sea goes without them
        self.ctx.__dict__.setdefault("kz_off", {})[t] = bool(atk_) and (not KZATTACK_ON or t in self.__dict__.get("_bh_ever", ()))   # v59z214 (killzone.py)
        gat_ = self._gated(t, pic, [c for c in att if c not in sieg]) if bh_ is None else {}   # s8t490 CMDFRONT (rules in cmdfront.py): the points behind another enemy point
        lost_ = self.__dict__.setdefault("_lost", {1: {}, 2: {}}); po_ = self.__dict__.setdefault("_prev_own", {1: {}, 2: {}})   # v59z60 counterattack memory
        for c, p in pic.items():
            if po_[t].get(c) == t and p["owner"] != t: lost_[t][c] = now; self.ctx.log(f"CMD t{t} LOST {c} - counterattack for {COUNTER_S:.0f} s")
            po_[t][c] = p["owner"]
        fm_ = getattr(self, "fm", None)   # v59z47 cmdaxes: a stalled attack point goes to the back of the order (the squads take another point = a flank)
        for r, c in enumerate(sorted(att, key=lambda c: (c in gat_, bool(fm_ and fm_.stalled(t, c, now)), pic[c]["d_own"]))):   # attack: nearest to our holdings first; need = squads it takes
            prio[c] = ATT_PRIO[min(r, len(ATT_PRIO) - 1)] * self._k(t, "att_w", 1.0) * (self.learn.att_mul(t, c) if self.learn else 1.0); need[c] = 1.0 + pic[c]["enemy"] / ENEMY_PER_SQUAD
            hs_ = self.__dict__.get("hstrat")   # v59z86: the points the human players capture (first) weigh more (brainlib/hstrat.py)
            if hs_ is not None:
                m_ = hs_.att_mul(t, c); prio[c] *= m_
                if m_ > 1.0:
                    self.ctx.inc("cmd_player_point")
                    if self.__dict__.setdefault("_hs_log", {}).get((t, c)) != round(m_, 2): self._hs_log[(t, c)] = round(m_, 2); self.ctx.log(f"CMD t{t} PLAYER POINT {c}: attack priority x{m_:.2f} (the players' captures of this team)")
        wm_ = {}   # v59z214 WEAK POINTS
        for c in att:
            wm_[c] = max(WEAK_MIN, min(WEAK_MAX, WEAK_A - WEAK_B * pic[c]["est"])) if (WEAK_ON and not atk_ and c not in sieg) else 1.0
            if wm_[c] != 1.0: prio[c] *= wm_[c]; need[c] = max(1.0, min(WEAK_NEED_MAX, WEAK_NEED_F * pic[c]["est"] / ENEMY_PER_SQUAD)); self.ctx.inc("cmd_weak")
        for c in att:   # v59z60 COUNTERATTACK on a point lost recently
            if now - lost_[t].get(c, -1e9) < COUNTER_S: prio[c] += COUNTER_PRIO * min(1.0, wm_[c]); need[c] = max(need[c], COUNTER_NEED); self.ctx.inc("cmd_counter")
        if ARMOUR_PUSH_ON and self.veh is not None and self.crew is not None:
            # v59z84 (USER s8t156: the infantry 'could have followed in the tanks more aggressively as the tanks pushed on the points'; FACTS in
            # tactics._push): an attack point with an own crewed tank / TD within ARMOUR_PUSH_M is worth ARMOUR_PUSH_PRIO more and takes
            # ARMOUR_PUSH_NEED squads - the infantry goes where the armour is breaking in [D]
            for c in att:
                tk_ = None
                for v in self.veh.v.values():
                    try:
                        if not occupied(v) or not self.veh.alive(v) or self.crew.own_team(v) != t or self.crew.role(v) not in ("tank", "td"): continue
                    except Exception: continue
                    d_ = math.hypot(v["x"] - pic[c]["x"], v["z"] - pic[c]["z"])
                    if d_ <= ARMOUR_PUSH_M and (tk_ is None or d_ < tk_[0]): tk_ = (d_, v)
                if tk_ is None: continue
                if wm_.get(c, 1.0) < 0.7: self.ctx.inc("cmd_armour_push_strong"); continue   # v59z214: no infantry after a tank into the enemy's strongest point
                prio[c] += ARMOUR_PUSH_PRIO; need[c] = max(need[c], ARMOUR_PUSH_NEED); self.ctx.inc("cmd_armour_push")
                lg_ = self.__dict__.setdefault("_ap_log", {})
                if now - lg_.get((t, c), -1e9) > 60.0 and self.ctx.stats.get("cmd_armour_push_log", 0) < 80:
                    lg_[(t, c)] = now; self.ctx.inc("cmd_armour_push_log")
                    self.ctx.log(f"CMD t{t} ARMOUR PUSH on {c}: own {tk_[1].get('name')} {tk_[0]:.0f} m from it -> prio {prio[c]:.2f}, {need[c]:.0f} squads")
        bl_ = self.bleeding(t)   # v59z52 ticket-bleed proxy: fewer points than the enemy -> attacks weigh more (USER s8t97: bleed should encourage aggressive pushes)
        tkp_ = TKPUSH_ON and self.tkpush(t)   # s8t364 TICKET PUSH (rules at TKPUSH_ON)
        td_ = getattr(self, "td", None); tw_ = None   # s8t496 TICKETDRIVE (rules at brainlib/ticketdrive.py)
        press_ = (self.press(t, bl_) or tkp_ or (td_ is not None and td_.haste(t) >= 0.6)) and not atk_   # v59z214; s8t364: also while the tickets run out first
        if td_ is not None and bh_ is None: tw_ = td_.weigh(t, prio, [c for c in att if c not in sieg and c not in gat_])   # the points that stop / start a bleed
        if bl_:
            for c in att: prio[c] *= BLEED_ATT_F
            # v59z55 BLEED FOCUS (USER s8t107 '1-5 at once', #1 the US attack). FACT [V overnight s8t105, TICKETS vs points held, r2 / r3]: the US lost
            # ~55-60 tickets/min while holding 0-1 points and ~1/min once it held 2+ (r2: JP 1-2 points / US 3-4 points, 141 readings); in the losing
            # round r3 the US squads were split over all 5 points (attack BUNKERS 9x, sandBase 9x, midbase 4x, BigBASE 5x, TopBASE 3x) and sandBase
            # stayed neutral for 9 of 13 min: a bleeding team concentrates on its FOCUS_N best attack points (the rest x FOCUS_REST_F) [D; knob focus_n]
            fn_ = int(round(self._k(t, "focus_n", FOCUS_N)))
            if fn_ >= 1 and len(att) > fn_ and bh_ is None:   # s8t361 BEACHHEAD: the beachhead replaces the focus
                top_ = sorted((c for c in att if c not in gat_), key=lambda c: -prio[c])[:fn_]
                for c in att:
                    if c not in top_: prio[c] *= FOCUS_REST_F
                if self.__dict__.setdefault("_focus_log", {}).get(t) != tuple(top_):
                    self._focus_log[t] = tuple(top_); self.ctx.inc("cmd_bleed_focus"); self.ctx.log(f"CMD t{t} BLEED FOCUS on {', '.join(top_)} (other attack points x{FOCUS_REST_F})")
        for c in gat_: prio[c] = _CF.GATED_PRIO; need[c] = 0.0   # s8t490 CMDFRONT
        mn_ = self.__dict__.setdefault("_main", {}); main_ = None   # v59z214 MAIN EFFORT
        ac_ = [c for c in att if c not in sieg and c not in gat_]
        if bh_ is not None and bh_ in ac_:   # s8t361 BEACHHEAD: the landing objective is the main effort (also for the ATTACKER posture)
            pmax_ = max(prio[c] for c in ac_)
            for c in ac_:
                if c != bh_: prio[c] *= BH_REST_F
            prio[bh_] = pmax_; main_ = bh_
            if mn_.get(t) is None or mn_[t][0] != bh_: mn_[t] = (bh_, now); self.ctx.inc("cmd_main_new"); self.ctx.inc("cmd_beachhead_main")
        elif MAIN_ON and (bl_ or tw_) and not atk_ and len(ac_) >= 2:
            sqs_ = [q for q in S.values() if q["members"]]; refs_ = [r for r in (self._ref(q) for q in sqs_) if r]
            foot_n_ = sum(1 for q in sqs_ for m in q["members"] if self._foot(m)); A_ = max(3.0, MAIN_SHARE * foot_n_)
            tm_ = self._tickets_min(t); md_ = MAIN_DIST_M if tm_ is None else max(400.0, min(MAIN_DIST_M, RAID_MPS * 60.0 * tm_))
            def _msc(c):
                ds_ = sorted(d for d in (self.nav.dist(c, r[0], r[1]) for r in refs_) if d is not None)
                if not ds_: return -9.0
                d_ = ds_[min(len(ds_) - 1, len(ds_) // 2)]   # the middle squad's walk
                return A_ / (A_ + WEAK_NEED_F * pic[c]["est"]) - d_ / md_ - (0.25 if fm_ and fm_.stalled(t, c, now) else 0.0) + (0.3 if tw_ and c in tw_[1] else 0.0)   # s8t496
            sc_ = {c: _msc(c) for c in ac_}; main_ = max(ac_, key=lambda c: sc_[c]); o_ = mn_.get(t)
            if o_ is not None and o_[0] in ac_ and o_[0] != main_ and (now - o_[1] < MAIN_KEEP_S or sc_[main_] < sc_[o_[0]] + MAIN_BETTER) and sc_[o_[0]] > -9.0: main_ = o_[0]
            if sc_[main_] <= -9.0: main_ = None
            elif o_ is None or o_[0] != main_:
                mn_[t] = (main_, now); self.ctx.inc("cmd_main_new")
                self.ctx.log(f"CMD t{t} MAIN EFFORT {main_}: " + ", ".join(f"{c} est {pic[c]['est']:.1f} known {pic[c]['enemy_w']:.0f} score {sc_[c]:+.2f}" for c in sorted(ac_, key=lambda c: -sc_[c]))
                             + f" | {foot_n_} men on foot, {self._unk[t][0] if t in self.__dict__.get('_unk', {}) else 0:.0f} of {self._unk[t][2] if t in self.__dict__.get('_unk', {}) else 0} enemies not placed")
                if self.chat_on and self.human is not None and self.human.team == t: self.chatq.append((None, t, f"Commander: main attack on {main_}"))
        if main_ is None: mn_.pop(t, None)
        self.ctx.__dict__.setdefault("cmd_main", {})[t] = main_
        if main_ is not None: prio[main_] = max(prio[c] for c in ac_) + MAIN_PRIO
        raid_ = None   # v59z197: the flank point when no known enemy is near it (RAID_ON)
        if att and len(att) >= 2 and len([q for q in S.values() if q["members"]]) >= FLANK_MIN_SQ and bh_ is None:   # s8t361 BEACHHEAD: no flank / raid while landing
            # v59z52 FLANK (USER s8t97: 'Do commanders consider flanks? I just took the airfield unopposed and broke the stalemate'. FACT [V s8t97]: US
            # squads attacked BUNKERS / midbase (ATT_PRIO by distance rank: the airfield ranked 3rd-4th = prio 0.25-0.5) while the player took
            # BigBASE alone): the enemy point with the fewest known defenders (within DEF_THREAT_M) - not the nearest one - gets at least
            # FLANK_F x the top attack value and one squad [D; doctrine knob flank_w]
            main = max(att, key=lambda c: prio[c])
            cand = [c for c in att if c != main and c not in gat_]
            f = None if not cand else min(cand, key=lambda c: (round(pic[c]["est"]), pic[c]["d_own"])) if WEAK_ON and not atk_ else min(cand, key=lambda c: (pic[c]["enemy_w"], pic[c]["d_own"]))
            s9_ = td_.stale if td_ is not None else 0.0   # s8t496 STALEMATE
            if f is not None and (s9_ > 0 or pic[f]["enemy_w"] < pic[main]["enemy_w"] or pic[main]["enemy_w"] >= FLANK_MAIN_W or (WEAK_ON and not atk_ and pic[f]["est"] < pic[main]["est"])):
                prio[f] = max(prio[f], prio[main] * self._k(t, "flank_w", FLANK_F)); need[f] = min(need[f], 1.0)
                if s9_ >= 0.7 and len([q for q in S.values() if q["members"]]) >= 5: need[f] = 2.0; self.ctx.inc("tdrive_flank2")   # s8t496: a second squad goes round
                if RAID_ON and (pic[f]["enemy_w"] <= 0 or (WEAK_ON and not atk_ and pic[f]["est"] <= RAID_EST)):
                    if now - (self.__dict__.get("_obs") or {}).get(t, {}).get(f, -1e9) < RAID_OBS_S: raid_ = f
                    elif WEAK_ON and not atk_ and pic[f]["est"] <= RAID_EST: raid_ = f; self.ctx.inc("cmd_raid_est")   # v59z214: nobody looked, but most of the enemy is accounted for elsewhere
                    else: self.ctx.inc("cmd_raid_unseen")
                if self.__dict__.setdefault("_flank_log", {}).get(t) != f:
                    self._flank_log[t] = f; self.ctx.inc("cmd_flank")
                    self.ctx.log(f"CMD t{t} FLANK {f}: {pic[f]['enemy_w']:.0f} known enemies near it vs {pic[main]['enemy_w']:.0f} at {main} -> prio {prio[f]:.2f}, 1 squad")
        flk_ = None   # s8t497 FLANKKEEP: the point one squad goes round to
        if gat_:   # s8t490 CMDFRONT: everybody on the points in the way, one squad round them
            nsq_ = len([q for q in S.values() if q["members"]]); fr_ = [c for c in ac_ if pic[c]["owner"] == 3 - t]; fl_ = None if raid_ is not None else self.front.flank(t, now, nsq_)
            if fl_ is not None and fr_:
                prio[fl_] = max(prio[c] for c in fr_) * self._k(t, "flank_w", FLANK_F); need[fl_] = 1.0; self.ctx.inc("cmd_front_flank"); flk_ = fl_
                if pic[fl_]["enemy_w"] < RAID_DROP_N: raid_ = fl_
            if len(fr_) == 1: need[fr_[0]] = max(need[fr_[0]], float(nsq_ - (1 if fl_ is not None else 0))); self.ctx.inc("cmd_front_all")
        for c in sieg:   # v59z48: a siege takes UNCAP_NEED squads at the doctrine's priority (learned per point like an attack)
            prio[c] = self._k(t, "uncap_prio", UNCAP_PRIO) * (self.learn.att_mul(t, c) if self.learn else 1.0); need[c] = UNCAP_NEED
        att = att + sieg
        fmin = min((pic[c]["d_en"] for c in dfd), default=0.0)
        # v59z59 (USER s8t115: 'Japanese left their flanks largely undefended - you'll see how easy it was for me to take the airfield and the mountain'.
        # FACT [V s8t115 CMD t1 picture every 3 min]: TopBASE 'own f0/e0' all round, BigBASE f0-3; all 5 squads on BUNKERS / midbase; the player
        # took BigBASE (187 s) and TopBASE (645 s), a bot paratrooper landed 23-90 m from TopBASE): REAR GARRISONS - with more squads than own
        # points to defend, the quiet rear points farthest from the other own points (isolated: a flank, a summit, an airfield) get one squad each,
        # at most (squads - points to defend), at GARRISON_PRIO [D]
        n_sq_ = len([q for q in S.values() if q["members"]]); gar_ = set()
        # v59z80 (USER Iwo test s8t150: 'I again rode straight in and captured the airfield with a Sherman with practically no resistance. Mt
        # Suribachi was also easy to capture by simply dropping in by parachute as no bots covered the rear lines'. FACTS [V s8t150 CMD t1]: 49 task
        # lines - BUNKERS 36, midbase 7, BigBASE 2 (22:31:46 / :51, both gone to 'reinforce BUNKERS' by 22:32:21: garrison value 1.2 - walk / norm
        # against 1.4 at a threatened front point with need 3.5-5.5), TopBASE 0; the BigBASE 'defence position' was (934,1074), 229 m from the
        # airfield toward the beach; BigBASE fell 22:35:52, TopBASE 22:37:43. The v59z59 garrison only existed with more squads than own points
        # (5 squads, 4 points = one) and lost every re-plan): an isolated own point (see below) gets a garrison whether quiet or not, each one as long as GARRISON_FRONT_SHARE of the squads (at least GARRISON_FRONT_MIN) stay for the front, the garrison squad is assigned BEFORE the others and
        # is not counted for the front's needs, and it holds ON its point (def_pos: no vantage position toward the front) [D]
        # (sim: 'rear by the distance to the enemy side' named midbase and not TopBASE - on an island the enemy side is all around): the points to
        # garrison are the ISOLATED own points, GARRISON_ISO_M or more from the nearest other own point (Iwo: BigBASE 250 m+, TopBASE 296 m;
        # BUNKERS / midbase 84 m apart cover each other), the most isolated first
        def _iso(c): return min((math.hypot(pic[c]["x"] - pic[o]["x"], pic[c]["z"] - pic[o]["z"]) for o in dfd if o != c), default=0.0)
        rear_ = [c for c in dfd if len(dfd) > 1 and _iso(c) >= GARRISON_ISO_M]
        front_n_ = max(GARRISON_FRONT_MIN, int(math.ceil(n_sq_ * GARRISON_FRONT_SHARE)))   # 4-5 squads: 2-3 for the front, up to 2 garrisons; 3 squads: one garrison
        # v59z81 (USER 2026-11-12 on the Tobruk garrison: 'this is unnecessary because it is much harder to back cap on this map due to a lack of
        # attack routes (not an island, no ships, no planes)'): garrisons only where the enemy can get behind the front - it has aircraft, landing
        # craft or ships on this map (self._backcap)
        # v59z86 (USER 2026-11-13: 'do not have rear garrisons for factions on maps where not every point is capturable. So for example, on
        # Stalingrad neither the Allies nor axis should be garrisoning the main base because both are un-capturable, even if the opposing
        # faction had aircraft or ships'): a map with a control point that cannot change hands -> no garrisons for either team
        if press_: front_n_ = max(front_n_, n_sq_ - 1)   # v59z214 PRESS: one garrison at most
        if "_uncap" not in self.__dict__:
            caps_ = set(self.capturable()); self._uncap = sorted(c for c in (self.nav.cps or {}) if c not in caps_)
            if self._uncap: self.ctx.log(f"CMD no rear garrisons on this map: {len(self._uncap)} control points cannot change hands ({', '.join(self._uncap[:4])})")
        # v59z180 (USER 2026-11-24: 'The C47 should target flanks harder/points that are less likely to be defended (as I did when I took a C47 around
        # the outer flank of the map to avoid flak and detection and captured the back point that had no defenders). Simultaneously, the defending AI
        # should be aware of that possibility and plan accordingly'. FACT [V 23:48:25 Mimoyecques log]: 'CMD no rear garrisons on this map: 1 control
        # points cannot change hands (AlliesBase)' - the v59z86 rule switched every garrison off there): when the enemy has a TRANSPORT plane on this
        # map (paratroopers - air.is_transport), isolated CAPTURABLE own points get garrisons on such maps too; an uncapturable point never does
        # (v59z86's main-base example); the attacker still gets none (v59z145) [D]
        tr_ = bool(self._uncap) and not atk_ and self._enemy_trans(t, now)
        if self._uncap and not tr_: self.ctx.inc("cmd_garrison_off_uncap")
        if rear_ and n_sq_ > front_n_ and (not self._uncap or tr_) and self._backcap(t, now) and not atk_:   # v59z145: no garrisons for the attacker
            # v59z199 (USER 2026-11-28 Omaha Charlie: 'I notice a lot of bots hanging by the back capture points. On this map, the axis strategy should
            # be to have everyone near the bunker points/on the MG's in the bunkers overlooking the beach ... The allies cannot easily backcap on this
            # map.' FACTS [V s8t291 log 14:18:43]: 'the enemy has aircraft / landing craft / ships' (only the Allied LCVPs) -> GARRISON commandpost
            # (sq5, then sq4) + german_base (sq2): 3 of 5 Axis squads at points 300 / 750 m inland, east_bunker without a squad): a landing craft or ship
            # can only put men ashore - with no enemy aircraft only rear points within GARRISON_SEA_M of the sea get a garrison [D]
            kinds_ = self.__dict__.get("_bck", {}).get(t) or set()
            sea_only_ = "air" not in kinds_
            gar_ = set(sorted([c for c in rear_ if c not in self._uncap and (not sea_only_ or self._sea_near(c, pic[c]["x"], pic[c]["z"]))], key=(lambda c: (pic[c]["enemy_w"], -pic[c]["d_en"])) if press_ else _iso, reverse=True)[:max(0, n_sq_ - front_n_)])
            if press_ and gar_ and (self._tickets_min(t) or 99.0) < PRESS_ALL_MIN: gar_ = set(); self.ctx.inc("cmd_press_all")   # v59z214: the last tickets - everybody attacks
            if sea_only_ and len(gar_) < len([c for c in rear_ if c not in self._uncap]): self.ctx.inc("cmd_garrison_inland_skip")
            if tr_ and gar_: self.ctx.inc("cmd_garrison_vs_transport")
        last_ = dfd[0] if (LASTSTAGE_ON and atk_ and len(dfd) == 1 and dfd[0] not in self.__dict__.get("_own0", {}).get(t, ()) and n_sq_ >= LAST_SQUADS and t not in self.__dict__.get("_bh_ever", ())) else None   # s8t490 LASTSTAGE
        if last_ is not None:
            gar_ = set(gar_) | {last_}; self.ctx.inc("cmd_laststage")
            if self.__dict__.setdefault("_ls_log", {}).get(t) != last_: self._ls_log[t] = last_; self.ctx.log(f"CMD t{t} {last_} is the attacker's only point the enemy can take back: one squad holds it, enemies within {DEF_THREAT_M:.0f} m call for more; the others attack")
        self.__dict__.setdefault("_gar", {})[t] = gar_
        for c in dfd:   # defence: the front points (nearest the enemy side) and threatened points; quiet rear points get nothing (v59z59: garrisons above)
            if press_:   # v59z214 PRESS: a garrison or an immediate threat, nothing else
                if c in gar_: prio[c] = GARRISON_PRIO * self._k(t, "def_w", 1.0); need[c] = 1.0; self.ctx.inc("cmd_garrison")
                elif pic[c]["enemy"] > 0: prio[c] = (FRONT_PRIO + THREAT_PRIO * min(1.0, pic[c]["enemy"] / ENEMY_PER_SQUAD)) * self._k(t, "def_w", 1.0); need[c] = max(1.0, min(2.0, pic[c]["enemy"] / ENEMY_PER_SQUAD)); self.ctx.inc("cmd_press_threat")
                else: prio[c] = REAR_PRIO; need[c] = 0.0; self.ctx.inc("cmd_press_nodef")
                continue
            if atk_ and c == last_:   # s8t490 LASTSTAGE
                w_ = max(pic[c]["enemy"], pic[c]["enemy_w"]) / ENEMY_PER_SQUAD
                if LASTNEED_ON:   # s8t497 LASTNEED (rules at TRUEFOES_ON)
                    n_ = w_; w_ = max(0.0, w_ - pic[c].get("friend_w", 0) / ENEMY_PER_SQUAD)
                    if pic[c]["enemy"] > pic[c]["friend"]: w_ = max(w_, 2.0)
                    h_ = self.__dict__.setdefault("_ln", {}).setdefault((t, c), []); h_.append((now, w_)); h_[:] = [q for q in h_ if now - q[0] <= LAST_KEEP_S]; w_ = max(q[1] for q in h_)
                    if n_ >= 1.5 > w_: self.ctx.inc("cmd_lastneed_enough")   # the old rule tied squads down here
                prio[c] = (GARRISON_PRIO + THREAT_PRIO * min(1.0, w_)) * self._k(t, "def_w", 1.0); need[c] = max(1.0, min(LAST_NEED, w_)); continue
            if atk_:   # v59z145 ATTACKER: only an immediate threat pulls squads back
                if pic[c]["enemy"] > 0:
                    prio[c] = (FRONT_PRIO + THREAT_PRIO * min(1.0, pic[c]["enemy"] / ENEMY_PER_SQUAD)) * self._k(t, "def_w", 1.0); need[c] = max(1.0, pic[c]["enemy"] / ENEMY_PER_SQUAD)
                    self.ctx.inc("cmd_attacker_def_threat")
                else: prio[c] = REAR_PRIO; need[c] = 0.0; self.ctx.inc("cmd_attacker_nodef")
                continue
            front = pic[c]["d_en"] <= fmin + FRONT_TOL_M
            thr_ = max(pic[c]["enemy"], pic[c]["thr"])   # v59z214 (was enemy_w: every enemy within 150 m)
            prio[c] = ((FRONT_PRIO if (front or pic[c]["enemy_w"] > 0 or thr_ >= 1.0) else REAR_PRIO) + THREAT_PRIO * min(1.0, thr_ / ENEMY_PER_SQUAD)) * self._k(t, "def_w", 1.0)
            need[c] = thr_ / ENEMY_PER_SQUAD + ((self._k(t, "front_cap", FRONT_CAP) + (0.5 if not att else 0.0)) if front else 0.0)
            if c in gar_: prio[c] = max(prio[c], GARRISON_PRIO * self._k(t, "def_w", 1.0)); need[c] = max(need[c], 1.0); self.ctx.inc("cmd_garrison")
        if tkp_:   # s8t364 LAST POINT (rules at TKPUSH_ON): the enemy's only spawn point -> every squad on it, quiet own points none
            en_caps_ = [c for c in att if pic[c]["owner"] == 3 - t and c in prio]
            en_other_ = [c for c, p in pic.items() if p["owner"] == 3 - t and c not in att]   # an enemy point this team cannot take keeps its spawns
            if TICKETCALM_ON and any(pic[c]["owner"] not in (1, 2) and c in prio for c in att): en_other_ = en_other_ or [None]; self.ctx.inc("cmd_lastcap_neutral")   # s8t506 TICKETCALM (2)
            if LASTBASE_ON and not en_other_ and any(self.cps.owned_by(c) == 3 - t for c in self.__dict__.get("_uncap") or ()): en_other_ = [None]; self.ctx.inc("cmd_lastcap_base")   # s8t506 LASTBASE
            if len(en_caps_) == 1 and not en_other_:
                c_ = en_caps_[0]; prio[c_] = max(list(prio.values()) + [0.0]) + LASTCAP_PRIO; need[c_] = float(max(1, n_sq_))
                for o_ in dfd:
                    if o_ in prio and pic[o_]["enemy"] <= 0: prio[o_] = REAR_PRIO; need[o_] = 0.0
                self.ctx.inc("cmd_lastcap")
                if self.__dict__.setdefault("_lc_log", {}).get(t) != c_:
                    self._lc_log[t] = c_; self.ctx.log(f"CMD t{t} LAST POINT {c_}: the enemy holds no other point - every squad attacks it (prio {prio[c_]:.2f}, need {need[c_]:.0f}), quiet own points none")
        self.__dict__.setdefault("att_prio", {})[t] = {c: prio[c] for c in att if c in prio}   # v59z136: the team's attack priorities (air.py transport drops)
        self.ctx.__dict__.setdefault("att_prio", {})[t] = (now, self.att_prio[t])
        rem = dict(need); out = {}; dead_out_ = {}
        todo = [s for s in S.values() if any(self._up(m) for m in s["members"])]
        for s in S.values():   # v59z219: a squad with nobody alive keeps its point until its men are back; it covers no need
            tk = s["task"]
            if s["members"] and tk and tk[1] in rem and tk[1] in pic and ((tk[0] == "attack") == (pic[tk[1]]["owner"] != t)) and not any(self._up(m) for m in s["members"]): dead_out_[s["id"]] = tk[1]
        if FLANKKEEP_ON and flk_ is not None and flk_ in rem:   # s8t497 FLANKKEEP: the squad on its way round goes on
            on_way_ = [s for s in todo if s["task"] and s["task"] == ("attack", flk_) and not (getattr(self, "fm", None) is not None and self.fm.stalled(t, flk_, now))]
            for s in sorted(on_way_, key=lambda s: s["t_task"])[:1]:
                q_ = s.get("flk")
                if q_ is None or q_[0] != (flk_, s["t_task"]):
                    r_ = self._ref(s); d_ = (self.nav.dist(flk_, r_[0], r_[1]) if r_ else None) or 0.0
                    q_ = s["flk"] = ((flk_, s["t_task"]), min(FLANK_MAX_S, FLANK_WAY_F * d_ / FLANK_MPS + FLANK_GO_S)); self.ctx.inc("cmd_flankkeep_new")
                if now - s["t_task"] < q_[1]:
                    out[s["id"]] = flk_; rem[flk_] -= 1.0; todo.remove(s); self.ctx.inc("cmd_flankkeep")
                    if pic[flk_]["enemy_w"] >= RAID_DROP_N: self.ctx.inc("cmd_flankkeep_held")   # the old rule called it back here
        for s in list(todo):   # minimum task time: a still-valid task is kept (and counts against its point's need)
            tk = s["task"]
            keep_s = HELP_S if (s.get("help") and now - s["help"][1] < HELP_S) else MIN_TASK_S   # v59z42: a squad sent to help keeps that task HELP_S
            hd_ = s.get("helped")   # s8t506 RAIDHELP (rule in cmdsupport.py)
            if RAIDHELP_ON and hd_ and tk and tk[1] == hd_[0] and now - hd_[1] < HELP_S and now - s["t_task"] >= keep_s: keep_s = now - s["t_task"] + 1.0; self.ctx.inc("cmd_helped_stays")
            rk_ = s.get("raid")   # v59z197: a raid squad keeps its raid RAID_KEEP_S while the point is not ours and fewer than RAID_DROP_N known enemies hold it
            if rk_ and tk and tk[1] == rk_[0] and tk[1] in pic and pic[tk[1]]["owner"] != t and pic[tk[1]]["enemy_w"] < RAID_DROP_N and now - rk_[1] < (rk_[2] if len(rk_) > 2 else RAID_KEEP_S):
                keep_s = max(keep_s, rk_[2] if len(rk_) > 2 else RAID_KEEP_S)
            if tk and tk[1] in pic and tk[1] in rem and now - s["t_task"] < keep_s and (why in ("periodic", "objective captured") or (RAIDHELP_ON and why == "attack stalled" and not (getattr(self, "fm", None) is not None and self.fm.stalled(t, tk[1], now)))) and ((tk[0] == "attack") == (pic[tk[1]]["owner"] != t)) \
                    and not ((atk_ or press_) and tk[0] != "attack" and tk[1] not in gar_ and pic[tk[1]]["enemy"] <= 0):   # v59z145: the attacker does not sit on a quiet own point
                out[s["id"]] = tk[1]; rem[tk[1]] -= 1.0; todo.remove(s); self.ctx.inc("cmd_task_kept_min")
            elif (tk and tk[0] == "attack" and tk[1] in pic and pic[tk[1]]["owner"] != t and why == "periodic" and now - s["t_task"] < DECK_KEEP_S
                  and self._on_deck(s)):
                # v59z100 (USER Market Garden test 6: Axis bots 'start crossing a bridge and inexplicably turning around ... the axis were late
                # to crossing the bridge'. FACTS [V test 6 log]: MIN_TASK_S is 30 s, the iron bridge deck is 281 m (45 s at a run); sq3 was sent
                # to the free point at the bridge's far end 16:54:24, was on the deck at z 1034-1068 at 16:54:48-50 and was re-tasked 16:55:25
                # ('periodic', ARMOUR PUSH) to the point at the OTHER bridge, 61 s after its order; 68 task changes in 4.4 min. [U: whether sq3's
                # men turned on the deck - no position log of them after 16:54:50]): a squad with a man ON a deck (walking-map deck cell, at
                # deck level) keeps its attack until he is off it - the new order then starts from the far bank [D]
                out[s["id"]] = tk[1]; rem[tk[1]] -= 1.0; todo.remove(s); self.ctx.inc("cmd_task_kept_deck")
        dist = {}
        for s in todo:
            r = self._ref(s)
            for c in need: dist[(s["id"], c)] = (self.nav.dist(c, r[0], r[1]) if r else 0.0)
            if r and all(dist[(s["id"], c)] is None for c in need):   # squad off the walking map (on ships, in the water): straight distance
                for c in need: dist[(s["id"], c)] = math.hypot(pic[c]["x"] - r[0], pic[c]["z"] - r[1])
        for c in sorted(gar_):   # v59z80: one squad per garrison point first - the one already there, else the nearest free one
            have_ = [q for q in S.values() if q["members"] and out.get(q["id"]) == c and self._gar_stays(q, c, pic, now)]   # v59z82: + men on foot
            if have_: continue
            # v59z82 (USER Iwo test s8t154: 'the airfield was not defended nearly hard enough'. FACTS [V s8t154 CMD t1]: the BigBASE garrison went
            # to sq2 '5 bots, 1 on foot' at 00:36:42 (sq4, 7 bots 6 on foot, also had the task and left for BUNKERS); the picture showed BigBASE
            # 'own f0' / 'f1' until it fell 00:38:07 - the men in tanks / planes do not hold the point): the garrison squad is the one with the
            # most men ON FOOT (among those with the task, else by walk distance with GARRISON_FOOT_M per missing man on foot)
            foot_ = {q["id"]: sum(1 for m in q["members"] if self._foot(m)) for q in todo}
            cur_ = [q for q in todo if q["task"] and q["task"][1] == c and q["task"][0] != "attack" and self._gar_stays(q, c, pic, now)]
            cand_ = [(-foot_.get(q["id"], 0), q) for q in cur_] or [(dist[(q["id"], c)] + GARRISON_FOOT_M * max(0, len(q["members"]) - foot_.get(q["id"], 0)), q) for q in todo if dist.get((q["id"], c)) is not None]
            if not cand_: continue
            d_, q_ = min(cand_, key=lambda e: e[0]); d_ = 0.0 if q_ in cur_ else dist[(q_["id"], c)]; out[q_["id"]] = c; rem[c] -= 1.0; todo.remove(q_); self.ctx.inc("cmd_garrison_bound")
            if foot_.get(q_["id"], 0) < GARRISON_FOOT_MIN: self.ctx.inc("cmd_garrison_fewfoot")
            if self.__dict__.setdefault("_gar_log", {}).get((t, c)) != q_["id"]:
                self._gar_log[(t, c)] = q_["id"]; self.ctx.log(f"CMD t{t} GARRISON {c} -> sq{q_['id']} ({len(q_['members'])} bots, {foot_.get(q_['id'], 0)} on foot, {d_:.0f} m away): holds on the point, not counted for the front")
        free_ = [c for c in att if c not in sieg and c not in gat_ and pic[c]["enemy_w"] <= 0 and pic[c]["owner"] == 0]   # neutral points only (an enemy point with no KNOWN enemy may still be held)
        if bh_ is not None: free_ = [c for c in free_ if c == bh_]   # s8t361 BEACHHEAD: a free capture only of the beachhead
        if FREECAP_ON and free_ and len([q for q in S.values() if q["members"]]) >= 2 and not any(out.get(q["id"]) in free_ for q in S.values()):
            # v59z53c (USER s8t101: 'the airfield neutralized but neither side seemed to cap it'. FACT [V s8t101 log]: BigBASE neutral 01:11:42 to the end
            # (3 min); the Japanese commander kept all 5 squads on BUNKERS / midbase: attack value 1.5 - 300 m / 400 = 0.75 vs defend 1.4 + keep 0.6):
            # a NEUTRAL point with no known enemy near it (DEF_THREAT_M) gets the nearest squad first - a free capture [D]
            cand_ = [(dist[(q["id"], c)], q, c) for q in todo for c in free_ if dist.get((q["id"], c)) is not None]
            if cand_:
                d_, q_, c_ = min(cand_, key=lambda e: e[0]); out[q_["id"]] = c_; rem[c_] -= 1.0; todo.remove(q_); self.ctx.inc("cmd_freecap")
                if self.__dict__.setdefault("_fc_log", {}).get(t) != (c_, q_["id"]):
                    self._fc_log[t] = (c_, q_["id"]); self.ctx.log(f"CMD t{t} FREECAP {c_} (neutral, no known enemies near it) -> sq{q_['id']}, {d_:.0f} m")
        if raid_ is not None and raid_ not in free_ and raid_ in rem and len(todo) >= 2 \
                and not any(q.get("raid") and out.get(q["id"]) == q["raid"][0] for q in S.values()) and not any(out.get(q["id"]) == raid_ for q in S.values()):
            # v59z197 RAID (see RAID_ON): the empty flank point gets the nearest free squad now
            cand_ = [(dist[(q["id"], raid_)], q) for q in todo if dist.get((q["id"], raid_)) is not None]
            if FLANKKEEP_ON or RAIDSAME_ON: cand_ = [e for e in cand_ if (FLANKKEEP_ON or now - e[1]["t_task"] < FLANK_MAX_S) and e[1]["task"] and e[1]["task"] == ("attack", raid_)] or cand_   # s8t497: the squad already on its way there
            if cand_:
                d_, q_ = min(cand_, key=lambda e: e[0]); out[q_["id"]] = raid_; rem[raid_] -= 1.0; todo.remove(q_); self.ctx.inc("cmd_raid")
                if not (q_.get("raid") and q_["raid"][0] == raid_): q_["raid"] = (raid_, now, max(RAID_KEEP_S, d_ / RAID_MPS + 60.0))   # v59z214: long enough for the walk
                if self.__dict__.setdefault("_raid_log", {}).get(t) != (raid_, q_["id"]):
                    self._raid_log[t] = (raid_, q_["id"]); self.ctx.inc("cmd_raid_new")
                    self.ctx.log(f"CMD t{t} RAID {raid_} (enemy point, no known enemies within {DEF_THREAT_M:.0f} m, est {pic[raid_]['est']:.1f}, looked at {min(999.0, now - (self.__dict__.get('_obs') or {}).get(t, {}).get(raid_, -1e9)):.0f} s ago) -> sq{q_['id']} ({len(q_['members'])} bots, "
                                 f"{sum(1 for m in q_['members'] if self._foot(m))} on foot, {d_:.0f} m), kept up to {q_['raid'][2]:.0f} s unless {RAID_DROP_N:.0f} known enemies hold it")
        if main_ is not None and main_ in need:   # v59z214: MAIN_SHARE of the squads that are not tied down at home
            n_at_ = len(todo) + sum(1 for q in S.values() if out.get(q["id"]) in att)
            # v59z215 (FACT [V Anzio 12:53:04-12:53:17]: the player alone stood at axis_BASE (est 1.0) - 'attack axis_BASE (prio 3.2 need 3.0, enemies 1/1)' for all five
            # squads, three of them called back from 500 m out on the way to the harbour): the main effort takes the squads its estimate asks for
            mneed_ = float(n_at_) if (bh_ is not None and main_ == bh_) else float(min(math.ceil(MAIN_SHARE * n_at_), 1 + math.ceil(MAIN_EST_F * max(pic[main_]["est"], pic[main_]["enemy"]) / MAIN_SQ_MEN)))   # s8t361 BEACHHEAD: every squad not tied down
            rem[main_] += max(0.0, mneed_ - need[main_]); need[main_] = max(need[main_], mneed_)
        cap_ = max(2, int(DEF_CAP_SHARE * n_sq_)) if len(dfd) >= 2 else 99   # v59z214 DEFENCE BALANCE
        greedy_ = {s["id"] for s in todo}   # s8t490 CMDSETTLE: the squads the loop below places
        while todo:
            best = None; on_ = {}
            for c_ in out.values(): on_[c_] = on_.get(c_, 0) + 1
            for s in todo:
                for c in need:
                    d = dist[(s["id"], c)]
                    if d is None: continue
                    op_ = self._k(t, "over_pen", OVER_PEN)
                    if self.spread.get(t) and c in att and c not in sieg: op_ = max(op_, SPREAD_OVER_PEN) * (1.0 - min(0.0, rem[c]))   # v59z69: each further squad on a covered attack point costs more
                    if c not in att: op_ = max(op_, DEF_OVER_MIN) * (1.0 - min(0.0, rem[c]))   # v59z144: extra squads on a covered OWN point (see DEF_OVER_MIN)
                    v = prio[c] - d / DIST_NORM_M + (KEEP_BONUS if (s["task"] and s["task"][1] == c and (rem[c] > 0.0 or pic[c]["enemy_w"] > 0) and (bh_ is None or c == bh_ or c not in att)) else 0.0) -(0.0 if rem[c] > 0.0 else (op_ + (UNCAP_OVER_PEN if c in sieg else 0.0))) - (DEF_CAP_PEN if (c not in att and on_.get(c, 0) >= cap_ + (1 if pic[c]["enemy"] >= DEF_CAP_HOT else 0)) else 0.0) - (PRESS_DEF_PEN if (press_ and c not in att and on_.get(c, 0) >= max(1, math.ceil(pic[c]["enemy"] / ENEMY_PER_SQUAD))) or (LASTNEED_ON and c == last_ and on_.get(c, 0) >= int(need[c] + 0.5)) else 0.0)  # v59z215: pressing, a covered own point gets no second squad ([V Anzio 12:50:23-12:52:58]: sq1 + sq2, 14 men, 'defend axis_BASE', nobody near it); v59z60: keep bonus only where still needed / threatened
                    if best is None or v > best[0]: best = (v, s, c)
            if best is None: break
            _, s, c = best; out[s["id"]] = c; rem[c] -= 1.0; todo.remove(s)
        for sid_, c_ in dead_out_.items(): out.setdefault(sid_, c_)
        try: self.settle.apply(t, now, S, out, greedy_, need, prio, pic, dist, bool(atk_ or press_), gar_, bh_, sieg, cap_, lambda c, t=t: getattr(self, "fm", None) is not None and self.fm.stalled(t, c, now))   # s8t490 CMDSETTLE (cmdsettle.py)
        except Exception as e_:
            self.ctx.inc("cmd_settle_exc")
            if self.ctx.stats.get("cmd_settle_exc", 0) <= 3: self.ctx.log(f"CMDSETTLE failed {e_!r}")
        for s in S.values():
            c = out.get(s["id"])
            if c is None: nt = None
            else: nt = ("attack" if c in att else "reinforce" if pic[c]["enemy"] > 0 else "defend", c)
            if s.get("raid") and (nt is None or nt[1] != s["raid"][0]): s.pop("raid", None)   # v59z197: the raid ends with another task
            if nt != s["task"]:
                old = s["task"]; s["task"] = nt; self.ctx.inc("cmd_task_change")
                moved = not old or not nt or old[1] != nt[1] or (old[0] == "attack") != (nt[0] == "attack")   # defend <-> reinforce = same order
                if moved: s["t_task"] = now; s["way"] = ((nt[1], now), dist.get((s["id"], nt[1]))) if nt else None   # s8t506 GOWAY (cmdsettle.py)
                al = sum(1 for m in s["members"] if self._foot(m))
                self.ctx.log(f"CMD t{t} sq{s['id']} ({len(s['members'])} bots, {al} on foot, leader bot{s['leader']}) -> "
                             f"{nt[0] + ' ' + nt[1] if nt else 'no task'}" + (f" (prio {prio[c]:.1f} need {need[c]:.1f}, enemies {pic[c]['enemy']:.0f}/{pic[c]['enemy_w']:.0f} within {CP_NEAR_M:.0f}/{DEF_THREAT_M:.0f} m, friends {pic[c]['friend']})" if c else "")
                             + f" | was {old[0] + ' ' + old[1] if old else 'none'} | {why}")
                if nt and moved: s["say"] = (nt, now)   # v59z42: ATTACKING / DEFENDING (local radio) + the 'Squad N' chat line; v59z219: from tick, at most one per SQ_CHAT_S
                for m in s["members"]:   # members walking to / holding another point re-pick now (objective_pick returns the task)
                    if self.ordered(m, now): continue   # v59z219: he obeys the player
                    pm = self.ctx.plan.get(m)
                    if pm and pm.get("state") in ("OBJ", "OBJHOLD") and nt and pm.get("cp") != nt[1]: self.release(m); self.ctx.inc("cmd_reroute")
        for s in S.values():   # v59z40: a defence position that moved DEF_MOVE_M -> its holders take new slots
            if not s["task"] or s["task"][0] == "attack": s.pop("anch", None); continue
            li_ = next((m for m in ([s["leader"]] if s.get("leader") is not None else []) + s["members"] if not self.ordered(m, now)), None)   # v59z219: not a man under a player's order
            a = self.def_pos(li_, now) if li_ is not None else None
            if a is None: s.pop("anch", None); continue
            pa = s.get("anch"); s["anch"] = (a[0], a[1])
            if pa is None or math.hypot(pa[0] - a[0], pa[1] - a[1]) >= DEF_MOVE_M:
                self.ctx.inc("cmd_defpos"); self.ctx.log(f"CMD t{t} sq{s['id']} defence position for {s['task'][1]} at ({a[0]:.0f},{a[1]:.0f}) facing {a[3]:.0f} deg: {a[4]}")
                if pa is not None:
                    for m in s["members"]:
                        pm = self.ctx.plan.get(m)
                        if pm and pm.get("state") == "OBJHOLD" and pm.get("defpos") and not self.ordered(m, now): self.release(m); self.ctx.inc("cmd_defpos_move")
        self.support_tick(t, now)   # v59z42: losses / reinforcements, air / artillery / armour requests, spotting radio
        if S and t not in self.announced and self.chat_on and self.human is not None and self.human.team == t:   # v59z219: 'Commander: 0 squads formed'
            self.announced.add(t); self.chatq.insert(0, (None, t, f"Commander: {len(S)} squads formed"))

    def _squad_says(self, now):
        """v59z219: the ATTACKING / DEFENDING call and the 'Squad N: attack X' chat line of a squad that got a new point - once it kept it SQ_CHAT_SETTLE_S,
        at most one per SQ_CHAT_S (FACT [V Mimoyecques 23:51-00:01]: 51 changes, a chat line every 11 s), not from a man under a player's order"""
        for t in (1, 2):
            for s in self.sq[t].values():
                q = s.get("say")
                if not q or now - q[1] < SQ_CHAT_SETTLE_S: continue
                key = (q[0][0] == "attack", q[0][1]); tk = s["task"]   # (defend <-> reinforce is the same order)
                if not tk or (tk[0] == "attack", tk[1]) != key or key == s.get("said"): s.pop("say", None); continue
                if now - s.get("say_t", -1e9) < SQ_CHAT_S or self.ordered(s.get("leader"), now): continue
                s.pop("say", None); s["say_t"] = now; s["said"] = key
                self.task_radio(s, tk, now)
                if self.chat_on and self.human is not None and self.human.team == t: self.chatq.append((s["id"], t, f"Squad {s['id']}: {tk[0]} {tk[1]}"))
    def _on_deck(self, s):
        """v59z100 -> True: a member of squad s on foot stands on a deck cell of the walking map, at the deck's level (not under it, not swimming)"""
        nv = self.nav; dk = getattr(nv, "deck", None) if nv is not None else None
        if not dk: return False
        for m in s["members"]:
            b = self.ctx.bots.get(m)
            if not b or b.get("x") is None or b.get("y") is None or not self._foot(m): continue
            k = nv._k(b["x"], b["z"])
            if k is not None and k in dk and (b["y"] - 1.0) >= dk[k] - getattr(nv, "deck_h", 1.5): return True
        return False
    def tick(self, now):
        for t in (1, 2):
            if now - self.t_plan[t] >= CMD_S: self._plan(t, now)
        if self.__dict__.get("front") is not None: self.front.tick()   # s8t490 CMDFRONT
        if getattr(self, "td", None) is not None and now - self.__dict__.get("_td_t", -1e9) >= 1.0: self._td_t = now; self.td.tick(now)   # s8t496
        self.human_tick(now); self.follow_tick(now)   # v59z42: the player's radio commands, following squads
        if getattr(self, "fm", None) is not None: self.fm.tick(now)   # v59z47 fire and movement / tank support / stalled attacks
        if now - self.__dict__.get("_say_t", -1e9) >= 1.0: self._say_t = now; self._squad_says(now)
        if self.chatq and now - self.t_chat >= CHAT_GAP_S:
            sid, t, msg = self.chatq.pop(0); s = self.sq[t].get(sid) if sid else None
            row = s["leader"] if s and s.get("leader") in self.ctx.bots else next((m for m in s["members"] if self._foot(m)), None) if s else None   # v59z219: a dead leader has no row
            if row is None: row = next((i for i in self._roster(t) if self.ctx.bots[i].get("kind") == 2), -1)
            self.ctx.send(f"chat {row} {msg}"); self.t_chat = now; self.ctx.inc("cmd_chat")
        if now - self.t_pic_log >= PICTURE_LOG_S:
            self.t_pic_log = now
            for t in (1, 2):
                if not self.sq[t]: continue
                p = self.pic.get(t) or {}
                self.ctx.log(f"CMD t{t} picture: " + ", ".join(f"{c} {'own' if v['owner'] == t else 'enemy' if v['owner'] else 'neutral'} f{v['friend']}/e{v['enemy']:.0f}" + (f"~{v.get('est', 0.0):.0f}" if v['owner'] != t else "") for c, v in p.items())
                             + " | squads: " + "; ".join(f"sq{s['id']} {len(s['members'])}({sum(1 for m in s['members'] if self._foot(m))}) L{s['leader']} {s['task'][0] + ' ' + s['task'][1] if s['task'] else '-'}" for s in self.sq[t].values()))

    # ---------- used by the bots ----------
    def task_for(self, i, now):
        """the bot's squad task point, or None (commander inactive / no squad / no task) -> the old objective pick."""
        k = self.of.get(i)
        if not k or not self.active.get(k[0]): return None
        t, sid = k; s = self.sq[t].get(sid)
        if not s or not s["task"]: return None
        if BHSPLIT_ON and s["task"][0] == "attack":   # s8t369 BHSPLIT (rule at BHSPLIT_ON): a man landed by his ship's first wave takes that point
            sp_ = self._bh_split_task(t, i)
            if sp_ is not None: return sp_
        if s["task"][0] == "attack" and self.cps.owned_by(s["task"][1]) == t and now - self.t_plan[t] > 1.0:   # captured -> next task now
            self._plan(t, now, "objective captured"); s = self.sq[t].get(sid)
            if not s or not s["task"]: return None
        return s["task"][1]

    def is_attack(self, i):
        s = self.squad_of(i)
        return bool(s and s["task"] and s["task"][0] == "attack")

    def leader_of(self, i):
        s = self.squad_of(i)
        return s.get("leader") if s else None

    def spawn_goal(self, i, t):
        """-> ((x, z), task point name, why) for a dead squad member: near its leader on foot, else the squad task point; None -> the old rule.
        spawnsel compares the ways to get there (own land spawn vs landing craft, v59z39)."""
        s = self.squad_of(i)
        if not s or not self.active.get(t) or not s["task"]: return None
        cp = s["task"][1]; c = (self.nav.cps or {}).get(cp)
        if not c: return None
        L = s.get("leader")
        if not SQUAD_LOOSE and L is not None and L != i and self._foot(L) and self.nav.dist(cp, self.ctx.bots[L]["x"], self.ctx.bots[L]["z"]) is not None:
            b = self.ctx.bots[L]; return (b["x"], b["z"]), cp, f"squad {s['id']} leader bot{L} ({s['task'][0]} {cp})"
        return (c[0], c[1]), cp, f"squad {s['id']} {s['task'][0]} {cp}"

    def siege_pos(self, s, now):
        """v59z48: the vantage position of a squad that sieges an enemy-only point (is_siege) -> (x, z, y, bearing, 'SIEGE: ...') or None"""
        tk = s.get("task"); k = self.of.get(s["leader"]) if s.get("leader") is not None else None
        t = k[0] if k else next((self.of[m][0] for m in s["members"] if m in self.of), None)
        if not tk or tk[0] != "attack" or t is None or not self.is_siege(t, tk[1]): return None
        ps = self.siege_positions(t, tk[1], now)
        if not ps: return None
        same = sorted(q["id"] for q in self.sq[t].values() if q.get("task") == tk)
        p = ps[(same.index(s["id"]) if s["id"] in same else 0) % len(ps)]
        c = s.get("dcommit")
        if c and c[0] == tk[1] and now - c[2] < DEF_COMMIT_S and math.hypot(c[1][0] - p[0], c[1][1] - p[1]) < DEF_POS_SEP_M: return c[1]
        s["dcommit"] = (tk[1], p, now, None); self.ctx.inc("cmd_siege_pos")
        return p

    def siege_positions(self, t, cp, now):
        """v59z48: up to SIEGE_NPOS positions SIEGE_R m from the enemy-only point on the side of the team's own holdings (+-SIEGE_HALF_ARC deg), open,
        on the point's walking field; score = terrain sight of the point and 8 samples 20 m around it (where the enemy spawns and gathers) x
        DEF_COVER_W + height over the point (<= DEF_HEIGHT_MAX) + DEF_SPOT_W near a bunker / window spot - DEF_RANGE_W per m off SIEGE_PREF_M +
        the learned cell bonus. Cached SIEGE_S. Map-agnostic [D]."""
        key = (t, cp); c = self._siege.get(key)
        if c and now - c[0] < SIEGE_S: return c[1]
        out = []
        try:
            cpd = self.nav.cps or {}; vn = getattr(self.crew, "vn", None) if self.crew is not None else None
            if cp in cpd and vn is not None:
                cx, cz = cpd[cp][0], cpd[cp][1]; p = self.pic.get(t) or {}
                own = [(v["x"], v["z"]) for n, v in p.items() if v["owner"] == t and n != cp]
                grp_ = getattr(getattr(self, "spawnsel", None), "groups", None) or {}
                own += [(q[0], q[2]) for g, v in grp_.items() if v["team"] == t for q in v["pts"]]
                ob = None
                if own:
                    o = min(own, key=lambda q: math.hypot(q[0] - cx, q[1] - cz)); ob = math.degrees(math.atan2(o[0] - cx, o[1] - cz))
                hc = vn.height(cx, cz); samp = [(cx, cz)] + [(cx + 20.0 * math.sin(math.radians(a)), cz + 20.0 * math.cos(math.radians(a))) for a in range(0, 360, 45)]
                spots = getattr(getattr(self, "holds", None), "spots", None); cands = []
                for r in range(*SIEGE_R):
                    for a_ in range(0, 360, SIEGE_BRG_STEP):
                        if ob is not None and abs(wrap(a_ - ob)) > SIEGE_HALF_ARC: continue
                        a = math.radians(a_); x, z = cx + r * math.sin(a), cz + r * math.cos(a)
                        k = self.nav._k(x, z)
                        if k is None or self.nav.grid[k]: continue
                        dw = self.nav.dist(cp, x, z)
                        if dw is None or dw > 2.0 * r + 60.0: continue
                        h = vn.height(x, z); eye = h + 1.6
                        cov = sum(1 for q in samp if vn.terrain_los((x, z), eye, q, vn.height(q[0], q[1]) + 1.0)) / len(samp)
                        if cov <= 0.0: continue
                        spot = bool(spots is not None and next(iter(spots.near(x, z, 12.0)), None) is not None) if hasattr(spots, "near") else False
                        sc = DEF_COVER_W * cov + max(0.0, min(DEF_HEIGHT_MAX, h - hc)) + (DEF_SPOT_W if spot else 0.0) - DEF_RANGE_W * abs(r - SIEGE_PREF_M) \
                             + (self.learn.pos_bonus(t, cp, x, z) if self.learn else 0.0)
                        cands.append((sc, x, z, h, cov, spot, r))
                cands.sort(reverse=True)
                for sc, x, z, h, cov, spot, r in cands:
                    if any(math.hypot(x - o[0], z - o[1]) < SIEGE_SEP_M for o in out): continue
                    br = math.degrees(math.atan2(cx - x, cz - z))
                    out.append((x, z, h, br, f"SIEGE: {cp} (only the enemy can take it) from {r} m, sees {cov * 100:.0f}% of the point area, {h - hc:+.0f} m over it{', building spot' if spot else ''}"))
                    if len(out) >= SIEGE_NPOS: break
        except Exception as e: self.ctx.inc("cmd_siege_exc"); self.ctx.log(f"CMD siege positions failed {e!r}")
        self._siege[key] = (now, out)
        if out and self.ctx.stats.get("siege_log", 0) < 40: self.ctx.inc("siege_log"); self.ctx.log(f"CMD t{t} siege positions for {cp}: " + "; ".join(f"({q[0]:.0f},{q[1]:.0f}) {q[4]}" for q in out))
        return out

    def def_anchor(self, t, cp, now):
        """-> the best defence position (x, z, y, bearing to the threat, why) for point cp, or None = hold at the point (positions(), cached)"""
        ps = self.positions(t, cp, now)
        return ps[0] if ps else None

    def positions(self, t, cp, now):
        """v59z42 (USER 2026-11-08: 'the commander should position troops in a more free formed way ... defend this point but from a vantage point
        200 meters away defending this flank'; 'make sure that it's not just tailored for Iwo Jima ... a modular sort of logic that adapts to any
        unique map/mod'). -> up to DEF_NPOS distinct vantage positions (>= DEF_POS_SEP_M apart), best first, cached DEF_ANCHOR_S. Map-agnostic [D]:
        the threat T = known enemies nearest the point (else the nearest enemy-side reference); the ENEMY APPROACH = the walking route T -> point
        (descent of the point's walking field, 10 m samples); candidates on rings 25..DEF_FWD_MAX_M all around the point (every DEF_BRG_STEP deg),
        open, reachable from the point (walk <= 2 x ring + 40 m), DEF_KEEP_M short of T; score = share of approach samples 30-220 m away in terrain
        sight (tank-map heights) x DEF_COVER_W + height over the approach (<= DEF_HEIGHT_MAX) + DEF_SPOT_W if a building / bunker spot lies within
        12 m + DEF_VIEW_W/2 if T itself is in sight - DEF_DIST_W per m from the point - DEF_RANGE_W per m off DEF_RANGE_M from T. So a beach
        landing gets ridge positions, a street fight gets building corners, an open field gets a crest - whatever the map's own geometry gives."""
        key = (t, cp); c = self.__dict__.setdefault("_anch", {}).get(key)
        if c and now - c[0] < DEF_ANCHOR_S: return c[1]
        if not MEMO_KEEP and now - self.__dict__.get("_memo_t", -1e9) > 60.0:   # v59z193: the _wet_way / _los_m memos start over every 60 s (nav rebuilds fields mid-round)
            self._memo_t = now; self.__dict__.pop("_wetm", None); self.__dict__.pop("_losm", None)
        try: r = self._positions(t, cp, now)
        except Exception as e: self.ctx.inc("cmd_pos_exc"); self.ctx.log(f"CMD positions failed {e!r}"); r = []
        self._anch[key] = (now, r); return r

    def _threat(self, t, cp, now):
        cpd = self.nav.cps or {}; cx, cz = cpd[cp][0], cpd[cp][1]
        # v59z52 (USER s8t97: 'Bots still were not in cover at cap point 2 - massacred them in my tank'. FACT [V s8t97 HUMANVEH]: the player's
        # Sherman came at BUNKERS from the airfield side (985,1034) -> (948,1099), 98-42 m, with 17-22 known enemy soldiers around it, while the
        # defence positions faced the beach): known enemy ARMOUR within ARMOUR_THREAT_M of the point is the threat first, so positions and hold
        # slots face it (cover from the tank) and the 60 s commitment re-picks when the bearing swings
        try:
            arm = [v for v in self.veh.known_for(t, now) if self.veh.alive(v) and occupied(v) and self.crew.role(v) in ("tank", "td", "apc")
                   and self.crew.own_team(v) not in (t, None) and math.hypot(v["x"] - cx, v["z"] - cz) < ARMOUR_THREAT_M]
        except Exception: arm = []
        if arm:
            a = min(arm, key=lambda v: math.hypot(v["x"] - cx, v["z"] - cz)); self.ctx.inc("cmd_threat_armour")
            return (a["x"], a["z"]), f"enemy {a.get('name')}"
        mem = (self.perc.mem.get(t) or {}) if self.perc is not None else {}
        foes = [(v[0], v[2]) for v in mem.values() if now - v[3] < DEF_MEM_S and math.hypot(v[0] - cx, v[2] - cz) < DEF_REACH_M]
        if foes:
            f0 = min(foes, key=lambda q: math.hypot(q[0] - cx, q[1] - cz)); grp = [q for q in foes if math.hypot(q[0] - f0[0], q[1] - f0[1]) < 40.0]
            return (sum(q[0] for q in grp) / len(grp), sum(q[1] for q in grp) / len(grp)), f"{len(grp)} known enemies"
        # v59z226 / s8t326 (rules + facts at brainlib/approach.py, switch defcover): no enemy known now -> where this round's enemies came at the point
        # from (the sightings' mean position of its main live approach) before the nearest enemy point / spawn (calais / V3_Complex: a spawn across the sea)
        ap_ = self.appr.primary(t, cp, now) if getattr(self, "appr", None) is not None else None
        if ap_ is not None: self.ctx.inc("cmd_threat_appr"); return (ap_["x"], ap_["z"]), f"expected approach {ap_['share'] * 100:.0f}%"
        p = self.pic.get(t) or {}; grp_ = getattr(getattr(self, "spawnsel", None), "groups", None) or {}
        refs = [(v["x"], v["z"], c) for c, v in p.items() if v["owner"] != t] + [(q[0], q[2], f"enemy spawn {g}") for g, v in grp_.items() if v["team"] not in (t, 0) for q in v["pts"]]
        if not refs: return None, None
        rx, rz, rn = min(refs, key=lambda q: math.hypot(q[0] - cx, q[1] - cz)); return (rx, rz), f"toward {rn}"

    def _wet_way(self, cp, x, z):
        """v59z121 (USER 2026-11-17, third note: 'allied infantry running in and out of a river bank, stuck in a loop. I thought we fixed this'.
        FACTS [V log 01:09-01:15 FH Fall Weiss]: 25 'SWIM ... was holding for openbasecammo ... in the water' - Polish squads given vantage positions
        across the river from openbasecammo (218,526): (290,400), (413,413), (370,586), 145-225 m out; 19 stuck events of swimmers at the bank
        cells (208-224, 456-464). The v59z114 rule refuses such a position only to the bot it put in the water - its squad mates and every
        other squad still get it; the vantage search took any open cell the point's walking field reaches, and that field crosses the river):
        True when the walk from (x, z) down the point's walking field, or the spot itself, touches a wet cell (nav.is_wet: terrain under the water
        level) that is not a bridge deck (nav.deck, deck_rim.json) [D]"""
        nv = self.nav
        if not hasattr(nv, "is_wet"): return False
        f = nv.mfield.get(cp) if isinstance(getattr(nv, "mfield", None), dict) else None
        if f is None: f = nv.field.get(cp)
        # v59z193 (s8t284 sim Market Garden SLOWPROF: commander.tick 143-408 ms every 10 s = _positions; _wet_way 60-98 ms of it): the answer depends
        # only on the terrain and this field -> memo per field object (kept alive in the memo, so its id is not reused)
        mm_ = self.__dict__.setdefault("_wetm", {}); fe_ = mm_.get(id(f))
        if fe_ is None or fe_[0] is not f:
            if len(mm_) > 64: mm_.clear()
            fe_ = mm_[id(f)] = (f, {})
        r_ = fe_[1].get((x, z))
        if r_ is None:
            r_ = fe_[1][(x, z)] = self._wet_way0(nv, f, x, z)
            if len(fe_[1]) > 20000: fe_[1].clear()
        return r_

    def _wet_way0(self, nv, f, x, z):
        """_wet_way's walk (v59z121), uncached"""
        dk_ = getattr(nv, "deck", None) or {}
        def wet_(cx_, cz_):
            k_ = nv._k(cx_, cz_); return bool(k_ is not None and k_ not in dk_ and nv.is_wet(cx_, cz_))
        if wet_(x, z): return True
        k = nv.open_k(x, z)
        if f is None or k is None or f[k] == 65535: return False
        cur = k
        for n_ in range(3000):
            if n_ % 2 == 0 and wet_(nv.x0 + cur % nv.w + 0.5, nv.z0 + cur // nv.w + 0.5): return True
            nb = nv.down(f, cur)   # v59z222
            if nb == cur: return False
            cur = nb
        return False

    def _los_m(self, vn, x, z, eye, q):
        """v59z193: vn.terrain_los((x, z), eye, q, height(q) + 1) memoised - eye is height(x, z) + 1.6, so (x, z, q) decides it (static terrain);
        the candidate rings and the approach samples (field cell centres) repeat between _positions runs"""
        lm_ = self.__dict__.setdefault("_losm", {}); k_ = (x, z, q[0], q[1]); r_ = lm_.get(k_)
        if r_ is None:
            if len(lm_) > 200000: lm_.clear()
            r_ = lm_[k_] = vn.terrain_los((x, z), eye, q, vn.height(q[0], q[1]) + 1.0)
        return r_

    def _approach(self, cp, T):
        """walking route T -> point cp as (x, z) samples every ~10 m (descent of the point's field); [] when T is off the walking map"""
        nv = self.nav; f = nv.mfield.get(cp) if isinstance(getattr(nv, "mfield", None), dict) else None
        if f is None: f = nv.field.get(cp)
        k = nv.open_k(T[0], T[1]) or nv.open_k(T[0], T[1], 8)
        if f is None or k is None or f[k] == 65535: return []
        out = []; cur = k; acc = 0.0; px, pz = T
        for _ in range(4000):
            x, z = nv.x0 + cur % nv.w + 0.5, nv.z0 + cur // nv.w + 0.5
            acc += math.hypot(x - px, z - pz); px, pz = x, z
            if acc >= 10.0: out.append((x, z)); acc = 0.0
            nb = nv.down(f, cur)   # v59z222
            if nb == cur: break
            cur = nb
        return out

    def _positions(self, t, cp, now):
        cpd = self.nav.cps or {}; vn = getattr(self.crew, "vn", None) if self.crew is not None else None
        if cp not in cpd or vn is None: return []
        cx, cz = cpd[cp][0], cpd[cp][1]
        T, why = self._threat(t, cp, now)
        if T is None: return []
        dT = math.hypot(T[0] - cx, T[1] - cz)
        if dT < DEF_KEEP_M + 20.0: return []
        app = [q for q in self._approach(cp, T) if math.hypot(q[0] - cx, q[1] - cz) > 15.0]
        if not app: app = [(T[0] + (cx - T[0]) * f_ / 6.0, T[1] + (cz - T[1]) * f_ / 6.0) for f_ in range(0, 6)]   # off-map threat: the straight line
        if len(app) > DEF_APP_N: app = [app[int(n * (len(app) - 1) / (DEF_APP_N - 1))] for n in range(DEF_APP_N)]
        happ = sum(vn.height(q[0], q[1]) for q in app) / len(app); hT = vn.height(T[0], T[1])
        spots = getattr(getattr(self, "holds", None), "spots", None)
        cands = []
        rmax_ = int(min(DEF_FWD_MAX_M, max(30.0, dT + 60.0)))
        pts_ = [(r, cx + r * math.sin(math.radians(a_)), cz + r * math.cos(math.radians(a_))) for r in range(25, rmax_ + 1, DEF_RING_STEP) for a_ in range(0, 360, DEF_BRG_STEP)]
        hr_ = self.__dict__.get("hrec")   # v59z57: trusted human firing spots near the point are candidates as well
        if hr_ is not None:
            for hx_, hz_, _sc, _br in hr_.trusted_pts():
                rr_ = math.hypot(hx_ - cx, hz_ - cz)
                if 15.0 <= rr_ <= rmax_: pts_.append((int(round(rr_)), hx_, hz_))
        for r, x, z in pts_:
            if True:
                k = self.nav._k(x, z)
                if k is None or self.nav.grid[k]: continue
                dt_ = math.hypot(T[0] - x, T[1] - z)
                if dt_ < DEF_VANT_KEEP_M: continue
                dw = self.nav.dist(cp, x, z)
                if dw is None or dw > 2.0 * r + 40.0: continue
                if self._wet_way(cp, x, z): self.ctx.inc("cmd_defpos_wet_skip"); continue   # v59z121
                h = vn.height(x, z); eye = h + 1.6
                seen = sum(1 for q in app if 30.0 <= math.hypot(q[0] - x, q[1] - z) <= 220.0 and self._los_m(vn, x, z, eye, q))   # v59z193 memo
                cov = seen / len(app)
                if cov <= 0.0: continue
                tview = vn.terrain_los((x, z), eye, T, hT + 1.0)
                spot = bool(spots is not None and next(iter(spots.near(x, z, 12.0)), None) is not None) if hasattr(spots, "near") else False
                sc = DEF_COVER_W * cov + max(0.0, min(DEF_HEIGHT_MAX, h - happ)) + (DEF_SPOT_W if spot else 0.0) + (DEF_VIEW_W * 0.5 if tview else 0.0) \
                     - self._k(t, "def_dist_w", DEF_DIST_W) * r - DEF_RANGE_W * abs(dt_ - self._k(t, "def_range", DEF_RANGE_M)) + DEF_LOW_W * min(0.0, h - happ) \
                     + (self.learn.pos_bonus(t, cp, x, z) if self.learn else 0.0) \
                     + (HSPOT_W * hr_.spot_bonus(x, z) if hr_ is not None else 0.0)   # v59z48 doctrine knobs + learned cell bonus; v59z57 human spots
                cands.append((sc, x, z, h, cov, tview, spot, r, dt_))
        cands.sort(reverse=True); out = []
        for sc, x, z, h, cov, tview, spot, r, dt_ in cands:
            if any(math.hypot(x - o[0], z - o[1]) < DEF_POS_SEP_M for o in out): continue
            br = math.degrees(math.atan2(T[0] - x, T[1] - z))
            hsb_ = hr_.spot_bonus(x, z) if hr_ is not None else 0.0
            if hsb_ > 0.0: self.ctx.inc("human_spot_used")   # v59z57
            out.append((x, z, h, br, f"{'human spot ' if hsb_ > 0.0 else ''}{why} {dT:.0f} m from {cp}; vantage {r} m from the point, {dt_:.0f} m from the threat, sees {cov * 100:.0f}% of its approach"
                                       f"{', the threat' if tview else ''}{', building spot' if spot else ''}, {h - happ:+.0f} m over the approach"))
            if len(out) >= DEF_NPOS: break
        return out

    def def_pos(self, i, now):
        """-> position tuple for bot i: a player order (follow / hold / assist, cmdsupport.py) first; else if its squad defends / reinforces a
        point, the k-th vantage position for the k-th squad on that point (different flanks, v59z42)"""
        s = self.squad_of(i); dw = self.__dict__.setdefault("dp_why", {})   # v59z48: why def_pos gave None (hold_enter DEFPOSNONE log)
        o = self.order_for(i, now) if hasattr(self, "order_for") else None   # v59z219: before the paratrooper / squad rules (they ignored it for 240 s)
        if o is not None: return o
        po_ = (self.ctx.__dict__.get("para_obj") or {}).get(i)   # v59z59 (s8t115 FACT: paratrooper bot35 was pulled into sq3's fire-and-movement bounds
        if po_ is not None and now < po_[1]: dw[i] = "paratrooper"; return None   # at midbase, 'HOLDUNREACH TopBASE slot (787,1206)'): its drop point, not the squad's spot
        if not s: dw[i] = "no squad"; return None
        if not self.active.get(self.of[i][0]): dw[i] = "commander inactive"; return None
        if not s["task"]: dw[i] = "no task"; return None
        if s["task"][0] == "attack":   # v59z47 squadfm: the fire team's bound position (tactics.SquadFM), None = the normal objective walk
            fm_ = getattr(self, "fm", None); dw[i] = "attack"
            sg_ = self.siege_pos(s, now) if hasattr(self, "siege_pos") else None   # v59z48: attack on a point only the enemy can take = a siege from vantage positions
            if sg_ is not None: return sg_
            return fm_.pos_for(i, now) if fm_ is not None else None
        t = self.of[i][0]; cp = s["task"][1]
        if cp in (self.__dict__.get("_gar", {}).get(t) or ()): dw[i] = "garrison"; return None   # v59z80: a garrison holds on its point (all-round slots there)
        ps = self.positions(t, cp, now)
        if not ps:
            c0 = s.get("dcommit")   # v59z48: no vantage position right now (threat inside DEF_KEEP_M + 20 m of the point, or none) -> keep the committed one DEF_COMMIT_S
            if c0 and c0[0] == cp and now - c0[2] < DEF_COMMIT_S: self.ctx.inc("cmd_defpos_keep_nopos"); return c0[1]
            dw[i] = "no vantage position"; return None
        same = sorted(q["id"] for q in self.sq[t].values() if q["task"] and q["task"][1] == cp and q["task"][0] != "attack")
        k = same.index(s["id"]) if s["id"] in same else 0
        pick = ps[k % len(ps)]
        # v59z45 (USER s8t85 pic 2: defenders bunched / on top of the point; FACT [V log]: cmd_defpos 118 + cmd_defpos_move 172 in 6 min = each Japanese
        # squad got a new position every ~6 s as the known enemies moved, hold_assign 721 vs hold_at_slot 190 - re-slotted before arriving): a squad
        # KEEPS its position DEF_COMMIT_S unless the threat comes within DEF_VANT_KEEP_M of it or swings DEF_REPOS_BRG off the bearing it was chosen for
        c = s.get("dcommit"); tb = self._threat_brg_cached(t, cp, now)
        if c and c[0] == cp and now - c[2] < DEF_COMMIT_S:
            T = tb[1] if tb else None
            near_ = T is not None and math.hypot(T[0] - c[1][0], T[1] - c[1][1]) < DEF_VANT_KEEP_M
            swing_ = T is not None and c[3] is not None and tb[0] is not None and abs(wrap(tb[0] - c[3])) >= DEF_REPOS_BRG
            # v59z120 (USER 2026-11-17: infantry 'leave a capture point/position, run a distance, and then turn around and run back'. FACTS [V log
            # 23:58-00:07]: 93 defence positions, 72 moved > 30 m from the squad's last one for the SAME point, up to 388 m in 10 s (t2 sq3
            # openbasecammo 00:00:17 (23,413) facing -54 '1 known enemies 274 m' -> 00:00:27 (370,586) facing 114 '1 known enemies 275 m');
            # cmd_defpos_recommit 116, holders released 76 times, hold slots given 1656 / reached 160. The threat is the nearest group of known
            # enemies within DEF_REACH_M 300 m (memory 20 s) - one soldier seen on the other side swings it): a swing must LAST DEF_SWING_S
            # before the squad takes a new position; a threat that comes within DEF_VANT_KEEP_M of the position still moves it at once [D]
            if swing_ and not near_:
                s0_ = s.get("swing_t")
                if s0_ is None: s["swing_t"] = s0_ = now
                if now - s0_ < DEF_SWING_S: self.ctx.inc("cmd_defpos_swing_wait"); return c[1]
            else: s.pop("swing_t", None)
            if not near_ and not swing_: return c[1]
            s.pop("swing_t", None); self.ctx.inc("cmd_defpos_recommit")
        s["dcommit"] = (cp, pick, now, tb[0] if tb else None); return pick

    def _threat_brg_cached(self, t, cp, now):
        """-> (bearing point -> threat, threat (x, z)) or None, cached 2 s per (team, point)"""
        cc = self.__dict__.setdefault("_tbc", {}); key = (t, cp); c = cc.get(key)
        if c and now - c[0] < 2.0: return c[1]
        T, _ = self._threat(t, cp, now); cpd = self.nav.cps or {}; r = None
        if T is not None and cp in cpd: r = (math.degrees(math.atan2(T[0] - cpd[cp][0], T[1] - cpd[cp][1])), T)
        cc[key] = (now, r); return r

    def task_of_bots(self, bots):
        """v59z39 ferry: the task point most of these bots' squads have (None if none)"""
        n = {}
        for j in bots:
            s = self.squad_of(j)
            if s and s["task"] and self.active.get(self.of[j][0]): n[s["task"][1]] = n.get(s["task"][1], 0) + 1
        return max(n, key=n.get) if n else None

    def hold(self, i, b, pl, now):
        """True = this travelling bot waits this tick (loose cohesion): a member far ahead of its leader, or a leader before an attack point
        waiting for half of its squad. Only for bots whose OBJ point is the squad task."""
        if SQUAD_LOOSE and not REGROUP_ON: return False   # s8t506: both waits are off since v59z72 / v59z52 - every way below ends in False (11-42 thousand calls a round)
        s = self.squad_of(i)
        if not s or not s["task"] or pl.get("cp") != s["task"][1] or not self.active.get(self.of[i][0]): return False
        if getattr(self, "fm", None) is not None and self.fm.role(i) is not None: return False   # v59z47: fire and movement sets the pace
        cp = s["task"][1]; L = s.get("leader")
        if L is None or not self._foot(L): return False
        sv_ = (getattr(self.perc, "seen", None) or {}).get(i) if self.perc is not None else None
        if sv_ and now - sv_[1] < COH_SEEN_S: self.wait.pop(i, None); self.ctx.inc("cmd_hold_initiative"); return False   # v59z52: own initiative in contact
        if L != i:
            if SQUAD_LOOSE: return False   # v59z72: no waiting for the leader
            w = self.wait.get(i)
            if w and now < w[1] and now - w[0] > COH_WAIT_S: return False   # waited enough: cool-down
            pL = self.ctx.plan.get(L)
            if not pL or pL.get("state") not in ("OBJ", "OBJHOLD") or pL.get("cp") != cp: self.wait.pop(i, None); return False
            bL = self.ctx.bots[L]; di = self.nav.dist(cp, b["x"], b["z"]); dL = self.nav.dist(cp, bL["x"], bL["z"])
            if di is None or dL is None or not (di < dL - COH_AHEAD_M and math.hypot(b["x"] - bL["x"], b["z"] - bL["z"]) > COH_M):
                if w and now - w[0] <= COH_WAIT_S: self.wait.pop(i, None)
                return False
            if not w or now >= w[1]: self.wait[i] = w = [now, now + COH_WAIT_S + COH_COOL_S]; self.ctx.inc("cmd_wait_start")
            self.ctx.inc("cmd_hold_ahead"); return True
        if not REGROUP_ON or s["task"][0] != "attack" or pl.get("state") != "OBJ" or s.get("regrouped") == s["t_task"]: return False   # once per squad task; v59z52 off
        dL = self.nav.dist(cp, b["x"], b["z"])
        if dL is None or dL > ASSAULT_M: return False
        grp = [m for m in s["members"] if m != i and self._foot(m) and (self.ctx.plan.get(m) or {}).get("state") in ("OBJ", "OBJHOLD")
               and (self.ctx.plan.get(m) or {}).get("cp") == cp]
        near = sum(1 for m in grp if math.hypot(self.ctx.bots[m]["x"] - b["x"], self.ctx.bots[m]["z"] - b["z"]) <= REGROUP_M)
        req = math.ceil(REGROUP_FRAC * len(grp))
        if s.get("regroup_t", (None,))[0] != s["t_task"]: s["regroup_t"] = (s["t_task"], now)
        t0 = s["regroup_t"][1]
        if near >= req or now - t0 > REGROUP_MAX_S:
            s["regrouped"] = s["t_task"]; self.ctx.inc("cmd_regroup_" + ("ok" if near >= req else "timeout"))
            if self.ctx.stats.get("cmd_regroup_log", 0) < 60 and (grp or now > t0):
                self.ctx.inc("cmd_regroup_log")
                self.ctx.log(f"SQUAD t{self.of[i][0]} sq{s['id']} leader bot{i} assault on {cp} after {now - t0:.0f} s regroup: {near}/{len(grp)} within {REGROUP_M:.0f} m"
                             + ("" if near >= req else " (time limit)"))
            return False
        self.ctx.inc("cmd_hold_regroup"); return True
