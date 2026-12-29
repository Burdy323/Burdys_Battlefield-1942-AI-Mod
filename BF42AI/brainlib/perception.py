"""v36: the human player (brainlib/human.py, DLL v76) is a soldier like the AI bots for shots / footsteps / own eyes / native threats.
v34: brain-side perception (user 2026-10-27 14:07/14:08/19:09 + A/B Stalingrad 19:34-19:41: brain bots only act once the NATIVE perception
reports a threat; on average only 4-11 of 20-26 brain-side soldiers had one).
Senses (all from game facts, ranges from the game's own sound scripts, Objects.rfa, 'Distance Volume' Ramp envelopes; reading the 2nd param
as the distance where the sound fades out is an INTERPRETATION, UNVERIFIED):
  - gunshots: DLL v72 shot recorder (body vt 0x8EB128 slot 0x98 event 6 = Fire); distant gunfire sounds fade at 150 m (MP40/Thompson/Colt
    'rifle-distance1'/'weapon_thomson_dist'/'pistrev': Ramp 130..150) -> SHOT_M 150.
  - footsteps: SoldierRun 'SOWASAND' Ramp 2..28 -> 28 m when running; SoldierWalk Ramp 3..10 -> 10 m walking. Speed thresholds are DESIGN
    (run > 3 m/s, walk > 0.5 m/s; ctltest: forward ~5 m/s at full throttle).
  - sight: a teammate's native threat position matched to the enemy soldier standing there (<= 1.5 m).
Team memory: every sense report goes to the hearing/seeing bot's whole TEAM (user 19:08: teammates share), kept MEM_S seconds.
Use: a brain-controlled soldier without a native threat gets the nearest remembered enemy within ENGAGE_M as its threat; the existing cover/fight
logic then turns, checks line of fire with rays and fires only when the enemy is visible (hearing alone never fires)."""
import math
from . import switches as _sw
from .core import VDict
from . import vehfire as _vf   # s8t495

SHOT_M, RUN_M, WALK_M = 150.0, 28.0, 10.0
RUN_MPS, WALK_MPS = 3.0, 0.5         # DESIGN
MEM_S, LIVE_S, ENGAGE_M = 8.0, 2.0, 80.0   # DESIGN: memory life, use the live position if the report is this fresh, max distance to act on
SEEN_M = 1.5
DANGER_HIT_S, DANGER_SHOT_S, DANGER_FACE_DEG, DANGER_M = 2.0, 1.5, 15.0, 80.0   # v36u DESIGN (see Perception.danger)
DANGER_NEAR_M = 80.0   # s8t333: 'human fired nearby' (not toward us) stays within this when bf42brain widens DANGER_M in a lethal mod (lethaldanger)
HUMAN_HIT_M = 450.0   # [D] v58h: an unknown-shooter hit is attributed to the human (enemy) within this distance; v59z59: 300 -> 450 (s8t115 player kills to 336 m)
DANGER_HUMAN_M, DANGER_HUMAN_DEG = 300.0, 20.0   # [D] v58i: the human's shot counts for bots within this distance and within this angle of his BODY
#                                                  heading (game data: the soldier camera turns up to 20 deg off the body) [U: body vs aim]
DANGER_TTK_S = 3.5   # v36u2 DESIGN: an aware enemy whose weapon kills (model ttk) within this time at its distance = immediate threat
NEARER_M, SWITCH_M = 5.0, 25.0
PRIO_SHOOTER_M, SHOOTER_S = 10.0, 3.0   # [D] v59z127: an enemy who hit this bot within SHOOTER_S counts PRIO_SHOOTER_M nearer in pick()
PRIO_AT_M = 25.0   # v53k [D] (US practice: the infantry deals with the AT weapons that threaten the tanks)
# s8t444 HELIINF (rule and USER words at bf42brain HELIINF_ON; heli_fn set there): a low helicopter's pilot - sight rays end HELI_RAY_SHORT_M before his
# point (HELI_EYE_Y over the helicopter's root: the hull would stop a ray to him), pick() counts him HELI_PRIO_M farther than he is unless the helicopter
# shot this man or stands / hovers (under HELI_SLOW_MPS) within HELI_NEAR_M and HELI_LOW_H over the ground (landing, unloading, a gun platform) [D]
HELI_RAY_SHORT_M, HELI_EYE_Y, HELI_PRIO_M, HELI_NEAR_M, HELI_LOW_H, HELI_SLOW_MPS = 3.5, 0.5, 100.0, 150.0, 25.0, 8.0
# s8t447 VEGSIGHT (USER 2026-12-15 Broken Arrow: "Bots seemed to see through vegetation on every map - they shouldn't. Foilage/Vegetation should
# block sight"; FACTS at brainlib/vegsight.py): a clear sight ray (the game's collision) that runs through VEG_BLOCK_M or more of foliage
# (vegsight.hidden: chords through bushes / grass / tree crowns at the line's height x their density) is NOT a sighting [D] - except within
# VEG_NEAR_M, a man who fired within VEG_SHOT_S and VEG_SHOT_M (his muzzle flash), a man in a vehicle. Heard / reported enemies stay known.
from . import switches as _swv
VEGSIGHT_ON = _swv.flag("vegsight", True)
# s8t449 VEGGUN (USER 2026-12-15 Broken Arrow test: verify that vegetation blocks sight). FACTS [V replay 20261215-225122 vs 020819, t448v verify.py]:
# bot shots at a soldier through 2.5 m+ of foliage fell from 47 % to 25 % (36 % -> 15 % without a muzzle flash), vis_veg_hidden 9285; the rest
# included bot56 at the player on a Tripod_Browning through 19.6 m of foliage (22:56:31, VFIGHT -> Tripod_Browning): a man in ANY vehicle was
# exempt (the hull shows) and vehicle sightings (vehicles.senses) had no foliage test. RULE [D]: a man at a stationary weapon (vehicle row
# mobile False - tripod / emplaced MGs, mortars, AA and field guns) is hidden like a man on foot, and such a weapon is not SEEN as a vehicle
# through VEG_BLOCK_M of foliage unless a man at it fired within VEG_SHOT_S. Tanks, cars, boats, aircraft still show. Switch veggun
VEGGUN_ON = VEGSIGHT_ON and _swv.flag("veggun", True)
# s8t449 VEGVEH (USER 2026-12-15: "Vegetation should affect sight lines for vehicles as well"). RULE [D]: a mobile vehicle - and a man in it - is
# hidden like a stationary weapon when BOTH the line to the sight point and the line to the top of its hull (vehicles.veg_top: hull_y data) run
# through VEG_BLOCK_M of foliage (bushes hide a jeep; a tank's turret over the grass shows; a canopy hides from above); a crew that fired within
# VEG_SHOT_S shows. Switch vegveh (0 = mobile vehicles and the men in them always show)
VEGVEH_ON = VEGGUN_ON and _swv.flag("vegveh", True)
# s8t449 VEGLINES (USER 2026-12-15: "sometimes an infantry men isnt covered by waist-high grass either. The bots should 'see' said bushes and
# visibility depends on if their target is showing themselves through/around/over the bush"). RULE [D]: the target is hidden only when EVERY
# line from the eye runs through VEG_BLOCK_M of foliage - to the sight point (THROUGH: foliage x density), to his top (OVER: a man's head by his
# pose VEG_HEAD_H over his feet, a hull's top) and to both sides (AROUND: VEG_SIDE_M across the line for a man / a gun, VEG_VEH_SIDE_M for a
# vehicle). Switch veglines (0 = the sight point only, + the hull top with vegveh)
VEGLINES_ON = VEGSIGHT_ON and _swv.flag("veglines", True)
VEG_HEAD_H, VEG_FOOT_DY, VEG_SIDE_M, VEG_GUN_SIDE_M, VEG_VEH_SIDE_M = (1.75, 1.2, 0.45), 1.0, 0.3, 0.5, 1.2
# s8t449 VEGFIRE (USER 2026-12-15: "if AI suspect a soldier/vehicle is behind a bush but can't see him (but have reason to believe he is
# there), they should shoot at where they think said target is"). RULE [D]: the infantry fight's line of fire (a game ray, blind to foliage)
# asks _veg_hid too - a fought man hidden in foliage is not seen (fight._flush_apply). While the solid line is clear and the belief - the bot's
# own last sighting or its team's report (mem), at most SUS_S old, within SUS_MAX_M - lies in foliage from the bot's eye, it aims and fires
# at that believed spot, not at his live position (fight._sus / sus_keep); it stops when he is seen again, the belief grows older, a wall
# comes between or the believed spot is open (he would be seen there). Gunners fire at a fresh team report that foliage hides from the gun
# (gunner._sus_point; no own man within SUS_FRIEND_M of it); a vehicle a bot saw within SUS_S that foliage (not a wall) hides now stays its
# target at its last seen spot (vehicles._seen_sus). Switch vegfire (0 = fought men are shot at their live position through foliage, as before)
VEGFIRE_ON = VEGSIGHT_ON and _swv.flag("vegfire", True)
SUS_S, SUS_MAX_M, SUS_FRIEND_M = 5.0, 150.0, 5.0
def veg_side_hidden(vg, ex, v, w):
    """s8t449 VEGLINES: True when the lines to both sides of the target (w m left / right of the sight point, across the line) are hidden"""
    L_ = math.hypot(v[0], v[2]) or 1.0; px, pz = -v[2] / L_ * w, v[0] / L_ * w
    for s_ in (1.0, -1.0):
        if vg.hidden(ex[0], ex[1], ex[2], ex[0] + v[0] + s_ * px, ex[1] + v[1], ex[2] + v[2] + s_ * pz, VEG_BLOCK_M) < VEG_BLOCK_M: return False
    return True
VEG_BLOCK_M, VEG_NEAR_M, VEG_SHOT_S, VEG_SHOT_M = 2.5, 8.0, 2.0, 150.0
CLOSE_HEARD_M = 10.0   # v36y DESIGN: an enemy the team knows of (< LIVE_S) this close competes with own sightings   # DESIGN (v36d): switch to an enemy at least 5 m closer than the current threat and within 25 m
VIS_VEH_M = 150.0   # [D] v59z31: vehicle crews' sight range (all round)
# s8t364 FOGCAP (USER 2026-12-07 Wake test: 'Defguns seem to be able to shoot far beyond what they can see via the fog on the maps'). FACTS [V log
# bf42brain_20261207_221658]: Wake view distance 500 m (Game.setViewDistance 500, no fog band); 22:04:02 'GUNNER bot11 target ('v', ..) SEEN 896 m',
# 22:04:07 '.. SEEN 950 m' (Defgun at (1346,1218) shelling the Hatsuzuki 720-950 m off while it lost hp 248 -> 70, 22:02-22:04); gunner._ship_target
# took ships / craft to COAST_GUN_M 1200 m / SHIP_GUN_M 1500 m with no sight test; the Hatsuzuki's main gun shelled team-known soldiers 526-900 m
# away (CREWTGT 'known', 40 of 46 picks > 500 m; crew SHORE_R 900 m). RULE [D]: gun ranges for ships, craft and shore targets are capped at the
# map's view distance VIEW_M (bf42brain MAPVIEW sets it from map.json; None = no map data -> no cap) (switch fogcap; 0 = as before)
VIEW_M = None
FOGCAP_ON = _sw.flag("fogcap", True)
# s8t447 FOGGUN (USER 2026-12-15 FH Gold Beach: "MGs seemed to be shooting out of range/past the fog"). FACTS [V bf42brain 02:40 round]: fog 5..260 m,
# view 260 m; men on foot saw 132 m (INF_FOG_FRAC) but vehicle / gun crews looked VIS_VEH_M = the whole view distance at soldiers too: GUNNER
# targets SEEN 200-260 m 367, 260 m+ 188, known 260 m+ 65 (MG42V / Browning / kit guns). RULE [D] (switch foggun): crews see soldiers only to
# CREW_SOLDIER_M = fog start + GUN_FOG_FRAC x (fog end - fog start) (bf42brain MAPVIEW), and a gun takes a soldier only that far; vehicles
# (large, the view distance) unchanged
FOGGUN_ON = _sw.flag("foggun", True)
GUN_FOG_FRAC = 0.7
CREW_SOLDIER_M = None
# s8t486 FOGCREW (USER 2026-12-20 20:31 FH Alpenfestung: 'Do the AI engage within the fog line? I feel like the Pak40 is shooting targets beyond their view
# distance'). FACTS [V replay_20261220-203120, scratchpad p2]: fog 325..508 m, view 508 m. No crew fired past 508 m, but the fog is solid there: of the
# Pak40's 106 rounds 18 went at targets more than half fogged (416 m+), 9 at 453-483 m (70-86 % fog); men on foot stop at the middle of the band
# (INF_FOG_FRAC, v58y - no complaint since), crews saw men to 70 % of it (foggun) and vehicles to its end. RULE [D] (switch fogcrew): one limit for
# everybody on the ground - a crew takes men AND land vehicles only as far as a soldier sees (VEH_FOG_M / CREW_SOLDIER_M = the middle of the fog band).
# Not capped: ships and planes (as before), mortars working on reports (CREW_REPORT_M = the old 70 %). No fog band on the map = no change. 0 = as before
FOGCREW_ON = _sw.flag("fogcrew", True)
VEH_FOG_M = None
# s8t513 FOGVEH (BattleGroup42 player): 132 of the 160 BG42 maps set the view distance beyond the fog end (Commandos 400 m / 50 m): the fog is solid there, yet crews and AT men saw land
# vehicles to the view distance. RULE (switch fogveh): nobody on the ground sees a land vehicle beyond the fog end; planes and ships (as viewer or target) as before
FOGVEH_ON = _sw.flag("fogveh", True)
FOG_END_M = None
CREW_REPORT_M = None
# s8t367 HITPICK (USER 2026-12-08 Wake test: 'I would fire shots that hit at a soldier crouching in the open, and he wouldn't target me (being the
# nearest most immediate threat)'; 'reaction time seems a little slow, especially beyond 5 meters'). FACTS [V code]: pick() took only enemies seen
# < 1 s or known within CLOSE_HEARD_M 10 m - an unseen shooter farther out never became the target (the PRIO_SHOOTER_M bonus only worked on a
# candidate); [V Wake 2026-12-07 23:49 log]: ~24 hit bursts by the player at 24-325 m, 2 HITREACT return fires. RULE [D] (switch hitswitch): the
# enemy who hit this bot within SHOOTER_S is a candidate at any distance its weapons reach (reach_fn, set by bf42brain = fight.can_engage) - a
# soldier knows where a round came from; he still counts PRIO_SHOOTER_M nearer. 0 = as before
HITPICK_ON = _sw.flag("hitswitch", True)
def view_cap(rng):
    """s8t364 FOGCAP: rng capped at the map view distance VIEW_M (unchanged when the switch is off or VIEW_M is unknown)"""
    return min(rng, VIEW_M) if FOGCAP_ON and VIEW_M else rng
VIS_M, FOV_DEG, VIS_RAYS, VIS_EVERY_S = 70.0, 75.0, 16, 0.4   # DESIGN (v35, user 20:49: slow target acquisition): own eyes - enemies within 70 m
# s8t442 EYESFAST (USER 2026-12-14 'bots for example may perform more effectively and with even less delay action to action', step 3 of 3; switch eyesfast): a bot looks at the same enemy every 0.2 s
# (was 0.4), vehicle crews and men watching vehicles every 0.25 s (was 0.5; vehicles.py). FACT [V logs]: Essen 12-13 366 sight rays a second = 12 of the 16 a batch may have, so the batch grows
# too (16 -> 28, vehicles 12 -> 20) and the turn goes on after the last man served. A sight ray costs the game 14-23 us.
EYESFAST = False
def eyes_fast(on):
    global EYESFAST, VIS_EVERY_S, VIS_RAYS
    from . import vehicles as v
    EYESFAST = bool(on)
    if on: VIS_EVERY_S, VIS_RAYS = 0.2, 42 if LOOKFAIR_ON else 28; v.VIS_EVERY_S, v.VIS_RAYS = 0.25, 20   # s8t490 LOOKFAIR: three looks a turn (was two), so half as many rays more
# s8t490 LOOKFAIR. FACT [V code + soak 12-21, five rounds]: a bot had two looks a turn, always at the two NEAREST enemies in his view that he had not looked at for VIS_EVERY_S (0.2 s); his turn came round every 0.31 s
# (eyes_gap_ms / eyes_gap_n), so the same two were mostly due again and a third enemy was hardly ever looked at (tests/test_play8.py: four hidden, 16 in plain view, 60 bots: 0 of the 16 found in 4 s, with this rule 13-14) - on FH Alpenfestung every man sees 416 m. A mounted gun lay on a hidden man (88 % of its 'unseen' ticks:
# looked at, blocked) while others stood in plain view behind him; mounted guns fired in 15-22 % of the samples in which they lay still on a man. The sight rays cost 6 ms of the game's time a second, the budget is 45.
# RULE [D]: a bot has LOOK_N looks a turn: (1) the man his gun is laid on (ctx.look_tgt: gunner.py, crew.py), else the nearest; (2) the nearest that is left; (3) the one that waited longest, weighted by distance:
# min(age, LOOK_AGE_S) / (1 + d / LOOK_D_M). Switch lookfair.
FIGHT_GAP_S, FIGHT_WIN_S, FIGHT_MIN_N = 8.0, 240.0, 12   # [D] s8t490 KITRANGE (rule in kitsel.py)
LOOKFAIR_ON = _sw.flag("lookfair", True)
LOOK_N, LOOK_D_M, LOOK_AGE_S = 3, 60.0, 4.0
def look_pick(cands, age, cur=None, n=None):
    """s8t490 LOOKFAIR: cands [(d, e, o)] that are due, age(e) = s since this bot looked at e, cur = the man his gun is laid on -> [(d, e, o, third)] to look at now"""
    n = LOOK_N if n is None else n; cs = sorted(cands, key=lambda c: c[0])
    if len(cs) <= n: return [c + (False,) for c in cs]
    out = []
    for c in cs:
        if cur is not None and c[1] == cur: out.append(c + (False,)); break
    for c in cs:
        if len(out) >= n - 1: break
        if not (out and c[1] == out[0][1]): out.append(c + (False,))
    have = {c[1] for c in out}
    out.append(max((c for c in cs if c[1] not in have), key=lambda c: min(age(c[1]), LOOK_AGE_S) / (1.0 + c[0] / LOOK_D_M)) + (True,)); return out
# v59z98 (USER test 5: bots hesitate at close range when a soldier turns a corner in front of them. FACT [V code]: sight rays are shared -
# VIS_RAYS 16 per batch, bots taken in turn, a pair at most every VIS_EVERY_S 0.4 s, the next batch only when the last one answered): an
# enemy within CLOSE_VIS_M is looked for FIRST, every CLOSE_EVERY_S, for every bot on foot (every 2nd brain loop; up to CLOSE_RAYS rays) [D]
CLOSE_VIS_M, CLOSE_EVERY_S, CLOSE_RAYS = 20.0, 0.15, 10
CLOSE_SEATED = True   # v59z210: seated bots (map-gun gunners, vehicle seats) in the close-enemy pass too (note in the pass)
PERIPH_M = 6.0   # [D] v58q (USER 2026-11-02 s7t39: an Allied bazooka man ran past a German medic within ~1 m): enemies this close are looked for at ANY bearing (the line-of-sight ray is still required) - FOV_DEG 75 left a soldier beside / behind a running bot unseen, and a standing enemy makes no footsteps
                                                              # and +-75 deg of the heading, line of sight rayed (16 rays per tick, each pair every 0.4 s)

import os as _os
try: ASYNC = _sw.raw("raybatch").strip() != "0"   # v48r: non-blocking vision rays (same switch as fight)
except OSError: ASYNC = True
# v59z100 CLOSE ATTACKER (USER Market Garden test 6: 'The last bot I killed ... was looking at me but seemingly did not react nor fire back'; test 5 the
# same at a corner). FACTS [V test 6 log]: bot17 (No4Sniper) was hit by the player at 37 m at 16:57:13 while it fought bot30 at 78 m, facing
# south; the player stood at bearing +98 (77 deg off its heading) and closed to 19.5 m. Until it died at 16:57:35 it never fought him: 'under
# threat (human fires toward us, 34 m): to cover', a grenade at bot46 (41.6 m), 'WIN to window spot ... (perceived enemy (heard / team
# report))', one round 'tb=H d=19.5 aim yaw/pitch err +70.64/+29.69', a 2nd grenade at bot46, rounds at bot11 and bot43. The shooter was known
# (hit row) but never SEEN - vision has a field of view, and the bot faced its other enemies. RULE [D]: an enemy who HIT this bot from within
# ATTACK_M counts as seen by it for as long as the hit is fresh (DANGER_HIT_S) - a hit proves a clear line, and a soldier knows where a round
# that hit him came from (v59z59) - so pick() weighs him like any enemy in sight and takes the nearer one; danger() names the NEAREST threat.
ATTACK_M = 40.0
# v59z171 ALERT (USER 2026-11-22: 'address the unaware and streaks behavior, along with the standing behavior'). FACTS [V bf42brain.log 19:40 +
# humans_round.json]: 16 bots died within 15 s of the player's first hit on them, 9 within 1 s; 14 of 16 stood; only 6 had the player as a target /
# heard / reported in the 10 s before that hit; player kills median 34 m, 25 of 48 within 10 s of the previous kill. [V code]: an enemy only heard /
# reported is engaged within HEARD_ENGAGE_M 30 m (bf42brain), sight looks +-FOV_DEG of the body heading - a soldier 10 m from a teammate who was just
# shot kept walking, facing away, until the same shooter hit him (the dead teammate never got to report: hit rows arrive ~1 s late, 9 of 16 were
# dead by then). RULES [D]: (1) a soldier looks toward gunfire: an enemy who hit a soldier of this bot's team within ALERT_MATE_M of it (or the bot
# itself) in the last ALERT_S, or who fired within ALERT_SHOT_M of it in the last ALERT_S, is looked for at ANY bearing once ALERT_TURN_S has
# passed since the first such hit / shot (turning the head; the line-of-sight ray is still required) - seen, the usual fight rules take over;
# (2) a teammate hit within MATE_DANGER_M by a known enemy on foot is immediate danger (danger() -> under-fire cover / the fight's danger mode,
# which picks cover and pose); (3) every such hit tells the victim's team where the shooter is ('matehit' report).
ALERT_MATE_M, ALERT_SHOT_M, ALERT_S, ALERT_TURN_S, MATE_DANGER_M = 30.0, 40.0, 3.0, 0.4, 15.0
HUMAN = "H"   # v36: key of the human player (brainlib/human.py) in sense reports, team memory and targets

# v59z107 SPOTDIST (USER 2026-11-15, on the ray time budget of v59z106: 'keep an eye on the AI's spotting range as ideally we don't want to
# limit the AI's capabilities ... for the sake of optimization. Ideally, we optimize in other ways to both retain performance and bot
# capability'): every SPOT_LOG_S a line with the sight rays asked / left without a reply (a ray the budget held back until its asker gave
# up is a lost look), the distances at which a bot saw an enemy it had not seen for SPOT_NEW_S (median, longest, by band), and the ray
# budget stops in the same time. A measure only - nothing is decided from it. Compare minutes with and without budget stops.
SPOT_LOG_S, SPOT_NEW_S = 60.0, 10.0

# s8t506 PICKREACH. FACT [V offline on pick(), logs]: a man without sight of his target for 1 s took any other enemy in sight as his target, also one beyond the reach of all his weapons; the reach check of the main loop
# then dropped that one and his fight / walk ended 'threat gone' (Foy bot36: fight at 123 m, then 'target at 314 m' with 180 m reach). RULE [D] (switch pickreach): an enemy farther than PICK_NEAR_M that he cannot reach is
# no candidate (his sighting is still reported to the team). 0 = as before
PICKREACH_ON, PICK_NEAR_M = _sw.flag("pickreach", True), 40.0


class Perception:
    def __init__(self, ctx, items, hits, ab):
        self.ctx, self.items, self.hits, self.ab = ctx, items, hits, ab
        self.mem = {1: VDict(), 2: VDict()}      # team -> enemy botIdx -> (x, y, z, time, source)
        self.next = None; self._t = 0.0; self._ts = 0.0; self.prev = {}; self.speed = {}
        self.seen = {}; self._vt = {}; self.vis_rr = 0   # v35: botIdx -> (enemyIdx, time) seen with its own eyes; pair -> last ray time
        ctx.on("shots ", self._shots)
        self.hum = None                    # v36: Human (set by bf42brain.py)
        self.last_shot = {}                # v36u: soldier key -> time of its last recorded shot
        self.seen_all = {}                 # v36y: botIdx -> {enemy key: last time seen with own eyes}
        self.ngun = {}                     # v50d: kind-1 bot driving a stationary gun -> its gunner as a soldier at the gun's seat point (bf42brain)
    def _hb(self):
        h = self.hum
        if not (h and h.pos): return None
        hs = getattr(self, "hum_seat", None)   # v59z170: the player on a map gun -> its seat point (bf42brain.ngun_tick; the reported position is the gun's)
        if hs and hs[0]: return dict(kind=2, x=hs[0][0], y=hs[0][1], z=hs[0][2], ngun=True)
        return dict(kind=2, x=h.pos[0], y=h.pos[1], z=h.pos[2])
    def _obj(self, e):
        if e == HUMAN: return self._hb()
        s_ = getattr(self.ctx, "s_seq", None); c = self.__dict__.get("_ob_c")   # s8t442 SAMEWORK (profile: 900 calls a frame): once per soldier and state packet
        if c is None or c[0] != s_ or c[1] is not self.ngun or s_ is None: c = self._ob_c = (s_, self.ngun, {})
        o = c[2].get(e, c)
        if o is c: o = c[2][e] = self._obj_now(e)
        return o
    def _obj_now(self, e):
        if e in self.ngun: return self.ngun[e]   # v50d: native gunner in a stationary gun
        hl = getattr(self, "health", None)
        if hl is not None and hl.dead(e): return None   # v37c: dead (health 0 / corpse) enemies are no candidates (r48: 2520 per-tick drops)
        return self.ctx.bots.get(e)
    def _soldiers(self):
        """AI soldiers + the human (when known): [(key, dict)]. v59z175 (sim profile: 60270 calls = 24 per tick, 5.97 M health.dead / 4.4 M _team calls
        behind them): cached per state packet (ctx.s_seq) - bots, deaths and the human's row change only with a packet; callers must not change it"""
        s_ = getattr(self.ctx, "s_seq", None); c = self.__dict__.get("_so_c")
        if c is not None and s_ is not None and c[0] == s_ and c[2] is self.ngun: return c[1]
        out = self._soldiers_build()
        if s_ is not None: self._so_c = (s_, out, self.ngun)
        return out
    def _soldiers_build(self):
        hl = getattr(self, "health", None)
        out = [(e, o) for e, o in self.ctx.bots.items() if o["kind"] == 2 and e not in self.ngun and not (hl is not None and hl.dead(e)) and not self._air(e)]   # v57: gunners once (at the seat); v59z143: no plane crews
        out.extend(self.ngun.items())   # v50d: native gunners in stationary guns (kind-1 rows), at the seat point
        hb = self._hb()
        if hb and not self._air(HUMAN): out.append((HUMAN, hb))
        return out
    # v59z143 NO PLANES AS SOLDIERS (USER 2026-11-20: 'the AI infantry (atleast in this Fall Weis FH map) still look at enemy aircraft and attempt
    # to shoot them ... A number of updates ago we removed AI Infantry reacting to planes'). FACTS [V bf42brain.log FH Fall Weiss 20:11-20:19]:
    # 31 of 60 AIM samples had the target more than 20 m above the shooter (bot31 'AIM d=99.0 dy=+74.98 pitch=+14.58', bot14 dy=+79.14); fire-ray
    # checks BLOCKDBG tb=22 46x and tb=48 10x = the Pzl11 / Bf109 pilots (AIRTEST sorties 1 / 4); 'bot31 DANGER: 22 fires toward us'. [V code]:
    # a pilot the brain flies is a brain-seated row (DLL g_bseat keeps kind 2), so _soldiers() listed him as a soldier on foot at the plane's
    # position - v59z117 had only removed hits from planes and the air-raid reaction. RULE [D]: a soldier who sits in a plane (vehicles_<mod>.json
    # vtype fighter / dive bomber / bomber / level bomber; air_fn from bf42brain, the live vehicle crew lists) is no soldier for perception -
    # not seen, not heard, not reported, no danger, never a target; the plane stays a target of AA / MG gun crews (gunner.py, vehicle list).
    def _air(self, e):
        f = getattr(self, "air_fn", None)
        try: return bool(f and f(e))
        except Exception: return False
    def _heli(self, e):
        """s8t444 HELIINF -> (root, height, speed, name) when e is the pilot of a low helicopter (bf42brain heli_fn), else None"""
        f = getattr(self, "heli_fn", None)
        try: return f(e) if f else None
        except Exception: return None
    def heli_pilot(self, e): return self._heli(e)
    def _team(self, i): return (self.hum.team if self.hum and self.hum.pos else None) if i == HUMAN else self.hits.team.get(i)
    def _report(self, team, e, now, src):
        b = self._obj(e)
        if not b or team not in self.mem: return
        if self._air(e): self.ctx.inc("perc_air_skip"); return   # v59z143
        new = e not in self.mem[team]
        self.mem[team][e] = (b["x"], b["y"], b["z"], now, src); self.ctx.inc(f"perc_{src}")
        if new:
            self.ctx.inc("perclog")
            if self.ctx.stats["perclog"] <= 40 or e == HUMAN: self.ctx.log(f"PERCEPTION team{team} learns of {'the HUMAN' if e == HUMAN else f'bot{e}'} by {src}")
    def _mate_hits(self, now):
        """v59z171 rule (3): new hits on soldiers by a known enemy soldier (the hit row's shooter; an unknown one = the human when he is an enemy
        within HUMAN_HIT_M, v58h) -> team report; returns the events of the last ALERT_S [(shooter, victim team, x, z, time, victim)]"""
        ev = self.__dict__.setdefault("_mh_ev", [])
        if self.__dict__.get("_mh_t") == now: return ev
        self._mh_t = now; done_ = self.__dict__.setdefault("_mh_done", {}); hb = None
        for vi, lh in list(self.hits.last_hit.items()):
            if len(lh) < 4 or now - lh[0] > ALERT_S or lh[2] not in ("inf", "?", "armor", "veh") or done_.get(vi) == lh[0]: continue
            done_[vi] = lh[0]; tv = self._team(vi)
            if tv not in (1, 2): continue
            p = self.ctx.bots.get(vi); xz = (p["x"], p["z"]) if p and p.get("x") is not None else self.prev.get(vi)
            if not xz: continue
            sh = lh[3]
            if sh is None:
                hb = hb or self._hb()
                if hb and self._team(HUMAN) not in (None, tv) and math.hypot(hb["x"] - xz[0], hb["z"] - xz[1]) <= HUMAN_HIT_M: sh = HUMAN
            if sh is None or self._team(sh) in (None, tv) or self._air(sh): continue
            ev.append((sh, tv, xz[0], xz[1], lh[0], vi)); self._report(tv, sh, now, "matehit")
        ev[:] = [q for q in ev if now - q[4] <= ALERT_S]
        al_ = self.__dict__.get("_al_ray")
        if al_ and len(al_) > 400:
            for k_ in [k_ for k_, t_ in al_.items() if now - t_ > 2.0]: al_.pop(k_, None)
        return ev
    def _mate_near(self, i, b, ti, e, now):
        """v59z171 rule (2): metres to the nearest teammate (not bot i) that enemy e hit in the last DANGER_HIT_S within MATE_DANGER_M, else None"""
        best = None
        for sh, tv, x, z, t, vi in self._mate_hits(now):
            if sh != e or tv != ti or vi == i or now - t > DANGER_HIT_S: continue
            dm = math.hypot(x - b["x"], z - b["z"])
            if dm <= MATE_DANGER_M and (best is None or dm < best): best = dm
        return best
    def alerted(self, ti, bx, bz, e, d, now):
        """v59z171 rule (1): a bot of team ti at (bx, bz) has turned toward enemy e's gunfire (e d metres away) -> True"""
        ls = self.last_shot.get(e)
        if ls is not None and d <= ALERT_SHOT_M and now - ls < ALERT_S and now - self.__dict__.get("_shot0", {}).get(e, now) >= ALERT_TURN_S: return True
        r2 = ALERT_MATE_M * ALERT_MATE_M
        for sh, tv, x, z, t, vi in self._mate_hits(now):
            if sh == e and tv == ti and now - t >= ALERT_TURN_S and (x - bx) ** 2 + (z - bz) ** 2 <= r2: return True
        return False
    def _near(self, team, x, z, r):
        r2 = r * r
        for j, b in self.ctx.bots.items():
            if b["kind"] == 2 and self._team(j) == team and (b["x"] - x) ** 2 + (b["z"] - z) ** 2 <= r2: return True
        return False
    def _shots(self, data):
        try: tot = int(data.split("total=")[1].split()[0])
        except (IndexError, ValueError): return
        if self.next is None: self.next = tot; return
        body2i = {inv["body"]: i for i, inv in self.items.inv.items() if inv.get("body")}
        if self.hum and self.hum.body and self.hum.pos: body2i[self.hum.body] = HUMAN
        for ent in data.split("|", 1)[1].split():
            q, body, age = ent.split(","); q = int(q); self.next = max(self.next, q + 1)
            e = body2i.get(int(body, 16)); te = self._team(e) if e is not None else None
            b = self._obj(e) if e is not None else None
            if e is None or te is None or b is None: self.ctx.inc("shots_unmapped"); continue
            self.ctx.inc("shots_heard_src")
            if e == HUMAN: self.ctx.inc("human_shots")
            t_ = __import__("time").time()
            if t_ - self.last_shot.get(e, -1e9) > ALERT_S: self.__dict__.setdefault("_shot0", {})[e] = t_   # v59z171: start of this firing (alert turn time)
            self.last_shot[e] = t_                              # v36u: when each soldier last fired (danger estimate)
            for t in (1, 2):
                if t != te and self._near(t, b["x"], b["z"], SHOT_M): self._report(t, e, __import__("time").time(), "shot")
    def tick(self, now):
        if now - self._ts > 0.3: self._ts = now; self.ctx.send(f"shots {self.next or 0}")
        if now - self._t < 0.5: return
        dt = now - self._t if self._t else 0.5; self._t = now
        for i, b in self._soldiers():
            p = self.prev.get(i)
            if p: self.speed[i] = math.hypot(b["x"] - p[0], b["z"] - p[1]) / max(0.1, dt)
            self.prev[i] = (b["x"], b["z"])
        for e, b in self._soldiers():                      # footsteps
            te, sp = self._team(e), self.speed.get(e, 0.0)
            if te is None or sp < WALK_MPS: continue
            r = RUN_M if sp > RUN_MPS else WALK_M
            for t in (1, 2):
                if t != te and self._near(t, b["x"], b["z"], r): self._report(t, e, now, "step")
        for j, b in (self.ctx.bots.items() if getattr(self, "use_native", True) else ()):   # sight: native threats of teammates (v36k: optional)
            if b["kind"] != 2 or not b.get("t") or b.get("tb") is not None: continue
            af_ = getattr(self, "air_at", None)
            if af_ is not None and af_(*b["t"]): self.ctx.inc("perc_native_air_skip"); continue   # v59z143: the game AI's threat is a plane
            tj = self._team(j)
            if tj is None: continue
            tx, ty, tz = b["t"]; hit = False
            for e, o in self._soldiers():                  # v36: incl. the human
                if self._team(e) not in (None, tj) and (o["x"] - tx) ** 2 + (o["z"] - tz) ** 2 <= SEEN_M ** 2: self._report(tj, e, now, "seen"); hit = True; break
            if not hit and not (self.hum and self.hum.pos) and not any((o["x"] - tx) ** 2 + (o["z"] - tz) ** 2 <= SEEN_M ** 2 for o in self.ctx.bots.values()):   # v36: only while the human is not tracked directly
                # v35e (user 20:49: a human player can run through brain bots): a native threat with NO AI soldier there = a non-bot soldier
                # (the human player). Shared with the team as ('h', j): aim via bot j's native threat handle (DLL v75 aimt 10001 + j).
                key = ("h", j); new = key not in self.mem[tj]; self.mem[tj][key] = (tx, ty, tz, now, "human"); self.ctx.inc("perc_human")
                if new:
                    self.ctx.inc("perclog")
                    if self.ctx.rn("perclog") <= 40: self.ctx.log(f"PERCEPTION team{tj} learns of a non-bot soldier via bot{j}'s native threat")
        for t in self.mem:
            for e in [e for e, v in self.mem[t].items() if now - v[3] > MEM_S or (not isinstance(e, tuple) and (self._obj(e) is None or self._obj(e)["kind"] != 2 or self._air(e)))]: self.mem[t].pop(e)   # v59z143: + plane crews
    def vision(self, now, controlled):
        """v35: brain soldiers look for enemies themselves (field of view + line of sight rays) instead of waiting for the native perception.
        A sighting goes to the bot (immediate target) and to its team memory ('vision')."""
        import math as _m
        from .core import CHEST
        from .core import BODY_VT
        pv = getattr(self, "vis_pend", None)   # v48r: rays submitted last tick -> process when all replies are in (cap 0.3 s); never block
        if pv is not None:
            gm, reqs0, t0 = pv
            if not self.ctx.ray_ready(gm) and now - t0 < 0.3: return
            self.vis_pend = None; self._vis_apply(self.ctx.ray_take(gm), reqs0, now, BODY_VT)
        reqs = {}; bots = [(i, b) for i, b in self.ctx.bots.items() if b["kind"] == 2 and controlled(i)]
        if not bots: return
        n = len(bots); start = self.vis_rr % n; self.vis_rr += 1; foes_ = {}; gap_ = gn_ = 0
        if EYESFAST: start = self.__dict__.get("vis_at", 0) % n   # s8t442: goes on after the last man who had his turn (was: one man further each time - with full batches the men behind waited longest)
        def foes(ti):   # s8t442 SAMEWORK (profile: 3916 team lookups a frame): the soldiers of the other team once per team and tick
            r_ = foes_.get(ti)
            if r_ is None:
                r_ = foes_[ti] = []
                for e, o in self._soldiers():
                    te = self._team(e)
                    if te is not None and te != ti: r_.append((e, o, o["x"], o["z"]))
            return r_
        vt_ = self._vt
        if self.vis_rr % 2 == 0:   # v59z98: close enemies first
            ps_ = getattr(self, "poses", None)
            for i, b in bots:
                # v59z210 (USER 2026-11-29 Omaha test: 'There was a axis bot on the MG on the bottom floor of the right bunker. It did not fire at me. I
                # killed the bot with a grenade'). FACTS [V bf42brain.log 20:41:49-56]: bot15 mounted the MG34 at (1059,31.7,1132), tracked the player
                # as a KNOWN target 7 s (yaw err -9.7..+7.6 inside its +-60 limits), 'fire 0' throughout - fire needs a sight within SEEN_S and it had
                # none ('ownSeen=H@7.3s'), the player walked into the gun room at 20:41:52; all round, map-gun gunners picked 1675 SEEN targets beyond
                # 60 m but 2 under 20 m. [V code] this close-enemy pass skipped every seated bot. NOW: seated bots (map guns, vehicle seats) take part,
                # all round (no FOV test, as the main pass), the ray from outside the own hull where ray_off is set
                seat_ = b.get("veh") not in (None, "0x00000000", "0")
                if seat_ and not CLOSE_SEATED: continue
                ti = self._team(i)
                if ti is None: continue
                bx, bz, bh = b["x"], b["z"], b["hd"]
                for e, o, ox, oz in foes(ti):
                    dx, dz = ox - bx, oz - bz
                    if dx > CLOSE_VIS_M or dx < -CLOSE_VIS_M or dz > CLOSE_VIS_M or dz < -CLOSE_VIS_M: continue
                    d = _m.hypot(dx, dz)
                    if d > CLOSE_VIS_M or d < 0.5 or now - self._vt.get((i, e), 0) <= CLOSE_EVERY_S: continue
                    if not seat_ and d > PERIPH_M and abs(((_m.degrees(_m.atan2(dx, dz)) - bh) + 180) % 360 - 180) > FOV_DEG:
                        if not self.alerted(ti, bx, bz, e, d, now): continue
                        self.__dict__.setdefault("_al_ray", {})[(i, e)] = now; self.ctx.inc("alert_rays")   # v59z171 rule (1)
                    dyp = ps_.dy(e) if ps_ else 0.0
                    hs_ = self._heli(e); ty_ = o["y"] + (HELI_EYE_Y if hs_ else CHEST + dyp); cut_ = HELI_RAY_SHORT_M if hs_ else 0.3   # s8t444 HELIINF
                    self._vt[(i, e)] = now; ex = (bx, b["y"] + 0.65, bz); v = (o["x"] - ex[0], ty_ - ex[1], o["z"] - ex[2])
                    L = _m.sqrt(v[0]**2 + v[1]**2 + v[2]**2)
                    ro_ = (b.get("ray_off") or 0.0) if seat_ else 0.0
                    if ro_ and L > ro_ + 1.5:   # as the main pass: start outside the own hull
                        ex = (ex[0] + v[0] / L * ro_, ex[1] + v[1] / L * ro_, ex[2] + v[2] / L * ro_); v = (o["x"] - ex[0], ty_ - ex[1], o["z"] - ex[2]); L = _m.sqrt(v[0]**2 + v[1]**2 + v[2]**2)
                    if seat_: self.ctx.inc("vis_close_rays_seated")
                    if L < cut_ + 0.3: continue
                    f = (L - cut_) / L; reqs[f"e{i}_{e}"] = (i, ex, (v[0]*f, v[1]*f, v[2]*f)); self.ctx.inc("vis_close_rays")
                    if len(reqs) >= CLOSE_RAYS: break
                if len(reqs) >= CLOSE_RAYS: break
        for k in range(n):
            i, b = bots[(start + k) % n]; ti = self._team(i); self.vis_at = start + k + 1
            if ti is None: continue
            pl = self.ctx.plan.get(i)
            near_only = None
            if pl and pl.get("state") == "FIGHT" and pl.get("vis") and b.get("t"):   # v36d (user 21:44: a fighting bot ignored the human next to it):
                near_only = _m.hypot(b["t"][0] - b["x"], b["t"][2] - b["z"]) - NEARER_M  # keep looking, but only for enemies clearly closer
                if near_only < 0.5: continue
            cands = []; nest_ = None; vf_ = getattr(self, "vfire", None); vf_ = vf_ if vf_ is not None and vf_.nests and b.get("veh") in (None, "0x00000000", "0") else None   # s8t498 NESTPRIO (rule in vehfire.py)
            # v59z31 (USER s8t62: 'This allied Sherman is ignoring all the enemy infantry' / 'Tanks in general don't seem to react to infantry very
            # fast'). FACT [V code]: a tank's soldier targets are only the soldiers its crew bot saw (crew.targets_for <- seen_all), and the crew
            # looked like a soldier on foot: 70 m, +-75 deg of the body heading. Vehicle crews now look VIS_VEH_M all round [D]
            inveh_ = b.get("veh") not in (None, "0x00000000", "0")
            vm_ = VIS_VEH_M if inveh_ else VIS_M
            if inveh_ and FOGGUN_ON and CREW_SOLDIER_M: vm_ = min(vm_, CREW_SOLDIER_M)   # s8t447 FOGGUN: a crew sees MEN only so far into the fog
            bx, bz = b["x"], b["z"]
            for e, o, ox, oz in foes(ti):
                dx = ox - bx
                if dx > vm_ or dx < -vm_: continue
                dz = oz - bz
                if dz > vm_ or dz < -vm_: continue
                d = _m.hypot(dx, dz)
                ne_ = vf_ is not None and vf_.nest(e, ti, now)
                if d > vm_ or d < 0.5 or (near_only is not None and d > near_only and not ne_) or now - vt_.get((i, e), 0) <= VIS_EVERY_S: continue
                off = 0.0 if inveh_ else abs(((_m.degrees(_m.atan2(dx, dz)) - b["hd"]) + 180) % 360 - 180)
                if ne_ and off <= FOV_DEG and (nest_ is None or d < nest_[1]): nest_ = (e, d)
                if off <= FOV_DEG or d <= PERIPH_M: cands.append((d, e, o))   # v58q: + PERIPH_M
                elif self.alerted(ti, b["x"], b["z"], e, d, now): cands.append((d, e, o)); self.__dict__.setdefault("_al_ray", {})[(i, e)] = now; self.ctx.inc("alert_rays")   # v59z171 rule (1)
            if LOOKFAIR_ON:   # s8t490 (rule at LOOKFAIR_ON)
                lt_ = (self.ctx.__dict__.get("look_tgt") or {}).get(i); pk_ = look_pick(cands, lambda e_, i_=i: now - vt_.get((i_, e_), 0), lt_[0] if lt_ is not None and now - lt_[1] < 1.0 else (nest_[0] if nest_ is not None else None))
                if nest_ is not None: self.ctx.inc("nest_look")
                for c_ in pk_:
                    if c_[3]: self.__dict__.setdefault("_look3", {})[(i, c_[1])] = now; self.ctx.inc("eyes_third")
                if len(cands) > LOOK_N: self.ctx.inc("eyes_more"); self.ctx.inc("eyes_waiting", len(cands) - LOOK_N)
                pk_ = [c_[:3] for c_ in pk_]
            else: pk_ = sorted(cands, key=lambda c_: c_[0])[:2]
            for d, e, o in pk_:   # v47w: by distance only (r1: ties compared "H" with an int -> TypeError)
                ps_ = getattr(self, "poses", None); dyp = ps_.dy(e) if ps_ else 0.0   # v37d: ray at the body by its pose
                g_ = now - vt_.get((i, e), 0)
                if g_ < 3.0: gap_ += g_; gn_ += 1
                hs_ = self._heli(e); ty_ = o["y"] + (HELI_EYE_Y if hs_ else CHEST + dyp); cut_ = HELI_RAY_SHORT_M if hs_ else 0.3   # s8t444 HELIINF
                self._vt[(i, e)] = now; ex = (b["x"], b["y"] + 0.65, b["z"]); v = (o["x"] - ex[0], ty_ - ex[1], o["z"] - ex[2])
                L = _m.sqrt(v[0]**2 + v[1]**2 + v[2]**2); ro = b.get("ray_off") or 0.0
                if ro and L > ro + 1.5:   # v53 crew (brainlib/crew.py): the ray starts outside the own hull [U whether needed]
                    ex = (ex[0] + v[0] / L * ro, ex[1] + v[1] / L * ro, ex[2] + v[2] / L * ro); v = (o["x"] - ex[0], ty_ - ex[1], o["z"] - ex[2]); L = _m.sqrt(v[0]**2 + v[1]**2 + v[2]**2)
                if L < cut_ + 0.3: continue
                if hs_: self.ctx.inc("perc_heli_rays")
                f = (L - cut_) / L
                reqs[f"e{i}_{e}"] = (i, ex, (v[0]*f, v[1]*f, v[2]*f))
            if len(reqs) >= VIS_RAYS: break
        if not reqs: return
        self.ctx.inc("vis_rays", len(reqs)); self.ctx.inc("eyes_batches")
        if gn_: self.ctx.inc("eyes_gap_ms", int(1000 * gap_)); self.ctx.inc("eyes_gap_n", gn_)   # s8t442: time between two looks at the same enemy
        if ASYNC: self.vis_pend = (self.ctx.ray_submit(reqs, prio=0), reqs, now); return   # s8t334: prio 0 = the normal queue, ahead of the searches (core.RAY_PRIO)
        self._vis_apply(self.ctx.cast_batch(reqs), reqs, now, BODY_VT)
    def _veg_hid(self, i, e, ex, v, L):
        """s8t447 VEGSIGHT (rules at VEGSIGHT_ON): True when the clear sight ray of bot i to e runs through VEG_BLOCK_M or more of foliage"""
        vg = self.__dict__.get("veg")
        if vg is None or not VEGSIGHT_ON or L <= VEG_NEAR_M: return False
        ls = self.last_shot.get(e)
        if ls is not None and __import__("time").time() - ls < VEG_SHOT_S and L <= VEG_SHOT_M: self.ctx.inc("vis_veg_flash"); return False   # his muzzle flash
        vr_ = None   # s8t449 VEGGUN / VEGVEH: the vehicle row of a man in a vehicle
        if e != HUMAN and (self.ctx.bots.get(e) or {}).get("veh") not in (None, "0x00000000", "0"):   # a man in a vehicle: the hull shows (before s8t449)
            vr_ = self._veg_veh(e) if VEGGUN_ON else None
            if vr_ is None or (vr_.get("mobile") and not VEGVEH_ON): return False
        if e == HUMAN:
            vl_ = getattr(self, "veh_list", None)
            if vl_ is not None and any("H" in (w_.get("crew") or []) for w_ in vl_.v.values()):
                vr_ = self._veg_veh(HUMAN) if VEGGUN_ON else None
                if vr_ is None or (vr_.get("mobile") and not VEGVEH_ON): return False
        try: h = vg.hidden(ex[0], ex[1], ex[2], ex[0] + v[0], ex[1] + v[1], ex[2] + v[2], VEG_BLOCK_M)
        except Exception: self.ctx.inc("vis_veg_exc"); return False
        if h < VEG_BLOCK_M: return False
        if vr_ is not None and vr_.get("mobile"):   # s8t449 VEGVEH: the top of his hull must be hidden too
            from .vehicles import veg_top as _vt
            try: h2 = vg.hidden(ex[0], ex[1], ex[2], ex[0] + v[0], float(vr_["y"]) + _vt(vr_), ex[2] + v[2], VEG_BLOCK_M)
            except Exception: self.ctx.inc("vis_veg_exc"); return False
            if h2 < VEG_BLOCK_M: self.ctx.inc("vis_veg_hull_shows"); return False
            if VEGLINES_ON and not veg_side_hidden(vg, ex, v, VEG_VEH_SIDE_M): self.ctx.inc("vis_veg_around"); return False
            self.ctx.inc("vis_veg_hidden_inveh")
        elif VEGLINES_ON:   # s8t449 VEGLINES (rules at VEGLINES_ON): a man (on foot or at a gun) shows over / around the bush
            o_ = self._obj(e); ps_ = getattr(self, "poses", None); ps_ = ps_.pose.get(e) if ps_ is not None else None
            if o_ is not None and o_.get("y") is not None:
                ty_ = float(o_["y"]) - VEG_FOOT_DY + VEG_HEAD_H[ps_[0] if ps_ and ps_[0] in (0, 1, 2) else 0]
                try: h2 = vg.hidden(ex[0], ex[1], ex[2], ex[0] + v[0], ty_, ex[2] + v[2], VEG_BLOCK_M)
                except Exception: self.ctx.inc("vis_veg_exc"); return False
                if h2 < VEG_BLOCK_M: self.ctx.inc("vis_veg_over"); return False
            if not veg_side_hidden(vg, ex, v, VEG_SIDE_M): self.ctx.inc("vis_veg_around"); return False
        self.ctx.inc("vis_veg_hidden" if e != HUMAN else "vis_veg_hidden_h"); return True
    def _veg_veh(self, e):
        """s8t449 VEGGUN / VEGVEH (rules at VEGGUN_ON / VEGVEH_ON): the vehicle row e sits in (mobile False = a stationary weapon), or None"""
        vl_ = getattr(self, "veh_list", None)
        if vl_ is None: return None
        for w_ in vl_.v.values():
            if e in (w_.get("crew") or []):
                self.ctx.inc("vis_veg_inveh" if w_.get("mobile") else "vis_veg_gunseat"); return w_
        return None
    def _vis_apply(self, res, reqs, now, BODY_VT):
        import math as _m
        for key, (i, ex, v) in reqs.items():
            r = res.get(key); e = key.split("_")[1]; e = HUMAN if e == HUMAN else int(e); L = _m.sqrt(sum(c * c for c in v))
            sd = self.__dict__.setdefault("_sd", dict(t=now, asked=0, lost=0, seen=0, first=[], stops=self.ctx.stats.get("ray_flush_budget", 0)))   # v59z107 SPOTDIST
            sd["asked"] += 1
            if r is None: sd["lost"] += 1
            if r is not None and (r[0] == 0 or (len(r) > 2 and r[2] == BODY_VT and r[1] >= L - 1.5)) and not self._veg_hid(i, e, ex, v, L):   # s8t447 VEGSIGHT
                sd["seen"] += 1
                if now - self.seen_all.get(i, {}).get(e, -1e9) > SPOT_NEW_S: sd["first"].append(L)
                ar_ = self.__dict__.get("_al_ray", {}).pop((i, e), None)
                if ar_ is not None and now - self.seen_all.get(i, {}).get(e, -1e9) > 1.0:   # v59z171: spotted only because it turned toward the gunfire
                    self.ctx.inc("alert_seen")
                    if self.ctx.rn("alert_seen") <= 30: self.ctx.log(f"ALERT bot{i} turns toward the gunfire and sees {e} at {L:.0f} m")
                if LOOKFAIR_ON and self.__dict__.get("_look3", {}).pop((i, e), None) is not None:   # s8t490: what the third look finds
                    self.ctx.inc("eyes_third_seen")
                    if now - self.seen_all.get(i, {}).get(e, -1e9) > 2.0: self.ctx.inc("eyes_third_new")
                prev = self.seen.get(i); self.seen[i] = (e, now); self.ctx.inc("vis_seen")
                self.seen_all.setdefault(i, {})[e] = now                # v36y: every enemy this bot saw, with time
                ti = self._team(i)
                if ti: self._report(ti, e, now, "vision")
        sd = self.__dict__.get("_sd")
        if sd is not None and now - sd["t"] >= SPOT_LOG_S:
            f = sorted(sd["first"]); n = len(f); st_ = self.ctx.stats.get("ray_flush_budget", 0)
            bk = [sum(1 for d in f if lo <= d < hi) for lo, hi in ((0, 50), (50, 100), (100, 200), (200, 300), (300, 1e9))]
            self.ctx.log(f"SPOTDIST {now - sd['t']:.0f} s: sight rays asked {sd['asked']}, no reply {sd['lost']} ({100.0 * sd['lost'] / max(1, sd['asked']):.0f} %), enemy seen {sd['seen']} | first sightings {n}"
                         + (f": median {f[n // 2]:.0f} m, longest {f[-1]:.0f} m, 0-50 m {bk[0]} / 50-100 {bk[1]} / 100-200 {bk[2]} / 200-300 {bk[3]} / 300+ {bk[4]}" if n else "")
                         + f" | ray budget stops in this time {st_ - sd['stops']}")
            self.ctx.inc("spot_first", n); self.ctx.inc("spot_first_200", bk[3] + bk[4]); self.ctx.inc("spot_rays_lost", sd["lost"]); self.ctx.inc("spot_rays_asked", sd["asked"])
            self._sd = dict(t=now, asked=0, lost=0, seen=0, first=[], stops=st_)
    def pick(self, i, b, now):
        """v36y (user 23:39: a bot 'frantically looked left and right' - log: its target changed every 2 s between enemies it saw in turn,
        bot19 29 -> 0 -> 26, bot12 2 -> 1 -> 25, while the human was 4-8 m away and in team memory). Stable choice among enemies seen < 1 s
        and enemies the team heard/saw < LIVE_S within CLOSE_HEARD_M: keep the current target (b['tb']) while it is a candidate unless another
        is NEARER_M closer; else the nearest. -> (x, y, z, key) or None."""
        cands = {}
        for e, t in list(self.seen_all.get(i, {}).items()):
            if now - t < 1.0: cands[e] = "seen"
        for e, v in (self.mem.get(self._team(i)) or {}).items():
            if isinstance(e, tuple) or now - v[3] >= LIVE_S: continue
            o = self._obj(e)
            if o and math.hypot(o["x"] - b["x"], o["z"] - b["z"]) <= CLOSE_HEARD_M: cands.setdefault(e, "near")
        best = None; cur = None; pf = getattr(self, "prio_fn", None); ti_ = self._team(i); rn_ = getattr(self, "reach_fn", None)
        vf_ = getattr(self, "vfire", None); vf_ = vf_ if vf_ is not None and vf_.nests and b.get("veh") in (None, "0x00000000", "0") else None
        lh_ = self.hits.last_hit.get(i); sh_ = lh_[3] if (lh_ and len(lh_) > 3 and now - lh_[0] < SHOOTER_S) else None   # v59z127 threat: who shot me
        if HITPICK_ON and sh_ is not None and sh_ not in cands and self._team(sh_) not in (None, ti_):   # s8t367 hitswitch (rule at HITPICK_ON)
            o_ = self._obj(sh_); rf_ = getattr(self, "reach_fn", None)
            if o_ and o_.get("x") is not None and (rf_ is None or rf_(i, b, o_, sh_)): cands[sh_] = "shot"; self.ctx.inc("pick_shooter_cand")
        cr_ = getattr(self, "range_fn", None) if PICKREACH_ON else None
        for e in cands:
            o = self._obj(e)
            if not o or o["kind"] != 2 or self._air(e): continue   # v59z143
            d = math.hypot(o["x"] - b["x"], o["z"] - b["z"])
            if cr_ is not None and d > PICK_NEAR_M and not cr_(i, b, o): self.ctx.inc("pick_out_of_reach"); continue   # s8t506 PICKREACH
            if pf is not None and pf(e, ti_): d -= PRIO_AT_M; self.ctx.inc("pick_at_near_tank")   # v53k: AT soldier near a friendly vehicle counts PRIO_AT_M nearer
            if vf_ is not None and d > _vf.NEST_FREE_M and vf_.nest(e, ti_, now) and (rn_ is None or rn_(i, b, o, e)): d = max(_vf.NEST_FREE_M, d - _vf.NEST_PRIO_M); self.ctx.inc("pick_nest")   # s8t498 NESTPRIO
            if sh_ is not None and sh_ == e: d -= PRIO_SHOOTER_M; self.ctx.inc("pick_shooter")   # v59z127: the enemy who just hit this bot is the bigger threat
            hs_ = self._heli(e)
            if hs_ is not None:   # s8t444 HELIINF (rule at HELI_PRIO_M): ground threats first, unless the helicopter is the threat now
                if (sh_ is not None and sh_ == e) or (d < HELI_NEAR_M and hs_[1] < HELI_LOW_H and hs_[2] < HELI_SLOW_MPS): self.ctx.inc("pick_heli_threat")
                else: d += HELI_PRIO_M; self.ctx.inc("pick_heli_later")
            if e == b.get("tb"): cur = (d, e, o)
            if best is None or d < best[0]: best = (d, e, o)
        if best is None: return None
        if cur is not None and best[0] > cur[0] - NEARER_M: best = cur
        return (best[2]["x"], best[2]["y"], best[2]["z"], best[1])
    def danger(self, i, b, now, hits=None, veh=True):
        """v36u (user 23:25: cover vs accuracy is situational - under immediate threat take cover and accept a worse shot; unseen, take
        time for an accurate shot). -> reason string if bot i is in immediate danger, else ''. Signals (all from logged facts, the
        combination and thresholds are DESIGN): hit in the last DANGER_HIT_S; an enemy within DANGER_M whose native threat position is
        this bot (it is targeting us); an enemy that fired in the last DANGER_SHOT_S and faces us within DANGER_FACE_DEG (bots: heading
        from the B row; the human: no heading known -> its shots count when within DANGER_M)."""
        lh = (hits.foot_hit(i) if hasattr(hits, "foot_hit") else hits.last_hit.get(i)) if hits else None   # v59z117: a hit from a plane is none
        dd_ = self.__dict__.setdefault("danger_d", {}); dd_[i] = 0.0   # s8t334: metres to the named threat (0 = a hit; fight.CLOSE_DANGER_M)
        if lh and now - lh[0] < DANGER_HIT_S and len(lh) > 3 and lh[3] is not None:
            # v59z59 (USER s8t115: 'A lot of bots that I killed seemed to be ignoring me? Facing the wrong direction, not moving or reacting as I shot
            # them'. FACTS [V s8t115 log]: 72 UNDERFIRE 'hit - threat position unknown'; of 13 UNDERFIRE starts right after a player hit, 11 had no
            # threat position; player kills avg 161 m (up to 336 m, 16 of 32 from a stolen Chi-ha) while HUMAN_HIT_M was 300 and the game's hit row
            # names the shooter): the shooter in the hit row is the threat - a soldier knows the direction a round came from [D]
            ti_ = self._team(i); sh = lh[3]
            if sh == "H":
                if self._team(HUMAN) not in (None, ti_):
                    if ti_ in (1, 2): self._report(ti_, HUMAN, now, "hit")
                    self._attacker(i, b, HUMAN, now)   # v59z100
                    self.ctx.inc("danger_hit_human_row"); return "hit by the human"
            elif sh in self.ctx.bots and self._team(sh) not in (None, ti_):
                if ti_ in (1, 2): self._report(ti_, sh, now, "hit")
                self._attacker(i, b, sh, now)   # v59z100
                self._fight_note(i, ti_, math.hypot(self.ctx.bots[sh]["x"] - b["x"], self.ctx.bots[sh]["z"] - b["z"]), now)
                self.ctx.inc("danger_hit_shooter"); return f"hit by {sh}"
        if lh and now - lh[0] < DANGER_HIT_S:
            # v58h (USER 2026-11-02 s7t31, playing Axis: bots ignored his fire at a distance and kept running straight at their destination). FACT
            # s7t31: hits by team 1 = 37 bot / 61 unknown shooter ('?' = shooter not in hits.pid - the human is never there); 21 UNDERFIRE plans
            # 'hit, position unknown' zig-zagged on toward the objective. A hit from an unknown shooter while the human is an enemy within
            # HUMAN_HIT_M -> the human is the threat (position known) and the bot's team learns of him [D]
            hb = self._hb() if lh[2] == "?" else None
            if hb and self._team(HUMAN) not in (None, self._team(i)):
                d_h = math.hypot(hb["x"] - b["x"], hb["z"] - b["z"])
                if d_h <= HUMAN_HIT_M:
                    self.ctx.inc("danger_hit_human"); ti_ = self._team(i)
                    if ti_ in (1, 2): self._report(ti_, HUMAN, now, "hit")
                    self._attacker(i, b, HUMAN, now)   # v59z100
                    return f"hit by the human, {d_h:.0f} m"
            return "hit"
        ti = self._team(i); vf_ = getattr(self, "vfire", None); best_ = vf_.of(i, now, DANGER_SHOT_S) if veh and vf_ is not None else None   # s8t495 VEHFIRE (1): a round of a vehicle's gun just went by
        if best_: best_ = (best_[0], f"{best_[1]}, {best_[0]:.0f} m", True); self.ctx.inc("danger_vehfire")
        hf_, hv_ = _vf.human_dir(self.ctx, vf_)   # s8t495 (3)
        # v59z100: the NEAREST threat is named (was: the first in the soldier list - bot17 reacted to bot30 at 79 m while the player fired at it from 34 m)
        for e, o in self._soldiers():
            if self._team(e) in (None, ti): continue
            d = math.hypot(o["x"] - b["x"], o["z"] - b["z"])
            if best_ is not None and d >= best_[0]: continue
            hf = hf_ if e == HUMAN else None
            if d > (DANGER_HUMAN_M if hf and not hv_ else DANGER_M): continue
            aware = None
            t = o.get("t")
            if t and (t[0] - b["x"]) ** 2 + (t[2] - b["z"]) ** 2 <= SEEN_M ** 2: aware = f"targeted by {e}"
            elif now - self.last_shot.get(e, -1e9) < DANGER_SHOT_S:
                if e == HUMAN and hf:   # v58i (USER 2026-11-02: misses beyond 80 m must register; DLL v103f sends the human's matrix forward x z)
                    off = abs(((math.degrees(math.atan2(b["x"] - o["x"], b["z"] - o["z"])) - math.degrees(math.atan2(hf[0], hf[1]))) + 180) % 360 - 180)
                    if off <= DANGER_HUMAN_DEG: aware = f"human fires toward us ({off:.0f} deg)"
                    elif d <= DANGER_NEAR_M and not hv_: aware = "human fired nearby"   # s8t333: 'nearby' keeps 80 m when a lethal mod widens DANGER_M
                elif e == HUMAN and d <= DANGER_NEAR_M: aware = "human fired nearby"
                else:
                    off = abs(((math.degrees(math.atan2(b["x"] - o["x"], b["z"] - o["z"])) - o.get("hd", 999)) + 180) % 360 - 180)
                    if off <= DANGER_FACE_DEG: aware = f"{e} fires toward us"
            if not aware:   # v59z171 rule (2): the shooter's name first - bf42brain._uf_threat takes the first number (or 'human') as the threat
                dm_ = self._mate_near(i, b, ti, e, now)
                if dm_ is not None: aware = f"{'the human' if e == HUMAN else e} hit a teammate {dm_:.0f} m away"; self.ctx.inc("danger_matehit")
            if not aware: continue
            # v36u2 (user 23:26: only an enemy that could QUICKLY kill us is an immediate threat): its weapon's modelled time-to-kill at this
            # distance (weapons.ttk, stats from the game data; the human's weapon is not known -> counts as a threat)
            tk = self.ttk_of(e, d) if getattr(self, "ttk_of", None) else None
            if tk is None or tk <= DANGER_TTK_S: best_ = (d, f"{aware}, {d:.0f} m, ttk {'?' if tk is None else '%.1f s' % tk}"); continue
            self.ctx.inc("danger_slow_threat")
        dd_[i] = best_[0] if best_ else None
        if best_ and len(best_) < 3: self._fight_note(i, ti, best_[0], now)
        return best_[1] if best_ else ""
    def _fight_note(self, i, t, d, now):
        """s8t490 KITRANGE: from how far the men of team t are fired at (one entry per man every FIGHT_GAP_S)"""
        L = self.__dict__.setdefault("fight_l", {}); g = self.__dict__.setdefault("fight_g", {})
        if t in (1, 2) and now - g.get(i, -1e9) >= FIGHT_GAP_S: g[i] = now; q = L.setdefault(t, []); q.append((now, d)); del q[:-400]
    def fight_dist(self, t, now):
        """s8t490: the median distance the team's men were fired at from in the last FIGHT_WIN_S, None below FIGHT_MIN_N entries"""
        q = [d for t0, d in self.__dict__.get("fight_l", {}).get(t, ()) if now - t0 <= FIGHT_WIN_S]
        return sorted(q)[len(q) // 2] if len(q) >= FIGHT_MIN_N else None
    def _attacker(self, i, b, e, now):
        """v59z100 (rule at ATTACK_M): the enemy e who just hit bot i from within ATTACK_M counts as seen by it"""
        o = self._obj(e)
        if not o or o.get("kind") != 2 or o.get("x") is None: return
        if math.hypot(o["x"] - b["x"], o["z"] - b["z"]) > ATTACK_M: self.ctx.inc("attacker_far"); return
        sa = self.seen_all.setdefault(i, {})
        if now - sa.get(e, -1e9) > 1.0:
            self.ctx.inc("attacker_seen")
            if self.ctx.rn("attacker_seen") <= 40: self.ctx.log(f"ATTACKER bot{i} hit by {e} from {math.hypot(o['x'] - b['x'], o['z'] - b['z']):.0f} m, not in its sight -> counts as seen (it turns on him)")
        sa[e] = now; pv = self.seen.get(i)
        if pv is None or pv[0] == e or now - pv[1] > 1.0: self.seen[i] = (e, now)   # an enemy really in sight keeps this slot
    def near_known(self, i, b, now, max_age=MEM_S, above=None):
        """v58q: distance to the nearest enemy soldier in this bot's TEAM memory (own / teammates' sightings, footsteps, shots) not older than
        max_age, at its REMEMBERED position (no live position -> no knowledge the team does not have) -> metres or None"""
        t = self._team(i); best = None
        for e, (x, y, z, tm, src) in (self.mem.get(t) or {}).items():
            if now - tm > max_age: continue
            if not isinstance(e, tuple):
                o_ = self._obj(e)
                if o_ is None or o_.get("veh") not in (None, "0x00000000", "0"): continue   # dead / gone; v58r audit: a vehicle crew is no soldier on foot (a hunter nearing its tank must not end the hunt)
            d = math.hypot(x - b["x"], z - b["z"])
            if above is not None and b.get("y") is not None and y - b["y"] >= above and now - ((self.seen_all.get(i) or {}).get(e, -1e9) if not isinstance(e, tuple) else -1e9) > 1.5: continue   # s8t506 HUNTABOVE
            if best is None or d < best: best = d
        return best
    def known(self, i, e, now):
        """v36g: enemy e (bot index or HUMAN) still alive and seen by this bot / reported to its team within LIVE_S."""
        if e is None or isinstance(e, tuple): return False
        o = self._obj(e)
        if not o or o["kind"] != 2 or self._air(e): return False   # v59z143
        sv = self.seen.get(i)
        if sv and sv[0] == e and now - sv[1] < LIVE_S: return True
        m = (self.mem.get(self._team(i)) or {}).get(e)
        return m is not None and now - m[3] < LIVE_S
    def nearer(self, i, b, now):
        """v36d: -> (x, y, z, key) of an enemy this bot SAW itself < 1 s ago (or the team heard/saw < LIVE_S ago) that is clearly closer than its
        current threat b['t'] (DESIGN: closer by NEARER_M and within SWITCH_M), else None. Agreed next step 3: nearest visible threat first."""
        if not b.get("t"): return None
        cur = math.hypot(b["t"][0] - b["x"], b["t"][2] - b["z"]); best = None
        sv = self.seen.get(i)
        if sv and now - sv[1] < 1.0 and sv[0] != b.get("tb"):
            o = self._obj(sv[0])
            if o and not self._air(sv[0]):   # v59z143
                d = math.hypot(o["x"] - b["x"], o["z"] - b["z"])
                if d <= SWITCH_M and d < cur - NEARER_M: best = (d, o["x"], o["y"], o["z"], sv[0])
        t = self._team(i)
        for e, (x, y, z, tm, src) in (self.mem.get(t) or {}).items():
            if isinstance(e, tuple) or e == b.get("tb") or now - tm >= LIVE_S: continue
            o = self._obj(e)
            if not o or self._air(e): continue   # v59z143
            d = math.hypot(o["x"] - b["x"], o["z"] - b["z"])
            if d <= SWITCH_M and d < cur - NEARER_M and (best is None or d < best[0]): best = (d, o["x"], o["y"], o["z"], e)
        return None if best is None else best[1:]
    def synth(self, i, b, now):
        """-> (x, y, z, enemyIdx) for a brain soldier without a native threat, or None. Own sighting (< 1 s) first."""
        sv = self.seen.get(i)
        if sv and now - sv[1] < 1.0 and self._obj(sv[0]) and not self._air(sv[0]):   # v59z143
            o = self._obj(sv[0]); return (o["x"], o["y"], o["z"], sv[0])
        t = self._team(i)
        if t is None or not self.mem.get(t): return None
        best = None
        for e, (x, y, z, tm, src) in self.mem[t].items():
            if isinstance(e, tuple):                      # v35e non-bot soldier seen as bot e[1]'s native threat
                j = self.ctx.bots.get(e[1])
                if j and j.get("t") and now - tm < LIVE_S: x, y, z = j["t"]
                af_ = getattr(self, "air_at", None)
                if af_ is not None and af_(x, y, z): continue   # v59z143: that native threat is a plane
                d = math.hypot(x - b["x"], z - b["z"])
                if d <= ENGAGE_M and (best is None or d < best[0]): best = (d, x, y, z, e)
                continue
            o = self._obj(e)
            if not o or self._air(e): continue   # v59z143
            if now - tm < LIVE_S: x, y, z = o["x"], o["y"], o["z"]
            d = math.hypot(x - b["x"], z - b["z"])
            if d <= ENGAGE_M and (best is None or d < best[0]): best = (d, x, y, z, e)
        return None if best is None else best[1:]
