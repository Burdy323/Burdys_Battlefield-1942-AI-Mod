"""v59z11 FERRY - brain landing-craft driver (USER 2026-11-05 step 8: 'Lets do steps 1 & 2 together' = ferry controller + planes).
USER requirements (HANDOFF_PROMPT_step8c / REFERENCE 9 'Step 8 start'): wait until full (naval.craft_tick BOATHOLD: full, or nobody else coming);
detach from the ship (it detaches when accelerated); steer to the beach with the depth rules; lower the ramp (Up arrow lowers it); everyone out,
driver included, and assault.
FACTS used:
  - s8t1 CAL [V vehcal_bf1942.json 'lcvp']: spawns ATTACHED 8 m above the water; W drops it into the water in ~1.5 s; floats at root y = water
    - 1.45; keel_y 0.38 (naval.json) -> draft ~1.1 m; Lcvp_Ramp = RotationalBundle on c_PIPitch (slot 1), 0..90 deg at 45 deg/s [V data]; the
    ramp moves no hull; its state was not readable in CAL.
  - Ships / landing craft: rudder c_PIYaw (slot 0, crew.ctl_drive ctlx 0), throttle slot 3 [V data]; the slot-0 sign is learned (naval.learn_sign,
    SCAL lines, crew.cal '<tpl>|steer+').
  - sea.bin depth (water - terrain, 4 m cells) [V navalgen]; naval.route = A* on the coarse safe grid (draft + 3 m).
  - Midway Lcvp top speed: ai_max_speed 14.5 m/s (data) [U measured].
DESIGN [D]: DETACH (W until the boat is off its ship and down at the water) -> CLEAR (60 m away from the hull, beam-on side) -> TRANSIT (sea route
to an approach point >= 5 m deep near the chosen beach) -> RUN (straight to the beach cell at full throttle) -> BEACHED (stopped, throttle on,
or depth under the hull < 1.6 m) -> RAMP (slot 1 held RAMP_S; sign: learned '<tpl>|ramp', else the prior below) -> UNLOAD (passengers 'use',
then the gunner, then the driver). Beach = the shore cell (0 < depth <= 2 m next to land) nearest the enemy / neutral control point nearest
the boat, whose straight run from the approach point stays over water. FERRY TEST (ferrytest.txt): bots on ships board landing craft first;
one FERRYTEST line per trip (load, detach, transit, beach, ramp, unload, men ashore) + a FERRYTEST SUM line every 60 s."""
import collections, math, os, time
from . import switches as _sw
from . import vehicles as _vh498   # s8t498 HULLHDSEA
from .core import person_row, occupied   # s8t347; s8t361 occupied (ferryguns: crewed enemy ships)

def wrap(a): return (a + 180.0) % 360.0 - 180.0
def hd_of(dx, dz): return math.degrees(math.atan2(dx, dz))

DETACH_S, CLEAR_M, APPROACH_DEPTH, SHORE_MAX = 10.0, 60.0, 5.0, 2.0   # [D]
BEACH_DEPTH, BEACH_STILL_S, BEACH_STILL_MS = 1.6, 1.5, 1.0            # [D] beached = depth under the hull below this, or stopped this long
RAMP_S, RAMP_PRIOR = 2.5, 1.0         # [D] ramp 90 deg at 45 deg/s = 2 s [V data] + margin; +1 = ramp DOWN [V USER s8t41] (consistent: plane raw +1 = nose down = Up arrow)
UNLOAD_DRV_S, TRIP_MAX_S = 6.0, 300.0 # [D] the driver leaves this long after the ramp is down (or when everyone else is out); trip time limit
PAX_USE_S = 1.5   # [D] v59z164: the beached boat presses E for each seated brain passenger at most this often (a 2nd E on foot would re-enter)
STEER_FULL, LEAD_S = 25.0, 1.0        # [D] heading error for full rudder; rudder lead
STUCK_DEEP_S, STUCK_BACK_S = 4.0, 3.0   # [D] v59z17: no way on in deep water this long -> astern this long
CRAFT_ASTERN_DEG = 120.0   # [D] v59z160: another landing craft more than this off the bow is astern (no avoidance)
CRAFT_LOOK_M, CRAFT_T, CRAFT_CLEAR_M = 150.0, 8.0, 12.0   # [D] v59z61: other landing craft checked within this / closest approach look-ahead s / clearance
PAIR_M, PAIR_SLOW, PAIR_S = 16.0, 2.0, 3.0   # [D] v59z61: another craft this close, own speed below this for this long -> astern (pinned together)
# v59z248 (s8t350, USER FH Stalingrad quick test: 'Bots are getting in the boats but now the boats aren't moving and sit idle at spawn'. FACTS [V bf42brain.log
# 13:41:50-13:43:06]: 4 RiverboatTransport moored side by side ~9 m apart at the pier, bows the same way; every trip 'transit ... spd 0.0 steer +1.00 thr +0'
# and 'craft RiverboatTransport 10 m at -80 deg, closest 10 m in 0 s - turn starboard' every 5 s - the craft rule took the boat ALONGSIDE (closest
# approach = now, at rest) for a collision, stopped the throttle, and the stuck / pinned rules never start with the throttle off): CRAFTABEAM -
# the closest approach uses the boat's own speed or CRAFT_PLAN_MS while its throttle is on; a craft counts only when going on brings it at least
# CRAFT_GAIN_M nearer than it is now (alongside / behind / drawing away: no stop); a boat held at rest by the rule CRAFT_HOLD_S drives on (rudder
# kept) and the rule may not stop it again for CRAFT_HOLD_OFF_S (a moored or empty craft ahead never moves away; the pinned rule backs it off)
CRAFT_GAIN_M, CRAFT_PLAN_MS = 3.0, 4.0   # [D] v59z248
CRAFT_HOLD_S, CRAFT_HOLD_OFF_S = 6.0, 10.0   # [D] v59z248
CRAFTABEAM_ON = _sw.flag("craftabeam", True)
# s8t454 HULLCLEAR (USER 2026-12-17 FH Tarawa: 'A LCVP collided with an LCT5'). FACTS [V bf42brain.log 00:14:08-00:14:25 + naval.json]: the LCT_Mk5 lay still,
# its hull 37 m long and 10.6 m wide, across the way of an Lcvp at 15 m/s; the passing distance asked for was 12 m from its CENTRE ('closest 12 m' - through
# its side); the dodge cut the throttle at once and with it the rudder (full rudder + no throttle 2.4 deg/s, with throttle 9-22 deg/s) and the Lcvp ran
# into it (LCT hp 1000 -> 977); on the other side of 15 deg to port it 'stood on' for a craft that lay at rest. RULES [D] (switch hullclear): the distance
# to keep = both hull boxes along the miss line + CRAFT_GAP_M (at least CRAFT_CLEAR_M); the throttle stays on while there is room to turn, astern when there
# is none left; a craft at rest (< CRAFT_REST_V) never gives way, so it is turned away from on either side.
HULLCLEAR_ON = _sw.flag("hullclear", True); CRAFT_GAP_M, CRAFT_REST_V, CRAFT_STOP_S = 4.0, 1.5, 1.5
# s8t454 DEEPHULL (USER 2026-12-17 FH Tarawa: 'They should be driving that to the shore asap'). FACTS [V sea.bin + naval.json, scratchpad t454 app.py /
# lctland.py]: the LCT_Mk5 draws 1.1 m; its beach (998,854) at Red_Beach lies behind ~190 m of reef flat 0.2-1.7 m deep - it can only ground far out and
# strand its tanks; the hull gets within 8 m of dry land at (1342,900), (1419,1152), (1170,595) ... The picker's second pass takes any water over 0.3 m (an
# Lcvp's need). RULE [D] (switch deephull): a craft drawing DEEP_DRAFT_M or more lands only at shore cells its hull (draft + DEEP_UNDER_M under it, half its
# beam to the sides) can come within its bow length + DEEP_GAP_M of, over the water joined to where it lies; the run's shallow end = its bow + DEEP_GAP_M.
# No such shore cell on the map -> the old choice.
# s8t463 ROWCHECK (USER 2026-12-18 18:18 round, picture: an LVT4 circling at the Allied spawn). FACTS [V BF42AI.log + bf42brain.log + replay_20261218-181812]:
# the DLL's census rebound row 43 to the LCVP driver at the Fletcher (SEATLINK row 43 id 200, ROSTER 'ok 0') while row 43's own body was the man who had spawned
# into LVT4 1191 (SPAWNY bot 43 at (443.9,878.8); the replay: pid 211 alone in its seat 0); the brain listed bot43 AND bot55 as drivers of that LCVP. Its
# trip 5 read the craft's place from each driver's own row (drv_xz) - 900 m apart - so its speed read 10^4-10^5 m/s and from 18:20:39 to 18:25:23 it sent
# 'thr -1 steer +1' (94 lines); the DLL frame probe (DRVPROBE B43 LVT4) applied exactly that, reverse with full steer: the LVT4 circled astern at 3.8 m/s,
# 27.7 deg/s for 5 min while crew drove 'bot44' (ctl +1) into nothing. RULE [D] (switch rowcheck): a craft's brain driver whose own row lies ROWFAR_M+ from the
# craft does not drive it (throttle / steer 0); after ROWFAR_S its trip ends and the man gets out ('use', once) - on foot the DLL's census relinks him (its own EJECT path).
# The cause is in the DLL [V code + log]: row 43's NEW soldier (SPAWNY 'bseat 1', 1 s after SEATLINK) kept the old life's g_bseat / g_bseatBody, so census skipped
# SEATLINK (it runs only while bseat is 0) and kept mapping row 43 to the LCVP driver's body - a DLL fix is still open. 0 = as before
ROWCHECK_ON = _sw.flag("rowcheck", True); ROWFAR_M, ROWFAR_S = 40.0, 2.0
# s8t506 MENBOAT. FACT [V audit, Wake 12-22 01:29-01:41]: DEEPHULL was made for the LCT with tanks aboard; it also caught the Daihatsu (draws 1.6 m) with men only: '17 of 1056 shore cells', 14 of them at the east tip: 9 of 18 trips landed 542-727 m from
# their point, 125-185 s under way; the old picker's beaches lie 49-60 m from the same points and the boats that used it got within 15-32 m. RULE [D] (switch menboat): the deep plan only for a craft that carries vehicles
MENBOAT_ON = _sw.flag("menboat", True)
# s8t506 REEFCOST. FACT [V audit, FH Tarawa 12-22 04:35-04:46 + sea.bin]: the beach choice counted the way on foot and by boat, never the water in between: 10 of 22 landings stopped 236-385 m off the beach, 11 of 30 trips had no sea route at all and
# drove straight at the reef. Offline with the real maps: Red_Beach 350 m -> 16 m, 342 -> 61, Takarango 173 -> 12, Wake unchanged. RULE [D] (switch reefcost): when the chosen run grounds more than REEF_OK_M out or its approach has no route, the REEF_N cheapest shore
# cells are looked at again, a metre of shallows beyond RUN_FREE_M counting REEF_W metres; approaches without a sea route are left out
REEFCOST_ON = _sw.flag("reefcost", True); REEF_M, REEF_OK_M, REEF_W, REEF_N, REEF_TRY_N, REEF_GAIN_M, REEF_NOROUTE_M = 0.9, 40.0, 2.0, 600, 60, 40.0, 1000.0
DEEPHULL_ON = _sw.flag("deephull", True); DEEP_DRAFT_M, DEEP_UNDER_M, DEEP_GAP_M = 0.8, 0.25, 8.0
# (sim s454a: the beach (1398,1006) came out, its way from naval.route's 16 m grid did not - a straight line over the reef, 'GROUNDED in transit at depth 0.4 m'): the way
# comes from the same 4 m cells (_deep_plan: 910 m through the channel beside the Betio pier to (1342,900)), followed like a fine route with a longer look-ahead.
DEEP_BANK_W, DEEP_BANK_M, DEEP_TRY_N, DEEP_TANK_M, DEEP_BOW_M = 2.0, 16.0, 300, 24.0, 0.8   # [D]
# s8t454 APPSHIP (USER 2026-12-17 FH Tarawa: the LCT 'drove towards a distant friendly destroyer'). FACT [V bf42brain.log 00:14:29-00:15:12]: the approach
# (936,1208) was clear of ships when it was picked; the Fletcher then sailed to (870,1195)..(906,1174) and the LCT, arriving with a 75 m turn to make, met
# 'Fletcher hull 60 m ahead - turn starboard' = away from the beach. RULE [D]: the approach is looked at again every APPSHIP_EVERY_S on the way; a ship within
# APP_SHIP_M of it (+ 1.5 m per metre the craft's bow is longer than an Lcvp's) -> another approach for the same point, twice a trip at most.
APPSHIP_ON = _sw.flag("appship", True); APPSHIP_EVERY_S = 3.0
# s8t455 LCTREEF (USER 2026-12-17 FH Tarawa; facts at crew.LCT_REEF_ON / vnav.FORD_ON): the player put the LCT on the reef edge at (1143,1153) 45 s after he sailed and drove a
# Sherman ashore over 1.1 m of water; the plan here would have sailed 910 m round to dry sand. RULE [D] (switch lctreef): a craft whose deck vehicles may all ford lands where its
# bow reaches ground - shallows included - joined to the tank map's main part, at the least sea way + drive to the point; the ramp drops with REEF_BOW_M of water at the bow.
LCTREEF_ON = _sw.flag("lctreef", True); REEF_BOW_M = 1.5
# s8t455 REEFBACK (FACT [V bf42brain.log 01:53:19-01:53:34]: Lcvp trip 10 ran onto a reef patch 440 m from any beach, depth 1.0, 'GROUNDED ... unloading here': its driver stood in the
# water off the walking map for 4.5 min). RULE [D] (switch reefback): aground more than REEF_FAR_M from the beach of the trip -> astern first, REEF_BACK_N times
REEFBACK_ON = _sw.flag("reefback", True); REEF_FAR_M, REEF_BACK_N = 120.0, 3
# s8t457 LCXLCT (USER 2026-12-17 FH Tarawa 17:51 round: 'bots getting stuck on objects on the LCT5'). FACTS [V bf42brain.log 17:54:49-17:57:31]: bot61 left the LCT's wheel
# and stood on its stern at ship-local (-0.1..-0.9, 3.0, -15.4) for 93 s, then again to the round's end: 'LCEXIT bot61 in beached LCT_MK5 ... no progress to the bow for 3.0 s
# (43.4 m to go) - jumps over the left gunwale', 'BOATJUMP bot61 over the port side of LCT_MK5', 'STUCK bot61: moved 0.04 m in 1.5 s with thr=1 ... slots Throttle=0.00',
# 'DECKSTALL ... no input reaches him' - the exit watch made for open boats (walk to the bow, else jump the side) ran on the 37 m craft whose stern stands 2.5 m over
# its well deck behind rails, against the s8t455 deck walk (naval LCTWALK: ladder, deck graph); bot28 / bot55 got the same two lines. 'LCTRAP ... walks out over the
# bow' started the same watch for men walking its deck. RULE [D] (switch lcxlct): on a craft naval's deck walk covers (large, with a deck graph, lctwalk on) no exit
# watch, no side jump and no trap watch start; such a man is walked by naval.craft_walk / craft_off (bf42brain._lct_off, now for every plan but BOARD). 0 = as before
LCXLCT_ON = _sw.flag("lcxlct", True)
# s8t457 REEFSTOP. FACTS [V bf42brain.log 17:54:45-49 + replay + planner heights (scratchpad t457/offgrid.py)]: the LCT's run hit 'BEACHED' near (1148,1200) at 7 m/s; the ramp
# phase keeps 'thr 1.0 if dep_g > 0.8' ('keep it on the sand') and the reef is 1.12 m deep, so it drove on under full power while the ramp fell and lay still at
# (1161.6,1179.5), 19 m on. On that heading the tanks have a safe way off the bow only while its middle is short of (1161,1181): beyond, the reef drops to 2 m ahead
# and to both sides. Sim s457a (it ran on to (1167,1165)): 'LCTOFF ... stays aboard'. RULE [D] (switch reefstop): a reef landing (beach.reef) drops its ramp where
# crew._off_target finds its tanks a way off (when they wade); from 'BEACHED' on it goes on at REEF_CREEP_MS at most until its middle is over water it counts as landed
# in (its draft + 0.5 m), then brakes - throttle astern while faster than REEF_STOP_MS (REEF_HELM_S at most) - and its driver keeps the wheel until it lies still. 0 = as before
# s8t457 part 2 RAMPFULL (facts / rule at tools/navalgen.RAMPFULL; switch rampfull): the ramp key is held the full travel time of the craft's ramp from the map build
# (naval.json ships[tpl].ramp.full_s) + RAMP_FULL_PAD_S, never less than before (RAMP_S / RAMP_START_S); no data = as before
RAMPFULL_ON = _sw.flag("rampfull", True); RAMP_FULL_PAD_S = 0.8   # [D]
# s8t459 DECKLAND (USER 2026-12-17 21:44 FH Tarawa pic 2 'These bots were stuck under and clipping into the pier, again'). FACTS [V bf42brain.log 21:45:36 - 21:47:20,
# replay_20261217-214429, scratchpad t459]: 'FERRYWALK beach (1402,1094) ... for Pier: no way on foot' x5, then 'FERRY trip 3 lcvp ... beach (1406,1126) for CP Pier' - the
# pier HEAD, 33 m out at sea: walk_in took it for the open dry cells within 20 m (the pier head's own planks at 63.7 m, deck-tail cells), whose field runs along the
# deck. The six men left the ramp at (1397,1129) in the water 2 m under the deck (the building map has no way up there: deck 63.4-64.2 and the water under it
# 58.5-61.6 are separate pieces), 'SWIM ... to land (1402.0,1118.0)', 'the bank there cannot be climbed', 'WETHOLD ... waits on land for a boat', 5 in one clump
# under the pier end for 25-72 s, 3 of them walked 40 m along under the deck. RULE [D]: the landing ground of walk_in is no deck / deck-tail / deck-rim cell, and a
# landing cell within DECKLAND_NEAR cells of a deck must reach ground DECKLAND_CLEAR cells clear of every deck on its field before its way steps onto a deck cell
# (a man out of a boat at the water stands under a deck, not on it); the landing ground is the nearest such cell standing at most DECKLAND_RISE over the water
# (sea.bin) - a pier head / quay is no beach. Switch deckland (0 = as before).
DECKLAND_ON = _sw.flag("deckland", True); DECKLAND_NEAR, DECKLAND_CLEAR, DECKLAND_M = 6, 3, 160.0   # [D] cells, cells, metres of the way followed
DECKLAND_RISE, DECKLAND_TRY = 1.2, 60   # [D] (offline t459 deckland.py: the Betio pier head's dry cells stand 2.0 m over the water by sea.bin, Red Beach's landing cells 0.1-0.9 m under it)
REEFSTOP_ON = _sw.flag("reefstop", True); REEF_STOP_MS, REEF_CREEP_MS, REEF_HELM_S = 1.0, 2.5, 10.0   # [D]
SEASTART_ON = _sw.flag("seastart", True)   # s8t454 (rule in drive(), phase detach)
LCVP_CLOCK_ON = _sw.flag("lcvpclock", True)   # v59z249 (naval PIER BOATS): a trip's end clears the craft's wait clock (naval.lcvp_t)
SHIP_LOOK_M, SHIP_CLEAR_M = 60.0, 12.0  # [D] v59z17: ship hulls checked this far ahead of a landing craft, with this clearance
BEACH_EVAL_S, BEACH_STUCK_R, BEACH_STUCK_FRAC, BAD_BEACH_R = 60.0, 30.0, 0.5, 60.0   # [D] v59z53e: landing check after 60 s / still within 30 m / half the living men / no landing within 60 m of a bad beach
BAD_MIN, BAD_RATIO = 2, 2.0   # [D] v59z54b: a beach is avoided after 2+ bad landings that outnumber its good ones 2:1
BEACH_IDLE_STATES = ("OBJ", "OBJHOLD", "HOLD", "MOVE", "NOCOVER", "WINHOLD")   # [D] v59z54b: plans that should be moving the man inland / holding
APP_SHIP_M, AVOID_REPICK_N = 40.0, 4   # [D] v59z53c: approach points this far clear of ship hulls / dodges (5 s apart) in one transit before a new beach
NOBEACH_RETRY_S = 10.0                 # [D] v59z15
SHORE_START_M, SHORE_BACK_N = 40.0, 3   # [D] v59z160: a shore-launched boat aground within this of its start backs off (this many tries) instead of unloading
GROUND_S, GROUND_DEPTH = 3.0, 2.0      # [D] v59z15: throttle on, < 1 m/s this long in water shallower than this (any phase) = beached here
RUN_DEPTH, RUN_FREE_M = 1.8, 25.0      # [D] v59z14
ALIGN_DEG, ALIGN_MAX_S = 35.0, 4.0      # [D] v59z14: the run starts when the bow points within this of the beach (or after this long)
STRAND_IN_S, STRAND_TRIES, STRAND_GAP_S = 3.0, 3, 2.5   # [D] v59z45: stranded in a closed boat this long -> take the driver seat (tries, gap)
STRAND_PROG_M, STRAND_NOPROG_S = 0.5, 2.5   # [D] v59z167: stranded only without this much progress toward the bow exit for this long (STRAND_IN_S now counts from standing up)
EXIT_S, EXIT_BOW_M = 20.0, 8.0          # [D] v59z14: men still inside the hull box after getting out walk this far past the bow (the ramp), at most this long
EXIT_GONE_S, EXIT_JUMP_M, EXIT_DEAD_LOG_N = 2.0, 60.0, 40   # [D] v59z225 exit_life: a man of the exit watch with no row this long is dead (spawnsel.ABSENT_S); back after a shorter gap this far from where he left = a new life (bf42brain RESPAWN_JUMP_M); log lines
# v59z59 (USER s8t115: 'A lot of bots were stuck/clipping on landing crafts when trying to land closer to the airfield'. FACT [V log 12:33:20-26]:
# trip 6 beached at (826,856) heading 61; LCEXIT bot37 / 41 / 60 'off the boat' at (834,860) - just past the hull box but on the lowered ramp,
# STUCK 'above ground 2.3-2.75 m', their next targets (827.5,865.5) / (827.5,859.5) led back through the hull; FERRYBEACH 'BAD: 2 of 2 men still
# within 30 m after 60 s' at (830,858), (858,822), (926,734)): the RAMP ZONE (EXIT_RAMP_M past the bow, hull width + 1 m) counts as inside, and the
# exit point is EXIT_BOW_M (4 -> 8 m) past the bow [D]
EXIT_RAMP_M = 5.0
BEACH_NEAR_M = 40.0                   # [D] v59z12
BEACH_SEP2, BEACH_SEP3, SEP2_GAIN_M = 15.0, 9.0, 60.0   # [D] v59z219: the closer spacing when it lands this much nearer (score)
WALK_IN_M, WALK_KEEP_S, WALK_DESC_N, WALK_SWIM_N = 20.0, 60.0, 8, 30   # [D] v59z219 walk_in: see there
WALK_LOG_N = 40   # [D] v59z225 FERRYWALK lines per point, each refused beach once (s325_mimo2 FACT [V brain.log]: the one cap of 40 for all points went in one burst at 20:28:42, all 'for axis_beach' - the refusals for calais_neutral, the point the real strip trips went for, never showed)
BEACH_PROG_S, BEACH_PROG_M = 20.0, 3.0   # [D] v59z219 FERRYBEACH: a travelling man with less walking progress than this in this long is stuck
BEACH_SEP = 30.0                      # [D] v59z12: beaches of active trips at least this far apart (boat beam 3.3-3.7 m, length 11-14 m [V naval.json])
BOAT_W = 0.3                          # [D] beach score = distance to the control point + this x distance from the boat (land on the near side)
# v59z190 (USER Mimoyecques 2026-11-25 09:21 test: 'Some landing craft attempt to land their craft at too high of a slope and thus can't get out - you'll
# notice a couple bots sitting idle in a landing craft nearly the entire game'). FACTS [V bf42brain.log + sea.bin]: trips 4 / 10 'BEACHED at depth 14.3 m,
# 7 m from the beach cell, 16 m/s' at beach (1030,994) and trip 15 'depth 8.3 m' at (998,998) - quay walls: sea.bin depth 10-14 m, then land 4.1 m
# above the water within 4-8 m (the gentle beaches (854,942) / (878,966) rise 0.1-2.4 m over 15 m); the ramp phase held full throttle while the HULL
# centre was deeper than 0.8 m, so both craft climbed onto the quay ('stranded boat at depth -4.1 / -3.7 m' on every later boarding); trips 13 / 20 /
# 21 / 22 boarded those stranded craft as 'launched from the shore', went detach -> 'DETACH FAIL' -> unload with no ramp phase: the driver stood up
# inside the closed hull (bot22 09:30:37-09:39+, bot49 the same at (998,996): 'NAV3D ... no plan', JUMPSTUCK 0.0 m) [D]:
BEACH_RISE_M = ((6.0, 2.5), (12.0, 4.0))   # (m inland, highest land above the water there): a beach whose land rises faster is a quay / cliff - not used
SHORE_LAUNCH_DEPTH = 1.0   # a 'shore launch' (crew.shore_craft) whose hull sits shallower than this is a stranded boat: ramp down at once
RAMP_HOLD_THR, RAMP_BOW_WALL = 0.5, -1.5   # ramp phase: full throttle only while hull AND bow float (> 0.8 m); a bow on sand above this depth -> this throttle; higher land (a wall) -> none
TRAP_S, TRAP_EVERY_S, TRAP_R = 4.0, 1.0, 9.0   # a man on foot inside a landing craft's hull box this long (no exit walk) -> the exit walk (exit_step) takes him
# v59z202 (facts at naval.RAMP_MEM_M: men stood 5-7 s on the ramp tip and died there, 11 exit walks timed out at 20 s, all men of a craft walked to ONE
# point 8 m past the bow): a craft whose ramp is known down -> a man on foot in its hull gets the exit walk after TRAP_RAMP_S; no stranded takeover;
# the exit points fan out EXIT_FAN_M apart across the bow (5 lanes); no progress for EXIT_JUMP_S on the ramp -> jump (EXIT_JUMP_GAP_S apart) [D]
TRAP_NOPT_S = 20.0   # [D] v59z219 a man in a moored craft who has no objective yet waits this long before the old exit walk
TRAP_RAMP_S, EXIT_FAN_M, EXIT_JUMP_S, EXIT_JUMP_GAP_S = 0.5, 1.0, 2.0, 1.5   # v59z203: jump after 2.0 s (1.2 s fired in the seat-exit animation, 17:50:20)
# s8t361 LCEXITMEM (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:40:48-21:43:35 FERRY trip 4 / RAMPMEM / LCEXIT / LCTRAP / CIRCLE
# bot18, bot26; Maps/Wake/naval.json daihatsu extent x -1.85..1.85, z -6.8..7.41]: Daihatsu trip 4 beached at (980,1206) hd ~110, ramp down; 'LCEXIT bot18
# off the boat after 2.9 s at (990.3,1198.6)' (the fan lane right of the bow), 2 s later 'LANE bot18 ALLIES_north_village right via (948,1272)' with the
# route '(991.5,1196.5), (988.5,1196.5), (984.5,1212.5), (948.5,1271.5)' - its third leg runs over the bow (the 2D walking map has no vehicles; hazards.py
# has no footprint for VTLcvp) -> 'LCTRAP bot18 on foot inside Daihatsu at (981.2,95.8,1203.8) for 1 s - walks out over the bow' 21:40:55, the exit walk
# out again 'at (990.5,1199.3)', and so on: 27 LCTRAP / LCEXIT pairs to 21:43:35, 'CIRCLE bot18 +718 deg in 12 s, walked 49 m within 5.5 m of
# (987.1,1200.0)', STUCKMAP (980,1200) x5; bot26 the same, bot39 / 43 / 57 / 59 caught briefly. RULES [D] (switch lcexitmem):
#  ROUTE  - a man the exit walk got off a craft is remembered LCX_MEM_S; while that craft lies within LCX_NEAR_M at rest (on no ship), each of his 2D walk legs
#           (Mover.step: this tick's target, then the follower's next points, LCX_LEGS legs) that runs through the craft's hull box (naval.json extent,
#           else crew._craft_box; + the ramp zone EXIT_RAMP_M past the bow while the ramp is known down; + LCX_HIT_M) goes round it by the corners of the box
#           grown by LCX_PAD_M (the shorter way; a corner in deep water / blocked / off the walking map costs LCX_WET_M more; the side of the last pick
#           LCX_SIDE_KEEP_M less); his route points on the hull are left out. Nothing is written into the walking map (nav._pen / _mask untouched);
#  SIDE   - the exit walk over a ramp known down heads, over the ramp, for the corner of that grown box on the side of the bow his way on goes (the first
#           point of his walk route - captured from the plan the exit walk replaces - at least LCX_SIDE_M from the craft, else its last point, else his
#           objective / the point he boarded for), when that corner is an open dry walking cell; else the old fan lane;
#  REPEAT - the same man trapped by the same craft LCX_REP_N times in LCX_REP_S walks on to that corner (within LCX_FAR_R) before his next plan is made:
#           the exit watch ends there, not at the hull box's edge (EXIT_S still caps it).
LCEXITMEM_ON = _sw.flag("lcexitmem", True)
LCX_MEM_S, LCX_NEAR_M, LCX_HIT_M, LCX_PAD_M, LCX_WET_M, LCX_SIDE_KEEP_M, LCX_LEGS = 20.0, 40.0, 0.5, 1.5, 50.0, 2.0, 4
LCX_SIDE_M, LCX_REP_N, LCX_REP_S, LCX_FAR_R, LCX_LOG_N = 25.0, 2, 30.0, 1.5, 40
# s8t361 LCEXITMEM REVIEW (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:40:51-21:41:32 LCEXIT / LCTRAP bot18 / bot26 + reviewer probes
# on the real Maps/Wake/nav_wake.bin around the logged Daihatsu (980,1206) hd ~110, ramp down]: the ROUTE detour for bot18's logged route went P -> bow right
# (991.9,1198.1) -> bow left (994.2,1204.4, a blocked cell) -> (984.5,1212.5): those two legs cross 6 + 6 blocked cells of the rock east of the bow (only the
# corner cells were scored and the cheapest detour was taken even with a bad corner); his way-on side's (left) bow corner is rock, so SIDE / REPEAT fell
# back to the fan lane into the pocket right of the bow - the walking map's only way out of it is a 1-cell gap at x 987 beside the ramp, in the LCTRAP box;
# the trapped men stood at (981.2,1203.8) / (984.6,1202.3) / (983.4,1202.9) inside the hull while open beach lies past its left side (985.8,1207.4); a man in
# the hull box's 0.5 m margin or ramp zone, or walking to a beach cell in front of the bow, got no detour at all. RULES [D]:
#  ROUTE     - every walking-map cell each leg of a detour (him -> corners -> his route point) passes is tested (the first LCX_START_M from him and
#              LCX_END_M at a route point left out); a detour crossing an off-map / blocked / deep-water cell is never taken; none clean -> no detour
#              (ferry_exit_xroute_unclean); he or this tick's target in the LCTRAP box -> no detour; he or it in the hull box's margin / ramp zone -> the legs
#              are tested against the LCTRAP box and go round the hull box grown by LCX_PAD_M without the ramp zone. All boxes = exit_step's (naval.json
#              extent, else +-2 x +-7 m), so no corner lies inside exit_step's ramp zone (switch lcexitmem);
#  SIDE JUMP - the exit walk of a man in the hull (exit_step's box + 0.4 m, not swimming) whose way-on side's bow corner is no open dry walking cell, ramp
#              known down: the s8t354 side jump over that side's gunwale at the first spot from the bow (z1 - 1 m) to the stern (z0 + 1 m), 1 m steps, with
#              open dry walking cells every 0.5 m out to SJ_OUT_M past it; none, or his last side jump on this craft timed out within SJ_FLIP_S -> the old
#              fan lane. It ends once he is out of that box (no drop rule: a man stepping down from the bow into the hull is not out yet) and starts his
#              ROUTE memory (switch lcxjump)
LCXJUMP_ON = _sw.flag("lcxjump", True)
LCX_START_M, LCX_END_M = 1.0, 0.5
def _seg_box(ax, az, bx, bz, box):
    """s8t361 LCEXITMEM: True when segment a-b runs through the inside of the axis-parallel box (x0, x1, z0, z1) (Liang-Barsky; along an edge or
    through a corner only = no crossing)"""
    x0, x1, z0, z1 = box; dx, dz = bx - ax, bz - az; t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dz, az - z0), (dz, z1 - az)):
        if abs(p) < 1e-9:
            if q <= 0.0: return False
            continue
        r = q / p
        if p < 0.0:
            if r > t1: return False
            t0 = max(t0, r)
        else:
            if r < t0: return False
            t1 = min(t1, r)
    return t1 - t0 > 1e-6
def _box_round(P, Q, hit, big, cost=None, pref=0, legok=None, stat=None):
    """s8t361 LCEXITMEM: the shortest way from P to Q (local 2D) round box 'hit' by 1-3 corners of box 'big' (which holds it) -> (corners, side) or None.
    side = +1 / -1: the first corner lies left / right of the line P -> Q; cost(corner) -> extra metres; the side 'pref' (0 = none) costs LCX_SIDE_KEEP_M less.
    s8t361 ROUTE REVIEW: legok(a, b, first, last) -> False drops a way whose leg a -> b crosses a bad walking cell (the next cheapest is tried; stat['unclean']
    counts the dropped ones); legok None = the cheapest way (ties: the first found), as before"""
    x0, x1, z0, z1 = big; C = ((x0, z0), (x1, z0), (x1, z1), (x0, z1)); cand = []
    for a in range(4):
        for d in (1, -1):
            for n in (1, 2, 3):
                if n == 1 and d < 0: continue
                ch = [C[(a + d * k) % 4] for k in range(n)]; ps = [P] + ch + [Q]
                if any(_seg_box(ps[k][0], ps[k][1], ps[k + 1][0], ps[k + 1][1], hit) for k in range(len(ps) - 1)): continue
                cr = (Q[0] - P[0]) * (ch[0][1] - P[1]) - (Q[1] - P[1]) * (ch[0][0] - P[0]); s = 1 if cr > 0 else -1
                c = sum(math.hypot(ps[k + 1][0] - ps[k][0], ps[k + 1][1] - ps[k][1]) for k in range(len(ps) - 1)) + (sum(cost(q) for q in ch) if cost else 0.0)
                if pref and s == pref: c -= LCX_SIDE_KEEP_M
                cand.append((c, len(cand), ch, s, ps))
    cand.sort(key=lambda q: (q[0], q[1]))
    for c, _, ch, s, ps in cand:
        if legok is not None and not all(legok(ps[k], ps[k + 1], k == 0, k == len(ps) - 2) for k in range(len(ps) - 1)):
            if stat is not None: stat["unclean"] = stat.get("unclean", 0) + 1
            continue
        return ch, s
    return None
# s8t354 v59z252 SIDE JUMP (USER 2026-12-06, FH Stalingrad, after the s8t353 note 'men standing in a FULL boat have no rule to leave it': 'just make
# them jump over the edges of the boat'). FACTS [V s8t352 / s8t353 screenshots + vehicles_FH.json + Objects]: men stood crowded in the moored river
# boats (RiverboatTransport, 5 seats) with every seat taken; seat_here 'full' kept them standing there (v59z219 'he is there to ride' - made for the
# Lcvp), 'no ride' sent them over the bow - a river boat has NO ramp (no RotationalBundle on the driver's c_PIPitch; Lcvp / ItLcvp / Daihatsu /
# LCT have one: vehicles json 'ramp', tools/vehcrew.has_ramp) and the stranded rule took its wheel 'to drop the ramp'. The pier deck is 2 m over the
# boat's deck (no jump up); the boat beside it lies 1.8-4.8 m off. RULE [D] (switch boatjump): a man on foot in a moored landing craft WITHOUT a ramp
# with no seat for him (seat_here 'full' / no ride) walks to the gunwale side_pick chose - low dry land past it first, else the side whose water
# 1-3 m out holds the fewest other hulls / piers / walls, a tie the nearer side - and jumps (jump 200) within SJ_EDGE_M of it or after SJ_STALL_S
# without SJ_PROG_M progress, every SJ_GAP_S; done once out of the hull box or SJ_DROP_M under his deck height; a seat come free -> BOARD; EXIT_S
# without getting out -> the other side next time (SJ_FLIP_S). Craft with a ramp / without 'ramp' data keep the old rules.
BOATJUMP_ON = _sw.flag("boatjump", True)
SJ_EDGE_M, SJ_OUT_M, SJ_GAP_S, SJ_STALL_S, SJ_PROG_M, SJ_UP_M, SJ_DROP_M, SJ_FLIP_S = 0.6, 2.5, 1.0, 1.0, 0.3, 1.0, 0.8, 90.0
SJ_DS, SJ_DZ = (0.8, 1.6, 2.4, 3.2), (-2.0, 0.0, 2.0)   # side_pick samples: m past the gunwale x m along the hull from his own spot
# s8t365 LCXJUMPFIX (USER 2026-12-07 Wake test: 'fix the six now' - LCEXIT stuck spot (984,1202)). FACTS [V logs/bf42brain_20261207_221658_prev.log.gz
# 21:59:03-22:01:58, beached Daihatsu at (980,1206)]: bots 59 / 52 / 20 / 25 / 12 got 'jumps over the left gunwale at lz +6.4' - the frontmost spot (box
# front - 1 m), on the raised bow (they stood at y 97.1-97.6 over the hull floor 95.9: 'no progress at the bow ... lz +5.4'); 'BOATJUMP bot52 over the
# port side of Daihatsu after 1.1 s at (986.0,97.1,1200.9)' then 5 s later the same LCEXIT side jump from (986.0,97.4,1202.4) again (3 starts in 10 s;
# 'out' was leaving the box over its bow end, still on the craft, so no failed-jump memory ever formed); 18-19 jumps per 20 s try, bot25 ~3 min.
# RULE [D] (switch lcxjumpfix): the side-jump spot is searched aft of the bow first (from box front - 1 - LCX_BOW_SKIP_M back), the bow spots only when
# none; an lcx side jump ends 'out' only once he is past his own gunwale (side x lx beyond the box edge + 0.4), not off the bow / stern end - a try
# that never gets over times out (EXIT_S) and the next exit walk takes the old lane (SJ_FLIP_S). 0 = as before.
LCXJUMPFIX_ON = _sw.flag("lcxjumpfix", True)
LCX_BOW_SKIP_M = 2.0
# s8t367 LCXWALLSIDE (USER 2026-12-08: 'Fix those two' - 'BOATJUMP bot50 still in Daihatsu after 20 s, 18 jumps'). FACTS [V bf42brain.log Wake
# 23:51:45-23:52:33, scratchpad workflow boatjump analysis]: the Daihatsu was beached (ramp proven down 23:51:52, speed 0); 'LCEXIT bot50 off the
# boat after 5.1 s at (992.0,1202.5)' 23:51:51, then 'LCXROUTE ... runs through its hull - ... no detour' - his route led across the hull and he
# walked into its starboard side from OUTSIDE; LCTRAP's +-0.3 m side slack took him for a man inside (lx about +1.85..+2.0 of half width 1.85,
# y 95.7 below the hull floor 95.9; men inside stood at 96.6-97.6; JUMPPROBE chest / top blocked, knee clear); _lcx_side_jump sent him over the
# FAR (port) gunwale - across the hull he stood outside of; any step clear of the starboard side (lx > edge + 0.4) failed side_step's s8t365 test
# (side x lx < edge + 0.4 is also true past the OPPOSITE gunwale) -> 'not out': ferry_exit_xjump_notout 96, 18 / 19 jumps for bot50 / bot40, both
# timeouts; bot40 then LCTRAP / LCEXIT 3-5 s apart. bot12 / bot18 on the other Daihatsu (really inside) got out over the right gunwale.
# RULE [D] (switch lcxwallside): (1) side_step: an lcx side jump is 'not out' only off the bow / stern end inside the side band (q x0 - 0.4 < lx <
# q x1 + 0.4); past EITHER gunwale = out (ferry_exit_xjump_nearout when it was the near one); (2) _lcx_side_jump: a man at or past the gunwale
# opposite his way-on side (side x lx < 0 and |lx| >= half width - LCX_WALL_M) jumps over the NEAR side (the same spot search on that side);
# (3) trap_tick: a man who left this hull less than LCX_MEM_S ago (_xmem) and stands in its side-wall band (|lx| >= half width - 0.3) was walked
# there by his route - no exit watch (ferry_trap_wallskip); (4) exit_route: when every way round the hull has an unclean leg, the cheapest way round
# (wet corners cost LCX_WET_M) instead of no detour - a wade round the stern beats walking into the hull (ferry_exit_xroute_wet). 0 = as before
LCXWALL_ON = _sw.flag("lcxwallside", True)
LCX_WALL_M = 0.5
# s8t367 LCXWALLUP (USER 2026-12-08 "do the still open fixes"). FACTS [V s8t365 Wake Daihatsu]: the man pressed outside stood at y 95.7, men inside at
# 96.6-97.6 (>= 0.9 m higher). RULE [D] (switch lcxwallup): the wallskip in (3) holds only while he stands no more than LCX_UP_DY above his lowest
# height since leaving this hull (_xmem keeps it); higher = he climbed back in -> the LCTRAP watch runs (ferry_trap_wallup). 0 = as before
LCXUP_ON = _sw.flag("lcxwallup", True)
LCX_UP_DY = 0.5
REPAIR_HULL_ON = _sw.flag("repairhull", True)   # s8t368 REPAIRHULL (facts / rule at engineer.REPAIR_HULL_ON): trap_tick leaves an engineer repairing that craft
# s8t369 BEACHLEFT (USER 2026-12-08 Wake test 13:34: "bots should leave beached landing craft and shouldn't return as there is no point - the landing craft
# landed so now it's time to bail out and move towards the objective"). FACTS [V bf42brain.log]: Daihatsu beached at (1085-1089,1257) depth -0.1..-0.5 m
# (13:36:55 'LCVPBEACH bot38 ... depth -0.5 m'); 'BOARD bot38 / bot47 / bot25 (x2) / bot16 IN Daihatsu (stranded boat: driver seat taken to drop the ramp)'
# 13:36:55-13:37:59 - the stranded takeover put men out of the hull back into the seat; 'LCEXIT bot20 still at the boat after 20 s' 13:37:12 (bow walk
# 'pathmap blocked ahead 11111'), 2 s later his FMOVE firing spot lay in the hull - 'LCTRAP bot20 on foot inside Daihatsu' 13:37:18; bot45 left a craft at
# (981,1208) and 13:38:05 his OBJ walk led back into it (LCTRAP, then BOATJUMP) - [V code] the ROUTE memory lasts LCX_MEM_S 20 s. RULES [D] (switch beachleft):
#  BOARD  - crew.board_step ends a BOARD plan for a beached craft (naval.beached: a moored boat at its pier / spawn is not beached), the player's GET IN
#           excepted (counter board_end_beachleft); seat_here gives no seat in a beached craft;
#  STRAND - a man inside a beached craft whose bow walk stalls (the stranded test; ramp known down: twice as long) takes no driver seat - he jumps over a
#           gunwale (side_pick; his way-on side when it has land; the other side when his last jump there timed out) - counter ferry_beachleft_jump;
#           a man trapped inside still walks out (LCTRAP / the exit walk are unchanged);
#  LANE   - the bow exit point of a beached craft on no open dry walking cell -> the open dry one of the 5 lanes / 2 grown bow corners nearest his way on;
#  ROUTE  - a man on foot within LCX_NEAR_M of a beached craft at rest walks round its hull (exit_route, no LCX_MEM_S limit), and a walk target on its
#           hull (LCTRAP box) moves to the nearest open point of its box grown by LCX_PAD_M (counter ferry_beachleft_tgt).
BEACHLEFT_ON = _sw.flag("beachleft", True)
BL_LOG_N = 40
# s8t369 review BLRAMP (USER rule above: men trapped inside must still get out). FACTS [V code exit_step]: with BEACHLEFT no driver-seat takeover is
# left, so a man whose both gunwale jumps timed out (side_step 'keep'), or with no side at all (_bl_side None), stood in the closed hull for ever.
# RULE [D] (switch blramp): then he gets the old stranded takeover ONCE per craft (_blramp; ramp phase + abort = no trip, naval 'stranded man's
# takeover'), the ramp drops and he walks out (counter ferry_beachleft_ramp); both sides = a time-out of each within SJ_FLIP_S (_sjto). 0 = as before.
BL_RAMP_ON = _sw.flag("blramp", True)
# s8t369 BEACHSTOP (same USER rule / test). FACTS [V bf42brain.log]: 'FERRY trip 3 daihatsu run -> ramp ... BEACHED at depth 1.8 m, 16 m from the beach
# cell, 18.6 m/s' (trips 1-4, 7, 8, 14-16 the same: 17-20 m/s at the switch) - the craft slid up the sand to depth -0.1..-0.5 m. RULE [D] (switch
# beachstop): in the run phase, faster than BS_V with BS_LOOK_S of travel ahead of the bow shallower than BS_DEPTH_M while the hull and bow still float
# deeper -> throttle 0 (astern when faster than BS_BRAKE_V and that point is dry) - it coasts in and the ramp phase pushes it the last metres slowly.
BEACHSTOP_ON = _sw.flag("beachstop", True)
BS_V, BS_BRAKE_V, BS_LOOK_S, BS_DEPTH_M = 6.0, 12.0, 1.2, 0.8
NEAR_RUN_M = 150.0   # [D] v59z202 NEAR-SHORE RUN (naval.NEAR_LAND_M): a trip starting near land runs straight at its beach when that is within this
# v59z205 (USER 2026-11-28 18:23 Omaha: 'Bots however are still routinely not ejecting from their landing crafts despite the landing crafts being on
# shore'). FACTS [V bf42brain.log 18:24:56-18:25:16 + replay_20261128-182334 'j' Lcvp_Ramp]: bot49 was killed driving Lcvp_Omaha_3 in, the empty
# craft ran onto the beach, bot49 respawned INTO its driver seat 18:25:04, 'trip 7 START ... stranded boat - ramp down here', 'ramp input +1 held
# 2.5 s' - the ramp never moved (obj 1221: 87.5 deg = up all its life); RAMPMEM took trip 7's unload as 'ramp down', so every man spawned in pressed
# out into the closed hull ('no progress at the bow ... lz +4.1-4.2' up to 8 s, STUCKPOS 'clear to target True') and the stranded takeover was
# skipped. RULES [D]: a trip that STARTS in the ramp phase (a driver just spawned / sat down) holds the ramp RAMP_START_S; a trip's 'ramp down' is
# unproven until a man walks out past the bow (naval.note_ramp proven) - a man stuck at the bow RAMP_DOUBT_S with it unproven drops the memory
RAMP_START_S, RAMP_DOUBT_S = 4.5, 3.0
# s8t498 RAMPWAIT. FACTS [V Wake soak 2026-12-22 01:29-01:36, 12 Daihatsu landings]: where the ramp was believed, the first man walked out over the bow 2-5 s after 'trip N dropped
# it'; the other 4 were doubted after 3 s ('ramp NOT down after all') - a man walked out over the same bow 4, 4, 5 and 31 s after the drop: it was down each time, still
# folding out when the test ran. Five men jumped over the gunwales instead, bot57 needed 28 s more. RULE [D] (switch rampwait): within RAMP_OPEN_S of the drop, nobody out yet, a man
# waiting at the bow is not stuck: no doubt about the ramp, no gunwale jump, no takeover (the jump over the lip stays).
RAMPWAIT_ON, RAMP_OPEN_S = _sw.flag("rampwait", True), 6.0
LEG_DEPTH, LEG_FREE_M, STRAND_TRIP_S = 1.5, 20.0, 20.0   # [D] v59z194: route legs of a shore launch over water deeper than this (draft ~1.1 m) except the first m / a stranded takeover this fresh drops the ramp
TURN_ROOM_M, TURN_NEED_DEG, TRIP_CHECK_S, RUN_GRACE_S = 30.0, 90.0, 30.0, 6.0   # [D] v59z195 shore_plan: land within this on both sides = a channel, no room to turn / a first leg this far off the bow needs it / trip_possible cache / a direct run from rest is not 'still' this long
WANT_KEEP_S = 300.0   # [D] v59z196: a bot's 'boarded for this point' (want_cp) counts this long for the beach choice
# v59z197 FINE ROUTE. FACTS [V replay_20261128-111801 root 562 + sea.bin, session scratchpad rep_depth.py / seamap.py]: the player drove the Axis
# canal craft ItLcvp from its mooring (966,1584) along the canal and its east branch to (1232,1442) - 300 m in 25 s at 15 m/s - over sea.bin
# depth 7.9 m in the canal and 2.9-7.6 m in the branch (16-20 m of it deeper than 2 m), then took radiobunker / harbur; the brain logged 'FERRY
# ItLcvp at (966,1584) team 1: no trip possible (route crosses land / shallows ...)' 11:18:36 / 11:24:04 (s8t287 had judged the canal craft
# unable to make a trip - wrong). naval.route's 16 m safe grid (least depth per 16 m block, 2+ blocks of clearance) has no cell in a channel
# this narrow and the straight run crosses the canal's banks. RULE [D]: when the coarse route and the direct run both fail, a Dijkstra flood from
# the boat over the 4 m cells deeper than FINE_DEPTH (the first LEG_FREE_M over > 0.3 m), each step costing 1 + FINE_BANK_W x the share of
# shallower cells in its 5 x 5 block (keeps to the middle of a channel), inside the box of boat and point + FINE_BOX_M; the beach = the shore
# cell within FINE_BEACH_R of the point with the least walk to the point (straight, crossing no water) + FINE_BOAT_W (= 4.4 / 12.5 m/s, crew
# LC_FOOT_MS / LC_BOAT_MS) x the boat path, reached from a flooded cell within FINE_APP_M over water > 0.3 m; the boat follows the path by pure
# pursuit (aim at the farthest path point within FINE_LOOK_M on a straight line deeper than FINE_DEPTH), coasting while the aim is more than
# FINE_SLOW_DEG off the bow above FINE_SLOW_MS (throttle is -1 / 0 / +1), then runs to the beach; floods are cached FINE_KEEP_S per craft cell
FINE_DEPTH, FINE_BANK_W, FINE_BOX_M, FINE_BEACH_R, FINE_APP_M, FINE_BOAT_W = 1.5, 3.0, 150.0, 150.0, 16.0, 0.35
FINE_LOOK_M, FINE_SLOW_DEG, FINE_SLOW_MS, FINE_KEEP_S, FINE_WET_M = 24.0, 40.0, 9.0, 120.0, 8.0
FINE_TIGHT_SH, FINE_TIGHT_DEEP = 0.12, 5.0   # [D] a cell with this share of shallows around it that is itself shallower than this is no route cell (offline:
#   every fine route the model scraped or grounded on ran through the east branch's 12-16 m wide, 2.8-3.7 m deep stretch (1214-1222, 1454-1494),
#   shares 0.12-0.2, entered at speed from the basin; pure pursuit with a 12-24 m aim, a cross-track term (gain 0.5-2) and caps of 9-12 m/s all failed there)
FINE_TURN_LOOK_M, FINE_TURN_DEG = 48.0, 25.0  # [D] ... and the throttle is off above FINE_SLOW_MS when the path this far ahead lies this far off the bow (a bend)
FINE_NARROW_LOOK_M, FINE_NARROW_SH, FINE_NARROW_MS = 80.0, 0.12, 12.0   # [D] ... and above FINE_NARROW_MS when a path cell within this distance has this share of shallows around it (a narrow branch)
# (offline, session scratchpad test_canal.py: a point-mass boat turning at the game's measured rate - FERRY rows |steer| >= 0.8: 18 deg/s at 8-12 m/s,
# 25 at 12-16, coasting ~1 m/s^2 (scratchpad lcrate.py) - followed every fine path; without the narrow cap the Allied harbour Lcvp's 588 m route
# to axis_BASE ran aground at 16 m/s where the canal's east branch narrows to 12-16 m (1224,1484))
# s8t361 ORBIT (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39:30-21:41:16 FERRY trip 1, 21:43:23-21:46:35 FERRY trip 9]:
# Daihatsu trip 1 (approach (1181,516), beach (1322,634), route 1 pt) ran 'steer +1.00 thr +1' at 15-17 m/s, rate +11.4..+13.5 deg/s for 106 s
# on a ~76 m circle whose centre lay ~36 m from the approach - never nearer than ~41 m (arrival needed 25 m); its 3 passengers died in the boat
# (VANISH 21:39:42-45); trip 9 (approach (1640,904), beach (1470,830)) circled ~22 m off its approach for 187 s, 'transit -> unload after 289.4 s:
# trip time limit 300 s at depth 44.6', its men swam 50-60 s; trip 6 the same at depth 4.1. Turning radius = speed / yaw rate = 16 m/s / 12 deg/s
# = 76 m; trip 34 (21:48:31-34) turned -11.4..-11.8 deg/s at 8.2-8.4 m/s = 41 m - the yaw rate holds as the craft slows, a slower craft turns
# tighter. crew.ctl_drive sends the throttle as '%.0f': 0.3 = coast (the brain still counts the throttle on: ship avoidance / stuck rules run).
# RULE [D]: coarse transit (the fine route keeps _fine_ctl): R = speed / full-rudder yaw rate (measured while the rudder is
# hard over, else the craft type's learned rate, else ORB_YAW_DEF); a route point is reached when the craft passed it abeam within ORB_ABEAM_M
# or it lies inside the turning circle on its side within R + ORB_PAD_M (the approach only when the straight run from here to the beach stays
# over water - run_ok 0.3 m; a middle point only when the leg to the next point is deep); a reached approach stays reached until the run (the
# align step no longer falls back to steering at it); throttle ORB_THR above ORB_SLOW_MS while the target lies within ORB_SLOW_R x R and more
# than ORB_SLOW_DEG off the bow or inside the turning circle (transit, align step, run); more than ORB_TURN_DEG of heading change near one target
# (within max(ORB_NEAR_M, ORB_SLOW_R x R)) = a circle -> the next route point, for the approach the run (the beach, or a shore cell within
# ORB_SHORE_R of it when the straight run crosses land; counter ferry_orbit_break); at TRIP_MAX_S in water deeper than ORB_DEEP_M a LAST RUN of
# at most ORB_LAST_S to the nearest shore cell within ORB_LAST_M the craft can run straight to, then the unload (was: unload at sea) (switch ferryorbit)
FERRYORBIT_ON = _sw.flag("ferryorbit", True)
ORB_YAW_DEF, ORB_RATE_MIN, ORB_SPD_MIN, ORB_R_MIN = 12.0, 3.0, 4.0, 15.0   # [D] deg/s default (Daihatsu [V]), measured-rate floor, speed floor, m
ORB_HOLD_S = 1.5   # [D] the measured yaw rate counts after the rudder was hard over the same way this long (the rate is a lagging average)
ORB_PAD_M, ORB_ABEAM_M = 10.0, 60.0
ORB_SLOW_DEG, ORB_SLOW_R, ORB_SLOW_MS, ORB_THR = 60.0, 2.2, 8.0, 0.3
ORB_TURN_DEG, ORB_NEAR_M, ORB_SHORE_R, ORB_SHORE_N = 400.0, 150.0, 150.0, 80
ORB_DEEP_M, ORB_LAST_S, ORB_LAST_M, ORB_LOG_N = 2.0, 60.0, 800.0, 40
# s8t361 ORBIT REVIEW (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:48:25-28 FERRY trip 34: 'spd 16.0 rate -10.7' ->
# 'spd 4.5 rate -34.1 steer -1.00' at (451,1483) beside the Shokaku = a hull contact; reviewer probe rv_reef.py on the real Wake sea.bin over
# the round-2 FERRY transit poses: 127 poses count as 'approach reached', 26 of them have no straight run by the 1.8 m / 25 m test the beach was
# picked with (least depth 1.66-1.80 m; Daihatsu keel_y -1.62)]. RULE [D]: the learned full-rudder yaw rate takes samples clamped to
# ORB_RATE_MAX, weighted by time (alpha = 1 - exp(-dt / ORB_LEARN_TAU), dt <= 0.5 s), none while the speed fell more than ORB_DROP_MS in the
# last second (a collision; ferry_orbit_rate_skip); an early 'reached' approach and a circle break's run to the beach need the deep run
# (RUN_DEPTH / RUN_FREE_M) - the 0.3 m / 8 m run only when the beach's own approach fails the deep test too (a pass-2 beach;
# ferry_orbit_shallow_run), the circle break's shore cell is looked for by the deep run first; at the trip time limit a craft already running
# straight (0.3 m / 8 m) at its beach within ORB_LAST_M keeps that beach for the LAST RUN (ferry_orbit_lastrun_keep) (switch ferryorbit)
ORB_RATE_MAX, ORB_DROP_MS, ORB_LEARN_TAU, ORB_LEARN_DT = 30.0, 3.0, 2.0, 0.5
# s8t361 GUN-AWARE BEACHES (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39:28 SHIPGUNS, 21:39:39-21:41:26 FERRY trip 2]:
# 'SHIPGUNS team 1: 6 hostile coastal guns (1117,747) ... MANNED, (1346,765) ... MANNED' (reach ~950 m, arcs -90..90); trip 2 from the Hatsuzuki
# at (1085,375) for ALLIES_north_village (beach (1090,1262), ~890 m straight) took a 10-point route of ~2 km round the east coast past The_Airfield
# and North Base and was abandoned at 33.4 % hull at (1422,1329); trips 1 / 3 / 10 bailed at 30-34 % too; pick_beach scored only the walk to the
# point + 0.3 x the straight distance. RULE [D]: trips from a ship / at sea (shore launches keep shore_plan): the chosen
# beach's sea route (naval.route to the approach + the run) is measured and sampled every FG_STEP_M against the MANNED hostile coastal guns of
# naval.shore_guns (naval.gun_sees: arc, reach, terrain) and the known crewed enemy ships (naval.known_enemy_ships, within FG_SHIP_M):
# exposure = gun weight x seconds at FG_BOAT_MS; a route over FG_DETOUR x the straight distance (and FG_DETOUR_MIN_M longer) or any exposure
# looks at up to FG_ALT_N other shore cells for the SAME point (each FG_EXCL_M from those tried, at most FG_ALT_WALK_M farther from the point
# than the first choice); a detour is dropped when another beach has
# none; then the least walk + BOAT_W x straight + FG_ROUTE_W x the extra route + FG_EXPO_M x exposure; no new search after FG_BUDGET_S; the
# chosen route is kept for the trip (no second naval.route) (switch ferryguns)
FERRYGUNS_ON = _sw.flag("ferryguns", True)
FG_DETOUR, FG_DETOUR_MIN_M, FG_ALT_N, FG_EXCL_M = 2.0, 200.0, 3, 90.0
FG_STEP_M, FG_BOAT_MS, FG_SHIP_M, FG_HOT_W = 32.0, 15.0, 600.0, 3   # FG_HOT_W = naval.GUN_HOT_W (a manned gun's weight; read from naval when it imports)
FG_ROUTE_W, FG_EXPO_M, FG_BUDGET_S, FG_LOG_N = 0.35, 4.4, 0.08, 40   # FG_ROUTE_W = FINE_BOAT_W (boat m -> walk m); FG_EXPO_M = walk m per weight x s
FG_ALT_WALK_M = 250.0   # [D] an alternative lies at most this much farther from the point than the first choice (offline: without it the gun cost landed
#   a trip 510 m from its point, beside another point)
# s8t361 DODGE (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:46:48-21:47:09 FERRY trip 29, 21:44:14-21:44:36 FERRY trip 16]:
# trip 29 (Shokaku, for ALLIES_north_village, beach (978,1210)) 'dodged Shokaku 4x - new beach (1322,1258)' = North Base; trip 16 for
# ALLIES_southbase 'dodged Shokaku 4x - new beach (1090,1262)' = North Village; the carrier's boats leave 'clear' after 0.0 s (the test measures
# from the hull centre) and their own carrier's hull was then dodged. RULE [D]: the own ship and the team's ships are not avoided for the
# first FD_FREE_M a trip travels after the clear phase (narrowed by the DODGE REVIEW below: only while the bow line heads out of the hull box);
# a re-pick after AVOID_REPICK_N dodges lands for the same point (only the shore cell / approach may change) (switch ferrydodge)
FERRYDODGE_ON = _sw.flag("ferrydodge", True)
FD_FREE_M = 60.0
# s8t362 TRIPLABEL (USER 2026-12-07 Wake / Iwo / Stalingrad test: 'fix all 4'). FACTS [V logs/bf42brain_20261207_185628_prev.log.gz 18:50:25
# .. 18:55:36]: 8 Wake trips 'FERRYTEST trip N FAIL daihatsu team 1 from None: driver left the seat (out); load 0 s crew 0 ... beached depth 0.57
# ... total 2 s, last phase ramp' - a man sat down in a Daihatsu already lying on the beach and got out; no trip was ever run, yet 8 of 22 trips
# read FAIL. [V Stalingrad 19:20:55 'trip 2 FAIL ... driver left the seat (out)' -> 19:21:04 'DECKSPAWN bot30 ... spawned' = he was shot; Iwo
# 18:57:39 trip 2 'out' -> 18:57:45 CENSUS 'bot3 swim 5 s' = alive in the sea]: 'out' mixed the shot, the swimming and the beached. RULE [D]:
# (1) a driver who leaves a craft lying at <= TL_BEACH_D m (beached / ramp phase, or a trip with no load and no detach) is 'BEACHED', not FAIL
# (counter ferrytest_trip_beached); (2) a driver gone mid-trip is judged TL_WAIT_S later: row gone / new soldier = 'dead', still a row = 'out'
# + 'swimming' when he stands in deep water (switch triplabel; 0 = as before)
TRIPLABEL_ON = _sw.flag("triplabel", True)
# s8t362 STRANDBURN (same test). FACTS [V logs/bf42brain_20261207_190223_prev.log.gz 18:59:09 'SEATEXIT bot18 leaves 0x1C44E28C - vehicle health
# 33.3 % (burning below 34 %)' -> he fell inside the Lcvp's hull, took its driver seat by the LCEXIT stranded takeover ('takes the driver seat to drop
# the ramp') - not a BOARD plan, so the s8t361 BURNHP no-boarding check never ran - and '18:59:20 SEATEXIT bot18 leaves 0x1C4DE4F8 - vehicle health
# 16.4 %' threw him out again]. RULE [D]: no stranded driver-seat takeover of a burning craft (crew.burning); the exit walk / jump carries on
# (switch strandburn; 0 = as before)
STRANDBURN_ON = _sw.flag("strandburn", True)
TL_BEACH_D, TL_WAIT_S = 2.5, 3.0   # [D] craft hull depth that counts as lying on the beach / wait before the dead-or-out verdict
# s8t361 DODGE REVIEW (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:44:13 / 21:46:47 'FERRY ... trip 16 / 29 detach pos
# (349,1443) hd 39', trips 4 / 13 / 20 '(361,1429) hd 59'; Maps/Wake/naval.json Shokaku extent x -21.2..21.0, z -133.8..134.4; carrier (446,1516)
# hd ~49]: the Shokaku's Daihatsu davits lie alongside the stern at ship-local (-8.5, -121) / (+9.9, -121) - INSIDE the hull box, 118 m from the
# centre, so 'clear -> transit after 0.0 s'; the old rule ('hull 0 m ahead - turn port / starboard', full rudder away from the centre until no
# bow-line sample is in the box) took them up the ship's side with no contact in the log; skipping the own ship outright (the first DODGE rule)
# let a boat bound for a starboard target turn across the carrier's keel line 45-55 m inside the stern end (reviewer probe rv_dodge_ram.py:
# local x -6.6 / -1.6 / +6.8 at z -101 / -91 / -80); a 60 m window measured from the clear point re-opened when a boat came back near it.
# RULE [D]: in the free window (latched shut once the boat is FD_FREE_M from the clear point) an own / team ship is still checked while the boat
# lies alongside it (ship-local z inside the extent, |x| >= FD_IN_M): dodged when a bow-line sample inside the box (+ SHIP_CLEAR_M) lies FD_IN_M
# nearer the keel line than the boat or across it, or when the whole look stays in the box (near-parallel: the hull may widen forward); not
# dodged (ferry_dodge_own_skip) when the bow line leaves the box without closing on the keel line; the turn is away from the nearest keel point
# (ship-local x 0 at the boat's z), not the centre (ferry_dodge_own_close); a boat beyond the hull's ends keeps the old test (switch ferrydodge)
FD_IN_M = 2.0

class Ferry:
    def __init__(self, ctx, naval, here, level):
        self.ctx, self.nv, self.crew, self.veh = ctx, naval, naval.crew, naval.veh
        self.st = {}; self.unload = {}; self.exiting = {}; self.trips = []; self.ntrip = 0; self.sum_t = 0.0; self.ashore = {}; self.loads = []
        self.nogo = {}   # v59z194: craft root -> time its shore trip found no beach / no water route (_no_trip; crew.shore_craft skips it)
        self._tp = {}; self._tp_log = {}   # v59z195: (craft root, team) -> (time, trip possible) (trip_possible) / root -> last log time
        self._te = {}; self.want = {}   # v59z196: (craft root, team, point) -> (time, trip_eta) / craft root -> {bot: (point it boarded for, time)} (want_cp)
        self.shore = None
        try:
            import numpy as np
            s = naval.sea
            if s is not None:
                land = s <= 0.0; nb = np.zeros_like(land)
                nb[1:, :] |= land[:-1, :]; nb[:-1, :] |= land[1:, :]; nb[:, 1:] |= land[:, :-1]; nb[:, :-1] |= land[:, 1:]
                jj, ii = np.where((s > 0.0) & (s <= SHORE_MAX) & nb)
                self.shore = np.stack([(ii + 0.5) * naval.cell, (jj + 0.5) * naval.cell], 1).astype("f4") if len(ii) else None
        except Exception as e: ctx.log(f"FERRY shore cells failed {e!r}")
        self.test = self.load_test(here, level)
        # v59z53e (USER s8t102 screenshot: 'All of these bots landing to the south of the beach got stuck'. FACT [V s8t102 log]: US men landed at
        # (890,778) for BigBASE stood 2.5-2.7 m above the heightmap (a cliff mesh the walking map does not know: those cells are open there) and moved
        # 0.2 m per 1.5 s for 60-80 s; STUCKPOS cluster (870,750) 41 lines, (840,810) 20): each landing is checked BEACH_EVAL_S after the men got out -
        # most of them still within BEACH_STUCK_R of the beach -> that beach is BAD (no landing within BAD_BEACH_R of it), remembered per map in
        # Maps/<level>/ferry_learn.json (learning across matches) [D]
        # v59z54b (overnight s8t105 FACT [V ferry_learn.json, rounds.jsonl]: 32 beaches marked bad after 17 rounds - every sandBase beach included
        # (786,1098) (790,1038) (786,1146); round 17 sent all 7 landings to Suribachi (TopBASE beaches), ferry_bad_beach_skip 239, the US never took
        # sandBase in rounds 16-17: men pinned by fire on the main beach counted as 'stuck'): a beach keeps bad AND good landings (Maps/<level>/
        # ferry_learn.json 'beaches' [x, z, bad, good]); only men NOT fighting (no fight plan) and not moving on (move stucks, or no plan / OBJ) count
        # as stuck; a beach is avoided when bad >= BAD_MIN and bad > BAD_RATIO x good [D]. The old 'bad_beaches' list is dropped.
        self.watch = []; self.beaches = []; self.lpath = os.path.join(here, "Maps", level, "ferry_learn.json")
        try:
            import json as _js
            self.beaches = [list(q) for q in (_js.load(open(self.lpath)).get("beaches") or []) if len(q) == 4]
        except (OSError, ValueError): self.beaches = []
        ctx.log(f"FERRY on: shore cells {0 if self.shore is None else len(self.shore)}, test {self.test or 'off'}, beach records {len(self.beaches)}, avoided {len(self.bad)}")
    @property
    def bad(self):
        """beaches avoided now: bad >= BAD_MIN and bad > BAD_RATIO x good"""
        return [(q[0], q[1]) for q in self.beaches if q[2] >= BAD_MIN and q[2] > BAD_RATIO * q[3]]
    def _note_beach(self, bx, bz, bad):
        rec = next((q for q in self.beaches if math.hypot(q[0] - bx, q[1] - bz) < BAD_BEACH_R * 0.5), None)
        if rec is None: rec = [round(bx, 1), round(bz, 1), 0, 0]; self.beaches.append(rec)
        rec[2 if bad else 3] += 1; self._save_learn(); return rec
    def _save_learn(self):
        try:
            import json as _js
            tmp = self.lpath + ".tmp"; _js.dump({"beaches": self.beaches, "note": "v59z54b [x, z, bad landings, good landings]"}, open(tmp, "w"), indent=1); os.replace(tmp, self.lpath)
        except OSError as e: self.ctx.log(f"FERRY learn save failed {e!r}")
    def load_test(self, here, level):
        """ferrytest.txt: 'level <key>', 'boats <n>' (landing craft per team the test fills first). Off when missing / empty / another level."""
        try: rows = _sw.rows("ferrytest")
        except OSError: return None
        if not rows: return None
        lv = [r[1] for r in rows if r[0].lower() == "level" and len(r) > 1]
        if lv and lv[0].lower() != str(level).lower(): return None
        t = dict(boats=2)
        for r in rows:
            if r[0].lower() == "boats" and len(r) > 1: t["boats"] = int(r[1])
        return t
    # ------------------------------------------------------------------ beach choice
    def target_cp(self, t, x, z):
        cpd = self.crew.cp_list() or {}; own = self.crew.cps.owner if self.crew.cps is not None else {}
        cap = getattr(self.crew, "capturable", None)
        only_ = getattr(self.ctx, "cp_only", None) or {}   # v59z41
        foe = [(n, c) for n, c in cpd.items() if own.get(n) != t and (cap is None or n in cap) and only_.get(n) in (None, 0, t)]
        pool = foe or list(cpd.items())
        if not pool: return None, None
        n, c = min(pool, key=lambda nc: math.hypot(nc[1][0] - x, nc[1][1] - z))
        return n, (c[0], c[1])
    def run_ok(self, a, b, deep=None, free=None):
        """straight run a -> b stays in water deeper than RUN_DEPTH except the last RUN_FREE_M (v59z14 s8t43 FACT: Daihatsu trip 3 ran onto a 0.5 m reef
        112 m short of its beach cell while turning, heading 119 vs the objective behind it - its men left onto the boat floor and stayed)"""
        L = math.hypot(b[0] - a[0], b[1] - a[1]); k = max(1, int(L / 4.0))
        for q in range(k):
            x = a[0] + (b[0] - a[0]) * q / k; z = a[1] + (b[1] - a[1]) * q / k
            if L * (1 - q / k) > (RUN_FREE_M if free is None else free) and self.nv.depth(x, z) <= (RUN_DEPTH if deep is None else deep): return False   # v59z14: was > 0.3 m except the last 8 m
        return True
    def want_cp(self, root, i, cp, now, timed=False):
        """v59z196: bot i set off to board craft root for point cp (crew.want_board, shore craft) - pick_beach lands where the men aboard wanted to go;
        timed = it chose the craft by crew.shore_craft's time rule (naval BOATHOLD then holds at most naval.TIMED_HOLD_S)"""
        if cp: self.want.setdefault(root, {})[i] = (cp, now, bool(timed))
    def timed_crew(self, W, now):
        """v59z196 -> True when a bot aboard W boarded it by the time rule (want_cp timed, within WANT_KEEP_S)"""
        w_ = self.want.get(W["root"]) or {}
        for j in W.get("crew") or []:
            q = w_.get(j)
            if q is not None and len(q) > 2 and q[2] and now - q[1] < WANT_KEEP_S: return True
        return False
    def crew_want(self, W, now):
        """v59z196 -> (point, (x, z)) most of the bots aboard W boarded it for (want_cp, within WANT_KEEP_S), else None"""
        w_ = self.want.get(W["root"]) or {}; cpd_ = self.crew.cp_list() or {}; n_ = {}
        for j in W.get("crew") or []:
            q = w_.get(j)
            if q is not None and now - q[1] < WANT_KEEP_S and q[0] in cpd_: n_[q[0]] = n_.get(q[0], 0) + 1
        if not n_: return None
        cp = max(n_, key=lambda k: n_[k]); return cp, (cpd_[cp][0], cpd_[cp][1])
    def beach_target(self, W, t, cp=None, now=None):
        """v59z197 (split from pick_beach) -> (point, (x, z)) a trip of W for team t lands for: cp; else the point the men aboard boarded the craft
        for (crew_want), else their squads' task, else the nearest point not ours. s8t361 BEACHHEAD: with no cp, the commander's landing objective
        (commander.beachhead_cp - a team that holds no point and lands from ships / craft) comes first"""
        n, c = self.target_cp(t, W["x"], W["z"])
        cpd0_ = self.crew.cp_list() or {}
        # s8t361 BEACHHEAD (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39:29-21:50:11 FERRY 'clear -> transit ... for CP']: the
        # Japanese trips 1-35 landed for all 5 points (north village 7, The_Beach 6, north base 5, airfield 4, southbase 2) - each boat followed the
        # task of its men's squads. RULE [D]: a trip with no point given lands for the team's beachhead while it has one (no point held, landing
        # from ships / craft; rule at commander.BEACHHEAD_ON); a given cp (trip_eta, the gun / dodge re-picks) is kept as before (switch beachhead)
        cm0_ = getattr(self.ctx, "cmd", None) if cp is None else None; bh_ = None
        if cm0_ is not None and hasattr(cm0_, "beachhead_cp"):
            try:
                try: bh_ = cm0_.beachhead_cp(t, W)   # s8t369 BHSPLIT (rule at commander.BHSPLIT_ON): the craft's own ship may land its first wave elsewhere
                except TypeError: bh_ = cm0_.beachhead_cp(t)   # (a commander without the craft argument)
            except Exception as e:
                bh_ = None; self.ctx.inc("ferry_beach_bh_exc")
                if self.ctx.rn("ferry_beach_bh_exc") <= 3: self.ctx.log(f"FERRY beachhead target failed {e!r}")
        if bh_ is not None and bh_ in cpd0_:
            self.ctx.inc("ferry_beach_bh"); return bh_, (cpd0_[bh_][0], cpd0_[bh_][1])
        wn_ = None if cp is not None else self.crew_want(W, time.time() if now is None else now)
        if cp is not None and cp in cpd0_: n, c = cp, (cpd0_[cp][0], cpd0_[cp][1])
        elif wn_ is not None: n, c = wn_; self.ctx.inc("ferry_beach_want")
        cm = getattr(self.ctx, "cmd", None) if (cp is None and wn_ is None) else None   # the point most of the men aboard are tasked with by their squads
        if cm is not None:
            try:
                tn = cm.task_of_bots([j for j in (W.get("crew") or []) if j != "H"]); cpd_ = self.crew.cp_list() or {}
                if tn in cpd_: n, c = tn, (cpd_[tn][0], cpd_[tn][1]); self.ctx.inc("ferry_beach_squad")
            except Exception as e: self.ctx.inc("ferry_squad_exc"); self.ctx.log(f"FERRY squad target failed {e!r}")
        return n, c
    def pick_beach(self, W, t, cp=None, now=None, excl=None):
        """_pick_beach (below) and s8t506 REEFCOST (rule at REEFCOST_ON)"""
        r_ = self._pick_beach(W, t, cp, now, excl)
        if not REEFCOST_ON or r_ is None or r_.get("deep"): return r_
        try: return self.reef_better(W, r_, r_.get("cpos") or (W["x"], W["z"]), excl)
        except Exception as e_:
            self.ctx.inc("ferry_reef_exc")
            if self.ctx.rn("ferry_reef_exc") <= 3: self.ctx.log(f"FERRYREEF failed {e_!r} - the old choice")
            return r_
    def _ground_m(self, sp, b, kd):
        """s8t506 REEFCOST -> how far from b the straight run sp -> b first meets water of kd m or less (0 = never)"""
        L = math.hypot(b[0] - sp[0], b[1] - sp[1]); k = max(1, int(L / 4.0))
        for q in range(k):
            if self.nv.depth(sp[0] + (b[0] - sp[0]) * q / k, sp[1] + (b[1] - sp[1]) * q / k) <= kd: return L * (1 - q / k)
        return 0.0
    def _sea_part(self, W):
        """s8t506 REEFCOST -> f(x, z): True when craft W can sail from where it is to there (naval.route's grid and steps, by connected parts)"""
        nv = self.nv; g = nv.safe_grid(nv.need(W), nv.pad_cells(W)); s = nv.safe_point(W, W["x"], W["z"])
        if g is None: return lambda x, z: True
        if s is None: return lambda x, z: False
        import numpy as np
        from scipy import ndimage
        k = (int(math.ceil(nv.need(W))), nv.pad_cells(W)); C_ = self.__dict__.setdefault("_seapart", {})
        if k not in C_ or C_[k][0] is not g[0]: C_[k] = (g[0], ndimage.label(g[0], np.ones((3, 3), int))[0])
        lab, c, n = C_[k][1], g[1], g[2]
        def at(x, z): return int(lab[max(0, min(n - 1, int(z / c))), max(0, min(n - 1, int(x / c)))])
        l_ = at(*s); return lambda x, z: l_ > 0 and at(x, z) == l_
    def reef_better(self, W, r0, ref, excl=None, walk=True):
        """s8t506 REEFCOST (rule at REEFCOST_ON) -> r0, or a beach whose way by boat, through the shallows and on foot is REEF_GAIN_M shorter; the dict carries 'ground' (m from the beach where the craft grounds)"""
        nv = self.nv
        if not REEFCOST_ON or nv.sea is None or self.shore is None: return r0
        kd = max(REEF_M, 0.1 - ((nv.sd(W) or {}).get("keel_y") or 0.0)); sails = self._sea_part(W); g0 = self._ground_m(r0["app"], r0["beach"], kd); ok0 = sails(*r0["app"]); r0["ground"] = g0
        if g0 <= REEF_OK_M and ok0: return r0
        import numpy as np
        def cost(b, g): return math.hypot(b[0] - ref[0], b[1] - ref[1]) + BOAT_W * math.hypot(b[0] - W["x"], b[1] - W["z"]) + REEF_W * max(0.0, g - RUN_FREE_M)
        c0 = cost(r0["beach"], g0) + (0.0 if ok0 else REEF_NOROUTE_M); sh = self.shore; c = nv.cell; D = nv.sea; n = r0.get("cp")
        sc = np.hypot(sh[:, 0] - ref[0], sh[:, 1] - ref[1]) + BOAT_W * np.hypot(sh[:, 0] - W["x"], sh[:, 1] - W["z"]); o = np.argsort(sc)[:REEF_N]; bx, bz, sc = sh[o, 0], sh[o, 1], sc[o]; s = np.arange(8.0, 400.0, 8.0); C = []
        for ux, uz in ((W["x"] - bx, W["z"] - bz), (bx - ref[0], bz - ref[1])):   # (the two directions of _pick)
            L = np.maximum(np.hypot(ux, uz), 1.0); ux, uz = ux / L, uz / L; X = bx[:, None] + ux[:, None] * s; Z = bz[:, None] + uz[:, None] * s; i, j = (X / c).astype(int), (Z / c).astype(int)
            in_ = (X >= 0) & (Z >= 0) & (i < D.shape[1]) & (j < D.shape[0]); H = np.where(in_, D[np.clip(j, 0, D.shape[0] - 1), np.clip(i, 0, D.shape[1] - 1)], -99.0)
            dp = H >= APPROACH_DEPTH + 1.0; a = dp.argmax(1); low = (H <= kd) & (np.arange(len(s))[None, :] < a[:, None]); g = np.where(low.any(1), s[len(s) - 1 - low[:, ::-1].argmax(1)], 0.0)
            q = sc + REEF_W * np.maximum(0.0, g - RUN_FREE_M); q[~dp.any(1)] = np.inf
            C += [(float(q[m]), int(m), float(X[m, a[m]]), float(Z[m, a[m]]), float(ux[m]), float(uz[m])) for m in np.nonzero(q < c0 - REEF_GAIN_M)[0]]
        taken = [q_["beach"]["beach"] for r_, q_ in self.st.items() if r_ != W["root"] and q_.get("beach")] + [(v["x"], v["z"]) for v in self.veh.v.values() if v.get("vtype") == "VTLcvp" and v["root"] != W["root"] and nv.depth(v["x"], v["z"]) < 2.5]
        walk = walk and n is not None and self._walk_maps() is not None; self._wdesc = WALK_DESC_N; self._wforce = 24; C.sort(); best = None
        for q, m, ax, az, ux, uz in C[:REEF_TRY_N]:
            b = (float(bx[m]), float(bz[m]))
            if best is not None and q >= best[0]: break
            if any(math.hypot(b[0] - p[0], b[1] - p[1]) < BEACH_SEP2 for p in taken) or any(math.hypot(b[0] - p[0], b[1] - p[1]) < FG_EXCL_M for p in excl or ()) or any(math.hypot(b[0] - p[0], b[1] - p[1]) < BAD_BEACH_R for p in self.bad): continue
            sp = nv.safe_point(W, ax, az)
            if sp is None or not sails(*sp): self.ctx.inc("ferry_reef_noroute"); continue
            g = self._ground_m(sp, b, kd); q = cost(b, g)
            if q >= (best[0] if best is not None else c0 - REEF_GAIN_M) or self._near_hull(sp, W) or not self.gentle(b[0], b[1], -ux, -uz) or (walk and not self.walk_in(b[0], b[1], n)): continue
            best = (q, dict(r0, beach=b, app=sp, ground=g))
        if best is None: self.ctx.inc("ferry_reef_keep"); return r0
        self.ctx.inc("ferry_reef_better"); r_ = best[1]; r_.pop("route", None)
        if self.ctx.rn("ferry_reef_better") <= 40:
            self.ctx.log(f"FERRYREEF {W.get('name')} at ({W['x']:.0f},{W['z']:.0f}) for {n}: beach ({r0['beach'][0]:.0f},{r0['beach'][1]:.0f}) grounds {g0:.0f} m out{'' if ok0 else ', no sea route'} -> ({r_['beach'][0]:.0f},{r_['beach'][1]:.0f}), "
                         f"{math.hypot(r_['beach'][0] - ref[0], r_['beach'][1] - ref[1]):.0f} m from the point, grounds {r_['ground']:.0f} m out")
        return r_
    def _pick_beach(self, W, t, cp=None, now=None, excl=None):
        """-> dict(cp, beach (x, z), app (x, z)) or None. v59z196: cp = land for this point (trip_eta); else the point the men aboard boarded
        the craft for (crew_want), else their squads' task, else the nearest point not ours. s8t361 excl = [(x, z)] beaches already tried
        (ferryguns): no shore cell within FG_EXCL_M of them; such a search never marks the walk caches nor falls back to the no-walk choice"""
        if self.shore is None: return None
        import numpy as np
        n, c = self.beach_target(W, t, cp, now)   # v59z39 (USER s8t73: 'If you want to flank, the landing craft should land closer to where they want to go') - the squads' task (brainlib/commander.py) when no point / want
        ref = c if c is not None else (W["x"], W["z"])
        sc = np.sqrt((self.shore[:, 0] - ref[0]) ** 2 + (self.shore[:, 1] - ref[1]) ** 2) + BOAT_W * np.sqrt((self.shore[:, 0] - W["x"]) ** 2 + (self.shore[:, 1] - W["z"]) ** 2)
        taken = [q["beach"]["beach"] for r_, q in self.st.items() if r_ != W["root"] and q.get("beach")]   # v59z12 USER s8t41: boats must not land on top of each other
        taken += [(v["x"], v["z"]) for v in self.veh.v.values() if v.get("vtype") == "VTLcvp" and v["root"] != W["root"] and self.nv.depth(v["x"], v["z"]) < 2.5]   # + boats already left on the beach
        if DEEPHULL_ON and not excl and (not MENBOAT_ON or self.crew._deck_mates({}, W)):   # s8t454 DEEPHULL, s8t506 MENBOAT
            dp_ = self._deep_plan(W, n, ref, taken)
            if dp_ is not None: self.ctx.inc("ferry_deephull"); dp_["cpos"] = c; return dp_
        order = np.argsort(sc)[:200]
        # v59z219 (USER 2026-12-01 Mimoyecques pic 1, facts at brainlib/pocket.py): trips to (1250,974) / (1338,978) - outside the walking map, no way on
        # foot to any point: beaches a man can walk on from first (walk_in), at BEACH_SEP, or BEACH_SEP2 when that lands clearly nearer; the old list only
        # when none passes
        if n is not None and self._walk_maps() is not None:
            self._wdesc = WALK_DESC_N; self._wforce = 24; best_ = None; wk_ = (n, int(W["x"] // 64), int(W["z"] // 64))
            for sep_ in (() if wk_ in self._wnone else (BEACH_SEP, BEACH_SEP2, BEACH_SEP3) if taken else (BEACH_SEP,)):
                if sep_ == BEACH_SEP3 and best_ is not None: break   # (hull to hull only when nothing else has a way on)
                for deep_, free_ in ((None, None), (0.3, 8.0)):
                    r_ = self._pick(W, order, taken, ref, n, c, deep_, free_, sep_, True, None if best_ is None else (sc, best_[0] - SEP2_GAIN_M), excl)
                    if r_ is not None:
                        s_ = math.hypot(r_["beach"][0] - ref[0], r_["beach"][1] - ref[1]) + BOAT_W * math.hypot(r_["beach"][0] - W["x"], r_["beach"][1] - W["z"])
                        if best_ is None or s_ < best_[0] - SEP2_GAIN_M: best_ = (s_, r_, deep_, sep_)
                        break
            if best_ is not None:
                if best_[2] is not None: self.ctx.inc("ferry_beach_pass2")
                if best_[3] != BEACH_SEP: self.ctx.inc("ferry_beach_sep2")
                return best_[1]
            if excl: return None   # s8t361 ferryguns: an alternative search leaves the walk caches and the no-walk fallback alone
            if wk_ not in self._wnone: self.ctx.inc("ferry_beach_nowalk_all")
            self._wnone[wk_] = True   # (cleared with the walking maps, WALK_KEEP_S)
            if cp is None:   # no beach with a way on foot to that point: the nearest other point to take that has one, before the old choice
                own_ = self.crew.cps.owner if self.crew.cps is not None else {}; cap_ = getattr(self.crew, "capturable", None); only_ = getattr(self.ctx, "cp_only", None) or {}
                oth_ = sorted((math.hypot(c_[0] - W["x"], c_[1] - W["z"]), n_, (c_[0], c_[1])) for n_, c_ in (self.crew.cp_list() or {}).items()
                              if n_ != n and own_.get(n_) != t and (cap_ is None or n_ in cap_) and only_.get(n_) in (None, 0, t))
                for _, n2, c2 in oth_[:4]:
                    k2 = (n2, wk_[1], wk_[2])
                    if k2 in self._wnone: continue
                    sc2 = np.sqrt((self.shore[:, 0] - c2[0]) ** 2 + (self.shore[:, 1] - c2[1]) ** 2) + BOAT_W * np.sqrt((self.shore[:, 0] - W["x"]) ** 2 + (self.shore[:, 1] - W["z"]) ** 2)
                    o2 = np.argsort(sc2)[:120]
                    for deep_, free_ in ((None, None), (0.3, 8.0)):
                        r_ = self._pick(W, o2, taken, c2, n2, c2, deep_, free_, BEACH_SEP2, True)
                        if r_ is not None: self.ctx.inc("ferry_beach_other_cp"); return r_
                    self._wnone[k2] = True
            if self.ctx.rn("ferry_beach_nowalk_all") <= 10: self.ctx.log(f"FERRY {W.get('name')} at ({W['x']:.0f},{W['z']:.0f}): no beach with a way on foot to {n} - the old choice")
        # v59z15 (s8t44 FACT: 6 of 9 trips 'NO BEACH found' with the 1.8 m run rule -> the men were let out in the open sea): pass 1 the deep run,
        # pass 2 the s8t41-43 rule (water > 0.3 m except the last 8 m)
        for deep_, free_ in ((None, None), (0.3, 8.0)):
            r_ = self._pick(W, order, taken, ref, n, c, deep_, free_, excl=excl)
            if r_ is not None:
                if deep_ is not None: self.ctx.inc("ferry_beach_pass2")
                return r_
        return None
    def _walk_maps(self):
        """v59z219 -> (numpy open-dry-land mask, {point: field array}) of the live walking map (rebuilt every WALK_KEEP_S), None without a map"""
        nav = self.crew.nav
        if nav is None or not getattr(nav, "field", None) or not hasattr(nav, "_k"): return None
        c_ = self.__dict__.get("_wmap"); now = time.time(); ver = (getattr(nav, "fields_ver", 0), getattr(nav, "clean_n", 0))
        if c_ is not None and now - c_[0] < WALK_KEEP_S and c_[1] == ver: return c_[2]
        try:
            import numpy as np
            w, h = nav.w, nav.h
            ok = np.frombuffer(bytes(nav.grid), "u1").reshape(h, w) == 0
            for m in (nav.water, nav.wet):
                if m is not None: ok &= np.frombuffer(bytes(m), "u1").reshape(h, w) == 0
            ok = ok.copy()
            for k in nav.deck: ok[k // w, k % w] = False
            if DECKLAND_ON:   # s8t459 DECKLAND: nor its tail / rim cells; dk_ = cells near any of them (walk_in)
                dm_ = np.zeros((h, w), bool)
                for k in list(nav.deck) + list(getattr(nav, "deck_tail", ()) or ()) + list(getattr(nav, "deck_rim", ()) or ()): dm_[k // w, k % w] = True
                ok &= ~dm_; self._dkm = {}
                for r_n in (DECKLAND_CLEAR, DECKLAND_NEAR):
                    d_ = dm_.copy()
                    for _ in range(r_n):
                        e_ = d_.copy(); e_[1:, :] |= d_[:-1, :]; e_[:-1, :] |= d_[1:, :]; e_[:, 1:] |= d_[:, :-1]; e_[:, :-1] |= d_[:, 1:]; d_ = e_
                    self._dkm[r_n] = d_
            mf_ = getattr(nav, "mfield", None) if getattr(nav, "mfield", None) is not nav.field else None   # metric walking fields: no way through deep water (finite = a dry route)
            r_ = (ok, {n_: np.frombuffer(f, "<u2").reshape(h, w) for n_, f in nav.field.items()}, {n_: np.frombuffer(f, "<u2").reshape(h, w) for n_, f in (mf_ or {}).items()})
        except Exception as e:
            self.ctx.inc("ferry_walkmap_exc")
            if self.ctx.rn("ferry_walkmap_exc") <= 3: self.ctx.log(f"FERRY walking map for the landings failed {e!r}")
            r_ = None
        self._wmap = (now, ver, r_); self._wbeach = {}; self._wnone = {}
        return r_
    def walk_in(self, bx, bz, cp):
        """v59z219 -> True when a man landed at beach (bx, bz) can walk on to point cp: an open, dry, not-deck walking-map cell within WALK_IN_M has a
        finite field to cp, and that field's way (the first 400 m of it) swims at most WALK_SWIM_N m and climbs no bank nobody climbs in its first 80 m
        (pocket.steep_ahead). A point without a field, no map = True. At most WALK_DESC_N ways are followed per choice (cached) [D]"""
        mp = self._walk_maps(); nav = self.crew.nav
        if mp is None or cp not in mp[1]: return True
        k_ = (round(bx), round(bz), cp); c_ = self._wbeach.get(k_)
        if c_ is not None: return c_
        import numpy as np
        ok, f, mf = mp[0], mp[1][cp], mp[2].get(cp); R = int(WALK_IN_M); gx, gz = int(math.floor(bx)) - nav.x0, int(math.floor(bz)) - nav.z0
        x0, x1, z0, z1 = max(0, gx - R), min(nav.w, gx + R + 1), max(0, gz - R), min(nav.h, gz + R + 1); r_ = False; why = "no open land with a field near it"
        if x0 < x1 and z0 < z1:
            m_ = ok[z0:z1, x0:x1] & (f[z0:z1, x0:x1] != 65535); dry = False
            if mf is not None:   # a dry route by the metric field where there is one (sim s8t313: trip 4 'for axis_beach' landed at (874,1630) on its own island - its field leads on by swimming, past the WALK_DESC_N ways followed)
                m2_ = m_ & (mf[z0:z1, x0:x1] != 65535)
                if m2_.any(): m_ = m2_; dry = True
            zz, xx = np.where(m_)
            if len(xx):
                d2 = (xx + x0 - gx) ** 2 + (zz + z0 - gz) ** 2; j = int(np.argmin(d2))
                nv_ = getattr(self, "nv", None)
                if DECKLAND_ON and nv_ is not None and getattr(nv_, "sea", None) is not None and d2[j] <= R * R:   # s8t459 DECKLAND: the nearest landing ground a man
                    j = None   # out of the water can step onto - not a platform / quay standing DECKLAND_RISE over the water (FH Tarawa pier head: 2.0 m)
                    for jj in np.argsort(d2)[:DECKLAND_TRY]:
                        if d2[jj] > R * R: break
                        if nv_.depth(nav.x0 + xx[jj] + x0 + 0.5, nav.z0 + zz[jj] + z0 + 0.5) >= -DECKLAND_RISE: j = int(jj); break
                    if j is None:
                        why = f"its landing ground stands over {DECKLAND_RISE:.1f} m above the water (a quay / platform)"; self.ctx.inc("ferry_deckland_raised")
                        self._wbeach[k_] = False; self.ctx.inc("ferry_beach_nowalk"); self._walk_log(bx, bz, cp, why); return False
                if d2[j] <= R * R:
                    r_ = True
                    dkm_ = self.__dict__.get("_dkm") if DECKLAND_ON and nav.deck else None
                    if dkm_ and dkm_[DECKLAND_NEAR][zz[j] + z0, xx[j] + x0]:   # s8t459 DECKLAND (rule at DECKLAND_ON): beside a deck - its way may not start on the deck
                        pk_ = getattr(self.ctx, "pocket", None); k_d = int((zz[j] + z0) * nav.w + xx[j] + x0); dt_ = getattr(nav, "deck_tail", None) or ()
                        if pk_ is None: r_ = False; why = "it lands beside a deck (no field walker to look at its way)"
                        else:
                            for q in pk_._descend(nav.field[cp], k_d, DECKLAND_M):
                                if not dkm_[DECKLAND_CLEAR][q // nav.w, q % nav.w] and not (nav.water is not None and nav.water[q]): break   # on ground clear of the deck
                                if q in nav.deck or q in dt_: r_ = False; why = f"its way to {cp} runs on a deck a man out of a boat at the water does not get onto"; break
                        self.ctx.inc("ferry_deckland_" + ("ok" if r_ else "no"))
                        if not r_: self._wbeach[k_] = False; self.ctx.inc("ferry_beach_nowalk"); self._walk_log(bx, bz, cp, why); return False
                    fw_ = self.__dict__.get("_wdesc", 0) > 0
                    if not fw_ and not dry: fw_ = self.__dict__.get("_wforce", 0) > 0; self._wforce = self.__dict__.get("_wforce", 0) - 1   # no dry route known: the way must be looked at
                    if fw_:
                        self._wdesc = self.__dict__.get("_wdesc", 0) - 1; k = int((zz[j] + z0) * nav.w + xx[j] + x0); pk = getattr(self.ctx, "pocket", None)
                        if pk is not None:
                            fa = nav.field[cp]; ds = pk._descend(fa, k, 400.0); sw = sum(1 for q in ds if nav.water is not None and nav.water[q])
                            if sw > WALK_SWIM_N: r_ = False; why = f"its way to {cp} swims {sw} m"
                            elif pk.steep_ahead(fa, k, 80.0)[0]: r_ = False; why = f"its way to {cp} climbs a bank steeper than 46 deg"
                    else: return dry   # not followed this time: taken with a dry route by the metric field; not cached
        self._wbeach[k_] = r_
        if not r_:
            self.ctx.inc("ferry_beach_nowalk"); self._walk_log(bx, bz, cp, why)   # v59z225: lines per point (WALK_LOG_N)
        return r_
    def _walk_log(self, bx, bz, cp, why):
        """v59z225 (facts at WALK_LOG_N): one FERRYWALK line per refused beach and point, at most WALK_LOG_N per point"""
        n_ = self.__dict__.setdefault("_wlog_n", {}); s_ = self.__dict__.setdefault("_wlog_k", set()); k_ = (round(bx), round(bz), cp)
        if k_ in s_ or n_.get(cp, 0) >= WALK_LOG_N: return
        s_.add(k_); n_[cp] = n_.get(cp, 0) + 1
        self.ctx.log(f"FERRYWALK beach ({bx:.0f},{bz:.0f}) for {cp}: no way on foot ({why}) - not used")
    def _pick(self, W, order, taken, ref, n, c, deep_, free_, sep=BEACH_SEP, walk=False, lim=None, excl=None):
        for j in order:
            if lim is not None and lim[0][j] >= lim[1]: break   # v59z219: no beach from here on is nearer enough (order is sorted by the score)
            bx, bz = float(self.shore[j, 0]), float(self.shore[j, 1])
            if any(math.hypot(bx - tx, bz - tz) < sep for tx, tz in taken): continue
            if excl and any(math.hypot(bx - ex_[0], bz - ex_[1]) < FG_EXCL_M for ex_ in excl): continue   # s8t361 ferryguns: beaches already tried
            if walk and self._wbeach.get((round(bx), round(bz), n)) is False: continue
            if any(math.hypot(bx - q[0], bz - q[1]) < BAD_BEACH_R for q in self.bad): self.ctx.inc("ferry_bad_beach_skip"); continue   # v59z53e
            # approach point: walk seaward (away from the target point) until APPROACH_DEPTH, then the nearest safe-grid point for this boat
            # v59z16 (USER s8t45: a boat missed, circled, then landed - 'get to a landing spot as quick as possible'; FACT trip 2: run started 84 deg
            # off the beach after 60 s of transit): approach point on the line beach -> BOAT first (the boat drives straight in), else seaward away
            # from the target point (the old rule)
            dirs = []
            for ux, uz in ((W["x"] - bx, W["z"] - bz), (bx - ref[0], bz - ref[1])):
                L = math.hypot(ux, uz)
                if L > 1.0: dirs.append((ux / L, uz / L))
            for ux, uz in dirs:
                app = None
                for s in range(8, 400, 8):
                    ax, az = bx + ux * s, bz + uz * s
                    if self.nv.depth(ax, az) >= APPROACH_DEPTH + 1.0: app = (ax, az); break
                if app is None: continue
                sp = self.nv.safe_point(W, app[0], app[1])
                if sp is None or not self.run_ok(sp, (bx, bz), deep_, free_): continue
                if self._near_hull(sp, W): self.ctx.inc("ferry_app_ship"); continue   # v59z53c
                if not self.gentle(bx, bz, -ux, -uz): self.ctx.inc("ferry_beach_steep"); continue   # v59z190: no quay / cliff landings
                if walk and not self.walk_in(bx, bz, n): break   # v59z219
                return dict(cp=n, cpos=c, beach=(bx, bz), app=sp)
        return None
    def _deep_shore(self, W):
        """s8t454 DEEPHULL (rules at DEEPHULL_ON) -> dict(mask over self.shore, hull = sea cells the hull's middle can be at, near = per shore cell the nearest of
        them, need = water it needs, bow) or None (a shallow boat, no data, no shore cell in reach)"""
        sd = self.nv.sd(W) or {}; k = sd.get("keel_y"); ex = sd.get("extent")
        if k is None or not ex or -k < DEEP_DRAFT_M or self.nv.sea is None or self.shore is None: return None
        c = self.nv.cell; D = self.nv.sea; C_ = self.__dict__.setdefault("_deepsh", {}); tpl = (W.get("name") or "").lower(); need = max(-k + DEEP_UNDER_M, FINE_DEPTH); bow = ex["z"][1]
        try:
            import numpy as np
            from scipy import ndimage
            if tpl not in C_:
                hb = max(abs(ex["x"][0]), abs(ex["x"][1])); C_[tpl] = [ndimage.label(ndimage.binary_erosion(D >= need, iterations=max(1, int(round(hb / c)))))[0], {}]
            lab, ms = C_[tpl]; i, j = int(W["x"] / c), int(W["z"] / c); R = 8
            if not (0 <= i < D.shape[1] and 0 <= j < D.shape[0]): return None
            w = lab[max(0, j - R):j + R + 1, max(0, i - R):i + R + 1]; w = w[w > 0]
            if not len(w): return None
            l = int(np.bincount(w).argmax())
            if l not in ms:
                dist, ij = ndimage.distance_transform_edt(lab != l, return_indices=True); sh = self.shore; b, a = np.clip((sh[:, 1] / c).astype(int), 0, D.shape[0] - 1), np.clip((sh[:, 0] / c).astype(int), 0, D.shape[1] - 1)
                ms[l] = dict(mask=dist[b, a] * c <= bow + DEEP_GAP_M, near=(ij[0][b, a], ij[1][b, a]), hull=lab == l, need=need, bow=bow, graph=None)
                self.ctx.log(f"FERRYDEEP {tpl}: draws {-k:.1f} m - {int(ms[l]['mask'].sum())} of {len(sh)} shore cells within {bow + DEEP_GAP_M:.0f} m of water its hull can use")
            return ms[l] if ms[l]["mask"].any() else None
        except Exception as e_:
            self.ctx.inc("ferry_deephull_exc")
            if self.ctx.rn("ferry_deephull_exc") <= 3: self.ctx.log(f"FERRYDEEP {tpl} failed {e_!r}")
            return None
    def _deep_plan(self, W, n, ref, taken):
        """s8t454 DEEPHULL -> pick_beach's dict + route (the 4 m cells from the craft to its last deep water, cheapest way, keeping off the banks) + deep=True, for the
        shore cell with the least distance to ref + BOAT_W x sea way; with land vehicles aboard only where the vehicle map's main part is at the shore. None = the old picker"""
        M = self._deep_shore(W)
        if M is None: return None
        try:
            import numpy as np
            from scipy import ndimage
            from scipy.sparse import coo_matrix
            from scipy.sparse.csgraph import dijkstra
            c = self.nv.cell; H = M["hull"]
            if M["graph"] is None:   # (Tarawa: 206316 cells, 0.05 s; a search 0.03 s)
                w = 1.0 + DEEP_BANK_W * np.exp(-ndimage.distance_transform_edt(H) * c / DEEP_BANK_M); ix = np.full(H.shape, -1, np.int64); ix[H] = np.arange(int(H.sum())); A, B, C = [], [], []; h_, w_ = H.shape
                for dz, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
                    sa = (slice(0, h_ - dz), slice(max(0, -dx), w_ - max(0, dx))); sb = (slice(dz, h_), slice(max(0, dx), w_ + min(0, dx))); a, b = ix[sa], ix[sb]; q = (a >= 0) & (b >= 0)
                    A.append(a[q]); B.append(b[q]); C.append((w[sa][q] + w[sb][q]) * 0.5 * c * math.hypot(dz, dx))
                N = int(H.sum()); M["graph"] = (ix, coo_matrix((np.concatenate(C), (np.concatenate(A), np.concatenate(B))), shape=(N, N)).tocsr(), np.stack(np.nonzero(H), 1))
            ix, G, cells = M["graph"]; s = int(np.argmin((cells[:, 1] - W["x"] / c + 0.5) ** 2 + (cells[:, 0] - W["z"] / c + 0.5) ** 2)); dist, pred = dijkstra(G, directed=False, indices=s, return_predecessors=True)
            sh = self.shore; L = dist[ix[M["near"]]]; sc = np.hypot(sh[:, 0] - ref[0], sh[:, 1] - ref[1]) + BOAT_W * L; sc[~M["mask"] | ~np.isfinite(L)] = np.inf
            vn = getattr(self.crew, "vn", None); lab = big = None
            if vn is not None and self.crew._deck_mates({}, W):
                lab = vn._parts(); big = int(np.bincount(lab[lab > 0]).argmax()) if lab is not None and (lab > 0).any() else None
            if LCTREEF_ON and big is not None and vn.fordc is not None and all(self.crew.can_ford(o_) for _, o_ in self.crew._deck_mates({}, W)):   # s8t455 LCTREEF
                r_ = self._reef_plan(W, n, ref, taken, M, dist, pred, ix, cells, vn)
                if r_ is not None: return r_
            self._wdesc = WALK_DESC_N; self._wforce = 24; why = collections.Counter()
            for j in np.argsort(sc)[:DEEP_TRY_N].tolist():
                if not np.isfinite(sc[j]): break
                bx, bz = float(sh[j, 0]), float(sh[j, 1]); hz, hx = int(M["near"][0][j]), int(M["near"][1][j]); px, pz = (hx + 0.5) * c, (hz + 0.5) * c; d_ = math.hypot(bx - px, bz - pz) or 1.0
                if any(math.hypot(bx - tx, bz - tz) < BEACH_SEP for tx, tz in taken): why["taken"] += 1; continue
                if any(math.hypot(bx - q[0], bz - q[1]) < BAD_BEACH_R for q in self.bad): why["bad"] += 1; continue
                if not self.gentle(bx, bz, (bx - px) / d_, (bz - pz) / d_): why["steep"] += 1; continue
                if big is not None:
                    k = vn.nearest_open(bx, bz, 5)
                    if k is None or int(lab[k]) != big or k in (vn.vd or ()) or math.hypot(vn.wp(k)[0] - bx, vn.wp(k)[1] - bz) > DEEP_TANK_M: why["no tank ground"] += 1; continue
                if n is not None and not self.walk_in(bx, bz, n): why["no way on"] += 1; continue
                k = int(ix[hz, hx]); P = []
                while k >= 0: P.append(((cells[k, 1] + 0.5) * c, (cells[k, 0] + 0.5) * c)); k = int(pred[k])
                P = [(float(a), float(b)) for a, b in P[::-1]]; self.ctx.log(f"FERRYDEEP {W.get('name')} at ({W['x']:.0f},{W['z']:.0f}): beach ({bx:.0f},{bz:.0f}) for {n}, {float(np.hypot(bx - ref[0], bz - ref[1])):.0f} m from it, {len(P)} cells of deep water" + (", tanks aboard" if big is not None else "") + (f", passed over {dict(why)}" if why else ""))
                return dict(cp=n, cpos=None, beach=(bx, bz), app=P[-1], route=P, deep=True)
            if self.ctx.rn("ferry_deep_none") < 5: self.ctx.log(f"FERRYDEEP {W.get('name')}: no shore for {n} ({dict(why)}) - the old choice")
            self.ctx.inc("ferry_deep_none"); return None
        except Exception as e_:
            self.ctx.inc("ferry_deephull_exc")
            if self.ctx.rn("ferry_deephull_exc") <= 3: self.ctx.log(f"FERRYDEEP plan failed {e_!r}")
            return None
    def _reef_plan(self, W, n, ref, taken, M, dist, pred, ix, cells, vn):
        """s8t455 LCTREEF (rules at LCTREEF_ON) -> _deep_plan's dict + reef=True: the place where the craft can put its bow on ground its tanks drive on to ref - shallows
        included - with the least sea way + drive, or None"""
        import numpy as np
        from scipy import ndimage
        c = self.nv.cell; H = M["hull"]; lab = vn._fparts(); g = vn._parts()
        if lab is None or g is None or int(vn.c) != int(c): return None
        big = int(np.bincount(g[g > 0]).argmax()); l = int(np.bincount(lab[g == big]).argmax()); T = np.zeros(H.shape, bool); i0, j0 = int(vn.x0 // c), int(vn.z0 // c); t = (lab == l).reshape(vn.h, vn.w)
        if vn.vd: t = t.copy(); t.ravel()[list(vn.vd)] = False
        a0, b0 = max(0, i0), max(0, j0); T[b0:min(H.shape[0], j0 + vn.h), a0:min(H.shape[1], i0 + vn.w)] = t[b0 - j0:min(H.shape[0], j0 + vn.h) - j0, a0 - i0:min(H.shape[1], i0 + vn.w) - i0]
        d, ij = ndimage.distance_transform_edt(~T, return_indices=True); z, x = cells[:, 0], cells[:, 1]; tz, tx = ij[0][z, x], ij[1][z, x]
        sc = dist + np.hypot((tx + 0.5) * c - ref[0], (tz + 0.5) * c - ref[1]); sc[~np.isfinite(dist) | (d[z, x] * c > M["bow"] + DEEP_GAP_M)] = np.inf
        for k in np.argsort(sc)[:4000:4].tolist():
            if not np.isfinite(sc[k]): break
            bx, bz = (tx[k] + 0.5) * c, (tz[k] + 0.5) * c
            if any(math.hypot(bx - u, bz - v) < 2.0 * BEACH_SEP for u, v in taken) or any(math.hypot(bx - q[0], bz - q[1]) < BAD_BEACH_R for q in self.bad): continue
            P = []; q = k
            while q >= 0: P.append((float((cells[q, 1] + 0.5) * c), float((cells[q, 0] + 0.5) * c))); q = int(pred[q])
            P = P[::-1]; self.ctx.inc("ferry_reef_plan")
            self.ctx.log(f"FERRYDEEP {W.get('name')} at ({W['x']:.0f},{W['z']:.0f}): lands its tanks at the shallows ({bx:.0f},{bz:.0f}) for {n} - {len(P)} cells of deep water, then {math.hypot(bx - ref[0], bz - ref[1]):.0f} m of ground they can drive on ({self.nv.depth(bx, bz):.1f} m of water there)")
            return dict(cp=n, cpos=None, beach=(float(bx), float(bz)), app=P[-1], route=P, deep=True, reef=True)
        return None
    def gentle(self, bx, bz, ix, iz):
        """v59z190: the land behind beach cell (bx, bz) in the inland direction (ix, iz) rises no faster than BEACH_RISE_M (sea.bin: height = -depth)"""
        for d_, hmax in BEACH_RISE_M:
            if -self.nv.depth(bx + ix * d_, bz + iz * d_) > hmax: return False
        return True
    def pick_beach_g(self, W, t, cp=None, now=None):
        """s8t361 GUN-AWARE BEACHES (rule at FERRYGUNS_ON) -> pick_beach's choice, or another shore cell for the same point whose sea route is no
        detour / is less exposed to the known manned enemy guns; the dict carries 'route' (naval.route, may be None) when checked"""
        r0 = self.pick_beach(W, t, cp, now)
        if not FERRYGUNS_ON or r0 is None or r0.get("deep"): return r0   # (s8t454: a deep hull has its own route)
        try: return self._gun_pick(W, t, time.time() if now is None else now, r0)
        except Exception as e:
            self.ctx.inc("ferry_beach_gun_exc")
            if self.ctx.rn("ferry_beach_gun_exc") <= 3: self.ctx.log(f"FERRYGUNS beach check failed {e!r} - the old choice")
            r0.pop("route", None); return r0
    def _gun_threats(self, t, now):
        """s8t361 -> ([manned hostile coastal guns of naval.shore_guns], [(x, z) of known crewed enemy ships]) - empty when naval has neither"""
        hot = FG_HOT_W
        try: from .naval import GUN_HOT_W as hot
        except Exception: pass   # (naval not importable: the copy FG_HOT_W)
        guns, ships = [], []
        sg_ = getattr(self.nv, "shore_guns", None)
        if callable(sg_) and callable(getattr(self.nv, "gun_sees", None)):
            guns = [g for g in (sg_(t, now) or []) if (g.get("w") or 0) >= hot]
        ke_ = getattr(self.nv, "known_enemy_ships", None)
        if callable(ke_):
            ships = [(S["x"], S["z"]) for S in (ke_(t, now) or []) if S.get("x") is not None and occupied(S)]
        return guns, ships, hot
    def _beach_cost(self, W, r_, guns, ships, hot):
        """s8t361 -> dict(route, L sea route m, S straight m, expo weight x s, detour, score) of beach choice r_ (see FERRYGUNS_ON)"""
        bx, bz = r_["beach"]; app = r_["app"]
        rt = self.nv.route(W, app[0], app[1])
        pts = [(W["x"], W["z"])] + list(rt or [app]) + [(bx, bz)]
        L = sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(pts, pts[1:])); S = math.hypot(bx - W["x"], bz - W["z"]); expo = 0.0
        if guns or ships:
            for p, q in zip(pts, pts[1:]):
                seg = math.hypot(q[0] - p[0], q[1] - p[1]); n = max(1, int(seg / FG_STEP_M))
                for k in range(n):
                    px, pz = p[0] + (q[0] - p[0]) * (k + 0.5) / n, p[1] + (q[1] - p[1]) * (k + 0.5) / n
                    w = sum(g["w"] for g in guns if self.nv.gun_sees(g, px, pz)) + hot * sum(1 for sx, sz in ships if math.hypot(px - sx, pz - sz) < FG_SHIP_M)
                    if w: expo += w * (seg / n) / FG_BOAT_MS
        ref = r_.get("cpos") or (W["x"], W["z"])
        sc = math.hypot(bx - ref[0], bz - ref[1]) + BOAT_W * S + FG_ROUTE_W * max(0.0, L - S) + FG_EXPO_M * expo + REEF_W * max(0.0, r_.get("ground", 0.0) - RUN_FREE_M)   # (s8t506 REEFCOST)
        return dict(route=rt, L=L, S=S, expo=expo, detour=L > FG_DETOUR * S and L - S > FG_DETOUR_MIN_M, score=sc)
    def _gun_pick(self, W, t, now, r0):
        guns, ships, hot = self._gun_threats(t, now); t0 = time.perf_counter()   # (the budget counts the route / beach work, not naval's own gun list)
        c0 = self._beach_cost(W, r0, guns, ships, hot); ev = [(r0, c0)]
        if not c0["detour"] and c0["expo"] <= 0.0:
            r0["route"] = c0["route"]; self.ctx.inc("ferry_beach_gun_clear"); return r0
        excl = [r0["beach"]]; cpos_ = r0.get("cpos")
        wmax_ = None if not cpos_ else math.hypot(r0["beach"][0] - cpos_[0], r0["beach"][1] - cpos_[1]) + FG_ALT_WALK_M
        for _ in range(FG_ALT_N):
            if time.perf_counter() - t0 > FG_BUDGET_S: self.ctx.inc("ferry_beach_gun_budget"); break
            r_ = self.pick_beach(W, t, r0["cp"], now, excl=excl)   # the same point (cp given: no other-point fallback)
            if r_ is None: break
            excl.append(r_["beach"])
            if wmax_ is not None and math.hypot(r_["beach"][0] - cpos_[0], r_["beach"][1] - cpos_[1]) > wmax_: self.ctx.inc("ferry_beach_gun_far"); continue   # not by another point
            ev.append((r_, self._beach_cost(W, r_, guns, ships, hot)))
        ok_ = [q for q in ev if not q[1]["detour"] and q[0].get("ground", 0.0) <= max(REEF_OK_M, r0.get("ground", 0.0))] or ev   # a detour only when every beach looked at is one
        best = min(ok_, key=lambda q: q[1]["score"]); best[0]["route"] = best[1]["route"]
        self.ctx.inc("ferry_beach_gun_alt" if best[0] is not r0 else "ferry_beach_gun_keep")
        self.ctx.inc("ferry_beach_gun_log")
        if self.ctx.rn("ferry_beach_gun_log") <= FG_LOG_N:
            def d_(q): return f"({q[0]['beach'][0]:.0f},{q[0]['beach'][1]:.0f}) route {q[1]['L']:.0f} m / straight {q[1]['S']:.0f} m{' DETOUR' if q[1]['detour'] else ''}, guns {q[1]['expo']:.0f} w.s, score {q[1]['score']:.0f}"
            self.ctx.log(f"FERRYGUNS {W.get('name')} at ({W['x']:.0f},{W['z']:.0f}) team {t} for {r0['cp']}: {len(guns)} manned guns, {len(ships)} enemy ships known; "
                         f"looked at {len(ev)}: " + "; ".join(d_(q) for q in ev) + f" -> {'kept' if best[0] is r0 else 'took'} ({best[0]['beach'][0]:.0f},{best[0]['beach'][1]:.0f})")
        return best[0]
    # ------------------------------------------------------------------ s8t361 ORBIT (rule at FERRYORBIT_ON)
    def _turn_r(self, st, now, learn=False):
        """s8t361 -> the craft's turning radius now (m): speed / full-rudder yaw rate - the measured rate once the rudder has been hard over the
        same way ORB_HOLD_S (learned per craft type when learn), else the learned rate of the type, else ORB_YAW_DEF (offline: the rate right after
        the rudder went over read 3 deg/s = a 313 m radius)"""
        spd = st.get("spd", 0.0) or 0.0; r_ = abs(st.get("rate", 0.0) or 0.0); yw = self.__dict__.setdefault("_yaw", {}); tpl = st.get("tpl")
        s0 = (st.get("cmd") or (0.0, 0.0))[0]; held = False
        if abs(s0) >= 0.8:
            hs = st.get("orb_hs")
            if hs is None or hs[0] != (s0 > 0): hs = st["orb_hs"] = (s0 > 0, now)
            held = now - hs[1] >= ORB_HOLD_S
        else: st.pop("orb_hs", None)
        drop_ = False; dt_ = None
        if learn:   # s8t361 ORBIT REVIEW: the last second's speeds (a collision = a sharp drop) and the time since the last learning tick
            h_ = st.setdefault("orb_sph", []); h_.append((now, spd))
            while h_ and now - h_[0][0] > 1.0: h_.pop(0)
            drop_ = max(q[1] for q in h_) - spd > ORB_DROP_MS
            lt_ = st.get("orb_lt"); st["orb_lt"] = now; dt_ = None if lt_ is None else min(ORB_LEARN_DT, now - lt_)
        if held and r_ >= ORB_RATE_MIN and spd >= ORB_SPD_MIN:
            y_ = min(r_, ORB_RATE_MAX)
            if learn:
                if drop_: self.ctx.inc("ferry_orbit_rate_skip")
                elif tpl not in yw: yw[tpl] = y_
                elif dt_ is not None and dt_ > 0.0: a_ = 1.0 - math.exp(-dt_ / ORB_LEARN_TAU); yw[tpl] = (1.0 - a_) * yw[tpl] + a_ * y_
        else: y_ = yw.get(tpl, ORB_YAW_DEF)
        return max(ORB_R_MIN, spd / math.radians(max(y_, ORB_RATE_MIN)))
    def _in_turn(self, x, z, hull, p, R):
        """s8t361: point p lies inside the full-rudder circle (radius R) on its side of the bow"""
        e = wrap(hd_of(p[0] - x, p[1] - z) - hull); s = 1.0 if e >= 0.0 else -1.0; h = math.radians(hull)
        return math.hypot(p[0] - (x + s * R * math.cos(h)), p[1] - (z - s * R * math.sin(h))) < R
    def _orb_pass(self, x, z, hull, p, R):
        """s8t361: route point p counts as reached - passed abeam within ORB_ABEAM_M, or inside the turning circle within R + ORB_PAD_M"""
        d = math.hypot(p[0] - x, p[1] - z)
        if d < ORB_ABEAM_M and abs(wrap(hd_of(p[0] - x, p[1] - z) - hull)) > 90.0: return True
        return d < R + ORB_PAD_M and self._in_turn(x, z, hull, p, R)
    def _orb_circle(self, st, x, z, hull, p, R):
        """s8t361: True once the heading turned more than ORB_TURN_DEG (net, one way) while near route point p (within max(ORB_NEAR_M, ORB_SLOW_R x R))"""
        k_ = (int(p[0]), int(p[1]))
        if st.get("orb_k") != k_: st["orb_k"] = k_; st["orb_acc"] = 0.0; st["orb_h"] = hull
        dh = wrap(hull - st.get("orb_h", hull)); st["orb_h"] = hull
        if math.hypot(p[0] - x, p[1] - z) <= max(ORB_NEAR_M, ORB_SLOW_R * R): st["orb_acc"] = st.get("orb_acc", 0.0) + dh
        else: st["orb_acc"] = 0.0
        if abs(st["orb_acc"]) > ORB_TURN_DEG: st["orb_acc"] = 0.0; return True
        return False
    def _orb_log(self, msg):
        self.ctx.inc("ferry_orbit_log")
        if self.ctx.rn("ferry_orbit_log") <= ORB_LOG_N: self.ctx.log(msg)
    def _shore_run(self, W, x, z, ref, rmax, deep_first=False):
        """s8t361 -> the shore cell nearest ref within rmax that the craft at (x, z) can run straight to (run_ok 0.3 m / 8 m), not a bad beach,
        not on another trip's beach (BEACH_SEP3), not a quay (gentle), else None. deep_first (s8t361 ORBIT REVIEW): the cells with the deep run
        (RUN_DEPTH / RUN_FREE_M) first"""
        if self.shore is None: return None
        import numpy as np
        d = np.hypot(self.shore[:, 0] - ref[0], self.shore[:, 1] - ref[1]); idx = np.where(d <= rmax)[0]; idx = idx[np.argsort(d[idx])][:ORB_SHORE_N]
        taken = [q["beach"]["beach"] for r_, q in self.st.items() if r_ != W["root"] and q.get("beach") and q["beach"].get("beach")]; bad_ = self.bad
        for deep_ in ((True, False) if deep_first else (False,)):
            for j in idx:
                bx, bz = float(self.shore[j, 0]), float(self.shore[j, 1]); L = math.hypot(bx - x, bz - z)
                if any(math.hypot(bx - tx, bz - tz) < BEACH_SEP3 for tx, tz in taken) or any(math.hypot(bx - q[0], bz - q[1]) < BAD_BEACH_R for q in bad_): continue
                if not (self.run_ok((x, z), (bx, bz)) if deep_ else self.run_ok((x, z), (bx, bz), 0.3, 8.0)): continue
                if L >= 1.0 and not self.gentle(bx, bz, (bx - x) / L, (bz - z) / L): continue
                return (bx, bz)
        return None
    def _run_in(self, st, x, z, b):
        """s8t361 ORBIT REVIEW -> the straight run (x, z) -> beach b is open by the deep test the beach was picked with in pass 1 (RUN_DEPTH /
        RUN_FREE_M); by the 0.3 m / 8 m test only when the trip's approach fails the deep test to b too (a pass-2 beach; cached per beach)"""
        if self.run_ok((x, z), b): return True
        k_ = (round(b[0], 1), round(b[1], 1))
        if st.get("orb_p2k") != k_:
            ap_ = (st.get("beach") or {}).get("app"); st["orb_p2k"] = k_; st["orb_p2"] = ap_ is None or not self.run_ok(ap_, b)
        if st.get("orb_p2") and self.run_ok((x, z), b, 0.3, 8.0): self.ctx.inc("ferry_orbit_shallow_run"); return True
        return False
    def _orbit_step(self, st, W, x, z, hull, pth, now, dep):
        """s8t361 ORBIT, one coarse-transit tick -> None, 'hit' (the approach counts as reached: align / run) or 'run' (a circle broken: run phase
        set); pops route points passed / circled. Never raises (the old rules then)"""
        try:
            R = self._turn_r(st, now, learn=True)
            if len(pth) > 1 and self._orb_pass(x, z, hull, pth[0], R) and self.legs_ok([(x, z), pth[1]], LEG_DEPTH, 0.0):
                self.ctx.inc("ferry_orbit_pass"); self._orb_log(f"FERRYORBIT trip {st['n']} {st['tpl']}: route point ({pth[0][0]:.0f},{pth[0][1]:.0f}) passed / inside the {R:.0f} m turn at {math.hypot(pth[0][0] - x, pth[0][1] - z):.0f} m - next point")
                pth.pop(0)
            fin_ = len(pth) <= 1; tgt = pth[0] if pth else st["beach"]["app"]
            if st.get("app_hit"): return "hit"
            if fin_ and self._orb_pass(x, z, hull, tgt, R) and self._run_in(st, x, z, st["beach"]["beach"]):   # s8t361 ORBIT REVIEW: the deep run (was 0.3 m / 8 m)
                self.ctx.inc("ferry_orbit_reach")
                self._orb_log(f"FERRYORBIT trip {st['n']} {st['tpl']}: approach ({tgt[0]:.0f},{tgt[1]:.0f}) {math.hypot(tgt[0] - x, tgt[1] - z):.0f} m off,"
                              f" {wrap(hd_of(tgt[0] - x, tgt[1] - z) - hull):+.0f} deg, turning radius {R:.0f} m ({st.get('spd', 0.0):.1f} m/s) - reached, open water to the beach")
                return "hit"
            if self._orb_circle(st, x, z, hull, tgt, R):
                self.ctx.inc("ferry_orbit_break")
                if not fin_:
                    self._orb_log(f"FERRYORBIT trip {st['n']} {st['tpl']}: circled route point ({tgt[0]:.0f},{tgt[1]:.0f}) {ORB_TURN_DEG:.0f} deg - next point"); pth.pop(0); return None
                b0 = st["beach"]["beach"]; nb = b0 if self._run_in(st, x, z, b0) else (self._shore_run(W, x, z, b0, ORB_SHORE_R, deep_first=True) or b0)   # s8t361 ORBIT REVIEW: deep run first
                if nb != b0: st["beach"] = dict(st["beach"], beach=nb); st["beach"].pop("route", None)
                self._phase(st, "run", now, f"ORBIT BREAK: circled the approach ({tgt[0]:.0f},{tgt[1]:.0f}) {ORB_TURN_DEG:.0f} deg (turning radius {R:.0f} m), depth {dep:.1f}"
                                            f" - run to {'the beach' if nb == b0 else 'the shore cell'} ({nb[0]:.0f},{nb[1]:.0f}), {math.hypot(nb[0] - x, nb[1] - z):.0f} m")
                return "run"
        except Exception as e:
            self.ctx.inc("ferry_orbit_exc")
            if self.ctx.rn("ferry_orbit_exc") <= 3: self.ctx.log(f"FERRYORBIT exception {e!r}")
        return None
    def _orb_thr(self, st, x, z, hull, p, thr, now):
        """s8t361 -> ORB_THR (coast) above ORB_SLOW_MS while point p lies within ORB_SLOW_R x the turning radius and more than ORB_SLOW_DEG off
        the bow or inside the turning circle (the turn tightens as the craft slows), else thr"""
        try:
            if thr <= ORB_THR or (st.get("spd") or 0.0) <= ORB_SLOW_MS: return thr
            R = self._turn_r(st, now); d = math.hypot(p[0] - x, p[1] - z)
            if d < ORB_SLOW_R * R and (abs(wrap(hd_of(p[0] - x, p[1] - z) - hull)) > ORB_SLOW_DEG or self._in_turn(x, z, hull, p, R)):
                self.ctx.inc("ferry_orbit_slow"); k_ = (int(p[0]), int(p[1]))
                if st.get("orb_slow_k") != k_:
                    st["orb_slow_k"] = k_; self._orb_log(f"FERRYORBIT trip {st['n']} {st['tpl']} {st['phase']}: ({p[0]:.0f},{p[1]:.0f}) {d:.0f} m off at {wrap(hd_of(p[0] - x, p[1] - z) - hull):+.0f} deg, turning radius {R:.0f} m at {st.get('spd', 0.0):.1f} m/s - coasts to turn tighter")
                return ORB_THR
        except Exception as e:
            self.ctx.inc("ferry_orbit_exc")
            if self.ctx.rn("ferry_orbit_exc") <= 3: self.ctx.log(f"FERRYORBIT throttle exception {e!r}")
        return thr
    def _last_run(self, st, W, x, z, now, dep):
        """s8t361 -> True when the trip time limit gave a LAST RUN (at most ORB_LAST_S) to the nearest shore cell within ORB_LAST_M the craft can
        run straight to (run phase set); False = none (the old unload where it is)"""
        try:
            bb_ = (st.get("beach") or {}).get("beach")   # s8t361 ORBIT REVIEW: a craft already running straight at a reachable beach keeps it
            if st.get("phase") == "run" and bb_ is not None and math.hypot(bb_[0] - x, bb_[1] - z) <= ORB_LAST_M and self.run_ok((x, z), bb_, 0.3, 8.0):
                st["last_run"] = now + ORB_LAST_S; st["run_grace"] = now + RUN_GRACE_S; self.ctx.inc("ferry_orbit_lastrun_keep")
                self._orb_log(f"FERRYORBIT trip {st['n']} {st['tpl']}: trip time limit {TRIP_MAX_S:.0f} s at depth {dep:.1f} - LAST RUN (at most {ORB_LAST_S:.0f} s) kept on its beach ({bb_[0]:.0f},{bb_[1]:.0f}), {math.hypot(bb_[0] - x, bb_[1] - z):.0f} m")
                return True
            nb = self._shore_run(W, x, z, (x, z), ORB_LAST_M)
            if nb is None: self.ctx.inc("ferry_orbit_lastrun_none"); return False
            st["beach"] = dict(st.get("beach") or {}, beach=nb); st["beach"].pop("route", None); st["last_run"] = now + ORB_LAST_S; st["run_grace"] = now + RUN_GRACE_S
            self.ctx.inc("ferry_orbit_lastrun")
            self._phase(st, "run", now, f"trip time limit {TRIP_MAX_S:.0f} s at depth {dep:.1f} - LAST RUN (at most {ORB_LAST_S:.0f} s) to the nearest shore cell ({nb[0]:.0f},{nb[1]:.0f}), {math.hypot(nb[0] - x, nb[1] - z):.0f} m")
            return True
        except Exception as e:
            self.ctx.inc("ferry_orbit_exc")
            if self.ctx.rn("ferry_orbit_exc") <= 3: self.ctx.log(f"FERRYORBIT last run exception {e!r}")
            return False
    # ------------------------------------------------------------------ driving
    def ramp_sign(self, tpl):
        """v59z13: slot 1 = +1 lowers the ramp [V USER s8t41: 'Yes, the ramp went down' - every trip used +1; Lcvp and Daihatsu]. A learned
        '<tpl>|ramp' (driver B-row ramp angle moved > 20 deg) still wins for other mods' craft."""
        c = self.crew.cal.get((tpl, "ramp"))
        if c and c[1] >= 1: return c[0], "learned"
        return RAMP_PRIOR, "verified s8t41"
    def _row_far(self, i, b, W, now):
        """s8t463 ROWCHECK (rules at ROWCHECK_ON): driver bot i's own row is ROWFAR_M+ from craft W - no commands to it; after ROWFAR_S the trip ends and he gets out once"""
        rf = self.__dict__.setdefault("_rowfar", {}); e = rf.get(i)
        if e is None or e["root"] != W["root"] or now - e["seen"] > 5.0: e = rf[i] = dict(root=W["root"], t0=now, seen=now, use_t=-1e9, logged=False)
        e["seen"] = now; self.ctx.inc("ferry_row_far")
        s = self.crew.bs.setdefault(i, dict(root=W["root"], role="driver", t0=now)); self.crew.ctl_drive(i, s, 0.0, 0.0, now)
        if now - e["t0"] < ROWFAR_S: return True
        st = self.st.get(W["root"])
        if st is not None and st.get("drv") == i:
            self.ctx.inc("ferrytest_trip_fail"); self.trips.append(dict(n=st["n"], ok=False)); self.st.pop(W["root"], None); self.unload.pop(W["root"], None)
        if not e["logged"]:
            e["logged"] = True; self.ctx.inc("ferry_row_lost")
            if self.ctx.rn("ferry_row_lost") <= 20: self.ctx.log(f"FERRYROW bot{i} seated as driver of {W.get('name')} at ({W['x']:.0f},{W['z']:.0f}) but its own row is at ({b['ox']:.0f},{b['oz']:.0f}), {math.hypot(b['ox'] - W['x'], b['oz'] - W['z']):.0f} m away (the DLL's rows are mixed) - no commands to the craft{', trip ' + str(st['n']) + ' ends' if st is not None and st.get('drv') == i else ''}, the man gets out")
        if e["use_t"] < 0.0: e["use_t"] = now; self.ctx.send(f"use {i}"); self.ctx.inc("ferry_row_use")   # once: a man on foot beside a vehicle must not be sent back in
        return True
    def drive(self, i, b, W, now):
        """one tick for the brain driver of landing craft W (BOATHOLD released) -> True"""
        if ROWCHECK_ON and b.get("ox") is not None and b.get("oz") is not None and W.get("x") is not None and math.hypot(b["ox"] - W["x"], b["oz"] - W["z"]) > ROWFAR_M:
            return self._row_far(i, b, W, now)   # s8t463 ROWCHECK
        if ROWCHECK_ON: (self.__dict__.get("_rowfar") or {}).pop(i, None)
        tpl = (W.get("name") or "").lower(); t = self.crew.team(i); s = self.crew.bs.setdefault(i, dict(root=W["root"], role="driver", t0=now))
        st = self.st.get(W["root"])
        if TRIPLABEL_ON and st is not None and st.get("drv") != i and st.get("gone_t") is not None:   # s8t362 TRIPLABEL: a new man took the wheel inside the
            self.ctx.inc("ferrytest_trip_newdrv")                                                     # dead-or-out wait - the old trip ends now (as before the wait)
            self.ctx.log(f"FERRYTEST trip {st['n']} FAIL {st['tpl']} team {st['team']} from {st['ship']}: driver left the seat (bot{st['drv']} replaced by bot{i}); total {now - st['t0']:.0f} s, last phase {st['phase']}")
            self.ctx.inc("ferrytest_trip_fail"); self.trips.append(dict(n=st["n"], ok=False)); self.st.pop(W["root"], None); self.unload.pop(W["root"], None)
            if LCVP_CLOCK_ON: self.nv.lcvp_t.pop(W["root"], None)
            st = None
        if st is None:
            S = self.nv.craft_ship(W); self.ntrip += 1
            st = self.st[W["root"]] = dict(n=self.ntrip, drv=i, tpl=tpl, team=t, t0=now, phase="detach", tph=now, ship=(S or {}).get("name"), ship_root=(S or {}).get("root"),
                                           ship_xz=(S["x"], S["z"]) if S else None, crew0=len(W.get("crew") or []), load_s=now - self.nv.lcvp_t.get(W["root"], now),
                                           last=None, spd=0.0, rate=0.0, hd_prev=None, cmd=(0.0, 0.0), cmd_t=now, vf=0.0, path=None, beach=None, still_t=None, back_until=0.0,
                                           res={}, log_t=0.0, stuck_t=None)
            self.ctx.log(f"FERRY trip {st['n']} START bot{i} drives {W['name']} team {t} from {st['ship']} with crew {W.get('crew')} after {st['load_s']:.0f} s loading")
            self.nv.lcvp_t.pop(W["root"], None)   # v59z48: a reused root address (respawned boat) starts a fresh wait clock
            self.loads.append((t, st["load_s"], now)); del self.loads[:-12]   # v59z48: measured loading times -> spawnsel landing-craft cost
            self.ctx.send(f"ctlx {i} -1"); s["ctlx0"] = s["ctlx23"] = s["ctlx1"] = None   # [D] free the 4 DLL ctlx slots (deck-walk Walk / Run keys) for steer / coax / ramp
            # v59z45 (USER s8t85 pic 1: two bots stood in a beached Lcvp; FACT [V log]: trip 5's driver left the seat at depth 2.3 m before the ramp
            # dropped, the men got out onto the closed boat's floor - STUCK 'above ground 1.77 m' 50+ s): a boat NOT hanging on a ship, taken over
            # in shallow water (a stranded man took the empty driver seat, exit_step) -> lower the ramp here at once
            dep0 = self.nv.depth(W["x"], W["z"])
            shore_ = (self.nv.__dict__.get("shore_launch") or {}).pop(W["root"], None)   # v59z160: boarded at its own shore (crew.shore_craft) = a fresh launch
            sd0_ = (self.nv.__dict__.get("strand_drv") or {}).get(W["root"], -1e9)   # v59z219: a stale entry (the player drove the craft off; a man who sat down after the START) is no launch at the enemy's beach
            if shore_ is not None and (dep0 < SHORE_LAUNCH_DEPTH or (not self.crew.craft_home(W) and (self.nv.beached(W, now) or now - sd0_ < STRAND_TRIP_S))):   # v59z190: a 'shore launch' of a boat on land is a stranded boat (facts at BEACH_RISE_M)
                self.ctx.inc("ferry_shore_stranded"); self.ctx.log(f"FERRY trip {st['n']} {W['name']}: boarded at a shore but its hull sits at depth {dep0:.1f} m - a stranded boat")
                shore_ = None
            if shore_ is not None:
                st["shore"] = True; st["p0"] = (W["x"], W["z"]); self.ctx.inc("ferry_shore_launch")
                self.ctx.log(f"FERRY trip {st['n']} {W['name']}: launched from the shore at depth {dep0:.1f} m (team {shore_[1]}) - not a stranded boat")
            sd_ = (self.nv.__dict__.get("strand_drv") or {}).pop(W["root"], None)   # v59z194: naval.craft_tick adopted a stranded man's takeover (exit_step)
            if S is None and dep0 < GROUND_DEPTH + 1.0 and shore_ is None:
                st["res"]["beach_depth"] = dep0; st["ramp_g0"] = b.get("gpitch"); rs, src = self.ramp_sign(tpl); st["ramp_s"] = rs; st["ramp_src"] = src
                self._phase(st, "ramp", now, f"stranded boat at depth {dep0:.1f} m (no ship) - ramp down here"); self.ctx.inc("ferry_stranded_ramp")
            elif S is None and shore_ is None and sd_ is not None and now - sd_ < STRAND_TRIP_S:
                # v59z194 (s8t286 FACTS [V bf42brain.log]: trip 1 unloaded 'BEACHED at depth 8.1 m, 261 m from the beach cell' against the harbour mole;
                # its driver bot23, on its feet in the hull, took the driver seat back ('stranded boat: driver seat taken to drop the ramp') 10:41:05 -
                # depth 8.1 > GROUND_DEPTH + 1, so trips 4 / 5 / 8 START 'crew []' drove the empty boat to the same mole again): a takeover to drop
                # the ramp drops the ramp, at any depth - no new trip
                st["res"]["beach_depth"] = dep0; st["ramp_g0"] = b.get("gpitch"); rs, src = self.ramp_sign(tpl); st["ramp_s"] = rs; st["ramp_src"] = src; st["abort"] = True
                self._phase(st, "ramp", now, f"stranded man's takeover at depth {dep0:.1f} m - ramp down here, no new trip"); self.ctx.inc("ferry_strand_ramp_deep")
            if sd_ is not None and now - sd_ < STRAND_TRIP_S and st["phase"] == "ramp":   # v59z201 (USER: a beached craft 'shouldn't move'): ramp only, no throttle
                st["abort"] = True
            if S is None and shore_ is None and st["phase"] == "detach" and hasattr(self.nv, "near_land") and self.nv.near_land(W, now):   # v59z202 NEAR-SHORE RUN
                st["near_run"] = True; self.ctx.inc("ferry_near_trip")
            if st["phase"] == "ramp": st["ramp_hold"] = RAMP_START_S   # v59z205: a driver who just sat down / spawned in - hold the ramp key longer
        x, z = self.veh.drv_xz(i, b, W) if hasattr(self.veh, "drv_xz") else (b.get("ox", W["x"]), b.get("oz", W["z"])); hull = _vh498.sea_hd(b, W, now, self.ctx); hull = hd_of(W["fx"], W["fz"]) if hull is None else hull   # s8t457 ROWXZ; s8t498 HULLHDSEA
        if st["last"] is not None:
            dt = max(1e-3, now - st["last"][2]); fx, fz = math.sin(math.radians(hull)), math.cos(math.radians(hull))
            vf = ((x - st["last"][0]) * fx + (z - st["last"][1]) * fz) / dt; st["vf"] = 0.7 * st["vf"] + 0.3 * vf; st["spd"] = abs(st["vf"])
            st["rate"] = 0.6 * st["rate"] + 0.4 * wrap(hull - st["hd_prev"]) / dt
        st["last"] = (x, z, now); st["hd_prev"] = hull
        self.nv.learn_sign(W, st, now)
        sg = self.crew._sign(W, 1); dep = self.nv.depth(x, z); ph = st["phase"]; thr, steer, ramp = 0.0, 0.0, 0.0
        if now - st["t0"] > TRIP_MAX_S and ph not in ("ramp", "unload"):
            lr_ = st.get("last_run") if FERRYORBIT_ON else None   # s8t361 ORBIT: a LAST RUN to the nearest shore cell before men are let out in deep water
            if lr_ is not None:
                if now > lr_: self._phase(st, "unload", now, f"last run: {ORB_LAST_S:.0f} s up at depth {dep:.1f}")
            elif not (FERRYORBIT_ON and ph in ("transit", "run") and dep > ORB_DEEP_M and self._last_run(st, W, x, z, now, dep)):
                self._phase(st, "unload", now, f"trip time limit {TRIP_MAX_S:.0f} s at depth {dep:.1f}")
        ph = st["phase"]
        # v59z15 (s8t44 FACT, USER pic 2: Daihatsu trip 1 grounded at depth 0.5 m during TRANSIT at (2105,1831) - on the sand - and sat 60+ s at full
        # throttle with its men aboard; only the RUN phase knew 'beached'): stopped with the throttle on in shallow water in any driving phase
        # v59z17 (USER s8t46 pic: a boat with its bow on the sand, stern in deep water, ramp never dropped): the depth under the BOW counts too
        ex_ = self.nv.sd(W).get("extent") or {"z": [-6, 6]}; fxb, fzb = math.sin(math.radians(hull)), math.cos(math.radians(hull))
        dep_bow = self.nv.depth(x + fxb * (ex_["z"][1] + 1.0), z + fzb * (ex_["z"][1] + 1.0)); dep_g = min(dep, dep_bow)
        if st["cmd"][1] <= 0: st.pop("gr_t", None); st.pop("dw_t", None)   # s8t54 audit (review [V code]): the grounded / stuck timers kept running through holds - the first slow tick after a NO-BEACH hold read as GROUNDED
        if ph in ("clear", "transit", "run") and st["cmd"][1] > 0:
            if st["spd"] < BEACH_STILL_MS and dep_g < GROUND_DEPTH: st.setdefault("gr_t", now)
            else: st.pop("gr_t", None)
            # v59z17 (s8t46 FACT: Daihatsu trip 11 sat 25+ s at full throttle, 0 m/s, in 20 m of water - pinned on a ship or another boat; USER: boats
            # drove straight into destroyers / carriers): stuck in deep water -> astern STUCK_BACK_S with the rudder reversed, then on
            if st["spd"] < 0.5 and dep_g >= GROUND_DEPTH: st.setdefault("dw_t", now)
            else: st.pop("dw_t", None)
            # v59z61 (USER s8t118 screenshot: 'two transport ships collided and were inverting on eachother'. FACT [V log 20:16:14-20:16:46]: Daihatsu
            # trips 8 and 11 (team 1) met at (1855,1800) on crossing courses at 15 m/s, then sat 7-10 m apart for 30+ s at full throttle and rudder,
            # 0.1-1.4 m/s - the 0.5 m/s stuck rule never fired): pinned beside another craft -> astern
            pin_ = any(o["root"] != W["root"] and self.veh.alive(o) and o.get("vtype") == "VTLcvp" and math.hypot(o["x"] - x, o["z"] - z) < PAIR_M
                       and (not CRAFTABEAM_ON or self._on_way(o, x, z, hull, st)) for o in self.veh.v.values())   # v59z248: a craft alongside does not pin a boat that is speeding up past it
            if pin_ and st["spd"] < PAIR_SLOW: st.setdefault("pr_t", now)
            else: st.pop("pr_t", None)
            if st.get("pr_t") and now - st["pr_t"] > PAIR_S and now > st.get("back_until", 0):
                st["back_until"] = now + STUCK_BACK_S; st.pop("pr_t", None); self.ctx.inc("ferry_unpin")
                self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: pinned beside another landing craft for {PAIR_S:.0f} s in {ph} - astern {STUCK_BACK_S:.0f} s")
            if st.get("dw_t") and now - st["dw_t"] > STUCK_DEEP_S and now > st.get("back_until", 0):
                st["back_until"] = now + STUCK_BACK_S; st.pop("dw_t", None); self.ctx.inc("ferry_unstick")
                self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: stuck in {dep:.0f} m of water for {STUCK_DEEP_S:.0f} s in {ph} - astern {STUCK_BACK_S:.0f} s")
            if st.get("gr_t") and now - st["gr_t"] > GROUND_S and st.get("shore") and st.get("p0") and math.hypot(x - st["p0"][0], z - st["p0"][1]) < SHORE_START_M \
                    and st.get("sh_back", 0) < SHORE_BACK_N:
                # v59z160: a boat launched from its own shore that sits in shallow water near its start is pushing off, not at the enemy beach -> astern
                st["sh_back"] = st.get("sh_back", 0) + 1; st["back_until"] = now + STUCK_BACK_S; st.pop("gr_t", None); self.ctx.inc("ferry_shore_backoff")
                self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: aground {math.hypot(x - st['p0'][0], z - st['p0'][1]):.0f} m from its shore start at depth {dep:.1f} m - astern {STUCK_BACK_S:.0f} s (try {st['sh_back']})")
            if REEFBACK_ON and st.get("gr_t") and now - st["gr_t"] > GROUND_S and st.get("beach") and st.get("rf_back", 0) < REEF_BACK_N and ph != "run" and dep > 0.3 \
                    and math.hypot(st["beach"]["beach"][0] - x, st["beach"]["beach"][1] - z) > REEF_FAR_M:   # s8t455 REEFBACK
                st["rf_back"] = st.get("rf_back", 0) + 1; st["back_until"] = now + 2.0 * STUCK_BACK_S; st.pop("gr_t", None); self.ctx.inc("ferry_reef_back")
                self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: aground at depth {dep:.1f} m, {math.hypot(st['beach']['beach'][0] - x, st['beach']['beach'][1] - z):.0f} m from its beach - astern {2.0 * STUCK_BACK_S:.0f} s (try {st['rf_back']})")
            if st.get("gr_t") and now - st["gr_t"] > GROUND_S:
                st["res"]["beach_depth"] = dep_g; st["res"]["beach_dist"] = math.hypot(st["beach"]["beach"][0] - x, st["beach"]["beach"][1] - z) if st.get("beach") else None
                self._phase(st, "ramp", now, f"GROUNDED in {ph} at depth {dep:.1f} m (bow {dep_bow:.1f} m) - unloading here"); self.ctx.inc("ferry_grounded_unload")
                st["ramp_g0"] = b.get("gpitch"); rs, src = self.ramp_sign(tpl); st["ramp_s"] = rs; st["ramp_src"] = src; ph = "ramp"
        if ph == "detach" and SEASTART_ON and st.get("ship_root") is None and dep > GROUND_DEPTH + 1.0:
            # s8t454 SEASTART (USER 2026-12-17 FH Tarawa: the LCT 'drove a little further'. FACT [V bf42brain.log 00:15:38-00:15:48]: a trip that started at
            # sea, on no ship, ran the detach phase 10 s full ahead on the heading it happened to have - away from the beach - then 'DETACH FAIL ... ramp
            # down here' in 11 m of water): a boat on no ship in deep water has nothing to detach from
            st["res"]["detach"] = 0.0; self.ctx.inc("ferry_seastart"); self._phase(st, "clear", now, f"afloat on no ship at depth {dep:.1f} m"); ph = "clear"
        if ph == "detach":
            thr = 1.0
            if W.get("y", 99.0) < self.nv.water + 1.0:   # v59z12 (s8t41 FACT: both Enterprise boats sat in the water at y 18.6 for 10 s, still inside the hull box (+2 m) of the carrier -> 'DETACH FAIL'): down at the water = detached (attached boats hang ~8 m up [V CAL])
                st["res"]["detach"] = now - st["tph"]; self._phase(st, "clear", now, f"detached in {now - st['tph']:.1f} s")
            elif now - st["tph"] > DETACH_S:
                st["res"]["detach"] = None; self.ctx.inc("ferry_detach_fail")
                if st.get("ship_root") is None:   # v59z190: a boat on no ship that never got down to the water sits on land - drop the ramp, everyone out
                    st["ramp_g0"] = b.get("gpitch"); rs, src = self.ramp_sign(tpl); st["ramp_s"] = rs; st["ramp_src"] = src
                    self._phase(st, "ramp", now, f"DETACH FAIL: not afloat after {DETACH_S:.0f} s (y {W.get('y', 0):.1f}) - ramp down here"); ph = "ramp"; thr = 0.0
                else: self._phase(st, "unload", now, f"DETACH FAIL: still on {st['ship']} after {DETACH_S:.0f} s (y {W.get('y', 0):.1f})")
        elif ph == "clear":
            S = self.veh.v.get(st["ship_root"]) if st["ship_root"] else None
            if S is None or math.hypot(x - S["x"], z - S["z"]) > CLEAR_M + max(abs(q) for q in (self.nv.sd(S).get("extent") or {"x": [0, 30]})["x"]) or now - st["tph"] > 25.0:
                # v59z193 (s8t285 USER Anzio 'bots seemed slow to react'. FACTS [V bf42brain.log]: 'FERRY trip 9 ItLcvp: launched from the shore'
                # 23:50:21, 'NO BEACH found - holding, retry in 10 s', 'clear -> transit' 23:50:24; SLOW loops 23:50:21-24 = 13 in a row of 0.26 s,
                # section pre_gunners (crew.native_tick -> this; sim Anzio SLOWCALL crew.native_tick 117-130 ms): a shore launch has no ship (S None),
                # so this test passed every tick and pick_beach (up to 200 shore cells x safe point / run / slope tests) ran on each one - the 'retry
                # in 10 s' only held the ship branch): after a NO BEACH the search waits NOBEACH_RETRY_S for every boat
                if st.get("nb_t") is not None and now - st["nb_t"] < NOBEACH_RETRY_S:
                    self.ctx.inc("ferry_nobeach_wait"); return self._out(i, s, st, 0.0, 0.0, 0.0, now)
                bc = self.shore_bc(W, t, now=now) if st.get("shore") else self.pick_beach_g(W, t, now=now)   # v59z197: a shore launch may take the fine route's stub; s8t361 ferryguns (pick_beach when off)
                if bc is None and st.get("shore"):   # v59z194: a boat at its own shore with no beach to go to - no trip (see _no_trip)
                    return self._no_trip(i, b, s, st, W, tpl, now, "NO BEACH found")
                if bc is None:   # v59z15: never unload at sea - retry every NOBEACH_RETRY_S
                    self.ctx.inc("ferry_nobeach")
                    if now - st.get("nb_t", -1e9) > NOBEACH_RETRY_S: st["nb_t"] = now; self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: NO BEACH found - holding, retry in {NOBEACH_RETRY_S:.0f} s")
                    st["tph"] = now - 25.0 + NOBEACH_RETRY_S; st["t0"] = max(st["t0"], now - TRIP_MAX_S * 0.5)   # s8t54 audit: a long NO-BEACH hold no longer runs into the trip time limit (= unload at sea)
                    return self._out(i, s, st, 0.0, 0.0, 0.0, now)
                db_ = math.hypot(bc["beach"][0] - x, bc["beach"][1] - z)
                if FERRYDODGE_ON: st["clr_p"] = (x, z)   # s8t361 DODGE: where the clear phase ended (own / team ships checked by _fd_own until the boat is FD_FREE_M from here)
                if st.get("near_run") and not st.get("shore") and not bc.get("deep") and db_ < NEAR_RUN_M:   # v59z202 NEAR-SHORE RUN (naval.NEAR_LAND_M): no approach point out at sea
                    st["beach"] = bc; st["path"] = []; st["run_grace"] = now + RUN_GRACE_S; self.ctx.inc("ferry_near_run")
                    self._phase(st, "run", now, f"beach ({bc['beach'][0]:.0f},{bc['beach'][1]:.0f}) for CP {bc['cp']} - NEAR-SHORE RUN: {db_:.0f} m off at depth {dep:.1f} m, straight in")
                    return self._out(i, s, st, 1.0, 0.0, 0.0, now)
                if st.get("shore"):   # v59z195: shore launches take shore_plan (route / direct run up a channel / no trip)
                    kind_, pth_, why_ = self.shore_plan(W, x, z, hull, bc)
                    if kind_ is None and not st.get("cp_retry"):   # v59z219 (FACT [V Anzio 12:54:50-12:55:06]: 'trip possible' for the nearest point, no route to the crew's): the nearest point instead
                        st["cp_retry"] = True; n_, _c = self.target_cp(t, x, z)
                        b2_ = self.shore_bc(W, t, cp=n_, now=now) if n_ is not None and n_ != bc.get("cp") else None
                        if b2_ is not None:
                            p2_ = self.shore_plan(W, x, z, hull, b2_)
                            if p2_[0] is not None: bc = b2_; kind_, pth_, why_ = p2_; self.ctx.inc("ferry_cp_retry")
                    if kind_ is None:
                        return self._no_trip(i, b, s, st, W, tpl, now, f"no water route to the beach ({bc['beach'][0]:.0f},{bc['beach'][1]:.0f}) for {bc['cp']} ({why_})")
                    if kind_ == "direct":
                        st["beach"] = bc; st["path"] = []; st["run_grace"] = now + RUN_GRACE_S; self.ctx.inc("ferry_direct_run")
                        self._phase(st, "run", now, f"beach ({bc['beach'][0]:.0f},{bc['beach'][1]:.0f}) for CP {bc['cp']} - DIRECT RUN: {why_}")
                        return self._out(i, s, st, 1.0, 0.0, 0.0, now)
                    rt_ = pth_
                    if kind_ == "fine":   # v59z197 FINE ROUTE: the transit follows the 4 m path by pure pursuit
                        st["fine"] = True; self.ctx.inc("ferry_fine_trip")
                        self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: {why_}")
                else: rt_ = bc["route"] if ((FERRYGUNS_ON or bc.get("deep")) and "route" in bc) else self.nv.route(W, bc["app"][0], bc["app"][1])   # s8t361 ferryguns: the route pick_beach_g measured
                st["beach"] = bc; st["path"] = rt_ or [bc["app"]]
                if bc.get("deep"): st["path"] = list(bc["route"]); st["fine"] = True; st["look"] = FINE_LOOK_M + (self.nv.sd(W).get("extent") or {"z": [0, 6.0]})["z"][1]   # s8t454 DEEPHULL
                self._phase(st, "transit", now, f"beach ({bc['beach'][0]:.0f},{bc['beach'][1]:.0f}) for CP {bc['cp']} {('at (%.0f,%.0f)' % bc['cpos']) if bc['cpos'] else ''}, approach ({bc['app'][0]:.0f},{bc['app'][1]:.0f}), route {len(st['path'])} pts")
            else:   # away from the hull: head out along the line ship -> boat
                want = hd_of(x - S["x"], z - S["z"]); thr = 1.0; steer = self._steer(hull, want, st, sg)
        elif ph == "transit" and st.get("fine"):   # v59z197 FINE ROUTE (see FINE_DEPTH): pure pursuit along the 4 m path, then the run
            thr, steer, run_ = self._fine_ctl(st, x, z, hull, sg)
            if thr == 0.0: self.ctx.inc("ferry_fine_coast")
            if run_:
                bx_, bz_ = st["beach"]["beach"]; st["run_grace"] = now + RUN_GRACE_S
                self._phase(st, "run", now, f"end of the narrow-water route {math.hypot(bx_ - x, bz_ - z):.0f} m from the beach, depth {dep:.1f}")
        elif ph == "transit":
            self._app_ship(st, W, now)   # s8t454 APPSHIP
            pth = st["path"]
            while pth and len(pth) > 1 and math.hypot(pth[0][0] - x, pth[0][1] - z) < 30.0: pth.pop(0)
            orb_ = self._orbit_step(st, W, x, z, hull, pth, now, dep) if FERRYORBIT_ON else None   # s8t361 ORBIT: points passed / inside the turn, circles
            tgt = pth[0] if pth else st["beach"]["app"]
            if orb_ == "run": pass   # s8t361: the circle was broken - the run phase starts next tick (as the align -> run step)
            elif orb_ == "hit" or math.hypot(st["beach"]["app"][0] - x, st["beach"]["app"][1] - z) < 25.0 or (len(pth) <= 1 and math.hypot(tgt[0] - x, tgt[1] - z) < 25.0):
                if FERRYORBIT_ON: st["app_hit"] = True   # s8t361: reached stays reached until the run (the align turn may carry it out of the 25 m)
                bx_, bz_ = st["beach"]["beach"]; ea_ = wrap(hd_of(bx_ - x, bz_ - z) - hull); st.setdefault("al_t", now)
                if abs(ea_) < ALIGN_DEG or now - st["al_t"] > ALIGN_MAX_S: self._phase(st, "run", now, f"at the approach point, depth {dep:.1f}, bow {ea_:+.0f} deg off the beach")
                else:
                    thr = 1.0; steer = self._steer(hull, hd_of(bx_ - x, bz_ - z), st, sg); st["path"] = []
                    if FERRYORBIT_ON: thr = self._orb_thr(st, x, z, hull, (bx_, bz_), thr, now)   # s8t361: the align turn tightens too
            else:
                thr = 1.0; steer = self._steer(hull, hd_of(tgt[0] - x, tgt[1] - z), st, sg)
                if FERRYORBIT_ON: thr = self._orb_thr(st, x, z, hull, tgt, thr, now)   # s8t361: coast to turn tighter onto a near point well off the bow
        elif ph == "run":
            bx, bz = st["beach"]["beach"]; db = math.hypot(bx - x, bz - z)
            thr = 1.0; steer = self._steer(hull, hd_of(bx - x, bz - z), st, sg)
            if FERRYORBIT_ON: thr = self._orb_thr(st, x, z, hull, (bx, bz), thr, now)   # s8t361 ORBIT: a beach inside the turn (a last run / circle break) is not circled
            if BEACHSTOP_ON: thr = self._beach_stop(st, x, z, fxb, fzb, ex_, dep_g, thr)   # s8t369 BEACHSTOP (rule at BEACHSTOP_ON): coast in, no slide up the sand
            if st["spd"] < BEACH_STILL_MS: st["still_t"] = st["still_t"] or now
            else: st["still_t"] = None
            # v59z12 (s8t41 FACT: trip 2 'BEACHED at depth 1.2 m, 113 m from the beach cell, 15.8 m/s' - a reef patch on the way in; the men got out in the
            # water, 0 on land): shallow water counts only near the beach cell; elsewhere the boat drives on until it stops
            near_ = dep_g < BEACH_DEPTH and db < BEACH_NEAR_M
            if st["beach"].get("reef"): near_ = db < (self.nv.sd(W).get("extent") or {"z": [0, 6.0]})["z"][1] + DEEP_GAP_M and dep_bow <= REEF_BOW_M   # s8t455 LCTREEF: the bow over ground the tanks drive on
            elif st["beach"].get("deep"): near_ = near_ and dep_bow < DEEP_BOW_M   # s8t454 DEEPHULL (sim s454b: 'BEACHED at depth 3.1 m, 35 m from the beach cell, 7.9 m/s' - 15 m short with 37 m of hull): on until the bow is at the sand, or it stops
            if REEFSTOP_ON and st["beach"].get("reef") and not near_ and db < 60.0:   # s8t457 REEFSTOP: ... or the first place its tanks have a way off the bow
                try:
                    h_ = math.radians(hull); ot_ = self.crew._off_target(dict(x=x, z=z), math.sin(h_), math.cos(h_), (self.nv.sd(W).get("extent") or {"z": [0, 6.0]})["z"][1]) if getattr(self.crew, "vn", None) is not None and self.crew.vn.fordc is not None else None
                    if ot_ is not None and ot_[4] <= 2.0: near_ = True; self.ctx.inc("ferry_reef_offok")
                except Exception as e_:
                    self.ctx.inc("ferry_reefstop_exc")
                    if self.ctx.rn("ferry_reefstop_exc") <= 3: self.ctx.log(f"REEFSTOP exception {e_!r}")
            if near_ or (st["still_t"] and now - st["still_t"] > BEACH_STILL_S and now - st["tph"] > 3.0 and now > st.get("run_grace", 0.0)):   # v59z195: + a direct run starts from rest
                st["res"]["beach_depth"] = dep; st["res"]["beach_dist"] = db
                self._phase(st, "ramp", now, f"BEACHED at depth {dep:.1f} m, {db:.0f} m from the beach cell, {st['spd']:.1f} m/s")
                st["ramp_g0"] = b.get("gpitch"); rs, src = self.ramp_sign(tpl); st["ramp_s"] = rs; st["ramp_src"] = src
        elif ph == "ramp":
            thr = 1.0 if dep_g > 0.8 else (RAMP_HOLD_THR if dep_bow > RAMP_BOW_WALL else 0.0)   # keep it on the sand [D]; v59z190: never drive the bow up a wall (was dep > 0.8, the hull centre)
            if st.get("abort"): thr = 0.0   # v59z194: no trip (_no_trip) / a takeover in deep water - the boat stays where it is
            ramp = st["ramp_s"]
            if now - st["tph"] > self._ramp_hold(W, st):   # v59z205: RAMP_START_S for a trip that started in this phase; s8t457 RAMPFULL
                g0, g1 = st.get("ramp_g0"), b.get("gpitch")
                note = "no ramp angle in the driver's B row [U]" if g0 is None or g1 is None else f"driver B-row pitch {g0:.1f} -> {g1:.1f}"
                if g0 is not None and g1 is not None and abs(g1 - g0) > 20.0:
                    c = self.crew.cal.setdefault((tpl, "ramp"), [st["ramp_s"], 0, 0]); c[0] = st["ramp_s"]; c[1] = min(c[1] + 1, 20)
                st["res"]["ramp"] = f"{st['ramp_s']:+.0f} ({st['ramp_src']}), {note}"
                self.unload[W["root"]] = now; self._phase(st, "unload", now, f"ramp input {st['ramp_s']:+.0f} ({st['ramp_src']}) held {self._ramp_hold(W, st):.1f} s; {note}")
                if hasattr(self.nv, "note_ramp"): self.nv.note_ramp(W, now, f"trip {st['n']} dropped it")   # v59z202 RAMP MEMORY
                st["men"] = [c for c in (W.get("crew") or []) if c != i and c != "H"]
                for c in st["men"] + [i]: self.exiting[c] = (W["root"], now)
        elif ph == "unload":
            self.unload[W["root"]] = self.unload.get(W["root"], now); ramp = st.get("ramp_s", 0.0)
            others = [c for c in (W.get("crew") or []) if c != i and c != "H"]
            # v59z164 (USER Mimoyecques 2026-11-22 15:50 test: 'Allied Bots were not leaving the landing crafts after they landed'. FACTS [V log]: trips 1 / 2
            # 'ramp -> unload' 15:51:42 / 15:51:52, crew [14, 26, 30, 34, 54, 55] / [1, 23] unchanged to the end, 0 LCVPOUT lines (0 in the 03:12 and 00:36
            # rounds too); the passengers were given gun-field seats ('game gave gunner ... gun yes'), the main loop's gun branch dropped their BOARD
            # plan before craft_tick adopted them (board_in 2 = the drivers) - so no per-man exit rule ever ran for them): the beached boat itself
            # presses E for every brain bot still seated in it (B row seat), once per PAX_USE_S each, the timer shared with naval's own exit rule
            pe_ = self.nv.__dict__.setdefault("_pe", {})
            for c in others:
                bc = self.ctx.bots.get(c) if isinstance(c, int) else None
                if not bc or bc.get("veh") in (None, "0x00000000", "0") or now - pe_.get(c, -1e9) <= PAX_USE_S: continue
                pe_[c] = now; self.ctx.send(f"use {c}"); self.ctx.inc("ferry_pax_use")
                if (self.exiting.get(c) or (None,))[0] != W["root"]: self.exiting[c] = (W["root"], now)   # v59z202: a man who spawned in during the unload gets the exit walk too (bot16 / bot57 stood in the hull)
                ol_ = getattr(self.nv, "out_log", None)
                if ol_ is not None and c not in ol_: ol_.add(c); self.ctx.log(f"LCVPOUT bot{c} leaves {W['name']} at ({W['x']:.0f},{W['z']:.0f}): trip {st['n']} unload (ramp down)")
            rm_ = REEFSTOP_ON and (st.get("beach") or {}).get("reef") and not st.get("abort") and st["spd"] > REEF_STOP_MS and now - st["tph"] < REEF_HELM_S   # s8t457 REEFSTOP: at the wheel until it lies still
            if rm_: self.ctx.inc("ferry_reef_helm")
            if (not others or now - st["tph"] > UNLOAD_DRV_S) and not rm_:
                if now - st.get("use_t", -1e9) > 1.1: st["use_t"] = now; self.ctx.send(f"use {i}"); self.ctx.inc("ferry_driver_use")
        if st["phase"] in ("clear", "transit", "run") and thr > 0:
            if now < st.get("back_until", 0): thr = -1.0; steer = -steer if abs(steer) > 0.2 else sg
            else: steer, thr = self._avoid_ships(W, st, x, z, hull, steer, thr, sg, now)
        if REEFSTOP_ON and st["phase"] in ("ramp", "unload") and (st.get("beach") or {}).get("reef") and not st.get("abort"):   # s8t457 REEFSTOP (rules at REEFSTOP_ON)
            ok_ = dep <= max(0.5, -float(self.nv.sd(W).get("keel_y") or 0.0)) + 0.5   # its middle over water it counts as landed in (crew.craft_landed, LCT_UNDER_M)
            if not ok_: thr = 1.0 if st["spd"] < REEF_CREEP_MS else 0.0; self.ctx.inc("ferry_reef_creep")   # the bow is on the reef, the middle not yet: on, slowly
            elif st["spd"] > REEF_STOP_MS and now - st.get("reef_t", now) < REEF_HELM_S: thr = -1.0; self.ctx.inc("ferry_reef_brake")
            else: thr = 0.0; self.ctx.inc("ferry_reef_rest")
            if ok_: st.setdefault("reef_t", now)
        return self._out(i, s, st, thr, steer, ramp, now, W, x, z, hull, dep)
    def _ramp_hold(self, W, st):
        """s8t457 RAMPFULL -> seconds to hold the ramp key for craft W in trip state st"""
        h = st.get("ramp_hold", RAMP_S)
        if RAMPFULL_ON:
            r = (self.nv.sd(W) or {}).get("ramp") or {}
            if r.get("full_s"):
                h2 = float(r["full_s"]) + RAMP_FULL_PAD_S
                if h2 > h: h = h2; self.ctx.inc("ferry_ramp_full")
        return h
    def legs_ok(self, pts, deep=LEG_DEPTH, free0=LEG_FREE_M):
        """v59z194: the polyline pts (boat first) stays over water deeper than deep, the first free0 m excepted (a boat at its shore floats in shallows)"""
        d0 = 0.0
        for a, c in zip(pts, pts[1:]):
            L = math.hypot(c[0] - a[0], c[1] - a[1]); k = max(1, int(L / 4.0))
            for q in range(k + 1):
                if d0 + L * q / k > free0 and self.nv.depth(a[0] + (c[0] - a[0]) * q / k, a[1] + (c[1] - a[1]) * q / k) < deep: return False
            d0 += L
        return True
    def turn_room(self, x, z, hull, r=TURN_ROOM_M):
        """v59z195: False only in a channel - water shallower than LEG_DEPTH within r m on BOTH sides of the hull (a landing craft turns in ~30-75 m,
        see _avoid_ships); a boat at a pier or a coast (land on one side, or ahead / astern only) has room"""
        fx, fz = math.sin(math.radians(hull)), math.cos(math.radians(hull))
        def land_(px, pz): return any(self.nv.depth(x + px * d, z + pz * d) < LEG_DEPTH for d in range(4, int(r) + 1, 4))
        return not (land_(fz, -fx) and land_(-fz, fx))
    def shore_plan(self, W, x, z, hull, bc):
        """v59z195 (s8t287 FACTS [V bf42brain.log 11:52:27-47 + sea.bin, scratchpad seamap.py]: trip 3, the Allied Lcvp moored at (1200,1131) in the
        harbour channel (32 m wide, x 1180-1212, z 1080-1440) bow north, was sent to the beach (1214,1462) at the channel's north end - 331 m
        straight ahead - by way of the approach point (1192,1048) out at sea (the 16 m safe grid has no point in the channel); it turned left for
        the approach behind it at 11 m/s, hit the west bank at (1180,1190) 'GROUNDED in transit at depth -5.4 m' after 20.6 s, and its driver
        then took the seat back 3 times ('stranded man's takeover') until killed) -> how a boat launched from its own shore makes its trip:
        ('route', points, '') = the approach route when its legs stay deep (legs_ok) and the first point lies within TURN_NEED_DEG of the bow
        or there is room to turn (turn_room); ('direct', [], why) = straight at the beach when that line stays deep up to RUN_FREE_M before
        it, under the same turn rule; v59z197: ('fine', path points, why) = the FINE ROUTE (see FINE_DEPTH) when both fail or pick_beach found
        no beach (bc beach None, shore_bc) - it sets bc's beach / approach; else (None, None, why) - no trip"""
        if bc is not None and bc.get("deep"): return "fine", list(bc["route"]), "deep hull: its own way over the fine depth map"   # s8t454
        if bc.get("beach") is not None and bc.get("app") is not None:
            rt_ = self.nv.route(W, bc["app"][0], bc["app"][1]); pth_ = list(rt_ or [bc["app"]])
            room_ = self.turn_room(x, z, hull)
            def ahead_(p): return abs(wrap(hd_of(p[0] - x, p[1] - z) - hull)) <= TURN_NEED_DEG
            legs_ = self.legs_ok([(x, z)] + pth_)
            if legs_ and (room_ or ahead_(pth_[0])): return "route", pth_, ""
            bx, bz = bc["beach"]; L = math.hypot(bx - x, bz - z)
            if L > RUN_FREE_M + 1.0:
                ux, uz = (bx - x) / L, (bz - z) / L; p_ = (bx - ux * RUN_FREE_M, bz - uz * RUN_FREE_M)
                if self.legs_ok([(x, z), p_]) and (room_ or ahead_((bx, bz))):
                    return "direct", [], f"straight {L:.0f} m over deep water, {wrap(hd_of(bx - x, bz - z) - hull):+.0f} deg off the bow (approach route {'needs a turn with no room' if legs_ else 'crosses land / shallows'})"
            if legs_: why0_ = f"the route starts {wrap(hd_of(pth_[0][0] - x, pth_[0][1] - z) - hull):+.0f} deg off the bow with no room to turn"
            else: why0_ = "no sea route" if rt_ is None else "route crosses land / shallows"
        else: why0_ = "no beach by the open-water rules"
        pts_, bch_, m_, w_, fwhy_ = self.fine_plan(W, x, z, hull, bc)
        if pts_:
            bc["beach"] = bch_; bc["app"] = pts_[-1]; self.ctx.inc("ferry_fine_plan")
            return "fine", pts_, f"narrow-water route {m_:.0f} m to the beach ({bch_[0]:.0f},{bch_[1]:.0f}), then {w_:.0f} m on foot to {bc.get('cp')} (open-water plan: {why0_})"
        return None, None, f"{why0_}; narrow water: {fwhy_}"
    def shore_bc(self, W, t, cp=None, now=None):
        """v59z197 -> pick_beach for a shore launch, else a stub dict(cp, cpos, beach None, app None) that only the fine route (shore_plan) can use"""
        bc = self.pick_beach(W, t, cp=cp, now=now)
        if bc is None and self.shore is not None:
            n_, c_ = self.beach_target(W, t, cp, now)
            if c_ is not None: bc = dict(cp=n_, cpos=c_, beach=None, app=None)
        return bc
    def _fine_bank(self):
        """v59z197 -> per 4 m cell the share (0..1) of cells shallower than FINE_DEPTH in its 5 x 5 block (whole sea, once)"""
        fb = self.__dict__.get("_fbank")
        if fb is None:
            import numpy as np
            s = self.nv.sea; n0, n1 = s.shape; p = np.pad((s < FINE_DEPTH).astype("f4"), 2, constant_values=1.0); acc = np.zeros((n0, n1), "f4")
            for dj in range(5):
                for di in range(5): acc += p[dj:dj + n0, di:di + n1]
            fb = self._fbank = acc / 25.0
        return fb
    def _fine_flood(self, W, x, z, gx, gz, now):
        """v59z197 -> (i0, j0, w, h, idx, nz, dist, pred): the water flood (scipy Dijkstra, naval's import) from (x, z) inside the box of it and
        (gx, gz) + FINE_BOX_M (see FINE_DEPTH); None when the boat sits on no flood cell or scipy is missing; cached FINE_KEEP_S"""
        from .naval import _csr, _dijkstra
        if _csr is None or _dijkstra is None or self.nv.sea is None: return None
        import numpy as np
        c = self.nv.cell; n = self.nv.side
        i0 = max(0, int((min(x, gx) - FINE_BOX_M) / c)); i1 = min(n, int((max(x, gx) + FINE_BOX_M) / c) + 1)
        j0 = max(0, int((min(z, gz) - FINE_BOX_M) / c)); j1 = min(n, int((max(z, gz) + FINE_BOX_M) / c) + 1)
        si, sj = int(x / c) - i0, int(z / c) - j0
        key = (W["root"], si + i0, sj + j0, i0, j0, i1, j1); cc = self.__dict__.setdefault("_ffl", {}); hit = cc.get(key)
        if hit is not None and now - hit[0] < FINE_KEEP_S: return hit[1]
        res = None; sub = self.nv.sea[j0:j1, i0:i1]; h, w = sub.shape
        if 0 <= si < w and 0 <= sj < h:
            jj, ii = np.mgrid[0:h, 0:w]
            near_ = ((ii - si) ** 2 + (jj - sj) ** 2) * (c * c) <= LEG_FREE_M ** 2; bank = self._fine_bank()[j0:j1, i0:i1]
            ok = ((sub >= FINE_DEPTH) & ((bank < FINE_TIGHT_SH) | (sub >= FINE_TIGHT_DEEP))) | ((sub > 0.3) & near_)
            if ok[sj, si]:
                nz = np.nonzero(ok); nn = len(nz[0]); idx = np.full((h, w), -1, dtype=np.int64); idx[nz] = np.arange(nn)
                R_, C_, Wt_ = [], [], []
                for di, dj, L in ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142)):
                    A_ = idx[max(0, -dj):h - max(0, dj), max(0, -di):w - max(0, di)]
                    B_ = idx[max(0, dj):h - max(0, -dj), max(0, di):w - max(0, -di)]
                    K_ = bank[max(0, dj):h - max(0, -dj), max(0, di):w - max(0, -di)]
                    m_ = (A_ >= 0) & (B_ >= 0)
                    R_.append(A_[m_]); C_.append(B_[m_]); Wt_.append(L * c * (1.0 + FINE_BANK_W * K_[m_]))
                G_ = _csr((np.concatenate(Wt_), (np.concatenate(R_), np.concatenate(C_))), shape=(nn, nn))
                dist, pred = _dijkstra(G_, directed=True, indices=int(idx[sj, si]), return_predecessors=True)
                res = (i0, j0, w, h, idx, nz, dist, pred); self.ctx.inc("ferry_fine_flood")
        if len(cc) > 40: cc.clear()
        cc[key] = (now, res); return res
    def fine_plan(self, W, x, z, hull, bc):
        """v59z197 FINE ROUTE (see FINE_DEPTH) for a shore launch of W at (x, z) heading hull, landing for bc's point -> (path points boat ->
        approach, beach (x, z), boat m, walk m, why); path None when there is none (why says why); cached TRIP_CHECK_S"""
        now = time.time(); cpos = bc.get("cpos") or bc.get("beach")
        if cpos is None or self.shore is None: return None, None, 0.0, 0.0, "no point to land for"
        ck_ = (W["root"], int(x / 4.0), int(z / 4.0), int(hull // 15.0), round(cpos[0]), round(cpos[1])); fc_ = self.__dict__.setdefault("_fpl", {}); hit_ = fc_.get(ck_)
        if hit_ is not None and now - hit_[0] < TRIP_CHECK_S: return hit_[1]
        r_ = self._fine_plan(W, x, z, hull, cpos, now)
        if len(fc_) > 60: fc_.clear()
        fc_[ck_] = (now, r_); return r_
    def _cp_at(self, cpos):
        """v59z219: the point at position cpos (its name) or None"""
        return next((n_ for n_, c_ in (self.crew.cp_list() or {}).items() if math.hypot(c_[0] - cpos[0], c_[1] - cpos[1]) < 1.0), None)
    def _fine_plan(self, W, x, z, hull, cpos, now):
        fl = self._fine_flood(W, x, z, cpos[0], cpos[1], now)
        if fl is None: return None, None, 0.0, 0.0, f"the boat floats on no water deeper than {FINE_DEPTH:.1f} m"
        import numpy as np
        i0, j0, w, h, idx, nz, dist, pred = fl; c = self.nv.cell
        d_ = np.hypot(self.shore[:, 0] - cpos[0], self.shore[:, 1] - cpos[1]); cand = np.where(d_ <= FINE_BEACH_R)[0]; cand = cand[np.argsort(d_[cand])]
        taken = [q["beach"]["beach"] for r_, q in self.st.items() if r_ != W["root"] and q.get("beach") and q["beach"].get("beach")]
        taken += [(v["x"], v["z"]) for v in self.veh.v.values() if v.get("vtype") == "VTLcvp" and v["root"] != W["root"] and self.nv.depth(v["x"], v["z"]) < 2.5]
        bad_ = self.bad; ra = int(math.ceil(FINE_APP_M / c)); best = None; cpn_ = self._cp_at(cpos); self._wdesc = WALK_DESC_N; self._wforce = 24
        for k in cand[:300]:
            bx, bz = float(self.shore[k, 0]), float(self.shore[k, 1]); walk = float(d_[k])
            if best is not None and walk >= best[0]: break   # sorted by walk: no later beach can score less
            if any(math.hypot(bx - tx, bz - tz) < BEACH_SEP for tx, tz in taken) or any(math.hypot(bx - q[0], bz - q[1]) < BAD_BEACH_R for q in bad_): continue
            bi, bj = int(bx / c) - i0, int(bz / c) - j0; app = None
            for b_ in range(max(0, bj - ra), min(h, bj + ra + 1)):
                for a_ in range(max(0, bi - ra), min(w, bi + ra + 1)):
                    q = int(idx[b_, a_])
                    if q < 0 or not math.isfinite(dist[q]): continue
                    ax, az = (a_ + i0 + 0.5) * c, (b_ + j0 + 0.5) * c; L = math.hypot(bx - ax, bz - az)
                    if L <= FINE_APP_M and (app is None or dist[q] + L < app[0]): app = (float(dist[q]) + L, q, ax, az, L)
            if app is None: continue
            sc = walk + FINE_BOAT_W * app[0]
            if best is not None and sc >= best[0]: continue
            if not self.run_ok((app[2], app[3]), (bx, bz), 0.3, 4.0): continue
            if app[4] >= 1.0 and not self.gentle(bx, bz, (bx - app[2]) / app[4], (bz - app[3]) / app[4]): continue
            wet = sum(4.0 for s_ in range(1, int(walk / 4.0)) if self.nv.depth(bx + (cpos[0] - bx) * s_ * 4.0 / walk, bz + (cpos[1] - bz) * s_ * 4.0 / walk) > 1.0) if walk > 8.0 else 0.0
            if wet > FINE_WET_M: continue
            if cpn_ is not None and not self.walk_in(bx, bz, cpn_): continue   # v59z219
            best = (sc, app, (bx, bz), walk)
        if best is None: return None, None, 0.0, 0.0, f"no beach within {FINE_BEACH_R:.0f} m of the point reachable over water deeper than {FINE_DEPTH:.1f} m"
        sc, app, bch, walk = best; pts = []; q = app[1]; g_ = 0
        while q >= 0 and g_ < 20000: pts.append(((float(nz[1][q]) + i0 + 0.5) * c, (float(nz[0][q]) + j0 + 0.5) * c)); q = int(pred[q]); g_ += 1
        pts.reverse()
        m_ = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip([(x, z)] + pts, pts)) + app[4]
        if len(pts) > 1:
            p_ = pts[min(5, len(pts) - 1)]; e_ = wrap(hd_of(p_[0] - x, p_[1] - z) - hull)
            if abs(e_) > TURN_NEED_DEG and not self.turn_room(x, z, hull):
                return None, None, m_, walk, f"the route starts {e_:+.0f} deg off the bow with no room to turn"
        return pts, bch, m_, walk, ""
    def trip_possible(self, W, t, now):
        """v59z195 (s8t287 FACTS [V bf42brain.log]: 'FERRY trip 1 START bot27 ... after 15 s loading' and 'trip 2 START bot20 ... after 52 s
        loading' both ended at once 'no water route ... no trip' - the two Italian craft in the canal; the men had walked to them and waited) ->
        False when a shore launch of W for team t would make no trip (no beach / shore_plan None); cached TRIP_CHECK_S per craft and team; a
        refusal also rests the craft for crew.LC_NOGO_S (nogo) - crew.shore_craft asks this before it offers the craft to anyone"""
        k = (W["root"], t); c = self._tp.get(k)
        if c is not None and now - c[0] < TRIP_CHECK_S: return c[1]
        bc = self.shore_bc(W, t, now=now); why = "no beach"   # v59z197: + the fine route's stub
        ok = False; kind_ = None
        if bc is not None:
            kind_, _, why = self.shore_plan(W, W["x"], W["z"], hd_of(W.get("fx", 0.0), W.get("fz", 1.0)), bc); ok = kind_ is not None
        self._tp[k] = (now, ok)
        if not ok:
            self.nogo[W["root"]] = now; self.ctx.inc("ferry_precheck_notrip")
            if now - self._tp_log.get(W["root"], -1e9) > 60.0:
                self._tp_log[W["root"]] = now
                self.ctx.log(f"FERRY {W.get('name')} at ({W['x']:.0f},{W['z']:.0f}) team {t}: no trip possible ({why}{' to the beach (%.0f,%.0f)' % (bc['beach'][0], bc['beach'][1]) if bc and bc.get('beach') else ''}{' for %s' % bc['cp'] if bc else ''}) - offered to nobody")
        elif kind_ == "fine" and now - self._tp_log.get(("fine", W["root"]), -1e9) > 60.0:
            self._tp_log[("fine", W["root"])] = now; self.ctx.log(f"FERRY {W.get('name')} at ({W['x']:.0f},{W['z']:.0f}) team {t}: trip possible - {why}")
        return ok
    def trip_eta(self, W, t, cp, now):
        """v59z196 (crew.shore_craft's time rule) -> (boat metres, beach (x, z), 'route' | 'direct' | 'fine') for a shore launch of W by team t to
        land for point cp (pick_beach with that point, shore_plan; route = boat -> route points -> approach point -> beach), None when no trip;
        cached TRIP_CHECK_S per craft, team and point"""
        k = (W["root"], t, cp); c = self._te.get(k)
        if c is not None and now - c[0] < TRIP_CHECK_S: return c[1]
        r = None
        bc = self.shore_bc(W, t, cp=cp, now=now)   # v59z197: + the fine route's stub
        if bc is not None and bc.get("cp") == cp:
            kind_, pth_, _ = self.shore_plan(W, W["x"], W["z"], hd_of(W.get("fx", 0.0), W.get("fz", 1.0)), bc)
            if kind_ is not None:
                pts = [(W["x"], W["z"])] + (list(pth_) if kind_ in ("route", "fine") else []) + [bc["beach"]]
                r = (sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(pts, pts[1:])), (bc["beach"][0], bc["beach"][1]), kind_)
        self._te[k] = (now, r); return r
    def _no_trip(self, i, b, s, st, W, tpl, now, why):
        """v59z194 (USER Anzio 2026-11-27 'If they have nowhere to go with the landing craft, they should just not get in'; facts at crew.shore_craft
        LC_WALK_K): a boat launched from its own shore that finds no beach or no water route to it makes no trip - the ramp goes down where it lies
        (throttle off), everyone walks, and crew.shore_craft offers this craft to nobody for crew.LC_NOGO_S"""
        self.nogo[W["root"]] = now; self.ctx.inc("ferry_no_trip")
        st["res"]["beach_depth"] = self.nv.depth(W["x"], W["z"]); st["ramp_g0"] = b.get("gpitch"); rs, src = self.ramp_sign(tpl); st["ramp_s"] = rs; st["ramp_src"] = src; st["abort"] = True
        self._phase(st, "ramp", now, f"{why} - no trip: ramp down at the shore, everyone walks")
        return self._out(i, s, st, 0.0, 0.0, 0.0, now)
    def _near_hull(self, p, W):
        """v59z53c (USER s8t101: 'a landing craft going in circles for a little bit'. FACT [V s8t101 log]: trip 10 approach (712,856) next to the
        PrinceOW parked near the beach - 133.6 s of transit, 'hull 60 m ahead - turn' 11x, run started 166 deg off the beach): an approach point
        inside a ship's hull box + APP_SHIP_M (the boat's own ship excepted) is not used [D]"""
        for S in self.nv.ships_now():
            if math.hypot(S["x"] - p[0], S["z"] - p[1]) > 400.0: continue
            ex = self.nv.sd(S).get("extent") or {"x": [-10, 10], "z": [-80, 80]}
            lx, _, lz = self.nv.to_local(S, p[0], S["y"], p[1])
            pad_ = APP_SHIP_M + (1.5 * max(0.0, ((self.nv.sd(W) or {}).get("extent") or {"z": [-6.0, 6.0]})["z"][1] - 6.1) if APPSHIP_ON else 0.0)   # s8t454 APPSHIP: a long craft turns wide
            if ex["x"][0] - pad_ <= lx <= ex["x"][1] + pad_ and ex["z"][0] - pad_ <= lz <= ex["z"][1] + pad_: return True
        return False
    def _app_ship(self, st, W, now):
        """s8t454 APPSHIP (rule at APPSHIP_ON): a ship has moved onto the approach point -> another shore cell / approach for the same point"""
        if not APPSHIP_ON or st.get("app_hit") or now - st.get("ash_t", -1e9) < APPSHIP_EVERY_S or st.get("ash_n", 0) >= 2 or not st.get("beach"): return
        st["ash_t"] = now; app = st["beach"]["app"]
        if math.hypot(app[0] - W["x"], app[1] - W["z"]) < 60.0 or not self._near_hull(app, W): return
        st["ash_n"] = st.get("ash_n", 0) + 1; tm_ = self.crew.team(st.get("drv")) if st.get("drv") is not None else self.crew.own_team(W)
        bc_ = self.pick_beach_g(W, tm_, cp=st["beach"].get("cp")); self.ctx.inc("ferry_appship")
        if bc_ is None or math.hypot(bc_["app"][0] - app[0], bc_["app"][1] - app[1]) < 20.0: return
        rt_ = bc_["route"] if (FERRYGUNS_ON and "route" in bc_) else self.nv.route(W, bc_["app"][0], bc_["app"][1])
        st["beach"] = bc_; st["path"] = rt_ or [bc_["app"]]; st.pop("app_hit", None); st.pop("al_t", None); self.ctx.inc("ferry_appship_new")
        self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: a ship lies at the approach ({app[0]:.0f},{app[1]:.0f}) - new beach ({bc_['beach'][0]:.0f},{bc_['beach'][1]:.0f}), approach ({bc_['app'][0]:.0f},{bc_['app'][1]:.0f}) for {bc_.get('cp')}")
    def _on_way(self, O, x, z, hull, st):
        """v59z248 CRAFTABEAM: going on (own speed, at least CRAFT_PLAN_MS) brings landing craft O at least CRAFT_GAIN_M nearer within CRAFT_T s"""
        fx, fz = math.sin(math.radians(hull)), math.cos(math.radians(hull)); sp_ = max(st.get("spd", 0.0), CRAFT_PLAN_MS)
        rx_, rz_ = O["x"] - x, O["z"] - z; rvx, rvz = (O.get("vx") or 0.0) - fx * sp_, (O.get("vz") or 0.0) - fz * sp_; rv2 = rvx * rvx + rvz * rvz
        tc = max(0.0, min(CRAFT_T, -(rx_ * rvx + rz_ * rvz) / rv2)) if rv2 > 1e-3 else 0.0
        return math.hypot(rx_, rz_) - math.hypot(rx_ + rvx * tc, rz_ + rvz * tc) >= CRAFT_GAIN_M
    def _fd_own(self, S, ex, x, z, hull):
        """s8t361 DODGE REVIEW (rule at FD_IN_M) -> own / team ship S in the free window: None = not dodged (the bow line leaves the hull box +
        SHIP_CLEAR_M within SHIP_LOOK_M without closing on the keel line); 'old' = the old box test (the boat beyond the hull's ends or on its keel
        line); else (d, side): d = the first bow-line sample inside the box FD_IN_M nearer the keel line than the boat or across it (0 when the whole
        look stays in the box), side = the nearest keel point's bearing off the bow (+ = starboard -> turn port)"""
        lx0, _, lz0 = self.nv.to_local(S, x, S["y"], z)
        if not (ex["z"][0] <= lz0 <= ex["z"][1]) or abs(lx0) < FD_IN_M: return "old"
        def inb(lx, lz): return ex["x"][0] - SHIP_CLEAR_M <= lx <= ex["x"][1] + SHIP_CLEAR_M and ex["z"][0] - SHIP_CLEAR_M <= lz <= ex["z"][1] + SHIP_CLEAR_M
        fx, fz = math.sin(math.radians(hull)), math.cos(math.radians(hull)); hit = None; allin = inb(lx0, lz0)
        for d in range(10, int(SHIP_LOOK_M) + 1, 10):
            lx, _, lz = self.nv.to_local(S, x + fx * d, S["y"], z + fz * d)
            if not inb(lx, lz): allin = False; continue
            if hit is None and (abs(lx) < abs(lx0) - FD_IN_M or lx * lx0 < 0.0): hit = d
        if hit is None and not allin: return None
        hx, _, hz = self.nv.to_local(S, x + fx, S["y"], z + fz)   # the bow's direction in the ship's frame
        return (0 if hit is None else hit), wrap(hd_of(-lx0, 0.0) - hd_of(hx - lx0, hz - lz0))
    def _avoid_ships(self, W, st, x, z, hull, steer, thr, sg, now):
        """v59z17 (USER s8t46: landing craft drive straight into destroyers / carriers): a ship hull box (+ SHIP_CLEAR_M) on the boat's line within
        SHIP_LOOK_M ahead -> full rudder away from the ship's centre, throttle kept (the boat turns in ~30-75 m [data]); its own ship excepted
        while clearing it in the first CLEAR phase seconds; s8t361 DODGE (switch ferrydodge): own / team ships in the free window by _fd_own"""
        fx, fz = math.sin(math.radians(hull)), math.cos(math.radians(hull))
        cp_ = st.get("clr_p") if FERRYDODGE_ON else None   # s8t361 DODGE: the first FD_FREE_M after the clear phase
        if cp_ is not None and not st.get("clr_out") and math.hypot(x - cp_[0], z - cp_[1]) >= FD_FREE_M: st["clr_out"] = True   # s8t361 DODGE REVIEW: latched shut (no second window)
        free_ = cp_ is not None and not st.get("clr_out") and st["phase"] != "clear"
        for S in self.nv.ships_now():
            if math.hypot(S["x"] - x, S["z"] - z) > SHIP_LOOK_M + 250.0: continue
            if st["phase"] == "clear" and S["root"] == st.get("ship_root"): continue
            ex = self.nv.sd(S).get("extent") or {"x": [-10, 10], "z": [-80, 80]}
            hit_ = None   # (d m ahead, bearing off the bow of the point turned away from: + = starboard -> turn port)
            if free_ and (S["root"] == st.get("ship_root") or (st.get("team") is not None and self.crew.own_team(S) == st.get("team"))):
                fd_ = self._fd_own(S, ex, x, z, hull)   # s8t361 DODGE REVIEW: own / team ship alongside in the free window
                if fd_ is None: self.ctx.inc("ferry_dodge_own_skip"); continue   # the bow line leaves the box without closing on the keel line
                if fd_ != "old": hit_ = fd_; self.ctx.inc("ferry_dodge_own_close")
            if hit_ is None:
                for d in range(0, int(SHIP_LOOK_M) + 1, 10):
                    px, pz = x + fx * d, z + fz * d; lx, _, lz = self.nv.to_local(S, px, S["y"], pz)
                    if ex["x"][0] - SHIP_CLEAR_M <= lx <= ex["x"][1] + SHIP_CLEAR_M and ex["z"][0] - SHIP_CLEAR_M <= lz <= ex["z"][1] + SHIP_CLEAR_M:
                        hit_ = (d, wrap(hd_of(S["x"] - x, S["z"] - z) - hull)); break   # + = the ship's centre is to starboard -> turn to port
            if hit_ is not None:
                    d, side = hit_
                    self.ctx.inc("ferry_ship_avoid")
                    if st["phase"] == "transit":   # v59z53c: still dodging a ship AVOID_REPICK_N log-spaced times in one transit -> a new beach / approach
                        if now - st.get("av_n_t", -1e9) > 5.0: st["av_n_t"] = now; st["av_n"] = st.get("av_n", 0) + 1
                        if st.get("av_n", 0) >= AVOID_REPICK_N and not st.get("av_rep") and not st.get("fine"):   # v59z197: never off a fine route onto the coarse grid
                            tm_ = self.crew.team(st.get("drv")) if st.get("drv") is not None else self.crew.own_team(W)
                            cpk_ = (st.get("beach") or {}).get("cp") if FERRYDODGE_ON else None   # s8t361 DODGE: the same point - only the shore cell / approach changes
                            if cpk_ is not None: self.ctx.inc("ferry_dodge_samecp")
                            bc_ = self.pick_beach_g(W, tm_, cp=cpk_)   # s8t361: = pick_beach(W, tm_) with ferryguns 0
                            st["av_rep"] = True
                            if bc_ is not None:
                                rt_ = bc_["route"] if (FERRYGUNS_ON and "route" in bc_) else self.nv.route(W, bc_["app"][0], bc_["app"][1])   # s8t361 ferryguns: the measured route
                                st["beach"] = bc_; st["path"] = rt_ or [bc_["app"]]; self.ctx.inc("ferry_avoid_repick")
                                if FERRYORBIT_ON: st.pop("app_hit", None); st.pop("al_t", None)   # s8t361 ORBIT: a new approach is not reached yet
                                self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: dodged {S['name']} {st['av_n']}x - new beach ({bc_['beach'][0]:.0f},{bc_['beach'][1]:.0f}), approach ({bc_['app'][0]:.0f},{bc_['app'][1]:.0f})"
                                             + (f" for the same point {bc_.get('cp')}" if FERRYDODGE_ON else ""))
                    if now - st.get("av_log", -1e9) > 5.0: st["av_log"] = now; self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: {S['name']} hull {d} m ahead - turn {'port' if side > 0 else 'starboard'}")
                    return (-sg if side > 0 else sg), thr
        # v59z61: other landing craft (USER s8t118: two craft collided). Closest approach over CRAFT_T s from both velocities (own: heading x speed;
        # other: V-row velocity); inside CRAFT_CLEAR_M -> rule of the road [D]: the other on the starboard side or nearly ahead -> turn starboard
        # (pass behind it / head-on both turn starboard) and slow when close; the other on the port side -> stand on
        sp_ = max(st.get("spd", 0.0), CRAFT_PLAN_MS) if CRAFTABEAM_ON else st.get("spd", 0.0)   # v59z248: a boat at rest with its throttle on is about to go ahead
        ovx, ovz = fx * sp_, fz * sp_
        for O in self.veh.v.values():
            if O["root"] == W["root"] or O.get("vtype") != "VTLcvp" or not self.veh.alive(O) or self.nv.craft_ship(O) is not None: continue
            rx_, rz_ = O["x"] - x, O["z"] - z; d_ = math.hypot(rx_, rz_)
            if d_ > CRAFT_LOOK_M: continue
            rvx, rvz = (O.get("vx") or 0.0) - ovx, (O.get("vz") or 0.0) - ovz; rv2 = rvx * rvx + rvz * rvz
            tc = max(0.0, min(CRAFT_T, -(rx_ * rvx + rz_ * rvz) / rv2)) if rv2 > 1e-3 else 0.0
            cpa = math.hypot(rx_ + rvx * tc, rz_ + rvz * tc); rest_ = HULLCLEAR_ON and math.hypot(O.get("vx") or 0.0, O.get("vz") or 0.0) < CRAFT_REST_V
            clr_ = self._craft_clear(W, O, rvx, rvz, rx_, rz_) if HULLCLEAR_ON else CRAFT_CLEAR_M   # s8t454 HULLCLEAR
            if cpa >= clr_: continue
            if CRAFTABEAM_ON and d_ - cpa < CRAFT_GAIN_M:   # v59z248: alongside / behind / drawing away - going on brings it no nearer
                self.ctx.inc("ferry_craft_abeam"); continue
            side = wrap(hd_of(rx_, rz_) - hull)   # + = the other craft is to starboard
            if side < -15.0 and d_ > clr_ and not rest_: continue   # on our port side: we stand on (it gives way) - s8t454: one at rest does not
            if abs(side) > CRAFT_ASTERN_DEG: continue   # v59z160 (sim Mimoyecques s8t244: two island Lcvp moored 13 m apart in line, both bows 180 deg - the one ahead
            #   held throttle 0 for the one astern, the one astern for the one ahead; both spun in place 3 min, ferry_craft_avoid 14074): a craft astern is
            #   left behind by going ahead [D]
            self.ctx.inc("ferry_craft_avoid")
            if HULLCLEAR_ON: thr_ = 0.0 if d_ < clr_ + 0.5 * CRAFT_CLEAR_M else thr   # s8t454: the rudder needs the screw - power stays on while there is room to turn
            else: thr_ = 0.0 if (d_ < 2.5 * CRAFT_CLEAR_M or abs(side) < 30.0) else thr
            if HULLCLEAR_ON and abs(side) < 45.0 and cpa < 0.6 * clr_ and sp_ > CRAFT_REST_V and d_ - clr_ < sp_ * CRAFT_STOP_S: thr_ = -1.0; self.ctx.inc("ferry_craft_astern")   # no room left to turn
            if CRAFTABEAM_ON and thr_ == 0.0 and thr > 0:   # v59z248: never held at rest for good by a craft that does not move away
                if now < st.get("cav_off", 0.0): thr_ = thr; self.ctx.inc("ferry_craft_drive_on")
                elif st["spd"] >= BEACH_STILL_MS: st.pop("cav0_t", None)
                elif now - st.setdefault("cav0_t", now) > CRAFT_HOLD_S:
                    st["cav_off"] = now + CRAFT_HOLD_OFF_S; st.pop("cav0_t", None); thr_ = thr; self.ctx.inc("ferry_craft_hold_out")
                    self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: held at rest {CRAFT_HOLD_S:.0f} s by craft {O.get('name')} {d_:.0f} m at {side:+.0f} deg - drives on (rudder starboard), no craft stop for {CRAFT_HOLD_OFF_S:.0f} s")
            if now - st.get("cav_log", -1e9) > 5.0: st["cav_log"] = now; self.ctx.log(f"FERRY trip {st['n']} {st['tpl']}: craft {O.get('name')} {d_:.0f} m at {side:+.0f} deg, closest {cpa:.0f} m in {tc:.0f} s - turn starboard{'' if thr_ else ', throttle off'}")
            return (-sg if rest_ and side > 0.0 else sg), thr_   # s8t454: away from a craft at rest; the rule of the road (starboard) for one under way
        st.pop("cav0_t", None)
        return steer, thr
    def _craft_clear(self, W, O, rvx, rvz, rx, rz):
        """s8t454 HULLCLEAR (rules at HULLCLEAR_ON): the closest-approach distance W has to keep from O - what both hull boxes reach along the miss line
        (square to the relative velocity; at no relative speed the line between them) + CRAFT_GAP_M, at least CRAFT_CLEAR_M"""
        L = math.hypot(rvx, rvz); ux, uz = (-rvz / L, rvx / L) if L > 0.5 else (rx / (math.hypot(rx, rz) or 1.0), rz / (math.hypot(rx, rz) or 1.0)); r = 0.0
        for Q in (W, O):
            ex = (self.nv.sd(Q) or {}).get("extent")
            if not ex: return CRAFT_CLEAR_M
            n = math.hypot(Q.get("fx") or 0.0, Q.get("fz") or 0.0) or 1.0; c = abs(ux * (Q.get("fx") or 0.0) + uz * (Q.get("fz") or 0.0)) / n; s = math.sqrt(max(0.0, 1.0 - c * c))
            r += max(abs(ex["x"][0]), abs(ex["x"][1])) * s + max(abs(ex["z"][0]), abs(ex["z"][1])) * min(1.0, c)
        return max(CRAFT_CLEAR_M, r + CRAFT_GAP_M)
    def _fine_ctl(self, st, x, z, hull, sg):
        """v59z197 FINE ROUTE transit control (see FINE_DEPTH) -> (thr, steer, run): pure pursuit along st['path'] - the farthest point within
        FINE_LOOK_M on a straight line deeper than FINE_DEPTH; throttle off above FINE_SLOW_MS while that aim is FINE_SLOW_DEG off the bow or the
        path point FINE_TURN_LOOK_M ahead is FINE_TURN_DEG off it (a bend coming); run = True at the end of the route (within FINE_APP_M + 12 m of
        the beach on a line over > 0.3 m, or 2 path points left)"""
        pth = st["path"]; bx_, bz_ = st["beach"]["beach"]
        if pth:
            k_ = min(range(min(len(pth), 30)), key=lambda q: (pth[q][0] - x) ** 2 + (pth[q][1] - z) ** 2)
            if k_: del pth[:k_]
        if len(pth) <= 2 or (math.hypot(bx_ - x, bz_ - z) <= FINE_APP_M + 12.0 and self.run_ok((x, z), (bx_, bz_), 0.3, 4.0)):
            return 1.0, self._steer(hull, hd_of(bx_ - x, bz_ - z), st, sg), True
        j_ = 1
        for q in range(1, len(pth)):
            if math.hypot(pth[q][0] - x, pth[q][1] - z) > st.get("look", FINE_LOOK_M): break
            j_ = q
        while j_ > 1 and not self.legs_ok([(x, z), pth[j_]], FINE_DEPTH, 0.0): j_ -= 1
        tgt = pth[j_]; e_ = wrap(hd_of(tgt[0] - x, tgt[1] - z) - hull)
        far_ = pth[min(len(pth) - 1, int(FINE_TURN_LOOK_M / self.nv.cell))]; ef_ = wrap(hd_of(far_[0] - x, far_[1] - z) - hull)
        fb_ = self._fine_bank(); c_ = self.nv.cell
        nar_ = max(float(fb_[int(p[1] / c_), int(p[0] / c_)]) for p in pth[:int(FINE_NARROW_LOOK_M / c_) + 1])
        thr = 0.0 if ((abs(e_) > FINE_SLOW_DEG or abs(ef_) > FINE_TURN_DEG) and st["spd"] > FINE_SLOW_MS) or (nar_ >= FINE_NARROW_SH and st["spd"] > FINE_NARROW_MS) else 1.0
        return thr, self._steer(hull, hd_of(tgt[0] - x, tgt[1] - z), st, sg), False
    def _steer(self, hull, want, st, sg):
        e = wrap(want - hull); el = e - st["rate"] * LEAD_S
        return max(-1.0, min(1.0, el / STEER_FULL)) * sg
    def _phase(self, st, ph, now, why):
        self.ctx.log(f"FERRY trip {st['n']} {st['tpl']} {st['phase']} -> {ph} after {now - st['tph']:.1f} s: {why}")
        st["res"][st["phase"] + "_s"] = round(now - st["tph"], 1); st["phase"] = ph; st["tph"] = now
    def _out(self, i, s, st, thr, steer, ramp, now, W=None, x=0.0, z=0.0, hull=0.0, dep=0.0):
        if (round(steer, 1), thr) != st["cmd"]: st["cmd"], st["cmd_t"] = (round(steer, 1), thr), now
        self.crew.ctl_drive(i, s, thr, steer, now)
        if self.crew.vwake_on and (thr != 0.0 or abs(steer) > 0.05) and now - s.get("wake_t", 0) > 0.5: s["wake_t"] = now; self.ctx.send(f"vwake {i}")   # [D] as crew.drive (a hanging boat may sleep)
        if s.get("ctlx1") != ramp or now - s.get("ctlx1_t", 0) > 0.5: s["ctlx1"] = ramp; s["ctlx1_t"] = now; self.ctx.send(f"ctlx {i} 1 {ramp:.1f}")
        if W is not None and now - st["log_t"] > 3.0:
            st["log_t"] = now
            self.ctx.log(f"FERRY bot{i} {W['name']} trip {st['n']} {st['phase']} pos ({x:.0f},{z:.0f}) hd {hull:.0f} spd {st['spd']:.1f} rate {st['rate']:+.1f} depth {dep:.1f}"
                          f" steer {steer:+.2f} thr {thr:+.0f} ramp {ramp:+.0f} sign {self.crew._sign(W, 1):+.0f} crew {W.get('crew')}")
        return True
    def mean_load(self, t, n=6):
        """v59z48: mean loading seconds (first man seated -> boat leaves) of team t's last n trips, None before 2 trips"""
        q = [x[1] for x in self.loads if x[0] == t][-n:]
        return sum(q) / len(q) if len(q) >= 2 else None
    def note_exit(self, i, W, now):
        """v59z15: any boat exit (also a boat the human or nobody drives) walks the man out over the ramp first (USER s8t44: 'I landed one of the
        japanese transport ships and only one bot was able to run out')"""
        if self._deckwalked(W): self.ctx.inc("ferry_exit_lct_skip"); return   # s8t457 LCXLCT
        self.exiting[i] = (W["root"], now)
    def _deckwalked(self, W):
        """s8t457 LCXLCT (rules at LCXLCT_ON): craft W is one naval's deck walk covers"""
        nv = self.nv
        try: return bool(LCXLCT_ON and W is not None and getattr(nv, "lctwalk", False) and nv._lct_big(W) and nv.deck((W.get("name") or "").lower()) is not None)
        except Exception: return False
    def exit_life(self, now):
        """v59z225 THE EXIT WATCH ENDS WITH THE LIFE. FACTS: sim s325_mimo2 bot19 landed (RAMP 20:34:36), fakedll 'DEATH bot19 team2 by shell' 20:34:38,
        'LCEXIT dropped: not in infantry list' 20:34:43, then 20:34:58 'LCEXIT bot19 still at the boat after 20 s at (1005.9,26.7,1558.7)' - an island spawn
        point (WETHOLD there the same second) - and a bogus ferry_exit_timeout; real round 2 (v59z218): bot40 VANISH 23:59:31 in LCEXIT, 'SPAWNSEL bot40 t2
        dead -> seat in C47' 23:59:33, and 50 s later 00:00:21 'LCEXIT bot40 still at the boat after 20 s at (1101.8,149.7,779.7)' as he left the C47 seat.
        Nothing cleared self.exiting on a death (only exit_step, seat_here, cmdsupport GET IN, seatswap). RULE [D], once per loop (crew.tick ->
        naval.posts_tick -> tick, before the bots' turns): the watch ends when the man is dead by the brain's own signs - no row (kind 1 / 2) for
        EXIT_GONE_S (spawnsel's v59z101 rule: a dead man has no row in the state packet; the main loop drops plans after the same 2 s), back after a
        shorter gap more than EXIT_JUMP_M from where he left (the main loop's v59z178 RESPAWN_JUMP_M), or on foot with a dying row. NOT health 0
        (review s8t325): health.dead reads 0 for LIVING men right after a respawn / seat exit - exactly when LCTRAP / LCVPRAMP start a watch (real round 2
        bot45: LCTRAP 23:51:45, 'AB death ... health 0.0/30' 23:51:47, 'SPAWNSEL dead' 23:51:48, then 'LCEXIT bot45 off the boat after 7.1 s' 23:51:49 and
        swam on; 20261129_200352 bot50, 20261129_172844 bot37 the same); a dead man has no row, which the 2 s rule catches. NOT a soldier-object change: the DLL re-links a
        man's row to another soldier object as he leaves a seat (RELINK: ab.py v34c, air.py v59z185) - exactly where the exit watch starts"""
        gn_ = self.__dict__.setdefault("_exgone", {}); ls_ = self.__dict__.setdefault("_exlast", {})
        for d_ in (gn_, ls_):
            for j in [j for j in d_ if j not in self.exiting]: d_.pop(j, None)
        if not self.exiting: return
        for j in list(self.exiting):
            bj = self.ctx.bots.get(j); why_ = None
            if bj is None or bj.get("kind") not in (1, 2):
                g_ = gn_.setdefault(j, now)
                if now - g_ >= EXIT_GONE_S: why_ = f"no row for {now - g_:.1f} s - dead"
            else:
                g_ = gn_.pop(j, None); l_ = ls_.get(j); x_, z_ = bj.get("x"), bj.get("z")
                foot_ = bj.get("seated") != 1 and bj.get("veh") in (None, "0x00000000", "0")
                if g_ is not None and l_ is not None and x_ is not None and math.hypot(x_ - l_[0], z_ - l_[1]) > EXIT_JUMP_M: why_ = f"back after {now - g_:.1f} s, {math.hypot(x_ - l_[0], z_ - l_[1]):.0f} m from where he left - a new life"
                elif foot_ and bj.get("dying") == 1: why_ = "dying row"
                if x_ is not None: ls_[j] = (x_, z_)
            if why_ is None: continue
            e_ = self.exiting.pop(j, None); gn_.pop(j, None); ls_.pop(j, None); self.ctx.inc("ferry_exit_dead")
            if (self.ctx.plan.get(j) or {}).get("state") == "LCEXIT": self.ctx.plan.pop(j, None)
            if self.ctx.stats["ferry_exit_dead"] <= EXIT_DEAD_LOG_N: self.ctx.log(f"LCEXIT bot{j} exit watch ended after {now - e_[1]:.1f} s: {why_}")
    # ------------------------------------------------------------------ s8t361 LCEXITMEM (rules at LCEXITMEM_ON)
    def _lcx_exc(self, where, e):
        self.ctx.inc("ferry_exit_xmem_exc")
        if self.ctx.rn("ferry_exit_xmem_exc") <= 3: self.ctx.log(f"LCXROUTE exception in {where}: {e!r}")
    def _lcx_ex(self, W):
        """s8t361 LCEXITMEM REVIEW: craft W's hull box as exit_step / trap_tick use it (naval.json extent, else +-2 x +-7 m) -> local (x0, x1, z0, z1)"""
        ex = self.nv.sd(W).get("extent") or {"x": [-2, 2], "z": [-7, 7], "y": [-2, 3]}
        return float(ex["x"][0]), float(ex["x"][1]), float(ex["z"][0]), float(ex["z"][1])
    def _lcx_boxes(self, W, hull=False):
        """s8t361: craft W's hull box (_lcx_ex = exit_step's; + the ramp zone EXIT_RAMP_M past the bow while the ramp is known down) grown by LCX_HIT_M
        (a walk leg through it runs through the hull) and by LCX_PAD_M (the corners a walk goes round by) -> two local (x0, x1, z0, z1). hull (ROUTE REVIEW):
        the LCTRAP box (hull + 0.3 m across, + 0.5 m along) and the hull box grown by LCX_PAD_M, no ramp zone"""
        x0, x1, z0, z1 = self._lcx_ex(W)
        if hull: return (x0 - 0.3, x1 + 0.3, z0 - 0.5, z1 + 0.5), (x0 - LCX_PAD_M, x1 + LCX_PAD_M, z0 - LCX_PAD_M, z1 + LCX_PAD_M)
        if hasattr(self.nv, "ramp_down") and self.nv.ramp_down(W): z1 += EXIT_RAMP_M
        return (x0 - LCX_HIT_M, x1 + LCX_HIT_M, z0 - LCX_HIT_M, z1 + LCX_HIT_M), (x0 - LCX_PAD_M, x1 + LCX_PAD_M, z0 - LCX_PAD_M, z1 + LCX_PAD_M)
    def _lcx_leg_ok(self, W, a, c, s0=0.0, s1=0.0, wet_ok=False):
        """s8t361 ROUTE REVIEW: True when the local leg a -> c of a walk round craft W crosses no bad walking cell (_lcx_bad) - every 1 m cell of the walking
        map the leg passes (exact: one test inside each piece between grid-line crossings), c's cell included, the first s0 m (his own spot) and the last
        s1 m (a route point's own cell) left out; wet_ok: deep water is no bar (his route point lies in deep water - a swim his route chose, not the detour)"""
        A = self.nv.to_world(W, a[0], a[1]); C = self.nv.to_world(W, c[0], c[1]); dx, dz = C[0] - A[0], C[1] - A[1]; L = math.hypot(dx, dz)
        if L < 1e-6: return True   # no leg (its end is the last leg's end)
        t0 =min(1.0, max(0.0, s0) / L); t1 = max(t0, 1.0 - max(0.0, s1) / L); ts = [t0, t1]
        if t1 - t0 < 1e-9: return True
        for p_, d_ in ((A[0], dx), (A[1], dz)):
            if abs(d_) < 1e-12: continue
            lo_, hi_ = sorted((p_ + d_ * t0, p_ + d_ * t1))
            ts += [(g_ - p_) / d_ for g_ in range(int(math.floor(lo_)) + 1, int(math.floor(hi_)) + 1)]
        ts.sort()
        for k in range(len(ts) - 1):
            if ts[k + 1] - ts[k] < 1e-9: continue
            tm = 0.5 * (ts[k] + ts[k + 1])
            if self._lcx_bad(A[0] + dx * tm, A[1] + dz * tm, wet_ok): return False
        return True
    def _lcx_bad(self, x, z, wet_ok=False):
        """s8t361: True when (x, z) is no place to walk round a craft by - off the walking map, a blocked or a deep-water cell (wet_ok: deep water is no bar)"""
        nav = getattr(self.crew, "nav", None)
        if nav is None or getattr(nav, "grid", None) is None: return False
        k = nav._k(x, z)
        if k is None or nav.grid[k]: return True
        if wet_ok: return False
        wt = getattr(nav, "water", None)
        return bool(wt is not None and wt[k])
    def _lcx_path(self, W, P, Q, pref=0):
        """s8t361: world points from P to Q round craft W's hull box (its grown corners, then Q) -> (list, side), ([Q], 0) when the straight leg is clear,
        None when there is no way round"""
        hit, big = self._lcx_boxes(W); y_ = W.get("y") or 0.0
        lp = self.nv.to_local(W, P[0], y_, P[1]); lq = self.nv.to_local(W, Q[0], y_, Q[1]); P_, Q_ = (lp[0], lp[2]), (lq[0], lq[2])
        if hit[0] < P_[0] < hit[1] and hit[2] < P_[1] < hit[3]: hit, big = self._lcx_boxes(W, hull=True)   # s8t361 ROUTE REVIEW: from the margin / ramp zone round the hull only
        if not _seg_box(P_[0], P_[1], Q_[0], Q_[1], hit): return [tuple(Q)], 0
        r_ = _box_round(P_, Q_, hit, big, lambda c: LCX_WET_M if self._lcx_bad(*self.nv.to_world(W, c[0], c[1])) else 0.0, pref,
                        lambda a, c, f0, f1: self._lcx_leg_ok(W, a, c, LCX_START_M if f0 else 0.0))   # s8t361 ROUTE REVIEW: clean legs only
        if r_ is None: return None
        return [self.nv.to_world(W, c[0], c[1]) for c in r_[0] if math.hypot(c[0] - Q_[0], c[1] - Q_[1]) > 0.3] + [tuple(Q)], r_[1]
    def _lcx_note(self, i, W, now):
        """s8t361 ROUTE: bot i got off craft W - his walk legs keep round its hull LCX_MEM_S (exit_route, Mover.step's hook ctx.lcexit_route)"""
        y_ = (self.ctx.bots.get(i) or {}).get("y")   # s8t367 lcxwallup: his height on leaving = ground level outside (trap_tick)
        self.__dict__.setdefault("_xmem", {})[i] = (W["root"], now, y_); self.ctx.lcexit_route = self.exit_route; self.ctx.inc("ferry_exit_xmem")
    def _lcx_trap(self, j, W, now):
        """s8t361 REPEAT: LCTRAP took bot j out of craft W -> the LCX_REP_N-th time in LCX_REP_S marks this exit watch for the walk to the far corner"""
        try:
            rq_ = self.__dict__.setdefault("_xrep", {}); k_ = (j, W["root"])
            L_ = [t_ for t_ in rq_.get(k_, ()) if now - t_ < LCX_REP_S] + [now]; rq_[k_] = L_
            for q_ in [q_ for q_, v_ in rq_.items() if now - v_[-1] >= LCX_REP_S]: rq_.pop(q_, None)
            if len(L_) >= LCX_REP_N: self.__dict__.setdefault("_xrepf", {})[j] = (W["root"], self.exiting[j][1], len(L_)); self.ctx.inc("ferry_exit_xrep")
        except Exception as e: self._lcx_exc("trap", e)
    def _lcx_far(self, i, b, W, e, now):
        """s8t361 SIDE / REPEAT: the way-on side (+1 = the craft's right, -1 its left, 0 unknown) of this exit watch, from the plan the exit walk replaces
        (his walk route: the first point LCX_SIDE_M or more from the craft, else its last point; else his objective / the point he boarded for), cached
        per exit -> dict(root, eid, side, rep, ...) or None"""
        try:
            xd_ = self.__dict__.setdefault("_xfar", {}); xf_ = xd_.get(i)
            if xf_ is not None and xf_["root"] == e[0] and xf_["eid"] == e[1]: return xf_
            pl = self.ctx.plan.get(i) or {}; wy_ = None; src_ = "nothing"
            if pl.get("state") not in ("LCEXIT", "BOARD"):
                rt_ = [q for q in (pl.get("via_path") or ()) if q] or [q for q in (pl.get("wp2d_pts") or ()) if q] or ([pl["target"]] if pl.get("target") else [])
                if rt_: wy_ = next((q for q in rt_ if math.hypot(q[0] - W["x"], q[1] - W["z"]) >= LCX_SIDE_M), rt_[-1]); src_ = "route"
            if wy_ is None:
                cps_ = self.crew.cp_list() or {}; w_ = (self.want.get(W["root"]) or {}).get(i); cp_ = pl.get("cp") if pl.get("cp") in cps_ else (w_[0] if w_ else None)
                if cp_ in cps_: wy_ = (cps_[cp_][0], cps_[cp_][1]); src_ = f"objective {cp_}"
            side = 0
            if wy_ is not None:
                lx_ = self.nv.to_local(W, wy_[0], W.get("y") or 0.0, wy_[1])[0]; side = 1 if lx_ > 0.5 else -1 if lx_ < -0.5 else 0
            rf_ = (self.__dict__.get("_xrepf") or {}).get(i)
            xf_ = xd_[i] = dict(root=e[0], eid=e[1], side=side, way=wy_, src=src_, rep=bool(rf_ and rf_[0] == e[0] and rf_[1] == e[1] and side), n=rf_[2] if rf_ else 1)
            for q_ in [q_ for q_, v_ in xd_.items() if now - v_["eid"] > 2.0 * EXIT_S]: xd_.pop(q_, None)
            return xf_
        except Exception as e_: self._lcx_exc("far", e_); return None
    def _lcx_corner(self, W, side):
        """s8t361: the grown box's corner beyond the bow (ramp zone included) on side 'side' -> world (x, z) when it is an open dry walking cell, else None"""
        if not side: return None
        _, big = self._lcx_boxes(W); c_ = self.nv.to_world(W, big[1] if side > 0 else big[0], big[3])
        return None if self._lcx_bad(c_[0], c_[1]) else c_
    def _lcx_exit_pts(self, i, b, W, xf_, ex, lz, rdn_):
        """s8t361 SIDE: exit walk points over a ramp known down to the corner on the way-on side -> [ramp point, corner] / [corner], or None (the old lane)"""
        try:
            if not rdn_ or not xf_.get("side"): return None
            c_ = self._lcx_corner(W, xf_["side"])
            if c_ is None: return None
            rz_ = ex["z"][1] + 0.6 * EXIT_RAMP_M; rp_ = self.nv.to_world(W, xf_["side"] * EXIT_FAN_M, rz_)
            if not xf_.get("used"):
                xf_["used"] = True; self.ctx.inc("ferry_exit_xside"); self.ctx.inc("ferry_exit_xside_log")
                if self.ctx.rn("ferry_exit_xside_log") <= LCX_LOG_N:
                    self.ctx.log(f"LCEXIT bot{i} leaves {W['name']} at ({W['x']:.0f},{W['z']:.0f}) over the ramp to its {'right' if xf_['side'] > 0 else 'left'} bow corner ({c_[0]:.1f},{c_[1]:.1f}):"
                                 f" his way on ({xf_['way'][0]:.0f},{xf_['way'][1]:.0f}) from his {xf_['src']}" + (f" - trapped {xf_['n']} times in {LCX_REP_S:.0f} s: walks to that corner before his next plan" if xf_.get("rep") else ""))
            return [c_] if lz >= rz_ - 0.5 else [rp_, c_]
        except Exception as e: self._lcx_exc("exit_pts", e); return None
    def _lcx_far_walk(self, i, b, W, xf_, now):
        """s8t361 REPEAT -> True while bot i, off the hull box after repeat traps, still walks to the far corner (round the hull, within LCX_FAR_R ends it)"""
        try:
            if not xf_.get("rep") or b.get("x") is None: return False
            c_ = self._lcx_corner(W, xf_.get("side"))
            if c_ is None: return False
            d_ = math.hypot(c_[0] - b["x"], c_[1] - b["z"])
            if d_ <= LCX_FAR_R: self.ctx.inc("ferry_exit_xfar_done"); return False
            if d_ > LCX_NEAR_M: return False
            r_ = self._lcx_path(W, (b["x"], b["z"]), c_)
            if r_ is None: return False
            pl = self.ctx.plan.get(i)
            if not pl or pl.get("state") != "LCEXIT": pl = self.ctx.plan[i] = dict(state="LCEXIT", t0=now)
            pl["target"] = r_[0][0]; pl["wp2d_pts"] = r_[0][:6]; self.crew.mover.step(i, b, pl, now); self.ctx.inc("ferry_exit_xfar_walk")
            return True
        except Exception as e: self._lcx_exc("far_walk", e); return False
    def _lcx_side_jump(self, i, b, W, xf_, rdn_, now):
        """s8t361 SIDE JUMP (rules at LCXJUMP_ON), once per exit walk -> True when bot i (in craft W's hull, ramp known down, the bow corner on his way-on
        side no open dry walking cell) starts the s8t354 side jump over that side's gunwale at the first spot from the bow with open dry cells past it"""
        try:
            if xf_.get("sj_chk"): return False
            xf_["sj_chk"] = True; s = xf_.get("side")
            if not rdn_ or not s or b.get("x") is None or b.get("y") is None or self._lcx_corner(W, s) is not None: return False
            if hasattr(self.crew, "bot_swimming") and self.crew.bot_swimming(b): return False
            lt_ = (self.__dict__.get("_sjlast") or {}).get((i, W["root"]))
            if lt_ is not None and now - lt_[1] < SJ_FLIP_S: self.ctx.inc("ferry_exit_xjump_failed"); return False   # his last side jump here timed out: the old lane
            q_ = self._lcx_ex(W); lp_ = self.nv.to_local(W, b["x"], b["y"], b["z"]); lx, lz = lp_[0], lp_[2]
            if not (q_[0] - 0.4 < lx < q_[1] + 0.4 and q_[2] - 0.4 < lz < q_[3] + 0.4): self.ctx.inc("ferry_exit_xjump_notin"); return False   # = side_step's box
            if LCXWALL_ON and s * lx < 0 and abs(lx) >= (q_[1] if lx > 0 else -q_[0]) - LCX_WALL_M:   # s8t367 lcxwallside (2): at the far gunwale -> over the near one
                s = 1 if lx > 0 else -1; self.ctx.inc("ferry_exit_xjump_near")
                if self.ctx.rn("ferry_exit_xjump_near") <= LCX_LOG_N:
                    self.ctx.log(f"LCEXIT bot{i} at the {'starboard' if s > 0 else 'port'} gunwale of {W['name']} (lx {lx:+.1f}) - jumps over that side, not across the hull")
            edge_ = q_[1] if s > 0 else q_[0]; ds_ = [0.5 * k for k in range(1, int(SJ_OUT_M / 0.5 + 1e-6) + 1)]; z_ = q_[3] - 1.0; lz_ = None
            if LCXJUMPFIX_ON:   # s8t365 LCXJUMPFIX (rules at LCXJUMPFIX_ON): a spot aft of the raised bow first, the bow only when none
                for z0_ in (q_[3] - 1.0 - LCX_BOW_SKIP_M, q_[3] - 1.0):
                    z_ = z0_; zmin_ = q_[2] + 1.0 if z0_ < q_[3] - 1.0 else max(q_[2] + 1.0, z0_ - LCX_BOW_SKIP_M + 1.0)
                    while z_ >= zmin_ - 1e-6:
                        if not any(self._lcx_bad(*self.nv.to_world(W, edge_ + s * d_, z_)) for d_ in ds_): lz_ = z_; break
                        z_ -= 1.0
                    if lz_ is not None: break
                if lz_ is not None and lz_ < q_[3] - 1.0: self.ctx.inc("ferry_exit_xjump_aft")
                z_ = q_[2]   # (the old loop below does not run)
            while z_ >= q_[2] + 1.0 - 1e-6:
                if not any(self._lcx_bad(*self.nv.to_world(W, edge_ + s * d_, z_)) for d_ in ds_): lz_ = z_; break
                z_ -= 1.0
            if lz_ is None: self.ctx.inc("ferry_exit_xjump_none"); return False
            self.side_start(i, b, W, now, None, side=s, lz=lz_, box=q_)
            sj_ = self._sj[i]; sj_["lcx"] = True; sj_["y0"] = -1e9   # no drop rule: a man stepping down from the bow into the hull is not out
            self.ctx.inc("ferry_exit_xjump"); self.ctx.inc("ferry_exit_xjump_log")
            if self.ctx.rn("ferry_exit_xjump_log") <= LCX_LOG_N:
                lw_ = self.nv.to_world(W, edge_ + s * SJ_OUT_M, lz_)
                self.ctx.log(f"LCEXIT bot{i} in {W['name']} at ({W['x']:.0f},{W['z']:.0f}) at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}): the {'right' if s > 0 else 'left'} bow corner on his way on"
                             f" ({xf_['way'][0]:.0f},{xf_['way'][1]:.0f}) is no open dry ground - jumps over the {'right' if s > 0 else 'left'} gunwale at lz {lz_:+.1f} to ({lw_[0]:.1f},{lw_[1]:.1f})")
            return True
        except Exception as e: self._lcx_exc("side_jump", e); return False
    def _beach_stop(self, st, x, z, fxb, fzb, ex_, dep_g, thr):
        """s8t369 BEACHSTOP (rule at BEACHSTOP_ON): the run-phase throttle - 0 (astern above BS_BRAKE_V onto dry ground) while faster than BS_V with the
        point BS_LOOK_S of travel ahead of the bow shallower than BS_DEPTH_M and hull / bow still deeper; else thr unchanged"""
        if st["spd"] <= BS_V or dep_g <= BS_DEPTH_M: return thr
        la_ = (ex_["z"][1] + 1.0) + st["spd"] * BS_LOOK_S; dla_ = self.nv.depth(x + fxb * la_, z + fzb * la_)
        if dla_ >= BS_DEPTH_M: return thr
        t_ = -1.0 if (st["spd"] > BS_BRAKE_V and dla_ < 0.0) else 0.0; self.ctx.inc("ferry_beachstop" + ("_brake" if t_ < 0 else ""))
        return t_
    # ------------------------------------------------------------------ s8t369 BEACHLEFT (rules at BEACHLEFT_ON)
    def beach_noride(self, i, W, now):
        """True when craft W is a landing craft lying beached (naval.beached - a moored boat is not): no man boards it (crew.board_step)"""
        if not BEACHLEFT_ON or W is None or W.get("vtype") != "VTLcvp" or W.get("x") is None: return False
        try: return bool(self.nv.beached(W, now))
        except Exception: return False
    def _bl_side(self, i, b, W, xf_, now):
        """STRAND: the gunwale a man stuck in beached craft W jumps over -> (side, lz, side_pick scores) or None (no position / no score)"""
        try:
            if b.get("x") is None or b.get("y") is None: return None
            s, lz0, res = self.side_pick(W, b)
            by_ = {r_[3]: r_ for r_ in res}; w_ = (xf_ or {}).get("side") or 0
            if w_ and by_.get(w_) is not None and by_[w_][0] < 0: s = w_   # his way-on side has land
            lt_ = (self.__dict__.get("_sjlast") or {}).get((i, W["root"]))
            if lt_ is not None and now - lt_[1] < SJ_FLIP_S and lt_[0] == s: s = -s; self.ctx.inc("ferry_beachleft_flip")
            return s, lz0, res
        except Exception as e: self._lcx_exc("bl_side", e); return None
    def _bl_lane(self, i, W, ex, xf_, dflt):
        """LANE: the open dry exit point over the bow of beached craft W nearest his way on (else nearest the default lane point) -> world (x, z) or None"""
        try:
            z1 = float(ex["z"][1]); _, big = self._lcx_boxes(W)
            cs_ = [self.nv.to_world(W, k * EXIT_FAN_M, z1 + EXIT_BOW_M) for k in (-2, -1, 0, 1, 2)] + [self.nv.to_world(W, big[0], big[3]), self.nv.to_world(W, big[1], big[3])]
            ok_ = [c for c in cs_ if not self._lcx_bad(c[0], c[1])]
            if not ok_: self.ctx.inc("ferry_beachleft_lane_none"); return None
            wy_ = (xf_ or {}).get("way") or dflt
            return min(ok_, key=lambda c: math.hypot(c[0] - wy_[0], c[1] - wy_[1]))
        except Exception as e: self._lcx_exc("bl_lane", e); return None
    def _bl_near(self, b, now):
        """ROUTE: the nearest landing craft lying beached at rest (on no ship) within LCX_NEAR_M of man b, else None (the craft list cached 0.5 s)"""
        c_ = self.__dict__.get("_blc")
        if c_ is None or now - c_[0] > 0.5:
            L = [W for W in self.veh.v.values() if W.get("vtype") == "VTLcvp" and W.get("x") is not None and self.veh.alive(W) and (W.get("speed") or 0.0) <= 1.5
                 and self.nv.craft_ship(W) is None and self.nv.beached(W, now)]
            c_ = self._blc = (now, L)
        best = None; bd = 1e18
        for W in c_[1]:
            if abs(W["x"] - b["x"]) > LCX_NEAR_M or abs(W["z"] - b["z"]) > LCX_NEAR_M: continue
            d_ = math.hypot(W["x"] - b["x"], W["z"] - b["z"])
            if d_ < bd: bd = d_; best = W
        return best
    def _bl_tgt(self, W, q, big):
        """ROUTE: a walk target at local q on beached craft W's hull -> the nearest open point of the grown box 'big' edge (world), else None"""
        x0, x1, z0, z1 = big; qx, qz = min(max(q[0], x0), x1), min(max(q[1], z0), z1)
        cs_ = sorted(((x0, qz), (x1, qz), (qx, z0), (qx, z1)), key=lambda c: math.hypot(c[0] - q[0], c[1] - q[1]))
        for c in cs_:
            w_ = self.nv.to_world(W, c[0], c[1])
            if not self._lcx_bad(w_[0], w_[1]): return w_
        return None
    def exit_route(self, i, b, pts, now):
        """s8t361 LCEXITMEM ROUTE (rules at LCEXITMEM_ON), Mover.step's hook (ctx.lcexit_route): bot i's walk points pts (pts[0] = this tick's target) -> the
        list with the corners of the remembered craft's grown hull box put in before the first of LCX_LEGS legs that runs through its hull box (route points
        on the hull left out), or None (no fresh exit memory / nothing in the way / no way round / s8t361 ROUTE REVIEW: no way round with clean legs; he or
        this tick's target in the LCTRAP box; he or it in the margin / ramp zone -> legs tested against the LCTRAP box, round the hull box without the ramp zone)"""
        if not LCEXITMEM_ON or not pts: return None
        xm_ = self.__dict__.get("_xmem") or {}; m_ = xm_.get(i); bl_ = False
        if m_ is not None and now - m_[1] > LCX_MEM_S: xm_.pop(i, None); m_ = None
        if m_ is None:
            if not BEACHLEFT_ON or b.get("x") is None: return None
            Wb_ = self._bl_near(b, now)   # s8t369 BEACHLEFT ROUTE (rules at BEACHLEFT_ON): a beached hull near any man on foot is in his way, no time limit
            if Wb_ is None: return None
            m_ = (Wb_["root"], now); bl_ = True
        W = self.veh.v.get(m_[0])
        if W is None or b.get("x") is None or W.get("x") is None or not self.veh.alive(W): return None
        if abs(W["x"] - b["x"]) > LCX_NEAR_M or abs(W["z"] - b["z"]) > LCX_NEAR_M or (W.get("speed") or 0.0) > 1.5 or self.nv.craft_ship(W) is not None: return None
        hit, big = self._lcx_boxes(W); tb_, bh_ = self._lcx_boxes(W, hull=True); y_ = W.get("y") or 0.0
        def loc(p): q = self.nv.to_local(W, p[0], y_, p[1]); return (q[0], q[2])
        def inb(q, h=None): h = h or hit; return h[0] < q[0] < h[1] and h[2] < q[1] < h[3]
        P = loc((b["x"], b["z"]))
        if inb(P, tb_): return None   # on the craft: LCTRAP and the exit walk (s8t361 ROUTE REVIEW: the LCTRAP box, not the grown one)
        L = [loc(q) for q in pts]
        if inb(L[0], tb_):   # this tick's target lies on the craft (a walk to it)
            if BEACHLEFT_ON and (bl_ or self.nv.beached(W, now)):   # s8t369 BEACHLEFT ROUTE: not into a landed craft - to the nearest open point by it
                t_ = self._bl_tgt(W, L[0], bh_)
                if t_ is not None:
                    self.ctx.inc("ferry_beachleft_tgt"); lg_ = self.__dict__.setdefault("_bllog", {})
                    if now - lg_.get(i, -1e9) > 5.0 and self.ctx.rn("ferry_beachleft_tgt") <= 2000:
                        lg_[i] = now; self.ctx.inc("ferry_beachleft_tlog")
                        if self.ctx.rn("ferry_beachleft_tlog") <= BL_LOG_N:
                            self.ctx.log(f"LCXROUTE bot{i} ({(self.ctx.plan.get(i) or {}).get('state')}) at ({b['x']:.1f},{b['z']:.1f}): target ({pts[0][0]:.1f},{pts[0][1]:.1f}) lies in beached"
                                         f" {W['name']} ({W['x']:.0f},{W['z']:.0f}) - walks to ({t_[0]:.1f},{t_[1]:.1f}) beside it, not in")
                    self.ctx.__dict__.setdefault("lcx_tgt", {})[i] = (t_[0], t_[1], now)   # s8t369 review BEACHLEFT ROUTE: Mover.step judges arrival on this moved point
                    return [t_]
            return None
        if inb(P) or inb(L[0]): hit, big = tb_, bh_; self.ctx.inc("ferry_exit_xroute_hull")   # s8t361 ROUTE REVIEW: he or it in the margin / ramp zone - round the hull only
        keep = [k for k in range(len(L)) if k == 0 or not inb(L[k])]
        Wp = [(pts[k][0], pts[k][1]) for k in keep]; Lk = [L[k] for k in keep]; prev = P; sd_ = self.__dict__.setdefault("_xsd", {})
        for n in range(min(len(Lk), LCX_LEGS)):
            if _seg_box(prev[0], prev[1], Lk[n][0], Lk[n][1], hit):
                ps_ = sd_.get(i); st_ = {}; mo_ = {}; s0_ = LCX_START_M if n == 0 else LCX_END_M
                qw_ = self._lcx_bad(Wp[n][0], Wp[n][1]) and not self._lcx_bad(Wp[n][0], Wp[n][1], True)   # his route point lies in deep water
                def legok(a, c, f0, f1):   # s8t361 ROUTE REVIEW: the walking map along every leg (memo: the ways share legs)
                    k_ = (a, c, f0, f1)
                    if k_ not in mo_: mo_[k_] = self._lcx_leg_ok(W, a, c, s0_ if f0 else 0.0, LCX_END_M if f1 else 0.0, qw_ and f1)
                    return mo_[k_]
                cf_ = lambda c: LCX_WET_M if self._lcx_bad(*self.nv.to_world(W, c[0], c[1])) else 0.0; pf_ = ps_[0] if ps_ and now - ps_[1] < 2.0 else 0
                r_ = _box_round(prev, Lk[n], hit, big, cf_, pf_, legok, st_)
                if r_ is None and st_.get("unclean") and LCXWALL_ON:   # s8t367 lcxwallside (4): no clean way round -> the cheapest way round (wet corners cost LCX_WET_M), not into the hull side
                    def legwet(a, c, f0, f1):   # review [8]: walls / off-map cells still bar a leg, deep water does not (sampled every 0.5 m)
                        n_ = max(1, int(math.hypot(c[0] - a[0], c[1] - a[1]) / 0.5))
                        return not any(self._lcx_bad(*self.nv.to_world(W, a[0] + (c[0] - a[0]) * k / n_, a[1] + (c[1] - a[1]) * k / n_), True) for k in range(1 if f0 else 0, n_ + 1))
                    r_ = _box_round(prev, Lk[n], hit, big, cf_, pf_, legwet, None)
                    if r_ is not None: self.ctx.inc("ferry_exit_xroute_wet")
                if r_ is None and st_.get("unclean"):
                    self.ctx.inc("ferry_exit_xroute_unclean"); lg_ = self.__dict__.setdefault("_xlog", {})
                    if now - lg_.get(i, -1e9) > 5.0:
                        lg_[i] = now; self.ctx.inc("ferry_exit_xroute_ulog")
                        if self.ctx.rn("ferry_exit_xroute_ulog") <= LCX_LOG_N:
                            self.ctx.log(f"LCXROUTE bot{i} at ({b['x']:.1f},{b['z']:.1f}) left {W['name']} ({W['x']:.0f},{W['z']:.0f}) {now - m_[1]:.0f} s ago: walk leg {n + 1} to"
                                         f" ({Wp[n][0]:.1f},{Wp[n][1]:.1f}) runs through its hull - all {st_['unclean']} ways round cross blocked / deep / off-map cells: no detour")
                    return None
                if r_ is None: self.ctx.inc("ferry_exit_xroute_noway"); return None
                sd_[i] = (r_[1], now); cw_ = [self.nv.to_world(W, c[0], c[1]) for c in r_[0]]; self.ctx.inc("ferry_exit_xroute")
                lg_ = self.__dict__.setdefault("_xlog", {})
                if now - lg_.get(i, -1e9) > 5.0:
                    lg_[i] = now; self.ctx.inc("ferry_exit_xroute_log")
                    if self.ctx.rn("ferry_exit_xroute_log") <= LCX_LOG_N:
                        self.ctx.log(f"LCXROUTE bot{i} at ({b['x']:.1f},{b['z']:.1f}) left {W['name']} ({W['x']:.0f},{W['z']:.0f}) {now - m_[1]:.0f} s ago: walk leg {n + 1} to"
                                     f" ({Wp[n][0]:.1f},{Wp[n][1]:.1f}) runs through its hull - round it by " + ", ".join(f"({x_:.1f},{z_:.1f})" for x_, z_ in cw_))
                return Wp[:n] + cw_ + Wp[n:]
            prev = Lk[n]
        if len(Wp) < len(pts): self.ctx.inc("ferry_exit_xroute_skip"); return Wp
        return None
    def exit_step(self, i, b, now):
        """v59z14 -> True while bot i (out of its beached boat) still stands inside the boat's hull box: it walks out over the ramp - a point
        EXIT_BOW_M past the bow - before the normal planner takes it (s8t43 FACT: bot15 left the Daihatsu onto its floor, y 22.5 over terrain 20.1,
        walked toward its objective behind the boat into the side wall: STUCK 'above ground 2.24 m', still 50+ s)"""
        e = self.exiting.get(i)
        if e is None: return False
        def done_():
            self.exiting.pop(i, None)
            if (self.ctx.plan.get(i) or {}).get("state") == "LCEXIT": self.ctx.plan.pop(i, None)
        W = self.veh.v.get(e[0])
        if self._deckwalked(W): done_(); (self.__dict__.get("_sj") or {}).pop(i, None); self.ctx.inc("ferry_exit_lct_drop"); return False   # s8t457 LCXLCT
        if (self.ctx.plan.get(i) or {}).get("why") == "player GET IN": self.exiting.pop(i, None); self.ctx.inc("ferry_exit_getin"); return False   # v59z219 ([V 00:00:03-26]: the exit walk overwrote 6 of 8 GET IN plans)
        sj_ = (self.__dict__.get("_sj") or {}).get(i)
        if sj_ is not None and sj_["root"] == e[0] and sj_["eid"] == e[1]: return self.side_step(i, b, W, sj_, now)   # s8t354 SIDE JUMP
        if W is None or now - e[1] > EXIT_S or b.get("veh") not in (None, "0x00000000", "0"):
            if W is not None and now - e[1] > EXIT_S: self.ctx.inc("ferry_exit_timeout"); self.ctx.log(f"LCEXIT bot{i} still at the boat after {EXIT_S:.0f} s at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f})")
            if b.get("veh") in (None, "0x00000000", "0") or W is None or now - e[1] > EXIT_S: done_()
            return False
        xf_ = self._lcx_far(i, b, W, e, now) if LCEXITMEM_ON else None   # s8t361 LCEXITMEM SIDE / REPEAT: read from the plan the exit walk replaces (rules at LCEXITMEM_ON)
        ex = self.nv.sd(W).get("extent") or {"x": [-2, 2], "z": [-7, 7], "y": [-2, 3]}
        lx, ly, lz = self.nv.to_local(W, b["x"], b["y"], b["z"])
        inside = ex["x"][0] - 0.3 <= lx <= ex["x"][1] + 0.3 and ex["z"][0] - 0.5 <= lz <= ex["z"][1] + 0.5 and ly > ex["y"][0] - 1.0
        if not inside and ex["x"][0] - 1.0 <= lx <= ex["x"][1] + 1.0 and ex["z"][1] < lz <= ex["z"][1] + EXIT_RAMP_M: inside = True; self.ctx.inc("ferry_exit_ramp_zone")   # v59z59
        if not inside:
            if ex["z"][1] < lz < ex["z"][1] + 12.0 and abs(lx) <= max(abs(ex["x"][0]), abs(ex["x"][1])) + 3.0 and hasattr(self.nv, "note_ramp"):   # v59z202 RAMP MEMORY: out past the bow = the ramp is down (v59z205: proven; a stale position far off is no proof)
                self.nv.note_ramp(W, now, f"bot{i} walked out past the bow", proven=True)
            if xf_ is not None and self._lcx_far_walk(i, b, W, xf_, now): return True   # s8t361 REPEAT: on to the far corner before his next plan
            if LCEXITMEM_ON: self._lcx_note(i, W, now)   # s8t361 ROUTE: his walk keeps round this hull LCX_MEM_S
            done_(); self.ctx.inc("ferry_exit_out"); self.ctx.log(f"LCEXIT bot{i} off the boat after {now - e[1]:.1f} s at ({b['x']:.1f},{b['z']:.1f})"); return False
        if hasattr(self.nv, "home_afloat") and now - self.__dict__.setdefault("_exhome", {}).get(i, -1e9) >= 1.0 and now - (self.crew.__dict__.get("bailed") or {}).get((i, W["root"]), -1e9) >= 60.0:
            self._exhome[i] = now   # v59z219: the craft floats at its own mooring - a seat instead of the walk to the closed bow
            if self.nv.home_afloat(W, now):
                r_ = self.seat_here(i, b, W, now)
                if r_ == "seat": self.exiting.pop(i, None); self.ctx.inc("ferry_exit_home_seat"); return False
                if r_ in ("full", None) and self.side_ok(W, b): self.side_start(i, b, W, now, r_ or "no ride"); return True   # s8t354: no bow walk in a craft without a ramp
                if r_ == "full": done_(); self.ctx.inc("ferry_exit_home_seat"); return False
        tx, tz = self.nv.to_world(W, ((i * 7 + int(e[1])) % 5 - 2) * EXIT_FAN_M, ex["z"][1] + EXIT_BOW_M)   # v59z202: 5 exit lanes across the bow (another lane on the next exit walk: sim bot15 timed out twice in one)
        # v59z45 (s8t85, see drive): inside the hull STRAND_IN_S with nobody driving and no trip -> take the empty driver seat; the drive starts in
        # the ramp phase ('stranded boat'), the ramp drops, everyone walks out. At most STRAND_TRIES per bot per boat [D]
        # v59z167 (USER 2026-11-22 17:00 test: 'allied bots still getting stuck in their landing crafts at their destinations'. FACTS [V log]: 24
        # 'stranded ... takes the driver seat' lines; trip 8: LCVPOUT bot56 17:08:53 (ramp down), 'SEATED bot56 ended' 17:08:56 (the seat-exit
        # animation ~3 s), 'stranded' 17:08:56, 'off the boat after 4.0 s' 17:08:57 - the ramp WAS down; the clock ran from the E press, so every
        # man was 'stranded' the moment he stood up; bot28 / 40 / 56 / 60 took over at once, each takeover started a new 'stranded boat' trip, the
        # ramp phase and another round of exits (bot38 looped 17:03:30-41 until killed); the ramp state itself is not readable ('no ramp angle in
        # the driver's B row')): stranded = STRAND_IN_S since the man STOOD (out of the seat) and no STRAND_PROG_M of progress toward the bow exit
        # point for STRAND_NOPROG_S; one takeover per boat per STRAND_GAP_S [D]
        xs_ = self.__dict__.setdefault("_exst", {}).get(i); dex_ = math.hypot(tx - b["x"], tz - b["z"])
        if xs_ is None or xs_[0] != e[1]: xs_ = self._exst[i] = [e[1], now, dex_, now]   # (exit id, stood up at, best distance to the exit point, when)
        if dex_ < xs_[2] - STRAND_PROG_M: xs_[2] = dex_; xs_[3] = now
        stuck_ = now - xs_[1] > STRAND_IN_S and now - xs_[3] > STRAND_NOPROG_S
        if not stuck_ and now - e[1] > STRAND_IN_S and now - self.__dict__.get("_strand_skip_t", -1e9) > 0.5: self._strand_skip_t = now; self.ctx.inc("ferry_strand_wait_walking")
        sr_ = self.__dict__.setdefault("_strand_root", {})
        rdn_ = hasattr(self.nv, "ramp_down") and self.nv.ramp_down(W)
        ropen_ = RAMPWAIT_ON and rdn_ and hasattr(self.nv, "ramp_opening") and self.nv.ramp_opening(W, now, RAMP_OPEN_S)   # s8t498 RAMPWAIT (rules at RAMP_OPEN_S)
        if ropen_ and stuck_: stuck_ = False; self.ctx.inc("ferry_ramp_wait")
        if rdn_ and not ropen_ and hasattr(self.nv, "ramp_proven") and not self.nv.ramp_proven(W) and lz > ex["z"][1] - 2.5 and now - xs_[3] > RAMP_DOUBT_S and now - xs_[1] > RAMP_DOUBT_S:
            # v59z205 (rules at RAMP_DOUBT_S): an UNPROVEN 'ramp down' with a man stuck at the bow -> it is not down; the stranded takeover drops it
            self.nv.forget_ramp(W, now, f"bot{i} stuck at the bow (lz {lz:+.1f}, {dex_:.1f} m to go) for {now - xs_[3]:.1f} s - the takeover may drop it"); rdn_ = False
        if now - xs_[3] > EXIT_JUMP_S and lz > ex["z"][1] - 2.0 and now - self.__dict__.setdefault("_exjump", {}).get(i, -1e9) > EXIT_JUMP_GAP_S:
            self._exjump[i] = now; self.ctx.send(f"jump {i} 150"); self.ctx.inc("ferry_exit_jump")   # v59z202: stalled on the ramp (tip) -> jump over the lip
            if self.ctx.rn("ferry_exit_jump") <= 40: self.ctx.log(f"LCEXIT bot{i} no progress at the bow of {W['name']} for {now - xs_[3]:.1f} s at lz {lz:+.1f} ({dex_:.1f} m to go, ramp {'down' if rdn_ else 'not known down'}) - jumps")
        if stuck_ and rdn_: self.ctx.inc("ferry_strand_skip_rampdown")   # v59z202: the ramp is down - a takeover would only put him back in the seat
        bch_ = BEACHLEFT_ON and self.nv.beached(W, now)   # s8t369 BEACHLEFT (rules at BEACHLEFT_ON): a landed craft - out over a gunwale, never back into its seat
        blr_ = both_ = False   # s8t369 review BLRAMP (rules at BL_RAMP_ON): the one ramp takeover of a man no gunwale lets out
        if bch_ and stuck_ and (not rdn_ or now - xs_[3] > 2.0 * STRAND_NOPROG_S):
            to_ = (self.__dict__.get("_sjto") or {}).get((i, W["root"])) or {}
            both_ = BL_RAMP_ON and sum(1 for t_ in to_.values() if now - t_ < SJ_FLIP_S) >= 2   # both gunwales timed out lately
            sd_ = None if both_ else self._bl_side(i, b, W, xf_, now)
            if sd_ is None and BL_RAMP_ON and (i, W["root"]) not in self.__dict__.setdefault("_blramp", {}): blr_ = True
            if sd_ is not None:
                self.side_start(i, b, W, now, None, side=sd_[0], lz=sd_[1]); self.ctx.inc("ferry_beachleft_jump")
                if self.ctx.rn("ferry_beachleft_jump") <= BL_LOG_N:
                    self.ctx.log(f"LCEXIT bot{i} in beached {W['name']} at ({W['x']:.0f},{W['z']:.0f}) depth {self.nv.depth(W['x'], W['z']):.1f} m: no progress to the bow for {now - xs_[3]:.1f} s"
                                 f" ({dex_:.1f} m to go) - jumps over the {'right' if sd_[0] > 0 else 'left'} gunwale (no driver seat; sides land / cost / m / side: {sd_[2]})")
                return self.side_step(i, b, W, self._sj[i], now)
        if stuck_ and bch_ and not blr_: self.ctx.inc("ferry_beachleft_notake")
        if stuck_ and not rdn_ and (not bch_ or blr_) and W["root"] not in self.st and not any((o.get("veh") == W["root"]) for o in self.ctx.bots.values()) \
                and self.nv.craft_ship(W) is None and now - sr_.get(W["root"], -1e9) > STRAND_GAP_S \
                and not (STRANDBURN_ON and getattr(self.crew, "burning", None) is not None and self.crew.burning(W, now)):   # s8t362 STRANDBURN (rule at STRANDBURN_ON)
            sd = self.__dict__.setdefault("_strand", {}); k_ = (i, W["root"]); n_, t_ = sd.get(k_, (0, -1e9))
            if blr_: n_, t_ = 0, -1e9   # s8t369 review BLRAMP: once per man and craft (_blramp), whatever earlier takeovers he made
            if n_ < STRAND_TRIES and now - t_ > STRAND_GAP_S:
                if blr_:   # s8t369 review BLRAMP: the takeover drops the ramp only (a stranded man's takeover: ramp phase, abort, no trip), then he walks out
                    self._blramp[(i, W["root"])] = now; self.ctx.inc("ferry_beachleft_ramp")
                    if self.ctx.rn("ferry_beachleft_ramp") <= BL_LOG_N:
                        self.ctx.log(f"LCEXIT bot{i} in beached {W['name']} at ({W['x']:.0f},{W['z']:.0f}): no gunwale lets him out ({'both sides timed out' if both_ else 'no side'})"
                                     f" - one driver-seat takeover to drop the ramp, then out")
                sd[k_] = (n_ + 1, now); sr_[W["root"]] = now; self.ctx.send(f"use {i} {W['root']} driver"); self.ctx.inc("ferry_strand_takeover")
                self.nv.__dict__.setdefault("strand_adopt", {})[i] = (W["root"], now)   # naval.craft_tick adopts the seat (no BOARD plan)
                self.ctx.log(f"LCEXIT bot{i} stranded in {W['name']} (no driver, {now - xs_[1]:.0f} s on its feet inside, no progress to the bow for {now - xs_[3]:.0f} s, {dex_:.1f} m to go)"
                             f" - takes the driver seat to drop the ramp (try {n_ + 1})")
        if xf_ is not None and LCXJUMP_ON and self._lcx_side_jump(i, b, W, xf_, rdn_, now): return self.side_step(i, b, W, self._sj[i], now)   # s8t361 SIDE JUMP (rules at LCXJUMP_ON)
        pl = self.ctx.plan.get(i)
        if not pl or pl.get("state") != "LCEXIT": pl = self.ctx.plan[i] = dict(state="LCEXIT", t0=now)
        pl["target"] = (tx, tz); pl["wp2d_pts"] = [(tx, tz)]
        ws_ = self._lcx_exit_pts(i, b, W, xf_, ex, lz, rdn_) if xf_ is not None else None   # s8t361 LCEXITMEM SIDE: over the ramp to the bow corner on his way-on side
        if ws_: pl["target"] = ws_[0]; pl["wp2d_pts"] = ws_
        elif bch_ and self._lcx_bad(tx, tz):   # s8t369 BEACHLEFT LANE (rules at BEACHLEFT_ON): the bow lane on rock / water -> the open one nearest his way on
            al_ = self._bl_lane(i, W, ex, xf_, (tx, tz))
            if al_ is not None: pl["target"] = al_; pl["wp2d_pts"] = [al_]; self.ctx.inc("ferry_beachleft_lane")
        self.crew.mover.step(i, b, pl, now); self.ctx.inc("ferry_exit_walk")
        return True
    # ------------------------------------------------------------------ passengers
    def passenger_exit(self, i, W, now):
        """-> reason string when a passenger of brain-driven boat W should get out now, None to stay, False when this boat is not ferry-driven"""
        st = self.st.get(W["root"])
        if st is None: return False
        if W["root"] in self.unload: return f"ramp down (trip {st['n']})"
        return None
    # ------------------------------------------------------------------ bookkeeping
    def _walk_left(self, j, sol):
        """v59z219: (its plan's point, bot j's walking distance m to it); 'noway' = on foot with no field within reach; None = not comparable"""
        bj = self.ctx.bots.get(j) or {}; nav = self.crew.nav
        if bj.get("x") is None or bj.get("sol") != sol or nav is None or bj.get("veh") not in (None, "0x00000000", "0"): return None
        pk = getattr(self.ctx, "pocket", None)
        if pk is not None and not (hasattr(nav, "swimming") and nav.swimming(bj["x"], bj["z"], bj.get("y"))) and not pk.has_way(bj["x"], bj["z"]): return "noway"
        cp_ = (self.ctx.plan.get(j) or {}).get("cp")
        if cp_ not in (getattr(nav, "field", None) or {}): return None
        k = nav.open_k(bj["x"], bj["z"]); v = nav.field[cp_][k] if k is not None else 65535
        return None if v == 65535 else (cp_, v / 10.0)
    def seat_here(self, j, bj, W, now, dt=99.0):
        """v59z219: bot j stands inside landing craft W, afloat at its own mooring (naval.home_afloat) -> 'seat' (a BOARD plan for a free seat: the first
        man drives), 'full' (no free seat: he stands aboard), 'wait' (no objective yet), or None (this craft is no ride for him: the old exit walk) [D]"""
        from . import crew as _cm
        t = self.crew.team(j); pl = self.ctx.plan.get(j)
        if t not in (1, 2): return None
        if BEACHLEFT_ON and self.nv.beached(W, now): self.ctx.inc("ferry_beachleft_noseat"); return None   # s8t369 BEACHLEFT (rules at BEACHLEFT_ON): no seat in a landed craft
        if bj.get("seated") == 1 or j in (self.ctx.__dict__.get("seated") or {}): return "wait"   # his row reads 'no seat' for a moment
        cps_ = self.crew.cp_list() or {}
        if (pl or {}).get("cp") not in cps_:   # no objective now (a fight plan, the exit walk): the point he boarded for, else the nearest enemy point
            if dt < TRAP_NOPT_S: return "wait"
            w_ = (self.want.get(W["root"]) or {}).get(j)
            cp_ = w_[0] if w_ is not None and now - w_[1] < WANT_KEEP_S else self.target_cp(t, W["x"], W["z"])[0]
            if cp_ not in cps_: return None
            pl = dict(state="OBJ", cp=cp_)
        if pl.get("state") == "BOARD": return "seat"
        q_ = next((q for q in self.crew.shore_craft(j, bj, t, pl, now) if q[1] is W), None)
        if q_ is None: return "full" if self.nv.craft_seat(W, None, t, j, now) is None and self.crew.wet_route(j, bj, pl, now) and self.trip_possible(W, t, now) else None
        cp_ = pl.get("cp"); seat = q_[2]
        self.exiting.pop(j, None)
        self.ctx.plan[j] = dict(state="BOARD", root=W["root"], seat=seat, t0=now, tries=0, tu=0.0, path=None, goal=None, vpos=(W["x"], W["z"]), back=_cm.BOARD_REAR_M, tu_wall=1e18,
                                shore_craft=W["root"], shore_team=t, tmax=_cm.SHORE_BOARD_S)
        self.want_cp(W["root"], j, cp_, now); self.ctx.inc("board_start"); self.ctx.inc("board_start_shore_craft")
        if self.ctx.rn("ferry_trap_seat") <= 60: self.ctx.log(f"LCSEAT bot{j} on foot inside {W['name']} at its mooring ({W['x']:.0f},{W['z']:.0f}), depth {self.nv.depth(W['x'], W['z']):.1f} m - takes the {seat} seat for {cp_}")
        return "seat"
    # ------------------------------------------------------------------ s8t354 side jump (rule at BOATJUMP_ON)
    def side_ok(self, W, b=None):
        """s8t354: True when men with no seat in craft W leave it over its side - vehicles json 'ramp' False (river boats, barges, rafts); a craft with a
        ramp or without the key (vehicles_level.json until a rebuild) keeps the stand-aboard ride / the walk out over the bow. With bot b: only while he
        stands inside the real hull box (+0.4 m) and does not swim (the trap's default extent is +-2.3 m: a swimmer at the hull's side is no one to jump)"""
        if not BOATJUMP_ON or (self.crew.data(W) or {}).get("ramp") is not False: return False
        if b is None: return True
        if b.get("x") is None or (hasattr(self.crew, "bot_swimming") and self.crew.bot_swimming(b)): return False
        from . import hullwalk
        q_ = self.crew._craft_box(W); lx, lz = hullwalk.Frame(W).loc((b["x"], b["z"]))
        return q_[0] - 0.4 < lx < q_[1] + 0.4 and q_[2] - 0.4 < lz < q_[3] + 0.4
    def side_pick(self, W, b):
        """s8t354: the gunwale bot b jumps over -> (+1 starboard / -1 port, local z of the jump, [(land, cost, gunwale distance, side)]). Each side's
        strip SJ_DS m past the gunwale x SJ_DZ m along the hull from his spot: another craft's hull (+0.4 m) costs 3; off the walking map, a blocked
        cell, dry ground over deep water (a pier / jetty: its height is not known - Stalingrad's is 2 m over the deck) or terrain over SJ_UP_M above
        his feet costs 2; deep water 0; low dry land 0 and counts as land within 1.6 m. A side with land in 3 of its 6 nearest samples wins, then the
        lower cost, then the nearer gunwale"""
        from . import hullwalk
        fr_ = hullwalk.Frame(W); bx_ = self.crew._craft_boxes(W); q_ = bx_[0]; nav = self.crew.nav
        lx, lz = fr_.loc((b["x"], b["z"])); lz0 = min(max(lz, q_[2] + 1.0), q_[3] - 1.0)
        oth_ = [(x0 - 0.4, x1 + 0.4, z0 - 0.4, z1 + 0.4) for x0, x1, z0, z1 in bx_[1:]]
        wl_ = getattr(self.nv, "water", None); res = []
        for s in (1, -1):
            edge_ = q_[1] if s > 0 else q_[0]; cost = 0; land = 0
            for d in SJ_DS:
                for dz in SJ_DZ:
                    p_ = (edge_ + s * d, lz0 + dz)
                    if any(a_ <= p_[0] <= b_ and c_ <= p_[1] <= e_ for a_, b_, c_, e_ in oth_): cost += 3; continue
                    x, z = fr_.wld(p_); kk = nav._k(x, z) if nav is not None and hasattr(nav, "_k") and getattr(nav, "grid", None) is not None else None
                    if kk is None: cost += 2; continue
                    if nav.in_water(x, z): continue
                    dep = self.nv.depth(x, z)
                    if not nav.grid[kk] and wl_ is not None and dep < 1.0 and wl_ - dep <= b["y"] + SJ_UP_M:
                        land += d <= 1.6; continue
                    cost += 2
            res.append((-int(land >= 3), cost, round(abs(edge_ - lx), 2), s))
        return min(res)[3], lz0, res
    def side_start(self, j, bj, W, now, why, side=None, lz=None, box=None):
        """s8t354: bot j (on foot in craft W, no seat for him: why) starts the side jump - the exit watch (exit_step -> side_step). s8t361 SIDE JUMP: side /
        lz / box given (_lcx_side_jump: exit_step's hull box) -> that gunwale at that spot of that box, no pick / flip; _lcx_side_jump counts and logs it"""
        s, lz0, sc_ = self.side_pick(W, bj) if side is None else (side, lz, None); fl_ = ""
        lt_ = self.__dict__.setdefault("_sjlast", {}).get((j, W["root"]))
        if side is None and lt_ is not None and now - lt_[1] < SJ_FLIP_S: s = -lt_[0]; fl_ = " (the other side: the last try timed out)"; self.ctx.inc("ferry_exit_side_flip")
        self.exiting[j] = (W["root"], now)
        self.__dict__.setdefault("_sj", {})[j] = dict(root=W["root"], eid=now, side=s, lz=lz0, t0=now, y0=bj["y"], best=1e18, tbest=now, tj=-1e9, jumps=0, tseat=now)
        if box is not None: self._sj[j]["box"] = box
        if side is not None: return
        self.ctx.inc("ferry_exit_side_start")
        if self.ctx.rn("ferry_exit_side_start") <= 60:
            self.ctx.log(f"BOATJUMP bot{j} on foot in {W['name']} at its mooring ({W['x']:.0f},{W['z']:.0f}) at ({bj['x']:.1f},{bj['y']:.1f},{bj['z']:.1f}), {why} - jumps over the"
                         f" {'starboard' if s > 0 else 'port'} side{fl_} (land, cost, gunwale m, side: {sc_})")
    def side_step(self, i, b, W, sj, now):
        """s8t354 SIDE JUMP -> True while bot i walks to his gunwale and jumps; False once out (or seated / a seat came free / craft gone / EXIT_S)"""
        from . import hullwalk
        def end_(why, k, keep=False):
            self._sj.pop(i, None); self.exiting.pop(i, None)
            if (self.ctx.plan.get(i) or {}).get("state") == "LCEXIT": self.ctx.plan.pop(i, None)
            if keep:
                self._sjlast[(i, sj["root"])] = (sj["side"], now)
                if BL_RAMP_ON: self.__dict__.setdefault("_sjto", {}).setdefault((i, sj["root"]), {})[sj["side"]] = now   # s8t369 review BLRAMP: each gunwale's last time-out
            self.ctx.inc("ferry_exit_side_" + k)
            if self.ctx.rn("ferry_exit_side_" + k) <= 40:
                self.ctx.log(f"BOATJUMP bot{i} {why} after {now - sj['t0']:.1f} s at ({b.get('x') or 0.0:.1f},{b.get('y') or 0.0:.1f},{b.get('z') or 0.0:.1f}), {sj['jumps']} jumps")
            return False
        if b.get("veh") not in (None, "0x00000000", "0"): return end_("seated", "seated")
        if W is None or not self.veh.alive(W): return end_("craft gone", "gone")
        if b.get("x") is None or b.get("y") is None: return False
        q_ = sj.get("box") or self.crew._craft_box(W); fr_ = hullwalk.Frame(W); lx, lz = fr_.loc((b["x"], b["z"]))   # s8t361 SIDE JUMP: exit_step's box when given
        out_ = not (q_[0] - 0.4 < lx < q_[1] + 0.4 and q_[2] - 0.4 < lz < q_[3] + 0.4) or b["y"] < sj["y0"] - SJ_DROP_M
        if out_ and LCXJUMPFIX_ON and sj.get("lcx") and ((q_[0] - 0.4 < lx < q_[1] + 0.4) if LCXWALL_ON else (sj["side"] * lx < abs(q_[1] if sj["side"] > 0 else q_[0]) + 0.4)):   # s8t365 LCXJUMPFIX: off the box over the bow / stern is not over his gunwale; s8t367 lcxwallside (1): past either gunwale is out
            out_ = False; self.ctx.inc("ferry_exit_xjump_notout")
        elif out_ and LCXWALL_ON and sj.get("lcx") and sj["side"] * lx < 0 and not (q_[0] - 0.4 < lx < q_[1] + 0.4): self.ctx.inc("ferry_exit_xjump_nearout")
        if out_:
            wet_ = hasattr(self.crew, "bot_swimming") and self.crew.bot_swimming(b)
            if sj.get("lcx") and LCEXITMEM_ON: self._lcx_note(i, W, now)   # s8t361 SIDE JUMP: out over the gunwale - his walk keeps round this hull LCX_MEM_S (ROUTE)
            return end_(f"over the {'starboard' if sj['side'] > 0 else 'port'} side of {W['name']}{' into the water' if wet_ else ''}", "out")
        if now - sj["t0"] > EXIT_S: return end_(f"still in {W['name']} after {EXIT_S:.0f} s", "timeout", keep=True)
        if now - sj["tseat"] >= 1.0 and hasattr(self.nv, "home_afloat") and self.nv.home_afloat(W, now):
            sj["tseat"] = now
            if self.seat_here(i, b, W, now) == "seat": self._sj.pop(i, None); self.ctx.inc("ferry_exit_side_seat"); return False   # a seat came free (BOARD plan, exit watch gone)
        s = sj["side"]; edge_ = q_[1] if s > 0 else q_[0]
        tx, tz = fr_.wld((edge_ + s * SJ_OUT_M, sj["lz"])); d_ = math.hypot(tx - b["x"], tz - b["z"])
        if d_ < sj["best"] - SJ_PROG_M: sj["best"] = d_; sj["tbest"] = now
        if (s * lx >= abs(edge_) - SJ_EDGE_M or now - sj["tbest"] > SJ_STALL_S) and now - sj["tj"] > SJ_GAP_S:
            sj["tj"] = now; sj["jumps"] += 1; self.ctx.send(f"jump {i} 200"); self.ctx.inc("ferry_exit_side_jump")
        pl = self.ctx.plan.get(i)
        if not pl or pl.get("state") != "LCEXIT": pl = self.ctx.plan[i] = dict(state="LCEXIT", t0=now)
        pl["target"] = (tx, tz); pl["wp2d_pts"] = [(tx, tz)]; self.crew.mover.step(i, b, pl, now); self.ctx.inc("ferry_exit_side_walk")
        return True
    def trap_tick(self, now):
        """v59z190 (facts at BEACH_RISE_M: bot22 / bot49 stood up inside closed craft and stayed 9+ min - no exit walk was started for them): a brain bot
        on foot, no BOARD plan, inside the hull box of a landing craft that is not on a ship, for TRAP_S -> exiting (exit_step walks him over the bow
        and, with no progress, takes the empty driver seat to drop the ramp)"""
        tr_ = self.__dict__.setdefault("_trap", {}); seen_ = set()
        lc_ = [W for W in self.veh.v.values() if W.get("vtype") == "VTLcvp" and self.veh.alive(W) and (W.get("speed") or 0.0) < 1.5 and self.nv.craft_ship(W) is None]
        if not lc_: tr_.clear(); return
        if BEACHLEFT_ON and LCEXITMEM_ON and getattr(self.ctx, "lcexit_route", None) is None: self.ctx.lcexit_route = self.exit_route   # s8t369 BEACHLEFT ROUTE: Mover.step's hook, also before the first exit
        for j, bj in self.ctx.bots.items():
            if bj.get("kind") != 2 or j in self.exiting or bj.get("x") is None or bj.get("y") is None or bj.get("veh") not in (None, "0x00000000", "0"): continue
            if person_row(j, bj): continue   # s8t347: a human player in a craft walks out on their own - no exit walk / seat for that row
            if (self.ctx.plan.get(j) or {}).get("state") == "BOARD": continue
            for W in lc_:
                if abs(W["x"] - bj["x"]) > TRAP_R or abs(W["z"] - bj["z"]) > TRAP_R: continue
                if self._deckwalked(W): self.ctx.inc("ferry_trap_lct_skip"); continue   # s8t457 LCXLCT
                ex = self.nv.sd(W).get("extent") or {"x": [-2, 2], "z": [-7, 7], "y": [-2, 3]}
                lx, ly, lz = self.nv.to_local(W, bj["x"], bj["y"], bj["z"])
                if not (ex["x"][0] - 0.3 <= lx <= ex["x"][1] + 0.3 and ex["z"][0] - 0.5 <= lz <= ex["z"][1] + 0.5 and ly > ex["y"][0] - 1.0): continue
                if REPAIR_HULL_ON:   # s8t368 REPAIRHULL: his REPAIR plan is this craft and he stands outside its hull (in the watch's margin) - repairing at its side
                    pj_ = self.ctx.plan.get(j) or {}   # review: inside the hull itself the watch walks him out as before
                    if pj_.get("state") == "REPAIR" and pj_.get("root") == W["root"]:
                        if not (ex["x"][0] <= lx <= ex["x"][1] and ex["z"][0] <= lz <= ex["z"][1]): self.ctx.inc("lctrap_repair_skip"); break
                        self.ctx.inc("lctrap_repair_skip_off_inhull")
                if LCXWALL_ON:   # s8t367 lcxwallside (3): just walked off this hull and pressed against its side by his route -> no exit watch
                    xm_ = (self.__dict__.get("_xmem") or {}).get(j)
                    y0_ = xm_[2] if xm_ is not None and len(xm_) > 2 else None
                    if LCXUP_ON and y0_ is not None and xm_[0] == W["root"] and bj["y"] < y0_:   # s8t367 lcxwallup: his lowest height since leaving
                        y0_ = bj["y"]; xm_ = self._xmem[j] = (xm_[0], xm_[1], y0_)
                    if xm_ is not None and xm_[0] == W["root"] and now - xm_[1] < LCX_MEM_S and abs(lx) >= (ex["x"][1] if lx > 0 else -ex["x"][0]) - 0.3:
                        # s8t367 lcxwallup: only at ground level - his lowest height since leaving + LCX_UP_DY; higher = climbed back in (watched)
                        if LCXUP_ON and y0_ is not None:
                            if bj["y"] > y0_ + LCX_UP_DY: self.ctx.inc("ferry_trap_wallup")
                            else: self.ctx.inc("ferry_trap_wallskip"); break
                        else: self.ctx.inc("ferry_trap_wallskip"); break
                k_ = (j, W["root"]); seen_.add(k_); t0_ = tr_.setdefault(k_, now)
                if now - t0_ >= (TRAP_RAMP_S if hasattr(self.nv, "ramp_down") and self.nv.ramp_down(W) else TRAP_S):   # v59z202: ramp down -> out at once
                    if hasattr(self.nv, "home_afloat") and self.nv.home_afloat(W, now):   # v59z219 (facts at naval.craft_tick): he is there to ride
                        r_ = self.seat_here(j, bj, W, now, now - t0_)
                        if r_ in ("full", None) and self.side_ok(W, bj): tr_.pop(k_, None); self.side_start(j, bj, W, now, r_ or "no ride"); break   # s8t354 SIDE JUMP
                        if r_ == "full": tr_[k_] = now - TRAP_S   # the no-objective clock starts again
                        if r_: self.ctx.inc("ferry_trap_" + r_); break
                    tr_.pop(k_, None); self.exiting[j] = (W["root"], now - STRAND_IN_S); self.ctx.inc("ferry_trap_exit")
                    if LCEXITMEM_ON: self._lcx_trap(j, W, now)   # s8t361 LCEXITMEM REPEAT: trapped by this craft again -> the walk to the far corner
                    self.ctx.log(f"LCTRAP bot{j} on foot inside {W['name']} at ({bj['x']:.1f},{bj['y']:.1f},{bj['z']:.1f}) for {now - t0_:.0f} s (craft depth {self.nv.depth(W['x'], W['z']):.1f} m) - walks out over the bow")
                break
        for k_ in [k_ for k_ in tr_ if k_ not in seen_]: tr_.pop(k_, None)
    def tick(self, now):
        try: self.exit_life(now)   # v59z225: the exit watch of a dead man ends (before trap_tick / the bots' turns)
        except Exception as e:
            self.ctx.inc("ferry_exit_life_exc")
            if self.ctx.rn("ferry_exit_life_exc") <= 3: self.ctx.log(f"LCEXIT life check exception {e!r}")
        if now - self.__dict__.get("_trap_t", -1e9) >= TRAP_EVERY_S:   # v59z190
            self._trap_t = now
            try: self.trap_tick(now)
            except Exception as e:
                self.ctx.inc("ferry_trap_exc")
                if self.ctx.rn("ferry_trap_exc") <= 3: self.ctx.log(f"LCTRAP exception {e!r}")
        for r, st in list(self.st.items()):
            W = self.veh.v.get(r); drv = self.ctx.bots.get(st["drv"]) or {}
            why = None; beached_ = False
            if TRIPLABEL_ON and drv.get("veh") == r: st["drv_sol"] = drv.get("sol"); st.pop("gone_t", None)   # s8t362 TRIPLABEL (rules at TRIPLABEL_ON)
            if W is None: why = "boat destroyed / gone"
            elif drv.get("veh") != r and st["phase"] != "unload":
                if not TRIPLABEL_ON: why = "driver left the seat (" + ("dead" if not drv else "out") + ")"
                else:
                    try: dw_ = self.nv.depth(W["x"], W["z"])
                    except Exception: dw_ = None
                    if dw_ is not None and dw_ <= TL_BEACH_D and (st["phase"] in ("ramp", "run") or (not st.get("load_s") and st["res"].get("detach") is None)):
                        why = "driver out on the beach"; beached_ = True
                    else:
                        g_ = st.setdefault("gone_t", now); sol0_ = st.get("drv_sol")
                        dead_ = not drv or drv.get("x") is None or (sol0_ is not None and drv.get("sol") not in (None, sol0_))
                        if dead_ or now - g_ >= TL_WAIT_S:
                            sw_ = False
                            if not dead_:
                                try: sw_ = self.nv.depth(drv["x"], drv["z"]) > 0.5 and drv.get("veh") in (None, "0x00000000", "0")
                                except Exception: sw_ = False
                            why = "driver left the seat (" + ("dead" if dead_ else "out, swimming" if sw_ else "out") + ")"
            elif st["phase"] == "unload" and not [c for c in (W.get("crew") or []) if c != "H"]: why = "everyone out"
            if why:
                men = st.get("men") or []
                land = sum(1 for j in men + [st["drv"]] if (self.ctx.bots.get(j) or {}).get("x") is not None and self.nv.depth(self.ctx.bots[j]["x"], self.ctx.bots[j]["z"]) <= 0.5)
                ok = why == "everyone out" and st["res"].get("beach_depth") is not None
                self.ctx.inc("ferrytest_trip_" + ("ok" if ok else "beached" if beached_ else "fail"))
                R = st["res"]
                self.ctx.log(f"FERRYTEST trip {st['n']} {'OK' if ok else 'BEACHED' if beached_ else 'FAIL'} {st['tpl']} team {st['team']} from {st['ship']}: {why}; load {st['load_s']:.0f} s crew {st['crew0']},"
                              f" detach {R.get('detach')}, clear {R.get('clear_s')} s, transit {R.get('transit_s')} s, run {R.get('run_s')} s, beached depth {R.get('beach_depth')} dist {R.get('beach_dist')},"
                              f" ramp {R.get('ramp')}, men out {len(men)} (on land / shallows now {land}), total {now - st['t0']:.0f} s, last phase {st['phase']}")
                self.trips.append(dict(n=st["n"], ok=ok)); self.st.pop(r, None); self.unload.pop(r, None)
                if LCVP_CLOCK_ON: self.nv.lcvp_t.pop(r, None)   # v59z249 (naval PIER BOATS): a wait clock from this trip's own seat changes is no loading time of the next
                if ok and st.get("beach"):   # v59z53e: check this landing later
                    ms_ = [(j, (self.ctx.bots.get(j) or {}).get("sol")) for j in men + [st["drv"]] if (self.ctx.bots.get(j) or {}).get("x") is not None]
                    if len(ms_) >= 2: self.watch.append(dict(t=now, beach=st["beach"]["beach"], men=ms_, n=st["n"], d20={}))
        for w_ in list(self.watch):
            if now - w_["t"] >= BEACH_EVAL_S - BEACH_PROG_S and not w_.get("d20_done"):   # v59z219: the men's walking distance BEACH_PROG_S before the verdict
                w_["d20_done"] = True
                for j, sol in w_["men"]: w_.setdefault("d20", {})[j] = self._walk_left(j, sol)
            if now - w_["t"] < BEACH_EVAL_S: continue
            self.watch.remove(w_); bx_, bz_ = w_["beach"]; alive_ = []; near_ = 0
            for j, sol in w_["men"]:
                bj = self.ctx.bots.get(j) or {}
                if bj.get("x") is None or bj.get("sol") != sol: continue   # dead / respawned since
                cp_ = (self.crew.cp_list() or {}).get((self.ctx.plan.get(j) or {}).get("cp"))
                if cp_ is not None and math.hypot(cp_[0] - bx_, cp_[1] - bz_) < BAD_BEACH_R: continue   # his point is at this beach: staying is not stuck
                pl_ = self.ctx.plan.get(j) or {}; stt_ = pl_.get("state")
                if stt_ is not None and stt_ not in BEACH_IDLE_STATES: continue   # fighting / hunting / boarding: not a movement problem
                if math.hypot(bj["x"] - bx_, bj["z"] - bz_) < BEACH_STUCK_R and not (pl_.get("stucks", 0) or stt_ in (None, "OBJ")): continue   # holding a spot on purpose
                stk_ = math.hypot(bj["x"] - bx_, bj["z"] - bz_) < BEACH_STUCK_R
                if not stk_ and stt_ in (None, "OBJ"):   # v59z219 (FACT [V 23:44:46, 23:53:36]: 'good: 0 of 2 men still within 30 m' - they stood 34 / 67 m off in a dead end):
                    a_, b_ = (w_.get("d20") or {}).get(j), self._walk_left(j, sol)   # a travelling man with no way, or no nearer to his point than BEACH_PROG_S ago, is stuck too
                    if b_ == "noway" or (isinstance(a_, tuple) and isinstance(b_, tuple) and a_[0] == b_[0] and b_[1] > 40.0 and b_[1] > a_[1] - BEACH_PROG_M
                                         and math.hypot(bj["x"] - bx_, bj["z"] - bz_) <= 100.0): stk_ = True; self.ctx.inc("ferry_beach_noprog")
                alive_.append(j); near_ += stk_
            self.ctx.inc("ferry_beach_eval")
            if len(alive_) >= 2:
                bad_ = near_ >= BEACH_STUCK_FRAC * len(alive_); rec_ = self._note_beach(bx_, bz_, bad_); self.ctx.inc("ferry_beach_bad" if bad_ else "ferry_beach_good")
                self.ctx.log(f"FERRYBEACH trip {w_['n']} beach ({bx_:.0f},{bz_:.0f}) {'BAD' if bad_ else 'good'}: {near_} of {len(alive_)} men still within {BEACH_STUCK_R:.0f} m after {BEACH_EVAL_S:.0f} s"
                             f" - record bad {rec_[2]} / good {rec_[3]}{' -> avoided' if rec_[2] >= BAD_MIN and rec_[2] > BAD_RATIO * rec_[3] else ''}")
        if self.test and now - self.sum_t > 60.0:
            self.sum_t = now; S = self.ctx.stats
            self.ctx.log(f"FERRYTEST SUM trips ended {len(self.trips)} ok {S.get('ferrytest_trip_ok', 0)} fail {S.get('ferrytest_trip_fail', 0)} beached {S.get('ferrytest_trip_beached', 0)} active {len(self.st)};"
                          f" detach fails {S.get('ferry_detach_fail', 0)}, no beach {S.get('ferry_nobeach', 0)}")
