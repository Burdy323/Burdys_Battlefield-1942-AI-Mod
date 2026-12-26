"""v59z198 DOOR BREACHING WITH BANGALORES (USER 2026-11-28 FH Omaha Charlie co-op test: 'Check my player log - I blow up two doors on the bunkers
with two Bangalore torpedo on each door (Engineer class). Allied Bots need to know how to do this so they can get off the beach').

FACTS [V]:
 - level files (Conquest = SinglePlayer of the s8t290 co-op archive): ObjectSpawns 'doorspawner' x2 at 940.597/31.16/1138.41 and 1063.95/30.53/
   1134.74, rotation -180, team 1 -> template omaha_bdoor (FH Objects/Buildings/Common/Omaha_Bdoor: PlayerControlObject, hitpoints 50, material
   30, vehicle type VTDefGun, NO entry point, child Omaha_Bdoor_M1 at -8.047/1.21/3.287; Omaha_Bdoor.sm collision box x -0.15..0, y -1.1..1.1,
   z -1.37..0) -> slabs at x 948.6-948.8 z 1135.1-1136.5 (west) and x 1072.0-1072.2 z 1131.5-1132.8 (east), y root+0.1..root+2.3; the doorways
   face east along the beach, the bunker points 12 m west of them. A dead door becomes Omaha_BdoorWreck (child Omaha_Bdoor_2Wreck, yawed -95).
 - replay_20261128-125328 (player Stan_Lewis): Bangalores at t 180.7 / 214.9 (west) and 282.3 / 283.9 (east), thrown from 0.7-1.4 m east of the
   slab, aimed 15-24 deg down; Omaha_BdoorWreck appeared 5.1 s after the SECOND throw each time (BangaloreProjectile timeToLive 5) = two per door;
   he died 2 s after the west door blew (1.4 m from it) and lived through the east one from 9 m. No Allied bot came within 6 m of either door
   while it stood, none got onto the bluff all round.
 - the Bangalore: FH HandFireArms, kit slot 4 of 5US_EngineerM1CarabineBangaloreCS (vehicles_FH.json items 'bangalore': velocity 6, ttl 5,
   radius 15, mag 3, fire_delay 0.5, ai_max None - grenade.py never takes it for a grenade).
 - the doors are not in the brain's vehicle list: the DLL finds vehicles through their entry points (bf42ai.c vehList), a door has none.
 - game rays ('ray <id> ...' = bf42ai.c bestRay, mask 0x2000000 + terrain) report the hit object and its vtable; the object's template name =
   [obj+0x4C] -> template, name std::string at +0xC (inline when capacity < 16), length at +0x1C (bf42ai.c tplName).
   [U] whether that mask hits a door PCO's collision mesh - DOORPROBE lines tell; 'blind' handling below.

DESIGN [D]:
 - doors: every spawner in the level's co-op (else Conquest) ObjectSpawns whose object template name has 'door' in it (a breakable object -
   doormgspawner holds a gun and does not count); the slab = the template's collision footprint (hazards._fence_footprints, children offset and
   yawed), its thin axis = the slab normal; centre height root + DOOR_MID_H; OUTSIDE = the side away from the nearest point of the door's team
   within OUT_CP_M; cached in Maps/<key>/doors.json.
 - state: a ray across the slab centre from PROBE_OUT_M outside every PROBE_S; an object hit at the slab whose template name holds the door's
   template name (not 'wreck') = standing; a clear ray twice in a row = open. Rays that have not seen the door standing by BLIND_S after start
   and BLIND_N probes -> 'blind': the door counts as standing until one of our breaches has set off THROWS charges at it.
 - breach: one bot per standing enemy door that guards a point (within DOOR_CP_M) its team does not hold: a living bot on foot carrying a
   Bangalore-like item (slot >= 4, splash radius >= 8 m, fuse <= 10 s, launch speed <= 10 m/s, no AI range) with charges left, within SEEK_M,
   not in a fight -> BREACH plan: walk to the throw spot THROW_M outside the slab centre; wait (CLEAR_WAIT_S at most) until fewer than
   CLEAR_N friends stand within CLEAR_M of the door; select the item, aim AIM_DOWN_DEG down at the slab, Fire; THROWS charges; walk RETREAT_M
   out before the fuse ends; look again after the fuse - still standing -> again while charges last (MAX_ROUNDS).
 - the door's 1 m cells are blocked on the walking map while it stands and opened again when it falls; nav.learn never learns them (nor a
   landing-craft hull: the raised ramp of a beached Lcvp). kitsel asks doors_to_breach() for an engineer share while a door needs breaching.
v59z199 (USER test 2, see the constants): throws confirmed by the launch, the run back along the approach trail, every charge tracked to its
blast whoever threw it and whether he lived, a body in the doorway = open, wire gates (the left-flank coil) breached the same way."""
import math, os, json, re, struct, time
from .core import CTL_MS, person_row   # s8t347 person_row
from .move import WP_MS, WP_R

DOOR_WORDS = ("door",)
DOORS_VER = 3   # v59z221: 2 = a leaning door's pitch / roll (tools/objrot.py); s8t459: 3 = + door-shaped breakables found by shape (BREAKFIND)
# s8t459 BREAKFIND (USER 2026-12-17: 'the map generator should find every destroyable object'): a door was found only when its template NAME
# holds 'door'. RULE [D]: build_doors(shape=True) (the map build's tools/bldseal.py; the brain's own start-up build stays name-only) also takes
# a spawned object whose template in the mod's vehicle table (vehicles_<mod>.json) has hit points, no entry point, no weapon, no drive and no
# 'wreck' / 'wire' in its name (wire coils are the wire gates' work), whose body reaches from BREAK_FOOT_M or less above its root to BREAK_TOP_M
# or more, and whose collision footprint fits a doorway (short side <= BREAK_THIN_M, long side BREAK_W_M; FACT [V]: the Betio bunker door's
# footprint is 2.00 x 1.50 m, Omaha_Bdoor's 2.0 x 0.15); bldseal keeps one only when its slab cuts building-map links (it stands in a passage -
# a window pane or a barrel never does) and writes the list to Maps/<key>/doors.json (by 'shape' marks those).
# Name-found doors come first (their numbers stay as before). Switch breakfind 0 = by name only.
try:
    from . import switches as _sw59b
    BREAKFIND_ON = _sw59b.flag("breakfind", True)
except Exception: BREAKFIND_ON = True
BREAK_THIN_M, BREAK_W_M, BREAK_FOOT_M, BREAK_TOP_M = 1.6, (0.7, 5.0), 0.6, 1.6   # [D]
DOOR_MID_H = 1.2                      # [D] door centre above the spawner point (Omaha_Bdoor: child y 1.21, box y +-1.1)
OUT_CP_M = 60.0                       # [D] the door's own point this close decides which side is outside
PROBE_S, PROBE_OUT_M, PROBE_LEN_M, PROBE_TOL_M = 3.0, 2.5, 5.0, 0.9   # [D] probe period / ray start outside the slab / length / slab hit band
PROBE_WAIT_S = 2.0                    # [D] a probe (ray + 3 peeks) older than this is dropped
CHECK_MAX_S = 6.0                     # [D] after the fuse: probe this long for the door to read open before another round
BLIND_S, BLIND_N = 25.0, 5            # [D]
OPEN_N = 2                            # [D] clear probes in a row before a seen door counts as open
DOOR_CP_M = 40.0                      # [D] a door guards a point this close (Omaha: bunker points 12-13 m)
SEEK_M = 320.0                        # [D] breachers come from this far (the beach is 100-250 m from the doors)
THROW_M, ARRIVE_M = 1.3, 0.9          # [D] the player stood 0.7-1.4 m outside the slab
CLEAR_M, CLEAR_N, CLEAR_WAIT_S = 7.0, 2, 8.0
AIM_DOWN_DEG, AIM_TOL_DEG, AIM_MIN_S, AIM_MAX_S = 20.0, 12.0, 0.6, 3.5
SEL_MAX_S = 4.0                       # [D] the item must be in hand this soon
FIRE_HOLD_S = 0.15                    # [D] Fire held per press (pulses: FIRE_HOLD_S on, PRESS_GAP_S off, until the launch shows)
THROWS = 2                            # [V replay: two charges per door]
WIRE_THROWS = 1                       # [V replay 141812: one charge took the flank coil (t 156.1 -> FH_Barbwire_m1Wreck at t 161.2)]
MAX_ROUNDS = 2                        # [D] breach rounds per plan
WALK_MAX_S, PLAN_MAX_S = 150.0, 220.0
# v59z199 THROWS CONFIRMED BY THE LAUNCH, THEN RUN (USER test 2: 'the bots should throw two in rapid succession when at the bunker doors and get out
# of the explosion radius as they kill themselves in the process every time'). FACTS [V s8t291 test logs + replays]: 5 of 5 breachers logged
# 'throws Bangalore #2' 1-2 s after #1 but each replay holds ONE BangaloreProjectile per breacher (the second press came before the weapon was
# ready again; the player's own pair at the east door left 1.6 s apart); all 5 died where they stood (VANISH 2.5 m from the slab) 4-6 s after the
# first charge left: the 'away' walk went through path_to, which answered 'wait'. RULES [D]: a press counts only when a slow round of that bot
# shows up (rounds.py round_hooks -> on_round, speed CHARGE_V) within LAUNCH_WAIT_S; no launch -> press again every PRESS_GAP_S (PRESS_MAX);
# the next charge is pressed NEXT_PRESS_S after a launch; SECOND_MAX_S after the first launch the bot runs whatever it holds. The run follows
# the bot's own approach trail backwards (crumbs every CRUMB_M on the walk: walked = walkable) through the DLL waypoint follower until
# ESCAPE_M from the target (radius 15 m; the player lived at 9 m), straight away on a clear walking-map line when the trail is short.
CHARGE_V = (3.5, 7.5)                 # [D] launch speed of a Bangalore (velocity 6; mines / packs 2.9-3.1 [V THROWLAUNCH], bot grenades 8-29 [V])
CHARGE_NEAR_M = 5.0                   # [D] a charge launched this close to a door centre / wire coil footprint is a charge at it
CHARGE_ROLL_M = 1.5                   # [D] the charge lies this far along the throw (6 m/s, 20 deg down from 1.5 m)
CHARGE_FUSE_S = 5.0                   # [V] BangaloreProjectile timeToLive 5 (an item's own ttl when the thrower's kit is known)
CHARGE_DANGER_M, CHARGE_SAFE_M = 13.0, 16.0   # [D] grenade dodge (dodge.add_charge): bots this close run until this far (radius 15)
BOOM_PAD_S = 0.2
BOOM_DOOR_M = 3.5                     # [D] a charge going off this close to a door centre counts at it (blind doors: THROWS of them = open)
LAUNCH_EARLY_S = 0.3                  # [D] a launch counts for the presses of this throw from this long before the first press (rounds poll 0.25 s [V dodge.py]; r['t'] is the launch time)
NEXT_PRESS_S, PRESS_GAP_S, PRESS_MAX = 1.2, 0.15, 12   # [D] pulses from 1.2 s after a launch (weapon ready again ~1.5 s [V the player's 1.6 s pair]); 12 pulses = 3.6 s
SECOND_MAX_S = 2.6                    # [D] the run starts this long after the first launch at the latest (fuse 5 s, ~13 m to run)
ESCAPE_M, ESC_MAX_S = 16.0, 7.0
CRUMB_M, CRUMB_N = 1.0, 160
# s8t332 (agent B; USER FH Foy 2026-12-02, r332foy res_satchel) ONE CHARGE CLASSIFIER, ONE COUNT (switch timedcharge, shared with engineer.py).
# FACTS [V vehicles_FH.json, brainlib/itemuse.py]: the old item rule below (slot >= 4, radius >= 8, 0 < fuse <= 10, 0 < velocity <= 10, no AI maxRange,
# not heat-dependent) takes FH Bangalore (fuse 5) and Satchel / SatchelGer / SatchelBrit (9 s) / Type99MagneticATGrenade (8 s) and leaves out the
# SatchelShort family (AI maxRange 10, fuse 4 s); itemuse classes all of them 'timed_charge'. NOW [D]: an item classed timed_charge (slot >= 4) whose
# fuse is BREACH_MIN_FUSE_S or more (the short satchels stay out: 4 s is too short to run 16 m from a door) - the same items on the FH data
# (t332/test_charges332.py compares every kit); charges left = magSize (as before) - the launches booked in itemuse.charge_used (breach AND the
# engineer's timed charges at guns / vehicles). Switch off: the old rule and the old per-bot count.
BREACH_MIN_FUSE_S = 5.0   # [D] = CHARGE_FUSE_S (Bangalore 5 s [V])
try:
    from . import switches as _sw32b
    TIMED_ON = _sw32b.flag("timedcharge", True)
except Exception: TIMED_ON = True
# s8t459 REMOTEBREACH + OWNDOOR (USER 2026-12-17 after the fifth Tarawa test: 'that downstairs door should be marked as a destroyable object ...
# bots should destroy said objects when beneficial to whatever they're trying to accomplish'). FACTS [V]: the command bunker's doors (Betio_Bdoor /
# Bdoor2: PlayerControlObject, hp 50, material 30) are in doors.json as team 1 (Japanese) doors - found, but (1) only the OTHER team was ever sent
# at a door, and (2) the Japanese engineer kit (5Jap_EngineerArisakaExpack) carries ExpPack: slot 4, fuse 720 s (it waits for the Detonator),
# splash material 208 = 26 x damage to material 30 (satchel 36, Bangalore 13, vehicles_FH.json damage table) - itemuse classes it remote_charge
# and charge_item took timed charges only. RULES [D]:
#  - REMOTEBREACH: a remote_charge (slot >= 4) is a breaching charge when the kit also holds the Detonator. The breacher throws as before, runs
#    until he stands the pack's radius + DET_SAFE_EXTRA_M (at least ESCAPE_M) from the door, takes the Detonator (AltFire with the pack in hand,
#    as engineer.py's VEXP), waits DET_DRAW_S (a press in the tick it came up is lost [V v52s]), waits up to 2 x CLEAR_WAIT_S while friends stand
#    within the radius, presses Fire; still standing after the check -> presses again (DET_PRESS_MAX) before another round. A pack leaves the hand
#    at 2.9-3.1 m/s [V THROWLAUNCH], under CHARGE_V: a launch that slow counts only for a breacher with a remote charge. Switch remotebreach 0.
#  - OWNDOOR: a team's own standing door (or nobody's) is wanted by that team too once nav3d.wished says OWNDOOR_N of its men (in OWNDOOR_WIN_S)
#    planned a way OWNDOOR_GAIN_M+ shorter through it, or one man had no other way (rule at nav3d.OWNDOOR_ON). It is blown from its outside spot,
#    by a man not inside a building (the throw spot is reached on the walking map). Not a staging target (stage_spots). Switch owndoor 0.
try: REMOTE_ON = _sw32b.flag("remotebreach", True); OWNDOOR_ON = _sw32b.flag("owndoor", True)
except Exception: REMOTE_ON = OWNDOOR_ON = True
REMOTE_V_MIN, DET_DRAW_S, DET_ALT_S, DET_SEL_MAX_S, DET_PRESS_MAX, DET_SAFE_EXTRA_M = 2.0, 0.8, 1.2, 8.0, 3, 4.0   # [D] (engineer.py DRAW_S / DET_PRESS_MAX)
OWNDOOR_N = 2   # [D] = nav3d.OWNDOOR_N
from . import itemuse


def escape_route(crumbs, bx, bz, cx, cz, esc_m=ESCAPE_M):
    """the approach trail (crumbs, oldest first) backwards (it was walked, so it is walkable) from the crumb nearest (bx, bz) to the first one esc_m
    from (cx, cz). s8t332: module function (Breach._escape_route and engineer.py's timed-charge run)"""
    cr = crumbs or []
    if not cr: return []
    j = min(range(len(cr)), key=lambda q: (cr[q][0] - bx) ** 2 + (cr[q][1] - bz) ** 2)
    route = []
    for q in range(j, -1, -1):
        route.append(cr[q])
        if math.hypot(cr[q][0] - cx, cr[q][1] - cz) >= esc_m: break
    if route and math.hypot(route[0][0] - bx, route[0][1] - bz) < 0.6: route = route[1:] or route
    return route
STALL_S, STALL_M = 0.8, 0.4
# v59z199 WALKED THROUGH = OPEN (rays never hit these doors: both went BLIND in both test rounds; the east door fell to ONE charge at t 164.5 in
# replay 141812 and the brain kept sending breachers to it): a soldier's body centre within WALK_IN_M of a standing door's slab plane, or one
# that was CROSS_M+ on one side and then on the other within CROSS_S, inside the doorway's width -> the door is open.
WALK_IN_M, CROSS_M, CROSS_S = 0.2, 0.35, 2.0
# v59z199 WIRE GATES (USER test 2: 'The engineer bots can also blow up the barbed wire on the left bluff flank with the Bangalores - I did it this
# round ... The bots then should be able to run through the hole it creates'). FACTS [V replay 141812 + offline on the walking map]: the player
# threw one Bangalore from (866.3,32.4,1156.2) at t 156.1, FH_Barbwire_m1 734 at (866.6,1158.8) became FH_Barbwire_m1Wreck at t 161.2 and he
# ran through at t 166-169; coils 751 / 765 at 19.6 / 14.9 m stood; the east-door charge (from (1073.5,1132.6)) also took the coil at
# (1071.1,1122.7), ~10 m from where it lay. With every coil and both doors shut on the walking map, coil 734 is the ONLY coil touching two big
# pieces (86538 cells: beach + west bunker front, 242690: bluff, commandpost, german_base). RULES [D]: such coils are GATES (_find_gates, at
# start): blocked on the walking map while they stand; a team with a point on one side and a point it can take on the other sends one
# engineer (WIRE_THROWS charges) from the spot GATE_SPOT_M off the coil axis on its own side; a charge going off within WIRE_KILL_M of ANY
# coil's footprint removes it (hazards stop steering round it; a gate's cells open). Spawned wire is never learned as a wall (learn_skip).
GATE_BIG = 1500                       # [D] cells of a walking-map piece that counts (Omaha: 86538 / 242690; the rest <= 1100)
GATE_SPOT_M = 2.2                     # [D] throw spot this far beyond the coil's half width
WIRE_KILL_M = 6.0                     # v59z200 (was 9.5): footprint distance - [V replays] 0.2 / 1.2 m taken (flank, twice), 8.3 m taken once (another blast
#   may have helped), 8.9 m stood (bot8's west-door pair -> coil 107, wrecked 192 s later), 11.9 / 12.9 m stood; a coil wrongly taken as gone sends
#   bots into live wire, one wrongly kept only keeps a way shut -> the safe side
# v59z200 WRECKS (FACT [V replay 155540]: bot10 died at (869.5,34.9,1158.8) of wire hits only, 310 s after coil 86 had become FH_Barbwire_m1Wreck; the
# wreck's own Obstacle child FH_Barbwire_m1_2Wreck keeps wire at local z -5.5..0.5 and 2.0..5.5 [V offline footprint of fh_barbwire_m1wreck] - a
# 1.5 m gap, not a hole the coil's size): a blown coil opens only the cells of its wreck's gap; the wreck strips stay wire (hazards + walking map)
WIRE_WRECK_FP = {"fh_barbedwire_m1": [(-1.0, 1.0, -5.5, 0.5), (-1.0, 1.0, 2.0, 5.5)]}
def wreck_strips(w):
    """v59z221: the wreck's wire strips of coil w (hazards wire tuple) as they lie: WIRE_WRECK_FP with the coil's pitch / roll (Omaha's gate coil 86 is
    rolled 36.5 deg)"""
    st = [tuple(r) for r in (WIRE_WRECK_FP.get(w[5]) or [])]
    if not st or len(w) < 8 or not isinstance(w[7], (tuple, list)): return st
    from .hazards import _objrot, WIRE_TOP_M
    O = _objrot(); rot = (0.0, float(w[7][0]), float(w[7][1]))
    return [O.tilt_rect(r, rot, 0.0, WIRE_TOP_M) for r in st] if O.tilted(rot) else st
WRECK_GAP_GROW_M = 0.35               # [D] a 1 m cell opens when its centre lies in the gap +- this (a 1.5 m gap at any yaw = a lane of whole cells)
WIRE_SKIP_M = 1.0                     # [D] nav.learn skip: within this of a coil footprint
ENGAGE_M = 25.0                       # [D] an enemy seen this close ends the walk (fight first)
COOL_S = 25.0                         # [D] a bot whose breach of a door failed is not sent there again this soon
ASSIGN_S = 2.0
FREE_STATES = (None, "OBJ", "OBJHOLD", "HOLD", "MOVE", "NOCOVER", "WINHOLD")
LCVP_SKIP_PAD = 1.5                   # [D] nav.learn skip: landing-craft hull box + this
DOOR_SKIP_M = 2.5                     # [D] nav.learn skip: this close to a door slab
DOOR_LINK_M = 5.0                     # [D] v59z199: a through-building link with an end this close to a door centre goes through the door; v59z209 2.5 -> 5.0:
# FACT [V offline, session scratchpad probe_gate_east.py]: east_bunker's point reaches its door only through links 17 / 18 / 19 (an end 4.1 m from the
# door centre), learned bad in 2 rounds while the door stood - with door 0 open and them bad the field reached 126 cells, with them good the whole map
# v59z209 GATE LANE (USER 2026-11-29: '...go through the bunkers/left flank route'). FACT [V offline probe_gate_east.py + learned_blocks.json]: after coil
# 86's wreck gap opened, the cells just inland of it stayed blocked - learned walls from stuck events against the standing coil ((865,1162) 8,
# (869,1161) 5, (866,1161) 4, (865,1161) 3, (867,1162) 3; 2.1-3.8 m off the footprint, past WIRE_SKIP_M): the two sides stayed unconnected.
# v59z211 (USER 2026-11-29 test 21:25: 'Bots seem to get stuck/stall on the left flank around the rock that is infront of the destroyable barbed wire').
# FACTS [V replay_20261129-212530, session scratchpad rep_gate.py / rep_gappath.py / rep_wreck2.py]: v59z209 opened (865,1161) / (866,1161) /
# (865,1162) - a rock lip (JUMPSTUCK 'knee ray hit 1.10 m'), the real stall: cell (864,1160) 339 s, 267 s of it without moving 1.5 m in 10 s, 'blocked
# at (865.1,1161.4)', 'OBJNONE ... at (865.1,35.1,1161.1)', CIRCLE within 3.6 m; the 19 men who got through all went from the gap EAST along z 1161
# (867-869) and on NE via (870,1162) - the player's walk evidence (human_walk.json) traces the same cells: (867,1160) [the coil's baked wire margin],
# (868,1160-1161), (869,1161) [learned 5], (870,1161-1162); the wreck strips do hurt (12 no-attacker health losses inside them). NOW: a blown gate coil
# opens the evidence-blocked cells (open as built, no static object, no live wire, not in a wreck strip) within GATE_LANE_M off the footprint and the
# coil's length + 1 m that soldiers have WALKED (walk evidence); the rock's learned walls stay; stuck events near a gate are learned as before [D]
# v59z212 (USER 2026-11-29: 'the sim/map generator should know what the routes will be before they see recorded evidence of the objects being blown
# up'): the map build's gate lanes (tools/gatelanes.py -> Maps/<level>/gate_lanes.json: the level's collision meshes, tilted rocks included, sampled at
# 0.25 m around every coil as if it were gone) add their OPEN cells to the walked ones and CLOSE their ROCK cells (unless walked) in the same region.
# FACT [V session scratchpad gl_eval.py, coil 86 with no evidence used]: 30 of the 31 walked lane cells open by geometry (the 31st, (868,1161),
# partial and open already); of the 5 learned stuck cells nobody walked none open, rock (866,1161) / (867,1162) / (866,1162) / (868,1162) / (867,1163)
GATE_LANE_M = 4.5
# v59z218 WIRE RUN (USER 2026-11-30 Omaha test 23:02: 'Left flank had a huge bottleneck around this rock and bots were not able to pass. Please fix this.
# If need be, bots can simply run through the wire at this point and take a little damage so this does not happen'). FACTS [V replay_20261130-230234,
# session scratchpad gate_heat.py / wreck_cost.py + bf42brain.log]: 148 lives got through the 1.5 m gap in 17 min, the gap's beach side held ~6000
# Allied soldier-seconds ((863-866,1153-1157)); 77 HAZARD lines: 'obstacle fh_barbedwire_m1_wreck on its way -> detour +-100..120 deg' turned bots in
# circles (CIRCLE +1986 deg in 12 s), 'standing on barbed wire ... -> out to (865.3,1161.5)' pushed men from the gap's edge north into the rock's
# pocket (865,1160-1161: 970 s, one man at a time, OBJNONE / OBJHOLD there). Through a strip a man lost 5 health (median, mean 8.6) against 5 in the gap
# (mean 4.8), at 1.47 m/s against 1.38: the wire hurts about 4.6 health/s and slows nobody. NOW the wreck strips of a blown GATE coil are no hazard:
# the bots are not steered round them, goals are not moved off them, nobody is pushed out; their walking-map cells open (geometry open or walked,
# open as built, never a rock cell) at WIRE_CELL_PEN extra cost a cell - the gap first, the wire when it is full; a man who stands still inside the
# coil is sent on out (bf42brain GATE_RUN). Wrecks of other coils keep the old rules
WIRE_CELL_PEN = 60                    # [D] 6 m of walking per strip cell (nav.extra_pen): the gap is the way of first choice, the wire when it is busy (bf42brain _gate_lane)
GATE_CLEAR_M = 14.0                   # [D] a blown gate is a choke: no fire-team positions within this of it (tactics.py FM)
# v59z209 (USER 2026-11-29: 'Once the allied bots capture the beach on this map, their goal should be to all go through the bunkers/left flank route and
# get above the beach asap. No allied bots should stay loitering on the beach'): attackers with no way to their point while an enemy door / gate stands
# wait outside it for the blast (stage_spots; bf42brain STG_*) - outside the charge dodge radius (CHARGE_DANGER_M 13 m), spread along the wall [D]
STAGE_OUT_M, STAGE_ALONG_M, STAGE_LOAD_M = 14.0, 6.0, 15.0
# v59z220 THE OBJECTS THEMSELVES ARE ASKED (USER 2026-12-01 Omaha test 02:30: 'Allied bots don't seem to recognize when you blow up objects (i.e. bangalore
# on the bunker doors)'). FACTS [V bf42brain.log 02:29-02:44 + replay_20261201-022948]: the player's pair at the west door left at t 556.5 / 558.2; the
# door became Omaha_BdoorWreck at t 561.6 = 02:39:10; the brain saw ONE charge (the first, thrown 0.5 m from the slab, was under CHARGE_V after the
# bounce), both doors had been BLIND since 02:30:19 (the probe ray never hit them: 18 x 'FH_Bunker_9' at 2.39 m, 42 x nothing) -> OPEN only at 02:39:50
# when bot62 stood in the doorway, fields rebuilt at 02:40:08; bot61 still threw two charges into the open doorway (02:39:54). 27 FH_Barbwire_m1Wreck
# appeared in that round, one was noticed. The probe's ray mask (0x2000000) leaves player-control objects out (REFERENCE: mask 0x40 hits them).
# RULES [D]:
#  - DLL v105o 'objs <id> x y z r mask word': the game's own scene sphere query, every object whose template name holds the word -> a door whose object
#    was seen at its spawner point (template name, not 'wreck', within OBJS_POS_M) and is gone OBJS_GONE_N replies running, or whose wreck stands there,
#    is OPEN; one that stands again is STANDING. Doors every OBJS_DOOR_S (OBJS_FAST_S for OBJS_FAST_FOR_S after a charge at it); the wire coils in
#    clusters, one cluster every OBJS_WIRE_S: a coil seen and then gone / with a wreck on it = blown (as if a charge had taken it). Once a door's object
#    has been seen the rays, charge counts and walkers no longer decide about it
#  - without that reply (older DLL) the probe tries other ray masks (PROBE_MASKS) until one sees the door; a 'clear' of those counts only while a
#    control ray of the old kind hits something (rays are blind at times: 02:30:28-02:31:28 nothing at all was hit)
#  - a breacher whose target opens before his charge is out stops; after a charge is out he runs
OBJS_POS_M, OBJS_R_M, OBJS_GONE_N = 2.5, 4.0, 2
OBJS_DOOR_S, OBJS_FAST_S, OBJS_FAST_FOR_S, OBJS_WIRE_S = 1.0, 0.3, 8.0, 0.6
OBJS_WIRE_POS_M, OBJS_CLUSTER_M, OBJS_WIRE_R_M = 1.5, 48.0, 45.0
PROBE_MASKS = (0x2000000, 0x40, 0x400)
PROBE_CTL_M = 40.0                    # [D] the control ray's length


def _spawn_texts(files):
    """{entry name lowercase: text} of ObjectSpawns / ObjectSpawnTemplates / ControlPoints(+Templates) of every game mode, later archives win"""
    import rfa, lzo
    out = {}
    for f in files:
        try: data = open(f, "rb").read()
        except OSError: continue
        for e in rfa.entries(data):
            n = e[0].replace("\\", "/").lower()
            if not n.endswith((".con",)) or not any(w in n for w in ("objectspawn", "controlpoint")): continue
            raw = lzo.read(data, e) if e[1] != e[2] else data[e[3]:e[3] + e[2]]
            out["/".join(n.split("/")[-2:])] = raw.decode("latin1", "replace")
    return out


def _fl(v):
    m = re.match(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", v); return float(m.group(0)) if m else 0.0


def _objects(txt):
    """[(name, (x, y, z), (yaw, pitch, roll), team, osid)] of 'Object.create' blocks"""
    out, cur = [], None
    for raw in txt.replace("\r", "").split("\n"):
        p = raw.strip().split()
        if len(p) < 2: continue
        c = p[0].lower()
        if c == "object.create": cur = [p[1].lower(), None, (0.0, 0.0, 0.0), None, None]; out.append(cur)
        elif cur is None: continue
        elif c == "object.absoluteposition": cur[1] = tuple(_fl(v) for v in p[1].split("/")[:3])
        elif c == "object.rotation": cur[2] = tuple(([_fl(v) for v in p[1].split("/")[:3]] + [0.0, 0.0, 0.0])[:3])   # v59z221: yaw, pitch, roll
        elif c == "object.setteam": cur[3] = int(_fl(p[1]))
        elif c == "object.setosid": cur[4] = int(_fl(p[1]))
    return [tuple(o) for o in out if o[1] is not None and len(o[1]) == 3]


def _breakables(here, log=print):
    """s8t459 BREAKFIND: lowercase templates of the mod's vehicle table that can be door-shaped breakables (see BREAKFIND_ON) -> {template: hp}"""
    try:
        from . import level as _lv
        mod = (_lv.CURRENT or {}).get("mod")
        v = json.load(open(os.path.join(here, f"vehicles_{mod}.json")))["vehicles"] if mod else {}
    except Exception as e_: log(f"BREAKFIND no vehicle table ({e_!r}) - by name only"); return {}
    out = {}
    for k, e in v.items():
        if not isinstance(e, dict) or (e.get("entries") or 0) > 0 or not (e.get("hp") or 0) > 0 or e.get("drive") or "wreck" in k.lower() or "wire" in k.lower(): continue
        if any(s_.get("weapons") for s_ in e.get("seats") or []): continue
        by = e.get("body_y") or e.get("hull_y")
        if not by or by[0] > BREAK_FOOT_M or by[1] < BREAK_TOP_M: continue
        out[k.lower()] = e.get("hp")
    return out

def build_doors(here, level, log=print, shape=False):
    """-> list of door dicts from the level archives (see DESIGN); shape=True: + door-shaped breakables (BREAKFIND)"""
    from .supplyauto import level_texts
    from .hazards import _fence_footprints
    static, cons_, files = level_texts(here, level)
    if not files: log(f"DOORS {level}: the level's archives were not found - door data not built"); return None   # v59z221: 'not read' is not 'no doors' (a test without the level context cached an empty list for FH Omaha)
    tx = _spawn_texts(files)
    mode = "singleplayer" if any(k.startswith("singleplayer/") for k in tx) else "conquest"
    ost = tx.get(f"{mode}/objectspawntemplates.con") or ""; osp = tx.get(f"{mode}/objectspawns.con") or ""
    spw, cur = {}, None   # spawner template -> {team: object template}
    for raw in ost.replace("\r", "").split("\n"):
        p = raw.strip().split()
        if len(p) >= 3 and p[0].lower() == "objecttemplate.create": cur = spw.setdefault(p[2].lower(), {}) if p[1].lower() == "objectspawner" else None
        elif cur is not None and len(p) >= 3 and p[0].lower() == "objecttemplate.setobjecttemplate": cur[int(_fl(p[1]))] = p[2].lower()
    cpt, cur = {}, None   # control point template -> team
    for raw in (tx.get(f"{mode}/controlpointtemplates.con") or "").replace("\r", "").split("\n"):
        p = raw.strip().split()
        if len(p) >= 3 and p[0].lower() == "objecttemplate.create": cur = p[2].lower(); cpt[cur] = 0
        elif cur and len(p) >= 2 and p[0].lower() == "objecttemplate.team": cpt[cur] = int(_fl(p[1]))
    cps = [(n, pos, cpt.get(n, 0)) for n, pos, _, _, _ in _objects(tx.get(f"{mode}/controlpoints.con") or "")]
    cand = []; brk = _breakables(here, log) if (shape and BREAKFIND_ON) else {}; cand2 = []
    for name, pos, rot, team, osid in _objects(osp):
        t_ = spw.get(name) or {}
        dt_ = [(tm, tp) for tm, tp in t_.items() if any(w in tp for w in DOOR_WORDS)]
        if dt_: cand.append((name, pos, rot, team, osid, dt_))
        elif brk:
            st_ = [(tm, tp) for tm, tp in t_.items() if tp in brk]
            if st_: cand2.append((name, pos, rot, team, osid, st_))
    cand += cand2   # s8t459 BREAKFIND: after the named doors
    if not cand: return []
    names = {tp for c in cand for _, tp in c[5]}
    fps = _fence_footprints(names, here, cons_, log)
    doors = []
    from .hazards import _objrot
    O = _objrot()
    for name, pos, rot, team, osid, dt_ in cand:
        yaw = rot[0]; tl_ = O.tilted(rot)
        tpl = dt_[0][1]; dteam = dt_[0][0] if len(dt_) == 1 else (team or 0)
        rects = [r for r in (fps.get(tpl) or []) if (r[1] - r[0]) * (r[3] - r[2]) >= 0.3 or max(r[1] - r[0], r[3] - r[2]) >= 0.9]
        if not rects: log(f"DOORS {level}: no collision footprint for {tpl} (spawner {name} at {pos}) - skipped"); continue
        x0, x1 = min(r[0] for r in rects), max(r[1] for r in rects); z0, z1 = min(r[2] for r in rects), max(r[3] for r in rects)
        by_ = "shape" if not any(w in tpl for w in DOOR_WORDS) else None
        if by_:   # s8t459 BREAKFIND: a slab or nothing
            th_, wd_ = min(x1 - x0, z1 - z0), max(x1 - x0, z1 - z0)
            if not (th_ <= BREAK_THIN_M and BREAK_W_M[0] <= wd_ <= BREAK_W_M[1]):
                log(f"BREAKFIND {tpl} (spawner {name}) footprint {x1 - x0:.2f} x {z1 - z0:.2f} m is not a door slab - left out"); continue
        dy_ = 0.0
        if tl_:   # v59z221: a leaning door - the slab as it stands (its middle DOOR_MID_H up the leaning axis, its shadow in the yaw frame)
            m_ = O.app(O.mat(0.0, rot[1], rot[2]), ((x0 + x1) / 2.0, DOOR_MID_H, (z0 + z1) / 2.0)); dy_ = m_[1] - DOOR_MID_H; x0, x1, z0, z1 = O.tilt_rect((x0, x1, z0, z1), rot, 0.0, 2.0 * DOOR_MID_H)
        lcx, lcz = (x0 + x1) / 2.0, (z0 + z1) / 2.0
        ln, lw, hw = ((1.0, 0.0), (0.0, 1.0), (z1 - z0) / 2.0) if (x1 - x0) <= (z1 - z0) else ((0.0, 1.0), (1.0, 0.0), (x1 - x0) / 2.0)
        c_, s_ = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))   # world = pos + (c*lx + s*lz, -s*lx + c*lz) (supplyauto SUPPLY_ROT, hazards)
        W = lambda lx, lz: (c_ * lx + s_ * lz, -s_ * lx + c_ * lz)
        ox, oz = W(lcx, lcz); cx, cz = pos[0] + ox, pos[2] + oz; nx, nz = W(*ln); wx, wz = W(*lw)
        own = [(math.hypot(p[0] - cx, p[2] - cz), n, p) for n, p, tm in cps if tm == dteam and math.hypot(p[0] - cx, p[2] - cz) < OUT_CP_M]
        if own:
            _, cpn, cpp = min(own)
            if (cpp[0] - cx) * nx + (cpp[2] - cz) * nz > 0: nx, nz = -nx, -nz   # the point is behind the door: outside = away from it
        else: cpn = None
        doors.append(dict(spawner=name, tpl=tpl, team=dteam, root=list(pos), c=[round(cx, 2), round(pos[1] + DOOR_MID_H + dy_, 2), round(cz, 2)],
                          n=[round(nx, 4), round(nz, 4)], w=[round(wx, 4), round(wz, 4)], hw=round(hw, 2), cp=cpn, mode=mode))
        if by_: doors[-1]["by"] = by_
    return doors


def load_doors(here, level, log=print):
    fp = os.path.join(here, "Maps", level, "doors.json")
    try:
        d = json.load(open(fp))
        if d.get("_ver") == DOORS_VER: return d.get("doors") or []
    except (OSError, ValueError): pass
    try: doors = build_doors(here, level, log)
    except Exception as e: log(f"DOORS {level}: door data failed {e!r}"); return []
    if doors is None: return []   # nothing cached: tried again at the next start
    try:
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        json.dump({"_ver": DOORS_VER, "_source": "brainlib/breach.py (v59z198) from the level archives", "doors": doors}, open(fp, "w"), indent=1)
    except OSError: pass
    log(f"DOORS {level}: {len(doors)} breakable doors from the level archives -> {fp}"
        + "".join(f" | {d['tpl']} team {d['team']} at ({d['c'][0]:.1f},{d['c'][1]:.1f},{d['c'][2]:.1f}) outside ({d['n'][0]:+.2f},{d['n'][1]:+.2f}) width {2 * d['hw']:.1f} m guards {d['cp']}" for d in doors))
    return doors


class Breach:
    def __init__(self, ctx, nav, items, veh, hits, health, mover, fm, crew, perc, here, level, rounds=None, dodge=None):
        self.ctx, self.nav, self.items, self.veh, self.hits, self.health, self.mover, self.fm, self.crew, self.perc = ctx, nav, items, veh, hits, health, mover, fm, crew, perc
        self.dodge = dodge; self.haz = getattr(ctx, "hazards", None)
        self.doors = load_doors(here, level, ctx.log)
        self.st = {k: dict(state="up", seen=False, blind=False, clear_n=0, probes=0, t_probe=-1e9, pend=None, booms=0, why="assumed standing (round start)")
                   for k in range(len(self.doors))}
        self.job = {}; self.cool = {}; self.used = {}; self.t0 = time.time(); self.seq = 0; self.t_assign = 0.0
        self.cells = {}; self.saved = {}
        self.charges = []; self.launched = {}; self.side = {}; self.wire_dead = set(); self.nlog = 0
        for k, d in enumerate(self.doors):
            self.cells[("d", k)] = self._slab_cells(d)
            self._block(("d", k), True)
        # v59z199: through-building links with an end at a door (FACT [V offline, nav rebuilt with the rotation fix]: east_bunker's point field reaches
        # the beach only through links ending at (1072,1132) = the door slab): never learned bad across rounds (navauto.save_bld keep_links), and
        # back in use the moment the door opens (nav.restore_links)
        self.door_links = {}
        if nav is not None:
            for k, d in enumerate(self.doors):
                self.door_links[k] = [li for li, l in enumerate(getattr(nav, "links", []) or [])
                                      if any(math.hypot(nav.x0 + l[q] % nav.w + 0.5 - d["c"][0], nav.z0 + l[q] // nav.w + 0.5 - d["c"][2]) <= DOOR_LINK_M for q in (0, 1))]
            nav.keep_links = set(li for v in self.door_links.values() for li in v)
            if nav.keep_links: ctx.log(f"DOORS through-building links at the doors (kept out of the learned bad links): " + ", ".join(f"door {k}: {v}" for k, v in self.door_links.items()))
        # v59z200: the walking map as first built (no wire, no learned cells) and the static-object cells - what a blown coil's gap may open to
        # (v59z212: read before the gate search - the geometry's rock cells below need it)
        self.base = None; self.obst_k = set()
        if nav is not None:
            try:
                from . import navrules as _nr
                self.base = _nr.base_grid(nav.path, [nav.x0, nav.z0, nav.w, nav.h], nav.grid)
                ev_ = _nr.evidence(os.path.dirname(nav.path))
                for key_ in (ev_.get("obst") or {}):
                    xx_, zz_ = (int(v_) for v_ in key_.split(",")); k_ = nav._k(xx_ + 0.5, zz_ + 0.5)
                    if k_ is not None: self.obst_k.add(k_)
                # s8t342 review (GEO OPEN, navrules geo_open): ground the map build opened by the geometry counts as open as built - a coil blown inside it
                # opens its gap there too (the wire rule keeps the coil's cells shut until then)
                go_ = [key_ for key_, v_ in (ev_.get("geo_open") or {}).items() if v_ != "off"]
                if go_:
                    b_ = bytearray(self.base); n_ = 0
                    for key_ in go_:
                        try: xx_, zz_ = (int(v_) for v_ in key_.split(","))
                        except ValueError: continue
                        k_ = nav._k(xx_ + 0.5, zz_ + 0.5)
                        if k_ is not None and b_[k_]: b_[k_] = 0; n_ += 1
                    self.base = bytes(b_)
                    if n_: ctx.log(f"BREACH {n_} cells opened by the geometry at map build count as open as built (a blown coil's gap may open there)")
            except Exception as e: ctx.log(f"BREACH walking map as built not read ({e!r}) - a blown coil opens no cells")
        self.lane_file = self._read_lanes(here, level); self.rock_k = set()
        self._rocks_at_start()   # v59z212: rock faces / object bodies round every coil by geometry are walls from the start (the gate search sees them)
        self.gates = []
        try: self.gates = self._find_gates(here, level)
        except Exception as e: ctx.log(f"GATES {level}: gate wire search failed {e!r}")
        for gi, g in enumerate(self.gates):
            self.cells[("w", gi)] = set(g["cells"]); self._block(("w", gi), True)
        if nav is not None and hasattr(nav, "shut_cells"):   # v59z209: nav.clean_start rebuilds every point field these touch (nav.py REGRID_BUDGET_S)
            for key_, cs_ in self.cells.items(): nav.shut_cells |= set(cs_)
            nav.shut_cells |= self.rock_k
        self.lanes = self._load_lanes(level)   # v59z212: the gate coils' lanes from geometry (tools/gatelanes.py)
        ctx.on("peek Dr", self._peek); ctx.on("objs D", self._objs)   # s8t371: "objs D" (its ids Do / Dw) - the first matching handler takes a reply, objmode.py asks "objs Ob"
        self.o_t = {}; self.o_rr = 0; self.o_tw = 0.0; self.o_tp = 0.0; self.o_n = 0; self.w_seen = {}; self.w_gone = {}; self.w_cl = self._wire_clusters()   # v59z220
        if nav is not None: nav.learn_skip = self.learn_skip
        if rounds is not None: rounds.__dict__.setdefault("round_hooks", []).append(self.on_round)   # v59z199: every launched round (charges)
        ctx.breach = self

    # ------------------------------------------------------------------ geometry
    def _pt(self, d, out_m, along=0.0):
        return (d["c"][0] + d["n"][0] * out_m + d["w"][0] * along, d["c"][2] + d["n"][1] * out_m + d["w"][1] * along)
    def _slab_cells(self, d):
        nv = self.nav; ks = set()
        if nv is None: return ks
        a = -d["hw"] - 0.3
        while a <= d["hw"] + 0.31:
            for o in (-0.4, 0.0, 0.4):
                x, z = self._pt(d, o, a); k = nv._k(x, z)
                if k is not None: ks.add(k)
            a += 0.5
        return ks
    def _block(self, key, on):
        nv = self.nav
        if nv is None or not self.cells.get(key): return
        if not isinstance(nv.grid, bytearray): nv.grid = bytearray(nv.grid)
        sv = self.saved.setdefault(key, {})
        for c in self.cells[key]:
            if on:
                if c not in sv: sv[c] = nv.grid[c]
                nv.grid[c] = 1
            elif c in sv: nv.grid[c] = sv.pop(c)
    @staticmethod
    def _local(w, x, z):
        """world (x, z) -> the wire tuple's local (lx, lz) (inverse of world = (c*lx + s*lz, -s*lx + c*lz), hazards._in_rect)"""
        dx, dz = x - w[0], z - w[1]; return w[2] * dx - w[3] * dz, w[3] * dx + w[2] * dz
    def _rect_dist(self, w, x, z):
        lx, lz = self._local(w, x, z); fp = w[4]
        return math.hypot(max(fp[0] - lx, 0.0, lx - fp[1]), max(fp[2] - lz, 0.0, lz - fp[3]))
    def gates_open(self):
        """v59z218: [(gate index, gate, wire tuple)] of the blown gates"""
        return [(gi, g, self.haz.wires[g['wi']]) for gi, g in enumerate(self.gates) if not g['up']]
    def in_gate(self, x, z, pad=0.3):
        """v59z218: (gate index, lx, lz) when (x, z) lies inside a blown gate's coil footprint grown by pad, else None"""
        for gi, g, w in self.gates_open():
            if abs(w[0] - x) > 9.0 or abs(w[1] - z) > 9.0: continue
            lx, lz = self._local(w, x, z); fp = w[4]
            if fp[0] - pad <= lx <= fp[1] + pad and fp[2] - pad <= lz <= fp[3] + pad: return gi, lx, lz
        return None
    def gate_lanes_of(self, gi):
        """v59z218: lanes across blown gate gi: [dict(k, x, z, lz, wire, a, b)] - the cell on the coil's line (nearest the line of each 1 m step along it),
        a / b = the way from it out to the coil's local -x / +x side: a list of points, lane cell first, the last one 1.8 m or more beyond the line
        (breadth-first over open cells, no corner cutting, 14 steps): the way beyond the gap bends round the rock, a straight line runs into it.
        A lane needs both sides. Cached (the gate is down for good)"""
        c_ = self.__dict__.setdefault('_glanes', {})
        if gi in c_: return c_[gi]
        g = self.gates[gi]; w = self.haz.wires[g['wi']]; nv = self.nav; best = {}
        if nv is None: return []
        W_, H_, G_ = nv.w, nv.h, nv.grid
        fl_ = (getattr(self, 'lane_ways', None) or {}).get(g['wi'])   # v59z218: the map build's lanes, every cell checked open on the live map
        if fl_:
            got = []
            for l_ in fl_["lanes"]:
                cells_ = [tuple(v) for v in l_["a"][::-1] + l_["b"][1:]]   # the lane cell is a[0] and b[0]
                ks_ = [nv._k(x + 0.5, z + 0.5) for x, z in cells_]
                if any(k is None or G_[k] for k in ks_): continue
                got.append(dict(k=nv._k(l_["c"][0] + 0.5, l_["c"][1] + 0.5), x=l_["c"][0] + 0.5, z=l_["c"][1] + 0.5, lz=l_["lz"], wire=bool(l_["wire"]),
                                a=[(x + 0.5, z + 0.5) for x, z in l_["a"]], b=[(x + 0.5, z + 0.5) for x, z in l_["b"]]))
            if got: self.ctx.log(f"GATELANES gate {gi}: {len(got)} of {len(fl_['lanes'])} lanes from the map build (width {fl_.get('width')}, gap only {fl_.get('width_gap')})"); c_[gi] = got; return got
        for k in set(self._coil_cells(w)) | {k_ for k_ in nv.extra_pen}:
            if G_[k]: continue
            x, z = nv.x0 + k % W_ + 0.5, nv.z0 + k // W_ + 0.5; lx, lz = self._local(w, x, z)
            if abs(lx) > 1.1 or not w[4][2] - 0.5 <= lz <= w[4][3] + 0.5: continue
            q = int(math.floor(lz)); e = best.get(q)
            if e is None or abs(lx) < abs(e[1]): best[q] = (k, lx, lz, x, z)
        def way(k0, sg):
            prev = {k0: None}; q_ = [k0]
            for _ in range(14):
                nx_ = []
                for k in q_:
                    cx, cz = k % W_, k // W_
                    for ox in (-1, 0, 1):
                        for oz in (-1, 0, 1):
                            if not (ox or oz) or not (0 <= cx + ox < W_ and 0 <= cz + oz < H_): continue
                            m = (cz + oz) * W_ + cx + ox
                            if G_[m] or m in prev or (ox and oz and (G_[cz * W_ + cx + ox] or G_[(cz + oz) * W_ + cx])): continue
                            prev[m] = k; nx_.append(m)
                            px, pz = nv.x0 + m % W_ + 0.5, nv.z0 + m // W_ + 0.5; lx_, lz_ = self._local(w, px, pz)
                            if lx_ * sg >= 1.8 and abs(lz_) < 7.0:
                                out = []
                                while m is not None: out.append((nv.x0 + m % W_ + 0.5, nv.z0 + m // W_ + 0.5)); m = prev[m]
                                return out[::-1]   # lane cell first
                q_ = nx_
                if not q_: break
            return None
        out = []
        for q in sorted(best, reverse=True):
            k, lx, lz, x, z = best[q]; a_, b_ = way(k, -1), way(k, 1)
            if a_ and b_: out.append(dict(k=k, x=x, z=z, lz=lz, wire=k in nv.extra_pen, a=a_, b=b_))
        c_[gi] = out; return out
    def gate_width(self, gi):
        """v59z218: men that fit side by side through blown gate gi (the map build's max-flow over the lane cells; else its lane count)"""
        c = (getattr(self, 'lane_ways', None) or {}).get(self.gates[gi]['wi'])
        return int(c['width']) if c is not None and c.get('width') else max(1, min(4, len(self.gate_lanes_of(gi))))
    def gate_local(self, gi, x, z):
        return self._local(self.haz.wires[self.gates[gi]['wi']], x, z)
    def gate_near(self, x, z, r=None):
        """v59z218: index of a blown gate within r (default GATE_CLEAR_M) m of (x, z), else None"""
        r = GATE_CLEAR_M if r is None else r
        for gi, g, w in self.gates_open():
            if abs(w[0] - x) <= r and abs(w[1] - z) <= r and math.hypot(w[0] - x, w[1] - z) <= r: return gi
        return None
    def _coils_near(self, x, z, r):
        """indices of live barbed-wire coils (not fences) whose footprint is within r m of (x, z)"""
        hz = self.haz
        if hz is None: return []
        out = set(); k_ = int(math.ceil(r / 8.0)) + 1
        for ax in range(int(x // 8) - k_, int(x // 8) + k_ + 1):
            for az in range(int(z // 8) - k_, int(z // 8) + k_ + 1):
                for wi in hz.cell.get((ax, az), ()):
                    if wi in out or wi in self.wire_dead: continue
                    w = hz.wires[wi]
                    if "barb" in w[5] and "fence" not in w[5] and self._rect_dist(w, x, z) <= r: out.add(wi)
        return sorted(out)
    def _walk_cells(self):
        """v59z211: world 1 m cells (x, z) soldiers have walked (navrules walk evidence: Maps/<level>/human_walk.json), cached"""
        w_ = self.__dict__.get("_walkc")
        if w_ is None:
            w_ = set()
            try:
                from . import navrules as _nr
                for key_ in ((_nr.evidence(os.path.dirname(self.nav.path)).get("walk") or {}) if self.nav is not None else {}):
                    xx_, zz_ = (int(v_) for v_ in key_.split(",")); w_.add((xx_, zz_))
            except Exception as e: self.ctx.log(f"BREACH walk evidence not read ({e!r}) - a blown gate opens its gap only")
            self._walkc = w_
        return w_
    def _read_lanes(self, here, level):
        """v59z212: Maps/<level>/gate_lanes.json (tools/gatelanes.py, map build stage SLOW) -> {wire index: (open cells, rock cells)} for every
        barbed-wire coil of the hazards list (matched by template and position within 0.6 m); {} when the file is missing (a blown gate then opens
        its gap + walked cells, as v59z211)"""
        out = {}; self.lane_ways = {}; self.gl_ver = 0
        if self.haz is None: return out
        try: d = json.load(open(os.path.join(here, "Maps", level, "gate_lanes.json")))
        except (OSError, ValueError): self.ctx.log(f"GATELANES {level}: no gate_lanes.json - a blown gate opens its gap and walked cells only"); return out
        idx = {}; self.gl_ver = int(d.get("_ver") or 1)
        for c in d.get("coils", []): idx.setdefault((int(c["c"][0] // 4), int(c["c"][1] // 4)), []).append(c)
        for wi, w in enumerate(self.haz.wires):
            if "barb" not in w[5] or "fence" in w[5]: continue
            c = next((c for dx in (-1, 0, 1) for dz in (-1, 0, 1) for c in idx.get((int(w[0] // 4) + dx, int(w[1] // 4) + dz), ())
                      if c.get("tpl") == w[5] and math.hypot(c["c"][0] - w[0], c["c"][1] - w[1]) < 0.6), None)
            if c is not None:
                out[wi] = ({tuple(v) for v in c.get("open", [])}, {tuple(v) for v in c.get("rock", [])})
                if c.get("lanes"): self.lane_ways[wi] = c   # v59z218: lanes / width from the map build (gate_lanes.json ver 2)
        return out
    def _rocks_at_start(self):
        """v59z212: the rock cells of every coil's lane (a static object's body / face by geometry: tilted rocks the walking map as built lacks) are
        walls from the round start - open now, open as built, not walked by anyone (walk evidence wins), not under a coil (the coil's own cells
        are the wire's business)"""
        nv = self.nav
        if nv is None or not self.lane_file or self.base is None: return
        if not isinstance(nv.grid, bytearray): nv.grid = bytearray(nv.grid)
        walk_ = self._walk_cells()
        for wi, (op_, rk_) in self.lane_file.items():
            for c_ in rk_:
                k = nv._k(c_[0] + 0.5, c_[1] + 0.5)
                if k is None or nv.grid[k] or self.base[k] or c_ in walk_ or self._coils_near(c_[0] + 0.5, c_[1] + 0.5, 0.3): continue
                nv.grid[k] = 1; self.rock_k.add(k)
        if self.rock_k: self.ctx.inc("gate_rock_start", len(self.rock_k))
    def _load_lanes(self, level):
        """v59z212: the gate coils' entries of the lane file"""
        out = {g["wi"]: self.lane_file[g["wi"]] for g in self.gates if g["wi"] in self.lane_file}
        self.ctx.log(f"GATELANES {level}: geometry lanes for {len(self.lane_file)} coil(s), {len(self.rock_k)} rock cells walled from the start; {len(out)} of {len(self.gates)} gate coil(s) have a lane"
                     + "".join(f" | coil {wi}: {len(o)} open / {len(r)} rock cells" for wi, (o, r) in out.items()))
        return out
    def learn_skip(self, x, z):
        for d in self.doors:
            dx, dz = x - d["c"][0], z - d["c"][2]
            if abs(dx * d["n"][0] + dz * d["n"][1]) < DOOR_SKIP_M and abs(dx * d["w"][0] + dz * d["w"][1]) < d["hw"] + DOOR_SKIP_M: return True
        if self._coils_near(x, z, WIRE_SKIP_M): return True   # v59z199: a spawned wire coil can be blown away - never a learned wall
        vv = getattr(self.veh, "v", None) or {}
        for W in vv.values():
            if W.get("vtype") != "VTLcvp" or W.get("x") is None or abs(W["x"] - x) > 12 or abs(W["z"] - z) > 12: continue
            n = math.hypot(W.get("fx", 0.0), W.get("fz", 0.0)) or 1.0; fx, fz = W["fx"] / n, W["fz"] / n
            dx, dz = x - W["x"], z - W["z"]
            if abs(dx * fx + dz * fz) < 7.0 + LCVP_SKIP_PAD and abs(dx * fz - dz * fx) < 2.0 + LCVP_SKIP_PAD: return True
        return False

    # ------------------------------------------------------------------ wire gates
    def _coil_cells(self, w, pad=0.3):
        nv = self.nav; out = set(); fp = w[4]
        lx = fp[0] - pad
        while lx <= fp[1] + pad + 1e-6:
            lz = fp[2] - pad
            while lz <= fp[3] + pad + 1e-6:
                k = nv._k(w[0] + w[2] * lx + w[3] * lz, w[1] - w[3] * lx + w[2] * lz)
                if k is not None: out.add(k)
                lz += 0.25
            lx += 0.25
        return out
    def _find_gates(self, here, level):
        """v59z199: barbed-wire coils that are the only way between two big pieces of the walking map (every coil + every standing door shut,
        4-neighbour pieces of GATE_BIG cells or more): each gate gets per side a throw spot GATE_SPOT_M off the coil axis and the points on it"""
        nv, hz = self.nav, self.haz
        if nv is None or hz is None: return []
        coils = [wi for wi, w in enumerate(hz.wires) if "barb" in w[5] and "fence" not in w[5]]
        if not coils: return []
        import numpy as np
        from scipy import ndimage
        W_, H_ = nv.w, nv.h
        g = np.frombuffer(bytes(nv.grid), dtype=np.uint8).reshape(H_, W_).copy()
        cc = {wi: self._coil_cells(hz.wires[wi]) for wi in coils}
        for cs in cc.values():
            for k in cs: g[k // W_, k % W_] = 1
        lab, n = ndimage.label(g == 0)
        sizes = np.bincount(lab.ravel())
        cpd = (self.crew.cp_list() or {}) if self.crew is not None else {}
        cpc = {}
        for name, c in cpd.items():
            k = None
            for r in (0, 2, 4, 8, 12):
                k = nv.open_k(c[0], c[1], r) if r else nv._k(c[0], c[1])
                if k is not None and g[k // W_, k % W_] == 0: break
                k = None
            if k is not None: cpc[name] = int(lab[k // W_, k % W_])
        gates = []
        for wi, cs in cc.items():
            w = hz.wires[wi]; adj = {}
            for k in cs:
                cx, cz = k % W_, k // W_
                for ox, oz in ((1, 0), (-1, 0), (0, 1), (0, -1), (2, 0), (-2, 0), (0, 2), (0, -2)):
                    nx, nz = cx + ox, cz + oz
                    if not (0 <= nx < W_ and 0 <= nz < H_): continue
                    L = int(lab[nz, nx])
                    if L and sizes[L] >= GATE_BIG: adj.setdefault(L, []).append((nx, nz))
            if len(adj) < 2: continue
            nxw, nzw = w[2], -w[3]   # the coil's thin axis (local x) in world
            sides = []
            for L, pts in adj.items():
                sg = 1.0 if sum((nv.x0 + px + 0.5 - w[0]) * nxw + (nv.z0 + pz + 0.5 - w[1]) * nzw for px, pz in pts) >= 0 else -1.0
                out_m = max(abs(w[4][0]), abs(w[4][1])) + GATE_SPOT_M
                sx, sz = w[0] + nxw * sg * out_m, w[1] + nzw * sg * out_m; spot = None
                for r in (0, 1, 2, 3):
                    k = nv.open_k(sx, sz, r) if r else nv._k(sx, sz)
                    if k is not None and int(lab[k // W_, k % W_]) == L: spot = (nv.x0 + k % W_ + 0.5, nv.z0 + k // W_ + 0.5); break
                if spot is None:
                    px, pz = min(pts, key=lambda p: (nv.x0 + p[0] + 0.5 - sx) ** 2 + (nv.z0 + p[1] + 0.5 - sz) ** 2); spot = (nv.x0 + px + 0.5, nv.z0 + pz + 0.5)
                sides.append(dict(comp=L, size=int(sizes[L]), spot=(round(spot[0], 2), round(spot[1], 2)), cps=sorted(n_ for n_, c_ in cpc.items() if c_ == L)))
            gates.append(dict(wi=wi, c=(round(w[0], 2), round(w[1], 2)), sides=sides, cells=sorted(cs), up=True, booms=0, name=w[5]))
        self.ctx.log(f"GATES {level}: {len(gates)} wire coil(s) of {len(coils)} are the only way between pieces of the walking map (coils + standing doors shut, pieces of "
                     f"{GATE_BIG}+ cells: {sorted((int(s), i) for i, s in enumerate(sizes) if i and s >= GATE_BIG)[-6:]})"
                     + "".join(f" | coil {g['wi']} at ({g['c'][0]:.1f},{g['c'][1]:.1f}): " + " / ".join(f"side {s['comp']} ({s['size']} cells, points {s['cps']}) spot ({s['spot'][0]:.1f},{s['spot'][1]:.1f})" for s in g["sides"]) for g in gates))
        return gates
    def _gate_job(self, gi, t):
        """-> (own side, enemy side) when team t should blow gate gi (its side holds a point of t, the other a point t can take), else None"""
        g = self.gates[gi]
        if not g["up"]: return None
        own = self.crew.cps.owner if (self.crew is not None and getattr(self.crew, "cps", None) is not None) else {}
        cap = getattr(self.crew, "capturable", None); only_ = getattr(self.ctx, "cp_only", None) or {}
        mine = [s for s in g["sides"] if any(own.get(n) == t for n in s["cps"])]
        foe = [s for s in g["sides"] if any(own.get(n) != t and (cap is None or n in cap) and only_.get(n) in (None, 0, t) for n in s["cps"])]
        for a in mine:
            for b_ in foe:
                if a is not b_: return a, b_
        return None

    # ------------------------------------------------------------------ targets
    def _tgt(self, tk):
        """-> dict(kind, c (x, z), y, up, want, out (unit x, z away from the target, the breacher's side), name)"""
        if tk[0] == "d":
            d = self.doors[tk[1]]
            return dict(kind="door", c=(d["c"][0], d["c"][2]), y=d["c"][1], up=self.standing(tk[1]), want=THROWS, out=(d["n"][0], d["n"][1]), name=f"door {tk[1]} {d['tpl']}")
        g = self.gates[tk[1]]; w = self.haz.wires[g["wi"]]
        return dict(kind="wire", c=g["c"], y=w[6] + 0.5 if len(w) > 6 else None, up=g["up"], want=WIRE_THROWS, out=None, name=f"wire coil {g['wi']} {g['name']}")

    # ------------------------------------------------------------------ door state
    def standing(self, k): return self.st[k]["state"] == "up"
    def n3_door(self, k, up):
        """s8t459 DOORBLD (rules at nav3d.DOORBLD_ON): the door's slab on the building map, shut while it stands"""
        n3 = getattr(self, "nav3d", None)
        if n3 is None or getattr(n3, "pg", None) is None or not hasattr(n3, "door_block"): return 0
        d = self.doors[k]
        try:
            prs = n3.door_slab(d["c"], d["n"], d["w"], d.get("hw", 1.0), d["c"][1] - DOOR_MID_H) if up else ()
            r = n3.door_block(("d", k), prs, up, meta=(d["team"], d["c"][0], d["c"][2])); self.ctx.inc("door_bld_links", r)   # meta: OWNDOOR
            if up and self.ctx.rn("door_bld_log") < 12: self.ctx.inc("door_bld_log"); self.ctx.log(f"DOORBLD door {k} {d['tpl']} at ({d['c'][0]:.0f},{d['c'][2]:.0f}) standing: {r} building-map links in its slab shut")
            return r
        except Exception as e_:
            self.ctx.inc("door_bld_exc")
            if self.ctx.rn("door_bld_exc") <= 3: self.ctx.log(f"DOORBLD exception door {k} {e_!r}")
            return 0
    def n3_sync(self, nav3d):
        """s8t459 DOORBLD: the building map gets the doors' state now (bf42brain after both exist)"""
        self.nav3d = nav3d; n = 0
        for k in range(len(self.doors)): n += self.n3_door(k, self.standing(k))
        return n
    def _set(self, k, up, why, now):
        s = self.st[k]; new = "up" if up else "open"
        if new != s["state"]:
            d = self.doors[k]; s["state"] = new; s["why"] = why; self._block(("d", k), up); self.ctx.inc("door_" + new); self.n3_door(k, up)   # s8t459 DOORBLD
            nr_ = 0
            if not up and self.nav is not None and hasattr(self.nav, "restore_links"):
                try: nr_ = self.nav.restore_links(self.door_links.get(k) or ())
                except Exception: nr_ = 0
            ce_ = self._grid_note(self.cells.get(("d", k)) or (), f"door {k} {d['tpl']} {'standing' if up else 'open'}", ([d.get("cp")] if d.get("cp") else []) + self._far_points(d["c"][0], d["c"][2], 3 - d["team"] if d.get("team") in (1, 2) else None))
            self.ctx.log(f"DOORSTATE door {k} {d['tpl']} at ({d['c'][0]:.0f},{d['c'][2]:.0f}) -> {'STANDING' if up else 'OPEN'} ({why}) - walking-map cells {'closed' if up else 'opened'}"
                         + (f", {nr_} through-building links back in use" if nr_ else "") + f"; point fields rebuilt from the live grid{', %d coarse edges' % ce_ if ce_ else ''}")
    def _far_points(self, x, z, t):
        """v59z209: the points team t does not own, nearest (x, z) first - their fields are rebuilt first after a blast (the attackers' way on)"""
        if t is None: return []
        cpd = (self.crew.cp_list() or {}) if self.crew is not None else {}
        own = self.crew.cps.owner if (self.crew is not None and getattr(self.crew, "cps", None) is not None) else {}
        return [n for n, c in sorted(cpd.items(), key=lambda e: math.hypot(e[1][0] - x, e[1][1] - z)) if own.get(n) != t]
    def _grid_note(self, cells, why, first=()):
        """v59z209: walking-grid cells changed here -> nav.grid_changed (masks, wall penalties, coarse graph, every point field rebuilt, the names in
        first first) -> coarse edges added"""
        if self.nav is None or not hasattr(self.nav, "grid_changed") or not cells: return 0
        try: return self.nav.grid_changed(cells, why=why, log=self.ctx.log, first=first)
        except Exception as e:
            self.ctx.inc("grid_note_exc")
            if self.ctx.rn("grid_note_exc") <= 3: self.ctx.log(f"BREACH grid change not passed on ({why}): {e!r}")
            return 0
    def _wire_clusters(self):
        """v59z220: [(x, y, z, [wire index])] of the live barbed-wire coils, OBJS_CLUSTER_M squares (one objs query each)"""
        cl = {}
        for wi, w in enumerate(getattr(self.haz, "wires", None) or []):
            if "barb" not in w[5] or "fence" in w[5] or w[5].endswith("_wreck"): continue
            cl.setdefault((int(w[0] // OBJS_CLUSTER_M), int(w[1] // OBJS_CLUSTER_M)), []).append(wi)
        out = []
        for ids in cl.values():
            ws = [self.haz.wires[q] for q in ids]
            out.append((sum(w[0] for w in ws) / len(ws), sum(w[6] if len(w) > 6 else 0.0 for w in ws) / len(ws), sum(w[1] for w in ws) / len(ws), ids))
        return out
    def _objs_tick(self, now):
        """v59z220: the doors' / coils' objects are asked for (rules at OBJS_POS_M)"""
        for k, d in enumerate(self.doors):
            s = self.st[k]
            if now - self.o_t.get(k, 0.0) < (OBJS_FAST_S if now < s.get("fast", 0.0) else OBJS_DOOR_S): continue
            self.o_t[k] = now; r = d["root"]
            self.ctx.send(f"objs Do{k} {r[0]:.2f} {r[1]:.2f} {r[2]:.2f} {OBJS_R_M:.1f} 0 {d['tpl']}"); self.ctx.inc("objs_sent")
        if self.w_cl and now - self.o_tw >= OBJS_WIRE_S:
            self.o_tw = now; self.o_rr = (self.o_rr + 1) % len(self.w_cl); x, y, z, ids = self.w_cl[self.o_rr]
            if self.o_n: self.ctx.send(f"objs Dw{self.o_rr} {x:.1f} {y:.1f} {z:.1f} {OBJS_WIRE_R_M + OBJS_CLUSTER_M / 2:.1f} 0 barb")   # (only once the DLL has answered for a door; a map without doors asks below)
            elif not self.doors or now - self.o_tp > 15.0: self.o_tp = now; self.ctx.send(f"objs Dw{self.o_rr} {x:.1f} {y:.1f} {z:.1f} {OBJS_WIRE_R_M + OBJS_CLUSTER_M / 2:.1f} 0 barb")
    def _objs(self, data):
        """v59z220: 'objs <id> n=<objects in the sphere> us=<cost>' + rows 'B ptr name flags x y z'"""
        ls = data.split("\n"); p = ls[0].split()
        if len(p) < 3 or not p[2].startswith("n="): self.ctx.inc("objs_err"); return
        m = re.match(r"D([ow])(\d+)$", p[1])
        if not m: return
        try: n = int(p[2][2:])
        except ValueError: return
        if n < 0: self.ctx.inc("objs_err"); return
        rows = []
        for l in ls[1:]:
            q = l.split()
            if len(q) < 7 or q[0] != "B": continue
            try: rows.append((q[2].lower(), float(q[4]), float(q[5]), float(q[6])))
            except ValueError: pass
        now = time.time(); self.o_n += 1; self.ctx.inc("objs_reply")
        if self.o_n <= 6 or (rows and self.ctx.stats.get("objs_log", 0) < 12): self.ctx.inc("objs_log"); self.ctx.log(f"OBJS {p[1]}: {n} objects in the sphere, {' '.join(p[3:4])}, {len(rows)} named: " + ", ".join(f"{r[0]} ({r[1]:.1f},{r[2]:.1f},{r[3]:.1f})" for r in rows[:4]))
        ix = int(m.group(2))
        if m.group(1) == "o":
            if ix < len(self.doors): self._door_objs(ix, rows, now)
        elif ix < len(self.w_cl): self._wire_objs(ix, rows, n, now)
    def _door_objs(self, k, rows, now):
        d = self.doors[k]; s = self.st[k]; rx, _, rz = d["root"]
        near = [r for r in rows if d["tpl"] in r[0] and math.hypot(r[1] - rx, r[3] - rz) <= OBJS_POS_M]
        up = any("wreck" not in r[0] for r in near); wr = any("wreck" in r[0] for r in near)
        if up and not wr:
            if not s.get("o_seen"): s["o_seen"] = True; self.ctx.inc("objs_door_seen"); self.ctx.log(f"OBJS door {k} {d['tpl']} seen standing by its object - its state comes from the object from now on")
            s["o_gone"] = 0; s["o_up"] = s.get("o_up", 0) + 1
            if s["state"] != "up" and s["o_up"] >= OBJS_GONE_N: s.pop("open_by", None); self._set(k, True, "its object stands there again", now)
            return
        s["o_up"] = 0
        if not (s.get("o_seen") or wr): return   # never seen: the query may not find this object - the old ways decide
        s["o_gone"] = s.get("o_gone", 0) + 1
        if s["state"] == "up" and (wr or s["o_gone"] >= OBJS_GONE_N): s["o_seen"] = True; s["open_by"] = "objs"; self._set(k, False, "its wreck stands there" if wr else "its object is gone", now)
    def _wire_objs(self, ci, rows, n, now):
        for wi in self.w_cl[ci][3]:
            if wi in self.wire_dead: continue
            w = self.haz.wires[wi]; near = [r for r in rows if math.hypot(r[1] - w[0], r[3] - w[1]) <= OBJS_WIRE_POS_M]
            if any("wreck" in r[0] for r in near): self.w_gone.pop(wi, None); self.ctx.inc("objs_wire_gone"); self._wire_gone(wi, now, "its wreck stands there (objs)"); continue
            if near: self.w_seen[wi] = True; self.w_gone.pop(wi, None); continue
            if not self.w_seen.get(wi) or n <= 0 or not rows: continue   # never seen, or an empty reply (the wire of the whole cluster cannot vanish at once)
            self.w_gone[wi] = self.w_gone.get(wi, 0) + 1
            if self.w_gone[wi] >= OBJS_GONE_N: self.w_gone.pop(wi, None); self.ctx.inc("objs_wire_gone"); self._wire_gone(wi, now, "its object is gone (objs)")
    def _result(self, k, up, why, now):
        s = self.st[k]; s["probes"] += 1; s["pend"] = None
        if s.get("o_seen"): return   # v59z220: the object decides
        if not up and not s["seen"]: s["mode"] = (s.get("mode", 0) + 1) % len(PROBE_MASKS)   # v59z220: the next ray mask, until one sees the door
        n_ = self.ctx.stats.get("doorprobe_log", 0)
        if n_ < 60 and (up != (s["state"] == "up") or s["probes"] <= 2):
            self.ctx.inc("doorprobe_log"); self.ctx.log(f"DOORPROBE door {k} {'hit the door' if up else 'clear'}: {why} (state {s['state']}, seen {s['seen']}, blind {s['blind']})")
        if up:
            if s["state"] != "up" and s.get("open_by") in ("walk", "boom"): return   # v59z199: a body walked through / charges went off - rays that 'hit' are not the door
            s["seen"] = True; s["clear_n"] = 0; s["t_up"] = now; self._set(k, True, why, now); return
        s["clear_n"] += 1
        if s["blind"]: return
        if not s["seen"]:
            if now - self.t0 > BLIND_S and s["probes"] >= BLIND_N:
                s["blind"] = True; self.ctx.inc("door_blind")
                self.ctx.log(f"DOORPROBE door {k} BLIND: {s['probes']} probes in {now - self.t0:.0f} s never hit a standing door - it counts as standing until {THROWS} charges have gone off at it or a soldier walks through")
            return
        if s["clear_n"] >= OPEN_N: self._set(k, False, f"{s['clear_n']} clear probes: {why}", now)
    def _probe(self, k, now):
        d = self.doors[k]; self.seq += 1; rid = f"Dr{k}_{self.seq}"
        sx, sz = self._pt(d, PROBE_OUT_M); y = d["c"][1]; mo_ = self.st[k].get("mode", 0)
        self.ctx.send((f"ray {rid}" if not mo_ else f"raym {rid} {PROBE_MASKS[mo_]:x}") + f" {sx:.2f} {y:.2f} {sz:.2f} {-d['n'][0] * PROBE_LEN_M:.3f} 0 {-d['n'][1] * PROBE_LEN_M:.3f}")
        if mo_: self.ctx.send(f"ray {rid}c {sx:.2f} {y:.2f} {sz:.2f} {-d['n'][0] * PROBE_CTL_M:.3f} 0 {-d['n'][1] * PROBE_CTL_M:.3f}")   # v59z220: the control ray (rays are blind at times)
        self.st[k]["pend"] = dict(rid=rid, t=now, seq=self.seq, mode=mo_); self.st[k]["t_probe"] = now; self.ctx.inc("doorprobe_sent")
    def _probes(self, now):
        rays = getattr(self.ctx, "rays", {}) or {}; ro = self.ctx.__dict__.get("ray_obj") or {}
        for k, s in self.st.items():
            pe = s["pend"]
            if pe is None:
                if s.get("o_seen"): continue   # v59z220: the object decides
                if now - s["t_probe"] >= (0.6 if now < s.get("fast", 0.0) else PROBE_S): self._probe(k, now)
                continue
            if now - pe["t"] > PROBE_WAIT_S: s["pend"] = None; self.ctx.inc("doorprobe_lost"); continue
            if "ray" in pe: continue   # peeks under way
            r = rays.pop(pe["rid"], None)
            if r is None: continue
            obj = ro.pop(pe["rid"], None); pe["ray"] = r
            kind, dist = r[0], r[1]
            if pe.get("mode"):   # v59z220: another mask - something in front of the slab, or a clear ray while the control ray is blind, says nothing
                rc_ = rays.pop(pe["rid"] + "c", None); ro.pop(pe["rid"] + "c", None)
                hit_ = kind == 1 and abs(dist - PROBE_OUT_M) < PROBE_TOL_M
                if not hit_ and (s["seen"] and (rc_ is None or rc_[0] != 1) or (kind == 1 and dist < PROBE_OUT_M)): s["pend"] = None; self.ctx.inc("doorprobe_blindray"); continue
            if kind == 1 and abs(dist - PROBE_OUT_M) < PROBE_TOL_M:
                try: o = int(obj, 16) if obj else 0
                except ValueError: o = 0
                if o: self.ctx.send(f"peek Dr{k}a{pe['seq']} {o + 0x4C:#x} 4"); continue
                self._result(k, True, f"object at {dist:.2f} m (vt {r[2]}, no object pointer)", now)
            else: self._result(k, False, f"ray kind {kind} at {dist:.2f} m (slab at {PROBE_OUT_M:.1f} m)", now)
    def _peek(self, data):
        p = data.split()
        if len(p) < 4: return
        m = re.match(r"Dr(\d+)([abc])(\d+)$", p[1])
        if not m: return
        k, stage, seq = int(m.group(1)), m.group(2), int(m.group(3))
        s = self.st.get(k); now = time.time()
        if s is None or not s["pend"] or s["pend"].get("seq") != seq: return
        r = s["pend"].get("ray") or (1, PROBE_OUT_M, "?")
        if p[3] == "ERR": self._result(k, True, f"object at {r[1]:.2f} m (vt {r[2]}, template unreadable)", now); return
        raw = bytes.fromhex(p[3])
        if stage == "a":
            tpl = struct.unpack_from("<I", raw, 0)[0] if len(raw) >= 4 else 0
            if not tpl: self._result(k, True, f"object at {r[1]:.2f} m (no template)", now); return
            self.ctx.send(f"peek Dr{k}b{seq} {tpl + 0xC:#x} 18"); return   # DLL peek length is HEX: 0x18 = name buffer + length + capacity
        if stage == "b":
            if len(raw) < 24: self._result(k, True, f"object at {r[1]:.2f} m (short template read)", now); return
            n, cap = struct.unpack_from("<II", raw, 16)
            if n == 0 or n > 64: self._result(k, True, f"object at {r[1]:.2f} m (template name length {n})", now); return
            if cap < 16: self._name(k, raw[:n].decode("latin1", "replace"), r, now); return
            ptr = struct.unpack_from("<I", raw, 0)[0]; self.ctx.send(f"peek Dr{k}c{seq} {ptr:#x} {n:x}"); return
        self._name(k, raw.decode("latin1", "replace"), r, now)
    def _name(self, k, name, r, now):
        d = self.doors[k]; nl = name.lower()
        up = d["tpl"] in nl and "wreck" not in nl
        if d["tpl"] in nl and "wreck" in nl and self.standing(k): self.st[k]["open_by"] = "objs"; self.st[k]["seen"] = True; self._set(k, False, f"the ray hit its wreck '{name}'", now); self.st[k]["pend"] = None; return   # v59z220
        self._result(k, up, f"{'the door' if up else 'another object'} '{name}' at {r[1]:.2f} m", now)
    def _walkers(self, now):
        """v59z199: a soldier (bot or the human) inside a standing door's slab, or one that crossed it, proves it open"""
        if not any(self.standing(k) for k in range(len(self.doors))): return
        pts = [(i, b["x"], b["z"], b.get("y")) for i, b in self.ctx.bots.items()
               if b.get("x") is not None and b.get("kind") == 2 and b.get("veh") in (None, "0x00000000", "0") and b.get("seated") != 1]
        hp = getattr(self.ctx, "human_pos", None)
        if hp: pts.append(("you", hp[0], hp[2], hp[1]))
        for k, d in enumerate(self.doors):
            if not self.standing(k) or (self.st[k].get("o_seen") and self.o_n and now - self.o_t.get(k, 0.0) < 3.0): continue   # v59z220: the object decides
            for who, x, z, y in pts:
                dx, dz = x - d["c"][0], z - d["c"][2]
                if abs(dx) > 4.0 or abs(dz) > 4.0 or (y is not None and abs(y - d["c"][1]) > 2.5): continue
                a = dx * d["n"][0] + dz * d["n"][1]; wv = dx * d["w"][0] + dz * d["w"][1]
                if abs(wv) > d["hw"] - 0.1: self.side.pop((k, who), None); continue
                if abs(a) <= WALK_IN_M:
                    self.st[k]["open_by"] = "walk"; self._set(k, False, f"{'player' if who == 'you' else 'bot%s' % who} stood in the doorway ({a:+.2f} m off the slab)", now); break
                sg = 1 if a > CROSS_M else (-1 if a < -CROSS_M else 0)
                if not sg: continue
                pv = self.side.get((k, who))
                if pv and pv[0] != sg and now - pv[1] < CROSS_S:
                    self.st[k]["open_by"] = "walk"; self._set(k, False, f"{'player' if who == 'you' else 'bot%s' % who} walked through the doorway", now); break
                self.side[(k, who)] = (sg, now)

    # ------------------------------------------------------------------ charges (every Bangalore-like launch, bots' and humans')
    def _fuse(self, i):
        ci = self.charge_item(i) if i is not None else None
        it = (self.veh.item(ci[1]) if (ci and self.veh is not None) else None) or {}
        return float(it.get("ttl") or CHARGE_FUSE_S)
    def on_round(self, r, proj):
        v = r["vel"]; spd = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        if not CHARGE_V[0] <= spd <= CHARGE_V[1]:
            pl_ = self.ctx.plan.get(r.get("bot")) if (REMOTE_ON and r.get("bot") is not None) else None   # s8t459 REMOTEBREACH: a pack leaves at ~3 m/s
            if not (pl_ and pl_.get("state") == "BREACH" and pl_.get("remote") and REMOTE_V_MIN <= spd < CHARGE_V[0]): return
        x, y, z = r["pos"]; tk = None; best = CHARGE_NEAR_M
        for k, d in enumerate(self.doors):
            dd = math.hypot(x - d["c"][0], z - d["c"][2])
            if dd < best: best, tk = dd, ("d", k)
        wn = self._coils_near(x, z, CHARGE_NEAR_M)
        if tk is None and not wn: return
        i = r.get("bot"); hv = math.hypot(v[0], v[2]) or 1.0; ux, uz = v[0] / hv, v[2] / hv
        land = (x + ux * CHARGE_ROLL_M, z + uz * CHARGE_ROLL_M); fuse = self._fuse(i)
        ch = dict(t=r["t"], tb=r["t"] + fuse, land=land, pos=(x, y, z), own=r.get("own"), team=r.get("team"), bot=i, proj=proj, tk=tk, wires=wn, spd=spd)
        self.charges.append(ch); r["charge"] = True; self.ctx.inc("charge_seen")
        if tk is not None: self.st[tk[1]]["fast"] = max(self.st[tk[1]].get("fast", 0.0), ch["tb"] + OBJS_FAST_FOR_S)   # v59z220: look at it often
        if i is not None: self.launched[i] = (r["t"], proj)
        if self.dodge is not None:
            try: self.dodge.add_charge(land, r["t"], ch["tb"], proj, r.get("own"), r.get("team"), ux, uz, CHARGE_DANGER_M, CHARGE_SAFE_M)
            except Exception as e: self.ctx.inc("charge_dodge_exc")
        if self.nlog < 200:
            self.nlog += 1
            self.ctx.log(f"CHARGE {'bot%s' % i if i is not None else 'player %s' % r.get('own')} t{r.get('team')} launched a charge at {spd:.1f} m/s from ({x:.1f},{y:.1f},{z:.1f}) -> lands ~({land[0]:.1f},{land[1]:.1f}), "
                         f"goes off in {fuse:.1f} s | {('door %d' % tk[1]) if tk else 'no door'} near, wire coils within {CHARGE_NEAR_M:.0f} m {wn}")
    def _boom(self, ch, now):
        lx, lz = ch["land"]; what = []
        for k, d in enumerate(self.doors):
            if math.hypot(lx - d["c"][0], lz - d["c"][2]) > BOOM_DOOR_M: continue
            s = self.st[k]; s["booms"] += 1; what.append(f"door {k} (charges at it {s['booms']})")
            if self.standing(k) and not s["seen"] and not s.get("o_seen") and s["booms"] >= THROWS:
                s["open_by"] = "boom"; self._set(k, False, f"door never seen by rays{' (blind)' if s['blind'] else ''}: {s['booms']} charges went off at it", now)
        for wi in self._coils_near(lx, lz, WIRE_KILL_M):
            if self.haz.wires[wi][5].endswith("_wreck"): continue   # v59z200: a wreck's wire is not taken as gone [U whether a blast clears it]
            self._wire_gone(wi, now, f"charge went off {self._rect_dist(self.haz.wires[wi], lx, lz):.1f} m from it"); what.append(f"wire coil {wi}")
        self.ctx.inc("charge_boom")
        if self.nlog < 200:
            self.nlog += 1; self.ctx.log(f"CHARGEBOOM charge of {'bot%s' % ch['bot'] if ch['bot'] is not None else 'player %s' % ch['own']} went off at ~({lx:.1f},{lz:.1f}): {', '.join(what) or 'nothing tracked within reach'}")
    def _wire_gone(self, wi, now, why):
        if wi in self.wire_dead or self.haz is None: return
        self.wire_dead.add(wi)
        for s_ in self.haz.cell.values(): s_.discard(wi)   # hazards no longer steer round the coil ...
        w = self.haz.wires[wi]; gi = next((n for n, g in enumerate(self.gates) if g["wi"] == wi), None)
        strips = wreck_strips(w)   # v59z221: as the coil lies
        for r_ in (strips if gi is None else ()):   # ... but round its wreck's wire (v59z200; v59z218: not at a blown GATE - see WIRE RUN)
            nw = (w[0], w[1], w[2], w[3], tuple(r_), w[5] + "_wreck") + tuple(w[6:7]); self.haz.wires.append(nw); nwi = len(self.haz.wires) - 1
            rr_ = max(abs(q) for q in r_) + 0.5; k_ = int(math.ceil(rr_ / 8.0))
            for dx in range(-k_, k_ + 1):
                for dz in range(-k_, k_ + 1): self.haz.cell.setdefault((int(w[0] // 8) + dx, int(w[1] // 8) + dz), set()).add(nwi)
        opened = 0; ock_ = []
        if gi is not None: self.gates[gi]["up"] = False; self.saved.pop(("w", gi), None); self.ctx.inc("gate_open")
        if self.nav is not None and self.base is not None:   # the gap: coil cells whose centre lies in a gap between wreck strips, open as built, no static object
            if not isinstance(self.nav.grid, bytearray): self.nav.grid = bytearray(self.nav.grid)
            ss_ = sorted(strips, key=lambda r: r[2]); gaps = [(a[3], b[2]) for a, b in zip(ss_, ss_[1:]) if b[2] > a[3]] if ss_ else [(w[4][2], w[4][3])]
            nv = self.nav
            for k in self._coil_cells(w):
                lx_, lz_ = self._local(w, nv.x0 + k % nv.w + 0.5, nv.z0 + k // nv.w + 0.5)
                if not any(g0 - WRECK_GAP_GROW_M <= lz_ <= g1 + WRECK_GAP_GROW_M for g0, g1 in gaps):
                    if gi is None: continue
                    c_ = (int(math.floor(nv.x0 + k % nv.w)), int(math.floor(nv.z0 + k // nv.w)))   # v59z218: a strip cell - geometry open or walked, never a rock cell
                    go_, gr_ = self.lanes.get(wi, (set(), set())) if hasattr(self, 'lanes') else (set(), set())
                    if c_ in gr_ and c_ not in self._walk_cells() or (c_ not in go_ and c_ not in self._walk_cells()): continue
                    if not self.base[k] and k not in self.obst_k and nv.grid[k] and not self._coils_near(c_[0] + 0.5, c_[1] + 0.5, 0.3):
                        nv.grid[k] = 0; opened += 1; ock_.append(k); nv.extra_pen[k] = WIRE_CELL_PEN; self.ctx.inc('gate_strip_cells')
                    continue
                if not self.base[k] and k not in self.obst_k and nv.grid[k]: nv.grid[k] = 0; opened += 1; ock_.append(k)
            if gi is not None:   # v59z209 GATE LANE (v59z211: the WALKED cells only; v59z212: + the geometry lane - see GATE_LANE_M)
                fp = w[4]; r_ = int(math.ceil(max(abs(q) for q in fp) + GATE_LANE_M)) + 1; lane_ = 0; rock_ = 0
                walk_ = self._walk_cells(); geo_open, geo_rock = self.lanes.get(wi, (set(), set())); gap_k = set(ock_)   # the gap's cells stay open (the blast hole)
                for zz in range(int(w[1]) - r_, int(w[1]) + r_ + 1):
                    for xx in range(int(w[0]) - r_, int(w[0]) + r_ + 1):
                        k = nv._k(xx + 0.5, zz + 0.5)
                        if k is None or k in self.obst_k: continue
                        lx_, lz_ = self._local(w, xx + 0.5, zz + 0.5)
                        if not (fp[0] - GATE_LANE_M <= lx_ <= fp[1] + GATE_LANE_M) or not (fp[2] - 1.0 <= lz_ <= fp[3] + 1.0): continue
                        c_ = (xx, zz)
                        if not nv.grid[k]:
                            if c_ in geo_rock and c_ not in walk_ and k not in gap_k and not self.base[k]: nv.grid[k] = 1; rock_ += 1; ock_.append(k)   # a rock face / object body by geometry
                            # (FACT [V test_s306.py]: closing gap cell (866,1160), part rock, cut the diagonal from the gap (866,1159) to the corridor (867,1160))
                            continue
                        if self.base[k] or (c_ not in walk_ and c_ not in geo_open): continue
                        if self._coils_near(xx + 0.5, zz + 0.5, 0.3): continue   # under another live coil
                        nv.grid[k] = 0; opened += 1; lane_ += 1; ock_.append(k)   # (v59z218: a wreck strip's cells too)
                        if fp[0] <= lx_ <= fp[1] and not any(g0 - WRECK_GAP_GROW_M <= lz_ <= g1 + WRECK_GAP_GROW_M for g0, g1 in gaps): nv.extra_pen[k] = WIRE_CELL_PEN; self.ctx.inc('gate_strip_cells')
                if lane_: self.ctx.inc("gate_lane_cells", lane_)
                if rock_: self.ctx.inc("gate_rock_cells", rock_)
                if geo_open or geo_rock: self.ctx.log(f"GATELANE coil {wi}: geometry lane applied - {lane_} cells opened (open by geometry or walked), {rock_} rock cells closed")
        self.ctx.inc("wire_gone")
        fst_ = [n for s_ in sorted(self.gates[gi]["sides"] if gi is not None else [], key=lambda s_: -s_.get("size", 0)) for n in s_.get("cps", [])]   # the bigger piece's points first (Omaha: inland)
        ce_ = self._grid_note(ock_, f"wire coil {wi} gone", fst_) if ock_ else 0   # v59z209: the opened gap reaches the point fields
        self.ctx.log(f"WIREGONE coil {wi} {w[5]} at ({w[0]:.1f},{w[1]:.1f}): {why} - {opened} walking-map cells of its wreck's gap opened"
                     + (f", {len(strips)} wreck wire strips {'kept' if gi is None else 'passable (WIRE RUN)'}" if strips else "") + (" (GATE)" if gi is not None else "") + ("; point fields rebuilt from the live grid" if ock_ else "")
                     + (f", {ce_} coarse edges" if ce_ else ""))

    # ------------------------------------------------------------------ who breaches
    def charge_item(self, i):
        """-> (slot, name, charges per life) of a Bangalore-like item in bot i's kit, or None. s8t332 (switch timedcharge): the first kit item
        itemuse classes timed_charge from slot >= 4 with a fuse of BREACH_MIN_FUSE_S or more; no item data -> the old 'bangalore' name rule"""
        if not TIMED_ON or self.veh is None: return self._charge_item_old(i)
        iu = itemuse.get(self.veh, getattr(self, "weapons", None)); rem = None
        for ix, n in (self.items.by_index(i) or {}).items():
            if not n: continue
            it = self.veh.item(n)
            if it is None:
                if "bangalore" in n.lower(): return ix, n, 3
                continue
            inf = iu.item_info(n)
            if inf and inf["cls"] == "timed_charge" and (inf.get("slot") or 0) >= 4 and (inf.get("fuse") or 0.0) >= BREACH_MIN_FUSE_S:
                return ix, n, int(it.get("mag") or 3)
            if REMOTE_ON and rem is None and inf and inf["cls"] == "remote_charge" and (inf.get("slot") or 0) >= 4 and self._det_ix(i) is not None:
                rem = (ix, n, int(it.get("mag") or 3), "remote")   # s8t459 REMOTEBREACH: a timed charge first, else this
        return rem
    def _det_ix(self, i):
        """s8t459 REMOTEBREACH: the kit index of bot i's Detonator (the game looks the exact name up), or None"""
        return next((ix for ix, n in (self.items.by_index(i) or {}).items() if n == "Detonator"), None)
    def _radius(self, i):
        ci = self.charge_item(i) if i is not None else None
        it = (self.veh.item(ci[1]) if (ci and self.veh is not None) else None) or {}
        return float(it.get("radius") or 12.0)
    def _charge_item_old(self, i):
        """the v59z198 rule (switch timedcharge 0)"""
        for ix, n in (self.items.by_index(i) or {}).items():
            if not n: continue
            it = self.veh.item(n) if self.veh is not None else None
            if it is None:
                if "bangalore" in n.lower(): return ix, n, 3
                continue
            if ((it.get("item_index") or 0) >= 4 and (it.get("radius") or 0) >= 8.0 and 0 < (it.get("ttl") or 99) <= 10.0
                    and 0 < (it.get("velocity") or 99) <= 10.0 and not it.get("ai_max") and it.get("heat_dependent") is not True):
                return ix, n, int(it.get("mag") or 3)
        return None
    def left(self, i, b):
        ci = self.charge_item(i)
        if ci is None: return 0, None
        if TIMED_ON: return max(0, ci[2] - itemuse.charge_used(self.ctx, i, b.get("sol"), ci[1])), ci   # s8t332: the shared count (engineer timed charges too)
        return max(0, ci[2] - self.used.get((i, b.get("sol")), 0)), ci
    def team(self, i): return self.hits.team.get(i)
    def _foe_points_near(self, d, t):
        cpd = (self.crew.cp_list() or {}) if self.crew is not None else {}
        own = self.crew.cps.owner if (self.crew is not None and getattr(self.crew, "cps", None) is not None) else {}
        return [n for n, c in cpd.items() if own.get(n) != t and math.hypot(c[0] - d["c"][0], c[1] - d["c"][2]) < DOOR_CP_M]
    def _foe_points_any(self, t):
        """v59z209: team t still has a point to take (not its own, capturable when known)"""
        cpd = (self.crew.cp_list() or {}) if self.crew is not None else {}
        own = self.crew.cps.owner if (self.crew is not None and getattr(self.crew, "cps", None) is not None) else {}
        cap = getattr(self.crew, "capturable", None)
        return any(own.get(n) != t and (cap is None or n in cap) for n in cpd)
    def _wanted(self, t, own=True):
        """[(target key, throw spot (x, z), guards)] team t should breach now; own=False: not its own doors (s8t459 OWNDOOR)"""
        out = []; own_g = []; mine = []; n3 = getattr(self, "nav3d", None)
        for k, d in enumerate(self.doors):
            if not self.standing(k): continue
            if d["team"] in (0, t):
                if own and OWNDOOR_ON and n3 is not None and hasattr(n3, "wished"):   # s8t459 OWNDOOR (rules at REMOTE_ON)
                    n_, only = n3.wished(("d", k), t, time.time())
                    if only or n_ >= OWNDOOR_N: mine.append((("d", k), self._pt(d, THROW_M), [f"own door: {n_} men want it open" + (" (their only way)" if only else "")]))
                continue
            fp = self._foe_points_near(d, t)
            if fp: out.append((("d", k), self._pt(d, THROW_M), fp))
            else: own_g.append((("d", k), self._pt(d, THROW_M), []))
        out += mine
        # v59z209 (sim s8t303: the Allies held west_bunker - its point circle touches the beach side - so door 1 was never wanted and the way inland through
        # that bunker stayed shut; every staged man went to door 0): a standing enemy door that guards an OWN point is still wanted (after those that guard
        # enemy points) while this team has enemy points left to take - it is the way on
        if own_g and self._foe_points_any(t): out += own_g
        if not out:   # v59z200 (USER test 3: the Allies 'heavily favor the left flank up the embankment despite the bunkers being the much safer
            # route'): a wire gate only once no enemy door of this team's waits for a breach
            for gi in range(len(self.gates)):
                gj = self._gate_job(gi, t)
                if gj: out.append((("w", gi), gj[0]["spot"], gj[1]["cps"]))
        return out
    def stage_spots(self, t, x, z, i, load=None):
        """v59z209 (bf42brain STG_*): where team t's bot i at (x, z) waits for a door / wire gate it has no way past -> [(score, x, z, target key,
        name)] best first: STAGE_OUT_M out from the slab / coil on the breachers' side, STAGE_ALONG_M either way along it (fixed per bot), score =
        straight distance + STAGE_LOAD_M per team-mate already waiting there (load: target key -> count). Doors first; a gate only when no enemy
        door of this team's waits (_wanted, v59z200)"""
        out = []; off0 = ((i * 7919) % 13 - 6) / 6.0 * STAGE_ALONG_M; nv = self.nav
        for tk, spot, guards in self._wanted(t, own=False):
            p_ = None
            for off_ in (off0, off0 * 0.5, 0.0):   # the spread spot, else nearer the door's axis (a bunker wall / cliff along the slab)
                if tk[0] == "d":
                    sx, sz = self._pt(self.doors[tk[1]], STAGE_OUT_M, off_)
                else:
                    g = self.gates[tk[1]]; ux, uz = spot[0] - g["c"][0], spot[1] - g["c"][1]; n_ = math.hypot(ux, uz) or 1.0; ux, uz = ux / n_, uz / n_
                    sx, sz = g["c"][0] + ux * STAGE_OUT_M - uz * off_, g["c"][1] + uz * STAGE_OUT_M + ux * off_
                k_ = nv.open_k(sx, sz, 2) if nv is not None else None
                if k_ is not None: p_ = (nv.x0 + k_ % nv.w + 0.5, nv.z0 + k_ // nv.w + 0.5); break
            if p_ is None: continue
            sx, sz = p_
            dd = math.hypot(sx - x, sz - z)
            if dd > SEEK_M: continue
            out.append((dd + STAGE_LOAD_M * (load or {}).get(tk, 0), sx, sz, tk, self._tgt(tk)["name"]))
        return sorted(out, key=lambda q: q[0])
    def target_up(self, tk):
        """v59z209: the door / gate of target key tk still stands"""
        try: return self.standing(tk[1]) if tk[0] == "d" else bool(self.gates[tk[1]]["up"])
        except (IndexError, KeyError, TypeError): return False
    def doors_to_breach(self, t, refs=None, near_m=400.0):
        """kitsel: standing enemy doors / gate wire coils team t should blow (near refs when given) with no live breacher on them"""
        n = 0
        for tk, spot, _ in self._wanted(t):
            if refs and min(math.hypot(a - spot[0], b_ - spot[1]) for a, b_ in refs) > near_m: continue
            if tk in self.job: continue
            n += 1
        return n
    def _alive_foot(self, i, b):
        if b.get("kind") != 2 or b.get("x") is None or b.get("veh") not in (None, "0x00000000", "0") or b.get("seated") == 1: return False
        try:
            if self.health is not None and self.health.dead(i): return False
        except Exception: pass
        return not b.get("dying")
    def _assign(self, now):
        bots = self.ctx.bots
        for tk, j in list(self.job.items()):
            pl = self.ctx.plan.get(j)
            if not pl or pl.get("state") != "BREACH" or pl.get("tk") != tk: self.job.pop(tk, None)
        for t in (1, 2):
            for tk, spot, guards in self._wanted(t):
                if tk in self.job: continue
                mine_ = tk[0] == "d" and self.doors[tk[1]]["team"] in (0, t); n3_ = getattr(self, "nav3d", None); best = []
                for i, b in bots.items():
                    if person_row(i, b) or self.team(i) != t or not self._alive_foot(i, b) or now < self.cool.get((i, tk), 0): continue   # s8t347: never a human player's row
                    pl = self.ctx.plan.get(i)
                    if (pl.get("state") if pl else None) not in FREE_STATES: continue
                    if mine_ and n3_ is not None and i in getattr(n3_, "st", {}): continue   # s8t459 OWNDOOR: not a man inside a building
                    dd = math.hypot(spot[0] - b["x"], spot[1] - b["z"])
                    if dd > SEEK_M: continue
                    n_, ci = self.left(i, b)
                    if n_ <= 0: continue
                    best.append((dd, i, ci))
                if not best: self.ctx.inc("breach_nobody"); continue
                dd, i, ci = min(best)
                nv = self.nav; gk = None
                if nv is not None:
                    for r in range(0, 4):
                        gk = nv.open_k(spot[0], spot[1], r)
                        if gk is not None: break
                if gk is None: self.ctx.inc("breach_nospot"); self.ctx.log(f"BREACH {tk}: no open walking-map cell at the throw spot ({spot[0]:.1f},{spot[1]:.1f})"); continue
                tg = self._tgt(tk)
                self.ctx.plan[i] = dict(state="BREACH", tk=tk, door=tk[1] if tk[0] == "d" else None, t0=now, phase="walk", gk=gk, spot=spot, pst={}, ix=ci[0], wname=ci[1],
                                        throws=0, rounds=0, tph=now, crumbs=[(bots[i]["x"], bots[i]["z"])], launches=[], remote=len(ci) > 3, own=mine_)
                self.job[tk] = i; self.ctx.inc("breach_start"); self.ctx.inc("breach_start_" + tg["kind"])
                self.ctx.log(f"BREACH bot{i} t{t} -> {tg['name']} ({tg['c'][0]:.0f},{tg['c'][1]:.0f}) for {guards}: {dd:.0f} m, {ci[1]} x{self.left(i, bots[i])[0]} in slot {ci[0]}{' + Detonator' if len(ci) > 3 else ''}, {tg['want']} charge(s){' - OWN door' if mine_ else ''}")
    def tick(self, now):
        if not self.doors and not self.gates and not self.w_cl: return
        for ch in list(self.charges):
            if now >= ch["tb"] + BOOM_PAD_S: self.charges.remove(ch); self._boom(ch, now)
        try: self._objs_tick(now)   # v59z220
        except Exception as e:
            self.ctx.inc("objs_exc")
            if self.ctx.rn("objs_exc") <= 3: self.ctx.log(f"OBJS tick failed {e!r}")
        if self.doors:
            self._probes(now)
            try: self._walkers(now)
            except Exception as e: self.ctx.inc("breach_walk_exc")
        if now - self.t_assign >= ASSIGN_S:
            self.t_assign = now; self._assign(now)

    # ------------------------------------------------------------------ the breacher
    def _stop(self, i): self.ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
    def end(self, i, pl, now, why, cool=None):
        self.ctx.send(f"aim {i} 0 0 0 0"); self._stop(i)
        if self.ctx.__dict__.get("wp_on", {}).pop(i, None) is not None: self.ctx.send(f"wp {i} 0 0")
        tk = pl.get("tk"); self.job.pop(tk, None)
        if cool: self.cool[(i, tk)] = now + cool
        self.ctx.plan.pop(i, None); self.ctx.inc("breach_end")
        tg = self._tgt(tk) if tk else {"name": "?", "up": None}
        self.ctx.log(f"BREACH end bot{i} {tg['name']}: {why} after {now - pl['t0']:.0f} s ({pl.get('throws', 0)} charges launched, {'standing' if tg['up'] else 'OPEN'})")
        return False
    def _walk(self, i, b, pl, gk, gxz, now):
        nv = self.nav
        pr_ = nv.path_to(pl["pst"], b["x"], b["z"], gk, now) if hasattr(nv, "path_to") else None
        if pr_ == "wait": self._stop(i); return True
        if pr_ is not None: wp = pr_[0]; pl["wp2d_pts"] = pr_[1]
        else:
            pl.pop("wp2d_pts", None); f = nv.point_field(gk) if hasattr(nv, "point_field") else None
            wp = nv.waypoint_f(f, None, b["x"], b["z"]) if f is not None else None
        if wp is None:
            if math.hypot(gxz[0] - b["x"], gxz[1] - b["z"]) < 6.0: wp = gxz   # last metres: straight at it
            else: return None
        pl.pop("arrive_m", None); pl["target"] = (wp[0], wp[1]); self.mover.step(i, b, pl, now); return True
    def _crumb(self, pl, b):
        cr = pl.setdefault("crumbs", [])
        if not cr or math.hypot(b["x"] - cr[-1][0], b["z"] - cr[-1][1]) >= CRUMB_M:
            cr.append((b["x"], b["z"]))
            if len(cr) > CRUMB_N: del cr[:len(cr) - CRUMB_N]
    def _escape_route(self, pl, b, tg):
        """the approach trail backwards (it was walked, so it is walkable) from the crumb nearest the bot to the first one ESCAPE_M from the target
        (s8t332: the module function escape_route, same rule)"""
        return escape_route(pl.get("crumbs") or [], b["x"], b["z"], tg["c"][0], tg["c"][1], ESCAPE_M)
    def step(self, i, b, pl, now, sees_enemy=False, near=None):
        """one tick of a BREACH plan -> True (the tick is used), False when the plan ended"""
        tk = pl["tk"]; tg = self._tgt(tk); ph = pl["phase"]
        if now - pl["t0"] > PLAN_MAX_S and ph not in ("away",): return self.end(i, pl, now, "time limit", COOL_S)
        if ph in ("walk", "back") and not tg["up"]: return self.end(i, pl, now, f"the {tg['kind']} is open")
        if ph in ("walk", "back") and sees_enemy and near is not None and near < ENGAGE_M:
            return self.end(i, pl, now, f"enemy {near:.0f} m away - fight first", 6.0)
        if ph in ("walk", "back"):
            if now - pl["tph"] > WALK_MAX_S: return self.end(i, pl, now, "walk time limit", COOL_S)
            self._crumb(pl, b)
            sp = pl["spot"]; dd = math.hypot(sp[0] - b["x"], sp[1] - b["z"])
            if dd <= ARRIVE_M:
                self._stop(i); self.ctx.send(f"mv {i} 0 0 0 0"); pl["phase"] = "clear"; pl["tph"] = now
                self.ctx.log(f"BREACH bot{i} at the throw spot of {tg['name']} after {now - pl['t0']:.0f} s"); return True
            r_ = self._walk(i, b, pl, pl["gk"], sp, now)
            if r_ is None: return self.end(i, pl, now, "no walking route to the throw spot", COOL_S)
            self.ctx.inc("breach_walk"); return True
        if ph in ("clear", "aim", "next", "fire", "wait") and not tg["up"]:   # v59z220 (bot61 02:39:54: two charges into a doorway open since 02:39:50)
            self.ctx.inc("breach_open_before_throw")
            return self._go_away(i, b, pl, tg, now, f"the {tg['kind']} is open") if pl["launches"] else self.end(i, pl, now, f"the {tg['kind']} is open")
        tm = self.team(i); cx, cz = tg["c"]
        if ph == "clear":
            fr = sum(1 for j, o in self.ctx.bots.items() if j != i and self.team(j) == tm and o.get("x") is not None and o.get("kind") == 2
                     and math.hypot(o["x"] - cx, o["z"] - cz) < CLEAR_M)
            if fr >= CLEAR_N and now - pl["tph"] < CLEAR_WAIT_S: self._stop(i); self.ctx.inc("breach_wait_friends"); return True
            pl["fr"] = fr; pl["phase"] = "aim"; pl["tph"] = now; ph = "aim"
        if ph in ("aim", "next"):
            n_, ci = self.left(i, b)
            if n_ <= 0:
                return self._go_away(i, b, pl, tg, now, "no charges left") if pl["throws"] else self.end(i, pl, now, "no charges left", COOL_S)
            sel = self.items.select(i, pl["ix"], now)
            if not sel and now - pl["tph"] > SEL_MAX_S:
                if pl["throws"]: return self._go_away(i, b, pl, tg, now, f"{pl['wname']} not in hand again")
                return self.end(i, pl, now, f"{pl['wname']} not selectable (holds {self.items.current_name(i)})", COOL_S)
            dx, dz = cx - b["x"], cz - b["z"]
            want_p = -self.fm.PITCH_SIGN * (-AIM_DOWN_DEG) / self.fm.GUN_PITCH_K
            self.ctx.send(f"aim {i} {dx:.3f} {dz:.3f} {want_p:.3f} {CTL_MS}"); self._stop(i)
            hd = b.get("ghd") if b.get("ghd") is not None else b.get("hd", 0.0)
            err = (math.degrees(math.atan2(dx, dz)) - hd + 180) % 360 - 180
            if pl["launches"] and now - pl["launches"][0] > SECOND_MAX_S: return self._go_away(i, b, pl, tg, now, f"next charge not out {SECOND_MAX_S:.1f} s after the first")
            if ph == "next" and now < pl.get("t_next", 0.0): return True
            el = now - pl["tph"]
            if sel and ((abs(err) < AIM_TOL_DEG and el >= AIM_MIN_S) or el > AIM_MAX_S or ph == "next"):
                pl["phase"] = "fire"; pl["tph"] = now; pl["err"] = round(err, 1)
                if not pl.get("press_n"): pl["press_n"] = 0; pl["t_press0"] = now   # the first press of this charge
                self.ctx.send(f"aim {i} 0 0 0 0"); self.ctx.send(f"ctl {i} 0 0 {CTL_MS} 1 0")   # as v59z198 (its first presses launched): the view stays where the aim left it
            return True
        if ph in ("fire", "wait"):
            ln = self.launched.get(i)
            if ln and ln[0] >= pl.get("t_press0", now) - LAUNCH_EARLY_S:   # the charge left (any press of this one)
                self._stop(i); self.launched.pop(i, None); pl["throws"] += 1; pl["launches"].append(ln[0]); presses = pl.get("press_n", 0) + (ph == "fire"); pl["press_n"] = 0
                key = (i, b.get("sol")); self.used[key] = self.used.get(key, 0) + 1
                if TIMED_ON: itemuse.charge_book(self.ctx, i, b.get("sol"), pl.get("wname"))   # s8t332: the one per-life count (engineer.py reads it too)
                self.ctx.inc("breach_throw")
                self.ctx.log(f"BREACH bot{i} charge #{pl['throws']} LAUNCHED at {tg['name']} from {math.hypot(cx - b['x'], cz - b['z']):.1f} m "
                             f"(press {presses}, +{ln[0] - pl['t_press0']:.2f} s after the first press, {ln[0] - pl['launches'][0]:.1f} s after charge #1; yaw err {pl.get('err')}, friends within {CLEAR_M:.0f} m {pl.get('fr')})")
                if pl["throws"] >= tg["want"] or self.left(i, b)[0] <= 0: return self._go_away(i, b, pl, tg, now, f"{pl['throws']} charge(s) out")
                pl["phase"] = "next"; pl["tph"] = now; pl["t_next"] = ln[0] + NEXT_PRESS_S; return True
            if pl["launches"] and now - pl["launches"][0] > SECOND_MAX_S: return self._go_away(i, b, pl, tg, now, f"next charge not out {SECOND_MAX_S:.1f} s after the first")
        if ph == "fire":
            if now - pl["tph"] < FIRE_HOLD_S: self.ctx.send(f"ctl {i} 0 0 {CTL_MS} 1 0"); return True
            self._stop(i); pl["phase"] = "wait"; pl["tph"] = now; pl["press_n"] = pl.get("press_n", 0) + 1; self.ctx.inc("breach_press"); return True
        if ph == "wait":
            self._stop(i)
            if now - pl["tph"] < PRESS_GAP_S: return True
            if pl["press_n"] >= PRESS_MAX:
                self.ctx.inc("breach_press_nolaunch")
                if pl["throws"]: return self._go_away(i, b, pl, tg, now, f"charge #{pl['throws'] + 1} never left after {pl['press_n']} presses")
                return self.end(i, pl, now, f"no charge left the hand after {pl['press_n']} presses", COOL_S)
            pl["phase"] = "fire"; pl["tph"] = now; self.ctx.send(f"ctl {i} 0 0 {CTL_MS} 1 0"); return True   # the next pulse
        if ph == "away" and pl.get("remote"):   # s8t459 REMOTEBREACH: clear of the blast -> the Detonator (else the run below goes on)
            dt = math.hypot(cx - b["x"], cz - b["z"]); rad_ = self._radius(i)
            if dt >= max(ESCAPE_M, rad_ + DET_SAFE_EXTRA_M) or (now - pl["tph"] > ESC_MAX_S and dt >= rad_ + 1.0):
                if self.ctx.__dict__.get("wp_on", {}).pop(i, None) is not None: self.ctx.send(f"wp {i} 0 0")
                self._stop(i); pl["phase"] = "det"; pl["tph"] = now; pl["alt_t"] = 0.0
                self.ctx.log(f"BREACH bot{i} {dt:.1f} m from {tg['name']} (pack radius {rad_:.0f} m) - takes the Detonator"); return True
            if now - pl["tph"] > 3.0 * ESC_MAX_S: return self.end(i, pl, now, f"could not get {rad_ + 1.0:.0f} m clear of the packs", COOL_S)
        if ph == "away":
            last = (pl["launches"][-1] if pl["launches"] else pl["tph"]) + self._fuse(i)
            dt = math.hypot(cx - b["x"], cz - b["z"])
            if now > last + BOOM_PAD_S + 0.3:
                if self.ctx.__dict__.get("wp_on", {}).pop(i, None) is not None: self.ctx.send(f"wp {i} 0 0")
                pl["phase"] = "check"; pl["tph"] = now; self._stop(i)
                self.ctx.log(f"BREACH bot{i} after the blast: {dt:.1f} m from {tg['name']} ({'standing' if tg['up'] else 'OPEN'})")
                if tk[0] == "d" and self.st[tk[1]]["pend"] is None: self._probe(tk[1], now)
                return True
            if dt >= ESCAPE_M or (now - pl["tph"] > ESC_MAX_S and not pl.get("remote")):
                if self.ctx.__dict__.get("wp_on", {}).pop(i, None) is not None: self.ctx.send(f"wp {i} 0 0")
                self._stop(i); return True   # far enough (or out of time): wait for the blast here
            rt = pl.get("route") or []
            while rt and math.hypot(rt[0][0] - b["x"], rt[0][1] - b["z"]) < 0.8: rt.pop(0)
            if not rt:   # the trail ran out short of ESCAPE_M: straight away from the target, the walking map's clear line decides
                ox, oz = (b["x"] - cx, b["z"] - cz); n_ = math.hypot(ox, oz) or 1.0
                if tg["out"] is not None and n_ < 1.0: ox, oz, n_ = tg["out"][0], tg["out"][1], 1.0
                L = ESCAPE_M - dt + 2.0; gx, gz = b["x"] + ox / n_ * L, b["z"] + oz / n_ * L
                if self.nav is not None and not self.nav._clear(b["x"], b["z"], gx, gz):
                    for off in (35.0, -35.0, 70.0, -70.0):
                        a_ = math.atan2(ox, oz) + math.radians(off); hx_, hz_ = b["x"] + math.sin(a_) * L, b["z"] + math.cos(a_) * L
                        if self.nav._clear(b["x"], b["z"], hx_, hz_): gx, gz = hx_, hz_; break
                rt = [(gx, gz)]; self.ctx.inc("breach_escape_free")
            pl["route"] = rt
            pts = " ".join(f"{x:.2f} {z:.2f}" for x, z in rt[:6])
            self.ctx.send(f"ctl {i} 1.00 0.000 {CTL_MS}"); self.ctx.send(f"wp {i} {WP_MS} {WP_R} {pts}")
            self.ctx.__dict__.setdefault("wp_on", {})[i] = now
            try: self.mover._wake(i, b)
            except Exception: pass
            pg = pl.setdefault("prog", (now, b["x"], b["z"]))
            if now - pg[0] > STALL_S:
                if math.hypot(b["x"] - pg[1], b["z"] - pg[2]) < STALL_M and rt: rt.pop(0); self.ctx.inc("breach_escape_stall")
                pl["prog"] = (now, b["x"], b["z"])
            self.ctx.inc("breach_escape_ticks"); return True
        if ph == "det":   # s8t459 REMOTEBREACH: AltFire with the pack in hand selects the Detonator (soldier event 7, as engineer.py VEXP)
            self._stop(i); det = self._det_ix(i); cur = self.items.current(i)
            if det is not None and cur == det:
                pl["phase"] = "detfire"; pl["tph"] = now; pl["det_t"] = now; self.ctx.inc("breach_det_selected"); return True
            if cur == pl["ix"] or self.items.select(i, pl["ix"], now):
                if now - pl.get("alt_t", 0.0) > DET_ALT_S: self.ctx.send(f"alt {i} 120"); pl["alt_t"] = now; self.ctx.inc("breach_det_alt")
            if now - pl["tph"] > DET_SEL_MAX_S: return self.end(i, pl, now, f"Detonator not selected (holds {self.items.current_name(i)})", COOL_S)
            return True
        if ph == "detfire":
            self._stop(i); rad_ = self._radius(i)
            fr = [j for j, o in self.ctx.bots.items() if j != i and self.team(j) == tm and o.get("x") is not None and o.get("kind") == 2 and math.hypot(o["x"] - cx, o["z"] - cz) < rad_]
            if fr and now - pl["tph"] < 2.0 * CLEAR_WAIT_S: self.ctx.inc("breach_det_wait_friends"); return True
            if now - pl.get("det_t", now) < DET_DRAW_S: return True
            pl["np_det"] = pl.get("np_det", 0) + 1; self.ctx.send(f"ctl {i} 0 0 150 1 0"); self.ctx.inc("breach_detonate")
            for ch in self.charges:
                if ch.get("bot") == i and ch["tb"] > now + 1.0: ch["tb"] = now + 0.1   # the blast is now, not at the pack's 720 s
            self.ctx.log(f"BREACH bot{i} DETONATE {tg['name']} (press {pl['np_det']}) from {math.hypot(cx - b['x'], cz - b['z']):.1f} m, friends within {rad_:.0f} m: {len(fr)}")
            pl["phase"] = "check"; pl["tph"] = now
            if tk[0] == "d" and self.st[tk[1]]["pend"] is None: self._probe(tk[1], now)
            return True
        if ph == "check":
            self._stop(i)
            if not tg["up"]:
                self.ctx.inc("breach_done"); return self.end(i, pl, now, f"BREACHED - the {tg['kind']} is open")
            if tk[0] == "d":
                s = self.st[tk[1]]
                if s["pend"] is None and now - s["t_probe"] > 0.3: self._probe(tk[1], now)   # probe back to back: a seen door needs OPEN_N clear probes
                hit_again = s.get("t_up", -1e9) > pl["tph"] + 0.5   # a probe after the blasts hit the standing door
                if now - pl["tph"] < CHECK_MAX_S and not hit_again: return True
            if pl.get("remote") and pl.get("np_det", 0) < DET_PRESS_MAX and pl["launches"]:   # s8t459 REMOTEBREACH: press the Detonator again first
                pl["phase"] = "det"; pl["tph"] = now; self.ctx.inc("breach_det_again"); return True
            pl["rounds"] += 1; pl["np_det"] = 0
            if pl["rounds"] >= MAX_ROUNDS or self.left(i, b)[0] <= 0:
                return self.end(i, pl, now, f"still standing after {pl['throws']} charges", COOL_S)
            pl["phase"] = "back"; pl["tph"] = now; pl["pst"] = {}; pl["launches"] = []; pl["throws"] = 0
            self.ctx.log(f"BREACH bot{i}: {tg['name']} still standing - back for another round"); return True
        return self.end(i, pl, now, f"unknown phase {ph}")
    def _go_away(self, i, b, pl, tg, now, why):
        self.ctx.send(f"aim {i} 0 0 0 0"); self._stop(i)
        # v59z200 (FACT [V replay 155540]: bot8 covered 10 m in the 5.6 s after its pair - 1.8 m/s - and stood 6.4 m from the first blast): up and run
        try: self.ctx.set_pose(i, "stand")
        except Exception: pass
        pl["phase"] = "away"; pl["tph"] = now; pl["route"] = self._escape_route(pl, b, tg); pl.pop("prog", None)
        self.ctx.inc("breach_escape")
        self.ctx.log(f"BREACH bot{i} runs from {tg['name']} ({why}): {len(pl['route'])} trail points back to {ESCAPE_M:.0f} m"
                     + (f", trail end {math.hypot(pl['route'][-1][0] - tg['c'][0], pl['route'][-1][1] - tg['c'][1]):.1f} m from it" if pl["route"] else " - no trail, straight away"))
        return True
