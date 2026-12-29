"""v50a GUNNER (step 5, USER 2026-10-31): a bot the brain put into a stationary gun ('use', DLL v98/v99b) aims and fires it and leaves it.
Facts: DLL v99 B fields 30-38 = gun direction (world), bundle yaw / pitch (deg) and their limits from the gun's templates (t98f: Stalingrad MG42
-70/70 yaw, -70 up / +30 down pitch); ctl look values pass straight to the gun (t98f: lookX +1 -> yaw +62 deg/s, lookY +1 -> pitch +47 deg/s
down); yaw 0 = the gun's base forward, world heading = heading0 + yaw (t98f sweep: yaw +40 -> heading -97.8 from -137.8). Heat model and rate of
fire from the gun's own FireArms template (guns_<mod>.json, tools/guns.py). No omniscience: fire only at enemies this bot SAW (< SEEN_S);
team memory only turns the gun. Values marked [D] are design choices.
v51a (USER 2026-11-01 tank-top MGs): DLL v101 finds the gun parts on any seat (children walk, bundles by template input 4 / 5, REFERENCE 2.6);
B 35/36 min = max = 0 -> 360 deg yaw (no arc, errors wrapped); B 39 = -1 -> the gun sits reversed on its pitch bundle (PanzerIV MG42
setRotation 180): pitch angle and limits are flipped into the 'down positive' convention. tv1 FACT: the look input follows the GUN, not the
bundle angle (tank MG: lookY -3.3 / -6.5 drove the raw console angle 0 -> +45 = gun UP) -> lookY + = gun down on both gun types (v51c)."""
import math, json, os, random
from .core import occupied   # s8t347 (DLL v105s pcrew)
# v59z129 (USER Hellendoorn 21:19: 'MGs are still aiming slightly too high and missing most shots slightly above your head'. FACTS [V replays
# 20261117-211903 / -142501, soldier hp drops matched to the round within 0.5 m sideways]: MG rounds that passed within 0.25 m sideways of a
# soldier hit 63 % / 31 % of the time at -0.3..0 m from his position point, 33 / 22 % at 0..+0.3, 25 / 12 % at +0.3..+0.6, 26 / <1 % at
# +0.6..+0.9; the MG rounds passed at +0.43 / +0.55 m median (aim point position + 0.3 + launch offset): the aim point is the position point
# v59z129 (still 555 of 1144 gunner target changes within 2 s in the Hellendoorn 21:19 round, 223 between unseen enemies - e.g. bot5 470 -> 472 ->
# 536 -> 577 m; a target that entered through the gunner's OWN sightings left the list after GUN_SEEN_MEM_S 2.5 s, the hold covered team reports only)
GUN_KNOWN_AIM_M = 300.0       # [D] an unseen (known) enemy farther than this is no gunner target (seen ones fired at to 285 m in that round)
GUN_AIM_DY = 0.0              # [D from V data] height above a soldier's position point that gunner MGs / tank guns aim at (was 0.3)
GUN_HELD_MEM_S = 8.0          # [D] v59z128b: = perception MEM_S (the team's memory life) - the held known target stays a candidate this long
GUN_HELD_SEEN_S = 6.0         # [D] v59z130: the held target stays seen-class this long after its last sight (see _target HELD SIGHT)
GUN_KNOWN_SWITCH_FRAC = 0.5   # [D] v59z128b: a known target replaces the held known one only this much closer
GUN_TI_S, GUN_I_MAX_DEG, GUN_I_RESET_DEG = 1.0, 1.5, 3.0   # [D] v59z134: integral time / cap / reset slew of the gunner aim (see the step's integral note)
GUN_YAW_SETTLED_DPS = 3.0   # [D] v59z134: a yaw launch sample counts only while the aim point turns slower than this (deg/s)
GUN_LOFF_INST_N = 3   # [D] v59z132: this gun's own launch offset after this many of its samples (launch_pitch)
GUN_LOFF_MIN_N, GUN_LOFF_MAX_DEG = 5, 3.0   # [D] v59z128: launch offsets used after this many samples; larger medians are not taken as an offset
TILT_MAX_DEG = 25.0            # [D] v59z128: a bundle-vs-world pitch difference beyond this is not taken as mount tilt (HDBrowning showed a -37 deg constant offset)
TAU = 0.15                     # [D] controller time constant (t98f: reached +-40 deg in 0.5-1.2 s with 0.15)
GUNACC_S = 30.0   # [D] v59z31 GUNACC log period per gunner
GUN_SEEN_MEM_S, GUN_COMMIT_S = 2.5, 2.5   # [D] v59z125: see _target 'COMMIT' (a seen target stays seen-class 2.5 s; fire still needs a sight within SEEN_S - no omniscience)
VEH_FOG_KEEP_M = 12.0; SHIP_VTS486 = ("VTCarrier", "VTDestroyer", "VTBattleship", "VTSubmarine")   # s8t486 FOGCREW
from . import switches as _sw479; GUNVHOLD_ON = _sw479.flag("gunvhold", True)   # s8t479 GUNVHOLD (rule at Gunner._seen_vehs): the held vehicle target keeps its sight memory
GUNIMP_S, GUNIMP_M = 3.0, 60.0   # [D] v59z123: one sampled gunner-MG round per this long at a soldier within this range (impact diagnostics)
BURST_M, BURST_ON_S, BURST_OFF_S = 80.0, 0.6, 0.35   # v53q: beyond this range fire bursts (on / off s) [U: fireDev semantics not traced]
# v59z142 (USER 2026-11-20: dispersion for all weapon types, mod to mod). FACT [V objects.rfa]: vehicle / stationary FireArms set setMinDev /
# setFireDev / setDevMod in the mod's files (vehicles_<mod>.json seat weapons min_dev / fire_dev / dev_mod: bf1942 95 of 187 seat weapons, FH 1513
# of 2403, XPack2 119 of 248). Rule [D]: a seat whose Fire weapon has them bursts by the same rule as hand weapons (fight.burst_ok): the fire term
# grows fireDev[1] per round (capped fireDev[0]) and recovers fireDev[2] / devMod per tick [V for hand weapons, U for vehicle FireArms]; stop when the
# hit chance at the target's range falls below GUN_BURST_STOP of the first round's, resume above GUN_BURST_RESUME; no data -> the timed bursts
GUN_BURST_STOP, GUN_BURST_RESUME = 0.4, 0.95
RX0, RY0 = 62.0, 47.0          # [V t98f] deg/s per unit look input (start values; adapted online)
from . import switches as _sw428; COAXHEAT_ON = _sw428.flag("coaxheat", True)   # s8t428 (rules at crew.COAXHEAT_ON)
HEAT_STOP, HEAT_GO = 0.80, 0.35   # [D] burst hysteresis on the modelled heat (1.0 = overheat)
SEEN_S = 0.6                   # [D] fire only at an enemy seen within this long
GUN_FIRE_MEM_S = SEEN_S        # v59z125: the firing sight window stays SEEN_S
MEM_S = 3.0                    # [D] turn toward team-known enemies reported within this long
GUN_KNOWN_KEEP_M = 120.0       # [D] v59z114: see step() 'A GUN WITH NO WORK IS LEFT'
IDLE_S = 25.0                  # [D] leave after this long with nothing to shoot or watch inside the arc
FLANK_M, FLANK_M_VEH = 35.0, 15.0   # [D] (the vehicle / craft / ship gun seats keep 15 m) a known enemy this close OUTSIDE the arc -> leave. v59z56 (USER s8t109: 'they also should get out and engage the
# infantry that directly threatens it from behind (i.e. me when I ... parachuted behind lines to capture the mountain)'; FACT [V log]: Defgun
# gunner bot25 at (641,1394) kept shooting at targets 300-450 m out to sea while the player landed ~20 m behind it at (646,1412) and took
# TopBASE; the old 15 m never triggered): 15 -> 35 m
from . import switches as _sw506h
GUNFLANK_ON = _sw506h.flag("gunflank", True)   # s8t506: rule at gunuse.GUNFLANK_ON
HIT_S = 2.0                    # [D] hit while nothing inside the arc is seen -> fire from outside the arc -> leave
EYE_UP = 0.4                   # [D] gun / eye height above the seat point (pitch bundle +0.1, camera +0.29 above it - REFERENCE 2.6)
ARC_PAD = 2.0                  # [D] degrees kept inside the yaw / pitch limits
TANKMG_INF, TANKMG_AA_M, TANKMG_AA_UP_M = True, 250.0, 80.0   # v59z48 [D] switch tankmg_inf: land-vehicle MGs - soldiers first, planes within 250 m and <= 80 m up only
NEST_KNOWN_M = 200.0   # [D] v59z170: a map MG nest turns to a team-known soldier this close before any plane (its gunner sees along the gun)
# s8t445 MGPOST + GUNSHOOTER (USER 2026-12-14 Charlie Don't Surf: 'I noticed that the NVA MG emplacements did not target me when I bailed out of a heli, despite
# being nearby and a greater threat as I was actively shooting at them and killed them'). FACTS [V replay 20261214-225052, scratchpad t445 humanmg.py + log]:
# after the human left the HueyT at (1042,789) the DSHK tripods 71 m / 111 m away fired 57 + 178 rounds, none within 10 deg of him, a Type63 31 m away 60
# rounds, 4 at him; after the Loach (1003,984) the DSHKs 104 / 132 m away 207 (40 at him) and 77 (0); in the whole round gunners targeted 'H' 40 times in
# 11654 target lines. [V code + vehicles_EoD.json]: Tripod_DSHK / Stationary_DSHK / tripod_browning / stationary_m60 are VTAAGun with ONE bullet weapon
# (att_splash -1) and mount from seat data without a guns_<mod>.json kind 'mg', so they took the AA branch: planes / helicopters first (gun_aa_target 47719);
# the v59z170 'MG emplacements: ground first' rule never applied; no gunner rule looks at who is shooting at it (perception.pick has PRIO_SHOOTER_M).
# RULES [D]: (1) MGPOST (switch mgpost): a gun that does not drive, is no plane / ship gun, and whose seat has exactly one weapon firing bullets (no splash) is
# a map MG nest (ground first; ZPU2 / Type63 explosive rounds and twin / quad mounts keep planes first); (2) GUNSHOOTER (switch gunshooter): the enemy
# who hit this gunner within GUN_SHOOTER_S is a seen-class candidate (the gun turns to him; firing still needs a sight) counted GUN_SHOOTER_M nearer, up
# to GUN_SHOOTER_MAX_M, and he comes before planes for every gun that can reach him (AA guns too).
from . import switches as _sw445
from . import gunacc as _ga   # s8t498 GUNACCEL
from . import mortarfix   # s8t500 MORTARFIX
from . import howitzer as _how   # s8t502 HOWITZER
from . import artyrule as _ar   # s8t507 ARTYSEEN
MGPOST_ON, GUNSHOOT_ON = _sw445.flag("mgpost", True), _sw445.flag("gunshooter", True)
GUN_SHOOTER_S, GUN_SHOOTER_M, GUN_SHOOTER_MAX_M = 5.0, 60.0, 250.0
# s8t446 GUNMUZZLE (USER 2026-12-15 Charlie Don't Surf: 'NVA emplacement MG's are missing their Infantry targets - I noticed it when I was prone. This
# was more missing than simply a margin of error'). FACTS [V replay 20261215-000016, scratchpad t446 mgmiss.py / muzzle.py]: 95 Tripod_DSHK rounds
# within 6 deg of the prone player passed his root point at -0.15 m (p10 -0.35, p90 +0.35; sideways p50 0.34 m) where the prone aim point is -0.75
# (his root stays 1.0 m over the ground prone or standing - the prone body lies below it); over all soldier targets the rounds passed +0.58 / +0.61
# / +0.52 / +0.31 m over the aim point at 50-90 / 90-130 / 130-180 / 180-250 m - a CONSTANT offset, not an angle; the rounds leave 1.60 m over the
# gun object perpendicular to the barrel (ZPU2 +0.93, Type63 +1.23) while the brain aims from the gun pivot (DLL gpos). His pose WAS known
# (pose_seen_2 1360). RULE [D]: every gunner's launched rounds (rounds.round_hooks: launch point + velocity, DLL v79 ring) give the launch
# point's offset from the gun pivot perpendicular to the shot; its vertical part (median of the last GUN_MZ_N, kept per gun template + seat
# limits) is added to the aim origin - the gun aims from where its rounds really start (any mod, any gun; learned within one burst)
GUNMUZZLE_ON = _sw445.flag("gunmuzzle", True)
GUN_MZ_N, GUN_MZ_MIN, GUN_MZ_MAX_M, GUN_MZ_ELEV = 40, 6, 3.0, 25.0
# s8t446 GUNALT (USER 2026-12-15: 'Make sure the map generator/mod analyses vehicles secondary attacks/bots and players in other seats and knows how to
# utilize their weapons' + 'I used the Apache secondary gunner to show how effective it is'). FACTS [V replay 20261215-000016]: from the EoD_Cobra
# gunner seat the player fired EoD_CobraMinigunbarrel (Fire, 20 rounds/s) 91 and EoD_Cobra40mmGL (AltFire, slot 23, splash radius 10 m, 120 m/s)
# 118 times; [V code]: a bot gunner fired the seat's Fire weapon only (gunner.py: fire_slot 8 everywhere; ctl carries Fire); vehicles_EoD.json:
# M551 cupola Browning + M551RightGrenadeLauncher, the Cobra gunner minigun + 40 mm. RULE [D] (switch gunalt): a gun seat whose AltFire weapon
# differs from its Fire weapon and is real (>= 20 m/s, >= 2 rounds, damage data) fires it (ctlx 23, DLL v102h mask bit) instead of the Fire weapon
# (1) at a land vehicle it hurts more (crew.dmg by material x rof), (2) at a SEEN soldier GUN_ALT_MIN_M+ away (and 2.5 x its splash) who lies /
# crouches, stands still or has another enemy within the splash, with no own man within GUN_ALT_FRIEND_K x the splash - aimed on its own arc
# (vehicles.ballistic_el with the projectile's gravity modifier); planes keep the Fire weapon
GUNALT_ON = _sw445.flag("gunalt", True)
# s8t446 HELIDOOR (same USER request). FACTS [V log + replay 20261215-000016]: gun_plane_skip_ground 26036 - helicopter door / nose gunners took
# aircraft only (the v59z184 C47 rule keys on PLANE_VT and EoD files every helicopter as VTBomber / VTFighter); bot door gunners fired 181 M134 +
# 61 M60 rounds in the whole round, the player 136 M134 rounds in one slick flight. RULE [D] (switch helidoor): a helicopter's gun seat (vehicle
# data phys.heli) keeps aircraft first and then fights soldiers / vehicles like any gun (ff_block guards own men; the arcs are the game's)
HELIDOOR_ON = _sw445.flag("helidoor", True)
GUN_ALT_SPLASH_M, GUN_ALT_MIN_M, GUN_ALT_FRIEND_K, GUN_ALT_STILL_MPS = 3.0, 25.0, 1.5, 2.0
KEEP_M = 15.0                  # [D] keep the current target unless another is seen (current only known) or this much closer (t99b: 65 target switches in 117 s)
PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")   # v59j: AA targets (vehicleType names, vehicles_<mod>.json)
AA_SKY_DEG = 20.0             # [D] v59z40: a plane lower than this above the gun needs a terrain line of sight (tank-map heights, vnav.terrain_los)
# s8t490 AAHOLD. FACTS [V server FH_Alpenfestung 2026-12-21 05:02 / 05:19 / 05:35, GUNNER lines]: of 1963 target changes within 2 s of the previous in one round 1097 were an aircraft <-> an unseen
# soldier in turn, every 0.1-0.3 s (bot10's Hanomag MG 05:43:11-13: a Cub <-> soldier 24, ten times), the gun between the two and not firing. The aircraft sat at the picker's own limits: 200-250 m
# (TANKMG_AA_M 250), 450-500 m (VIS_VEH_M 500), 2-4 deg up (AA_MIN_UP_DEG 2) - they were tested on the aim point AFTER the drawn aim errors (AA_ANG / AA_SHOT), new every tick. RULE [D]: the limits
# count for where the aircraft really is (led); the held aircraft that passes one stays the target AAHOLD_S longer as not seen (the gun follows, no fire). Switch aahold
try: from . import switches as _sw_ah; AAHOLD_ON = _sw_ah.flag("aahold", True)
except Exception: AAHOLD_ON = True
AAHOLD_S = 1.5
AA_MIN_UP_DEG = 2.0            # [D] v59j: a plane at least this far above the gun's horizon is against the sky (no ray test)
AA_AIR_M, AA_AIR_V = 8.0, 15.0 # [D] v59j: airborne = this high above the gun or this fast (a parked / rolling plane is not an AA target)
AA_TOL_M = 4.0                 # [D] v59j: fire when the aim error is within this many metres at the target (a plane ~10-12 m span)
# v59z186 AA LEAD FROM A FRESH TARGET STATE + SHELL REACH + AIM ERROR (USER 2026-11-24 after the 17:20 round: 'AA guns aren't hitting their targets -
# for example they miss every shot on the C47 ... add a margin of error so not every shot is a perfect guaranteed hit'). FACTS: [V replay
# 20261124-172033 'f' shots vs 's' plane tracks, scratchpad aamiss.py, all shooters bots] flak38 1735 shots: closest approach of the shell to the
# nearest enemy plane median 41 m (range 0-240 m), 54 m (240-360 m), 124 m (360+ m); 15 within the 10 m fuse; the shell passed BEHIND the plane by a
# median 31 / 43 / 72 m (= about the whole lead of a 50 m/s plane over the flight); 966 shots (56 %) at planes beyond 360 m; AA_Allies 92 shots:
# 1 within 10 m. [V code] _plane_target's own velocity estimate restarted every tick from the vehicle row, which vehicles.py refreshes every POLL_S
# 0.5 s: between rows the position did not move -> velocity halved each tick toward 0; the next row's jump (25 m in one tick) was thrown out as a
# teleport (> 250 m/s) - the lead stayed ~0, and the row itself is up to 0.5 s old. [V XPack2 / XPack1 / bf1942 Objects.rfa Weapons.con] every
# stock AA shell: velocity 300, gravityModifier 0, timeToLive CRD_UNIFORM 0.8-1.2 s (flak38, FlakPanzer) / 0.8-1.4 s (AA_Allies, Carrier_AA,
# AA_POW), explodeNearEnemyDistance 10 m (proximity fuse), radius 15-20 m. NOW: target position = its pilot's FLY report (bot planes, fresh) or the
# vehicle row moved on by the row's own velocity (vehicles.py, measured over >= 0.4 s) to now; lead from that velocity (3 passes, relative to the
# shooter's own velocity as before); a timed AA shell skips planes it cannot reach before its longest life (AA_SHELL_TTL); a splash shell
# (radius >= AA_SPLASH_R) aims at the lead point plus a random offset (AA_ERR_M per axis, new every AA_ERR_S) - roughly half of well-led shots then
# pass inside the 10 m fuse [D]; MG / cannon rounds (no splash) get no added error
AA_SHELL_TTL = {"flak18/36gunaa": (0.8, 1.4), "flak18/36gunbarrelaiaa": (0.8, 1.4), "75mmdpgunaa": (0.8, 1.4), "flak38_gun_fire": (0.8, 1.2), "flakpanzergunbarrel": (0.8, 1.2), "aa_allies_gunbarrel": (0.8, 1.4), "carrier_aa_gunbarrel": (0.8, 1.4), "aa_pow_gunbarrel2": (0.8, 1.4)}
AA_SPLASH_R, AA_ERR_M, AA_ERR_S = 10.0, 8.0, 0.5   # [D] splash radius that marks a flak shell / aim offset sigma per axis (m) / offset redraw interval
AA_REP_S, AA_EXTRAP_MAX_S = 0.5, 1.0               # [D] a FLY report this fresh is the target state / a vehicle row moved on at most this long
# v59z226 / s8t326 AA PLANE-AIM ERROR 2 (USER 2026-12-01 after the 23:06 Mimoyecques round: 'the AA guns (mainly flakpanzers) are too accurate against
# planes (so could you add a larger margin of error)'). FACTS [V 5 post-v59z186 Mimoyecques replays 11-25 00:14 / 09:21, 11-30 23:41 / 23:50, 12-01 23:06,
# scratchpad p326\aa_c47\ana aamiss2.py (each 'f' shell's straight 300 m/s path vs the enemy planes, every plane hp drop credited to ONE shell of its
# shooter) + planes.py]: bot flak38 shells fired within 360 m: 26-33 % took hp off a plane (the 23:06 round: flak38 25 %, FlakPanzer 18 %, AA_Allies
# 12 % of all their shells); the shells that took hp passed p50 6.8 m / p90 10-11 m from it (the 10 m fuse); before v59z186 (11-22 17:00, 11-24 17:20)
# 0.4-1.6 % ('they miss every shot on the C47'). Fighter air time (take-off to death) median Goblin 17-22 s / HO229 11-18 s in every post round
# (11-22 / 11-23: 57-122 s); the 23:06 round lost all 38 flown planes, 31 to AA (flak38 24, FlakPanzer 8 incl. 4 of the 8 C47s). MG nests at planes
# (mgmiss.py): 7.7 % of their rounds took hp, 3128 hp off C47s in the 5 rounds (flak38 3849) and 15 C47 kills (flak38 15) - C47 killers too.
# The human's own AA / MG rounds at planes (11-25 FlakPanzer 45, 12-01 MG42 nest 176): none took hp. [V code] v59z186 adds only AA_ERR_M 8 m per axis.
# RULE [D, size from aamodel.py: the real shells re-aimed with these terms, hits coupled to the real outcome, plane hp / deaths replayed]: a ground
# gun's aim at a plane - flak shell (AA_SPLASH_R) or map MG nest - gets on top of the v59z186 offset (a) a LEAD error along the plane's relative
# velocity: z x AA_LEAD_SD x the lead (velocity x flight time - grows with speed and range), z ~ N(0,1) redrawn every AA_LEAD_S and glided in over
# AA_GLIDE_L_S; (b) an ANGLE error across the line of fire: AA_ANG_DEG (MG nests AA_MG_ANG_DEG) sigma per axis x range, redrawn every AA_ERR_S and
# glided over AA_GLIDE_A_S (no feed-forward kick); both x walk = AA_WALK_MIN + (1 - AA_WALK_MIN) x exp(-t / AA_WALK_S), t = since this gun's first
# shot at this plane (a gap > AA_ENG_GAP_S starts over) - the gunner walks his fire in. Model: flak shells within 360 m that take hp 24 % -> 16 %,
# mean air time to an AA kill Goblin 30 -> 73 s, HO229 39 -> 79 s, AW52 55 -> 193 s, C47 95 -> 287 s, AA kills 122 -> 49 in 97 air-minutes; MG nest
# rounds that take hp 7.7 % -> 4.1 % (mgmodel.py) - between v59z186 (too sure) and v59z185 (never hit). Plane gun seats / tank MGs / landing craft:
# unchanged; ship flak on a vehicle seat that fires flak shells (Carrier_AA) gets it too [review]. AA_MG_ANG_DEG 0 = MG nests keep the old aim.
AA_LEAD_SD, AA_ANG_DEG, AA_MG_ANG_DEG = 0.35, 2.0, 1.0   # [D] lead error sigma (share of the lead) / angle sigma per axis (deg): flak / MG nests (aamodel / mgmodel)
# v59z227 / s8t327 PART 1 (the first round on v59z226, 12-02 02:00 Mimoyecques) [V scratchpad p327\air327\ana aamiss2.py / aacmp.py / aawalk.py, bot shells
# within 360 m that took hp, 12-01 23:06 (v59z225) -> 12-02 02:00]: FlakPanzer 25.0 -> 15.0 % (the target ~16 %), AA_Allies 20.4 -> 13.8 %, but flak38 - the gun that
# kills most (24 of the round's 40 plane kills, 6 of 8 C47s) - 31.1 -> 26.2 %: its first 2 s of an engagement 39.7 -> 22.4 %, later shells 33.6 -> 29.9 % (2-6 s)
# and at 150-250 m 31.5 -> 35.1 % (n 279 = 98 of its 249 hp shells) - sustained fire kept its accuracy. AA_WALK_MIN 0.6 -> 0.85: the walk-in is the one rule
# that sharpens later shells (factor p50 0.89 -> 0.96) [D]; the rest of the cause is not known [U] (aawalk.py by t_on in the next log).
AA_WALK_MIN, AA_WALK_S, AA_LEAD_S, AA_ENG_GAP_S = 0.85, 8.0, 2.0, 3.0   # [D] error left after walking in (v59z227: 0.6 -> 0.85) / walk-in time constant / lead redraw / gap that starts a new engagement
AA_GLIDE_L_S, AA_GLIDE_A_S = 0.5, 0.25   # [D] a new lead / angle draw is glided in over this long (the aim feed-forward is not kicked)
# v59z227 / s8t327 VEHICLE AND BOAT MGs AT PLANES GET ERROR 2 TOO [V 12-02 02:00 replay, vehmg.py: hp taken off enemy planes / hit rows / rounds fired with an enemy
# plane within 600 m]: PanzerIV MGs 450 hp / 52 / 330, R75 sidecar MG42 218 hp / 28 / 179 (188 hp of the first C47 in 5 s: 'GUNNER bot24 target ('v', ..) SEEN
# 600 m' - the R75 took the full AA path, not the lmg one (TANKMG_AA_M 250 m), with no plane error), Lcvp Brownings 300 hp / 45 / 139 (5 HO229 kills) - 8-32 % of
# the rows hit, the map MG nests WITH error 2 (1 deg): 65 rows of 2992 rounds (2.2 %): a gun not on a plane that fires no flak shell (land vehicle, landing
# craft, nest) aims at a plane with the MG nests' angle error AA_VMG_ANG_DEG (the lead error and walk-in as for the nests); 0 = the v59z226 rule [D]
AA_VMG_ANG_DEG = 1.0
from . import switches as _sw_
AA_ERR2 = _sw_.flag("aa_err2", True)
# s8t386 AA ERROR 3 (USER BoB test 00:55: 'Increase the AA's margin of error per shot - AI AA is still too accurate'. FACT [V bf42brain.log 00:55-01:02]:
# of 38 Axis sorties ending in death, ~24 were shot down at 60-160 m before any release). RULE [D]: the error-2 angle sigma x AA_ERR3_K, plus a
# fresh per-shot angle jitter AA_SHOT_DEG sigma per axis x range at every aim update (not walked in, not glided). Switch aa_err3 (0 = s8t327 error 2).
AA_ERR3_K, AA_SHOT_DEG = 1.5, 1.5
# s8t390 PLANEGUNERR (USER BoB test 2026-12-10: 'Make JU88/other plane tailgunner gunners less accurate and give them a margin of error, like the AA
# Gun's'. FACT [V code]: error 2 / 3 skipped every gun in a plane (_plane_of(i) is not None) - plane gunners aimed with the exact lead). RULE [D]:
# a gunner in a plane aiming at a plane gets the flak's error: lead error, AA_ANG_DEG x AA_ERR3_K angle (walked in as the flak's) and the per-shot
# jitter AA_SHOT_DEG. Switch planegunerr.
# s8t409 GUNLOGQUIET (BoB round 2: 29139 GUNNER lines in 16 min, 10812 of them 'tgt -' status lines of idle gunners every 0.5 s - most of the
# log). RULE: the per-gunner status line is written every 0.5 s while the gun has a target or fires, else every GUNLOG_IDLE_S. Switch gunlogquiet.
GUNLOG_IDLE_S = 10.0
try: GUNLOGQUIET_ON = _sw_.flag("gunlogquiet", True)
except Exception: GUNLOGQUIET_ON = True
try: PLANEGUNERR_ON = _sw_.flag("planegunerr", True)
except Exception: PLANEGUNERR_ON = True
try: AA_ERR3 = _sw_.flag("aa_err3", True)
except Exception: AA_ERR3 = True   # switch aa_err2: 0 = the v59z186 aim (AA_ERR_M only)
def _aa_glide(q, now, g): return q[1] + (q[2] - q[1]) * min(1.0, (now - q[0]) / g) if g > 0 else q[2]
def aa_err2_offset(st, key, now, gun, aim, lead, ang_deg, rnd=random):
    """v59z226: the extra aim offset (dx, dy, dz) of a gun (state dict st, at gun) aiming at plane key through aim; lead = aim minus the plane's
    position now (rules at AA_LEAD_SD). The draws and the walk-in clock live in st['aa_e2'][key]"""
    d = st.setdefault("aa_e2", {}); e = d.get(key)
    if e is None:
        if len(d) >= 8:
            for k_ in [k_ for k_, q in d.items() if now - q["seen"] > 10.0]: d.pop(k_, None)
        e = d[key] = dict(seen=now, f0=None, lf=None, l=(now - 99.0, 0.0, rnd.gauss(0.0, 1.0)), h=(now - 99.0, 0.0, rnd.gauss(0.0, 1.0)), v=(now - 99.0, 0.0, rnd.gauss(0.0, 1.0)))
    e["seen"] = now
    if now - e["l"][0] >= AA_LEAD_S: e["l"] = (now, _aa_glide(e["l"], now, AA_GLIDE_L_S), rnd.gauss(0.0, 1.0))
    if now - e["h"][0] >= AA_ERR_S: e["h"] = (now, _aa_glide(e["h"], now, AA_GLIDE_A_S), rnd.gauss(0.0, 1.0)); e["v"] = (now, _aa_glide(e["v"], now, AA_GLIDE_A_S), rnd.gauss(0.0, 1.0))
    t_on = (now - e["f0"]) if (e["f0"] is not None and e["lf"] is not None and now - e["lf"] <= AA_ENG_GAP_S) else 0.0
    wk = AA_WALK_MIN + (1.0 - AA_WALK_MIN) * math.exp(-t_on / AA_WALK_S)
    fx, fy, fz = aim[0] - gun[0], aim[1] - gun[1], aim[2] - gun[2]; R = math.sqrt(fx * fx + fy * fy + fz * fz) or 1.0
    ux, uy, uz = fx / R, fy / R, fz / R; hn = math.hypot(uz, ux) or 1.0; hx, hz = uz / hn, -ux / hn   # across the line of fire: horizontal (up x u) and vertical (u x h)
    vx, vy, vz = uy * hz, uz * hx - ux * hz, -uy * hx
    a = math.radians(ang_deg) * wk * R; zh, zv = _aa_glide(e["h"], now, AA_GLIDE_A_S), _aa_glide(e["v"], now, AA_GLIDE_A_S); k = _aa_glide(e["l"], now, AA_GLIDE_L_S) * AA_LEAD_SD * wk
    return (k * lead[0] + a * (zh * hx + zv * vx), k * lead[1] + a * zv * vy, k * lead[2] + a * (zh * hz + zv * vz))
def aa_err2_fired(st, key, now):
    """v59z226: the gun fired at plane key now - runs the walk-in clock (a gap > AA_ENG_GAP_S restarts it)"""
    e = (st.get("aa_e2") or {}).get(key)
    if e is None: return
    if e["lf"] is None or now - e["lf"] > AA_ENG_GAP_S: e["f0"] = now
    e["lf"] = now
# v59z204 MG NEST AIM ERROR (USER 2026-11-28 after the Omaha tests: 'As you did with the AA guns, can you add a little bit of margin of error to the
# emplacement MG's?'): a map MG nest (step: nest_ = guns_<mod>.json kind 'mg', not a vehicle / craft / AT / ship gun - Stationary_mg42 / mg34 /
# Browning tripods) aims at a SOLDIER with a random angular offset, gaussian MG_ERR_YAW_DEG / MG_ERR_PITCH_DEG (sigma), redrawn every MG_ERR_S and on a
# new target - the gun walks its bursts onto the man instead of every burst being centred (at 150 m: sigma 0.8 m sideways, 0.5 m up / down; the
# fire gate and the game's own dispersion come on top). Applied to the aim error, not the target angles, so the lead feed-forward is not kicked
# by a redraw. Planes / vehicles / mortars: no change [D]
# s8t447 (USER 2026-12-15: "MG Margins of error should be slightly higher across all mods"): sigma 0.3 / 0.2 -> 0.45 / 0.3 deg (at 150 m 1.2 m
# sideways, 0.8 m up / down); every map MG nest of every mod (MGPOST guns included)
MG_ERR_YAW_DEG, MG_ERR_PITCH_DEG, MG_ERR_S = 0.45, 0.3, 0.8
def wrap(a): return (a + 180.0) % 360.0 - 180.0
# s8t458 SHIPCANNON (USER 2026-12-17 21:25 FH Tarawa test: 'the destroyer is firing it's cannons at the Japanese planes. It shouldn't be' - fixed for the base game in s8t45 / s8t50).
# FACTS [V replay_20261217-212546 'f' records + bf42brain.log + vehicles_FH / vehicles_bf1942]: bot15 in the Fletcher's rear 5-inch mount (Fletcher_Back_Canons_PCO, gunner.py) fired
# fletcher_GunBarrel at pitch +10.0 / +12.2 with a Zero 7-14 m off the line of fire at 292-315 m ('GUNNER bot15 target ('v', '0x1DC7BF88') SEEN'). gun_kind tests 'shell faster than
# CANNON_V 250 m/s' BEFORE 'a destroyer / battleship seat': the base game's Fletcher shell is 160 m/s (ship test reached -> 'ship', no planes), FH's is 430 m/s -> the fast-cannon branch,
# which returns None (= AA / MG, planes first) for any gun on a ship. RULE [D] (switch shipcannon): on a destroyer / battleship a seat is AA (planes) only when its PCO name says 'aa' or
# its guns fire CANNON_ROF+ rounds/s with no shell splashing SHIP_SHELL_R or more (FH 20 mm: 7.5/s, radius 0; base Browning 10/s); every other gun seat is 'ship' (FH 5-inch: 0.1/s,
# radius 20; Yamato secondaries: 3/s, radius 15 - 'ship' as before). 0 = as before
try: SHIPCANNON_ON = _sw_.flag("shipcannon", True)
except Exception: SHIPCANNON_ON = True
SHIP_SHELL_R = 5.0   # [D]
# s8t461 SHIPSEC (USER 2026-12-18 Tarawa test: 'now the back destroyer guns don't shell emplacements on the island and just sit idle since we told them
# not to fire at planes. They should be participating in the shelling of the island with the main guns'). FACTS [V bf42brain.log 12:31-12:48]: bot18 sat
# 997 s in Fletcher2's rear 5-inch mount (fletcher_GunBarrel, limits -120..120 / -60..10), 103 status lines all 'tgt -', 0 rounds; gun_kind 'ship'
# (SHIPCANNON) -> _ship_target (enemy ships only) -> _target_at (vehicles / soldiers this gunner SEES) - the island's guns lie 480-650 m off, the
# driver shelled them (CREWFIRE 22x Type88DPGun ...) only through the driver's own SHIPEMPL / EMPLRANGE list (a gun emplacement's place is known).
# RULE [D] (switch shipsec): a destroyer / battleship cannon seat ('ship') with no enemy ship and no SEEN crewed vehicle takes the nearest hostile
# gun emplacement of naval.emplacements (manned first) within the ship's emplacement range (naval.fs_range_empl), inside its arc and pitch limits,
# by the shell's ballistic arc - not one with an own man within SHIPSEC_OWN_M (the shell's splash). The target counts as known (seen) like the
# driver's. 0 = as before
try: SHIPSEC_ON = _sw_.flag("shipsec", True)
except Exception: SHIPSEC_ON = True
SHIPSEC_OWN_M, SHIPSEC_MIN_M = 30.0, 30.0   # [D]
CANNON_ROF, AA_UP_MIN = 2.0, 60.0   # [D] v59z139: see gun_kind (a slow-firing stationary gun that cannot elevate to 60 deg is a cannon)
# v59z199 MORTARS - INDIRECT FIRE (USER 2026-11-28 Omaha Charlie test 2: 'Are bots using the mortars? If not, they should.'). FACTS [V s8t291 logs +
# vehicles_FH.json]: bots DID man all five (GUNUSE: Mortar at (850,1367) (1103,1358) (941,1156) (1063,1149), MortarBattery (1131,1573)) as
# 'coast' guns: MortarBattery fired at landing craft 741-871 m away (GUNNER bot0 'SEEN 871 m pitch -45'), the others had no target. The data:
# Mortar / MortarBattery seat pitch -86..-36 (elevation 36-86 deg only), MortarFirearm velocity 100, gravity_mod 2.0, radius 15, rof 0.2 - with
# the measured world g (~14.2) x 2 the reach is v^2 / g ~ 350 m, and the low-arc solution the coast / AT code used lies below 36 deg for any
# range under ~335 m (out of the arc: no target). RULES [D]: a seat whose LOWEST elevation is IND_MIN_EL or more and whose weapon has a splash
# radius is INDIRECT: targets = enemies the TEAM knows (IND_MEM_S) and crewed enemy vehicles (landing craft too) within reach, solved on the
# HIGH arc (vehicles.ballistic_el_high; the low arc when only it fits), led by the target's speed over the shell's flight time (capped), never
# with a friend within radius + IND_FRIEND_M of the aim point or the gunner within IND_MIN_M; the point with the most enemies within
# radius x IND_CLUSTER_F wins (a crewed vehicle counts IND_VEH_SCORE + the men in it); one shell per reload (the AT path), the pitch error under IND_PITCH_TOL.
IND_MIN_EL = 25.0
IND_MEM_S = 8.0
IND_FRIEND_M = 8.0
IND_MIN_M = 30.0
IND_CLUSTER_F = 0.7
IND_VEH_SCORE = 3
IND_LEAD_MAX_SOLDIER, IND_LEAD_MAX_VEH = 10.0, 60.0
# s8t335 (FACT [V r335 analysis C]: 1 hit in 1203 M4A1 shells; the high arc flies ~10-11 s, a walking man is 30-50 m past the 10 m lead cap): a lone soldier
# (fewer than 2 foes at him) whose lead would pass the cap by half the blast radius is not a mortar target (gun_ind_lead_skip) [D]. Switch 'indleadskip'.
IND_LEAD_SKIP = True
IND_SWITCH = 2
IND_PITCH_TOL = 0.5
# s8t340 MORTAR ON A TILTED MOUNT (USER 2026-12-04 'Yes fix the notes you'd change and apply them for every map's vehicles/emplacements'; 'gunners were silent').
# FACTS [V Broodseinde round 23:25-23:33, bf42brain.log GUNNER lines]: the FlyingPig (trench mortar) gunner never fired; its barrel stands ~60 deg up on its
# mount - gun direction y 0.87 at bundle pitch 0 (world elevation ~60.5 - bundle pitch) while the bundle limits are -15..15; the indirect test reads the
# BUNDLE limits (lowest elevation -15 < IND_MIN_EL) and the tilt fix skips tilts over TILT_MAX_DEG - a mortar taken for a direct gun that needs SEEN targets.
# NOW [D]: a seat whose tilt (world minus bundle pitch) is over TILT_MAX_DEG (up to IND_TILT_MAX_DEG) and whose limits moved by that tilt pass the indirect
# test (lowest elevation >= IND_MIN_EL, a weapon with a splash radius) is a mortar on a tilted mount: decided once per mount before indirect() keeps its
# answer; the tilt is then applied like a small one (world pitch, limits moved). Sign +1 seats only, not planes / the pitch-from-direction seats; review s8t340:
# stationary guns only (a map gun or a vehicle with no driver seat). Switch indtilt.
IND_TILT_ON = _sw_.flag("indtilt", True)   # switch indtilt
IND_TILT_MAX_DEG = 89.0
# v59z207 MORTAR AIM ERROR (USER 2026-11-29 Omaha test 13:56: 'Can you add a margin of error to the mortar aims?'). FACTS [V bf42brain.log 13:57-14:12 +
# replay_20261129-135637, session scratchpad rep_mortar.py]: 443 'MORTAR shot' lines at 58-390 m (mean 256), the gun on its solved aim point when it
# fired (yaw err mean 0.24 deg, pitch err < IND_PITCH_TOL) - the shell went where the solution said, lead included; 328 MortarFirearm shells killed
# 196 soldiers (players seated in a Mortar at the kill), 39 % of the round's 497 Axis kills, most at 200-390 m. RULE [D]: each shell is aimed at the
# chosen point plus a random error - gaussian, IND_ERR_RANGE_F x the distance long / short and IND_ERR_LAT_F x the distance sideways (300 m: sigma 15 m
# and 7.5 m); the next shell at the same spot (aim point within IND_BRACKET_M of the last shell's, within IND_BRACKET_S) walks in - the error x
# IND_BRACKET_K per shell, down to IND_ERR_MIN_K; a new spot starts over. The point is still CHOSEN by the true positions (enemies there); friends are
# tested at the true point AND where the shell is really aimed.
IND_ERR_RANGE_F, IND_ERR_LAT_F = 0.05, 0.025
# s8t509 STAYGUN (USER: 'Adress the entire not solved list': the slope west of the river on Amiens). FACTS [V w551-w555, scratch slopewhy.py / cbat.py / switchwhy.py]: 64 of 97 French fell on the slope to the German field guns, most from
# three places; the French howitzers fire at those guns from the first minute (12 gunners a round), but 198 of 244 times only ONE shell at a target, 208 of 280 shells at a gun with the full first error (half of them outside the blast):
# the target counted as 'current' only while it was valid in every single tick - a friend near the line or a lost contact for one tick in the 10 s of loading and an equally good gun took its place. In 118 of 256 changes the old one was
# shelled again within 90 s. RULE [D] (switch staygun): the standing gun / vehicle the last shell went to stays the current target for IND_STAY_S after the shell, and another one takes its place only when it is worth IND_STAY_MORE more;
# after IND_STAY_N shells in a row the gun is free again. Dead, left or out of reach = not in the list, the gun picks anew as before.
IND_STAY_ON = _sw_.flag("staygun", True); IND_STAY_S, IND_STAY_MORE, IND_STAY_N, IND_STAY_V = 30.0, 4, 6, 0.5
IND_BRACKET_M, IND_BRACKET_S, IND_BRACKET_K, IND_ERR_MIN_K = 20.0, 30.0, 0.8, 0.5
# v59z227 / s8t327 AT GUNS AGAINST INFANTRY (USER 2026-12-02 after the 02:00 Mimoyecques round: 'Look at what I did with the Pak 40 - I killed a lot of Axis
# infantry that were bunched up. I have both not seen ai Pak 40's/AT emplacement guns be so effective, nor did I see the AI axis infantry spreading out enough
# ...'). FACTS [V replays 12-02 02:00, 12-01 23:06, 11-30 23:50: 'f' Pak40Gun shells flown at 100 m/s with g 14.5 (weapon_g_learned.json xpack2 Sherman 14.7 at
# gravity x1) to the heightmap / collision spans, 'a' hp drops credited to the shooter within the flight time, brain-log 'AT shot' lines matched to the shells;
# scratchpad p327/pak40/ana pakshots.py, attgt.py, pitchcorr.py, directkill.py, groupval.py]: the human fired 12 shells in 46 s from the Pak40 at (963,618) at
# men 74-85 m away on one lane: 8 kills (0.67 per shell), 5 of them full-health men (direct hits). AI Pak40 gunners: 02:00 round, Allies on the captured guns
# 349 shells / 55 kills, Axis 33 shells / 0 kills (28 at landing craft 300-540 m: 5 hits, none sunk; 5 at soldiers 300-400 m); 12-01 Axis 93 / 7 (range p50
# 275-318 m); 11-30 Axis 82 / 9 (p50 290-302 m). Kills per shell by range (brain AT shot lines matched to the shells, shooter / target ids from the DLL
# ROSTER lines): <= 200 m 0.18 (327 shells), 200-300 m 0.07 (126; 250-300 m 8 kills in 52, all on 11-30), > 300 m 0.02 (114). The aim is good: of 231
# soldier-target shells 176 passed within 3 m sideways and came down p25 / 50 / 75 -0.9 / +1.5 / +3.2 m along the line from the man; |pitch err| at the shot
# under 0.15 deg for 203. [V Objects.rfa / Game.rfa] Pak40Projectile material 129 (direct hit: 10 x 10 vs soldier materials 40-42 = a whole man) and material2
# 134 (splash: 10 x 8 = 80 % of a man; no radius line); the replay agrees: of the round's 63 Pak40 kills 14 were full-health men (shell path within ~2 m of
# them; 5 of them the human's) and 49 wounded men finished by a later shell (46 of the AI's 55); 73 full men were hurt by at most 26 / 30. Game AI data:
# Pak40MainGun maxRange 250. Kills / hp hits per shell with 0 / 1 / 2 / 3+ enemies within 10 m of the impact: 0.07 / 0.15 / 0.31 / 0.18 and 0.15 / 0.46 /
# 0.93 / 1.24 - and only 11 % of the AI shells came down with 2+ men within 10 m (the gun takes the NEAREST seen man, _target).
# RULES (switch atinf) for a slow-shell AT gun (mounted 'at', not a mortar, shell <= AT_INF_V m/s): (1) soldiers only within AT_INF_MAX_M, landing craft
# (AT_CRAFT_VTS) only within AT_CRAFT_MAX_M; crewed armour first as before (any range in the arc); (2) among the soldiers it SEES in range (those it can fire at
# now first) the one whose splash catches the most team-known enemies: the man 1 + each other enemy 1 within AT_GROUP_R0, falling to 0 at AT_GROUP_R1, +
# AT_GROUP_KEEP within AT_GROUP_R1 of its last shell's aim point for AT_GROUP_KEEP_S (fire stays on a group - the next shell kills the men the last one
# wounded); the held target stays unless another scores AT_GROUP_SWITCH more, ties -> the nearer. Aim, lead, drop and fire gate unchanged (the body aim: a
# direct hit kills, a shell at the feet only wounds a full man). GUNGROUP lines; AT shot lines end with 'group <score>'; counters gun_at_group_pick,
# gun_at_inf_far, gun_at_craft_far. Each AT / mortar shell at soldiers also marks the target team's splash zone (brainlib/splash.py, switch splashsp).
AT_INF_V, AT_INF_MAX_M, AT_CRAFT_MAX_M = 200.0, 300.0, 300.0   # [D from V above] slow AT shells (Pak40 / AT25 100 m/s [V guns_XPack2.json]); beyond 300 m 2 kills in 114 shells (250-300 m 8 in 52 - kept); craft like soldiers
AT_CRAFT_VTS = ("VTLcvp",)   # [V 02:00 round: 28 Pak40 shells at landing craft 300-540 m, 5 hits, none sunk]
AT_GROUP_R0, AT_GROUP_R1, AT_GROUP_KEEP, AT_GROUP_KEEP_S, AT_GROUP_SWITCH = 4.0, 10.0, 1.0, 8.0, 0.75   # [D] splash weight full / zero distance (V: men damaged 0.36-0.52 at 0-4 m, 0.2-0.3 at 6-10 m), group memory bonus / life (~3 reloads of 2.9 s), switch margin
AT_GROUP_RANGE_M, AT_GROUP_RANGE_K = 250.0, 0.5   # s8t327 review: score - K per 50 m beyond 250 m [V 3 rounds: 250+ m 0.05 kills per shell vs 0.18 at 150-250 m]
# s8t327 review: far targets (soldiers beyond AT_INF_MAX_M, landing craft beyond AT_CRAFT_MAX_M) are demoted, not dropped: soldiers in range and nearer
# craft win, a far one is the fallback when nothing else is in reach (1 kill in 52 such shells - firing costs nothing then).
ATINF = _sw_.flag("atinf", True)
# s8t496 SLOWHOLD (audit of the USER's Goodwood round: 'gun targets flicker'). FACTS [V log 21:16-21:27, bot41, FH Pak40, a shell every ~3 s]: 163 targets in 628 s, 92 of them left without a shell (63 of the 120 it SAW), most
# held 1-4 s, 34 shells = one in 18 s: the machine-gun rules (nearest, the one who just fired, GUN_COMMIT_S) sent it on before it had turned (~14 deg/s) and fired. RULE [D] (switch slowhold): a slow gun ('at') keeps a man it has
# seen within GUN_SEEN_MEM_S until SLOW_SHELLS shells at him, SLOW_HOLD_S at most, unless another is nearer than SLOW_NEAR_M and half his distance. Vehicles come first as before (_target_at). 0 = as before.
SLOWHOLD_ON = _sw_.flag("slowhold", True)
# s8t498 LIGHTHOLD. FACTS [V server rounds 12-22 Kharkov / Bocage / Alpenfestung, scratch gtf.py]: machine gunners went back to the target left within 3 s 102, 117 and 266 times a round, and 59, 92 and 209 of these were a
# soldier and a light vehicle, both SEEN, by turns (d1 01:09:46 bot61: vehicle 116 m, soldier 415 m, vehicle): MGLIGHT took whichever was nearer in this tick, and a vehicle between two sight checks (1 s) counted as unseen.
# RULE [D] (switch lighthold): the held one of the two stays for GUN_COMMIT_S unless the other is seen at less than half its distance; after that, both seen, the other must be KEEP_M nearer. A held vehicle listed by
# _seen_vehs counts as seen during the commit time. A held soldier out of sight gives way at once as before. 0 = as before
LIGHTHOLD_ON = _sw_.flag("lighthold", True)
def light_first(s, tgt, lv, now):
    """soldier target tgt or None, light vehicle lv ((key, yaw, pitch, distance, seen)) -> True: the vehicle (rule at LIGHTHOLD_ON)"""
    first = tgt is None or not tgt[4] or (lv[4] and lv[3] < tgt[3])
    if not LIGHTHOLD_ON or tgt is None or s.get("tgt") not in (lv[0], tgt[0]): return first
    veh = s["tgt"] == lv[0]; held, oth = (lv, tgt) if veh else (tgt, lv)
    if not veh and not tgt[4]: return first
    if s.get("tgt_t") is not None and now - s["tgt_t"] < GUN_COMMIT_S: return veh != bool(oth[4] and oth[3] < 0.5 * held[3])
    if held[4] and oth[4]: return veh != (oth[3] < held[3] - KEEP_M)
    return first
SLOW_SHELLS, SLOW_HOLD_S, SLOW_NEAR_M = 2, 9.0, 120.0
def slow_hold(st, now, seen_age, d_held, d_best):
    """s8t496 (rule at SLOWHOLD_ON): st = the gunner's state, seen_age = seconds since he saw the held man, distances -> True: he stays on him"""
    if not SLOWHOLD_ON or not st.get("at") or st.get("tgt_t") is None or seen_age >= GUN_SEEN_MEM_S or now - st["tgt_t"] >= SLOW_HOLD_S: return False
    return (st.get("shots") or 0.0) - st.get("tgt_sh", 0.0) < SLOW_SHELLS and not (d_best < SLOW_NEAR_M and d_best < 0.5 * d_held)
def at_group_w(d):
    """v59z227: splash weight of a man d m from the aim point (rules at AT_INF_V)"""
    return 1.0 if d <= AT_GROUP_R0 else (0.0 if d >= AT_GROUP_R1 else (AT_GROUP_R1 - d) / (AT_GROUP_R1 - AT_GROUP_R0))
def at_group_pick(cands, foes, cur=None, last=None, now=0.0):
    """v59z227 (rules at AT_INF_V): cands [(key, x, z, dist, payload)] the gun can take, foes [(key, x, z)] team-known enemies, cur = the held target's key,
    last = (x, z, t) of its last shell's aim point -> (chosen cand, its score, {key: score}); (None, 0.0, {}) without cands"""
    if not cands: return None, 0.0, {}
    lf = last is not None and now - last[2] <= AT_GROUP_KEEP_S; sc = {}
    for c in cands:
        s_ = 1.0
        for f in foes:
            if f[0] == c[0]: continue
            dx, dz = f[1] - c[1], f[2] - c[2]
            if abs(dx) >= AT_GROUP_R1 or abs(dz) >= AT_GROUP_R1: continue
            s_ += at_group_w(math.hypot(dx, dz))
        if lf and math.hypot(c[1] - last[0], c[2] - last[1]) <= AT_GROUP_R1: s_ += AT_GROUP_KEEP
        s_ -= AT_GROUP_RANGE_K * max(0.0, c[3] - AT_GROUP_RANGE_M) / 50.0   # s8t327 review: a mild range tie-break
        sc[c[0]] = s_
    best = max(cands, key=lambda c: (sc[c[0]], -c[3]))
    if cur is not None and best[0] != cur:
        cc = next((c for c in cands if c[0] == cur), None)
        if cc is not None and sc[best[0]] < sc[cur] + AT_GROUP_SWITCH: best = cc
    return best, sc[best[0]], sc
# s8t498 SEATCANNON. FACTS [V BF1918 server rounds 2026-12-22, Villers_Bretonneux / Broodseinde]: the men in the side turrets of the Mark IV (Mark4Gun: 57 mm, 100 m/s, one shell per 4 s) held the
# trigger like a machine gunner with the gun laid straight at a SOLDIER, no drop of the shell: launch -0.23 deg at 190 m -> into the ground 86 m out, and so GUNARC found 227 of 245 arcs blocked and held the
# fire; enemy tanks were never a target. Cause: only a gun of the map's gun list has kind 'at'. RULE [D]: the seat of a land vehicle that drives (land_mg; not the self-propelled guns, whose gunner crew.py
# aims) whose fire weapon is a slow single shot (<= SEATCAN_ROF /s) with a splash (>= SEATCAN_R m), no indirect fire and no flak, is a cannon: the anti-tank gun's path (arc, lead, enemy vehicles first, one
# shell per reload). Switch seatcannon
SEATCAN_ROF, SEATCAN_R, SEATCAN_NOT = 1.5, 1.0, ("VTArtillery",)
try:
    from . import switches as _sw98
    SEATCANNON_ON = _sw98.flag("seatcannon", True)
except Exception: SEATCANNON_ON = True
CANNON_V = 250.0      # [D] s8t50: a seat whose fastest shell is slower than this is a cannon (ships 160 / 200, Defgun 125); AA 300, MGs 1000 [V vehicles_bf1942.json]
# s8t332 PITCH UP = POSITIVE (FH Foy FACTS [V replay 20261202-214219, scratchpad r332foy\foy_flak\pitch88.py]: the FH Flak18Artillery's pitch bundle read +10.6 deg
# while the user's shots left at +10.7 deg elevation - positive = UP for this gun, limits -5..85 [V vehicles_FH.json]; every other gun seen so far is
# down-positive (MG -70 = up, Flak38 -75..5, mortar -86..-36). No bot ever sat in it, so the DLL sign (field 39) for it is unknown [U]): a stationary cannon
# ('coast') whose limits reach 45+ deg on the positive side and further than on the negative side, with sign 1, is read as up-positive (sign -1) [D].
# Switch pitchup (0 = as before).
PUP_ON = _sw_.flag("pitchup", True)
# s8t431 DUAL-PURPOSE FLAK (USER 2026-12-12, the FH Flak 18/36 and Vierling: 'they're duel purpose' = planes AND ground targets, every map).
# FACTS [V bf42brain.log 13:53-13:55, FH_Bombing_The_Reich-1943]: six men sat in Flak18/36AA guns, 0 rounds, 'idle 25 s' - gun_kind read the seat's
# pitch minimum only (-5; up is +85 there), so the 0.3 /s gun was a slow cannon ('coast': never planes). The Vierling (bot14): raw pitch -21.9 while the gun
# points 3.4 deg up, +4.0 -> 30 deg up: its barrels sit 24 deg up in their cradle ([V Objects.con] setRotation 180/-24/0; SdKfz7 the same), with the
# mount's slope 23.5-25.6 deg = on both sides of TILT_MAX_DEG 25 (gun_tilt_fix 3955, gun_tilt_skip 800): the aim jumped 25 deg up and down.
# [V Flak18-36/Objects.con, Type88DPGun/Objects.con]: the gun fires an AP and a flak FireArms at once; two bundles on c_PIThrottle turn one of them 135 deg
# out of the barrel. Rest (0) = AP loaded. Sign: acceleration < 0 turns against the input ([V log] +lookY lowers raw pitch on these guns, acc -100; all other
# guns acc > 0), so throttle +1 = AP, -1 = flak [U: not yet seen in the game]. Damage per shell [V vehicles_FH.json damage]: AP 17 Sherman / 25 M3A1 /
# 26 Willys, flak 0.5 / 30 / 40 + 25 m splash (soldiers 10-30); Vierling 0 / 2 / 6 per round.
# RULE [D] (switch dualflak): a fixed VTAAGun / AAGun whose data pitch is up-positive (max >= DUAL_UP_DEG) or that has an AP + flak pair: 1. a SEEN crewed
# land vehicle it can hurt (>= DUAL_HURT_HPS hp per second) within DUAL_VEH_M, else a SEEN soldier within DUAL_SOL_M; 2. a plane; 3. any other ground
# target. The shell follows the target: planes / soldiers flak, vehicles the shell that hurts them most. No flak shell where own men stand in its splash.
DUAL_ON = _sw_.flag("dualflak", True)
DUAL_UP_DEG, DUAL_V_MIN, DUAL_V_MAX, DUAL_TILT_DEG = 50.0, 250.0, 700.0, 35.0
DUAL_VEH_M, DUAL_SOL_M, DUAL_KNOWN_M, DUAL_REACH_M = 250.0, 100.0, 300.0, 500.0   # [D] vehicle / soldier taken before a plane; known (unseen) vehicle: the gun turns there; AP reach
DUAL_HURT_HPS, DUAL_SPLASH_K, DUAL_SWAP_S = 1.0, 0.6, 0.15   # [D] hp per second worth a shot; part of the splash radius kept free of own men; no shot this long after a shell change
DUAL_SEL = {"flak18/36gunap": 1, "flak18/36gunaa": -1, "75mmdpgunap": 1, "75mmdpgunaa": -1}   # weapon -> throttle that turns it into the barrel [V Objects.con]
def dual_shells(vtype, seat):
    """s8t431 -> [dict(key, name, v, gm, rad, rof, ad, asp, reach)] of a dual-purpose flak seat (rules at DUAL_ON; key = throttle, 0 = one shell), else None"""
    if not DUAL_ON or vtype not in ("VTAAGun", "AAGun"): return None
    ws = [w for w in (seat or {}).get("weapons") or [] if isinstance(w, dict) and (w.get("velocity") or 0.0) > 0.0]
    if not ws or not DUAL_V_MIN <= max(w["velocity"] for w in ws) <= DUAL_V_MAX: return None
    p = (seat or {}).get("pitch") or {}; lo, hi = float(p.get("min") or 0.0), float(p.get("max") or 0.0)
    sel = [w for w in ws if str(w.get("name") or "").lower() in DUAL_SEL]; pair = len({DUAL_SEL[str(w["name"]).lower()] for w in sel}) == 2
    if not pair and not (hi >= DUAL_UP_DEG and lo <= 0.0 and hi > abs(lo)): return None
    out = []
    for w in (sel if pair else [next((q for q in ws if q.get("fire_slot") == 8), ws[0])]):
        nm = str(w.get("name") or "").lower(); tl = AA_SHELL_TTL.get(nm); gm = w.get("gravity_mod")
        out.append(dict(key=DUAL_SEL.get(nm, 0) if pair else 0, name=w.get("name"), v=float(w["velocity"]), gm=1.0 if gm is None else float(gm), rad=float(w.get("radius") or 0.0),
                        rof=float(w.get("rof") or 0.3), ad=w.get("att_direct"), asp=w.get("att_splash"), reach=min(DUAL_REACH_M, float(w["velocity"]) * tl[0]) if tl else DUAL_REACH_M))
    return out
MORT_ON = _sw_.flag("vmortar", True)   # s8t333 (rule at soloswap MORT_ON): a mortar seat's mount / hull-turn requests (_mort_pub)
COAST_GUN_M = 1200.0  # [D] s8t50: coastal-gun range for ships / landing craft (125 m/s shells; vacuum max ~1590 m)
SHIP_GUN_M = 1500.0   # [D] v59z16: ship-gun range for enemy ships (160 m/s shells reach ~2600 m on a low arc in vacuum; drag [U])
FF_PLANE_R, FF_VEH_R, FF_SOLDIER_R, FF_BEYOND_M, FF_HOLD_S = 12.0, 5.0, 2.0, 30.0, 0.5   # [D] v59z162: friendly-fire gate (ff_block) - plane / vehicle / soldier radius round the line of fire, past the target, hold
FF_SELF_START_M, FF_SELF_M, FF_SELF_H = 2.0, 25.0, 1.5   # [D] v59z164 ff_block own airframe: from / to (m along the line of fire), height band round the airframe
FF_SELF_SKIP_M, FF_SELF_MESH_M = 2.5, 40.0   # v59z167 own_airframe mesh trace: from (the cabin wall round the gun; fit on the 17:00 round: 17 / 23 losses vs 1 / 76 [V]) / to [D]
FF_PLANE_VTS = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")
# v59z185 PLANE GUN SAFE ARC (USER 2026-11-24 16:50 test: 'C47 gunner still shot his own plane multiple times'). FACTS [V 13 brain logs, COAXIMPACT
# + GUNSELF of C47Browning_PCO1 gunners, gun yaw = the yaw bundle angle the GUNNER lines log]: all 10 rounds that stopped at the own C47 left with
# the gun at |yaw| 50-131 (-50 -57 -61 -62 -67 -102 -108 -121 -128, +109); all 8 rounds fired at |yaw| <= 45 flew clear (-25 -17 -17 -14 -10 0 +5
# +45); the v59z167 mesh test (pivot inside the closed 103-triangle hull) finds the hull only in the cabin wall within 2.5 m for both 16:44 hits
# (-61/+6, +109/-23) - the mesh is too coarse to show what the rounds hit. Rule: this gun takes targets and fires only within the arc [D 40 =
# 10 deg inside the nearest hit]; other plane guns keep the mesh + learned bans
PLANE_GUN_ARC = {("c47", "c47browning_pco1"): 40.0}
def _one_gun_seat(d):
    """s8t339 (brainlib/vehlearn.py MULTI): a stationary gun = one seat, or (switch vgunmulti) one WEAPON seat that is seat 0 with other seats beside it
    (BF1918 MarkIHowitzer + its 'Craner' passenger) - was len(seats) == 1, so such a gun's gunner aimed as an AA / MG seat (planes first)"""
    ss = (d or {}).get("seats") or []
    if len(ss) == 1: return True
    return MULTI_ON and len(ss) > 1 and bool((ss[0] or {}).get("weapons")) and sum(1 for s in ss if isinstance(s, dict) and s.get("weapons")) == 1
try: MULTI_ON = _sw_.flag("vgunmulti", True)
except Exception: MULTI_ON = True
GUN_SELF_STEP_M, GUN_SELF_HOLD_S, GUN_SELF_CONE_DEG, GUN_SELF_NEAR_M, GUN_SELF_LOW_M, GUN_SELF_MAX = 40.0, 1.5, 12.0, 80.0, 10.0, 40   # v59z184 learned self-hits (on_impact): first physics step [V] / hold / ban cone / target nearer = maybe the target / plane lower = maybe terrain / bans per gun [D]
# s8t361 GUNRELEASE (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39:24 SHIPRELEASE t1 ON; CREWEXIT 'release Hatsuzuki (extra post)'
# for bot15 / bot6 and 'release Shokaku (extra post)' for bot11 about every 30 s from 21:39:24 to the end; no 'GUNNER ... leaves' line for them; GUNNER lines
# went on (bot6 / bot11 mostly 'tgt -'); CENSUS ship_post ~4.1 men 21:39-21:47]: naval.release_tick asks posts to leave with crew.request_exit (crew.exit_req),
# which only crew.step runs - a ship / stationary gun seat runs gunner.step (bf42brain gun_tick), so the order was never carried out. RULE [D]: a bot in a gun
# seat of a SHIP (naval role) or of a STATIONARY gun (no drive data) whose fresh crew exit order (< GUN_REL_ORDER_S, for this vehicle or any) stands leaves by
# the gunner's own leave path (bf42brain: gunner.drop, 'ctl i 0 0 0', 'use i', gunuse.cool_bot, gun_leaving / vg_leave); the order is taken over (popped from
# crew.exit_req, as crew pops it when the man left) and kept GUN_REL_ORDER_S here so the E is resent until he is out. EXEMPT while the gun has a live target - a
# vehicle / plane target (the gun's target pick already prefers planes for AA and ships / craft for ship guns) or a soldier it SAW within GUN_REL_SEEN_S -
# re-checked every tick, at most GUN_REL_EXEMPT_S per man (the clock restarts after GUN_REL_GAP_S without a fresh order). Land vehicles / craft / planes: as
# before (crew / naval._order_exit / vg_leave_check run them). Counters gun_release_*; GUNRELEASE lines (capped). Switch gunrelease.
GUNREL_ON = _sw_.flag("gunrelease", True)
GUN_REL_ORDER_S, GUN_REL_SEEN_S, GUN_REL_EXEMPT_S, GUN_REL_GAP_S = 12.0, 3.0, 60.0, 45.0   # [D] crew._exit_tick's order life / live sight / exemption cap / clock reset (naval re-asks every 30 s)
# s8t361 GUNSELFBLOCK (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log COAXIMPACT + ROCKETLAUNCH, AA_Allies_GunBarrel at soldiers]: bot56 at
# (898,104,853): launch pitch -0.59 / -0.76 / -0.56 deg -> 'impact 10 m' / '20 m' with the target 336-342 m out (21:40:58, 21:41:15, 21:41:23, 21:41:26,
# 21:41:42, 21:42:03), while +0.04 / +0.61 / +0.64 deg flew 360 m (21:41:02-21:41:13); bot47 / bot61 at (1312,118,1061): -1.75 / -1.68 deg -> impact 10 m
# (21:41:47, 21:43:23), +2.12 deg at 217 m -> impact 10 m (21:43:47, gun slewing); the gun's pitch limit is +2 deg down (B glim -80..2); the impacts come in
# 10 m steps (300 m/s, one physics step). The v59z184 learning (on_impact -> _self_learn) served plane gun seats only. RULE [D] for a fast-shell direct-fire
# gun (projectile >= CANNON_V: MGs, AA; slow cannons fly an arc whose shot elevation is not the line's - unchanged) that is not in a plane or a craft: (a) a
# round of it that stops within GUN_SB_NEAR_M of its launch point while its target is a soldier at least GUN_SB_FAR_K x as far (and >= GUN_SB_FAR_M) marks the
# round's world bearing +-GUN_SB_BAND_DEG and elevations up to its own + GUN_SB_PITCH_PAD as blocked for soldier targets for GUN_SB_HOLD_S (per gun; void when
# the gun moved GUN_SB_MOVE_M - a vehicle that drove on); (b) while such a band is active for the gun at its position (review: never on a gun that has not
# hit its own cover - 21:41:34 bot47 -1.51 deg flew 310.7 m), a soldier needing a pitch within GUN_SB_LOW_DEG of the gun's lowest elevation is no target
# (the shot grazes the cover at the limit). Planes / vehicles are not affected. Counters gun_sb_*; GUNSBLOCK lines (capped). Switch gunselfblock.
GUNSB_ON = _sw_.flag("gunselfblock", True)
GUN_SB_NEAR_M, GUN_SB_FAR_K, GUN_SB_FAR_M = 25.0, 4.0, 50.0                                       # [D from V: impacts 10 / 20 m vs targets 217-342 m]
GUN_SB_BAND_DEG, GUN_SB_PITCH_PAD, GUN_SB_HOLD_S, GUN_SB_MOVE_M, GUN_SB_MAX = 10.0, 0.5, 60.0, 5.0, 12   # [D] (pad 0.5: bot56 blocked at -0.56 / -0.59, clear at +0.04)
GUN_SB_LOW_DEG = 1.0                                                                              # [D] the finding's 'minimum + 1 deg'
# s8t361 CRAFTMG (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log GUNNER target lines, DaihatsuGunnerPCO (SEATMATCH bot35 / bot42 / bot19):
# MG42 1000 m/s]: the landing-craft bow MG42 took enemy planes first, many 500+ m out (SBD / Corsair), ~half its fire; it is a craft gun (naval craft_gun ->
# gunner.step, s['craft']), neither 'lmg' (land_mg skips craft) nor 'nest_', so it fell to the AA rule (_plane_target first, no range cap). RULE [D]: a gun
# seat on a landing craft / boat (vehicle type CRAFTMG_VTS) firing a fast non-flak round (>= CANNON_V, no AA_SPLASH_R splash) takes the land-vehicle MG rule
# (v59z48 'lmg': a SEEN soldier first, planes only within TANKMG_AA_M and TANKMG_AA_UP_M above it) and holds fire while its mount heading (the gun's world
# heading minus its yaw bundle angle, read every tick) turns faster than CRAFTMG_YAW_DPS. [V 21:41:52-58: bot19's gun yaw drifted -35 -> -19 deg, ~3 deg/s,
# with target 22 steady - the 145 m misses of 21:41:56 / 21:41:59 are not explained by a fast turn (their 'flight ~0.09 s' for 745 m suggests a mismatched
# projectile record); the yaw-rate hold is a guard [D].] Counters gun_craftmg_*. Switch craftmg.
CRAFTMG_ON = _sw_.flag("craftmg", True)
# s8t443 BIGLOFF (USER Hastings 2026-12-14 test, found in the log sweep). FACTS [V bf42brain.log 18:53-19:09]: 'GUNLOFF gun EoD_ZPU2_AAGun @800,930: this gun's
# rounds leave +34.20 deg vs the gun (median of 15; weapon median +34.20)' - 125 of 125 ZPU2 rounds left 30.3-42.1 deg (launch) against a planned -4.0..+7.9
# (raw reading + 34.2 every time, at ground targets 10-313 m and aircraft alike); launch_pitch drops any median over GUN_LOFF_MAX_DEG 3 as no offset, so the
# gun fired into the sky all round - FAILAUDIT 'silent gunner' 4 of 6 on ZPU2 guns ('61 s seated, an enemy known within 150 m, no round fired' = no hit).
# RULE [D] (switch gunloffbig): a larger median up to GUN_LOFF_BIG_MAX_DEG counts when GUN_LOFF_MIN_N+ samples agree within GUN_LOFF_TIGHT_DEG (middle half)
try: BIGLOFF_ON = _sw_.flag("gunloffbig", True)
except Exception: BIGLOFF_ON = True
GUN_LOFF_TIGHT_DEG, GUN_LOFF_BIG_MAX_DEG = 1.0, 60.0
# s8t468 GUNMOUNT (rules at tools/vehcrew.fire_mount; USER FH Crete 2026-12-19 'jeep MG gunners ... point their guns straight in the air'): the seat
# data's barrel turn on its pitch bundle ('mount', modgen GEN 14) is added to the mount reading and the pitch limits (gunner.step); [V bf42brain.log]
# the WillyMG rounds left +66..+76 deg over the reading and BIGLOFF dropped them (cap 60) - a gun without the data value learns up to
# GUN_LOFF_MOUNT_MAX_DEG from its own rounds. Switch gunmount (0 = s8t467: no mount term, cap 60).
try: GUNMOUNT_ON = _sw_.flag("gunmount", True)
except Exception: GUNMOUNT_ON = True
GUN_LOFF_MOUNT_MAX_DEG, GUNMOUNT_V_MIN = 95.0, 250.0   # direct-fire guns only (rounds of 250 m/s or more): bf1918 Stokes / Werfer (-90 / -37) are mortars by the s8t340 tilt rule
if GUNMOUNT_ON: GUN_LOFF_BIG_MAX_DEG = GUN_LOFF_MOUNT_MAX_DEG
# s8t447 LOFFKEEP + GUNWG (USER 2026-12-15 Broken Arrow: "The Mortars seemed to miss their shots"). FACTS [V bf42brain 02:08 round + replay
# 20261215-020819, t447 mortar2.py]: EoD USMortar / VCMortar (65 m/s, barrel -20..+25, rounds leave +30.8 deg over the barrel - GUNLOFF "aimed
# out") - 21 of 23 ROCKETLAUNCH shells left within 0.4 deg of the plan, 2 left at +47.2 / +45.2 deg with "raw = planned": the median's middle half
# had spread past GUN_LOFF_TIGHT_DEG 1.0 and launch_pitch fell back to 0 (shells to ~430 m at targets 158-174 m; p90 range error +174 m over 130
# shots); the aim solved with the world g (rocket_g ~12-14) - the gun seat path never used the weapon's own measured drop (vehicles.weapon_g, used
# by tank guns and planes), and none was learned for a mortar. RULES [D]: (keep, switch loffkeep) a large offset once agreed is used while the
# median stays within GUN_LOFF_KEEP_DEG of it; (g, switch gunwg) gun seats solve with weapon_g of their weapon (rounds.py measures it)
LOFFKEEP_ON = _sw_.flag("loffkeep", True)
GUNWG_ON = _sw_.flag("gunwg", True)
GUN_LOFF_KEEP_DEG = 3.0
# s8t449 GUNARC + MORTKNOWN (USER 2026-12-15 Broken Arrow test: "verify that the mortar ... fixes worked"). FACTS [V bf42brain 22:51-22:59 +
# replay 20261215-225122, t448v verify.py]: the s8t447 fix held - the +30.9 deg launch offset was kept (gun_loff_kept 38114), every ROCKETLAUNCH
# left within 1 deg of the plan (before: 2 of 23 at +47 deg), clean impacts 1-6 m beyond the target (before: median +21 m) - but (a) 6 of 25
# shells stopped 37-58 m out (targets 93-133 m): the flat arc (+5..+11 deg; the high arc needs 80 deg, the barrel gives 51) met the ground /
# a pit wall / a trunk - foliage crowns on the arc did not decide it (shells through 10-14 m of crown landed on target, two stopped with none);
# (b) FAILAUDIT "silent gunner" for 3 of 4 US mortars (61-65 s seated, an enemy known within 150 m, no round): a direct gun fires only at
# what its gunner SEES (gun_nofire_mg_unseen 61110), and in the jungle he rarely sees (s8t447 VEGSIGHT); IND_MIN_EL 25 keeps this barrel
# (-25..+20, rounds +30.9 over it) out of the indirect mode. RULES [D]: (gunarc) a gun whose shells fly slower than GUNARC_V casts game rays
# along the planned arc (GUNARC_SEG chords, as GUNWALL does along the line) and holds fire at a target whose arc is hit more than
# GUNARC_TGT_M short of it (that target is skipped GUNWALL_SKIP_S); (mortknown) a slow splash gun (radius >= MK_R_MIN) may fire at an enemy
# the TEAM reported within MK_FRESH_S - aimed at the reported point, MK_MIN_M / 2.5 x radius .. MK_MAX_M away, no own man or the player
# within max(MK_FRIEND_M, 1.5 x radius) of it
GUNARC_ON = _sw_.flag("gunarc", True)
# s8t500 GUNREACH. FACT [V ROCKETLAUNCH lines of 26 rounds]: 109 of 133 shells of BF1918's Werfer16 (40 m/s) were fired at targets 105-231 m away, twice as far as they fly:
# ballistic_el answers 45 deg for a target out of reach, and that barrel can point at 45 deg. RULE [D]: a cannon's crew takes no target its shell cannot reach. Switch gunreach.
GUNREACH_ON = _sw_.flag("gunreach", True)
ARCGUN_X = (0.06, 0.16, 0.32, 0.55, 0.8, 1.0)   # s8t502 HOWITZER: ends of the ray chords along an arc gun's arc (parts of the distance)
# s8t508 ARCLAUNCH. FACTS [V 4 Amiens server rounds v536-v540]: the arc check refused 122-138 arcs a round, 42-88 % of all it looked at, 125 of 160 logged ones at vehicles and guns: 'the arc to the
# Ger77er (328 m, launch +8.0 deg) meets something 314 m out'; the shells fired at the same gun flew on to 340 m. The aim solves with what MORTARFIX measured of the type (the shell leaves 0.4-0.8 deg
# steeper than the barrel is ordered, 1 m higher, 4.8 m on, and flies 0.92 of the vacuum range); the check drew its arc from the ordered angle and the gun's origin: 3 m lower where it comes down,
# into the ground before the target. RULE [D] (switch arclaunch): the check flies the arc the aim was solved with, to the point aimed at. 0 = as before
ARCLAUNCH_ON = _sw_.flag("arclaunch", True)
GUNARC_V, GUNARC_SEG, GUNARC_X0_M, GUNARC_TGT_M, GUNARC_KEEP_S, GUNARC_D_BIN = 150.0, 3, 2.0, 4.0, 2.0, 5.0
MORTKNOWN_ON = _sw_.flag("mortknown", True)
MK_V, MK_R_MIN, MK_FRESH_S, MK_MIN_M, MK_MAX_M, MK_FRIEND_M = 150.0, 4.0, 4.0, 30.0, 250.0, 10.0
VEGFIRE_G = _sw_.flag("vegsight", True) and _sw_.flag("vegfire", True)   # s8t449 VEGFIRE (rules at perception.VEGFIRE_ON)
CRAFTMG_VTS, CRAFTMG_YAW_DPS = ("VTLcvp",), 9.0   # [D] naval.CRAFT_VT 'lcvp' (every stock / FH / BF1918 small boat and landing craft) / hull turn rate that holds fire
# s8t361 GUNROF (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 'mounted gun' lines: 'rof None' for every vehicle gun; guns_bf1942.json
# holds 3 templates (Stationary_Browning, Stationary_mg42, Pak40); vehicles_bf1942.json seat weapons: DefgunGunBarrel rof 0.2, HatsuzukiGun 0.2, AA_Allies /
# Carrier_AA 3.0, MG42 / MG42_unlimited 15, Browning 10]: weapon_of reads only the gun templates, so a vehicle gun's rof fell back to 10 /s (the modelled
# rounds, GUNACC 'rounds' = rof x fire time: Defgun x50, AA_Allies x3.3) and the 'weapon' / GUNACC name was 'seat None' / '?' when the vehicle list had not
# caught up with the seat at the mount. RULE [D]: no template value -> the seat's Fire weapon (fire_slot 8, else the first with a speed) from vehicles_<mod>.json
# for the rate of fire (rounds, heat, spread, one AT shell per reload) and the projectile speed (lead / arc); the seat weapon names are read again every tick
# until known (GUNACC / launch-offset names), and the 'mounted gun' line waits for them up to GUN_MLOG_WAIT_S ('weapon seat <names>' as before, 'rof <x>
# (seat data)'). Counters gun_rof_*. Switch gunrof.
GUNROF_ON = _sw_.flag("gunrof", True)
# s8t423 MGLIGHT (USER 2026-12-11: 'Emplacement MG's should target lightly armored vehicles as they can kill them'. FACT [V bf42brain.log]: MG nests
# (_target: soldiers, then planes) and vehicle MGs never took a vehicle - jeeps / APCs drove past the Tripod_Browning nests): an MG nest or a vehicle
# MG takes a crewed enemy jeep / APC it SEES within MGLIGHT_M when no seen soldier is nearer (gunner._light_target)
MGLIGHT_ON = _sw_.flag("mglight", True)
MGLIGHT_M = 300.0   # [D]
MGLIGHT_ROLES = ("jeep", "apc")
# s8t424 EMPTYAIR (USER 2026-12-11 18:13 Hastings: 'APC's were targeting this empty enemy helicopter at Con Thien instead of pushing, taking, and
# defending the objective ... The Heli was empty, no need to kill it, plus they struggled to kill it'. FACTS [V code]: _plane_target (the AA / MG-at-
# planes search) had no empty test (the vehicle / cannon searches skip empty vehicles since v59z167) and took 'airborne' as 8 m above the GUN - an
# empty Mi4A set down burning on the Con Thien hill (18:36:49 'lands at (1816,1266), everyone out') stood higher than the APCs in the town, so
# it was a flying plane to their MGs). RULE: an empty plane / helicopter is never an air target; airborne = EMPTYAIR_AGL_M over the ground under
# it or AA_AIR_V fast (the old gun-height rule only where no ground height is known)
EMPTYAIR_ON = _sw_.flag("emptyair", True)
EMPTYAIR_AGL_M, EMPTYAIR_V = 3.0, AA_AIR_V
# s8t424 GUNWALL (USER 2026-12-11 18:13 Hastings: 'APCs were firing into walls around the con thien cap and the AI seems to struggle with the
# buildings'. FACTS [V bf42brain.log COAXIMPACT, 29 sampled rounds]: rounds stopped 21-65 m out with the soldier 109-353 m away (Browning_unlimited 21
# of 177, quad .50 33 of 269 / 90, DShK 33 of 173, ZPU-2 26 of 109 x2, 65 of 135) - the gunner's sight ray (from his eye) cleared the wall the barrel
# line did not; GUNSELFBLOCK learns only rounds that stop within 25 m and only the sampled ones (gun_sb_learn 12 a round). [V core.ray_submit] the DLL's
# game rays are there (crew.arty_mask uses one per bearing). RULE [D]: a fast direct-fire gun (GUNSELFBLOCK's 'sbf': MGs / AA, not in a plane or a
# craft) about to fire at a soldier first casts one game ray from GUNWALL_RAY0_M out along the line to his aim point (kept GUNWALL_KEEP_S per target and
# 2 m gun cell); a hit more than GUNWALL_TGT_M short of him = the line is walled: no fire, that soldier is skipped by this gun for GUNWALL_SKIP_S (the
# next target / a clear one wins). Until the first reply the gun fires as before. Counters gun_wall_*; GUNWALL lines (capped). Switch gunwall.
GUNWALL_ON = _sw_.flag("gunwall", True)
GUNWALL_RAY0_M, GUNWALL_TGT_M, GUNWALL_KEEP_S, GUNWALL_SKIP_S = 2.0, 2.5, 1.5, 3.0
GUN_MLOG_WAIT_S = 1.5   # [D] the vehicle list refreshes every 0.5 s (vehicles.POLL_S)
# s8t361 GUNVEHWAIT (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log 21:39:18 'GUNNER bot17 mounted gun at ? weapon seat None' then
# 'SEATMATCH bot17 Sherman ... -> shermanBrowning_PCO1' in the same second; 21:40:04 'GUNNER bot17 target ('v', '0x1BFD8C20') SEEN 499 m' - a Sherman roof MG
# on a plane beyond TANKMG_AA_M 250 m]: on the first tick of a mount the bot is not yet in the vehicle list's crew (0.5 s poll), seat_of finds no vehicle,
# and gun_kind / land_mg / indirect / disp kept that 'nothing' answer for the whole mount (the roof MG ran the AA rule). RULE [D]: while the gun seat's
# vehicle is not known, those answers are not kept - the next tick asks again (map guns with no vehicle row stay as before). Switch gunvehwait.
GUNVW_ON = _sw_.flag("gunvehwait", True)
# s8t369 KITSEAT (USER 2026-12-08 Wake test 13:34). FACTS [V bf42brain.log]: GUNACC '?' = 800 modelled rounds, 0 hits in 18 lines (bots 59 / 25 / 50 from
# 13:45); each of them sat in a Ho-Ha seat the game gave instead of a passenger seat ('BOARDSEAT bot59 SEATED Ho-Ha: wanted passenger, game gave gunner',
# 'mounted gun at ? weapon seat None limits (-90.0, 90.0, -20.0, 10.0)', ammo None) - a seat with gun fields and NO weapon in vehicles_bf1942.json (Ho-Ha
# seats 1 / 2 = MG42 -90..75 / -75..90, 3-5 passengers), so the man fires his own kit weapon; crew.pax_gunseat calls it a gunner (pitch span 30 <
# PAX_PITCH_SPAN 120); no ROCKETLAUNCH / COAXIMPACT line for them; median target 336 m. The real vehicle MGs hit (MG42 64 / 753, Browning 106 / 979;
# M3A1 Browning bot42 24 hits at 56-72 m), their pose is read (gun world direction B 30-32 every tick, h0 = world heading - yaw bundle). RULE [D]
# (switch kitseat): a gun-field seat of a known vehicle that matches no weapon seat of its data (seat_of -> no seat) is a kit seat - the GUNACC / launch
# names say 'kit', it fires at soldiers only within KIT_MAX_M and only while its mount heading turns slower than CRAFTMG_YAW_DPS (settled). 0 = as before.
KITSEAT_ON = _sw_.flag("kitseat", True)
KIT_MAX_M = 150.0   # [D] a rifle / SMG from a riding seat
# s8t369 review KITFIX (USER 2026-12-08 Wake test 13:34). FACTS [V code seat_of / kit_seat]: seat_of gives no seat when the DLL limits miss the data by
# >= 1 deg or glim is None, and the 'kit' answer was kept in s['kit'] for the whole stay - a real MG / AA seat could be capped to KIT_MAX_M. RULE [D]
# (switch kitfix): no answer is kept while glim is None (counter gun_kit_nolim), and a no-match seat is a kit seat only when the vehicle has a driven
# hull (data 'drive') and seats without weapons, or its limits miss every weapon seat of the data by more than KIT_ERR_DEG (else gun_kit_near). 0 = as before.
KITFIX_ON = _sw_.flag("kitfix", True)
KIT_ERR_DEG = 10.0
# s8t369 VMGCAP (same test). FACTS [V log]: the land-vehicle MG targets of the 0-hit mounts were 103-402 m away (bot50 Chi-ha MG42 13:39:27-51, bot59
# 13:41:38-53, median 336 m); the hits came at close range (bot42 M3A1 Browning 56-72 m); a turret-top MG turns with the turret the driver slews. RULE [D]
# (switch vmgcap): a land-vehicle MG (land_mg, not a craft MG) fires at a soldier only within VMG_MAX_M (it still tracks a farther one) and only while
# its mount heading (world heading - yaw bundle) turns slower than CRAFTMG_YAW_DPS. 0 = as before.
VMGCAP_ON = _sw_.flag("vmgcap", True)
VMG_MAX_M = 200.0   # [D] brief s8t369 V4

class Gunner:
    def __init__(self, ctx, perc, hits, here, level):
        self.ctx, self.perc, self.hits = ctx, perc, hits; self.st = {}
        self.tpl, self.map = {}, []
        try:
            from .level import data_path as _dp; _gp = _dp(here, "guns")   # v56: the running mod's file or the base game's
        except Exception: _gp = os.path.join(here, "guns_bf1942.json")
        try: self.tpl = json.load(open(_gp))
        except (OSError, ValueError): ctx.log("GUNNER no guns_bf1942.json")
        try: self.map = json.load(open(os.path.join(here, "Maps", level, "guns.json")))["guns"]
        except (OSError, ValueError, KeyError): ctx.log(f"GUNNER no Maps/{level}/guns.json")
        self.map_file = self.map   # s8t347: every mode's gun spawners as built (brainlib/modecheck.py)
        try:   # s8t347 (rule MODE DATA at brainlib/level.py): only the gun spawners the running mode places
            from .level import in_mode as _im47
            _gm47 = [g for g in self.map if _im47(g)]
            if len(_gm47) != len(self.map): ctx.log(f"GUNNER {len(self.map) - len(_gm47)} of {len(self.map)} map gun spawners belong to other game modes - left out")
            self.map = _gm47
        except Exception as e_: ctx.log(f"CPMODE gun filter failed {e_!r}")
        self.af = {}   # v59z167: airframes_<mod>.json (tools/airframe.py) - own collision triangles + gun seat mounts per plane template
        try:
            from .level import data_path as _dp2; _ap = _dp2(here, "airframes")
            if os.path.exists(_ap):
                self.af = {k: dict(tris=[tuple(t_) for t_ in v.get("tris") or []], guns=v.get("guns") or {}) for k, v in (json.load(open(_ap)).get("planes") or {}).items()}
            ctx.log(f"GUNNER airframes: {len(self.af)} planes, {sum(len(v['guns']) for v in self.af.values())} gun seats ({os.path.basename(_ap)})")
        except (OSError, ValueError, ImportError) as e_: ctx.log(f"GUNNER airframes unreadable: {e_!r}")
    def spawner_at(self, x, z, r=3.0):
        best = None
        for g in self.map:
            d = math.hypot(g["pos"][0] - x, g["pos"][2] - z)
            if d <= r and (best is None or d < best[0]): best = (d, g)
        return best[1] if best else None
    def weapon_of(self, i, b):
        """the gun template's FireArms data by the spawner at the seat and the bot's team (the spawner's template for that team) [D: team match]"""
        try: x, y, z = (float(v) for v in b["bpos"])
        except (TypeError, ValueError): return None, None
        sp = self.spawner_at(x, z)
        tm = str(self.hits.team.get(i)) if self.hits.team.get(i) is not None else None
        if not sp: return None, None
        by = sp.get("byTeam", {}); pco = (by.get(tm) or next(iter(by.values()), {})).get("pco")
        return sp, self.tpl.get(pco)
    def mount(self, i, b, now):
        sp, w = self.weapon_of(i, b)
        self.st[i] = dict(t0=now, rx=RX0, ry=RY0, heat=0.0, over=0.0, burst=False, active=now, prev=None, tgt=None, sp=sp, w=w or {}, shots=0.0, tl=0.0, acc_h=self.hits.by_bot.get(i, 0),
                          at=(w or {}).get("kind") == "at", last_fire=-1e9)
        self.ctx.inc("gun_mount")
        # v59z132: this gun's own launch-offset key (launch_pitch) - the map gun's spawner position, else the vehicle the seat belongs to
        self.st[i]["gkey"] = (f"{sp['pos'][0]:.0f},{sp['pos'][2]:.0f}" if sp and sp.get("pos") else f"veh {b.get('veh')}")
        if not w or not w.get("weapon"):   # v59z123: a vehicle seat has no map-gun template - name its weapons from the seat data (logs only). s8t340 (FACT [V Broodseinde
            # log]: 'weapon None' on every BF1918 map gun - their gun templates carry no weapon / heat keys): the seat's weapons too when the template names none
            try: _w, st_ = self.seat_of(i); self.st[i]["wname"] = "+".join(x.get("name") or "?" for x in (st_ or {}).get("weapons") or []) or None
            except Exception: pass
            # review s8t340: such a map gun learned its launch offsets as 'gun ? @<gkey>' before - read there until its new key has its own samples
            if w and self.st[i].get("wname") and self.st[i].get("gkey"): self.st[i]["okey"] = "gun ? @" + self.st[i]["gkey"]
        if GUNROF_ON:   # s8t361 GUNROF (rules at GUNROF_ON): the line waits (up to GUN_MLOG_WAIT_S) for the seat weapon names when the vehicle is not known yet
            self.st[i]["glim0"] = b.get("glim")
            if not (w and w.get("weapon")) and not self.st[i].get("wname"): self.st[i]["mlog"] = True; self.ctx.inc("gun_rof_mlog_wait"); return
            self._mount_log(i); return
        self.ctx.log(f"GUNNER bot{i} mounted gun at {sp['pos'] if sp else '?'} weapon {w.get('weapon') if (w and w.get('weapon')) else ('seat ' + str(self.st[i].get('wname')))} limits {b.get('glim')} heat +{(w or {}).get('heatAddWhenFire')}/shot cool {(w or {}).get('coolDownPerSec')}/s rof {(w or {}).get('roundOfFire')}")
    def _mount_log(self, i):
        """s8t361 GUNROF: the 'mounted gun' line (same words as before; 'rof <x> (seat data)' from the seat's Fire weapon when the template has none)"""
        s = self.st.get(i)
        if s is None: return
        s.pop("mlog", None); w = s.get("w") or {}; sp = s.get("sp"); sw_ = self.seat_weapon(i, s) if not w.get("roundOfFire") else None
        rof_ = w.get("roundOfFire") if w.get("roundOfFire") else ((f"{sw_['rof']} (seat data)") if (sw_ and sw_.get("rof")) else None)
        self.ctx.log(f"GUNNER bot{i} mounted gun at {sp['pos'] if sp else '?'} weapon {w.get('weapon') if w.get('weapon') else ('seat ' + str(s.get('wname')))} limits {s.get('glim0')} heat +{w.get('heatAddWhenFire')}/shot cool {w.get('coolDownPerSec')}/s rof {rof_}")
    def seat_weapon(self, i, s):
        """s8t361 GUNROF (rules at GUNROF_ON): the seat's Fire weapon dict (fire_slot 8, else the first with a speed, else the first) from vehicles_<mod>.json,
        or None; kept in s['sw'] once the seat's vehicle is known (asked again every tick before that). Fills s['wname'] (all the seat's weapon names) when empty."""
        if "sw" in s: return s["sw"]
        try: W, st_ = self.seat_of(i)
        except Exception: return None
        if W is None: return None
        ws_ = [q for q in ((st_ or {}).get("weapons") or []) if isinstance(q, dict)]
        w_ = next((q for q in ws_ if q.get("fire_slot") == 8), None) or next((q for q in ws_ if q.get("velocity")), None) or (ws_[0] if ws_ else None)
        s["sw"] = w_
        if ws_ and not s.get("wname") and not (s.get("w") or {}).get("weapon"): s["wname"] = "+".join(str(q.get("name") or "?") for q in ws_); self.ctx.inc("gun_rof_wname_late")
        self.ctx.inc("gun_rof_seat" if w_ else "gun_rof_noseat")
        return w_
    def _rof(self, i, s, dflt):
        """s8t361 GUNROF: rounds per second - the gun template's roundOfFire, else (switch gunrof) the seat's Fire weapon's rof, else dflt (the old fallback)"""
        r_ = (s.get("w") or {}).get("roundOfFire")
        if r_: return r_
        if GUNROF_ON:
            w_ = self.seat_weapon(i, s)
            try:
                if w_ and float(w_.get("rof") or 0.0) > 0.0: return float(w_["rof"])
            except (TypeError, ValueError): pass
        return dflt
    def _gun_vel(self, i):
        """s8t361 GUNROF: projectile speed - the template's velocity, else (switch gunrof) the seat's Fire weapon's, else aa_vel (the old order without the switch)"""
        s = self.st.get(i) or {}; v_ = (s.get("w") or {}).get("velocity")
        if v_: return v_
        if GUNROF_ON and s:
            w_ = self.seat_weapon(i, s)
            try:
                if w_ and float(w_.get("velocity") or 0.0) > 0.0: return float(w_["velocity"])
            except (TypeError, ValueError): pass
        return self.aa_vel(i)
    def craft_frame(self, i, now):
        """s8t55 (offline sim /tmp/claude-0/offt/sim_aim.py): for a craft gunner -> (mount up vector or None, shooter velocity). FACT [V static
        BF1942.exe]: FireArms 'addRootSpeed' (template byte +0x3FC, setter 0x4D5CA6) defaults to 1 (ctor 0x53C589); the launch code at 0x53D52A
        adds the ROOT object's velocity to the projectile when it is 1; only hand weapons set it 0 (Objects.rfa, 16 files) -> plane / boat guns
        fire with the craft's velocity added: lead by (target - own) velocity. Up vector of a plane from its pilot's flyrep (hd / pitch / bank,
        bank + = right wing down as the DLL defines it); a boat's mount is taken as level [D]."""
        s = self.st.get(i) or {}
        if not s.get("craft"): return None, (0.0, 0.0, 0.0)
        c = getattr(self, "crew", None); W = c.vehicle_of_bot(i) if c is not None else None
        if W is None: return None, (0.0, 0.0, 0.0)
        ax_ = self.plane_axes(W, now)
        if ax_ is not None: return ax_[1], ax_[3]
        return None, (W.get("vx", 0.0) or 0.0, 0.0, W.get("vz", 0.0) or 0.0)
    def plane_axes(self, W, now):
        """v59z165 (split out of craft_frame, same rule): a plane's body axes from its pilot's FLY report (fresh, < 1 s) -> (F forward, U up,
        R right wing = U x F, velocity) in world terms, or None. hd / pitch / bank as the DLL reports them, bank + = right wing down [D]"""
        c = getattr(self, "crew", None)
        nv = getattr(self.ctx, "naval", None); air = getattr(nv, "air", None) if nv is not None else None
        drv = c.driver_of(W) if (air is not None and c is not None) else None; r = air.rep.get(drv) if (air is not None and drv is not None) else None
        if not r or r.get("off") or now - r.get("t", 0.0) >= 1.0: return None
        hd, p_, bk = math.radians(r["hd"]), math.radians(r["pitch"]), math.radians(r["bank"])
        bk = math.atan2(math.sin(bk) * math.cos(p_), math.cos(bk))   # the DLL's bank = atan2(U.hr, U.y) (bf42ai.c flyTick); U = cos b' U0 + sin b' hr gives tan(bank) = tan(b') / cos(pitch)
        F = (math.sin(hd) * math.cos(p_), math.sin(p_), math.cos(hd) * math.cos(p_)); hr = (math.cos(hd), 0.0, -math.sin(hd))
        U0 = (-math.sin(p_) * math.sin(hd), math.cos(p_), -math.sin(p_) * math.cos(hd))
        U = tuple(U0[k] * math.cos(bk) + hr[k] * math.sin(bk) for k in range(3))
        R = (U[1] * F[2] - U[2] * F[1], U[2] * F[0] - U[0] * F[2], U[0] * F[1] - U[1] * F[0])
        return F, U, R, (r["vx"], r["vy"], r["vz"]), ((r.get("x"), r.get("y"), r.get("z")) if r.get("x") is not None else None)   # v59z167: + the plane's position from the same report (fresh; V rows lag up to POLL_S 0.5 s)
    @staticmethod
    def _tri_first(tris, o, d, t0, t1):
        """v59z167: nearest t in [t0, t1) where the ray o + t d meets one of tris (9-tuples, Moller-Trumbore, both faces) - None when clear"""
        best = None
        for T in tris:
            e1 = (T[3] - T[0], T[4] - T[1], T[5] - T[2]); e2 = (T[6] - T[0], T[7] - T[1], T[8] - T[2])
            h = (d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0])
            a = e1[0] * h[0] + e1[1] * h[1] + e1[2] * h[2]
            if -1e-9 < a < 1e-9: continue
            f = 1.0 / a; s = (o[0] - T[0], o[1] - T[1], o[2] - T[2])
            u = f * (s[0] * h[0] + s[1] * h[1] + s[2] * h[2])
            if u < 0.0 or u > 1.0: continue
            q = (s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2], s[0] * e1[1] - s[1] * e1[0])
            v = f * (d[0] * q[0] + d[1] * q[1] + d[2] * q[2])
            if v < 0.0 or u + v > 1.0: continue
            t = f * (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2])
            if t0 <= t < t1 and (best is None or t < best): best = t
        return best
    def own_airframe(self, i, W, now, L, ox, oy, oz, ux, uy, uz):
        """v59z167 OWN AIRFRAME IN THE LINE OF FIRE (USER 2026-11-22 after the 17:00 test: the C47 gunner still shot his own plane - 'Yes I did [see
        self-hits]'). FACTS: (1) [V brainlib/vehicles.py POLL_S 0.5] the V row the v59z164 / v59z165 test took the plane's position from is up to
        0.5 s old - 25 m at 50 m/s: the 17:00 GUNFF holds put the gun at local z +2.5..+4.9 while [V XPack2 c47/objects.con] C47Browning_PCO1 sits
        at (0.2,0,-6) yaw 90 + C47BrowningPoint (0.4,0.31,-0.3) = pivot (-0.1,0.31,-6.4) inside the cabin, behind the wing. (2) [V 17:00 round,
        99 sampled trigger-down intervals of 7 C47 gunners] the barrel line from that mount (heading on the plane = yaw0 90 + gun yaw, muzzle 0.4 m)
        meets the plane's own first collision mesh (airframes_XPack2.json, tools/airframe.py) beyond 2.5 m in 17 of the 23 intervals in which the
        C47 lost health and in 1 of the 76 without a loss (the other 6 losses: flak - 726 hp were lost with the trigger up); 9 % of all aim
        directions meet it (fore / aft along the fuselage, the tail, the wing roots). NOW: with airframe data for the plane and the gun seat ->
        that trace (heading from the mount's yaw bundle = exact; elevation from the barrel's world direction on the plane's up axis, the pilot's
        FLY report, else the world up) from FF_SELF_SKIP_M (the cabin wall round the gun, passed in the game) to FF_SELF_MESH_M; without data ->
        the v59z165 hull boxes, from the gun's position relative to the plane's FRESH position (FLY report; none -> no test, gun_ff_self_nodata) [D]"""
        name = W.get("name") or "plane"
        ax_ = self.plane_axes(W, now) if now is not None else None
        af_ = (self.af or {}).get(name.lower())
        st_ = self.seat_of(i)[1] if af_ else None
        gun_ = (af_.get("guns") or {}).get(str((st_ or {}).get("pco") or "").lower()) if af_ else None
        g_, gy_ = ((self.st.get(i) or {}).get("_ggp") or (None, 0.0, 0.0))[:2]
        if gun_ is not None and g_ is not None:
            gn_ = math.sqrt(sum(q * q for q in g_)) or 1.0
            hd = math.radians(float(gun_.get("yaw0") or 0.0) + gy_)
            pv = gun_.get("pivot") or (0.0, 0.0, 0.0); mz = float(gun_.get("muzzle") or 0.0)
            if ax_ is not None: ups_ = [(ax_[1], math.degrees(math.atan2(-ax_[2][1], ax_[1][1])))]
            else:
                # v59z170 NO FLY REPORT = the player flies (USER 2026-11-22 19:40 notes: 'The C47 MG's still fire into their own plane'. FACTS [V log]:
                # the self-hit candidate 19:45:23 bot16 'yaw +78 pitch +3', C47 -12 hp with the trigger down, came while the player flew that C47 -
                # no FLY report -> the v59z167 test took the world up, i.e. a level plane; the first C47 (bot pilot, FLY report) was shot down 19:41:28-31
                # by an enemy fighter 520-600 m out while its gunner HELD ('GUNFF ... own C47 airframe 2.8 m out', fire 0 in 6 samples, -45 % in 3 s)):
                # the plane's up axis is unknown -> the forward row of the V row (pitch) with banks -60..+60; any bank that puts the airframe in the
                # line holds the gun [D]
                fy_ = W.get("fy") or 0.0; n_ = math.sqrt((W.get("fx") or 0.0) ** 2 + fy_ ** 2 + (W.get("fz") or 1.0) ** 2) or 1.0
                F_ = ((W.get("fx") or 0.0) / n_, fy_ / n_, (W.get("fz") or 1.0) / n_); h_ = math.hypot(F_[0], F_[2]) or 1e-6
                U0_ = (-F_[1] * F_[0] / h_, h_, -F_[1] * F_[2] / h_); R0_ = (U0_[1] * F_[2] - U0_[2] * F_[1], U0_[2] * F_[0] - U0_[0] * F_[2], U0_[0] * F_[1] - U0_[1] * F_[0])
                ups_ = [(tuple(U0_[k] * math.cos(math.radians(b_)) - R0_[k] * math.sin(math.radians(b_)) for k in range(3)), b_) for b_ in (0.0, -30.0, 30.0, -60.0, 60.0)]
            self.ctx.inc("gun_ff_self_mesh" + ("" if ax_ is not None else "_bankscan"))
            for Up, bk_ in ups_:
                el = math.asin(max(-1.0, min(1.0, sum(g_[k] * Up[k] for k in range(3)) / gn_)))
                d = (math.sin(hd) * math.cos(el), math.sin(el), math.cos(hd) * math.cos(el))
                o = (pv[0] + mz * d[0], pv[1] + mz * d[1], pv[2] + mz * d[2])
                t = self._tri_first(af_["tris"], o, d, FF_SELF_SKIP_M, FF_SELF_MESH_M)
                if t is not None:
                    return f"own {name} airframe {t:.1f} m out (mesh: gun yaw {gy_:+.0f}, elevation {math.degrees(el):+.0f}, bank {bk_:+.0f}" + (")" if ax_ is not None else " - no FLY report, banks -60..+60 tested)")
            return None
        if ax_ is None or ax_[4] is None or None in ax_[4]: self.ctx.inc("gun_ff_self_nodata"); return None
        F_, U_, R_ = ax_[0], ax_[1], ax_[2]; self.ctx.inc("gun_ff_self_boxes")
        from . import hullwalk as _hw
        bs_ = _hw.boxes(self.crew.data(W) or {}, W.get("vtype"))
        vx0, vy0, vz0 = ax_[4]
        g_ = g_ if g_ is not None else (ux, uy, uz)
        gn_ = math.sqrt(sum(q * q for q in g_)) or 1.0; gx_, gy2_, gz_ = g_[0] / gn_, g_[1] / gn_, g_[2] / gn_
        k_ = FF_SELF_START_M
        while k_ <= min(L, FF_SELF_M):
            dx_, dy_, dz_ = ox + gx_ * k_ - vx0, oy + gy2_ * k_ - vy0, oz + gz_ * k_ - vz0
            if abs(dx_ * U_[0] + dy_ * U_[1] + dz_ * U_[2]) <= FF_SELF_H:
                lx_ = dx_ * R_[0] + dy_ * R_[1] + dz_ * R_[2]; lz_ = dx_ * F_[0] + dy_ * F_[1] + dz_ * F_[2]
                if any(b0 <= lx_ <= b1 and b2 <= lz_ <= b3 for b0, b1, b2, b3 in bs_):
                    return f"own {name} airframe {k_:.0f} m out (boxes, bank {math.degrees(math.atan2(-R_[1], U_[1])):+.0f}, local x {lx_:.1f} z {lz_:.1f})"
            k_ += 0.5
        return None
    def on_impact(self, r, pos):
        """v59z184 SELF-HITS FROM THE GAME'S OWN IMPACT RECORDS (USER 2026-11-24 12:55 test: 'this Bot MG damaged nearly the entirety of our C47.
        They still shoot their own C47's'). FACTS [V 12 brain logs 2026-11-22..24, COAXIMPACT 'gun Browning' of C47 gunners]: 8 of 25 sampled rounds
        hit something within the first 33.3 m physics step ('impact 34 m'; HANDOFF s8t60: proj +0xA4 = the step end) with the C47 55+ m above the
        ground and no other plane near; the C47 lost health within 2 s after all 8 (-2.5 .. -31 %); the v59z167 mesh gate had let them fire (the
        12:56:23 shot: heading 40 deg, the round down 6 deg in a 40-50 deg bank). Called by rounds._impacts for every matched round: a plane
        gunner's round that stopped within GUN_SELF_STEP_M of its launch point -> s['selfhit'] (step -> _self_learn) [D]"""
        i = r.get("bot"); s = self.st.get(i) if i is not None else None
        if not s or pos is None or r.get("pos") is None: return
        if math.dist(pos, r["pos"]) > GUN_SELF_STEP_M: return
        W = self._plane_of(i)
        if W is None:
            if GUNSB_ON and math.dist(pos, r["pos"]) <= GUN_SB_NEAR_M: self._sb_learn(i, s, r, math.dist(pos, r["pos"]))   # s8t361 GUNSELFBLOCK (rules at GUNSB_ON)
            return
        s["selfhit"] = math.dist(pos, r["pos"]); self.ctx.inc("gun_self_impact")
    def _sb_learn(self, i, s, r, d_):
        """s8t361 GUNSELFBLOCK (rules at GUNSB_ON): a fast direct-fire gun's round stopped d_ m from its launch point while it aimed at a far soldier ->
        that bearing band / elevation is blocked for soldier targets of this gun for GUN_SB_HOLD_S"""
        try:
            tg_, td_ = s.get("tgt"), s.get("tgt_d"); now = self.__dict__.get("_now")
            if not s.get("sbf") or now is None: return
            if tg_ is None or isinstance(tg_, tuple) or td_ is None or td_ < max(GUN_SB_FAR_M, GUN_SB_FAR_K * d_): self.ctx.inc("gun_sb_near_target"); return
            v_ = r.get("vel") or (0.0, 0.0, 0.0); vh_ = math.hypot(v_[0], v_[2])
            if vh_ < 1.0: return
            yw_, el_ = math.degrees(math.atan2(v_[0], v_[2])), math.degrees(math.atan2(v_[1], vh_)); gp_ = s.get("gpos") or (r["pos"][0], r["pos"][2])
            L_ = self.__dict__.setdefault("sblock", {}).setdefault(s.get("gkey") or ("bot", i), [])
            L_[:] = [q for q in L_ if q[2] > now and math.hypot(q[3] - gp_[0], q[4] - gp_[1]) <= GUN_SB_MOVE_M]
            q_ = next((k_ for k_, q in enumerate(L_) if abs(wrap(q[0] - yw_)) <= 2.0), None)
            if q_ is not None: L_[q_] = (L_[q_][0], max(L_[q_][1], el_), now + GUN_SB_HOLD_S, gp_[0], gp_[1])
            else: L_.append((yw_, el_, now + GUN_SB_HOLD_S, gp_[0], gp_[1])); del L_[:-GUN_SB_MAX]
            self.ctx.inc("gun_sb_learn"); self.ctx.inc("gun_sb_log")
            if self.ctx.rn("gun_sb_log") <= 40:
                self.ctx.log(f"GUNSBLOCK bot{i} {(s.get('w') or {}).get('weapon') or s.get('wname') or 'gun'} round stopped {d_:.0f} m out (soldier target {td_:.0f} m) -> bearing {yw_:+.0f} "
                             f"+-{GUN_SB_BAND_DEG:.0f}, elevation <= {el_ + GUN_SB_PITCH_PAD:+.1f} deg blocked for soldier targets {GUN_SB_HOLD_S:.0f} s ({len(L_)} band(s) for this gun)")
        except Exception as e_:
            self.ctx.inc("gun_sb_exc")
            if self.ctx.rn("gun_sb_exc") <= 3: self.ctx.log(f"GUNSBLOCK exception bot{i} {e_!r}")
    def _sb_ctx(self, i, ox, oz, now, U_):
        """s8t361 GUNSELFBLOCK: None when the soldier filter does not apply to this gun now, else (active blocked bands of this gun, low-pitch rule on)"""
        if not GUNSB_ON or U_ is not None: return None
        s = self.st.get(i) or {}
        if not s.get("sbf"): return None
        L_ = (self.__dict__.get("sblock") or {}).get(s.get("gkey") or ("bot", i)) or []
        L_ = [q for q in L_ if q[2] > now and math.hypot(q[3] - ox, q[4] - oz) <= GUN_SB_MOVE_M]
        # review s8t361: the low-pitch rule (b) only while this gun has hit its own cover here (an active band) - FACTS [V bf42brain.log 21:41:34 ROCKET bot47:
        # launch -1.51 deg flew 310.7 m to its 306.8 m target]: the lowest elevation is not always blocked; flak38 (pitch min -70 / max 0) would lose every level soldier
        return L_, bool(L_)
    @staticmethod
    def _sb_hit(L_, bw, el_need):
        """s8t361 GUNSELFBLOCK: the blocked band (bearing, elevation) a soldier at world bearing bw needing elevation el_need falls in, else None"""
        for q in L_:
            if abs(wrap(bw - q[0])) <= GUN_SB_BAND_DEG and el_need <= q[1] + GUN_SB_PITCH_PAD: return q
        return None
    def _plane_of(self, i):
        c = getattr(self, "crew", None); W = c.vehicle_of_bot(i) if (c is not None and hasattr(c, "vehicle_of_bot")) else None
        return W if (W is not None and W.get("vtype") in FF_PLANE_VTS) else None
    def _plane_dir(self, i, W, now):
        """v59z184: the gun's direction on its plane - (bundle yaw, elevation over the plane's wings from the FLY report, else over the horizon)"""
        g_, gy_ = ((self.st.get(i) or {}).get("_ggp") or (None, 0.0, 0.0))[:2]
        if g_ is None: return None
        ax_ = self.plane_axes(W, now) if now is not None else None; U_ = ax_[1] if ax_ is not None else (0.0, 1.0, 0.0)
        n_ = math.sqrt(sum(q * q for q in g_)) or 1.0
        return gy_, math.degrees(math.asin(max(-1.0, min(1.0, sum(g_[k] * U_[k] for k in range(3)) / n_))))
    def _self_key(self, i, W):
        st_ = self.seat_of(i)[1]
        return str(W.get("name") or "plane").lower(), str((st_ or {}).get("pco") or "").lower()
    def _self_learn(self, i, s, now):
        """v59z184: a reported self-hit -> hold GUN_SELF_HOLD_S; the gun's direction on the plane is banned for this gun seat of this plane type
        (the brain's run) unless the target was within GUN_SELF_NEAR_M (the short impact may be the target) or the plane flew below
        GUN_SELF_LOW_M (may be the ground) [D]"""
        d_ = s.pop("selfhit"); W = self._plane_of(i)
        if W is None: return
        s["over"] = max(s.get("over", 0.0), now + GUN_SELF_HOLD_S)
        c = getattr(self, "crew", None); nv = getattr(self.ctx, "naval", None); air = getattr(nv, "air", None) if nv is not None else None
        drv = c.driver_of(W) if (air is not None and c is not None) else None; rep_ = air.rep.get(drv) if (air is not None and drv is not None) else None
        h_ = rep_.get("h") if rep_ and now - rep_.get("t", 0.0) < 2.0 else None
        td_ = s.get("tgt_d")
        if (td_ is not None and td_ < GUN_SELF_NEAR_M) or (h_ is not None and h_ < GUN_SELF_LOW_M):
            self.ctx.inc("gun_self_impact_nolearn"); return
        pd_ = self._plane_dir(i, W, now)
        if pd_ is None: return
        L_ = self.__dict__.setdefault("selfban", {}).setdefault(self._self_key(i, W), [])
        L_.append((round(pd_[0], 1), round(pd_[1], 1))); del L_[:-GUN_SELF_MAX]; self.ctx.inc("gun_self_learn")
        self.ctx.log(f"GUNSELF bot{i} round stopped {d_:.0f} m from its {W.get('name')} gun (target {td_ if td_ is None else round(td_)} m, plane h {h_ if h_ is None else round(h_)} m)"
                     f" -> direction banned: gun yaw {pd_[0]:+.0f}, elevation {pd_[1]:+.0f} over the {'wings' if self.plane_axes(W, now) is not None else 'horizon (no FLY report)'} ({len(L_)} for this seat)")
    def _safe_arc(self, i):
        """v59z185: the PLANE_GUN_ARC half-width (deg of gun yaw) of the plane gun seat bot i sits in, else None"""
        W = self._plane_of(i)
        if W is None: return None
        try: return PLANE_GUN_ARC.get(self._self_key(i, W))
        except Exception: return None
    def _arc_out(self, i, W):
        """v59z185: the gun (yaw bundle angle) points outside its PLANE_GUN_ARC -> the reason text, else None"""
        a_ = self._safe_arc(i); gy_ = ((self.st.get(i) or {}).get("_ggp") or (None, None, None))[1]
        if a_ is None or gy_ is None or abs(wrap(gy_)) <= a_: return None
        self.ctx.inc("gun_ff_self_arc")
        return f"own {W.get('name') or 'plane'}: gun yaw {gy_:+.0f} outside the safe arc +-{a_:.0f}"
    def _self_banned(self, i, W, now):
        """v59z184: the gun points within GUN_SELF_CONE_DEG of a learned self-hit direction -> the reason text, else None"""
        L_ = (self.__dict__.get("selfban") or {}).get(self._self_key(i, W))
        pd_ = self._plane_dir(i, W, now) if L_ else None
        if pd_ is None: return None
        for y_, e_ in L_:
            if abs(wrap(pd_[0] - y_)) <= GUN_SELF_CONE_DEG and abs(pd_[1] - e_) <= GUN_SELF_CONE_DEG:
                self.ctx.inc("gun_ff_self_learned")
                return f"own {W.get('name') or 'plane'}: learned self-hit direction (gun yaw {y_:+.0f} elevation {e_:+.0f}; now {pd_[0]:+.0f} / {pd_[1]:+.0f})"
        return None
    def ff_block(self, i, b, ox, oy, oz, e, d, now=None):
        """v59z162 (USER Mimoyecques 2026-11-22: 'C47 gunners (2nd slot with the mg) shoot their own planes. This should not be happening'. FACTS [V log
        03:27-03:30]: bot20 in the C47Browning_PCO1 seat took only enemy targets (bots 44 56 57 7 35, all t1, and an enemy vehicle) while its own C47's
        health fell 1.0 -> 0.09; [V code] the gun fire gate had no friendly test at all): -> what blocks (vehicle name / 'botN') when a vehicle of
        our team other than our own lies within FF_PLANE_R (planes) / FF_VEH_R of the line from the gun to the target (to FF_BEYOND_M past it), or an
        own soldier on foot within FF_SOLDIER_R of it; None when clear [D radii]"""
        ti = self.crew.team(i) if self.crew is not None else None
        if ti not in (1, 2): return None
        if isinstance(e, tuple) and len(e) == 2: tv_ = self.veh.v.get(e[1]); tp_ = (tv_["x"], tv_.get("y") or oy, tv_["z"]) if tv_ else None
        else: tb_ = self.ctx.bots.get(e); tp_ = (tb_["x"], tb_.get("y") or oy, tb_["z"]) if tb_ and tb_.get("x") is not None else None
        if tp_ is None: return None
        ux, uy, uz = tp_[0] - ox, tp_[1] - oy, tp_[2] - oz; L = math.sqrt(ux * ux + uy * uy + uz * uz)
        if L < 1.0: return None
        ux, uy, uz = ux / L, uy / L, uz / L; Lm = L + FF_BEYOND_M
        def near(px, py, pz, r):
            dx, dy, dz = px - ox, py - oy, pz - oz; t = dx * ux + dy * uy + dz * uz
            return 0.0 < t < Lm and dx * dx + dy * dy + dz * dz - t * t < r * r
        myv = b.get("veh"); mv_ = self.crew.vehicle_of_bot(i) if hasattr(self.crew, "vehicle_of_bot") else None
        if mv_ is not None and mv_.get("vtype") in FF_PLANE_VTS and hasattr(self.crew, "data"):
            # v59z164 / v59z165 hull boxes in the plane's frame (s8t250 / s8t251) -> v59z167 own_airframe: the plane's own collision mesh from the gun's
            # template mount (the boxes stay as the fallback, from the plane's FRESH position) - facts there
            ofa_ = self._arc_out(i, mv_) or self._self_banned(i, mv_, now) or self.own_airframe(i, mv_, now, L, ox, oy, oz, ux, uy, uz)   # v59z184: + learned self-hit directions; v59z185: + safe arc
            if ofa_: return ofa_
        myv = mv_["root"] if mv_ is not None else myv
        for v in self.veh.v.values():
            if v.get("root") == myv or not self.veh.alive(v) or self.veh.vteam(v) != ti or v.get("x") is None: continue
            if near(v["x"], v.get("y") if v.get("y") is not None else oy, v["z"], FF_PLANE_R if v.get("vtype") in FF_PLANE_VTS else FF_VEH_R): return v.get("name") or str(v.get("root"))
        for j, bj in self.ctx.bots.items():
            if j == i or j == e or bj.get("x") is None or bj.get("veh") not in (None, "0x00000000", "0"): continue
            if self.crew.team(j) == ti and near(bj["x"], bj.get("y") if bj.get("y") is not None else oy, bj["z"], FF_SOLDIER_R): return f"bot{j}"
        return None
    def aim_angles(self, i, dx, dy, dz, h0, U):
        """target direction -> (yaw_t, pitch_t) in the gun's bundle terms (yaw +, pitch down +). U None: level mount (the old world rule).
        U given (a tilted plane mount): errors about the mount's own axes from the gun's world direction (sim: at 60 deg bank the world rule
        left 6 / 13 deg median / p90 after 0.5 s and diverged at 80 deg; the mount-frame rule 0.7 / 0.9 at every bank)."""
        if U is None:
            return wrap(math.degrees(math.atan2(dx, dz)) - h0), -math.degrees(math.atan2(dy, math.hypot(dx, dz)))
        g, gy, gp = (self.st.get(i) or {}).get("_ggp", (None, 0.0, 0.0))
        n = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0; t = (dx / n, dy / n, dz / n)
        def proj(v): d_ = sum(v[k] * U[k] for k in range(3)); w = [v[k] - U[k] * d_ for k in range(3)]; m = math.sqrt(sum(q * q for q in w)) or 1.0; return [q / m for q in w]
        gp_, tp_ = proj(g), proj(t); cr = (gp_[1] * tp_[2] - gp_[2] * tp_[1], gp_[2] * tp_[0] - gp_[0] * tp_[2], gp_[0] * tp_[1] - gp_[1] * tp_[0])
        ey = math.degrees(math.atan2(sum(U[k] * cr[k] for k in range(3)), sum(gp_[k] * tp_[k] for k in range(3))))
        el = lambda v: math.degrees(math.asin(max(-1.0, min(1.0, sum(v[k] * U[k] for k in range(3))))))
        return wrap(gy + ey), gp + (el(g) - el(t))
    def _target(self, i, b, ox, oy, oz, h0, lim, now, cur=None, full=False):
        """-> (key, yaw_t, pitch_t, dist, seen) of the best enemy inside the arc, plus the nearest known enemy outside it (flank check)."""
        pc = self.perc; ti = pc._team(i); best = None; flank = None; curv = None
        U_, vs_ = self.craft_frame(i, now)   # s8t55
        tcl_ = [] if (ATINF and (self.st.get(i) or {}).get("at")) else None   # v59z227 (atinf): this AT gunner's in-arc candidates for the group pick (_at_group)
        cands = {}; sa_ = pc.seen_all.get(i) or {}
        for e, t in sa_.items():
            if now - t < GUN_SEEN_MEM_S or (e == cur and now - t < GUN_HELD_MEM_S): cands[e] = now - t < GUN_FIRE_MEM_S   # v59z125: seen recently = still a seen-class target; fire allowed GUN_FIRE_MEM_S after the last sight; v59z129: the HELD one stays GUN_HELD_MEM_S
        for e, v in (pc.mem.get(ti) or {}).items():   # v59z128b: the HELD target stays a candidate while the team remembers it (GUN_HELD_MEM_S), others MEM_S
            if not isinstance(e, tuple) and (now - v[3] < MEM_S or (e == cur and now - v[3] < GUN_HELD_MEM_S)): cands.setdefault(e, False)
        shk_ = self.shooter(i, now)   # s8t445 GUNSHOOTER: the man who just hit this gunner
        if shk_ is not None: cands.setdefault(shk_, False)
        # v59z130 HELD SIGHT (USER 2026-11-18: 'Gunners still switch targets too often - please fix this now'. FACTS [V log 223529, 672 gunner
        # target changes, 343 within 2 s]: of the quick changes parsed, 81 went straight back to the target held before (A -> B -> A), SEEN -> SEEN
        # 64 (bot34 47 <-> 58 at 350 / 376 m every 2 s), SEEN -> known 66 (bot51 57 SEEN 359 m -> 16 known 215 m: the held enemy, unseen for
        # 2.5 s, fell out of the list - unseen beyond GUN_KNOWN_AIM_M - or dropped to the known class, so any other sighting took over). The
        # sight rays come and go; a target the gun just saw is still the same threat. NOW: the HELD target keeps the seen class and its place
        # in the list GUN_HELD_SEEN_S after its last sight (others GUN_SEEN_MEM_S); firing still needs a sight within GUN_FIRE_MEM_S [D]
        def seen_cls(e): return e in sa_ and (now - sa_[e] < GUN_SEEN_MEM_S or (e == cur and now - sa_[e] < GUN_HELD_SEEN_S))
        sb_ = self._sb_ctx(i, ox, oz, now, U_) if GUNSB_ON else None   # s8t361 GUNSELFBLOCK (rules at GUNSB_ON)
        wb_ = (self.st.get(i) or {}).get("wallblk") if (GUNWALL_ON or GUNARC_ON) else None   # s8t424 GUNWALL; s8t449 GUNARC
        mk_ = self._mk_radius(i) if MORTKNOWN_ON else 0.0   # s8t449 MORTKNOWN (rules at MORTKNOWN_ON)
        for e, seen in cands.items():
            o = pc._obj(e)
            if not o: continue
            mkp_ = None
            if mk_ and not seen and not seen_cls(e) and e != shk_:   # s8t449 MORTKNOWN: the team's fresh report - aimed at the reported point
                mkp_ = self._mk_point(i, ti, e, ox, oz, now, mk_)
                if mkp_ is not None: o = mkp_; seen = True; self.ctx.inc("gun_mk_cand")
            if mkp_ is None and VEGFIRE_G and not mk_ and not seen and not seen_cls(e) and e != shk_:   # s8t449 VEGFIRE: a man the team reported in foliage - at the reported spot
                mkp_ = self._sus_point(i, ti, e, ox, oy, oz, now)
                if mkp_ is not None: o = mkp_; seen = True; self.ctx.inc("gun_sus_cand")
            from . import perception as _pm   # s8t447 FOGGUN (rules at perception.FOGGUN_ON): no man beyond the crew's fog range
            if _pm.FOGGUN_ON and _pm.CREW_SOLDIER_M and math.hypot(o["x"] - ox, o["z"] - oz) > ((_pm.CREW_REPORT_M or _pm.CREW_SOLDIER_M) if mk_ else _pm.CREW_SOLDIER_M): self.ctx.inc("gun_fog_skip"); continue   # s8t486 FOGCREW: mortars on reports keep the old limit
            if not seen and not seen_cls(e) and math.hypot(o["x"] - ox, o["z"] - oz) > (GUN_SHOOTER_MAX_M if e == shk_ else GUN_KNOWN_AIM_M): continue   # v59z129: an unseen enemy this far is not a target (USER rule: only what you can engage)
            dyp = pc.poses.gun_dy(e) if getattr(pc, "poses", None) else 0.0   # v59z131: aim height by pose (pose.GUN_POSE_DY; was dy() = chest-ray offset -1.05 prone = the ground)
            tx, tz = o["x"], o["z"]
            # v53q (USER 2026-11-01: Browning gunners trail their targets at range and miss): lead the target by the bullet flight time
            # (weapon velocity, guns_*.json; 1000 m/s Browning / MG42) using its velocity measured from successive positions
            tv = self.tvel(i, e, o, now) if mkp_ is None else None; vel_ = (self._gun_vel(i) if GUNROF_ON else ((self.st.get(i) or {}).get("w", {}).get("velocity") or self.aa_vel(i))) or 1000.0   # s8t361 GUNROF: + the seat's Fire weapon speed
            if tv is not None or vs_[0] or vs_[2]:   # s8t55: relative to the shooter's own velocity (craft guns add it - addRootSpeed)
                tv = tv or (0.0, 0.0); tof = math.hypot(tx - ox, tz - oz) / vel_; tx += (tv[0] - vs_[0]) * tof; tz += (tv[1] - vs_[2]) * tof
            dx, dy, dz = tx - ox, o["y"] + GUN_AIM_DY + dyp - oy, tz - oz; dxz = math.hypot(dx, dz)
            if dxz < 1.0: continue
            yt, pt = self.aim_angles(i, dx, dy, dz, h0, U_)
            inside = (full or lim[0] + ARC_PAD <= yt <= lim[1] - ARC_PAD) and lim[2] <= pt <= lim[3]
            if not inside:
                if dxz <= FLANK_M and (flank is None or dxz < flank[1]): flank = (e, dxz)
                continue
            if sb_ is not None:   # s8t361 GUNSELFBLOCK: no soldier at the gun's lowest elevation, none in a learned blocked band
                if sb_[1] and pt >= lim[3] - GUN_SB_LOW_DEG: self.ctx.inc("gun_sb_low_skip"); continue
                if sb_[0] and self._sb_hit(sb_[0], math.degrees(math.atan2(dx, dz)), -pt) is not None: self.ctx.inc("gun_sb_band_skip"); continue
            if wb_ and wb_.get(e, 0.0) > now: self.ctx.inc("gun_wall_skip"); continue   # s8t424 GUNWALL: a walled line to him just now
            if tcl_ is not None: tcl_.append((e, yt, pt, dxz, seen, o["x"], o["z"], seen_cls(e)))   # v59z227: (key, yaw, pitch, dist, fire-able, x, z, seen class)
            key = (0 if (seen_cls(e) or e == shk_) else 1, dxz - (GUN_SHOOTER_M if e == shk_ else 0.0))   # seen (recently) enemies first, then nearest; v59z130 the held one GUN_HELD_SEEN_S; s8t445 the shooter
            if e == cur: curv = (key, (e, yt, pt, dxz, seen))
            if best is None or key < best[0]: best = (key, (e, yt, pt, dxz, seen))
        # v59z125 COMMIT (USER Hellendoorn round 2: 'make the bots more reactive and not so hung up on decision making to the point where they freeze ...
        # a few times I was in the [Schwimmwagen] MG's firing cone and the bot did not fire'. FACTS [V log]: bot54 on the Schwimmwagen MG, 89 s, 0 rounds -
        # its target changed 13 times in 12:23:48-12:24:03 between far 'known' soldiers (74-311 m), the gun slewing 4 -> 65 -> 33 deg; it picked the player
        # SEEN at 23 m (12:23:58) and dropped him 1 s later for '7 known 21 m' (the 0.6 s sight window had run out) while the car was shot to 38 %;
        # all gunners: 2114 of 3143 target changes came within 2 s of the previous one, 445 of them from a SEEN target to a known one): a target held
        # less than GUN_COMMIT_S stays unless a target SEEN NOW comes up while the held one is not seen, or one seen now at half the distance [D]
        # The cause [V code]: a known enemy was a candidate only while a teammate's report was under MEM_S 3 s old - reports come and go, so the
        # held target dropped out of the list and the gun went to the freshest report (curv None = no stickiness); now it keeps the held one.
        # v59z128b KNOWN-TARGET HOLD (USER 2026-11-17: 'Gunners still switch targets too often ... can we fix this now?'. FACTS [V Hellendoorn
        # 14:25 log, 1925 gunner target changes, 951 within 2 s of the previous]: 554 of the 951 were from one KNOWN (unseen) enemy to another -
        # 313 of them both beyond 150 m - targets a gunner never fires at (fire needs a sight); 148 went back to the target held 6 s before):
        # while the held target is still a known candidate, another known one takes over only at less than GUN_KNOWN_SWITCH_FRAC of its
        # distance (the closer threat); a SEEN enemy still takes over at once [D]
        if best and curv and best[1][0] != cur and best[0][0] == 1 and curv[0][0] == 1 and best[0][1] >= GUN_KNOWN_SWITCH_FRAC * curv[0][1]:
            best = curv; self.ctx.inc("gun_known_keep")
        held_ = (self.st.get(i) or {}).get("tgt_t")
        if best and curv and best[1][0] != cur and best[1][0] != shk_ and held_ is not None and now - held_ < GUN_COMMIT_S:   # s8t445: the shooter is no switch-around
            b_now_ = best[1][4]; c_seen_ = curv[0][0] == 0
            if not ((b_now_ and not c_seen_) or (b_now_ and best[0][1] < 0.5 * curv[0][1])): best = curv; self.ctx.inc("gun_commit_keep")
        if best and curv and best[1][0] != cur and not (best[0][0] < curv[0][0] or best[0][1] < curv[0][1] - KEEP_M): best = curv   # stickiness (t99b: 65 switches)
        if best and curv and best[1][0] != cur and slow_hold(self.st.get(i) or {}, now, now - sa_.get(cur, -1e9), curv[1][3], best[1][3]): best = curv; self.ctx.inc("gun_slow_keep")   # s8t496
        if tcl_ is not None: self._tc = (i, tcl_)   # v59z227
        return (best[1] if best else None), flank
    def _too_far(self, d, dh, vel, g):
        """s8t500 GUNREACH: no arc of this shell comes to a target d metres away and dh higher"""
        if not GUNREACH_ON or not vel or not g: return False
        from .vehicles import ballistic_reach
        if ballistic_reach(d, dh, vel, g): return False
        self.ctx.inc("gun_too_far"); return True
    def _target_at(self, i, b, ox, oy, oz, h0, lim, now, cur=None, full=False):
        """v57 (USER 2026-11-02: the Pak 40 works like a stationary MG but fires explosive shells; effective against infantry and armour,
        primarily armour): enemy vehicles this bot SEES (vehicles.seen_by) first - crewed armour, then other crewed, then empty -, then soldiers
        as _target; the elevation is the shell's ballistic arc (projectile velocity, gravityModifier; GM 1.0 when the template sets none [U])
        and the aim leads a moving vehicle by the flight time. -> (key, yaw_t, pitch_t, dist, seen) with key ('v', root) for vehicles."""
        from .vehicles import ballistic_el, rocket_g, HUNT_TYPES, aim_up
        w = (self.st.get(i) or {}).get("w") or {}; vel = (self._gun_vel(i) if GUNROF_ON else (w.get("velocity") or self.aa_vel(i))) or 100.0; gm = w.get("gravityModifier"); gm = 1.0 if gm is None else gm   # s8t52: a vehicle cannon seat -> its seat's shell speed; s8t361 GUNROF: + the seat's Fire weapon speed
        g = rocket_g(self.ctx) * gm; ti = self.perc._team(i); best = None; curv = None; flank = None
        if GUNWG_ON and gm > 0.0:   # s8t447 GUNWG: this weapon's own measured drop
            from .vehicles import weapon_g as _wg; g = _wg(self.ctx, "gun " + str(w.get("weapon") or (self.st.get(i) or {}).get("wname") or "?"), g)
        atg_ = ATINF and bool((self.st.get(i) or {}).get("at")) and vel <= AT_INF_V   # v59z227 (rules at AT_INF_V): a slow-shell AT gun
        veh = getattr(self, "veh", None)
        if veh is not None and ti is not None:
            for v, fresh_ in self._seen_vehs(veh, i, ti, now, cur):
                vt = veh.vteam(v)
                if vt == ti or not veh.alive(v): continue
                if GUNARC_ON and ((self.st.get(i) or {}).get("wallblk") or {}).get(("v", v.get("root")), 0.0) > now: self.ctx.inc("gun_arc_skip_v"); continue   # s8t449 GUNARC
                if not occupied(v): self.ctx.inc("gun_at_skip_empty"); continue   # v59z167 (USER 2026-11-22: 'Bots shouldn't target empty enemy vehicles'; was 'then empty' last); s8t347: + pcrew
                if v.get("vtype") in PLANE_VT and ((v.get("y") or 0.0) - oy >= AA_AIR_M or (v.get("speed") or 0.0) >= AA_AIR_V):   # v59z56 (USER s8t109: 'Defguns
                    self.ctx.inc("gun_at_plane_skip"); continue   # shouldn't target planes'; FACT [V]: bot25's Defgun held ('v', 0x189244F0), 370 -> 456 m in 2 s = a plane, via this AT/cannon search)
                tx, tz = v["x"], v["z"]; d0 = math.hypot(tx - ox, tz - oz); tof = d0 / vel
                if self._veh_fogged(v, d0, cur): continue   # s8t486 FOGCREW
                tx += v.get("vx", 0.0) * tof; tz += v.get("vz", 0.0) * tof
                dx, dz = tx - ox, tz - oz; dxz = math.hypot(dx, dz)
                if dxz < 3.0 or self._too_far(dxz, v["y"] + aim_up(v) - oy, vel, g): continue
                el = ballistic_el(dxz, v["y"] + aim_up(v) - oy, vel, g); yt = wrap(math.degrees(math.atan2(dx, dz)) - h0); pt = -el
                if not ((full or lim[0] + ARC_PAD <= yt <= lim[1] - ARC_PAD) and lim[2] <= pt <= lim[3]): continue
                cls = 0 if (occupied(v) and v.get("vtype") in HUNT_TYPES) else 1 if occupied(v) else 2
                if atg_ and cls == 1 and v.get("vtype") in AT_CRAFT_VTS and dxz > AT_CRAFT_MAX_M: self.ctx.inc("gun_at_craft_far"); cls = 2   # v59z227 / s8t327 review: a landing craft beyond AT_CRAFT_MAX_M is only the fallback (soldiers first)
                key = (cls, dxz); e = ("v", v["root"])
                if e == cur: curv = (key, (e, yt, pt, dxz, fresh_))
                if best is None or key < best[0]: best = (key, (e, yt, pt, dxz, fresh_))
        if best and curv and best[1][0] != cur and not (best[0][0] < curv[0][0] or best[0][1] < curv[0][1] - KEEP_M): best = curv
        if best and best[0][0] < 2: return best[1], None
        st = self.st.get(i)   # soldiers (and empty vehicles last): the MG rule with the shell's arc
        soldier, flank = self._target(i, b, ox, oy, oz, h0, lim, now, cur, full)
        if soldier is not None and getattr(self, "crew", None) is not None and self.crew.plane_crew(soldier[0]):   # v59z62d: a plane's pilot / gunner is a
            self.ctx.inc("gun_at_planecrew_skip"); soldier = None                                                   # plane - no cannon shot (USER s8t123)
        if atg_: soldier = self._at_group(i, soldier, now)   # v59z227 (rules at AT_INF_V): soldiers in range only, the one whose splash catches the most
        if soldier is not None:
            e, yt, pt, d, seen = soldier
            o = self.perc._obj(e)
            if o:
                el = ballistic_el(d, o["y"] + GUN_AIM_DY + (self.perc.poses.gun_dy(e) if getattr(self.perc, "poses", None) else 0.0) - oy, vel, g); pt = -el   # v59z131 pose
                if lim[2] <= pt <= lim[3] and not self._too_far(d, o["y"] + GUN_AIM_DY - oy, vel, g): soldier = (e, yt, pt, d, seen)
                else: soldier = None
        if soldier is not None and (best is None or soldier[4] or (atg_ and best[0][0] == 2 and now - (self.perc.seen_all.get(i) or {}).get(soldier[0], -1e9) < (GUN_HELD_SEEN_S if soldier[0] == cur else GUN_SEEN_MEM_S))): return soldier, flank   # s8t327 review: a soldier in the seen-class window beats a demoted far craft (no swing to the craft whenever his 0.6 s fire window lapses)
        return (best[1] if best else soldier), flank
    def _wall_mask(self, i, s, ox, oy, oz, e, now):
        """s8t424 GUNWALL (rules at GUNWALL_ON): True when a fresh game ray says the line from this gun to soldier e is walled short of him; casts
        the ray when none is fresh (at most one in flight per gun)"""
        wc = s.setdefault("wallc", {}); job = s.get("wall_job")
        if job and (self.ctx.ray_ready(job["gm"]) or now - job["t"] > 0.6):
            h = self.ctx.ray_take(job["gm"]).get("w"); s["wall_job"] = None
            if h is None: self.ctx.inc("gun_wall_noreply")
            else:
                hd_ = (h[1] + GUNWALL_RAY0_M) if h[0] != 0 else None
                blk_ = hd_ is not None and h[1] > 0.3 and hd_ < job["d"] - GUNWALL_TGT_M
                wc[job["k"]] = (now, blk_, hd_, job["d"]); self.ctx.inc("gun_wall_walled" if blk_ else "gun_wall_clear")
                if blk_:
                    self.ctx.inc("gun_wall_log")
                    if self.ctx.rn("gun_wall_log") <= 40: self.ctx.log(f"GUNWALL bot{i} {(s.get('w') or {}).get('weapon') or s.get('wname') or 'gun'} at ({ox:.0f},{oy:.0f},{oz:.0f}): the line to {job['k'][0]} ({job['d']:.0f} m) is walled {hd_:.0f} m out - no fire, target skipped {GUNWALL_SKIP_S:.0f} s")
        k = (e, round(ox / 2.0), round(oz / 2.0)); c = wc.get(k)
        if (c is None or now - c[0] > GUNWALL_KEEP_S) and s.get("wall_job") is None:
            o = self.perc._obj(e)
            if o:
                ty = o["y"] + GUN_AIM_DY + (self.perc.poses.gun_dy(e) if getattr(self.perc, "poses", None) else 0.0)
                dx, dy, dz = o["x"] - ox, ty - oy, o["z"] - oz; L = math.sqrt(dx * dx + dy * dy + dz * dz)
                if L > GUNWALL_RAY0_M + GUNWALL_TGT_M + 1.0:
                    u = (dx / L, dy / L, dz / L); Lr = L - GUNWALL_RAY0_M + 0.5
                    s["wall_job"] = dict(gm=self.ctx.ray_submit({"w": (i, (ox + u[0] * GUNWALL_RAY0_M, oy + u[1] * GUNWALL_RAY0_M, oz + u[2] * GUNWALL_RAY0_M), (u[0] * Lr, u[1] * Lr, u[2] * Lr))}), t=now, k=k, d=L)
                    self.ctx.inc("gun_wall_ray")
            if len(wc) > 40:
                for k_ in [q for q, v_ in wc.items() if now - v_[0] > GUNWALL_KEEP_S]: wc.pop(k_, None)
        return bool(c is not None and now - c[0] <= GUNWALL_KEEP_S and c[1])
    def _arc_g(self, i, s):
        """s8t449 GUNARC: the gravity the gun's aim solves with (as _target_at: world g x gravityModifier, the weapon's measured g with gunwg)"""
        from .vehicles import rocket_g, weapon_g as _wg
        w = s.get("w") or {}; gm = w.get("gravityModifier"); gm = 1.0 if gm is None else gm; g = rocket_g(self.ctx) * gm
        if GUNWG_ON and gm > 0.0: g = _wg(self.ctx, "gun " + str(w.get("weapon") or s.get("wname") or "?"), g)
        return g
    def _arc_mask(self, i, s, ox, oy, oz, h0, tgt, now):
        """s8t449 GUNARC (rules at GUNARC_ON): True when fresh game rays along the planned shell arc (GUNARC_SEG chords from GUNARC_X0_M) hit
        something more than GUNARC_TGT_M short of the target; casts them when none are fresh (one job in flight per gun)"""
        ac = s.setdefault("arcc", {}); job = s.get("arc_job")
        if job and (self.ctx.ray_ready(job["gm"]) or now - job["t"] > 0.6):
            res = self.ctx.ray_take(job["gm"]); s["arc_job"] = None; blk_ = None; got_ = False
            for n_, (xa_, fr_) in enumerate(job["seg"]):
                h = res.get("a%d" % n_)
                if h is None: continue
                got_ = True
                if h[0] != 0 and h[1] > 0.3 and xa_ + h[1] * fr_ < job["d"] - job.get("m", GUNARC_TGT_M): blk_ = xa_ + h[1] * fr_; break
            if not got_: self.ctx.inc("gun_arc_noreply")
            else:
                ac[job["k"]] = (now, blk_ is not None); self.ctx.inc("gun_arc_walled" if blk_ is not None else "gun_arc_clear")
                if blk_ is not None:
                    self.ctx.inc("gun_arc_log")
                    if self.ctx.rn("gun_arc_log") <= 40: self.ctx.log(f"GUNARC bot{i} {(s.get('w') or {}).get('weapon') or s.get('wname') or 'gun'} at ({ox:.0f},{oy:.0f},{oz:.0f}): the shell's arc to {job['k'][0]} ({job['d']:.0f} m, launch {job['el']:+.1f} deg) meets something {blk_:.0f} m out - no shot at it")
        k = (tgt[0], round(tgt[3] / GUNARC_D_BIN), round(tgt[1] / 2.0)); c = ac.get(k)
        if (c is None or now - c[0] > GUNARC_KEEP_S) and s.get("arc_job") is None:
            d = float(tgt[3]); el = math.radians(-tgt[2]); yw = math.radians(h0 + tgt[1]); ind_ = s.get("ind") or {}
            seg_n = len(ARCGUN_X) if ind_.get("how") else GUNARC_SEG   # s8t502
            if d > GUNARC_X0_M + GUNARC_TGT_M + 1.0 and abs(el) < math.radians(80.0):
                v = self._gun_vel(i) or 100.0; g = self._arc_g(i, s); ce = math.cos(el); te = math.tan(el)
                xs = [GUNARC_X0_M] + [d * f_ if f_ < 1.0 else d for f_ in (ARCGUN_X if ind_.get("how") else [(n_ + 1) / GUNARC_SEG for n_ in range(GUNARC_SEG)])]
                if xs[1] <= xs[0]: xs[1] = xs[0] + 0.5 * (xs[2] - xs[0])
                am_ = s.get("ind_aimpt") if ARCLAUNCH_ON and ind_ else None; yf_ = None
                if am_ is not None and abs(math.hypot(am_[0] - am_[5][0], am_[2] - am_[5][2]) - d) < 1.0: yf_ = mortarfix.arc_fn(self.ctx, ind_.get("name"), v, el, am_[4])   # s8t508 ARCLAUNCH
                if yf_ is not None: self.ctx.inc("gun_arc_launch"); pts = [(ox + math.sin(yw) * x, oy + yf_(x), oz + math.cos(yw) * x) for x in xs]
                else: pts = [(ox + math.sin(yw) * x, oy + x * te - g * x * x / (2.0 * v * v * ce * ce), oz + math.cos(yw) * x) for x in xs]
                rq = {}; seg = []
                for n_ in range(seg_n):
                    a, b2 = pts[n_], pts[n_ + 1]; vec = (b2[0] - a[0], b2[1] - a[1], b2[2] - a[2]); L3 = math.sqrt(sum(q * q for q in vec)) or 1.0
                    rq["a%d" % n_] = (i, a, vec); seg.append((xs[n_], (xs[n_ + 1] - xs[n_]) / L3))
                s["arc_job"] = dict(gm=self.ctx.ray_submit(rq), t=now, k=k, d=d, seg=seg, el=math.degrees(el), m=max(GUNARC_TGT_M, 0.5 * ind_["radius"]) if ind_.get("how") else GUNARC_TGT_M); self.ctx.inc("gun_arc_ray")
            if len(ac) > 40:
                for k_ in [q for q, v_ in ac.items() if now - v_[0] > GUNARC_KEEP_S]: ac.pop(k_, None)
        return bool(c is not None and now - c[0] <= GUNARC_KEEP_S and c[1])
    def _mk_radius(self, i):
        """s8t449 MORTKNOWN (rules at MORTKNOWN_ON): the splash radius of this seat's Fire weapon when it is a slow splash gun (mortar class), else 0"""
        s = self.st.get(i) or {}
        if "mkr" in s: return s["mkr"]
        w = self.seat_weapon(i, s) if s else None
        if not w: return 0.0
        try: r_ = float(w.get("radius") or 0.0); v_ = float(w.get("velocity") or 0.0)
        except (TypeError, ValueError): r_ = v_ = 0.0
        s["mkr"] = r_ if (r_ >= MK_R_MIN and 0.0 < v_ < MK_V) else 0.0
        return s["mkr"]
    def _mk_point(self, i, ti, e, ox, oz, now, r):
        """s8t449 MORTKNOWN: the point the team last reported enemy e at (fresh, in range, no own man near it) as a target object, or None"""
        m = (self.perc.mem.get(ti) or {}).get(e)
        if m is None or now - m[3] > MK_FRESH_S: return None
        x, y, z = m[0], m[1], m[2]; dg = math.hypot(x - ox, z - oz)
        if dg < max(MK_MIN_M, 2.5 * r) or dg > MK_MAX_M: return None
        fr = max(MK_FRIEND_M, 1.5 * r)
        for j, bj in self.ctx.bots.items():
            if j == i or bj.get("kind") != 2 or bj.get("x") is None or bj.get("dying") not in (0, None): continue
            if self.hits.team.get(j) == ti and math.hypot(bj["x"] - x, bj["z"] - z) < fr: self.ctx.inc("gun_mk_friend_hold"); return None
        if self.perc._team("H") == ti:
            oh_ = self.perc._obj("H")
            if oh_ and math.hypot(oh_["x"] - x, oh_["z"] - z) < fr: self.ctx.inc("gun_mk_friend_hold"); return None
        return dict(x=x, y=y, z=z, kind=2)
    def _sus_point(self, i, ti, e, ox, oy, oz, now):
        """s8t449 VEGFIRE (rules at perception.VEGFIRE_ON): the team's fresh report of e at a spot foliage hides from this gun, no own man near
        it -> a target object there, or None"""
        from . import perception as _pm
        m = (self.perc.mem.get(ti) or {}).get(e); vg = self.perc.__dict__.get("veg")
        if m is None or vg is None or now - m[3] > _pm.SUS_S: return None
        if not (_pm.VEG_NEAR_M < math.hypot(m[0] - ox, m[2] - oz) <= _pm.SUS_MAX_M): return None
        try: h = vg.hidden(ox, oy, oz, m[0], m[1] + 0.5, m[2], _pm.VEG_BLOCK_M)
        except Exception: self.ctx.inc("gun_sus_exc"); return None
        if h < _pm.VEG_BLOCK_M: return None   # the reported spot is open: he would be seen there
        for j, bj in self.ctx.bots.items():
            if j == i or bj.get("kind") != 2 or bj.get("x") is None or bj.get("dying") not in (0, None): continue
            if self.hits.team.get(j) == ti and math.hypot(bj["x"] - m[0], bj["z"] - m[2]) < _pm.SUS_FRIEND_M: self.ctx.inc("gun_sus_friend_hold"); return None
        if self.perc._team("H") == ti:
            oh_ = self.perc._obj("H")
            if oh_ and math.hypot(oh_["x"] - m[0], oh_["z"] - m[2]) < _pm.SUS_FRIEND_M: self.ctx.inc("gun_sus_friend_hold"); return None
        return dict(x=m[0], y=m[1], z=m[2], kind=2)
    def _agl(self, v):
        """s8t424 EMPTYAIR: height of vehicle row v over the ground under it (the air module's ground), or None"""
        try:
            nv_ = getattr(self.ctx, "naval", None); A_ = getattr(nv_, "air", None) if nv_ is not None else None
            return None if A_ is None else v["y"] - A_.ground_h(v["x"], v["z"])
        except Exception: return None
    def _light_target(self, i, ox, oy, oz, h0, lim, now, cur=None, full=False):
        """s8t423 MGLIGHT (USER 2026-12-11: 'Emplacement MG's should target lightly armored vehicles as they can kill them'): the nearest crewed
        enemy land vehicle this bot SEES within MGLIGHT_M whose role is jeep / apc (light: no tank, TD, AA-tank or artillery carrier), in the
        gun's arc, led by the bullet flight time -> (('v', root), yaw_t, pitch_t, dist, True) or None"""
        from .vehicles import ballistic_el, rocket_g, aim_up
        veh = getattr(self, "veh", None); cr_ = getattr(self, "crew", None); ti = self.perc._team(i)
        if veh is None or cr_ is None or ti is None: return None
        w = (self.st.get(i) or {}).get("w") or {}; vel = (self._gun_vel(i) if GUNROF_ON else (w.get("velocity") or self.aa_vel(i))) or 800.0
        gm = w.get("gravityModifier"); g = rocket_g(self.ctx) * (1.0 if gm is None else gm); best = None
        for v, fresh_ in self._seen_vehs(veh, i, ti, now, cur):
            if veh.vteam(v) == ti or not veh.alive(v) or not occupied(v) or v.get("vtype") in PLANE_VT: continue
            try: rl_ = cr_.role(v)
            except Exception: rl_ = None
            if rl_ not in MGLIGHT_ROLES: continue
            d0 = math.hypot(v["x"] - ox, v["z"] - oz)
            if d0 > MGLIGHT_M or d0 < 3.0 or self._veh_fogged(v, d0, cur): continue   # s8t513: FOGCREW was missing here (an MG fired at jeeps / APCs through solid fog)
            tof = d0 / vel; tx, tz = v["x"] + v.get("vx", 0.0) * tof, v["z"] + v.get("vz", 0.0) * tof; dx, dz = tx - ox, tz - oz; dxz = math.hypot(dx, dz)
            el = ballistic_el(dxz, v["y"] + aim_up(v) - oy, vel, g); yt = wrap(math.degrees(math.atan2(dx, dz)) - h0); pt = -el
            if not ((full or lim[0] + ARC_PAD <= yt <= lim[1] - ARC_PAD) and lim[2] <= pt <= lim[3]): continue
            e = ("v", v["root"]); k_ = dxz - (KEEP_M if e == cur else 0.0)
            if best is None or k_ < best[0]: best = (k_, (e, yt, pt, dxz, fresh_))
        return best[1] if best else None
    def _veh_fogged(self, v, d, cur):
        """s8t486 FOGCREW (rules at perception.FOGCREW_ON): a land vehicle deeper in the fog than a soldier sees is no target; the held one gets VEH_FOG_KEEP_M"""
        from . import perception as _pm
        lim = _pm.VEH_FOG_M if _pm.FOGCREW_ON else None
        if not lim or v.get("vtype") in PLANE_VT or v.get("vtype") in SHIP_VTS486: return False
        if d <= lim + (VEH_FOG_KEEP_M if isinstance(cur, tuple) and len(cur) == 2 and cur[1] == v.get("root") else 0.0): return False
        self.ctx.inc("gun_vfog_skip"); return True
    def _seen_vehs(self, veh, i, ti, now, cur):
        """s8t479 GUNVHOLD (soak 2026-12-20, FH Alpenfestung). FACTS [V round logs]: gun targets flickered - 1937 of 2745 target changes in
        round 1 within 2 s of the previous, 1599 of them with a VEHICLE on one side; bot31 (Mg34V) went ('v', 0x04B861A0) SEEN 243 m <-> '59 known
        198 m' five times in 10:02:59, the gun slewing 40 deg each way, fire 0. Cause [V code]: the vehicle pickers (_light_target, _target_at)
        took only vehicles this bot saw within 1.0 s (veh.seen_by), with no held-target sight memory - a soldier target has it (GUN_HELD_SEEN_S,
        _target HELD SIGHT) - so between two sight checks the held vehicle vanished and the known soldier took the gun.
        RULE [D] (switch gunvhold): the HELD vehicle (cur) stays a candidate while seen within GUN_HELD_SEEN_S; it comes back NOT fresh (seen flag
        False): the gun keeps aiming at it but fires only on a fresh sight (want = seen ...) - no omniscience. -> [(vehicle, fresh)]. 0 = as before."""
        vs_ = veh.seen_by(i, ti, now, 1.0); out = [(v, True) for v in vs_]
        if GUNVHOLD_ON and isinstance(cur, tuple) and len(cur) == 2 and cur[0] == "v" and not any(v.get("root") == cur[1] for v in vs_):
            h_ = [v for v in veh.seen_by(i, ti, now, GUN_HELD_SEEN_S) if v.get("root") == cur[1]]
            if h_: out.append((h_[0], False)); self.ctx.inc("gun_vhold")
        return out
    def _at_group(self, i, soldier, now):
        """v59z227 (rules at AT_INF_V): a slow-shell AT gun's soldier target - among the SEEN in-arc candidates of _target within AT_INF_MAX_M (the
        fire-able ones first) the one whose splash catches the most team-known enemies (at_group_pick); None when every candidate is out of range.
        GUNGROUP line when the pick differs from the nearest-first one"""
        tc_ = self.__dict__.get("_tc"); cl_ = tc_[1] if (tc_ is not None and tc_[0] == i) else []
        c_ = getattr(self, "crew", None)
        cands = [c for c in cl_ if c[7] and c[3] <= AT_INF_MAX_M and not (c_ is not None and c_.plane_crew(c[0]))]
        if any(c[4] for c in cands): cands = [c for c in cands if c[4]]
        if not cands:
            if soldier is not None and soldier[3] > AT_INF_MAX_M: self.ctx.inc("gun_at_inf_far")   # s8t327 review: the fallback, not dropped
            s_ = self.st.get(i)
            if s_ is not None: s_["at_score"] = None   # the AT shot line's 'group S' would be stale
            return soldier
        pc = self.perc; ti = pc._team(i); foes = {}
        for e, v in (pc.mem.get(ti) or {}).items():
            if isinstance(e, tuple) or now - v[3] >= MEM_S: continue
            o = pc._obj(e)
            if o and o.get("x") is not None: foes[e] = (e, o["x"], o["z"])
        for e, t in (pc.seen_all.get(i) or {}).items():
            if e in foes or isinstance(e, tuple) or now - t >= GUN_SEEN_MEM_S: continue
            o = pc._obj(e)
            if o and o.get("x") is not None: foes[e] = (e, o["x"], o["z"])
        s = self.st.get(i) or {}
        best, sc, scs = at_group_pick([(c[0], c[5], c[6], c[3], c) for c in cands], list(foes.values()), s.get("tgt"), s.get("at_last"), now)
        s["at_score"] = sc; c = best[4]
        if soldier is not None and soldier[0] != c[0]:
            self.ctx.inc("gun_at_group_pick")
            if now - s.get("gg_log", -1e9) > 5.0 and self.ctx.stats.get("gungroup_log", 0) < 300:
                s["gg_log"] = now; self.ctx.inc("gungroup_log")
                self.ctx.log(f"GUNGROUP bot{i} {(s.get('w') or {}).get('weapon') or 'gun'} -> {c[0]} {c[3]:.0f} m splash score {sc:.1f} (nearest-first {soldier[0]} {soldier[3]:.0f} m score "
                             f"{scs.get(soldier[0], 1.0):.1f}; {len(cands)} in range, {len(foes)} known)")
        elif soldier is None: self.ctx.inc("gun_at_group_new")
        return (c[0], c[1], c[2], c[3], c[4])
    def _at_fired(self, i, s, e, ox, oz, h0, lim, now, mortar=False):
        """v59z227: an AT / mortar shell left at soldier e -> the group memory (s['at_last'] for AT_GROUP_KEEP; direct fire, switch atinf) and the target
        team's splash threat (ctx.splash with switch splashsp: the impact point and, for a direct-fire gun, its cone - brainlib/splash.py)"""
        o = self.perc._obj(e)
        if not o or o.get("x") is None: return
        a_ = s.get("ind_aimsel") if mortar else None
        ax, az = (a_[0], a_[1]) if a_ else (o["x"], o["z"])
        if ATINF and not mortar: s["at_last"] = (ax, az, now)
        sp_ = self.ctx.__dict__.get("splash"); tt_ = self.perc._team(e)
        if sp_ is None or tt_ not in (1, 2): return
        try:
            sp_.note_impact(tt_, ax, az, now)
            if not mortar:
                w_ = lim[1] - lim[0]; half_ = 180.0 if (w_ >= 359.0 or abs(w_) < 0.5) else w_ / 2.0
                sp_.note_gun(tt_, ("gun", s.get("gkey") or i), ox, oz, wrap(h0 + (lim[0] + lim[1]) / 2.0), half_, None, now, f"bot{i} on {(s.get('w') or {}).get('weapon') or 'a gun'}")
        except Exception: self.ctx.inc("gun_splash_exc")
    def disp(self, i, s):
        """v59z142: (minDev, [fireDev cap, add, recovery], devMod stand) of the seat's Fire weapon from vehicles_<mod>.json, else None (cached)"""
        if "disp" in s: return s["disp"]
        d_ = None
        try:
            _w, st_ = self.seat_of(i)
            if GUNVW_ON and _w is None: return None   # s8t361 GUNVEHWAIT: the seat's vehicle is not known yet - ask again next tick
            for w_ in (st_ or {}).get("weapons") or []:
                fd_ = w_.get("fire_dev")
                if w_.get("fire_slot") == 8 and w_.get("min_dev") is not None and fd_ and len(fd_) >= 3 and float(fd_[0]) > 0:
                    d_ = (float(w_["min_dev"]), [float(x) for x in fd_[:3]], float((w_.get("dev_mod") or [1.0])[0]) or 1.0); break
        except Exception: d_ = None
        s["disp"] = d_
        if d_ is not None: self.ctx.inc("gun_disp_data")
        return d_
    def seat_of(self, i):
        """s8t50 (USER s8t49: destroyer cannons still aimed at planes - FACT: aa_vel took the FASTEST weapon of ALL the vehicle's seats, so a
        Fletcher_Back_Canons_PCO gunner got the deck Brownings' 1000 m/s and stayed an AA gun): the seat bot i sits in, matched by the gun limits
        the DLL reports (B glim = that seat's yaw / pitch min / max [V s8t49 log: Hatsuzuki rear gun -110/110/-60/4, deck MG -80/80/-45/45]).
        -> (vehicle, seat dict or None). Cached per bot / vehicle / limits."""
        c = getattr(self, "crew", None)
        if c is None: return None, None
        W = c.vehicle_of_bot(i)
        if W is None: return None, None
        lim = (self.ctx.bots.get(i) or {}).get("glim"); key = (W["root"], tuple(lim) if lim else None)
        cache = self.__dict__.setdefault("_seatc", {}); hit = cache.get(i)
        if hit and hit[0] == key: return W, hit[1]
        best = None
        if lim and len(lim) >= 4:
            for st in c.data(W).get("seats") or []:
                if not isinstance(st, dict) or not st.get("weapons"): continue
                y, p = st.get("yaw") or {}, st.get("pitch") or {}
                # v59z139 (FH Fall Weiss FACT [V log]: 'SEATMATCH bot40 Wz36 limits (0.0, 0.0, -25.0, 10.0) -> no match' - the DLL reads yaw 0/0
                # (the yaw sits on a child bundle) while the data gives the seat a yaw range; the 37 mm Wz36 guns then fired as MGs with no
                # weapon data: 890 rounds, 3 hits): DLL yaw 0/0 -> match by pitch only (as v59z123 does for pitch 0/0)
                err = 0.0 if abs(lim[1] - lim[0]) < 0.5 and abs(lim[3] - lim[2]) >= 0.5 else abs((y.get("min") or 0.0) - lim[0]) + abs((y.get("max") or 0.0) - lim[1])
                if abs(lim[3] - lim[2]) >= 0.5: err += abs((p.get("min") or 0.0) - lim[2]) + abs((p.get("max") or 0.0) - lim[3])   # v59z123: DLL pitch 0/0 (pitch on a child bundle) -> match by yaw
                if best is None or err < best[0]: best = (err, st)
        st = best[1] if best and best[0] < 1.0 else None
        cache[i] = (key, st)
        if self.ctx.stats.get("seatmatch_log", 0) < 60:
            self.ctx.inc("seatmatch_log")
            self.ctx.log(f"SEATMATCH bot{i} {W.get('name')} limits {lim} -> {st.get('pco') if st else 'no match'} weapons {[w.get('velocity') for w in (st or {}).get('weapons') or []]}")
        return W, st
    def dual_of(self, W, st=None):
        """s8t431: the dual-purpose flak shells (dual_shells) of fixed gun vehicle W, else None"""
        c = getattr(self, "crew", None)
        if not DUAL_ON or W is None or c is None: return None
        d = c.data(W); ss = d.get("seats") or []
        if d.get("drive") is not None or not ss: return None
        return dual_shells(W.get("gun_vt") or W.get("vtype"), st if st is not None else ss[0])
    def dual_gun(self, i, s):
        """s8t431: dual_of for the seat bot i sits in, kept per mount once the seat is known"""
        if "dual" in s: return s["dual"]
        if not DUAL_ON: return None
        try: W, st = self.seat_of(i)
        except Exception: return None
        if W is None or st is None: return None
        s["dual"] = self.dual_of(W, st)
        if s["dual"]:
            self.ctx.inc("gun_dual_mount")
            if self.ctx.rn("gun_dual_mount") <= 40: self.ctx.log(f"DUALGUN bot{i} {W.get('name')}: planes and ground targets, shells " + ", ".join(f"{q['name']} ({q['v']:.0f} m/s, splash {q['rad']:.0f} m, reach {q['reach']:.0f} m, throttle {q['key']:+d})" for q in s["dual"]))
        return s["dual"]
    def dual_best(self, D, v):
        """s8t431: the shell of D that takes the most hp per second off vehicle v -> (shell, hp per second) or (None, best)"""
        c = self.crew; m = c.data(v).get("material", 50); best = (None, 0.0)
        for q in D:
            h = max(c.dmg(q["ad"], m), c.dmg(q["asp"], m)) * q["rof"]
            if h > best[1]: best = (q, h)
        return best if best[1] >= DUAL_HURT_HPS else (None, best[1])
    def _dual_vehicle(self, i, D, ox, oy, oz, h0, lim, now, cur, full, known=False):
        """s8t431: the nearest crewed enemy land vehicle this gunner SEES (known: one the team knows within DUAL_KNOWN_M) that a shell of D can hurt, in the
        gun's range, led by that shell's flight -> ((('v', root), yaw_t, pitch_t, dist, seen), shell) or None"""
        from .vehicles import ballistic_el, rocket_g, aim_up
        veh = getattr(self, "veh", None); ti = self.perc._team(i); best = None
        if veh is None or ti is None: return None
        nv = getattr(self.ctx, "naval", None)
        for v in (veh.known_for(ti, now) if known else veh.seen_by(i, ti, now, 1.0)):
            if veh.vteam(v) == ti or not veh.alive(v) or not occupied(v) or (nv is not None and nv.role(v) is not None): continue
            if v.get("vtype") in PLANE_VT and ((v.get("y") or 0.0) - oy >= AA_AIR_M or (v.get("speed") or 0.0) >= AA_AIR_V): continue   # _plane_target's
            sh, _h = self.dual_best(D, v)
            if sh is None: self.ctx.inc("gun_dual_nohurt"); continue
            d0 = math.hypot(v["x"] - ox, v["z"] - oz)
            if self._veh_fogged(v, d0, cur): continue   # s8t513: FOGCREW was missing here
            if d0 < 3.0 or d0 > (min(DUAL_KNOWN_M, sh["reach"]) if known else sh["reach"]): continue
            tof = d0 / sh["v"]; dx, dz = v["x"] + v.get("vx", 0.0) * tof - ox, v["z"] + v.get("vz", 0.0) * tof - oz; dxz = math.hypot(dx, dz)
            pt = -ballistic_el(dxz, v["y"] + aim_up(v) - oy, sh["v"], rocket_g(self.ctx) * sh["gm"]); yt = wrap(math.degrees(math.atan2(dx, dz)) - h0)
            if not ((full or lim[0] + ARC_PAD <= yt <= lim[1] - ARC_PAD) and lim[2] <= pt <= lim[3]): continue
            e = ("v", v["root"]); k_ = dxz - (KEEP_M if e == cur else 0.0)
            if best is None or k_ < best[0]: best = (k_, (e, yt, pt, dxz, not known), sh)
        return None if best is None else (best[1], best[2])
    def _dual_soldier(self, i, D, sol, ox, oy, oz, lim):
        """s8t431: soldier target sol of _target with the shell for him -> (target, shell, hold) or None; hold = own men stand in the only shell's splash"""
        c = getattr(self, "crew", None)
        if sol is None or (c is not None and c.plane_crew(sol[0])): return None
        o = self.perc._obj(sol[0]); ti = self.perc._team(i)
        if not o: return None
        qs = sorted((q for q in D if sol[3] <= q["reach"]), key=lambda q: -q["rad"]); near = 1e9
        if not qs: return None
        if qs[0]["rad"] >= 5.0:
            for j, b in self.ctx.bots.items():
                if j != i and b.get("kind") == 2 and b.get("x") is not None and self.hits.team.get(j) == ti and b.get("dying") in (0, None): near = min(near, math.hypot(b["x"] - o["x"], b["z"] - o["z"]))
        sh = next((q for q in qs if q["rad"] < 5.0 or near > DUAL_SPLASH_K * q["rad"]), None); hold = sh is None
        if hold: sh = qs[0]; self.ctx.inc("gun_dual_splash_hold")
        e, yt, pt, d, seen = sol
        if sh["gm"]:
            from .vehicles import ballistic_el, rocket_g
            pt = -ballistic_el(d, o["y"] + GUN_AIM_DY + (self.perc.poses.gun_dy(e) if getattr(self.perc, "poses", None) else 0.0) - oy, sh["v"], rocket_g(self.ctx) * sh["gm"])
            if not lim[2] <= pt <= lim[3]: return None
        return (e, yt, pt, d, seen), sh, hold
    def _dual_target(self, i, b, s, D, ox, oy, oz, h0, lim, now, full):
        """s8t431 (rules at DUAL_ON) -> (target or None, flank). Sets s['dsh'] = the shell for it, s['dhold'] = no shot now (own men in the splash)"""
        cur = s["tgt"]; s["dhold"] = False
        g = self._dual_vehicle(i, D, ox, oy, oz, h0, lim, now, cur, full)
        if g is not None and g[0][3] <= DUAL_VEH_M: s["dsh"] = g[1]; self.ctx.inc("gun_dual_vehicle"); return g[0], None
        sol, flank = self._target(i, b, ox, oy, oz, h0, lim, now, cur, full); m = self._dual_soldier(i, D, sol, ox, oy, oz, lim)
        if m is not None and m[0][4] and m[0][3] <= DUAL_SOL_M: s["dsh"], s["dhold"] = m[1], m[2]; self.ctx.inc("gun_dual_soldier"); return m[0], flank
        p = self._plane_target(i, ox, oy, oz, h0, lim, now, cur, full)
        if p is not None: s["dsh"] = max(D, key=lambda q: q["rad"]); self.ctx.inc("gun_dual_plane"); return p, None
        if g is not None: s["dsh"] = g[1]; self.ctx.inc("gun_dual_vehicle"); return g[0], None
        if m is None or not m[0][4]:
            k = self._dual_vehicle(i, D, ox, oy, oz, h0, lim, now, cur, full, True)
            if k is not None and (m is None or k[0][3] < m[0][3] + (KEEP_M if cur == k[0][0] else -KEEP_M)): s["dsh"] = k[1]; self.ctx.inc("gun_dual_known_veh"); return k[0], None
        if m is not None: s["dsh"], s["dhold"] = m[1], m[2]; self.ctx.inc("gun_dual_soldier"); return m[0], flank
        return None, flank
    def gun_kind(self, i):
        """s8t50: 'ship' = a destroyer / battleship cannon seat (enemy ships, then land targets - never planes, USER s8t45 / s8t49);
        'coast' = a stationary cannon vehicle (Defgun: no drive, one seat, shells < CANNON_V - ships and landing craft first, then land targets,
        never planes, USER s8t49 coastal guns); None = everything else (AA / MG: planes first). Data-driven from vehicles_<mod>.json [D]."""
        W, st = self.seat_of(i)
        if W is None: return None
        vel = self.aa_vel(i)
        nv = getattr(self.ctx, "naval", None); c = self.crew
        if SHIPCANNON_ON and nv is not None and nv.role(W) in ("destroyer", "battleship"):   # s8t458 SHIPCANNON (rule at SHIPCANNON_ON): the ship test first, by the seat's own guns
            ws_ = (st or {}).get("weapons") or []; pco_ = ((st or {}).get("pco") or "").lower()
            aa_ = "aa" in pco_ or (bool(ws_) and max((w.get("rof") or 0.0) for w in ws_) >= CANNON_ROF and max((w.get("radius") or 0.0) for w in ws_) < SHIP_SHELL_R)
            self.ctx.inc("gun_kind_ship_aa" if aa_ else "gun_kind_ship_cannon"); return None if aa_ else "ship"
        if vel >= CANNON_V:
            # v59z139 (FH Fall Weiss FACT [V vehicles_FH.json]: Wz36 37 mm AT gun 415 m/s, 0.425 rounds/s, up to 25 deg - by speed alone an MG / AA
            # seat, planes first): a stationary one-seat gun whose weapons all fire slower than CANNON_ROF /s and cannot elevate to AA_UP_MIN is a
            # cannon ('coast': no planes) whatever its shell speed [D]
            ws_ = (st or {}).get("weapons") or []; pmin_ = ((st or {}).get("pitch") or {}).get("min", 0.0) or 0.0
            d0 = c.data(W) if (W is not None and c is not None) else {}
            if not (ws_ and max((w.get("rof") or 0.0) for w in ws_) < CANNON_ROF and pmin_ > -AA_UP_MIN and d0.get("drive") is None
                    and _one_gun_seat(d0) and W.get("vtype") not in PLANE_VT and (nv is None or nv.role(W) is None)): return None
            if self.dual_of(W, st) is not None: self.ctx.inc("gun_kind_dual"); return None   # s8t431 DUALFLAK (rules at DUAL_ON): planes too
            self.ctx.inc("gun_kind_slow_cannon"); return "coast"
        if nv is not None and nv.role(W) in ("destroyer", "battleship"):
            return "ship" if "aa" not in ((st or {}).get("pco") or "").lower() else None
        d = c.data(W); seats = d.get("seats") or []
        if d.get("drive") is None and _one_gun_seat(d) and W.get("vtype") not in PLANE_VT and (nv is None or nv.role(W) is None): return "coast"
        return None
    def _empl_target(self, i, ox, oy, oz, h0, lim, now, cur=None, full=False):
        """s8t461 SHIPSEC (rules at SHIPSEC_ON) -> ((('v', root), yaw_t, pitch_t, dist, True), manned) for the nearest hostile gun emplacement this
        ship seat can reach (manned first), or None"""
        nv = getattr(self.ctx, "naval", None); veh = getattr(self, "veh", None); ti = self.perc._team(i)
        if nv is None or veh is None or ti not in (1, 2) or not hasattr(nv, "emplacements"): return None
        W0, _ = self.seat_of(i)
        if W0 is None or not nv.is_ship(W0): return None
        R = nv.fs_range_empl(W0)
        if not R: return None
        from .vehicles import ballistic_el, rocket_g, aim_up
        w = (self.st.get(i) or {}).get("w") or {}; vel = (self._gun_vel(i) if GUNROF_ON else (w.get("velocity") or self.aa_vel(i))) or 0.0
        if vel <= 0.0 or vel >= 600.0: return None
        gm = w.get("gravityModifier"); g = rocket_g(self.ctx) * (1.0 if gm is None else gm)
        own = [(b["x"], b["z"]) for j, b in self.ctx.bots.items() if b.get("kind") == 2 and b.get("dying") in (0, None) and self.perc._team(j) == ti and b.get("x") is not None]
        best = None; curv = None
        for e_ in nv.emplacements(ti, now):
            W = e_["W"]; dxz = math.hypot(W["x"] - ox, W["z"] - oz)
            if not SHIPSEC_MIN_M <= dxz <= R: continue
            if any(abs(x - W["x"]) <= SHIPSEC_OWN_M and abs(z - W["z"]) <= SHIPSEC_OWN_M and math.hypot(x - W["x"], z - W["z"]) <= SHIPSEC_OWN_M for x, z in own):
                self.ctx.inc("gun_shipsec_own_near"); continue
            el = ballistic_el(dxz, W["y"] + aim_up(W) - oy, vel, g); yt = wrap(math.degrees(math.atan2(W["x"] - ox, W["z"] - oz)) - h0); pt = -el
            if not ((full or lim[0] + ARC_PAD <= yt <= lim[1] - ARC_PAD) and lim[2] <= pt <= lim[3]): self.ctx.inc("gun_shipsec_arc"); continue
            k = ("v", W.get("root") or e_["key"]); key = (0 if e_["manned"] else 1, dxz); r = (key, (k, yt, pt, dxz, True), W.get("name"))
            if k == cur: curv = r
            if best is None or key < best[0]: best = r
        if best and curv and curv[0][0] <= best[0][0]: best = curv   # keep the one it is on while nothing better in class
        if best is None: return None
        self.ctx.inc("gun_shipsec_target")
        s_ = self.st.get(i) or {}
        if s_.get("secl") != best[1][0] and self.ctx.stats.get("gun_shipsec_log", 0) < 40:
            s_["secl"] = best[1][0]; self.ctx.inc("gun_shipsec_log")
            self.ctx.log(f"SHIPSEC bot{i} {W0.get('name')} gun seat -> {best[2]} {best[1][0][1]} at {best[1][3]:.0f} m ({'manned' if best[0][0] == 0 else 'empty'}) yaw {best[1][1]:+.0f} pitch {best[1][2]:+.1f}")
        return best[1], best[0][0] == 0
    def _heli_gun(self, i):
        """s8t446 HELIDOOR (rules at HELIDOOR_ON): bot i sits at a gun of a helicopter (vehicle data phys.heli) - EoD files helicopters under plane vtypes"""
        if not HELIDOOR_ON: return False
        W = self._plane_of(i)
        if W is None: return False
        h_ = bool((self.crew.data(W).get("phys") or {}).get("heli"))
        if h_: self.ctx.inc("gun_heli_ground")
        return h_
    def alt_of(self, i, s):
        """s8t446 GUNALT -> (Fire weapon, AltFire weapon) of bot i's seat when the AltFire one is a real, different weapon, else None (kept per mount)"""
        if "alt" in s: return s["alt"]
        if not GUNALT_ON: return None
        try: W, st = self.seat_of(i)
        except Exception: return None
        if W is None or st is None: return None   # not kept: the seat is not known yet
        ws = st.get("weapons") or []; p = next((w for w in ws if w.get("fire_slot") == 8), None); a = next((w for w in ws if w.get("fire_slot") == 23), None)
        ok = (a is not None and p is not None and a.get("name") != p.get("name") and (a.get("velocity") or 0.0) >= 20.0 and (a.get("mag") or 0.0) >= 2.0
              and max(a.get("att_direct") or -1, a.get("att_splash") or -1) > 0)
        s["alt"] = (p, a) if ok else None
        if ok:
            self.ctx.inc("gun_alt_mount")
            if self.ctx.rn("gun_alt_mount") <= 30: self.ctx.log(f"GUNALT bot{i} {W.get('name')}: Fire {p.get('name')} ({p.get('velocity') or 0:.0f} m/s), AltFire {a.get('name')} ({a.get('velocity') or 0:.0f} m/s, splash {a.get('radius') or 0:.0f} m, {a.get('mag') or 0:.0f} rounds)")
        return s["alt"]
    def alt_pick(self, i, s, e, d, seen, gv_, air_, ox, oy, oz, lim, now, h0=0.0):
        """s8t446 GUNALT -> the pitch (down-positive) for the AltFire weapon at target e, or None (the Fire weapon)"""
        pa = self.alt_of(i, s)
        if pa is None or air_: return None
        p, a = pa; c = self.crew; from .vehicles import ballistic_el, rocket_g, aim_up
        if gv_:
            v = self.veh.v.get(e[1]) if getattr(self, "veh", None) is not None else None
            if v is None: return None
            m = c.data(v).get("material", 50)
            def hurt(w): return max(c.dmg(w.get("att_direct"), m), c.dmg(w.get("att_splash"), m)) * float(w.get("rof") or 1.0)
            if hurt(a) <= hurt(p): self.ctx.inc("gun_alt_veh_weaker"); return None
            tx, ty, tz = v["x"], v["y"] + aim_up(v), v["z"]
        elif isinstance(e, tuple): return None
        elif float(a.get("rof") or 0.0) >= 5.0 and float(a.get("radius") or 0.0) < 1.0 and float(p.get("rof") or 0.0) < 2.0:   # a coax MG on AltFire beside a slow cannon: the MG for men (crew.py's tank rule)
            o = self.perc._obj(e)
            if not seen or not o: return None
            self.ctx.inc("gun_alt_coax"); tx, ty, tz = o["x"], o["y"] + GUN_AIM_DY + (self.perc.poses.gun_dy(e) if getattr(self.perc, "poses", None) else 0.0), o["z"]
        else:
            r_ = float(a.get("radius") or 0.0)
            if not seen or r_ < GUN_ALT_SPLASH_M or d < max(GUN_ALT_MIN_M, 2.5 * r_): return None
            o = self.perc._obj(e)
            if not o: return None
            tv = self.tvel(i, e, o, now); still = tv is None or math.hypot(tv[0], tv[1]) < GUN_ALT_STILL_MPS
            ps_ = (getattr(self.perc, "poses", None) and self.perc.poses.pose.get(e)) or None; low = ps_ is not None and ps_[0] in (1, 2)
            ti = self.perc._team(i); grp = friend = False
            for j, bj in self.ctx.bots.items():
                if j == i or bj.get("kind") != 2 or bj.get("x") is None or bj.get("dying") not in (0, None): continue
                dj = math.hypot(bj["x"] - o["x"], bj["z"] - o["z"])
                if self.hits.team.get(j) == ti:
                    if dj < GUN_ALT_FRIEND_K * r_: friend = True; break
                elif j != e and dj < r_: grp = True
            if not friend and e != "H" and self.perc._team("H") == ti:   # the player on this side counts as an own man too
                oh_ = self.perc._obj("H")
                if oh_ and math.hypot(oh_["x"] - o["x"], oh_["z"] - o["z"]) < GUN_ALT_FRIEND_K * r_: friend = True
            if friend: self.ctx.inc("gun_alt_friend_hold"); return None
            if not (low or still or grp): return None
            tx, ty, tz = o["x"], o["y"] + GUN_AIM_DY + (self.perc.poses.gun_dy(e) if getattr(self.perc, "poses", None) else 0.0), o["z"]
        dxz = math.hypot(tx - ox, tz - oz); gm = a.get("gravity_mod"); gm = 1.0 if gm is None else float(gm)
        el = ballistic_el(dxz, ty - oy, float(a.get("velocity") or 0.0), rocket_g(self.ctx) * gm)
        if el >= 44.9: self.ctx.inc("gun_alt_far"); return None
        _yt, pt = self.aim_angles(i, tx - ox, dxz * math.tan(math.radians(el)), tz - oz, h0, self.craft_frame(i, now)[0])   # the world arc in the mount's frame (a helicopter's gun too)
        if not lim[2] <= pt <= lim[3]: return None
        return pt
    def _mz_key(self, i, b):
        c = getattr(self, "crew", None); W = c.vehicle_of_bot(i) if c is not None else None
        return None if W is None else (W.get("name"), tuple(b.get("glim") or ()))
    def on_round(self, r, proj):
        """s8t446 GUNMUZZLE (rules at GUNMUZZLE_ON): a round launched by a gunner bot -> the launch point's vertical offset from the gun pivot,
        perpendicular to the shot (the pivot and the seat limits as the gunner tick last saw them)"""
        if not GUNMUZZLE_ON: return
        i = r.get("bot"); s = self.st.get(i) if i is not None else None
        if not s or s.get("gpos3") is None or s.get("mzk") is None or r.get("pos") is None or r.get("vel") is None: return
        if __import__("time").time() - s.get("gpos3_t", 0.0) > 0.5: return   # the pivot is not fresh (the gun may have moved on)
        if self._plane_of(i) is not None: return   # plane gunners: own_airframe's pivot / muzzle model
        O = s["gpos3"]; L = [r["pos"][j] - O[j] for j in range(3)]; v = r["vel"]; vl = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        if vl < 50.0: return   # slow shells / grenades fly arcs - a straight line from the pivot says nothing
        D = [x / vl for x in v]
        if abs(math.degrees(math.asin(max(-1.0, min(1.0, D[1]))))) > GUN_MZ_ELEV: return   # steep shots: the offset turns sideways
        a = sum(L[j] * D[j] for j in range(3)); up = L[1] - a * D[1]
        if abs(up) > GUN_MZ_MAX_M or abs(a) > 8.0: self.ctx.inc("gun_mz_far"); return
        M = self.__dict__.setdefault("_mz", {}).setdefault(s["mzk"], []); M.append(up); del M[:-GUN_MZ_N]; self.ctx.inc("gun_mz_sample")
        if len(M) == GUN_MZ_MIN and self.ctx.rn("gun_mz_log") < 30:
            self.ctx.inc("gun_mz_log"); self.ctx.log(f"GUNMUZZLE {s['mzk'][0]} seat {s['mzk'][1]}: rounds start {sorted(M)[len(M) // 2]:+.2f} m over the gun pivot (square to the barrel) - aimed from there")
    def mz_up(self, s):
        """s8t446 GUNMUZZLE: the learned vertical launch offset for this gunner's gun, 0 until GUN_MZ_MIN rounds"""
        M = (self.__dict__.get("_mz") or {}).get(s.get("mzk"))
        return sorted(M)[len(M) // 2] if (GUNMUZZLE_ON and M and len(M) >= GUN_MZ_MIN) else 0.0
    def _flip_note(self, i, s, tgt, now, ox, oy, oz, h0, lim, full, shk):
        """s8t498 GUNFLIP: the gun goes back to the target it left less than 3 s ago -> one log line (60 a round) with what spoke for and against the one it leaves now. Notes only."""
        q = s.setdefault("tg_hist", []); old = s["tgt"]; q.append((now, tgt[0])); del q[:-3]
        if len(q) < 3 or q[0][1] != tgt[0] or old is None or q[1][1] != old or now - q[0][0] > 3.0: return
        self.ctx.inc("gun_flipback")
        if self.ctx.rn("gun_flipback") > 60: return
        def say(e):
            veh = isinstance(e, tuple); t = (getattr(self.veh, "own_seen", None) or {}).get((i, e[1])) if veh else (self.perc.seen_all.get(i) or {}).get(e)
            o = (self.veh.v.get(e[1]) if veh else self.perc._obj(e)) or {}; m = (self.perc.mem.get(self.perc._team(i)) or {}).get(e); w = (s.get("wallblk") or {}).get(e, 0.0) - now
            a = ""
            if o: dx, dz = o["x"] - ox, o["z"] - oz; d = math.hypot(dx, dz); a = f" {d:.0f} m yaw {wrap(math.degrees(math.atan2(dx, dz)) - h0):+.0f} pitch {-math.degrees(math.atan2(o['y'] - oy, max(d, 1.0))):+.1f}"
            return f"{e if not veh else (o.get('name') or e[1])}{a} seen {'-' if not isinstance(t, (int, float)) else '%.1f s ago' % (now - t)} reported {'-' if m is None else '%.1f s ago' % (now - m[3])}" + (" SHOOTER" if e == shk else "") + (f" walled {w:.1f} s more" if w > 0 else "")
        try: self.ctx.log(f"GUNFLIP bot{i} back to {say(tgt[0])} | leaves {say(old)} | arc {'full' if full else '%.0f..%.0f' % (lim[0], lim[1])} pitch {lim[2]:.1f}..{lim[3]:.1f}")
        except Exception as e_:
            self.ctx.inc("gun_flip_exc")
            if self.ctx.rn("gun_flip_exc") <= 2: self.ctx.log(f"GUNFLIP exception bot{i} {e_!r}")
    def shooter(self, i, now):
        """s8t445 GUNSHOOTER (rules at GUNSHOOT_ON): the enemy key that hit gunner i within GUN_SHOOTER_S (hits.last_hit), else None"""
        if not GUNSHOOT_ON: return None
        lh_ = (getattr(self.hits, "last_hit", None) or {}).get(i)
        if not (lh_ and len(lh_) > 3 and lh_[3] is not None and __import__("time").time() - lh_[0] < GUN_SHOOTER_S): return None   # hits.last_hit: (wall time, side, kind, shooter = bot index / 'H')
        e = lh_[3]
        if isinstance(e, tuple) or self.perc._team(e) == self.perc._team(i): return None
        return e
    def mg_post(self, i, s):
        """s8t445 MGPOST (rules at MGPOST_ON): bot i sits in a fixed gun (no drive, no plane, no ship) whose seat has exactly one weapon and it fires
        bullets (no splash) - a map MG nest whatever its vtype (EoD Tripod_DSHK is VTAAGun); cached per mount"""
        if "mgpost" in s: return s["mgpost"]
        if not MGPOST_ON: return False
        try:
            W, st = self.seat_of(i)
            if W is None or st is None: return False
            c = self.crew; nv = getattr(self.ctx, "naval", None); ws_ = st.get("weapons") or []
            r = (c.data(W).get("drive") is None and W.get("vtype") not in PLANE_VT and (nv is None or nv.role(W) is None) and len(ws_) == 1
                 and (ws_[0].get("att_splash") is None or ws_[0].get("att_splash") < 0) and (ws_[0].get("velocity") or 0.0) >= CANNON_V)
        except Exception: self.ctx.inc("gun_mgpost_exc"); return False
        s["mgpost"] = r
        if r: self.ctx.inc("gun_mgpost_mount"); (self.ctx.log(f"MGPOST bot{i} {W.get('name')}: one bullet gun ({ws_[0].get('name')}) - an MG nest, ground targets first") if self.ctx.rn("gun_mgpost_mount") <= 12 else None)
        return r
    def land_mg(self, i, s):
        """v59z48: bot i sits in a gun seat of a LAND vehicle that drives (tank / APC / jeep MG) - not a plane, boat, ship or a fixed gun.
        Cached per mount (s['lmg']). Data: crew.data(W)['drive'], vtype, naval role [D]"""
        if "lmg" in s: return s["lmg"]
        r = False
        try:
            W, st = self.seat_of(i); c = getattr(self, "crew", None); nv = getattr(self.ctx, "naval", None)
            if GUNVW_ON and W is None: return False   # s8t361 GUNVEHWAIT: not kept - the vehicle list has not caught up with the seat
            if W is not None and c is not None and not s.get("craft") and W.get("vtype") not in PLANE_VT and (nv is None or nv.role(W) is None):
                r = c.data(W).get("drive") is not None and c.role(W) is not None
        except Exception: r = False
        s["lmg"] = r; return r
    def seat_cannon(self, i, s):
        """s8t498 SEATCANNON (rule at SEATCAN_ROF): the fire weapon of the cannon seat bot i sits in, or None; kept per mount once the seat's vehicle is known"""
        if "scan" in s: return s["scan"]
        try: W, st = self.seat_of(i)
        except Exception: return None
        w = self.seat_weapon(i, s)
        if W is None: return None
        ok = bool(w) and self.land_mg(i, s) and W.get("vtype") not in SEATCAN_NOT and 0.0 < (w.get("rof") or 0.0) <= SEATCAN_ROF and (w.get("radius") or 0.0) >= SEATCAN_R and (w.get("velocity") or 0.0) > 0.0 \
            and not (w.get("prox") or 0.0) and self.dual_of(W, st) is None
        s["scan"] = w if ok else None; return s["scan"]
    def craft_mg(self, i, s):
        """s8t361 CRAFTMG (rules at CRAFTMG_ON): bot i sits in a fast non-flak gun of a landing craft / boat (CRAFTMG_VTS) -> True (kept per mount once the
        seat's vehicle is known)"""
        if "cmg" in s: return s["cmg"]
        r = False
        try:
            W, st = self.seat_of(i)
            if W is None: return False
            sh_ = self.aa_shell(i)
            r = (W.get("vtype") in CRAFTMG_VTS and bool((st or {}).get("weapons")) and self._gun_vel(i) >= CANNON_V and not (sh_ is not None and sh_[2] >= AA_SPLASH_R))
        except Exception: r = False
        s["cmg"] = r
        if r: self.ctx.inc("gun_craftmg_mount")
        return r
    def kit_seat(self, i, s):
        """s8t369 KITSEAT (rules at KITSEAT_ON): bot i sits in a gun-field seat of a known (non-plane) vehicle that matches no weapon seat of its data - he
        fires his own kit weapon -> True (kept per mount once the vehicle is known; names the gun 'kit' for GUNACC)"""
        if "kit" in s: return s["kit"]
        try: W, st = self.seat_of(i)
        except Exception: return False
        if W is None: return False
        r = st is None and W.get("vtype") not in PLANE_VT and not (s.get("w") or {}).get("weapon")
        if r and KITFIX_ON:   # s8t369 review KITFIX (rules at KITFIX_ON): no limits yet -> ask again, not kept; kit only by the vehicle data
            lim = (self.ctx.bots.get(i) or {}).get("glim")
            if not lim or len(lim) < 4: self.ctx.inc("gun_kit_nolim"); return False
            d_ = (getattr(self, "crew", None).data(W) if getattr(self, "crew", None) is not None else {}) or {}; ss_ = [q for q in (d_.get("seats") or []) if isinstance(q, dict)]
            e_ = []
            for q in ss_:
                if not q.get("weapons"): continue
                y, p = q.get("yaw") or {}, q.get("pitch") or {}   # the seat_of error (yaw 0/0 or pitch 0/0 from the DLL = matched by the other)
                er = 0.0 if abs(lim[1] - lim[0]) < 0.5 and abs(lim[3] - lim[2]) >= 0.5 else abs((y.get("min") or 0.0) - lim[0]) + abs((y.get("max") or 0.0) - lim[1])
                if abs(lim[3] - lim[2]) >= 0.5: er += abs((p.get("min") or 0.0) - lim[2]) + abs((p.get("max") or 0.0) - lim[3])
                e_.append(er)
            r = (d_.get("drive") is not None and any(not q.get("weapons") for q in ss_)) or min(e_, default=1e9) > KIT_ERR_DEG
            if not r: self.ctx.inc("gun_kit_near")
        s["kit"] = r
        if r:
            self.ctx.inc("gun_kit_mount")
            if not s.get("wname"): s["wname"] = "kit"
            if self.ctx.rn("gun_kit_mount") <= 20: self.ctx.log(f"GUNNER bot{i} {W.get('name')}: seat with gun fields, no weapon seat in the data (limits {(self.ctx.bots.get(i) or {}).get('glim')}) - kit weapon, soldiers within {KIT_MAX_M:.0f} m, settled mount only")
        return r
    def aa_vel(self, i):
        """v59j: projectile speed of the gun bot i sits in - the map gun's FireArms (guns_<mod>.json) or the seat weapons of its vehicle
        (vehicles_<mod>.json: Carrier_AA_GunBarrel 300 m/s, Browning / MG42 1000); several different -> the fastest [D] (destroyer: MG seats)"""
        s = self.st.get(i) or {}; v = (s.get("w") or {}).get("velocity")
        if v: return v
        c = getattr(self, "crew", None)
        if c is None: return 1000.0
        W, st = self.seat_of(i)   # s8t50: the bot's own seat first
        if W is None: return 1000.0
        sv = [w.get("velocity") for w in (st or {}).get("weapons") or [] if w.get("velocity")]
        if sv: return max(sv)
        seats_ = c.data(W).get("seats") or []
        vs = [w.get("velocity") for st in (seats_[1:] if len(seats_) > 1 else seats_) if isinstance(st, dict) for w in (st.get("weapons") or []) if w.get("velocity")]   # s8t50: a one-seat gun vehicle (Defgun) -> its own seat
        return max(vs) if vs else 1000.0
    def plane_state(self, v, now):
        """v59z186: an aircraft's position now and its velocity -> ((x, y, z), (vx, vy, vz)): its pilot's FLY report when fresh (< AA_REP_S), else
        the vehicle row moved on by the row's own velocity to now (at most AA_EXTRAP_MAX_S) - facts at AA_SHELL_TTL"""
        nv = getattr(self.ctx, "naval", None); air = getattr(nv, "air", None) if nv is not None else None; c = getattr(self, "crew", None)
        drv = c.driver_of(v) if (air is not None and c is not None and hasattr(c, "driver_of")) else None
        r = air.rep.get(drv) if (air is not None and drv is not None) else None
        if r and not r.get("off") and r.get("x") is not None and r.get("vx") is not None and 0.0 <= now - r.get("t", -1e9) < AA_REP_S:
            dt = now - r["t"]; V = (r["vx"], r["vy"], r["vz"]); self.ctx.inc("gun_aa_state_fly")
            return (r["x"] + V[0] * dt, r["y"] + V[1] * dt, r["z"] + V[2] * dt), V
        V = (v.get("vx") or 0.0, v.get("vy") or 0.0, v.get("vz") or 0.0); dt = min(AA_EXTRAP_MAX_S, max(0.0, now - (v.get("t") or now))); self.ctx.inc("gun_aa_state_row")
        return (v["x"] + V[0] * dt, v["y"] + V[1] * dt, v["z"] + V[2] * dt), V
    def aa_shell(self, i):
        """v59z186: the gun bot i sits in fires a flak shell -> (ttl_lo, ttl_hi or None when the life is not in AA_SHELL_TTL, splash radius), else None"""
        try: W, st = self.seat_of(i)
        except Exception: return None
        for w in ((st or {}).get("weapons") or []):
            nm = str(w.get("name") or "").lower(); r_ = float(w.get("radius") or 0.0)
            if nm in AA_SHELL_TTL: return AA_SHELL_TTL[nm] + (r_,)
            if r_ >= AA_SPLASH_R and 0.0 < float(w.get("velocity") or 0.0) <= 400.0: return (None, None, r_)
        return None
    def _plane_gate(self, i, v, p, ox, oy, oz, h0, U_, lim, full, craft_, rng, maxup):
        """s8t490 AAHOLD: may this gun take the aircraft at the led point p (no aim error in it)? The limits of _plane_target: range, height for a tank MG, the horizon, a hill in between, the gun's arc"""
        dx, dy, dz = p[0] - ox, p[1] - oy, p[2] - oz; dxz = math.hypot(dx, dz)
        if dxz < 1.0 or math.sqrt(dxz * dxz + dy * dy) > rng or (maxup is not None and v["y"] - oy > maxup): return False
        el = math.degrees(math.atan2(dy, dxz))
        if not craft_ and el < AA_MIN_UP_DEG: return False
        vn_ = getattr(getattr(self, "crew", None), "vn", None)
        if el < AA_SKY_DEG and not craft_ and vn_ is not None and not vn_.terrain_los((ox, oz), oy, (p[0], p[2]), p[1]): self.ctx.inc("gun_aa_hidden"); return False
        yt, pt = self.aim_angles(i, dx, dy, dz, h0, U_)
        return bool((full or lim[0] + ARC_PAD <= yt <= lim[1] - ARC_PAD) and lim[2] <= pt <= lim[3])
    def _plane_target(self, i, ox, oy, oz, h0, lim, now, cur=None, full=False, maxd=None, maxup=None):
        """v59j (USER s8t11: AA guns do not engage enemy planes flying overhead - the gunner only targeted soldiers): the nearest enemy
        airborne plane within the vehicle view distance and above the gun's horizon, led by its 3D velocity (successive positions) over the
        projectile flight time (gravity 0 for the carrier AA [V vehicles_bf1942.json]) -> (('v', root), yaw_t, pitch_t, dist, True) or None"""
        veh = getattr(self, "veh", None); ti = self.perc._team(i)
        if veh is None or ti is None: return None
        from . import perception as _pm
        rng = float(getattr(_pm, "VIS_VEH_M", 500.0) or 500.0); vel = self.aa_vel(i); best = None; curv = None
        U_, vs_ = self.craft_frame(i, now); craft_ = (self.st.get(i) or {}).get("craft")   # s8t55
        sh_ = self.aa_shell(i); s_ = self.st.get(i) if self.st.get(i) is not None else {}   # v59z186: flak shell -> reach + aim error
        err_ = (0.0, 0.0, 0.0)
        if sh_ is not None and sh_[2] >= AA_SPLASH_R:
            e0_ = s_.get("aa_err")
            if e0_ is None or now - e0_[0] >= AA_ERR_S: e0_ = s_["aa_err"] = (now, random.gauss(0.0, AA_ERR_M), random.gauss(0.0, AA_ERR_M), random.gauss(0.0, AA_ERR_M))
            err_ = e0_[1:]
        e2a_ = None   # v59z226 PLANE-AIM ERROR 2 (rules at AA_LEAD_SD): flak shells and map MG nests - not a gun in a plane or a craft
        if AA_ERR2 and self._plane_of(i) is None:   # v59z227: landing craft too (was 'and not craft_')
            if sh_ is not None and sh_[2] >= AA_SPLASH_R: e2a_ = AA_ANG_DEG
            elif (s_.get("w") or {}).get("kind") == "mg" and AA_MG_ANG_DEG > 0: e2a_ = AA_MG_ANG_DEG   # review: AA_MG_ANG_DEG 0 takes MG nests out of error 2 altogether
            elif AA_VMG_ANG_DEG > 0: e2a_ = AA_VMG_ANG_DEG; self.ctx.inc("gun_aa_err2_vmg")   # v59z227 (rules at AA_VMG_ANG_DEG): vehicle / boat MGs at planes
        elif AA_ERR2 and PLANEGUNERR_ON:   # s8t390 PLANEGUNERR (rules at PLANEGUNERR_ON): a gunner in a plane - the flak's error
            e2a_ = AA_ANG_DEG; self.ctx.inc("gun_aa_err_planegun")
        if AA_ERR2 and AA_ERR3 and e2a_ is not None: e2a_ *= AA_ERR3_K   # s8t386 AA ERROR 3 (rules at AA_ERR3)
        sq_ = getattr(self.ctx, "s_seq", None); pr_ = self.__dict__.get("_pr_c")   # s8t442 SAMEWORK: the aircraft once per state packet (was: every gun over all vehicles)
        if pr_ is None or sq_ is None or pr_[0] != sq_ or pr_[1] is not veh.v: pr_ = self._pr_c = (sq_, veh.v, [(v, veh.vteam(v)) for v in veh.v.values() if v.get("vtype") in PLANE_VT and v.get("y") is not None and veh.alive(v)])
        for v, vt in pr_[2]:
            if vt not in (1, 2): vt = (getattr(self.ctx, "naval", None).plane_team.get(v["root"]) if getattr(self.ctx, "naval", None) is not None else None)   # v59j: the carrier it took off from
            if vt not in (1, 2) or vt == ti: continue   # team unknown -> never shot
            r = v["root"]
            if EMPTYAIR_ON:   # s8t424 EMPTYAIR (rules at EMPTYAIR_ON)
                if not occupied(v): self.ctx.inc("gun_aa_skip_empty"); continue
                agl_ = self._agl(v)
                if agl_ is not None and agl_ < EMPTYAIR_AGL_M and (v.get("speed") or 0.0) < EMPTYAIR_V: self.ctx.inc("gun_aa_skip_ground"); continue
                if agl_ is None and v["y"] - oy < AA_AIR_M and (v.get("speed") or 0.0) < AA_AIR_V: continue
            elif v["y"] - oy < AA_AIR_M and (v.get("speed") or 0.0) < AA_AIR_V: continue
            P_, vv = self.plane_state(v, now)   # v59z186: fresh position + measured velocity (facts at AA_SHELL_TTL)
            tx, ty, tz = P_; tof = 0.0
            for _ in range(3):
                tof = math.dist((tx, ty, tz), (ox, oy, oz)) / vel; tx, ty, tz = P_[0] + (vv[0] - vs_[0]) * tof, P_[1] + (vv[1] - vs_[1]) * tof, P_[2] + (vv[2] - vs_[2]) * tof   # s8t55: relative lead (addRootSpeed [V static]; sim: rear-gun deflection misses 20-25 m -> 0)
            if sh_ is not None and sh_[1] is not None and tof > sh_[1]: self.ctx.inc("gun_aa_out_of_reach"); continue   # v59z186: the shell bursts before it gets there
            gp_ = (tx, ty, tz)   # s8t490 AAHOLD: the led point before the aim errors
            if e2a_ is not None:   # v59z226: lead + angle error, walked in (aa_err2_offset)
                o2_ = aa_err2_offset(s_, ("v", r), now, (ox, oy, oz), (tx, ty, tz), (tx - P_[0], ty - P_[1], tz - P_[2]), e2a_); tx, ty, tz = tx + o2_[0], ty + o2_[1], tz + o2_[2]; self.ctx.inc("gun_aa_err2")
            tx, ty, tz = tx + err_[0], ty + err_[1], tz + err_[2]
            if AA_ERR3 and e2a_ is not None:   # s8t386: per-shot jitter
                sj_ = math.dist((tx, ty, tz), (ox, oy, oz)) * math.tan(math.radians(AA_SHOT_DEG)); tx, ty, tz = tx + random.gauss(0.0, sj_), ty + random.gauss(0.0, sj_), tz + random.gauss(0.0, sj_); self.ctx.inc("gun_aa_err3")
            dx, dy, dz = tx - ox, ty - oy, tz - oz; dxz = math.hypot(dx, dz); d3 = math.sqrt(dxz * dxz + dy * dy)
            if AAHOLD_ON:   # s8t490 AAHOLD
                if dxz < 1.0: continue
                e = ("v", r); fresh_ = self._plane_gate(i, v, gp_, ox, oy, oz, h0, U_, lim, full, craft_, rng if maxd is None else min(rng, maxd), maxup); ah_ = s_.setdefault("aah", {})
                if fresh_: ah_[r] = now
                elif e != cur or now - ah_.get(r, -1e9) > AAHOLD_S: continue
                else: self.ctx.inc("gun_aa_hold")
                yt, pt = self.aim_angles(i, dx, dy, dz, h0, U_); cand = (d3, (e, yt, pt, d3, fresh_))
                if e == cur: curv = cand
                if best is None or d3 < best[0]: best = cand
                continue
            if d3 > (rng if maxd is None else min(rng, maxd)) or dxz < 1.0: continue
            if maxup is not None and v["y"] - oy > maxup: continue   # v59z48: tank MG - low planes only
            el = math.degrees(math.atan2(dy, dxz))
            if el < AA_MIN_UP_DEG and not craft_: continue   # s8t55: a gun in a plane / boat may shoot level or down at another plane
            vn_ = getattr(getattr(self, "crew", None), "vn", None)
            if el < AA_SKY_DEG and not craft_ and vn_ is not None and not vn_.terrain_los((ox, oz), oy, (tx, tz), ty): self.ctx.inc("gun_aa_hidden"); continue   # v59z40 (USER s8t74 pic: a Sherman's MG fired into the slope; FACT: both MG gunners held plane ('v', 0x185946F0) 231-257 m away at 5-6 deg up - over the ridge): low planes need a terrain line of sight
            yt, pt = self.aim_angles(i, dx, dy, dz, h0, U_)
            if not ((full or lim[0] + ARC_PAD <= yt <= lim[1] - ARC_PAD) and lim[2] <= pt <= lim[3]): continue
            e = ("v", r); cand = (d3, (e, yt, pt, d3, True))
            if e == cur: curv = cand
            if best is None or d3 < best[0]: best = cand
        if best and curv and best[1][0] != cur and best[0] > curv[0] - 100.0: best = curv   # [D] stay on the current plane unless another is 100 m closer
        if best: self.ctx.inc("gun_aa_target")
        return best[1] if best else None
    def indirect(self, i, s, glim):
        """v59z199: the seat's indirect-fire data (dict v, gm, radius, rof, name, el_min, el_max) when it is a mortar-like seat, else None (per mount)"""
        if "ind" in s: return s["ind"]
        r = None
        try:
            if glim and len(glim) >= 4 and -glim[3] >= IND_MIN_EL:
                W, st = self.seat_of(i)
                if GUNVW_ON and W is None: return None   # s8t361 GUNVEHWAIT: not kept - ask again when the seat's vehicle is known
                ws = [q for q in ((st or {}).get("weapons") or []) if q.get("velocity")]
                w = next((q for q in ws if q.get("fire_slot") == 8), ws[0] if ws else None)
                if w and float(w.get("radius") or 0.0) > 0.0:
                    r = dict(v=float(w["velocity"]), gm=float(w.get("gravity_mod") or 1.0), radius=float(w["radius"]), rof=float(w.get("rof") or 0.2),
                             name=w.get("name"), el_min=-glim[3], el_max=-glim[2])
                    if self._arc_seat(i, s) is not None: r["how"] = True   # s8t502 HOWITZER: FH's mortars too (area fire, rays along the arc)
            elif _how.HOWITZER_ON and glim and self._arc_seat(i, s) is not None: r = dict(self._arc_seat(i, s), how=True); r.update(el_min=r["lo"], el_max=r["hi"])
            elif _how.HOWITZER_ON and glim and s.get("arcseat_wait"): return None
            elif GUNVW_ON and s.get("ind_wait"): return None   # s8t361 GUNVEHWAIT: _ind_tilt could not decide yet (vehicle unknown) - 'not indirect' is not kept
        except Exception: r = None
        s["ind"] = r
        if r:
            from .vehicles import rocket_g
            g_ = mortarfix.arc_g(r["gm"], rocket_g(self.ctx)); self.ctx.inc("gun_ind_mount")
            self.ctx.log(f"GUNNER bot{i} INDIRECT {r['name']}: {r['v']:.0f} m/s, gravity x{r['gm']:.1f} (g {g_:.1f}), splash {r['radius']:.0f} m, elevation {r['el_min']:.0f}..{r['el_max']:.0f} deg, "
                         f"reach ~{r['v'] ** 2 / g_:.0f} m, one shell per {1.0 / max(r['rof'], 0.05):.1f} s")
        return r
    def _arc_seat(self, i, s):
        """s8t502 HOWITZER (rule at brainlib/howitzer.py): the arc-gun data of this seat (a vehicle that does not drive, the barrel standing as its data say), else
        None; kept per mount once the vehicle is known"""
        if "arcseat" in s: return s["arcseat"]
        if not _how.HOWITZER_ON: return None
        s.pop("arcseat_wait", None); c_ = getattr(self, "crew", None); W, st = self.seat_of(i)
        if W is None:
            n_ = s["arcseat_n"] = s.get("arcseat_n", 0) + 1
            if n_ < 40: s["arcseat_wait"] = True   # the vehicle list lags the mount
            else: s["arcseat"] = None
            return None
        h = _how.arc_gun(st, W.get("vtype")) if (st and c_ is not None and (c_.data(W) or {}).get("drive") is None) else None
        if h is not None and abs(s.get("tilt_now", 0.0) - _how.offset(st)) > _how.HOW_TILT_TOL:
            self.ctx.inc("gun_arc_tilt_off"); self.ctx.log(f"ARCGUN bot{i} {W.get('name')}: the barrel stands {-s.get('tilt_now', 0.0):+.0f} deg over its mount, the data say {-_how.offset(st):+.0f} - handled as before"); h = None
        s["arcseat"] = h; return h
    def _cradle(self, i, s):
        """s8t431: the seat's gun is a light flak of a half-track with the Vierling's cradle (SdKfz7: up-positive pitch data, fast shells) - kept per mount"""
        if "cradle" in s: return s["cradle"]
        if not DUAL_ON: return False
        try: W, st = self.seat_of(i)
        except Exception: return False
        if W is None or st is None: return False
        p = st.get("pitch") or {}; vs = [w.get("velocity") or 0.0 for w in st.get("weapons") or [] if isinstance(w, dict)]
        s["cradle"] = bool(W.get("vtype") == "VTLightTank" and (p.get("max") or 0.0) >= DUAL_UP_DEG and (p.get("min") or 0.0) <= 0.0 and vs and DUAL_V_MIN <= max(vs) <= DUAL_V_MAX)
        return s["cradle"]
    def _ind_tilt(self, i, s, glim, tilt):
        """s8t340 (rules at IND_TILT_ON): True when this seat is a mortar on a tilted mount - decided once per mount, before indirect() keeps its answer
        (indirect() then holds the limits moved by the tilt)"""
        if "indtilt" not in s:
            r = False
            try:
                # review s8t340: stationary guns only (a map gun, or a vehicle with no driver seat) - a gun vehicle that drives, mounted while its hull stood
                # on a 27 deg crater wall, would stay an indirect seat for the whole mount
                W_, _st = self.seat_of(i); c_ = getattr(self, "crew", None)
                if GUNVW_ON and W_ is None and "ind" not in s: s["ind_wait"] = True; return False   # s8t361 GUNVEHWAIT: not kept - the vehicle is not known yet
                s.pop("ind_wait", None)
                mob_ = W_ is not None and c_ is not None and (c_.data(W_) or {}).get("drive") is not None
                if not mob_ and "ind" not in s and glim and len(glim) >= 4 and -glim[3] < IND_MIN_EL and (-(glim[3] + tilt) >= IND_MIN_EL or self._arc_seat(i, s) is not None):
                    r = self.indirect(i, s, (glim[0], glim[1], glim[2] + tilt, glim[3] + tilt)) is not None
                    if r: self.ctx.log(f"GUNNER bot{i} mortar on a tilted mount: world minus bundle pitch {tilt:.1f} deg, bundle limits {glim[2]:.0f}..{glim[3]:.0f} -> indirect fire")
            except Exception: r = False
            s["indtilt"] = r
        return s["indtilt"]
    def _how_area(self, ti, now):
        """s8t502 HOWITZER: nothing known in reach - where enemies were in the last HOW_OLD_S (as remembered), the flags the team attacks"""
        out = [(("o", e), v[0], v[1], v[2], 0.0, 0.0, False) for e, v in (self.perc.mem.get(ti) or {}).items() if not isinstance(e, tuple) and IND_MEM_S <= now - v[3] < _how.HOW_OLD_S and v[0] is not None]
        f_ = getattr(self, "arc_flags", None)
        for c, x, y, z in (f_(ti, now) if f_ is not None else ()): out.append((("f", c), x, y, z, 0.0, 0.0, 0))
        return out
    def _how_men(self, i, ti):
        """s8t502: own men on foot (x, y, z, who) for the first metres of a low arc"""
        L = [(bj["x"], bj.get("y") or 0.0, bj["z"], f"bot{j}") for j, bj in self.ctx.bots.items() if j != i and bj.get("x") is not None and bj.get("veh") in (None, "0x00000000", "0") and self.perc._team(j) == ti]
        hm = getattr(self.perc, "hum", None)
        if hm is not None and hm.team == ti and hm.pos: L.append((hm.pos[0], hm.pos[1], hm.pos[2], "the player"))
        return L
    def _indirect_target(self, i, ox, oy, oz, h0, lim, now, s, ind, full=False, area=None):
        """v59z199: the best aim point for an indirect-fire seat -> (key, yaw_t, pitch_t, dist, True) or None (rules at IND_MIN_EL)"""
        from .vehicles import ballistic_el_high, ballistic_el, ballistic_reach, rocket_g
        kp_ = s.get("ind_keep")
        if kp_ is not None and mortarfix.MORTARFIX_ON and not full and 0.0 <= now - s.get("last_fire", -1e9) < mortarfix.HOLD_S: self.ctx.inc("gun_ind_hold"); return kp_   # s8t500: the shell leaves up to 1.25 s after the trigger
        pc = self.perc; ti = pc._team(i)
        if ti not in (1, 2): return None
        g = mortarfix.arc_g(ind["gm"], rocket_g(self.ctx)); v = ind["v"]; R = ind["radius"]; cur = s.get("tgt")   # s8t502: one gravity for arcs (facts at mortarfix.G_WORLD_ARC)
        if GUNWG_ON:   # s8t447 GUNWG
            from .vehicles import weapon_g as _wg; g = _wg(self.ctx, "gun " + str((s.get("w") or {}).get("weapon") or s.get("wname") or "?"), g)
        pts = []   # (key, x, y, z, vx, vz, is_vehicle)
        seen_keys = set()
        sa_ = pc.seen_all.get(i) or {}
        for e, t in list(sa_.items()) + [(e, vv[3]) for e, vv in (pc.mem.get(ti) or {}).items() if not isinstance(e, tuple)]:
            if e in seen_keys or now - t >= IND_MEM_S: continue
            seen_keys.add(e); o = pc._obj(e)
            if not o or o.get("x") is None: continue
            if getattr(self, "crew", None) is not None and self.crew.plane_crew(e): continue
            tv = self.tvel(i, e, o, now) or (0.0, 0.0)
            m_ = (pc.mem.get(ti) or {}).get(e) if _ar.ARTYSEEN_ON and now - max(t, sa_.get(e, -1e9)) > _ar.ARTY_SEEN_S else None
            if m_ is not None and now - m_[3] > _ar.ARTY_SEEN_S: pts.append((e, m_[0], m_[1] if m_[1] is not None else oy, m_[2], 0.0, 0.0, False)); self.ctx.inc("gun_ind_lastseen"); continue   # s8t507 ARTYSEEN (rules at artyrule.py)
            pts.append((e, o["x"], o.get("y") or oy, o["z"], tv[0], tv[1], False))
        veh = getattr(self, "veh", None)
        if veh is not None:
            pr_ = getattr(getattr(getattr(self, "crew", None), "tpos", None), "prep", None); bar_ = pr_.targets(ti, now) if pr_ is not None and not full and area is None else ()   # s8t509 ARTYPREP: a tank waits for these guns to fall silent
            for vv in veh.known_for(ti, now) + veh.seen_by(i, ti, now, 1.0) + [veh.v[r_] for r_ in bar_ if r_ in veh.v]:
                if not occupied(vv) or vv.get("vtype") in PLANE_VT or veh.vteam(vv) in (None, ti) or vv.get("x") is None: continue
                k_ = ("v", vv["root"])
                if k_ in seen_keys: continue
                cr_ = list(vv.get("crew") or []) + list(vv.get("pcrew") or []); seen_keys.add(k_)
                kv_ = (veh.known.get(ti) or {}).get(vv["root"]) if _ar.ARTYSEEN_ON and not veh.sees(i, vv["root"], now, _ar.ARTY_SEEN_S) else None
                if kv_ is not None and now - kv_[0] > _ar.ARTY_SEEN_S: vv = dict(vv, x=kv_[1], y=kv_[2], z=kv_[3], vx=0.0, vz=0.0); self.ctx.inc("gun_ind_lastseen")   # s8t507 ARTYSEEN
                pts.append((k_, vv["x"], vv.get("y") or oy, vv["z"], vv.get("vx", 0.0), vv.get("vz", 0.0), IND_VEH_SCORE + (len(cr_) if isinstance(cr_, (list, tuple, set, dict)) else 1) + (4 if vv["root"] in bar_ else 0)))   # 4 = artyprep.PREP_SCORE
        how = bool(ind.get("how")) and not full; wb_ = (s.get("wallblk") or {}) if how else {}; men_ = None   # s8t502 HOWITZER
        if area is not None: pts = [(p[0], p[1], p[2] if p[2] is not None else oy) + tuple(p[3:]) for p in area]
        if not pts and not how: return None
        fb_ = []
        if how:   # the rules of the crews' artillery (crew.arty_gunner): not the men spawning in a base nobody can take, but where the player / a squad asked for fire
            f_ = getattr(getattr(self, "crew", None), "foe_bases", None); fb_ = f_(ti, now) if f_ is not None else []; rq_ = (self.ctx.__dict__.get("arty_req") or {}).get(ti)
            if rq_ and now - rq_[2] < _how.HOW_REQ_S:
                fb_ = [h for h in fb_ if math.hypot(h[0] - rq_[0], h[1] - rq_[1]) >= h[2] + 60.0]; hf_ = getattr(self, "arc_h", None); y_ = hf_(rq_[0], rq_[1]) if hf_ is not None else None
                if area is None: pts.append((("r", round(rq_[2])), rq_[0], oy if y_ is None else y_, rq_[1], 0.0, 0.0, _how.HOW_REQ_SCORE))
        el_a, el_b = (-lim[3], -lim[2]) if how else (ind["el_min"], ind["el_max"])   # how: the barrel's limits as it stands now (the ground's slope in them)
        fr = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if j != i and bj.get("x") is not None and pc._team(j) == ti]
        hm = getattr(pc, "hum", None)
        if hm is not None and hm.team == ti and hm.pos: fr.append((hm.pos[0], hm.pos[2]))
        foes = [(p[1], p[3]) for p in pts if p[6] is False]
        sg_ = s.get("ind_stay") if IND_STAY_ON and area is None and not full else None; more_ = IND_SWITCH   # s8t509 STAYGUN
        if sg_ is not None and (now > sg_[1] or sg_[2] >= IND_STAY_N): sg_ = None
        if sg_ is not None: cur = sg_[0]; more_ = IND_STAY_MORE
        best = None; curv = None; yo_ = None   # yo_: s8t333 the best aim point outside the yaw arc only (the driver may turn the hull for it)
        zr_, zl_ = s.setdefault("ind_z", (random.gauss(0.0, 1.0), random.gauss(0.0, 1.0)))   # v59z207: this shell's error draw (new after each shell)
        il_ = s.get("ind_last"); aims = {}; mk_, my_ = mortarfix.fix(self.ctx, ind.get("name")); eo_, up_, on_ = mortarfix.launch_fix(self.ctx, ind.get("name")); org_ = (ox, oy, oz); oy += up_   # s8t500 MORTARFIX, s8t502 the launch angle and the muzzle's place
        for e, tx, ty, tz, tvx, tvz, isv in pts:
            d0 = math.hypot(tx - ox, tz - oz)
            if d0 < IND_MIN_M or not ballistic_reach(d0, ty - oy, v, g * 0.9): continue
            if wb_.get(e, 0.0) > now: self.ctx.inc("gun_arc_skip"); continue   # s8t502: something stands in this arc
            if fb_ and any(math.hypot(tx - h[0], tz - h[1]) < h[2] for h in fb_): self.ctx.inc("gun_arc_base_skip"); continue
            el0 = ballistic_el_high(d0, ty - oy, v, g) or 60.0
            if how and el0 > el_b: el0 = max(0.5, ballistic_el(d0, ty - oy, v, g))   # the low arc: a shorter flight
            tof = 2.0 * v * math.sin(math.radians(el0)) / g
            cap = IND_LEAD_MAX_VEH if isv else IND_LEAD_MAX_SOLDIER
            lx_, lz_ = tvx * tof, tvz * tof; ln_ = math.hypot(lx_, lz_)
            if IND_LEAD_SKIP and not isv and ln_ > cap + 0.5 * R and sum(1 for fx, fz in foes if math.hypot(fx - tx, fz - tz) < R * IND_CLUSTER_F) < 2:
                self.ctx.inc("gun_ind_lead_skip"); continue   # s8t335 (rule at IND_LEAD_SKIP)
            if ln_ > cap: lx_, lz_ = lx_ * cap / ln_, lz_ * cap / ln_
            ax, az = tx + lx_, tz + lz_; d_t = math.hypot(ax - ox, az - oz)
            if d_t < IND_MIN_M: continue
            # v59z207 MORTAR AIM ERROR (rules at IND_ERR_RANGE_F): the shell is aimed at the point + the error, walking in on repeat shells at one spot
            kc_ = max(IND_ERR_MIN_K, il_[3] * IND_BRACKET_K) if (il_ and now - il_[2] < IND_BRACKET_S and math.hypot(ax - il_[0], az - il_[1]) < IND_BRACKET_M) else 1.0
            ux_, uz_ = (ax - ox) / d_t, (az - oz) / d_t; er_, el_ = zr_ * IND_ERR_RANGE_F * d_t * kc_, zl_ * IND_ERR_LAT_F * d_t * kc_
            sx_, sz_ = ax + ux_ * er_ + uz_ * el_, az + uz_ * er_ - ux_ * el_   # el_ > 0 = right of the line of fire (+x is right when facing +z)
            dx, dz = sx_ - ox, sz_ - oz; d = math.hypot(dx, dz)
            if d < IND_MIN_M: continue
            el = None; dm_ = max(1.0, d - on_) / mk_   # s8t500 MORTARFIX: solved for the distance that lands at d
            for cand in (ballistic_el_high(dm_, ty - oy, v, g), ballistic_el(dm_, ty - oy, v, g) if ballistic_reach(dm_, ty - oy, v, g) else None):
                if cand is not None and el_a + 0.5 <= cand <= el_b - 0.5: el = cand; break
            if el is None: self.ctx.inc("gun_ind_out_of_arc"); continue
            yt = wrap(math.degrees(math.atan2(dx, dz)) - h0 - my_); pt = eo_ - el   # el = how the shell is to leave
            if not ((full or lim[0] + ARC_PAD <= yt <= lim[1] - ARC_PAD) and lim[2] <= pt <= lim[3]):
                if MORT_ON and not full and lim[2] <= pt <= lim[3]:   # s8t333: outside the yaw arc only
                    k0_ = (-(sum(1 for fx, fz in foes if math.hypot(fx - ax, fz - az) < R * IND_CLUSTER_F) + (isv or 0)), d_t)
                    if yo_ is None or k0_ < yo_[0]: yo_ = (k0_, wrap(yt - 0.5 * (lim[0] + lim[1])), d_t)
                continue
            pad_ = R + IND_FRIEND_M + (min(10.0, 1.5 * tof) if how else 0.0)   # s8t502: his own men walk on while it flies
            if any(math.hypot(fx - ax, fz - az) < pad_ or math.hypot(fx - sx_, fz - sz_) < pad_ for fx, fz in fr): self.ctx.inc("gun_ind_friend_near"); continue
            if how and el < 40.0:
                if men_ is None: men_ = self._how_men(i, ti)
                who_ = _how.lane_block(ox, oy, oz, h0 + yt, el, v, g, men_)
                if who_ is not None: self.ctx.inc("gun_arc_lane_hold"); continue
            sc = sum(1 for fx, fz in foes if math.hypot(fx - ax, fz - az) < R * IND_CLUSTER_F) + (isv or 0)   # a vehicle: IND_VEH_SCORE + the men in it
            cand_ = ((-sc, d_t), (e, yt, pt, d, True)); aims[e] = (ax, az, kc_, er_, el_, (sx_, ty, sz_, dm_, g, org_))
            if e == cur: curv = cand_
            if best is None or cand_[0] < best[0]: best = cand_
        if best is None and how and area is None:   # s8t502: nobody known in reach
            a_ = self._how_area(ti, now)
            if a_:
                t_ = self._indirect_target(i, *org_, h0, lim, now, s, ind, full, area=a_)
                if t_ is not None: self.ctx.inc("gun_arc_area")
                return t_
        if sg_ is not None and best and best[1][0] != cur: self.ctx.inc("gun_stay_kept" if curv and -best[0][0] < -curv[0][0] + more_ else "gun_stay_better" if curv else "gun_stay_blocked" if any(p[0] == cur for p in pts) else "gun_stay_gone")
        if best and curv and best[1][0] != cur and -best[0][0] < -curv[0][0] + more_: best = curv   # keep the current aim point unless clearly better
        if best: self.ctx.inc("gun_ind_target"); s["ind_score"] = -best[0][0]; s["ind_aimsel"] = a5_ = aims.get(best[1][0]); s["ind_aimpt"] = a5_[5] if a5_ else None
        s["ind_keep"] = best[1] if best else None
        s["ind_yaw_out"] = (yo_[1], now, yo_[2]) if (yo_ is not None and not best) else None
        return best[1] if best else None
    def _mort_pub(self, i, s, h0, lim, tgt, now):
        """s8t333 (rule at soloswap MORT_ON): a mortar seat of a land vehicle -> its mount heading over the hull (ind_mount, per vehicle type), 'the mortar
        has a target' (crew vstate ind_tgt_t) and the hull bearing that brings a target outside the yaw arc into it (gun_want_hd / ind_want_t)"""
        cr = getattr(self, "crew", None)
        if cr is None: return
        W = cr.vehicle_of_bot(i)
        if W is None or not W.get("mobile") or cr.role(W) not in ("apc", "tank", "td", "jeep"): return
        fz_ = W.get("fz"); hull = math.degrees(math.atan2(W.get("fx") or 0.0, 1.0 if fz_ is None else fz_)); n = (W.get("name") or "").lower()
        mo = self.__dict__.setdefault("ind_mount", {}); old = mo.get(n)
        if (old is None or now - old[3] > 5.0) and (W.get("speed") or 0.0) < 0.5:   # review [13]: only from a standing hull (the list's fx / fz lag a turning one)
            mo[n] = (wrap(h0 - hull), 0.5 * (lim[0] + lim[1]), 0.5 * (lim[1] - lim[0]), now)
            if old is None: self.ctx.inc("gun_ind_mount_learn"); self.ctx.log(f"GUNNER bot{i} MORTARMOUNT {W.get('name')}: mount heading {mo[n][0]:+.0f} deg over the hull, yaw arc {lim[0]:.0f}..{lim[1]:.0f}")
        stv = cr.vstate(W)
        if tgt is not None: stv["ind_tgt_t"] = now
        yo = s.get("ind_yaw_out")
        if tgt is None and yo is not None and now - yo[1] < 0.5:
            stv["gun_want_hd"] = wrap(hull + yo[0]); stv["gun_want_t"] = now; stv["ind_want_t"] = now; self.ctx.inc("gun_ind_hull_turn")
    def _ind_stay(self, s, e, now):
        """s8t509 STAYGUN: a shell left for target e - a standing gun / vehicle stays the target while its crew serves it"""
        if not (IND_STAY_ON and isinstance(e, tuple) and len(e) == 2 and e[0] == "v"): s.pop("ind_stay", None); return
        v = (getattr(getattr(self, "veh", None), "v", None) or {}).get(e[1]) or {}; o = s.get("ind_stay")
        if (v.get("speed") or 0.0) > IND_STAY_V: s.pop("ind_stay", None); return
        s["ind_stay"] = (e, now + IND_STAY_S, o[2] + 1 if o is not None and o[0] == e and now <= o[1] else 1); self.ctx.inc("gun_stay_shot")
    def _ind_fired(self, s, now):
        """v59z207: a shell left - its aim point / error scale become the 'last shell' for walking in; the next shell gets a new error draw"""
        a_ = s.get("ind_aimsel")
        if a_: s["ind_last"] = (a_[0], a_[1], now, a_[2])
        s["ind_z"] = (random.gauss(0.0, 1.0), random.gauss(0.0, 1.0))
    def _ship_gun(self, i):
        """v59z16: bot i sits in a gun of a destroyer / battleship (the carrier's AA batteries stay AA)"""
        nv = getattr(self.ctx, "naval", None); c = getattr(self, "crew", None)
        if nv is None or c is None: return False
        W = c.vehicle_of_bot(i)
        return bool(W) and nv.role(W) in ("destroyer", "battleship")
    def _ship_target(self, i, ox, oy, oz, h0, lim, now, cur=None, full=False, coast=False):
        """v59z16: the nearest enemy ship within SHIP_GUN_M, led by its velocity over the flight time, low-arc ballistic elevation (gravity x 1 -
        the ship guns' gravity modifier is not in the data [U]) -> (('v', root), yaw_t, pitch_t, dist, True) or None"""
        nv = getattr(self.ctx, "naval", None); ti = self.perc._team(i)
        if nv is None or ti not in (1, 2): return None
        from .vehicles import ballistic_el, rocket_g
        vel = self.aa_vel(i); best = None
        if vel >= 600.0: return None   # the deck MGs (1000 m/s) keep their soldier targets [D]
        rng0 = COAST_GUN_M if coast else SHIP_GUN_M; cands = list(nv.team_ships(ti, now, True))
        from . import perception as _pm_; rng = _pm_.view_cap(rng0)   # s8t364 FOGCAP (rules at perception.FOGCAP_ON): no ship / craft beyond the map view distance
        if coast and getattr(self, "veh", None) is not None:   # s8t50: a coastal gun also takes enemy landing craft (crewed by the enemy team)
            cands += [v for v in self.veh.v.values() if v.get("vtype") == "VTLcvp" and self.veh.alive(v) and self.veh.vteam(v) in (1, 2) and self.veh.vteam(v) != ti]
        for S in cands:
            tx, ty, tz = S["x"], S["y"] + (1.0 if S.get("vtype") == "VTLcvp" else 4.0), S["z"]   # s8t50: a landing craft sits low
            for _ in range(2):
                tof = math.dist((tx, ty, tz), (ox, oy, oz)) / vel; tx, tz = S["x"] + S.get("vx", 0.0) * tof, S["z"] + S.get("vz", 0.0) * tof
            dx, dy, dz = tx - ox, ty - oy, tz - oz; dxz = math.hypot(dx, dz)
            if dxz > rng or dxz < 5.0:
                if rng < dxz <= rng0: self.ctx.inc("gun_fogcap_skip")
                continue
            el = ballistic_el(dxz, dy, vel, rocket_g(self.ctx))   # s8t52 (USER s8t51: coastal guns aim too low): the MEASURED world gravity (rocket drops, ~14 m/s2 - vehicles.ROCKET_G_SEED), not 9.81
            yt = wrap(math.degrees(math.atan2(dx, dz)) - h0); pt = -el
            if not ((full or lim[0] + ARC_PAD <= yt <= lim[1] - ARC_PAD) and lim[2] <= pt <= lim[3]): continue
            e = ("v", S["root"])
            if best is None or dxz < best[0]: best = (dxz, (e, yt, pt, dxz, True))
        if best: self.ctx.inc("gun_ship_target")
        return best[1] if best else None
    def launch_pitch(self, s):
        """v59z128 (USER Hellendoorn: emplacement MGs aim too high. FACTS [V log ROCKETLAUNCH, gunner rounds]: launch pitch minus the gun reading
        median +0.38 deg Stationary_Browning (19), +0.37 Stationary_mg42 (10); coax +0.38-0.40 - the crews already correct by launch_off): degrees
        the gunner weapon's rounds leave ABOVE the gun's world elevation - median of the last 15 measured (rounds.py), 0 until GUN_LOFF_MIN_N"""
        # v59z132 (USER 2026-11-18, LD_Omaha_Day1: 'bot MG 42 emplacements seem to not be able to hit me ... I stand still in the open and every
        # single shot misses'). FACTS [V log 005307 ROCKETLAUNCH]: this map's MG42 emplacement rounds left 0.26-0.33 deg BELOW the gun (7 of 7),
        # Hellendoorn's +0.31..+0.49 ABOVE (10 of 12) - the offset is the gun's own (mount), not the weapon's; the shared per-weapon median
        # (mixed guns) aimed the Omaha guns ~0.07 deg low instead of 0.3 high -> 0.4 deg low = 2.7 m short at the player's 390 m, 1.6 m at
        # 230 m; [V replay] the replay's fire rows hold the GUN's direction (one gun: -3.90 deg on every round, the launch read -4.16), whose
        # line crossed the player's body for 191 of 506 rounds - none hurt him (hp unchanged from t 140 to the end). Samples were taken only at
        # soldiers within GUNIMP_M 60 m, so the long-range guns had none of their own. NOW: offsets per gun (gkey) after GUN_LOFF_INST_N
        # samples, the weapon's median before that; samples at any range (GUNIMP_S apart)
        LO = self.ctx.__dict__.get("launch_off") or {}; wn_ = "gun " + str((s.get("w") or {}).get("weapon") or s.get("wname") or "?")
        lo = LO.get(wn_ + " @" + s["gkey"]) or [] if s.get("gkey") else []
        if len(lo) < GUN_LOFF_INST_N and s.get("okey"): lo = max(lo, LO.get(s["okey"]) or [], key=len)   # review s8t340: its samples under the old name
        own_ = len(lo) >= GUN_LOFF_INST_N
        if not own_:
            lo = LO.get(wn_) or []
            if len(lo) < GUN_LOFF_MIN_N: return 0.0
        ps = sorted(a for a, _ in lo); v = ps[len(ps) // 2]
        if own_ and not s.get("loff_logged"):
            s["loff_logged"] = True; self.ctx.inc("gun_loff_own")
            self.ctx.log(f"GUNLOFF {wn_} @{s['gkey']}: this gun's rounds leave {v:+.2f} deg vs the gun (median of {len(ps)}; weapon median {sorted(a for a, _ in (LO.get(wn_) or [(0.0, 0)]))[len(LO.get(wn_) or [0]) // 2]:+.2f})")
        bk_ = s.get("bigloff_v")   # s8t447 LOFFKEEP: a large offset once agreed stays while the median holds within GUN_LOFF_KEEP_DEG of it
        if LOFFKEEP_ON and bk_ is not None and GUN_LOFF_MAX_DEG < abs(v) <= GUN_LOFF_BIG_MAX_DEG and abs(v - bk_) <= GUN_LOFF_KEEP_DEG:
            self.ctx.inc("gun_loff_kept"); return v
        if BIGLOFF_ON and GUN_LOFF_MAX_DEG < abs(v) <= GUN_LOFF_BIG_MAX_DEG and len(ps) >= GUN_LOFF_MIN_N and ps[(3 * len(ps)) // 4] - ps[len(ps) // 4] <= GUN_LOFF_TIGHT_DEG:   # s8t443 BIGLOFF
            s["bigloff_v"] = v
            if not s.get("bigloff_logged"):
                s["bigloff_logged"] = True; self.ctx.inc("gun_loff_big")
                self.ctx.log(f"GUNLOFF {wn_} @{s.get('gkey')}: a large launch offset {v:+.2f} deg that all {len(ps)} samples agree on (middle half {ps[len(ps) // 4]:+.2f}..{ps[(3 * len(ps)) // 4]:+.2f}) - aimed out")
            return v
        return v if abs(v) <= GUN_LOFF_MAX_DEG else 0.0
    def launch_yaw(self, s):
        """v59z134: degrees the weapon's rounds leave to the RIGHT (+) of the gun's world yaw - this gun's own median after GUN_LOFF_INST_N
        settled samples (rounds.py 'launch_yaw'), the weapon's median after GUN_LOFF_MIN_N, else 0"""
        LY = self.ctx.__dict__.get("launch_yaw") or {}; wn_ = "gun " + str((s.get("w") or {}).get("weapon") or s.get("wname") or "?")
        ly_ = LY.get(wn_ + " @" + s["gkey"]) or [] if s.get("gkey") else []
        if len(ly_) < GUN_LOFF_INST_N and s.get("okey"): ly_ = max(ly_, LY.get(s["okey"]) or [], key=len)   # review s8t340: its samples under the old name
        if len(ly_) < GUN_LOFF_INST_N:
            ly_ = LY.get(wn_) or []
            if len(ly_) < GUN_LOFF_MIN_N: return 0.0
        v = sorted(ly_)[len(ly_) // 2]
        if len(ly_) >= GUN_LOFF_INST_N and s.get("gkey") and ly_ is LY.get(wn_ + " @" + s["gkey"]) and not s.get("lyaw_logged"):
            s["lyaw_logged"] = True; self.ctx.inc("gun_lyaw_own"); self.ctx.log(f"GUNLYAW {wn_} @{s['gkey']}: this gun's rounds leave {v:+.2f} deg {'right' if v > 0 else 'left'} of the gun (median of {len(ly_)})")
        return v if abs(v) <= GUN_LOFF_MAX_DEG else 0.0
    def tvel(self, i, e, o, now):
        """v53q: target ground velocity (vx, vz) m/s, smoothed over successive positions (per gunner, per target); None until known"""
        tvs = self.__dict__.setdefault("_tv", {}).setdefault(i, {}); p = tvs.get(e)
        if p is None or now - p[2] > 1.0: tvs[e] = (o["x"], o["z"], now, None); return None
        dt = now - p[2]
        if dt < 0.03: return p[3]
        vx, vz = (o["x"] - p[0]) / dt, (o["z"] - p[1]) / dt
        if math.hypot(vx, vz) > 15.0: vx, vz = (p[3] or (0.0, 0.0))   # teleport / respawn / bad sample
        if p[3] is not None: vx, vz = 0.6 * p[3][0] + 0.4 * vx, 0.6 * p[3][1] + 0.4 * vz
        tvs[e] = (o["x"], o["z"], now, (vx, vz)); return (vx, vz)
    def step(self, i, b, now):
        """one tick for a mounted bot -> None (stay) or a reason string (leave)."""
        s = self.st.get(i)
        if s is None: self.mount(i, b, now); s = self.st[i]
        g, gy, gp, lim = b.get("gun"), b.get("gyaw"), b.get("gpitch"), b.get("glim")
        if g is None or gy is None or gp is None or lim is None: return "no gun fields"
        pf_ = False                   # v59z128: True when gp below already is the world elevation of the gun direction
        if abs(lim[3] - lim[2]) < 0.5:   # v53d (USER s7t2: bots on the stationary Brownings never fire). FACT (Objects.rfa): Stationary_Browning's YAW bundle
            # StationaryBrowningPoint also has setInputToPitch 5 (MG42's has not) -> DLL v101 takes it as the pitch bundle: B 34 pitch = 0 and
            # B 37/38 pitch limits = 0/0, so no enemy is ever 'inside' the arc. Then the pitch range comes from the gun template's bundle that
            # has one (guns_<mod>.json: StationaryBrowningRotation -70..+30) and the raw pitch from the gun direction (B 30-32, the gun object):
            # raw = -elevation (stationary MG: -70 = UP, t98f) [V convention, Stalingrad MG42].
            bl = [bd for bd in ((s["w"] or {}).get("bundles") or []) if abs(bd["max"][1] - bd["min"][1]) > 0.5]
            src_ = "gun template"
            if not bl:   # v59z123 (USER Hellendoorn: 'LVT MGs were not firing'. FACT [V log + XPack2 Objects.rfa]: LVT4 gunners got DLL limits (-90, 20, 0, 0) -
                # the yaw bundle SideLeftBrowning has setInputToPitch 5 with pitch 0/0, the child WaterBuffalo_Browning_console pitches -45..+20; a vehicle
                # seat has no map-gun template, so no target was ever inside the arc): the seat's pitch range from vehicles_<mod>.json (extractor fixed) [D]
                _w, st_ = self.seat_of(i); sp_ = (st_ or {}).get("pitch") or {}
                if abs((sp_.get("max") or 0.0) - (sp_.get("min") or 0.0)) >= 0.5: bl = [{"min": [0.0, sp_["min"], 0.0], "max": [0.0, sp_["max"], 0.0]}]; src_ = "seat data " + str(sp_.get("bundle"))
            if bl:
                lim = (lim[0], lim[1], bl[0]["min"][1], bl[0]["max"][1]); gp = -math.degrees(math.asin(max(-1.0, min(1.0, g[1])))); pf_ = True
                if not s.get("pfix"): s["pfix"] = True; self.ctx.inc("gun_pitch_fix"); self.ctx.log(f"GUNNER bot{i} pitch from the gun direction (B pitch limits 0/0 - yaw bundle has input 5): limits {lim[2]:.0f}..{lim[3]:.0f} ({src_})")
            else: self.ctx.inc("gun_pitch_none")
        dual_ = self.dual_gun(i, s)   # s8t431 DUALFLAK (rules at DUAL_ON)
        sg = b.get("gsign", 1); gpr = gp                      # v51a: raw pitch angle (input 5 drives it); gp below = 'down positive' convention
        if PUP_ON and not pf_:   # s8t332: an up-positive cannon (see PUP_ON); decided once per mount
            if "pup" not in s:
                try: s["pup"] = bool(sg == 1 and lim[3] >= 45.0 and lim[3] > abs(lim[2]) and (dual_ or self.gun_kind(i) == "coast"))
                except Exception: s["pup"] = False
                if s["pup"]: self.ctx.inc("gun_pitch_up"); self.ctx.log(f"GUNNER bot{i} pitch limits {lim[2]:.0f}..{lim[3]:.0f} on a cannon - positive = up (sign -1) [U]")
            if s["pup"]: sg = -1
        full = abs(lim[1] - lim[0]) < 0.5 or lim[1] - lim[0] >= 359.0   # v51a (pt2 tank MG holder: min = max = 0, yaw -180..180) -> 360 deg
        if sg < 0: gp = -gp; lim = (lim[0], lim[1], -lim[3], -lim[2])   # v51a: tank MG42 sits reversed (setRotation 180) on its console: console +45 = gun UP
        if GUNMOUNT_ON and sg > 0 and not pf_:   # s8t468 GUNMOUNT (rules at tools/vehcrew.fire_mount): the barrel's own turn on the mount
            mt_ = s.get("mount")
            if mt_ is None:
                try:
                    _w, st_m = self.seat_of(i); mt_ = float(((st_m or {}).get("pitch") or {}).get("mount") or 0.0)
                    if mt_ and max([float(w.get("velocity") or 0.0) for w in ((st_m or {}).get("weapons") or []) if isinstance(w, dict)] or [0.0]) < GUNMOUNT_V_MIN:
                        mt_ = 0.0; self.ctx.inc("gun_mount_data_slow")   # mortars / rocket rails keep the s8t340 tilt + s8t447 launch-offset rules (verified there)
                except Exception: mt_ = 0.0; self.ctx.inc("gun_mount_data_exc")
                s["mount"] = mt_
                if mt_: self.ctx.inc("gun_mount_data"); self.ctx.log(f"GUNMOUNT bot{i} {((self.crew.vehicle_of_bot(i) or {}).get('name')) if getattr(self, 'crew', None) else '?'}: the barrel sits {abs(mt_):.1f} deg {'UP' if mt_ < 0 else 'DOWN'} on its mount (data) - barrel pitch = mount reading {mt_:+.1f}, limits {lim[2] + mt_:.0f}..{lim[3] + mt_:.0f}")
            if mt_: gp = gp + mt_; lim = (lim[0], lim[1], lim[2] + mt_, lim[3] + mt_)
        arc_ = self._safe_arc(i)
        if arc_ is not None: lim = (-arc_, arc_, lim[2], lim[3]); full = False   # v59z185: a plane gun with a safe arc takes targets inside it only (facts at PLANE_GUN_ARC)
        try: bx, by_, bz = (float(v) for v in b["bpos"])
        except (TypeError, ValueError): return "no body position"
        dt = now - s["prev"][2] if s["prev"] else 0.0
        if s["prev"] and dt > 0:                              # online rate adaptation (measured yaw / pitch change per unit input)
            py, pp, _, plx, ply = s["prev"]
            if 0.2 <= abs(plx) <= 1.0: o_ = wrap(gy - py) / dt / plx; s["rx"] = 0.8 * s["rx"] + 0.2 * o_ if 10.0 < o_ < 400.0 else s["rx"]
            if 0.2 <= abs(ply) <= 1.0: o_ = (gp - pp) / dt / ply; s["ry"] = 0.8 * s["ry"] + 0.2 * o_ if 10.0 < o_ < 400.0 else s["ry"]
        s["_ggp"] = (g, gy, gp)   # s8t55: gun direction + bundle angles (down-positive pitch) for aim_angles
        if s.get("selfhit") is not None: self._self_learn(i, s, now)   # v59z184: a round of this gun stopped at its own plane (on_impact)
        # v59z128 WORLD PITCH ON A TILTED MOUNT (USER Hellendoorn 14:25: 'MG's (both tank and emplacement's) seem to be aiming too high'. FACTS [V replay
        # 20261117-142501 + log]: PanzerIV top-MG rounds left +2.4 deg above the line to the target's chest at 30 m and at 60+ m, Sherman top MG +0.66,
        # coax and soldiers ~0; the rounds follow the gun's world direction B 30-32 (replay shot dy vs logged gunY, same second: PanzerIV 618 shots
        # +0.17 deg, Sherman 205 -0.12); but the pitch the controller compared with the target was the BUNDLE pitch (B 34, relative to the hull):
        # bundle minus world differed by > 3 deg in 44 % of PanzerIV top-MG samples (firing p10 -10.4 deg = 10 deg high), 34 % Sherman, 45-50 %
        # Schwimmwagen / R75, 0 % emplacements): the target pitch is a world angle (aim_angles, level rule), so the error and the arc test use the
        # gun's world elevation; the bundle's pitch limits move by the same tilt. Planes (mount frame, U given) keep the s8t55 rule [D]
        gpc_ = gp
        if not pf_ and self.craft_frame(i, now)[0] is None:
            tilt_ = -math.degrees(math.asin(max(-1.0, min(1.0, g[1])))) - gp; s["tilt_now"] = tilt_
            if abs(tilt_) <= (DUAL_TILT_DEG if (dual_ or self._cradle(i, s)) else TILT_MAX_DEG):   # s8t431: barrels set 24 deg up in their cradle
                gpc_ = gp + tilt_; lim = (lim[0], lim[1], lim[2] + tilt_, lim[3] + tilt_)
                if abs(tilt_) > 3.0: self.ctx.inc("gun_tilt_fix")
            elif IND_TILT_ON and sg == 1 and abs(tilt_) <= IND_TILT_MAX_DEG and self._ind_tilt(i, s, b.get("glim"), tilt_):   # s8t340 (rules at IND_TILT_ON)
                gpc_ = gp + tilt_; lim = (lim[0], lim[1], lim[2] + tilt_, lim[3] + tilt_); self.ctx.inc("gun_ind_tilt")
            else: self.ctx.inc("gun_tilt_skip")
        h0 = math.degrees(math.atan2(g[0], g[2])) - gy        # heading of the gun's yaw 0
        self.ctx.bots[i]["hd"] = math.degrees(math.atan2(g[0], g[2]))   # perception looks along the gun
        ox, oy, oz = bx, by_ + EYE_UP, bz
        if b.get("gpos"): ox, oy, oz = b["gpos"]   # v53r (USER 2026-11-01: MGs aim too high, miss stationary targets): the gun's own position (DLL v102q), not seat + EYE_UP
        if GUNMUZZLE_ON:   # s8t446 GUNMUZZLE: the pivot for the round hook, then aim from where the rounds start
            s["gpos3"] = (ox, oy, oz); s["gpos3_t"] = __import__("time").time()
            if s.get("mzk") is None: s["mzk"] = self._mz_key(i, b)
            mz_ = self.mz_up(s)
            if mz_: oy += mz_; self.ctx.inc("gun_mz_aim")
        self.__dict__["_now"] = now; s["gpos"] = (ox, oz)   # s8t361 GUNSELFBLOCK: the clock / gun position on_impact (_sb_learn) uses
        kind = s.get("kind", "?")
        if kind == "?":
            kind = self.gun_kind(i)   # s8t50 (per mount)
            if not (GUNVW_ON and kind is None and self.seat_of(i)[0] is None): s["kind"] = kind   # s8t361 GUNVEHWAIT: an unknown vehicle's 'None' is not kept
        if GUNROF_ON and "sw" not in s: self.seat_weapon(i, s)   # s8t361 GUNROF: the seat weapon (names) as soon as the vehicle is known
        if s.get("mlog") and (s.get("wname") or now - s["t0"] >= GUN_MLOG_WAIT_S): self._mount_log(i)   # s8t361 GUNROF: the deferred 'mounted gun' line
        ind_ = self.indirect(i, s, b.get("glim"))   # v59z199: a mortar-like seat (IND_MIN_EL) - indirect fire, one shell per reload
        if ind_ and not s.get("ind_set"):
            s["ind_set"] = True; s["at"] = True; s["w"] = dict(s["w"] or {}); s["w"]["roundOfFire"] = ind_["rof"]
            if ind_.get("how"): s["w"].update(velocity=ind_["v"], gravityModifier=ind_["gm"])   # s8t502: _arc_mask's arc
        if SEATCANNON_ON and not ind_ and kind is None and not s.get("at") and self.seat_cannon(i, s) is not None:   # s8t498 SEATCANNON
            w_ = s["scan"]; s["at"] = True; s["w"] = dict(s["w"] or {}, roundOfFire=w_["rof"], velocity=w_["velocity"], gravityModifier=w_.get("gravity_mod")); self.ctx.inc("gun_seat_cannon")
            if self.ctx.rn("gun_seat_cannon") <= 20: self.ctx.log(f"SEATCANNON bot{i} {w_.get('name')}: a cannon seat ({w_['velocity']:.0f} m/s, {w_['rof']:.2f} shells/s, splash {w_['radius']:.0f} m) - aimed with its shell's arc, enemy vehicles first")
        shipgun = kind is not None and not ind_   # v59z16 (cannons only; the deck MGs, 1000 m/s, stay AA + soldiers) USER s8t45: destroyer / battleship guns - enemy ships first, then land targets, never planes
        flank = None
        cmg_ = bool(CRAFTMG_ON and not shipgun and not s.get("at") and not ind_ and self.craft_mg(i, s))   # s8t361 CRAFTMG (rules at CRAFTMG_ON)
        kit_ = bool(KITSEAT_ON and not shipgun and not s.get("at") and not ind_ and self.kit_seat(i, s))   # s8t369 KITSEAT (rules at KITSEAT_ON)
        vmgc_ = bool(VMGCAP_ON and not cmg_ and not kit_ and not shipgun and not s.get("at") and not ind_ and self.land_mg(i, s))   # s8t369 VMGCAP (rules at VMGCAP_ON)
        if cmg_ or kit_ or vmgc_:   # the mount's heading rate (s8t369: + kit seats / land-vehicle MGs) (gun world heading minus its yaw bundle angle, every tick - no 0.5 s vehicle-list lag), smoothed
            hp_ = s.get("h0p")
            if hp_ is not None and 0.02 < now - hp_[1] <= 0.6: r_ = wrap(h0 - hp_[0]) / (now - hp_[1]); s["hyr"] = 0.5 * s.get("hyr", r_) + 0.5 * r_
            elif hp_ is None or now - hp_[1] > 0.6: s["hyr"] = 0.0
            s["h0p"] = (h0, now)
        lmg = (not shipgun and not s.get("at") and TANKMG_INF and (self.land_mg(i, s) or cmg_))   # s8t361 CRAFTMG: + a craft's MG takes the land-vehicle MG rule
        if GUNSB_ON: s["sbf"] = bool(not ind_ and not s.get("at") and not s.get("craft") and not cmg_ and self._plane_of(i) is None and self._gun_vel(i) >= CANNON_V)   # s8t361 GUNSELFBLOCK: a fast direct-fire gun
        # v59z170 MG EMPLACEMENTS: GROUND FIRST (USER 2026-11-22 19:40 notes: 'MG emplacements should prioritize land targets over air targets. On this
        # map at least, most MG42 emplacements are ignoring the allied infantry'. FACTS [V log]: MG42 nest gunners - 904 samples on aircraft, 1239 on
        # soldiers with the trigger down in 23; soldier picks 83 'known' vs 20 'SEEN'; bot40 at (836,27,817) left a SEEN soldier at 101 m for a plane
        # 573 m out (19:42:40) and held known soldiers 70-290 m away unseen - the gunner sees along its gun ('perception looks along the gun'), so a gun
        # on planes does not see the infantry; the 'everything else: planes first' rule covered the map MG nests (guns_<mod>.json kind 'mg')):
        # a map MG nest takes a SEEN soldier in its arc, else a known soldier within NEST_KNOWN_M (the gun turns there, its gunner may see him),
        # else a plane, else a farther known soldier; the AA guns (vehicle seats: AA_Allies, flak38) keep planes first [D]
        nest_ = not shipgun and not lmg and not s.get("at") and not s.get("craft") and ((s.get("w") or {}).get("kind") == "mg" or (not ind_ and not dual_ and self.mg_post(i, s)))   # s8t445 MGPOST
        shk_ = self.shooter(i, now) if not (ind_ or shipgun) else None   # s8t445 GUNSHOOTER
        if ind_:
            tgt = self._indirect_target(i, ox, oy, oz, h0, lim, now, s, ind_, full)
            if MORT_ON:
                try: self._mort_pub(i, s, h0, lim, tgt, now)
                except Exception as e_:
                    self.ctx.inc("gun_ind_pub_exc")
                    if self.ctx.rn("gun_ind_pub_exc") <= 3: self.ctx.log(f"GUNNER mortar publish exception {e_!r}")
        elif shipgun: tgt = self._ship_target(i, ox, oy, oz, h0, lim, now, s["tgt"], full, coast=(kind == "coast"))
        elif dual_: tgt, flank = self._dual_target(i, b, s, dual_, ox, oy, oz, h0, lim, now, full)   # s8t431 DUALFLAK
        elif nest_:
            tgt, flank = self._target(i, b, ox, oy, oz, h0, lim, now, s["tgt"], full)
            lv_ = self._light_target(i, ox, oy, oz, h0, lim, now, s["tgt"], full) if MGLIGHT_ON else None   # s8t423 MGLIGHT: a seen light vehicle nearer than the soldier
            if lv_ is not None and light_first(s, tgt, lv_, now): tgt = lv_; flank = None; self.ctx.inc("gun_nest_light")   # s8t479 GUNVHOLD: a held unseen vehicle never beats a SEEN soldier
            # s8t445 MGPOST: a tripod AA-type MG (no kind 'mg') holding only an unseen soldier takes an aircraft it can reach first (it cannot fire at the unseen man)
            p_ = self._plane_target(i, ox, oy, oz, h0, lim, now, s["tgt"], full) if (s.get("mgpost") and tgt is not None and not tgt[4] and tgt[0] != shk_) else None
            if p_ is not None: tgt = p_; flank = None; self.ctx.inc("gun_mgpost_plane")
            elif tgt is not None and (tgt[4] or tgt[3] <= NEST_KNOWN_M or tgt[0] == shk_): self.ctx.inc("gun_nest_soldier" if tgt[4] else ("gun_nest_shooter" if tgt[0] == shk_ else "gun_nest_known_near"))
            else:
                p_ = self._plane_target(i, ox, oy, oz, h0, lim, now, s["tgt"], full)
                if p_ is not None: tgt = p_; self.ctx.inc("gun_nest_plane")
        elif lmg:   # v59z48 (USER s8t91: 'Tank top MG gunners, have them target planes ... but not as aggressively ... they rarely shot at enemy infantry'.
            # FACT [V s8t91 log, GUNNER tgt by seat]: Chi-ha MG gunners fired 611 ticks at planes vs 187 at soldiers, Sherman 67 vs 42 - the AA rule took
            # any airborne plane within 500 m first): a land vehicle's MG takes a SEEN soldier in its arc first; a plane only when no soldier is seen
            # and the plane is within TANKMG_AA_M and at most TANKMG_AA_UP_M above the gun (a low strafing / bombing run) [D]
            tgt, flank = self._target(i, b, ox, oy, oz, h0, lim, now, s["tgt"], full)
            lv_ = self._light_target(i, ox, oy, oz, h0, lim, now, s["tgt"], full) if MGLIGHT_ON else None   # s8t423 MGLIGHT
            if lv_ is not None and light_first(s, tgt, lv_, now): tgt = lv_; flank = None; self.ctx.inc("gun_lmg_light")   # s8t479 GUNVHOLD
            if tgt is not None and (tgt[4] or tgt[0] == shk_): self.ctx.inc("gun_lmg_soldier")   # s8t445: or the man shooting at it
            else:
                p_ = self._plane_target(i, ox, oy, oz, h0, lim, now, s["tgt"], full, maxd=TANKMG_AA_M, maxup=TANKMG_AA_UP_M)
                if p_ is not None: tgt = p_; self.ctx.inc("gun_lmg_plane"); (self.ctx.inc("gun_craftmg_plane") if cmg_ else None)
        else: tgt = None if s.get("at") else self._plane_target(i, ox, oy, oz, h0, lim, now, s["tgt"], full)   # v59j: enemy planes first (AA)
        if shk_ is not None and not nest_ and not lmg and (tgt is None or tgt[0] != shk_) and not (dual_ and tgt is not None and not isinstance(tgt[0], tuple)):   # s8t445 GUNSHOOTER: before planes
            t2_, f2_ = self._target(i, b, ox, oy, oz, h0, lim, now, s["tgt"], full)
            if t2_ is not None and t2_[0] == shk_:
                if dual_: m2_ = self._dual_soldier(i, dual_, t2_, ox, oy, oz, lim); t2_ = (m2_[0] if m2_ is not None else None); (s.update(dsh=m2_[1], dhold=m2_[2]) if m2_ is not None else None)
                if t2_ is not None: tgt, flank = t2_, f2_; self.ctx.inc("gun_shooter_first")
        gv_ =tgt is not None and isinstance(tgt[0], tuple) and len(tgt[0]) > 1 and getattr(self, "veh", None) is not None and (self.veh.v.get(tgt[0][1]) or {}).get("vtype") not in PLANE_VT   # s8t423 MGLIGHT: a land vehicle target
        air_ = tgt is not None and not shipgun and not lmg and (not (nest_ or dual_) or isinstance(tgt[0], tuple)) and not gv_ and not (shk_ is not None and tgt[0] == shk_)   # v59z114: an aircraft target (GUN_KNOWN_KEEP_M); s8t445 not the shooter
        if lmg or nest_ or ind_ or (dual_ and not shipgun): pass
        elif tgt is None and (s.get("at") or shipgun): tgt, flank = self._target_at(i, b, ox, oy, oz, h0, lim, now, s["tgt"], full)   # v57: AT gun (Pak 40 / AT25)
        elif tgt is None and self._plane_of(i) is not None and not self._heli_gun(i):   # s8t446 HELIDOOR: a helicopter's gun seats fight the ground too
            # v59z184 A PLANE'S GUN SEAT TAKES AIRCRAFT ONLY (USER 2026-11-24 12:55: 'this Bot MG damaged nearly the entirety of our C47'; USER s8t259:
            # the C47 MG should jump with the passengers 'unless there is an immediate air threat that he is actively engaging'). FACTS [V 12 brain
            # logs, see on_impact]: every sampled C47 gunner round (25) was fired at a soldier on the ground, 218-523 m away, the gun turned
            # forward / down; 8 of them hit the own C47 within the first 33 m (health -2.5 .. -31 % each) - a rate no gate tuning has removed
            # (v59z164-v59z170) - and an MG round from a moving transport at 200-500 m rarely hits a soldier anyway [D]
            self.ctx.inc("gun_plane_skip_ground")
        elif tgt is None: tgt, flank = self._target(i, b, ox, oy, oz, h0, lim, now, s["tgt"], full)
        if SHIPSEC_ON and shipgun and kind == "ship" and not (tgt is not None and isinstance(tgt[0], tuple) and tgt[4]):   # s8t461 SHIPSEC (rules at SHIPSEC_ON): no ship / seen vehicle -> a known gun emplacement
            try: es_ = self._empl_target(i, ox, oy, oz, h0, lim, now, s["tgt"], full)
            except Exception as e_:
                es_ = None; self.ctx.inc("gun_shipsec_exc")
                if self.ctx.rn("gun_shipsec_exc") <= 3: self.ctx.log(f"SHIPSEC bot{i} exception {e_!r}")
            if es_ is not None and (tgt is None or not tgt[4] or es_[1]): tgt, flank = es_[0], None   # a manned gun before a seen soldier, an empty one only before nothing seen
        w = s["w"]; add, cool, rof, delay = (w.get("heatAddWhenFire") or 0.0), (w.get("coolDownPerSec") or 0.0), (self._rof(i, s, 10.0) if GUNROF_ON else (w.get("roundOfFire") or 10.0)), (w.get("timeDelayOnOverHeat") or 2.0)   # s8t361 GUNROF: + the seat's Fire weapon rof
        if add <= 0.0 and GUNROF_ON:   # s8t428 COAXHEAT (rules at crew.COAXHEAT_ON): a vehicle gun seat's heat comes with its seat weapon
            hw_ = self.seat_weapon(i, s) or {}
            if hw_.get("heat_add") and COAXHEAT_ON: add, cool, delay = hw_["heat_add"], hw_.get("heat_cool") or 0.3, hw_.get("heat_delay") or 2.0; self.ctx.inc("gun_heat_seat")
        if GUNREL_ON and tgt and isinstance(tgt[0], tuple): s["vtgt_t"] = now   # s8t361 GUNRELEASE: a vehicle / plane target (live-target exemption)
        lx = ly = 0.0; fire = 0
        if tgt:
            e, yt, pt, d, seen = tgt
            if not isinstance(e, tuple): self.ctx.__dict__.setdefault("look_tgt", {})[i] = (e, now)   # s8t490 LOOKFAIR (perception.py): this man is looked at first
            s["tgt_d"] = d   # v59z184: _self_learn (a short impact near the target is not a self-hit)
            alt_ = None
            if GUNALT_ON and not ind_ and not shipgun and not s.get("at") and not dual_:   # s8t446 GUNALT: the seat's AltFire weapon for this target
                try: alt_ = self.alt_pick(i, s, e, d, seen, gv_, air_, ox, oy, oz, lim, now, h0)
                except Exception as e_:
                    self.ctx.inc("gun_alt_exc")
                    if self.ctx.rn("gun_alt_exc") <= 3: self.ctx.log(f"GUNALT exception bot{i} {e_!r}")
                if alt_ is not None: pt = alt_; self.ctx.inc("gun_alt_aim")
            s["alt_use"] = alt_ is not None
            # v59z114 A GUN WITH NO WORK IS LEFT (USER 2026-11-16, FH round 2: 'axis bots sitting in emplacements (mainly the AT guns at the first
            # polish cap point) despite said gun not being strategically important (the combat had moved past the point, there were no enemy tanks
            # approaching, etc)'. FACTS [V log]: bot3 sat in the Wz36 at (790,573) from 02:03:33 to the end of the round (7.4 min), bot14 in the one
            # at (806,566) 6.3 min; their trigger was down in 6 of 901 and 4 of 862 samples; 53 of bot3's 65 targets were soldiers the team only
            # KNEW of, 222-410 m away - any target at all restarted the IDLE_S clock): only a target the gunner SEES, a known one within
            # GUN_KNOWN_KEEP_M, an aircraft or a ship gun's target counts as work [D]; the 'expected approach' watch (gunuse.expected) is unchanged
            if seen or air_ or shipgun or d <= GUN_KNOWN_KEEP_M: s["active"] = now
            else: self.ctx.inc("gun_known_far")
            if seen: s["seen_t"] = now   # s8t52: last time a SEEN target was in the arc (vehicle-gunner idle rule)
            ey, ep = wrap(yt - gy), pt + self.launch_pitch(s) - gpc_   # v59z128: the round leaves launch_pitch ABOVE the gun -> aim the gun that much lower
            U_g = self.craft_frame(i, now)[0]   # v59z134: a level (non-craft) mount takes the yaw launch offset
            # v53q: feed-forward of the aim point's angular rate - a pure P controller trails a crossing target by rate x TAU
            ff_y = ff_p = 0.0; pa = s.get("aimprev")
            if pa and pa[0] == e and 0.02 < now - pa[3] < 0.5:
                ff_y = wrap(yt - pa[1]) / (now - pa[3]); ff_p = (pt - pa[2]) / (now - pa[3])
                if abs(ff_y) > 60.0 or abs(ff_p) > 30.0: ff_y = ff_p = 0.0
            s["aimprev"] = (e, yt, pt, now)
            # v59z134 (USER 2026-11-18, LD_Omaha: 'the bots seem to be missing to the right with the MGs now from a distance'). FACTS [V log
            # 21:43-21:52, COAXIMPACT 'gun' rounds that flew the full distance]: 16 at still targets landed a median 0.20 deg LEFT of the aim line
            # (MG42_unlimited at 179 m: -0.66..-0.98 m, 5 of 5) - a constant yaw launch offset nobody corrected (gunner samples kept yaw 0);
            # 37 at moving targets: the miss beyond that bias ran AGAINST the target's motion, 0.78 x the lead distance (slope of 37) - the gun
            # fires while it still trails its own led aim point (fire gate 0.3 deg at 380 m = 2 m) -> the round lands behind a crossing man,
            # e.g. to his right when he runs left. NOW [D]: (1) the yaw launch offset learned like the pitch one (per gun, settled samples only)
            # and aimed out; (2) an integral term on the YAW error while the same target is tracked (the misses were sideways; pitch unchanged) (TI GUN_TI_S, capped GUN_I_MAX_DEG,
            # reset on a new target or a slew > GUN_I_RESET_DEG) removes the steady trailing error of a crossing target
            if U_g is None: ey = wrap(ey - self.launch_yaw(s))
            if nest_ and not isinstance(e, tuple) and not ind_:   # v59z204 MG NEST AIM ERROR (rules at MG_ERR_S): a soldier target
                me_ = s.get("mg_err")
                if me_ is None or now - me_[0] >= MG_ERR_S or me_[3] != e:
                    me_ = s["mg_err"] = (now, random.gauss(0.0, MG_ERR_YAW_DEG), random.gauss(0.0, MG_ERR_PITCH_DEG), e); self.ctx.inc("gun_mg_err_draw")
                ey = wrap(ey + me_[1]); ep = ep + me_[2]
            if s.get("i_tgt") != e or abs(ey) > GUN_I_RESET_DEG or dt <= 0 or dt > 0.5: s["iy"] = 0.0; s["i_tgt"] = e
            else:
                s["iy"] = max(-GUN_I_MAX_DEG, min(GUN_I_MAX_DEG, s.get("iy", 0.0) + ey * dt / GUN_TI_S))
            lx = max(-8.0, min(8.0, ((ey + s["iy"]) / TAU + ff_y) / s["rx"])); ly = max(-8.0, min(8.0, (ep / TAU + ff_p) / s["ry"]))
            if _ga.GUNACCEL_ON:   # s8t498 GUNACCEL (rule at brainlib/gunacc.py): FH's anti-aircraft guns, deck guns: 0.3-0.7 s to start and stop
                gx_, gz_ = _ga.pair(self.seat_of(i)[1], s, ey + s["iy"], ep, gy, gp, ff_y, ff_p, now)
                if gx_ is not None: lx = gx_; self.ctx.inc("gun_acc_x")
                if gz_ is not None: ly = gz_
            tol = math.degrees(math.atan2(0.35, d)) + (0.5 if d < BURST_M else 0.25)   # [D] half the body width + 0.5 deg (v53q: 0.25 beyond BURST_M)
            if isinstance(e, tuple) and not s.get("at"): tol = math.degrees(math.atan2(AA_TOL_M, max(d, 1.0))) + 0.3   # v59j: a plane
            if s.get("at"):   # v57: one shell per reload; a vehicle is a bigger target (crew.py turret tolerance rule) [D]
                tol = math.degrees(math.atan2(1.6 if isinstance(e, tuple) else 0.6, max(d, 1.0))) + 0.4
            if dual_ and gv_: tol = math.degrees(math.atan2(1.0, max(d, 1.0))) + 0.2   # s8t431: one shell per 3 s at a hull
            if ind_: tol = math.degrees(math.atan2(2.5, max(d, 1.0))) + 0.3   # v59z199: splash 15 m - the yaw may be off by a couple of metres
            want = seen and abs(ey) < tol and abs(ep) < tol * 2.0 and now >= s["over"]
            if dual_ and s.get("dsh"):   # s8t431 DUALFLAK: the shell for this target (throttle), no shot while it turns in / own men stand in its splash
                q_ = s["dsh"]
                if q_["key"] != s.get("dkey", 1 if q_["key"] else 0):
                    s["over"] = max(s["over"], now + DUAL_SWAP_S); self.ctx.inc("gun_dual_swap")
                if s.get("dkey") != q_["key"] or s.get("dlog") != gv_ + 2 * air_:
                    s["dkey"] = q_["key"]; s["dlog"] = gv_ + 2 * air_; self.ctx.inc("gun_dual_log")
                    if self.ctx.rn("gun_dual_log") <= 80: self.ctx.log(f"DUALGUN bot{i}: {q_['name']} (throttle {q_['key']:+d}) for {'a plane' if air_ else 'a vehicle' if gv_ else 'a soldier'} {e} {d:.0f} m")
                if s.get("dhold") or now < s["over"]: want = False
            if ind_ and abs(ep) >= (_how.HOW_PITCH_TOL if ind_.get("how") and pt > -30.0 else IND_PITCH_TOL): want = False   # ~6 m of range per degree on the high arc; s8t502: 40 m on a howitzer's low one
            if (want or s.get("at")) and not ind_:   # v59z199: an indirect shell does not fly the line - friends near the aim point were tested
                ffb_ = self.ff_block(i, b, ox, oy, oz, e, d, now)   # v59z162: a friend in the line of fire -> hold (v59z165: now -> the plane's FLY frame)
                if ffb_:
                    want = False; s["over"] = max(s["over"], now + FF_HOLD_S); self.ctx.inc("gun_ff_hold")
                    if now - s.get("ff_log", -1e9) > 5.0: s["ff_log"] = now; self.ctx.log(f"GUNFF bot{i} holds fire at {e} {d:.0f} m: {ffb_} in the line of fire")
            if want and GUNWALL_ON and not isinstance(e, tuple) and not ind_ and not s.get("at") and (s.get("sbf") if GUNSB_ON else (self._plane_of(i) is None and not s.get("craft") and self._gun_vel(i) >= CANNON_V)):
                try:   # s8t424 GUNWALL (rules at GUNWALL_ON): a game ray along the line first
                    if self._wall_mask(i, s, ox, oy, oz, e, now):
                        want = False; s["over"] = max(s["over"], now + 0.3); wbk_ = s.setdefault("wallblk", {}); wbk_[e] = now + GUNWALL_SKIP_S; self.ctx.inc("gun_wall_hold")
                        if len(wbk_) > 30:
                            for q_ in [q for q, t_ in wbk_.items() if t_ <= now]: wbk_.pop(q_, None)
                except Exception as e_:
                    self.ctx.inc("gun_wall_exc")
                    if self.ctx.rn("gun_wall_exc") <= 3: self.ctx.log(f"GUNWALL exception bot{i} {e_!r}")
            if want and GUNARC_ON and (not ind_ or ind_.get("how")) and not s.get("alt_use") and tgt and (self._gun_vel(i) or 1000.0) < (GUNARC_V if not ind_ else _how.HOW_V_MAX):
                try:   # s8t449 GUNARC (rules at GUNARC_ON): game rays along the shell's planned arc first
                    if self._arc_mask(i, s, ox, oy, oz, h0, tgt, now):
                        want = False; s["over"] = max(s["over"], now + 0.3); s.setdefault("wallblk", {})[tgt[0]] = now + GUNWALL_SKIP_S; self.ctx.inc("gun_arc_hold")
                except Exception as e_:
                    self.ctx.inc("gun_arc_exc")
                    if self.ctx.rn("gun_arc_exc") <= 3: self.ctx.log(f"GUNARC exception bot{i} {e_!r}")
            # v59z135 diagnostics (USER 2026-11-18: 'LVT gunners were not engaging as aggressively as the emplaced MGs'. FACT [V log 23:00-23:06]:
            # vehicle-seat gunners pulled the trigger in 89 of 2680 samples with a target (3 %), emplacements 98 of 1008 (10 %)): why a gun with a
            # target does not fire, counted apart for vehicle seats ('vg') and map guns ('mg') - gun_nofire_<kind>_<unseen|yaw|pitch|heat>
            if not want:
                k_ = "vg" if str(s.get("gkey") or "").startswith("veh") else "mg"
                self.ctx.inc(f"gun_nofire_{k_}_" + ("unseen" if not seen else "yaw" if abs(ey) >= tol else "pitch" if abs(ep) >= tol * 2.0 else "heat"))
                if not seen and abs(ey) < tol and abs(ep) < tol * 2.0 and not isinstance(e, tuple):   # s8t490 diagnostics: the gun lies on a man it does not see - did it look lately (blocked) or not (nolook: the look schedule)?
                    tl_ = (getattr(self.perc, "_vt", None) or {}).get((i, e)); self.ctx.inc(f"gun_onunseen_{k_}_" + ("nolook" if tl_ is None or now - tl_ > SEEN_S else "blocked"))
            if s.get("at"):
                per = max(1.0, 1.0 / ((self._rof(i, s, 0.35) if GUNROF_ON else s["w"].get("roundOfFire")) or 0.35))   # s8t361 GUNROF: + the seat's Fire weapon rof
                if want and now - s["last_fire"] >= per:
                    s["last_fire"] = now; s["shots"] += 1.0; self.ctx.inc("gun_at_shots")
                    if isinstance(e, tuple) and len(e) == 2: self.ctx.__dict__.setdefault("fired_at", {})[e[1]] = (now, i, (s.get("w") or {}).get("weapon") or "gun", "gun")   # v59z57
                    if ind_:
                        a_ = s.get("ind_aimsel") or (0.0, 0.0, 1.0, 0.0, 0.0); self.ctx.inc("gun_ind_shots"); self.ctx.inc("gun_ind_walkin" if a_[2] < 1.0 else "gun_ind_first")
                        self.ctx.log(f"GUNNER bot{i} MORTAR shot at {e} {d:.0f} m, elevation {-pt:.1f} deg (yaw err {ey:+.1f} pitch err {ep:+.1f}, enemies at the point {s.get('ind_score')}; "
                                     f"aimed {a_[3]:+.0f} m long {a_[4]:+.0f} m right of it, error x{a_[2]:.2f})")
                        am_ = s.get("ind_aimpt")   # s8t500 MORTARIMP (rounds.py): where this shell was meant to land
                        if am_ is not None: self.ctx.__dict__.setdefault("mortar_watch", {})[i] = dict(t=now, name=ind_["name"], R=ind_.get("radius"), v=ind_["v"], el=-pt, d=d, x=am_[0], y=am_[1], z=am_[2], dm=am_[3], g=am_[4], org=am_[5])
                        if not isinstance(e, tuple): self._at_fired(i, s, e, ox, oz, h0, lim, now, mortar=True)   # v59z227: the target team's splash threat (brainlib/splash.py)
                        kl_ = getattr(getattr(self, "crew", None), "killers", None); W_ = self.crew.vehicle_of_bot(i) if kl_ is not None and am_ is not None else None
                        if W_ is not None: kl_.shell(W_["root"], self.perc._team(i), am_[0], am_[2], ind_.get("radius") or 12.0, now + d / max(20.0, ind_["v"] * math.cos(math.radians(-pt))), now)   # s8t507 COUNTERBAT
                        self._ind_stay(s, e, now); self._ind_fired(s, now)   # v59z207, s8t509
                    else:
                        self.ctx.log(f"GUNNER bot{i} AT shot at {e} {d:.0f} m (yaw err {ey:+.1f} pitch err {ep:+.1f})" + (f" group {s['at_score']:.1f}" if (ATINF and not isinstance(e, tuple) and s.get("at_score") is not None) else ""))
                        if not isinstance(e, tuple): self._at_fired(i, s, e, ox, oz, h0, lim, now)   # v59z227: the group memory + the target team's splash threat
                    fire_at = 1
                else: fire_at = 0
                want = False
            if not want: s["bst0"] = None
            dd_ = self.disp(i, s)
            if dd_ is not None and not s.get("at"):   # v59z142: data-driven bursts
                from .weapons import p_hit as _ph
                p0_ = _ph(d, dd_[0]); p_ = _ph(d, dd_[0] + s.get("gfs", 0.0))
                if s.get("gbf", True) and p_ < GUN_BURST_STOP * p0_: s["gbf"] = False; self.ctx.inc("gun_burst_data")
                elif not s.get("gbf", True) and p_ >= GUN_BURST_RESUME * p0_: s["gbf"] = True
                if want and not s.get("gbf", True): want = False; self.ctx.inc("gun_burst_data_pause")
            elif want and d >= BURST_M:   # v53q [U semantics of fireDev]: short bursts at range so the shot deviation stays near minDev
                if s.get("bst0") is None: s["bst0"] = now
                if now - s["bst0"] > BURST_ON_S: want = False; s["boff"] = now + BURST_OFF_S; s["bst0"] = None; self.ctx.inc("gun_burst_pause")
            if now < s.get("boff", 0): want = False
            if s["burst"] and s["heat"] >= HEAT_STOP: s["burst"] = False; self.ctx.inc("gun_burst_end")
            if not s["burst"] and s["heat"] <= HEAT_GO: s["burst"] = True
            if cmg_ and want and abs(s.get("hyr", 0.0)) > CRAFTMG_YAW_DPS: want = False; self.ctx.inc("gun_craftmg_turn_hold")   # s8t361 CRAFTMG: no fire while the craft turns fast
            if want and (kit_ or vmgc_) and not isinstance(e, tuple):   # s8t369 KITSEAT / VMGCAP: a soldier within reach, a settled mount
                k_ = "gun_kit_" if kit_ else "gun_vmg_"
                if d > (KIT_MAX_M if kit_ else VMG_MAX_M): want = False; self.ctx.inc(k_ + "far_hold")
                elif abs(s.get("hyr", 0.0)) > CRAFTMG_YAW_DPS: want = False; self.ctx.inc(k_ + "turn_hold")
            fire = 1 if want and s["burst"] else 0
            if s.get("at"): fire = fire_at
            if fire and isinstance(e, tuple) and (air_ or lmg) and not s.get("at") and not gv_:   # v59z226 (review: a FlakPanzer mounted as an lmg takes planes too): walk-in clock of the plane-aim error 2; AA fire at a plane -> the target team's transport routes (air.aa_map)
                aa_err2_fired(s, e, now)
                if not s.get("craft") and self._plane_of(i) is None:
                    try:
                        W_, _st_ = self.seat_of(i); k_ = W_["root"] if W_ is not None else ("bot", i)
                        self.ctx.__dict__.setdefault("aa_fire", {})[k_] = (now, self.perc._team(i), ox, oz, "flak" if (self.aa_shell(i) or (0.0, 0.0, 0.0))[2] >= AA_SPLASH_R else "mg", i)   # s8t399: + the gunner (air FLAKSUP)
                    except Exception: self.ctx.inc("gun_aa_fire_exc")
            if tgt[0] != s["tgt"] and s.get("mlog"): self._mount_log(i)   # review s8t361 GUNROF: a deferred 'mounted gun' line comes before this mount's first 'target' line (roundreport gun_cur)
            if tgt[0] != s["tgt"]: self._flip_note(i, s, tgt, now, ox, oy, oz, h0, lim, full, shk_)   # s8t498 GUNFLIP
            if tgt[0] != s["tgt"]: s["tgt"] = tgt[0]; s["tgt_t"] = now; s["tgt_sh"] = s.get("shots") or 0.0; self.ctx.inc("gun_target"); self.ctx.log(f"GUNNER bot{i} target {e} {'SEEN' if seen else 'known'} {d:.0f} m yaw {yt:+.0f} pitch {pt:+.0f}")
        else: s["tgt"] = None
        if fire and add > 0: s["heat"] += add * rof * dt   # [D] worst case: no cooling while firing
        elif dt > 0: s["heat"] = max(0.0, s["heat"] - cool * dt)
        if s["heat"] >= 1.0: s["over"] = now + delay; s["heat"] = 1.0; self.ctx.inc("gun_overheat_model")
        if fire and not s.get("at"):
            s["shots"] += rof * dt; self.ctx.inc("gun_fire_ticks")
            if tgt and isinstance(tgt[0], tuple) and tgt[0][0] == "v": s["shots_v"] = s.get("shots_v", 0.0) + rof * dt   # s8t490: rounds at vehicles / aircraft - their hits are in no soldier hit row (report only)
        if fire and dual_ and tgt: self.ctx.inc("gun_dual_fire_" + ("plane" if air_ else "vehicle" if gv_ else "soldier"))
        dd_ = self.disp(i, s)
        if dd_ is not None and dt > 0:   # v59z142: the gun's fire spread term (see GUN_BURST_STOP)
            from .weapons import TICK_S as _tk
            cap_, add_, rec_ = dd_[1]; g_ = s.get("gfs", 0.0)
            if fire and not s.get("at"): g_ = min(cap_, g_ + add_ * rof * dt)
            s["gfs"] = max(0.0, g_ - rec_ / dd_[2] * dt / _tk)
        # v59z123 diagnostics (USER Hellendoorn: top / emplacement MGs miss at close range; no impact data existed for gunner MGs): one sampled round
        # per GUNIMP_S at a soldier within GUNIMP_M -> rounds.py impact line (COAXIMPACT 'gun <weapon>': side / height off the aim line at the target)
        if fire and not s.get("at") and tgt and not isinstance(tgt[0], tuple) and now - s.get("imp_t", -1e9) > GUNIMP_S:   # v59z132: any range (launch offsets per gun)
            rwd_ = self.ctx.__dict__.setdefault("rocket_watch", {})
            if i not in rwd_:
                s["imp_t"] = now; yw_ = math.radians(h0 + tgt[1]); d_ = tgt[3]; ay_ = oy + math.tan(math.radians(-tgt[2])) * d_
                tv_ = ((self.__dict__.get("_tv") or {}).get(i) or {}).get(tgt[0]); tv_ = tv_[3] if tv_ else None
                tl_ = (tv_[0] * math.cos(yw_) - tv_[1] * math.sin(yw_)) if tv_ else None
                import time as _t
                pa_ = s.get("aimprev"); ffy_ = 0.0; pv_ = s.get("prev")   # v59z134: the gun itself must be still too (sim: a slewing gun gave +0.48 deg 'offsets' with none built in)
                gyr_ = abs(wrap(gy - pv_[0])) / (now - pv_[2]) if pv_ and now - pv_[2] > 0.005 else 99.0
                if pa_ and len(pa_) > 3: ffy_ = abs(wrap(tgt[1] - pa_[1])) / max(0.02, now - pa_[3]) if now - pa_[3] > 0 else 0.0
                rwd_[i] = dict(t=_t.time(), tgt=(ox + math.sin(yw_) * d_, ay_, oz + math.cos(yw_) * d_), el=-tgt[2], raw=-gpc_, raw_yaw=wrap(h0 + gy), yaw_ok=(ffy_ < GUN_YAW_SETTLED_DPS and gyr_ < GUN_YAW_SETTLED_DPS and self.craft_frame(i, now)[0] is None), d=d_, root=tgt[0], eye=0.0, launch_y=oy, g=9.81, v=self.aa_vel(i) or 1000.0,
                               wname="gun " + str((s.get("w") or {}).get("weapon") or s.get("wname") or "?"), lkey=("gun " + str((s.get("w") or {}).get("weapon") or s.get("wname") or "?") + " @" + s["gkey"]) if s.get("gkey") else None, pose=None, bx=ox, bz=oz, el_cmd=None, now=now, gm=None, crew=False, coax=True, tlat=tl_)
                self.ctx.inc("gun_imp_watch")
        # v59z31 (USER s8t62: 'Stationary MGs seemed a bit inaccurate'; no per-gun hit data existed): every GUNACC_S per gunner - modelled
        # rounds fired, hits on AI soldiers by this bot (hits.by_bot: the game's hit records, the human as a victim is not counted)
        if now - s.get("acc_t", s["t0"]) >= GUNACC_S:
            h_ = self.hits.by_bot.get(i, 0); h0_ = s.get("acc_h", h_); r0_ = s.get("acc_r", 0.0)
            if s["shots"] - r0_ >= 1.0: self.ctx.log(f"GUNACC bot{i} {(s.get('w') or {}).get('weapon') or s.get('wname') or s.get('kind') or '?'}: {s['shots'] - r0_:.0f} rounds, {h_ - h0_} hits on AI soldiers in {now - s.get('acc_t', s['t0']):.0f} s, {s.get('shots_v', 0.0) - s.get('acc_v', 0.0):.0f} at vehicles")
            s["acc_t"] = now; s["acc_h"] = h_; s["acc_r"] = s["shots"]; s["acc_v"] = s.get("shots_v", 0.0)
        s["prev"] = (gy, gp, now, lx, ly)
        if now - s["tl"] > (0.5 if (tgt or fire or not GUNLOGQUIET_ON) else GUNLOG_IDLE_S): s["tl"] = now; self.ctx.log(f"GUNNER bot{i} yaw {gy:.1f} pitch {gp:.1f} (raw {gpr:.1f} sign {sg}) gunY {g[1]:+.2f} vhp {b.get('vhp')} ammo {b.get('gammo')} lx {lx:.2f} ly {ly:.2f} fire {fire} heat {s['heat']:.2f} rx {s['rx']:.0f} ry {s['ry']:.0f} tgt {tgt[0] if tgt else '-'}")
        au_ = 1 if (GUNALT_ON and tgt and s.get("alt_use") and fire) else 0   # s8t446 GUNALT: the AltFire button instead of Fire
        if au_ != s.get("alt_sent", 0): s["alt_sent"] = au_; self.ctx.send(f"ctlx {i} 23 {au_}"); (self.ctx.inc("gun_alt_fire") if au_ else None)
        self.ctx.send(f"ctl {i} {s['dkey'] if (dual_ and tgt and s.get('dkey')) else 0} {lx:.3f} 400 {0 if au_ else fire} {ly:.3f}")   # s8t431: throttle = the dual gun's shell
        fixed_ = not lmg and not s.get("craft") and kind != "ship"   # v59z56: only a fixed gun's crew gets out at FLANK_M
        if flank and not (tgt and tgt[4]) and (fixed_ or flank[1] <= FLANK_M_VEH): return f"flanked by {flank[0]} at {flank[1]:.0f} m outside the arc"
        lh = self.hits.last_hit.get(i)
        if lh and now - lh[0] < HIT_S and lh[0] >= (s["t0"] if GUNFLANK_ON else -1e9) and not (tgt and tgt[4]): return "hit with nothing seen inside the arc"   # s8t506: not the hits of the walk
        if now - s["active"] > IDLE_S:
            wf_ = self.__dict__.get("watch_fn")   # v59z80: a gun on the approach the team expects stays manned while that holds (gunuse.expected)
            if wf_ is not None and now - s.get("watch_t", -1e9) > 5.0:
                s["watch_t"] = now
                try: s["watch_ok"] = bool(wf_(i, now))
                except Exception: s["watch_ok"] = False
            if s.get("watch_ok"): self.ctx.inc("gun_watch_kept"); return None
            return f"idle {IDLE_S:.0f} s"
        return None
    def drop(self, i, why, now):
        if (self.st.get(i) or {}).get("mlog"):   # s8t361 GUNROF: a deferred 'mounted gun' line is written before its 'leaves' line
            try: self._mount_log(i)
            except Exception: self.ctx.inc("gun_rof_mlog_exc")
        s = self.st.pop(i, None)
        if s and s.get("alt_sent"): self.ctx.send(f"ctlx {i} 23 0")   # s8t446 GUNALT: the AltFire button is let go with the seat
        if s: self.ctx.__dict__.setdefault("seat_left", {})[i] = now   # s8t490 WEDGESOON (move.py)
        if s and getattr(self, "trap", None) is not None: self.trap.left(i, s, now)   # s8t498 GUNTRAP
        if s: self.ctx.inc("gun_leave"); self.ctx.log(f"GUNNER bot{i} leaves after {now - s['t0']:.0f} s - {why}; modelled rounds fired {s['shots']:.0f}")
    def _rel_scope(self, W):
        """s8t361 GUNRELEASE: True for a gun seat the crew code never runs and whose exit orders nobody else serves - a ship (naval role) or a stationary gun
        (no drive data); W None (the vehicle list has not caught up) counts as in scope"""
        if W is None: return True
        if W.get("vtype") in PLANE_VT or W.get("vtype") in CRAFTMG_VTS: return False   # naval._order_exit serves plane / craft seats
        nv = getattr(self.ctx, "naval", None)
        if nv is not None and nv.role(W) is not None: return True
        c = getattr(self, "crew", None)
        return c is not None and (c.data(W) or {}).get("drive") is None
    def release_check(self, i, b, now):
        """s8t361 GUNRELEASE (rules at GUNREL_ON): -> the reason text when bot i, in a ship / stationary gun seat, must leave it now for a crew exit order
        (crew.exit_req, e.g. naval release_tick's SHIPRELEASE 'release <ship> (extra post)'), else None. The caller leaves by the gunner's leave path."""
        if not GUNREL_ON: return None
        try:
            rg_ = self.__dict__.setdefault("rel_go", {}); g_ = rg_.get(i); c = getattr(self, "crew", None)
            if g_ is not None:
                # review s8t361: only for the seat it was given in (a man already in another vehicle's seat is not sent out of that one); root None = not known then
                Wg_ = c.vehicle_of_bot(i) if (c is not None and len(g_) > 2 and g_[2] is not None and hasattr(c, "vehicle_of_bot")) else None
                if now - g_[0] <= GUN_REL_ORDER_S and (Wg_ is None or Wg_.get("root") == g_[2]): return g_[1]   # an order taken over: keep leaving (E resent by the caller's path) for the order's life
                rg_.pop(i, None); self.ctx.inc("gun_release_go_end")
            er_ = (getattr(c, "exit_req", None) or {}).get(i) if c is not None else None
            ex_ = self.__dict__.setdefault("rel_ex", {})
            if not er_ or now - er_[0] > GUN_REL_ORDER_S:
                e0_ = ex_.get(i)
                if e0_ is not None and now - e0_[1] > GUN_REL_GAP_S: ex_.pop(i, None)
                return None
            W = c.vehicle_of_bot(i) if hasattr(c, "vehicle_of_bot") else None
            root_ = er_[3] if len(er_) > 3 else None
            if root_ is not None and W is not None and W.get("root") != root_: return None   # an order for another vehicle
            if root_ is not None and W is None: self.ctx.inc("gun_release_wait_veh"); return None   # review s8t361: an order naming a vehicle waits for the seat's vehicle row (0.5 s poll)
            if not self._rel_scope(W): return None
            s = self.st.get(i) or {}; tg_ = s.get("tgt")
            live_ = None
            if tg_ is not None and isinstance(tg_, tuple) and now - s.get("vtgt_t", -1e9) < GUN_REL_SEEN_S: live_ = f"vehicle / plane target {tg_}"
            elif tg_ is not None and now - s.get("seen_t", -1e9) < GUN_REL_SEEN_S: live_ = f"soldier {tg_} seen {now - s.get('seen_t', now):.1f} s ago"
            if live_:
                e0_ = ex_.get(i)
                if e0_ is None:
                    e0_ = ex_[i] = [now, now]; self.ctx.inc("gun_release_log")
                    if self.ctx.rn("gun_release_log") <= 40: self.ctx.log(f"GUNRELEASE bot{i} keeps the {(W or {}).get('name') or 'gun'} gun for now ({live_}; at most {GUN_REL_EXEMPT_S:.0f} s) - order '{er_[2]}'")
                e0_[1] = now
                if now - e0_[0] < GUN_REL_EXEMPT_S: self.ctx.inc("gun_release_exempt"); return None
                self.ctx.inc("gun_release_exempt_cap")
            why_ = f"crew order: {er_[2]}"
            rg_[i] = (now, why_, (W or {}).get("root")); c.exit_req.pop(i, None); e0_ = ex_.pop(i, None); self.ctx.inc("gun_release_exit"); self.ctx.inc("gun_release_log")
            self.ctx.__dict__.setdefault("exit_t", {})[i] = now   # s8t368 EXITALIVE (rule at spawnsel.EXIT_ALIVE_ON): a stamp only
            if self.ctx.rn("gun_release_log") <= 40:
                self.ctx.log(f"GUNRELEASE bot{i} leaves the {(W or {}).get('name') or 'gun'} gun: {er_[2]}" + (f" (exempt {now - e0_[0]:.0f} s: {live_})" if (e0_ is not None and live_) else ""))
            return why_
        except Exception as e_:
            self.ctx.inc("gun_release_exc")
            if self.ctx.rn("gun_release_exc") <= 3: self.ctx.log(f"GUNRELEASE exception bot{i} {e_!r}")
            return None
