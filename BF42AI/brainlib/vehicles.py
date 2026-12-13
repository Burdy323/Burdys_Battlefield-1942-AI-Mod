"""v52 (step 6 item 1, USER 2026-11-01): infantry recognise vehicles - see / hear them, fire at them with what can hurt them, take cover
from them. Feed: DLL v102 'vehs cx cz r' (REFERENCE 2.6 / 4.2): one V row per vehicle ROOT (the game's own entry-point sphere query):
  V root name x y z fx fy fz team hp hpmax crew pco PCO teamPco T
Data (offline, tools/vehdata.py, vehicles_<mod>.json): per vehicle template hp / material / vtype / str_type; damage table
(MaterialManager attGroup -> defGroup -> damageMod, Game.rfa damage_system); per hand weapon the direct / splash attack group.
FACTS used: a weapon hurts a vehicle iff damageMod[att][vehicle material] > 0 for its direct or splash group (e.g. Bazooka 226 vs PanzerIV 50
= 10, grenade splash 205 vs 50 = 2.0, mines 232 vs 50 = 100, rifles 219 / SMG 217 vs 50 = 0). Team of an occupied vehicle = its PCO team
(the E code refuses other teams; empty = 0).
DESIGN [D] (numbers chosen, not game facts): POLL_S, sight rules (FOV / view distance = perception's), hearing ENGINE_HEAR_M (engine sound
'Distance Volume' Ramp 80..160 layer, same reading of the 2nd param as perception.py), engage / cover distances, aim height."""
import json, math, os, time
from .core import occupied   # s8t347 (DLL v105s pcrew)
from .core import CTL_MS, aim_hd
POLL_S = 0.5                 # [D] vehicle list refresh
FAKE_PROJ = ("invisible", "music", "rescue_raft")   # [V vehicles_EoD.json] s8t423 FAKE GUNS: seat 'weapons' that are no guns (dropped at load)
VT_PER_POLL = 8              # [D] s8t339: tile requests per poll once the vehicle list is tiled (brainlib/tilequery.py)
MEM_S = 6.0                  # [D] team memory of a vehicle sighting
ENGINE_HEAR_M = 160.0        # [D] PanzerIV engine .ssc 'Distance Volume' Ramp 80..160 (2nd param read as fade-out, like perception.py)
VIS_EVERY_S, VIS_RAYS = 0.5, 12   # [D] vehicle sight rays per pair interval / per tick (v52l: 6 -> 12; s6t6 147 'unseen' waits)
VIS_THREAT_RAYS, THREAT_ALLROUND_M = 8, 50.0   # [D] v59z174: rays per tick for soldiers near enemy armour / all-round sight of armour this close (see senses)
VF_BLIND_S = 6.0   # [D] v52l: a VFIGHT ends after this long without the bot's OWN sight (engine noise kept team memory fresh -> 40 s blind waits)
AIM_UP_M = 1.0               # [D] aim point above the vehicle position point (fallback: no 'hull_y' in the vehicle data)
# v59z28 (USER s8t59: 'Bazookas seemed to miss every shot on a half track. I assume they also miss jeeps'). FACT s8t59 [V log]: 3 Panzershreck
# bots at 48-66 m from an empty M3A1 (static): every rocket flew on along its aim line and landed 163 m out, hp unchanged; rifles at the same
# point did the same. FACT [V Objects.rfa / standardMesh collision meshes, tools/vehsize.py]: M3A1 hull -0.75..1.30 m (open-topped bay),
# Kubelwagen -0.45..0.44, Willy -0.32..0.94 above the position point -> the +1.0 m point is above / inside the open bay. Now: the lower-middle
# of the data's hull_y (HULL_AIM_FRAC of the way up) [D].
HULL_AIM_FRAC = 0.4
HULL_Y = {}   # vehicle template name (lower case) -> (y0, y1), filled from the vehicle data at start
# v59z210 STATIONARY MG AIM POINT (USER 2026-11-29 Omaha test 20:32: 'Allied bazookamen seem to miss all their shots'). FACTS [V replay_20261129-203205,
# session scratchpad rep_bazooka.py]: 28 bot Bazooka shots, 22 at bunker Stationary_mg42 / mg34 at 35-71 m - every one passed 0.8-1.4 m ABOVE the gun's
# position point and 0.0-0.1 m to the side, 0 damage rows; [V vehicles_FH.json] Stationary_mg42 / mg34 hull_y -1.42..+0.03 (the gun and its mount lie
# below the point); [V code] aim_up gave every non-hunt type AIM_UP_M 1.0 m - one metre over the gun, onto the bunker's concrete above the slit (the
# sight rays and the vehicle gunners used the same point). NOW: a stationary MG with hull_y data is aimed STAT_AIM_FRAC of the way up its mesh
# (-0.41 m: the gun's body; the rockets ran ~0.2 m over their aim point) [D]
STAT_AIM_FRAC = 0.7
# s8t434 HULLAIM (USER 2026-12-12: 'Most tanks still seem to miss their targets'). FACTS [V replay 20261212-172633, 483 main-gun shots against the targets'
# real health]: 36 % hurt the target. Every gun crew aimed 1.0 m over the target's position point, which lies about half way up the hull of an EoD vehicle:
# damage by the shell's height over the point: +0.25 m 15 of 22, +0.5 33 of 56, +1.0 33 of 66, +1.25 7 of 29, +1.5 6 of 30. The vehicle data now carries
# 'aim_y' = the height whose shells touch the most of the vehicle (tools/hullaim.py, from the collision meshes; T54 +0.15, PT76 +0.15, Patton +0.35, M551
# +0.6; offline the recorded shots touch a solid part 64 % instead of 53 %). RULE [D]: vehicle guns and soldiers' rockets aim there; a target without a
# body worth a shell (aim_p < AIM_P_MIN: a gun on a thin tripod) keeps the old point. Switch hullaim.
AIM_P_MIN = 0.2
AIM_Y = {}   # vehicle template name (lower case) -> aim height, filled from the vehicle data at start
try:
    from . import switches as _sw434v
    HULLAIM_ON = _sw434v.flag("hullaim", True)
except Exception: HULLAIM_ON = True
def gun_aim_y(v):
    a = AIM_Y.get((v.get("name") or "").lower()) if HULLAIM_ON else None
    return AIM_UP_M if a is None else a
def aim_up(v):
    if v.get("vtype") == "VTStationaryMG":
        h = HULL_Y.get((v.get("name") or "").lower())
        return h[0] + STAT_AIM_FRAC * (h[1] - h[0]) if h else AIM_UP_M
    if HULLAIM_ON and v.get("vtype") in HUNT_TYPES and (v.get("name") or "").lower() in AIM_Y: return AIM_Y[(v.get("name") or "").lower()]   # s8t434
    if v.get("vtype") not in HUNT_TYPES: return AIM_UP_M   # mobile land vehicles only (Defgun mesh 5.1..8.0 m above its point vs its door at 1.8: frame U)
    h = HULL_Y.get((v.get("name") or "").lower())
    return h[0] + HULL_AIM_FRAC * (h[1] - h[0]) if h else AIM_UP_M
SEEN_SHORT_M, SEEN_TOL_M = 2.0, 5.0   # [D] ray stops 2 m short of the aim point; a hit within 5 m of the end = the vehicle itself
AT_RANGE_CAP = 120.0         # [D] max AT engagement distance (also capped by the view distance and the weapon's AI maxRange)
# v52q steal (USER 2026-11-01: an abandoned enemy vehicle with no enemies around -> try to steal it before blowing it up). Entry facts: PanzerIV /
# T34 EntryPoints at 0/0/+-1.2 with entryRadius 3.6 (Objects.con); 'use' enters the nearest entry within its radius if the PCO team is own or 0
# (0x546340 / DLL v97, replies entered / wrongteam / noentry / cooldown / busy). Numbers [D].
STEAL_MAX_M, STEAL_SAFE_M, STEAL_VEH_SAFE_M, STEAL_MAX_S, STEAL_BACK_M, STEAL_TRIES = 60.0, 40.0, 100.0, 45.0, 2.0, 4
DOOR_SEEK_M, DOOR_THROW_M, DOOR_ARRIVE_M, DOOR_MAX_S, DOOR_RETRY_S = 80.0, 8.0, 1.5, 60.0, 60.0   # [D] v59z28 grenade into a Defgun door
SPAWN_AT_M = 8.0            # [D] v59z28: a never-crewed vehicle this close to a spawner position = that spawner's vehicle
STEAL_SPAWN_SAFE_M = 15.0   # [D] v59z28: a vehicle at its spawn: only known enemy soldiers this close to it block the steal (USER: steal them)
COVER_M = 110.0              # [D] infantry without an anti-vehicle weapon take cover from an enemy vehicle that sees them within this (v59z63: 60 -> 110, s8t132 tank kills 50-100 m)
COVER_HOLD_S, COVER_MAX_S = 6.0, 20.0   # [D] stay in cover / give up the cover walk
# v59z176 (USER 2026-11-23: 'did the new tank cover rules make the attacking ai less effective I.e. they didn't push and attack as effectively due to
# seeking cover more?' FACT [V sim 00:57:11-00:57:40]: bot39 hid from a FlakPanzer 62 m away 9.8 + 6 + 6 s of 29 s, each time stand up -> seen ->
# hide again in place, no ground gained): an attacker (its point not held by its team) that has hidden HIDE_CAP_S in all from one vehicle (episodes
# less than HIDE_CAP_RESET_S apart) pushes on toward its point for HIDE_PUSH_S without hiding from that vehicle; defenders are unchanged [D]
HIDE_CAP_S, HIDE_PUSH_S, HIDE_CAP_RESET_S = 15.0, 20.0, 60.0
# v59z177 (USER 2026-11-23: 'does the 20s timer account for other tanks? My worry ... it falls apart as soon as there are multiple tanks and suddenly the
# timers get exponentially expanded and bots don't advance due to conflicting conditions'. [V code v59z176]: budget and push-on were per (bot, vehicle) -
# 15 s per tank before any push, a push past one tank still hid from the next, and the hiding spot was checked against one tank only): ONE budget per
# bot - seconds hidden from any vehicle add up, and the push-on ignores every vehicle; the hiding search also gets the HIDE_OTHERS_N nearest other crewed
# enemy vehicles the team knows within COVER_M (cover.plan_hide_g b['t2']: spots hidden from all of them first) [D]
HIDE_OTHERS_N = 2
EXPOSED_CREW_VTS = ("VTStationaryMG", "VTAAGun", "AAGun", "VTScoutCar")   # v59z178: a seen crewman of these is shot as a soldier, not hidden from [D]
VF_MAX_S, VF_AIM_TOL, VF_SETTLE_S = 40.0, 2.5, 0.4   # [D] AT fight limit, yaw tolerance (deg) and settle time before a shot
# s8t332 VFIGHT STEADY SHOT (USER FH Foy 21:42: 'Allied bazookas seemed to miss most of their targets'). FACTS [V replay 20261202-214219 + bf42brain log,
# r332foy\foy_bazooka]: 55 bot Bazooka shots, 1 damaging hit (the BrokenTiger at 59 m - a steady shot); the aim lines passed 0.0-0.6 m beside the
# targets, launch speed and drop matched the data; the rocket left 3-8 deg BELOW the aim line on 43 of 55 shots (median -3.96, never above), all
# fired 0.4-1.6 s after the VFIGHT start / a VFPOSE change (VF_SETTLE_S 0.4 was the only wait); the shots after standing still left at -0.22 (one
# gravity tick). FH Bazooka speedDev [12, .3, .25, .19], turnDev [12, ...], miscDev [12, 3.5, 0.085] (pose change), devMod [1.5, 1, 1.25] -> 1.4-2.1 s
# crouched to shed them. The v52n launch-pitch correction learned that spread: 5 of 5 corrected shots flew 3-7 m high. 4 US soldiers 10-21 m in front
# were killed by their own team's rockets; bot44 fired at 97 m (Bazooka AI maxRange 70, checked only at the start).
# RULE [D]: the speed / turn / fire spread terms (weapons.steady_terms, as fight.steady) and a pose-change term (+D x miscDev[1], cap D x miscDev[0],
# - miscDev[2] / D per tick) run every VFIGHT tick; the trigger waits until the hit chance on the target's half-size (VF_HALF / hull_y) at its
# distance is at least weapons.STEADY_FRAC of a steady shot, at most VF_STEADY_MAX_S after the aim is on; an own soldier within VF_FF_M (own vehicle
# VF_FF_VEH_M) of the line of fire out to the target + VF_FF_PAST_M holds the trigger; the range is checked every tick (VF_RANGE_SLACK); the launch
# pitch error is learned only from a shot fired with less than VF_PERR_STEADY of extra spread and applied clamped to VF_PERR_MAX deg.
# Switch vfsteady (0 = the old 0.4 s settle, no team-line hold, no range re-check, the old correction).
VF_STEADY_MAX_S, VF_FF_M, VF_FF_VEH_M, VF_FF_PAST_M, VF_RANGE_SLACK = 5.0, 2.0, 5.0, 5.0, 1.1
VF_PERR_STEADY, VF_PERR_MAX, VF_MOVING_MPS = 0.5, 1.0, 0.5
VF_HALF = {"VTStationaryMG": 0.5, "VTArtillery": 0.6, "VTATGun": 0.7, "VTAAGun": 0.7, "VTDefGun": 1.5}   # [D] target half-size without hull_y data
VF_HALF_DEF = 1.0
try:
    from . import switches as _sw32v
    VFSTEADY_ON = _sw32v.flag("vfsteady", True)
except Exception: VFSTEADY_ON = True
def vf_half(v):
    """s8t332: a target's half-size (m) for the steady-shot gate: half the hull_y span (0.4..2.0), else VF_HALF by type"""
    h = HULL_Y.get((v.get("name") or "").lower())
    if h: return max(0.4, min(2.0, 0.5 * (h[1] - h[0])))
    return VF_HALF.get(v.get("vtype"), VF_HALF_DEF)
def vf_p(r, spread, hs):
    """s8t332: hit chance per axis product on a square target of half-size hs at range r (weapons.p_hit's spread model)"""
    e = max(r, 0.1) * max(spread, 1e-4) / 100.0
    return min(1.0, hs / e) ** 2
def seg_dist(px, pz, ax, az, bx, bz):
    """s8t332: distance from (px, pz) to the segment a-b and the fraction along it"""
    dx, dz = bx - ax, bz - az; L2 = dx * dx + dz * dz
    u = 0.0 if L2 <= 0.0 else max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / L2))
    return math.hypot(px - ax - u * dx, pz - az - u * dz), u
MINE_POLL_S, MINE_SPOT_M = 1.0, 12.0   # [D] v52b: mine list refresh; an enemy mine / pack is spotted within 12 m with a clear line
G_WORLD = 9.81               # [U] v52e: world gravity for projectiles (not in the data); ROCKET log lines measure the real drop
# v52o: measured rocket drop (ROCKET lines whose impact lies within 15 % of the target distance, d >= 30 m; world g = 2 drop / (di/v)^2 / gravityModifier):
# s6t8 14.2, s6t9 13.9 and 19.6 m/s^2 (model 9.81 under-dropped -> LOW impacts); soldier jump measured ~15 (REFERENCE §2). The exe's console
# 'earth' preset pushes -10.0 (0x729EF3) - so the projectile drop is not simply that value [U why]. Seed = these samples; rounds.py adds new ones
# and VFIGHT uses the median of the last ROCKET_G_KEEP [D].
ROCKET_G_SEED, ROCKET_G_KEEP = [14.2, 13.9, 19.6], 15
def rocket_g(ctx):
    sm = ctx.__dict__.setdefault("rocket_g_samples", list(ROCKET_G_SEED))[-ROCKET_G_KEEP:]
    return sorted(sm)[len(sm) // 2]
# v59z114 GRAVITY PER WEAPON (found in the FH Fall Weiss round 2 log while looking at the USER's tank notes. FACTS [V log]: 703 tank main-gun
# shots, 133 hits, 524 misses; 302 of 533 measured impacts lay more than 15 m BEYOND the target; the Panzer II cannon's drop over 354 flights of
# 150+ m gives g = 13.6 m/s^2 (quartiles 13.4 / 13.6 / 13.8) while the elevation was solved with 19.6 - the ONE 'world g' is the median of
# samples of every weapon, and this round's first samples were 29.1, 19.1, 26.3 from AT rifles): a weapon's own measured drop is used once it
# has WG_MIN_N flights of WG_MIN_M or more whose quartiles lie within WG_SPREAD of the median; until then the world g, as before [D]
WG_MIN_N, WG_KEEP, WG_MIN_M, WG_SPREAD = 8, 40, 80.0, 0.25
def weapon_g_add(ctx, wname, g):
    L = ctx.__dict__.setdefault("weapon_g_samples", {}).setdefault(wname, []); L.append(round(g, 2)); del L[:-WG_KEEP]
# v59z118 (USER 2026-11-16: 'Do you account for the lesser arch on cannon rounds in Forgotten Hope? If not, you should'. FACTS [V log]: the drop
# is measured per gun from its own shells - 'PanzerIIcannon1: measured g 13.2 from 8 flights replaces the model's 14.2' at 21:42:18,
# '7tpGunBarrel: measured g 13.4 ... replaces the model's 8.9' only at 21:52:19, twelve minutes into the round - but the samples lived in
# memory: every brain start began again with the model value and needed WG_MIN_N flights per gun): an accepted value is saved per mod
# (WG_FILE in the BF42AI folder) and used from a gun's first shot of later rounds until this round's own flights replace it.
WG_FILE = "weapon_g_learned.json"
def _wg_store(ctx):
    sv = ctx.__dict__.get("weapon_g_saved")
    if sv is None:
        import os, json
        try:
            from . import level as _lv; mod = str(_lv.CURRENT.get("mod") or "unknown").lower()   # v59z120: '+game FH' and '+game fh' are one mod
        except Exception: mod = "unknown"
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), WG_FILE); allm = {}
        try:
            if os.path.exists(path): allm = json.load(open(path))
        except Exception as e_: ctx.log(f"WEAPONG {WG_FILE} unreadable {e_!r} - starting empty"); allm = {}
        sv = ctx.weapon_g_saved = dict(path=path, mod=mod, all=allm if isinstance(allm, dict) else {})
        n_ = len(sv["all"].get(mod) or {})
        if n_: ctx.log(f"WEAPONG {n_} saved gun drops for mod {mod} ({WG_FILE})")
    return sv
def weapon_g(ctx, wname, default):
    sm = (ctx.__dict__.get("weapon_g_samples") or {}).get(wname)
    if not sm or len(sm) < WG_MIN_N or sorted(sm)[(3 * len(sm)) // 4] - sorted(sm)[len(sm) // 4] > WG_SPREAD * sorted(sm)[len(sm) // 2]:
        sv = _wg_store(ctx); old = (sv["all"].get(sv["mod"]) or {}).get(wname)
        if old:
            lg = ctx.__dict__.setdefault("weapon_g_logged_saved", set())
            if wname not in lg: lg.add(wname); ctx.inc("weapon_g_saved_used"); ctx.log(f"WEAPONG {wname}: saved g {old[0]:.1f} m/s^2 ({old[1]} flights, earlier rounds) used instead of the model's {default:.1f} until this round has {WG_MIN_N} flights")
            return float(old[0])
        return default
    q = sorted(sm); med = q[len(q) // 2]
    lg = ctx.__dict__.setdefault("weapon_g_logged", {})
    if abs(lg.get(wname, 0.0) - med) > 0.05 * med:
        lg[wname] = med; ctx.inc("weapon_g_used"); ctx.log(f"WEAPONG {wname}: measured g {med:.1f} m/s^2 from {len(q)} flights (quartiles {q[len(q) // 4]:.1f} / {q[(3 * len(q)) // 4]:.1f}) replaces the model's {default:.1f}")
        try:
            import json
            sv = _wg_store(ctx); sv["all"].setdefault(sv["mod"], {})[wname] = [round(med, 2), len(q)]
            with open(sv["path"], "w") as f_: json.dump(sv["all"], f_, indent=1, sort_keys=True)
        except Exception as e_: ctx.inc("weapon_g_save_exc"); ctx.log(f"WEAPONG save failed {e_!r}")
    return med
POSE_CHECK_S, POSE_MOVE_M, POSE_WAIT_S, CONFIRM_ROCKET_S = 1.5, 3.0, 2.5, 1.2   # [D] v52j low-pose probe period / re-probe when the vehicle moved /
# max wait for the game pose before firing anyway / a VFIGHT shot is confirmed when the round recorder matched it within this
POSES_LOW = (("prone", 2), ("crouch", 1), ("stand", 0))   # name, B field 20 value (bodyPose 0x4F6CA0: 0 stand, 1 crouch, 2 prone)
# v52k (USER 2026-11-01: bazookas CAN fire prone; crouched is preferred unless under immediate threat): order of preference
POSE_ORDER_CALM = ("crouch", "stand", "prone")      # no immediate threat: crouch, else stand, prone only if it is the only clear line
POSE_ORDER_THREAT = ("prone", "crouch", "stand")    # immediate threat (perception.danger): as low as the line allows
HUNT_EXP_LOOP = 3000         # [D] v59z31: hunt A* expansions per brain loop (est. ~15-20 ms on the PC: s8t62 SLOW loops ~0.5 s for 2 x 40000)
VHUNT_ASTAR_EXP = 40000      # [D] v52n: A* expansion cap for hunt paths (s6t8: 5000 was too few for 40-90 m paths on Stalingrad)
VHUNT_M, VHUNT_STAND_M, VHUNT_MAX_PER, VHUNT_REPATH_M, VHUNT_MAX_S, VHUNT_INF_M = 150.0, 50.0, 3, 8.0, 60.0, 30.0   # [D] v52m tank hunt:
AT_TASK_DANGER_M = 80.0   # [D] v58w: an immediate danger this close ends / blocks GFLANK and VEXP on an AT gun (= perception DANGER_M)
VHUNT_MEM_S = 8.0   # [D] v58q: team-memory age that still counts for the hunt's enemy-soldier rule (= perception MEM_S)
# team-known crewed enemy vehicle within 150 m -> walk to a spot ~50 m from it toward its side / rear; <= 3 hunters per vehicle; re-path when it
# moved 8 m; give up after 60 s; abort when an enemy soldier is seen within 30 m (fight first)
GFLANK_MAX_M, GFLANK_SIDE_M, GFLANK_REAR_M = 150.0, 25.0, 7.0   # [D] v58 AT-gun flank: start range / side offset / behind the gun (trail 3.18 m + 4)
GFLANK_FRONT_DEG = 60.0     # [D] v58: within this of the barrel -> go round the side first (Pak40Mount yaw -26..26 [game data] + margin)
GFLANK_BEHIND_DEG = 110.0   # [D] v58: further off the barrel than this = behind the gun -> fight the gunner
GFLANK_MAX_S, GFLANK_INF_M, GFLANK_MAX_PER = 60.0, 50.0, 3   # [D] v58: time limit / other enemy soldier this close ends it / flankers per gun; v58g INF 15 -> 50
GFLANK_AT_FIRE_M, GFLANK_AT_STAND_M = 60.0, 50.0   # [D] v58g: AT soldiers fire at a crewed AT gun only within this; approach point this far from it
# v59z227 / s8t327 A GUN FLANK LEAVES THE ARC FIRST (USER 2026-12-02 after the 02:00 Mimoyecques round: '... nor did I see the AI axis infantry spreading out
# enough at the threat of my Pak40 which was killing them'). FACTS [V bf42brain log of that round, scratchpad p327/pak40/ana gflank.py / killstate.py]: 197
# GFLANK starts, 88 % of them INSIDE the gun's +-26 deg arc (angle off the barrel p25 / 50 / 75 2 / 5 / 14 deg, range p50 124 m) - the first waypoint, 25 m
# off the gun's side, is reached by walking up the barrel line; 3 got behind the gun, 11 died on the way (bot17 'GFLANK -> Pak40 97 m, 5 deg off its barrel'
# at 02:07:24, killed by the human's Pak40 at 79 m 4 s later), 55 ended 'no path', most others 'under fire' / 'enemy soldier'. RULE [D] (switch gflankarc): a
# flank started within GFLANK_OUT_DEG of the barrel and farther than GFLANK_OUT_MIN_M first walks to the point GFLANK_OUT_DEG off the barrel on its own side at
# GFLANK_OUT_R_F x its range (outside the arc the gun can traverse: Pak40Mount / AT25Frame -26..26 [V game data]), then the side and rear points as before; an
# unwalkable point is skipped by gflank_step (gflank_wp_blocked) = the old route. Counter gflank_arc_out.
GFLANK_OUT_DEG, GFLANK_OUT_R_F, GFLANK_OUT_MIN_M = 50.0, 0.8, 40.0
# s8t327 review: every flanker of one gun and side got the same out / side / rear points [V 12-02 GFLANK men on the same 'via (930,604), (907,609)': pairs
# 1.0-2.9 m apart at t 423-449 in the human's arc] -> the k-th flanker already on that gun and side goes GFLANK_OUT_STEP_DEG further out and
# GFLANK_SPREAD_M further to the side; an out point A* cannot reach is dropped (gflank_out_nopath) instead of ending the flank 'no path'.
GFLANK_OUT_STEP_DEG, GFLANK_SPREAD_M = 12.0, 8.0
from . import switches as _sw27
GFLANK_ARC = _sw27.flag("gflankarc", True)
def gflank_out_point(vx, vz, fx, fz, side, d, deg=GFLANK_OUT_DEG):
    """v59z227: the point deg (GFLANK_OUT_DEG) off the barrel (unit fx, fz) on the side 'side' (+1 / -1 as VehFight._gun_frame), GFLANK_OUT_R_F x d from the gun (vx, vz)"""
    a = math.radians(deg); r = d * GFLANK_OUT_R_F
    return (vx + (fx * math.cos(a) + fz * side * math.sin(a)) * r, vz + (fz * math.cos(a) - fx * side * math.sin(a)) * r)
PLANE_VTS_INF = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")   # s8t51: infantry never fights these (planes are left to the AA guns / fighters)
HUNT_TYPES = ("VTHeavyTank", "VTLightTank", "VTApc", "VTArmoredCar", "VTTankHunter", "VTScoutCar", "VTArtillery")   # not stationary guns
RELOAD_MIN_S = 4.0           # same rule as fight.py RELOAD_HOLD_S (reloadtest v54: 4 s hold refilled a 5-round rifle)
# s8t332 AT ITEMS BY THE SIDE THEY HIT (agent B; USER 2026-12-02 'make sure the bots know how to use ... the Rifle Grenades and AT Rifle Grenades').
# FACTS [V vehicles_FH.json]: ArisakaGrenade (at_launcher, AI 5-75 m) direct group 267 vs the Sherman's base material 38 = 2.0 - grenade.py's one
# test (GREN_VEH_MIN_MOD 2.0 on the base material) let it fly at a Sherman's front - but the Sherman's armor.dominant (the material with the largest
# collision area per side, tools/vehdata) is front 46 (0.5), side 36 (3.0), rear 39 (2.0), top 34 (4.0); LVT4 has no armor data, material 137 = 11.
# 77 FH vehicles carry armor data (bf1942 17, XPack1 23, XPack2 25). RULE (switch atitem; 0 = the A path: AT items picked with the hand grenades
# at line 'gren.want_vehicle' by the base material) [D]: after an AT firearm and before small arms, an AT item (itemuse AT_CLASSES) with uses left
# is fired when its damageMod against the armour of the side the shot hits (hit_sector: front / side / rear by the bot's angle off the vehicle's
# facing, top from ATITEM_TOP_DEG above) is AT_SECTOR_MIN or more (no armor data -> the base material); else, when another side reaches it and the
# vehicle is slow, the bot flanks (gun_flank, AT mode); else it is skipped (the later grenade call no longer offers AT items).
AT_SECTOR_MIN = 1.0          # [D spec] damageMod on the hit side an AT item needs
AT_FRONT_DEG = 45.0          # [D] front < 45 deg off the facing, rear > 135, side between
ATITEM_TOP_DEG = 45.0        # [D] the bot this far above the vehicle (elevation angle) hits its top
ATITEM_FLANK_MPS = 3.0       # [D] = engineer.EXP_MAX_SPEED: flank only a vehicle this slow
ATITEM_LOG_S = 20.0          # [D] a VFATITEM skip / flank line per bot and vehicle at most this often
_AT_CLASSES = ("at_launcher", "at_grenade")   # = itemuse.AT_CLASSES (not imported here: vehicles.py loads before the item code)
try:
    from . import switches as _sw32v
    ATITEM_ON = _sw32v.flag("atitem", True)
except Exception: ATITEM_ON = True

class Vehicles:
    def __init__(self, ctx, hits, human, perc, here, level):
        self.ctx, self.hits, self.human, self.perc = ctx, hits, human, perc
        self.v = {}; self.prev = {}; self.last_team = {}; self.t = 0.0; self.known = {1: {}, 2: {}}; self._vt = {}; self.vis_pend = None; self.last_ray = {}; self.own_seen = {}; self.own_by = {}
        try:
            from .level import data_path as _dp; _vp = _dp(here, "vehicles")   # v56: the running mod's file (tools/modgen.py) or the base game's
        except Exception: _vp = os.path.join(here, "vehicles_bf1942.json")
        try: self.data = json.load(open(_vp)); ctx.log(f"VEH data {os.path.basename(_vp)} ({len(self.data.get('vehicles', {}))} vehicles)")
        except (OSError, ValueError) as e: self.data = {"vehicles": {}, "items": {}, "damage": {}}; ctx.log(f"VEH no vehicles_bf1942.json ({e!r})")
        # s8t344 LEVEL VEHICLES (rules at tools/levelveh.py, switch levelveh): vehicles this level ships in its own archive - the mod's vehicle data
        # lacks them - from the map build (Maps/<level>/vehicles_level.json); a template the mod data has is never replaced
        try:
            if _sw32v.flag("levelveh", True) and level:
                lv_ = json.load(open(os.path.join(here, "Maps", level, "vehicles_level.json")))
                vd_ = self.data.setdefault("vehicles", {})
                add_ = {str(k).lower(): x for k, x in (lv_.get("vehicles") or {}).items() if str(k).lower() not in vd_ and isinstance(x, dict)}
                if add_: vd_.update(add_); ctx.log(f"VEH level vehicles from vehicles_level.json (map build): {sorted(add_)}")
        except (OSError, ValueError, AttributeError, NameError): pass
        # v59z110 A HORN IS NOT A GUN (USER 2026-11-15: 'a lot of Axis bots taking the jeeps and driving them between the tanks and not really
        # doing much ... beyond driving back and forth'. FACT [V log]: 'CREWFIRE bot36 BlackMedal BlackMedalHorn -> Sherman d 270 m' - 90 target
        # picks and 25 'shots' with the horn in the round; the driver stopped, faced and 'fired' like a tank. [V vehicles_bf1942.json]: the
        # three horns (BlackMedal, Kettenkrad, Lynx) are the only seat weapons with no projectile and velocity 0): a seat weapon whose data
        # names no projectile and no muzzle velocity is dropped at load - any mod
        nh_ = []
        for vn_, vd_ in (self.data.get("vehicles") or {}).items():
            for se_ in (vd_.get("seats") or []) if isinstance(vd_, dict) else []:
                ws_ = se_.get("weapons") or []
                # s8t423 FAKE GUNS (USER 2026-12-11: 'bots get in jeeps ... default to the 2 position. However there is a 3 position that has a
                # machine gun'. FACT [V vehicles_EoD.json + bf42brain.log 15:59:29]: the EoD jeep passenger seats carry a music player
                # ('WillyMusic' -> 'willyinvisiblemusic', 1 m/s) that soloswap rated a cannon - 'number key 3 (WillyPassengerPCO)' for the gun;
                # Hueys carry music shooters and rescue rafts the same way): projectiles named *invisible* / *music* / rescue_raft* are no guns
                keep_ = [w_ for w_ in ws_ if not ("projectile" in w_ and w_.get("projectile") is None and not w_.get("velocity"))
                         and not any(h_ in str(w_.get("projectile") or "").lower() for h_ in FAKE_PROJ)]
                if len(keep_) != len(ws_): nh_ += [w_.get("name") for w_ in ws_ if w_ not in keep_]; se_["weapons"] = keep_
        if nh_: ctx.log(f"VEH seat weapons without a projectile dropped (horns): {sorted(set(nh_))}")
        AIM_Y.clear(); AIM_Y.update({k.lower(): float(x["aim_y"]) for k, x in (self.data.get("vehicles") or {}).items() if x.get("aim_y") is not None and (x.get("aim_p") or 0.0) >= AIM_P_MIN})   # s8t434 HULLAIM
        ctx.log(f"HULLAIM aim heights of {len(AIM_Y)} vehicle types read" if (HULLAIM_ON and AIM_Y) else "HULLAIM off / no aim heights in the vehicle data")
        HULL_Y.clear(); HULL_Y.update({k.lower(): tuple(x["hull_y"]) for k, x in (self.data.get("vehicles") or {}).items() if x.get("hull_y")})   # v59z28
        try: self.mapd = json.load(open(os.path.join(here, "Maps", level, "vehicles.json")))
        except (OSError, ValueError): self.mapd = {}
        self.mapd_file = self.mapd   # s8t347: as built (every mode; brainlib/modecheck.py reads its spawn lists)
        try:   # s8t347 (rule at brainlib/level.py): this round's points, the running mode's templates
            from . import level as _lv47; self.mapd = _lv47.mode_view(self.mapd)
        except Exception as e_: ctx.log(f"CPMODE vehicles.json view failed {e_!r}")
        try:   # v59z64 (USER 2026-11-11: learn from replay players): drives of chosen players from bfstats replays (tools/replaylearn.py) are tank routes
            rr_ = json.load(open(os.path.join(here, "Maps", level, "replay_routes.json"))).get("routes") or []   # too: engineers mine the enemy's, crew reads enemy approaches
            rr_ = [r for r in rr_ if r.get("team") in (1, 2) and r.get("to") and len(r.get("pts") or []) >= 4]
            if rr_: self.mapd["tank_routes"] = list(self.mapd.get("tank_routes") or []) + rr_; ctx.log(f"VEH {len(rr_)} replay tank routes added (replay_routes.json)")
        except (OSError, ValueError): pass
        try:
            ca = json.load(open(os.path.join(here, "Maps", level, "map.json")))["combat_area"]   # [U arg order: min x, min z, size x, size z]
            self.centre = (ca[0] + ca[2] / 2.0, ca[1] + ca[3] / 2.0); self.radius = math.hypot(ca[2], ca[3]) / 2.0 + 60.0
            self.area = (self.centre[0] - ca[2] / 2.0 - 60.0, self.centre[1] - ca[3] / 2.0 - 60.0, self.centre[0] + ca[2] / 2.0 + 60.0, self.centre[1] + ca[3] / 2.0 + 60.0)   # s8t339 tiles
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            # v59 FIX (s8t1 FACT: Midway's Init.con sets no combat area -> query circle (512, 512) r 800 on a 4096 m map: every VEHS line empty, the
            # brain saw no vehicle all round): the whole map from naval.json 'world' (Terrain.con worldSize, tools/navalgen.py), DLL cap 3000 m
            try: w_ = float(json.load(open(os.path.join(here, "Maps", level, "naval.json")))["world"]); self.centre, self.radius = (w_ / 2.0, w_ / 2.0), min(3000.0, w_ * 0.7072 + 60.0); self.area = (0.0, 0.0, w_, w_)
            except (OSError, ValueError, KeyError, TypeError): self.centre, self.radius = (512.0, 512.0), 800.0; self.area = None
        # s8t339 (rules at brainlib/tilequery.py; USER Broodseinde 2026-12-04): the whole-map 'vehs' query overflows the game's result cap on a
        # dense map (no rows at all) -> quadtree tiles found by the game's own replies (switch vehtiles; 0 = the whole circle only, still logged)
        self.tq = None
        try:
            from .tilequery import TileQuery as _TQ39
            try:
                from . import switches as _sw39; _on39 = _sw39.flag("vehtiles", True)
            except Exception: _on39 = True
            self.tq = _TQ39(ctx, "vehs", "V", 64, self.centre, self.radius, self.area, on=_on39, tag="VEHQ", per_poll=VT_PER_POLL, poll_s=POLL_S)
        except Exception as e_: ctx.log(f"VEHQ tile query not loaded {e_!r}")
        ctx.on("vehs ", self._vehs); ctx.on("mines ", self._mines)
        self.n_rows = 0
        self.mines = {}; self.mine_known = {1: set(), 2: set()}; self.tm = 0.0; self._mvt = {}; self.mine_pend = None; self.n_mlog = 0
    # ---- v52b mines / packs from the game ('mines', DLL v102b: the disarm query, mask 0x2000000) ----
    def _mines(self, data):
        now = time.time(); nm = {}
        for line in data.splitlines():
            p = line.split()
            if len(p) < 8 or p[0] != "M": continue
            try: o, kind, x, y, z, team, owner = p[1], int(p[2]), float(p[3]), float(p[4]), float(p[5]), int(p[6]), p[7]
            except ValueError: continue
            old = self.mines.get(o); nm[o] = dict(obj=o, kind=kind, x=x, y=y, z=z, team=team, owner=owner, t0=old["t0"] if old else now, t=now)
            if not old and self.n_mlog < 80: self.n_mlog += 1; self.ctx.log(f"MINEOBJ new {'mine' if kind == 1 else 'pack'} {o} team {team} at ({x:.1f},{y:.1f},{z:.1f}) owner {owner}")
        for o, m in self.mines.items():
            if o not in nm and self.n_mlog < 80: self.n_mlog += 1; self.ctx.log(f"MINEOBJ gone {'mine' if m['kind'] == 1 else 'pack'} {o} team {m['team']} at ({m['x']:.1f},{m['z']:.1f}) after {now - m['t0']:.0f} s")
        self.mines = nm; self.ctx.inc("mine_lists")
        for t in (1, 2): self.mine_known[t] &= set(nm)
        tm = self.ctx.__dict__.setdefault("team_mines_live", {1: [], 2: []})   # USER: friendly vehicles must know their mines (future brain drivers)
        for t in (1, 2): tm[t] = [(m["x"], m["z"], m["t0"], m["obj"]) for m in nm.values() if m["kind"] == 1 and m["team"] == t]
    def mine_senses(self, now, controlled, bots, team_of):
        """an enemy mine / pack becomes known to a team when one of its soldiers within MINE_SPOT_M has a clear line to it [D]."""
        if now - self.tm >= MINE_POLL_S: self.tm = now; self.ctx.send(f"mines {self.centre[0]:.1f} {self.centre[1]:.1f} {self.radius:.0f}")
        pv = self.mine_pend
        if pv is not None:
            gm, reqs0, t0 = pv
            if not self.ctx.ray_ready(gm) and now - t0 < 0.3: return
            self.mine_pend = None; res = self.ctx.ray_take(gm)
            for key, (i, ex, vec, o, L) in reqs0.items():
                r = res.get(key); t = team_of(i)
                if r is not None and (r[0] == 0 or r[1] >= L - 1.0) and t in self.mine_known and o not in self.mine_known[t]:
                    self.mine_known[t].add(o); m = self.mines.get(o); self.ctx.inc("mine_spotted")
                    if m: self.ctx.log(f"MINESPOT bot{i} team{t} spots enemy {'mine' if m['kind'] == 1 else 'pack'} {o} at ({m['x']:.1f},{m['z']:.1f}) {L + 0.5:.1f} m")
        reqs = {}
        for o, m in self.mines.items():
            for i, b in bots.items():
                if b["kind"] != 2 or not controlled(i): continue
                t = team_of(i)
                if t is None or m["team"] == t or o in self.mine_known.get(t, ()): continue
                if math.hypot(m["x"] - b["x"], m["z"] - b["z"]) > MINE_SPOT_M or now - self._mvt.get((i, o), 0) < 1.0: continue
                ex = (b["x"], b["y"] + 0.65, b["z"]); vec = (m["x"] - ex[0], m["y"] + 0.15 - ex[1], m["z"] - ex[2])
                L = math.sqrt(sum(c * c for c in vec)); f = max(0.0, L - 0.5) / L
                self._mvt[(i, o)] = now; reqs[f"m{i}_{len(reqs)}"] = (i, ex, (vec[0] * f, vec[1] * f, vec[2] * f), o, L - 0.5)
                if len(reqs) >= 4: break
            if len(reqs) >= 4: break
        if reqs: self.mine_pend = (self.ctx.ray_submit({k: (r[0], r[1], r[2]) for k, r in reqs.items()}), reqs, now); self.ctx.inc("mine_rays", len(reqs))
    # ---- feed ----
    def tick(self, now):
        if now - self.t >= POLL_S:
            self.t = now
            if self.tq is not None:   # s8t339: whole circle, or tiles (crewed / moving vehicles' tiles first)
                try:
                    self.tq.send(now, hot=self._hot_pts(now))
                    if now - self.__dict__.get("_tqlog", 0.0) >= 120.0: self._tqlog = now; self.ctx.log("VEHQ " + self.tq.summary() + f", vehicles known {len(self.v)}")
                    return
                except Exception as e_: self.ctx.inc("tq_exc"); (self.ctx.stats.get("tq_exc", 0) <= 3) and self.ctx.log(f"VEHQ send failed {e_!r}")
            self.ctx.send(f"vehs {self.centre[0]:.1f} {self.centre[1]:.1f} {self.radius:.0f}")
    def _hot_pts(self, now):
        """s8t339 tiles first asked: (x, z, pad) of crewed / moving vehicles - pad = how far it may have gone since its row (review: the tile it
        entered, not only the one it was seen in; one list per poll, not one scan of every vehicle per tile)"""
        out = []
        for v in self.v.values():
            sp = v.get("speed", 0.0) or 0.0
            if v.get("crew") or v.get("pcrew") or sp > 0.5: out.append((v["x"], v["z"], sp * min(5.0, max(0.0, now - v.get("t", now))) + 10.0))
        return out
    def _keep_driven(self, nv, now, listed):
        """s8t339 review: a vehicle a brain-seen soldier DRIVES (his seat = the root, B 25) is never dropped from the table while he sits in it - a
        plane over a small tile is in no tile's sphere (the sphere's centre is at the ground). Its row follows the driver's B row (B 5/7 = the
        vehicle matrix for a driver) until a tile lists it again.
        Second review: the row follows him on EVERY reply that did not list it (was: only once the row had expired - a frozen ghost plane for a
        whole row_max, and its stale 't' made dozens of tiles 'hot'); its 't' / seen time are now. Rows this reply did not list (listed = its
        roots) also drop crew entries of bots now on foot or driving another vehicle (a bailed pilot stays in no old plane's crew list)."""
        try: bots = self.ctx.bots
        except Exception: return nv
        out = dict(nv); tq_ = self.tq
        for b in bots.values():
            r = b.get("veh")
            if r in (None, "0x00000000", "0") or r in listed: continue
            o = out.get(r) or self.v.get(r)
            if o is None: continue
            x, z = b.get("ox", b.get("x")), b.get("oz", b.get("z"))
            if x is None or z is None: out[r] = o; continue
            row = dict(o); pt = o.get("bt", o.get("t", now)); px, pz = o.get("bx", o["x"]), o.get("bz", o["z"])
            if now - pt >= 0.4:
                row["vx"], row["vz"] = (x - px) / (now - pt), (z - pz) / (now - pt); row["speed"] = math.hypot(row["vx"], row["vz"]); row["bt"] = now; row["bx"], row["bz"] = x, z
            row["x"], row["z"] = x, z; row["t"] = now
            if b.get("y") is not None: row["y"] = b["y"]
            out[r] = row; self.ctx.inc("tq_keep_driven")
            try: tq_.seen[r] = now; tq_.rpos[r] = (x, z)
            except Exception: pass
        for r, row in list(out.items()):
            cr = row.get("crew") or []; pc = row.get("pcrew") or []
            if not (cr or pc) or r in listed: continue
            pkeep = [c for c in pc if (bots.get(c) or {}).get("veh") not in (None, "0x00000000", "0") and not ((bots.get(c) or {}).get("veh") != r and (bots.get(c) or {}).get("veh") in out)]
            if len(pkeep) != len(pc): row = dict(row); row["pcrew"] = pkeep; out[r] = row; self.ctx.inc("tq_pcrew_drop")   # s8t347 final review: a human who got out
            keep = []
            for c in cr:
                bc = bots.get(c) if c != "H" else None
                if bc is not None:
                    vc = bc.get("veh")
                    if (vc in (None, "0x00000000", "0") and bc.get("seated") != 1 and bc.get("bseat") != 1) or (vc != r and vc in out): continue
                keep.append(c)
            if len(keep) != len(cr): row = dict(row); row["crew"] = keep; out[r] = row; self.ctx.inc("tq_crew_drop")
        return out
    def _vehs(self, data):
        now = time.time(); nv = {}
        rep = None; rep_bad = False
        if self.tq is not None:
            self._tq0 = self.tq; self._tq_off = None
            try: rep = self.tq.reply(data, now)
            except Exception as e_: rep = None; rep_bad = True; self.ctx.inc("tq_exc"); (self.ctx.stats.get("tq_exc", 0) <= 3) and self.ctx.log(f"VEHQ reply failed {e_!r}")
        for line in data.splitlines():
            p = line.split()
            if len(p) < 14 or p[0] != "V": continue
            try:
                root = p[1]; x, y, z = float(p[3]), float(p[4]), float(p[5]); fx, fy, fz = float(p[6]), float(p[7]), float(p[8]); team = int(p[9])   # v59z123: fy = m[9] [V bf42ai.c V row: m[8] m[9] m[10] = the forward row]
                hp = None if p[10] == "-" else float(p[10]); hpm = None if p[11] == "-" else float(p[11])
                crew = [] if p[13] == "-" else [c if c == "H" else int(c) for c in p[13].split(",")]   # v52f: p[12] is the word 'crew' (s6t3: 4008 bad rows)
            except (ValueError, IndexError): self.ctx.inc("veh_badrow"); continue
            d = (self.data.get("vehicles") or {}).get(p[2].lower()) or {}
            ua_ = 0   # v59z186 (DLL v105j): 'ua N' = unregistered AI seated in it while airborne (air spawns) - the brain ejects them (air.ua_tick)
            if "ua" in p[14:]:
                try: ua_ = int(p[p.index("ua", 14) + 1])
                except (ValueError, IndexError): ua_ = 0
            pc_ = []   # s8t347 (DLL v105s 'pc'): other human players' rows seated in it - kept apart from crew (bots + 'H'), see occupied()
            if "pc" in p[14:]:
                try: pc_ = [int(c) for c in p[p.index("pc", 14) + 1].split(",")]
                except (ValueError, IndexError): pc_ = []
            pv = self.prev.get(root); sp = 0.0; vx = vz = vy = 0.0
            if pv and now - pv[0] >= 0.4: vx, vz = (x - pv[1]) / (now - pv[0]), (z - pv[2]) / (now - pv[0]); sp = math.hypot(vx, vz); vy = (y - pv[3]) / (now - pv[0]) if len(pv) > 3 else 0.0   # v59z45 vy (air raids)
            if not pv or now - pv[0] >= 0.4: self.prev[root] = (now, x, z, y)
            if pv and now - pv[0] < 0.4: o_ = self.v.get(root) or {}; sp, vx, vz, vy = o_.get("speed", 0.0), o_.get("vx", 0.0), o_.get("vz", 0.0), o_.get("vy", 0.0)
            nv[root] = dict(root=root, name=p[2], x=x, y=y, z=z, fx=fx, fy=fy, fz=fz, team=team, hp=hp, hpmax=hpm, crew=crew, pcrew=pc_, speed=sp, vx=vx, vz=vz, vy=vy, t=now, ua=ua_,
                            material=d.get("material"), vtype=d.get("vtype"), str_type=d.get("str_type"),
                            mobile=(bool(d.get("ai_max_speed")) or d.get("vtype") in ("VTCarrier", "VTDestroyer", "VTBattleship", "VTSubmarine")) and d.get("vtype") != "VTStationaryMG")   # v59z60: subs sail too (AI maxSpeed none in the data [V vehicles json])   # v59: carriers have AI maxSpeed 0 in the data, yet sail (s8t1 CAL: Enterprise 9.3 m/s)   # v52g: can drive (AI maxSpeed in the data, not a stationary gun)
        if rep is not None:   # s8t339: a tile / incomplete reply is merged into the table (a NEW dict: crew._crew_ix caches by identity); review: a complete
            listed = set(nv)
            try:              # whole-map reply goes through merge too (it resets the rows' seen times / home tiles)
                nv = self.tq.merge(self.v, nv, rep, now, lambda r: (r["x"], r["z"]), moving=lambda r: bool(r.get("crew") or r.get("pcrew")) or r.get("speed", 0.0) > 1.0)
                if self.tq.mode == "tiles": nv = self._keep_driven(nv, now, listed)
            except Exception as e_: self.ctx.inc("tq_exc"); (self.ctx.stats.get("tq_exc", 0) <= 3) and self.ctx.log(f"VEHQ merge failed {e_!r}"); nv = {**self.v, **nv}
        elif rep_bad: nv = {**self.v, **nv}   # second review: a reply the tile code could not read is merged, never the whole table
        elif self.tq is None and ("vehs err" in data or "entries=" not in data) and self.v:   # review s8t339: the breaker switched the tiles off - an
            self.ctx.inc("tq_keep_err"); return                                                 # err / cut reply keeps the table (was: an empty list)
        elif self.tq is None and self.__dict__.get("_tq0") is not None:   # second review: tile replies still in flight when the breaker tripped are
            if self.__dict__.get("_tq_off") is None: self._tq_off = now   # merged for 3 s (one tile's rows are not the whole table)
            if now - self._tq_off < 3.0: nv = {**self.v, **nv}; self.ctx.inc("tq_inflight")
        xr_ = getattr(self, "extra_rows", None)   # s8t371 OBJECTIVE MAPS: the targets as rows (brainlib/objmode.py ObjMode.rows, set by bf42brain)
        if xr_ is not None:
            try:
                xd_ = xr_(now); of_ = getattr(getattr(xr_, "__self__", None), "own_facts", None)
                if of_ is not None:   # s8t430 OBJGUN (rule in brainlib/objmode.py): a target that is a manned gun keeps its crew / heading for the gun logic
                    for k_, r_ in xd_.items(): of_(r_, nv.get(k_))
                nv = {**{k_: r_ for k_, r_ in nv.items() if not r_.get("objective")}, **xd_}   # review s8t371: no stale target row (key obj:<name> -> root)
            except Exception as e_: self.ctx.inc("veh_extra_exc"); (self.ctx.stats.get("veh_extra_exc", 0) <= 3) and self.ctx.log(f"VEHS objective rows failed {e_!r}")
        self.v = nv
        for v in nv.values():   # v52p: team of the last crew (an empty vehicle keeps it until someone else climbs in)
            if v["crew"] or v.get("pcrew"):   # s8t347: + other human players
                vt = self.vteam(v)
                if vt in (1, 2): self.last_team[v["root"]] = vt; self.__dict__.setdefault("crew_t", {})[v["root"]] = (now, vt)   # s8t332: when / which team last crewed it (engineer satchelempty)
        self.n_rows += 1; self.ctx.inc("veh_lists"); self.ctx.inc("veh_rows", len(nv))
        if self.n_rows <= 3 or now - self.__dict__.get("_vlog_t", -1e9) >= 60.0:   # review s8t339: on a timer (tile replies come up to 16 a second)
            self._vlog_t = now
            self.ctx.log("VEHS " + " | ".join(f"{v['name']} t{v['team']} ({v['x']:.0f},{v['z']:.0f}) hp {v['hp'] if v['hp'] is None else round(v['hp'], 1)}/{v['hpmax']} crew {v['crew'] or '-'}" + (f" players {v['pcrew']}" if v.get("pcrew") else "") + f" v {v['speed']:.1f}" for v in nv.values()))
    # ---- facts per vehicle ----
    def vteam(self, v):
        if v["team"] in (1, 2): return v["team"]
        for c in list(v["crew"]) + list(v.get("pcrew") or []):   # s8t347: a vehicle only other human players sit in has their team
            t = self.human.team if c == "H" else self.hits.team.get(c)
            if t in (1, 2): return t
        return 0
    @staticmethod
    def occupied(v):
        """s8t347 (DLL v105s): anyone in it - a bot, the local player ('H') or another human player (pcrew). crew stays bots + 'H': code that
        takes a driver / gunner / member from crew to command it keeps reading crew; 'is it empty / crewed / manned / seats free' reads this"""
        return occupied(v)
    def frac(self, v): return (v["hp"] / v["hpmax"]) if v.get("hp") is not None and v.get("hpmax") else None
    def alive(self, v): return v.get("hp") is None or v["hp"] > 0
    def item(self, name): return (self.data.get("items") or {}).get((name or "").lower())
    def dmg(self, name, v):
        """damageMod of item 'name' against vehicle v (max of direct / splash group) or None if unknown."""
        it = self.item(name); m = v.get("material")
        if not it or m is None: return None
        tab = self.data.get("damage") or {}; best = None
        for a in (it.get("att_direct"), it.get("att_splash")):
            if a is None or a < 0: continue
            dm = (tab.get(str(a)) or {}).get(str(m))
            if dm is not None: best = dm if best is None else max(best, dm)
        return best
    def dmg_sector(self, name, v, sector):
        """s8t332: damageMod of item 'name' against the armour on one side of vehicle v ('front' / 'side' / 'rear' / 'top' / 'bottom' -
        vehicles_<mod>.json armor.dominant, the material with the largest collision area on that side [V tools/vehdata]); no armor data for that
        side -> dmg() (the vehicle's own material)"""
        a_ = ((self.data.get("vehicles") or {}).get((v.get("name") or "").lower()) or {}).get("armor") or {}
        m = (a_.get("dominant") or {}).get(sector) if isinstance(a_, dict) else None
        if m is None: return self.dmg(name, v)
        return self.dmg(name, dict(v, material=m))
    def enemies(self, team):
        """enemy vehicles with crew (a crewed vehicle of the other team). v59z175 (sim profile: 106836 calls = 43 per tick, each scanning every vehicle):
        cached per state packet (ctx.s_seq) and team - the rows change only with a packet; callers must not change the list"""
        k = (getattr(self.ctx, "s_seq", None), team); c = self.__dict__.get("_en_c")
        if c is not None and c[0] == k[0] and team in c[1]: return c[1][team]
        if c is None or c[0] != k[0]: c = self._en_c = (k[0], {})
        r = c[1][team] = [v for v in self.v.values() if (v["crew"] or v.get("pcrew")) and self.alive(v) and self.vteam(v) not in (0, team)]   # s8t347: + human-crewed
        return r
    def has_weapon(self, v):
        """v59z147: a seat of vehicle v carries a weapon that fires something (vehicles_<mod>.json; a horn has att_direct -1 and velocity 0) -
        the same rule as Crew.has_weapon (v59z139)"""
        c_ = self.__dict__.setdefault("_hasw", {}); k_ = (v.get("name") or "").lower()
        if k_ not in c_:
            d_ = (self.data.get("vehicles") or {}).get(k_) or {}
            c_[k_] = any((w.get("att_direct") is not None and w["att_direct"] >= 0) or (w.get("velocity") or 0.0) > 0.0
                         for st in (d_.get("seats") or []) if isinstance(st, dict) for w in (st.get("weapons") or []))
        return c_[k_]
    def worth_rounds(self, v):
        """v59z147 (USER 2026-11-20 FH Fall Weiss: 'All these bots were engaging an empty tractor'. FACTS [V log 12:00:34-12:04:00]: an Allied
        bot drove the RedTractor (VTScoutCar, seat weapon RedTractorHorn only [V vehicles_FH.json]) and left it; 22 of the round's 43 VFIGHTs
        then went to the empty tractor (K98 / PzB35(p), ~300 rounds, 10 ended by the 40 s time limit and restarted, hp 50.0/50.0 throughout);
        the Allies did the same to an empty Opelblitz truck): a crewed vehicle, or an empty one that has a gun the enemy could climb back into
        (v52p). An empty UNARMED vehicle is no threat - stealing it stays allowed (abandoned / want_steal), shooting it is not [D]"""
        return self.occupied(v) or self.has_weapon(v)   # s8t347: + other human players
    def abandoned(self, v, team):
        """v52p (USER 2026-11-01: keep firing at an empty enemy tank to destroy it before the enemy climbs back in): an empty, alive,
        mobile armoured vehicle (HUNT_TYPES) whose last crew was the other team. v59z28: a never-crewed vehicle counts when it stands at
        a vehicle spawner whose template for exactly one team is this vehicle (spawn_team)."""
        if v["crew"] or v.get("pcrew") or v.get("vtype") not in HUNT_TYPES or not self.alive(v): return False   # v59z31: cheap tests first (s8t62 profile: 4.3 M calls, 6 s); s8t347: + humans
        # v59z114 (USER 2026-11-16, FH round 2: 'bots shouldn't destroy empty enemy emplacements at capped points'. FACTS [V log]: VFIGHT -> Wz36
        # 't0' (nobody in it) 7x, VFABANDON 'Wz36 empty ... keep firing' 9x, tank guns 182 shots at Wz36 guns; [V vehicles_FH.json] the FH 37 mm
        # AT gun Wz36 is vtype VTArtillery with no engine - HUNT_TYPES ('not stationary guns') let it through by its type): an EMPTY gun that
        # cannot drive is nobody's target - it serves whoever holds the ground it stands on. A manned one is an enemy as before
        if not v.get("mobile"): return False
        lt = self.last_team.get(v["root"])
        if lt is None: lt = self.spawn_team(v)
        return lt in (1, 2) and lt != team
    def spawn_team(self, v):
        """v59z28 (USER s8t59: 'Bots should steal enemy vehicles that are sitting in spawn'): the team whose vehicle this is by the spawner it
        stands at - Maps/<level>/vehicles.json vehicle_spawns(_conquest): pos within SPAWN_AT_M and 'templates' {team: template} naming this
        vehicle for one team only [V data: e.g. Tobruk {'2': 'sherman', '1': 'panzeriv'}] -> 1 / 2, else None"""
        c_ = self.__dict__.setdefault("_spteam", {})
        k_ = (v["root"], round(v["x"]), round(v["z"]))
        if k_ in c_: return c_[k_]
        nm = (v.get("name") or "").lower(); r_ = None
        for s in (self.mapd.get("vehicle_spawns") or []) + (self.mapd.get("vehicle_spawns_conquest") or []):
            p = s.get("pos")
            if not p or math.hypot(p[0] - v["x"], p[2] - v["z"]) > SPAWN_AT_M: continue
            ts = {int(t_) for t_, tp in (s.get("templates") or {}).items() if str(tp).lower() == nm and str(t_) in ("1", "2")}
            if len(ts) == 1: r_ = ts.pop(); break
        if len(c_) > 4000: c_.clear()
        c_[k_] = r_; return r_
    def lr_txt(self, i, root, now):
        """v53t: the last vision ray of bot i at vehicle root: age, kind, hit distance, hit vtable, ray length"""
        lr = self.last_ray.get((i, root))
        if not lr: return "none sent"
        t_, r, L = lr
        return f"{now - t_:.1f} s ago " + ("no reply" if r is None else f"kind {r[0]} dist {r[1]:.1f} of {L:.1f} vt {r[2]}")
    def targets(self, team):
        """v52p: crewed enemy vehicles + abandoned enemy armour (sight rays / VFIGHT). v59z167: the abandoned ones are still SEEN (stealing, v52q)
        but no longer fought - every firing path skips an empty vehicle (USER 2026-11-22: 'Bots shouldn't target empty enemy vehicles').
        v59z175: cached per state packet and team like enemies (102797 calls in the sim profile); callers copy before sorting"""
        s_ = getattr(self.ctx, "s_seq", None); c = self.__dict__.get("_tg_c")
        if c is not None and c[0] == s_ and team in c[1]: return c[1][team]
        if c is None or c[0] != s_: c = self._tg_c = (s_, {})
        r = c[1][team] = self.enemies(team) + [v for v in self.v.values() if self.abandoned(v, team)]
        return r
    # ---- senses: own eyes (rays) + engine noise -> team memory ----
    def senses(self, now, controlled, bots, team_of, view_m, fov_deg):
        pv = self.vis_pend
        if pv is not None:
            gm, reqs0, t0 = pv
            if not self.ctx.ray_ready(gm) and now - t0 < 0.3: return
            self.vis_pend = None; res = self.ctx.ray_take(gm)
            for key, (i, ex, vec, root, L) in reqs0.items():
                r = res.get(key); self.last_ray[(i, root)] = (now, r, L)   # v53t: last sight ray per (bot, vehicle) for VFWAIT
                if r is not None and (r[0] == 0 or r[1] >= L - SEEN_TOL_M):
                    t = team_of(i); v = self.v.get(root)
                    if t in self.known and v: self.known[t][root] = (now, v["x"], v["y"], v["z"], "vision", i); self.ctx.inc("veh_seen")
                    if _inveh(self.ctx.bots.get(i) or {}): self.ctx.inc("veh_seen_crew")   # v59z82
                    self.own_seen[(i, root)] = now; self.own_by.setdefault(i, {})[root] = now   # v58r: + per-bot index; v53u: per-viewer record - known[t][root] holds only the LAST viewer of the team (s7t15: clear rays credited to a teammate)
        if len(self.own_seen) > 4000:
            self.own_seen = {k: ts for k, ts in self.own_seen.items() if now - ts < 5.0}   # v53u
            self.own_by = {i_: {r_: ts for r_, ts in d_.items() if now - ts < 5.0} for i_, d_ in self.own_by.items()}
        for t in (1, 2):
            for v in self.enemies(t):
                if v["speed"] > 0.5 or v["crew"] or v.get("pcrew"):   # engine running when crewed [D]
                    if any(team_of(j) == t and math.hypot(b["x"] - v["x"], b["z"] - v["z"]) <= ENGINE_HEAR_M for j, b in bots.items() if b["kind"] == 2):
                        k = self.known[t].get(v["root"])
                        if not k or k[4] != "vision" or now - k[0] > 1.0: self.known[t][v["root"]] = (now, v["x"], v["y"], v["z"], "engine", None)
            for r in [r for r, k in self.known[t].items() if now - k[0] > MEM_S or r not in self.v]: self.known[t].pop(r)
        reqs = {}
        # v52l: bots in a VFIGHT first, then round robin (was always the same dict order -> fighting bots' sight went stale)
        order = [i for i, b in bots.items() if b["kind"] == 2 and controlled(i)]
        if order:
            k0 = self.__dict__.get("_vrr", 0) % len(order); self._vrr = k0 + 1; order = order[k0:] + order[:k0]
            order.sort(key=lambda j: 0 if ((self.ctx.plan.get(j) or {}).get("state") in ("VFIGHT", "VHUNT") or _inveh(bots[j])) else 1)   # v59z82: + crews (their main gun needs a SEEN target); v59z174: + VHUNT
        # v59z129 ENGAGED PAIRS FIRST (USER Hellendoorn 21:19 pic 2: 'bot tanks were not firing aggressively enough at each other. They were holding
        # fire for too long'. FACTS [V log]: 212 of 331 armour picks were 'known', 194 of them ended without a main-gun shot, SEEN picks fired after
        # 2 s median; veh_vis_rays 144636 in 13.7 min = 176 /s for ~60 viewers x ~15 enemy vehicles at VIS_EVERY_S - a crew's pair came round about
        # every 1.3 s while 'seen' lasts SEEN_S 0.8 s): each crew's current vehicle target (ctx.crew_tgt, crew.turret) gets its ray first
        ct_ = self.ctx.__dict__.get("crew_tgt") or {}
        for i, (root, ts_) in list(ct_.items()):
            b = bots.get(i); v = self.v.get(root)
            if b is None or v is None or now - ts_ > 2.0 or now - self._vt.get((i, root), 0) < VIS_EVERY_S or len(reqs) >= VIS_RAYS: continue
            ex = (b["x"], b["y"] + 0.65, b["z"]); vec = (v["x"] - ex[0], v["y"] + aim_up(v) - ex[1], v["z"] - ex[2])
            L = math.sqrt(sum(c * c for c in vec)); ro = b.get("ray_off") or 0.0
            if L < 1.0 or L > view_m: continue
            if ro and L > ro + SEEN_SHORT_M + 1.0:
                ex = (ex[0] + vec[0] / L * ro, ex[1] + vec[1] / L * ro, ex[2] + vec[2] / L * ro); vec = (v["x"] - ex[0], v["y"] + aim_up(v) - ex[1], v["z"] - ex[2]); L = math.sqrt(sum(c * c for c in vec))
            f = max(0.0, L - SEEN_SHORT_M) / L
            self._vt[(i, root)] = now; reqs[f"v{i}_{len(reqs)}"] = (i, ex, (vec[0] * f, vec[1] * f, vec[2] * f), root, L - SEEN_SHORT_M); self.ctx.inc("veh_vis_engaged")
        # v59z174 THREATENED INFANTRY FIRST (USER 22:58 quick test, the player's Panzer IV: 'axis infantry made zero attempts to take cover from my tank
        # ... infantry was not using grenades on my tank ... They basically stood in the open as I killed them'. FACTS [V bf42brain.log 22:55:15-22:57:32]:
        # veh_vis_rays +22188, veh_vis_crew +20781 = 94 % of the vehicle sight rays went to crews (they look all round at every enemy vehicle, sorted
        # first); 10 tank kills at 13-39 m, 8 standing; vcover_start +3; Panzershreck bots 31 / 39 died in VHUNT at 21 / 29 m ('VFIGHT end bot39: no own
        # sight for 6 s ... shots 0'); every vehicle reaction of an infantryman (cover / AT fire / grenade, vehicles.decide) needs its OWN sight within
        # 1 s (seen_by)): after the crews' engaged pairs, every soldier on foot gets a ray at its nearest crewed enemy armour (HUNT_TYPES) within
        # COVER_M every VIS_EVERY_S - all round within THREAT_ALLROUND_M (a tank that close is heard), else inside the view cone - up to VIS_THREAT_RAYS
        # per tick; VHUNT bots are sorted with the fighting ones [D]
        arm_ = {t_: [v_ for v_ in self.enemies(t_) if (v_.get("crew") or v_.get("pcrew")) and v_.get("vtype") in HUNT_TYPES and self.alive(v_)] for t_ in (1, 2)}; nthr_ = 0
        if arm_[1] or arm_[2]:
            for i in order:
                if len(reqs) >= VIS_RAYS or nthr_ >= VIS_THREAT_RAYS: break
                b = bots[i]
                if _inveh(b): continue
                al_ = arm_.get(team_of(i)) or []
                if not al_: continue
                v = min(al_, key=lambda v_: (v_["x"] - b["x"]) ** 2 + (v_["z"] - b["z"]) ** 2)
                dx, dz = v["x"] - b["x"], v["z"] - b["z"]; d = math.hypot(dx, dz)
                if d > COVER_M or d < 1.0 or now - self._vt.get((i, v["root"]), 0) < VIS_EVERY_S: continue
                if d > THREAT_ALLROUND_M and abs(((math.degrees(math.atan2(dx, dz)) - aim_hd(b)) + 180) % 360 - 180) > fov_deg: continue
                ex = (b["x"], b["y"] + 0.65, b["z"]); vec = (v["x"] - ex[0], v["y"] + aim_up(v) - ex[1], v["z"] - ex[2])
                L = math.sqrt(sum(c * c for c in vec))
                if L < 1.0: continue
                f = max(0.0, L - SEEN_SHORT_M) / L
                self._vt[(i, v["root"])] = now; reqs[f"v{i}_{len(reqs)}"] = (i, ex, (vec[0] * f, vec[1] * f, vec[2] * f), v["root"], L - SEEN_SHORT_M); nthr_ += 1; self.ctx.inc("veh_vis_threat")
        for i in order:
            b = bots[i]; t = team_of(i)
            if t is None: continue
            tl_ = list(self.targets(t)); fr_ = (self.ctx.plan.get(i) or {}).get("root") if (self.ctx.plan.get(i) or {}).get("state") in ("VFIGHT", "VHUNT") else None
            if fr_ is not None: tl_.sort(key=lambda v_: 0 if v_["root"] == fr_ else 1)   # v53t (USER: AT men 14 m from a Sherman never 'saw' it): own fight target first
            for v in tl_:   # v52p: abandoned enemy armour is looked for too
                dx, dz = v["x"] - b["x"], v["z"] - b["z"]; d = math.hypot(dx, dz)
                if d > view_m or d < 1.0 or now - self._vt.get((i, v["root"]), 0) < VIS_EVERY_S: continue
                # v52s (s6t13: AT VFIGHTs aimed at yaw err 0.0-2.1 but 'seen False' - body hd 44 vs camera ghd -16, -24 vs -83, -108 vs -83:
                # the view cone used the BODY heading, which lags the camera by up to ~60 deg while 'aim' turns it) -> camera heading
                # v59z82 (USER Iwo test s8t154: 'the bot tanks ... still not adequate against human controlled tanks'. FACTS [V s8t154 log]: Japanese
                # Chi-ha / BlackMedal crews picked the player's Sherman 61 times 'known' and once 'SEEN' (all crews: armour 1 SEEN of 62 picks, soldiers
                # 56 of 104 SEEN); 0 Chi-ha main-gun rounds in 5.4 min (crew.py fires only at a SEEN target) while bot20 had it at 75-80 m.
                # [V code] perception.py lets crews look all round for SOLDIERS (inveh_ -> off 0), this vehicle sight still applied the 75 deg cone
                # of aim_hd = gun yaw): a bot in a vehicle looks all round here too (the ray is still required)
                cr_ = _inveh(b)
                if not cr_ and abs(((math.degrees(math.atan2(dx, dz)) - aim_hd(b)) + 180) % 360 - 180) > fov_deg: continue
                if cr_: self.ctx.inc("veh_vis_crew")
                ex = (b["x"], b["y"] + 0.65, b["z"]); vec = (v["x"] - ex[0], v["y"] + aim_up(v) - ex[1], v["z"] - ex[2])
                L = math.sqrt(sum(c * c for c in vec)); ro = b.get("ray_off") or 0.0
                if ro and L > ro + SEEN_SHORT_M + 1.0:   # v53 crew: start outside the own hull [U whether a ray from inside hits it]
                    ex = (ex[0] + vec[0] / L * ro, ex[1] + vec[1] / L * ro, ex[2] + vec[2] / L * ro); vec = (v["x"] - ex[0], v["y"] + aim_up(v) - ex[1], v["z"] - ex[2]); L = math.sqrt(sum(c * c for c in vec))
                f = max(0.0, L - SEEN_SHORT_M) / L
                self._vt[(i, v["root"])] = now; reqs[f"v{i}_{len(reqs)}"] = (i, ex, (vec[0] * f, vec[1] * f, vec[2] * f), v["root"], L - SEEN_SHORT_M)
                if len(reqs) >= VIS_RAYS: break
            if len(reqs) >= VIS_RAYS: break
        if reqs:
            gm = self.ctx.ray_submit({k: (r[0], r[1], r[2]) for k, r in reqs.items()}); self.vis_pend = (gm, reqs, now); self.ctx.inc("veh_vis_rays", len(reqs))
    def seen_by(self, i, team, now, max_age=1.0):
        """vehicles bot i itself saw within max_age s (vision source with this bot as the viewer)."""
        # v53u (s7t15 VFWAIT: last ray 'kind 0' = clear 0.3 s before, yet seen False): known[team][root] keeps ONE viewer per vehicle - every other
        # teammate looking at the same tank overwrote it, so an AT soldier's own clear sight was credited to someone else -> per-viewer own_seen
        # v59z131 (USER 2026-11-18: 'Bots continue to shoot at vehicle wrecks after they destroy them, and wait until the wrecks despawn ... they
        # should immediately change targets'. FACTS [V replay 20261118-002139]: a destroyed vehicle (hp 0) stays an object 10 s; 19 of 58 wrecks
        # took rounds in that time (FlakPanzer 12, HD_XA42 13, Schwimmwagen 11, up to +10 s; Sherman main guns, PanzerIV MG42, Stationary_mg42);
        # [V log 00:26:13] 'CREWHIT bot25 ShermanGunBarrel -> FlakPanzer hp 21.7 -> 0.0', then CREWFIRE at it 00:26:14 and CREWMISS 'hp 0.0 -> 0.0':
        # the brain had hp 0 but its sight list (here) and the team list (known_for) did not test alive): a destroyed vehicle is in neither
        return [self.v[r] for r, ts in list((self.own_by.get(i) or {}).items()) if now - ts < max_age and r in self.v and self.alive(self.v[r])]   # v58r audit (perf): per-bot index - the scan of every (bot, vehicle) pair ran ~60x per tick
    def sees(self, i, root, now, max_age=1.0):
        """v53u: bot i itself had a clear sight ray at vehicle root within max_age s"""
        ts = self.own_seen.get((i, root)); return ts is not None and now - ts < max_age
    def known_for(self, team, now):
        return [self.v[r] for r, k in self.known.get(team, {}).items() if now - k[0] < MEM_S and r in self.v and self.alive(self.v[r])]   # v59z131: not a wreck

def _inveh(b):
    """v59z82: bot row b sits in a vehicle (same test as perception.py inveh_)"""
    return b.get("veh") not in (None, "0x00000000", "0")

def lead_aim(b, v, speed_proj, g_eff, eye):
    """aim direction (dx, dz) and elevation (deg) at vehicle v from bot b for a projectile of speed speed_proj under gravity g_eff,
    leading the vehicle's velocity (from successive positions) by the flight time. Flat-fire approximation [D]."""
    tx, ty, tz = v["x"], v["y"] + aim_up(v), v["z"]; d = math.hypot(tx - b["x"], tz - b["z"])
    tof = d / speed_proj if speed_proj else 0.0
    if v.get("speed", 0) > 0.5 and v.get("fx") is not None:   # heading of the hull = direction of travel [U: may reverse]
        n = math.hypot(v["fx"], v["fz"]) or 1.0; tx += v["fx"] / n * v["speed"] * tof; tz += v["fz"] / n * v["speed"] * tof
        d = math.hypot(tx - b["x"], tz - b["z"])
    dh = ty - (b["y"] + eye); el = ballistic_el(d, dh, speed_proj, g_eff)
    return tx - b["x"], tz - b["z"], el, d

def ballistic_el(d, dh, v, g):
    """v52e (USER 2026-11-01: rockets missed tanks HIGH - account for the arc): exact LOW-arc launch elevation (deg) for horizontal distance d,
    target height above the launch point dh, launch speed v, gravity g (no drag; Bazooka / Panzershreck data: velocity 50, projectile
    gravityModifier 0.2, launched from the camera = fireInCameraDof 1). tan(el) = (v^2 - sqrt(v^4 - g (g d^2 + 2 dh v^2))) / (g d).
    No solution (out of reach) -> 45 deg; g = 0 -> straight line."""
    if d <= 0.1: return math.degrees(math.atan2(dh, max(d, 0.1)))
    if not v or not g: return math.degrees(math.atan2(dh, d))
    disc = v ** 4 - g * (g * d * d + 2 * dh * v * v)
    if disc < 0: return 45.0
    return math.degrees(math.atan((v * v - math.sqrt(disc)) / (g * d)))
def ballistic_el_high(d, dh, v, g):
    """v59z199 (mortars: elevation 36-86 deg only): the HIGH-arc launch elevation (deg), tan(el) = (v^2 + sqrt(disc)) / (g d); None out of reach"""
    if d <= 0.1 or not v or not g: return None
    disc = v ** 4 - g * (g * d * d + 2 * dh * v * v)
    if disc < 0: return None
    return math.degrees(math.atan((v * v + math.sqrt(disc)) / (g * d)))
def ballistic_reach(d, dh, v, g):
    """v59z199: True when a shell of speed v under gravity g can reach (d, dh) at all"""
    return bool(v and g) and v ** 4 - g * (g * d * d + 2 * dh * v * v) >= 0

class VehFight:
    """Infantry vs vehicles. States: VFIGHT (anti-armour firearm), VCOVER (no means to hurt it: get out of its sight)."""
    def __init__(self, ctx, veh, weapons, items, fighter, mover, cover_jobs, cover_pending, nav, perc, hits, fm):
        self.ctx, self.veh, self.weapons, self.items, self.fighter, self.mover = ctx, veh, weapons, items, fighter, mover
        self.cover_jobs, self.PENDING, self.nav, self.perc, self.hits, self.fm = cover_jobs, cover_pending, nav, perc, hits, fm
        self.cool = {}; self.no_prone = set()
        self.hide_s = {}; self.push_until = {}; self.sol_of = {}   # v59z178 sol_of: bot -> soldier object last seen in decide; v59z177 (v59z176 per vehicle): bot -> [seconds hidden from any vehicle, last episode end]; bot -> push-on end
        self.stolen = {}; self.nosteal = {}; self.use_rep = {}   # v52q: bot -> stolen root; root -> time steal refused; bot -> (reply, time)
        # v53: no own "use " handler - core.Ctx gives a packet to the FIRST matching handler only; bf42brain._use_reply forwards to _use_reply
        ctx.on("aimpw ", lambda d: (ctx.inc("aimpw_replies"), ctx.log("AIMPW " + d.strip()) if ctx.stats.get("aimpw_replies", 0) <= 6 else None))   # v52j: weapons whose prone shot never launched (round recorder) -> crouch at best
    def team(self, i): return self.hits.team.get(i)
    def att_obj(self, i):
        """v59z176: (x, z, cp) of the point this bot attacks (its last objective, not held by its team), else None (defender / no objective)"""
        oi_, ox_ = getattr(self.fighter, "obj_info", None), getattr(self.fighter, "obj_xz", None)
        if oi_ is None or ox_ is None: return None
        inf_ = oi_(i)
        if not inf_ or inf_.get("ours"): return None
        p_ = ox_(i)
        return (p_[0], p_[1], inf_.get("cp")) if p_ else None
    def _use_reply(self, d):
        p = d.split()
        try: self.use_rep[int(p[1])] = (" ".join(p[2:]), time.time())
        except (IndexError, ValueError): pass
    def steal_safe(self, i, b, v, now):
        """v52q: None if safe, else the reason. Safe = this bot saw no enemy soldier < 1.5 s ago, no danger (shots / hits), its team knows no
        enemy soldier within STEAL_SAFE_M of the vehicle (memory < 12 s) and no crewed enemy vehicle within STEAL_VEH_SAFE_M of it."""
        t = self.team(i); pc = self.perc
        at_spawn = self.veh.last_team.get(v["root"]) is None and self.veh.spawn_team(v) is not None   # v59z28: never crewed, at its spawner
        safe_m = STEAL_SPAWN_SAFE_M if at_spawn else STEAL_SAFE_M
        if pc is not None:
            sv = pc.seen.get(i)
            if sv and now - sv[1] < 1.5: return "enemy in sight"
            dg = pc.danger(i, b, now, self.hits)
            if dg: return "danger " + dg
            for e, m in (pc.mem.get(t) or {}).items():
                if isinstance(e, tuple) or now - m[3] > 12.0 or not pc._obj(e): continue
                if math.hypot(m[0] - v["x"], m[2] - v["z"]) < safe_m: return f"enemy soldier {math.hypot(m[0] - v['x'], m[2] - v['z']):.0f} m from it"
        for o in self.veh.enemies(t):
            k = self.veh.known.get(t, {}).get(o["root"])
            if k and now - k[0] < 12.0 and math.hypot(o["x"] - v["x"], o["z"] - v["z"]) < STEAL_VEH_SAFE_M: return f"enemy {o['name']} {math.hypot(o['x'] - v['x'], o['z'] - v['z']):.0f} m from it"
        return None
    def steal_point(self, v, back):
        n = math.hypot(v["fx"], v["fz"]) or 1.0
        return (round(v["x"] - v["fx"] / n * back, 1), round(v["z"] - v["fz"] / n * back, 1))
    def want_steal(self, i, b, v, now):
        """v52q -> True if a STEAL plan was started for abandoned enemy armour v."""
        t = self.team(i)
        if not self.veh.abandoned(v, t) or now - self.nosteal.get(v["root"], -1e9) < 120.0 or b.get("veh") not in (None, "0x00000000", "0"): return False
        if any(p and p.get("state") == "STEAL" and p.get("root") == v["root"] for j, p in self.ctx.plan.items() if j != i): return False
        if v["root"] in self.stolen.values(): return False
        d = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
        if d > STEAL_MAX_M: return False
        why = self.steal_safe(i, b, v, now)
        if why:
            self.ctx.inc("steal_unsafe"); sl = self.__dict__.setdefault("_sul", {})
            if now - sl.get(v["root"], -1e9) > 5.0: sl[v["root"]] = now; self.ctx.log(f"STEALNO bot{i} {v['name']} {d:.0f} m: {why}")   # v52s: why not (every 5 s per vehicle)
            return False
        g = self.steal_point(v, STEAL_BACK_M)
        p = self.nav.astar_xz(b["x"], b["z"], g[0], g[1], max_exp=VHUNT_ASTAR_EXP) if self.nav is not None else None
        if p is None: self.ctx.inc("steal_nopath"); self.nosteal[v["root"]] = now; return False
        self.ctx.plan[i] = dict(state="STEAL", root=v["root"], t0=now, path=p, goal=g, vpos=(v["x"], v["z"]), tries=0, tu=0.0, back=STEAL_BACK_M)
        self.ctx.inc("steal_start"); self.ctx.log(f"STEAL bot{i} -> {v['name']} (abandoned, last crew team {self.veh.last_team.get(v['root'])}) {d:.0f} m, hp {v.get('hp')}/{v.get('hpmax')}: rear point {g}")
        return True
    def steal_step(self, i, b, pl, now):
        ctx = self.ctx; v = self.veh.v.get(pl["root"]); t = self.team(i)
        def end(why, refuse=False):
            ctx.log(f"STEAL end bot{i}: {why} after {now - pl['t0']:.1f} s"); ctx.inc("steal_end_" + why.split()[0])
            if refuse and v is not None: self.nosteal[v["root"]] = now
            self.cool[i] = now + (0.0 if refuse else 3.0); ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); ctx.plan.pop(i, None)
        if b.get("bseat") == 1 or b.get("veh") not in (None, "0x00000000", "0"):   # in a seat: stolen
            self.stolen[i] = pl["root"]; ctx.inc("steal_entered"); ctx.plan.pop(i, None)
            ctx.log(f"STEAL bot{i} IN {v['name'] if v else pl['root']} after {now - pl['t0']:.1f} s (veh {b.get('veh')} bseat {b.get('bseat')} nest {b.get('gnest')} gun {'yes' if b.get('gun') is not None else 'no'})"); return
        if v is None or not self.veh.alive(v): return end("vehicle gone/destroyed")
        if v["crew"] or v.get("pcrew"): return end("someone got in (crew %s, team %s)" % (v["crew"] or v.get("pcrew"), self.veh.vteam(v)))
        if now - pl["t0"] > STEAL_MAX_S: return end("time limit", refuse=True)
        why = self.steal_safe(i, b, v, now)
        if why: return end("unsafe: " + why, refuse=True)   # [D] refuse -> the next decide destroys it instead
        rep = self.use_rep.get(i)
        if rep and rep[1] >= pl.get("tu_wall", 1e18):
            pl["tu_wall"] = 1e18; ctx.log(f"STEAL bot{i} use reply: {rep[0]}"); ctx.inc("steal_reply_" + rep[0].split()[0][:12] if rep[0] else "steal_reply_x")
            if rep[0].startswith("wrongteam"): return end("wrongteam (the game refuses this team)", refuse=True)
            if rep[0].startswith("noentry"):
                pl["back"] = max(0.0, pl["back"] - 0.8); pl["goal"] = self.steal_point(v, pl["back"]); pl["path"] = None   # [D] closer to the centre
        if math.hypot(v["x"] - pl["vpos"][0], v["z"] - pl["vpos"][1]) > 2.0: pl["vpos"] = (v["x"], v["z"]); pl["goal"] = self.steal_point(v, pl["back"]); pl["path"] = None
        g = pl["goal"]; dg = math.hypot(g[0] - b["x"], g[1] - b["z"])
        if dg < 0.8:
            ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
            if now - pl["tu"] > 1.2:
                if pl["tries"] >= STEAL_TRIES: return end(f"not entered after {STEAL_TRIES} tries", refuse=True)
                pl["tu"] = now; pl["tries"] += 1; pl["tu_wall"] = time.time() - 0.05; ctx.send(f"use {i}"); ctx.inc("steal_use")
            return
        if pl.get("path") is None:
            p = self.nav.astar_xz(b["x"], b["z"], g[0], g[1], max_exp=VHUNT_ASTAR_EXP) if self.nav is not None else None
            if not p: p = [g] if (p is not None or dg < 4.0) else None   # [D] same cell / last metres: straight
            if not p: return end("no path", refuse=True)
            pl["path"] = p
        pth = pl["path"]
        while pth and math.hypot(pth[0][0] - b["x"], pth[0][1] - b["z"]) < 0.8: pth.pop(0)
        if not pth: pth.append(g)
        pl["target"] = pth[0]; pl["wp2d_pts"] = pth[:6]; self.mover.step(i, b, pl, now); ctx.inc("steal_ticks")
    def at_index(self, i):
        ix = self.weapons.best_firearm(i, True)
        return ix
    # ---- s8t332 AT items by the side they hit (switch atitem; RULE at the top) ----
    @staticmethod
    def _atitem_on(gren):
        """switch atitem and the grenade code's per-target item choice (grenade.GRENPICK_ON: vfilt / vover act inside pick)"""
        if not ATITEM_ON or gren is None or not hasattr(gren, "vfilt") or getattr(gren, "veh", None) is None: return False
        try:
            from . import grenade as _gm; return bool(_gm.GRENPICK_ON)
        except Exception: return False
    @staticmethod
    def hit_sector(v, b):
        """s8t332 -> (side of vehicle v a shot from bot b hits, angle off its facing deg): 'top' from ATITEM_TOP_DEG above, else front < AT_FRONT_DEG,
        rear > 180 - AT_FRONT_DEG, side between [D]"""
        n = math.hypot(v["fx"], v["fz"]) or 1.0; dx, dz = b["x"] - v["x"], b["z"] - v["z"]; d = math.hypot(dx, dz)
        off = math.degrees(math.acos(max(-1.0, min(1.0, (dx * v["fx"] + dz * v["fz"]) / (n * max(d, 0.1))))))
        if b.get("y") is not None and v.get("y") is not None and math.degrees(math.atan2(b["y"] - v["y"], max(d, 0.1))) >= ATITEM_TOP_DEG: return "top", off
        return ("front" if off < AT_FRONT_DEG else "rear" if off > 180.0 - AT_FRONT_DEG else "side"), off
    def want_at_item(self, i, b, v, d, now, gren):
        """s8t332 -> True when a GREN plan with an AT item (or a GFLANK to a side it can hurt) started for crewed vehicle v. The item, its range window,
        cooldown, count and teammate checks are grenade.want_vehicle's (A); here only which side and which damageMod (gren.vover / gren.vfilt)."""
        if not (v.get("crew") or v.get("pcrew")): return False
        sol = b.get("sol")
        ats = [c for c in gren.cands(i) if c[3] and c[3].get("cls") in _AT_CLASSES and gren.left(i, sol, c[2]) > 0]
        if not ats: return False
        sec, off = self.hit_sector(v, b)
        cells = {c[2]: (self.veh.dmg_sector(c[2], v, sec) or 0.0) for c in ats}
        def log_(k, s):
            lk_ = self.__dict__.setdefault("_atlog", {}); kk_ = (i, v.get("root"), k)
            if now - lk_.get(kk_, -1e9) > ATITEM_LOG_S: lk_[kk_] = now; self.ctx.log(s)
        if max(cells.values()) >= AT_SECTOR_MIN:
            gren.vover = (v["root"], cells, AT_SECTOR_MIN); gren.vfilt = lambda inf: bool(inf) and inf.get("cls") in _AT_CLASSES
            try: r_ = gren.want_vehicle(i, b, v, d, now)
            finally: gren.vover = None; gren.vfilt = None
            if r_:
                pl_ = self.ctx.plan.get(i) or {}; wn_ = pl_.get("wname")
                self.ctx.inc("vfight_atitem_start")
                self.ctx.log(f"VFATITEM bot{i} -> {v['name']} {d:.0f} m, {sec} ({off:.0f} deg off its facing): {wn_} ({pl_.get('cls') or (gren.info(wn_) or {}).get('cls')}) "
                             f"damageMod {cells.get(wn_)} on that side (base material {self.veh.dmg(wn_, v)})")
                return True
            self.ctx.inc("vfight_atitem_no"); return False
        names = list(cells)
        other = [s for s in ("side", "rear", "top") if s != sec and any((self.veh.dmg_sector(nm_, v, s) or 0.0) >= AT_SECTOR_MIN for nm_ in names)]
        txt_ = ", ".join(f"{nm_} ({(gren.info(nm_) or {}).get('cls')}) {cells[nm_]}" for nm_ in names)
        to_ = [s for s in other if s in ("side", "rear")]
        if sec == "front" and to_ and (v.get("speed") or 0.0) <= ATITEM_FLANK_MPS:   # gun_flank goes round from in front (its side / rear points); it ends outside the arc
            if self.gun_flank(i, b, v, d, now, at_=True):
                self.ctx.inc("vfight_atitem_flank")
                log_("flank", f"VFATITEM bot{i} -> {v['name']} {d:.0f} m: {sec} too hard ({txt_} < {AT_SECTOR_MIN:g}) - flanks to its {to_[0]}"); return True
        self.ctx.inc("vfight_atitem_front_skip" if sec == "front" else "vfight_atitem_skip")
        log_("skip", f"VFATITEM bot{i} -> {v['name']} {d:.0f} m: {sec} too hard ({txt_} < {AT_SECTOR_MIN:g}), other sides {other or 'none'}, speed {v.get('speed', 0.0):.1f} - no AT item")
        return False
    def decide(self, i, b, pl, now, sees_enemy, eng=None, gren=None):
        """-> True if a vehicle plan was started (caller continues)."""
        s_ = b.get("sol")   # v59z178: a new soldier (respawn) starts with an empty hiding budget and no push (s8t268: bot55's budget held its dead body's 20 s)
        if s_ is not None:
            if self.sol_of.get(i, s_) != s_: self.hide_s.pop(i, None); self.push_until.pop(i, None)
            self.sol_of[i] = s_
        t = self.team(i)
        if t is None or now < self.cool.get(i, 0): return False
        st = (pl or {}).get("state")
        if st in ("VFIGHT", "VCOVER", "GREN", "HEAL", "REPAIR", "VEXP", "MINE", "HEALGO", "WIN", "VHUNT", "DISARM", "STEAL", "GFLANK", "DOORGREN", "BREACH"): return False   # v59z198: + BREACH
        mine = [v_ for v_ in self.veh.seen_by(i, t, now, 1.0) if v_.get("vtype") not in PLANE_VTS_INF]   # s8t51 (USER s8t50: 'Infantry should not engage planes'; FACT s8t50: 589 of 924 VFIGHT/VFIRE/VHUNT lines were on SBD-T)
        if not mine: return False
        # v52n (USER: tanks not targeted; s6t8: 10 of 13 AT fights went to Stationary_mg42): crewed mobile armour (HUNT_TYPES) before
        # stationary guns, then nearest [D]
        # v52p: crewed armour, then abandoned enemy armour, then the rest
        key_ = lambda v_: (0 if ((v_["crew"] or v_.get("pcrew")) and v_.get("vtype") in HUNT_TYPES) else 1 if self.veh.abandoned(v_, t) else 2, math.hypot(v_["x"] - b["x"], v_["z"] - b["z"]))
        v = min(mine, key=key_)
        d = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
        if self.veh.abandoned(v, t) and self.want_steal(i, b, v, now): return True   # v52q: steal before destroying
        if not (v["crew"] or v.get("pcrew")):   # v59z167 (USER 2026-11-22: 'Bots shouldn't target empty enemy vehicles' - replaces v52p 'keep firing at an empty enemy tank'
            # and v59z147's armed / unarmed split): an empty vehicle is stolen (above) or left alone - only crewed ones are fought
            self.ctx.inc("vfight_skip_empty"); mine = [v_ for v_ in mine if v_["crew"] or v_.get("pcrew")]
            if not mine: return False
            v = min(mine, key=key_); d = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
        if gren is not None: self.gren = gren
        if v.get("vtype") == "VTDefGun" and gren is not None and self.want_door(i, b, v, d, now, gren): return True   # v59z28: grenade into its door
        ix = self.at_index(i)
        if ix is not None and v.get("vtype") == "VTATGun" and (v["crew"] or v.get("pcrew")) and d > GFLANK_AT_FIRE_M:   # v58g (USER s7t30: AT men miss most shots at a Pak-40)
            return self.gun_flank(i, b, v, d, now, at_=True)   #   s7t30 FACT: 13 bazooka rockets from 96-99 m, the Pak's hp unchanged -> get within GFLANK_AT_FIRE_M first
        if ix is not None:
            nm = self.items.by_index(i).get(ix); it = self.veh.item(nm); dm = self.veh.dmg(nm, v)
            rng = min(AT_RANGE_CAP, self.perc_view(), (it or {}).get("ai_max") or AT_RANGE_CAP)
            if (dm is None or dm > 0) and d <= rng:
                self.ctx.plan[i] = dict(state="VFIGHT", root=v["root"], t0=now, ix=ix, wname=nm, shots=0, aim_ok=None, rl=0.0, hp0=v.get("hp"), rng=rng)
                self.ctx.inc("vfight_start"); self.ctx.log(f"VFIGHT bot{i} -> {v['name']} t{self.veh.vteam(v)} {d:.0f} m with {nm} (damageMod {dm}) hp {v.get('hp')}/{v.get('hpmax')}")
                return True
        if self._atitem_on(gren) and self.want_at_item(i, b, v, d, now, gren): return True   # s8t332 (agent B): AT launcher / AT grenade by the side it hits
        if v.get("vtype") == "VTATGun" and self.danger_near(i, b, now): self.ctx.inc("atgun_task_skip_danger"); return False   # v58w: being shot at from close -> no flank / explosive run at the gun
        if v.get("vtype") == "VTATGun":   # v58 (USER 2026-11-02 s7t23): no small arms at the gun itself - engineers blow it up, the rest get behind it
            if not (v["crew"] or v.get("pcrew")): return False   #   and shoot the gunner (s7t23 FACT: 656 rifle / BAR / Sten / bazooka shots at a Pak40, its hp read 50/50 throughout)
            if eng is not None and eng.want_exp(i, b, v, d, now): return True
            return self.gun_flank(i, b, v, d, now)
        if eng is not None and getattr(eng, "want_ambush", None) and eng.want_ambush(i, b, v, now): return True   # v59z62g (USER s8t126): a mine in a passing vehicle's path
        ix2 = self.weapons.best_firearm(i, False)   # small arms that DO hurt this vehicle (damage table, e.g. rifle 219 vs scout car 45 = 1.0)
        # v59z170 (USER 2026-11-22 19:40 notes: bots missed every shot at the player on the bunker MG42, only rockets connected. FACTS [V log 20:01:16-
        # 20:02:58]: 16 bots in 226 VFIGHT / VFIRE lines '-> Stationary_mg42 ... with K98 / Mp40 (small arms, damageMod 1.0 / 0.5)' - they shot the
        # GUN (its hp 45 -> 29.5), not the man behind it; the player had no position while seated (DLL humanMat read P+0x64 = the gun PCO -> S row
        # '- - -', fixed in DLL v105e)): no small-arms fight with a crewed stationary MG - its gunner is shot as a soldier (the v58 AT-gun rule) [D]
        if ix2 is not None and v.get("vtype") == "VTStationaryMG" and (v.get("crew") or v.get("pcrew")): self.ctx.inc("vfight_skip_mgnest_smallarms"); ix2 = None
        if ix2 is not None and not sees_enemy:
            nm2 = self.items.by_index(i).get(ix2); dm2 = self.veh.dmg(nm2, v)
            if dm2 and d <= min(self.perc_view(), AT_RANGE_CAP):
                self.ctx.plan[i] = dict(state="VFIGHT", root=v["root"], t0=now, ix=ix2, wname=nm2, shots=0, rounds=0, aim_ok=None, rl=0.0, hp0=v.get("hp"),
                                        rng=min(self.perc_view(), AT_RANGE_CAP))   # [D] review s8t332: the range the small-arms fight started with
                self.ctx.inc("vfight_start_smallarms"); self.ctx.log(f"VFIGHT bot{i} -> {v['name']} t{self.veh.vteam(v)} {d:.0f} m with {nm2} (small arms, damageMod {dm2}) hp {v.get('hp')}/{v.get('hpmax')}")
                return True
        if eng is not None and eng.want_exp(i, b, v, d, now): return True
        if eng is not None and getattr(eng, "timed_kit", None) is not None and eng.timed_kit(i):
            # s8t332 (agent B, engineer switch timedcharge; USER FH Foy 2026-12-02): v is the crewed armour first (key_), a satchel man may stand 8 m from
            # a crewed enemy gun he can blow up while v is out of his reach -> the other crewed enemy static guns he sees, nearest first, within EXP_SEEK_M
            from .engineer import EXP_SEEK_M as _esm
            for o_ in sorted((o_ for o_ in mine if o_ is not v and (o_["crew"] or o_.get("pcrew")) and eng.static_gun(o_) and self.veh.vteam(o_) not in (0, t)),
                             key=lambda o_: math.hypot(o_["x"] - b["x"], o_["z"] - b["z"])):
                do_ = math.hypot(o_["x"] - b["x"], o_["z"] - b["z"])
                if do_ > _esm: break
                if eng.want_exp(i, b, o_, do_, now): self.ctx.inc("vexp_timed_other_gun"); return True
        if gren is not None:
            if self._atitem_on(gren):   # s8t332: the AT items had their turn (want_at_item, by the side they hit) - only the others here
                gren.vfilt = lambda inf: not (inf and inf.get("cls") in _AT_CLASSES)
                try: r_g = gren.want_vehicle(i, b, v, d, now)
                finally: gren.vfilt = None
            else: r_g = gren.want_vehicle(i, b, v, d, now)
            if r_g: return True
        # v59z63 (USER s8t132: 'I had a few rampages with the sherman ... defending infantry versus tanks (use cover more/hide more)'). FACT [V s8t132
        # HUMANHIT / HUMANTANK]: the human's Sherman hit 41 soldiers with a known state - 37 standing (pose 0), mostly UNDERFIRE 9 / OBJHOLD 9 / OBJ 7 /
        # FIGHT 4; its kills lay 24-378 m, 15 of 20 at 50-100 m; the 84 VCOVER starts were all within the COVER_M 60 m rule. Cover also needs no
        # enemy in sight, and a tank's crew (the human 'H' in the hull) is a seen enemy [U how often that blocked it]. Now: the crew of a seen
        # enemy vehicle does not count as an infantry fight, and the cover radius is COVER_M 110 m [D]
        # v59z178 (FACT [V 23:47-00:08 Mimoyecques log]: 26 of 104 VCOVER starts were from crews a rifle can hit - Stationary_mg42 10 (VTStationaryMG),
        # flak38 10 (VTAAGun), R75 4 / HD_XA42 2 (VTScoutCar, one at 17 m); vcover_crew_not_inf 2595): the crew of an open gun / car stays an infantry
        # fight (v59z170: 'its gunner is shot as a soldier'); only an enclosed crew (tank, APC ...) does not count [D] [U how many of the 26 were this case]
        if sees_enemy:
            sv_ = self.perc.seen.get(i) if self.perc is not None else None
            cm_ = [m_ for m_ in mine if sv_ is not None and (sv_[0] in (m_.get("crew") or []) or sv_[0] in (m_.get("pcrew") or []))]
            if cm_ and all(m_.get("vtype") in EXPOSED_CREW_VTS for m_ in cm_): self.ctx.inc("vcover_crew_exposed")
            elif cm_: sees_enemy = False; self.ctx.inc("vcover_crew_not_inf")
        if d <= COVER_M and not sees_enemy:   # nothing that hurts it: get out of its sight (an infantry fight in sight keeps priority)
            b2 = dict(b); b2["t"] = (v["x"], v["y"] + aim_up(v), v["z"])
            ao_ = self.att_obj(i)   # v59z176: attackers hide toward their point (cover.HIDE_ADV_*); v59z177: push on after HIDE_CAP_S hidden from ANY vehicles
            if ao_ is not None:
                if now < self.push_until.get(i, 0.0): self.ctx.inc("vcover_skip_push"); return False
                hs_ = self.hide_s.get(i)
                if hs_ and now - hs_[1] < HIDE_CAP_RESET_S and hs_[0] >= HIDE_CAP_S:
                    self.push_until[i] = now + HIDE_PUSH_S; self.hide_s.pop(i, None); self.ctx.inc("vcover_push")
                    self.ctx.log(f"VCOVER push bot{i}: hid {hs_[0]:.0f} s from vehicles (now {v['name']} {d:.0f} m) - pushes on to {ao_[2]} for {HIDE_PUSH_S:.0f} s, hiding from no vehicle"); return False
                b2["obj"] = (ao_[0], ao_[1])
            # v59z177: the other crewed enemy vehicles near the bot (team knowledge + its own sightings), nearest HIDE_OTHERS_N within COVER_M
            oth_ = {o_["root"]: o_ for o_ in list(self.veh.known_for(t, now)) + mine}
            oth_ = sorted((math.hypot(o_["x"] - b["x"], o_["z"] - b["z"]), o_["root"]) for o_ in oth_.values()
                          if o_["root"] != v["root"] and (o_["crew"] or o_.get("pcrew")) and self.veh.vteam(o_) != t and o_.get("vtype") not in PLANE_VTS_INF)
            oth_ = [self.veh.v[r_] for dd_, r_ in oth_[:HIDE_OTHERS_N] if dd_ <= COVER_M and r_ in self.veh.v]
            if oth_: b2["t2"] = [(o_["x"], o_["y"] + aim_up(o_), o_["z"]) for o_ in oth_]
            # v59z175 (USER: 'Simply going prone without concealment or cover ... is not a great idea ... They should instead prioritize finding concealment
            # or cover to get out of the tanks line of sight' - replaces v59z174's prone-in-place fallback): cover.plan_hide_g - out of the vehicle's line
            # of sight up to 26-30 m away (crouched, else prone behind a low blocker), already hidden -> stay, none -> fall back away from it [D]
            r = self.cover_jobs.get(i, b2, False, now, hide=True)
            if r is self.PENDING: return False
            if r is None or r[2] is None: self.ctx.inc("vcover_nospot"); self.cool[i] = now + 3.0; return False
            best = r[2]; pose_ = best[3] if len(best) > 3 else "crouch"
            self.ctx.plan[i] = dict(state="VCOVER", target=(best[1], best[2]), root=v["root"], t0=now, why=f"vehicle {v['name']} {d:.0f} m", hpose=pose_)
            if pose_ == "here": self.ctx.plan[i]["arr"] = now; self.ctx.set_pose(i, "crouch"); self.ctx.posed.add(i)
            self.ctx.inc("vcover_start"); self.ctx.inc("vcover_" + pose_)
            g_ = best[4] if len(best) > 4 else 0.0
            if ao_ is not None and g_ >= 6.0: self.ctx.inc("vcover_advance")
            self.ctx.log(f"VCOVER bot{i} from {v['name']} {d:.0f} m -> " + ("already out of its sight, stays" if pose_ == "here" else f"{'falls back' if pose_ == 'retreat' else pose_ + ' out of its sight'} {best[0]:.0f} m ({best[1]:.1f},{best[2]:.1f})")
                         + (f" {g_:.0f} m toward {ao_[2]}" if ao_ is not None and g_ >= 6.0 else "")
                         + ("" if len(best) <= 5 else f", hidden from all {len(oth_) + 1} vehicles" if best[5] == 0 else f", {best[5]} other vehicle(s) still see it")
                         + f" [veh {v['root']}]")   # v59z177: which vehicle (two of the same name were indistinguishable)
            if len(best) > 5: self.ctx.inc("vcover_multi_all" if best[5] == 0 else "vcover_multi_partial")
            return True
        return False
    def _near_known(self, i, b, now):
        """v58q: perception.near_known (team memory, VHUNT_MEM_S) or None when perception has no team memory"""
        pc = getattr(self, "perc", None)
        return pc.near_known(i, b, now, VHUNT_MEM_S) if pc is not None and hasattr(pc, "near_known") else None
    def hunt(self, i, b, pl, now, near_enemy_m):
        """v52m (USER 2026-11-01: tanks still not targeted; s6t7: 0 AT VFIGHTs with ~15 AT soldiers and crewed enemy tanks on the map - AT
        soldiers only reacted to tanks inside their own view, nothing sent them after tanks their team knew of). -> VHUNT plan or False."""
        t = self.team(i)
        if t is None or now < self.cool.get(i, 0): return False
        hk = self.__dict__.setdefault("_hk", {})
        if now - hk.get(i, 0) < 1.0: return False   # [D] check each bot at most once per second (best_firearm cost)
        hk[i] = now
        st = (pl or {}).get("state")
        if st not in (None, "HOLD", "OBJ", "OBJHOLD", "WINHOLD", "FIGHT", "FMOVE", "HUNT", "MOVE"): return False
        if near_enemy_m is not None and near_enemy_m < VHUNT_INF_M: return False
        nk_ = self._near_known(i, b, now)   # v58q: an enemy the TEAM knows of this close (not only one this bot saw < 1.5 s ago) -> no hunt
        if nk_ is not None and nk_ < VHUNT_INF_M: self.ctx.inc("vhunt_skip_known"); return False
        if self.at_index(i) is None: return False
        hunters = {}
        for p in self.ctx.plan.values():
            if p and p.get("state") in ("VHUNT", "VFIGHT"): hunters[p.get("root")] = hunters.get(p.get("root"), 0) + 1
        best = None
        for v in self.veh.known_for(t, now):
            if not (v["crew"] or v.get("pcrew")) or not self.veh.alive(v) or self.veh.vteam(v) in (0, t) or v.get("vtype") not in HUNT_TYPES: continue
            if hunters.get(v["root"], 0) >= VHUNT_MAX_PER: continue
            d = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
            if d <= VHUNT_M and (best is None or d < best[0]): best = (d, v)
        if not best: return False
        d, v = best
        self.ctx.plan[i] = dict(state="VHUNT", root=v["root"], t0=now, vpos=None, path=None, goal=None)
        self.ctx.inc("vhunt_start"); self.ctx.log(f"VHUNT bot{i} ({self.items.by_index(i).get(self.at_index(i))}) -> {v['name']} t{self.veh.vteam(v)} known {d:.0f} m, crew {v['crew']}, hp {v.get('hp')}")
        return True
    def hunt_step(self, i, b, pl, now, sees_enemy, near_enemy_m, eng=None, gren=None):
        ctx = self.ctx; v = self.veh.v.get(pl["root"]); t = self.team(i)
        def end(why, cool=4.0):
            ctx.log(f"VHUNT end bot{i}: {why} after {now - pl['t0']:.1f} s"); ctx.inc("vhunt_end_" + why.split()[0]); self.cool[i] = now + cool; ctx.plan.pop(i, None)
        if v is None or not (v["crew"] or v.get("pcrew")) or not self.veh.alive(v): return end("target gone / empty / destroyed")
        if now - pl["t0"] > VHUNT_MAX_S: return end("time limit")
        if near_enemy_m is not None and near_enemy_m < VHUNT_INF_M: return end(f"enemy soldier at {near_enemy_m:.0f} m")
        nk_ = self._near_known(i, b, now)   # v58q (s7t39: hunts ended for a soldier at 27-30 m restarted 4-5 s later once he was out of own sight)
        if nk_ is not None and nk_ < VHUNT_INF_M: return end(f"enemy soldier known at {nk_:.0f} m")
        k = self.veh.known.get(t, {}).get(v["root"])
        if not k or now - k[0] > 10.0: return end("team lost the vehicle")
        ix_ = self.at_index(i); it_ = self.veh.item(self.items.by_index(i).get(ix_)) or {}
        rng_ = min(AT_RANGE_CAP, self.perc_view(), it_.get("ai_max") or AT_RANGE_CAP)
        if self.veh.seen_by(i, t, now, 1.0) and math.hypot(v["x"] - b["x"], v["z"] - b["z"]) <= rng_:   # own sight within range -> the normal vehicle fight
            ctx.plan.pop(i, None); ctx.inc("vhunt_sighted")
            if self.decide(i, b, None, now, sees_enemy, eng, gren): ctx.inc("vhunt_to_vfight"); return
            self.cool[i] = now + 2.0; return
        if ix_ is not None: self.items.select(i, ix_, now)   # v52n (s6t8 VFDIAG: hunters walked with the Colt): AT weapon in hand while hunting
        # firing spot: ~VHUNT_STAND_M from the vehicle on the bot's side, turned up to 60 deg toward the vehicle's rear [D]
        # v52n (s6t8: 4 of 8 hunts ended 'no path to a firing spot' after 0.0 s; offline on nav_stalingrad.bin the same spots fail at
        # astar_xz's 5000-expansion cap and succeed at 50000 in 20-45 ms): candidate spots in order (rear-turned, then toward the bot's side,
        # 50/40/60 m), VHUNT_ASTAR_EXP expansions, at most one hunt A* per brain loop; a failed repath keeps the old path [D]
        if pl["vpos"] is None or math.hypot(v["x"] - pl["vpos"][0], v["z"] - pl["vpos"][1]) > VHUNT_REPATH_M: pl["vpos"] = (v["x"], v["z"]); pl["need"] = True
        # v59z31 (s8t62 FACT [V profile]: hunt_step 17.9 s in 3131 sampled calls = astar_xz 454 x 38 ms, worst 2 x 40000 expansions in one
        # loop -> SLOW loops 0.25-0.58 s on Iwo Jima): the search is a job stepped HUNT_EXP_LOOP expansions per brain loop (one hunter per
        # loop as before); the bot keeps its old path / waits meanwhile; same candidates, at most 2 tried per search
        if (pl.get("need") or pl.get("path") is None) and pl.get("job") is None:
            pl["need"] = False
            a_bot = math.atan2(b["x"] - v["x"], b["z"] - v["z"]); a_rear = math.atan2(-v["fx"], -v["fz"])
            da = (a_rear - a_bot + math.pi) % (2 * math.pi) - math.pi; a0 = a_bot + max(-math.radians(60), min(math.radians(60), da))
            cands = []
            for frac in (1.0, 0.5, 0.0):
                for r_ in (VHUNT_STAND_M, VHUNT_STAND_M - 10.0, VHUNT_STAND_M + 10.0):
                    a = a_bot + (a0 - a_bot) * frac; cands.append((round(v["x"] + math.sin(a) * r_, 1), round(v["z"] + math.cos(a) * r_, 1)))
            pl["cands"] = [c for c in cands if self.nav is not None and self.nav.open_k(c[0], c[1], 5) is not None][:2]; pl["tried"] = 0
            pl["job"] = "next"
        if pl.get("job") is not None and ctx.__dict__.get("_hunt_astar_loop") != ctx.__dict__.get("loop_n"):
            ctx._hunt_astar_loop = ctx.__dict__.get("loop_n")
            if pl["job"] == "next":
                pl["job"] = None
                while pl["cands"] and pl["job"] is None:
                    c = pl["cands"].pop(0); pl["tried"] += 1; j_ = self.nav.astar_start(b["x"], b["z"], c[0], c[1], max_exp=VHUNT_ASTAR_EXP)
                    if j_ is not None: j_["goal_c"] = c; pl["job"] = j_
                if pl["job"] is None:
                    pl["job"] = None
                    if pl.get("path") is None: return end(f"no path to a firing spot ({pl['tried']} tried)")
                    ctx.inc("vhunt_repath_keep")
            if isinstance(pl.get("job"), dict) and self.nav.astar_step(pl["job"], HUNT_EXP_LOOP):
                j_ = pl["job"]
                if j_["path"] is not None: pl["spot"] = j_["goal_c"]; pl["goal"] = j_["goal_c"]; pl["path"] = j_["path"]; pl["job"] = None; ctx.inc("vhunt_paths")
                else: pl["job"] = "next" if pl["cands"] else None
                if pl["job"] is None and pl.get("path") is None: return end(f"no path to a firing spot ({pl['tried']} tried)")
                if pl["job"] is None and j_["path"] is None: ctx.inc("vhunt_repath_keep")
        if pl.get("path") is None: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        g = pl["spot"]
        if math.hypot(g[0] - b["x"], g[1] - b["z"]) < 1.5: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return   # at the spot, waiting to see it
        pth = pl["path"]
        while pth and math.hypot(pth[0][0] - b["x"], pth[0][1] - b["z"]) < 1.5: pth.pop(0)
        if not pth: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        pl["target"] = pth[0]; pl["wp2d_pts"] = pth[:6]; self.mover.step(i, b, pl, now); ctx.inc("vhunt_ticks")
    # ---- v58 towed AT guns (Pak 40 / AT25): get behind the gun, then the normal infantry fight shoots the gunner
    def _gun_frame(self, v, b):
        """(fx, fz, angle of the bot off the barrel axis in deg (0 = in front, 180 = behind), side +1/-1). Barrel = the PCO's +z: the Pak40
        collision footprint runs z -3.18 (trail) .. +0.8 (shield) [game data, vehicles_XPack1.json] - its back is the -z side."""
        n_ = math.hypot(v["fx"], v["fz"]) or 1.0; fx, fz = v["fx"] / n_, v["fz"] / n_
        dx, dz = b["x"] - v["x"], b["z"] - v["z"]; al = dx * fx + dz * fz; lat = dx * fz - dz * fx
        return fx, fz, abs(math.degrees(math.atan2(lat, al))), (1.0 if lat >= 0 else -1.0)
    def danger_near(self, i, b, now):
        """v58w (USER 2026-11-02 s7t45: in the open in front of many Allied troops the user was not gunned down; FACTS s7t45 last 30 s: bot53 (BAR)
        fired at him from 68 m, then flanked the Pak40 for 16 s while he kept firing at it ('human fires toward us 68 m'); engineer bot47 started
        VEXP on the Pak40 at 26 m with the human 44 m away firing at it and an enemy bot targeting it (ttk 0.5 s) and died 6 s later): perception's
        immediate-danger reason when its distance is <= AT_TASK_DANGER_M (or not given, e.g. a recent hit) -> reason or None"""
        pc = getattr(self, "perc", None)
        if pc is None or not hasattr(pc, "danger"): return None
        try: r = pc.danger(i, b, now, self.hits)
        except Exception: return None
        if not r: return None
        import re as _re
        m = _re.search(r"(\d+(?:\.\d+)?) m", r)
        return r if (m is None or float(m.group(1)) <= AT_TASK_DANGER_M) else None
    def gun_flank(self, i, b, v, d, now, at_=False):
        """-> True when a GFLANK plan was started: to a point GFLANK_SIDE_M off the gun's side (when the bot is within GFLANK_FRONT_DEG of the
        barrel), then GFLANK_REAR_M behind it. Behind the gun already (> GFLANK_BEHIND_DEG) -> False: the gunner (listed at his body by
        bf42brain.ngun_tick) is fought like any soldier."""
        if d > GFLANK_MAX_M: self.ctx.inc("gflank_far"); return False
        fx, fz, ang, side = self._gun_frame(v, b)
        if ang > GFLANK_BEHIND_DEG and not at_: self.ctx.inc("gflank_behind"); return False
        c = sum(1 for p in self.ctx.plan.values() if p and p.get("state") == "GFLANK" and p.get("root") == v["root"])
        if c >= GFLANK_MAX_PER: self.ctx.inc("gflank_full"); return False
        wps = []; outp_ = None
        if GFLANK_ARC:   # s8t327 review: spread - the smallest slot k no running flanker on this gun and side holds
            used_ = {p.get("k") for p in self.ctx.plan.values() if p and p.get("state") == "GFLANK" and p.get("root") == v["root"] and p.get("side") == side}
            k_ = next(k for k in range(len(used_) + 1) if k not in used_)
        else: k_ = 0
        sm_ = GFLANK_SIDE_M + GFLANK_SPREAD_M * k_
        if GFLANK_ARC and ang < GFLANK_OUT_DEG and d > GFLANK_OUT_MIN_M:   # v59z227: out of the gun's arc first
            outp_ = gflank_out_point(v["x"], v["z"], fx, fz, side, d, GFLANK_OUT_DEG + GFLANK_OUT_STEP_DEG * k_); wps.append(outp_); self.ctx.inc("gflank_arc_out")
        if ang < GFLANK_FRONT_DEG: wps.append((v["x"] + fz * side * sm_ - fx * 5.0, v["z"] - fx * side * sm_ - fz * 5.0))
        wps.append((v["x"] - fx * GFLANK_REAR_M + fz * side * 2.0, v["z"] - fz * GFLANK_REAR_M - fx * side * 2.0))
        if at_ and ang >= GFLANK_FRONT_DEG: wps = [(v["x"] + (b["x"] - v["x"]) / d * GFLANK_AT_STAND_M, v["z"] + (b["z"] - v["z"]) / d * GFLANK_AT_STAND_M)]; outp_ = None   # v58g: outside the arc -> straight in
        self.ctx.plan[i] = dict(state="GFLANK", root=v["root"], t0=now, wps=wps, path=None, side=side, at=at_, outp=outp_, k=k_)
        self.ctx.inc("gflank_start"); self.ctx.log(f"GFLANK bot{i} -> {v['name']} {d:.0f} m, {ang:.0f} deg off its barrel, side {side:+.0f}: via " + ", ".join(f"({p[0]:.0f},{p[1]:.0f})" for p in wps))
        return True
    def gflank_step(self, i, b, pl, now, sees_enemy, near_enemy_m, enemy_xz=None):
        ctx = self.ctx; v = self.veh.v.get(pl["root"])
        def end(why, cool=3.0):
            ctx.log(f"GFLANK end bot{i}: {why} after {now - pl['t0']:.1f} s"); ctx.inc("gflank_end_" + why.split()[0]); self.cool[i] = now + cool; ctx.plan.pop(i, None)
        if v is None or not (v["crew"] or v.get("pcrew")) or not self.veh.alive(v): return end("gun gone / empty / destroyed")
        if now - pl["t0"] > GFLANK_MAX_S: return end("time limit")
        _, _, ang, _ = self._gun_frame(v, b)
        dg = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
        if pl.get("at") and dg <= GFLANK_AT_FIRE_M and ang >= GFLANK_FRONT_DEG: return end(f"AT range {dg:.0f} m outside the arc", cool=0.0)   # v58g -> VFIGHT
        gunner_ = enemy_xz is not None and math.hypot(enemy_xz[0] - v["x"], enemy_xz[1] - v["z"]) < 3.0   # the seen enemy IS the gun's gunner
        if ang > GFLANK_BEHIND_DEG and sees_enemy and not pl.get("at"): return end("behind the gun - fight the gunner", cool=0.0)
        # v58g (USER s7t30: Allied assault soldiers ran into the user and fired only after passing him - fixated on flanking the Pak): any other
        # enemy soldier seen within GFLANK_INF_M, or this bot in a line of fire (lof 1) -> the flank ends and the normal fight takes over
        if near_enemy_m is not None and near_enemy_m < GFLANK_INF_M and not gunner_: return end(f"enemy soldier at {near_enemy_m:.0f} m")
        if b.get("lof") == 1: return end("under fire")
        dz_ = self.danger_near(i, b, now)   # v58w: someone is shooting at THIS bot from close -> fight him first
        if dz_: return end(f"under fire - {dz_[:50]}", cool=4.0)
        if not pl["wps"]: return end("rear point reached", cool=0.0)
        g = pl["wps"][0]
        if math.hypot(g[0] - b["x"], g[1] - b["z"]) < 2.0: pl["wps"].pop(0); pl["path"] = None; return
        if pl.get("path") is None:
            if ctx.__dict__.get("_hunt_astar_loop") == ctx.__dict__.get("loop_n"): ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return   # one A* per brain loop (shared with VHUNT)
            ctx._hunt_astar_loop = ctx.__dict__.get("loop_n")
            if self.nav is None or self.nav.open_k(g[0], g[1], 5) is None: pl["wps"].pop(0); ctx.inc("gflank_wp_blocked"); return
            p = self.nav.astar_xz(b["x"], b["z"], g[0], g[1], max_exp=VHUNT_ASTAR_EXP)
            if p is None:
                if pl.get("outp") is not None and pl["wps"] and pl["wps"][0] == pl["outp"]: pl["wps"].pop(0); pl["outp"] = None; ctx.inc("gflank_out_nopath"); return   # s8t327 review: the out point is unreachable - the old route
                return end("no path")
            pl["path"] = p; ctx.inc("gflank_paths")
        pth = pl["path"]
        while pth and math.hypot(pth[0][0] - b["x"], pth[0][1] - b["z"]) < 1.5: pth.pop(0)
        if not pth: pl["wps"].pop(0); pl["path"] = None; return
        pl["target"] = pth[0]; pl["wp2d_pts"] = pth[:6]; self.mover.step(i, b, pl, now); ctx.inc("gflank_ticks")
    def diag(self, now, bots, controlled):
        """v52m: every 5 s one VFDIAG line per AT soldier (max 160 lines): state, nearest crewed enemy vehicle known to its team, own sight age."""
        if now - self.__dict__.get("_dg", 0) < 5.0 or self.ctx.stats.get("vfdiag", 0) >= 160: return
        self._dg = now
        for i, b in bots.items():
            if b["kind"] != 2 or not controlled(i) or self.at_index(i) is None: continue
            t = self.team(i); best = None
            for v in self.veh.enemies(t) if t else []:
                d = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
                if best is None or d < best[0]: best = (d, v)
            if not best: continue
            d, v = best; k = self.veh.known.get(t, {}).get(v["root"]); own = [x for x in self.veh.seen_by(i, t, now, 30.0) if x["root"] == v["root"]]
            off = abs(((math.degrees(math.atan2(v["x"] - b["x"], v["z"] - b["z"])) - b["hd"]) + 180) % 360 - 180)
            self.ctx.inc("vfdiag"); self.ctx.log(f"VFDIAG bot{i} {(self.ctx.plan.get(i) or {}).get('state')} holding {self.items.current_name(i)} | nearest crewed enemy {v['name']} {d:.0f} m off-heading {off:.0f} deg | team knows {'%.1f s ago (%s)' % (now - k[0], k[4]) if k else 'no'} | own sight {'yes' if own else 'none in 30 s'} | cool {max(0.0, self.cool.get(i, 0) - now):.1f}")
    def perc_view(self):
        import brainlib.perception as P; return getattr(P, "VIS_VEH_M", P.VIS_M)   # v58y: vehicle sight = the view distance (soldier sight is fog-limited)
    def low_pose(self, i, b, v, pl, now):
        """v52j/v52k (USER 2026-11-01: AT infantry get as low as their sight line allows before firing at armour; crouched preferred unless under
        immediate threat, then prone - USER: bazookas can fire prone). Rays from the eye at each pose
        (camera heights stand 0.65 / crouch 0.12 / prone -0.70 above the position point, game data) to the aim point (ray hits include terrain);
        pose by POSE_ORDER_CALM / POSE_ORDER_THREAT among the clear ones. Re-probe every POSE_CHECK_S or when the vehicle moved POSE_MOVE_M. True = wait this tick (probe / pose change)."""
        ctx = self.ctx; pp = pl.get("pp")
        if pp is not None:
            gm, reqs, t0 = pp
            if not ctx.ray_ready(gm) and now - t0 < 0.3: return False if pl.get("pw") else True
            pl["pp"] = None; res = ctx.ray_take(gm); clear = {}
            for key, (nm, L) in reqs.items():
                r = res.get(key); clear[nm] = r is not None and (r[0] == 0 or r[1] >= L - SEEN_TOL_M)
            cur = {0: "stand", 1: "crouch", 2: "prone"}.get(b.get("pose"))
            t_ = self.team(i)
            if cur and clear.get(cur) and t_ in self.veh.known:   # v52l: a clear line from the eye at the CURRENT pose = this bot sees it
                self.veh.known[t_][v["root"]] = (now, v["x"], v["y"], v["z"], "vision", i); ctx.inc("veh_seen_poseprobe")
            dg = self.perc.danger(i, b, now, self.hits) if self.perc is not None else ""
            order = POSE_ORDER_THREAT if dg else POSE_ORDER_CALM
            want = next((nm for nm in order if clear.get(nm)), None)
            if want is None: want = "stand"; ctx.inc("vfpose_none_clear")
            if want != pl.get("pw"):
                pl["pw"] = want; pl["pw_t"] = now; ctx.set_pose(i, want); ctx.posed.add(i); ctx.inc("vfpose_" + want)
                ctx.log(f"VFPOSE bot{i} {pl['wname']} -> {v['name']}: clear {clear} {'THREAT ' + dg if dg else 'calm'} -> {want}")
        vpos = (v["x"], v["z"]); lp = pl.get("pp_pos")
        if pl.get("pp") is None and (now - pl.get("pp_t", 0.0) > POSE_CHECK_S or lp is None or math.hypot(vpos[0] - lp[0], vpos[1] - lp[1]) > POSE_MOVE_M):
            pl["pp_t"] = now; pl["pp_pos"] = vpos; reqs = {}; rq = {}
            tgt = (v["x"], v["y"] + aim_up(v), v["z"])
            for nm, _ in POSES_LOW:
                ex = (b["x"], b["y"] + self.fm.POSE_EYE[nm], b["z"]); vec = (tgt[0] - ex[0], tgt[1] - ex[1], tgt[2] - ex[2])
                L = math.sqrt(sum(c * c for c in vec)); f = max(0.0, L - SEEN_SHORT_M) / max(L, 0.1)
                rq[f"p{i}{nm}"] = (i, ex, (vec[0] * f, vec[1] * f, vec[2] * f)); reqs[f"p{i}{nm}"] = (nm, L - SEEN_SHORT_M)
            pl["pp"] = (ctx.ray_submit(rq), reqs, now); ctx.inc("vfpose_probes")
        if pl.get("pw") is None: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return True        # first probe pending
        want_v = dict(POSES_LOW)[pl["pw"]]
        if b.get("pose") != want_v and now - pl.get("pw_t", now) < POSE_WAIT_S:            # pose not landed yet (latency 0.1-1.5 s, REFERENCE 3.3)
            ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return True
        return False
    # v59z28 (USER s8t59: 'Infantry can destroy the naval guns by throwing grenades into the door entrance'). FACTS [V vehicles_bf1942.json
    # from Objects.rfa]: Defgun (vtype VTDefGun) hp 50, material 50; grenade splash group 205 vs material 50 = damageMod 2.0 (direct 0.0); its
    # entry point (= the door) at local (0, 1.8, -2.7), radius 3.5. A bot with a grenade walks to DOOR_THROW_M outside that door (the entry
    # point's side) and lobs the grenade at the entry point (grenade.start; GREN plan as against soldiers). Distances / limits [D].
    def door_point(self, v):
        vd = (self.veh.data.get("vehicles") or {}).get((v.get("name") or "").lower()) or {}
        ep = (vd.get("entry_pts") or [None])[0]
        if not ep or not ep.get("pos"): return None
        lx, ly, lz = ep["pos"]; n = math.hypot(v.get("fx", 0.0), v.get("fz", 0.0))
        if n < 1e-6: return None
        fx, fz = v["fx"] / n, v["fz"] / n; rx, rz = fz, -fx   # local +z = forward; local +x = right [U sign; the Defgun door has x 0]
        door = (v["x"] + rx * lx + fx * lz, v["y"] + ly, v["z"] + rz * lx + fz * lz); s = -1.0 if lz < 0 else 1.0
        return door, (fx * s, fz * s)
    def want_door(self, i, b, v, d, now, gren):
        t = self.team(i)
        if not (v["crew"] or v.get("pcrew")) or self.veh.vteam(v) in (0, t, None) or d > DOOR_SEEK_M: return False
        if now - self.__dict__.setdefault("nodoor", {}).get((i, v["root"]), -1e9) < DOOR_RETRY_S: return False
        if any(p and p.get("state") in ("DOORGREN", "GREN") and p.get("door_root") == v["root"] for j, p in self.ctx.plan.items() if j != i): return False
        ix, nm = gren.name(i)
        if ix is None or gren.used.get((i, b.get("sol")), 0) >= int(gren.data(nm).get("mag") or 3): return False
        dp = self.door_point(v)
        if dp is None: return False
        door, out = dp; g = (round(door[0] + out[0] * DOOR_THROW_M, 1), round(door[2] + out[1] * DOOR_THROW_M, 1))
        p = self.nav.astar_xz(b["x"], b["z"], g[0], g[1], max_exp=VHUNT_ASTAR_EXP) if self.nav is not None else None
        if not p: self.nodoor[(i, v["root"])] = now; self.ctx.inc("doorgren_nopath"); return False
        self.ctx.plan[i] = dict(state="DOORGREN", root=v["root"], door_root=v["root"], t0=now, path=p, goal=g, door=door)
        self.ctx.inc("doorgren_start"); self.ctx.log(f"DOORGREN bot{i} -> {v['name']} t{self.veh.vteam(v)} {d:.0f} m: throw spot {g}, door ({door[0]:.1f},{door[1]:.1f},{door[2]:.1f})")
        return True
    def door_step(self, i, b, pl, now):
        ctx = self.ctx; v = self.veh.v.get(pl["root"]); t = self.team(i)
        if v is None or not self.veh.alive(v): return self.end(i, pl, now, "gun gone/destroyed")
        if not (v["crew"] or v.get("pcrew")) or self.veh.vteam(v) in (0, t): return self.end(i, pl, now, "gun no longer enemy-crewed")
        if now - pl["t0"] > DOOR_MAX_S: self.nodoor[(i, v["root"])] = now; return self.end(i, pl, now, "time limit")
        if self.perc is not None and self.perc.danger(i, b, now, self.hits): self.nodoor[(i, v["root"])] = now; return self.end(i, pl, now, "under fire", cool=1.0)
        g = pl["goal"]
        if math.hypot(g[0] - b["x"], g[1] - b["z"]) > DOOR_ARRIVE_M:
            pth = pl["path"]
            while pth and math.hypot(pth[0][0] - b["x"], pth[0][1] - b["z"]) < 0.8: pth.pop(0)
            if not pth: pth.append(g)
            pl["target"] = pth[0]; pl["wp2d_pts"] = pth[:6]; self.mover.step(i, b, pl, now); ctx.inc("doorgren_walk"); return
        dp = self.door_point(v)
        if dp is None: return self.end(i, pl, now, "no door point")
        door = dp[0]; dd = math.hypot(door[0] - b["x"], door[2] - b["z"])
        ctx.send(f"mv {i} 0 0 0 0")
        gp = self.gren.start(i, b, dd, now, door, f"door of {v['name']}") if getattr(self, "gren", None) is not None else None
        if gp is None: self.nodoor[(i, v["root"])] = now; return self.end(i, pl, now, "no grenade solution")
        gp["door_root"] = v["root"]; ctx.plan[i] = gp; ctx.inc("doorgren_throw")
        ctx.log(f"DOORGREN bot{i} at the throw spot ({dd:.1f} m from the door of {v['name']}) after {now - pl['t0']:.1f} s -> GREN")
    # ---- s8t332 steady shot / team line (rule and facts at VF_STEADY_MAX_S) ----
    def vf_spread(self, i, b, pl, w, now):
        """update the bot's spread terms in the VFIGHT plan: speed / turn / fire (weapons.steady_terms) + the pose-change term 'smi'"""
        from .weapons import steady_terms, model_inputs, TICK_S
        wm = pl.get("wm")
        if wm is None: wm = pl["wm"] = model_inputs(w) or {}
        sp_ = (self.perc.speed.get(i, 0.0) if self.perc is not None else 0.0); moving = sp_ > VF_MOVING_MPS
        pose = b.get("pose") if b.get("pose") in (0, 1, 2) else 0
        dm = wm.get("dev_mod") or (1.0,)
        try: D = float((dm[pose] if pose < len(dm) else dm[0]) or 1.0)
        except (TypeError, ValueError): D = 1.0
        if "sg_t" not in pl:   # first tick: a bot that was walking carries the full speed term (it came from a VHUNT / OBJ walk)
            sd = wm.get("speed_dev")
            try: pl["sms"] = D * float(sd[0]) if (moving and sd and len(sd) > 3) else 0.0
            except (TypeError, ValueError): pl["sms"] = 0.0
            pl["sg_t"] = now; pl["sg_hd"] = b.get("ghd") if b.get("ghd") is not None else b.get("hd"); pl["sg_pose"] = pose; pl["smi"] = 0.0
        dt = max(0.0, min(2.0, now - pl["sg_t"])); pl["sg_t"] = now
        hd_ = b.get("ghd") if b.get("ghd") is not None else b.get("hd"); ph_ = pl.get("sg_hd"); pl["sg_hd"] = hd_
        yr_ = (abs(((hd_ - ph_) + 180.0) % 360.0 - 180.0) / dt) if (hd_ is not None and ph_ is not None and dt > 0.0) else 0.0
        st_ = {"sms": pl.get("sms", 0.0), "sts": pl.get("sts", 0.0), "sfs": pl.get("sfs", 0.0)}
        steady_terms(wm, st_, moving, yr_, dt, pose, pl.pop("sg_shot", 0.0))
        pl["sms"], pl["sts"], pl["sfs"] = st_["sms"], st_["sts"], st_["sfs"]
        md = wm.get("misc_dev"); mi = pl.get("smi", 0.0)
        try:
            if md and len(md) > 2 and float(md[0]):
                cap, add, rec = float(md[0]), float(md[1]), float(md[2])
                mi = max(0.0, mi - rec / D * (dt / TICK_S))
                if pose != pl.get("sg_pose"): mi = min(D * cap, mi + D * add); self.ctx.inc("vfight_pose_spread")
            else: mi = 0.0
        except (TypeError, ValueError): mi = 0.0
        pl["smi"] = mi; pl["sg_pose"] = pose
    def vf_steady_ok(self, i, b, pl, w, v, d):
        """-> (ok, extra spread): the hit chance on the target's half-size at d with the extra spread >= STEADY_FRAC of a steady shot"""
        from .weapons import STEADY_FRAC
        wm = pl.get("wm") or {}; base = wm.get("spread_deg")
        ex = pl.get("sms", 0.0) + pl.get("sts", 0.0) + pl.get("sfs", 0.0) + pl.get("smi", 0.0)
        if base is None: return True, ex
        hs = vf_half(v); p0 = vf_p(d, float(base), hs)
        return (p0 <= 0.0 or vf_p(d, float(base) + ex, hs) >= STEADY_FRAC * p0), ex
    def vf_team_line(self, i, b, v, d, dx, dz):
        """-> text of an own soldier / vehicle near the line of fire (out to the target + VF_FF_PAST_M), else None"""
        t = self.team(i); n = math.hypot(dx, dz)
        if t is None or n < 1e-6: return None
        L = d + VF_FF_PAST_M; ex_, ez_ = b["x"] + dx / n * L, b["z"] + dz / n * L
        for j, bj in self.ctx.bots.items():
            if j == i or self.hits.team.get(j) != t or bj.get("kind") != 2 or bj.get("dying") == 1 or bj.get("x") is None: continue
            if bj.get("veh") not in (None, "0x00000000", "0"): continue
            q, u = seg_dist(bj["x"], bj["z"], b["x"], b["z"], ex_, ez_)
            if q < VF_FF_M and u * L > 1.0: return f"own bot{j} {u * L:.0f} m out, {q:.1f} m off the line"
        hu = getattr(self.veh, "human", None); hp_ = getattr(hu, "pos", None)
        if hp_ and getattr(hu, "team", None) == t:
            q, u = seg_dist(hp_[0], hp_[2], b["x"], b["z"], ex_, ez_)
            if q < VF_FF_M and u * L > 1.0: return f"the human {u * L:.0f} m out, {q:.1f} m off the line"
        for ov in self.veh.v.values():
            if ov is v or not (ov.get("crew") or ov.get("pcrew")) or self.veh.vteam(ov) != t or not self.veh.alive(ov): continue
            q, u = seg_dist(ov["x"], ov["z"], b["x"], b["z"], ex_, ez_)
            if q < VF_FF_VEH_M and u * L > 2.0: return f"own {ov.get('name')} {u * L:.0f} m out, {q:.1f} m off the line"
        return None
    def end(self, i, pl, now, why, cool=2.0):
        if pl.get("pw_on"): self.ctx.send(f"aimpw {i} 0 0")   # v52r: back to the body-relative pitch loop
        self.ctx.send(f"aim {i} 0 0 0 0"); self.ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); self.ctx.send(f"ctlx {i} -1")
        if (pl["state"] == "VCOVER" and pl.get("arr")) or (pl["state"] == "VFIGHT" and pl.get("pw") not in (None, "stand")): self.ctx.set_pose(i, "stand")   # v52j
        if pl["state"] == "VCOVER" and pl.get("arr"):   # v59z176: seconds spent hidden (HIDE_CAP_S); v59z177: one sum per bot over all vehicles
            h_ = self.hide_s.get(i)
            if h_ is None or now - h_[1] > HIDE_CAP_RESET_S: h_ = self.hide_s[i] = [0.0, now]
            h_[0] += max(0.0, now - pl["arr"]); h_[1] = now
        self.ctx.log(f"{pl['state']} end bot{i}: {why} after {now - pl['t0']:.1f} s" + (f" shots {pl.get('shots')}" if pl["state"] == "VFIGHT" else ""))
        self.ctx.inc(f"{pl['state'].lower()}_end"); self.cool[i] = now + cool; self.ctx.plan.pop(i, None)
    def step(self, i, b, pl, now):
        ctx = self.ctx; v = self.veh.v.get(pl["root"])
        if pl["state"] == "DOORGREN": return self.door_step(i, b, pl, now)   # v59z28
        if pl["state"] == "VCOVER":
            if now - pl["t0"] > COVER_MAX_S: self.end(i, pl, now, "timeout"); return
            if pl.get("arr"):
                if now - pl["arr"] > COVER_HOLD_S: self.end(i, pl, now, "held cover"); return
                ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            if self.mover.step(i, b, pl, now):
                hp_ = pl.get("hpose") or "crouch"
                if hp_ == "retreat": self.end(i, pl, now, "fell back - looks for a hiding spot again", cool=0.5); return   # v59z175: search again from here
                pl["arr"] = now; ctx.set_pose(i, "prone" if hp_ == "prone" else "crouch"); ctx.posed.add(i); ctx.inc("vcover_arrived")
            return
        # VFIGHT
        if v is None or not self.veh.alive(v): self.end(i, pl, now, "vehicle gone/destroyed" + (f" (hp {pl.get('hp0')} -> {v.get('hp') if v else '?'})")); return
        t = self.team(i)
        if (v["crew"] or v.get("pcrew")) and self.veh.vteam(v) == t: self.end(i, pl, now, "own team crewed it"); return
        if not (v["crew"] or v.get("pcrew")):   # v59z167 (USER 2026-11-22: 'Bots shouldn't target empty enemy vehicles' - v52p kept firing at abandoned enemy armour): steal it
            # when safe (v52q), else the fight ends
            if self.veh.abandoned(v, t) and self.want_steal(i, dict(b), v, now):
                np_ = self.ctx.plan.get(i); self.ctx.plan[i] = pl; self.end(i, pl, now, "switching to STEAL", cool=0.0); self.ctx.plan[i] = np_; return
            self.ctx.inc("vfight_end_empty"); self.end(i, pl, now, "vehicle empty"); return
        if now - pl["t0"] > VF_MAX_S: self.end(i, pl, now, "time limit"); return
        k = self.veh.known.get(t, {}).get(v["root"])
        if not k or now - k[0] > 3.0: self.end(i, pl, now, "lost sight"); return
        if not self.veh.sees(i, v["root"], now, VF_BLIND_S) and now - pl["t0"] > VF_BLIND_S: self.end(i, pl, now, f"no own sight for {VF_BLIND_S:.0f} s"); return   # v52l
        w = self.weapons.db.get(pl["wname"]) or {}; it = self.veh.item(pl["wname"]) or {}
        if VFSTEADY_ON: self.vf_spread(i, b, pl, w, now)   # s8t332: the spread terms every tick (also while reloading / selecting)
        cf = pl.get("conf")   # v52j: did the last shot leave the weapon? (rounds.py pops rocket_watch when the round recorder matched it)
        if cf and time.time() - cf[0] > CONFIRM_ROCKET_S:
            pl["conf"] = None
            if i in self.ctx.__dict__.get("rocket_watch", {}):
                self.ctx.rocket_watch.pop(i, None); ctx.inc("vfight_shot_unconfirmed_" + cf[1])
                ctx.log(f"VFNOLAUNCH bot{i} {pl['wname']} pose {cf[1]}: no round recorded {CONFIRM_ROCKET_S:.1f} s after the trigger")
            else: ctx.inc("vfight_shot_confirmed_" + cf[1])
        if pl.get("post"):   # 0.4 s after a shot (the 150 ms trigger pulse must land before Reload is held) [D]
            if now < pl["post"]: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            pl["post"] = 0.0; mag = w.get("magSize") or it.get("mag") or 1
            if pl.get("rounds", 0) >= max(1, int(mag)):
                pl["rounds"] = 0
                pl["rl"] = now + max(RELOAD_MIN_S, (w.get("reloadTime") or 0.0)); ctx.send(f"ctlx {i} 24 1"); ctx.inc("vfight_reloads")
        if pl.get("rl") and now < pl["rl"]: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        if pl.get("rl"): pl["rl"] = 0.0; ctx.send(f"ctlx {i} -1")
        if not self.items.select(i, pl["ix"], now):
            ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
            if now - pl["t0"] > 4.0 and not pl.get("sellog"): pl["sellog"] = True; ctx.inc("vfight_wait_select"); ctx.log(f"VFWAIT bot{i} {pl['wname']} not selected after {now - pl['t0']:.1f} s (holding {self.items.current_name(i)})")
            return
        if not pl.get("pw_on"): pl["pw_on"] = True; ctx.send(f"aimpw {i} 1 {-self.fm.PITCH_SIGN * self.fm.GUN_PITCH_K}")   # v52r (DLL v102g): pitch loop on the CAMERA's world pitch
        vel = w.get("velocity") or it.get("velocity") or 50.0; gm = w.get("gravityModifier"); g_eff = rocket_g(ctx) * gm if gm is not None else 0.0   # v52o: measured world gravity (median)
        eye = self.fm.POSE_EYE.get({0: "stand", 1: "crouch", 2: "prone"}.get(b.get("pose"), "stand"), 0.65)   # v52e: launch height by the ACTUAL pose (camera heights, game data)
        dx, dz, el, d = lead_aim(b, v, vel, g_eff, eye)
        # v52n (s6t8: bot39 prone launch +0.68 deg vs planned +2.86; 4 other launches within 0.05 deg): the round recorder's launch-pitch error
        # of this bot's last rocket (rounds.py rocket_perr) is subtracted while the pose is the same, the bot moved < 2 m and it is < 30 s old [D]
        pe = ctx.__dict__.get("rocket_perr", {}).get(i); el_cmd = el
        if pe and pe["pose"] == b.get("pose") and now - pe["now"] < 30.0 and math.hypot(b["x"] - pe["x"], b["z"] - pe["z"]) < 2.0:
            if not VFSTEADY_ON: el_cmd = el - max(-5.0, min(5.0, pe["err"]))
            elif pe.get("steady"): el_cmd = el - max(-VF_PERR_MAX, min(VF_PERR_MAX, pe["err"]))   # s8t332: only a steady shot's error, +-1 deg
        if VFSTEADY_ON:   # s8t332: the target moved out of the weapon's range -> end (bot44 fired at 97 m with AI maxRange 70)
            # [D] review s8t332: re-check the range the plan started with - a rifle's item ai_max would end every small-arms fight before it fires
            rng_ = pl.get("rng") or min(AT_RANGE_CAP, self.perc_view(), it.get("ai_max") or AT_RANGE_CAP)
            if d > rng_ * VF_RANGE_SLACK: ctx.inc("vfight_end_range"); self.end(i, pl, now, f"out of range ({d:.0f} m > {rng_:.0f})"); return
        raw = -self.fm.PITCH_SIGN * el_cmd / self.fm.GUN_PITCH_K
        ctx.send(f"aim {i} {dx:.3f} {dz:.3f} {raw:.3f} {CTL_MS}")
        if self.low_pose(i, b, v, pl, now): pl["aim_ok"] = None; return   # v52j: get as low as the sight line allows before firing (keeps aiming meanwhile)
        hd = b.get("ghd") if b.get("ghd") is not None else b["hd"]
        err = abs(((math.degrees(math.atan2(dx, dz)) - hd) + 180) % 360 - 180)
        seen = self.veh.sees(i, v["root"], now, 1.0)   # v53u: THIS vehicle, by this bot (was: any vehicle seen by anyone last on the team)
        if err > VF_AIM_TOL or not seen:
            pl["aim_ok"] = None; ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
            if now - pl.get("wlog", pl["t0"]) > 3.0:   # v52i (s6t5: bot48 8 s in VFIGHT at 90 m, no shot): why no shot yet
                pl["wlog"] = now; ctx.inc("vfight_wait_" + ("aim" if err > VF_AIM_TOL else "unseen"))
                ctx.log(f"VFWAIT bot{i} {pl['wname']} -> {v['name']} {d:.0f} m: yaw err {err:.1f} (tol {VF_AIM_TOL}) seen {seen} ghd {b.get('ghd')} hd {b['hd']:.0f} shots {pl['shots']} after {now - pl['t0']:.1f} s | last ray {self.veh.lr_txt(i, v['root'], now)}")
            return
        if pl["aim_ok"] is None: pl["aim_ok"] = now
        if now - pl["aim_ok"] < VF_SETTLE_S: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        ex_ = None
        if VFSTEADY_ON:
            ok_, ex_ = self.vf_steady_ok(i, b, pl, w, v, d)
            if not ok_ and now - pl["aim_ok"] < VF_STEADY_MAX_S:
                ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
                if not pl.get("sw_c"): pl["sw_c"] = now; ctx.inc("vfight_steady_wait")
                return
            if not ok_: ctx.inc("vfight_steady_timeout")
            if pl.get("sw_c"): ctx.inc("vfight_steady_waited"); pl["sw_s"] = round(now - pl["sw_c"], 2); pl["sw_c"] = None
            ff_ = self.vf_team_line(i, b, v, d, dx, dz)
            if ff_:
                ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); ctx.inc("vfight_ff_hold")
                if now - pl.get("fflog", 0.0) > 3.0: pl["fflog"] = now; ctx.log(f"VFFF bot{i} {pl['wname']} -> {v['name']} {d:.0f} m: holds fire - {ff_} in the line of fire")
                return
        ctx.send(f"ctl {i} 0 0 150 1 0"); pl["shots"] += 1; ctx.inc("vfight_shots"); pl["sg_shot"] = 1.0
        ctx.__dict__.setdefault("rocket_watch", {})[i] = dict(t=time.time(), tgt=(b["x"] + dx, v["y"] + aim_up(v), b["z"] + dz), el=el, raw=raw, d=d, root=v["root"],
                                                         eye=eye, launch_y=b["y"] + eye, g=g_eff, v=vel, wname=pl["wname"],
                                                         pose=b.get("pose"), bx=b["x"], bz=b["z"], el_cmd=el_cmd, now=now, gm=gm,
                                                         spread_x=ex_, steady=(ex_ is not None and ex_ < VF_PERR_STEADY))   # v52e: ROCKETLAUNCH / ROCKET (rounds.py); s8t332 model spread
        ctx.__dict__.setdefault("fired_at", {})[v["root"]] = (time.time(), i, pl["wname"], "inf")   # v59z57: who shot at a vehicle last (humanrec death cause)
        pl["rounds"] = pl.get("rounds", 0) + max(1, int(round((w.get("roundOfFire") or 1.0) * 0.15)))   # [D] rounds per 150 ms pulse
        ctx.log(f"VFIRE bot{i} {pl['wname']} -> {v['name']} d {d:.0f} m el {el:+.1f}{' (cmd %+.1f)' % el_cmd if el_cmd != el else ''} (raw {raw:+.2f}) yaw err {err:.1f} | target hp {v.get('hp')}/{v.get('hpmax')} speed {v['speed']:.1f}"
                + (f" | spread +{ex_:.2f} (waited {pl.get('sw_s', 0.0):.1f} s)" if ex_ is not None else ""))
        pl["sw_s"] = 0.0
        pl["post"] = now + 0.4; pl["aim_ok"] = None; pl["conf"] = (time.time(), {0: "stand", 1: "crouch", 2: "prone"}.get(b.get("pose"), "?"))
