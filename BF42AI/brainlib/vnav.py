"""v53 VEHICLE NAVIGATION (step 7, USER 2026-11-01: brain-driven vehicles). Reads Maps/<level>/vnav.bin (tools/vnavgen.py, offline):
COARSE grid (cell C m, open when >= open_frac of its 1 m cells are open in the game's own Tank0Level0Map.raw = the map every land vehicle's
AI uses: Mobile plug-in vehicleNumber 0 [U meaning]; the map already includes the vehicle width: AIpathFinding.con brush 3.0), FINE 1 m bits
(straight-line checks) and terrain heights per coarse cell (Heightmap.raw, worldSize / yScale from Terrain.con).
Planning = A* on the coarse grid, 8 neighbours, no corner cutting, run in SLICES (step(max_exp) per brain loop - ARCHITECTURE 0: never block
the loop), cost per metre = 1 + the caller's extra cost per cell (mines, threat, flank rules: brainlib/crew.py). Values marked [D] are design.
Stdlib only."""
import json, math, os, struct, zlib, heapq, array, time
# v53i (USER 2026-11-01 "lets do 1 & 3"; s7t5: the Priest stuck 9x at (2320-2335, 767) - its route ran through a 3-4 m gap between two blocked
# blobs of the tank map (x 2315-2323, z 763-777) that the 4 m coarse grid called open) [D]:
NEAR_MARGIN_M = 2      # a coarse cell is NEAR an obstacle when a blocked 1 m tank-map cell lies inside it or within this margin
# v59z113 TREES BETWEEN THE CELL CENTRES (USER 2026-11-16, Forgotten Hope Fall Weiss: vehicles stuck. FACTS [V level files + log]: the map has
# 1836 tree objects on a 4 m lattice; the game's 1 m tank map blocks each trunk with its 3 m brush, but a 4 m planning cell counts as open
# when half of its 1 m cells are - 447 trees stand in 'open' cells, and a step from one cell centre to the next was never checked on the 1 m
# map: VSTUCK 7tp 86 x at (242, 714) among five trees, SdKfz7Flak18 jammed 2.5 m from the tree at (740, 264), Wz34 90 x). A step whose
# centre line crosses a blocked 1 m cell now costs FINE_EDGE_EXTRA per metre more - like NEAR cells a cost, never a wall (a bridge or a gap
# with no clean line stays usable) [D]. Built once at load for the open cells (edge bits, 4 directions + their mirror).
FINE_EDGE_EXTRA = 3.0
# s8t422 FINEWALL (USER 2026-12-11: 'I notice some vehicles/tanks getting abandoned for what appears to be no reason'. FACTS [V replay
# 20261211-145649 + bf42brain.log]: 6 VABANDON - M113_Mk19 8 stuck events against the milifence_large_m1 row at z 188.7 (Ca Lu), T54 10 x into
# eod_market_tablea_m1 (Con Tien), Gaz69 at pacificfarm1: the 1 m tank map HAS each of them blocked, the planner only paid FINE_EDGE_EXTRA and
# drove the same step again after every unstick): a step whose every parallel line across a tank's width (FINEWALL_OFF m beside the centre line)
# crosses a blocked 1 m cell is a WALL; a trunk beside the centre line, a gap or a bridge lane (one clean line) stays a cost as before [D]
FINEWALL = True        # switch finewall (bf42brain sets it)
FINEWALL_OFF = (-1.75, -0.6, 0.6, 1.75)
# s8t428 WALLMID. FACTS [V bf42brain.log 01:09:17-01:10:45 + offline plan]: a Zil 131 (12 escape tries, 'no way after 22 s') and a Gaz69 (8 stucks, left)
# drove into the fence at x 1458, z 1597-1632 of the NVA main base: it runs through the MIDDLE of a column of cells - the step to that column ends before
# the fence, the diagonal one out of it starts beyond it on three of the four lines, so the planner went through (no vehicle ever did in 9 replays); and
# amphibious plans (every M113 / M163 / BTR) tested no wall at all. RULES [D]: a cell with a blocked middle belongs to the side with the most open ground in
# the 12 x 12 m round it; a step to a neighbour cell with no ground joined to that side in there is closed; an amphibious plan keeps walls and blocked corners between cells that are neither water nor bank. Switch wallmid.
# A closed step needs another way round (both its cells in one part without it); none = a dear step as before.
try: from . import switches as _sw428; WALLMID_ON = _sw428.flag("wallmid", True)
except Exception: WALLMID_ON = True
# s8t428 GATELEARN. FACTS [V 9 Hastings replays]: vehicles drove through 14 of the 1841 closed steps; the gate of Con Tien (1800-1806, 1258: one blocked row
# on the 1 m map) 11 times by 11 vehicles - closed, so every route in and out of the point went through the wall at x 1798 (a T34 fought it 60 s at
# 01:11:26-01:12:26). RULE [D]: a closed step that GATE_N different vehicles / rounds drove through - the hull's middle crossed the blocked metre, not
# just from one cell to the next: a tank beside a wall does that too - is opened, at once and (kept in drive_places.json 'gates') at every later load.
GATE_N = 3
try: from . import switches as _sw428g; GATELEARN_ON = _sw428g.flag("gatelearn", True)
except Exception: GATELEARN_ON = True
# s8t423 CLUTTER (USER 2026-12-11: 'a lot of vehicles clipping on trees, telephone poles, etc even though they could just be following the road'.
# FACTS [V EoD Hastings vnav.bin + buildings.json]: 3593 of 3621 palms / trees and 49 of 49 telegraph poles are blocked 1 m cells, but the NEAR
# layer is yes / no - nearly every jungle cell is NEAR, so a road with a tree at its edge cost the same as a gap between trunks; [V replay
# 155705] 171 stop-go cycles in 59 vehicles): a NEAR cell costs CLUTTER_EXTRA more per metre in proportion to its blocked 1 m cells (of the 8 x 8 m
# window, capped at CLUTTER_N) - routes keep to the clearest corridors (roads, fields); smoothing keeps WIDE_HALF_M clear both sides of a straight
CLUTTER_ON = True
# s8t423 BRIDGEWET (same pic / facts as crew.STUCK_ABANDON_WET_N): amphibious routes switched between the river and the bridge deck cells (the deck
# is open on the vehicle map) - the hull hit the deck / its piers from the water; such steps are closed (both orientations of the box, padded)
BRIDGEWET_ON = True
BRIDGE_PAD_M = 4.0   # [D]
# s8t424 BRIDGEEND (USER 2026-12-11 18:13 Hastings pic 2: 'APC stuck under the bridge again'. FACTS [V bf42brain.log + Maps/EoD_Operation_Hastings/
# buildings.json]: EoD_M113_acav at (1152,698) y ~34 under the woodbrdg_m1 row (1146.4,684.1) [half 5.0 x 22.5, top 39.4] 18:24:48-18:27:19 ('FEEL ..
# object 0.3 m ahead', 8 VSTUCK, VABANDON); M163 at (1178,591) y 35 under the woodbrdg_m1 (1165.3,601.5) 18:16:07-18:18:10 (21 VSTUCK, 'UNDERDECK ..
# under a deck (surface 38.2)'); both amphibious, on the old water driver; [V code] s8t423 set_bridges read the rows' HALF sizes as full sizes (a
# quarter of the deck) and only closed steps between WATER and the deck cells - the bank under the deck (dry, off the box) stepped in freely). RULE
# [D]: the bridge's cells (its box, padded) are entered and left by an amphibious plan only at the deck's two ends (BRIDGE_END_M from each end, within
# its width) from the dry ground in front of them; a plan that starts on / under a deck keeps the s8t423 water rule only. Switch bridgeend.
try:
    from . import switches as _sw424
    BRIDGEEND_ON = _sw424.flag("bridgeend", True)
except Exception: BRIDGEEND_ON = True
BRIDGE_END_M = 6.0   # [D]
# s8t424 BLDBURN (USER 2026-12-11 'Tanks and trucks still get stuck round Con Thien' -> 'Yes, fix them'). FACTS [V scratchpad t424 ctfine.py / ctmesh.py
# over Maps/EoD_Operation_Hastings vnav.bin + vclear.bin + buildings.json; bf42brain.log 18:13-18:40]: the level's tank map (Tank0Level0Map.raw) has
# the Con Tien buildings OPEN - bighouse1_m1 (1807,1213) 75 % of its inner 1 m cells, eod_market_m1 (1831,1241) 80 %, r_ruswh_m1 (1790,1225) 71 %,
# rusruin01_m1 (1791,1251) 81 % - while their collision metal (vclear mesh) covers 15-42 % of the same cells; 57 of the map's 119 ground-standing
# buildings are >= 50 % open; the coarse planner cells there were open, routes ran through the houses: Zil131Open bot11 hard against the ruin's corner
# at (1795.2,1244.4) 18:15:03-18:15:47 (8 VSTUCK, full throttle, 0.1 m/s), 41 VSTUCK within 35 m of the flag; the cross-round stuck learning cannot
# close them (cells with as many drive-throughs as stucks stay open: (1806,1238) 6 / 6). RULE [D]: a buildings.json row of kind 0 (not a tree, not a
# bridge, half sizes <= BURN_MAX_HALF_M) standing on the ground (bottom <= ground + BURN_BOTTOM_M, top >= ground + BURN_MIN_TOP_M) whose inner 1 m
# cells (box shrunk BURN_SHRINK_M) are >= BURN_OPEN_F open on the tank map while its metal covers >= BURN_MESH_F of them is MISSING from the tank
# map: those cells are blocked on the 1 m map, and a coarse cell left under COARSE_OPEN_F open is blocked (the near / edge / wall / part layers are
# rebuilt). Kept as they are: a box holding a vehicle spawn or a control point (+ BURN_KEEP_PAD_M), and a box with a cell a human drove through or
# that vehicles passed more often than they stuck in (2+ passes). Switch bldburn.
try: BLDBURN_ON = _sw424.flag("bldburn", True)
except Exception: BLDBURN_ON = True
BURN_OPEN_F, BURN_MESH_F, BURN_SHRINK_M, BURN_BOTTOM_M, BURN_MIN_TOP_M, BURN_MAX_HALF_M, BURN_KEEP_PAD_M, BURN_KEEP_DY = 0.5, 0.1, 0.5, 1.5, 2.5, 30.0, 3.0, 3.0
COARSE_OPEN_F = 0.5   # as tools/vnavgen.py OPEN_FRAC
# s8t425 POSTS + POLELINE (USER 2026-12-11: 'a lot of vehicles getting stuck/slowing down behind telephone poles instead of simply driving down the
# road', s8t423: 'clipping on trees, telephone poles, etc even though they could just be following the road'). FACTS [V Maps/EoD_Operation_Hastings,
# scratchpad t424 polegrow.py]: the tank map has the palms as full circles (every cell within 1.4 m blocked: 93-96 %), the 49 telepole_m1 (7.9 m, metal
# in vclear.bin: 100 %) only 32 % so, 18 % not at all - most are 1-4 cells, while the driver takes every obstacle as already grown by the hull's half
# width (and passes metal in cells the map calls open, vdrive.arc s8t311): hulls were steered past a pole as if it had no width. [V tex.py: the level's
# ground textures + 19:40-19:41 VDRV]: the poles stand along the road's edge; M551 / M125 / M163 left the road at its bend (1178,331) -> (1161,418),
# through the pole row to its far side: nothing said that the row is the road's edge. RULES [D]: (1) POSTS - a thin standing object of buildings.json
# (larger half size <= POST_HALF_M, smaller <= POST_THIN_M, POST_H_M high, from the ground up) blocks the 1 m cells within POST_GROW_M + its half
# width, as the tank map does for a tree; planner cells stay open (NEAR / clutter cost, finewall); a spawn / point beside it keeps it as it is.
# (2) POLELINE - posts of one template, PLINE_TALL_M high, PLINE_GAP_M (min, max) apart and in a row (the next one at most PLINE_TURN_DEG off), in
# rows of PLINE_N up: the planner cells between neighbours cost PLINE_EXTRA per metre - a route crosses a pole row only when it has to, and smoothing
# never cuts through one the search did not cross. Switches vposts, poleline.
try: POSTS_ON = _sw424.flag("vposts", True); POLELINE_ON = _sw424.flag("poleline", True)
except Exception: POSTS_ON = POLELINE_ON = True
POST_HALF_M, POST_THIN_M, POST_H_M, POST_GROW_M, POST_KEEP_M = 1.5, 0.6, 2.5, 1.5, 2.5
PLINE_TALL_M, PLINE_GAP_M, PLINE_TURN_DEG, PLINE_N, PLINE_EXTRA = 5.0, (12.0, 48.0), 50.0, 4, 8.0
# s8t426 ROADS (USER 2026-12-11: 'Can you make the bots learn where roads are? This is pretty important and would help a lot with vehicle navigation.
# I didn't realize bots didn't know where roads were this entire time.'). FACTS [V this file]: every open cell cost the same per metre, so a route was
# the straight line over the fields; a road with trees / poles along it cost MORE than the open ground beside it (NEAR_EXTRA 3 + clutter 2 per
# metre). The level's roads come from its ground textures (tools/roadgen.py -> Maps/<level>/roads.json, build step 'roadgen'). RULES [D]:
# (1) a cell off the road costs ROAD_OFF more per metre: a route takes the road while that is at most 1 + ROAD_OFF times as long as the way across;
# (2) on the middle of a road (the cell its line runs through) NEAR_EXTRA counts ROAD_NEAR_F of it - trees and poles stand beside roads;
# (3) smoothing: a straight stretch may leave the road for no more metres than the searched route did there (+ ROAD_SLACK_M);
# (4) the search aims ROAD_H times as hard at its goal (a dearer field widens the searched area). Switch roads.
# s8t428 AMPHROAD (USER 2026-12-12 pic 2: 'not sure if the APC was supposed to be driving on the grass or the road ... If the road, then a bug'). FACTS
# [V replay_20261212-010825]: M113_Mk19 and M163 (amphibious) drove 400 m beside the road to Con Thien, 4-15 m off its edge; on a road 43 / 46 % of
# 1311 / 1642 m; [V code] s8t426 left amphibious plans out (and gave them no smoothing: 4 m zig-zag steps). RULE [D]: an amphibious plan pays ROAD_OFF
# off a road too (water + WATER_EXTRA as before) and is smoothed like a land plan - where the next point is water or a bank the line tests fail and
# the route keeps its cell steps. Switch amphroad.
try: ROADS_ON = _sw424.flag("roads", True)
except Exception: ROADS_ON = True
# s8t428 SMOOTH_LOOK_N [V 40 Hastings land routes]: smoothing tried a line to the route's END first from every point; on long routes SMOOTH_MAX_S ran out and the
# rest stayed 4 m zig-zag steps (168 points a route). At most this many points (4-5.7 m each) ahead: 52 points, 236 -> ~100 ms, length -2 %
SMOOTH_LOOK_N = 40
try: AMPHROAD_ON = _sw424.flag("amphroad", True)
except Exception: AMPHROAD_ON = True
ROAD_OFF, ROAD_NEAR_F, ROAD_SLACK_M, ROAD_H, ROAD_MIN_HALF_M, ROAD_MID_M = 1.0, 0.35, 3.0, 1.2, 2.9, 2.1
CLUTTER_EXTRA, CLUTTER_N = 2.0, 16   # [D]
NEAR_EXTRA = 3.0       # extra cost per metre on a NEAR cell (the planner squeezes through gaps only when there is no open way round)
WIDE_HALF_M = 2.0      # path smoothing keeps a straight stretch only if the 1 m map is open this far to both sides of it
# v59z193 SLICED SMOOTHING (s8t284 sim Market Garden SLOWCALL: vnav.step 270-566 ms in one call, 22x in 600 s - each a search finishing: 'VPLAN
# Tiger go: ok after 43755 expansions, 46 points'; [V offline smooth_test.py, real Market_Garden vnav.bin] the search itself is sliced (1500
# expansions per call) but smooth() of a 106-169 cell route took 253-271 ms at once - string pulling tries every later point from the far end,
# each try 3 x line_fine + line_dry along the whole stretch): the finished route is smoothed in step() calls of SMOOTH_SLICE_S each, the same
# string pulling (same route); step() returns True only when it is done [D]
SMOOTH_SLICE_S = 0.015
SMOOTH_MAX_S = 0.3   # s8t421 PLANQUEUE: smoothing slices one route may use (budget counted as whole slices), then the rest stays unsmoothed
# v58p (USER 2026-11-02 s7t39 screenshot: an M3 Grant drove into the river). FACTS s7t39: bot8's route to (587,742) ran along the Cassino bank
# (z 842-847; wet from z < 842.5, bank terrain 72.1-73.4 vs water 72.0, then 66 m within 6 m); the tank turned on full steer + throttle with its
# centre 0.1 m from the first wet cell; water_ahead probed only the hull axis. The game's Tank0 map (waterDepth 0) leaves the bank open. [D]:
WET_BANK_M = 5.0       # a coarse cell whose centre lies within this many m of a wet walking-map cell is BANK (hull half diagonal ~4.7 m)
WET_BANK_EXTRA = 4.0   # extra cost per metre on a BANK cell (bridges stay usable: their deck cells are wet below, so they cost more but stay open)
# v59z125 (USER 2026-11-17: 'The kubelwagon and LVT's can drive on water, so make sure they utilize this'): an AMPHIBIOUS plan (vehicles with a
# FloatingBundle, vehicles_<mod>.json 'amphibious') may cross WATER cells - coarse cells whose centre is wet on the walking map (WATERC) - that
# the tank map blocks, at WATER_EXTRA per metre (slower than on land [U measured per type]); the bank cost does not apply to them [D]
WATER_EXTRA = 1.0
# v59z56 (USER s8t109 pics: Shermans sat at the sandBase beach and on Suribachi's summit spawn and never moved). FACTS [V s8t109 log + offline
# replay of vnav.bin with the PC's vnav_learned.json]: bot13 'no path' / 'why halt' at (828,1076) for 11 min, bot5 at the TopBASE spawn (664,1431)
# for 4 min; every stuck event made its cell a WALL for every vehicle for the rest of the run (one event, drive-throughs ignored), and walls
# learned in earlier rounds stayed walls - ONE prior cell (814,1262) [2 stuck, 0 passes] closed the only road down from the summit (the road
# the player drove at 13-15 m/s twice), and the run's cells closed every exit of the sandBase tank spawn ('no path after 1 expansion').
# Learned cells are now a COST, never a wall: LEARN_EXTRA per metre per unit of weight (weight = stuck events - drive-throughs / LEARN_PASS_DIV,
# capped LEARN_W_MAX); a route through one costs more, so the planner goes round when there is a way round and drives through when it is the only way [D]
LEARN_EXTRA = 6.0
LEARN_W_MAX = 3.0
LEARN_PASS_DIV = 2.0
# v59z57 (USER s8t110 '1-5': learn from the player's driving): cells a human drove through (Maps/<level>/human_drive.json, brainlib/humanrec.py)
# cost HDRIVE_DISC less per metre (1.0 -> 0.6: his roads first, still never cheaper than a straight line by more than that); a cell where his
# vehicle STOOD (a sampled position) that the tank map calls blocked is opened (load_human_drive) [D]
HDRIVE_DISC = 0.4
# v59z95 (FACT [V Market Garden test 4 log + vnav.bin + human_drive.json]: the 2365 cells opened by the rule above are 3.5 % of the drivable
# cells and held 323 of 2400 VDRV samples, but 51 of the 107 VSTUCK events off the bridges - 15.8 % of the driving samples in them ended
# stuck against 2.7 % in the cells the game's tank map calls open; cells sampled in ONE round: 29 driving samples, 14 stucks; they also got the
# 'player's road' discount, so routes preferred them (USER: 'Shermans around the Iron bridge cap were falling off the road' - 12 Sherman
# stucks in the 40 m square north of that point, beside the embanked road whose shoulder cells were opened)). The cells stay open (offline
# check: without the one-round cells 22 of 78 spawn -> point routes on Market Garden have no path, the iron bridge point among them), but an
# opened cell gets no discount and costs VOPEN_EXTRA more per metre (VOPEN_EXTRA_ONCE when sampled in one round only) - used when it is
# the way, not when a road the tank map knows runs beside it [D]
VOPEN_EXTRA = 2.0
VOPEN_EXTRA_ONCE = 4.0
# v59z98 (FACT [V Market Garden test 5 log + vnav.bin + human_drive.json]: VSTUCK 151, 104 of them one Priest between 14:32 and 14:40 around
# (1038-1082, 1458-1469) - single-round opened cells that thread through a block of houses; 94 of the 151 stucks lay in opened cells, which
# held 153 of 2255 VDRV samples. [V code] stuck learning never reached them: load_learned ran before load_human_drive and skipped every
# cell still blocked at that moment, so an opened cell started each round without its stuck events): an opened cell with VOPEN_STUCK_N
# stuck events and more stucks than drive-throughs - from earlier rounds (vnav_learned.json) or this one - is a blocked cell again [D].
# Offline with the PC's files after test 5: 76 of 2366 opened cells stay blocked; 69 of 78 spawn -> point routes keep a path - the 9 lost ones
# ran through cells with 6 and more stuck events (the same 9 are lost at a threshold of 2, 3, 4 or 6).
VOPEN_STUCK_N = 3
AMPH_BANK_MAX_DEG, AMPH_STEEP_EXTRA = 26, 30.0
PARTIAL_M = 60.0   # [D] v59z135: a search that runs dry returns the route to its reached cell nearest the goal within this many metres
AMPH_STUCK_EXTRA = 60.0   # [D] v59z135: per metre on a bank cell vehicles got stuck in (was a wall - no path to (421,631) on Hellendoorn)   # [D] v59z130: see set_bank (fails seen at 33-36 deg, drives on at 13-24 deg [V])
# v59z139 PASSAGES STAY OPEN (USER 2026-11-19 FH Fall Weiss: 'tanks sitting on the bank of the rivers', 'worse/slower pathfinding'. FACTS
# [V sim FH_Fall_Weiss-1939 VPLANDIAG]: 'no path after the retries ... cells closed this round 14', start (289,493) = the west end of the stone
# bridge at (294,482); [V vnav.bin + Tank0Level0Map.raw]: the map's west and east halves meet only over three bridges (stonebridge_sml (294,482)
# and (555,856), Woodbrdg (374,729)) - closing one bridge cell cut 24 % of the map off; [V game log] 41 'no path', 24 of them 7tp routes from
# the west bank, 'VSTUCK 7tp' / VWATERHOLD at the bridge approach in earlier FH rounds (v59z118 / v59z121 notes)): a cell whose open
# neighbours lose their connection inside CUT_R cells when it closes is never closed by stucks - it keeps the cost [D]
CUT_R = 10
# v59z151 (USER 2026-11-21: 'After getting stuck, a vehicle plans its whole long route again, which took up to 16 s near the bridge ... I don't
# know why vehicles are struggling so much and seemingly much more in forgotten hope'. FACTS [V FH Fall Weiss log 00:47-00:59]: 406 plans, 95
# re-run with the cells round the start / goal opened and 81 again without other vehicles; 106 of 344 logged searches ended 'no path', and they
# took 2.80 M of the round's 5.25 M expansions (53 %) - typically 31-35 k each, searching the whole map before giving up because a vehicle
# stood on the bridge lane; 'path planning' waits: 67, median 5 s, p90 40 s, max 65 s): another vehicle's footprint is no wall but a cost of
# DYN_EXTRA per metre - one search finds the way round it, or through it when there is no other (vehicle_avoid handles it on the way) [D]
DYN_EXTRA = 15.0
VSTUCK_BLOCK_N = 3   # [D] v59z121: stuck events in one never-passed cell that close it for the rest of the round
LEARN_WALL_N, LEARN_WALL_K = 3, 3   # [D] v59z188 load_learned: stuck events over the rounds / x the drive-throughs that make a learned cell a wall

OUTSIDE_M, MESH_OPEN_F = 60.0, 0.3   # [D] s8t311: a point this far outside the box still has a nearest cell / share of the metal on open cells that says the level's tank map was made without its objects
SLIP_NEAR, SLIP_CLOSE_N, SLIP_EXTRA, SLIP_RIM = 4, 6, 3.0, 2   # [D] v59z216 load_clear: coarse cells round a slip cell / slip cells (of 16) that close a cell opened by a player's driving / route cost per metre beside one
EDGE_DIRS = ((1, 0), (0, 1), (1, 1), (1, -1), (-1, 0), (0, -1), (-1, -1), (-1, 1))   # v59z113: the planner's 8 steps; 4 + their opposites
EDGE_MIRROR = (4, 5, 6, 7)
# s8t340 BRIDGE CELLS (rules and facts: tools/vnavgen.py docstring - the coarse parts of a crater field joined through blocked cells that hold the tank map's
# 1 m lanes; header 'bridge' [[cell, x, z], ...]): a route through such a cell goes to its open 1 m point (wp), not the cell centre. Switch vbridge 0 =
# those cells are blocked again at load.
# s8t340 WATER HOLLOWS (USER 2026-12-04 'Yes fix the notes you'd change ...'; 'the Mark IV stuck at (722,797)'). FACTS [V Broodseinde Heightmap.raw (4 m
# vertices), water level 75.0, scratchpad t340 hraw.py / mk4spot.py + bf42brain.log 23:32:06-23:32:49]: the Mark4 drove into a shell crater at (724,796),
# ground 73.55 = 1.45 m under the water, the crater walls ~27 deg - 'VSTUCK Mark4 at (722-724,797) ... cell ahead blocked' #1-#5, VLOOP #1-#2, speed 0.1-0.5
# with full throttle, then it never moved again; the tank map calls the crater open (its slope is under the map's 30 deg) and the walking map's wet layer
# starts at 1.5 m (so it was no BANK cell either). Open coarse cells whose centre ground lies HOLLOW_MIN_M to HOLLOW_MAX_M under the water level: Broodseinde
# 405 of 5681, other maps 0-14 (deeper open cells are bridge decks - BANK already prices them). NOW [D]: for a land (not amphibious) plan such a cell costs
# HOLLOW_EXTRA per metre per metre of depth (capped at HOLLOW_CAP_M) - a route goes round a flooded crater when a dry way is near, a ford with no dry way
# round is still driven. Switch vhollow.
HOLLOW_MIN_M, HOLLOW_MAX_M, HOLLOW_EXTRA, HOLLOW_CAP_M = 0.3, 1.5, 6.0, 1.2
# s8t340 FAR PARTIAL ROUTES (same message). FACTS [V bf42brain.log 23:32:50-23:33:54]: 'VPLAN Mark4 go: no path after 3867 expansions, 0 points to (1052,752)'
# 3x, 'path None ... ctl +0/+0.00' for 64 s until the round ended - a search that runs dry gave a route only when its reached cell nearest the goal lay
# within PARTIAL_M of the goal. NOW [D]: also when that cell is PARTIAL_GAIN_M+ nearer the goal than the start cell - the vehicle drives as far toward
# its goal as the map lets it instead of standing ('ok partial', VPLANSHORT as before). Switch vpartfar.
PARTIAL_GAIN_M = 40.0
# s8t340 second review - GOAL IN THE START'S PART: start() snaps a goal on blocked ground to the open cell nearest it within 12 cells, which can be a pocket
# (Broodseinde's crater field: 45 coarse parts before the bridge cells) no land search from the start reaches - the search then runs through the start's
# whole part (up to max_total expansions) and ends 'no path' or 'ok partial'. NOW [D]: for a land plan whose snapped goal lies in another 4-neighbour part
# of the open cells than the start (a land step goes diagonally only past two open sides, so these parts are exactly what it can reach; scipy label,
# remade when the grid changes), the goal is the start part's cell nearest the goal within OUTSIDE_M of the snapped goal (none: as before); the route
# then ends there ('ok goalpart', VPLANSHORT as for any short route) and never jumps on to the goal itself. Switch vgoalpart.
try:
    from . import switches as _sw40
    VBRIDGE_ON = _sw40.flag("vbridge", True); HOLLOW_ON = _sw40.flag("vhollow", True); PARTFAR_ON = _sw40.flag("vpartfar", True)
    GOALPART_ON = _sw40.flag("vgoalpart", True)
except Exception: VBRIDGE_ON = HOLLOW_ON = PARTFAR_ON = GOALPART_ON = True
# s8t341 SMOOTHING KEEPS OFF STUCK CELLS (USER 2026-12-05 'Vehicles also seemed to get stuck in the ponds'). FACTS [V bf42brain.log 02:10:35-02:12:05]: the PomPom
# at (571-575, 757-761) - 'VSTUCK ... cell ahead blocked' #1-#8, VLOOP #1-#5, every new route 'first [(674, 746)]' or '(630, 754)': the search went round the cells
# its stucks had closed / priced (note_stuck, VSTUCK_BLOCK_N), then smooth() pulled the string straight back across them - it tests only the 1 m tank map and the
# water ([V scratchpad t341 pond341.py]: the 1 m map is open there, a 1.3 m rise at x 580). NOW [D]: a smoothed straight stretch must not cross a coarse cell
# with stuck events (learned, this round or earlier: self.learned) whose cost is still up (lw > 0 - drive-throughs bring it down, note_pass) and that the
# searched route itself does not pass; the cells are collected once per route (bad_learned: none near -> no test). Switch vsmoothlearn.
try:
    from . import switches as _sw41
    SMLEARN_ON = _sw41.flag("vsmoothlearn", True)
except Exception: SMLEARN_ON = True
class VNav:
    def __init__(self, path):
        raw = zlib.decompress(open(path, "rb").read())
        if raw[:5] != b"BFVN1": raise ValueError("not a BFVN1 file")
        n = struct.unpack_from("<I", raw, 5)[0]; m = json.loads(raw[9:9 + n].decode()); p = 9 + n
        self.meta = m; self.x0, self.z0, self.c, self.w, self.h = m["x0"], m["z0"], m["cell"], m["w"], m["h"]
        self.fw, self.fh = m["fw"], m["fh"]
        sz = self.w * self.h; self.grid = bytearray(raw[p:p + sz]); p += sz
        nb = (self.fw * self.fh + 7) // 8; self.fine = raw[p:p + nb]; p += nb
        hb = raw[p:p + 2 * sz]; self.hgt = [struct.unpack_from("<e", hb, 2 * k)[0] for k in range(sz)]
        self.bwp = {}   # s8t340 bridge cells (VBRIDGE_ON): cell -> its open 1 m route point
        for e_ in (m.get("bridge") or ()):
            try:
                k_ = int(e_[0])
                if not 0 <= k_ < sz: continue
                if VBRIDGE_ON: self.bwp[k_] = (float(e_[1]), float(e_[2]))
                else: self.grid[k_] = 1
            except (TypeError, ValueError, IndexError): pass
        self.hollow = None   # s8t340 HOLLOW_ON: open cell -> metres of its ground under the water level, capped at HOLLOW_CAP_M (set_bank)
        self.learned = set()   # coarse cells with learned stuck events (v59z56: a route COST via lw, not a wall; team-shared through the planner)
        self.lw = {}           # v59z56: cell -> cost weight (stuck events minus drive-throughs / LEARN_PASS_DIV, capped)
        self.hd = set()        # v59z57: cells on a human's driven route (cheaper)
        self.opened = {}       # v59z95: blocked cells opened by a player's driving -> extra cost per metre
        self.mesh_open = False
        self.pline = frozenset()   # s8t425 POLELINE: planner cells of a pole row (set_posts)
        self.dear = None   # s8t427 CRASHMEM: {cell: extra cost per m} round places where vehicles crash / get stuck (drivemem._dear)
        self.road = None   # s8t426 ROADS: per planner cell 0 = off the road, 1 = road, 2 = its middle (set_roads); None = no roads known
        self.stale = False         # s8t425: the 1 m map was changed, near / edge / wall not made again yet (refit)
        self.mesh = self.mesh5 = self.hard = self.free = self.slip = self.slip1 = None; self.slip_near = self.slip_edge = None   # v59z216: load_clear
        self.learn_raw = {}    # v59z98: cell -> (stuck events, drive-throughs) of earlier rounds, blocked cells included
        self.stuck_closed = 0
        self.ev = {}; self.passes = {}; self.prior = set()   # v54c: stuck events / drive-throughs per cell this run, cells blocked from earlier runs
        self.gates = self._read_gates(path)   # s8t428 GATELEARN (rules at GATELEARN_ON): closed steps vehicles drove through
        self.near = self._build_near()
        self.edge = self._build_edge()   # v59z113
        self.wall = self._build_wall() if FINEWALL else None   # s8t422 FINEWALL
        self.wpart = self._wall_parts() if self.wall is not None else None   # (also the goal parts when scipy is missing)
        self.bank = None; self.wetf = None   # v58p: set_bank(nav) - BANK coarse cells / walking-map wet test for path smoothing
        self.wetc = None   # v59z125: coarse water cells (set_bank)
        self._pl = None    # s8t340 GOALPART_ON: (crc32 of the grid, part label per cell) - see _parts
        if GOALPART_ON: self._parts()   # at load: the first scipy import takes ~0.4 s [V t340\gp340.py], a relabel after a grid change 0.2-0.5 ms
    # ---- v54c learning across rounds (USER 2026-11-02: infantry already learns and documents new movement routes every round - account for
    # vehicles as well). Maps/<level>/vnav_learned.json: 'x,z' (coarse cell centre, world m) -> [stuck events, drive-throughs], merged every
    # round. At start a cell with >= LEARN_MIN stuck events and more stuck events than drive-throughs is blocked for planning (same 2-event rule
    # as the infantry's tools/navlearn.py: one event can be another vehicle, two independent events = an obstacle the tank map misses) [D].
    def _key(self, k): x, z = self.xz(k); return f"{x:.0f},{z:.0f}"
    def wp(self, k):
        """s8t340: the route point of coarse cell k - a bridge cell's open 1 m point (tools/vnavgen.py), else the cell centre"""
        p = self.bwp.get(k) if self.bwp else None
        return p if p is not None else self.xz(k)
    def load_learned(self, path, min_ev=2):
        try: d = json.load(open(path))
        except (OSError, ValueError): return 0
        if d.get("cell") not in (None, self.c): return 0
        walls_ = []
        for key, (st_, ps_) in (d.get("cells") or {}).items():
            try:
                kr_ = self.k(*(float(v) for v in key.split(",")))
                if kr_ is not None: self.learn_raw[kr_] = (st_, ps_)   # v59z98: every cell's events (load_human_drive asks before it opens a cell)
            except (ValueError, TypeError): pass
            if st_ >= min_ev and st_ > ps_:
                x, z = (float(v) for v in key.split(",")); k = self.k(x, z)
                if k is not None and not self.grid[k]:
                    self.prior.add(k); self.learned.add(k); self.lw[k] = min(LEARN_W_MAX, max(0.5, st_ - ps_ / LEARN_PASS_DIV))
                    if st_ >= LEARN_WALL_N and st_ >= LEARN_WALL_K * ps_: walls_.append(k)
        # v59z188 LEARNED WALLS (USER 2026-11-25: 'Tanks still get stuck' - fix it. FACTS [V bf42brain.log 00:14-00:27 + 8 earlier Mimoyecques logs +
        # vnav_learned.json]: 69 VSTUCK in 12.5 min, 56 of them within 8 m of a spot where vehicles stuck in earlier rounds (340 stucks there); the cell
        # 6 m ahead of the R75's stuck at (857,912) holds [13 stucks, 0 drive-throughs] and is still on routes - a learned cell only costs up to
        # LEARN_W_MAX 3 x per metre (v59z56), and VSTUCK_BLOCK_N closes a cell only for the round where 3 stucks fall in it; 'VLEARN 15 vehicle cells
        # blocked from earlier rounds' = cost cells): a cell with LEARN_WALL_N+ stuck events over the rounds and at least LEARN_WALL_K x as many as
        # drive-throughs is a WALL at the start, most stucks first - unless closing it would split its neighbours (is_cut, the v59z139 passage
        # rule, checked against the walls already placed): then it keeps the cost [D]
        self.walled = 0; self.wall_cut_kept = 0
        for k in sorted(walls_, key=lambda k_: -self.learn_raw.get(k_, (0, 0))[0]):
            if self.is_cut(k): self.wall_cut_kept += 1; continue
            self.grid[k] = 1; self.walled += 1
        return len(self.prior)
    def load_human_drive(self, path):
        """v59z57 -> (route cells, opened cells) from human_drive.json"""
        try: d = json.load(open(path))
        except (OSError, ValueError): return 0, 0
        if d.get("cell") not in (None, self.c): return 0, 0
        # v59z91b (USER Market Garden test s8t163: 'Tanks seem to stop on the bridge before fully crossing and turn sideways'). FACTS [V s8t163 log +
        # vnav.bin + human_drive.json]: 34 of 85 VSTUCK events on the iron bridge - Kubelwagen at (1191.5,1160) hd 87-91, PanzerIV at (1185,1148-
        # 1168) hd -90 'cell ahead blocked': both faced the SIDE of the deck; 'VPLAN Kubelwagen flank ... from (1191,1160) first [(1194,1158),
        # (1198,1158), (1202,1158)]' = a route off the deck's east side. The game's tank map walls both bridges; the rule below ('a player's vehicle
        # was sampled in this blocked coarse cell -> open it') opened the 4 m cells along BOTH sides of both decks (players drove on the deck, its
        # edge cells are blocked coarse cells) - 2593 cells on this map - and linked the deck to the ground beside / under it. A coarse cell that
        # holds a deck-rim cell (deck_rim.json, tools/deckrim.py: beside a deck, 1.5+ m under its surface) is never opened [D].
        rimc = set()
        try:
            for key in (json.load(open(os.path.join(os.path.dirname(path), "deck_rim.json"))).get("cells") or {}):
                x, z = (float(q) for q in key.split(",")); kk = self.k(x + 0.5, z + 0.5)
                if kk is not None: rimc.add(kk)
        except (OSError, ValueError): pass
        op = 0; self.rim_skip = 0; self.once_n = 0
        for key, v in (d.get("cells") or {}).items():
            try: x, z = (float(q) for q in key.split(",")); k = self.k(x, z)
            except ValueError: continue
            if k is None: continue
            if len(v) > 1 and v[1] >= 1 and self.grid[k] and k in rimc: self.rim_skip += 1; continue
            if len(v) > 1 and v[1] >= 1 and self.grid[k]:
                lr_ = self.learn_raw.get(k)
                if lr_ is not None and lr_[0] >= VOPEN_STUCK_N and lr_[0] > lr_[1]: self.stuck_closed += 1; continue   # v59z98: vehicles got stuck here before
                self.grid[k] = 0; op += 1; self.opened[k] = VOPEN_EXTRA if v[1] >= 2 else VOPEN_EXTRA_ONCE; self.once_n += v[1] < 2; continue
            if v[0] >= 1: self.hd.add(k)
        # v59z149 (USER 2026-11-20 FH Fall Weiss: 'took the Pnz II for a spin ... how easy it was to get over that hill's height'. FACTS [V log
        # HUMANVEH 23:16:56-23:17:36: the player's Panzer II from (725,583) y 38 over the crest (674,604) y 50 down to (566,602) y 41, 5-7 m/s;
        # offline replan on the PC's vnav.bin + human_drive.json]: the cells his drive opened form a DIAGONAL lane through the blocked slope band -
        # (710,586) -> (706,586) -> (702,590): both corner cells (702,586) / (706,590) blocked, so the planner (no corner cutting) never used it
        # and routed (714,586) -> (678,602) round the south (714,634). A hull driving a diagonal sweeps both corner cells next to the shared
        # corner: between two human-route cells that touch only diagonally with both corners blocked, the corner cell with more open 1 m cells
        # (the game's tank map) opens at VOPEN_EXTRA_ONCE - not a deck-rim cell, not a cell vehicles got stuck in (v59z98) [D]
        hc_ = set()
        for key in (d.get("cells") or {}):
            try: x, z = (float(q) for q in key.split(",")); k = self.k(x, z)
            except ValueError: continue
            if k is not None and not self.grid[k]: hc_.add(k)
        w_ = self.w; self.corner_n = 0
        def fo_(k):
            cx_, cz_ = (k % w_) * self.c + self.x0, (k // w_) * self.c + self.z0
            return sum(1 for a in range(int(self.c)) for b in range(int(self.c)) if self.fine_open(cx_ + a + 0.5, cz_ + b + 0.5))
        for k in list(hc_):
            kx, kz = k % w_, k // w_
            for dx, dz in ((1, 1), (1, -1)):
                ax, az = kx + dx, kz + dz
                if not (0 <= ax < w_ and 0 <= az < self.h) or az * w_ + ax not in hc_: continue
                c1, c2 = kz * w_ + ax, az * w_ + kx
                if not self.grid[c1] or not self.grid[c2]: continue
                ok_ = [c for c in (c1, c2) if c not in rimc and not ((self.learn_raw.get(c) or (0, 0))[0] >= VOPEN_STUCK_N and self.learn_raw[c][0] > self.learn_raw[c][1])]
                if not ok_: continue
                c = max(ok_, key=fo_); self.grid[c] = 0; self.opened[c] = VOPEN_EXTRA_ONCE; op += 1; self.corner_n += 1
        return len(self.hd), op
    def load_clear(self, path):
        """v59z216 (Maps/<level>/vclear.bin, tools/vclear.py - facts there) -> {'free', 'hard', 'slip', 'closed'} counts or None: 1 m layers for the vehicle driver.
        free = blocked only by the map's growth round an object, hard = an object's metal within 1 m, slip = a slope that ends in water; a cell a player's
        driving opened is closed again when SLIP_CLOSE_N of its 1 m cells slip"""
        try: raw = zlib.decompress(open(path, "rb").read())
        except (OSError, zlib.error): return None
        if raw[:5] != b"BFVC1": return None
        n = struct.unpack_from("<I", raw, 5)[0]; m = json.loads(raw[9:9 + n].decode())
        if (m["x0"], m["z0"], m["fw"], m["fh"]) != (self.x0, self.z0, self.fw, self.fh): return None
        nb = (self.fw * self.fh + 7) // 8; p = 9 + n
        if len(raw) < p + 4 * nb: return None
        self.mesh, self.hard, self.free, self.slip = (raw[p + q * nb:p + (q + 1) * nb] for q in (0, 1, 2, 3))
        n5 = (self.fw * self.fh * 4 + 7) // 8; self.mesh5 = raw[p + 4 * nb:p + 4 * nb + n5] if len(raw) >= p + 4 * nb + n5 else None   # the metal at 0.5 m
        S = int.from_bytes(self.slip, "little")
        for _ in range(SLIP_RIM): S |= (S << 1) | (S >> 1); S |= (S << self.fw) | (S >> self.fw)
        S &= (1 << (nb * 8)) - 1
        self.slip1 = S.to_bytes(nb, "little")   # the slip cells + SLIP_RIM cells round them: no hull centre there (FACT [V Anzio (1164,1385)]: the map is open right up to the slope, a hull's side hangs over it; [V conn310.py] 2 m cut no level's vehicle map apart)
        # coarse cells within SLIP_NEAR cells of a slip cell (crew.edge_guard looks only there) / holding or touching one (they cost SLIP_EXTRA per metre)
        w, h, c = self.w, self.h, int(self.c); cnt = {}; se = bytearray(w * h)
        for lay in (self.slip, self.slip1):
            for bi, byte in enumerate(lay):
                if not byte: continue
                for bit in range(8):
                    if byte >> bit & 1:
                        q = bi * 8 + bit; kx, kz = (q % self.fw) // c, (q // self.fw) // c
                        if kx < w and kz < h:
                            if lay is self.slip: cnt[kz * w + kx] = cnt.get(kz * w + kx, 0) + 1
                            else: se[kz * w + kx] = 1
        self.slip_edge = se; near = bytearray(w * h); closed = 0
        for k, q in cnt.items():
            kx, kz = k % w, k // w
            for dz in range(-SLIP_NEAR, SLIP_NEAR + 1):
                for dx in range(-SLIP_NEAR, SLIP_NEAR + 1):
                    if 0 <= kx + dx < w and 0 <= kz + dz < h: near[(kz + dz) * w + kx + dx] = 1
            if q >= SLIP_CLOSE_N and k in self.opened: self.grid[k] = 1; self.opened.pop(k, None); self.hd.discard(k); closed += 1
        self.slip_near = near
        # s8t311 (FACT [V meshopen311.py]: FH Omaha Charlie 8251 of 11907 metal squares lie on cells its tank map calls open, every other level 0-9 %): there the objects are walls for the driver, elsewhere metal on an open cell is something hulls drive over (bridge beams)
        na = no = 0
        for bi, byte in enumerate(self.mesh):
            if byte: na += bin(byte).count("1"); no += bin(byte & ~self.fine[bi] & 255).count("1")
        self.mesh_open = na > 200 and no > MESH_OPEN_F * na
        return {"free": m["n"]["free"], "hard": m["n"]["hard"], "slip": m["n"]["slip"], "closed": closed, "mesh_open": self.mesh_open}
    def slips(self, x, z):
        fx, fz = int(x - self.x0), int(z - self.z0)
        if self.slip is None or not (0 <= fx < self.fw and 0 <= fz < self.fh): return False
        b = fz * self.fw + fx; return bool((self.slip[b >> 3] >> (b & 7)) & 1)
    def is_cut(self, k, R=CUT_R):
        """v59z139: True when closing open cell k would split its open neighbours apart (a bridge / gap / one-lane passage): no open path
        between all of them inside a (2R+1)-cell window without k"""
        # v59z149 (USER 2026-11-20 FH Fall Weiss: two Panzer IIs 'glitching out' at the foot of a hill, bailed out by the player. FACTS [V log +
        # offline replay of vnav.bin / vnav_learned.json / human_drive.json from the PC with this round's VSTUCK lines]: the Wz34's third stuck
        # at (291.7,503) 23:16:40 closed cell (286,498) - the west approach to the stone bridge (294,482) is a DIAGONAL lane two cells wide:
        # (282,498)+(286,498) / (286,494)+(290,494); without (286,498) the step (282,498) -> (286,494) cuts a blocked corner, which the planner
        # never does (step: 'no corner cutting'), but this test walked it and said 'not a passage'. From then on every route between the map's
        # halves failed: VPLANDIAG 'no path after the retries' for the Panzer II (727,581) -> (234,526), the Wz34 (292,503) -> (800,574) and a
        # 7tp (223,718) -> (782,574) [V replay: all three 'no path' with the cell closed, 'ok' without]; the two Panzer IIs sat with path None):
        # the neighbours and the flood use the planner's own step rule - a diagonal step only when both corner cells are open (k counts closed)
        w, h, g = self.w, self.h, self.grid; kx, kz = k % w, k // w
        def op_(ax, az): return 0 <= ax < w and 0 <= az < h and not g[az * w + ax]
        nb = [(kx + dx, kz + dz) for dx, dz in EDGE_DIRS if op_(kx + dx, kz + dz) and (not (dx and dz) or (op_(kx + dx, kz) and op_(kx, kz + dz)))]
        if len(nb) < 2: return False
        seen = {nb[0]}; todo = [nb[0]]; want = set(nb)
        while todo and not want <= seen:
            cx, cz = todo.pop()
            for dx, dz in EDGE_DIRS:
                ax, az = cx + dx, cz + dz
                if (ax, az) in seen or (ax, az) == (kx, kz) or abs(ax - kx) > R or abs(az - kz) > R or not op_(ax, az): continue
                if dx and dz and (not op_(ax, cz) or not op_(cx, az) or (ax, cz) == (kx, kz) or (cx, az) == (kx, kz)): continue   # no corner cutting
                seen.add((ax, az)); todo.append((ax, az))
        return not want <= seen
    def note_stuck(self, k):
        if k is None: return
        if self.grid[k] == 0 and self.is_cut(k):   # v59z139: a passage cell is never closed - stucks there only raise its cost
            self.ev[k] = self.ev.get(k, 0) + 1; self.learned.add(k); self.lw[k] = min(LEARN_W_MAX, self.lw.get(k, 0.0) + 1.0); self.cut_kept = getattr(self, "cut_kept", 0) + 1
            return
        self.ev[k] = self.ev.get(k, 0) + 1; self.learned.add(k); self.lw[k] = min(LEARN_W_MAX, self.lw.get(k, 0.0) + 1.0)
        if k in self.opened and self.ev[k] + self.learn_raw.get(k, (0, 0))[0] >= VOPEN_STUCK_N and self.ev[k] > self.passes.get(k, 0):   # v59z98: an opened cell that stops vehicles is closed again
            self.grid[k] = 1; self.opened.pop(k, None); self.hd.discard(k); self.stuck_closed += 1; self.closed_now = getattr(self, "closed_now", 0) + 1
        elif not self.grid[k] and self.ev[k] >= VSTUCK_BLOCK_N and self.passes.get(k, 0) == 0:
            # v59z121 (USER 2026-11-17: 'allied tanks stuck on the banks of the river'. FACT [V log 01:13:35-01:15:04]: 7tp bot14 'VSTUCK 7tp at
            # (276-278, 494-498) hd 61-86 - backing off, cell ahead blocked' #2..#7 - the same cell; a stuck event only raised the cell's cost
            # (lw, LEARN_W_MAX), every new route went through it again): VSTUCK_BLOCK_N stucks in one cell this round and no vehicle drove
            # through it -> closed for the rest of the round (the stucks still go to vnav_learned.json as before) [D]
            self.grid[k] = 1; self.stuck_closed += 1; self.closed_now = getattr(self, "closed_now", 0) + 1; self.round_closed = getattr(self, "round_closed", 0) + 1
    def note_pass(self, k):
        """a vehicle drove through cell k (only cells blocked by learning are counted)"""
        if k is not None and (k in self.prior or k in self.ev):
            self.passes[k] = self.passes.get(k, 0) + 1
            if k in self.lw: self.lw[k] = max(0.0, self.lw[k] - 1.0 / LEARN_PASS_DIV)   # v59z56: a drive-through lowers the cost at once
    def save_learned(self, path):
        if not self.ev and not self.passes: return None
        try: d = json.load(open(path))
        except (OSError, ValueError): d = {}
        if d.get("cell") not in (None, self.c): d = {}
        d["note"] = "v54c vehicle learned cells: 'x,z' coarse cell centre -> [stuck events, drive-throughs]; >= 2 stuck and stuck > passes = blocked at start"
        d["cell"] = self.c; c = d.setdefault("cells", {})
        for k in set(self.ev) | set(self.passes):
            key = self._key(k); o = c.get(key, [0, 0]); c[key] = [o[0] + self.ev.get(k, 0), o[1] + self.passes.get(k, 0)]
        json.dump(d, open(path, "w"), indent=0); return path
    # ---- cells ----
    def k(self, x, z):
        gx, gz = int((x - self.x0) // self.c), int((z - self.z0) // self.c)
        return gz * self.w + gx if 0 <= gx < self.w and 0 <= gz < self.h else None
    def xz(self, k): return (self.x0 + (k % self.w + 0.5) * self.c, self.z0 + (k // self.w + 0.5) * self.c)
    def open_c(self, k): return k is not None and not self.grid[k]   # v59z56: learned cells are open (a cost, see LEARN_EXTRA)
    def open_soft(self, k): return k is not None and not self.grid[k] and k not in self.learned   # spot pickers: avoid learned cells when choosing where to park
    def burn_buildings(self, rows, keep=()):
        """s8t424 BLDBURN (rule at BURN_OPEN_F): buildings the tank map misses -> blocked on the 1 m and coarse maps. rows = buildings.json rows
        [cx, cz, half along (ax, az), half across, ax, az, top y, height, template, kind]; keep = (x, z) or (x, y, z) points whose box stays as
        it is (vehicle spawns, control points; a point more than BURN_KEEP_DY over the box's ground - a roof - keeps nothing). Needs load_clear's
        metal layer. -> dict of counts, or None (switch off / no metal layer)"""
        if not BLDBURN_ON or self.mesh is None or not rows: return None
        fine = bytearray(self.fine); fw, fh, c, w = self.fw, self.fh, int(self.c), self.w
        n_b = n_f = 0; sk = {"keep": 0, "driven": 0, "raised": 0, "closed": 0}; touched = set(); out = []
        def bit(lay, q): return (lay[q >> 3] >> (q & 7)) & 1
        for r in rows:
            try:
                if int(r[9]) != 0: continue
                nm = str(r[8]).lower()
                if "brdg" in nm or "bridge" in nm: continue
                cx, cz, ha, hc, ax, az, top, hh = (float(v) for v in r[:8])
            except (TypeError, ValueError, IndexError): continue
            ha_, hc_ = ha - BURN_SHRINK_M, hc - BURN_SHRINK_M
            if ha_ < 0.5 or hc_ < 0.5 or max(ha, hc) > BURN_MAX_HALF_M: continue
            g = self.height(cx, cz)
            if g is None or top - hh > g + BURN_BOTTOM_M or top < g + BURN_MIN_TOP_M: sk["raised"] += 1; continue
            px, pz = -az, ax
            # (a spawn on the roof - the Con Tien bighouse1_m1 heli3_spawn y 51.8 / aagun_spawn y 51.0 over ground ~39 - keeps nothing on the ground)
            if any(abs((kp[0] - cx) * ax + (kp[-1] - cz) * az) <= ha + BURN_KEEP_PAD_M and abs((kp[0] - cx) * px + (kp[-1] - cz) * pz) <= hc + BURN_KEEP_PAD_M
                   and (len(kp) < 3 or kp[1] is None or kp[1] <= g + BURN_KEEP_DY) for kp in keep):
                sk["keep"] += 1; continue
            qs = []; n = op = me = 0; a = -ha_
            while a <= ha_ + 1e-6:
                b = -hc_
                while b <= hc_ + 1e-6:
                    fx, fz = int(cx + ax * a + px * b - self.x0), int(cz + az * a + pz * b - self.z0)
                    if 0 <= fx < fw and 0 <= fz < fh:
                        q = fz * fw + fx; n += 1; o = not bit(self.fine, q); op += o; me += bit(self.mesh, q)
                        if o: qs.append(q)
                    b += 1.0
                a += 1.0
            if n < 4 or op < BURN_OPEN_F * n or me < BURN_MESH_F * n: continue
            drv = False   # a human drove / vehicles passed (2+, more than they stuck) through a cell well inside the box -> it is passable there
            for k in self.cells_around(cx, cz, max(ha, hc)):
                kx, kz = self.xz(k); da, db = abs((kx - cx) * ax + (kz - cz) * az), abs((kx - cx) * px + (kz - cz) * pz)
                if da > ha_ - c * 0.5 or db > hc_ - c * 0.5: continue
                lr = self.learn_raw.get(k)
                if k in self.hd or k in self.opened or (lr is not None and lr[1] >= 2 and lr[1] > lr[0]): drv = True; break
            if drv: sk["driven"] += 1; continue
            for q in qs: fine[q >> 3] |= 1 << (q & 7); touched.add((q % fw) // c + ((q // fw) // c) * w)
            n_b += 1; n_f += len(qs); out.append(dict(t=str(r[8]), x=round(cx, 1), z=round(cz, 1), open=round(op / n, 2), metal=round(me / n, 2), m2=len(qs)))
        if not n_b:
            if self.stale: self.refit()
            return dict(buildings=0, m2=0, cells=0, **sk)
        self.fine = bytes(fine)
        for k in touched:
            if k >= len(self.grid) or self.grid[k] or k in self.bwp: continue
            x0_, z0_ = (k % w) * c, (k // w) * c; o_ = 0
            for b in range(c):
                for a in range(c):
                    fx, fz = x0_ + a, z0_ + b
                    if fx < fw and fz < fh and not bit(self.fine, fz * fw + fx): o_ += 1
            if o_ < COARSE_OPEN_F * c * c: self.grid[k] = 1; sk["closed"] += 1
        self.refit(); self.burned = out
        return dict(buildings=n_b, m2=n_f, cells=sk.pop("closed"), **sk)
    def refit(self):
        """the layers made from the 1 m / coarse maps, made again after a change (burn_buildings, set_posts)"""
        self.near = self._build_near(); self.edge = self._build_edge()
        if FINEWALL: self.wall = self._build_wall(); self.wpart = self._wall_parts() if self.wall is not None else None
        self._pl = None; self.stale = False
        if GOALPART_ON: self._parts()
    def set_posts(self, rows, keep=()):
        """s8t425 POSTS / POLELINE (rules at POSTS_ON): thin posts of buildings.json grown on the 1 m map, pole rows -> self.pline. The caller runs
        burn_buildings or refit() after it (self.stale). -> dict(posts, m2, rows, cells) or None (both switches off)"""
        if not (POSTS_ON or POLELINE_ON) or not rows: return None
        P = []; fw, fh = self.fw, self.fh
        for r in rows:
            try:
                if int(r[9]) != 0: continue
                x, z, ha, hc, top, hh = float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[6]), float(r[7])
            except (TypeError, ValueError, IndexError): continue
            nm = str(r[8]).lower()
            if max(ha, hc) > POST_HALF_M or min(ha, hc) > POST_THIN_M or hh < POST_H_M or "brdg" in nm or "bridge" in nm or self.k(x, z) is None: continue
            g = self.height(x, z)
            if top - hh > g + 1.0 or top < g + 0.8 * POST_H_M: continue   # hangs above the ground (a lamp on a wall) / sunk into it
            P.append((x, z, min(ha, hc), hh, nm))
        n_p = n_f = 0
        if POSTS_ON and P:
            fine = bytearray(self.fine); free = bytearray(self.free) if self.free is not None else None
            for x, z, th, hh, nm in P:
                if any(math.hypot(kp[0] - x, kp[-1] - z) < POST_KEEP_M for kp in keep): continue
                R = POST_GROW_M + th; m = 0; n = int(R) + 2; cx, cz = int(x - self.x0), int(z - self.z0)
                for b in range(cz - n, cz + n + 1):
                    for a in range(cx - n, cx + n + 1):
                        if not (0 <= a < fw and 0 <= b < fh) or math.hypot(self.x0 + a + 0.5 - x, self.z0 + b + 0.5 - z) > R: continue
                        q = b * fw + a; w_ = 1 << (q & 7)
                        if free is not None: free[q >> 3] &= ~w_ & 255   # (the post's own ring is no free ground for a hull's middle)
                        if not fine[q >> 3] & w_: fine[q >> 3] |= w_; m += 1
                n_p += m > 0; n_f += m
            if n_f or free is not None: self.fine = bytes(fine); self.stale = self.stale or n_f > 0
            if free is not None: self.free = bytes(free)
        cells = set(); n_r = 0
        if POLELINE_ON:
            T = {}
            for p in P:
                if p[3] >= PLINE_TALL_M: T.setdefault(p[4], []).append(p)
            for L in T.values():
                if len(L) < PLINE_N: continue
                nb = {i: [] for i in range(len(L))}; cosm = math.cos(math.radians(180.0 - PLINE_TURN_DEG))
                for i, p in enumerate(L):   # each post: its nearest neighbour, and the nearest one on the other side of it
                    q = sorted((math.hypot(o[0] - p[0], o[1] - p[1]), j) for j, o in enumerate(L) if j != i and abs(o[0] - p[0]) <= PLINE_GAP_M[1] and abs(o[1] - p[1]) <= PLINE_GAP_M[1])
                    q = [e for e in q if PLINE_GAP_M[0] <= e[0] <= PLINE_GAP_M[1]]
                    if not q: continue
                    d0, j0 = q[0]; nb[i].append(j0); ux, uz = (L[j0][0] - p[0]) / d0, (L[j0][1] - p[1]) / d0
                    for d, j in q[1:]:
                        if ((L[j][0] - p[0]) * ux + (L[j][1] - p[1]) * uz) / d <= cosm: nb[i].append(j); break
                E = {(min(i, j), max(i, j)) for i, js in nb.items() for j in js if i in nb[j]}   # both name each other
                adj = {}
                for i, j in E: adj.setdefault(i, []).append(j); adj.setdefault(j, []).append(i)
                seen = set()
                for s in adj:
                    if s in seen: continue
                    comp = []; st = [s]; seen.add(s)
                    while st:
                        i = st.pop(); comp.append(i)
                        for j in adj[i]:
                            if j not in seen: seen.add(j); st.append(j)
                    if len(comp) < PLINE_N: continue
                    n_r += 1
                    for i in comp:
                        for j in adj[i]:
                            if j > i: cells |= self._line_cells(L[i], L[j])
        self.pline = frozenset(k for k in cells if not self.grid[k])
        return dict(posts=n_p, m2=n_f, rows=n_r, cells=len(self.pline), seen=len(P))
    def set_roads(self, rows):
        """s8t426 ROADS (rules at ROADS_ON): rows of roads.json [x, z, width, heading, line] -> self.road; -> number of open road cells"""
        if not ROADS_ON or not rows: self.road = None; return 0
        w, h, c = self.w, self.h, self.c; R = bytearray(w * h)
        for r in rows:
            x, z, hw = float(r[0]), float(r[1]), max(ROAD_MIN_HALF_M, float(r[2]) / 2.0)
            a0, a1, b0, b1 = int((x - hw - self.x0) // c), int((x + hw - self.x0) // c), int((z - hw - self.z0) // c), int((z + hw - self.z0) // c)
            for b in range(max(0, b0), min(h - 1, b1) + 1):
                for a in range(max(0, a0), min(w - 1, a1) + 1):
                    d = math.hypot(self.x0 + (a + 0.5) * c - x, self.z0 + (b + 0.5) * c - z); k = b * w + a
                    if d <= ROAD_MID_M: R[k] = 2
                    elif d <= hw and not R[k]: R[k] = 1
        n = sum(1 for k in range(w * h) if R[k] and not self.grid[k]); self.road = R if n else None; return n
    def load_roads(self, path):
        """Maps/<level>/roads.json -> (open road cells, metres of road) or None (no file / unreadable)"""
        try: d = json.load(open(path)); return self.set_roads(d.get("rows") or []), int(d.get("drivable_m") or 0)
        except (OSError, ValueError, TypeError, IndexError, AttributeError): return None
    def on_road(self, x, z):
        """s8t426: (x, z) lies on a road cell"""
        if self.road is None: return False
        k = self.k(x, z); return k is not None and self.road[k] > 0
    def road_share(self, pts):
        """s8t426: share of a route's length that lies on roads (None: no roads known)"""
        if self.road is None or len(pts) < 2: return None
        L = on = 0.0
        for a, b in zip(pts, pts[1:]):
            d = math.hypot(b[0] - a[0], b[1] - a[1]); n = max(1, int(d / self.c)); L += d
            for t in range(n): on += d / n * self.on_road(a[0] + (b[0] - a[0]) * (t + 0.5) / n, a[1] + (b[1] - a[1]) * (t + 0.5) / n)
        return on / L if L > 0 else None
    def _road_sums(self, pts):
        """metres off the road along a searched route up to each of its points, or None (no roads, or the route uses none)"""
        if self.road is None: return None
        R = self.road; off = [0.0]; hit = False
        for a, b in zip(pts, pts[1:]):
            k = self.k(*b); on = k is not None and R[k] > 0; hit = hit or on; off.append(off[-1] + (0.0 if on else math.hypot(b[0] - a[0], b[1] - a[1])))
        return off if hit else None
    def _keeps_road(self, a, b, lim):
        """the straight stretch a -> b leaves the road for at most lim metres"""
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if d <= lim: return True
        n = max(1, int(d / 2.0)); s = d / n; off = 0.0; R = self.road
        for t in range(n):
            f = (t + 0.5) / n; k = self.k(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
            if k is None or not R[k]:
                off += s
                if off > lim: return False
        return True
    def _line_cells(self, a, b):
        """planner cells on the segment a -> b, joined side to side (no diagonal gap a step could slip through)"""
        d = math.hypot(b[0] - a[0], b[1] - a[1]); n = max(1, int(d / 0.5)); out = set(); last = None
        for t in range(n + 1):
            x, z = a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n; k = self.k(x, z)
            if k is None: last = None; continue
            if last is not None and k != last and k % self.w != last % self.w and k // self.w != last // self.w: out.add((last // self.w) * self.w + k % self.w)
            out.add(k); last = k
        return out
    def set_bridges(self, rows):
        """s8t423 BRIDGEWET: coarse cells within BRIDGE_PAD_M of a bridge's box (buildings.json rows [x, z, sx, sz, fx, fz, y, h, tmpl, f] whose
        template names a bridge) -> self.ubr; amphibious plans never step between them and the water (the deck is reached from its land ends)"""
        ub = set(); ube = set(); ubo = set()
        for r in rows:
            try:
                if not any(h_ in str(r[8]).lower() for h_ in ("brdg", "bridge")): continue
                x, z, sx, sz, fx, fz = float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])
            except (TypeError, ValueError, IndexError): continue
            L_ = math.hypot(fx, fz) or 1.0; fx, fz = fx / L_, fz / L_; k0 = self.k(x, z)
            if k0 is None: continue
            if BRIDGEEND_ON:   # s8t424 BRIDGEEND (rules at BRIDGEEND_ON): the row's half sizes (sx along (fx, fz), sz across) - the deck is the longer side
                if sz >= sx: hl, hw, lx, lz = sz, sx, -fz, fx
                else: hl, hw, lx, lz = sx, sz, fx, fz
                n = int((hl + BRIDGE_PAD_M) / self.c) + 3; cx, cz = k0 % self.w, k0 // self.w
                for dz in range(-n, n + 1):
                    for dx in range(-n, n + 1):
                        a, b = cx + dx, cz + dz
                        if not (0 <= a < self.w and 0 <= b < self.h): continue
                        px, pz = self.x0 + (a + 0.5) * self.c - x, self.z0 + (b + 0.5) * self.c - z
                        al, ac = abs(px * lx + pz * lz), abs(-px * lz + pz * lx)   # along the deck, across it
                        if al <= hl + BRIDGE_PAD_M and ac <= hw + BRIDGE_PAD_M:
                            ub.add(b * self.w + a)
                            if al >= hl + BRIDGE_PAD_M - BRIDGE_END_M and ac <= hw: ube.add(b * self.w + a)   # the deck's two ends
                        elif al <= hl + BRIDGE_PAD_M + 2.0 * self.c and ac <= hw + 0.5 * self.c: ubo.add(b * self.w + a)   # the ground in front of an end
                continue
            R_ = max(sx, sz) / 2.0 + BRIDGE_PAD_M; n = int(R_ / self.c) + 1
            cx, cz = k0 % self.w, k0 // self.w
            for dz in range(-n, n + 1):
                for dx in range(-n, n + 1):
                    a, b = cx + dx, cz + dz
                    if not (0 <= a < self.w and 0 <= b < self.h): continue
                    px, pz = self.x0 + (a + 0.5) * self.c - x, self.z0 + (b + 0.5) * self.c - z
                    u, v = px * fx + pz * fz, px * fz - pz * fx   # along the row's heading, across it
                    if (abs(u) <= sz / 2.0 + BRIDGE_PAD_M and abs(v) <= sx / 2.0 + BRIDGE_PAD_M) or (abs(u) <= sx / 2.0 + BRIDGE_PAD_M and abs(v) <= sz / 2.0 + BRIDGE_PAD_M): ub.add(b * self.w + a)
        ubo -= ub
        self.ubr = ub or None; self.ubr_n = len(ub); self.ubr_end = ube; self.ubr_out = ubo
    def fine_open(self, x, z):
        fx, fz = int(x - self.x0), int(z - self.z0)
        if not (0 <= fx < self.fw and 0 <= fz < self.fh): return False
        b = fz * self.fw + fx; return not ((self.fine[b >> 3] >> (b & 7)) & 1)
    def nearest_open(self, x, z, rmax=8):
        k0 = self.k(x, z)
        if self.open_c(k0): return k0
        if k0 is None:   # s8t311 (FACT [V FH Omaha 22:57 + 23:02 rounds]: the point (936,1135) lies 5 m outside the map's box (z0 1140) - no route at all, the SdKfz251 drove 640 m straight at it: 17 stucks): the box edge next to it
            cx, cz = min(max(x, self.x0 + 1.0), self.x0 + self.w * self.c - 1.0), min(max(z, self.z0 + 1.0), self.z0 + self.h * self.c - 1.0)
            if math.hypot(cx - x, cz - z) > OUTSIDE_M: return None
            k0 = self.k(cx, cz)
            if self.open_c(k0): return k0
            if k0 is None: return None
        gx, gz = k0 % self.w, k0 // self.w; best = None
        for r in range(1, rmax + 1):
            for dz in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if max(abs(dx), abs(dz)) != r: continue
                    a, b = gx + dx, gz + dz
                    if 0 <= a < self.w and 0 <= b < self.h and self.open_c(b * self.w + a):
                        d = dx * dx + dz * dz
                        if best is None or d < best[0]: best = (d, b * self.w + a)
            if best: return best[1]
        # s8t340 (tools/vnavgen.py --pts, MAPGEN 23): the box now also holds the spawns / guns outside the tank map's main component - a point outside
        # that component's box ('main') that finds nothing round itself is snapped onto that box as the s8t311 rule above did for points outside the file
        mb_ = self.meta.get("main")
        if mb_ and len(mb_) == 4 and not (mb_[0] <= x < mb_[2] and mb_[1] <= z < mb_[3]):
            cx, cz = min(max(x, mb_[0] + 1.0), mb_[2] - 1.0), min(max(z, mb_[1] + 1.0), mb_[3] - 1.0)
            if math.hypot(cx - x, cz - z) <= OUTSIDE_M: return self.nearest_open(cx, cz, rmax)
        return None
    def h_in(self, x, z):
        """v53h: terrain height (verified s7t4: mines resting on the ground read 0.0-0.1 m above it) or None outside the file's box"""
        if not (self.x0 <= x < self.x0 + self.w * self.c and self.z0 <= z < self.z0 + self.h * self.c): return None
        return self.height(x, z)
    def height(self, x, z):
        u, v = (x - self.x0) / self.c - 0.5, (z - self.z0) / self.c - 0.5
        i0, j0 = max(0, min(self.w - 1, int(math.floor(u)))), max(0, min(self.h - 1, int(math.floor(v))))
        i1, j1 = min(self.w - 1, i0 + 1), min(self.h - 1, j0 + 1); fu, fv = max(0.0, min(1.0, u - i0)), max(0.0, min(1.0, v - j0)); H = self.hgt; w = self.w
        return (H[j0 * w + i0] * (1 - fu) * (1 - fv) + H[j0 * w + i1] * fu * (1 - fv) + H[j1 * w + i0] * (1 - fu) * fv + H[j1 * w + i1] * fu * fv)
    def _build_near(self):
        """v53i: bytearray over coarse cells, 1 = a blocked fine cell within the cell grown by NEAR_MARGIN_M (summed-area rows of the fine map; only the
        rows at the coarse window edges are kept)"""
        fw, fh, c, M = self.fw, self.fh, self.c, NEAR_MARGIN_M
        # v59z113 (FACT [V vnav.bin of FH_Fall_Weiss-1939: fw 876, and of Iwo_Jima: fw 668]: this returned None - no NEAR layer at all - whenever
        # the 1 m map's width is not a multiple of 8, i.e. on every map whose planning grid has an odd number of columns; the 1 m bits are packed
        # over the whole array, so a row does not start on a byte): each row is cut out of the bit stream at its own offset
        tbl = [tuple((v >> j) & 1 for j in range(8)) for v in range(256)]
        need = {}
        for cz in range(self.h):
            need.setdefault(max(0, min(fh, cz * c - M)), None); need.setdefault(max(0, min(fh, cz * c + c + M)), None)
        from itertools import accumulate
        from operator import add
        cur = array.array("i", [0]) * (fw + 1); keep = {0: array.array("i", cur)} if 0 in need else {}
        for z in range(fh):
            s0 = z * fw; row = self.fine[s0 >> 3:(s0 + fw + 7) >> 3]; bits = []
            for v in row: bits.extend(tbl[v])
            bits = bits[s0 & 7:(s0 & 7) + fw]
            if len(bits) < fw: bits.extend([1] * (fw - len(bits)))
            pre = [0]; pre.extend(accumulate(bits))
            cur = array.array("i", map(add, cur, pre))
            if z + 1 in need: keep[z + 1] = cur
        near = bytearray(self.w * self.h); nn_ = bytearray(self.w * self.h) if CLUTTER_ON else None
        for cz in range(self.h):
            z0, z1 = max(0, min(fh, cz * c - M)), max(0, min(fh, cz * c + c + M)); A, B = keep[z0], keep[z1]
            for cx in range(self.w):
                x0, x1 = max(0, cx * c - M), min(fw, cx * c + c + M)
                n_ = B[x1] - B[x0] - A[x1] + A[x0]
                if n_ > 0:
                    near[cz * self.w + cx] = 1
                    if nn_ is not None: nn_[cz * self.w + cx] = min(255, n_)
        self.nearn = nn_
        return near
    def set_bank(self, nav):
        """v58p: BANK mask from the walking map's wet layer (brainlib/nav.py meta['wet']) -> number of BANK cells (0 without a wet layer)"""
        wet = getattr(nav, "wet", None) if nav is not None else None
        wlh_ = getattr(nav, "wl", None) if nav is not None else None
        if HOLLOW_ON and wlh_ is not None:   # s8t340 WATER HOLLOWS (rules at HOLLOW_MIN_M)
            ho_ = {}
            for k in range(self.w * self.h):
                if self.grid[k]: continue
                d_ = float(wlh_) - float(self.hgt[k])
                if HOLLOW_MIN_M <= d_ < HOLLOW_MAX_M: ho_[k] = min(d_, HOLLOW_CAP_M)
            self.hollow = ho_ or None
        if wet is None: return 0
        bank = bytearray(self.w * self.h); r = WET_BANK_M; n = int(r // self.c) + 1; nw = nav.w
        for q in range(len(wet)):
            if not wet[q]: continue
            x, z = nav.x0 + q % nw + 0.5, nav.z0 + q // nw + 0.5
            k0 = self.k(x, z)
            if k0 is None: continue
            cx, cz = k0 % self.w, k0 // self.w
            for dz in range(-n, n + 1):
                for dx in range(-n, n + 1):
                    a, b = cx + dx, cz + dz
                    if 0 <= a < self.w and 0 <= b < self.h and not bank[b * self.w + a]:
                        px, pz = self.x0 + (a + 0.5) * self.c, self.z0 + (b + 0.5) * self.c
                        if abs(px - x) <= r + 0.5 and abs(pz - z) <= r + 0.5 and math.hypot(px - x, pz - z) <= r + 0.71: bank[b * self.w + a] = 1
        wc = bytearray(self.w * self.h)   # v59z125: coarse WATER cells (centre wet)
        for k in range(self.w * self.h):
            px, pz = self.xz(k)
            try:
                if nav.is_wet(px, pz): wc[k] = 1
            except Exception: pass
        self.wetc = wc
        # v59z130 (USER 2026-11-18, pics 1-2: 'Schwimmwagens plus LVTs beached on impossible angles. Make sure amphibious vehicles only get out of
        # water on slopes they can navigate when possible'). FACTS [V replays 223529 + 211903, Hellendoorn, water level 56.0]: bot LVT4 water
        # exits at (385,689-696) with a bank climb of 33-36 deg (bank_climb below) - stuck 12 of 12 times (moved <= 5 m in 20 s), the round's
        # LVT4 VSTUCK 13; Schwimmwagen exits at 13-24 deg drove on 120-240 m (3 of 4); the 1234 blocked dry bank cells: climb p10 / p50 / p90
        # 22 / 36 / 58 deg, the 86 open ones 12 / 18 / 39. The amphibious plan (v59z125) opened EVERY blocked bank cell. NOW: bank_climb[k] =
        # steepest rise (deg) from the cell to a coarse neighbour, a wet neighbour counted at the water surface; a blocked bank cell steeper
        # than AMPH_BANK_MAX_DEG costs AMPH_STEEP_EXTRA per metre for an amphibious plan (a gentler exit wins when there is one - 'when
        # possible'; no exit at all still drives the steep one)
        wl_ = getattr(nav, "wl", None); cl = bytearray(self.w * self.h)
        if wl_ is not None:
            W_, H_, c_ = self.w, self.h, self.c
            for k in range(W_ * H_):
                if not bank[k] or wc[k]: continue
                x_, z_ = k % W_, k // W_; h0 = max(self.hgt[k], wl_); m_ = 0.0
                for dz in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        a, b = x_ + dx, z_ + dz
                        if (dx or dz) and 0 <= a < W_ and 0 <= b < H_: m_ = max(m_, abs(max(self.hgt[b * W_ + a], wl_) - h0) / (c_ * math.hypot(dx, dz)))
                cl[k] = min(90, int(round(math.degrees(math.atan(m_)))))
        self.bank_climb = cl if wl_ is not None else None
        self.bank = bank; self.wetf = nav.is_wet; return sum(bank)
    def line_dry(self, a, b, half):
        """v58p: no wet walking-map cell on the segment or 'half' + 1.5 m to either side (path smoothing must not pull a route onto a bank)"""
        if self.wetf is None: return True
        d = math.hypot(b[0] - a[0], b[1] - a[1]); n = max(1, int(d)); s = half + 1.5
        px, pz = (-(b[1] - a[1]) / d * s, (b[0] - a[0]) / d * s) if d > 1e-6 else (0.0, 0.0)
        for t in range(n + 1):
            x, z = a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n
            if self.wetf(x, z) or self.wetf(x + px, z + pz) or self.wetf(x - px, z - pz): return False
        return True
    def _build_edge(self):
        """v59z113 -> bytearray, per coarse cell 8 bits (order of EDGE_DIRS): the straight line from this cell's centre to that neighbour's
        centre crosses a blocked 1 m cell (samples every 1 m from 0.5 m)"""
        w, h, c, grid, fine, fw, fh = self.w, self.h, self.c, self.grid, self.fine, self.fw, self.fh
        out = bytearray(w * h); half = c * 0.5
        for di, (ox, oz) in enumerate(EDGE_DIRS[:4]):
            n = int(round(math.hypot(ox, oz) * c)); st = [((j + 0.5) / n) for j in range(n)]; mi = EDGE_MIRROR[di]
            for b in range(h):
                b2 = b + oz
                if not 0 <= b2 < h: continue
                cz = b * c + half
                for a in range(w):
                    a2 = a + ox
                    if not 0 <= a2 < w: continue
                    k = b * w + a; k2 = b2 * w + a2
                    if grid[k] or grid[k2]: continue
                    cx = a * c + half
                    for t in st:
                        fx = int(cx + ox * c * t); fz = int(cz + oz * c * t)
                        if not (0 <= fx < fw and 0 <= fz < fh): continue
                        q = fz * fw + fx
                        if (fine[q >> 3] >> (q & 7)) & 1: out[k] |= 1 << di; out[k2] |= 1 << mi; break
        return out
    def _build_wall(self):
        """s8t422 FINEWALL -> bytearray like edge: the step (an edge bit already set) is closed when every one of FINEWALL_OFF parallel lines
        (a tank's width) crosses a blocked 1 m cell - a fence / table / wall across the whole step, not a trunk beside its centre line"""
        w, h, c, fine, fw, fh, edge = self.w, self.h, self.c, self.fine, self.fw, self.fh, self.edge
        out = bytearray(w * h); half = c * 0.5; n_ = 0; mid_ = []
        for di, (ox, oz) in enumerate(EDGE_DIRS[:4]):
            L = math.hypot(ox, oz); n = int(round(L * c)); st = [((j + 0.5) / n) for j in range(n)]; mi = EDGE_MIRROR[di]; px, pz = -oz / L, ox / L
            for k in range(w * h):
                if not (edge[k] >> di) & 1: continue
                a, b = k % w, k // w; k2 = (b + oz) * w + a + ox; cx, cz = a * c + half, b * c + half; all_ = True
                for o in FINEWALL_OFF:
                    hit = False
                    for t in st:
                        fx = int(cx + ox * c * t + px * o); fz = int(cz + oz * c * t + pz * o)
                        q = fz * fw + fx
                        if not (0 <= fx < fw and 0 <= fz < fh) or (fine[q >> 3] >> (q & 7)) & 1: hit = True; break
                    if not hit: all_ = False; break
                if all_: out[k] |= 1 << di; out[k2] |= 1 << mi; n_ += 1
        for k, k2 in self.gates:   # s8t428 GATELEARN
            for a, b in ((k, k2), (k2, k)):
                di = self._dir(a, b)
                if di is not None and (out[a] >> di) & 1: out[a] &= ~(1 << di) & 255; n_ -= a == k
        if WALLMID_ON:
            gc_ = {q for g in self.gates for q in g}   # (the cells of a learned gate: the way leads over the blocked metre in their middle)
            for k, k2, di, mi in self._mid_steps():
                if not (out[k] >> di) & 1 and k not in gc_ and k2 not in gc_: out[k] |= 1 << di; out[k2] |= 1 << mi; n_ += 1; mid_.append((k, k2, di, mi)); edge[k] |= 1 << di; edge[k2] |= 1 << mi   # (the search reads walls at edge steps)
        self.wall_mid = [len(mid_), 0]
        if mid_:   # s8t428 WALLMID: closed only where there is another way round - a step that parts the map stays a (dear) step (Cassino: 2 steps cut off 1020 cells)
            self.wall = out; lab = self._wall_parts()
            for k, k2, di, mi in mid_:
                if lab[k] != lab[k2]: out[k] &= ~(1 << di) & 255; out[k2] &= ~(1 << mi) & 255; n_ -= 1; self.wall_mid[1] += 1
        self.wall_n = n_
        return out
    def _dir(self, k, k2):
        """the planner's direction number of the step k -> k2 (neighbour cells), else None"""
        d = (k2 % self.w - k % self.w, k2 // self.w - k // self.w); return EDGE_DIRS.index(d) if d in EDGE_DIRS else None
    def _read_gates(self, path):
        """s8t428 GATELEARN: the opened steps of drive_places.json 'gates' [x1, z1, x2, z2, [who ..]] as cell pairs"""
        out = set()
        if not (GATELEARN_ON and FINEWALL): return out
        try: L = json.load(open(os.path.join(os.path.dirname(path), "drive_places.json"), encoding="utf-8")).get("gates") or []
        except (OSError, ValueError, AttributeError): return out
        for g in L:
            try: k, k2 = self.k(float(g[0]), float(g[1])), self.k(float(g[2]), float(g[3])); n = len(g[4])
            except (TypeError, ValueError, IndexError): continue
            if n >= GATE_N and k is not None and k2 is not None and self._dir(k, k2) is not None: out.add((min(k, k2), max(k, k2)))
        return out
    def shut_step(self, k, k2):
        """s8t428 GATELEARN: the step between two open neighbour cells is closed (FINEWALL / WALLMID)"""
        if self.wall is None or k is None or k2 is None or self.grid[k] or self.grid[k2]: return False
        di = self._dir(k, k2); return di is not None and bool((self.wall[k] >> di) & 1)
    def open_gate(self, k, k2):
        """s8t428 GATELEARN: opens that step now (the wall parts are made again beside the loop)"""
        a, b = self._dir(k, k2), self._dir(k2, k); self.gates.add((min(k, k2), max(k, k2)))
        self.wall[k] &= ~(1 << a) & 255; self.wall[k2] &= ~(1 << b) & 255; self.wall_n -= 1
        def job():
            try: self.wpart = self._wall_parts()
            except Exception: pass
        import threading; threading.Thread(target=job, daemon=True).start()
    def _mid_steps(self):
        """s8t428 WALLMID -> [(cell, neighbour, direction, mirror)]: the steps over a wall that runs through the middle of a cell (rules at WALLMID_ON)"""
        w, h, g, fine, fw, fh = self.w, self.h, self.grid, self.fine, self.fw, self.fh; c = int(self.c); R = []; side = {}; W = 3 * c; D4 = ((1, 0), (-1, 0), (0, 1), (0, -1))
        if c != self.c: return R
        for k in range(w * h):
            if g[k]: continue
            a, b = k % w, k // w; q = (b * c + c // 2) * fw + a * c + c // 2
            if not (fine[q >> 3] >> (q & 7)) & 1 or not (0 < a < w - 1 and 0 < b < h - 1): continue
            x0, z0 = (a - 1) * c, (b - 1) * c
            if x0 + W > fw or z0 + W > fh: continue
            op = [[not (fine[(z * fw + x) >> 3] >> ((z * fw + x) & 7)) & 1 for x in range(x0, x0 + W)] for z in range(z0, z0 + W)]
            own = [(i, j) for j in range(c, 2 * c) for i in range(c, 2 * c) if op[j][i]]; best = None
            while own:   # the parts of the cell's own ground; its side = the one with the most ground round it (not the inside of a house the cell touches)
                S = {own[0]}; st = [own[0]]
                while st:
                    i, j = st.pop()
                    for di, dj in D4:
                        p = (i + di, j + dj)
                        if 0 <= p[0] < W and 0 <= p[1] < W and op[p[1]][p[0]] and p not in S: S.add(p); st.append(p)
                own = [p for p in own if p not in S]
                if best is None or len(S) > len(best): best = S
            if best is None: continue
            side[k] = best
        for k, S in side.items():
            a, b = k % w, k // w
            for di, (ox, oz) in enumerate(EDGE_DIRS):
                nk = (b + oz) * w + a + ox; S2 = side.get(nk)   # a neighbour the wall cuts too: its own side's ground counts (window coordinates c cells apart)
                if g[nk] or any((i, j) in S and (S2 is None or (i - ox * c, j - oz * c) in S2) for j in range((1 + oz) * c, (2 + oz) * c) for i in range((1 + ox) * c, (2 + ox) * c)): continue
                R.append((k, nk, di, EDGE_DIRS.index((-ox, -oz))))
        return R
    def _wall_parts(self):
        """s8t422 FINEWALL -> array('i') part label per open coarse cell at load (the planner's 8 steps, corner rule, walls; 0 = blocked) - for
        _goal_in_part: a goal behind walls is aimed at the nearest cell of the start's part, not searched for until the cap"""
        import array
        w, h, g, wl = self.w, self.h, self.grid, self.wall; lab = array.array("i", bytes(4 * w * h)); n = 0
        for s in range(w * h):
            if g[s] or lab[s]: continue
            n += 1; lab[s] = n; q = [s]
            while q:
                k = q.pop(); kx, kz = k % w, k // w
                for di, (ox, oz) in enumerate(EDGE_DIRS):
                    a, b = kx + ox, kz + oz
                    if not (0 <= a < w and 0 <= b < h): continue
                    nk = b * w + a
                    if g[nk] or lab[nk] or (wl[k] >> di) & 1: continue
                    if ox and oz and (g[kz * w + a] or g[b * w + kx]): continue
                    lab[nk] = n; q.append(nk)
        return lab
    def span(self, x, z, nx, nz, lim=8.0, step=0.5):
        """v59z139: open distance (m) on the 1 m map from (x, z) along +(nx, nz) and -(nx, nz), each capped at lim; (0, 0) on a blocked point"""
        if not self.fine_open(x, z): return 0.0, 0.0
        out = []
        for sg in (1.0, -1.0):
            d = 0.0
            while d < lim and self.fine_open(x + sg * nx * (d + step), z + sg * nz * (d + step)): d += step
            out.append(d)
        return out[0], out[1]
    def line_wide(self, a, b, half=WIDE_HALF_M):
        """v53i: line_fine on the segment and on its two copies 'half' m to each side"""
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if d < 1e-6: return self.fine_open(*a)
        px, pz = -(b[1] - a[1]) / d * half, (b[0] - a[0]) / d * half
        return self.line_fine(a, b) and self.line_fine((a[0] + px, a[1] + pz), (b[0] + px, b[1] + pz)) and self.line_fine((a[0] - px, a[1] - pz), (b[0] - px, b[1] - pz))
    # ---- lines ----
    def line_fine(self, a, b, step=1.0):
        """every 1 m point on the straight segment a -> b is open on the 1 m tank map"""
        d = math.hypot(b[0] - a[0], b[1] - a[1]); n = max(1, int(d / step))
        return all(self.fine_open(a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n) for t in range(n + 1))
    def terrain_los(self, a, ya, b, yb, step=None):
        """terrain line of sight from (a, ya) to (b, yb) on the coarse heights (no objects) -> True when no height sample rises above the line"""
        step = step or self.c; d = math.hypot(b[0] - a[0], b[1] - a[1]); n = max(1, int(d / step))
        for t in range(1, n):
            f = t / n; x, z = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
            if self.height(x, z) > ya + (yb - ya) * f: return False
        return True
    def _off_route(self, pts, solid=None):
        """s8t425 POLELINE / PLANEHULL: the cells of pole rows and of the hulls in 'solid' (standing aircraft) inside the route's box that the searched
        route does not pass itself - smoothing must not cut through them"""
        if not self.pline and not solid: return frozenset()
        own = {self.k(*p) for p in pts}; m = WIDE_HALF_M + self.c
        x0, x1 = min(p[0] for p in pts) - m, max(p[0] for p in pts) + m; z0, z1 = min(p[1] for p in pts) - m, max(p[1] for p in pts) + m; out = set()
        for S in (self.pline, solid or ()):
            for k in S:
                if k in own: continue
                x, z = self.xz(k)
                if x0 <= x <= x1 and z0 <= z <= z1: out.add(k)
        return frozenset(out)
    def bad_learned(self, pts, solid=None):
        """s8t341 SMLEARN_ON (review): the coarse cells a smoothed route must not cut through - stuck cells (self.learned) whose cost is still up
        (lw > 0: drive-throughs bring it to 0) inside the route's box + one cell, not on the searched route itself; empty -> no test at all"""
        if len(pts) < 3: return frozenset()
        x_ = self._off_route(pts, solid)   # s8t425: + pole rows and standing aircraft the search went round
        if not SMLEARN_ON or not self.learned: return x_
        own = {self.k(*p) for p in pts}; m = WIDE_HALF_M + self.c
        x0, x1 = min(p[0] for p in pts) - m, max(p[0] for p in pts) + m; z0, z1 = min(p[1] for p in pts) - m, max(p[1] for p in pts) + m
        out = set()
        for k in self.learned:
            if k in own or self.lw.get(k, 0.0) <= 0.0: continue
            x, z = self.xz(k)
            if x0 <= x <= x1 and z0 <= z <= z1: out.add(k)
        return frozenset(out) | x_
    def line_unlearned(self, a, b, bad, half=WIDE_HALF_M):
        """s8t341 SMLEARN_ON: no 1 m point of the segment or of its copies 'half' m to each side lies in one of the cells 'bad' (bad_learned)"""
        if not bad: return True
        d = math.hypot(b[0] - a[0], b[1] - a[1]); n = max(1, int(d))
        px, pz = (-(b[1] - a[1]) / d * half, (b[0] - a[0]) / d * half) if d > 1e-6 else (0.0, 0.0)
        for t in range(n + 1):
            x, z = a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n
            for ox, oz in ((0.0, 0.0), (px, pz), (-px, -pz)):
                if self.k(x + ox, z + oz) in bad: return False
        return True
    def smooth(self, pts):
        """string pulling on the 1 m map: from each kept point jump to the farthest later point in a straight open line"""
        if len(pts) < 3: return list(pts)
        out = [pts[0]]; i = 0; bd_ = self.bad_learned(pts); rd_ = self._road_sums(pts)
        while i < len(pts) - 1:
            j = len(pts) - 1
            while j > i + 1 and not ((rd_ is None or self._keeps_road(pts[i], pts[j], rd_[j] - rd_[i] + ROAD_SLACK_M)) and (not bd_ or self.line_unlearned(pts[i], pts[j], bd_)) and self.line_wide(pts[i], pts[j]) and self.line_dry(pts[i], pts[j], WIDE_HALF_M)): j -= 1   # v53i: was line_fine (centre line only); v58p: + dry; s8t341: + stuck cells (cheap test first)
            out.append(pts[j]); i = j
        return out
    def _smooth_step(self, job):
        """v59z193 SMOOTH_SLICE_S: smooth() of job['sm']['pts'] resumed where the last call stopped -> True when done (job['path'] set)"""
        sm = job["sm"]; pts = sm["pts"]; out = sm["out"]; i = sm["i"]; j = sm["j"]; t_end = time.perf_counter() + SMOOTH_SLICE_S
        # s8t421 PLANQUEUE (rules at crew.PLANQ_ON): smoothing a route has SMOOTH_MAX_S in all - then the rest of the route stays the planner's cell
        # points (drivable, only zig-zag), so one long winding route cannot hold the one-search-a-loop queue [D]
        sm["ts"] = sm.get("ts", 0.0) + SMOOTH_SLICE_S
        if sm["ts"] > SMOOTH_MAX_S and i < len(pts) - 1:
            out.extend(pts[i + 1:]); job.update(done=True, path=out, why=sm["why"], sm=None); self.smooth_cut = getattr(self, "smooth_cut", 0) + 1; return True
        bd_ = sm.get("bad")
        if bd_ is None: bd_ = sm["bad"] = self.bad_learned(pts, job.get("solid"))   # s8t341 SMLEARN_ON: stuck cells off the searched route (once per job); s8t425: + pole rows, standing aircraft
        if "road" not in sm: sm["road"] = self._road_sums(pts) if job.get("wc") is None or AMPHROAD_ON else None   # s8t426 ROADS (3)
        rd_ = sm["road"]
        if len(pts) < 3: out[:] = list(pts); i = len(pts) - 1
        while i < len(pts) - 1:
            if j is None: j = min(len(pts) - 1, i + SMOOTH_LOOK_N)   # s8t428: (was the route's end)
            while j > i + 1 and not ((rd_ is None or self._keeps_road(pts[i], pts[j], rd_[j] - rd_[i] + ROAD_SLACK_M)) and (not bd_ or self.line_unlearned(pts[i], pts[j], bd_)) and self.line_wide(pts[i], pts[j]) and self.line_dry(pts[i], pts[j], WIDE_HALF_M)):
                j -= 1
                if time.perf_counter() > t_end: sm["i"], sm["j"] = i, j; return False   # resume by testing this j
            out.append(pts[j]); i = j; j = None
            if i < len(pts) - 1 and time.perf_counter() > t_end: sm["i"], sm["j"] = i, None; return False
        job.update(done=True, path=out, why=sm["why"], sm=None); return True
    def _finish(self, job, pts, why, smooth):
        """v59z193: a found route -> done at once (no smoothing: a water route) or handed to _smooth_step"""
        if not smooth: job.update(done=True, path=pts, why=why); return True
        job["sm"] = dict(pts=pts, out=[pts[0]], i=0, j=None, why=why); return self._smooth_step(job)
    # ---- sliced A* ----
    def cells_around(self, x, z, r):
        """v53z: tank-map cells whose centre lies within r m of (x, z)"""
        out = set(); n = int(r // self.c) + 1; k0 = self.k(x, z)
        if k0 is None: return out
        cx, cz = k0 % self.w, k0 // self.w
        for dz in range(-n, n + 1):
            for dx in range(-n, n + 1):
                xx, zz = cx + dx, cz + dz
                if 0 <= xx < self.w and 0 <= zz < self.h:
                    px, pz = self.x0 + (xx + 0.5) * self.c, self.z0 + (zz + 0.5) * self.c
                    if math.hypot(px - x, pz - z) <= r: out.add(zz * self.w + xx)
        return out
    def _parts(self):
        """s8t340 GOALPART_ON: 4-neighbour part label of every open coarse cell (0 = blocked) as a flat array, or None (no scipy); remade when the
        grid changed (learned / opened / closed cells - crc32 of the grid, ~1 ms)"""
        cr_ = zlib.crc32(self.grid)
        if self._pl is None or self._pl[0] != cr_:
            try:
                import numpy as np
                from scipy import ndimage
                lab_, _n = ndimage.label(np.frombuffer(bytes(self.grid), dtype=np.uint8).reshape(self.h, self.w) == 0)
                self._pl = (cr_, lab_.ravel())
            except Exception: self._pl = (cr_, None)
        return self._pl[1]
    def _goal_in_part(self, s, g, gx, gz):
        """s8t340 GOALPART_ON: g, or the cell of s's part nearest (gx, gz) within OUTSIDE_M of g when g lies in another part (none: g)"""
        try:
            lab = self._parts()
            wp_ = self.wpart   # s8t422 FINEWALL: parts behind walls too (a fenced compound with no gate: EoD NVA helipads)
            ls_ = int(lab[s]) if lab is not None else None
            if ls_ == 0 or ((lab is None or int(lab[g]) == ls_) and (wp_ is None or not wp_[s] or not wp_[g] or wp_[g] == wp_[s])): return g
            if lab is None:   # s8t422: no scipy (py 3.14 has no numpy) - the wall parts alone, pure Python over the window round g
                n_ = int(OUTSIDE_M // self.c) + 1; ga_, gb_ = g % self.w, g // self.w; gcx, gcz = self.xz(g); best = None
                for b_ in range(max(0, gb_ - n_), min(self.h, gb_ + n_ + 1)):
                    for a_ in range(max(0, ga_ - n_), min(self.w, ga_ + n_ + 1)):
                        k_ = b_ * self.w + a_
                        if self.grid[k_] or wp_[k_] != wp_[s]: continue
                        cx_, cz_ = self.xz(k_)
                        if math.hypot(cx_ - gcx, cz_ - gcz) > OUTSIDE_M: continue
                        d_ = math.hypot(cx_ - gx, cz_ - gz)
                        if best is None or d_ < best[0]: best = (d_, k_)
                return g if best is None else best[1]
            import numpy as np
            n_ = int(OUTSIDE_M // self.c) + 1; ga_, gb_ = g % self.w, g // self.w
            a0, a1, b0, b1 = max(0, ga_ - n_), min(self.w, ga_ + n_ + 1), max(0, gb_ - n_), min(self.h, gb_ + n_ + 1)
            sel_ = lab.reshape(self.h, self.w)[b0:b1, a0:a1] == ls_
            if wp_ is not None and wp_[s]: sel_ &= np.frombuffer(wp_, dtype=np.int32).reshape(self.h, self.w)[b0:b1, a0:a1] == wp_[s]
            zz, xx = np.nonzero(sel_)
            if not len(zz): return g
            cx_, cz_ = self.x0 + (xx + a0 + 0.5) * self.c, self.z0 + (zz + b0 + 0.5) * self.c
            gcx, gcz = self.xz(g)
            d_ = np.where(np.hypot(cx_ - gcx, cz_ - gcz) <= OUTSIDE_M, np.hypot(cx_ - gx, cz_ - gz), np.inf)
            i_ = int(np.argmin(d_))
            return g if not np.isfinite(d_[i_]) else int((zz[i_] + b0) * self.w + xx[i_] + a0)
        except Exception: return g
    def start(self, sx, sz, gx, gz, extra=None, max_total=60000, dyn=None, amph=False, solid=None):
        """-> job dict (pass to step) or None if start / goal have no open cell. extra(k) -> added cost per metre (>= 0) or None = blocked.
        v59z125: amph = an amphibious vehicle - water cells are open (WATER_EXTRA)."""
        wc = self.wetc if amph else None
        ks_, kg_ = self.k(sx, sz), self.k(gx, gz)
        s = ks_ if (wc is not None and ks_ is not None and wc[ks_]) else self.nearest_open(sx, sz)
        g = kg_ if (wc is not None and kg_ is not None and wc[kg_]) else self.nearest_open(gx, gz, 12)
        if s is None or g is None: return None
        gp_ = None
        if GOALPART_ON and wc is None:   # s8t340 second review: a land plan's goal in the start's part
            g2_ = self._goal_in_part(s, g, gx, gz)
            if g2_ != g: gp_ = g; g = g2_; self.goalpart_n = getattr(self, "goalpart_n", 0) + 1
        gxz = self.xz(g)
        return dict(s=s, g=g, gp=gp_, gxz=gxz, open=[(0.0, s)], cost={s: 0.0}, prev={}, extra=extra, n=0, cap=max_total, done=False, path=None, why=None, wc=wc,
                    h0=math.hypot(s % self.w - g % self.w, s // self.w - g // self.w),   # s8t340: the start cell's distance to the goal (cells) - PARTFAR_ON
                    solid=solid, start_xz=(sx, sz), goal_xz=(gx, gz), dyn=(dyn or set()) - {s, g}, dyn_cost=True)   # v53z: cells of other vehicles; v59z151: a cost, not blocked
    def step(self, job, max_exp=1500):
        """advance the search; -> True when finished (job['path'] = list of (x, z) or None, job['why'])"""
        if job["done"]: return True
        if job.get("sm") is not None: return self._smooth_step(job)   # v59z193 SMOOTH_SLICE_S
        w, h, c, grid, lw, near, hd = self.w, self.h, self.c, self.grid, self.lw, self.near, self.hd; nnr_ = getattr(self, "nearn", None); edge = self.edge; opnd = self.opened; ex = job["extra"]; op = job["open"]; cost = job["cost"]; prev = job["prev"]
        g = job["g"]; gx_, gz_ = g % w, g // w; D2 = math.sqrt(2.0); wc = job.get("wc"); se_ = self.slip_edge if wc is None else None; bcl_ = getattr(self, "bank_climb", None)
        ho_ = self.hollow if wc is None else None   # s8t340 water hollows: land plans only
        pln_ = self.pline or None   # s8t425 POLELINE
        dr_ = self.dear   # s8t427 CRASHMEM
        rd_ = self.road if wc is None or AMPHROAD_ON else None; hf_ = c * ROAD_H if rd_ is not None else c   # s8t426 ROADS (1), (2), (4)
        ubr_ = getattr(self, "ubr", None) if wc is not None else None   # s8t423 BRIDGEWET: amphibious plans only
        ube_ = getattr(self, "ubr_end", None) if (ubr_ is not None and BRIDGEEND_ON and job["s"] not in ubr_) else None   # s8t424 BRIDGEEND: not when it starts on / under a deck
        ubo_ = getattr(self, "ubr_out", None) or set()
        for _ in range(max_exp):
            if not op:
                # v59z135 (FACT [V offline replan of the Hellendoorn LVT at (563,937) -> (421,631)]: with Maps human_drive.json loaded the goal
                # (a blocked cell) snapped to an opened cell at (454,630) that no route reaches - 'no path' 8x, the LVT sat at its spawn for 1.6
                # min; without it the goal cell (402,662) is reached in 113 points): the search ran dry -> the route to the reached cell nearest
                # the goal when it is within PARTIAL_M of it
                bk_ = job.get("best")
                if bk_ is not None and (bk_[0] * c <= PARTIAL_M or (PARTFAR_ON and (job.get("h0") or 0.0) - bk_[0] >= PARTIAL_GAIN_M / c)):   # s8t340: or PARTIAL_GAIN_M nearer
                    pts = [bk_[1]]
                    while pts[-1] in prev: pts.append(prev[pts[-1]])
                    pts.reverse(); xz = [self.wp(q) for q in pts]   # s8t340: wp (a bridge cell's open point)
                    return self._finish(job, [job["start_xz"]] + xz[1:], "ok partial", wc is None or AMPHROAD_ON)   # v59z193: smoothing sliced
                job.update(done=True, why="no path"); return True
            f, k = heapq.heappop(op); ck = cost.get(k)
            hk_ = math.hypot(k % w - gx_, k // w - gz_)
            if f > ck + hk_ * hf_ + 1e-6: continue   # s8t426: an old queue entry - this cell was reached cheaper since (its better entry does the work; they used up the cap: Market Garden 11 of 60 routes)
            if job.get("best") is None or hk_ < job["best"][0]: job["best"] = (hk_, k)
            if k == g:
                pts = [k]
                while pts[-1] in prev: pts.append(prev[pts[-1]])
                pts.reverse(); xz = [self.wp(q) for q in pts]
                if job.get("gp") is None: xz[-1] = job["goal_xz"] if self.fine_open(*job["goal_xz"]) else xz[-1]   # s8t340: wp; GOALPART_ON: a moved goal ends at its cell
                return self._finish(job, [job["start_xz"]] + xz[1:], "ok" if job.get("gp") is None else "ok goalpart", wc is None or AMPHROAD_ON)   # v59z125: no smoothing for a water route (the smoother's dry-line test would cut it); v59z193: sliced
            job["n"] += 1
            if job["n"] > job["cap"]: job.update(done=True, why="cap"); return True
            kx, kz = k % w, k // w
            ek = edge[k]; wl_ = self.wall if wc is None or (WALLMID_ON and not wc[k] and not (self.bank is not None and self.bank[k])) else None
            for di, (ox, oz) in enumerate(EDGE_DIRS):
                a, b = kx + ox, kz + oz
                if not (0 <= a < w and 0 <= b < h): continue
                nk = b * w + a
                # v59z125: for an amphibious plan water cells AND bank cells are open - the tank map blocks the strip between the dry ground and
                # the water too ([V Iwo vnav: 2 blocked dry bank cells before the first wet one on a beach]); a real obstacle there is found by
                # the stuck rule (VSTUCK -> learned cell) like anywhere else [D]
                bk_ = self.bank
                wet_ = wc is not None and (wc[nk] or (bk_ is not None and bk_[nk]))
                if grid[nk] and not wet_: continue
                if ubr_ is not None and (nk in ubr_) != (k in ubr_):
                    if ube_ is not None:   # s8t424 BRIDGEEND: in / out only at a deck end, from / to the dry ground in front of it
                        in_, out_ = (nk, k) if nk in ubr_ else (k, nk)
                        if in_ not in ube_ or out_ not in ubo_ or wc[out_] or (bk_ is not None and bk_[out_]): continue
                    elif wet_ or wc[k] or (bk_ is not None and bk_[k]): continue   # s8t423 BRIDGEWET: no step between the water and a bridge's cells
                # v59z135 (USER 2026-11-18: 'the LVT ... was sitting at spawn doing nothing'. FACT [V log 23:01:28-23:02:14]: 'VPLAN LVT4
                # transport: no path after 18655 expansions ... to (421,631) from (563,937)' 8x (ok in round 223529, 113 points) - the v59z130 hard
                # closure of bank cells with stuck events (44 learned ones, Maps vnav_learned.json) shut every exit to that point [V offline replan]):
                # such a bank cell is no longer a wall - it costs AMPH_STUCK_EXTRA per metre (a free exit wins, none = this one)
                stuck_bank_ = wet_ and grid[nk] and not wc[nk] and ((self.ev.get(nk, 0) >= VSTUCK_BLOCK_N and self.passes.get(nk, 0) == 0)
                        or (self.learn_raw.get(nk, (0, 0))[0] >= VOPEN_STUCK_N and self.learn_raw[nk][0] > self.learn_raw[nk][1]))   # v59z130: a bank cell vehicles got stuck in VSTUCK_BLOCK_N times this round (no drive-through) is closed to amphibious plans too (v59z121 closes only open cells)
                if ox and oz and wc is None and (grid[kz * w + a] or grid[b * w + kx]): continue
                if ox and oz and wc is not None and wl_ is not None and not wet_ and any(grid[q] and not wc[q] and not (bk_ is not None and bk_[q]) for q in (kz * w + a, b * w + kx)): continue   # s8t428 WALLMID
                e = ex(nk) if ex else 0.0
                if e is None: continue
                if rd_ is not None and not rd_[nk]: e += ROAD_OFF   # s8t426 ROADS (1)
                if near is not None and near[nk]:
                    e += NEAR_EXTRA if rd_ is None or rd_[nk] != 2 else NEAR_EXTRA * ROAD_NEAR_F   # v53i; s8t426 ROADS (2)
                    if nnr_ is not None: e += CLUTTER_EXTRA * min(nnr_[nk], CLUTTER_N) / CLUTTER_N   # s8t423 CLUTTER
                if wc is not None and wc[nk]: e += WATER_EXTRA   # v59z125 amphibious
                elif wc is not None and grid[nk] and bcl_ is not None and bcl_[nk] > AMPH_BANK_MAX_DEG: e += AMPH_STEEP_EXTRA   # v59z130 steep bank exit
                if stuck_bank_: e += AMPH_STUCK_EXTRA   # v59z135
                elif self.bank is not None and self.bank[nk] and wc is None: e += WET_BANK_EXTRA   # v58p (an amphibious plan does not avoid the bank)
                if se_ is not None and se_[nk]: e += SLIP_EXTRA   # v59z216: beside a slope that ends in water
                if ho_ is not None and nk in ho_: e += HOLLOW_EXTRA * ho_[nk]   # s8t340: a flooded hollow (rules at HOLLOW_MIN_M)
                if pln_ is not None and nk in pln_: e += PLINE_EXTRA   # s8t425 POLELINE: through a row of poles
                if dr_ is not None and nk in dr_: e += dr_[nk]   # s8t427 CRASHMEM: vehicles crashed / got stuck here
                if nk in lw: e += LEARN_EXTRA * lw[nk]   # v59z56: learned stuck cell = extra cost, never a wall
                if nk in job["dyn"]: e += DYN_EXTRA   # v59z151: another vehicle's footprint
                if (ek >> di) & 1:
                    if wl_ is not None and not wet_ and (wl_[k] >> di) & 1: continue   # s8t422 FINEWALL: blocked across a tank's width
                    e += FINE_EDGE_EXTRA   # v59z113: the step's centre line crosses a blocked 1 m cell (a tree trunk between the cells)
                if nk in hd: e -= HDRIVE_DISC   # v59z57: the player's road
                elif nk in opnd: e += opnd[nk]   # v59z95
                nc = ck + (D2 if ox and oz else 1.0) * c * (1.0 + e)
                if nc < cost.get(nk, 1e18):
                    cost[nk] = nc; prev[nk] = k; heapq.heappush(op, (nc + math.hypot(a - gx_, b - gz_) * hf_, nk))
        return False

def load(here, level):
    p = os.path.join(here, "Maps", level, "vnav.bin")
    vn = VNav(p) if os.path.exists(p) else None
    if vn is not None and BRIDGEWET_ON:
        try: vn.set_bridges(json.load(open(os.path.join(here, "Maps", level, "buildings.json"))).get("rows") or [])
        except (OSError, ValueError, AttributeError, TypeError): pass
    if vn is not None: vn.load_roads(os.path.join(here, "Maps", level, "roads.json"))   # s8t426 ROADS
    return vn
