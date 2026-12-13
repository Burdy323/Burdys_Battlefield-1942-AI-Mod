"""s8t418 HELI - helicopter sorties (USER 2026-12-11, after the EoD_Operation_Hastings test: 'bots did not seem to use or attempt to use
helicopters' -> 'Yes, build it').

FACTS [V Maps/EoD_Operation_Hastings + bf42brain.log 00:21:38]: EoD helicopters are VCAir PCOs on plane physics (VTBomber / VTFighter); the brain
flew them as planes - bot11 boarded EoD_Huey, AIRRUNWAY 'no clear 220 m run within +-90 deg ... getting out (plane refused 600 s)'. A helicopter
is told from a plane by tools/vehphys.py 'heli' (an up-pointing lift engine on the throttle, a rotor rack tilted by c_PIPitch + c_PIRoll, no moving
elevator / aileron wing): every EoD helicopter (Huey family, Cobra, Loach, Mi-4 / Mi-8) and FH's Flettner; no plane of any stock mod.

The DLL flies it (fly mode 6, DLL v106f heliStep: lift-off, sign tests in the hover, fly / hold / land / attack). This module decides where:
  board   wait for men (passenger seats + gunners): full, nobody coming for HELI_IDLE_S, or HELI_WAIT_S at most; an empty helicopter that nobody
          boards for HELI_EMPTY_S is left (the pilot plays on foot, the helicopter refused HELI_EMPTY_REFUSE_S)
  lift    hover HELI_LIFT_H over the pad until the DLL says 'ready' (signs known); none in HELI_LIFT_FAIL_S -> out, refused like a plane
  mission men aboard -> fly to a landing zone HELI_LZ_RING m from the team's top attack point (air.drop_points, else the nearest point it does not
          own): dry, flat (ground spread <= HELI_LZ_FLAT_M over +-HELI_LZ_PROBE_M), the nearest such spot on the near side; land, unload
          (passenger seats get out; gunners stay at their guns); armed (driver weapon or a gunner aboard) -> attack known enemies from a hover
          ~120 m off (the DLL aims the nose and fires inside its gate), egress when closer than HELI_BREAK_M; nothing to hit -> hover short of
          the top attack point; unarmed and empty -> home pad, land, board again
  emerg   burning (hp at the critical fraction): land where it is (nearest dry flat spot); landed -> everyone out; above HELI_BAIL_H with a
          parachute kit the pilot bails (air._bail)
Signs live in crew.cal under '<tpl>|hroll' / '|hpitch' / '|hyaw' - NOT the plane axes: the plane sign prior (air.sign_prior) must not take a
helicopter's rotor-rack signs, and a helicopter must not start on the planes' shared signs (it tests its own in the hover).
All values [D], untested in a game: watch 'HELI' lines in bf42brain.log and 'FLY ... heli' lines in BF42AI.log."""
import math
from . import switches as _sw

HELI_ON = _sw.flag("heli", True)   # switch heli: 0 = helicopters are flown as planes again (they are refused at the runway check)
# s8t420 HUMAN TEMPLATE (USER 2026-12-11: 'I did a quick run with the huey to give a template on how its done - flying, fighting, and landing').
# FACTS [V replay 20261211-133625, the human's Huey]: cruise 28-33 m/s at 20-30 m over the ground; rocket runs from 24-30 m up, fired at 44-88 m,
# ~30 m/s; DLL v106g flies the same way (bf42ai.c heliStep) - the values below follow him [D]
HELI_CRUISE_H = 28.0      # [D] transit height over the ground ahead (s8t420: was 35; the human 20-30 m)
HELI_SPD = 30.0           # [D] top transit ground speed m/s
HELI_LIFT_H = 15.0        # [D] lift-off hover height over the pad
HELI_ATK_H = 25.0         # [D] gun-run height over the ground (s8t420: was a 30 m hover; the human 24-30 m)
HELI_ATK_SPD = 25.0       # [D] gun-run speed (s8t420: was 18 to a hover 120 m off; the human ~30 m/s)
HELI_BREAK_M = 40.0       # [D] target closer than this -> egress (s8t420: was 80; the DLL fires inside 200 m and pulls up inside 40 m)
HELI_EGRESS_M, HELI_EGRESS_S = 220.0, 8.0
HELI_TILT = 30.0          # [D] most body tilt the DLL commands (s8t420: was 20; the human cruised at nose -15..-25 and flared to +30)
HELI_WAIT_S, HELI_IDLE_S = 30.0, 8.0
HELI_EMPTY_S, HELI_EMPTY_REFUSE_S = 60.0, 120.0
HELI_UNLOAD_S = 12.0
HELI_H_UNLOAD_S = 20.0    # s8t420: the human aboard gets this long to get out at a landing zone
HELI_LIFT_FAIL_S = 35.0
HELI_REFUSE_S = 600.0     # as air.RUNWAY_REFUSE_S
HELI_LZ_RING = (70.0, 100.0, 140.0)
HELI_LZ_PROBE_M, HELI_LZ_FLAT_M = 6.0, 2.0
HELI_LZ_REPICK_S = 30.0
HELI_TGT_S = 30.0         # re-pick the attack target this often
HELI_BAIL_H = 60.0
HELI_PAX_OUT_H = 5.0      # passengers get out at this height over the ground or lower, at a stand (speed < 2.5)
FLY_MS, FLY_EVERY_S, REP_EVERY_S = 1500, 0.2, 0.25   # as air.py
# s8t421 HELI3 (USER 2026-12-11: 'The helicopters need to be aware of trees so they can avoid crashing into them (they crashed a few times hitting
# trees this past run). Also, they need to be able to land at objectives, near objectives and out of enemy sight so their passengers can get out,
# be able to land to pick up soldiers and fly them to another objective, etc.'). FACTS [V replay 20261211-142312, bf42brain.log 14:23-14:28,
# Maps buildings.json]: both slicks hit palms (tops 78.6 / 91.9 m) on rising ground at 25-28 m/s, ~15 m over the terrain; EoD's 3945 trees are in
# vegetation.con, which buildings.json did not read (now: brainlib/bldheights VEGCON); the landing zone (1229,860) for Helicopter_Valley had palm
# tops 102 m within 15 m (ground ~88); slick 636 was 5 m from setting down at (1084,588) when the 30 s re-pick sent it 300 m to another point
# (Razorback_Ridge had fallen) - into the palms; no bot boarded a helicopter all round (trans_seats wanted a parachute; the Mi4T waited 60 s).
# RULES [D]:
#  OBSTACLES  every fly command carries the highest obstacle of the way ahead (terrain, trees, buildings within HELI_OB_PAD m of the line, every
#             HELI_OB_STEP m over HELI_OB_LOOK_M; the one needing the steepest climb) - top y + distance; the DLL (v106h) keeps HELI_OB_CLR over it
#             and slows to what it can climb over. A landing zone's own last HELI_LZ_SKIP_M are left out (its clearing).
#  LANDING    a landing zone is dry, flat and CLEAR: no tree / building top higher than 1.5 m over the ground within HELI_LZ_CLEAR_R; at the
#             objective itself (rings from 0 m) when the point is ours or no known enemy is within HELI_LZ_HOT_M of it, else HELI_LZ_RING out;
#             every known enemy within HELI_LZ_SEEN_M that sees the spot over the terrain costs HELI_LZ_SEEN_W (out of enemy sight first);
#             a landing under way (within HELI_LZ_KEEP_M) keeps its zone.
#  PICK-UP    an empty helicopter looks for own men on foot whose objective is HELI_PICK_FAR_M or more away, HELI_PICK_MIN together within
#             HELI_PICK_R: lands by them (same zone rules), waits for them like at its pad (HELI_PICK_WAIT_S), flies them to the landing zone of
#             the top attack point; a spot nobody boarded is skipped HELI_PICK_SKIP_S. Men see a landed helicopter with a free passenger seat as
#             a ride (crew.trans_seats: no parachute needed) when their objective is HELI_RIDE_MIN_M or more away.
HELI3_ON = _sw.flag("heli3", True)   # switch heli3: 0 = s8t420 behaviour (no obstacle tops, ring landing zones, no pick-ups)
HELI_OB_PAD, HELI_OB_STEP, HELI_OB_LOOK_M, HELI_OB_KEEP_S = 10.0, 8.0, 260.0, 0.4
HELI_LZ_SKIP_M = 25.0
HELI_LZ_CLEAR_R = 14.0
HELI_LZ_HOT_M = 150.0
HELI_LZ_RINGS_COLD = (0.0, 25.0, 45.0, 70.0, 100.0)
HELI_LZ_SEEN_M, HELI_LZ_SEEN_W, HELI_LZ_NEAR_M = 300.0, 80.0, 60.0
HELI_LZ_KEEP_M = 300.0
HELI_PICK_FAR_M, HELI_PICK_MIN, HELI_PICK_R = 350.0, 2, 100.0
HELI_PICK_WAIT_S, HELI_PICK_SKIP_S, HELI_PICK_EVERY_S = 25.0, 120.0, 5.0
HELI_RIDE_MIN_M = 300.0
# s8t423 HELIRIDE (USER 2026-12-11: 'Make sure infantry bots are getting in the helicopters that have landed around them as opposed to trying to run
# hundreds of meters to their objective ... Ideally the transport huey should carry more than one soldier. If only one soldier is trying to get in,
# fine take off and go but you usually want more passengers ... Make sure the infantry bots bail out when the Huey's land at their destination';
# and: 'a helicopter should almost be the preferred way to navigate as it allows you to open up flanks by dropping soldiers behind enemy lines / in
# new positions'. FACTS [V bf42brain.log 15:57-16:22]: 2 bots rode a helicopter as passengers all round; board_heli_near_obj 427 (objective
# < 300 m), board_heli_notwaiting 291 (a landed helicopter not waiting - the player's Huey among them); 'lifts off after 8 s (nobody else coming)'
# with 1 aboard; no 'landed at the landing zone' line - the unload waited for the DLL's landed phase only). RULES [D] (switch heliride):
#  - a ride is offered for an objective HELI_RIDE_MIN_M (150) or more away, within HELI_RIDERS_M, before a vehicle to drive (crew tier 0) and
#    however few men stay on foot; a helicopter a person flies that stands on the ground is a ride too
#  - waiting with men aboard: own men on foot within HELI_RIDERS_M whose objective is that far keep it waiting up to HELI_RIDERS_WAIT_S
#    (HELI_RIDERS_H_S with the player aboard); nobody near -> off after HELI_IDLE_S as before
#  - the men are set down at their own objective (the most common one aboard), else the top attack point; the unload starts on the DLL's
#    landed phase OR when the helicopter stands (h < 3 m, < 2 m/s) within 40 m of the zone
#  - in a helicopter a person flies, men get out when it stands on the ground after it has flown with them (not at the pick-up)
HELIRIDE_ON = _sw.flag("heliride", True)
if HELIRIDE_ON: HELI_RIDE_MIN_M, HELI_PICK_FAR_M = 150.0, 250.0
HELI_RIDERS_M, HELI_RIDERS_WAIT_S, HELI_RIDERS_H_S = 130.0, 45.0, 20.0
# s8t423 HELICALL (USER 2026-12-11: 'if a player, bot, etc radios "requesting a pickup", a transport huey (if there is one on the map) can fly over to
# the player/bot and pick them up and then drop them off ... for Eve of Destruction and Desert Combat'). RULES [D] (switch helicall; mods EoD / DC):
#  - a PICKUP radio call (the player: cmdsupport; a bot or another player: the radio list) goes to the nearest own UNARMED helicopter with a bot
#    pilot, a free passenger seat, nobody aboard, on its pad or flying empty, within HELI_CALL_M; none -> the jeep / APC rule as before
#  - it lands at a clear spot within 70 m of the caller (moved again when he walks HELI_CALL_MOVE_M off), orders a bot caller aboard, waits
#    HELI_CALL_WAIT_S, takes whoever else boards (HELIRIDE wait), then sets them down at their objective (HELIRIDE)
#  - bots call too: every HELI_CALL_BOT_EVERY_S per team, when such a helicopter has waited HELI_CALL_IDLE_S on its pad or flies empty, the own
#    man on foot farthest from his objective (HELI_CALL_BOT_M or more, HELI_CALL_GAP_M or more from the helicopter, not fighting) radios PICKUP
HELICALL_ON = _sw.flag("helicall", True)
HELI_CALL_M, HELI_CALL_KEEP_S, HELI_CALL_WAIT_S, HELI_CALL_MOVE_M = 1600.0, 150.0, 35.0, 60.0
HELI_CALL_BOT_EVERY_S, HELI_CALL_IDLE_S, HELI_CALL_BOT_M, HELI_CALL_GAP_M = 25.0, 15.0, 350.0, 250.0
# s8t423 FLANKLZ (USER 2026-12-11: helicopters 'open up flanks by dropping soldiers behind enemy lines / in new positions to attack objectives or
# reinforce objectives' - 'i would add this'. FACT [V code]: lz_pick3 cost 0.15 x the distance from the helicopter, so a helicopter coming from its
# own lines set its men down on the near side of a defended point - in front of it). RULES [D] (switch flanklz):
#  - ATTACK (a point not ours with known enemies within HELI_LZ_HOT_M): the own side is the centroid of own men on foot 40-HELI_FLANK_OWN_M from the
#    point (else the helicopter's pad); a ring spot within 30 deg of that side costs HELI_FLANK_W, 90 deg (flank) or more (behind) nothing, linear
#    between (out-of-sight HELI_LZ_SEEN_W and the near-enemy cost still count); a spot within HELI_FLANK_ECP_M of another enemy-held point costs 200
#  - REINFORCE (our point with known enemies within HELI_LZ_HOT_M): a spot on the enemies' side of the point costs up to HELI_FLANK_W
#  - APPROACH: when the straight way to the zone passes within HELI_LZ_HOT_M of the point, the helicopter flies round it through 1 (<= 100 deg
#    round) or 2 waypoints at max(HELI_FLANK_WP_M, ring + 150 m) from the point; the zone is kept while those are flown
FLANKLZ_ON = _sw.flag("flanklz", True)
HELI_FLANK_W, HELI_FLANK_ECP_M, HELI_FLANK_WP_M, HELI_FLANK_OWN_M = 90.0, 130.0, 330.0, 500.0
# s8t424 HELIGUN (USER 2026-12-11 18:13 Hastings: 'the Helicopter landed but none of the AI got out except me until I said bail out'; FACT [V
# bf42brain.log 18:28:05-18:28:08]: bot29's EoD_Huey_slick 'landed at the landing zone for Cam_Lo_River - 1 men get out' = the player; bot17 sat at a
# door gun (s8t423 PAXGUN seats riders at the guns) = 'gunner' -> not in pax_of, never out; the player's BAIL_OUT took him out; Mi4T 18:37:12
# 'crew [1, 3, 16, 50], passengers 0, gunners 3' -> flew attacks instead of a drop): in a helicopter whose pilot seat has no weapon (a
# transport) every bot aboard but the pilot is a RIDER - the door-gun men fire on the way, count as passengers for the landing zone and get
# out with them (unload / emergency / a person-flown helicopter set down after a flight). Gunships (pilot weapon) keep their gunners.
# s8t429 HELIWAIT (USER 2026-12-12: 'One time I had 2 bots following me. I wanted them to board the huey with me. However, when I got into the huey, it
# instantly took off with only me as the passenger' + 'a bot would get into a huey and then if no passengers were nearby, bail out. In those cases, if it's
# a transport huey, the pilot should fly to where soldiers need a ride and wait'). FACTS [V log]: 11:39:35 the player boarded a slick whose pilot had
# waited 46 s - lift-off at 11:39:36 (all waits counted from the landing, not from his boarding), his GET IN 2 s later came too late; 11:33:08 'nobody
# boarded in 60 s - gets out'; 7 pick-ups of a group found nobody (the men had walked on; nobody was told to board). RULES [D]: (1) a person aboard:
# every wait counts from HIS boarding - at least HELI_H_HOLD_S, up to HELI_H_MAX_S while men are on their way; (2) a waiting helicopter orders the men near
# it with a far objective aboard (order_riders), not only offers the seats; (3) an unarmed one nobody boards lifts off after HELI_STATION_S to the men who need a
# ride (2+ together, else one), and waits there HELI_STATION_WAIT_S; with nobody anywhere the pilot stays HELI_EMPTY2_S; (4) the landing spot of a pick-up is
# laid ahead of walking men and follows them (PICK_LEAD, pick_steer).
HELIWAIT_ON = _sw.flag("heliwait", True)
HELI_H_HOLD_S, HELI_H_MAX_S, HELI_STATION_S, HELI_STATION_WAIT_S, HELI_EMPTY2_S, HELI_ORDER_M = 10.0, 30.0, 18.0, 45.0, 180.0, 90.0
HELIGUN_ON = _sw.flag("heligun", True)
# s8t424 HELIHURRY (USER 2026-12-11: 'if a helicopter is under fire attempting to land it's passengers, it should try and land faster'. FACT [V
# bf42ai.c heliStep v106i]: the landing came in at ground + 28 m inside 150 m, began down only within 15 m at < 4 m/s and sank 2.5 / 1.5 / 0.8 m/s -
# ~16 s from 28 m): a landing (landing zone, unload, pick-up) is UNDER FIRE when the helicopter lost health within HELI_HURRY_S or an enemy fired at
# it (ctx.fired_at) within HELI_HURRY_S, or a known enemy within HELI_LZ_SEEN_M sees the landing zone; then it comes in at HELI_HURRY_H over the
# zone and sends p2 | 8 (DLL v106j HURRY: harder braking, earlier and ~1.8x faster descent). Counters heli_hurry_*. Switch helihurry.
HELIHURRY_ON = _sw.flag("helihurry", True)
HELI_HURRY_S, HELI_HURRY_H = 8.0, 10.0
# s8t429 GUNRUN (USER 2026-12-12: 'I did some gun runs in a huey that you probably can learn from - how I kept the runs tight turned and was able to
# target multiple enemies quickly as opposed to one run and then flying far away before the next'). FACTS [V replay 20261212-112636]: the player's 23
# firing passes came 9-12 s apart, 75-200 m round the enemies, opened at 50-140 m from 20-35 m up at 8-30 m/s, turned 70-180 deg in between; the bots
# took only targets 300 m or more away (the planes' strafe_target), broke off at 40 m and flew 8 s toward home: 25-40 s a pass, 1-3 rockets each.
# RULES [D] (switch gunrun; a helicopter whose pilot has a weapon): the next target = the cheapest known enemy within GR_PICK_M (near, little turn, not
# closer than GR_NEAR_M, line of sight over the ground first); run at it (DLL v106k p2 & 16: nose leads the rockets, 45 deg banks); off at GR_BREAK_M, or
# when it is dead / lost, or after GR_RUN_S; then straight on until the next one is GR_PAST_M away (GR_PAST_S at most) and turn back. An empty
# magazine: circle the target meanwhile. Nobody known within GR_PICK_M: as before (the far target / patrol).
GUNRUN_ON = _sw.flag("gunrun", True)
GR_PICK_M, GR_NEAR_M, GR_BREAK_M, GR_RUN_S, GR_PAST_M, GR_PAST_S, GR_SPD, GR_FRIEND_M, GR_RELOAD_S = 450.0, 70.0, 42.0, 14.0, 60.0, 5.0, 22.0, 25.0, 18.0
HELIHURRY_SEEN = True   # [D] a landing zone in enemy sight counts as under fire too

def hurry(A, i, b, W, st, now, lz, d, what):
    """s8t424 HELIHURRY: the landing's under-fire state within 400 m of the spot (logged when it starts) -> the reason or None"""
    hu_ = under_fire(A, i, b, W, st, now, lz) if d < 400.0 else None
    if hu_ and not st.get("hurry"):
        A.ctx.inc("heli_hurry_" + hu_.split()[-1]); A.ctx.log(f"HELI bot{i} {W['name']}: under fire ({hu_}) {d:.0f} m from {what} - comes in at {HELI_HURRY_H:.0f} m and lands fast")
    st["hurry"] = hu_
    if hu_: st["why"] = (st.get("why") or "") + " (hurry)"
    return hu_

def under_fire(A, i, b, W, st, now, lz=None):
    """s8t424 HELIHURRY -> why the helicopter of pilot i is under fire on this landing ('hit' / 'shot at' / 'zone seen'), or None"""
    if not HELIHURRY_ON: return None
    fr = A.frac(b, W)
    if fr is not None:
        h0 = st.get("hp_last")
        if h0 is not None and fr < h0 - 0.005: st["hit_t"] = now
        st["hp_last"] = fr
    if now - st.get("hit_t", -1e9) < HELI_HURRY_S: return "hit"
    fa_ = (getattr(A.ctx, "fired_at", None) or {}).get(W["root"])
    if fa_ and now - fa_[0] < HELI_HURRY_S: return "shot at"
    if lz is not None and HELI3_ON and HELIHURRY_SEEN:
        zs_ = st.get("hz_seen")
        if zs_ is None or now - zs_[0] > 1.0 or abs(zs_[1] - lz[0]) + abs(zs_[2] - lz[1]) > 2.0:
            try: n_ = lz_seen(A, st["team"], lz[0], lz[1], now)[0]
            except Exception: n_ = 0
            st["hz_seen"] = zs_ = (now, lz[0], lz[1], n_)
        if zs_[3] > 0: return "zone seen"
    return None

def ride_gun(A, W):
    """s8t424 HELIGUN: True when the door-gun men of helicopter W are riders (its pilot seat has no weapon)"""
    return HELIGUN_ON and W is not None and not A.has_guns(W)

def is_heli(A, W):
    if not HELI_ON or W is None: return False
    c = A.__dict__.setdefault("_heli", {}); n = (W.get("name") or "").lower()
    if n not in c: c[n] = bool((A.crew.data(W).get("phys") or {}).get("heli"))
    return c[n]

def hsigns(A, tpl):
    out = []
    for ax in ("hroll", "hpitch", "hyaw"):
        c = A.crew.cal.get((tpl, ax)); out.append(int(c[0]) if c and c[1] >= 1 else 0)
    return out

def hlearn(A, tpl, sg):
    """the signs a finished lift-off flew -> crew.cal '<tpl>|h*'; a stored sign flips after 2 disagreeing flights"""
    for ax, s in zip(("hroll", "hpitch", "hyaw"), sg):
        if not s: continue
        c = A.crew.cal.get((tpl, ax))
        if c is None or c[1] == 0: A.crew.cal[(tpl, ax)] = [float(s), 1, 0]; A.ctx.log(f"HELISIGN {tpl} {ax} {s:+d} (new)"); continue
        if int(c[0]) == s: c[1] = min(c[1] + 1, 20); c[2] = 0
        else:
            c[2] += 1; A.ctx.log(f"HELISIGN {tpl} {ax}: flight found {s:+d}, stored {int(c[0]):+d} (disagree {c[2]})")
            if c[2] >= 2: c[0], c[1], c[2] = float(s), 1, 0; A.ctx.inc("heli_sign_flip")

def world_m(A):
    sd_, ce_ = getattr(A.nv, "side", None), getattr(A.nv, "cell", None)
    return float(sd_ * ce_) if (sd_ and ce_) else float(getattr(A.nv, "world", 0.0) or 0.0)

def clamp_map(A, x, z, m=60.0):
    w = world_m(A)
    if w <= 0.0: return x, z
    return min(max(x, m), w - m), min(max(z, m), w - m)

def ob_ahead(A, x, z, y, gx, gz, skip_end=0.0):
    """s8t421 HELI3 OBSTACLES -> (top y, distance m) of the obstacle on the way from (x, z) toward (gx, gz) that needs the steepest climb from
    height y (terrain, tree and building tops within HELI_OB_PAD of the line, samples every HELI_OB_STEP over HELI_OB_LOOK_M, the goal's last
    skip_end m left out), or None"""
    d = math.hypot(gx - x, gz - z); L = min(HELI_OB_LOOK_M, d - skip_end)
    if d < 1.0 or L < HELI_OB_STEP: return None
    ux, uz = (gx - x) / d, (gz - z) / d; bld = getattr(A, "bld", None); rows_ = bld is not None and bool(bld.rows)
    best = None; s = HELI_OB_STEP
    while s <= L:
        px, pz = x + ux * s, z + uz * s; top = A.ground_h(px, pz)
        if rows_:
            tn = bld.top_near(px, pz, HELI_OB_PAD)
            if tn is not None and tn[0] > top: top = tn[0]
        a_ = (top - y) / s
        if best is None or a_ > best[2]: best = (top, s, a_)
        s += HELI_OB_STEP
    return (best[0], best[1]) if best else None

def send(A, i, st, tgt, spd, p1, p2, p3=HELI_TILT, root="0", now=0.0):
    x_, z_ = clamp_map(A, tgt[0], tgt[2]); tgt = (x_, tgt[1], z_)
    ob_ = None
    if HELI3_ON and st.get("pos") is not None:   # s8t421 HELI3 OBSTACLES (cached HELI_OB_KEEP_S per helicopter)
        oc_ = st.get("ob_c")
        if oc_ is None or now - oc_[0] > HELI_OB_KEEP_S or abs(oc_[1][0] - tgt[0]) + abs(oc_[1][1] - tgt[2]) > 2.0:
            px_, py_, pz_ = st["pos"]; ob_ = ob_ahead(A, px_, pz_, py_, tgt[0], tgt[2], HELI_LZ_SKIP_M if int(p2) & 1 else 0.0); st["ob_c"] = (now, (tgt[0], tgt[2]), ob_)
        else: ob_ = oc_[2]
    sg = hsigns(A, st["tpl"]); key = (round(tgt[0]), round(tgt[1]), round(tgt[2]), round(spd), round(p1), int(p2), round(p3), root, tuple(sg), None if ob_ is None else (round(ob_[0]), round(ob_[1] / 8.0)))
    last = A.sent.get(i)
    if last and last[0] == key and now - last[1] < FLY_EVERY_S: return
    A.sent[i] = (key, now); fl = A.nv.water if A.nv.ok else -9999.0
    obs_ = f" {ob_[0]:.1f} 1 {int(ob_[1])}" if ob_ is not None else " 0 0 0"   # DLL v106h: tgy = obstacle top, gg = 1 (valid), stk = its distance
    A.ctx.send(f"fly {i} 6 {FLY_MS} {tgt[0]:.1f} {tgt[1]:.1f} {tgt[2]:.1f} {spd:.1f} {p1:.1f} {int(p2)} {p3:.1f} {root} {sg[0]} {sg[1]} {sg[2]} {fl:.1f}{obs_}")
    mk_ = {0: "fly", 1: "land", 2: "hold", 4: "attack", 9: "land fast", 20: "gun run"}.get(int(p2) & 31, str(p2))   # s8t424: 9 = land | 8 HURRY (DLL v106j)
    if (mk_, st.get("why")) != st.get("mode_sent"):
        st["mode_sent"] = (mk_, st.get("why")); A.ctx.log(f"HELIMODE bot{i} {st['tpl']} -> {mk_} ({tgt[0]:.0f},{tgt[1]:.0f},{tgt[2]:.0f}) ({st.get('why', '')})")

def pax_of(A, i, W):
    """the men aboard to be set down at a landing zone. s8t420 (FACT [V bf42brain.log 13:37:53-13:38:52 + replay]: the human sat in seat 3 of
    the bot's EoD_Huey_slick - 'lifts off (nobody else coming): crew [.., 'H'], passengers 0' -> 'home for men' -> landed -> lifted again, 4
    hops to ~10 m in 60 s): the human counts as a passenger until he stays aboard through one unload of this sortie (then he rides as crew)"""
    st_ = A.st.get(i) or {}; rg_ = ride_gun(A, W)   # s8t424 HELIGUN: + the door-gun men of a transport
    return [j for j in (W.get("crew") or []) if j != i and ((j == "H" and not st_.get("h_stays")) or (j != "H" and ((A.ctx.bots.get(j) or {}).get("gun") is None or rg_) and (A.ctx.bots.get(j) or {}).get("veh") != W["root"]))]

def gunners_of(A, i, W):
    if ride_gun(A, W): return []   # s8t424 HELIGUN: a transport's door-gun men are riders (pax_of)
    return [j for j in (W.get("crew") or []) if j != i and j != "H" and (A.ctx.bots.get(j) or {}).get("gun") is not None]

def dry(A, x, z):
    if not getattr(A.nv, "ok", False) or getattr(A.nv, "sea", None) is None: return True
    try: return A.nv.depth(x, z) <= 0.0
    except Exception: return True

def flat(A, x, z):
    hs = [A.ground_h(x + dx, z + dz) for dx, dz in ((0, 0), (HELI_LZ_PROBE_M, 0), (-HELI_LZ_PROBE_M, 0), (0, HELI_LZ_PROBE_M), (0, -HELI_LZ_PROBE_M))]
    return max(hs) - min(hs)

def lz_clear(A, x, z):
    """s8t421 HELI3 LANDING: no tree / building top more than 1.5 m over the ground within HELI_LZ_CLEAR_R of (x, z)"""
    bld = getattr(A, "bld", None)
    if bld is None or not bld.rows: return True
    tn = bld.top_near(x, z, HELI_LZ_CLEAR_R)
    return tn is None or tn[0] <= A.ground_h(x, z) + 1.5

def lz_seen(A, t, x, z, now):
    """s8t421 HELI3 LANDING -> (known enemies of team t within HELI_LZ_SEEN_M that see the spot over the terrain, nearest enemy distance)"""
    try: ke = A.crew.known_enemies(t, now)
    except Exception: ke = []
    vn = getattr(A.crew, "vn", None); g = A.ground_h(x, z); n = 0; dmin = 1e9
    for e in ke or []:
        d = math.hypot(e[0] - x, e[1] - z); dmin = min(dmin, d)
        if d > HELI_LZ_SEEN_M: continue
        if vn is None or vn.terrain_los((e[0], e[1]), A.ground_h(e[0], e[1]) + 1.7, (x, z), g + 4.0): n += 1
    return n, dmin

def lz_axis(A, t, nm, cx, cz, now, home=None):
    """s8t423 FLANKLZ -> (ux, uz, mode): the unit vector from point nm (cx, cz) to the own side ('attack') or away from the enemies there
    ('reinf'); None when no known enemy is within HELI_LZ_HOT_M of it (land at the point as before)"""
    if not FLANKLZ_ON: return None
    try: ke = A.crew.known_enemies(t, now) or []
    except Exception: ke = []
    hot = [e for e in ke if math.hypot(e[0] - cx, e[1] - cz) < HELI_LZ_HOT_M]
    if not hot: return None
    own = A.crew.cps.owner if getattr(A.crew, "cps", None) is not None else {}
    if own.get(nm) == t:
        ux, uz = cx - sum(e[0] for e in hot) / len(hot), cz - sum(e[1] for e in hot) / len(hot); mode = "reinf"
    else:
        pts = [(bj["x"], bj["z"]) for j, bj in A.ctx.bots.items() if bj.get("kind") == 2 and A.crew.team(j) == t and bj.get("veh") in (None, "0x00000000", "0")
               and 40.0 < math.hypot(bj["x"] - cx, bj["z"] - cz) < HELI_FLANK_OWN_M]
        if pts: ox, oz = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
        elif home: ox, oz = home
        else: return None
        ux, uz = ox - cx, oz - cz; mode = "attack"
    n = math.hypot(ux, uz)
    return (ux / n, uz / n, mode) if n >= 1.0 else None

def enemy_cps(A, t, skip=None):
    """s8t423 FLANKLZ: [(x, z)] of points another team holds (spawns), point `skip` left out"""
    own = A.crew.cps.owner if getattr(A.crew, "cps", None) is not None else {}
    return [(c[0], c[1]) for nm, c in (A.crew.cp_list() or {}).items() if nm != skip and own.get(nm) not in (None, 0, t)]

def seg_d(ax, az, bx, bz, px, pz):
    dx, dz = bx - ax, bz - az; L2 = dx * dx + dz * dz
    u = 0.0 if L2 < 1e-6 else max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / L2))
    return math.hypot(ax + u * dx - px, az + u * dz - pz)

def lz_wps(A, x, z, cx, cz, lx, lz_):
    """s8t423 FLANKLZ -> [(x, z)...] waypoints round the point (cx, cz) when the straight way (x, z) -> (lx, lz_) passes within HELI_LZ_HOT_M of it"""
    if math.hypot(lx - cx, lz_ - cz) < 50.0 or seg_d(x, z, lx, lz_, cx, cz) >= HELI_LZ_HOT_M: return []   # a zone at the point: straight in
    R = max(HELI_FLANK_WP_M, math.hypot(lx - cx, lz_ - cz) + 150.0)
    ah = math.atan2(x - cx, z - cz); al = math.atan2(lx - cx, lz_ - cz)
    df = (al - ah + math.pi) % (2.0 * math.pi) - math.pi; n = 1 if abs(df) <= math.radians(100.0) else 2
    return [clamp_map(A, cx + R * math.sin(ah + df * k / (n + 1)), cz + R * math.cos(ah + df * k / (n + 1))) for k in range(1, n + 1)]

def lz_off(ax, cx, cz, px, pz):
    """s8t423 FLANKLZ: degrees of spot (px, pz) off the own side of axis ax (0 front, 90 flank, 180 behind; reinf: off the enemies' far side)"""
    r = math.hypot(px - cx, pz - cz)
    if ax is None or r < 1.0: return None
    return math.degrees(math.acos(max(-1.0, min(1.0, ((px - cx) * ax[0] + (pz - cz) * ax[1]) / r))))

def lz_pick3(A, t, cx, cz, fx, fz, now, rings, ax=None, ecp=None):
    """s8t421 HELI3 LANDING -> (x, z, spread) the best dry, flat, clear spot round (cx, cz): near the point, out of enemy sight, on the side the
    helicopter (fx, fz) comes from; None when no spot is dry, flat and clear. s8t423 FLANKLZ: ax (lz_axis) - an attack prefers the flanks / the
    far side of the point, a reinforcement the side away from the enemies; ecp - enemy-held points (no drop within HELI_FLANK_ECP_M)"""
    best = None
    for rr in rings:
        for k in range(1 if rr <= 0.0 else 12):
            a = math.radians(30.0 * k); px, pz = clamp_map(A, cx + rr * math.sin(a), cz + rr * math.cos(a))
            if not dry(A, px, pz): continue
            sp = flat(A, px, pz)
            if sp > HELI_LZ_FLAT_M * 1.5 or not lz_clear(A, px, pz): continue
            ns_, dm_ = lz_seen(A, t, px, pz, now)
            sc = rr + math.hypot(px - fx, pz - fz) * 0.15 + 20.0 * sp + HELI_LZ_SEEN_W * ns_ + (200.0 if dm_ < HELI_LZ_NEAR_M else 0.0)
            if ax is not None and rr > 0.0:   # s8t423 FLANKLZ
                c_ = math.cos(math.radians(lz_off(ax, cx, cz, px, pz) or 0.0))
                sc += HELI_FLANK_W * (min(1.0, max(0.0, c_ / 0.866)) if ax[2] == "attack" else max(0.0, -c_))
                if ax[2] == "attack" and ecp and any(math.hypot(px - ex, pz - ez) < HELI_FLANK_ECP_M for ex, ez in ecp): sc += 200.0
            if best is None or sc < best[0]: best = (sc, px, pz, sp, ns_)
    if best is not None: A.ctx.inc("heli_lz_seen_%d" % min(best[4], 3))
    return best[1:4] if best else None

def lz_rings(A, t, nm, cx, cz, now):
    """s8t421 HELI3: at the point itself when it is ours or no known enemy is within HELI_LZ_HOT_M, else the outer rings"""
    own = A.crew.cps.owner if getattr(A.crew, "cps", None) is not None else {}
    if own.get(nm) == t: return HELI_LZ_RINGS_COLD
    try: ke = A.crew.known_enemies(t, now)
    except Exception: ke = []
    if not any(math.hypot(e[0] - cx, e[1] - cz) < HELI_LZ_HOT_M for e in ke or []): return HELI_LZ_RINGS_COLD
    return HELI_LZ_RING + (180.0,)

def lz_pick(A, cx, cz, fx, fz, rings=HELI_LZ_RING):
    """-> (x, z, spread) a dry, flat spot round (cx, cz), nearest the helicopter (fx, fz) side; None if no ring spot is dry"""
    best = None
    for rr in rings:
        for k in range(12):
            a = math.radians(30.0 * k); px, pz = clamp_map(A, cx + rr * math.sin(a), cz + rr * math.cos(a))
            if not dry(A, px, pz): continue
            sp = flat(A, px, pz)
            sc = math.hypot(px - fx, pz - fz) * 0.3 + rr + (0.0 if sp <= HELI_LZ_FLAT_M else 40.0 * sp)
            if best is None or sc < best[0]: best = (sc, px, pz, sp)
        if best is not None and best[3] <= HELI_LZ_FLAT_M: break
    return best[1:] if best else None

def pick_spot(A, i, t, x, z, st, now, nmin=None):
    """s8t421 HELI3 PICK-UP -> (x, z, label, key) a clear landing spot by HELI_PICK_MIN or more own men on foot (within HELI_PICK_R of each other)
    whose objective is HELI_PICK_FAR_M or more away, not by the helicopter's own pad (250 m: it waits there anyway), or None"""
    cps = A.crew.cp_list() or {}; men = []; obj_ = {}
    for j, bj in A.ctx.bots.items():
        if j == i or bj.get("kind") != 2 or A.crew.team(j) != t or bj.get("veh") not in (None, "0x00000000", "0"): continue
        pl = A.ctx.plan.get(j) or {}; c = cps.get(pl.get("cp")) if pl.get("cp") else None
        if c is None or math.hypot(c[0] - bj["x"], c[1] - bj["z"]) < HELI_PICK_FAR_M: continue
        if HELIWAIT_ON and pl.get("state") in RIDE_BUSY: continue   # s8t429
        men.append((bj["x"], bj["z"])); obj_[(bj["x"], bj["z"])] = c
    best = None; hx, hz = st["home"]; sk_ = st.get("pick_skip") or {}
    for mx, mz in men:
        grp = [(a, b) for a, b in men if math.hypot(a - mx, b - mz) < HELI_PICK_R]
        if len(grp) < (nmin or HELI_PICK_MIN): continue
        cx, cz = sum(a for a, _ in grp) / len(grp), sum(b for _, b in grp) / len(grp)
        if math.hypot(cx - hx, cz - hz) < 250.0: continue
        key = (round(cx / 50.0), round(cz / 50.0))
        if now - sk_.get(key, -1e9) < HELI_PICK_SKIP_S: continue
        sc = -100.0 * len(grp) + 0.2 * math.hypot(cx - x, cz - z)
        if best is None or sc < best[0]:
            best = (sc, cx, cz, len(grp), key)
            if HELIWAIT_ON: lx_, lz_ = lead_pos([(a, b, obj_[(a, b)]) for a, b in grp], math.hypot(cx - x, cz - z)); best = (sc, lx_, lz_, len(grp), key)   # s8t429: ahead of them
    if best is None: return None
    p_ = lz_pick3(A, t, best[1], best[2], x, z, now, (0.0, 25.0, 45.0, 70.0))
    if p_ is None: st.setdefault("pick_skip", {})[best[4]] = now; A.ctx.inc("heli_pick_noclear"); return None
    return (p_[0], p_[1], f"{best[3]} men", best[4])

RIDE_BUSY = ("FIGHT", "UNDERFIRE", "BOARD", "REPAIR", "HEALGO", "MINE", "DISARM", "VEXP", "BREACH")   # s8t429: men who are not fetched / ordered aboard
def lead_pos(men, d):
    """s8t429 HELIWAIT PICK_LEAD -> (x, z): where walking men [(x, z, objective)] will be when a helicopter d metres away has landed (2.5 m/s of way made good
    toward their objective, 90 m at most, never past it)"""
    n = len(men); cx, cz = sum(q[0] for q in men) / n, sum(q[1] for q in men) / n; ox, oz = sum(q[2][0] for q in men) / n, sum(q[2][1] for q in men) / n
    r = math.hypot(ox - cx, oz - cz) or 1.0; k = min(90.0, 2.5 * (d / 24.0 + 14.0), max(0.0, r - 150.0)); return cx + (ox - cx) / r * k, cz + (oz - cz) / r * k

def pick_steer(A, i, W, st, t, x, z, now):
    """s8t429 HELIWAIT (4): the landing spot of a group pick-up follows the men; nobody left there -> dropped (another spot at once)"""
    pk = st["pick"]
    if not HELIWAIT_ON or pk[3] == "call" or now - st.get("pks_t", -1e9) < 5.0: return
    st["pks_t"] = now; d = math.hypot(pk[0] - x, pk[1] - z)
    if d < 110.0: return   # on final
    cps = A.crew.cp_list() or {}; men = []
    for j, bj in A.ctx.bots.items():
        if j == i or bj.get("kind") != 2 or A.crew.team(j) != t or bj.get("veh") not in (None, "0x00000000", "0") or math.hypot(bj["x"] - pk[0], bj["z"] - pk[1]) > 170.0: continue
        pl = A.ctx.plan.get(j) or {}; c = cps.get(pl.get("cp")) if pl.get("cp") else None
        if c is None or pl.get("state") in RIDE_BUSY or math.hypot(c[0] - bj["x"], c[1] - bj["z"]) < HELI_RIDE_MIN_M: continue
        men.append((bj["x"], bj["z"], c))
    if not men:
        st.setdefault("pick_skip", {})[pk[3]] = now; st["pick"] = None; st["pick_t"] = -1e9; A.ctx.inc("heli_pick_gone"); return
    lx, lz = lead_pos(men, d)
    if math.hypot(lx - pk[0], lz - pk[1]) < 50.0: return
    p_ = lz_pick3(A, t, lx, lz, x, z, now, (0.0, 25.0, 45.0, 70.0))
    if p_ is not None and math.hypot(p_[0] - pk[0], p_[1] - pk[1]) > 25.0: st["pick"] = (p_[0], p_[1], f"{len(men)} men", pk[3]); A.ctx.inc("heli_pick_steer")

def order_riders(A, i, W, st, now):
    """s8t429 HELIWAIT (2): a helicopter standing with free seats orders the nearest men on foot with a far objective aboard (once each 25 s)"""
    if not HELIWAIT_ON or now - st.get("ord_t", -1e9) < 3.0: return
    st["ord_t"] = now; seats = [q for q in (A.crew.seats(W) or [])[1:] if q.get("role") == "passenger"]
    if not seats: return
    claims = sum(1 for p in A.ctx.plan.values() if p and p.get("state") == "BOARD" and p.get("root") == W["root"])
    free = len(A.crew.seats(W)) - len(W.get("crew") or []) - len(W.get("pcrew") or []) - claims
    if free <= 0: return
    cps = A.crew.cp_list() or {}; out = []; od_ = st.setdefault("ord", {}); cmd = getattr(A.ctx, "cmd", None)
    for j, bj in A.ctx.bots.items():
        if j == i or bj.get("kind") != 2 or A.crew.team(j) != st["team"] or bj.get("veh") not in (None, "0x00000000", "0") or now - od_.get(j, -1e9) < 25.0: continue
        d = math.hypot(bj["x"] - W["x"], bj["z"] - W["z"])
        if d > HELI_ORDER_M or abs((bj.get("y") or W["y"]) - W["y"]) > 6.0: continue   # (a rooftop pad: nobody from the street)
        pl = A.ctx.plan.get(j) or {}; c = cps.get(pl.get("cp")) if pl.get("cp") else None
        if pl.get("state") in RIDE_BUSY or c is None or math.hypot(c[0] - bj["x"], c[1] - bj["z"]) < HELI_RIDE_MIN_M: continue
        if cmd is not None and hasattr(cmd, "ordered") and cmd.ordered(j, now): continue   # the player's men come with the player
        out.append((d, j, pl.get("cp")))
    if not out: return
    from . import crew as _cm
    out.sort(); got = []
    for d, j, cp_ in out[:free]:
        od_[j] = now
        try:
            if cmd is not None and A.ctx.plan.get(j): cmd.release(j)
            A.ctx.plan[j] = dict(state="BOARD", root=W["root"], seat="passenger", t0=now, tries=0, tu=0.0, path=None, goal=None, vpos=(W["x"], W["z"]), back=_cm.BOARD_REAR_M, tu_wall=1e18, why="helicopter takes men")
            if cp_: A.__dict__.setdefault("_hdest", {})[j] = cp_
            got.append(j); A.ctx.inc("heli_order_rider")
        except Exception as e_: A.ctx.inc("heli_order_exc"); A.ctx.log(f"HELI order exception {e_!r}")
    if got: A.ctx.log(f"HELI bot{i} {W['name']}: men {got} ({out[0][0]:.0f} m and on) ordered aboard, {free} seats free")

def person_in(A, W):
    return "H" in (W.get("crew") or []) or bool(W.get("pcrew"))

def h_wait(A, i, W, st, coming, full, now):
    """s8t429 HELIWAIT (1) -> True while a helicopter with a person aboard keeps standing for the men who come with him"""
    if not HELIWAIT_ON: return False
    if not person_in(A, W): st.pop("h_in", None); return False
    if st.get("h_in") is None: st["h_in"] = now; st["gw_last"] = now; A.ctx.inc("heli_h_in"); A.ctx.log(f"HELI bot{i} {W['name']}: a person got in - waits {HELI_H_HOLD_S:.0f} s for his men (crew {W.get('crew')})")
    w_ = now - st["h_in"]
    if full or st.get("h_stays"): return False
    return w_ < HELI_H_HOLD_S or (coming > 0 and w_ < HELI_H_MAX_S)

def station_spot(A, i, W, t, x, z, st, now):
    """s8t429 HELIWAIT (3) -> where men need a ride: two or more together, else one man"""
    return pick_spot(A, i, t, x, z, st, now) or pick_spot(A, i, t, x, z, st, now, 1)

def target_cp(A, t, x, z, now):
    pts = A.drop_points(t, now)
    if pts: nm, c, _ = pts[0]; return nm, c[0], c[1]
    cpd = A.crew.cp_list() or {}; own = A.crew.cps.owner if getattr(A.crew, "cps", None) is not None else {}
    cand = [(math.hypot(c[0] - x, c[1] - z), nm, c) for nm, c in cpd.items() if own.get(nm) != t]
    if not cand: return None
    _, nm, c = min(cand, key=lambda q: q[0]); return nm, c[0], c[1]

def riders_near(A, i, W, t):
    """s8t423 HELIRIDE: own bots on foot within HELI_RIDERS_M of helicopter W whose objective is HELI_RIDE_MIN_M or more away"""
    cps = A.crew.cp_list() or {}; n = 0
    for j, bj in A.ctx.bots.items():
        if j == i or bj.get("kind") != 2 or A.crew.team(j) != t or bj.get("veh") not in (None, "0x00000000", "0"): continue
        if math.hypot(bj["x"] - W["x"], bj["z"] - W["z"]) > HELI_RIDERS_M: continue
        pl = A.ctx.plan.get(j) or {}; c = cps.get(pl.get("cp")) if pl.get("cp") else None
        if c is None or math.hypot(c[0] - bj["x"], c[1] - bj["z"]) < HELI_RIDE_MIN_M: continue
        n += 1
    return n

def riders_hold(A, i, W, st, crew, waited, now):
    """s8t423 HELIRIDE -> True while men aboard should wait for more (riders near, under the wait cap)"""
    if not (HELIRIDE_ON and crew): return False
    if waited >= (HELI_RIDERS_H_S if "H" in crew else HELI_RIDERS_WAIT_S): return False
    n = riders_near(A, i, W, st["team"])
    if n: A.ctx.inc("heli_riders_wait"); _log_every(A, st, "rw_log", f"HELI bot{i} {W['name']} waits for more men: {len(crew)} aboard, {n} on foot within {HELI_RIDERS_M:.0f} m, waited {waited:.0f} s", now)
    return n > 0

def dest_cp(A, i, W, t, x, z, now):
    """s8t423 HELIRIDE -> (name, x, z): the objective most of the bots aboard go to (nearest on a tie), else target_cp"""
    if HELIRIDE_ON:
        cps = A.crew.cp_list() or {}; cnt = {}
        for j in pax_of(A, i, W):
            if j == "H": continue
            c_ = (A.ctx.plan.get(j) or {}).get("cp") or (A.__dict__.get("_hdest") or {}).get(j)
            if c_ in cps: cnt[c_] = cnt.get(c_, 0) + 1
        if cnt:
            nm = min(cnt, key=lambda k: (-cnt[k], math.hypot(cps[k][0] - x, cps[k][1] - z)))
            return nm, cps[nm][0], cps[nm][1]
    return target_cp(A, t, x, z, now)

def call_mod(A):
    """s8t423 HELICALL: Eve of Destruction / Desert Combat only (USER)"""
    m = str((A.__dict__.get("_cmod") if "_cmod" in A.__dict__ else getattr(A.ctx, "modname", "")) or "").lower()
    return m.startswith("eod") or m == "dc" or m.startswith("dc_") or m.startswith("desertcombat") or m.startswith("desert_combat")

def _who(who):
    return "the player" if who == "H" else f"bot{who}"

def call_pos(A, who):
    """the caller's position (x, z) now, or None (dead / gone / in a vehicle that is not a helicopter waiting for him)"""
    if who == "H":
        p = getattr(A.ctx, "human_pos", None)
        return (p[0], p[2]) if p else None
    b = A.ctx.bots.get(who)
    if not b or (getattr(A.ctx, "health", None) is not None and A.ctx.health.dead(who)): return None
    if b.get("veh") not in (None, "0x00000000", "0"): return None
    return b["x"], b["z"]

def call(A, t, x, z, who, now, why, bot=False):
    """s8t423 HELICALL: the nearest free own unarmed helicopter with a bot pilot takes the pickup call of `who` at (x, z) -> (pilot, m) or None"""
    if not (HELI_ON and HELI3_ON and HELICALL_ON) or not call_mod(A): return None
    best = None; veh = A.veh
    for j, st in A.st.items():
        if not st.get("heli") or st.get("team") != t or st.get("call") is not None: continue
        if any(s_.get("call_who") == who for s_ in A.st.values() if s_.get("heli") and s_.get("call") is not None): return None   # already called
        W = veh.v.get(st["root"])
        if W is None or not veh.alive(W) or A.crew.burning(W) or A.crew.driver_of(W) != j: continue
        if A.has_guns(W) or gunners_of(A, j, W) or pax_of(A, j, W): continue
        if not any(q.get("role") == "passenger" for q in (A.crew.seats(W) or [])[1:]): continue
        ph = st.get("phase")
        if ph == "board":
            if bot and now - st.get("gw_t0", now) < HELI_CALL_IDLE_S: continue
        elif ph != "mission" or (bot and st.get("pick") is not None): continue
        d = math.hypot(W["x"] - x, W["z"] - z)
        if d > HELI_CALL_M: continue
        if best is None or d < best[0]: best = (d, j, st, W)
    if best is None: return None
    d, j, st, W = best
    st["call"] = dict(x=x, z=z, who=who, t0=now, why=why); st["call_who"] = who; st["pick"] = None; st.pop("call_lz_t", None)
    A.ctx.inc("heli_call"); A.ctx.inc("heli_call_" + ("player" if who == "H" else "bot"))
    A.ctx.log(f"HELICALL bot{j} {W['name']} takes the pickup call of {_who(who)} at ({x:.0f},{z:.0f}), {d:.0f} m away ({why})")
    return j, d

def call_drop(A, i, W, st, why, now):
    cl = st.get("call") or {}; st["call"] = None; st["call_who"] = None
    if st.get("pick") and st["pick"][3] == "call": st["pick"] = None
    A.ctx.inc("heli_call_drop"); A.ctx.log(f"HELICALL bot{i} {W['name']}: the call of {_who(cl.get('who'))} dropped - {why}")

def call_steer(A, i, W, st, t, x, z, now):
    """s8t423 HELICALL: keep the landing spot by the caller (st['pick'] with key 'call')"""
    cl = st["call"]
    if now - cl["t0"] > HELI_CALL_KEEP_S: return call_drop(A, i, W, st, f"not picked up in {HELI_CALL_KEEP_S:.0f} s", now)
    p = call_pos(A, cl["who"])
    if p is None: return call_drop(A, i, W, st, "the caller is gone / in a vehicle", now)
    pk = st.get("pick")
    if pk is None or pk[3] != "call" or (math.hypot(pk[0] - p[0], pk[1] - p[1]) > HELI_CALL_MOVE_M + 70.0 and now - st.get("call_lz_t", -1e9) > 8.0):
        st["call_lz_t"] = now
        p0_ = p
        if HELIWAIT_ON and cl["who"] != "H":   # s8t429 PICK_LEAD: a bot caller walks on toward his objective
            c_ = (A.crew.cp_list() or {}).get((A.ctx.plan.get(cl["who"]) or {}).get("cp")); dc_ = math.hypot(p[0] - x, p[1] - z)
            if c_ is not None and dc_ > 120.0: p = lead_pos([(p[0], p[1], c_)], dc_)
        q = lz_pick3(A, t, p[0], p[1], x, z, now, (0.0, 25.0, 45.0, 70.0)) or lz_pick(A, p0_[0], p0_[1], x, z, rings=(0.0, 25.0, 50.0, 80.0))
        p = p0_
        if q is None: return call_drop(A, i, W, st, "no clear landing spot by him", now)
        st["pick"] = (q[0], q[1], f"radio call of {_who(cl['who'])}", "call")
        A.ctx.log(f"HELICALL bot{i} {W['name']}: lands for {_who(cl['who'])} at ({q[0]:.0f},{q[1]:.0f}), {math.hypot(q[0] - p[0], q[1] - p[1]):.0f} m from him, {math.hypot(q[0] - x, q[1] - z):.0f} m away")

def call_order(A, i, W, st, now):
    """s8t423 HELICALL: a landed helicopter orders its bot caller aboard (a BOARD plan to its passenger seat)"""
    cl = st.get("call") or {}; j = cl.get("who")
    if j in (None, "H") or now - st.get("call_ord_t", -1e9) < 6.0: return
    b = A.ctx.bots.get(j); p = A.ctx.plan.get(j) or {}
    if not b or b.get("veh") not in (None, "0x00000000", "0") or (p.get("state") == "BOARD" and p.get("root") == W["root"]): return
    if math.hypot(b["x"] - W["x"], b["z"] - W["z"]) > HELI_RIDERS_M + 40.0: return
    st["call_ord_t"] = now
    try:
        from . import crew as _cm
        A.ctx.plan[j] = dict(state="BOARD", root=W["root"], seat="passenger", t0=now, tries=0, tu=0.0, path=None, goal=None, vpos=(W["x"], W["z"]), back=_cm.BOARD_REAR_M, tu_wall=1e18, why="helicopter pickup call")
        if p.get("cp"): A.__dict__.setdefault("_hdest", {})[j] = p.get("cp")
        A.ctx.inc("heli_call_order"); A.ctx.log(f"HELICALL bot{i} {W['name']}: bot{j} (the caller) ordered aboard, {math.hypot(b['x'] - W['x'], b['z'] - W['z']):.0f} m")
    except Exception as e_: A.ctx.inc("heli_call_order_exc"); A.ctx.log(f"HELICALL order exception {e_!r}")

def calls_tick(A, now):
    """s8t423 HELICALL once per air tick: pickup calls heard on the radio (bots / other players; the local player's goes through cmdsupport) and
    the bots' own calls"""
    if not (HELI_ON and HELI3_ON and HELICALL_ON) or not call_mod(A): return
    if not any(s_.get("heli") for s_ in A.st.values()): return
    rd_ = getattr(A.ctx, "radio", None)
    if rd_ is not None:
        t0_ = A.__dict__.get("_hc_t"); mx_ = t0_ if t0_ is not None else now
        for h_ in list(rd_.heard):
            th, j, name, fl = h_
            if t0_ is None or th <= t0_: continue
            mx_ = max(mx_, th)
            if name != "pickup" or j in (None, "H") or j in A.__dict__.get("_hc_self", {}): continue
            p = call_pos(A, j)
            if p is None: continue
            tj = A.crew.team(j)
            if tj is not None and call(A, tj, p[0], p[1], j, now, "radio PICKUP") is None: A.ctx.inc("heli_call_none")
        A._hc_t = mx_
    hs_ = A.__dict__.setdefault("_hc_self", {})
    for k_ in [k for k, v in hs_.items() if now - v > 60.0]: hs_.pop(k_, None)
    bt_ = A.__dict__.setdefault("_hc_bot", {}); cps = A.crew.cp_list() or {}
    for t in sorted({s_.get("team") for s_ in A.st.values() if s_.get("heli")} - {None}):
        if now - bt_.get(t, -1e9) < HELI_CALL_BOT_EVERY_S: continue
        bt_[t] = now
        free_ = []
        for j, s_ in A.st.items():
            if not s_.get("heli") or s_.get("team") != t or s_.get("call") is not None: continue
            W = A.veh.v.get(s_["root"])
            if W is None or A.has_guns(W) or pax_of(A, j, W) or gunners_of(A, j, W): continue
            if (s_.get("phase") == "board" and now - s_.get("gw_t0", now) >= HELI_CALL_IDLE_S) or (s_.get("phase") == "mission" and s_.get("pick") is None): free_.append(W)
        if not free_: continue
        best = None
        for j, bj in A.ctx.bots.items():
            if bj.get("kind") != 2 or A.crew.team(j) != t or bj.get("veh") not in (None, "0x00000000", "0"): continue
            pl = A.ctx.plan.get(j) or {}
            if pl.get("state") in ("FIGHT", "UNDERFIRE", "BOARD", "REPAIR", "HEALGO", "MINE", "DISARM"): continue
            c = cps.get(pl.get("cp")) if pl.get("cp") else None
            if c is None: continue
            dc = math.hypot(c[0] - bj["x"], c[1] - bj["z"])
            if dc < HELI_CALL_BOT_M or min(math.hypot(W["x"] - bj["x"], W["z"] - bj["z"]) for W in free_) < HELI_CALL_GAP_M: continue
            if best is None or dc > best[0]: best = (dc, j, bj)
        if best is None: continue
        dc, j, bj = best
        if call(A, t, bj["x"], bj["z"], j, now, f"bot call, objective {dc:.0f} m away", bot=True) is not None:
            hs_[j] = now
            if rd_ is not None: rd_.say(j, "pickup", now, why="helicopter pickup", urgent=True)

def wait_done(A, i, W, st, now):
    crew = [c for c in (W.get("crew") or []) if c != i]
    st.setdefault("gw_t0", now)
    if HELICALL_ON and st.get("call") is not None and not crew: return "radio call"   # s8t423 HELICALL
    coming = sum(1 for j, p in A.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"]
                 and now - max(p.get("t0", 0.0), p.get("mv_t", 0.0) or 0.0) < 20.0)
    if coming: st["gw_last"] = now
    waited = now - st["gw_t0"]; idle = now - st.get("gw_last", st["gw_t0"]); ns_ = max(0, len(A.crew.seats(W)) - 1)
    armed = A.has_guns(W)
    if HELIWAIT_ON:   # s8t429 HELIWAIT
        if h_wait(A, i, W, st, coming, len(crew) + len(W.get("pcrew") or []) >= ns_, now): return None
        order_riders(A, i, W, st, now)
        if st.get("h_in") is not None: waited = now - st["h_in"]
    if crew and len(crew) >= ns_: return "full"
    if riders_hold(A, i, W, st, crew, waited, now): return None   # s8t423 HELIRIDE: more men near
    if crew and idle > HELI_IDLE_S: return "nobody else coming"
    if crew and waited > HELI_WAIT_S: return f"{HELI_WAIT_S:.0f} s limit"
    if not crew and armed and idle > HELI_IDLE_S: return "armed, nobody coming"
    if HELIWAIT_ON and not crew and not armed:
        if waited > HELI_STATION_S and not coming and now - st.get("pick_t", -1e9) > HELI_PICK_EVERY_S:
            st["pick_t"] = now; pk = station_spot(A, i, W, st["team"], W["x"], W["z"], st, now)
            if pk is not None:
                st["pick"] = pk; A.ctx.inc("heli_station"); A.ctx.log(f"HELI bot{i} {W['name']}: nobody here - flies to {pk[2]} who need a ride at ({pk[0]:.0f},{pk[1]:.0f}), {math.hypot(pk[0] - W['x'], pk[1] - W['z']):.0f} m away")
                return "men need a ride elsewhere"
        return "empty" if waited > HELI_EMPTY2_S else None
    if not crew and not armed and waited > HELI_EMPTY_S: return "empty"
    return None

def gun_target(A, t, x, y, z, hd, now):
    """s8t429 GUNRUN -> dict(name, key, kind, pt, t0) of the cheapest known enemy for the next pass, or None"""
    from . import air as _air
    own = [(bj["x"], bj["z"]) for j, bj in A.ctx.bots.items() if bj.get("x") is not None and A.crew.team(j) == t]; hp_ = getattr(A.ctx, "human_pos", None)
    if hp_ and t == getattr(A.ctx, "human_team", t): own.append((hp_[0], hp_[2]))
    best = None
    for ex, ez, kind, key, at in A.crew.known_enemies(t, now, _air.STRAFE_AGE_S):
        d = math.hypot(ex - x, ez - z)
        if d > GR_PICK_M: continue
        if kind == "vehicle":
            v = A.veh.v.get(key) or {}
            if at or v.get("vtype") in _air.PLANE_TYPES or not A.veh.alive(v) or not (v.get("crew") or v.get("pcrew")): continue   # no tanks, no empty ones
        turn = abs((math.degrees(math.atan2(ex - x, ez - z)) - hd + 180.0) % 360.0 - 180.0)
        c = max(0.0, GR_NEAR_M - d) * 1.2 + max(0.0, d - 110.0) * 0.5 + turn * 0.6
        if best is not None and c >= best[0]: continue
        if any(math.hypot(ex - px, ez - pz) < GR_FRIEND_M for px, pz in own): A.ctx.inc("heli_gr_friend"); continue
        pt = A.strafe_xyz(t, key, kind)
        if pt is None: continue
        if any(A.ground_h(x + (ex - x) * f_, z + (ez - z) * f_) > y + (pt[1] - y) * f_ + 0.5 for f_ in (0.35, 0.55, 0.7, 0.82, 0.92)):   # a hill in between
            c += 60.0
            if best is not None and c >= best[0]: continue
        best = (c, dict(name=(A.veh.v.get(key) or {}).get("name") if kind == "vehicle" else f"soldier {key}", key=key, kind=kind, pt=pt, t0=now), d, turn)
    if best is None: return None
    best[1]["d0"], best[1]["turn"] = best[2], best[3]; return best[1]

def gun_run(A, i, b, W, st, t, x, y, z, hd, now):
    """s8t429 GUNRUN (rules at GUNRUN_ON) -> True (flown) or None (nobody near: the old far-target / patrol rules)"""
    gr = st.setdefault("gr", dict(tgt=None, past=None, n=0)); sf = gr["tgt"]
    if sf is not None:
        pt = A.strafe_point(sf, t, now); d = math.hypot(pt[0] - x, pt[2] - z)
        if sf.get("known"): sf["seen"] = now
        dead = sf["kind"] == "vehicle" and (A.veh.v.get(sf["key"]) is None or not A.veh.alive(A.veh.v[sf["key"]]))
        if dead or d < GR_BREAK_M or now - sf["t0"] > GR_RUN_S or now - sf.get("seen", sf["t0"]) > 3.0:
            gr["tgt"] = sf = None; gr["past"] = now
            gr["hd"] = hd; A.ctx.inc("heli_gr_pass")
    ga = b.get("gammo")
    if ga is not None and ga == 0: gr.setdefault("dry", now)
    else: gr.pop("dry", None)
    dry_ = "dry" in gr and now - gr["dry"] < GR_RELOAD_S
    if sf is None:
        nx = gun_target(A, t, x, y, z, hd, now)
        if nx is None: gr["past"] = None; return None
        if dry_ or (gr["past"] is not None and nx["d0"] < GR_PAST_M and now - gr["past"] < GR_PAST_S):
            if dry_:   # the magazine is empty: round the target until it is reloaded
                a_ = math.atan2(x - nx["pt"][0], z - nx["pt"][2]) + 0.9; g_ = (nx["pt"][0] + math.sin(a_) * 120.0, nx["pt"][2] + math.cos(a_) * 120.0); st["why"] = "circles while reloading"; A.ctx.inc("heli_gr_dry")
            else: h_ = math.radians(gr.get("hd", hd)); g_ = (x + math.sin(h_) * 150.0, z + math.cos(h_) * 150.0); st["why"] = "past the target"
            send(A, i, st, (g_[0], A.ground_h(g_[0], g_[1]) + HELI_CRUISE_H, g_[1]), GR_SPD + 2.0, HELI_ATK_H, 0, now=now); return True
        gr.update(tgt=nx, past=None, n=gr["n"] + 1); sf = nx; pt = nx["pt"]; A.ctx.inc("heli_gr_run"); st["atk"] = None
        A.ctx.log(f"HELI bot{i} {W['name']} gun run {gr['n']} on {sf['name']} ({sf['kind']}) at ({pt[0]:.0f},{pt[2]:.0f}), {sf['d0']:.0f} m, turn {sf['turn']:.0f} deg")
    ws = (A.crew.seats(W) or [{}])[0].get("weapons") or []; mv = next((w.get("velocity") for w in ws if w.get("fire_slot") not in (None, 23) and w.get("velocity")), None) or 200.0
    st["why"] = f"gun run on {sf['name']}"
    send(A, i, st, pt, GR_SPD, HELI_ATK_H, 4 | 16 | (int(min(2550.0, mv) / 10.0) << 8), HELI_TILT, sf["key"] if sf["kind"] == "vehicle" else "0", now); return True

def _log_every(A, st, key, s, now, every=10.0):
    if now - st.get(key, -1e9) >= every: st[key] = now; A.ctx.log(s)

def pilot(A, i, b, W, now):
    """one brain tick for the pilot of helicopter W -> True (handled)"""
    tpl = (W.get("name") or "").lower(); st = A.st.get(i)
    if st is None or st["root"] != W["root"]:
        if st is not None: A.end_sortie(st, "new helicopter", now)
        A.nsort += 1
        st = A.st[i] = dict(i=i, root=W["root"], tpl=tpl, vt=W.get("vtype"), team=A.crew.team(i), t0=now, phase="board", why="board", n=A.nsort,
                             p0=(W["x"], W["y"], W["z"]), sg0=tuple(hsigns(A, tpl)), takeoff=None, dives=[], fights=0, rearms=[], heli=True, pf_done=True,
                             home=(W["x"], W["z"]), legs=0, minh=None, wp=0, fight_t=None)
        h0_ = (W.get("y") or 0.0) - A.ground_h(W["x"], W["z"])
        A.ctx.inc("heli_start")
        A.ctx.log(f"HELI sortie {st['n']} START bot{i} {W['name']} team {st['team']} at ({W['x']:.0f},{W['y']:.1f},{W['z']:.0f}) h {h0_:.1f} signs {hsigns(A, tpl)}"
                  f" seats {len(A.crew.seats(W))} armed {A.has_guns(W)}")
        if h0_ > 8.0: st["phase"] = "mission"; st["takeoff"] = 0.0; A.ctx.inc("heli_start_airborne")
    if now - A.repq.get(i, -1e9) > REP_EVERY_S: A.repq[i] = now; A.ctx.send(f"flyrep {i}")
    r = A.rep.get(i) if (A.rep.get(i) or {}).get("t", 0) > now - 1.5 and not (A.rep.get(i) or {}).get("off") else None
    x, y, z = (r["x"], r["y"], r["z"]) if r else (W["x"], W["y"], W["z"])
    gx = A.ground_h(x, z); h = r["h"] if r else y - gx
    st["pos"] = (x, y, z)   # s8t421 HELI3: the obstacle look-ahead starts here (send)
    t = st["team"]; ph = st["phase"]
    landed = bool(r and r.get("m") == 6 and r.get("ph") == 4)
    # ---- damage: land at once (bail only high up with a parachute)
    fr = A.frac(b, W); cr = A.crit(W)
    if fr is not None and fr <= cr + 1e-3 and ph in ("lift", "mission", "unload_wait") and h > 4.0:
        ks_ = getattr(A.ctx, "kitsel", None)
        if h > HELI_BAIL_H and ks_ is not None and ks_.can_chute(i) is not False:
            A.ctx.inc("heli_bail"); return A._bail(i, b, W, st, h, x, z, f"helicopter burning hp {fr:.2f} <= {cr:.2f} at h {h:.0f} m", now)
        lz = lz_pick(A, x, z, x, z, rings=(0.0, 25.0, 50.0)) or (x, z, 0.0)
        st["phase"] = ph = "emerg"; st["emerg"] = (lz[0], lz[1]); st["why"] = "burning: land now"; A.ctx.inc("heli_emerg")
        A.ctx.log(f"HELI bot{i} {W['name']}: burning hp {fr:.2f} <= {cr:.2f} at h {h:.0f} m - lands at ({lz[0]:.0f},{lz[1]:.0f}), everyone out")
    if ph == "emerg":
        ex, ez = st["emerg"]
        send(A, i, st, (ex, A.ground_h(ex, ez) + 10.0, ez), 15.0, 8.0, 1, now=now)
        if landed or (h < 3.0 and (W.get("speed") or 0.0) < 2.0): st["phase"] = "out"; st["out_t"] = now
        return True
    if ph == "out":
        if now - st.get("use_t", -1e9) > 1.2: st["use_t"] = now; A.ctx.send(f"use {i}")
        return True
    if ph == "bail":
        if now - A.para.get(i, {}).get("use_t", now) > 1.2: A.para.setdefault(i, {})["use_t"] = now; A.ctx.send(f"use {i}")
        return True
    if ph == "failed": return True
    # ---- board: wait for men
    if ph == "board":
        go = wait_done(A, i, W, st, now)
        if go == "empty":
            st["phase"] = "out"; st["out_t"] = now; A.crew.refused[W["root"]] = now + HELI_EMPTY_REFUSE_S - 60.0; A.ctx.inc("heli_empty_leave")
            A.ctx.log(f"HELI bot{i} {W['name']}: unarmed, nobody boarded in {now - st['gw_t0']:.0f} s - gets out (helicopter refused {HELI_EMPTY_REFUSE_S:.0f} s)"); return True
        if go is None:
            _log_every(A, st, "gw_log", f"HELI bot{i} {W['name']} waits for men: crew {W.get('crew')} of {len(A.crew.seats(W))} seats, waited {now - st['gw_t0']:.0f} s", now)
            A.nv.hold_ctl(i, now); return True
        st["phase"] = ph = "lift"; st["lift_t"] = now; st["why"] = "lift-off"; A.ctx.inc("heli_go_" + go.split()[0])
        A.ctx.log(f"HELI bot{i} {W['name']} lifts off after {now - st['gw_t0']:.0f} s ({go}): crew {W.get('crew')}, passengers {len(pax_of(A, i, W))}, gunners {len(gunners_of(A, i, W))}")
    # ---- lift: hover over the pad until the DLL is ready (signs known)
    if ph == "lift":
        hx, hz = st["home"]
        if r and r.get("m") == 6 and r.get("ph", 0) >= 2 and h >= 8.0:
            st["takeoff"] = now - st["t0"]; st["phase"] = ph = "mission"; A.ctx.inc("heli_lift_ok")
            if r.get("signs") and all(r["signs"]): hlearn(A, tpl, tuple(int(s) for s in r["signs"]))
            A.ctx.log(f"HELI bot{i} {W['name']} sortie {st['n']}: lift-off ok after {now - st['lift_t']:.1f} s at h {h:.0f} m, signs {r.get('signs')}")
        elif now - st["lift_t"] > HELI_LIFT_FAIL_S:
            st["phase"] = "failed"; A.crew.refused[W["root"]] = now + HELI_REFUSE_S - 60.0; A.ctx.inc("heli_lift_fail")
            A.ctx.log(f"HELI bot{i} {W['name']} sortie {st['n']}: LIFT-OFF FAIL - no 'ready' in {HELI_LIFT_FAIL_S:.0f} s (DLL m {r.get('m') if r else '?'} ph {r.get('ph') if r else '?'}"
                      f" h {h:.1f} signs {r.get('signs') if r else '?'}) - gets out (helicopter refused {HELI_REFUSE_S:.0f} s)")
            A.ctx.send(f"fly {i} 0 0"); A.ctx.send(f"use {i}"); return True
        else:
            send(A, i, st, (hx, A.ground_h(hx, hz) + HELI_LIFT_H, hz), 5.0, 8.0, 2, now=now); return True
    # ---- unload at the landing zone
    if ph == "unload":
        lx, lz_ = st["lz"][0], st["lz"][1]
        send(A, i, st, (lx, A.ground_h(lx, lz_) + 10.0, lz_), 10.0, 10.0, 9 if st.get("hurry") else 1, now=now)   # s8t424 HELIHURRY: the same landing
        px_ = pax_of(A, i, W)
        if not px_ or now - st["unl_t"] > (HELI_H_UNLOAD_S if "H" in px_ else HELI_UNLOAD_S):
            if "H" in px_: st["h_stays"] = True; A.ctx.log(f"HELI bot{i} {W['name']}: the human stayed aboard at {st['lz'][2]} - he rides along as crew this sortie")
            A.ctx.inc("heli_unload_done" if not px_ else "heli_unload_timeout"); st["legs"] += 1
            A.ctx.log(f"HELI bot{i} {W['name']} unload at {st['lz'][2]} done after {now - st['unl_t']:.0f} s ({st.get('unl_n', 0) - len(px_)} of {st.get('unl_n', 0)} out)")
            st["phase"] = "mission"; st["lz"] = None; st["lz_wps"] = []
        return True
    # ---- s8t421 HELI3 PICK-UP: landed by men on foot, waiting for them
    if ph == "pickup":
        pk = st["pick"]; send(A, i, st, (pk[0], A.ground_h(pk[0], pk[1]) + 10.0, pk[1]), 10.0, 10.0, 1, now=now)
        coming = sum(1 for j, p in A.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"]
                     and now - max(p.get("t0", 0.0), p.get("mv_t", 0.0) or 0.0) < 20.0)
        if coming: st["gw_last"] = now
        px_ = pax_of(A, i, W); waited = now - st["gw_t0"]; idle = now - st.get("gw_last", st["gw_t0"]); full_ = len(px_) >= max(1, len(A.crew.seats(W)) - 1 - len(gunners_of(A, i, W)))
        cl_ = st.get("call") if (HELICALL_ON and pk[3] == "call") else None   # s8t423 HELICALL: landed for a caller
        if cl_ is not None: call_order(A, i, W, st, now)
        cin_ = cl_ is not None and cl_.get("who") in (W.get("crew") or [])
        pw_ = HELI_CALL_WAIT_S if (cl_ is not None and not cin_) else (HELI_STATION_WAIT_S if HELIWAIT_ON else HELI_PICK_WAIT_S)
        if HELIWAIT_ON:   # s8t429 HELIWAIT
            if h_wait(A, i, W, st, coming, full_, now): return True
            order_riders(A, i, W, st, now)
        if px_ and not full_ and riders_hold(A, i, W, st, px_, waited, now): return True
        elif px_ and (full_ or idle > HELI_IDLE_S or waited > pw_ or (cin_ and idle > 4.0)):
            if cl_ is not None: A.ctx.inc("heli_call_done"); A.ctx.log(f"HELICALL bot{i} {W['name']}: {_who(cl_.get('who'))} " + ("aboard" if cin_ else "not aboard") + f" - {len(px_)} men"); st["call"] = None; st["call_who"] = None
            st["phase"] = ph = "mission"; st["pick"] = None; st["lz"] = None; A.ctx.inc("heli_pick_go")
            A.ctx.log(f"HELI bot{i} {W['name']} picked up {len(px_)} men at ({pk[0]:.0f},{pk[1]:.0f}) after {waited:.0f} s - flies them to their objective")
        elif not px_ and waited > pw_ and idle > HELI_IDLE_S:
            if cl_ is not None: call_drop(A, i, W, st, f"he did not board in {waited:.0f} s", now)
            st.setdefault("pick_skip", {})[pk[3]] = now; st["phase"] = ph = "mission"; st["pick"] = None; A.ctx.inc("heli_pick_none")
            A.ctx.log(f"HELI bot{i} {W['name']}: nobody boarded at ({pk[0]:.0f},{pk[1]:.0f}) in {waited:.0f} s - spot skipped {HELI_PICK_SKIP_S:.0f} s")
        else:
            _log_every(A, st, "pk_log", f"HELI bot{i} {W['name']} waits at the pick-up ({pk[0]:.0f},{pk[1]:.0f}): aboard {len(px_)}, coming {coming}, waited {waited:.0f} s", now)
            return True
    # ---- mission
    px_ = pax_of(A, i, W)
    if px_:
        lz = st.get("lz")
        keep_ = HELI3_ON and lz is not None and (math.hypot(lz[0] - x, lz[1] - z) < HELI_LZ_KEEP_M or bool(st.get("lz_wps")))   # s8t421: a landing under way keeps its zone; s8t423 FLANKLZ: + while flying round the point
        if not keep_ and (lz is None or now - st.get("lz_t", -1e9) > HELI_LZ_REPICK_S):
            tc_ = dest_cp(A, i, W, t, x, z, now)   # s8t423 HELIRIDE: their own objective first
            if tc_ is not None:
                if HELI3_ON:
                    ax_ = lz_axis(A, t, tc_[0], tc_[1], tc_[2], now, st.get("home")); ecp_ = enemy_cps(A, t, tc_[0]) if ax_ is not None else None   # s8t423 FLANKLZ
                    p_ = lz_pick3(A, t, tc_[1], tc_[2], x, z, now, lz_rings(A, t, tc_[0], tc_[1], tc_[2], now), ax_, ecp_) or lz_pick3(A, t, tc_[1], tc_[2], x, z, now, (140.0, 180.0, 220.0, 260.0), ax_, ecp_)
                    if p_ is None: A.ctx.inc("heli_lz_noclear"); p_ = lz_pick(A, tc_[1], tc_[2], x, z)
                else: p_ = lz_pick(A, tc_[1], tc_[2], x, z); ax_ = None
                if p_ is not None and (lz is None or lz[2] != tc_[0] or math.hypot(p_[0] - lz[0], p_[1] - lz[1]) > 30.0):
                    st["lz"] = lz = (p_[0], p_[1], tc_[0]); A.ctx.inc("heli_lz")
                    st["lz_wps"] = lz_wps(A, x, z, tc_[1], tc_[2], p_[0], p_[1]) if (ax_ is not None and ax_[2] == "attack") else []   # s8t423 FLANKLZ
                    if ax_ is not None:
                        of_ = lz_off(ax_, tc_[1], tc_[2], p_[0], p_[1]); A.ctx.inc("heli_lz_" + ax_[2]); A.ctx.inc("heli_lz_off_%d" % min(2, int((of_ or 0.0) // 60.0)))
                        A.ctx.log(f"HELI bot{i} {W['name']}: {ax_[2]} landing - {tc_[0]} is held, the zone lies {of_ or 0.0:.0f} deg off the " + ("own side" if ax_[2] == "attack" else "far side from the enemy") + (f", flies round it via {len(st['lz_wps'])} waypoint(s) " + " ".join(f"({a:.0f},{b:.0f})" for a, b in st["lz_wps"]) if st["lz_wps"] else ""))
                    A.ctx.log(f"HELI bot{i} {W['name']}: {len(px_)} men aboard -> landing zone ({p_[0]:.0f},{p_[1]:.0f}) {math.hypot(p_[0] - tc_[1], p_[1] - tc_[2]):.0f} m from {tc_[0]}, ground spread {p_[2]:.1f} m, {math.hypot(p_[0] - x, p_[1] - z):.0f} m away")
            st["lz_t"] = now
        if lz is not None:
            wps_ = st.get("lz_wps") or []   # s8t423 FLANKLZ: round the point first
            while wps_ and (math.hypot(wps_[0][0] - x, wps_[0][1] - z) < 60.0 or math.hypot(lz[0] - x, lz[1] - z) < math.hypot(lz[0] - wps_[0][0], lz[1] - wps_[0][1]) - 20.0):
                wps_.pop(0); A.ctx.inc("heli_flank_wp")
            if wps_:
                st["why"] = f"men to {lz[2]} (round the point)"
                send(A, i, st, (wps_[0][0], A.ground_h(wps_[0][0], wps_[0][1]) + HELI_CRUISE_H, wps_[0][1]), HELI_SPD, HELI_CRUISE_H, 1, now=now); return True
            d = math.hypot(lz[0] - x, lz[1] - z); st["why"] = f"men to {lz[2]}"
            hu_ = hurry(A, i, b, W, st, now, lz, d, f"the landing zone for {lz[2]}")   # s8t424 HELIHURRY
            send(A, i, st, (lz[0], A.ground_h(lz[0], lz[1]) + (HELI_HURRY_H if (hu_ and d < 150.0) else HELI_CRUISE_H), lz[1]), HELI_SPD,
                 HELI_CRUISE_H if d > 250.0 else (HELI_HURRY_H if hu_ else 15.0), 9 if hu_ else 1, now=now)
            if (landed or (HELIRIDE_ON and h < 3.0 and (W.get("speed") or 0.0) < 2.0)) and d < 40.0:   # s8t423 HELIRIDE: + standing on the ground
                st["phase"] = "unload"; st["unl_t"] = now; st["unl_n"] = len(px_); A.ctx.inc("heli_landed_lz")
                A.ctx.log(f"HELI bot{i} {W['name']} landed at the landing zone for {lz[2]} - {len(px_)} men get out")
            return True
    armed = A.has_guns(W) or bool(gunners_of(A, i, W))
    if armed and GUNRUN_ON and A.has_guns(W):   # s8t429 GUNRUN
        try:
            if gun_run(A, i, b, W, st, t, x, y, z, (r or {}).get("hd", W.get("hd") or 0.0), now): return True
        except Exception as e_:
            A.ctx.inc("heli_gr_exc")
            if A.ctx.stats.get("heli_gr_exc", 0) <= 3: A.ctx.log(f"HELI gun run failed {e_!r}")
    if armed:
        if now < st.get("egress_until", 0.0):
            eg = st["egress"]; st["why"] = "egress"
            send(A, i, st, (eg[0], A.ground_h(eg[0], eg[1]) + HELI_CRUISE_H, eg[1]), HELI_SPD, HELI_CRUISE_H, 0, now=now); return True
        sf = st.get("atk")
        if sf is None or now - sf["t0"] > HELI_TGT_S:
            s_ = A.strafe_target(t, x, z, now)
            sf = st["atk"] = (dict(name=s_[0], key=s_[1], kind=s_[2], pt=s_[3], t0=now) if s_ else None)
            if sf: A.ctx.inc("heli_attack"); A.ctx.log(f"HELI bot{i} {W['name']} attacks {sf['name']} ({sf['kind']}) at ({sf['pt'][0]:.0f},{sf['pt'][2]:.0f}), {math.hypot(sf['pt'][0] - x, sf['pt'][2] - z):.0f} m")
        if sf is not None:
            pt = A.strafe_point(sf, t, now); d = math.hypot(pt[0] - x, pt[2] - z)
            if d < HELI_BREAK_M:
                hx, hz = st["home"]; ux, uz = hx - pt[0], hz - pt[2]; n_ = math.hypot(ux, uz) or 1.0
                st["egress"] = (pt[0] + ux / n_ * HELI_EGRESS_M, pt[2] + uz / n_ * HELI_EGRESS_M); st["egress_until"] = now + HELI_EGRESS_S; st["atk"] = None
                A.ctx.inc("heli_egress"); A.ctx.log(f"HELI bot{i} {W['name']}: {sf['name']} {d:.0f} m off - egress"); return True
            st["why"] = f"attack {sf['name']}"
            root_ = sf["key"] if sf["kind"] == "vehicle" else "0"
            send(A, i, st, (pt[0], pt[1], pt[2]), HELI_ATK_SPD, HELI_ATK_H, 4, HELI_TILT, root_, now); return True
        tc_ = target_cp(A, t, x, z, now)
        if tc_ is not None:   # nothing known to hit: hover short of the top attack point, on the home side
            hx, hz = st["home"]; ux, uz = hx - tc_[1], hz - tc_[2]; n_ = math.hypot(ux, uz) or 1.0
            px, pz = tc_[1] + ux / n_ * 220.0, tc_[2] + uz / n_ * 220.0; st["why"] = f"patrol by {tc_[0]}"
            send(A, i, st, (px, A.ground_h(px, pz) + HELI_CRUISE_H + 15.0, pz), HELI_SPD, HELI_CRUISE_H, 2, now=now); return True
    # s8t421 HELI3 PICK-UP: an unarmed empty helicopter fetches men on foot far from their objective (else home)
    if HELI3_ON and not armed:
        if HELICALL_ON and st.get("call") is not None: call_steer(A, i, W, st, t, x, z, now)   # s8t423 HELICALL
        if st.get("pick") is not None: pick_steer(A, i, W, st, t, x, z, now)   # s8t429 HELIWAIT
        pk = st.get("pick")
        if pk is None and now - st.get("pick_t", -1e9) > HELI_PICK_EVERY_S:
            st["pick_t"] = now; pk = station_spot(A, i, W, t, x, z, st, now) if HELIWAIT_ON else pick_spot(A, i, t, x, z, st, now)
            if pk is not None:
                st["pick"] = pk; A.ctx.inc("heli_pick")
                A.ctx.log(f"HELI bot{i} {W['name']}: pick-up for {pk[2]} at ({pk[0]:.0f},{pk[1]:.0f}), {math.hypot(pk[0] - x, pk[1] - z):.0f} m away")
        if pk is not None:
            d = math.hypot(pk[0] - x, pk[1] - z); st["why"] = f"pick-up {pk[2]}"
            hu_ = hurry(A, i, b, W, st, now, pk, d, "the pick-up")   # s8t424 HELIHURRY
            send(A, i, st, (pk[0], A.ground_h(pk[0], pk[1]) + (HELI_HURRY_H if (hu_ and d < 150.0) else HELI_CRUISE_H), pk[1]), HELI_SPD,
                 HELI_CRUISE_H if d > 250.0 else (HELI_HURRY_H if hu_ else 15.0), 9 if hu_ else 1, now=now)
            if (landed or (HELIRIDE_ON and h < 3.0 and (W.get("speed") or 0.0) < 2.0)) and d < 40.0:
                st["phase"] = "pickup"; st["gw_t0"] = now; st.pop("gw_last", None); A.ctx.inc("heli_pick_landed")
                A.ctx.log(f"HELI bot{i} {W['name']} landed for the pick-up at ({pk[0]:.0f},{pk[1]:.0f}) - waits up to {HELI_STATION_WAIT_S if HELIWAIT_ON else HELI_PICK_WAIT_S:.0f} s")
            return True
    # unarmed and empty (or nothing to do): home, land, board again
    hx, hz = st["home"]; d = math.hypot(hx - x, hz - z); st["why"] = "home for men"
    send(A, i, st, (hx, A.ground_h(hx, hz) + HELI_CRUISE_H, hz), HELI_SPD, HELI_CRUISE_H if d > 250.0 else 15.0, 1, now=now)
    if landed and d < 40.0:
        st["phase"] = "board"; st.pop("gw_t0", None); st.pop("gw_last", None); st.pop("h_stays", None); A.ctx.inc("heli_home")
        A.ctx.log(f"HELI bot{i} {W['name']} back on its pad after {st['legs']} leg(s) - waits for men")
    return True

def passenger(A, i, b, W, now):
    """a bot in a helicopter's passenger seat -> True always (no paradrop from a helicopter): out once the helicopter stands on the ground at an
    unload (bot pilot), or 2.5 s after it set down (a player or nobody flies it)"""
    _pax_out(A, i, W, now)
    return True

def gunner_out(A, i, b, W, now):
    """s8t424 HELIGUN: a bot at a transport helicopter's door gun -> True when it gets out now (passenger rules); False = it keeps its gun"""
    if not ride_gun(A, W): return False
    if _pax_out(A, i, W, now): A.ctx.inc("heli_gun_out"); return True
    return False

def _pax_out(A, i, W, now):
    """-> True when the rider i leaves helicopter W now ('use' sent at most every 1.1 s)"""
    drv = A.crew.driver_of(W); st = A.st.get(drv) if drv is not None else None
    h = (W.get("y") or 0.0) - A.ground_h(W["x"], W["z"]); slow = (W.get("speed") or 0.0) < 2.5
    hl = A.__dict__.setdefault("_hl", {})
    fl_ = A.__dict__.setdefault("_hfl", {}); k_ = (i, W["root"])
    if h > 8.0: fl_[k_] = now   # s8t423 HELIRIDE: it has flown with him aboard
    pf_ = HELIRIDE_ON and drv is None and A.crew.person_drives(W)   # a person flies it: out only after a flight (not at the pick-up)
    if st is not None and st.get("heli"):
        out = st.get("phase") in ("unload", "out") and h < HELI_PAX_OUT_H and slow
    elif h < HELI_PAX_OUT_H and slow and (now - fl_.get(k_, -1e9) < 90.0 or not pf_):   # s8t424: flown within 90 s (was: until the first 'use' - a lost 'use' left him aboard)
        hl.setdefault(i, now); out = now - hl[i] > 2.5
    else:
        hl.pop(i, None); out = False
    if out:
        hu = A.__dict__.setdefault("_hpu", {})
        if now - hu.get(i, -1e9) > 1.1:
            hu[i] = now; A.ctx.send(f"use {i}"); A.ctx.inc("heli_pax_out")
    return out
