"""v47a phase 2 of vision navigation (user 14:49: bots must find their own way through buildings / storeys; option 3).
FACTS (s3b survey, Soviet-HQ building): own-ray scans see floors (37.9 / 41.1 / 44.3 / 47.6), walls 1-3 m away, room openings and a
stair run (floor -1.3 m at 2 m, -2.1 m at 3 m toward 30 deg from the top floor). rayx returns kind 2 for TERRAIN hits (bestRay in
bf42ai.c), 1 for objects (building floors are objects).
DESIGN (values are design choices):
- Map3D: team-shared live graph of walkable floor points seen by scans. A scan from the bot's floor point casts, per direction, floor
  rays straight down at STEP_M .. RANGE_M and a chest ray from the bot's chest to each sample's chest height; walking outward, a sample
  is walkable if its floor is within RISE_M of the previous one and the chest ray reaches it. Consecutive walkable samples are linked.
  Points within MERGE_XZ / MERGE_Y of an existing node are the same node.
- Descend controller: a bot more than ENTER_AGL above the terrain (upper storey) plans on the graph: goal = a TERRAIN floor point
  (outside, ground level); if none is known, the unscanned node with the lowest (walk + W_DOWN x height) - frontier exploration that
  prefers going down. It walks node to node (the normal mover), scans at every unscanned node it reaches, and leaves the mode on terrain
  ground with an open pathmap cell. A blocked segment (mover STUCK) or SEG_S without arrival removes that link.
"""
import heapq, json, math, os, time
from . import switches as _sw
from . import climb as _climb, gunclock as _gunclock, ledgeout, navrules, vehblock
from . import deadexit
SCAN_PENDING = object()   # v49c: _scan_async still waiting for ray replies
# v59m (USER 2026-11-05 s8t14: stutter near the end, 'maybe when the landing craft hit the beaches and the soldiers disembark').
# FACTS [V s8t14 bf42brain.log + BF42AI.log CAL ticks]: every 2 s window with 400+ nav3d scan rays had slow brain loops (21 windows, mean
# 1161 rays) and none without (44 windows, mean 27); the DLL CAL lines (first frame after each 100 ms on foot) show slow GAME frames
# (156-234 ms gaps, normal max 141) in the same pattern (26 s run, +8 s, +10 s). Cause: soldiers stepping out of beached landing craft stand
# inside the hull (agl 2.4-3.5) -> nav3d; bot32 rescanned 17x, bot19 14x, bot52 12x at ~400 rays each; one scan start per TICK was allowed
# (~30/s over all bots) and each round's rays (up to ~200) were all cast in ONE game frame (DLL: object ray + terrain ray + a reply packet each).
N3_MAX_JOBS = 1          # [D] scan jobs running at once over all bots (others stand until it ends)
N3_RAYS_PER_TICK = 32    # [D] nav3d rays sent per brain tick (= per game frame); a ~400-ray scan now spreads over ~13 frames (~0.4 s)
N3_JOB_STALE_S = 2.0     # [D] a scan job not advanced for this long (its bot left nav3d / died) is dropped so it cannot block the queue
N3_RESCAN_XZ, N3_RESCAN_DY = 1.5, 0.5   # [D] no new scan within this xz / height of the last one for 5 s (was 0.6 m xz only; bot32 drifted ~1 m)

DIRS = 12
STEP_M, RANGE_M = 0.5, 3.0
RISE_M = 0.6
RISE_DIAG_M = 0.8
GRID_M, GRID_R = 0.5, 2.5   # v47f DESIGN grid scan
LOW_UP, HIGH_UP = 1.2, 2.9   # v47f DESIGN: down-ray starts above the bot's floor (storeys ~3.2-3.3 m apart, survey s3b)
FLOOR_UP, DOWN_M = 1.7, 6.0
CHEST = 1.0
MERGE_XZ, MERGE_Y = 0.35, 0.3   # < the 0.5 m sample spacing (0.6/0.45 merged stair steps in the offline test)
ENTER_AGL, EXIT_AGL = 2.0, 1.0
EXIT_OPEN_TRY_S = 3.0   # [D] v58z3: s without 0.5 m progress toward the chosen open cell -> next cell
EXIT_OPEN_MAX = 4       # [D] v59z223
# s8t336 BLOCKED CELL, ONE-NODE EXIT (FACTS [V r1-r6 + scratchpad t336 check:village, cb_probe6.py on this code]: a man wedged in the lamp-post notch at
# (845.0,1027.5) stands in a 2D-blocked cell on building node 110585 (844.75,1027.5), itself a street exit: the rescue's exit route is that one node, and
# _pre_step answered 'GROUND' (n3d_pre_ground) at once - 'RESCUE ... noway after 0.0 s, 0.0 m' every 45 s (r4 bot51 x3, bot23 x4, r3 bot4 x6, r6 bot37 8x 'out
# (rescue) after 0 s, 0 scans, 0 segments') - before the v58z2 open-cell walk below ever ran): with no goal, a one-node route and the man's own 2D cell blocked
# while he stands on the ground, the route goes on to that open-cell walk (n3d_pre_ground_blk); its first candidate is the man's last open 2D cell
# (bf42brain last_open - the side he came in from) when it lies within EXIT_OPEN_R, then the nearest as before [D]. Switch 'n3dblkwalk'.
# FACT [V sim s336_foy_fix, first version]: in every state it looped - bot35 (OBJ, nav3d wp follower) on a lumber pile (eu_lumber1_m1, (488,940)) walked the
# 6-node exit route down to its exit node (490.75,48.76,940.0) in a blocked cell, the open-cell walk sent him back over the pile to (487.5,938.5), the start
# node changed, the route took him down again - about once a second for ~8 min (13 CIRCLE lines). So [D]: only in the building rescue / blocked-street-cell
# exit (plan state BLKEXIT - the analysed cases), and never when the man just walked a longer exit route to this node (n3d_pre_ground_arrived -> GROUND as before).
# FACT [V sim s336_foy_fix2]: gated on the CALLING plan it churned - the rescue (BLKEXIT) entered and walked, then in the same tick the OBJ state's own nav3d
# branch (bf42brain 'nav3d.active -> step', the man now 'in' the walker) stepped the same session with its OBJ plan, got GROUND and left; the rescue entered
# again next tick (bot3 285 entries in 10 s; n3d_exit_ground 1196 vs 76). So the gate is the SESSION's: st['bx'] = a BLKEXIT caller stepped it.
# FACTS [V review s8t336 probes t336\rv2\g2_arrive_off.py / g0_resc_sweep.py]: (1) 'arrived' by node identity missed 42 of 69 stop offsets round the lumber-pile
# exit (its entry nodes lie 0.25 m apart, the follower stops up to ARRIVE_M short, the next start node is a neighbour) and 78 of 100 rescue-only runs looped
# back over the pile -> arrived = within ARRIVE_M + one node step of the last route's end; (2) st['bx'] holds the time of the last BLKEXIT step and counts only
# while fresh (BX_FRESH_S), so a session a blocked_exit started and an OBJ walk carried on gets GROUND as before; (3) bf42brain's OBJ branch no longer steps
# a session while a building rescue runs (it saw the arrival first and left, the rescue re-entered without the old route).
BLK_WALK = True
BX_FRESH_S = 1.0   # [D] the rescue / blocked_exit step the session every tick
EXIT_NEAR_M, EXIT_OPEN_R = 1.5, 4   # v58z3: radius 3 -> 4 (bot2's other open cells 3-4 m away); [D] v58z2: an exit path this short from a blocked 2D cell -> nearest open 2D cell within EXIT_OPEN_R m
W_DOWN = 3.0
W_GOAL = 2.0        # v47b DESIGN: frontier score = walk + W_GOAL x straight distance to the goal
GOAL_XZ, GOAL_Y = 1.0, 0.8
ARRIVE_M = 0.45   # v47j (g3f: bot22 cut the stair turns with 1 m and fell 5x): nav3d sets pl['arrive_m'] to this for the mover
SEG_S = 8.0
SEG_SPEED = 2.5   # [D] v59z91: m/s a segment walk is given on top of SEG_S (bots walk 3-4.5 m/s)
YIELD = False         # v47n (y1 ON 0/4 reached; y2 OFF lone bot5 also failed, 14/14 failures without a teammate) - off by default; was DESIGN (g3k: all 4 test bots in one 3x3 m stairwell 18:12:15-45, same frontier, fell back to 37.8)
YIELD_DY = 0.3        # a segment with |dy| >= this is a stair segment
YIELD_XZ, YIELD_Y = 2.0, 2.5   # a teammate this close to the stair segment's end node occupies it
YIELD_MAX_S = 12.0    # wait at most this long, then go anyway
SLOPE_DY = 0.15      # v47x DESIGN: links with at least this height change get the extra clearance rays
CLEAR_HI = (1.0, 1.4)   # v47x DESIGN: extra centre rays at handrail heights above the path line
CLEAR_SIDE = 0.25     # v47x DESIGN: shoulder offset of the two side rays (soldier half width 0.29 m, REFERENCE 3.3)
CLEAR_UP = 0.6       # v47o DESIGN: link clearance ray height above the floor samples (below window sills)
LINK_CLEAR = True
try:   # v47o A/B switch: BF42AI\n3dclear.txt '0' = off
    LINK_CLEAR = _sw.raw("n3dclear").strip() != "0"
except OSError: pass
try:   # v47n A/B switch: BF42AI\n3dyield.txt '0' = off (logging stays on)
    YIELD = _sw.raw("n3dyield").strip() != "0"
except OSError: pass
OFF_Y, OFF_XZ = 2.0, 2.0   # v47p (y2: bot5 on the 41.0 floor timed out on a 38.6-level segment and unlinked it): a failed segment is
                           # only unlinked when the bot is within these of the segment's start node
MATE_BLOCK_M = 1.5    # a failed segment with a teammate this close is not unlinked (cause = bot, not geometry)
WALK = False         # v47r (w1 walk 2.8-3.1 m/s, w2 run 2.8-2.9 m/s: slot 12 does not change speed - off; n3dwalk.txt "1" = on)
try:
    WALK = _sw.raw("n3dwalk").strip() != "0"
except OSError: pass
MVNAV = False        # v47s (m1 ON 30 falls / 4 climbers, 1 reached; OFF t1 w2 m2: 2.5-4 falls per climber, same reach) - off; n3dmv.txt "1" = on
try:
    MVNAV = _sw.raw("n3dmv").strip() != "0"
except OSError: pass
WPNAV = True         # v47t DESIGN: nav3d paths on the DLL v90 per-frame waypoint follower ('wp'); n3dwp.txt '0' = off
try:
    WPNAV = _sw.raw("n3dwp").strip() != "0"
except OSError: pass
STALL_S, STALL_M, STALL_MATE_M = 1.0, 0.15, 1.0   # v47w DESIGN: stall window / movement threshold / teammate guard (no unlink)
STALL_REPEAT_M, STALL_REPEAT_S = 1.5, 20.0   # [D] v49s: a goal walk failing again this close / this soon gives up
HAIRPIN_DEG = 120.0   # [D] v49v: a path corner this sharp ends the list sent to the DLL follower (stop at the corner, then turn)


def hairpin_cut(G, pcur, P, nmax):
    """v49v: number of points of P to send: up to and including the first corner turning >= HAIRPIN_DEG (from pcur -> P[0] -> P[1] ...), else nmax."""
    pts = ([G.p(pcur)] if pcur is not None else []) + [G.p(k) for k in P[:nmax + 1]]; off = 1 if pcur is not None else 0
    for j in range(1, len(pts) - 1):
        A, C, B = pts[j - 1], pts[j], pts[j + 1]
        h1 = math.atan2(C[0] - A[0], C[2] - A[2]); h2 = math.atan2(B[0] - C[0], B[2] - C[2])
        if math.hypot(C[0] - A[0], C[2] - A[2]) > 0.05 and math.hypot(B[0] - C[0], B[2] - C[2]) > 0.05 and abs((math.degrees(h2 - h1) + 180) % 360 - 180) >= HAIRPIN_DEG:
            return min(nmax, j - off + 1)
    return min(nmax, len(P))
TRACE_N = 30         # v47q: ticks kept for the fall trace
FALL_M = 1.5          # bot more than this below its current node = fell (v47v: 1.5 with the real FOOT_UP; was 1.0 with 0.2 = 1.8 real)
FOOT_UP = 1.0        # v47v: position point ~1.0 m above the floor it stands on (core.py; t1 trace 45.27 on 44.27) - was 0.2 (bug)
REENTER_S = 15.0
# s8t494 N3RESUME. FACT [V server round 12-21 17:55:43 FH Alpenfestung]: bot29, 8 m up at a window of a house, was on his way down when a rifle fired at him (leave 'fire'); 5 s later the fight was
# over and he was sent on - REENTER_S (meant for a man who HAS come down) kept the walker off him for 15 s, twice: he pressed at the outer wall on the ground map's route (7 of the round's 27 STUCK).
# RULE [D]: a walk that a shot / a hit broke off may go on after RESUME_S.
N3RESUME_ON = _sw.flag("n3resume", True); RESUME_S, RESUME_WHY = 2.0, ("fire", "hit")
# v59z223 A MAN OUTSIDE A WALL IS NOT INSIDE (USER 2026-12-01: 'Yes, fix it' - the open fault of s8t322). FACTS [V 118 brain logs, cls323.py / kind323.py /
# meas323.py, real collision shapes of Omaha / Anzio / Mimoyecques]: 2482 of 5155 N3FAIL lines of the building walker are ONE-POINT legs (the way to the
# start node itself), 663 jams, 2484 s in all, the longest 96 s. Between the man and that node stood a wall in 834 of 1265 looked at, a ledge / trench
# side higher than a step in 192, a mate in 96, nothing in 140. On the ground 635 of 641 (Omaha); 437 of them on an OPEN cell of the walking map.
# Causes: (1) active() gave a man back to the walking map only below EXIT_AGL 1.0 over the terrain, but a man standing on the ground IS at 1.0 (median
# 0.999, 1 % 0.825, 99 % 1.275; every one of 3981 below 1.35): standing still at 1.00 or 1.01 he was held for good; (2) the start node was the nearest
# one within PRE_START_M 1.5 m, through walls; (3) a stall on that leg blocked nothing (no link in it) -> the same plan again; (4) bwalk handed over to
# the building walker 1 m from any node, the other side of a wall included.
# Men inside stand within 0.45 m of a node (Omaha 99.3 %, Mimoyecques 90.8 %), men outside on the ground beside a building do so in 11 / 33 %.
# RULES [D]: a node within ON_MAP_M / ON_MAP_DY is 'on the building map' = the start node as before; else up to START_N nodes within PRE_START_M (START_SEP
# apart) are looked at with four rays each (floor + 1.3 / 1.0 / 0.7 / 0.4 m; bodies and, for the lowest, terrain do not count): the first with a free way is
# the start; none -> no start from here (kept NOSTART_S for this 0.5 m spot): an exit walk on the ground goes back to the walking map, a goal walk fails
# or goes on along the walking map (bwalk). A stall on the first leg without a mate near drops that node for that spot. A plan whose leg the man has
# left by STRAY_M (a fight, a push) is made anew.
GROUND_AGL, ON_MAP_M, ON_MAP_DY = 1.35, 0.45, 0.6
START_N, START_SEP, START_BAD_R, START_RAY_S, START_KEEP_M = 6, 0.5, 0.3, 0.3, 0.4
START_DY = ((0.3, "c"), (0.0, "m"), (-0.3, "l"), (-0.6, "k"))   # over the position point (1.0 m over the floor)
NOSTART_S, STRAY_M = 60.0, 4.0
# v59z224 NO WAY OUT (USER 2026-12-01 'keep going until you fix everything'). FACTS [V logs since 11-26, stand324.py / nopath324.py]: exit walks with no route on the building map ('PRE no path' 45) or none in own-ray mode
# ('no plan at node' 55) stood 30-52 s until the watchdog let them go to the walking map: NOPATH_S [D] instead; the spot is left to the walking map for NOPATH_KEEP_S
NOPATH_S, NOPATH_KEEP_S = 4.0, 60.0
PRE = None   # v48a: PRECOMPUTED building nav (USER 2026-10-30): n3dpre.txt = level name (Maps\<level>\nav_bld.bin); '0'/missing = off
try:
    _pv = _sw.raw("n3dpre").strip()
    if _pv and _pv != "0": PRE = _pv
except OSError: pass
CROUCHBRK = False   # v48g: crouch through sharp corners (crouch = 1/3 speed, REFERENCE 3.2); n3dcrouch.txt '1' = on
try: CROUCHBRK = _sw.raw("n3dcrouch").strip() == "1"
except OSError: pass
KEEPDLL = False   # v48m: n3dkeep.txt '1' = never drop a point the DLL follower is still steering to (v94a: 47 of 126 brain lists dropped an
                  # unreached DLL point (brain advances at 0.45 m, DLL at 0.3 m); 2 of them -> the corner cut into the newel post)
try: KEEPDLL = _sw.raw("n3dkeep").strip() == "1"
except OSError: pass
KEEP_M, KEEP_S = 0.8, 1.0   # [D] keep it only while the bot is within KEEP_M (xz) of it and for KEEP_S after the brain passed it (orbit guard)
CB_TURN, CB_DIST = 60.0, 1.2   # v48g DESIGN: corner sharper than CB_TURN deg within CB_DIST m -> crouch
PRE_REACH_DY = 0.5   # v48h (pre8b/pre9c: a bot on flight 1 at floor 40.0 'reached' the landing point 41.04 beside it with the old 1.2 m
                     # tolerance and stalled facing the landing edge; map floors match the game exactly - REFERENCE 7.2b)
PCACHE_N = 400       # [D] v59z193: cached PRE routes per team (see _pre_step PLAN CACHE) - the cache starts over beyond this
PRE_START_M = 1.5    # v48a DESIGN: the bot's start node = nearest node of the goal's walkable piece within this xz distance
PRE_FALLBACK_N = 8   # [D] v59z91b: links of a failed segment blocked as a whole when none lies near the bot (2-4 m of path)
PRE_BLOCK_M = 1.0    # v48a DESIGN: on a failed segment, block the raw links of that segment within this distance of the bot
# s8t369 N3RISE (USER 2026-12-08 Wake test 13:34, 'Yes, fix all.'). FACTS [V bf42brain.log 13:37-13:55]: 65 N3FAIL / 63 N3FALL round (1350,113,756) from 13
# US bots at the airfield building, every one 'blocked 0 links': 'seg (1349.25,112.71,755.00)->(1349.25,116.00,759.75)' (3.3 m up in 4.75 m) and 20x a
# start-node segment '(1350.50,112.22,755.75)->(1350.50,112.22,755.75)' with the bot 3.4 m off; 'mate 0.9-1.0 m' (STALL_MATE_M drops the blocks), WATCHDOG
# 'still 20 s' x5 at (1349.8,759.7). [V code] only links within PRE_BLOCK_M and +-1.2 m height of the bot are blocked - the +3.3 m end never.
# RULES [D] (switch n3drise): a failed segment rising more than N3_RISE_DY between its ends has all its links (at most N3_RISE_MAXN) blocked at once;
# a segment N3_MEN_N different men failed (this run, per team) has all its links blocked, a start-node segment the start learned for that spot
# (nostart, at any distance); both whatever teammates stand near (counters n3d_rise_block / n3d_men_block / n3d_men_nostart). 0 = as before.
N3RISE_ON = _sw.flag("n3drise", True)
N3_RISE_DY, N3_RISE_MAXN, N3_MEN_N = 1.5, 16, 2
# s8t369 review N3RISE FIX (USER 2026-12-08 Wake test 13:34). FACTS [V code _pre_fail / navauto.save_bld]: the rise and 2-men rules skipped the teammate
# guard (STALL_MATE_M) and the v59z91b 'left the segment' guard, and their links went into pblk, which bld_learned.json keeps - after LEARN_MIN rounds a
# stair a crowd jammed on was blocked for good. RULES [D] (switch n3drisefix): no rise / men rule with a mate within STALL_MATE_M (counter n3d_rise_mate),
# only mate-free failures count for the men rule, a man off a long segment (v59z91b) learns nothing from them (n3d_rise_offseg), and their links are
# kept in pblk_round - blocked this round, never saved. 0 = as before.
N3RISE_FIX_ON = _sw.flag("n3drisefix", True)
# s8t443 N3VEH (USER Hastings 2026-12-14: 'bots couldn't seem to get into the helicopter on the rooftop and seemed to instead run into walls'). FACT [V bf42brain.log
# 18:52:40 + Maps/EoD_Operation_Hastings/bld_learned.json]: a man walking the Con Thien roof to the parked Mi4T stalled against its hull - 'blocked 7 links'; 13 roof
# links beside the pad had been blocked in two rounds = shut at every start, and the roof had no way down ('PRE no path (learned blocks 7)'). RULE [D] (switch n3dveh):
# a stall within N3_VEH_M (xz) and N3_VEH_DY of a mobile vehicle teaches no link - the vehicle is not the building (as move.py LEARN_VEH_M for the walking map)
# s8t510 MATEWAY. FACTS [V w560-w566, scratch matebear.py]: 85 building-map stalls with a teammate within 1 m; where the log tells his place he stood beside or behind the man in
# 35 of 57. bot33 and bot34 (w566) stood side by side at the corner of a mortar pit, both walking at a point behind its wall: 19 stalls in 35 s, each excused by the other man.
# RULE [D] (switch mateway): a teammate excuses the map only when he stands in the way: before the man, less than MATE_SIDE_M beside his line, or closer than MATE_TOUCH_M
MATEWAY_ON = _sw.flag("mateway", True); MATE_SIDE_M, MATE_TOUCH_M = 0.85, 0.6
N3VEH_ON = _sw.flag("n3dveh", True); N3_VEH_M, N3_VEH_DY = 8.0, 3.5
# v59z207 MAKING WAY IN BUILDINGS (USER 2026-11-29 Omaha test 13:56 + screenshot of Allied men packed on the west-bunker stairs: 'sometimes on the
# bunker stairs, bots would stop and create huge bottlenecks. Please fix this.'). FACTS [V replay_20261129-135637 (session scratchpad rep_stairs.py,
# stair_why.py) + bf42brain.log]: the west bunker's main flight (944-945, floor 36.5 -> 40.3, z 1137.8 -> 1143.8) is one man wide; 2043 Allied
# soldier-seconds standing inside the west bunker (east 92), up to 8.6 men standing within 3 m of each other on that flight. 14:05:46-14:06:30: a
# dozen walkers going UP (BLD link 9 / 10, exits toward commandpost) met bot10 coming DOWN (a gun walk to gun 15 on the floor below, 46.6 m through
# the building) - 'N3FAIL bot10 PRE stall ... mate 0.9 m' and the same for bots 56 / 30 / 12 / 22 / 31 / 4: ~60 stall replans of the same route in
# 45 s, nobody gave way. Holders whose slot had no walking route 'hold where it stands' on the flight or its landing (HOLDUNREACH bot4
# (945.0,1137.8), bot19 (945.0,1136.3), bot52 (944.9,1134.7), bot30, bot62). [V code] the PRE walker had no rule for a man in its way: a stall with
# a team-mate < STALL_MATE_M blocks no link and replans the same route; the old own-ray YIELD (v47n) is off and never ran on the PRE map.
# RULES [D]:
# - HEAD-ON: a team-mate walking the building map within MW_AHEAD_M ahead on my path whose own path ahead runs through me (MW_HIT_M) -> the side
#   with fewer men walking close behind it (MW_FOLLOW_M; tie: the lower bot index - both sides decide alike) makes way: it walks to the nearest
#   building node (breadth-first, MW_SEARCH_M of walking) that lies MW_CLEAR_M or more off the other side's paths (MW_PASS_M each), not on a
#   stair (a link rising > MW_STAIR_DY), not body-tight, never past the other side's men (MW_MAN_R); waits there MW_WAIT_MIN_S..MW_WAIT_MAX_S
#   until nobody stands on or walks onto its own next MW_PASS_M of path (MW_CLEAR_HOLD_S), then walks on (route replanned).
# - A team-mate STANDING in a walker's way (not walking the building map: a holder, a fighter, a man waiting) that stalls the walker for STALL_S
#   within MW_BLOCK_M makes way the same way, without the wait - its own plan carries on from the new spot.
# - A walker stalled behind a team-mate walking the same way waits in the queue (no 'stall' failure, no replanning).
# - A holder that would hold where it stands on a stair node or on a walkers' passage (a building cell another man's route crossed within
#   MW_BUSY_S, MW_BUSY_R) holds at the nearest node off it.
MW_ON = True
try: MW_ON = _sw.raw("n3dmkway").strip() != "0"   # A/B switch: BF42AI\n3dmkway.txt '0' = off
except OSError: pass
MW_AHEAD_M, MW_PASS_M, MW_HIT_M, MW_BLOCK_M, MW_FOLLOW_M = 3.0, 6.0, 0.7, 1.4, 4.0
MW_CLEAR_M, MW_MAN_R, MW_MATE_GAP_M, MW_SEARCH_M, MW_MAX_EXP, MW_STAIR_DY = 1.3, 0.6, 0.9, 9.0, 4000, 0.1
MW_WALK_S, MW_WAIT_MIN_S, MW_WAIT_MAX_S, MW_CLEAR_HOLD_S, MW_COOL_S, MW_CHECK_S = 10.0, 1.5, 15.0, 0.8, 2.0, 0.3
MW_BUSY_S, MW_BUSY_R, MW_TRAFFIC_MAX = 120.0, 0.75, 60000


def _pl_ds(px, py, pz, poly, dy_max=1.6):
    """v59z207: (horizontal distance, distance along the polyline of its nearest point) from (px, floor py, pz) to polyline poly [(x, floor y, z), ...];
    parts more than dy_max above / below do not count -> (99, 0) when none is near in height"""
    if not poly: return 99.0, 0.0
    if len(poly) == 1: return (math.hypot(px - poly[0][0], pz - poly[0][2]), 0.0) if abs(py - poly[0][1]) <= dy_max else (99.0, 0.0)
    best = (99.0, 0.0); acc = 0.0
    for (ax, ay, az), (bx, by, bz) in zip(poly, poly[1:]):
        sx, sz = bx - ax, bz - az; L2 = sx * sx + sz * sz; L = math.sqrt(L2)
        t = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((px - ax) * sx + (pz - az) * sz) / L2))
        if abs(py - (ay + t * (by - ay))) <= dy_max:
            d = math.hypot(px - (ax + t * sx), pz - (az + t * sz))
            if d < best[0]: best = (d, acc + t * L)
        acc += L
    return best
def _pl_d(px, py, pz, poly, dy_max=1.6): return _pl_ds(px, py, pz, poly, dy_max)[0]
def _pl_dir(poly, L=2.0):
    """v59z207: unit (dx, dz) from the polyline's start to its point L m along (or its end)"""
    acc = 0.0; x0, z0 = poly[0][0], poly[0][2]; ex, ez = poly[-1][0], poly[-1][2]
    for (ax, _, az), (bx, _, bz) in zip(poly, poly[1:]):
        d = math.hypot(bx - ax, bz - az)
        if acc + d >= L and d > 1e-6: f = (L - acc) / d; ex, ez = ax + f * (bx - ax), az + f * (bz - az); break
        acc += d
    n = math.hypot(ex - x0, ez - z0) or 1.0
    return (ex - x0) / n, (ez - z0) / n


class Map3D:
    def __init__(self):
        self.nodes = []      # dict x y z ground scanned
        self.adj = {}        # id -> set(id)
        self.grid = {}       # (int x, int z) -> [ids]

    def find(self, x, y, z, rxz=MERGE_XZ, ry=MERGE_Y):
        best = None
        for gx in (int(math.floor(x)) - 1, int(math.floor(x)), int(math.floor(x)) + 1):
            for gz in (int(math.floor(z)) - 1, int(math.floor(z)), int(math.floor(z)) + 1):
                for k in self.grid.get((gx, gz), ()):
                    n = self.nodes[k]; d = math.hypot(n["x"] - x, n["z"] - z)
                    if d <= rxz and abs(n["y"] - y) <= ry and (best is None or d < best[0]): best = (d, k)
        return best[1] if best else None

    def add(self, x, y, z, ground):
        k = self.find(x, y, z)
        if k is not None:
            if ground: self.nodes[k]["ground"] = True
            return k
        k = len(self.nodes); self.nodes.append(dict(x=x, y=y, z=z, ground=ground, scanned=False)); self.adj[k] = set()
        self.grid.setdefault((int(math.floor(x)), int(math.floor(z))), []).append(k)
        return k

    def link(self, a, b):
        if a != b: self.adj[a].add(b); self.adj[b].add(a)

    def unlink(self, a, b):
        self.adj.get(a, set()).discard(b); self.adj.get(b, set()).discard(a)

    def dist(self, a, b):
        p, q = self.nodes[a], self.nodes[b]; return math.sqrt((p["x"] - q["x"]) ** 2 + (p["y"] - q["y"]) ** 2 + (p["z"] - q["z"]) ** 2)

    def dijkstra(self, s):
        d = {s: 0.0}; prev = {}; pq = [(0.0, s)]
        while pq:
            c, k = heapq.heappop(pq)
            if c > d[k]: continue
            for m in self.adj[k]:
                nc = c + self.dist(k, m)
                if nc < d.get(m, 1e9): d[m] = nc; prev[m] = k; heapq.heappush(pq, (nc, m))
        return d, prev


# s8t459 (USER 2026-12-17 21:44 FH Tarawa: 'Axis Bots were stuck in the main base building, which eventually ruined the match as almost all of them could not leave ... the auditor nor
# the map generator corrected this issue after multiple rounds'). FACTS [V replay_20261217-214429 (scratchpad t459 bunker.py), bf42brain.log, Maps/FH_Tarawa-1943 nav_bld.bin / doors.json /
# bld_learned.json, SoldierSpawns.con]: the Japanese 'command7' / 'command8' / 'command1' spawn points lie INSIDE betio_commandbunk_m1 (ground floor y 63.3, upper floor 66.4, roof 69.5);
# its two doors (Betio_Bdoor / Betio_Bdoor2, hp 50) stood all round; 357 Japanese stays inside, 5397 s, 1 man walked out. The building map has the whole bunker as ONE piece (8525
# nodes: ground floor, inner stairs, upper floor, an opening to the roof, the roof, the outside stairs down the west wall - the player walked out that way at 21:55:42-56) whose
# hand-over nodes lie at the west wall; its shortest way out from the ground and upper floors runs THROUGH the south door's slab (scratchpad t459 doorpath) - breach.py shuts a
# standing door's 1 m walking-map cells, never the building map. Men stalled at the shut door, the stalls were learned as blocked building links, and at this round's start 78 were
# in force ('NAVLEARN start: 78 building-route links ... blocked'), 31 inside the bunker - 'NAV3D bot44 PRE no path (learned blocks 78)', 'no way out on the building map',
# 'HOLDUNREACH ... no walking route'.
# DOORBLD (switch doorbld): while a door stands, the building-map links of the nodes in its slab (DOOR_SLAB_N across, its half width + DOOR_SLAB_W along, from DOOR_SLAB_DN under to
# DOOR_SLAB_UP over its foot) are blocked for every team's planning (dblk), apart from the learned ones (never saved).
# LEARNSEAL (switch learnseal): learned blocks never seal a building: at the round start and whenever stalls add learned blocks, in every building-map piece that holds learned blocks,
# the nodes that reach a hand-over node with only the doors shut but not with the learned blocks too are 'sealed'; the learned blocks on the edge of the sealed part are dropped (this
# round and from bld_learned.json) until none is sealed (UNSEAL_ROUNDS at most) - an AUDIT line names them.
# BLDSEAL (switch bldseal): the narrow-passage (bridge) nodes tools/bldseal.py found to be the only way out of a place (spawn, gun, kit) with the doors
# shut (Maps/<key>/bldseal.json 'lift', MAPGEN 48) are opened at the load.
try: DOORBLD_ON = _sw.flag("doorbld", True); LEARNSEAL_ON = _sw.flag("learnseal", True); BLDSEAL_ON = _sw.flag("bldseal", True)
except Exception: DOORBLD_ON = LEARNSEAL_ON = BLDSEAL_ON = True
DOOR_SLAB_N, DOOR_SLAB_W, DOOR_SLAB_DN, DOOR_SLAB_UP, UNSEAL_ROUNDS, UNSEAL_MIN, UNSEAL_PIECE_MAX, UNSEAL_GAP_S = 0.7, 0.4, 0.8, 1.2, 8, 5, 80000, 20.0   # [D]
# s8t459 OWNDOOR (USER 2026-12-17 after the fifth Tarawa test: 'that downstairs door should be marked as a destroyable object ... bots should destroy
# said objects when beneficial to whatever they're trying to accomplish'). FACTS [V]: the command bunker's two doors (Betio_Bdoor / Bdoor2, hp 50,
# material 30) ARE in doors.json as team 1 (Japanese) doors; breach.py only ever sent the OTHER team at a door (an enemy door that guards a point),
# so the Japanese walled in behind their own south door never blew it. RULE [D]: when a building-map plan of team t starts within OWNDOOR_NEAR_M of
# a standing door of team t (or of nobody) and that door's slab is in its way - the plan with that one door open crosses the slab and is
# OWNDOOR_GAIN_M or more shorter, or it is the only way - the walker notes a wish (door, bot, gain) in door_wish; breach.py (_wanted) sends one of
# team t's charge carriers at the door once OWNDOOR_N men wished it inside OWNDOOR_WIN_S (one 'only way' wish is enough). Cost: one extra plan per
# bot per OWNDOOR_GAP_S, only near such a door, only when the shut-door plan is long enough to lose OWNDOOR_GAIN_M, results cached per start node.
# Switch owndoor 0 = no wishes (breach.py then never sends a team at its own door).
try: OWNDOOR_ON = _sw.flag("owndoor", True)
except Exception: OWNDOOR_ON = True
OWNDOOR_NEAR_M, OWNDOOR_GAIN_M, OWNDOOR_GAP_S, OWNDOOR_WIN_S, OWNDOOR_N = 40.0, 20.0, 15.0, 120.0, 2   # [D]
def extra_links(G, folder):
    """s8t510: the ladders (LADDERLINK) and the jumps (HOPLINK) of a map as links of its building map -> (ladders, jumps)"""
    n = G.add_ladders(os.path.join(folder, "ladders.json")); h = 0
    try:
        d = json.load(open(os.path.join(folder, "bldseal.json")))
        if d.get("nav_bld_size") == os.path.getsize(os.path.join(folder, "nav_bld.bin")): h = G.add_hops(d.get("hops"))
    except (OSError, ValueError, AttributeError, TypeError, IndexError): pass
    if G.lad: G.wire_ladders(navrules.wire_cells(folder))
    return n, h
class Nav3D:
    def __init__(self, ctx, nav):
        self.ctx, self.nav = ctx, nav
        self.maps = {1: Map3D(), 2: Map3D()}   # per team (team-shared knowledge, no omniscience across teams)
        self.st = {}                            # bot -> state
        self.left = {}                          # v47c: bot -> time it left the mode (no re-entry for REENTER_S)
        self.budget = 1
        self.team_of = lambda j: None   # v47n: set by bf42brain (hits.team.get)
        self.trace = {}                 # v47q: bot -> recent per-tick lines
        self.waiting = {}               # v47n: bot -> time it started yielding
        self.pg = None; self.pblk = {1: set(), 2: set()}; self.pgoal = {}   # v48a: precomputed graph, learned blocked links per team
        self.dblk = set(); self._dkeys = {}; self._bu = {}; self.unsealed = set()   # s8t459 DOORBLD / LEARNSEAL
        self._dmeta = {}; self.door_wish = {}; self._owc = {}   # s8t459 OWNDOOR: door key -> (team, x, z); key -> {bot: (t, gain)}; check cache
        # v59z207 making way (rules at MW_ON): bot -> make-way job; per team building cell -> (time, bot) of the last route through it; set by bf42brain:
        # mover (drives the step aside), stop_fn(i) (stand + stop the DLL follower), mw_ok(i) (the brain may move this bot now)
        self.mkway = {}; self.mw_cool = {}; self.traffic = {1: {}, 2: {}}
        self.mover = None; self.stop_fn = lambda j: None; self.mw_ok = lambda j: True
        if PRE:
            try:
                from brainlib.navgraph import NavGraph
                root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                self.pg = NavGraph(os.path.join(root, "Maps", PRE, "nav_bld.bin")); nl_ = extra_links(self.pg, os.path.join(root, "Maps", PRE)); self.pg.live()   # s8t441: at the start, not in the middle of a fight
                ctx.log(f"NAV3D PRE map {PRE}: {self.pg.n} nodes loaded, {nl_[0]} ladders and {nl_[1]} jumps link two floors")
                if BLDSEAL_ON:   # s8t459 BLDSEAL: the map build's narrow passages that are the only way out of a building (tools/bldseal.py)
                    try:
                        bp_ = os.path.join(root, "Maps", PRE, "bldseal.json"); bs_ = json.load(open(bp_)) if os.path.exists(bp_) else None
                        if bs_ and bs_.get("nav_bld_size") == os.path.getsize(os.path.join(root, "Maps", PRE, "nav_bld.bin")):
                            lf_ = [k for k in bs_.get("lift") or () if 0 <= k < self.pg.n]
                            for k in lf_: self.pg.bridge[k] = 0
                            self.lifted = set(lf_); bad_ = [p for p in bs_.get("places") or () if p[5] in ("door", "shut", "sealed")]
                            ctx.log(f"BLDSEAL {len(lf_)} narrow-passage nodes opened (the only way out of {sum(1 for p in bs_.get('places') or () if p[5] == 'narrow')} spawns / guns / kits, map build)"
                                    + (f"; no way out with the doors shut: {', '.join(f'{p[0]} {p[1]} ({p[2]:.0f},{p[4]:.0f}) {p[5]}' for p in bad_[:8])}" if bad_ else ""))
                        elif bs_: ctx.log("BLDSEAL bldseal.json is from another building map - not applied (the brain's own check runs: LEARNSEAL)")
                    except Exception as e_: ctx.log(f"BLDSEAL failed {e_!r}")
            except Exception as ex:
                self.pg = None; ctx.log(f"NAV3D PRE map {PRE} NOT loaded ({ex!r}) - own-ray navigation")

    def new_tick(self, now=None):
        self.budget = 1; self._rays_tick = 0; self._dead_tick()
        jobs = self.__dict__.get("sjobs")
        if jobs:
            now = time.time() if now is None else now
            for k in [k for k, j in jobs.items() if now - j["seen"] > N3_JOB_STALE_S]: jobs.pop(k, None); self.ctx.inc("n3d_job_stale")

    @staticmethod
    def _near(M, x, y, z, rxz, ry):
        out = []
        for gx in range(int(math.floor(x)) - 1, int(math.floor(x)) + 2):
            for gz in range(int(math.floor(z)) - 1, int(math.floor(z)) + 2):
                for k in M.grid.get((gx, gz), ()):
                    n = M.nodes[k]
                    if math.hypot(n["x"] - x, n["z"] - z) <= rxz and abs(n["y"] - y) <= ry: out.append(k)
        return out

    def _scan_async(self, i, b, team, now):
        """v49c (t96t: rb_nav3d.scan 65 calls / 2.5 s, 12 SLOW loops of 0.22 s - 4 blocking ray rounds per scan; USER rule: ~31 ms loops):
        the scan as a background job on the ray bus -> SCAN_PENDING until done, then scan()'s result.
        v59m: at most N3_MAX_JOBS jobs at once; each round's rays go out N3_RAYS_PER_TICK per tick (shared by all jobs) - see the header."""
        jobs = self.__dict__.setdefault("sjobs", {}); j = jobs.get(i)
        if j is None:
            if len(jobs) >= N3_MAX_JOBS: self.ctx.inc("n3d_scan_wait"); return SCAN_PENDING
            g = self.scan_g(i, b, team)
            try: req = next(g)
            except StopIteration as e: return e.value
            j = jobs[i] = dict(g=g, todo=list(req.items()), res={}, gm=None, t=now, seen=now); self.ctx.inc("n3d_scan_async"); self.budget -= 1
        j["seen"] = now
        while True:
            if j["gm"] is not None:
                if not (self.ctx.ray_ready(j["gm"]) or now - j["t"] > 0.3): return SCAN_PENDING
                j["res"].update(self.ctx.ray_take(j["gm"])); j["gm"] = None
            if j["todo"]:
                n = N3_RAYS_PER_TICK - getattr(self, "_rays_tick", 0)
                if n <= 0: self.ctx.inc("n3d_ray_defer"); return SCAN_PENDING
                ch = dict(j["todo"][:n]); del j["todo"][:n]; self._rays_tick = getattr(self, "_rays_tick", 0) + len(ch)
                j["gm"] = self.ctx.ray_submit(ch); j["t"] = now; return SCAN_PENDING
            try: req = j["g"].send(j["res"])
            except StopIteration as e: jobs.pop(i, None); return e.value
            j["res"] = {}; j["todo"] = list(req.items())
    def scan(self, i, b, team):
        """blocking form of scan_g (one cast_batch per ray round)"""
        g = self.scan_g(i, b, team)
        try:
            req = next(g)
            while True: req = g.send(self.ctx.cast_batch(req))
        except StopIteration as e: return e.value
    def scan_g(self, i, b, team):
        """v47f GRID scan (g3c N3SCAN: a stair flight that climbs back TOWARD the bot was cut off by the radial chain - +1.4 m at 2 m,
        then +0.9 / +0.7 farther out; and down rays from feet + 1.7 m cannot see steps above that height).
        Floor samples on a GRID_M grid within GRID_R of the bot, two down rays each (from floor + LOW_UP and floor + HIGH_UP), so two
        surfaces per spot (floor and a stair above it). A ray that hits at once (< 0.05 m) started inside something -> no surface.
        A surface is kept if a chest-height ray from the bot reaches its chest height (seen from here). Grid neighbours (8) are linked
        if their height step is <= RISE_M (orthogonal) / RISE_DIAG_M (diagonal). Returns the bot's floor node id or None."""
        x, y, z = b["x"], b["y"], b["z"]
        o = (yield {f"n{i}_o": (i, (x, y + FLOOR_UP, z), (0.0, -DOWN_M, 0.0))}).get(f"n{i}_o")
        self.ctx.inc("n3d_scans"); self.ctx.inc("n3d_rays")
        if not o or o[0] == 0: self.ctx.inc("n3d_noown"); return None
        yf = y + FLOOR_UP - o[1]; M = self.maps[team]
        k0 = M.add(x, yf, z, o[0] == 2); M.nodes[k0]["scanned"] = True
        for k in self._near(M, x, yf, z, 1.0, 0.6):
            if k != k0: M.link(k0, k)
        R = int(GRID_R / GRID_M); pts = [(gx, gz) for gx in range(-R, R + 1) for gz in range(-R, R + 1)
                                         if (gx or gz) and math.hypot(gx, gz) * GRID_M <= GRID_R + 1e-6]
        reqs = {}
        for gx, gz in pts:
            px, pz = x + gx * GRID_M, z + gz * GRID_M
            reqs[f"n{i}_{gx}_{gz}l"] = (i, (px, yf + LOW_UP, pz), (0.0, -DOWN_M, 0.0))
            reqs[f"n{i}_{gx}_{gz}h"] = (i, (px, yf + HIGH_UP, pz), (0.0, -(HIGH_UP - LOW_UP + 0.05), 0.0))   # only the band above the low start
        res = (yield reqs); self.ctx.inc("n3d_rays", len(reqs))
        surf = {}   # (gx, gz) -> list of (floor y, terrain?)
        for gx, gz in pts:
            lst = []
            for tag, up in (("l", LOW_UP), ("h", HIGH_UP)):
                r = res.get(f"n{i}_{gx}_{gz}{tag}")
                if not r or r[0] == 0 or r[1] < 0.05: continue
                fy = yf + up - r[1]
                if all(abs(fy - q[0]) > 0.3 for q in lst): lst.append((fy, r[0] == 2))
            surf[(gx, gz)] = lst
        req2 = {}
        for (gx, gz), lst in surf.items():
            for j, (fy, _) in enumerate(lst):
                req2[f"n{i}_{gx}_{gz}c{j}"] = (i, (x, yf + CHEST, z), (gx * GRID_M, fy - yf, gz * GRID_M))
        res2 = (yield req2) if req2 else {}; self.ctx.inc("n3d_rays", len(req2))
        node = {(0, 0): [(yf, k0)]}; added = 0
        for (gx, gz), lst in surf.items():
            for j, (fy, terr) in enumerate(lst):
                r = res2.get(f"n{i}_{gx}_{gz}c{j}"); seg = math.sqrt((gx * GRID_M) ** 2 + (gz * GRID_M) ** 2 + (fy - yf) ** 2)
                if r is None or (r[0] != 0 and r[1] < seg - 0.15): continue
                k = M.add(x + gx * GRID_M, fy, z + gz * GRID_M, terr); node.setdefault((gx, gz), []).append((fy, k)); added += 1
        cand = []
        for (gx, gz), lst in node.items():
            for ox, oz in ((1, 0), (0, 1), (1, 1), (1, -1)):
                other = node.get((gx + ox, gz + oz))
                if not other: continue
                lim = RISE_DIAG_M if ox and oz else RISE_M
                for fa, ka in lst:
                    for fb, kb in other:
                        if abs(fa - fb) <= lim: cand.append((gx, gz, fa, ka, gx + ox, gz + oz, fb, kb))
        res3 = {}; rays3 = []
        if LINK_CLEAR and cand:   # v47o (y1: flat segments failed with no teammate near - links never checked the gap between samples)
            for q, c in enumerate(cand):
                ax_, az_ = x + c[0] * GRID_M, z + c[1] * GRID_M; vx_, vz_ = (c[4] - c[0]) * GRID_M, (c[5] - c[1]) * GRID_M; vy_ = c[6] - c[2]
                offs = [(0.0, CLEAR_UP)]
                if abs(vy_) >= SLOPE_DY:
                    # v47x (r1: mid-flight -> landing links across a banister - posts with gaps pass the one centre ray): sloped links also
                    # need clear rays at handrail heights and a shoulder-width apart (DESIGN: CLEAR_HI, CLEAR_SIDE; gap widths unmeasured)
                    L_ = math.hypot(vx_, vz_) or 1.0; px_, pz_ = vz_ / L_, -vx_ / L_
                    offs += [(0.0, h_) for h_ in CLEAR_HI] + [(sd * CLEAR_SIDE, CLEAR_UP) for sd in (-1.0, 1.0)]
                for j, (sd, up) in enumerate(offs):
                    ox_, oz_ = (px_ * sd, pz_ * sd) if sd else (0.0, 0.0)
                    rays3.append((q, f"n{i}_k{q}_{j}", (i, (ax_ + ox_, c[2] + up, az_ + oz_), (vx_, vy_, vz_))))
            res3 = (yield {rid: rq for _, rid, rq in rays3}); self.ctx.inc("n3d_rays", len(rays3))
        blocked_q = set()
        for q, rid, rq in rays3:
            r = res3.get(rid)
            if r is None or r[0] == 0 or r[1] < 0.05: continue   # no hit, or the ray started inside geometry (a wall beside the node)
            seg = math.sqrt(rq[2][0] ** 2 + rq[2][1] ** 2 + rq[2][2] ** 2)
            if r[1] < seg - 0.05: blocked_q.add(q)
        links = cut = 0
        for q, c in enumerate(cand):
            if q in blocked_q: cut += 1; continue
            M.link(c[3], c[7]); links += 1
        self.ctx.inc("n3d_linkcut", cut)
        self.ctx.inc("n3d_points", added)
        if self.ctx.stats.get("n3d_scanlog", 0) < 600:
            self.ctx.inc("n3d_scanlog")
            hi = sum(1 for lst in node.values() for fy, _ in lst if fy - yf > 0.4); lo = sum(1 for lst in node.values() for fy, _ in lst if fy - yf < -0.4)
            self.ctx.log(f"N3SCAN bot{i} at ({x:.1f},{yf:.1f},{z:.1f}) {len(pts)} spots, {added} surfaces seen ({hi} higher, {lo} lower), {links} links ({cut} cut by clearance), {len(reqs) + len(req2) + len(rays3) + 1} rays")
        return k0

    def _mates(self, i, team):
        """v47n: live infantry teammates (other than i) as (j, b)."""
        return [(j, o) for j, o in self.ctx.bots.items() if j != i and o.get("kind") == 2 and self.team_of(j) == team]

    def _veh_near(self, b):
        """s8t443 N3VEH: a mobile vehicle (parked or not) within N3_VEH_M (xz) and N3_VEH_DY of the man"""
        try:
            for v_ in (getattr(getattr(self.ctx, "vehmod", None), "v", None) or {}).values():
                if not v_.get("mobile") or v_.get("x") is None or v_.get("y") is None: continue
                if abs(v_["y"] - b["y"]) <= N3_VEH_DY and (v_["x"] - b["x"]) ** 2 + (v_["z"] - b["z"]) ** 2 <= N3_VEH_M * N3_VEH_M: return True
        except Exception: self.ctx.inc("n3d_veh_exc")
        return False
    def _mate_d(self, i, b, team):
        ds = [math.sqrt((o["x"] - b["x"]) ** 2 + (o["y"] - b["y"]) ** 2 + (o["z"] - b["z"]) ** 2) for _, o in self._mates(i, team)]
        return min(ds) if ds else 99.0

    def _mate_way(self, i, b, team, n):
        """s8t510 MATEWAY (rule at MATEWAY_ON): distance of the nearest teammate who stands in b's way to node n (99: nobody does)"""
        if not MATEWAY_ON or n is None or self.pg is None: return self._mate_d(i, b, team)
        p = self.pg.p(n); dx, dz = p[0] - b["x"], p[2] - b["z"]; L = math.hypot(dx, dz)
        if L < 0.05: return self._mate_d(i, b, team)
        best = 99.0
        for _, o in self._mates(i, team):
            ox, oz = o["x"] - b["x"], o["z"] - b["z"]; d = math.sqrt(ox * ox + (o["y"] - b["y"]) ** 2 + oz * oz)
            if d < best and (d < MATE_TOUCH_M or ((ox * dx + oz * dz) > 0.0 and abs(ox * dz - oz * dx) < MATE_SIDE_M * L)): best = d
        if best > STALL_MATE_M and self._mate_d(i, b, team) < STALL_MATE_M: self.ctx.inc("n3d_mate_beside")
        return best
    def _seg_fail(self, i, b, st, M, a, why, team):
        """v47n: log a failed segment (from node a to path[0]); unlink it unless a teammate is in the way (YIELD)."""
        n = st["path"][0]; A, B = M.nodes[a], M.nodes[n]; md = self._mate_d(i, b, team)
        off = abs(b["y"] - A["y"]) > OFF_Y or math.hypot(b["x"] - A["x"], b["z"] - A["z"]) > OFF_XZ   # v47p: bot is not on this segment
        keep = off or (YIELD and md < MATE_BLOCK_M)
        self.ctx.inc("n3d_" + why + ("_offseg" if off else "_bybot" if keep else ""))
        if self.ctx.stats.get("n3d_faillog", 0) < 300:
            self.ctx.inc("n3d_faillog")
            self.ctx.log(f"N3FAIL bot{i} {why} seg ({A['x']:.1f},{A['y']:.1f},{A['z']:.1f})->({B['x']:.1f},{B['y']:.1f},{B['z']:.1f}) dy {B['y'] - A['y']:+.2f} "
                         f"bot at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) d {math.hypot(B['x'] - b['x'], B['z'] - b['z']):.2f} mate {md:.1f} m {'OFFSEG kept' if off else 'KEPT' if keep else 'unlinked'}")
        if not keep: M.unlink(a, n)
        st["path"] = []

    def blocked_here(self, b):
        """v49x/v49y: the bot stands on a building node inside a blocked 2D cell with no open 2D cell within 1 m (street map cannot route it)"""
        kc = self.nav._k(b["x"], b["z"]) if self.nav else None
        return self.pg is not None and kc is not None and self.nav.grid[kc] and self.nav.open_k(b["x"], b["z"], 1) is None \
            and self.pg.nearest(b["x"], b["y"] - FOOT_UP, b["z"], 0.6, 0.6) is not None

    def on_map(self, b, allow=None, r=ON_MAP_M):
        """v59z223: the building-map node the man stands on (None: he is beside the map, e.g. outside a wall)"""
        return self.pg.nearest(b["x"], b["y"] - FOOT_UP, b["z"], r, ON_MAP_DY, allow=allow) if self.pg is not None else None

    def _reach(self, k):
        """v59z223: walking-map cell k has a way to a control point (no field = not known = True)"""
        f = getattr(self.nav, "field", None)
        return not f or any(v[k] != 65535 for v in f.values())

    def dead_exits(self):
        """s8t500 DEADEXIT (rules in deadexit.py), once per loaded map: exits onto ground that leads nowhere lose their mark"""
        self._dead = {}; self._dead_ver = getattr(self.nav, "fields_ver", 0); self._dead_job = None
        if not deadexit.DEADEXIT_ON or self.pg is None or self.nav is None or not getattr(self.nav, "field", None): return
        try: r = deadexit.apply(self.pg, self.nav, self._reach)
        except Exception as e_: self.ctx.inc("n3d_dead_exc"); self.ctx.log(f"DEADEXIT failed {e_!r}"); return
        if r is not None: self.__dict__.pop("_pcache", None); self.ctx.log(f"DEADEXIT {r[0]} exits of the building map in {r[1]} places lead to closed ground - no exits any more ({r[2]} kept: no other way out; {r[3]:.0f} ms)")

    def _dead_tick(self):
        """the walking fields were made anew (walls, doors, self-audit cells): the exits again, DEAD_MS a loop"""
        v = getattr(self.nav, "fields_ver", 0)
        if v != getattr(self, "_dead_ver", v) and deadexit.DEADEXIT_ON and self.pg is not None and getattr(self.nav, "field", None):
            self._dead_ver = v; self._dead = {}; self._dead_job = deadexit.steps(self.pg, self.nav, self._reach)
        g = getattr(self, "_dead_job", None)
        if g is None: return
        t = time.perf_counter()
        try:
            while time.perf_counter() - t < deadexit.DEAD_MS / 1000.0: next(g)
            return
        except StopIteration as e_: r = e_.value
        except Exception as e_: r = None; self.ctx.inc("n3d_dead_exc"); self.ctx.log(f"DEADEXIT failed {e_!r}")
        self._dead_job = None; self._dead = {}; self.__dict__.pop("_pcache", None); self.ctx.inc("n3d_dead_again")
        if r is not None: self.ctx.log(f"DEADEXIT again (walking fields made anew): {r[0]} exits in {r[1]} places lead to closed ground ({r[2]} kept: no other way out; {r[3]} lead on again)")

    def _dead_ground(self, k): return deadexit.DEADEXIT_ON and not self._reach(k)

    def _dead_cell(self, b, kc):
        """he stands on open ground of the walking map that leads nowhere, and the building map has a way on"""
        if not deadexit.DEADEXIT_ON or self.pg is None: return False
        low = (b["x"], b["z"]) in getattr(self.nav, "offk", ())   # (nav.fence_tick: below the ground of his cell, no cell on his level beside him)
        if not low and self._reach(kc): return False
        s = self.on_map(b); r = s is not None and deadexit.dead_cell(self.pg, self.nav, self._reach, s, kc, self.__dict__.setdefault("_dead", {}), low)
        if r and low: self.ctx.inc("n3d_low")
        return r

    def _afloat(self, b):
        """a swimmer over the floor of a flooded trench: the same man as if he stood on that floor (s8t500: Broodseinde's trenches lie under the water level; the men in them float 0.3-0.8 m over the
        floor, 39743 refusals 'swim' in 9 min, and pressed on the bank); no floor of the building map under him: as he is"""
        if not deadexit.DEADEXIT_ON or self.pg is None or b.get("terr") is None: return b
        s = self.pg.nearest(b["x"], b["terr"], b["z"], ON_MAP_M, 1.2)
        y = None if s is None else self.pg.p(s)[1] + FOOT_UP
        return b if y is None or y >= b["y"] else dict(b, y=y)

    def ground_cell(self, b):
        """v59z223: the walking-map cell of a man standing on the ground: his own open cell, or - beside the building map - the nearest open one within
        1 m; reachable ones only. None: up on something, or the walking map has no way for him"""
        if self.nav is None or b.get("terr") is None or b["y"] - b["terr"] >= GROUND_AGL: return None
        k = self.nav._k(b["x"], b["z"])
        if k is None: return None
        if self.nav.grid[k]:
            if self.on_map(b) is not None: return None
            k = self.nav.open_k(b["x"], b["z"], 1)
            if k is None: return None
        return k if self._reach(k) or self.on_map(b) is None else None

    def _ledge_out(self, i, b):
        """s8t500 LEDGEOUT (rules in ledgeout.py): the man's piece of the building map has no exit -> its open ledges become exits; True = plan again"""
        t_ = getattr(self.ctx, "terr", None); gr_ = getattr(t_, "ground", None) or getattr(t_, "height", None)
        if not ledgeout.LEDGEOUT_ON or self.pg is None or self.nav is None or gr_ is None: return False
        s = self.pg.nearest(b["x"], b["y"] - FOOT_UP, b["z"], ON_MAP_M, ON_MAP_DY); seen = self.__dict__.setdefault("_ledge", set())
        if s is None or s in seen: return False
        try: r = ledgeout.open_piece(self.pg, self.nav, gr_, s, self._reach)
        except Exception as e_: r = None; self.ctx.inc("n3d_ledge_exc"); self.ctx.log(f"LEDGEOUT failed {e_!r}")
        seen.add(s)
        if r is None: return False
        self.__dict__.pop("_pcache", None); self.ctx.inc("n3d_ledge")
        self.ctx.log(f"LEDGEOUT bot{i} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}): his piece of the building map ({r[1]} nodes) has no exit -> {r[0]} ledge nodes over open ground are exits now (lowest {r[2]:.1f} m)")
        return True

    def _nopath(self, i, b, st, now):
        """v59z224 (rules at NOPATH_S): True when this exit walk has had no way for NOPATH_S"""
        if self._ledge_out(i, b): st["np0"] = now; return False
        if now - st.setdefault("np0", now) < NOPATH_S: return False
        self.__dict__.setdefault("np_spots", {})[self._spot(b)] = now; self.ctx.inc("n3d_nopath_out")
        if self.ctx.rn("n3d_nopath_out") <= 40: self.ctx.log(f"NAV3D bot{i} no way out on the building map at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) for {NOPATH_S:.0f} s -> the walking map")
        if LEARNSEAL_ON and self.pg is not None:   # s8t459: is his piece sealed by learned blocks / narrow passages? -> opened, he plans again
            try:
                k_ = self.pg.nearest(b["x"], b["y"] - FOOT_UP, b["z"], PRE_START_M, 1.2)
                if k_ is not None and self.unseal(nodes=[k_], log=self.ctx.log, why=f"bot{i} no way out"): st["np0"] = now; self.np_spots.pop(self._spot(b), None); return False
            except Exception as e_:
                self.ctx.inc("n3d_unseal_exc")
                if self.ctx.rn("n3d_unseal_exc") <= 3: self.ctx.log(f"LEARNSEAL exception {e_!r}")
        return True
    def _spot(self, b): return (int(math.floor(b["x"] * 2)), int(round(b["y"] - FOOT_UP)), int(math.floor(b["z"] * 2)))

    def _start_node(self, i, b, st, allow, now):
        """v59z223 (rules at GROUND_AGL): (node to start from, 'ok') / (None, 'wait') rays under way / (None, 'none') no node near / (None, 'walled') nodes
        near, all of them behind something"""
        G = self.pg; fy = b["y"] - FOOT_UP; ns = self.__dict__.setdefault("nostart", {}); sp = self._spot(b); bad = ns.get(sp) or {}
        if bad:
            for k in [k for k, t in bad.items() if now - t > NOSTART_S]: del bad[k]
        k0 = G.nearest(b["x"], fy, b["z"], ON_MAP_M, ON_MAP_DY, allow=allow)
        if k0 is not None and k0 not in bad: st.pop("sq", None); return k0, "ok"
        r = int(math.ceil(PRE_START_M / G.g)); i0, j0 = round(b["x"] / G.g), round(b["z"] / G.g); near = []
        for di in range(-r, r + 1):
            for dj in range(-r, r + 1):
                for k in G.cell.get((i0 + di, j0 + dj), ()):
                    if allow is not None and k not in allow: continue
                    p = G.p(k); dy = abs(p[1] - fy); d = math.hypot(p[0] - b["x"], p[2] - b["z"])
                    if dy <= 1.2 and d <= PRE_START_M + G.g: near.append((d + 2 * dy, k))
        if not near: return None, "none"
        near.sort(); B = [G.p(k) for k in bad]; cand = []
        for _, k in near:
            p = G.p(k)
            if any(math.dist(p, q) < START_BAD_R for q in B) or any(math.dist(p, G.p(c)) < START_SEP for c in cand): continue
            cand.append(k)
            if len(cand) >= START_N: break
        if not cand: return None, "walled"
        if getattr(self.ctx, "ray_submit", None) is None: return cand[0], "ok"
        q = st.get("sq")
        if q is not None and (math.hypot(q["x"] - b["x"], q["z"] - b["z"]) > START_KEEP_M or now - q["t"] > 2.0 or q["allow"] is not allow): q = None
        if q is None:
            req = {}
            for c, k in enumerate(cand):
                p = G.p(k); v = (p[0] - b["x"], p[1] + FOOT_UP - b["y"], p[2] - b["z"])
                for h, tg in START_DY: req[f"{tg}{c}"] = (i, (b["x"], b["y"] + h, b["z"]), v)
            st["sq"] = dict(gm=self.ctx.ray_submit(req), t=now, x=b["x"], z=b["z"], cand=cand, allow=allow); self.ctx.inc("n3d_start_rays"); return None, "wait"
        if not self.ctx.ray_ready(q["gm"]) and now - q["t"] < START_RAY_S: return None, "wait"
        from .core import BODY_VT
        res = self.ctx.ray_take(q["gm"]); st.pop("sq", None); walled = []
        for c, k in enumerate(q["cand"]):
            p = G.p(k); L = math.sqrt((p[0] - b["x"]) ** 2 + (p[1] + FOOT_UP - b["y"]) ** 2 + (p[2] - b["z"]) ** 2); hit = False
            for h, tg in START_DY:
                f = res.get(f"{tg}{c}")
                if f is None or f[0] == 0 or f[1] >= L - 0.05 or (len(f) > 2 and f[2] == BODY_VT) or (tg == "k" and f[0] == 2): continue
                hit = True; break
            if not hit: self.ctx.inc("n3d_start_free"); return k, "ok"
            walled.append(k)
        d_ = ns.setdefault(sp, {})
        for k in walled: d_[k] = now
        if len(ns) > 4000: ns.clear()
        self.ctx.inc("n3d_start_walled")
        if self.ctx.stats.get("n3d_start_walled", 0) <= 60:
            p = G.p(walled[0]); self.ctx.log(f"NAV3D bot{i} PRE start: {len(walled)} nodes near, all behind something (nearest ({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}) {math.hypot(p[0] - b['x'], p[2] - b['z']):.1f} m) - outside at ({b['x']:.1f},{fy:.1f},{b['z']:.1f})")
        return None, "walled"

    def active(self, i, b, now):
        if b.get("terr") is None: return i in self.st
        # v59z91 (s8t162 FACT [V]: 'NAV3D bot52 in at (1211.0,23.5,1031.4) agl 7.4' - a SWIMMER over a river bed 7 m down counted as 'above the
        # terrain': nav3d took it, it scanned and stood ('walk False 0.06 m/s'), 'SWIM ... no progress for 8 s while travelling -> land' sent it
        # back to the bank it came from; 13 Axis men swimming on average, no swim crossing of the 130 m river completed): a swimmer is not a
        # bot on an upper floor - nav3d never takes one, and lets go of one that walked into the water
        nv_ = self.nav
        if nv_ is not None and getattr(nv_, "water", None) is not None and b.get("y") is not None and nv_.swimming(b["x"], b["z"], b["y"]):
            ks_ = nv_._k(b["x"], b["z"]); bs_ = self._afloat(b) if ks_ is not None and not nv_.grid[ks_] and (not self._reach(ks_) or (b["x"], b["z"]) in getattr(nv_, "offk", ())) else b
            if bs_ is b or not self._dead_cell(bs_, ks_):
                if i in self.st: self.leave(i, now, "swim")
                self.ctx.inc("n3d_skip_swim"); return False
            b = bs_; self.ctx.inc("n3d_swim_floor")   # s8t500: a flooded trench, not a river - the building map has the way out
        agl = b["y"] - b["terr"]
        if i not in self.st:
            if now - self.left.get(i, -1e9) <= REENTER_S: return False
            if self.__dict__.get("np_spots") and now - self.np_spots.get(self._spot(b), -1e9) < NOPATH_KEEP_S: return False   # v59z224
            if agl > ENTER_AGL: return True
            # v49x (USER screenshot t97o: a bot pressing on the pillar beside the arched entrance at the Railroads; log: bot8 respawned at
            # (522.7,330.6), inside the 2D-blocked arcade footprint (no open cell within 1 m, agl 1.23 < ENTER_AGL 2.0), the street map sent it
            # west through the pillar for 20 s; the building graph has a node there and a street-door exit 2 m east): a bot standing on a
            # building node inside a blocked 2D cell with no open cell within 1 m leaves through the building walker (exit mode) first
            if self.blocked_here(b): self.ctx.inc("n3d_enter_blocked"); return True
            kd_ = self.nav._k(b["x"], b["z"]) if self.nav else None
            if kd_ is not None and not self.nav.grid[kd_] and self._dead_cell(b, kd_): self.ctx.inc("n3d_enter_dead"); return True   # s8t500 DEADEXIT
            return False
        kc = self.nav._k(b["x"], b["z"]) if self.nav else None
        og_ = agl < EXIT_AGL and kc is not None and not self.nav.grid[kc]
        if not og_ and agl < GROUND_AGL and self.pg is not None and self.ground_cell(b) is not None: og_ = True; self.ctx.inc("n3d_exit_onground")   # v59z223 (rules at GROUND_AGL)
        if og_ and kc is not None and not self.nav.grid[kc] and self._dead_cell(b, kc): og_ = False; self.ctx.inc("n3d_exit_dead")   # s8t500 DEADEXIT: this ground leads nowhere
        if og_:
            s = self.st.pop(i); self.waiting.pop(i, None); self.ctx.inc("n3d_exit"); self.left[i] = now; self.__dict__.get("sjobs", {}).pop(i, None)   # v59m
            self.ctx.log(f"NAV3D bot{i} out at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) after {now - s['t0']:.0f} s, {s['scans']} scans, {s['segs']} segments")
            return False
        return True

    def step(self, i, b, pl, now, team, goal=None):
        """-> (x, z) to walk to, None (stand: waiting for a scan budget / no plan) or 'DONE' (goal reached).
        v47b goal = (x, floor y, z): plan toward that point instead of down (user 16:47 test: send bots INTO / UP buildings)."""
        M = self.maps.get(team)
        if M is None: return None
        nv_ = self.nav
        if nv_ is not None and getattr(nv_, "water", None) is not None and b.get("y") is not None and nv_.swimming(b["x"], b["z"], b["y"]): b = self._afloat(b)   # s8t500
        st = self.st.get(i)
        if st is not None and st.get("sol") != b.get("sol"): st = None; self.st.pop(i, None); self.waiting.pop(i, None); self.__dict__.get("sjobs", {}).pop(i, None)   # v47h: respawned soldier -> fresh state
        if st is None:
            st = self.st[i] = dict(sol=b.get("sol"), t0=now, path=[], seg_t=now, scans=0, segs=0, cur=None)
            self.ctx.inc("n3d_enter"); self.ctx.log(f"NAV3D bot{i} in at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) agl {b['y'] - b['terr']:.1f}")
            if b.get("pose") in (1, 2): self.ctx.set_pose(i, "stand"); self.ctx.inc("n3d_enter_stand")   # v48m (v95a: bot6 climbed crouched 82% of ticks, 17 s vs 7-8 s - a hold crouch left over)
        tr = self.trace.setdefault(i, [])   # v47q: per-tick ring (~3 s) printed with N3FALL
        tg = M.nodes[st["path"][0]] if st["path"] else None
        tr.append(f"{now - st['t0']:.1f}:({b['x']:.2f},{b['y']:.2f},{b['z']:.2f}) hd {b.get('hd', 0):+.0f} thr {pl.get('mv_thr', -1):.2f} err {pl.get('mv_err', 0):+.0f} "
                  + (f"->({tg['x']:.2f},{tg['y']:.2f},{tg['z']:.2f})" if tg else "-> none"))
        del tr[:-TRACE_N]
        lp = st.get("lp")   # v47r: measured speed while throttle > 0.5 (Walk vs Run on stairs)
        if lp and pl.get("mv_thr", 0) > 0.5 and now - lp[2] < 1.0:
            st["mvd"] = st.get("mvd", 0.0) + math.hypot(b["x"] - lp[0], b["z"] - lp[1]); st["mvt"] = st.get("mvt", 0.0) + now - lp[2]
        st["lp"] = (b["x"], b["z"], now)
        if st.get("mvt", 0) > 0 and now - st.get("splog", st["t0"]) > 20.0:
            st["splog"] = now; self.ctx.log(f"N3SPEED bot{i} walk {pl.get('walkset', False)} {st['mvd'] / st['mvt']:.2f} m/s over {st['mvt']:.1f} s with throttle")
        if goal and math.hypot(goal[0] - b["x"], goal[2] - b["z"]) < GOAL_XZ and abs(goal[1] - (b["y"] - FOOT_UP)) < GOAL_Y: return "DONE"
        if self.pg is not None:   # v48a goal mode; v48k also the no-goal mode (leave the building: path to the nearest exit)
            r_ = self._pre_step(i, b, pl, now, team, goal, st)
            if r_ != "OLD": return r_
        if st["path"] and st["cur"] is not None and b["y"] - FOOT_UP < M.nodes[st["cur"]]["y"] - FALL_M:   # v47n logging: fell below the node
            c = M.nodes[st["cur"]]; self.ctx.inc("n3d_fall")
            if self.ctx.stats.get("n3d_falllog", 0) < 200:
                self.ctx.inc("n3d_falllog")
                self.ctx.log(f"N3FALL bot{i} from node ({c['x']:.1f},{c['y']:.1f},{c['z']:.1f}) to ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) mate {self._mate_d(i, b, team):.1f} m")
                for ln in self.trace.get(i, []): self.ctx.log(f"N3TRACE bot{i} {ln}")
            st["path"] = []; st["cur"] = None
        cur = M.find(b["x"], b["y"] - FOOT_UP, b["z"], 1.0, 1.2)
        if st.get("need_scan") or cur is None or not M.nodes[cur]["scanned"]:
            # v47c (n3a: 2200 re-plans to a frontier < 1 m away - the mover 'arrives' inside 1 m): scan where the bot stands and
            # count every node within 0.8 m as seen
            if self.budget <= 0 and i not in self.__dict__.get("sjobs", {}): return None   # v49c: a running scan job continues
            ls = st.get("last_scan")
            if ls and math.hypot(ls[0] - b["x"], ls[1] - b["z"]) < N3_RESCAN_XZ and abs(ls[3] - b["y"]) < N3_RESCAN_DY and now - ls[2] < 5.0 and cur is not None:
                st["need_scan"] = False; self.ctx.inc("n3d_rescan_skip")   # v47l (g3i: 5 scans in 2 s on one spot) - plan from what we have
                for k in self._near(M, b["x"], M.nodes[cur]["y"], b["z"], 0.8, 0.6): M.nodes[k]["scanned"] = True
            else:
                r_ = self._scan_async(i, b, team, now)
                if r_ is SCAN_PENDING: return None
                cur = r_; st["scans"] += 1; st["path"] = []; st["need_scan"] = False; st["last_scan"] = (b["x"], b["z"], now, b["y"])
            if cur is None: return None
            for k in self._near(M, b["x"], M.nodes[cur]["y"], b["z"], 0.8, 0.6): M.nodes[k]["scanned"] = True
        if not goal and M.nodes[cur]["ground"]: return "GROUND"   # v47c: standing on terrain - leave the mode
        if st["path"] and st["cur"] is not None and b["y"] - M.nodes[st["cur"]]["y"] > OFF_Y + 0.4:   # v47p: climbed above its path -> replan
            self.ctx.inc("n3d_stale_up"); st["path"] = []; st["cur"] = None
        if pl.get("blocked") and st["path"]:
            self._seg_fail(i, b, st, M, st["cur"] if st["cur"] is not None else cur, "blocked", team); pl.pop("blocked", None)
        if getattr(self.ctx, "frozen", False): st["seg_t"] = now; st.pop("stall", None)   # s8t338 (rules at brainlib/freeze.py): the world stands still (pause / quit) - nothing counted
        if st["path"] and now - st["seg_t"] > SEG_S:
            self._seg_fail(i, b, st, M, st["cur"] if st["cur"] is not None else cur, "segtimeout", team)
        while st["path"]:
            n = M.nodes[st["path"][0]]
            if WPNAV:   # v47u: the DLL follower may have reached later points between ticks - the bot STANDING at path[j] (xz and
                        # height) means path[0..j-1] are done (p1: an xz-only 'passed' rule skipped switch-back flight tops)
                for j in range(1, min(6, len(st["path"]))):
                    q = M.nodes[st["path"][j]]
                    if math.hypot(q["x"] - b["x"], q["z"] - b["z"]) < ARRIVE_M and abs(q["y"] - (b["y"] - FOOT_UP)) < 1.2:
                        st["cur"] = st["path"][j - 1]; st["segs"] += j; del st["path"][:j]; st["seg_t"] = now; n = M.nodes[st["path"][0]]; break
            near = math.hypot(n["x"] - b["x"], n["z"] - b["z"]) < ARRIVE_M
            if not (near and abs(n["y"] - (b["y"] - FOOT_UP)) < 1.2): break
            st["cur"] = st["path"].pop(0); st["seg_t"] = now; st["segs"] += 1
            # v47g (g3d: bot20 rescanned 6x in 2 s on one spot - the first path node was < 1 m away, 'reached' at once, unscanned ->
            # rescan): only the END of the path (the chosen frontier) triggers a new scan
            if not st["path"] and not M.nodes[st["cur"]]["scanned"]: st["need_scan"] = True; return None
        if not st["path"]:
            d, prev = M.dijkstra(cur); y0 = M.nodes[cur]["y"]; best = None
            for k, c in d.items():
                if k == cur: continue
                n = M.nodes[k]
                if math.hypot(n["x"] - b["x"], n["z"] - b["z"]) < 1.2: continue   # v47c: a frontier at the bot's feet teaches nothing
                if goal:
                    gd = math.sqrt((n["x"] - goal[0]) ** 2 + (n["y"] - goal[1]) ** 2 + (n["z"] - goal[2]) ** 2)
                    if math.hypot(n["x"] - goal[0], n["z"] - goal[2]) < GOAL_XZ and abs(n["y"] - goal[1]) < GOAL_Y: sc = c - 1000.0
                    elif not n["scanned"]: sc = c + W_GOAL * gd
                    else: continue
                elif n["ground"]: sc = c - 1000.0
                elif not n["scanned"]: sc = c + W_DOWN * (n["y"] - y0)
                else: continue
                if best is None or sc < best[0]: best = (sc, k)
            if best is None:
                self.ctx.inc("n3d_noplan")
                if st.get("noplan_log", 0) < 3: st["noplan_log"] = st.get("noplan_log", 0) + 1; self.ctx.log(f"NAV3D bot{i} no plan at node {cur} ({len(M.nodes)} nodes known)")
                if not goal and self._nopath(i, b, st, now): return "GROUND"   # v59z224
                return None
            path = [best[1]]
            while path[-1] in prev and prev[path[-1]] != cur: path.append(prev[path[-1]])
            st["path"] = path[::-1]; st["cur"] = cur; st["seg_t"] = now; self.ctx.inc("n3d_plan_" + ("goal" if goal and best[0] < -500 else "ground" if (not goal and M.nodes[best[1]]["ground"]) else "frontier"))
            g = M.nodes[best[1]]
            if self.ctx.stats.get("n3d_plan_log", 0) < 400:
                self.ctx.inc("n3d_plan_log")
                self.ctx.log(f"NAV3D bot{i} plan {('GOAL' if best[0] < -500 else 'frontier') if goal else ('GROUND' if g['ground'] else 'frontier')} ({g['x']:.1f},{g['y']:.1f},{g['z']:.1f}) {len(st['path'])} nodes, from y {y0:.1f}")
        n = M.nodes[st["path"][0]]
        if WPNAV:   # v47w STALL (r1 N3TRACE: 33 ticks facing the point within 40 deg and not moving - points across a banister / step face,
                    # 0.6-1.6 m up at 0.5-1.3 m; each cost the 8 s SEG_S): facing it and moved < STALL_M in STALL_S -> the link is not walkable
            e_ = (math.degrees(math.atan2(n["x"] - b["x"], n["z"] - b["z"])) - b.get("hd", 0.0) + 180) % 360 - 180
            sp = st.get("stall")
            if abs(e_) >= 40.0 or sp is None or sp[3] != st["path"][0] or math.hypot(b["x"] - sp[1], b["z"] - sp[2]) > STALL_M:
                st["stall"] = (now, b["x"], b["z"], st["path"][0])
            elif now - sp[0] > STALL_S:
                st.pop("stall", None)
                if self._mate_d(i, b, team) < STALL_MATE_M:
                    self.ctx.inc("n3d_stall_bymate"); st["path"] = []
                else:
                    self._seg_fail(i, b, st, M, st["cur"] if st["cur"] is not None else cur, "stall", team)
                return None
        pl["arrive_m"] = ARRIVE_M; pl["walk"] = WALK; pl["mvnav"] = MVNAV; pl["wpnav"] = WPNAV
        pl["wp_pts"] = [(M.nodes[k]["x"], M.nodes[k]["z"]) for k in st["path"][:6]]
        a = st["cur"] if st["cur"] is not None else cur; k1 = st["path"][0]
        w = self.waiting.get(i)
        if w and w[1] != k1: self.waiting.pop(i, None); w = None   # a new segment -> a new wait decision
        if YIELD and abs(n["y"] - M.nodes[a]["y"]) >= YIELD_DY and not (w and w[2]):   # v47n: one bot per stair piece
            occ = [j for j, o in self._mates(i, team) if math.hypot(o["x"] - n["x"], o["z"] - n["z"]) < YIELD_XZ and abs(o["y"] - FOOT_UP - n["y"]) < YIELD_Y
                   and not (j in self.waiting and not self.waiting[j][2] and j > i)]   # a waiting bot with a higher index does not block us
            if occ:
                if w is None:
                    w = self.waiting[i] = [now, k1, False]; self.ctx.inc("n3d_yield")
                    if self.ctx.stats.get("n3d_yieldlog", 0) < 150:
                        self.ctx.inc("n3d_yieldlog"); self.ctx.log(f"N3YIELD bot{i} waits for bot{occ[0]} at stair ({n['x']:.1f},{n['y']:.1f},{n['z']:.1f})")
                if now - w[0] < YIELD_MAX_S:
                    st["seg_t"] = now; pl.pop("blocked", None); return None
                w[2] = True; self.ctx.inc("n3d_yield_timeout")   # waited long enough: go for this segment
            elif w: w[2] = True
        return (n["x"], n["z"])

    def _pre_goal(self, goal):
        """v48a: goal node + its walkable piece (cached per goal)."""
        key = tuple(round(v, 2) for v in goal)
        if key not in self.pgoal:
            G = self.pg; k = G.nearest(goal[0], goal[1], goal[2], 1.0, GOAL_Y)
            self.pgoal[key] = (k, G.component(k) if k is not None else set())
            self.ctx.log(f"NAV3D PRE goal {key} -> node {k} {tuple(round(v, 2) for v in G.p(k)) if k is not None else ''} piece {len(self.pgoal[key][1])} nodes")
        return self.pgoal[key]

    def _pre_fail(self, i, b, st, team, why, goal=None):
        """v48a learning layer: the current segment failed -> block its raw links near the bot (team-wide, this run), replan.
        v49s (t97k bot10: 7 stalls in 16 s at one narrow stair below window spot 679 - each stall blocked 1-9 parallel raw links, the replan took
        the next column, 23 links blocked team-wide, then 'no path' after 18.7 s): a GOAL walk (window / building goal) that fails again within
        STALL_REPEAT_M of its previous failure (< STALL_REPEAT_S) gives up (noplan_t -> bwalk FAIL -> the spot is skipped this run) without
        blocking more links. Exits (no goal) keep learning. -> True when given up."""
        lf = st.get("lastfail")
        if goal and lf and time.time() - lf[0] < STALL_REPEAT_S and math.hypot(b["x"] - lf[1], b["z"] - lf[2]) < STALL_REPEAT_M and self._mate_way(i, b, team, (st.get("pp") or [None])[0]) >= STALL_MATE_M:
            st["noplan_t"] = time.time(); st["pp"] = None; st.pop("stall", None); st.pop("lastfail", None); self.ctx.inc("n3d_stall_giveup")
            if self.ctx.stats.get("n3d_faillog", 0) < 300: self.ctx.inc("n3d_faillog"); self.ctx.log(f"N3FAIL bot{i} PRE {why} again at ({b['x']:.2f},{b['y']:.2f},{b['z']:.2f}) - goal walk given up")
            return True
        st["lastfail"] = (time.time(), b["x"], b["z"])
        G = self.pg; raw = st.get("praw") or []; a, n = st.get("pcur"), (st.get("pp") or [None])[0]; blk = []; xb_ = []; mn_ = False
        md0_ = self._mate_way(i, b, team, n) if N3RISE_ON and N3RISE_FIX_ON else 1e9   # s8t369 review N3RISE FIX: the teammate guard holds for the rules below too
        if N3RISE_ON and a is not None and n is not None and a in raw and n in raw:   # s8t369 N3RISE (rules at N3RISE_ON): a steep segment / one 2 men failed
            ia_, ib_ = raw.index(a), raw.index(n); sg_ = raw[min(ia_, ib_):max(ia_, ib_) + 1]; ln_ = [(min(u, w), max(u, w)) for u, w in zip(sg_, sg_[1:])]
            fm_ = self.__dict__.setdefault("_n3f", {}).setdefault(team, {}); men_ = fm_.setdefault((min(a, n), max(a, n)), set())
            if md0_ >= STALL_MATE_M: men_.add(i)
            else: self.ctx.inc("n3d_rise_mate")
            if len(fm_) > 2000: fm_.clear(); fm_[(min(a, n), max(a, n))] = {i} if md0_ >= STALL_MATE_M else set()
            if md0_ < STALL_MATE_M: pass
            elif a != n and abs(G.p(n)[1] - G.p(a)[1]) > N3_RISE_DY and len(ln_) <= N3_RISE_MAXN: xb_ = ln_; self.ctx.inc("n3d_rise_block")
            elif len(men_) >= N3_MEN_N and a != n and len(ln_) <= N3_RISE_MAXN: xb_ = ln_; self.ctx.inc("n3d_men_block")
            elif len(men_) >= N3_MEN_N and a == n: mn_ = True
        if a in raw and n in raw:
            ia, ib = raw.index(a), raw.index(n); seg = raw[min(ia, ib):max(ia, ib) + 1]
            for u, w in zip(seg, seg[1:]):
                pu = G.p(u)
                if math.hypot(pu[0] - b["x"], pu[2] - b["z"]) < PRE_BLOCK_M and abs(pu[1] - (b["y"] - FOOT_UP)) < 1.2: blk.append((min(u, w), max(u, w)))
            # v59z91b (s8t163 FACT [V]: 'N3FAIL bot40 PRE segtimeout seg (1183.25,41.80,1155.75)->(1190.75,40.15,1213.50) bot at (1215.75,41.66,
            # 1228.27) ... blocked 231 links' - the bot had walked 30 m PAST the segment's end without the arrival test catching it; no link
            # lay within PRE_BLOCK_M of it, so this fallback blocked the WHOLE segment: 231 of the 369 links learned in that round, all on the
            # Arnhem deck): the whole segment is blocked only when it is short (PRE_FALLBACK_N links); a bot away from a long segment has
            # left it - nothing is learned from that
            if not blk:
                if len(seg) - 1 <= PRE_FALLBACK_N: blk = [(min(u, w), max(u, w)) for u, w in zip(seg, seg[1:])]
                else:
                    self.ctx.inc("n3d_pre_offseg")
                    if xb_ and N3RISE_FIX_ON: xb_ = []; self.ctx.inc("n3d_rise_offseg")   # s8t369 review N3RISE FIX: he left the segment - nothing learned
        md = self._mate_way(i, b, team, n)
        if md < STALL_MATE_M: blk = []   # a teammate in the way is not geometry
        elif vehblock.ON:
            try: vehblock.close(self, i, b, time.time(), FOOT_UP)   # s8t510 VEHBLD: a parked gun is - while it stands there
            except Exception as e_:
                self.ctx.inc("n3d_vehbld_exc")
                if self.ctx.rn("n3d_vehbld_exc") <= 3: self.ctx.log(f"VEHBLD exception {e_!r}")
        if N3VEH_ON and (blk or xb_) and self._veh_near(b): blk = []; xb_ = []; self.ctx.inc("n3d_veh_noblock")   # s8t443 N3VEH: nor is a vehicle
        if xb_:
            if N3RISE_FIX_ON:   # s8t369 review N3RISE FIX: links only the rise / men rule blocked stay this round's (navauto.save_bld skips pblk_round)
                R_ = self.__dict__.setdefault("pblk_round", {}).setdefault(team, set()); R_.update(set(xb_) - set(blk)); R_.difference_update(blk)
            blk = sorted(set(blk) | set(xb_))   # s8t369 N3RISE: whatever teammates stand near
        elif blk and N3RISE_FIX_ON and self.__dict__.get("pblk_round"): self.pblk_round.setdefault(team, set()).difference_update(blk)
        self.pblk.setdefault(team, set()).update(blk); self.ctx.inc("n3d_pre_" + why); self.ctx.inc("n3d_pre_blocked", len(blk))
        if blk and LEARNSEAL_ON:   # s8t459 LEARNSEAL: a new learned block may not seal the piece it lies in
            try: self.unseal(teams=(team,), hint=blk, log=self.ctx.log)
            except Exception as e_:
                self.ctx.inc("n3d_unseal_exc")
                if self.ctx.rn("n3d_unseal_exc") <= 3: self.ctx.log(f"LEARNSEAL exception {e_!r}")
        A = G.p(a) if a is not None else (0, 0, 0); B = G.p(n) if n is not None else (0, 0, 0)
        if mn_:   # s8t369 N3RISE: N3_MEN_N men failed the way to this start node - not from this spot, at any distance
            self.__dict__.setdefault("nostart", {}).setdefault(self._spot(b), {})[n] = time.time(); self.ctx.inc("n3d_men_nostart")
        elif n is not None and a == n and md >= STALL_MATE_M and math.hypot(B[0] - b["x"], B[2] - b["z"]) <= PRE_START_M + G.g:
            self.__dict__.setdefault("nostart", {}).setdefault(self._spot(b), {})[n] = time.time(); self.ctx.inc("n3d_start_learned")   # v59z223: the way to the start node itself: not from this spot
        if self.ctx.stats.get("n3d_faillog", 0) < 300:
            self.ctx.inc("n3d_faillog")
            self.ctx.log(f"N3FAIL bot{i} PRE {why} seg ({A[0]:.2f},{A[1]:.2f},{A[2]:.2f})->({B[0]:.2f},{B[1]:.2f},{B[2]:.2f}) bot at ({b['x']:.2f},{b['y']:.2f},{b['z']:.2f}) "
                         f"hd {b.get('hd', 0):+.0f} mate {md:.1f} m blocked {len(blk)} links")
            for ln in self.trace.get(i, [])[-8:]: self.ctx.log(f"N3TRACE bot{i} {ln}")
        st["pp"] = None; st.pop("stall", None)
        return False

    def _pre_step(self, i, b, pl, now, team, goal, st):
        """v48a: goal navigation on the PRECOMPUTED building graph (REFERENCE 7.2b): A* + corner points -> DLL 'wp' follower.
        No ray scans; stalls / timeouts block links in the team's learned set."""
        G = self.pg; fy = b["y"] - FOOT_UP; P = st.get("pp")
        if _gunclock.paused(st, now): self.ctx.inc("n3d_paused")   # s8t510 GUNCLOCK
        if pl.get("state") == "BLKEXIT": st["bx"] = now   # s8t336 (rule at BLK_WALK): a rescue / blocked-cell exit stepped this walk session (when: review [gates2])
        ey = None
        if P and st.get("pcur") is not None:   # v48k: expected floor at the bot's projection on the current segment (descending a 3.2 m flight
            a_, c_ = G.p(st["pcur"]), G.p(P[0]); sx_, sz_ = c_[0] - a_[0], c_[2] - a_[2]; L2_ = sx_ * sx_ + sz_ * sz_   # put the bot > 1.5 m
            t_ = max(0.0, min(1.0, ((b["x"] - a_[0]) * sx_ + (b["z"] - a_[2]) * sz_) / L2_)) if L2_ > 1e-6 else 1.0   # below its start point)
            ey = a_[1] + t_ * (c_[1] - a_[1])
        lad_ = _climb.on_ladder(self, st) is not None   # s8t510 LADDERLINK (rules in brainlib/climb.py): on a ladder the climb decides
        if P and ey is not None and fy < ey - FALL_M and not lad_:
            c = G.p(st["pcur"]); self.ctx.inc("n3d_fall")
            if self.ctx.stats.get("n3d_falllog", 0) < 200:
                self.ctx.inc("n3d_falllog"); self.ctx.log(f"N3FALL bot{i} PRE from ({c[0]:.2f},{c[1]:.2f},{c[2]:.2f}) to ({b['x']:.2f},{b['y']:.2f},{b['z']:.2f})")
                for ln in self.trace.get(i, [])[-8:]: self.ctx.log(f"N3TRACE bot{i} {ln}")
            P = st["pp"] = None
        if P and st.get("pcur") is not None and not lad_:   # v59z223: carried off its leg (fight / push / another state) -> a new plan from where it is
            a_, c_ = G.p(st["pcur"]), G.p(P[0]); ux_, uz_ = c_[0] - a_[0], c_[2] - a_[2]; L2_ = ux_ * ux_ + uz_ * uz_
            t_ = max(0.0, min(1.0, ((b["x"] - a_[0]) * ux_ + (b["z"] - a_[2]) * uz_) / L2_)) if L2_ > 1e-6 else 0.0
            if math.hypot(a_[0] + t_ * ux_ - b["x"], a_[2] + t_ * uz_ - b["z"]) > STRAY_M: P = st["pp"] = None; st.pop("stall", None); self.ctx.inc("n3d_stray")
        if P and not lad_:   # advance: the bot STANDS at P[j] (xz + height, never xz alone - REFERENCE 7.3); furthest point first
            for j in range(min(6, len(P)) - 1, -1, -1):
                q = G.p(P[j])
                if math.hypot(q[0] - b["x"], q[2] - b["z"]) < ARRIVE_M and abs(q[1] - fy) < PRE_REACH_DY:
                    st["pdone"] = (st.get("pdone", []) + [(k_, now) for k_ in P[:j + 1]])[-6:]   # v48m: recently passed points
                    st["pcur"] = P[j]; st["segs"] += j + 1; del P[:j + 1]; st["seg_t"] = now; st.pop("stall", None); break
        if P and st.get("latch"):   # s8t510 LADFREE (rules in brainlib/climb.py)
            q_ = _climb.release(self, i, b, st, pl, now, G.p(P[0])[::2])
            if q_ is not None: st["seg_t"] = now; return q_
        if P and G.lad and not lad_: _climb.arrive(self, st, b, fy)
        if P and G.lad:
            q_ = _climb.step(self, i, b, st, pl, now, team, FOOT_UP)
            if q_ is not None: return q_
            P = st.get("pp")
        # v59z91 (s8t162 FACT [V bld_learned.json after 30 rounds]: 56,212 graph links blocked for good, 54,402 of them on the Arnhem bridge DECK;
        # log: 'N3FAIL ... PRE segtimeout seg (1192.50,41.79,1020.25)->(1192.00,40.04,966.50) ... blocked 8 links', '... blocked 56 links' - the
        # simplified path has straight segments of 50+ m there and SEG_S is 8 s for ANY length, so a bot walking a long segment 'timed out'
        # under way and the links at its feet were blocked): the allowance grows with the segment's length at SEG_SPEED [D]
        if P:
            qs_ = G.p(P[0]); pa_ = G.p(st["pcur"]) if st.get("pcur") is not None else None
            sl_ = math.hypot(qs_[0] - pa_[0], qs_[2] - pa_[2]) if pa_ is not None else math.hypot(qs_[0] - b["x"], qs_[2] - b["z"])
        if P and getattr(self.ctx, "frozen", False): st["seg_t"] = now; st.pop("stall", None)   # s8t338 (rules at brainlib/freeze.py): the world stands still (pause / quit) - nothing counted
        if P and now - st["seg_t"] > SEG_S + sl_ / SEG_SPEED:
            if self._pre_fail(i, b, st, team, "segtimeout", goal): return None
            P = None
        if P:
            q = G.p(P[0]); e_ = (math.degrees(math.atan2(q[0] - b["x"], q[2] - b["z"])) - b.get("hd", 0.0) + 180) % 360 - 180; sp = st.get("stall")
            if abs(e_) >= 40.0 or sp is None or sp[3] != P[0] or math.hypot(b["x"] - sp[1], b["z"] - sp[2]) > STALL_M:
                st["stall"] = (now, b["x"], b["z"], P[0])
            elif now - sp[0] > STALL_S:
                if _climb.held(self, b, st, sp, now, FOOT_UP): return _climb.release(self, i, b, st, pl, now, q[::2])   # s8t510 LADFREE
                tr_ = self._traffic(i, b, st, team, now, True) if MW_ON else None   # v59z207: a man in the way -> somebody makes way / queue
                if tr_ is None: self._pre_fail(i, b, st, team, "stall", goal); return None
                st["stall"] = (now, b["x"], b["z"], P[0]); st["seg_t"] = now
                if tr_ == "yield": return None   # this bot steps aside (mkway_step drives it from the next tick)
        if not P:
            if goal:
                gk, piece = self._pre_goal(goal)
                if gk is None: self.ctx.inc("n3d_pre_nogoal"); return None
                s, sw_ = self._start_node(i, b, st, piece, now)   # v59z223: not through a wall (was: the nearest within PRE_START_M)
            else:   # v48k: no goal = leave the building - start anywhere on the map near the bot
                s, sw_ = self._start_node(i, b, st, None, now)
                if sw_ == "walled" and b.get("terr") is not None and b["y"] - b["terr"] < GROUND_AGL: self.ctx.inc("n3d_pre_outside"); return "GROUND"   # v59z223: outside, on the ground
                if s is None and sw_ != "wait": self.ctx.inc("n3d_pre_offmap"); return "OLD"   # not on the map (unmapped structure) -> own-ray mode
            if sw_ == "wait": st["seg_t"] = now; return None   # v59z223: the rays to the nodes near are under way
            if s is None:
                self.ctx.inc("n3d_pre_nostart"); st["nostart_t"] = time.time()   # v49c: bwalk walks to the nearest node of the goal's piece
                if sw_ == "walled": st["walled_t"] = time.time()   # v59z223
                if st.get("noplan_log", 0) < 3: st["noplan_log"] = st.get("noplan_log", 0) + 1; self.ctx.log(f"NAV3D bot{i} PRE no start node within {PRE_START_M} m of ({b['x']:.1f},{fy:.1f},{b['z']:.1f})")
                return None
            # v59z193 PLAN CACHE (s8t284 sim Mimoyecques, same-session A/B: 25 of 28 short stalls one bot's turn, bot26 10x - [V log 21:43:26-28]
            # stuck at (1002.3,80.6,441.0) it re-planned 'PRE EXIT 210 nodes -> 6 points' every ~2 s, the same route each time, each a synchronous
            # navgraph.to_exit of ~200 ms (SLOWCALL: to_exit 10x, max 533 ms); an exit walk never gives up (_pre_fail) and a stall that blocks no
            # link (teammate near / no link at the bot) changes nothing): the route (and its pulled / rounded points, and 'no route') depends only
            # on the start node, the goal and the team's learned blocks (a set that only grows) on a graph that does not change in a round ->
            # cached per team on (start, goal, number of learned blocks); same result, the repeat costs nothing
            vehblock.tick(self, now)   # s8t510 VEHBLD
            blk_ = self.blk(team); pc_ = self.__dict__.setdefault("_pcache", {}).setdefault(team, {})   # s8t459: + the standing doors (DOORBLD)
            ck_ = ("g", s, gk, len(blk_)) if goal else ("x", s, len(blk_)); hit_ = pc_.get(ck_); sp0_ = None
            if hit_ is not None: raw, sp0_ = hit_; self.ctx.inc("n3d_pcache_hit")
            elif goal:
                raw = G.astar(s, gk, blocked=blk_)
                if not raw:   # s8t510 VEHBLD: no way round the parked vehicles
                    tb_ = vehblock.through(self, team)
                    if tb_ is not None: raw = G.astar(s, gk, blocked=tb_)
            else:
                # v49r (t97j bot20: after a window hold the exit led to entry node (480.75,301.25) inside the 2D-blocked footprint (open cell 2.25 m
                # away beyond the wall) -> 41 STUCKPOS on the street map): leave through a STREET door (spots.attach_doors), else any exit
                ex_ = getattr(self, "exits", None)
                raw = G.to_exit(s, blocked=blk_, exits=ex_) if ex_ else None
                if raw is None: raw = G.to_exit(s, blocked=blk_)
                elif ex_: self.ctx.inc("n3d_exit_door")
                if not raw:
                    tb_ = vehblock.through(self, team)
                    if tb_ is not None: raw = G.to_exit(s, blocked=tb_)
            if OWNDOOR_ON and hit_ is None and self.__dict__.get("_dmeta") and now - st.get("owd_t", -1e9) >= OWNDOOR_GAP_S:   # s8t459 OWNDOOR (rule at OWNDOOR_ON)
                try: self._own_door_check(i, b, team, s, gk if goal else None, raw, now, st)
                except Exception as e_:
                    self.ctx.inc("n3d_owndoor_exc")
                    if self.ctx.stats.get("n3d_owndoor_exc", 0) <= 3: self.ctx.log(f"OWNDOOR check failed {e_!r}")
            if hit_ is None:
                if len(pc_) > PCACHE_N: pc_.clear()
                if not raw or (not goal and len(raw) == 1): pc_[ck_] = (raw, None)   # no route / standing on an exit: nothing to pull
            if not goal and raw is not None and len(raw) == 1:   # standing on an exit
                pr0_ = st.get("praw"); pe_ = G.p(pr0_[-1]) if pr0_ else None   # sim s336: walked here on a longer exit route; review [gates0]: by POSITION - an exit
                arr_ = bool(pr0_ and len(pr0_) > 1 and (pr0_[-1] == raw[0] or (math.hypot(pe_[0] - b["x"], pe_[2] - b["z"]) <= ARRIVE_M + G.g and abs(pe_[1] - fy) < PRE_REACH_DY)))   # is a cluster of entry nodes 0.25 m apart and the follower stops up to 0.45 m short, so the start node is often a neighbour
                bx_ = st.get("bx"); bx_ = isinstance(bx_, (int, float)) and not isinstance(bx_, bool) and now - bx_ <= BX_FRESH_S   # review [gates2]: a BLKEXIT plan stepped it within 1 s
                kc1_ = self.nav._k(b["x"], b["z"]) if (BLK_WALK and self.nav is not None and bx_ and not arr_) else None
                if kc1_ is not None and self.nav.grid[kc1_] and b.get("terr") is not None and b["y"] - b["terr"] < GROUND_AGL: self.ctx.inc("n3d_pre_ground_blk")   # s8t336: in a blocked 2D cell -> the open-cell walk below (rule at BLK_WALK)
                else:
                    if arr_ and BLK_WALK: self.ctx.inc("n3d_pre_ground_arrived")
                    self.ctx.inc("n3d_pre_ground"); return "GROUND"
            if not raw:
                self.ctx.inc("n3d_noplan"); st["noplan_t"] = time.time()   # v48z12: bwalk reads it (no route -> FAIL instead of a 45 s wait)
                if not goal and self._nopath(i, b, st, now): return "GROUND"   # v59z224
                if st.get("noplan_log", 0) < 3: st["noplan_log"] = st.get("noplan_log", 0) + 1; self.ctx.log(f"NAV3D bot{i} PRE no path (learned blocks {len(self.pblk[team])})")
                return None
            sp_ = sp0_ if sp0_ is not None else G.corners(raw)   # s8t510: pull + round_corners between the ladders
            if hit_ is None: pc_[ck_] = (raw, sp_)
            st["praw"] = raw; st["pcur"] = sp_[0]
            if MW_ON: self._stamp(team, i, raw, now)   # v59z207: the cells this route crosses (holders keep off walkers' passages)
            # v48f (pre7: the bot was sent straight to the 2nd point, up to 5.8 m away, from up to 1.5 m off the start node - that
            # line was never checked): walk to the start node first unless the bot already stands on it
            q0 = G.p(sp_[0]); P = st["pp"] = sp_[1:] if math.hypot(q0[0] - b["x"], q0[2] - b["z"]) < ARRIVE_M else list(sp_)
            st["seg_t"] = now; self.ctx.inc("n3d_plan_goal")
            if not goal and self.nav is not None:
                # v58z2 (s7t49 FACT: bot45 at (646.4, 80.1, 865.8) planned 'PRE EXIT 3 nodes -> 1 points 0.6 m' 304 times in 12 s: the exit node
                # lies inside the same 2D-blocked strip (z 865-866) -> active() never hands the bot to the 2D map; s7t47 bot16 390 lines there):
                # an exit path shorter than EXIT_NEAR_M from a blocked 2D cell -> walk to the nearest open 2D cell within EXIT_OPEN_R instead
                L0 = sum(math.dist(G.p(u), G.p(w)) for u, w in zip(raw, raw[1:])); kc = self.nav._k(b["x"], b["z"])
                if L0 < EXIT_NEAR_M and kc is not None and not self.nav.grid[kc] and not self._dead_cell(b, kc):
                    # v58z3 (s7t51 FACT: bot39 stood ~24 s on its exit node at (560.4, 82.3, 861.3), 2D cell OPEN, agl 1.1 > EXIT_AGL 1.0 -> 'PRE EXIT
                    # 2 nodes -> 1 points 0.3 m' every tick (245 lines); bot22 86 lines at (709.9, 860.6)): at the exit on an open 2D cell -> the 2D map
                    self.ctx.inc("n3d_exit_near_open"); return "GROUND"
                if L0 < EXIT_NEAR_M and kc is not None and self.nav.grid[kc]:
                    nv = self.nav; best = dead_ = None; r_ = EXIT_OPEN_R
                    # v58z3 (s7t51 FACT: bot2 walked at (560.5, 546.5) from (562.6, 546.5) for 80 s, moved 0.00-0.14 m per 1.5 s at full throttle - the
                    # nearest open cell lay beyond an edge): a cell the bot made no progress toward in EXIT_OPEN_TRY_S is dropped, the next nearest is tried
                    eo = st.get("exo"); bad_ = st.setdefault("exo_bad", set())
                    if eo is not None:
                        d_now = math.hypot(eo[1] - b["x"], eo[2] - b["z"])
                        if d_now < eo[4] - 0.5: st["exo"] = eo = (eo[0], eo[1], eo[2], now, d_now)
                        elif now - eo[3] > EXIT_OPEN_TRY_S: bad_.add(eo[0]); st["exo"] = eo = None; self.ctx.inc("n3d_exit_open_drop")
                    for oz in range(-r_, r_ + 1):
                        for ox in range(-r_, r_ + 1):
                            kk = nv._k(b["x"] + ox, b["z"] + oz)
                            if kk is None or nv.grid[kk] or kk in bad_: continue
                            cx, cz = nv.x0 + kk % nv.w + 0.5, nv.z0 + kk // nv.w + 0.5; d = math.hypot(cx - b["x"], cz - b["z"])
                            if d > r_ + 0.5: continue
                            if self._dead_ground(kk):   # s8t500 DEADEXIT: open, but no way leads on from there - only when nothing else is near
                                if dead_ is None or d < dead_[0]: dead_ = (d, cx, cz, kk)
                            elif best is None or d < best[0]: best = (d, cx, cz, kk)
                    if best is None: best = dead_
                    elif dead_ is not None and dead_[0] < best[0]: self.ctx.inc("n3d_exit_open_dead")
                    lo_ = (self.ctx.__dict__.get("last_open") or {}).get(i) if BLK_WALK else None   # s8t336: the man's last open cell first (rule at BLK_WALK)
                    if eo is None and lo_ is not None and lo_ not in bad_ and 0 <= lo_ < len(nv.grid) and not nv.grid[lo_] and not self._dead_ground(lo_):
                        lx_, lz_ = nv.x0 + lo_ % nv.w + 0.5, nv.z0 + lo_ // nv.w + 0.5; ld_ = math.hypot(lx_ - b["x"], lz_ - b["z"])
                        if ld_ <= r_ + 0.5: best = (ld_, lx_, lz_, lo_); self.ctx.inc("n3d_exit_open_lastopen")
                    if eo is not None and eo[0] not in bad_: best = (math.hypot(eo[1] - b["x"], eo[2] - b["z"]), eo[1], eo[2], eo[0])
                    elif best is not None: st["exo"] = (best[3], best[1], best[2], now, best[0])
                    if best is not None:
                        self.ctx.inc("n3d_exit_open")
                        if st.get("exopen_log", 0) < 2: st["exopen_log"] = st.get("exopen_log", 0) + 1; self.ctx.log(f"NAV3D bot{i} exit node {L0:.1f} m away in a blocked 2D cell -> open cell ({best[1]:.1f},{best[2]:.1f}) {best[0]:.1f} m")
                        # v59z223: the mover follows pl['wp_pts'] while 'wpnav' is on - the last building point stayed in there and the man stood on it (FACT [V
                        # code; insdbg.py: 12 s at the exit node; 3147 such lines in 118 logs, 30 watchdog rescues after 52 s]): the open cell is the point now;
                        # EXIT_OPEN_MAX cells tried without progress -> the walking map
                        if len(bad_) >= EXIT_OPEN_MAX: self.ctx.inc("n3d_exit_open_out"); st.pop("exo_bad", None); st.pop("exo", None); return "GROUND"
                        pl["arrive_m"] = ARRIVE_M; pl["walk"] = WALK; pl["mvnav"] = MVNAV; pl["wpnav"] = WPNAV; pl["wp_pts"] = [(best[1], best[2])]
                        st["pp"] = []; return (best[1], best[2])   # re-checked next tick (active() hands over once on the open cell)
                    q0_ = G.p(raw[-1])
                    if math.hypot(q0_[0] - b["x"], q0_[2] - b["z"]) < ARRIVE_M and abs(q0_[1] - fy) < PRE_REACH_DY: self.ctx.inc("n3d_exit_noopen"); return "GROUND"   # v59z223: on the exit node, no open cell near: stood there for good
            st.pop("np0", None)
            if not P: return "DONE" if goal else "GROUND"
            if self.ctx.stats.get("n3d_plan_log", 0) < 400:
                self.ctx.inc("n3d_plan_log"); L = sum(math.dist(G.p(u), G.p(w)) for u, w in zip(raw, raw[1:]))
                self.ctx.log(f"NAV3D bot{i} PRE {'plan' if goal else 'EXIT'} {len(raw)} nodes -> {len(P)} points {L:.1f} m from ({b['x']:.1f},{fy:.1f},{b['z']:.1f}) | "
                             + " ".join("(%.2f,%.2f,%.2f)" % G.p(k) for k in P))
        if G.lad and _climb.on_ladder(self, st) is not None:   # s8t510: the new plan starts at a ladder
            q_ = _climb.step(self, i, b, st, pl, now, team, FOOT_UP)
            if q_ is not None: return q_
            P = st.get("pp")
            if not P: return None   # (a new plan on the next tick)
        if MW_ON and now - st.get("mw_chk", -1e9) >= MW_CHECK_S:   # v59z207 HEAD-ON (rules at MW_ON): decided before the two meet
            st["mw_chk"] = now
            if self._traffic(i, b, st, team, now, False) == "yield": return None
        pl["arrive_m"] = ARRIVE_M; pl["walk"] = WALK; pl["mvnav"] = MVNAV; pl["wpnav"] = WPNAV
        # v49v (t97l-t97n: 9 of 13 N3FALLs at one stair switchback (513.25-514.0, 40.8-41.6, 355.5-356.0): path (513.50,355.75) -> (513.25,355.50)
        # -> (513.75,355.50) turns 135 deg on a 0.5 m landing with +0.52 m to the next point; the DLL follower ran the corner at speed, the bot swung
        # round (hd +47 -> -113 in 0.3 s) and dropped 0.5-0.9 m off the open side): the list sent to the DLL ENDS at the first HAIRPIN corner
        # (turn >= HAIRPIN_DEG) - the follower releases the throttle there (bf42ai.c: list end -> thr 0) and the next tick's list starts at the
        # corner, turning before it moves on.
        cut_ = hairpin_cut(G, st.get("pcur"), P, 6)
        if G.lad: cut_ = min(cut_, _climb.cut(G, P[:6]))   # s8t510: the follower stops at the ladder
        if cut_ < min(6, len(P)): self.ctx.inc("n3d_hairpin")
        pl["wp_pts"] = [(G.p(k)[0], G.p(k)[2]) for k in P[:cut_]]
        if KEEPDLL and st.get("pdone"):   # v48m: the DLL keeps its place when its current point is in the list (bf42ai.c 'wp' resend rule)
            dt_ = (self.ctx.__dict__.get("wptr_tgt") or {}).get(i)
            if dt_ and time.time() - dt_[2] < 0.5:
                for jj, (kk, tp) in enumerate(st["pdone"]):
                    qk = G.p(kk)
                    if abs(qk[0] - dt_[0]) < 0.02 and abs(qk[2] - dt_[1]) < 0.02:
                        if now - tp < KEEP_S and math.hypot(qk[0] - b["x"], qk[2] - b["z"]) < KEEP_M:
                            pl["wp_pts"] = ([(G.p(k2)[0], G.p(k2)[2]) for k2, _ in st["pdone"][jj:]] + pl["wp_pts"])[:6]; self.ctx.inc("n3d_keep")   # v49v: a hairpin-cut list still ends at / before the corner
                        else: self.ctx.inc("n3d_keep_expired")
                        break
        q = G.p(P[0])
        if CROUCHBRK:   # v48g: through the pose arbiter (core.set_pose, one change per POSE_HOLD_S)
            want = False
            if len(P) >= 2:
                a_ = G.p(st["pcur"]) if st.get("pcur") is not None else (b["x"], 0, b["z"]); c_ = G.p(P[1])
                tn = abs((math.degrees(math.atan2(c_[0] - q[0], c_[2] - q[2]) - math.atan2(q[0] - a_[0], q[2] - a_[2])) + 180) % 360 - 180)
                want = tn >= CB_TURN and math.hypot(q[0] - b["x"], q[2] - b["z"]) < CB_DIST
            if want != st.get("cbrk", False): self.ctx.set_pose(i, "crouch" if want else "stand"); st["cbrk"] = want; self.ctx.inc("n3d_cbrk_" + ("on" if want else "off"))
        if self.ctx.stats.get("n3p_log", 0) < 3000 and st.get("plp", (0, 0, -1))[2] != now:   # v48c: per-tick climb trace; v48f: once per tick
            self.ctx.inc("n3p_log"); lp = st.get("plp"); v = math.hypot(b["x"] - lp[0], b["z"] - lp[1]) / max(now - lp[2], 1e-3) if lp else 0.0
            brg = math.degrees(math.atan2(q[0] - b["x"], q[2] - b["z"])); err = (brg - b.get("hd", 0.0) + 180) % 360 - 180
            self.ctx.log(f"N3P bot{i} {now - st['t0']:.2f} ({b['x']:.2f},{b['y']:.2f},{b['z']:.2f}) hd {b.get('hd', 0):+.0f} err {err:+.0f} v {v:.2f} pose {b.get('pose', -1)} cb {int(st.get('cbrk', False))} "
                         f"tgt ({q[0]:.2f},{q[1]:.2f},{q[2]:.2f}) d {math.hypot(q[0] - b['x'], q[2] - b['z']):.2f} left {len(P)}")
        wq = self.ctx.__dict__.setdefault("wptr_seq", {}); self.ctx.send(f"wptr {i} {wq.get(i, 0)}"); self.ctx.inc("wptr_req")   # v48l (DLL v94): per-frame follower trace -> bf42wptr.log
        st["plp"] = (b["x"], b["z"], now)
        return (q[0], q[2])

    # ---- v59z207 making way in buildings (rules at MW_ON) ----
    def _stamp(self, team, i, raw, now):
        """the building cells (0.5 m, 1 m height bands) route raw crosses -> (now, i) in the team's traffic map"""
        tr = self.traffic.setdefault(team, {}); G = self.pg
        if len(tr) > MW_TRAFFIC_MAX:
            for k_ in [k_ for k_, v_ in tr.items() if now - v_[0] > MW_BUSY_S]: del tr[k_]
            if len(tr) > MW_TRAFFIC_MAX: tr.clear()
        for k in raw:
            x, y, z = G.p(k); tr[(int(math.floor(x * 2.0)), int(math.floor(z * 2.0)), int(round(y)))] = (now, i)
    def busy(self, team, x, fy, z, now, who=None, r=MW_BUSY_R):
        """True when another man's building route crossed a cell within r of (x, floor fy, z) in the last MW_BUSY_S"""
        tr = self.traffic.get(team) or {}; cx, cz, cy = int(math.floor(x * 2.0)), int(math.floor(z * 2.0)), int(round(fy)); n = int(math.ceil(r * 2.0))
        for dx in range(-n, n + 1):
            for dz in range(-n, n + 1):
                if math.hypot(dx * 0.5, dz * 0.5) > r + 0.36: continue
                for dy in (-1, 0, 1):
                    v = tr.get((cx + dx, cz + dz, cy + dy))
                    if v is not None and now - v[0] <= MW_BUSY_S and v[1] != who and abs(cy + dy - fy) < 1.3: return True
        return False
    def _stair(self, k):
        """a building node on a flight: a link to it rises more than MW_STAIR_DY (terrain nodes never); cached per node"""
        c = self.__dict__.setdefault("_stc", {}); v = c.get(k)
        if v is None:
            G = self.pg; y = G.xyz[3 * k + 1]
            v = c[k] = not (G.flags[k] & 1) and any(abs(G.xyz[3 * w + 1] - y) > MW_STAIR_DY for w in G.nbrs(k))
        return v
    def _near_stair(self, k, r=1.0):
        """a stair node within r m of node k at about its height (a landing beside a flight is part of the passage)"""
        G = self.pg; x, y, z = G.p(k); g = G.g; n = int(math.ceil(r / g)); i0, j0 = round(x / g), round(z / g)
        for di in range(-n, n + 1):
            for dj in range(-n, n + 1):
                for w in G.cell.get((i0 + di, j0 + dj), ()):
                    if abs(G.xyz[3 * w + 1] - y) < 0.6 and math.hypot(G.xyz[3 * w] - x, G.xyz[3 * w + 2] - z) <= r and self._stair(w): return True
        return False
    def _ahead(self, j, now, L):
        """bot j's building-map route ahead as a polyline [(x, floor y, z), ...] of up to L m from where it stands; None when j is not walking the
        building map right now (no route, stepping aside, or no walker tick in the last 0.6 s)"""
        st = self.st.get(j); b = self.ctx.bots.get(j)
        if not st or not b or not st.get("pp") or j in self.mkway or b.get("x") is None or now - (st.get("plp") or (0, 0, -1e9))[2] > 0.6: return None
        G = self.pg; out = [(b["x"], b["y"] - FOOT_UP, b["z"])]; acc = 0.0
        for k in st["pp"]:
            q = G.p(k); d = math.hypot(q[0] - out[-1][0], q[2] - out[-1][2])
            if acc + d >= L and d > 1e-6:
                f = (L - acc) / d; o = out[-1]; out.append((o[0] + f * (q[0] - o[0]), o[1] + f * (q[1] - o[1]), o[2] + f * (q[2] - o[2]))); break
            out.append(q); acc += d
        return out
    def _followers(self, x, bx, poly, team, now):
        """team-mates walking the building map close behind bot x (MW_FOLLOW_M), the same way, whose route runs through x's spot -> [bot index]"""
        dx, dz = _pl_dir(poly); out = []
        for m, o in self._mates(x, team):
            if m in self.mkway or o.get("x") is None: continue
            if math.hypot(o["x"] - bx["x"], o["z"] - bx["z"]) > MW_FOLLOW_M or abs(o["y"] - bx["y"]) > 2.5: continue
            if (o["x"] - bx["x"]) * dx + (o["z"] - bx["z"]) * dz >= 0.0: continue
            th = self._ahead(m, now, MW_FOLLOW_M + 1.0)
            if not th or len(th) < 2: continue
            tdx, tdz = _pl_dir(th)
            if tdx * dx + tdz * dz > 0.0 and _pl_d(bx["x"], bx["y"] - FOOT_UP, bx["z"], th) <= MW_HIT_M + 0.3: out.append(m)
        return out
    def _traffic(self, i, b, st, team, now, stalled):
        """walker i: a team-mate in its way ahead -> 'yield' (i makes way now), 'wait' (the other makes way / a queue), None (nobody / nothing to do)"""
        if self.pg is None: return None
        me = self._ahead(i, now, MW_AHEAD_M)
        if not me or len(me) < 2: return None
        fy = b["y"] - FOOT_UP; best = None
        for j, o in self._mates(i, team):
            if o.get("x") is None or j in self.mkway or o.get("dying") not in (0, None): continue
            dxz = math.hypot(o["x"] - b["x"], o["z"] - b["z"])
            if dxz > MW_AHEAD_M + 0.5 or abs(o["y"] - b["y"]) > 2.5: continue
            d_, s_ = _pl_ds(o["x"], o["y"] - FOOT_UP, o["z"], me)
            if d_ > MW_HIT_M or s_ < 0.15: continue   # not on my way ahead
            if best is None or dxz < best[0]: best = (dxz, j, o)
        if best is None: return None
        dxz, j, o = best; theirs = self._ahead(j, now, MW_AHEAD_M + 1.0)
        hd_ = False
        if theirs and len(theirs) >= 2:
            d2_, s2_ = _pl_ds(b["x"], fy, b["z"], theirs); a_, c_ = _pl_dir(me), _pl_dir(theirs)
            hd_ = d2_ <= MW_HIT_M and s2_ >= 0.15 and a_[0] * c_[0] + a_[1] * c_[1] < 0.0   # I am on their way ahead and we walk against each other
        if hd_:   # head-on
            fi = self._followers(i, b, me, team, now); fj = self._followers(j, o, theirs, team, now)
            order = [(i, j, fj), (j, i, fi)] if (len(fi), i) < (len(fj), j) else [(j, i, fi), (i, j, fj)]
            for y_, oth_, ofol_ in order:   # the side with fewer followers first; if it finds no spot, the other side
                side_ = [oth_] + ofol_; polys = [p_ for p_ in (self._ahead(k_, now, MW_PASS_M) for k_ in side_) if p_]
                men = [(self.ctx.bots[k_]["x"], self.ctx.bots[k_]["y"] - FOOT_UP, self.ctx.bots[k_]["z"]) for k_ in side_ if k_ in self.ctx.bots]
                if self.make_way(y_, team, now, polys, men, f"head-on with bot{oth_} ({len(ofol_)} behind it, {len(fi) if y_ == i else len(fj)} behind me)", True):
                    return "yield" if y_ == i else "wait"
            return None
        if theirs: return "wait" if stalled else None   # walking the same way in front of me: queue
        if not stalled or dxz > MW_BLOCK_M or not self.mw_ok(j): return None
        if now < self.mw_cool.get(j, 0.0): return "wait"
        side_ = [i] + self._followers(i, b, me, team, now); polys = [p_ for p_ in (self._ahead(k_, now, MW_PASS_M) for k_ in side_) if p_]
        men = [(self.ctx.bots[k_]["x"], self.ctx.bots[k_]["y"] - FOOT_UP, self.ctx.bots[k_]["z"]) for k_ in side_ if k_ in self.ctx.bots]
        return "wait" if self.make_way(j, team, now, polys, men, f"standing in bot{i}'s way", False) else None
    # ------------------------------------------------------------------ s8t459 DOORBLD / LEARNSEAL (rules above class Nav3D)
    def blk(self, team):
        """the building-map links team's planning may not use: its learned blocks + the standing doors' slabs (DOORBLD)"""
        p = self.pblk.setdefault(team, set())
        if not self.dblk: return p
        h = self._bu.get(team)
        if h is None or h[0] is not p or h[1] != len(p) or h[2] != len(self.dblk) or h[3] != id(self.dblk): h = self._bu[team] = (p, len(p), len(self.dblk), id(self.dblk), p | self.dblk)
        return h[4]
    def _own_door_check(self, i, b, team, s, gk, raw, now, st):
        """s8t459 OWNDOOR (rule at OWNDOOR_ON): would one standing door of the bot's own team (or of nobody) near it make this plan a lot shorter?"""
        G = self.pg; near = []
        for k, m in self._dmeta.items():
            if m[0] in (0, team):
                dd = math.hypot(m[1] - b["x"], m[2] - b["z"])
                if dd <= OWNDOOR_NEAR_M: near.append((k, dd))
        if not near: return
        st["owd_t"] = now; p = self.pblk.setdefault(team, set()); L1 = self._plen(raw)
        if len(self._owc) > 4000: self._owc = {}
        for k, dd in near:
            if L1 is not None and L1 < dd + OWNDOOR_GAIN_M: continue   # the way through the door is at least as long as the walk to it
            ck = (team, k, s, gk, len(p), len(self.dblk)); r = self._owc.get(ck)
            if r is None:
                others = [v for kk, v in self._dkeys.items() if kk != k]; bl = p.union(*others) if others else p
                if gk is not None: raw2 = G.astar(s, gk, blocked=bl)
                else:
                    ex_ = getattr(self, "exits", None)
                    raw2 = G.to_exit(s, blocked=bl, exits=ex_) if ex_ else None
                    if raw2 is None: raw2 = G.to_exit(s, blocked=bl)
                prs = self._dkeys.get(k) or set(); r = None
                if raw2 and any((u, w) in prs or (w, u) in prs for u, w in zip(raw2, raw2[1:])): r = self._plen(raw2)
                self._owc[ck] = r = (r,); self.ctx.inc("n3d_owndoor_plan")
            L2 = r[0]
            if L2 is None: continue
            gain = (L1 - L2) if L1 is not None else float("inf")
            if gain < OWNDOOR_GAIN_M: continue
            w_ = self.door_wish.setdefault(k, {}); new = i not in w_; w_[i] = (now, gain, team); self.ctx.inc("n3d_owndoor_wish")
            if new and self.ctx.stats.get("n3d_owndoor_log", 0) < 40:
                self.ctx.inc("n3d_owndoor_log")
                self.ctx.log(f"OWNDOOR bot{i} t{team} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}): door {k} in the way - "
                             + ("no way at all with it shut" if L1 is None else f"{L1:.0f} m with it shut") + f", {L2:.0f} m through it")
    def _plen(self, raw):
        """length (m) of a building-map node path, None for no path"""
        if not raw: return None
        G = self.pg; L = 0.0; a = G.p(raw[0])
        for q in raw[1:]:
            c = G.p(q); L += math.dist(a, c); a = c
        return L
    def wished(self, key, team, now):
        """s8t459 OWNDOOR -> (men who wished door key open inside OWNDOOR_WIN_S, any 'only way' wish); team = the wishers' team"""
        w_ = self.door_wish.get(key)
        if not w_: return 0, False
        for j in [j for j, v in w_.items() if now - v[0] > OWNDOOR_WIN_S]: w_.pop(j, None)
        n = 0; only = False
        for j, (tj, g, tm) in w_.items():
            if tm != team: continue
            n += 1; only = only or g == float("inf")
        return n, only
    def door_slab(self, c, n, w, hw, foot_y):
        """-> links (u, w) of the building-map nodes in a door's slab (c = its centre (x, y, z), n / w = its normal / width unit vectors (x, z), hw its half width)"""
        G = self.pg
        if G is None: return set()
        return G.slab_links(c, n, w, hw, foot_y, DOOR_SLAB_N, DOOR_SLAB_W, DOOR_SLAB_DN, DOOR_SLAB_UP)
    def door_block(self, key, pairs, on, meta=None):
        """DOORBLD: a door's slab links on / off (key = the door; meta = (team, x, z) for OWNDOOR)"""
        if not DOORBLD_ON or self.pg is None: return 0
        dm_ = self.__dict__.setdefault("_dmeta", {}); dw_ = self.__dict__.setdefault("door_wish", {})
        if on:
            self._dkeys[key] = set(pairs)
            if meta is not None and pairs: dm_[key] = meta
        else: self._dkeys.pop(key, None); dm_.pop(key, None); dw_.pop(key, None)
        self._owc = {}
        self.dblk = set().union(*self._dkeys.values()) if self._dkeys else set(); self._bu = {}
        pc_ = self.__dict__.get("_pcache")
        if pc_: pc_.clear()   # (the plan cache keys on the block count only)
        return len(pairs)
    def unseal(self, teams=(1, 2), hint=None, log=None, nodes=None, why="learned"):
        """LEARNSEAL -> number of learned links dropped + bridge nodes lifted (navgraph.seal_fix): the building-map pieces of the learned links
        (hint: only these links; nodes: these nodes' pieces) - none may be shut off from every way out a body can walk with only the doors shut"""
        G = self.pg
        if not LEARNSEAL_ON or G is None: return 0
        L = set().union(*[self.pblk.get(t) or set() for t in teams])
        seeds = sorted(set(nodes) if nodes is not None else {u for e in (hint if hint is not None else L) for u in e})
        if not seeds: return 0
        now = time.time(); gap_ = self.__dict__.setdefault("_useal_t", {})
        seeds = [k for k in seeds if now - gap_.get(k, -1e9) > UNSEAL_GAP_S]
        if not seeds: return 0
        for k in seeds: gap_[k] = now
        r = G.seal_fix(seeds, doors=self.dblk, learned=L, min_n=UNSEAL_MIN, rounds=UNSEAL_ROUNDS, piece_max=UNSEAL_PIECE_MAX)
        drop = set(r["drop"]); lift = set(r["lift"]); self.ctx.inc("n3d_unseal_check")
        if not drop and not lift: return 0
        for t2 in (1, 2): self.pblk.get(t2, set()).difference_update(drop)
        for k in lift: G.bridge[k] = 0
        self.unsealed |= drop; self.__dict__.setdefault("lifted", set()).update(lift); self._bu = {}
        pc_ = self.__dict__.get("_pcache")
        if pc_: pc_.clear()
        self.ctx.inc("n3d_unseal", len(drop)); self.ctx.inc("n3d_unbridge", len(lift))
        if log is not None and self.ctx.rn("n3d_unseal_log") < 20:
            self.ctx.inc("n3d_unseal_log"); p0 = G.p((sorted(lift) or [min(drop)[0]])[0])
            log(f"AUDIT LEARNSEAL ({why}) {r['sealed0']} building-map nodes near ({p0[0]:.0f},{p0[1]:.1f},{p0[2]:.0f}) were shut off from every way out a man can walk (only the doors shut): "
                f"{len(drop)} learned blocks dropped, {len(lift)} narrow-passage nodes opened -> {r['sealed']} still shut")
        return len(drop) + len(lift)
    def _aside(self, y, b, team, polys, men, now, quiet=False):
        """nearest building node (walking distance, MW_SEARCH_M) off the given paths / stairs / passages -> node path from bot y's spot, or None"""
        G = self.pg; fy = b["y"] - FOOT_UP; s = G.nearest(b["x"], fy, b["z"], PRE_START_M, 1.2)
        if s is None: return None
        blk = self.blk(team); dist = {s: 0.0}; par = {s: None}; pq = [(0.0, s)]; n = 0; F = G.flags
        mates = [(o["x"], o["y"] - FOOT_UP, o["z"]) for j, o in self._mates(y, team) if o.get("x") is not None and math.hypot(o["x"] - b["x"], o["z"] - b["z"]) < MW_SEARCH_M + 2.0]
        for j, m in self.mkway.items():   # spots other men are stepping aside to are taken
            if j != y and m.get("goal"): mates.append(m["goal"])
        while pq:
            c, u = heapq.heappop(pq)
            if c > dist.get(u, 1e9): continue
            n += 1
            if n > MW_MAX_EXP: break
            pu = G.p(u)
            if c >= 0.5 and not F[u] & 32 and not self._stair(u) and all(_pl_d(pu[0], pu[1], pu[2], p_) >= MW_CLEAR_M for p_ in polys) \
                    and all(math.hypot(pu[0] - mx, pu[2] - mz) >= MW_MATE_GAP_M or abs(pu[1] - my) > 1.6 for mx, my, mz in mates) \
                    and (not quiet or (not self.busy(team, pu[0], pu[1], pu[2], now, y) and not self._near_stair(u))):
                out = []
                while u is not None: out.append(u); u = par[u]
                return out[::-1]
            for w in G.nbrs(u):
                if (min(u, w), max(u, w)) in blk: continue
                pw = G.p(w); nc = c + math.dist(pu, pw)
                if nc > MW_SEARCH_M or nc >= dist.get(w, 1e9): continue
                if any(math.hypot(pw[0] - mx, pw[2] - mz) < MW_MAN_R and abs(pw[1] - my) < 1.6 for mx, my, mz in men): continue   # never through them
                dist[w] = nc; par[w] = u; heapq.heappush(pq, (nc, w))
        return None
    def make_way(self, y, team, now, polys, men, why, wait, quiet=False, pose_after=None):
        """bot y steps aside (the nearest node off polys, see _aside); wait = then stand until its own way ahead is clear -> True when started"""
        b = self.ctx.bots.get(y)
        if b is None or self.pg is None or self.mover is None or y in self.mkway or b.get("x") is None or not self.mw_ok(y): return False
        path = self._aside(y, b, team, polys, men, now, quiet)
        if not path:
            self.ctx.inc("mw_noaside")
            if self.ctx.stats.get("mw_log", 0) < 200: self.ctx.inc("mw_log"); self.ctx.log(f"MKWAY bot{y} {why}: no spot off the way within {MW_SEARCH_M:.0f} m at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f})")
            return False
        G = self.pg; pts = G.round_corners(G.pull(path)); q0 = G.p(pts[0])
        P = list(pts[1:]) if math.hypot(q0[0] - b["x"], q0[2] - b["z"]) < ARRIVE_M else list(pts)
        mine = self._ahead(y, now, MW_PASS_M) if wait else None; g_ = G.p(path[-1])
        self.mkway[y] = dict(sol=b.get("sol"), t0=now, phase="walk" if P else "wait", t_arr=now, pts=P, pcur=pts[0], goal=g_, wait=wait, mine=mine, why=why, team=team,
                             pl={}, pose_after=pose_after)
        if b.get("pose") in (1, 2): self.ctx.set_pose(y, "stand")
        L = sum(math.dist(G.p(u), G.p(w)) for u, w in zip(path, path[1:]))
        self.ctx.inc("mw_start_" + ("wait" if wait else "quiet" if quiet else "step"))
        if self.ctx.stats.get("mw_log", 0) < 200:
            self.ctx.inc("mw_log"); self.ctx.log(f"MKWAY bot{y} {why}: steps {L:.1f} m aside from ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) to ({g_[0]:.2f},{g_[1]:.2f},{g_[2]:.2f}){' and waits' if wait else ''}")
        return True
    def _passage_clear(self, i, b, m, now):
        """the way the waiting bot i wants to go (from its spot back to its route ahead when it stepped aside, then along it) has nobody on it and
        nobody walking onto it against it"""
        mine = m.get("mine")
        if not mine or len(mine) < 2: return True
        mine = [(b["x"], b["y"] - FOOT_UP, b["z"])] + list(mine)
        mdx, mdz = mine[-1][0] - mine[0][0], mine[-1][2] - mine[0][2]
        for j, o in self._mates(i, m["team"]):
            if j in self.mkway or o.get("x") is None: continue
            if math.hypot(o["x"] - mine[0][0], o["z"] - mine[0][2]) > MW_PASS_M + MW_AHEAD_M + 2.0: continue
            if _pl_d(o["x"], o["y"] - FOOT_UP, o["z"], mine) <= MW_CLEAR_M - 0.3: return False
            th = self._ahead(j, now, MW_AHEAD_M + 1.0)
            if th and len(th) >= 2 and (th[-1][0] - th[0][0]) * mdx + (th[-1][2] - th[0][2]) * mdz < 0.0 and any(_pl_d(px, py, pz, th) <= MW_HIT_M for px, py, pz in mine): return False
        return True
    def _mw_end(self, i, now, why):
        m = self.mkway.pop(i, None); st = self.st.get(i)
        if st is not None: st["pp"] = None; st.pop("stall", None); st["seg_t"] = now; st.pop("lastfail", None)   # the route is planned again from here
        self.mw_cool[i] = now + MW_COOL_S; self.stop_fn(i)
        if m and m.get("pose_after"): self.ctx.set_pose(i, m["pose_after"])
        self.ctx.inc("mw_end_" + why.split()[0])
        if m and self.ctx.stats.get("mw_endlog", 0) < 200: self.ctx.inc("mw_endlog"); self.ctx.log(f"MKWAY bot{i} done ({why}) after {now - m['t0']:.1f} s")
    def mkway_step(self, i, b, now):
        """drive a bot that makes way: walk to its spot (DLL follower), then (wait) stand until its way is clear -> True while handled here"""
        m = self.mkway.get(i)
        if m is None: return False
        if b.get("sol") != m["sol"] or b.get("x") is None or b.get("dying") not in (0, None) or b.get("bseat") or b.get("seated") == 1: self.mkway.pop(i, None); self.ctx.inc("mw_end_gone"); return False
        G = self.pg; fy = b["y"] - FOOT_UP
        if m["phase"] == "walk":
            P = m["pts"]
            for j in range(min(6, len(P)) - 1, -1, -1):
                q = G.p(P[j])
                if math.hypot(q[0] - b["x"], q[2] - b["z"]) < ARRIVE_M and abs(q[1] - fy) < 0.8: m["pcur"] = P[j]; del P[:j + 1]; break
            if P and now - m["t0"] <= MW_WALK_S:
                pl = m["pl"]; cut_ = hairpin_cut(G, m.get("pcur"), P, 6)
                pl["wp_pts"] = [(G.p(k)[0], G.p(k)[2]) for k in P[:cut_]]; pl["target"] = pl["wp_pts"][0]
                pl["arrive_m"] = ARRIVE_M; pl["walk"] = WALK; pl["mvnav"] = MVNAV; pl["wpnav"] = True
                self.mover.step(i, b, pl, now); return True
            if not m["wait"]: self._mw_end(i, now, "arrived" if not P else "walk timeout"); return True
            m["phase"] = "wait"; m["t_arr"] = now; self.ctx.inc("mw_arrived" if not P else "mw_walk_timeout")
        self.stop_fn(i)   # wait: stand at the spot
        if now - m["t_arr"] < MW_WAIT_MIN_S: return True
        if self._passage_clear(i, b, m, now):
            m.setdefault("clr_t", now)
            if now - m["clr_t"] >= MW_CLEAR_HOLD_S: self._mw_end(i, now, "way clear"); return True
        else: m.pop("clr_t", None)
        if now - m["t_arr"] > MW_WAIT_MAX_S: self._mw_end(i, now, "wait timeout")
        return True
    def off_passage(self, i, b, team, now, why, pose_after=None):
        """v59z207: a bot about to stand still on a stair node / a walkers' passage of the building map steps to the nearest node off it -> True when started"""
        if not MW_ON or self.pg is None or i in self.mkway or b.get("x") is None: return False
        G = self.pg; k = G.nearest(b["x"], b["y"] - FOOT_UP, b["z"], 0.6, 1.0)
        if k is None or G.flags[k] & 1: return False   # not on the building map, or on its terrain nodes
        p_ = G.p(k); on_st = self._stair(k) or self._near_stair(k, 0.75)
        if not on_st and not self.busy(team, p_[0], p_[1], p_[2], now, i): return False
        return self.make_way(i, team, now, [], [], f"{why} {'on a stair' if on_st else 'on a walkers passage'}", False, quiet=True, pose_after=pose_after)

    def leave(self, i, now, why):
        s = self.st.pop(i, None); self.waiting.pop(i, None); self.__dict__.get("sjobs", {}).pop(i, None)   # v59m: a stale job must not resume
        if self.mkway.pop(i, None) is not None: self.ctx.inc("mw_end_leave")   # v59z207: hit / plan change - the step aside ends too
        if s is None: return
        self.left[i] = now - (REENTER_S - RESUME_S if N3RESUME_ON and why in RESUME_WHY else 0.0); self.ctx.inc("n3d_exit_" + why)
        self.ctx.log(f"NAV3D bot{i} out ({why}) after {now - s['t0']:.0f} s, {s['scans']} scans, {s['segs']} segments")

    def dump(self, path):
        """v47e: write both teams' graphs (nodes + links) as JSON for offline inspection."""
        import json
        out = {t: dict(nodes=M.nodes, adj={k: sorted(v) for k, v in M.adj.items()}) for t, M in self.maps.items()}
        with open(path, "w") as f: json.dump(out, f)
