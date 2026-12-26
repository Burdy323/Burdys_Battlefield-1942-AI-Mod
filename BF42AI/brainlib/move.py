"""Closed-loop steering to a ground target with stuck diagnostics.
Facts: ctl thr=1 ~5 m/s; lookX=+1 increases heading atan2(fx,fz) ~85 deg/s (ctltest).
v21 (DLL v64, HANDOFF 2026-10-26 ~19:15): idle AI soldiers' physics is ASLEEP: rigid body R = [body+0x60] (vt 0x8F7218), sleep
counter R+0x94 = -1 (24/24 airborne bots; 100 = awake, wake method 0x53F110 sets 100). Asleep -> no gravity/collision/ground contact ->
throttle cannot move the bot. waketest: R+0x94 = 100 every 0.1 s -> 4/4 bots walked/ran 0.7-6.3 m/s, control 0/3. So every movement
tick we keep R+0x94 = 100 for the driven bot (body = [soldier+0x3C], R = [body+0x60], resolved once per soldier via peeks; the DLL
'bodyw' only writes objects with vt 0x8F7218 / 0x8EB128). v20's lift (0/16 in brain) is removed.
v21c (2026-10-26 eve): the last STUCK (bot28, 19:20:39, Throttle 0.00) was a FALSE positive: progress[i] was never reset when a bot left
MOVE/FMOVE. bot28's window started at its MOVE 19:20:13, it then fought prone in place until 19:20:37, and the first MOVE tick after that
compared against the 26 s old point -> 'moved 0.00 m in 1.5 s'. Throttle 0.00 = the fight's ctl, the new ctl had not landed yet.
Fix: the progress window and turn observation restart when the bot was not driven for > GAP_S or its soldier object changed (respawn)."""
import json, math, os, sys, time, shutil
from . import bankout, bodyrays, climb as _climb, geostep as _geostep   # s8t498, s8t510
from .core import wrap, CTL_MS

ARRIVE_M = 1.0
GAP_S = 1.0     # DESIGN CHOICE (v21c): no step() for longer than this = the bot was not being driven -> restart windows

WP2D_MAX_ERR, WP2D_STUCK_S = 180.0, 3.0   # [D] v49j: follower only within this heading error / not within this long after a stuck. v59z37 (USER 2026-11-08:
#   bots stop and slowly turn their heads before a turn): 60 -> 180 - errors over 60 deg went to the per-tick ctl turn (look err/30 clamped 1 = ~85 deg/s,
#   throttle cos(err), 0 over 90 deg: a 180 deg turn stood ~1.4 s); the DLL follower turns per frame (wpk.txt tau 0.05, clamp 8 = ~720 deg/s) and
#   walks within its gate (wpk.txt gateCos 0.5 = 60 deg). Safety net for the v49j case (follower did not turn a bot): WP2D_TURNCHK below.
WP2D_TURNCHK_ERR, WP2D_TURNCHK_S, WP2D_TURNCHK_DEG = 60.0, 0.8, 15.0   # [D] v59z37: under the follower with |err| > ERR, if |err| has not dropped by DEG
#   within S seconds, the bot is not closing (pl closing, 1 s window) and its DLL aim is off (ctx.aim_until, core.send), the rest of this plan uses the ctl turn (pl no_wp2d; counter wp2d_noturn,
#   log WP2DNOTURN)
WP2D, WP2D_R = True, 0.5   # v49f switch wp2d.txt: 2D movement on the DLL per-frame follower / point reached radius [D]
WP_MS, WP_R = 700, 0.3   # v47t DESIGN: follower list lapses 700 ms after the last tick; point reached within 0.3 m
MV_EXT, MV_MS = 0.7, 600   # v47s: = the DLL mv stop radius (bf42ai.c mvVec 0.7 m); drive lapses after 600 ms without a new tick
RUN_TEST = True   # v36z7: see step()
MV_DRIVE = False  # v41t (mvd1: stuck OBJ windows 59% vs 6-18% -> OFF until the mv strafe sign / wall behaviour is verified): drive with the DLL throttle+strafe vector (False = v41s turn first, throttle only within 45 deg)
THR_COS = True   # v42a: throttle = cos(heading err) under 90 deg (was 1 under 45 deg, else 0)
# s8t368 STUCKCAP (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log + round report 'STUCK events (counter) / STUCK lines 125 / 100']: the STUCK /
# STUCKPOS lines stop at 100 per round (the last 01:34:20), the last 3 minutes of on-foot stucks were invisible - and the STUCK peek behind them feeds
# ctx.inp_dead (RELSTRAND / RELDEAD). RULE [D] (switch stuckcap): after the first 100 a stuck is still logged (and peeked) once per bot per
# STUCK_BOT_GAP_S, up to STUCK_LATE_N more lines per round (counter stuck_late_log). 0 = as before.
try:
    from . import switches as _swmv
    STUCK_CAP_ON = _swmv.flag("stuckcap", True)
except Exception: STUCK_CAP_ON = True
STUCK_BOT_GAP_S, STUCK_LATE_N = 10.0, 300
# s8t476 ORBITSTOP (USER 2026-12-19: 'bots run circles at full speed round a spot 1-2 m away' - saved round 21:26 FH Alpenfestung). FACTS [V bf42brain.log
# 21:30:26-21:30:56]: bot9 (BOARD the M19, just out of a building rescue) on the 2D per-frame follower ran -2130 deg in 12 s at 5.4 m/s within 1.8 m of its
# first route point (1217.5,330.5), 2.1 m off, for 30 s: at run speed the hull turns ~177 deg/s, a circle of 5.4 / 3.1 = 1.75 m - the point (reached within
# WP2D_R 0.5 m) lies inside it and the man orbits it. RULE: within ORBIT_NEAR_M of its point, no closer for ORBIT_S and the heading more than ORBIT_ERR_DEG
# off -> stand and turn to it (up to ORBIT_STOP_S, until within ORBIT_GO_DEG), then on from a standstill - straight at it [D]
try: ORBIT_ON = _swmv.flag("orbitstop", True)
except Exception: ORBIT_ON = True
ORBIT_NEAR_M, ORBIT_S, ORBIT_ERR_DEG, ORBIT_STOP_S, ORBIT_GO_DEG = 3.0, 1.0, 45.0, 1.0, 20.0
# s8t477 ORBITSPIN (test round 12-19 22:54 FH Alpenfestung: 15 CIRCLE lines, 3 ORBITSTOP). FACTS [V replay 225433 pid 212 t 508-528, bf42brain.log]:
# bot42 (BOARD for the B26 after a kit pickup) ran 1.2 m loops round (1316.7,327), one every 2 s, -1352 deg in 12 s; ORBITSTOP stayed silent - its
# 'no closer for 1 s' clock restarts whenever the man faces the point or gains 0.3 m, which an orbit off the point's centre does every lap. RULE [D]:
# a man who turned ORBIT_SPIN_DEG within ORBIT_WIN_S while every position stayed within ORBIT_SPIN_R_M of their mean is circling, whatever his point's
# distance: the same stand-and-turn (ORBIT_STOP_S / ORBIT_GO_DEG), the history cleared after it
try: ORBITSPIN_ON = _swmv.flag("orbitspin", True)
except Exception: ORBITSPIN_ON = True
ORBIT_SPIN_DEG, ORBIT_WIN_S, ORBIT_SPIN_R_M = 330.0, 3.0, 2.5
# s8t490 ORBITAIM. FACT [V bf42brain.log soak 12-21]: Goodwood 04:07:10-04:07:28 bot14 circled its route point (541.5,816.5) for 18 s, ORBITSTOP came seven times, each time 1.7 m off with err +31..+38 deg; Alpenfestung 03:25
# bot3 five times, 1.4-1.8 m, +30..+44. [V] He may run on from ORBIT_GO_DEG = 20 deg, but at 1.7 m the point's 0.5 m circle is only 17 deg wide. [U] That alone does not keep a man circling (movement model in tests/test_play8.py: he
# arrives with the old rule too), so the cause is open: ORBITSTOP now logs his track of the lap (x, z, heading every ~0.3 s), the steering in use and the detour point.
# RULE [D]: (1) he runs on when his heading leads through the inner ORBIT_HIT of the point's radius, at the latest after ORBIT_STOP_S; (2) a second stop at the same point within ORBIT_AGAIN_S: he goes straight at it with the
# vector drive ('mv': sideways too, no turning circle) for up to ORBIT_MV_S. Switch orbitaim
try: ORBITAIM_ON = _swmv.flag("orbitaim", True)
except Exception: ORBITAIM_ON = True
ORBIT_HIT, ORBIT_GO_MIN_DEG, ORBIT_AGAIN_S, ORBIT_MV_S = 0.6, 6.0, 8.0, 1.5
def mv_over(md, i, pl, now):
    """-> True: man i's vector drive (md = {man: time of its last order}) belongs to a walk that ended. FACT [V Alpenfestung 04:42:36-04:42:50, bot4 (BOARD) circled for 14 s]: move_orbit_mv_ticks 258 = mv_drive_stop 258 - the
    main loop took the drive back in the tick that gave it, for every state but OBJ / MOVE / FMOVE; an order of this very tick is not a leftover"""
    if i not in md: return False
    if ORBITAIM_ON and abs(now - md[i]) < 0.02: return False
    return pl is None or pl.get("state") not in ("OBJ", "MOVE", "FMOVE")
# s8t490 TGTSWAP (log only). FACT [V server Alpenfestung 2026-12-21 05:22:47 bot48, 05:23:27 bot13]: a walking man's point flipped every 0.3 s between two places tens of metres
# apart (two rules, each sure of its own way) - he turned on the spot; no line named the rules. Now: his point goes A > B > A within SWAP_S, SWAP_N times, A and B more than
# SWAP_M apart -> one line with both points and the code line that gave each (counter move_tgtswap). Switch tgtswap
SWAP_S, SWAP_N, SWAP_M = 1.5, 3, 4.0
try: TGTSWAP_ON = _swmv.flag("tgtswap", True)
except Exception: TGTSWAP_ON = True
# s8t490 ARRHOLD. FACT [V same log, the cause in lanes.py VIALAST]: step() says 'arrived' and leaves the last full-throttle order standing (the caller gives the next point); a caller that keeps the same point sends the man through
# it and back for ever. RULE [D]: he left the radius of an unchanged point and came to it again within ARR_AGAIN_S -> he stands there until the point changes. Switch arrhold
try: ARRHOLD_ON = _swmv.flag("arrhold", True)
except Exception: ARRHOLD_ON = True
ARR_AGAIN_S, ARR_SAME_M = 12.0, 0.3
def orbit_go(dist):
    """s8t490 ORBITAIM: the heading error (deg) from which a run at a point dist m off hits it"""
    if not ORBITAIM_ON: return ORBIT_GO_DEG
    return max(ORBIT_GO_MIN_DEG, min(ORBIT_GO_DEG, math.degrees(math.asin(min(1.0, ORBIT_HIT * WP2D_R / max(dist, 0.1))))))
# v59z72 (USER Tobruk test s8t141, 4 pics of bots piled against sandbags: 'the bots for one don't seem to jump to try and get over obstacles such as
# sandbags (mainly), but they also don't seem to accelerate through the jump. So the key ... is running up to them, hit them, pressing space whilst
# continuing to run, and then you clear it'). FACTS [V s8t141 log]: 457 stuck probes, 2 jumps - the rule wanted the ray at floor + 0.85 m free;
# JUMPPROBE: knee + clear rays hit in 34 of 40 (26 of the 40 bots crouched: their 'chest' ray starts lower than a standing one's 1.3 m). The
# player's own jump at (1833,616): knee ray hit 0.31 m, clear ray hit 0.38 m, chest ray (1.3 m) free - rise +1.38 m, 3.6 m on, landed +0.28 m:
# an obstacle of 0.85-1.3 m is crossed by run + jump. NOW [D]: jumpable = an OBJECT in the knee ray within JUMP_RAY_M and a ray at floor +
# JUMP_TOP_M free (floor = the terrain under the bot, or y - 1 on a floor above it - not the pose-dependent body point); a low pose stands first;
# the jump comes with JUMP_PUSH_S of full throttle straight ahead (the push the player describes)
JUMP_TOP_M, JUMP_PUSH_S = 1.6, 1.2
# v59z73 (USER Tobruk test s8t142: 'Did some jumps for you'). FACTS [V s8t142 HJUMP, the player's sandbag jumps at (1837-1839, 614-619)]: rise
# +1.34 / +1.37 / +1.40 / +1.54 m, back on the ground 5.1-6.9 m on; one of them with the 0.85 m AND the 1.3 m ray hit 1.4-1.5 m ahead (an
# obstacle of 1.3 m or more, cleared); take-off 1.7-2.0 m BEFORE the obstacle, at a run; the one start from close in (wall 1.2 m ahead in all
# three rays) rose +0.93 m and stopped after 1.4 m. Bots [V]: 7 stuck-jumps from standing against the obstacle (3 over, 1 not, 3 open); 19 of
# 39 stuck probes had the 1.3 m ray hit = no jump; learned links taken at a run: 84 over / 13 not. NOW [D]: JUMP_TOP_M 1.3 -> 1.6 (rises to
# 1.54 m seen) and a RUN-UP: back off JUMP_BACK_S, run JUMP_RUN_S at full throttle, jump, keep the throttle JUMP_PUSH_S. 'Got over' = 1 m
# beyond the stuck spot along the heading.
JUMP_BACK_S, JUMP_RUN_S = 0.8, 0.35
from . import switches as _sw490
WEDGE_JUMP_S = 10.0
# s8t490 WEDGESOON (soak rounds 12-21, FACTS [V logs]: 12 / 17 / 28 men a round stuck within 20 s of leaving a gun or seat, 113 / 111 / 255 s in all; every man who left the Nebelwerfer (1033,1292) of FH Alpenfestung stood
# wedged against it for 20-32 s on ground the map calls open, the run-up jump at the 6th stuck freed him at once; the same at Foy's Flak18 and Flak38): out of a seat less than WEDGE_SOON_S ago and on open ground the
# jump comes at the WEDGE_SOON_N th stuck
WEDGESOON_ON, WEDGE_SOON_S, WEDGE_SOON_N = _sw490.flag("wedgesoon", True), 20.0, 2
# s8t490 STUCKSTAND. FACT [V 12 server rounds]: 358 of 1063 stuck events were CROUCHING men, 183 of them in runs of 4+ at one spot (Foy 12-21 06:44: bot25 45 s, bot47 45 s behind the knee-high sandbags of their guns; OBJHOLD, GUNWALK).
# Every jump that frees a man (pit, wedge, knee) asks for a standing one. Why they crouch: bf42brain's idle rule crouches a holder on his way who has not moved for 1.5 s - a man pushing at a wall; the probe's own stand-up (once per spot)
# was undone 0.8 s later. RULE [D]: from the STUCKSTAND_N th stuck on a spot a crouching man stands up (at most every STUCKSTAND_S), and for STUCK_IDLE_S after a stuck he is no idle man. Switch stuckstand; counter jump_stuck_up
STUCKSTAND_ON, STUCKSTAND_N, STUCKSTAND_S, STUCK_IDLE_S = _sw490.flag("stuckstand", True), 2, 3.0, 5.0
# s8t498 GUNSTAND. FACTS [V EoD server rounds 12-22]: 69 of 83 stuck events on the walk to a gun were CROUCHING men (Irving (1415.5,1375.1): two men 19 and 9 times, bot48 30 s before a knee-high thing he could jump: 'POSEFLIP 2->1 |
# idle_pose_pass'). gunuse.py walks a man with a plan of its own; the idle rule read only his main plan (none / OBJHOLD), so its time of the last stuck was never seen there. RULE [D] (switch gunstand): the time is kept per man
# (ctx.stuck_at), and a man on his way to a gun (gunuse.walk) is no idle man. 0 = as before.
try: GUNSTAND_ON = _sw490.flag("gunstand", True)
except Exception: GUNSTAND_ON = True
def pushing(pl, now, ctx=None, i=None):
    """a man whose plan got stuck a moment ago: he is trying to walk, not resting"""
    if GUNSTAND_ON and STUCKSTAND_ON and ctx is not None and now - (ctx.__dict__.get("stuck_at") or {}).get(i, -1e9) < STUCK_IDLE_S: return True
    return bool(STUCKSTAND_ON and pl and now - pl.get("stuck_t", -1e9) < STUCK_IDLE_S)
def gun_walker(gu, i):
    """he is on his way to a gun"""
    return bool(GUNSTAND_ON and gu is not None and i in (getattr(gu, "walk", None) or ()))
# s8t335 ROTATED WEDGE JUMP (FACT [V r335 analysis C]: an Allied spawn point in the Foy trench (223.6,65.9,924.0) held one bot 1095-1674 s in 3 of 6 rounds -
# every wedge jump ran along its heading toward the blocked waypoint (95-180 jumps a round), while bot35 / bot42 / bot19 got out east-south-east, the way
# the learned bot link 111,462,3 points): the k-th wedge jump on one spot takes a learned jump link's direction (take-off within WEDGE_LINK_M) first,
# then the first wedge heading + WEDGE_OFFS; the body turns to it first (up to WEDGE_TURN_S, within WEDGE_TURN_TOL), then the run-up jump [D]. Switch 'wedgerot'.
WEDGE_ROT, WEDGE_LINK_M, WEDGE_TURN_S, WEDGE_TURN_TOL = True, 3.0, 1.2, 12.0
WEDGE_OFFS = (180.0, 90.0, -90.0, 135.0, -135.0, 0.0)
# s8t336 (USER 2026-12-04 'Yes, look into them': the Foy stuck spots). FACTS [V r1-r6 logs + Maps/FH_Battle_Of_Foy; scratchpad t336 analysis336.txt east + check:east]:
# STUCKMAP (1610,1050) x551, (1650,1040) x198, (1620,1040) x184 = the closed sandbag gun pits of the east Axis guns (E10 Mortar (1617.3,1056.7)
# pega_sandbag_oc_m1, E11 / E12 Flak18 pega_sandbag_big_m1) - filled solid on the walking map (hazards.build_obstacles), so a man who leaves the gun
# stands in blocked cells; open_k sends him at the nearest open cell outside the ring, the wall stops him; ~25 bot-min stuck. Every logged escape came 3-5 s
# after a LANEDROP (it keeps the plan): 8 of 9 pit LANEDROPs were followed by 'GOT OVER' - the run-up jump along the heading works once it runs; but the
# wedge jump came only at the 6th stuck on the spot (18-21 s after the leave: two side probes, three scans that walk the man about inside the ring) and in
# the s8t334 code the plan was popped in the same tick ('blocked ... re-picked'); the side-probe jump is refused there (knee + clear rays hit a per-bot
# object at 0.09-0.52 m, vt 0x8EB128 - the man's own body [U]). 16 learned in-ring links exist (live:bot): E10 808,528,6 x29 (-92 deg), 808,528,5 x23 (-123),
# but at the dominant spot the nearest-first order tried 808,528,3 (117 deg, 2 jumps) first. RULES [D]:
#  PIT_JUMP     - a man stuck (standing) in a blocked 2D cell under a small static object (obstacles.json cells: sandbag rings filled solid, carts ...) jumps at
#                 that first stuck: the first try on a spot is the plain run-up along his heading (toward the blocked waypoint - the jump that got over), the
#                 next ones the wedge bearings (learned links, then turns), one try per PIT_JUMP_S; that tick sends no side probe / scan and does not mark the
#                 plan blocked (the jump needs the plan to keep calling step()). Switch 'pitjump'.
#                 FACT [V sim s336_foy_fix, first version; obstacles.json]: obstacles.json also fills house ruins (fh_frtwnhse4_des_m1 74 cells at (789,1052): bot22
#                 jumped 11x inside it, 0.0-0.3 m) and lumber piles (eu_lumber1_m1, bot35 7x) - places the building map covers; the east rings have no
#                 building-map node (0 in the E10 / E11 boxes, none within 1.5 m of E12 - analysis336 east). So [D]: no pit jump where a building-map node lies
#                 at the man's feet (Mover.bldnode = the building rescue's own node test; that rescue takes such places).
#  WEDGE_SORT_N - the learned links within WEDGE_LINK_M are tried by jump count, then distance (survey links, 0 jumps, last). Switch 'wedgesortn'.
#  RESCAN_S     - (village notch (845.0,1027.5), check:village: the spot memory stops the scan at the 6th stuck for SPOT_S and every re-picked plan is blocked
#                 at its first stuck, so a wedged man never scanned again - yet a 12-ray scan there finds the one way out (north) even from heading -124):
#                 a man on a remembered stuck spot (6 stucks) scans once more every RESCAN_S (scan_rescan). Switch 'rescan' (None = off).
#  JUMP_FALL    - (Foy bridge, check:cammo: 12 'live:bot' links / 29 jumps over the deck's south parapet, 12-14 m above the river, were learned as obstacle
#                 jumps - a stuck jump that 'got over' is booked with no height check, and the s8t335 wedge rotation tries links within 3 m first): a stuck
#                 jump that ends JUMP_FALL_M or more below its take-off, or swimming, learns no link (jump_note_skip_fall / _swim); at load, links that
#                 leave a bridge deck or touch its rim (DECK_LINK_M along the link) are dropped (drop_deck_links). Switch 'jumpfall'.
PIT_JUMP, PIT_JUMP_S = True, 4.0
PIT_AGL_M = 2.4   # review s8t336 [D]: a pit jump only for a man standing within this of the terrain (not on a floor / deck over an obstacle cell; = nav3d GROUND_AGL order)
WEDGE_SORT_N = True
RESCAN_S = 15.0
JUMP_STALE_S, JUMP_TRY_MAX_S = 1.0, 5.0   # review s8t336 [D]: a run-up this long past its jump time / a jump judged this long after take-off -> dropped (another driver had the man)
JUMP_FALL, JUMP_FALL_M, DECK_LINK_M = True, 2.0, 4.0   # DECK_LINK_M = the first metres of a link a bot's jump books cells under (NOTE_BOT_CELLS_M + NOTE_TAKEOFF_M); [V test (C)] the west deck end's parapet lies 3 m out along 505,517,1
JUMP_STUCK, JUMP_RAY_M, JUMP_CLEAR_M = True, 1.2, 0.85   # v50e (USER step 5: jump over low obstacles): [D] knee ray range, clear height above the floor (< 0.92 m rise)
# s8t348 NO JUMP OVER A SHIP'S RAIL (USER Iwo Jima co-op test 2026-12-06: men jumped into the water trying to enter a landing craft and drowned; facts at
# naval.CRAFT_LEVEL: 'JUMPSTUCK bot41 BOARD at (293.9,67.6,967.0): knee ray hit 0.42 m' on the Enterprise gallery rail, then the fall to the sea x3).
# RULE [D] (switch jumpshipedge, set by bf42brain): a stuck man standing on a ship's deck graph does not jump (nor stand up for a jump) when no deck node
# lies beyond the obstacle (0.5 m past the knee ray's hit, at least 0.8 m, up to 2.5 m out, within 0.35 m of his line) at about his floor
# (naval.deck_edge_ahead) - the side-steps and scans below go on. Review s8t348: the same for the last-resort wedge jump (6 stucks on one spot) along
# the bearing it would take; the pit jump needs < PIT_AGL_M above the ground, never true on a ship's deck.
JUMP_SHIPEDGE = True
SIDESTEP, SIDE_MAX, SIDE_RAY_M, SIDE_STEP_M, SIDE_WAIT_S = True, 2, 2.5, 1.8, 0.3   # v48x (USER 2026-10-31): stuck with the 2D map saying 'open' ->
# probe left/right (60/90 deg, chest height) and step to the most open side; switch sidestep.txt. [D] attempts per plan / probe length / step / reply wait
LEARN = True   # v48x: a stuck bot's forward probe hitting a static object (not a soldier) within LEARN_M -> nav.learn (switch navlearn.txt)
LEARN_M = 1.0
LEARN_VEH_M = 6.0   # [D] v59z95: no stuck learning for a hit this near a vehicle (parked or moving)
SLOPE_KNEE_M, SLOPE_MIN = 0.7, 0.84   # v59z78 [D]: stuck + terrain at knee height this near + chest-height terrain behind it on a slope >= 0.84 (40 deg; measured stuck banks 47-51 deg) = a bank
SCAN, SCAN_MAX, SCAN_N, SCAN_RAY_M, SCAN_WAIT_S = True, 3, 12, 3.5, 1.0   # s8t50 (USER s8t49: 'if a bot is running in place for more than a second, it stops,
# rayscans its environment, and moves in the appropriate direction'): after the side-steps, a full ray fan (12 directions x chest + knee) [D]
SPOT_R, SPOT_S = 2.5, 90.0   # [D] s8t52: stuck spots remembered per bot across plans (radius, memory)
SCAN_STEP_M, SCAN_GO_S, SCAN_TGT_W, SCAN_MIN_FREE = 2.5, 1.5, 1.5, 1.2   # [D] escape length / time; weight of the target bearing; least free metres
UNSTICK, UNSTICK_S, UNSTICK_MAX = False, 1.2, 3   # v41u OFF (un1-un3: B3 no-move windows 23-29% vs 6-18%, no clear gain) - DESIGN: escape drive length / escapes per plan before giving the target up

# v59z67 (USER 2026-11-11: 'bots can jump so wouldn't this be possible (blocked routes accessed by jumping)?'). FACTS [V replay d8hmhsud5e, Tobruk]:
# 47 players made 1127 jumps of 0.5-6 m in 40 min; 326 crossed a walking-map cell that is blocked and that nobody walked (281 take-off spots,
# most at the first-line belts); the bots jump only AFTER a stuck (0 jumps in the Tobruk game test - every JUMPPROBE found the clear ray blocked).
# A walker running within JUMPSPOT_R of a link's take-off point, its heading and its target bearing within JUMPSPOT_DEG of the link's direction,
# jumps there (DLL 'jump i 150'); a link that fails JUMPSPOT_FAILS times with no success is off for the run [D]
JUMP_SPOT, JUMPSPOT_R, JUMPSPOT_DEG, JUMPSPOT_COOL_S, JUMPSPOT_V, JUMPSPOT_FAILS, JUMPSPOT_OK_M = True, 1.0, 35.0, 2.0, 2.5, 3, 2.5
JUMP_CELL_M = 2.0   # = tools/replaylearn.py
NOTE_TAKEOFF_M = 1.5   # v59z73 [V s8t142: the player takes off 1.7-2.0 m before the obstacle; the link fires within JUMPSPOT_R 1.0 of its point]
NOTE_MIN_M, NOTE_CELLS_M, NOTE_BOT_CELLS_M = 1.0, 6.0, 2.5   # v59z69 live jump links: least travel of a jump that counts (= the stuck-jump 'got over' test); cells under at most
# the replay tool's longest jump (human: take-off -> landing measured); a bot's position is read 1-2.5 s after its jump, so only the first 2.5 m count [D: knee ray hit <= JUMP_RAY_M + the obstacle]
def _body_vt():
    from .core import BODY_VT
    return BODY_VT


class Mover:
    rescue = None   # v59z224: bf42brain bld_rescue
    def load_jumps(self, path):
        """human_jumps.json links -> self.jumps {(cell x, cell z): [(x0, z0, ux, uz, n, key)]}; -> number of links"""
        self.jumps = {}; self.jtry = {}; self.jlast = {}; self.jstat = {}
        try: d = json.load(open(path)).get("links") or {}
        except (OSError, ValueError): return 0
        for key, e in d.items():
            try:
                n = int(e[4]); L = math.hypot(e[2], e[3])
                if n < 1 or L < 1e-6: continue
                x0, z0 = e[0] / n, e[1] / n
            except (TypeError, ValueError, IndexError): continue
            self.jumps.setdefault((int(x0 // JUMP_CELL_M), int(z0 // JUMP_CELL_M)), []).append((x0, z0, e[2] / L, e[3] / L, n, key))
        return sum(len(v) for v in self.jumps.values())
    def save_jump_failed(self, path):
        """v59z100: this run's results of the SURVEY links ('s' keys: jumps over, jumps not over) summed into jump_failed.json; a link with
        JUMP_FAIL_N or more jumps and none over is not loaded again and its strip stays closed (brainlib/navrules.py) -> links failed for good"""
        new = {k: v for k, v in self.jstat.items() if str(k)[:1] in ("s", "g", "l") and (v[0] or v[1])}   # s8t341: + the map build's geometry links ('g', tools/geowalls.py) - one that never gets a man up is not loaded again (navrules.geo_links)
        if not new: return None
        try: J = json.load(open(path))
        except (OSError, ValueError): J = {}
        L = J.setdefault("links", {}); J.setdefault("note", "survey jump links tried by bots: key -> [jumps that got over, jumps that did not]; 0 over and 3+ not = closed for good (brainlib/navrules.py v59z100)")
        for k, v in new.items():
            e = L.setdefault(k, [0, 0]); e[0] += v[0]; e[1] += v[1]
        _geostep.fade(L, new)   # s8t510 GEOSHUT
        try:
            tmp = path + ".tmp"; json.dump(J, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, path)
        except OSError as e_: self.ctx.log(f"JUMPSPOT jump_failed.json write failed {e_!r}"); return None
        self.jstat = {k: v for k, v in self.jstat.items() if str(k)[:1] not in ("s", "g", "l")}
        return sum(1 for v in L.values() if v[0] == 0 and v[1] >= JUMPSPOT_FAILS)
    def drop_deck_links(self, nav, rim=()):
        """s8t336 (JUMP_FALL): learned links (not survey links) whose first DECK_LINK_M cross a bridge deck's edge (nav.deck cell vs not) or touch a deck-rim
        cell (deck_rim.json 'cells' = beside the deck, 1.5+ m under it) -> removed; -> number"""
        self.rim = set(rim or ())
        if nav is None or not (getattr(nav, "deck", None) or self.rim): return 0
        n = 0
        for c, L in list(self.jumps.items()):
            keep = []
            for e in L:
                x0, z0, ux, uz, cnt, key = e
                if not str(key).startswith("s") and self._deck_cross(nav, x0, z0, x0 + DECK_LINK_M * ux, z0 + DECK_LINK_M * uz): n += 1; continue
                keep.append(e)
            self.jumps[c] = keep
        return n
    def purge_deck_links(self, path, nav, rim=()):
        """s8t336 (JUMP_FALL): the learned links drop_deck_links drops, and the 'cells' entries under them (navrules opens a blocked cell a jump crossed at
        every start - FACT [V scratchpad t336 test (C)]: the Foy parapet falls opened (1016,1036) (1016,1037) (1037,1024) (1037,1025) beside the abutment), taken
        out of human_jumps.json (the file before the first purge kept as human_jumps.json.s336bak). A cell within one cell of a kept link's first NOTE_CELLS_M
        stays. -> (links removed, cells removed), or None (no file / no deck)"""
        self.rim = set(rim or ())
        if nav is None or not (getattr(nav, "deck", None) or self.rim): return None
        try: J = json.load(open(path))
        except (OSError, ValueError): return None
        links = J.get("links") or {}; jc = J.get("cells") or {}
        def corridor(x0, z0, ux, uz):
            n = int(NOTE_CELLS_M / 0.25) + 1; out = set()
            for q in range(n + 1):
                cx, cz = int(math.floor(x0 + ux * NOTE_CELLS_M * q / n)), int(math.floor(z0 + uz * NOTE_CELLS_M * q / n))
                out |= {(cx + a, cz + c) for a in (-1, 0, 1) for c in (-1, 0, 1)}
            return out
        gone, drop_c, keep_c = [], set(), set()
        for key, e in links.items():
            try:
                n = int(e[4]); L = math.hypot(e[2], e[3])
                if n < 1 or L < 1e-6: continue
                x0, z0, ux, uz = e[0] / n, e[1] / n, e[2] / L, e[3] / L
            except (TypeError, ValueError, IndexError): continue
            if not str(key).startswith("s") and self._deck_cross(nav, x0, z0, x0 + DECK_LINK_M * ux, z0 + DECK_LINK_M * uz): gone.append(key); drop_c |= corridor(x0, z0, ux, uz)
            else: keep_c |= corridor(x0, z0, ux, uz)
        if not gone: return (0, 0)
        cg = []
        for c in jc:
            try: xz = tuple(int(v) for v in c.split(","))
            except ValueError: continue
            if xz in drop_c and xz not in keep_c: cg.append(c)
        bak = path + ".s336bak"
        try:
            if not os.path.exists(bak): shutil.copyfile(path, bak)
            for k in gone: links.pop(k, None)
            for c in cg: jc.pop(c, None)
            tmp = path + ".tmp"; json.dump(J, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, path)
        except OSError as e_: self.ctx.log(f"JUMPSPOT deck purge not written {e_!r}"); return None
        return len(gone), len(cg)
    def _deck_cross(self, nav, x0, z0, x1, z1):
        """s8t336: the line (x0, z0) -> (x1, z1), sampled every 0.5 m, crosses a bridge deck's edge (nav.deck cell vs not) or touches a deck-rim cell"""
        dk_ = getattr(nav, "deck", None) or {}; rim_ = self.__dict__.get("rim") or ()
        def zone(x, z):
            k = nav._k(x, z)
            if k is not None and k in dk_: return 1
            return 2 if (int(math.floor(x)), int(math.floor(z))) in rim_ else 0
        n = max(1, int(math.ceil(math.hypot(x1 - x0, z1 - z0) / 0.5))); a = zone(x0, z0)
        if a == 2: return True
        for q in range(1, n + 1):
            if zone(x0 + (x1 - x0) * q / n, z0 + (z1 - z0) * q / n) != a: return True
        return False
    def add_links(self, links):
        """v59z69 survey links (brainlib/survey.load_links: take-off x, z, direction x, z, key) -> self.jumps; -> number added"""
        for x0, z0, ux, uz, key in links: self.jumps.setdefault((int(x0 // JUMP_CELL_M), int(z0 // JUMP_CELL_M)), []).append((x0, z0, ux, uz, 0, key))
        return len(links)
    def note_jump(self, x0, z0, x1, z1, src, cm=NOTE_CELLS_M):
        """v59z69 LIVE JUMP LINKS (USER 2026-11-11: future maps 'know where to jump'): a jump that got a soldier over an obstacle in THIS round
        (src 'bot' = a stuck-jump that carried the bot on, 'human' = the local player's jump across a blocked cell) -> a link in the replay
        links' format, used from now on (a link in the same take-off cell + direction is not doubled) and merged into human_jumps.json at
        round end (save_jumps)"""
        d = math.hypot(x1 - x0, z1 - z0)
        if d < NOTE_MIN_M: return False
        ux, uz = (x1 - x0) / d, (z1 - z0) / d; cell = (int(x0 // JUMP_CELL_M), int(z0 // JUMP_CELL_M))
        key = f"{cell[0]},{cell[1]},{int(((math.degrees(math.atan2(ux, uz)) + 22.5) % 360.0) // 45.0)}"
        self.jnew.append((key, x0, z0, ux, uz, min(d, cm), src)); self.ctx.inc("jump_note_" + src)
        if not any(e[5] == key for e in self.jumps.get(cell, ())): self.jumps.setdefault(cell, []).append((x0, z0, ux, uz, 1, key))
        if len(self.jnew) <= 30: self.ctx.log(f"JUMPNOTE {src} jump ({x0:.1f},{z0:.1f}) -> ({x1:.1f},{z1:.1f}) {d:.1f} m: link {key} (saved at round end)")
        return True
    def save_jumps(self, path, nav=None):
        """merge this round's noted jumps into human_jumps.json: links += sums (player tag 'live:<src>'); cells += the cells under the first
        NOTE_CELLS_M of a jump that are blocked on the walking map (opened at the next start unless the bots learned them blocked).
        -> (links in the file, jumps added) or None"""
        if not self.jnew: return None
        try: J = json.load(open(path))
        except (OSError, ValueError): J = {}
        links = J.setdefault("links", {}); jc = J.setdefault("cells", {})
        J.setdefault("note", "obstacle jumps: links 'take-off 2 m cell x,z,dir8' -> [sum x, sum z, sum dir x, sum dir z, jumps, players]; cells 'x,z' blocked 1 m cells under those jumps -> jumps")
        for key, x0, z0, ux, uz, d, src in self.jnew:
            e = links.setdefault(key, [0.0, 0.0, 0.0, 0.0, 0, []])
            e[0] = round(e[0] + x0, 2); e[1] = round(e[1] + z0, 2); e[2] = round(e[2] + ux, 3); e[3] = round(e[3] + uz, 3); e[4] += 1
            if f"live:{src}" not in e[5]: e[5].append(f"live:{src}")
            if nav is None: continue
            n = int(d / 0.25) + 1
            for c in {(int(math.floor(x0 + ux * d * q / n)), int(math.floor(z0 + uz * d * q / n))) for q in range(n + 1)}:
                k = nav._k(c[0] + 0.5, c[1] + 0.5)
                if k is not None and nav.grid[k]: jc[f"{c[0]},{c[1]}"] = jc.get(f"{c[0]},{c[1]}", 0) + 1
        try:
            tmp = path + ".tmp"; json.dump(J, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, path)
        except OSError as e_: self.ctx.log(f"JUMPNOTE write failed {e_!r}"); return None
        n = len(self.jnew); self.jnew = []; return len(links), n
    def _wedge_soon(self, i, b, rep, now):
        """s8t490 WEDGESOON (rule at WEDGESOON_ON): stuck for the rep-th time here, just out of a seat, on open ground of the walking map -> True"""
        if not WEDGESOON_ON or rep < WEDGE_SOON_N or b.get("seated") == 1 or now - (self.ctx.__dict__.get("seat_left") or {}).get(i, -1e9) > WEDGE_SOON_S: return False
        nv = getattr(self.ctx, "nav", None); k = nv._k(b["x"], b["z"]) if nv is not None else None
        return k is not None and not nv.grid[k] and not nv.swimming(b["x"], b["z"], b.get("y"))
    def _stuck_stand(self, i, b, pl, rep, now):
        """s8t490 STUCKSTAND (rule at STUCKSTAND_ON): a crouching man stuck for the rep-th time here stands up, so that he can jump -> True"""
        t = self.__dict__.setdefault("stand_t", {})
        if not STUCKSTAND_ON or rep < STUCKSTAND_N or b.get("pose") not in (1, 2) or b.get("seated") == 1 or now - t.get(i, -1e9) < STUCKSTAND_S: return False
        t[i] = now; self.ctx.set_pose(i, "stand"); self.ctx.inc("jump_stuck_up")
        if pl.get("pose"): pl["pose"] = "stand"
        return True
    def _wedge_dir(self, i, b):
        """s8t335 (WEDGE_ROT): the bearing of this bot's next wedge jump on its spot - learned links within WEDGE_LINK_M (nearest two) first, then
        the first wedge heading + WEDGE_OFFS, in turn"""
        wk_ = self.__dict__.setdefault("wedge_k", {}); e_ = wk_.get(i)
        if e_ is None or math.hypot(e_[0] - b["x"], e_[1] - b["z"]) > SPOT_R or e_[4] != b.get("sol"): e_ = (b["x"], b["z"], b["hd"], 0, b.get("sol"))
        lk_ = []; cx, cz = int(b["x"] // JUMP_CELL_M), int(b["z"] // JUMP_CELL_M); rr_ = int(WEDGE_LINK_M // JUMP_CELL_M) + 1
        for ox in range(-rr_, rr_ + 1):
            for oz in range(-rr_, rr_ + 1):
                for x0, z0, ux, uz, n, key in self.jumps.get((cx + ox, cz + oz), ()):
                    dl_ = math.hypot(b["x"] - x0, b["z"] - z0)
                    if dl_ <= WEDGE_LINK_M: lk_.append((-n if WEDGE_SORT_N else 0, dl_, math.degrees(math.atan2(ux, uz))))   # s8t336: most jumps first (WEDGE_SORT_N)
        brs_ = [q_[2] for q_ in sorted(lk_)][:2] + [e_[2] + o for o in WEDGE_OFFS]
        k_ = e_[3]; wk_[i] = (e_[0], e_[1], e_[2], k_ + 1, e_[4])
        self.ctx.inc("jump_wedge_link" if k_ % len(brs_) < min(2, len(lk_)) else "jump_wedge_off")
        return brs_[k_ % len(brs_)] % 360.0
    def _jump_spot(self, i, b, now, ddx, ddz):
        ctx = self.ctx; tr = self.jtry.get(i)
        if getattr(ctx, "frozen", False):   # s8t338 (rules at brainlib/freeze.py): the world stands still (pause / quit) - nothing counted, no jump scored or tried
            if tr is not None: self.jtry.pop(i, None); ctx.inc("freeze_jump_drop")
            return
        if tr is not None and now - tr[0] > 1.5:   # result of the last learned jump: carried on JUMPSPOT_OK_M along the link's direction?
            self.jtry.pop(i, None); ok = (b["x"] - tr[1]) * tr[4] + (b["z"] - tr[2]) * tr[5] >= JUMPSPOT_OK_M
            st = self.jstat.setdefault(tr[3], [0, 0]); st[0 if ok else 1] += 1; ctx.inc("jump_spot_ok" if ok else "jump_spot_fail")
            if not ok: _geostep.failed(self, tr[3])   # s8t510 GEOSHUT
            if not ok and st[0] == 0 and st[1] == JUMPSPOT_FAILS:
                ctx.inc("jump_spot_off"); nc_ = 0; nv_ = getattr(ctx, "nav", None)
                if str(tr[3]).startswith("s") and nv_ is not None:   # v59z100: a survey link - its strip cells are closed now (and for good: save_jump_failed / navrules)
                    from . import navrules as _nr
                    for cx_, cz_ in _nr.strip_cells(tr[3]): nc_ += bool(nv_.learn(cx_ + 0.5, cz_ + 0.5))
                ctx.log(f"JUMPSPOT link {tr[3]} off: {JUMPSPOT_FAILS} jumps, none got over" + (f" - {nc_} strip cell(s) closed, the link is dropped for good at the round's end" if str(tr[3]).startswith("s") else " (this run)"))
        if now - self.jlast.get(i, -1e9) < JUMPSPOT_COOL_S or (ctx.speed.get(i) or 0.0) < JUMPSPOT_V: return
        L = math.hypot(ddx, ddz)
        if L < 1e-6: return
        tx, tz = ddx / L, ddz / L; hr = math.radians(b["hd"]); hx, hz = math.sin(hr), math.cos(hr); cmin = math.cos(math.radians(JUMPSPOT_DEG))
        cx, cz = int(b["x"] // JUMP_CELL_M), int(b["z"] // JUMP_CELL_M)
        for ox in (-1, 0, 1):
            for oz in (-1, 0, 1):
                for x0, z0, ux, uz, n, key in self.jumps.get((cx + ox, cz + oz), ()):
                    if math.hypot(b["x"] - x0, b["z"] - z0) > JUMPSPOT_R or ux * tx + uz * tz < cmin or ux * hx + uz * hz < cmin: continue
                    st = self.jstat.get(key)
                    if st is not None and st[0] == 0 and st[1] >= JUMPSPOT_FAILS: continue
                    ctx.send(f"jump {i} 150"); self.jlast[i] = now; self.jtry[i] = (now, b["x"], b["z"], key, ux, uz); ctx.inc("jump_spot")
                    if ctx.rn("jump_spot") <= 60: ctx.log(f"JUMPSPOT bot{i} at ({b['x']:.1f},{b['z']:.1f}) hd {b['hd']:.0f}: learned jump {key} ({n} human jumps) take-off ({x0:.1f},{z0:.1f})")
                    return
    def __init__(self, ctx):
        self.ctx = ctx; self.jumps = {}; self.jtry = {}; self.jlast = {}; self.jstat = {}; self.jnew = []; self.progress, self.turnobs, self.stuckq, self.stuck_rep = {}, {}, {}, set(); self.side_pend = {}; self.scan_pend = {}
        self.obst = set()   # s8t336 (PIT_JUMP): (x, z) 1 m cells under small static objects (obstacles.json, set by bf42brain)
        self.bldnode = None   # s8t336 (PIT_JUMP): b -> True when a building-map node lies at the man's feet (set by bf42brain; None = no building map)
        self.lastdrv = {}               # v21c: botIdx -> (time of last step(), soldier) to detect new drive episodes / respawns
        self.rb, self.rbq = {}, {}      # v21: soldier wrapper (hex str) -> rigid body address; pending resolutions
        ctx.on("peek s", self._peek); ctx.on("ray k", self._ray); ctx.on("botrep", self._botrep)   # v21b: restored (v21 dropped it)
        ctx.on("peek g", self._hitvt)   # v40k: vtable of the object a STUCK ray hit (user 13:49: vehicles?)
        ctx.on("peek u", self._body_ptr); ctx.on("peek v", self._rb_ptr); ctx.on("bodyw", self._bodyw)
    def _wake(self, i, b):
        """v21: keep the driven bot's physics awake (R+0x94 = 100, = game wake 0x53F110). Resolve R once per soldier object."""
        sol = b.get("sol")
        if not sol: return
        r = self.rb.get(sol)
        if r: self.ctx.send(f"bodyw {r:#x} 0x94 0x64"); return
        if sol in self.rbq: return
        self.rbq[sol] = i; s_ = int(sol, 16)
        if s_: self.ctx.send(f"peek u{i} {s_ + 0x3C:#x} 4")
    def _body_ptr(self, data):
        import struct
        p = data.split(); i = int(p[1][1:]); b = self.ctx.bots.get(i)
        if len(p) < 4 or p[3] == "ERR" or not b: self.ctx.inc("wakeNoBody"); self.rbq.pop(b.get("sol") if b else None, None); return
        body = struct.unpack("<I", bytes.fromhex(p[3]))[0]
        if body: self.ctx.send(f"peek v{i} {body + 0x60:#x} 4")
    def _rb_ptr(self, data):
        import struct
        p = data.split(); i = int(p[1][1:]); b = self.ctx.bots.get(i)
        if not b: return
        sol = b.get("sol"); self.rbq.pop(sol, None)
        if len(p) < 4 or p[3] == "ERR": self.ctx.inc("wakeNoBody"); return
        r = struct.unpack("<I", bytes.fromhex(p[3]))[0]
        if r: self.rb[sol] = r; self.ctx.inc("wakeResolved")
    def _bodyw(self, data):
        if "ERR" in data:
            self.ctx.inc("wakeRefused")
            if self.ctx.rn("wakeRefused") <= 5: self.ctx.log(f"WAKE refused by DLL: {data.strip()}")
            bad = data.split()[1] if len(data.split()) > 1 else ""
            for k, v in list(self.rb.items()):
                if f"{v:#X}"[2:].rjust(8, "0") == bad[2:].upper().rjust(8, "0"): self.rb.pop(k)
    def _peek(self, data):
        import struct
        p = data.split(); q = self.stuckq.pop(p[1], None)
        if q and len(p) >= 4 and p[3] != "ERR":
            f = struct.unpack("<30f", bytes.fromhex(p[3])[:120]); i, moved, b = q
            agl = f"{b['y'] - b['terr']:.2f}" if b.get("terr") is not None else "?"
            self.ctx.log(f"STUCK bot{i}: moved {moved:.2f} m in 1.5 s with thr=1 | above ground {agl} m | slots Throttle={f[3]:.2f} LookX={f[4]:.2f} Lie={f[28]:.2f} Crouch={f[29]:.2f} | game pose {b.get('pose')} (0 stand 1 crouch 2 prone)")
            # s8t362 review RELSTRAND (data only - read by naval.py strand_tick, switch relstrand; facts there): asked to walk, yet no input in his slots
            # (logs/bf42brain_20261207_190223_prev.log.gz 18:57:44 'STUCK bot6 ... slots Throttle=0.00 LookX=0.00' = no native plan call writes them)
            dd_ = self.ctx.__dict__.setdefault("inp_dead", {})
            if abs(f[3]) < 1e-3 and abs(f[4]) < 1e-3: dd_[i] = time.time()
            else: dd_.pop(i, None)
    def _ray(self, data):
        p = data.split()
        if bodyrays.TOUCHRAY_ON and p[2] != "0": p[3] = f"{float(p[3]) - bodyrays.BACK_M:.3f}"   # s8t498 TOUCHRAY: counted from his middle
        self.ctx.log(f"STUCKRAY {p[1]}: kind={p[2]} dist={p[3]} hitobj={p[10] if len(p)>10 else '?'}")
        try: ho = int(p[10], 16) if len(p) > 10 else 0
        except ValueError: ho = 0
        if ho: self.ctx.send(f"peek g{p[1]} {ho:#x} 4")
    def _hitvt(self, data):
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": return
        import struct; vt = struct.unpack("<I", bytes.fromhex(p[3])[:4])[0]
        known = {0x8EB128: "soldier body (VERIFIED)"}.get(vt, "unidentified")
        self.ctx.log(f"STUCKRAY {p[1][1:]} hit object vtable {vt:#x} ({known})"); self.ctx.inc(f"stuckvt_{vt:x}")
    def _botrep(self, data):
        bi = int(data.split()[1])
        if bi in self.stuck_rep: self.stuck_rep.discard(bi); self.ctx.log(data.strip())
        kv = dict(x.split("=", 1) for x in data.split() if "=" in x)   # v40t (DLL v81): anim vs the template's in-vehicle anim ids
        if kv.get("ext") == "1" and kv.get("kind") == "2" and kv.get("planCalls") == "0":   # s8t362 review RELSTRAND (data only, read by naval.py strand_tick): brain-driven, no native plan call
            self.ctx.__dict__.setdefault("inp_dead", {})[bi] = time.time()   # since the last botrep -> the DLL wrote none of his inputs ('botrep 6 ext=1 kind=2 planCalls=0', Iwo 18:57:44)
        if "anim" in kv and "vehAnim" in kv:
            seat = self.ctx.__dict__.setdefault("seated", {})
            if kv["anim"] in kv["vehAnim"].split("/"):
                if bi not in seat: self.ctx.inc("seated"); self.ctx.log(f"SEATED bot{bi}: lower-body anim {kv['anim']} is an in-vehicle anim ({kv['vehAnim']}) - brain lets go")
                seat[bi] = seat.get(bi) or [time.time(), time.time()]
            elif bi in seat: seat.pop(bi); self.ctx.__dict__.setdefault("seat_left", {})[bi] = time.time(); self.ctx.log(f"SEATED bot{bi} ended: anim {kv['anim']}")
    def _side_apply(self, i, b, pl, now, sp, res):
        """v48x: probe replies -> (1) learn: forward ray hit a non-soldier object within LEARN_M -> nav.learn at the hit point (+0.3 m inside);
        (2) sidestep: escape point SIDE_STEP_M (or the free distance - 0.4) toward the most open of l60/l90/r60/r90 (ties: the side nearer
        the target bearing), driven by the existing 'unstick' drive for UNSTICK_S."""
        from .core import BODY_VT
        ctx = self.ctx; nv = getattr(ctx, "nav", None)
        f = res.get("f")
        # v59z91 (s8t162: stuck events of bots swimming under the Arnhem bridge / standing on the banks under its ramps closed the DECK cells
        # of the 2D map - 196 cells, the whole width at z 975 and z 1205): a stuck bot that swims, or stands under a deck, teaches the walking
        # map nothing (lrn_ off); nav.learn also refuses a deck cell seen from below (by_ = the bot's height)
        by_ = b.get("y"); lrn_ = LEARN
        if lrn_ and nv is not None and by_ is not None:
            try:
                if (getattr(nv, "water", None) is not None and nv.swimming(b["x"], b["z"], by_)) or nv.under_deck(b["x"], b["z"], by_): lrn_ = False; ctx.inc("learn_skip_level")
                elif bodyrays.upstairs(nv, b): lrn_ = False; ctx.inc("learn_skip_upstairs")   # s8t498 UPFLOOR
            except Exception: pass
        if lrn_ and f is not None and f[0] != 0 and f[1] <= LEARN_M:
            # v59z95 (Market Garden test 4: 56 of 310 learned cells within 6 m of a vehicle spawner; the two Mustangs stood in 17 of them
            # and never passed the take-off check): a wall hit within LEARN_VEH_M of a vehicle is that vehicle - nothing to learn [D]
            try:
                a_ = math.radians(sp["hd"]); hx_, hz_ = sp["x"] + (f[1] + 0.3) * math.sin(a_), sp["z"] + (f[1] + 0.3) * math.cos(a_)
                if bodyrays.veh_near(ctx, hx_, hz_, LEARN_VEH_M): lrn_ = False; ctx.inc("learn_skip_vehicle")   # s8t498 GUNLEARN: a fixed gun only right at itself
            except Exception: pass
        if lrn_ and nv is not None and f is not None and f[0] != 0 and f[1] <= LEARN_M and not (len(f) > 2 and f[2] == BODY_VT):
            a_ = math.radians(sp["hd"]); d_ = max(f[1], 0.3) + 0.3   # s8t498 TOUCHRAY: never the cell he stands in
            new = bankout.learn(nv, sp["x"] + d_ * math.sin(a_), sp["z"] + d_ * math.cos(a_), by_, sp["x"], sp["z"]); ctx.inc("learn_new" if new else "learn_known")   # s8t498 GAPKEEP
            if ctx.rn("learn_new") + ctx.rn("learn_known") <= 40:
                ctx.log(f"LEARN bot{i} wall {f[1]:.2f} m ahead at ({sp['x'] + d_ * math.sin(a_):.1f},{sp['z'] + d_ * math.cos(a_):.1f}) vt {f[2] if len(f) > 2 else '?'} - {'new block' if new else 'already blocked'}")
        elif f is not None and len(f) > 2 and f[2] == BODY_VT: ctx.inc("side_soldier_ahead")
        # v59z78 TERRAIN BANK (USER Tobruk test s8t147, pic 2: six soldiers 'clumped up at main doing nothing'. FACTS [V s8t147 log]: bot40 / 42 / 45 /
        # 47 / 49 / 58 / 32 stuck at (1749.6-1752.4, 623-626.4) on the way north to (1750.5,628.5); stuck rays there, all TERRAIN (kind 2): knee
        # 0.33-0.41 m, chest 1.06-1.24 m, floor+1.6 m 1.30-1.51 m = a bank of ~47-51 deg; the cells are open on the map, a human track runs over
        # them; the same spot: 11 / 3 / 40 / 11 STUCKPOS in s8t141-144. The learn rule above needs the chest ray to hit within LEARN_M 1.0): a stuck
        # bot with terrain at knee height within SLOPE_KNEE_M and terrain at chest height no farther than a SLOPE_MIN slope behind it has a bank
        # in front that it cannot climb -> the cell at the chest hit (and the one before it, if not the bot's own) counts a stuck event [D]
        kf_ = res.get("kf")
        if (lrn_ and nv is not None and f is not None and kf_ is not None and f[0] == 2 and kf_[0] == 2 and f[1] > LEARN_M and kf_[1] <= SLOPE_KNEE_M
                and f[1] - kf_[1] <= 0.9 / SLOPE_MIN):
            a_ = math.radians(sp["hd"]); own_ = (int(math.floor(sp["x"])), int(math.floor(sp["z"]))); nn_ = 0
            for d_ in (f[1] + 0.3, 0.5 * (f[1] + kf_[1]) + 0.3):
                cx_, cz_ = sp["x"] + d_ * math.sin(a_), sp["z"] + d_ * math.cos(a_)
                if (int(math.floor(cx_)), int(math.floor(cz_))) == own_: continue
                nn_ += bool(bankout.learn(nv, cx_, cz_, by_, sp["x"], sp["z"])); ctx.inc("learn_slope")   # s8t498 GAPKEEP
            bo_ = getattr(ctx, "bankout", None)
            if bo_ is not None: bo_.bank(i, sp["x"], sp["z"], sp["hd"], now)   # s8t498 BANKOUT
            if ctx.rn("learn_slope") <= 60:
                ctx.log(f"LEARN bot{i} bank ahead at ({sp['x']:.1f},{sp['z']:.1f}) hd {sp['hd']:.0f}: terrain at knee {kf_[1]:.2f} m, at chest {f[1]:.2f} m "
                        f"({math.degrees(math.atan2(0.9, max(0.05, f[1] - kf_[1]))):.0f} deg) - {nn_} cell(s) newly closed for this run")
        kf, hf = res.get("kf"), res.get("tf")   # v50e: jump over a low obstacle instead of side-stepping; v59z72: hf = the ray at floor + JUMP_TOP_M (was + JUMP_CLEAR_M)
        tr0 = pl.get("side_tried")
        if JUMP_STUCK and ctx.rn("jump_probe_log") < 40:   # v51c (tv1: 15 side probes, 0 jumps) - why no jump: the knee / clear rays
            ctx.inc("jump_probe_log"); ctx.log(f"JUMPPROBE bot{i} at ({sp['x']:.1f},{b['y']:.1f},{sp['z']:.1f}) pose {b.get('pose')} chest {f} knee {kf} clear {res.get('hf')} top {hf}")
        what_, bd_ = bodyrays.judge(res, BODY_VT)   # s8t498 BODYRAYS
        if what_ in ("rail", "low"): kf = (1, bd_, ""); ctx.inc("body_" + what_)
        if (JUMP_SHIPEDGE and JUMP_STUCK and kf is not None and kf[0] != 0 and kf[1] <= JUMP_RAY_M and hf is not None and hf[0] == 0
                and self._ship_edge(i, b, pl, sp["hd"], kf[1], "skip")): kf = None   # s8t348 (rule at JUMP_SHIPEDGE): a ship's rail with nothing beyond - no jump / stand-for-jump
        # v59z70 (sim with the replay world model [V]: 6 of 24 stuck probes in front of a jumpable obstacle - knee ray hit, clear ray free - came from
        # a CROUCHED bot, which was never told to jump; 71 stucks piled up in one 10 m cell of low obstacles): a low pose at a jumpable obstacle
        # -> stand first; the next stuck probe jumps [D, U in a game]
        if (JUMP_STUCK and kf is not None and kf[0] != 0 and kf[1] <= JUMP_RAY_M and not (len(kf) > 2 and kf[2] == BODY_VT) and hf is not None
                and hf[0] == 0 and b.get("pose") in (1, 2) and not (tr0 and math.hypot(tr0[0] - sp["x"], tr0[1] - sp["z"]) <= 0.5 and ("jump" in tr0[2] or "stand" in tr0[2]))):
            if not tr0 or math.hypot(tr0[0] - sp["x"], tr0[1] - sp["z"]) > 0.5: tr0 = pl["side_tried"] = [sp["x"], sp["z"], set()]
            tr0[2].add("stand"); ctx.set_pose(i, "stand"); pl["pose"] = "stand"; ctx.inc("jump_stuck_stand"); return   # once per spot
        if (JUMP_STUCK and kf is not None and kf[0] != 0 and kf[1] <= JUMP_RAY_M and not (len(kf) > 2 and kf[2] == BODY_VT) and hf is not None
                and hf[0] == 0 and b.get("pose") == 0 and not (tr0 and math.hypot(tr0[0] - sp["x"], tr0[1] - sp["z"]) <= 0.5 and "jump" in tr0[2])):
            if not tr0 or math.hypot(tr0[0] - sp["x"], tr0[1] - sp["z"]) > 0.5: tr0 = pl["side_tried"] = [sp["x"], sp["z"], set()]
            gl_ = math.hypot(sp["gx"] - b["x"], sp["gz"] - b["z"]) or 1.0
            hr_ = math.radians(sp["hd"])
            tr0[2].add("jump"); ctx.send(f"ctl {i} -1.00 0.000 {CTL_MS}"); ctx.inc("jump_stuck")   # v59z73: run-up first (step() drives it)
            pl["jump_run"] = (now + JUMP_BACK_S, now + JUMP_BACK_S + JUMP_RUN_S, b["x"], b["z"], math.sin(hr_), math.cos(hr_))
            if ctx.rn("jump_stuck") <= 40: ctx.log(f"JUMPSTUCK bot{i} {pl.get('state')} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}): knee ray hit {kf[1]:.2f} m, clear at floor+{JUMP_TOP_M} m -> jump")
            return
        # v59z70 (review [V code]: nav.learn needs the CHEST ray to hit within LEARN_M - a low obstacle or anything the rays miss never closed a
        # cell that the replay jumps (v59z67) or the strip survey (v59z69) had opened; sim: 71 stucks in one 10 m cell of jump cells). Still stuck
        # here with no jump left to try (none possible, or already tried at this spot) and a 'soft' cell (opened by jumps / the survey, never
        # walked by a player - nav.soft) just ahead -> that cell counts a stuck event: closed for this run, for good from LEARN_MIN events [D]
        soft_ = getattr(nv, "soft", None) if nv is not None else None
        if lrn_ and soft_:
            a_ = math.radians(sp["hd"])
            for d_ in (0.6, 1.2):
                cx_, cz_ = sp["x"] + d_ * math.sin(a_), sp["z"] + d_ * math.cos(a_)
                if (int(math.floor(cx_)), int(math.floor(cz_))) in soft_:
                    new = nv.learn(cx_, cz_, by_); ctx.inc("learn_soft")
                    if ctx.rn("learn_soft") <= 40: ctx.log(f"LEARN bot{i} stuck at ({sp['x']:.1f},{sp['z']:.1f}) hd {sp['hd']:.0f} before the jump / survey cell ({int(math.floor(cx_))},{int(math.floor(cz_))}) - {'closed for this run' if new else 'counted'}")
                    break
        way_ = bodyrays.teach(ctx, nv if lrn_ else None, bankout.learn, i, b, sp, what_, bd_, now)   # s8t498 BODYRAYS
        tb_ = math.degrees(math.atan2(sp["gx"] - sp["x"], sp["gz"] - sp["z"])); best = None
        # v48z (t96m: 9/30 sidesteps left the bot on the same spot, bot0 4x l60 with the chest probe 'free 2.5 m'): free = min(chest, knee) and a
        # side already tried from this spot (within 0.5 m) is skipped
        tr = pl.get("side_tried")
        if not tr or math.hypot(tr[0] - sp["x"], tr[1] - sp["z"]) > 0.5: tr = pl["side_tried"] = [sp["x"], sp["z"], set()]
        for tag, da in (("l60", -60), ("l90", -90), ("r60", 60), ("r90", 90)):
            r, rk = res.get(tag), res.get("k" + tag)
            if r is None or tag in tr[2]: continue
            free = min(SIDE_RAY_M if r[0] == 0 else r[1], SIDE_RAY_M if rk is None or rk[0] == 0 else rk[1])
            if free < 1.0: continue
            off = abs(((sp["hd"] + da) - tb_ + 180) % 360 - 180)
            k = (round(free, 1) + (3.0 if way_ and tag[0] == way_ else 0.0), -off)
            if best is None or k > best[0]: best = (k, tag, da, free)
        if best is None: ctx.inc("side_none"); return
        _, tag, da, free = best; st = min(SIDE_STEP_M, free - 0.4); a_ = math.radians(sp["hd"] + da); tr[2].add(tag)
        pl["unstick"] = (b["x"] + st * math.sin(a_), b["z"] + st * math.cos(a_), now + UNSTICK_S); ctx.inc("side_step"); ctx.inc(f"side_{tag}")
        if ctx.rn("side_step") <= 40: ctx.log(f"SIDESTEP bot{i} {pl.get('state')} {tag} {st:.1f} m (free {free:.1f} m) at ({b['x']:.1f},{b['z']:.1f})")
    def _scan_apply(self, i, b, pl, now, sp, res):
        """s8t50: scan replies -> the most open direction (free = min(chest, knee) up to SCAN_RAY_M), favouring the target bearing; walk there
        SCAN_GO_S with the 'unstick' drive. A static hit on the straight line to the target, shorter than the target, twice -> blocked (re-plan)."""
        from .core import BODY_VT
        ctx = self.ctx; tb = math.degrees(math.atan2(sp["gx"] - sp["x"], sp["gz"] - sp["z"])); best = None; L = SCAN_RAY_M; nfree = 0
        nans = sum(1 for k_, v_ in res.items() if v_ is not None)
        if nans < SCAN_N:   # s8t53 audit (FACT s8t53: 3 'no direction' scans in one tick = replies not back in time - rays queue behind the 64-per-tick cap): not a scan, try again
            pl["scans"] = max(0, pl.get("scans", 1) - 1); ctx.inc("scan_unanswered"); return
        for k in range(SCAN_N):
            rc, rk = res.get(f"c{k}"), res.get(f"k{k}")
            if rc is None and rk is None: continue
            free = min(L if rc is None or rc[0] == 0 else rc[1], L if rk is None or rk[0] == 0 else rk[1])
            if free < SCAN_MIN_FREE: continue
            nfree += 1; a = sp["hd"] + k * 360.0 / SCAN_N; off = abs((a - tb + 180.0) % 360.0 - 180.0)
            sc = free + SCAN_TGT_W * math.cos(math.radians(off))
            if best is None or sc > best[0]: best = (sc, a, free, off)
        rt = res.get("t"); wall = bool(rt is not None and rt[0] != 0 and rt[1] < sp["dist"] - 0.3 and not (len(rt) > 2 and rt[2] == BODY_VT))
        if wall:
            pl["walls"] = pl.get("walls", 0) + 1; ctx.inc("scan_wall")
            if pl["walls"] >= 2: pl["blocked"] = True
        n_ = ctx.stats.get("scan_step", 0) + ctx.stats.get("scan_none", 0)
        if best is None:
            ctx.inc("scan_none")
            if n_ < 60: ctx.log(f"SCAN bot{i} {pl.get('state')} at ({sp['x']:.1f},{sp['z']:.1f}): no direction with {SCAN_MIN_FREE} m free{' | wall toward the target' if wall else ''}")
            return
        _, a, free, off = best; st = min(SCAN_STEP_M, free - 0.5); ar = math.radians(a)
        pl["unstick"] = (b["x"] + st * math.sin(ar), b["z"] + st * math.cos(ar), now + SCAN_GO_S); ctx.inc("scan_step")
        if n_ < 60: ctx.log(f"SCAN bot{i} {pl.get('state')} at ({sp['x']:.1f},{sp['z']:.1f}) -> {st:.1f} m at heading {a % 360:.0f} ({off:.0f} deg off the target, {free:.1f} m free, {nfree}/{SCAN_N} open){' | wall toward the target x' + str(pl.get('walls')) if wall else ''}{' -> blocked' if pl.get('blocked') else ''}")
    def _ship_edge(self, i, b, pl, hd, obs, what):
        """s8t348 (rule at JUMP_SHIPEDGE): True (logged, counted jump_shipedge_<what>) when a jump of soldier b along world heading hd would leave a
        ship's deck (naval.deck_edge_ahead; obs = the knee ray's hit distance or None)"""
        nv_ = getattr(self.ctx, "naval", None)
        if not JUMP_SHIPEDGE or nv_ is None: return False
        try: e_ = nv_.deck_edge_ahead(b, hd, obs)
        except Exception: e_ = False; self.ctx.inc("jump_shipedge_exc")
        if e_:
            self.ctx.inc("jump_shipedge_" + what)
            if self.ctx.rn("jump_shipedge_" + what) <= 20: self.ctx.log(f"JUMPSTUCK bot{i} {pl.get('state')} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) hd {hd:.0f}: a ship's deck edge ahead (no deck beyond at this floor) - no {what} jump")
        return e_
    def _orbit_trace(self, i, pl, h):
        """s8t490: the lap as he ran it, for the log"""
        try:
            q = [h[0]]; same = lambda a, b: a is not None and b is not None and math.hypot(a[0] - b[0], a[1] - b[1]) < 0.3
            for p in h[1:]:
                if p[0] - q[-1][0] >= 0.3 or not same(p[4], q[-1][4]): q.append(p)   # + each change of his point
            a_ = (self.ctx.__dict__.get("aim_until") or {}).get(i, 0.0) - time.time(); d_ = pl.get("orb_det"); tg = pl.get("target")
            return (f" | point ({tg[0]:.1f},{tg[1]:.1f}) of {len(pl.get('wp2d_pts') or [])}, detour {'(%.1f,%.1f)' % d_ if d_ else '-'}, follower {'off' if pl.get('no_wp2d') or pl.get('stucks') else 'on'}, aim {'on' if a_ > 0 else '-'} | "
                    + " ".join(f"({p[1]:.1f},{p[2]:.1f},{p[3]:.0f})" + ("" if k and same(p[4], q[k - 1][4]) or p[4] is None else f">({p[4][0]:.1f},{p[4][1]:.1f})") for k, p in enumerate(q[:16])))
        except Exception: self.ctx.inc("move_orbit_trace_exc"); return ""
    def _orbit_again(self, pl, now):
        """s8t490 ORBITAIM (2): the second stop at the same point - the vector drive takes him there"""
        t_ = pl.get("target"); l_ = pl.get("orb_l"); pl["orb_l"] = (now, t_)
        if ORBITAIM_ON and t_ is not None and l_ is not None and l_[1] is not None and now - l_[0] < ORBIT_AGAIN_S and math.hypot(t_[0] - l_[1][0], t_[1] - l_[1][1]) < 1.0:
            pl["orb_mv"] = now + ORBIT_MV_S; pl.pop("orb", None); self.ctx.inc("move_orbit_mv")
    def _orbit(self, i, pl, dist, err, now, b=None):
        """s8t476 ORBITSTOP: True while the man stands to turn toward a point he was circling (rule at ORBIT_ON; s8t477 ORBITSPIN)"""
        ob = pl.get("orb")
        if ob is not None:
            if now < ob and abs(err) > orbit_go(dist): return True
            pl.pop("orb", None); pl.pop("orb_h", None)
        if ORBITSPIN_ON and b is not None and b.get("hd") is not None:
            h_ = pl.setdefault("orb_h", []); h_.append((now, b["x"], b["z"], b["hd"], pl.get("target"), h_[-1][5] + ((b["hd"] - h_[-1][3] + 180.0) % 360.0) - 180.0 if h_ else 0.0))   # s8t506: [5] = turned so far (was summed anew each step)
            while h_ and now - h_[0][0] > ORBIT_WIN_S: h_.pop(0)
            if len(h_) >= 6 and now - h_[0][0] >= 0.6 * ORBIT_WIN_S:
                tn_ = h_[-1][5] - h_[0][5]
                if abs(tn_) >= ORBIT_SPIN_DEG:
                    cx_ = sum(q[1] for q in h_) / len(h_); cz_ = sum(q[2] for q in h_) / len(h_)
                    if max(math.hypot(q[1] - cx_, q[2] - cz_) for q in h_) <= ORBIT_SPIN_R_M:
                        pl["orb"] = now + ORBIT_STOP_S; pl.pop("orb_h", None); pl.pop("orb_n0", None); self.ctx.inc("move_orbit_spin"); self._orbit_again(pl, now)
                        if self.ctx.stats.get("move_orbit_spin", 0) <= 40: self.ctx.log(f"ORBITSTOP bot{i} {pl.get('state')}: turned {tn_:+.0f} deg in {now - h_[0][0]:.1f} s within {ORBIT_SPIN_R_M:.1f} m, its point {dist:.1f} m off (err {err:+.0f} deg) - stands and turns to it" + self._orbit_trace(i, pl, h_))
                        return True
        if dist > ORBIT_NEAR_M or abs(err) < ORBIT_ERR_DEG: pl.pop("orb_n0", None); return False
        n0 = pl.get("orb_n0")
        if n0 is None or dist < n0[1] - 0.3: pl["orb_n0"] = (now, dist); return False
        if now - n0[0] < ORBIT_S: return False
        pl["orb"] = now + ORBIT_STOP_S; pl.pop("orb_n0", None); self.ctx.inc("move_orbit_stop"); self._orbit_again(pl, now)
        if self.ctx.stats.get("move_orbit_stop", 0) <= 40: self.ctx.log(f"ORBITSTOP bot{i} {pl.get('state')}: {dist:.1f} m from its point, err {err:+.0f} deg, no closer in {ORBIT_S:.0f} s - stands and turns to it" + (self._orbit_trace(i, pl, pl["orb_h"]) if pl.get("orb_h") else ""))
        return True
    def _swap_note(self, i, b, pl, now):
        """s8t490 TGTSWAP (rule above): called with a new point"""
        f = sys._getframe(2); q = self.__dict__.setdefault("swaps", {}).setdefault(i, []); nm = []   # (t, point, the caller of step() < its caller)
        while f is not None and len(nm) < 2:
            if f.f_code.co_name != "w_": nm.append(f"{f.f_code.co_name}:{f.f_lineno}")   # not the brain's timing wrapper (_slowcall_wrap)
            f = f.f_back
        q.append((now, pl["target"], "<".join(nm) + (f"[{pl.get('br')}]" if pl.get("br") else "")))
        while q and now - q[0][0] > SWAP_S: q.pop(0)
        far = lambda a, c: math.hypot(a[0] - c[0], a[1] - c[1]) > SWAP_M
        if len(q) < SWAP_N + 2 or sum(far(x[1], y[1]) and not far(x[1], z[1]) for x, y, z in zip(q, q[1:], q[2:])) < SWAP_N: return
        self.ctx.inc("move_tgtswap"); a, c = q[-2], q[-1]; q.clear()
        if self.ctx.rn("move_tgtswap") <= 60: self.ctx.log(f"TGTSWAP bot{i} {pl.get('state')} at ({b['x']:.1f},{b['z']:.1f}): point flips between ({a[1][0]:.1f},{a[1][1]:.1f}) by {a[2]} and ({c[1][0]:.1f},{c[1][1]:.1f}) by {c[2]}")
    def step(self, i, b, pl, now):
        """Drive toward pl['target']. Returns True on arrival."""
        if self.__dict__.get("latch"): _climb.walk_step(self, i, b, pl, now)   # s8t510 LADWALK
        if pl.get("lad_go") is not None and _climb.drive(self.ctx, i, pl.pop("lad_go"), now): return False   # s8t510 LADDERLINK (rules in brainlib/climb.py)
        if self.rescue is not None and pl.get("state") != "BLKEXIT" and self.rescue(i, b, pl, now): return False   # v59z224: stuck beside / inside a building - out on the building map (bf42brain bld_rescue)
        # after the rescue: it drives the man from inside this call with its own point (42 of 44 lines of a server round were that)
        if TGTSWAP_ON and self.__dict__.setdefault("swap_l", {}).get(i) != pl["target"]:
            self.swap_l[i] = pl["target"]
            try: self._swap_note(i, b, pl, now)
            except Exception: self.ctx.inc("move_tgtswap_exc")
        ctx = self.ctx; gx, gz = pl["target"]; ddx, ddz = gx - b["x"], gz - b["z"]
        dist = math.hypot(ddx, ddz)
        if ctx.__dict__.get("xs") and b.get("veh") in (None, "0x00000000", "0") and hasattr(ctx, "foot_slots"): ctx.foot_slots(i)   # s8t490 STALESTEER (rule in core.py)
        sa_ = getattr(ctx, "stuckaudit", None)   # s8t337 review: the stuck ledger's presence = the time the Mover drives a man at his 2 m spot (every walk kind, as its stucks)
        if sa_ is not None: sa_.seen(i, b, now)
        wg_ = self.__dict__.get("wedge_go", {}).get(i)
        if wg_ is not None:   # s8t335 (WEDGE_ROT): turn to the chosen bearing, then the run-up jump along it
            e_ = (wg_[0] - b["hd"] + 180.0) % 360.0 - 180.0
            # s8t335 review: only a turn still inside its time window, at its spot, by the same soldier leads to the jump (a plan that stopped calling
            # step() left the entry behind - the next step() anywhere would have jumped along its heading)
            fresh_ = wg_[2] == b.get("sol") and now < wg_[1] + 0.5 and (len(wg_) < 5 or math.hypot(b["x"] - wg_[3], b["z"] - wg_[4]) < SPOT_R)
            if fresh_ and abs(e_) > WEDGE_TURN_TOL and now < wg_[1]:
                ctx.send(f"ctl {i} 0.00 {max(-1.0, min(1.0, e_ / 30.0)):.3f} {CTL_MS}"); self._wake(i, b); ctx.inc("jump_wedge_turn_ticks"); return False
            self.wedge_go.pop(i, None)
            if not fresh_: ctx.inc("jump_wedge_stale")
            else:
                hr_ = math.radians(b["hd"]); ctx.inc("jump_wedge_rot")
                pl["jump_run"] = (now + JUMP_BACK_S, now + JUMP_BACK_S + JUMP_RUN_S, b["x"], b["z"], math.sin(hr_), math.cos(hr_), "wedge")   # s8t335 review: marked - learns no link
        jr_ = pl.get("jump_run")
        if jr_ and now > jr_[1] + JUMP_STALE_S:   # review s8t336: a run-up left behind while another driver had the man (the building rescue) - dropped, no late jump
            pl.pop("jump_run", None); ctx.inc("jump_run_stale"); jr_ = None
        if jr_:   # v59z73 run-up: back off, run at the obstacle, jump at speed, then the push below
            if now < jr_[0]: ctx.send(f"ctl {i} -1.00 0.000 {CTL_MS}"); self._wake(i, b); ctx.inc("jump_back_ticks"); return False
            if now < jr_[1]: ctx.send(f"ctl {i} 1.00 0.000 {CTL_MS}"); self._wake(i, b); return False
            pl.pop("jump_run", None); ctx.send(f"ctl {i} 1.00 0.000 {CTL_MS}"); ctx.send(f"jump {i} 150")
            pl["jump_y"] = b.get("y")   # s8t336 (JUMP_FALL): the take-off height
            pl["jump_push"] = now + JUMP_PUSH_S; pl["jump_try"] = (now, jr_[2], jr_[3], jr_[4], jr_[5]) + ((jr_[6],) if len(jr_) > 6 else ()); return False
        jp_ = pl.get("jump_push")
        if jp_:   # v59z72: a stuck-jump is under way - full throttle straight ahead, nothing else (no turn, no stuck / side-step logic)
            if now < jp_: ctx.send(f"ctl {i} 1.00 0.000 {CTL_MS}"); self._wake(i, b); ctx.inc("jump_push_ticks"); return False
            pl.pop("jump_push", None)
        sp = self.side_pend.get(i)
        if sp and (ctx.ray_ready(sp["gm"]) or now - sp["t"] > SIDE_WAIT_S):
            self.side_pend.pop(i, None); self._side_apply(i, b, pl, now, sp, bodyrays.front(ctx.ray_take(sp["gm"]), _body_vt()))   # s8t498 TOUCHRAY
        sc_ = self.scan_pend.get(i)
        if sc_ and (ctx.ray_ready(sc_["gm"]) or now - sc_["t"] > SCAN_WAIT_S):
            self.scan_pend.pop(i, None); self._scan_apply(i, b, pl, now, sc_, bodyrays.front(ctx.ray_take(sc_["gm"]), _body_vt()))   # s8t498 TOUCHRAY
        us = pl.get("unstick")
        if us:   # v41u: escaping from geometry - drive to the escape point with the (verified) 'mv' vector, keep facing as is
            if now < us[2] and math.hypot(us[0] - b["x"], us[1] - b["z"]) > 0.4:
                ctx.send(f"ctl {i} 0.00 0.000 {CTL_MS}"); ctx.send(f"mv {i} {us[0]:.2f} {us[1]:.2f} 1 {CTL_MS}"); self._wake(i, b)
                ctx.inc("unstick_ticks"); self.progress[i] = (now, b["x"], b["z"]); return False
            pl.pop("unstick", None); ctx.send(f"mv {i} 0 0 0 0"); ctx.inc("unstick_done")
        xr_ = None; lxr_ = getattr(ctx, "lcexit_route", None)   # s8t361 LCEXITMEM ROUTE (rules at ferry.LCEXITMEM_ON): a man just off a landing craft walks round its hull
        if lxr_ is not None and not pl.get("mvnav") and not pl.get("wpnav") and pl.get("state") not in ("BOARD", "LCEXIT") and b.get("veh") in (None, "0x00000000", "0"):
            p0_ = pl.get("wp2d_pts") or []
            try: xr_ = lxr_(i, b, p0_ if p0_ and math.hypot(p0_[0][0] - gx, p0_[0][1] - gz) <= 0.05 else [(gx, gz)], now)
            except Exception: xr_ = None; ctx.inc("ferry_exit_xroute_exc")
            if xr_: gx, gz = xr_[0]; ddx, ddz = gx - b["x"], gz - b["z"]   # steer to the first corner; arrival (dist) stays on the real target
            mt_ = (ctx.__dict__.get("lcx_tgt") or {}).get(i) if xr_ else None   # s8t369 review BEACHLEFT ROUTE (rules at ferry.BEACHLEFT_ON): a target on a beached
            if mt_ is not None and mt_[2] == now and math.hypot(mt_[0] - b["x"], mt_[1] - b["z"]) < pl.get("arrive_m", ARRIVE_M):   # hull was moved beside it - reached there
                if ctx.__dict__.get("mv_drive", {}).pop(i, None) is not None: ctx.send(f"mv {i} 0 0 0 0")
                ctx.inc("ferry_beachleft_tgt_arrived"); return True
        det = None; hz = getattr(ctx, "hazards", None)   # v54 (USER: avoid barbed wire / vehicles): a detour point for this tick (brainlib/hazards.py)
        if hz is not None and not pl.get("mvnav") and b.get("veh") in (None, "0x00000000", "0"):
            hx_, hz_ = hz.guard(i, b["x"], b["z"], gx, gz, now, b.get("y"), pl)
            if getattr(getattr(hz, "hgoal", None), "stand", None) == i:   # s8t490 HULLGOAL: his place lies under a parked vehicle, he is beside it
                if ctx.__dict__.get("mv_drive", {}).pop(i, None) is not None: ctx.send(f"mv {i} 0 0 0 0")
                ctx.send(f"ctl {i} 0.00 0.000 {CTL_MS}"); return True
            if abs(hx_ - gx) > 1e-3 or abs(hz_ - gz) > 1e-3: det = (hx_, hz_)
        if pl.get("wpnav") and pl.get("wp_pts"):
            # v47t: DLL v90 per-frame waypoint follower (faces + throttles every frame, turns at points, slows before the last / sharp
            # ones); the brain only resends the remaining points each tick. ctl keeps the bot in ext mode (its throttle is overridden).
            pts = " ".join(f"{x:.2f} {z:.2f}" for x, z in ([det] if det else pl["wp_pts"][:6]))
            ctx.send(f"ctl {i} 1.00 0.000 {CTL_MS}"); ctx.send(f"wp {i} {WP_MS} {WP_R} {pts}")
            ctx.__dict__.setdefault("wp_on", {})[i] = now; ctx.inc("wpnav_ticks"); pl["mv_thr"], pl["mv_err"] = 1.0, 0.0
            # v47v: no Run press here - the soldier movement code never reads Run (exe 0x500190, REFERENCE 3.2); it only cost ctlx slots
            self._wake(i, b); self.progress[i] = (now, b["x"], b["z"]); return False
        a_ = pl.get("arr2")   # s8t490 ARRHOLD: [x, z, t of the last arrival, left the radius since, holds]
        if a_ is not None and (math.hypot(a_[0] - pl["target"][0], a_[1] - pl["target"][1]) > ARR_SAME_M or now - a_[2] > ARR_AGAIN_S): pl.pop("arr2", None); a_ = None
        if a_ is not None and dist >= pl.get("arrive_m", ARRIVE_M): a_[3] = True
        if dist < pl.get("arrive_m", ARRIVE_M):   # v47j: nav3d follows 0.5 m stair points with a smaller radius
            if ctx.__dict__.get("mv_drive", {}).pop(i, None) is not None: ctx.send(f"mv {i} 0 0 0 0")   # v41t: stop the vector drive
            if a_ is None: pl["arr2"] = [pl["target"][0], pl["target"][1], now, False, False]
            else:
                a_[2] = now
                if a_[3] and ARRHOLD_ON and pl.get("state") != "BOARD":   # (a man on his way to a door / a kit has to touch it)
                    ctx.send(f"ctl {i} 0.00 0.000 {CTL_MS}"); ctx.inc("move_arrhold_ticks")
                    if not a_[4]:
                        a_[4] = True; ctx.inc("move_arrhold")
                        if ctx.stats.get("move_arrhold", 0) <= 40: ctx.log(f"ARRHOLD bot{i} {pl.get('state')} [{pl.get('br')}]: back at the same point ({a_[0]:.1f},{a_[1]:.1f}) - stands until it changes")
            return True
        if det:   # steer to the detour; arrival above stays on the real target
            gx, gz = det; ddx, ddz = gx - b["x"], gz - b["z"]   # (dist = the real target's, for the progress / closing windows)
        pl["orb_det"] = det   # s8t490: for ORBITSTOP's log line
        if JUMP_SPOT and self.jumps and b.get("pose") == 0 and not pl.get("mvnav") and b.get("veh") in (None, "0x00000000", "0"): self._jump_spot(i, b, now, ddx, ddz)   # v59z67
        err = wrap(math.degrees(math.atan2(ddx, ddz)) - b["hd"])
        # v22b diagnostics for FMOVE failures (3/5 timed out at 20:58): per plan min distance, ticks, ticks with throttle, sum |err|
        pl["dmin"] = min(pl.get("dmin", 1e9), dist); pl["n"] = pl.get("n", 0) + 1; pl["aerr"] = pl.get("aerr", 0.0) + abs(err)
        pl.setdefault("d0", dist); pl["dlast"] = dist
        w = pl.get("pw")                              # v22b: 1 s progress window -> pl["closing"] = approached >= 0.3 m in the last window
        if not w: pl["pw"] = (now, dist)
        elif now - w[0] >= 1.0: pl["closing"] = w[1] - dist >= 0.3; pl["pw"] = (now, dist)
        last = self.lastdrv.get(i)
        if not last or now - last[0] > GAP_S or last[1] != b.get("sol"):   # v21c: new drive episode (or respawn)
            self.progress.pop(i, None); self.turnobs.pop(i, None)
            if last and last[1] != b.get("sol"): self.rb.pop(last[1], None); ctx.speed.pop(i, None)
        self.lastdrv[i] = (now, b.get("sol"))
        prev = self.turnobs.get(i)
        if prev and abs(prev[0]) > 0.5:
            dh = wrap(b["hd"] - prev[1])
            if 2.0 < abs(dh) < 30.0:   # >30 deg per tick = respawn/teleport
                mism = prev[2] + 1 if (dh > 0) != (prev[0] > 0) else 0
                if mism >= 3: mism = 0; ctx.log(f"bot{i}: turned against command 3x (moved {dh:+.1f} deg)")
                self.turnobs[i] = (prev[0], prev[1], mism)
        look = max(-1.0, min(1.0, err / 30.0))
        if dist > 3.0 and not pl.get("mvnav") and not pl.get("wpnav"): ctx.inc("mverr_n"); ctx.inc("mverr_sum", int(abs(err)))   # v49h: 2D heading error while walking
        os_ = ORBIT_ON and not pl.get("mvnav") and not pl.get("wpnav") and self._orbit(i, pl, dist, err, now, b); om_ = pl.get("orb_mv")
        if om_ is not None and (now >= om_ or dist > 2.0 * ORBIT_NEAR_M): pl.pop("orb_mv", None); om_ = None; ctx.send(f"mv {i} 0 0 0 0")
        if om_ is not None:   # s8t490 ORBITAIM (2): straight at the point, whatever way he faces
            l_ = max(0.1, math.hypot(ddx, ddz)); thr = 1.0; ctx.send(f"ctl {i} 0.00 {look:.3f} {CTL_MS}"); ctx.send(f"mv {i} {gx + MV_EXT * ddx / l_:.2f} {gz + MV_EXT * ddz / l_:.2f} 1 {MV_MS}")
            ctx.__dict__.setdefault("mv_drive", {})[i] = now; ctx.inc("move_orbit_mv_ticks")
        elif os_:   # s8t476 ORBITSTOP: stand, face the point, then on
            thr = 0.0; ctx.send(f"ctl {i} 0.00 {look:.3f} {CTL_MS}"); ctx.inc("move_orbit_ticks")
        elif pl.get("mvnav"):
            # v47s (t1 trace: the brain tick is 0.2-0.4 s, bots covered 1.7-2.1 m per tick on 0.5 m stair nodes and overshot off edges):
            # the DLL 'mv' drive steers EVERY FRAME and stops within 0.7 m of its point -> aim 0.7 m beyond the node (along bot->node),
            # so the per-frame stop lands on the node; ctl only turns the body toward it
            ux, uz = ddx / dist, ddz / dist; thr = 1.0
            ctx.send(f"ctl {i} 0.00 {look:.3f} {CTL_MS}"); ctx.send(f"mv {i} {gx + MV_EXT * ux:.2f} {gz + MV_EXT * uz:.2f} 1 {MV_MS}")
            ctx.__dict__.setdefault("mv_drive", {})[i] = now; ctx.inc("mvnav_ticks")
        elif WP2D and not pl.get("no_wp2d") and abs(err) <= WP2D_MAX_ERR and not pl.get("stucks"):   # v49l: once stuck, ctl for the rest of this plan (t97b: wp2d in 32/44 STUCKPOS)
            # v49j (t96z: 51 STUCKPOS all under wp2d; stuck bots kept heading errors of 89-158 deg for 3 s with speed 0 - the follower did not
            # turn them; its look output is read only while no aim is active, UNVERIFIED which input won): the follower drives only when the bot
            # roughly faces the target and was not stuck in the last WP2D_STUCK_S; otherwise the per-tick ctl turn below (as before v49f)
            # v49f (USER 2026-10-31: move the 2D movement onto the per-frame wp follower - faster turns everywhere, quicker reactions; the
            # ctl steering below turns per brain tick at <= ~85 deg/s, the DLL follower per frame with wpk gain, ~680 deg/s cap): the target (and the
            # caller's next path points in pl['wp2d_pts'] when they start at it) go to the follower; ctl 1 keeps the bot in ext mode. Stuck
            # detection below still runs (thr = 1). bf42brain stops the follower in any tick that did not refresh it.
            if abs(err) > WP2D_TURNCHK_ERR:   # v59z37: big turn on the follower - check that it turns
                bt = pl.get("wp2d_big"); ctx.inc("wp2d_bigerr_ticks")
                if bt is None: pl["wp2d_big"] = (now, abs(err))
                elif now - bt[0] >= WP2D_TURNCHK_S:
                    aim_on = ctx.__dict__.get("aim_until", {}).get(i, 0.0) > time.time()   # DLL v103zs: aim on -> the follower walks omni, the aim owns the heading
                    if abs(err) > bt[1] - WP2D_TURNCHK_DEG and not pl.get("closing") and not aim_on:
                        pl["no_wp2d"] = True; ctx.inc("wp2d_noturn")
                        ctx.log(f"WP2DNOTURN bot{i}: |err| {bt[1]:.0f} -> {abs(err):.0f} deg in {now - bt[0]:.1f} s under the follower -> ctl turn for this plan")
                    pl["wp2d_big"] = (now, abs(err))
            else: pl.pop("wp2d_big", None)
            pts = xr_ or pl.get("wp2d_pts") or []   # s8t361 LCEXITMEM: the follower gets the corners round the hull (xr_ None = as before)
            if not pts or math.hypot(pts[0][0] - gx, pts[0][1] - gz) > 0.05: pts = [(gx, gz)]
            thr = 1.0; ctx.send(f"ctl {i} 1.00 0.000 {CTL_MS}"); ctx.send(f"wp {i} {WP_MS} {WP2D_R} " + " ".join(f"{x:.2f} {z:.2f}" for x, z in pts[:6]))
            ctx.__dict__.setdefault("wp_on", {})[i] = now; ctx.inc("wp2d_ticks"); pl["wp2d_n"] = len(pts[:6]); pl["wp2d_t"] = now
        elif MV_DRIVE:
            # v41t (q1 bot23 FMOVE 'ticks 17 thr 3, mean |err| 74 deg': turn-first withheld throttle for seconds; movetest c12: strafe
            # slot 0 moves sideways with the heading unchanged): drive toward the point NOW with the DLL 'mv' throttle+strafe vector
            # (body frame, per frame) and keep turning to face the travel direction with look.
            thr = 1.0; ctx.send(f"ctl {i} 0.00 {look:.3f} {CTL_MS}"); ctx.send(f"mv {i} {gx:.2f} {gz:.2f} 1 {CTL_MS}")
            ctx.__dict__.setdefault("mv_drive", {})[i] = now; ctx.inc("mv_drive_ticks")
        else:
            if THR_COS:   # v42a (FMOVE timeouts: mean |err| ~80 deg, throttle on only 2-9 of 17-33 ticks): forward throttle = cos(err) under
                # 90 deg - the bot walks forward while it turns (forward-only: proven in the brain; the 'mv' vector drive is parked)
                thr = max(0.0, math.cos(math.radians(err))) if abs(err) < 90 else 0.0
                thr = 0.0 if thr < 0.2 else thr
            else:
                thr = 1.0 if abs(err) < 45 else 0.0
            ctx.send(f"ctl {i} {thr:.2f} {look:.3f} {CTL_MS}"); ctx.inc("ctl_turn_ticks")   # v59z37: per-tick ctl steering ticks (slow turn path)
            if abs(err) > WP2D_TURNCHK_ERR: ctx.inc("ctl_bigerr_ticks")
        pl["mv_thr"], pl["mv_err"] = thr, err   # v47q: nav3d fall trace reads the last throttle / heading error
        self.turnobs[i] = (look, b["hd"], self.turnobs.get(i, (0, 0, 0))[2])
        pl["nthr"] = pl.get("nthr", 0) + (thr > 0)
        if bool(pl.get("walk")) != pl.get("walkset", False) and thr > 0:   # v47r (t1 trace: 1.7-2.1 m per 0.4 s tick on 0.5 m stair nodes -> overshoot falls)
            pl["walkset"] = bool(pl.get("walk")); pl["runset"] = True   # nav3d asks for Walk (12) instead of Run (13) inside buildings
            ctx.send(f"ctlx {i} 12 {1 if pl['walkset'] else 0}"); ctx.send(f"ctlx {i} 13 {0 if pl['walkset'] else 1}"); ctx.inc("walk_set" if pl["walkset"] else "walk_unset")
        if thr > 0 and RUN_TEST and not pl.get("runset"):
            # v36z7 TEST: r38 FMOVE moved 0.4-0.9 m/s with throttle on 90% of ticks and heading err 3-25 deg (native runners 3-8 m/s,
            # ctltest ~5 m/s). Input slots 12 = Walk, 13 = Run (exe enum, VERIFIED names; effect UNVERIFIED) -> Walk 0, Run 1 while moving.
            pl["runset"] = True; ctx.send(f"ctlx {i} 12 0"); ctx.send(f"ctlx {i} 13 1"); ctx.inc("run_set")
        if thr > 0: self._wake(i, b)   # v21: asleep physics ignores throttle
        pr = self.progress.setdefault(i, (now, b["x"], b["z"]))
        if getattr(ctx, "frozen", False):   # s8t338 (rules at brainlib/freeze.py): the world stands still (pause / quit) - nothing counted: the stuck window starts again here
            self.progress[i] = (now, b["x"], b["z"])
            if pl.pop("jump_try", None) is not None: pl.pop("jump_y", None); ctx.inc("freeze_jump_drop")
            ctx.inc("freeze_mover_ticks"); return False
        if thr > 0 and now - pr[0] > 1.5:
            moved = math.hypot(b["x"] - pr[1], b["z"] - pr[2])
            jt = pl.get("jump_try")
            if jt and now - jt[0] > JUMP_TRY_MAX_S:   # review s8t336: judged this late, the progress would be another driver's walk (the building rescue) - not scored
                pl.pop("jump_try", None); pl.pop("jump_y", None); ctx.inc("jump_try_stale"); jt = None
            if jt and now - jt[0] > 1.0:   # v50e: did the stuck jump get the bot going?
                pl.pop("jump_try", None); ok_j = ((b["x"] - jt[1]) * jt[3] + (b["z"] - jt[2]) * jt[4] >= 1.0) if len(jt) > 4 else math.hypot(b["x"] - jt[1], b["z"] - jt[2]) >= 1.0   # v59z73: beyond the stuck spot, along the heading
                rot_j = len(jt) > 5   # s8t335 review: a rotated wedge jump (away / sideways from the goal) is counted apart and learns no link
                ctx.inc(("jump_wedge_rot_" if rot_j else "jump_stuck_") + ("ok" if ok_j else "fail"))
                jy_ = pl.pop("jump_y", None); fall_ = None   # s8t336 (JUMP_FALL): a fall or a jump into the water is no obstacle jump
                if JUMP_FALL and ok_j and not rot_j and len(jt) > 4:
                    nvj_ = getattr(ctx, "nav", None)
                    if jy_ is not None and b.get("y") is not None and b["y"] < jy_ - JUMP_FALL_M: fall_ = "fall"
                    elif nvj_ is not None and self._deck_cross(nvj_, jt[1] - NOTE_TAKEOFF_M * jt[3], jt[2] - NOTE_TAKEOFF_M * jt[4], b["x"], b["z"]): fall_ = "deck"   # read ~1.2 s after the take-off a man falling off a 12 m deck is only ~1 m lower
                    elif nvj_ is not None and getattr(nvj_, "water", None) is not None and b.get("y") is not None:
                        try: fall_ = "swim" if nvj_.swimming(b["x"], b["z"], b["y"]) else None
                        except Exception: fall_ = None
                    if fall_:
                        ctx.inc("jump_note_skip_" + fall_)
                        if ctx.rn("jump_note_skip_" + fall_) <= 20: ctx.log(f"JUMPNOTE bot{i} jump not learned: it ended {'%.1f m lower' % (jy_ - b['y']) if fall_ == 'fall' else 'off a bridge deck / at its rim' if fall_ == 'deck' else 'in the water'} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f})")
                # v59z69: carried on TOWARD its goal -> a jump link for every bot from now on (and the next rounds)
                if ok_j and len(jt) > 4 and not rot_j and not fall_: self.note_jump(jt[1] - NOTE_TAKEOFF_M * jt[3], jt[2] - NOTE_TAKEOFF_M * jt[4], b["x"], b["z"], "bot", NOTE_BOT_CELLS_M + NOTE_TAKEOFF_M)   # v59z73: the link's take-off = the run-up point
                if ctx.rn("jump_stuck_ok") + ctx.rn("jump_stuck_fail") <= 40: ctx.log(f"JUMPSTUCK bot{i} {'GOT OVER' if ok_j else 'still stuck'} ({math.hypot(b['x'] - jt[1], b['z'] - jt[2]):.1f} m since the jump){' (rotated wedge jump, not learned)' if rot_j else ''}")
            if moved >= 0.3:   # v21c: measured speed (window is thr>0 time only: thr==0 restarts it)
                v = moved / (now - pr[0]); old = ctx.speed.get(i); ctx.speed[i] = v if old is None else 0.5 * (old + v)
            if moved < 0.3:
                ctx.inc("stuck"); pl["stucks"] = pl.get("stucks", 0) + 1; pl["stuck_t"] = now; ctx.__dict__.setdefault("stuck_at", {})[i] = now   # v49j: ctl steering for WP2D_STUCK_S; s8t498 GUNSTAND
                sa_ = getattr(ctx, "stuckaudit", None)   # s8t337 (rules at brainlib/stuckaudit.py): the stuck ledger books the event at its 2 m spot
                if sa_ is not None:
                    try: sa_.stuck(i, b, pl, now)
                    except Exception: ctx.inc("selfaudit_exc")
                # v59z65 (USER Tobruk test pic 2: Axis bots struggled round the tank obstacles, one clipping; FACT: STUCKPOS lines stop after 100 per run -
                # 138 stucks, the obstacle spots not in the log): a 10 m stuck map for the whole run, its top cells logged every 50 stucks (STUCKMAP)
                sm_ = ctx.__dict__.setdefault("stuckmap", {}); k_ = (int(b["x"] // 10) * 10, int(b["z"] // 10) * 10); sm_[k_] = sm_.get(k_, 0) + 1
                if ctx.stats["stuck"] % 50 == 0: ctx.log("STUCKMAP " + " ".join(f"({x_},{z_})x{n_}" for (x_, z_), n_ in sorted(sm_.items(), key=lambda e: -e[1])[:15]))
                # s8t52 (USER s8t51 pic 2: bot stuck under the bridge; FACT: bot17 / bot5 at (1937,1967) / (1941,1961) for minutes - every objective
                # re-pick made a NEW plan dict, so 'stucks' restarted at 1 and never reached the scans / blocked): a per-bot memory of stuck spots
                # across plans - the 3rd stuck within SPOT_R of one spot in SPOT_S goes straight to the ray scan, the 6th gives the target up
                sp_ = [q for q in self.__dict__.setdefault("spots", {}).get(i, []) if now - q[2] < SPOT_S]
                sp_.append((b["x"], b["z"], now)); self.spots[i] = sp_[-12:]
                rep_ = sum(1 for q in sp_ if math.hypot(q[0] - b["x"], q[1] - b["z"]) < SPOT_R)
                if rep_ >= 3 and pl["stucks"] <= SIDE_MAX: pl["stucks"] = SIDE_MAX + 1; ctx.inc("stuck_spot_repeat")
                if rep_ >= 6: pl["scans"] = SCAN_MAX; pl["stucks"] = max(pl["stucks"], 2 + SIDE_MAX + SCAN_MAX); ctx.inc("stuck_spot_blocked")
                self._stuck_stand(i, b, pl, rep_, now)   # s8t490 STUCKSTAND
                if _climb.walk_stuck(self, i, b, pl, now, moved, rep_): self.progress[i] = (now, b["x"], b["z"]); return False   # s8t510 LADWALK
                # s8t336 PIT_JUMP / RESCAN_S (rules at their definitions)
                pitj_ = resc_ = False
                if PIT_JUMP and self.obst and b.get("pose") == 0 and not pl.get("jump_run") and i not in self.__dict__.get("wedge_go", {}) and now - self.__dict__.setdefault("wedge_t", {}).get(i, -1e9) > PIT_JUMP_S:
                    nvp_ = getattr(ctx, "nav", None); kp_ = nvp_._k(b["x"], b["z"]) if nvp_ is not None else None
                    if kp_ is not None and nvp_.grid[kp_] and (int(math.floor(b["x"])), int(math.floor(b["z"]))) in self.obst \
                            and (b.get("terr") is None or b["y"] - b["terr"] < PIT_AGL_M) and not nvp_.swimming(b["x"], b["z"], b.get("y")) \
                            and not (self.bldnode is not None and self.bldnode(b)):   # review s8t336: on the ground, not on a floor / deck over the cell, not swimming; sim: not on the building map
                        pn_ = self.__dict__.setdefault("pit_n", {}); e_p = pn_.get(i)
                        if e_p is None or e_p[2] != b.get("sol") or math.hypot(e_p[0] - b["x"], e_p[1] - b["z"]) > SPOT_R: e_p = (b["x"], b["z"], b.get("sol"), 0)
                        pn_[i] = (e_p[0], e_p[1], e_p[2], e_p[3] + 1); self.wedge_t[i] = now; pitj_ = True; ctx.inc("jump_pit"); hr_ = math.radians(b["hd"])
                        if e_p[3] == 0 or not WEDGE_ROT:   # first try on this spot: the plain run-up along the heading (learns a link when it carries him on)
                            pl["jump_run"] = (now + JUMP_BACK_S, now + JUMP_BACK_S + JUMP_RUN_S, b["x"], b["z"], math.sin(hr_), math.cos(hr_)); br_ = b["hd"] % 360.0
                        else:
                            br_ = self._wedge_dir(i, b); self.__dict__.setdefault("wedge_go", {})[i] = (br_, now + WEDGE_TURN_S, b.get("sol"), b["x"], b["z"])
                        if ctx.rn("jump_pit") <= 30: ctx.log(f"PITJUMP bot{i} {pl.get('state')} stuck in a blocked small-object cell at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) hd {b['hd']:.0f}: run-up jump toward {br_:.0f} (try {e_p[3] + 1} on this spot)")
                if not pitj_ and RESCAN_S and SCAN and rep_ >= 6 and i not in self.scan_pend and i not in self.side_pend and now - self.__dict__.setdefault("rescan_t", {}).get(i, -1e9) > RESCAN_S:
                    self.rescan_t[i] = now; pl["scans"] = SCAN_MAX - 1; resc_ = True; ctx.inc("scan_rescan")
                # v59z74 (s8t143 [V]: ONE bot made 125 of the round's 256 stuck events on one spot (1749.6,626.4), 2.3 m from a waypoint the map
                # calls reachable, no ray hit - wedged for 9 min): six stucks on one spot -> a run-up jump along its heading as a last resort,
                # at most every WEDGE_JUMP_S (jump_wedge) [D]
                soon_ = self._wedge_soon(i, b, rep_, now); wj0_ = self.__dict__.get("wedge_t", {}).get(i)   # s8t490 WEDGESOON
                if (rep_ >= 6 or soon_) and not pitj_ and not resc_ and b.get("pose") == 0 and now - self.__dict__.setdefault("wedge_t", {}).get(i, -1e9) > WEDGE_JUMP_S and not pl.get("jump_run") and i not in self.__dict__.get("wedge_go", {}):
                    self.wedge_t[i] = now; hr_ = math.radians(b["hd"]); ctx.inc("jump_wedge")
                    br_ = self._wedge_dir(i, b) if WEDGE_ROT else None
                    if self._ship_edge(i, b, pl, b["hd"] if br_ is None else br_, None, "wedge"): pass   # review s8t348: the last-resort jump never over a ship's rail either
                    elif br_ is None: pl["jump_run"] = (now + JUMP_BACK_S, now + JUMP_BACK_S + JUMP_RUN_S, b["x"], b["z"], math.sin(hr_), math.cos(hr_))
                    else:
                        self.__dict__.setdefault("wedge_go", {})[i] = (br_, now + WEDGE_TURN_S, b.get("sol"), b["x"], b["z"]); ctx.inc("wedge_log")
                        if ctx.rn("wedge_log") <= 30: ctx.log(f"WEDGEJUMP bot{i} at ({b['x']:.1f},{b['z']:.1f}) hd {b['hd']:.0f}: run-up jump toward {br_:.0f} (try {self.wedge_k[i][3]})")
                nv = getattr(ctx, "nav", None); esc = nv.escape(b["x"], b["z"], b["hd"]) if (UNSTICK and nv is not None) else None
                if esc and pl["stucks"] <= UNSTICK_MAX:
                    # v41u (STUCKPOS: bots wedged inside pathmap-blocked cells kept pushing; after 2 windows they gave the objective up):
                    # first back out to the nearest point with clearance, then resume the path
                    pl["unstick"] = (esc[0], esc[1], now + UNSTICK_S); ctx.inc("unstick_start")
                    if ctx.rn("unstick_start") <= 40: ctx.log(f"UNSTICK bot{i} {pl.get('state')} at ({b['x']:.1f},{b['z']:.1f}) -> ({esc[0]:.1f},{esc[1]:.1f})")
                elif soon_ and self.__dict__.get("wedge_t", {}).get(i) != wj0_: ctx.inc("jump_wedge_soon")   # s8t490: the jump runs - no probe / scan in this tick
                elif pitj_: ctx.inc("jump_pit_noprobe")   # s8t336: the pit jump runs - no probe / scan, and the plan is not given up in this tick
                elif SIDESTEP and pl["stucks"] <= SIDE_MAX and i not in self.side_pend:
                    # v48x: the 2D map has no wall here (escape() needs a blocked cell) -> probe forward + left/right, decided next tick (_side_apply)
                    hd = b["hd"]; o = (b["x"], b["y"] + 0.3, b["z"]); req = {}
                    ok_ = (b["x"], (b["terr"] + 0.4) if b.get("terr") is not None else b["y"] - 0.6, b["z"])   # v48z: + knee height (cover.knee_y)
                    if bodyrays.BODYRAYS_ON: ok_ = (b["x"], bodyrays.floor(b) + 0.4, b["z"])   # s8t498 BODYRAYS: the floor he stands on
                    for tag, da, L in (("f", 0, LEARN_M + 0.5), ("l60", -60, SIDE_RAY_M), ("l90", -90, SIDE_RAY_M), ("r60", 60, SIDE_RAY_M), ("r90", 90, SIDE_RAY_M)):
                        a_ = math.radians(hd + da); req[tag] = (i, o, (L * math.sin(a_), 0.0, L * math.cos(a_)))
                        if tag != "f": req["k" + tag] = (i, ok_, (L * math.sin(a_), 0.0, L * math.cos(a_)))
                    if JUMP_STUCK:   # v50e: low obstacle ahead? knee ray hits close, a ray at floor + JUMP_CLEAR_M passes (REFERENCE: jump rise 0.92 m, speed kept)
                        a_ = math.radians(hd); fl_ = b["y"] - 1.0   # position point ~1.0 m above the floor (REFERENCE 3.3)
                        if b.get("terr") is not None and abs(fl_ - b["terr"]) < 0.8: fl_ = b["terr"]   # v59z72: on the ground the terrain itself (any pose)
                        if bodyrays.BODYRAYS_ON: fl_ = bodyrays.floor(b); bodyrays.ask(req, i, b, hd)   # s8t498
                        req["tf"] = (i, (b["x"], fl_ + JUMP_TOP_M, b["z"]), ((JUMP_RAY_M + 0.8) * math.sin(a_), 0.0, (JUMP_RAY_M + 0.8) * math.cos(a_)))
                        req["kf"] = (i, (b["x"], fl_ + 0.4, b["z"]), (JUMP_RAY_M * math.sin(a_), 0.0, JUMP_RAY_M * math.cos(a_)))
                        req["hf"] = (i, (b["x"], fl_ + JUMP_CLEAR_M, b["z"]), ((JUMP_RAY_M + 0.8) * math.sin(a_), 0.0, (JUMP_RAY_M + 0.8) * math.cos(a_)))
                    self.side_pend[i] = dict(gm=ctx.ray_submit(bodyrays.back(req)), t=now, x=b["x"], z=b["z"], hd=hd, gx=gx, gz=gz); ctx.inc("side_probe")
                elif SCAN and pl.get("scans", 0) < SCAN_MAX and i not in self.scan_pend and i not in self.side_pend:
                    # s8t50: side-steps used up -> stop and scan all around (chest + knee, every 360/SCAN_N deg) + one ray straight at the target
                    pl["scans"] = pl.get("scans", 0) + 1; hd = b["hd"]; L = SCAN_RAY_M; req = {}
                    o = (b["x"], b["y"] + 0.3, b["z"]); ok_ = (b["x"], (b["terr"] + 0.4) if b.get("terr") is not None and b["terr"] > b["y"] - 3.0 else b["y"] - 0.6, b["z"])
                    if bodyrays.BODYRAYS_ON: ok_ = (b["x"], bodyrays.floor(b) + 0.4, b["z"])   # s8t498
                    for k in range(SCAN_N):
                        a_ = math.radians(hd + k * 360.0 / SCAN_N); v_ = (L * math.sin(a_), 0.0, L * math.cos(a_)); req[f"c{k}"] = (i, o, v_); req[f"k{k}"] = (i, ok_, v_)
                    tb_ = math.atan2(ddx, ddz); Lt = max(0.5, min(dist, 8.0)); req["t"] = (i, o, (Lt * math.sin(tb_), 0.0, Lt * math.cos(tb_)))
                    self.scan_pend[i] = dict(gm=ctx.ray_submit(bodyrays.back(req)), t=now, x=b["x"], z=b["z"], hd=hd, gx=gx, gz=gz, dist=dist); ctx.inc("scan_probe")
                    ctx.send(f"ctl {i} 0.00 0.000 {CTL_MS}")   # stop while scanning
                elif pl["stucks"] >= 2 + (UNSTICK_MAX if UNSTICK else 0) + (SIDE_MAX if SIDESTEP else 0) + (SCAN_MAX if SCAN else 0): pl["blocked"] = True   # v22c: give the target up
                late_ = False
                _geostep.stuck(self, i, b, gx, gz, now)   # s8t510 GEOSHUT
                if STUCK_CAP_ON and ctx.rn("stuck") > 100 and ctx.rn("stuck_late_log") < STUCK_LATE_N:   # s8t368 STUCKCAP (rule at STUCK_CAP_ON): once per bot per STUCK_BOT_GAP_S
                    sl_ = self.__dict__.setdefault("_stuck_lt", {})
                    if now - sl_.get(i, -1e9) >= STUCK_BOT_GAP_S: sl_[i] = now; late_ = True; ctx.inc("stuck_late_log")
                if ctx.rn("stuck") <= 100 or late_:   # v49j: 40 -> 100 log lines; s8t335 per round
                    nv = getattr(ctx, "nav", None)   # v41s: where (user 01:04: a bot ran into a boxcar 'that is in the navmap' repeatedly)
                    if nv is not None:
                        fx_, fz_ = math.sin(math.radians(b["hd"])), math.cos(math.radians(b["hd"]))
                        ks_ = [nv._k(b["x"] + fx_ * d_, b["z"] + fz_ * d_) for d_ in (0.0, 0.5, 1.0, 1.5, 2.0)]
                        ahead = "".join("?" if k_ is None else str(nv.grid[k_]) for k_ in ks_)
                        ctx.log(f"STUCKPOS bot{i} {pl.get('state')} ({str(pl.get('why', ''))[:40]}) at ({b['x']:.1f},{b['z']:.1f}) hd {b['hd']:+.0f} target ({gx:.1f},{gz:.1f}) {dist:.1f} m err {err:+.0f} "
                                f"| pathmap blocked ahead 0/0.5/1/1.5/2 m: {ahead} | clear to target {nv._clear(b['x'], b['z'], gx, gz)}"
                                f" | steer {'wp2d ' + str(pl.get('wp2d_n')) + ' pts' if now - pl.get('wp2d_t', -1e9) < 0.5 else 'ctl'} speed {ctx.speed.get(i, 0):.1f} stucks {pl.get('stucks')}")   # v49j
                    ctx.send(f"peek s{i} {int(b['inp'], 16):#x} 0x78"); self.stuckq[f"s{i}"] = (i, moved, b)
                    ctx.send(f"botrep {i}"); self.stuck_rep.add(i)
                    vs = [(math.hypot(o["x"] - b["x"], o["z"] - b["z"]), j) for j, o in ctx.bots.items() if o.get("kind") == 1]   # v40k: AI-held vehicles
                    if vs:
                        dv, jv = min(vs)
                        if dv < 10:
                            ctx.log(f"STUCK bot{i}: AI vehicle bot{jv} at {dv:.1f} m")   # empty vehicles are not in the B list (UNVERIFIED which are)
                            ctx.send(f"botrep {jv}"); self.stuck_rep.add(jv)   # v40t (B3): driver's anim id = control reading for DLL v81 'anim'/'vehAnim'
                    fx, fz = math.sin(math.radians(b["hd"])), math.cos(math.radians(b["hd"]))
                    for tag, dy in (("hi", 0.3), ("lo", -0.6)):
                        _, o_, v_ = bodyrays.back({0: (i, (b["x"], b["y"] + dy, b["z"]), (2 * fx, 0.0, 2 * fz))})[0]; ctx.send(f"rayx k{i}{tag} {i} {o_[0]:.3f} {o_[1]:.3f} {o_[2]:.3f} {v_[0]:.3f} 0 {v_[2]:.3f}")   # s8t498 TOUCHRAY
            self.progress[i] = (now, b["x"], b["z"])
        elif thr == 0: self.progress[i] = (now, b["x"], b["z"])
        return False
