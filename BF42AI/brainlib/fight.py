"""FIGHT: shoot a visible target until it is out of sight (LOST_S) or the threat is gone; some fights break off to cover.
Fire control facts (firepulse/reloadtest, HANDOFF.md): pulsing fire works for auto, semi and fire-on-release weapons;
holding Reload (slot 24) refilled more bots than tapping it. Range gating comes from weapons.ranges() (stats-based)."""
import math, random
from . import switches as _sw, ticketdrive as _td496, movekeep as _mk506
# s8t506 BREAKCOVER. FACTS [V 13 server rounds, audit]: 761 fights in the open ended 'breaking off to cover', none of them led to a walk to cover: the planner's rule 'an enemy in range -> fight' stands above the one that
# lets a break-off through to the cover search - 472 were in a new fight within 1 s, often on the same spot, 28 died. RULE [D] (switch breakcover): a man nobody shoots at or aims at, or who pushes for the flag, goes on
# firing (asked again every BREAK_ASK_S); any other in danger does go: for BREAK_MAX_S no new fight starts before the cover search has answered. 0 = as before
BREAKCOVER_ON, BREAK_ASK_S, BREAK_MAX_S = _sw.flag("breakcover", True), 2.0, 2.0
from .core import wrap, bearing, aim_hd, COVER_NEAR_M, CTL_MS, COVER_SPACING_M, TIGHT_SPACING_M
from .cover import grid_ok as _grid_ok   # v48z5
from .targets import Targets
from .cover import knee_y
from .core import ground_dy, terrain_lip   # v53h

FIGHT_COMMIT, BREAK_S, LOST_S = 0.75, (2.0, 6.0), 1.5
WIN_FIGHT = True   # v49b switch winfight.txt (USER 2026-10-31: fight from upper floors)
WIN_MIN_D, WIN_R = 25.0, 15.0   # [D] v49b: only for targets at least this far / window spots within this 3D distance of the bot
# v59z98 CLOSE TARGET OUT OF SIGHT (USER Market Garden test 5: 'Infantry bots seem to hesitate to fire sometimes at close ranges, especially
# when a soldier turns a corner right in front of them. The very last bot I killed ... tracked me for a few seconds but didn't fire, left
# cover, turned away from me'. FACTS [V test 5 log]: that bot14 - 14:40:05 side-peek fight (crouch) at (1081.7,1286.0), 14:40:07 the player
# 15.0 m away, 2 deg off its heading, fight target = the player, 'vis=False'; 14:40:09 'FIGHT end: target out of sight 1.5 s' -> state OBJ,
# 48 deg off him at 12.6 m; killed 14:40:11 at 10 m. 330 of the 585 logged fight ends were 'target out of sight 1.5 s'.) RULE [D]: while the
# fight's target is within CLOSE_WATCH_M and unseen for CLOSE_BLIND_S (not ducked on purpose), the bot STANDS (a crouched eye behind a low
# object sees nothing), stays on its firing side (no step back to cover except to reload) and keeps its aim on him; the fight ends as
# 'out of sight' only after CLOSE_LOST_S (LOST_S for a far target, as before).
CLOSE_WATCH_M, CLOSE_BLIND_S, CLOSE_LOST_S = 25.0, 0.5, 5.0
# v59z211 (USER 2026-11-29 test 21:25: bots in the bunkers 'crouch and aim at the ceiling, creating a bottleneck'): the point-blank rule (fight in place
# within CLOSE_FIGHT_M) and the close watch (aim held CLOSE_LOST_S at a close target out of sight) measured metres across only - a man one storey up
# or down 2 m away was 'point-blank'. Neither applies to a target STOREY_DY or more above / below the bot [D]
STOREY_DY = 2.5
def _other_storey(b):
    t_ = b.get("t") if b is not None else None
    return bool(t_) and b.get("y") is not None and abs(t_[1] - b["y"]) >= STOREY_DY
HUNT_ON = True   # v48w (USER 2026-10-31): no spot sees the target -> hunt it (False = old behaviour: fight in the open)
# s8t334 FAR FIGHTS IN PLACE, NO FAR HUNTS (USER FH Foy 2026-12-03: 'a little slower in close range engagements' and 'advancing in the open').
# FACTS [V r334 analysis A / C]: s8t333's far fights (return fire, danger to 300 m) sent the fight-start spot search 3.7 x as many rays (965/s vs
# 262/s - the ray bus near its cap, sight replies lost); hunt_start 826 vs 86, 34 of the first 40 HUNTs at > 100 m (median 167 m), 374 ended
# 'no path' - long walks across open ground toward far shooters. NOW, set by bf42brain in a lethal mod (switch 'farsearch'): a target farther than
# FAR_INPLACE_M is fought where the bot stands (range_pose: crouch / prone at range) without the spot search; a HUNT only toward a target within
# HUNT_MAX_M (else the fight begins in place, as before HUNT existed). None = off (base game). [D]
FAR_INPLACE_M, HUNT_MAX_M = None, None
# s8t335 (USER FH Foy 2026-12-03/04, 6 rounds: 'Test done, please analyze and make any tweaks you see necessary'; FACTS [V r335 analysis A, round 6]):
# CLOSE_SEEN_M - under 25 m the spot search found a spot in 117 of 832 starts; the bot stood 0.4-0.6 s in FSEARCH ('ctl i 0 0', no turn) and, when a
# spot came, walked to it a median 1.6 s (p90 3.4 s) without a shot -> a new fight on a target this bot itself saw <= CLOSE_SEEN_FRESH_S ago within
# CLOSE_SEEN_M begins where it stands (fstart_close_seen); set by bf42brain in a lethal mod (switch 'closeseen'), None = off.
# PRESS_COUNT_AIMED - pulses per reload 11.6 vs 33.6 the round before (press-count empties 2799 vs 450, 'reloading: to cover' restarts 1374 vs 300; bot53
# reloaded at 11 presses of its G43's 10 with the user 15 m away): a trigger press counts toward the magazine estimate only when the gun is aimed
# (the DLL gate passes it) and no sooner than the weapon's own shot interval (60 / rpm) after the last counted one. Switch 'presscount'.
# FAR_COVER_SKIP - an open fight beyond FAR_INPLACE_M under danger ran the cover try every COVER_RETRY_S, and start() could only begin the fight again in
# place (942 'returning fire ... far' -> 'under threat ... far' restarts in r6, a new plan dict each time): skipped (cover_try_far_skip). Switch 'farcoverskip'.
CLOSE_SEEN_M, CLOSE_SEEN_FRESH_S = None, 0.3
PRESS_COUNT_AIMED, FAR_COVER_SKIP = True, True
# s8t334 CLOSE FIGHT FIRST (USER FH Foy 2026-12-03: 'a little slower in close range engagements'). FACTS [V r334 analysis A]: with s8t333's danger
# range of 300 m, 391 of 803 under-threat fight restarts came from threats at 80-300 m (0 the round before); open_move_cover 3476 vs 401,
# cover_try_danger 969 vs 302; aim error at 10-25 m 14.0 vs 8.1 deg, not-aimed share at 0-25 m 33.7 vs 25.5 %. NOW, set by bf42brain in a lethal mod
# (switch 'closedanger'): while the fight's target was seen < 1 s ago within CLOSE_DANGER_M, a danger whose named threat is farther than
# CLOSE_DANGER_FAR_M counts as calm in the fight (no duck / cover try / zig-zag / held fire for it); a hit always counts. None = off. [D]
CLOSE_DANGER_M, CLOSE_DANGER_FAR_M = None, 80.0
PERC_RETRY_S = 6.0   # v41r DESIGN: no new perceived-enemy fight on a target a fight could not see, for this long (unless it is seen)
RBLOCK_S = 20.0   # [D] v59z45: no fight on a target whose rounds kept landing short (terrain in the gun's line) this long
# Fight from cover (v14, user 2026-10-26): look for a spot within SPOT_RINGS where the STANDING eye sees the target and a CROUCHED eye
# does not; move there (FMOVE), then fight by standing to shoot and crouching (slot 29) between bursts.
# CROUCH_EYE is UNVERIFIED (crouched eye height not measured yet; the log records the measured position drop when crouching).
# v15 (user): prone too. A spot qualifies with a FIRE pose that sees the target and a lower COVER pose that is hidden, preferred in this order:
#   stand/crouch, stand/prone, crouch/prone.  Eye heights relative to the position point (~1.0 m above ground when standing):
#   stand +0.6 (as before); crouch -0.2 and prone -0.7 are UNVERIFIED (the log measures the real position drop per pose).
SPOT_RINGS, SPOT_DIRS = (0.0, 2.5, 5.0, 8.0, 12.0, 16.0), 8   # v48w (USER 2026-10-31 after t96i: look farther for cover - 12 / 16 m rings; nearest valid spot still wins)
# was (0.0, 2.5, 5.0, 8.0)   # v32: + 8 m ring (run 19:01: firing spot found 26 / none 134; user 19:07: bots go prone in the open street)
POSE_EYE = {"stand": 0.65, "crouch": 0.12, "prone": -0.70}   # v35e: VERIFIED from game data - CommonSoldierData.inc setPoseCameraPos
                                                             # (standing 0/0.65/0, crouching 0/0.12/0, lying 0/-0.7/0); crouch was -0.2 (a guess)
POSE_SLOTS = {"stand": (0, 0), "crouch": (1, 0), "prone": (0, 1)}      # (Crouch slot 29, Lie slot 28)
COMBOS_MOBILE = (("stand", "crouch"), ("crouch", "prone"), ("stand", "prone"))   # v36w2 (user 23:33): mobile weapons PREFER crouch cover;
                                                                                # prone only when nothing else hides them (still better than exposed)
COMBOS = (("crouch", "prone"), ("stand", "crouch"), ("stand", "prone"))   # v36v (user 23:27: one shot can kill - expose as little body as
                                                                          # possible): the LOWEST fire pose that sees the target first (was stand first)
FIRE_S, COVER_S = 1.6, {"crouch": 1.0, "prone": 1.8}
POSE_MIN_S = 1.0   # v41n DESIGN: minimum time between peek pose changes (= the shortest designed phase, COVER_S crouch)
PRONE_OK = True    # v41k: False tested b6-b8 (OBJ prone 67/28/37% vs b1-b3 6/54/34%) - no measurable effect, restored. Was: b4/b5 (own mode 2, DLL v84) - the brain's Lie presses do not stand bots up (b5: 279 presses ->
                   # 4 prone->stand; b4: 1652 -> 1), so a fight that goes prone leaves the bot crawling (0.4 m/s vs 2.1 m/s standing+Run,
                   # b5) for the rest of its life: travelling bots prone on 54%/34%/85% of OBJ ticks (b2/b3/b4). No prone poses until the
                   # DLL delivers Lie presses under own mode (ctlWrite writes ctlx values only for slots whose input+0xE0 bit is set).
PEEK_RINGS = (0.0, 2.5, 5.0, 8.0, 12.0, 16.0)   # v36z5 DESIGN (user 00:16: run to cover, step out, fire, back) - r35: firing spot found 7 / none 233,
# reload-to-cover found 5/59, coverFarRejected 3867: the old 0/2.5/5 m rings rarely reach a wall; nearest wall first, straight clear path (chest+knee rays)
HUG_ON, CROUCH_PEEK = True, True   # v37e A/B switches (bf42brain sets them from hug.txt / crouchpeek.txt)
HUG_M, HUG_GAP_M = 1.5, 0.8   # v37b DESIGN (user 01:19): cover spot A within 1.5 m of its blocker, moved to 0.8 m in front of it
PEEK_COVER_M = 8.0   # v36z6 DESIGN: r37 PEEKDBG - candidate spots hidden by an object 3-8+ m away ('far') 1983 vs walls 282; the step-out
# spot B is still verified by its own clear eye ray, so a farther blocker only adds candidates
SIDE_COVER_S, SIDE_OFFSETS = 1.4, (1.0, 1.5, 2.2)   # DESIGN CHOICE (v33, user 19:23): step out from behind a wall to fire, step back to cover                    # prone takes longer to get in/out of (design guess)
FMOVE_MAX_S = 4.0   # BREAK is a random stand-in until the bot's health is readable (v21c: no longer the FMOVE timeout)
# v21c FMOVE timeout (DESIGN CHOICE 2026-10-26, user: 'do what you think is best, tweak later'): distance / speed + margin, capped.
# speed = this bot's measured speed (move.py, ctx.speed) or FMOVE_DEFAULT_MPS; measured 1-6 m/s (HANDOFF waketest/liftrun).
# v21c run 20:24: bot18 timed out at 2.8 s on a 2.5 m spot -> also allow the turn (thr = 0 while |heading err| > 45 deg, ~85 deg/s,
# move.py/ctltest) and never go below the old fixed 4.0 s.
FMOVE_DEFAULT_MPS, FMOVE_MIN_MPS, FMOVE_MARGIN_S, FMOVE_CAP_S, FMOVE_FLOOR_S, TURN_DPS = 3.0, 1.0, 2.0, 15.0, 4.0, 85.0
AIM_TOL_DEG, VIS_EVERY_S, MAG_EVERY_S, RELOAD_HOLD_S = 8.0, 0.3, 1.0, 4.0   # v36z9: 2 -> 4 s (HANDOFF reloadtest v54: 5-round rifles refilled only on a 4 s hold)
MOVE_FIRE_MIN = 0.5   # [D] v59z68 (Fighter.still_fire): fire on the move only while the moving first-shot hit chance is at least half the still one
STEADY_MAX_S = 2.5   # [D] v59z141 (Fighter.steady): a still bot whose single-shot weapon the steady-aim model has held this long fires anyway (model check)
RANGE_POSE, RANGE_POSE_M, RANGE_PRONE_P = True, 60.0, 0.5   # [D] v59z67 (Fighter.range_pose): long weapons fire prone half the time at 60 m+
QUICK_KILL_S = 1.0   # [D] v59z119b: 'near immediate' - the model's time to kill from the low pose within which a bot under fire drops to shoot instead of moving
RANGE_BAND_SLACK_M = 3.0   # [D] v59z119: a human pose drawn for one distance band is kept until the target is this far outside the band
RANGE_SETTLE_S, RANGE_BLIND_S, RANGE_REPICK_S, RANGE_COOL_S = 0.6, 0.6, 8.0, 30.0   # [D] blind check after 0.6 s down, unseen 0.6 s (< LOST_S 1.5) -> stand; no prone re-pick for 8 s / 30 s after a blind one
BURST_STOP, BURST_RESUME = 0.4, 0.95   # v59z67 (USER: human firing rhythm). FACT [V replay d8hmhsud5e, bursts with an enemy within 12 deg of the aim line, cells n >= 15]:
# human bursts 20-50 m MP40 6 / Thompson 9 / StG44 11 rounds, 50-100 m 4 / 4 / 9, 100 m+ 4 / 3 / 3 (BAR 1), pauses 0.5-1.1 s at 50 m+; this model with
# 0.5 / 0.9 gave 4.4 / 3.9 / 5.4, 2.2 / 2.1 / 4.1, 2.2 / 2.1 / 1.9 rounds and 0.25-0.70 s pauses (about half). Grid fit of stop x resume against the
# human medians: mean |log2| error 0.88 at 0.5 / 0.9, least 0.49-0.52 at stop 0.4 (0.3 overshoots: 1.48); 0.4 / 0.95 pauses 0.32-0.95 s [was 0.5, 0.9]
BURST_STOP_SUPP, BURST_RESUME_SUPP = 0.3, 0.6   # v53x (USER: suppress = still bursts, but more aggressive): burst until 30 % of the first-shot hit chance, resume at 60 %
AT_SELF_M, KNIFE_M = 50.0, 4.0   # [D] v59z114: see pick_weapon / out_of_ammo
MELEE_M = 1.5   # DESIGN CHOICE (v25): 'arm's length' (user) for the knife
STAB_MS, STAB_EVERY_S, THROW_EVERY_S = 150, 0.7, 0.9   # [D] v59z130: AltFire press per stab / between stabs (roundOfFire 1.6, fireDelay 0.3 data) / between throws (roundOfFire 2 + fireDelay 0.43 data)
SPRAY_M = 1.0   # user 22:38: 'within 1 meter, just spray until the enemy is dead' (closer ranges already get long bursts from the model)
# v24 aiming (user 2026-10-26: bots miss most shots). pitchprobe 21:53: soldier body+0x2B0 = look pitch in degrees, lookY (ctl arg 6,
# slot 5) = +1 turns it at ~-30 deg/s. SIGN UNVERIFIED: PITCH_SIGN = +1 assumes positive = looking down (weak evidence: lookY +1 =
# mouse forward = up; native bots aiming at higher targets read lower values). If hits drop instead of rising, flip it.
import os as _os
try: RAYBATCH = _sw.raw("raybatch").strip() != "0"   # v48q: fight starts in lockstep (default on)
except OSError: RAYBATCH = True
RAY_WAIT_S, SEARCH_MAX_S, SCACHE_S = 0.3, 1.5, 3.0   # [D] v48r: wait for a round's replies / give a search up / reuse a search result
# s8t334 (FACT [V sim s334_foy_fix3]: with every search ray answered the searches ran 2.6 rounds (was 1.8) and 120 of 2653 hit SEARCH_MAX_S - the bot
# had stood 1.5 s without firing, then its plan was dropped and the next tick often started a new search). NOW [D]: a search that times out while
# its FSEARCH plan stands begins the fight where the bot stands, as a search that found no spot does (fstart_timeout_fight). Switch 'stimeout'.
SEARCH_TIMEOUT_FIGHT = True
try: STRAFE_ON = _sw.raw("strafe").strip() == "1"
except OSError: STRAFE_ON = False
try: PITCH_SIGN = float(_sw.raw("pitchsign").strip())
except (OSError, ValueError): PITCH_SIGN = -1.0    # pitchsign.txt (1 or -1) lets a test flip the convention without a code change
# A/B 2026-10-26 (dmgrep totals, Berlin): native AI only 68 hits / 99 s (0.69/s); brain v24 PITCH_SIGN +1: 14 hits / 92 s (0.15/s);
# PITCH_SIGN -1: ~0.97/s (117 hits / 132 s incl. ~40 s native). -> -1: body+0x2B0 POSITIVE = looking UP (VERIFIED by hit rate only).
PITCH_GAIN, AIM_MIN_DEG = 0.25, 0.5
# v28 (aimfield, 2026-10-27 02:00-02:05, 4 runs, 81 fresh hits <= 141 ms old, native shooters, Guadalcanal): the GUN pitch (projectile
# forward +0x94..+0x9C at impact) = ~2.4-2.6 x body+0x2B0 (through-origin fit 2.36, with intercept y = -0.63 + 2.43 x, corr 0.84; median
# ratio 2.57 on |0x2B0| > 2, quartiles 1.99/3.06 - scatter = weapon spread). Same sign (+ = up). v24-v27 steered body+0x2B0 to the full
# elevation -> the gun pointed ~2.5x too far up/down (brain-fight soldier hits 0-1 per ~400-860 aimed shots).
GUN_PITCH_K = 2.5
# STRAFE_ON is read from strafe.txt above ('1' = on); default OFF (run 19:11 with strafing: brain 11 hits / 88 deaths)
STRAFE_M, STRAFE_S = 4.0, (1.5, 3.0)   # v36j: 4 m legs, continuous (STRAFE_S no longer used)
STRAFE_REACHED_M, STRAFE_LEG_S = 0.7, 3.0   # DESIGN v36j
COVER_RETRY_S = 3.0   # v36x DESIGN: an open fight under threat looks for cover at most every 3 s
# s8t335 review: the fight's wood (push_or_cover wood_fn) for a target within FAR_INPLACE_M only after a danger cover search (find_spot / find_peek,
# game rays: walls, houses, peek corners) found nothing within WOOD_AFTER_FAIL_S - real cover nearby beats a wood up to 40 m away that only conceals;
# beyond FAR_INPLACE_M that search cannot run (FAR_COVER_SKIP) and the wood comes at once (open_wood_wait = held back for the search). [D]
WOOD_AFTER_FAIL_S = 12.0
# s8t335 review (COVER_POSE): an open fight in omode 'cover' (terrain or wood spot): range_pose asked 'stand' every second while open_move crouched
# the bot at the spot (stand ~41 % of the danger ticks there, probe) and kept it standing still after the danger ended. NOW: at the spot range_pose
# leaves the pose to open_move; calm COVER_RETRY_S after the decision -> the cover mode ends and the range pose draw applies again
# (open_cover_calm_end, rangepose_cover_spot). Switch 'coverpose'. [D]
COVER_POSE = True
SLOW_RPS, STILL_MPS = 1.0, 0.5
CLOSE_FIGHT_M, DRY_CHECKS = 10.0, 2   # v36z3 DESIGN: fight in place within 10 m; out of ammo only after 2 reload cycles without ammo
SIDEARM_GAIN, SIDEARM_BACK_M = 2.0, 10.0   # v36z DESIGN: sidearm only if its model ttk is <= half the primary's; back beyond pref + 10 m   # v36t DESIGN: < 1 round/s = bolt-action; 'still' = measured speed <= 0.5 m/s (perception, 0.5 s window)
_OLD_STRAFE = (2.5, (1.5, 3.0))   # DESIGN CHOICE (v32, user 18:42 'fire while strafing'): open-ground fights sidestep 2.5 m every 1.5-3 s
HELI_PILOT_UP = 0.6   # [D] s8t444 HELIINF (rule at bf42brain HELIINF_ON): the aim point on a helicopter pilot - DLL seat point (gunseat, 30001 + bot) this far up his own matrix [U: the seated soldier's matrix; check AIM / ROUND lines]
SMG_FIRE_M, SMG_MIN_FALLOFF_M = 150.0, 30.0   # [D] v58x (USER 2026-11-02): SMGs (falloff start >= 30 m; pistols 20 m excluded) engage up to 150 m
SMG_BURST_ON_S, SMG_BURST_OFF_S = 0.40, 0.60   # [D] v58x: automatic fire on the move beyond the falloff start = short controlled bursts; v59z67: human SMG bursts at 50 m+ = 3-4 rounds (0.40 s at 540-600 rpm), pause 0.5-0.8 s [was 0.25, 0.45]
COMBAT_MOVE = True                     # v32: a MOVE to cover with the threat visible keeps aiming + firing (DLL v71 'mv' walks without turning)
try: OPEN_MOVE_ON = _sw.raw("openmove").strip() != "0"
except OSError: OPEN_MOVE_ON = True    # v53w (USER 2026-11-01): open fight under fire -> zig-zag toward the objective; openmove.txt '0' = off
# s8t332 TARGET POSE (USER FH Iwo 21:21 'the Axis bots seemed to struggle to hit me whilst I was prone'; facts at weapons.POSE_HALF_H): the aimt
# half-height (DLL fire gate), the steady-shot and burst rules use the target's half-height by its pose (perc.poses, fresh within 1.5 s); a long-range
# weapon whose range-pose draw says 'stand' crouches against a PRONE target at RANGE_POSE_M or farther (FH devMod stand 1.5 / crouch 1.0: DEVSTAT
# ArisakaCarbine 0.73 vs 0.35 deg in that round) [D]. Switch tgtpose (0 = standing half-height for every target, no crouch rule)
TGTPOSE_ON = _sw.flag("tgtpose", True)
LR_POSE = _sw.flag("lrpose", True)   # s8t333 (rule in Fighter.range_pose)
VEGFIRE_F = _sw.flag("vegsight", True) and _sw.flag("vegfire", True)   # s8t449 VEGFIRE (rules at perception.VEGFIRE_ON)
# review [2]: the crouch try after a blind prone needs, from the last sight: blind check 0.6 s + prone -> crouch POSE_MIN_S + crouch -> stand POSE_MIN_S
# (worst case 2.0 s) + a sight ray (VIS_EVERY_S 0.3, reply a tick later) - LOST_S 1.5 ended the fight first; while the try is still unseen [D]
RP_TRY_LOST_S = 3.0
OPEN_LEG_M, OPEN_ZIG_DEG, OPEN_LEG_S = 5.0, 40.0, 2.5
OPEN_AIM_S = 0.7     # [D] v59z68: the pause after a leg = the weapon's own movement-spread recovery (weapons.settle_s) + this to aim and fire, at least OPEN_PAUSE_S
OPEN_PAUSE_S = 1.2   # v53y [D]: bolt-action riflemen stop this long after each leg to fire (moving adds the speed spread term, weapons.py)
PUSH_M, PUSH_NEAR_M, PUSH_RISK = 40.0, 15.0, 2     # v53x [D]: push for a flag within 40 m when urgent and risk <= 2 (within 15 m: risk <= 3)
TCOVER_R_M, TCOVER_EYE_M = 12.0, 0.9               # v53x [D]: terrain cover search radius; crouched eye height above the terrain   # [D] zig-zag leg length / angle off the line to the objective / max leg time (wall)
# s8t359 WEAPON POSTURE (USER and facts at weapons.POSTURE_ON; switch 'wposture'). A fight's mobility m (Fighter.mob = weapons.posture: 1 = base-game
# style weapons in hand and facing, 0 = FH style or unknown) scales these rules; m 0 = the old behaviour [D]:
#  - still_fire: the moving / still hit-chance floor is MOVE_FIRE_MIN x (1 - MOB_FIRE_CUT x m) - fire on the move, fewer holds and leg pauses
#  - a CALM open fight (no immediate threat; it never moved before): m >= MOB_MIN -> calm strafe, side legs of CALM_LEG_M across the line to the
#    target while the DLL aims and fires, a pause between legs (CALM_PAUSE_S; a single-shot weapon or one still poor on the move: its steady wait +
#    OPEN_AIM_S, at least OPEN_PAUSE_S); drawn per distance band with chance m x the share of first shots the mod's humans fired MOVING in that band
#    (replay_global 'fire', HUMAN_POSE_MIN_N bursts) [V XPack1 replay 20261206-193742: moving 15 of 17 at 0-15 m, 17 of 21 at 30-60 m, 6 of 38 at
#    60-120 m, 11 of 116 beyond], else CALM_MOVE_P within CALM_STRAFE_M; bolt-action and anti-armour weapons, crouched / prone bots and peek / side /
#    cover-spot fights do not
#  - range_pose: the crouch / prone weights of a draw x (1 - MOB_POSE_CUT x m); no crouch against a prone target (tgtpose) at m >= MOB_MIN
#  - cover spots (find_spot) keep their pose order whatever m is (s8t360 USER: 'They should still pick prone spots in cover'; s8t359 had moved
#    m >= MOB_MIN to COMBOS_MOBILE, crouch cover first)
#  - push_or_cover: m >= MOB_MIN -> push risk + MOB_PUSH_ADD, and a fight with no urgent objective PRESSES (omode 'push': stays in the open and zig-zags /
#    side-steps while firing) at risk <= push risk + MOB_PUSH_ADD - 1 instead of the cover searches
WPOSTURE_ON = _sw.flag("wposture", True)
MOB_MIN, MOB_FIRE_CUT, MOB_POSE_CUT, MOB_PUSH_ADD, MOB_EVERY_S = 0.5, 0.5, 0.6, 1, 0.5
CALM_LEG_M, CALM_LEG_S, CALM_PAUSE_S, CALM_STRAFE_M, CALM_MOVE_P, CALM_SEEN_S = 3.0, 2.0, (0.3, 0.9), 60.0, 0.75, 0.6
# review s8t359 (2 reviewers): calm strafe only in a FIGHT plan, target seen within CALM_SEEN_S (= RANGE_BLIND_S), no close watch, standing in the game
# too, on a walkable 2D map cell (not a building cell / upper floor / seat), and only with a weapon that fires on the move at that range (automatic:
# not still_fire; single-shot: steady_ok with the moving spread); bolt-action rifles / snipers do not PRESS; PRESS
# needs a known objective (its risk counts the enemies near the bot); still_fire's lower floor is for automatic weapons only
DLL_GATE = True   # v31b (DLL v69): the DLL passes fire only while its live gun error is inside the tolerance (brain says 'may fire')
# Fire only when yaw AND pitch errors are within the target's angular half-size (body 0.29 x 0.95 m half extents, weapons.HALF_W/H),
# at least AIM_MIN_DEG. v12-v23 fired at |yaw err| < 8 deg = +-7 m at 50 m.   # DESIGN CHOICES (v24): end a burst at half the first-shot hit chance, resume at 90 %

def res_chk(pl, now):
    """v59z118: the burst rule's resume share for this plan (suppressing / normal) - for the turn_spread_hold counter"""
    return BURST_RESUME_SUPP if (pl.get("omove") is not None and now - pl["omove"] < 0.5) else BURST_RESUME

class Fighter:
    def __init__(self, ctx, weapons):
        self.ctx, self.weapons, self.visq = ctx, weapons, {}
        self.pend = {}   # v48q: deferred fight starts (bot -> (ray generator, on_done)), run by run_pending()
        self.targets = Targets(ctx); self.aa_logged = set()   # v22
        self.dry = {}                                          # v25: (botIdx, soldier, weapon name) -> time found empty
        ctx.on("peek a", self._pitch)                          # v24
    def reload_off(self, i):
        self.ctx.rl_until.pop(i, None); self.ctx.send(f"ctlx {i} 24 0")
    def reload_sweep(self, now):
        """v36z2 (open issue: an Mp40 bot sat at mag 0 with Reload held ~1 min): the hold end used to live in the FIGHT plan dict, and
        plan changes that skip stand() (danger cover retry -> start(), FMOVE -> begin()) dropped it with slot 24 still 1. Now per bot."""
        for i in [i for i, t in self.ctx.rl_until.items() if t <= now]:
            self.ctx.inc("reload_swept"); self.reload_off(i)
            sc = self.__dict__.get("shots", {})
            if i in sc: sc[i] = (sc[i][0], 0)   # v36z8: counted magazine refilled after the hold - also when the fight plan changed meanwhile
            self.__dict__.setdefault("rbase", {}).pop(i, None)   # s8t51 (USER s8t50: a US engineer with an M1 Garand strafed around the human at 30-3 m and never fired; FACT: bot11 mag=0/rnd 20:52:54-20:53:05, Reload held 11 s - the ROUND-count base was never reset when the fight plan changed during the hold, so the counted magazine stayed empty and every new plan started another reload): the round base restarts from the current count
            # (r39 bot28: P38 mag 0 + Reload held for 10 s while its fight restarted every 2 s; the reset was tied to the old plan)
    def stand(self, i):
        """v16: write Crouch/Lie/Reload back to 0 (v15 sent 'ctlx i -1', which only stops overriding and leaves the last value in the
        input slot - whether the game resets it by itself is UNVERIFIED). Overrides stay at 0 while the brain keeps the bot under ctl."""
        for sl in (24, 13, 12): self.ctx.send(f"ctlx {i} {sl} 0")   # v36z7: + Run/Walk (move.py RUN_TEST); v48i: no 29/28 - Crouch/Lie belong to the
        # game pose controller (driven by set_pose / dpose); a ctlx 0 on them fought its Crouch=1 every AI tick (user: crouch/stand flicker)
        self.ctx.set_pose(i, "stand")   # v41m: the game pose controller stands the bot up (ctlx 28/29 are overwritten by it)
        self.ctx.rl_until.pop(i, None)
        self.ctx.send(f"mv {i} 0 0 0 0")    # v32
        self.ctx.send(f"aim {i} 0 0 0 0")   # v30: fight over -> stop the DLL aim controller (else it steers for up to CTL_MS)
        self.ctx.posed.discard(i)
    def can_engage(self, i, b):
        """v59z127: the target is within the reach of ANY firearm this bot carries (weapons.reach_m; the selection picks the weapon) - True when
        nothing is known (v12 behaviour)"""
        r = self.weapons.reach_m(i, SMG_FIRE_M, SMG_MIN_FALLOFF_M)
        return True if r is None else math.dist((b["x"], b["y"], b["z"]), b["t"]) <= r
    def in_range(self, i, b):
        """True if the target is within this bot's weapon maximum range (stats-based); True when stats are unknown (v12 behaviour)."""
        r = self.weapons.ranges(i)
        if r is None: return True
        d = math.dist((b["x"], b["y"], b["z"]), b["t"])
        c_ = self.weapons.close_in_m(i)   # v58x (USER 2026-11-02: the Sten reaches further - more effective inside 40 m, but it can and does hit beyond):
        if c_ is not None and c_ >= SMG_MIN_FALLOFF_M: return d <= max(r[1], SMG_FIRE_M)   #   SMGs engage up to SMG_FIRE_M (Stengun data: 50 % damage beyond 80 m, ttl 1 s x 1000)
        return d <= r[1]
    def find_spot(self, i, b, tight=False):   # v59z77: tight = second pass over the spots the spacing rule turned down (TIGHT_SPACING_M)   # v48q: GENERATOR - yields each ray batch, the caller sends the replies (fight-start lockstep)
        """Nearest spot (incl. the current one) with a fire pose that sees the target and a lower cover pose hidden from it.
        -> (r, x, z, fire_pose, cover_pose) or None."""
        from .core import CHEST, EYE, blocked, cover_hit, BODY_VT
        tx, ty, tz = b["t"]; reqs, cands = {}, []; rlen = {}
        # v48z6 (t96j: hunts ended 'seen' at once - perception's vision ray (live body, chest + pose offset, 0.3 m short, a body hit at the end
        # counts) saw targets these rays (threat point b['t'] at standing eye height, 1 m short, any hit = blind) did not): aim like vision
        aim_y = ty + EYE; pc = getattr(self, "perc", None); o = pc._obj(b.get("tb")) if pc is not None and b.get("tb") is not None else None
        if o:
            ps_ = getattr(pc, "poses", None); tx, tz = o["x"], o["z"]; aim_y = o["y"] + CHEST + (ps_.dy(b.get("tb")) if ps_ else 0.0); self.ctx.inc("spot_aim_live")
        for r in SPOT_RINGS:
            for j in (range(SPOT_DIRS) if r > 0 else (0,)):
                a = 2 * math.pi * j / SPOT_DIRS; cx, cz = b["x"] + r*math.sin(a), b["z"] + r*math.cos(a)
                cr_ = self.ctx.crowded(i, cx, cz, COVER_SPACING_M)
                if tight:
                    if not cr_ or self.ctx.crowded(i, cx, cz, TIGHT_SPACING_M): continue   # only the spots the 2.5 m rule turned down, still 1 m from every bot
                elif cr_: self.ctx.inc("crowded_rejected"); self.__dict__.setdefault("crej", {})[i] = self.__dict__.setdefault("crej", {}).get(i, 0) + 1; continue   # v17: keep spacing between bots; v59z76: cover spots 2.5 m
                if r > 0 and not _grid_ok(self.ctx, b, cx, cz): self.ctx.inc("spot_c_grid"); continue   # v48z5: map wall between bot and spot
                n = len(cands); cands.append((r, cx, cz))
                dyc = ground_dy(self.ctx, b, cx, cz) if r > 0 else 0.0   # v53h: spot at the bot's height above the terrain (was its absolute height)
                if r > 0:
                    reqs[f"q{i}_{n}"] = (i, (b["x"], b["y"]+CHEST, b["z"]), (cx-b["x"], dyc, cz-b["z"]))
                    reqs[f"m{i}_{n}"] = (i, (b["x"], knee_y(b), b["z"]), (cx-b["x"], dyc, cz-b["z"]))   # v22c knee line (see cover.KNEE); id prefix "m": core.pump routes "ray k..." replies to the STUCK handler
                for pose, h in POSE_EYE.items():
                    e = (cx, b["y"] + dyc + h, cz); dx, dy, dz = tx-e[0], aim_y-e[1], tz-e[2]; d = math.sqrt(dx*dx+dy*dy+dz*dz)
                    if d > 1.5: k = (d - 0.3) / d; reqs[f"{pose[0]}{i}_{n}"] = (i, e, (dx*k, dy*k, dz*k)); rlen[f"{pose[0]}{i}_{n}"] = d - 0.3
        if tight and not cands: return None   # v59z77: no spot the spacing rule turned down is free at TIGHT_SPACING_M
        res = (yield reqs); self.ctx.inc("rays", len(reqs))
        # v48v diagnostics (t96h: firing spot found 59 / none 1409): per search, the target distance bucket and why each candidate failed
        D = math.dist((b["x"], b["y"], b["z"]), (tx, ty, tz)); db = "d25" if D < 25 else "d50" if D < 50 else "d100" if D < 100 else "dfar"
        cnt = {"path": 0, "both": 0, "seeonly": 0, "hideonly": 0, "neither": 0, "noreply": 0}; own = None
        def _out(found):
            C = self.ctx.inc; C(f"spot_{db}_{'found' if found else 'none'}")
            for kk, vv in cnt.items():
                if vv: C(f"spot_c_{kk}", vv)
            self.__dict__.setdefault("spot_why", {})[i] = None if found else ("allpath" if cnt["path"] == len(cands) else "seenone" if cnt["seeonly"] + cnt["both"] == 0 else "hidenone" if cnt["hideonly"] + cnt["both"] == 0 else "combo")
            if not found:   # dominant reason of this failed search
                C("spot_why_" + ("allpath" if cnt["path"] == len(cands) else "seenone" if cnt["seeonly"] + cnt["both"] == 0 else "hidenone" if cnt["hideonly"] + cnt["both"] == 0 else "combo"))
                if own: C(f"spot_own_{db}_{own}")
        for n, (r, cx, cz) in enumerate(cands):
            if r > 0:
                q = res.get(f"q{i}_{n}")
                if q is None or (blocked(q) and q[1] < r - 0.5): cnt["path"] += 1; continue
                k = res.get(f"m{i}_{n}")
                if k is None or (blocked(k) and k[1] < r - 0.5): self.ctx.inc("knee_blocked"); cnt["path"] += 1; continue
            def _sees(key):   # v48z6: clear, or the hit is a soldier body within 1.5 m of the aim point (the target itself)
                rr_ = res.get(key)
                return rr_ is not None and (not blocked(rr_) or (len(rr_) > 2 and rr_[2] == BODY_VT and rr_[1] >= rlen.get(key, 1e9) - 1.5))
            sees = {p: _sees(f"{p[0]}{i}_{n}") for p in POSE_EYE}
            hidden = {p: cover_hit(res.get(f"{p[0]}{i}_{n}")) for p in POSE_EYE}     # v16: blocker within COVER_NEAR_M, not a soldier
            sa, ha = any(sees.values()), any(hidden.values())
            if all(res.get(f"{p[0]}{i}_{n}") is None for p in POSE_EYE): cnt["noreply"] += 1
            cnt["both" if sa and ha else "seeonly" if sa else "hideonly" if ha else "neither"] += 1
            if r == 0:   # v48v: what the standing eye ray from the bot's own spot hits: open / near cover / far object / far terrain / soldier
                sr = res.get(f"s{i}_{n}")
                own = ("noreply" if sr is None else "open" if not blocked(sr) else "soldier" if len(sr) > 2 and sr[2] == BODY_VT
                       else "near" if sr[1] <= COVER_NEAR_M else ("farterrain" if len(sr) > 2 and sr[2] == "0x00000000" else "farobj") + ("10" if sr[1] < 10 else "30" if sr[1] < 30 else "X"))
            pr = res.get(f"p{i}_{n}")                                                # v32b: run 19:11 'cover blockers': prone 'cover' was
            if hidden["prone"] and pr and len(pr) > 2 and pr[2] == "0x00000000":   # vt 0 (no object = terrain) 26/52 - the street surface
                # v53h (USER: terrain as cover): kept when the heightmap shows a real rise toward the target within TERRAIN_NEAR_M of a prone eye
                # (1.0 m standing position point + POSE_EYE prone above the spot's terrain); a flat surface hit stays rejected
                if terrain_lip(self.ctx, cx, cz, tx, tz, 1.0 + POSE_EYE["prone"], aim_y) is not None: self.ctx.inc("prone_terrain_lip")
                else: hidden["prone"] = False; self.ctx.inc("prone_terrain_rejected")
            far = [p for p in POSE_EYE if blocked(res.get(f"{p[0]}{i}_{n}")) and not hidden[p]]
            if far: self.ctx.inc("cover_far_rejected", len(far))
            mobile = self.weapons.close_in_m(i) is not None   # v36w (user 23:31): close-range weapons (falloff in the data: SMG, pistol) must stay
            # mobile to close in -> no prone poses; rifles keep the low prone profile. Objective pushes (rifles too) come with navigation.
            # s8t360 (USER 2026-12-06: 'They should still pick prone spots in cover'): the s8t359 weapon posture no longer moves a base-game style
            # fight to the mobile order here - cover spots keep COMBOS (lowest fire pose first, prone cover too); only close-in weapons (above) as before
            for fp, cp in (COMBOS_MOBILE if mobile else COMBOS):
                if not PRONE_OK and "prone" in (fp, cp): continue
                if sees[fp] and hidden[cp]:
                    hr = res.get(f"{cp[0]}{i}_{n}"); vt = hr[2] if hr and len(hr) > 2 else "?"
                    self.ctx.inc(f"cover_{cp}_{vt}")                          # v32 diagnostics: what hides a 'cover' pose?
                    self.ctx.inc("spotlog")
                    if self.ctx.rn("spotlog") <= 40: self.ctx.log(f"SPOT bot{i} r={r:.1f} fire {fp} cover {cp}: blocker at {hr[1]:.2f} m vt {vt}")
                    _out(True); return (r, cx, cz, fp, cp)
        _out(False); return None
    def find_peek(self, i, b):   # v48q: GENERATOR (see find_spot)
        """v33 (user 19:23: sidestep out from behind a wall to shoot, back behind it for cover): cover spot A (own spot or ring 2.5/5 m) whose
        STANDING eye ray to the target is blocked by an OBJECT (vtable != 0, not a soldier) within COVER_NEAR_M, and a fire spot B
        1.0/1.5/2.2 m to the side (perpendicular to the threat) with a clear standing eye ray and a clear knee-height path A->B.
        -> (r, (ax, az), (bx, bz)) or None."""
        from .core import CHEST, EYE, blocked, cover_hit
        tx, ty, tz = b["t"]; reqs, cands = {}, []
        for r in PEEK_RINGS:
            for j in (range(SPOT_DIRS) if r > 0 else (0,)):
                a = 2 * math.pi * j / SPOT_DIRS; cx, cz = b["x"] + r*math.sin(a), b["z"] + r*math.cos(a)
                if r > 0 and self.ctx.crowded(i, cx, cz, COVER_SPACING_M): continue
                if r > 0 and not _grid_ok(self.ctx, b, cx, cz): self.ctx.inc("peek_c_grid"); continue   # v48z5
                n = len(cands); cands.append((r, cx, cz))
                dyc = ground_dy(self.ctx, b, cx, cz) if r > 0 else 0.0   # v53h (see find_spot)
                if r > 0:
                    reqs[f"q{i}_{n}"] = (i, (b["x"], b["y"]+CHEST, b["z"]), (cx-b["x"], dyc, cz-b["z"]))
                    reqs[f"m{i}_{n}"] = (i, (b["x"], knee_y(b), b["z"]), (cx-b["x"], dyc, cz-b["z"]))
                e = (cx, b["y"] + dyc + EYE, cz); dx, dy, dz = tx-e[0], ty+EYE-e[1], tz-e[2]; d = math.sqrt(dx*dx+dy*dy+dz*dz)
                if d > 1.5: k = (d - 1.0) / d; reqs[f"s{i}_{n}"] = (i, e, (dx*k, dy*k, dz*k))
                e = (cx, b["y"] + dyc + POSE_EYE["crouch"], cz); dx, dy, dz = tx-e[0], ty+EYE-e[1], tz-e[2]; d = math.sqrt(dx*dx+dy*dy+dz*dz)   # v36z10 crouched eye at A
                if d > 1.5: k = (d - 1.0) / d; reqs[f"w{i}_{n}"] = (i, e, (dx*k, dy*k, dz*k))
        res = (yield reqs); self.ctx.inc("rays", len(reqs)); walls = []
        for n, (r, cx, cz) in enumerate(cands):
            if r > 0:
                q, k = res.get(f"q{i}_{n}"), res.get(f"m{i}_{n}")
                if q is None or (blocked(q) and q[1] < r - 0.5) or k is None or (blocked(k) and k[1] < r - 0.5): self.ctx.inc("peek_c_path"); continue
            h = res.get(f"s{i}_{n}")
            if cover_hit(h, PEEK_COVER_M) and len(h) > 2 and h[2] != "0x00000000":
                hc = res.get(f"w{i}_{n}"); walls.append((r, cx, cz, bool(cover_hit(hc, PEEK_COVER_M)), h[1]))   # v36z10: crouched at A hidden too?; v37b: blocker distance
            elif h is not None and not blocked(h): self.ctx.inc("peek_c_open")
            elif cover_hit(h, PEEK_COVER_M): self.ctx.inc("peek_c_terrain")
            else: self.ctx.inc("peek_c_far")
        if not walls: self.ctx.inc("peek_nowall"); return None   # v36z5 diagnostics: why find_peek fails
        self.ctx.inc("peek_walls", len(walls))
        # v37b (user 01:19: bots hid behind cover but stood in the open, away from the structure -> stay close to it): A whose blocker is
        # farther than HUG_M along the eye ray moves toward the threat to HUG_GAP_M in front of the blocker, if the knee path is clear and
        # the standing eye there is still blocked within HUG_M (crouch hidden re-checked); else A stays (logged as hug_kept).
        reqs = {}; walls = walls[:6]
        for n, (r, cx, cz, ch, hd) in enumerate(walls):
            if hd <= HUG_M or not HUG_ON: continue
            dx, dz = tx - cx, tz - cz; L = math.hypot(dx, dz) or 1.0; mv = hd - HUG_GAP_M; ax, az = cx + dx / L * mv, cz + dz / L * mv
            reqs[f"h{i}_{n}"] = (i, (cx, knee_y(b), cz), (ax - cx, 0.0, az - cz))
            for key, eh in (("e", EYE), ("c", POSE_EYE["crouch"])):
                e = (ax, b["y"] + eh, az); ex, ey, ez = tx-e[0], ty+EYE-e[1], tz-e[2]; d = math.sqrt(ex*ex+ey*ey+ez*ez)
                if d > 1.5: k = (d - 1.0) / d; reqs[f"{key}{i}_{n}"] = (i, e, (ex*k, ey*k, ez*k))
        if reqs:
            res = (yield reqs); self.ctx.inc("rays", len(reqs)); nw = []
            for n, (r, cx, cz, ch, hd) in enumerate(walls):
                if hd <= HUG_M or not HUG_ON: nw.append((r, cx, cz, ch, hd)); self.ctx.inc("hug_close"); continue
                dx, dz = tx - cx, tz - cz; L = math.hypot(dx, dz) or 1.0; mv = hd - HUG_GAP_M; ax, az = cx + dx / L * mv, cz + dz / L * mv
                pth, he, hc2 = res.get(f"h{i}_{n}"), res.get(f"e{i}_{n}"), res.get(f"c{i}_{n}")
                if pth is not None and not (blocked(pth) and pth[1] < mv - 0.3) and cover_hit(he, HUG_M + 0.5):
                    nw.append((r + mv, ax, az, bool(cover_hit(hc2, HUG_M + 0.5)), HUG_GAP_M)); self.ctx.inc("hug_moved")
                else: nw.append((r, cx, cz, ch, hd)); self.ctx.inc("hug_kept")
            walls = nw
        reqs = {}
        for n, (r, cx, cz, ch, _hd) in enumerate(walls[:6]):
            dx, dz = tx - cx, tz - cz; L = math.hypot(dx, dz) or 1.0; px, pz = dz / L, -dx / L
            for m, off in enumerate(SIDE_OFFSETS):
                for sd in (1, -1):
                    bx, bz = cx + sd*off*px, cz + sd*off*pz; key = f"{n}_{m}_{'a' if sd > 0 else 'b'}"
                    reqs[f"x{i}_{key}"] = (i, (cx, knee_y(b), cz), (bx - cx, 0.0, bz - cz))   # knee-height path A -> B
                    e = (bx, b["y"] + EYE, bz); ex, ey, ez = tx-e[0], ty+EYE-e[1], tz-e[2]; d = math.sqrt(ex*ex+ey*ey+ez*ez)
                    if d > 1.5: k = (d - 1.0) / d; reqs[f"y{i}_{key}"] = (i, e, (ex*k, ey*k, ez*k))
                    if ch:                                                                     # v36z10: crouched eye at B
                        e = (bx, b["y"] + POSE_EYE["crouch"], bz); ex, ey, ez = tx-e[0], ty+EYE-e[1], tz-e[2]; d = math.sqrt(ex*ex+ey*ey+ez*ez)
                        if d > 1.5: k = (d - 1.0) / d; reqs[f"z{i}_{key}"] = (i, e, (ex*k, ey*k, ez*k))
        res = (yield reqs); self.ctx.inc("rays", len(reqs))
        best = None
        for n, (r, cx, cz, ch, _hd) in enumerate(walls[:6]):
            dx, dz = tx - cx, tz - cz; L = math.hypot(dx, dz) or 1.0; px, pz = dz / L, -dx / L
            for m, off in enumerate(SIDE_OFFSETS):
                for sd in (1, -1):
                    key = f"{n}_{m}_{'a' if sd > 0 else 'b'}"; pth, see = res.get(f"x{i}_{key}"), res.get(f"y{i}_{key}")
                    if pth is None or (blocked(pth) and pth[1] < off): self.ctx.inc("peek_b_path"); continue
                    sc_ = res.get(f"z{i}_{key}")
                    if CROUCH_PEEK and ch and sc_ is not None and not blocked(sc_):   # v36z10 (user order 'crouched side-peek'): lowest pose that sees wins
                        self.ctx.inc("peek_found"); self.ctx.inc("peek_crouch")
                        return (r, (cx, cz), (cx + sd*off*px, cz + sd*off*pz), "crouch")
                    if see is None or blocked(see): self.ctx.inc("peek_b_blind"); continue
                    if best is None: best = (r, (cx, cz), (cx + sd*off*px, cz + sd*off*pz), "stand")
        if best: self.ctx.inc("peek_found"); self.ctx.inc("peek_stand")
        return best
        self.ctx.inc("peek_none"); return None
    def at_hold(self, i, b):
        """v22/v23 (user rules 2026-10-26): anti-armour weapons only against non-soldier targets; against soldiers use a firearm.
        v23: switch items (items.py) when the bot has the right kind of firearm: soldier (or unresolved) target -> best non-AT
        firearm (AT kits: the pistol), 'other' target -> AT weapon. True = do not fight/fire this tick (wrong weapon, switching)."""
        import time
        md_ = self.ctx.__dict__.get("medic")
        if md_ is not None and md_.pack_kept(i, time.time()): self.ctx.inc("medwalk_pack_kept"); return True   # s8t498 MEDWALKKEEP (rule in medic.py)
        tk = self.targets.of(b.get("thr")) if b else None
        cur_at = bool(self.weapons.anti_armour(i))
        want_at = tk == "other"
        sol = b.get("sol"); dry = {n for (j, s_, n) in self.dry if j == i and s_ == sol}
        cur = self.weapons.template_of(i)
        mi = self.weapons.melee_index(i)
        if cur in dry or (mi is not None and mi == self.weapons.items.current(i)):     # v25: out of ammo / holding the knife
            return self.out_of_ammo(i, b, tk, want_at, dry)
        w = self.weapons.db.get(cur or "")
        if cur is not None and not (isinstance(w, dict) and w.get("cells")):   # v29c: MedPack/grenade/... in hand (the native AI picks items
            ix = self.weapons.best_firearm(i, want_at, dry)                       # by itself after a hand-back: run 13:48, 0.4 s) -> firearm
            if ix is None and want_at: ix = self.weapons.best_firearm(i, False, dry)
            if ix is not None:
                if self.weapons.items.select(i, ix, time.time()): return False
                key = ("nf", i, cur)
                if key not in self.aa_logged:
                    self.aa_logged.add(key); self.ctx.inc("nonfire_switch")
                    if self.ctx.rn("nonfire_switch") <= 30: self.ctx.log(f"bot{i} switching {cur} (not a firearm) -> {self.weapons.items.by_index(i).get(ix)} (index {ix}) to fight")
                return True
        if cur_at == want_at: return False
        ix = self.weapons.best_firearm(i, want_at, dry)
        if ix is not None:
            items = self.weapons.items
            if items.select(i, ix, time.time()): return False
            key = ("sw", i, ix)
            if key not in self.aa_logged:
                self.aa_logged.add(key); self.ctx.inc("item_switch")
                if self.ctx.rn("item_switch") <= 30:
                    self.ctx.log(f"bot{i} switching {self.weapons.template_of(i)} -> {items.by_index(i).get(ix)} (index {ix}) for a {tk or 'unresolved'} target")
            return True
        if want_at: return False          # no AT weapon: fight a vehicle with what it has (bullets may do nothing - UNVERIFIED)
        # v59z114 (USER 2026-11-16: 'When there are no pistols in the kits (as with many Forgotten Hope kits), just use the primary weapon at close
        # range'): an anti-armour weapon with no other firearm in the kit fights a soldier within AT_SELF_M; farther out it keeps its rounds [D]
        d_ = math.dist((b["x"], b["y"], b["z"]), b["t"]) if b and b.get("t") else None
        if d_ is not None and d_ <= AT_SELF_M: self.ctx.inc("at_self_defence"); return False
        key = (i, b.get("thr") if b else None)
        if key not in self.aa_logged:
            self.aa_logged.add(key); self.ctx.inc("at_hold")
            if self.ctx.rn("at_hold") <= 20: self.ctx.log(f"bot{i} holds fire: anti-armour weapon {self.weapons.template_of(i)} vs {tk or 'unresolved'} target, no other firearm known")
        return True
    def out_of_ammo(self, i, b, tk, want_at, dry):
        """v25 (user 2026-10-26: knife only when out of ammo and the enemy is within arm's length). Another firearm with ammo
        (right kind first, then any) -> switch to it; else knife when the target is within MELEE_M; else hold fire (seek cover)."""
        import time
        now = time.time(); items = self.weapons.items
        ix = self.weapons.best_firearm(i, want_at, dry)
        if ix is None: ix = self.weapons.best_firearm(i, not want_at, dry) if not want_at else None
        if ix is None:
            # v25b (user 22:38): a bot that goes for the knife rushes the enemy regardless of its own life -> select it at any range;
            # engage() then runs at the target and stabs within MELEE_M.
            mi = self.weapons.melee_index(i)
            if mi is not None:
                # v59z114 (USER 2026-11-16: 'only save the knife for when out of ammo at extremely close range'; the v25b rule took it at any
                # range and ran at the enemy): the knife only with the target within KNIFE_M [D]; farther out no fight (cover), as a dry bot
                d_ = math.dist((b["x"], b["y"], b["z"]), b["t"]) if b and b.get("t") else None
                # v59z130 (USER 2026-11-18 'throwable knives'): a knife the data marks as thrown (weapgen: XPack2 Commando / Elite knife, 5 per
                # life, Fire throws, AltFire stabs) is taken out to its throw reach (Weapons.throw_m, ~32 m at 30 m/s) - still only when dry
                lim_ = max(KNIFE_M, self.weapons.throw_m(items.by_index(i).get(mi)))
                if d_ is None or d_ > lim_: self.ctx.inc("knife_far_hold"); return True
                if items.select(i, mi, now): return False
                self.ctx.inc("knife_select"); return True
            self.ctx.inc("dry_hold"); return True
        if items.select(i, ix, now): return False
        key = ("dry", i, ix)
        if key not in self.aa_logged:
            self.aa_logged.add(key); self.ctx.log(f"bot{i} out of ammo ({', '.join(sorted(dry)) or 'knife'}) -> {items.by_index(i).get(ix)} (index {ix})")
        return True
    def _drive(self, g):
        """run one ray generator to the end, one cast_batch per yield (the old synchronous behaviour)"""
        try:
            req = next(g)
            while True: req = g.send(self.ctx.cast_batch(req))
        except StopIteration: pass
    def run_pending(self, now=None):
        """v48r (USER: never block on rays): every fight-start search advances ONE ray round per tick, only once all of its replies are in
        (cap RAY_WAIT_S); its rays go out with everyone else's in ctx.ray_flush() at the end of the tick. A search is dropped when the bot is
        gone, when something else re-planned it (the plan is no longer the one it expects) or after SEARCH_MAX_S."""
        now = now if now is not None else __import__("time").time()
        for i, e in list(self.pend.items()):
            g = e["g"]; cur = self.ctx.plan.get(i)
            if i not in self.ctx.bots or cur is not e["expect"]:
                g.close(); del self.pend[i]; self.ctx.inc("fstart_dropped")
                if e["gm"]: self.ctx.ray_take(e["gm"], False)   # s8t334 (review): its queued rays leave with it
                continue
            if now - e["t0"] > SEARCH_MAX_S:
                g.close(); del self.pend[i]; self.ctx.inc("fstart_timeout")
                if e["gm"]: self.ctx.ray_take(e["gm"], False)
                if cur is not None and cur.get("state") == "FSEARCH":
                    if SEARCH_TIMEOUT_FIGHT: self.ctx.inc("fstart_timeout_fight"); self.begin(i, now, (cur.get("why") or "fight") + "; spot search timed out, in place", e.get("commit", False), None)
                    else: self.ctx.plan.pop(i, None)
                continue
            try:
                if e["gm"] is None: req = next(g)
                elif self.ctx.ray_ready(e["gm"]) or now - e["sent"] > RAY_WAIT_S: req = g.send(self.ctx.ray_take(e["gm"])); e["rounds"] += 1
                else: continue
                e["gm"] = self.ctx.ray_submit(req, prio=2); e["sent"] = now   # s8t334: the searches' own queue (core.RAY_PRIO)
            except StopIteration:
                del self.pend[i]; self.ctx.inc("fstart_done"); self.ctx.inc("fstart_rounds", e["rounds"])
                if e["cb"]: e["cb"]()
    def run_pending_one(self, i, now):
        """submit the first round of a new search right away (same tick)"""
        e = self.pend.get(i)
        if e is None or e["gm"] is not None: return
        try: e["gm"] = self.ctx.ray_submit(next(e["g"]), prio=2); e["sent"] = now
        except StopIteration:
            del self.pend[i]
            if e["cb"]: e["cb"]()
    def start(self, i, now, why, b=None, reload=False, on_done=None, keep_plan=False):
        if RAYBATCH and i in self.pend: self.ctx.inc("fstart_busy"); return   # v48r: a search for this bot is already running
        # v36j: remember the target key NOW - find_spot/find_peek cast rays, cast_batch pumps packets and an S packet replaces ctx.bots with
        # fresh dicts without 'tb' (run 22:02: tk set on only 50 fights' worth of ticks, every flush saw tb None)
        if not hasattr(self, "tk_pending"): self.tk_pending = {}
        self.tk_pending[i] = b.get("tb") if b is not None else None
        if b is not None and self.at_hold(i, b):
            self.ctx.plan[i] = dict(state="HOLD", target=None, t0=now, why="switching to a firearm to fight", fw=now)   # v33d fw: a fight is wanted
            if on_done: on_done()   # v48q
            return
        commit = random.random() < FIGHT_COMMIT
        if not reload and b is not None and b.get("t") is not None and math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) <= CLOSE_FIGHT_M and _other_storey(b):
            self.ctx.inc("close_other_storey")   # v59z211: not point-blank - another floor; the normal spot search / hunt below
        elif not reload and b is not None and b.get("t") is not None and math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) <= CLOSE_FIGHT_M:
            # v36z3 (user 00:05: an engineer at ~3 m did nothing; run r32 bot23: FMOVE 4.3 s to a spot 2.5 m away, mean |err| 64 deg,
            # then died) -> at point-blank range fight where it stands
            self.ctx.inc("close_in_place"); self.begin(i, now, why + "; point-blank, in place", commit, None)
            if on_done: on_done()   # v48q
            return
        if CLOSE_SEEN_M is not None and not reload and not keep_plan and b is not None and b.get("t") is not None and not _other_storey(b) \
                and math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) <= CLOSE_SEEN_M and self._seen_fresh(i, b, now):
            # s8t335 (rule at CLOSE_SEEN_M): a close target this bot sees -> fight where it stands
            self.ctx.inc("fstart_close_seen"); self.begin(i, now, why + f"; close ({math.dist((b['x'], b['z']), (b['t'][0], b['t'][2])):.0f} m) and seen, in place", commit, None)
            if on_done: on_done()
            return
        g = self._start_rays(i, now, why, b, reload, commit, hunt_ok=not keep_plan and not reload)
        if RAYBATCH:   # v48r: background search; the bot waits in FSEARCH (or keeps its current plan when keep_plan)
            if keep_plan: expect = self.ctx.plan.get(i)
            else: expect = self.ctx.plan[i] = dict(state="FSEARCH", target=None, t0=now, why=why)
            self.pend[i] = dict(g=g, cb=on_done, expect=expect, t0=now, gm=None, sent=now, rounds=0, commit=commit); self.ctx.inc("fstart_deferred")
            self.run_pending_one(i, now); return
        self._drive(g)
        if on_done: on_done()
    def _seen_fresh(self, i, b, now):
        """s8t335: this bot's own sighting of its target b['tb'] is CLOSE_SEEN_FRESH_S old or younger"""
        sv_ = getattr(self, "perc", None) and self.perc.seen.get(i)
        return bool(sv_) and sv_[0] == b.get("tb") and now - sv_[1] <= CLOSE_SEEN_FRESH_S
    def _start_rays(self, i, now, why, b, reload, commit, hunt_ok=False):
        """v48q: the ray part of start() as a generator (find_spot then, if needed, find_peek); logic as before."""
        sp_ = getattr(self, "spots", None)
        if WIN_FIGHT and hunt_ok and sp_ is not None and b is not None and b.get("t") is not None:
            # v49b (USER 2026-10-31: fight from upper floors): target >= WIN_MIN_D away -> a window spot within WIN_R (3D) whose eyes see >= 15 m
            # toward the target and whose torso is covered (spots.window) beats a street firing spot; walked by bf42brain.win_step
            tx_, ty_, tz_ = b["t"]; d_ = math.hypot(tx_ - b["x"], tz_ - b["z"])
            sv_ = getattr(self, "perc", None) and self.perc.seen.get(i)
            seen_ = bool(sv_) and sv_[0] == b.get("tb") and now - sv_[1] < 1.0   # v49f (USER OK after the window A/B): only for a target this bot SEES
            if not seen_: self.ctx.inc("win_skip_unseen")
            if d_ >= WIN_MIN_D and seen_:
                brg_ = math.degrees(math.atan2(tx_ - b["x"], tz_ - b["z"]))
                wt_ = getattr(self.ctx, "window_taken", None)   # v49i: every window in use (walkers, fighters, watchers, holders)
                taken = wt_(i) if wt_ else [pj["goal"] for j, pj in self.ctx.plan.items() if j != i and pj.get("state") == "WIN"]
                sb = sp_.best(b["x"], b["y"] - 1.0, b["z"], WIN_R, brg_, taken, b["x"], b["y"] - 1.0, b["z"], up=True)
                if sb:
                    x_, y_, z_ = sp_.p(sb[1]); tk_ = self.tk_pending.pop(i, b.get("tb")) if hasattr(self, "tk_pending") else b.get("tb")
                    self.stand(i); self.ctx.plan[i] = dict(state="WIN", target=None, t0=now, why=why, k=sb[1], goal=(x_, y_, z_), pose=sb[2], tk=tk_)
                    self.ctx.inc("win_start"); self.ctx.inc("winlog")
                    if self.ctx.rn("winlog") <= 80: self.ctx.log(f"bot{i} WIN to window spot {sb[1]} ({x_:.1f},{y_:.1f},{z_:.1f}) {sb[2]}, target {d_:.0f} m ({why})")
                    return
        if False: yield   # keeps this a generator when it returns before the first ray round
        if FAR_INPLACE_M is not None and not reload and b is not None and b.get("t") is not None:   # s8t334 (farsearch): far -> in place, no rays
            d_f = math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2]))
            if d_f > FAR_INPLACE_M:
                self.ctx.inc("fstart_far_inplace"); self.begin(i, now, why + f"; far ({d_f:.0f} m), in place", commit, None); return
        ck = None; c = self.__dict__.setdefault("scache", {}).get(i)   # v48r step 2: reuse a recent search (bot <= 1 m, target <= 2 m moved, < SCACHE_S) [D]
        if b is not None and b.get("t") is not None:
            ck = (round(b["x"]), round(b["z"]), round(b["t"][0] / 2), round(b["t"][2] / 2))
        if ck is not None and c and now - c[0] < SCACHE_S and c[1] == ck:
            spot, pk_c = c[2], c[3]; self.ctx.inc("spot_cache_hit")
        else:
            if b is not None: self.__dict__.setdefault("crej", {})[i] = 0
            spot = (yield from self.find_spot(i, b)) if b is not None else None; pk_c = "?"
            if spot is None and b is not None and self.crej.get(i):   # v59z77: no cover spot, and the spacing rule turned some down -> share cover
                spot = yield from self.find_spot(i, b, True); self.ctx.inc("spot_tight_found" if spot else "spot_tight_none")
        self.ctx.inc("spot_found" if spot else "spot_none")
        if spot: self.ctx.inc(f"spot_{spot[3]}_{spot[4]}")
        poses = (spot[3], spot[4]) if spot else None
        side = None
        if b is not None and (spot is None or spot[4] == "prone"):      # v33: a wall to step out from beats prone/no cover
            pk = (yield from self.find_peek(i, b)) if pk_c == "?" else pk_c
            if ck is not None and pk_c == "?": self.scache[i] = (now, ck, spot, pk); pk_c = "stored"
            if pk: side = (pk[1], pk[2], pk[3]); poses = ("side", "side"); spot = (pk[0], pk[1][0], pk[1][1], "side", "side")
        if ck is not None and pk_c == "?": self.scache[i] = (now, ck, spot, None)   # spot good enough, no peek search was needed
        if spot and spot[0] > 0 and b is not None and getattr(self.ctx, "on_floor", None) is not None and self.ctx.on_floor(b):
            # v59z220 (USER 2026-12-01 Omaha test 02:30: 'still seem a little slow getting up the bunkers'). FACT [V bf42brain.log 02:38:42]: bot13 on the
            # east bunker's upper floor (1060,39.7,1131) got 'firing spot 2.5 m' = a spot of the walking map, a floor below: 61 m down the stairs against
            # nine men on their way up (N3FAIL x8, FIGHTCLUMP 'FMOVE ... 8 team mates within 5 m'). On a building's floor the fight is fought from there [D]
            spot = (0.0, b["x"], b["z"], spot[3] if spot[3] != "side" else "stand", spot[4] if spot[4] != "side" else "crouch"); side = None; poses = None; self.ctx.inc("fmove_other_floor")   # (the cover belongs to the other spot: fights in the open, where he stands)
        if spot and spot[0] > 0:
            v = max(FMOVE_MIN_MPS, self.ctx.speed.get(i, FMOVE_DEFAULT_MPS)); turn = abs(wrap(bearing(b, spot[1], spot[2]) - b['hd'])) / TURN_DPS
            tmax = max(FMOVE_FLOOR_S, min(FMOVE_CAP_S, FMOVE_MARGIN_S + turn + spot[0] / v))
            self.ctx.plan[i] = dict(state="FMOVE", target=(spot[1], spot[2]), t0=now, tmax=tmax, why=f"to firing spot {spot[0]:.1f} m", commit=commit, poses=poses, side=side, kp=not hunt_ok)   # s8t335 review: kp = a reload / cover walk (keep_plan)
            self.ctx.log(f"bot{i} FMOVE to firing spot {spot[0]:.1f} m, fire {spot[3]} / cover {spot[4]} ({why}) | timeout {tmax:.1f} s at {v:.1f} m/s{'' if i in self.ctx.speed else ' (default)'}"); return
        if (HUNT_ON and hunt_ok and spot is None and side is None and b is not None and b.get("t") is not None
                and self.__dict__.get("spot_why", {}).get(i) == "seenone"):
            # v48w (USER 2026-10-31, t96i: 446 of 1197 failed searches = no spot within 16 m sees the target from any pose -> the bot stood in the
            # open 1.5 s and lost it): HUNT instead - walk toward the target (bf42brain.hunt_step, grid A*) until it is seen, then fight
            tk = self.tk_pending.get(i, b.get("tb")) if hasattr(self, "tk_pending") else b.get("tb")
            sv = getattr(self, "perc", None) and self.perc.seen.get(i)
            if sv and sv[0] == tk and now - sv[1] < 1.0:
                # v48w2 (t96j: 52/52 logged hunts ended 'seen' within 0.3 s - perception's vision ray (live target body) saw the target while the
                # spot rays aimed at the threat point did not) -> a real sighting < 1 s: no hunt, fight as before
                self.ctx.inc("hunt_skip_seen")
            elif HUNT_MAX_M is not None and math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) > HUNT_MAX_M:
                self.ctx.inc("hunt_far_skip")   # s8t334 (farsearch): no walk across open ground toward a far target - the fight begins in place
            else:
                self.tk_pending.pop(i, None)
                self.stand(i); self.ctx.plan[i] = dict(state="HUNT", target=None, t0=now, why=why, tk=tk, goal=(b["t"][0], b["t"][2]), path=None)
                self.ctx.inc("hunt_start"); self.ctx.inc("huntlog")
                if self.ctx.rn("huntlog") <= 40: self.ctx.log(f"bot{i} HUNT target {tk} at {math.dist((b['x'], b['z']), (b['t'][0], b['t'][2])):.0f} m: no spot within {SPOT_RINGS[-1]:.0f} m sees it ({why})")
                return
        if side: self.ctx.plan[i] = dict(state="PRE", side=side)
        self.begin(i, now, why, commit, poses)
    def begin(self, i, now, why, commit, poses):
        prev = self.ctx.plan.get(i) or {}; side = prev.get("side") if poses == ("side", "side") else None   # v33
        if poses == ("side", "side") and not side: poses = None
        peek = poses is not None
        self.ctx.plan[i] = dict(state="FIGHT", target=None, t0=now, why=why, seen=now, vis=True, vt=0, peek=peek, poses=poses, ph=now,
                                until=None if commit else now + random.uniform(*BREAK_S), side=side,
                                tk=getattr(self, "tk_pending", {}).pop(i, (self.ctx.bots.get(i) or {}).get("tb")))   # v36h: the fight's own target at its start (v36g set it a tick late)
        if side: self.ctx.inc("side_fights"); self.ctx.log(f"bot{i} SIDE-PEEK fight: cover ({side[0][0]:.1f},{side[0][1]:.1f}) <-> fire ({side[1][0]:.1f},{side[1][1]:.1f}), {math.dist(side[0], side[1]):.1f} m apart, {side[2] if len(side) > 2 else 'stand'}")
        self.ctx.inc("fights"); r = self.weapons.ranges(i)
        self.ctx.log(f"bot{i} FIGHT ({why}) {'from cover (fire %s / cover %s, blocker within %.0f m)' % (poses + (COVER_NEAR_M,)) if peek else 'in the open'} {'commit' if commit else 'break off at +%.1f s' % (self.ctx.plan[i]['until'] - now)}"
                     f" | ranges {'unknown' if r is None else '%.0f/%.0f m' % r}")
    def update(self, i, b, pl, now):
        """Runs a FIGHT tick. Returns the plan to continue with: pl (still fighting), None (ended) or a BREAK plan."""
        ctx = self.ctx
        tk = b.get("tb") if b.get("tb") is not None else pl.get("tk"); pl["cur_tb"] = tk   # v40j; v40l: the target this fight tick used (audit A4) (audit a4/a5 A4: 14-17 fights went on 1-2 s at a dead target)
        hl = getattr(self, "health", None)
        if isinstance(tk, int) and hl is not None and hl.dead(tk):
            ctx.log(f"bot{i} FIGHT end: target bot{tk} killed"); ctx.inc("f_killed"); self.stand(i); ctx.plan.pop(i, None); return None
        if VEGFIRE_F: self._sus(i, b, pl, tk, now)   # s8t449 VEGFIRE (rules at perception.VEGFIRE_ON): his believed spot in foliage
        if pl.get("vis") or pl.get("ducked") or pl.get("sus"): pl["seen"] = now   # ducking behind cover on purpose is not losing the target
        lost_s = LOST_S; cw_ = _mk506.cover_walk(pl, b, now)   # s8t506 COVERWALK (rule in movekeep.py)
        if cw_: pl["seen"] = max(pl["seen"], now); pl["cgw"] = True; ctx.inc("f_cover_keep")
        elif pl.pop("cgw", None) and pl.get("omode") == "cover": pl["seen"] = max(pl["seen"], now + _mk506.COVER_SIT_S - LOST_S); ctx.inc("f_cover_there")
        if b.get("t") is not None and math.hypot(b["t"][0] - b["x"], b["t"][2] - b["z"]) <= CLOSE_WATCH_M and not _other_storey(b):   # v59z98; v59z211: same storey only
            lost_s = CLOSE_LOST_S
            if now - pl["seen"] > CLOSE_BLIND_S and not pl.get("close_watch"):
                pl["close_watch"] = True; ctx.inc("f_close_watch")
                if ctx.rn("f_close_watch") <= 40: ctx.log(f"bot{i} FIGHT close watch: target {math.hypot(b['t'][0] - b['x'], b['t'][2] - b['z']):.0f} m away out of sight - standing, aim held up to {CLOSE_LOST_S:.0f} s")
            elif pl.get("vis") and pl.get("close_watch"): pl.pop("close_watch", None); ctx.inc("f_close_watch_seen")
        elif pl.get("close_watch"): pl.pop("close_watch", None)
        np_t = pl.get("rp_np_t")   # s8t333 review [2] (lrpose): a blind prone's crouch try (range_pose) - unseen since it began -> room for crouch, stand, one sight check
        if np_t is not None and pl["seen"] <= np_t and lost_s < RP_TRY_LOST_S: lost_s = RP_TRY_LOST_S; ctx.inc("f_lost_rptry_ticks")
        if now - pl["seen"] > lost_s:
            ctx.log(f"bot{i} FIGHT end: target out of sight {lost_s} s"); ctx.inc("f_lost"); ctx.inc("f_lost_close" if lost_s == CLOSE_LOST_S else "f_lost_far"); self.stand(i); ctx.plan.pop(i, None); self.__dict__.setdefault("lost_at", {})[i] = now   # s8t510 WINPOSE
            if not pl.get("ever_vis"):
                # v41r (p1: 21/25 fast pose flips = this end -> the next tick restarted a 'perceived enemy' side-peek fight on the same
                # unseen target, crouch again, every ~1.6 s): remember it; bf42brain skips perceived fights on it for PERC_RETRY_S
                self.__dict__.setdefault("perc_cool", {})[i] = (tk, now); ctx.inc("perc_cool_set")
            return None
        rw_ = getattr(self, "rounds", None)
        if rw_ is not None and tk is not None and rw_.blocked(i, tk, now):
            # v59z45 (USER s8t85: Allies 'mostly stood around getting shot' on the beach; FACT [V log]: bot56 stood 50 s in FIGHT at a target 283-296 m
            # up the slope, its rounds hit the ground 73-79 m out ('SHORT') - the eye saw the target, the gun's line did not): 3 impacts 15+ m short
            # within 15 s -> end the fight and keep moving; no fight on this target for RBLOCK_S (bf42brain gate)
            ctx.log(f"bot{i} FIGHT end: rounds blocked short of target {tk} (3 impacts 15+ m short) - moving on"); ctx.inc("f_rounds_blocked"); self.stand(i); ctx.plan.pop(i, None)
            self.__dict__.setdefault("rblock", {})[i] = (tk, now + RBLOCK_S); rw_.imp.pop(i, None); return None
        if self.at_hold(i, b) and self.weapons.anti_armour(i):   # v22; v36z3: a switch in progress (out of ammo, sidearm) keeps the fight
            ctx.log(f"bot{i} FIGHT end: anti-armour weapon vs infantry"); ctx.inc("f_at"); self.stand(i)
            ctx.plan[i] = dict(state="HOLD", target=None, t0=now, why="anti-armour weapon vs infantry"); return ctx.plan[i]
        if pl["until"] and now > pl["until"] and BREAKCOVER_ON and (cw_ or pl.get("omode") == "push" or not pl.get("danger")): pl["until"] = now + BREAK_ASK_S; ctx.inc("f_break_calm")   # s8t506 BREAKCOVER: nobody shoots at him - no reason to stop
        if pl["until"] and now > pl["until"]:
            ctx.log(f"bot{i} FIGHT end: breaking off to cover"); ctx.inc("f_break"); self.stand(i)
            ctx.plan[i] = dict(state="BREAK", target=None, t0=0, why="break off", brk=now); return ctx.plan[i]
        if self.ctx.rl_until.get(i, 0) > now and not pl.get("peek") and not pl.get("side") and not pl.get("rl_cover"):
            # v36z4 (user 00:13: a bot that must reload goes to cover first and peeks out only after the reload). Open fight + reload started
            # -> look for a firing spot with cover / a wall (start(); a fight from cover stays in the cover pose while reloading). No spot ->
            # keep fighting in the open (strafe continues while reloading).
            pl["rl_cover"] = True; ctx.inc("reload_cover_try")
            def _rl_done(i=i, pl=pl, ctx=ctx):   # v48q: same decision as before, applied when the (batched) search is done
                npl = ctx.plan.get(i)
                if npl is not None and (npl.get("state") != "FIGHT" or npl.get("peek") or npl.get("side")): ctx.inc("reload_cover_found"); return
                if npl is not None and npl is not pl: npl["rl_cover"] = True; npl["danger"] = pl.get("danger"); npl["dg_t"] = pl.get("dg_t", 0)
            self.start(i, now, "reloading: to cover", b, reload=True, on_done=_rl_done, keep_plan=True)
            if i in self.pend: return pl   # deferred: keep fighting this tick, the search result lands at the end of the tick
            npl = ctx.plan.get(i)
            if npl is not None and (npl.get("state") != "FIGHT" or npl.get("peek") or npl.get("side")): return npl
            if npl is not None and npl is not pl: pl = npl
        if pl.get("danger") and not pl.get("peek") and not pl.get("side") and OPEN_MOVE_ON and now - pl.get("odec_t", -1e9) > COVER_RETRY_S:
            pl["odec_t"] = now; self.push_or_cover(i, b, pl, now)   # v53x: push for the flag / terrain cover / ray cover search (below)
        if pl.get("omode") in ("push", "cover"): self.engage(i, b, pl, now); return pl
        if pl.get("danger") and not pl.get("peek") and not pl.get("side") and FAR_COVER_SKIP and FAR_INPLACE_M is not None and b.get("t") is not None \
                and now - self.__dict__.setdefault("ctry", {}).get(i, 0) > COVER_RETRY_S and math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) > FAR_INPLACE_M:
            self.ctry[i] = now; ctx.inc("cover_try_far_skip")   # s8t335: start() would only begin this fight again in place (rule at FAR_COVER_SKIP)
        if pl.get("danger") and not pl.get("peek") and not pl.get("side") and now - self.__dict__.setdefault("ctry", {}).get(i, 0) > COVER_RETRY_S:
            # v36x (user 23:36: a bot being hit strafed back and forth in the open instead of strafing into cover and back out): under
            # immediate threat in an open fight -> look for a firing spot with cover / a wall to step out from (start() = find_spot/find_peek)
            self.ctry[i] = now; ctx.inc("cover_try_danger")
            def _dg_done(i=i, ctx=ctx):   # v48q
                npl = ctx.plan.get(i)
                if npl is not None and (npl.get("state") != "FIGHT" or npl.get("peek") or npl.get("side")): ctx.inc("cover_found_danger")
                elif npl is not None: self.__dict__.setdefault("cfail", {})[i] = now   # s8t335 review: nothing found -> the wood may come (WOOD_AFTER_FAIL_S)
            self.start(i, now, f"under threat ({pl['danger']}): to cover", b, on_done=_dg_done, keep_plan=True)
            if i in self.pend: return pl
            npl = ctx.plan.get(i)
            if npl is not None and (npl.get("state") != "FIGHT" or npl.get("peek") or npl.get("side")): return npl
            if npl is not None and npl is not pl: npl["danger"] = pl["danger"]; npl["dg_t"] = pl.get("dg_t", 0); pl = npl   # still open: keep strafing
        self.engage(i, b, pl, now); return pl
    def engage(self, i, b, pl, now):
        """Stay paused: face the threat; pulse fire when own eye ray is clear and aligned; hold Reload when the magazine is empty."""
        ctx = self.ctx; tx, ty, tz = b["t"]; err = wrap(bearing(b, tx, tz) - aim_hd(b)); hold = self.at_hold(i, b)   # v22; v40 gun yaw
        look = max(-1.0, min(1.0, err / 30.0))
        if now - pl.get("vt", 0) > VIS_EVERY_S:
            pl["vt"] = now; pl["vtb"] = b.get("tb"); ray = self.fire_ray(b, pl)       # v30b: from the CURRENT pose's eye to the target's chest (the aim point)
            if ray: self.visq[f"v{i}"] = (i, ray[0], ray[1])
        if now - pl.get("mt", 0) > MAG_EVERY_S: pl["mt"] = now; ctx.send(f"botrep {i}")
        mag = self.weapons.mag_of(i)   # v36z2: None while botrep's mag belongs to another weapon
        _mi = self.weapons.melee_index(i)
        if _mi is not None and _mi == self.weapons.items.current(i): mag = None   # v36z9: r40 'KnifeAxis empty after 4 reloads' - no reload for the knife
        cur_t = self.weapons.template_of(i); st = self.weapons.stats(i) or {}; sc = self.__dict__.setdefault("shots", {})
        if sc.get(i, (None, 0))[0] != cur_t: sc[i] = (cur_t, 0)
        rw = getattr(self, "rounds", None); W = rw.cur_w(i) if rw else None; rb = self.__dict__.setdefault("rbase", {})   # v40f
        if W and rb.get(i, (None, 0))[0] != (cur_t, W): rb[i] = ((cur_t, W), rw.wn.get(W, 0))
        msrc = "rep" if mag is not None else "none"
        if mag is not None:
            sc[i] = (cur_t, 0)
            if W: rb[i] = ((cur_t, W), rw.wn.get(W, 0))
        elif st.get("mag") and not (_mi is not None and _mi == self.weapons.items.current(i)):
            # v40f (r73 13:05:57: bot13 Colt reloaded 4 s at 1-9 m from the user after 8 trigger PRESSES vs magSize 7): count real rounds
            # (DLL v79 round recorder, per weapon object) when the weapon is known; presses only as the fallback (v36z2 DESIGN)
            fired = (rw.wn.get(W, 0) - rb[i][1]) if W and i in rb else None
            if fired is not None:
                if fired >= st["mag"]: mag = "0"; msrc = "rnd"; ctx.inc("mag_rounds_empty")
            elif sc[i][1] >= st["mag"]: mag = "0"; msrc = "cnt"; ctx.inc("mag_counted_empty")
        duck = False
        if pl.get("side"):                                               # v33: step out (fire) / step back (cover), standing, DLL 'mv'
            A, B = pl["side"][:2]; per = FIRE_S + SIDE_COVER_S; ph = (now - pl["ph"]) % per
            sp = pl["side"][2] if len(pl["side"]) > 2 else "stand"
            if pl.get("close_watch"): sp = "stand"   # v59z98
            if pl.get("pose") != sp:                                       # v36z10: crouched side-peek holds Crouch for the whole fight
                ctx.set_pose(i, sp); pl["pose"] = sp   # v41m: game pose controller (was ctlx 29/28)
                if sp != "stand": ctx.posed.add(i)
            duck = (ph >= FIRE_S and pl.get("danger", "x") != "" and not pl.get("close_watch")) or ctx.rl_until.get(i, 0) > now; g = A if duck else B   # v36u: calm -> stay out and aim; v59z98: a close unseen target -> stay out
            ctx.send(f"mv {i} {g[0]:.2f} {g[1]:.2f} 1 {CTL_MS}")
            if getattr(self, "mover", None): self.mover._wake(i, b)
            ctx.inc("side_cover_ticks" if duck else "side_fire_ticks")
        elif pl.get("peek"):
            fp, cp = pl["poses"]; per = FIRE_S + COVER_S.get(cp, COVER_S["crouch"]); ph = (now - pl["ph"]) % per   # v49d: unknown cover pose -> crouch timing
            duck = (ph >= FIRE_S and pl.get("danger", "x") != "" and not pl.get("close_watch")) or ctx.rl_until.get(i, 0) > now   # v36u: calm -> stay in the fire pose
            pose = cp if duck else ("stand" if pl.get("close_watch") else fp)   # v59z98
            lpc = ctx.__dict__.get("pose_chg_t", {}).get(i)
            if pose != pl.get("pose") and pl.get("pose") is not None and lpc is not None and now - lpc < POSE_MIN_S:
                # v41n (user 23:19: bots crouch and stand up again immediately, repeatedly; d6 pose checks 0.1-0.5 s apart): perc.danger
                # is re-evaluated every 0.3 s and flips duck in the cover phase -> hold the current pose for POSE_MIN_S after any change
                pose = pl["pose"]; duck = (pose == cp and cp != fp); ctx.inc("pose_dwell_hold")
            if pose != pl.get("pose"):
                ctx.set_pose(i, pose)   # v41m (was ctlx 29/28)
                prev = pl.get("pose"); pl["pose"] = pose; ctx.inc(f"pose_{pose}")
                if pose != "stand": ctx.posed.add(i)
                if prev is not None and pl.get("y_pose") is not None:     # measured position drop between poses (verifies slots 28/29)
                    ctx.inc("poselog")
                    if ctx.rn("poselog") <= 30:
                        ctx.log(f"bot{i} pose check: {prev} y={pl['y_pose']:.2f} (after {now - pl['pose_t']:.1f} s) -> now {pose}")
                pl["pose_t"] = now
            pl["y_pose"] = b["y"]
        if RANGE_POSE and not pl.get("side") and not pl.get("peek"): self.range_pose(i, b, pl, now)   # v59z67: open fight at range
        pl["err"] = err   # v38b audit: yaw error to the target
        pl["ducked"] = duck   # v36z8: update() treats an intended duck (cover phase, reload in cover) as still in contact - was never set
        ly, aimed = self.aim(i, b, pl, err, now)   # v24
        if self.sidearm(i, b, pl, now): hold = True   # v36z: switching between a bolt-action primary and the sidearm this tick
        if getattr(self, "perc", None) and now - pl.get("dg_t", 0) > 0.3:   # v36u: immediate-threat state, re-evaluated every 0.3 s
            pl["dg_t"] = now; dg = self.perc.danger(i, b, now, getattr(self, "hits", None)); was = pl.get("danger")
            if dg and CLOSE_DANGER_M is not None and not dg.startswith("hit") and b.get("t") is not None and now - pl.get("seen", -1e9) < 1.0:
                # s8t334 (closedanger; facts at CLOSE_DANGER_M): a far shooter does not pull a bot out of a close fight it can see
                dgd_ = (getattr(self.perc, "danger_d", None) or {}).get(i)
                if dgd_ is not None and dgd_ > CLOSE_DANGER_FAR_M and math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) <= CLOSE_DANGER_M:
                    dg = ""; ctx.inc("danger_far_ignored_close")
            pl["danger"] = dg; ctx.inc("danger_ticks" if dg else "calm_ticks")
            if dg and not was and ctx.stats.get("dangerlog", 0) < 40: ctx.inc("dangerlog"); ctx.log(f"bot{i} DANGER: {dg}")
        if ctx.rl_until.get(i, 0) > now:
            fire = 0; pl["nofire"] = "reload"; nf = pl.setdefault("nfc", {}); nf["reload"] = nf.get("reload", 0) + 1
        else:
            if not pl.get("rl") and i in ctx.rl_until:   # s8t51: a hold that ended under ANOTHER plan dict (the plan changed during the reload) = a finished reload too
                pl["rl"] = ctx.rl_until[i]; ctx.inc("reload_end_newplan")   # (FACT s8t50: reload_swept 0, bot11's Garand reloaded 11 s and never fired)
            if pl.get("rl"):
                pl["rl"] = 0; self.reload_off(i); pl["chk"] = (now + 1.5 * MAG_EVERY_S, cur_t)   # v25: re-check mag
                rb.pop(i, None); sc[i] = (cur_t, 0)   # s8t51: the counted magazine is full after the hold (rounds AND presses; the game's mag, when botrep has it, re-checks below)
                if self.weapons.mag_of(i) is None:
                    sc[i] = (cur_t, 0)                                                          # v36z2: counted magazine refilled (UNVERIFIED)
                    if W: rb[i] = ((cur_t, W), rw.wn.get(W, 0))                                  # v40f
            chk = pl.get("chk")
            if chk and now > chk[0]:
                pl.pop("chk")
                dk = (i, b.get("sol"), chk[1]); dc = self.__dict__.setdefault("dryc", {})
                if mag == "0" and chk[1] == self.weapons.template_of(i):   # still empty after a full reload hold -> no reserve ammo (UNVERIFIED)
                    dc[dk] = dc.get(dk, 0) + 1; ctx.inc("dry_check")
                    if dc[dk] >= DRY_CHECKS:   # v36z3: r32 bot23 K98 'empty after reload' at 00:04:57, mag=5 at 00:05:07 -> one check is not enough
                        self.dry[dk] = now; ctx.inc("dry")
                        ctx.log(f"bot{i} {chk[1]} empty after {dc[dk]} reloads -> treated as out of ammo")
                    else: pl["rlmag"] = None   # press Reload again
                else: dc.pop(dk, None)
            if mag == "0" and pl.get("rlmag") != ctx.botrep_seq.get(i) and not pl.get("chk"):   # v36z2: a NEW botrep after the re-check
                pl["rl"] = now + max(RELOAD_HOLD_S, st.get("reload") or 0.0); ctx.rl_until[i] = pl["rl"]; pl["rlmag"] = ctx.botrep_seq.get(i); ctx.send(f"ctlx {i} 24 1"); ctx.inc("reloads"); fire = 0; pl["nofire"] = "reload start"   # v36z2: hold for the weapon's reloadTime (P38 4.0, Mp40 4.3 s; unit s UNVERIFIED)
            else:
                pl["pz"] = not pl.get("pz", False)
                held = self.weapons.held_fire(i)   # v18: hold the trigger where held fire was measured to work (pulsing halved the rate)
                fire = 1 if ((pl.get("vis") or pl.get("sus")) and (aimed or DLL_GATE) and (held or pl["pz"]) and not duck and not hold) else 0   # s8t449 VEGFIRE: + his believed spot
                if not fire:
                    pl["nofire"] = "novis" if not (pl.get("vis") or pl.get("sus")) else "notaimed" if not (aimed or DLL_GATE) else "duck" if duck else "hold" if hold else "pulse"   # v40j audit B1
                    nf = pl.setdefault("nfc", {}); nf[pl["nofire"]] = nf.get(pl["nofire"], 0) + 1   # v40l: reasons since the last trigger press
                else: pl["nfc"] = {}
                if held and fire and not self.burst_ok(i, b, pl, now): fire = 0; ctx.inc("burst_pause")   # v53x: suppressive bursts inside burst_ok
                if held: self.steady(i, b, pl, now)   # v59z142: the spread terms every tick (burst_ok reads them)
                if not held:   # v59z141 steady aim (rule at weapons.steady_terms): single-shot weapons wait until the spread has shrunk
                    ok_ = self.steady(i, b, pl, now)
                    if fire and not ok_:
                        mv_ = getattr(self, "perc", None) is not None and self.perc.speed.get(i, 0.0) > STILL_MPS
                        h0_ = pl["sh0"] if ("sh0" in pl and now - pl.get("sh_last", -1e9) < 0.5) else now; pl["sh0"] = h0_; pl["sh_last"] = now
                        if mv_ or now - h0_ < STEADY_MAX_S: fire = 0; pl["nofire"] = "steady"; ctx.inc("steady_hold")
                        else: ctx.inc("steady_timeout")
                    if fire or ok_: pl.pop("sh0", None)
                if held and fire: ctx.inc("held_fire")
                pl["shot"] = bool(held and fire)
                if fire: pl["fire_t"] = now; pl["pulses_nr"] = pl.get("pulses_nr", 0) + 1   # v38b audit: last trigger press, presses since the last round
                ctx.inc("pulses", fire)
                if fire and not held:
                    pc_ = self.__dict__.setdefault("press_t", {}); gap_ = 0.9 * 60.0 / st["rpm"] if (PRESS_COUNT_AIMED and st.get("rpm")) else 0.0
                    if not PRESS_COUNT_AIMED or ((aimed or not DLL_GATE) and now - pc_.get(i, -1e9) >= gap_):   # s8t335 (rule at PRESS_COUNT_AIMED)
                        sc[i] = (cur_t, sc.get(i, (cur_t, 0))[1] + 1); pc_[i] = now   # v41l: c1 KeyError 21 here (removal path NOT found)
                    else: ctx.inc("press_uncounted")
        thr = 0
        mi = self.weapons.melee_index(i)
        if mi is not None and mi == self.weapons.items.current(i):   # v25b knife: rush the target, stab within MELEE_M
            d = math.dist((b["x"], b["y"], b["z"]), b["t"]); ctx.inc("rush_ticks"); pl["peek"] = False
            kn_ = self.weapons.items.by_index(i).get(mi); kk_ = self.weapons.knife_kind(kn_); tm_ = self.weapons.throw_m(kn_)
            thr = 1 if abs(err) < 45 and d > 0.8 else 0
            fire = 1 if (d <= MELEE_M and abs(err) < 20) else 0; ly = 0.0
            if kk_ == "alt":   # v59z130: the stab of a throw-knife is its AltFire child (data) - DLL 'alt' press; Fire would throw it
                if fire and now - pl.get("stab_t", -1e9) > STAB_EVERY_S: ctx.send(f"alt {i} {STAB_MS}"); pl["stab_t"] = now; ctx.inc("knife_stab_alt")
                fire = 0
                if MELEE_M < d <= tm_:   # throw from where it stands: aimed (raised aim point, fight.aim), one throw per THROW_EVERY_S
                    thr = 0
                    fire = 1 if (pl.get("vis") and (aimed or DLL_GATE) and now - pl.get("kthrow_t", -1e9) > THROW_EVERY_S) else 0
                    if fire: pl["kthrow_t"] = now; ctx.inc("knife_throw")
            if thr and getattr(self, "mover", None): self.mover._wake(i, b)
            if pl.get("pose") not in (None, "stand"): ctx.set_pose(i, "stand"); pl["pose"] = "stand"   # v41m
        if mi is None or mi != self.weapons.items.current(i): self.strafe(i, b, pl, now)   # v32
        if fire and self.weapons.held_fire(i) and not pl.get("danger") and getattr(self, "perc", None) and self.perc.speed.get(i, 0.0) > STILL_MPS and self.still_fire(i, b):   # v59z141: single-shot weapons -> steady
            fire = 0; ctx.inc("slow_fire_moving_hold")   # v36t/u: bolt-action, not under threat -> wait until still for an accurate shot; v59z68: any weapon whose data says so
        if msrc == "rep" and mag not in (None, "?"):                      # v36z10 SHOTDIST: rounds fired = drop of the game's own mag count
            try:
                mv_ = int(mag); lm = self.__dict__.setdefault("lastmag", {}).get(i)
                if lm and lm[0] == cur_t and 0 < lm[1] - mv_ <= 5:
                    pl["round_t"] = now; pl["pulses_nr"] = 0   # v38b audit
                    from .hits import dist_band
                    ctx.inc(f"sd_{dist_band(math.dist((b['x'], b['z']), (b['t'][0], b['t'][2])))}", lm[1] - mv_)
                self.lastmag[i] = (cur_t, mv_)
            except ValueError: pass
        if fire:
            from .hits import dist_band as _db
            _bd = _db(math.dist((b['x'], b['z']), (b['t'][0], b['t'][2])))
            ctx.inc(f"fe_{_bd}", int(abs(err) * 10)); ctx.inc(f"fn_{_bd}")
            if getattr(self, "perc", None) and self.perc.speed.get(i, 0.0) > STILL_MPS: ctx.inc(f"fm_{_bd}")
            if not aimed: ctx.inc(f"fu_{_bd}")
            if pl.get("tpose") is not None: ctx.inc(f"fp{pl['tpose']}_{_bd}")
        if fire:
            ctx.inc("aimed_shots")
            from .hits import dist_band                     # v36n: brain fire pulses per distance band (hit rate = hits / pulses)
            ctx.inc(f"fd_{dist_band(math.dist((b['x'], b['z']), (b['t'][0], b['t'][2])))}")
        if b.get("tb") == "H" and now - pl.get("fdbg", 0) > 0.5 and ctx.rn("firedbg") < 200:   # v36e diagnostics (user 21:48: bot tracked, never shot)
            pl["fdbg"] = now; ctx.inc("firedbg"); it = self.weapons.items
            ctx.log(f"FIREDBG bot{i} d={math.dist((b['x'], b['z']), (b['t'][0], b['t'][2])):.1f} err={err:+.0f} ly={ly:+.2f} aimed={aimed} vis={pl.get('vis')} "
                    f"mag={mag}/{msrc}/{sc.get(i, (0, 0))[1]} rl={ctx.rl_until.get(i, 0) > now} duck={duck} hold={hold} held={self.weapons.held_fire(i)} pz={pl.get('pz')} "
                    f"item={it.current_name(i)} melee={mi} fire={fire} thr={thr} side={bool(pl.get('side'))} peek={bool(pl.get('peek'))} pitch={pl.get('pitch')}")
        ctx.send(f"ctl {i} {thr} {look:.3f} {CTL_MS} {fire} {ly:.3f}")
    def sidearm(self, i, b, pl, now):
        """v36z (user 22:47/23:42: a sniper at close range should switch to its pistol; automatic primaries stay in hand). From weapon data:
        if the held weapon fires < SLOW_RPS and another non-AT firearm of the bot kills (model ttk) at least SIDEARM_GAIN x faster at this
        distance and the distance is within that weapon's preferred range -> select it; back to the primary beyond that range + SIDEARM_BACK_M.
        -> True while a switch is in progress (do not fire this tick)."""
        from .weapons import model_inputs, ttk as _ttk, ranges as _ranges
        it = self.weapons.items; d = math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2]))
        sas = self.__dict__.setdefault("sa", {}); key = (i, b.get("sol"))   # v36z2: per bot + soldier (a fight plan ends, the pistol stays in hand)
        sa = sas.get(key)                                            # (sidearm index, primary index, preferred range) while the sidearm is in use
        if sa:
            back = sa[2] + SIDEARM_BACK_M
            if d > back:
                if it.select(i, sa[1], now):
                    sas.pop(key, None); self._note(i, f"back to primary (d {d:.0f} m > {back:.0f} m)", "sa_back"); return False
                return True
            return not it.select(i, sa[0], now)
        if not self.slow_fire(i): return False
        cur = self.weapons.template_of(i); wc = model_inputs(self.weapons.db.get(cur or ""))
        if not wc or wc.get("damage") is None: return False
        tc = _ttk(max(d, 1.0), wc); best = None
        for ix, name in it.by_index(i).items():
            w = self.weapons.db.get(name)
            if name == cur or not isinstance(w, dict) or not w.get("cells") or self.weapons.anti_armour_name(name): continue
            m = model_inputs(w)
            if not m or m.get("damage") is None or m.get("rpm") is None or m.get("dev_mod") is None or m.get("spread_deg") is None: continue
            r = _ranges(m, self.weapons.view); ta = _ttk(max(d, 1.0), m)
            if r and d <= r[0] and ta * SIDEARM_GAIN <= tc and (best is None or ta < best[0]): best = (ta, ix, name, r[0])
        if best is None: return False
        pix = it.current(i)
        if pix is None: return False
        sas[key] = (best[1], pix, best[3]); self.ctx.inc("sidearm_switch")
        self._note(i, f"sidearm {best[2]} at {d:.0f} m (ttk {best[0]:.1f} s vs {cur} {tc:.1f} s)", "sa_log")
        return not it.select(i, best[1], now)
    def _note(self, i, msg, key):
        self.ctx.inc(key)
        if self.ctx.stats[key] <= 30: self.ctx.log(f"bot{i} {msg}")
        return False
    def still_fire(self, i, b):
        """v59z68 (USER: mods - 'forgotten hopes weapons ... are far less accurate when the player is moving'): this weapon should be fired standing
        still at this target: bolt-actions (slow_fire, v36t) or a first-shot hit chance on the move below MOVE_FIRE_MIN of the still one at the
        target's range (weapons.move_pen, from the weapon's speedDev [U formula])."""
        if self.slow_fire(i): return True
        t = b.get("t")
        if not t: return False
        mp_ = self.weapons.move_pen(i, math.hypot(t[0] - b["x"], t[2] - b["z"]))
        if mp_ >= MOVE_FIRE_MIN: return False
        # s8t359: floor by the fight's mobility - automatic weapons only (review: a single-shot weapon's steady gate still blocks every moving shot, so
        # without the leg pause semi-auto rifles / pistols zig-zagged and never fired)
        if not self.weapons.held_fire(i) or mp_ < MOVE_FIRE_MIN * (1.0 - MOB_FIRE_CUT * self.mob(i, b)): self.ctx.inc("still_fire_data"); return True
        self.ctx.inc("still_fire_mob_skip"); return False
    def mob(self, i, b, pl=None, now=None):
        """s8t359 (rule at WPOSTURE_ON): the fight's mobility m 0..1 = weapons.posture of bot i's held weapon and its target's, cached in the plan for
        MOB_EVERY_S per target; 0.0 = the old behaviour (switch off, no target, held weapon unknown / anti-armour)"""
        if not WPOSTURE_ON or b is None or not b.get("t"): return 0.0
        if pl is None: pl = self.ctx.plan.get(i)
        if now is None: now = __import__("time").time()
        tb = b.get("tb"); c = pl.get("wpm") if pl is not None else None
        if c is not None and c[1] == tb and 0.0 <= now - c[0] < MOB_EVERY_S: return c[2]
        d = math.hypot(b["t"][0] - b["x"], b["t"][2] - b["z"])
        pc_ = getattr(self, "perc", None); ng = getattr(pc_, "ngun", None); hs_ = getattr(pc_, "hum_seat", None)
        try:
            self.weapons.posture_report()
            if ng and isinstance(tb, int) and tb in ng: m, co, ct, src = 0.0, None, 1.0, "gun"   # a native gunner in a stationary gun (aim(): DLL seat aim)
            elif tb == "H" and ((hs_ and hs_[0]) or getattr(pc_, "hum_veh", False)): m, co, ct, src = 0.0, None, 1.0, "player gun/vehicle"   # review: the player on a map gun / crewing a vehicle
            else: m, co, ct, src = self.weapons.posture(i, tb, d)
        except Exception as e_:
            m, co, ct, src = 0.0, None, None, "err"; self.ctx.inc("wpost_err")
            if self.ctx.rn("wpost_err") <= 3: self.ctx.log(f"WPOSTURE exception {e_!r}")
        if pl is not None:
            if c is None or c[1] != tb or (c[2] >= MOB_MIN) != (m >= MOB_MIN):
                self.ctx.inc("wpost_mobile" if m >= MOB_MIN else "wpost_steady")
                if self.ctx.rn("wpost_log") < 60:
                    self.ctx.inc("wpost_log")
                    self.ctx.log(f"POSTURE bot{i} {self.weapons.template_of(i)} vs {'player' if tb == 'H' else tb} ({src}) at {d:.0f} m: caution own "
                                 f"{'-' if co is None else f'{co:.2f}'} faced {'-' if ct is None else f'{ct:.2f}'} -> mobility {m:.2f} ({'base-game style' if m >= MOB_MIN else 'steady'})")
            pl["wpm"] = (now, tb, m)
        return m
    def _move_share(self, d):
        """s8t359: -> (share of the mod's human first shots fired MOVING in d's distance band, band lo, band hi) from the replay data when the band
        holds HUMAN_POSE_MIN_N bursts, else CALM_MOVE_P within CALM_STRAFE_M (0 beyond)"""
        from .weapons import HUMAN_POSE_BANDS, HUMAN_POSE_MIN_N
        nb = len(HUMAN_POSE_BANDS); k = max(j for j in range(nb) if d >= HUMAN_POSE_BANDS[j] or j == 0)
        lo = HUMAN_POSE_BANDS[k]; hi = HUMAN_POSE_BANDS[k + 1] if k + 1 < nb else 1e9
        try: hf = self.weapons.human_fire()
        except Exception: hf = None
        mv = hf["move"][k] if hf else None
        if mv and mv[1] >= HUMAN_POSE_MIN_N: return mv[0] / float(mv[1]), lo, hi
        return (CALM_MOVE_P if d <= CALM_STRAFE_M else 0.0), lo, hi
    def calm_strafe(self, i, b, pl, now):
        """s8t359 (rule at WPOSTURE_ON): a calm open fight with base-game style weapons side-steps across the line to the target while the DLL aims /
        fires ('mv' does not turn the body) -> True while it strafes or pauses between legs"""
        ctx = self.ctx; t = b.get("t")
        def off_(why):
            if pl.get("cs_g") is not None or pl.get("cs_pause"): pl["cs_g"] = None; pl["cs_pause"] = 0.0
            if why and now - pl.get("cs_nt", 0.0) >= 1.0 and pl.get("cs_on"): pl["cs_nt"] = now; ctx.inc("calm_strafe_no_" + why)
            return False
        if not WPOSTURE_ON or not t: return off_("")
        # review s8t359: FIGHT plans only (HOLD / NOCOVER also run engage - a bot at a hidden / cover spot stays there), not a peek / side / cover-spot fight
        if pl.get("state") != "FIGHT" or pl.get("peek") or pl.get("side") or pl.get("omode") == "cover": return off_("spot")
        if (pl.get("pose") or "stand") != "stand" or b.get("pose") in (1, 2): return off_("pose")   # review: the game's pose too (idle / under-fire crouch)
        if pl.get("close_watch") or now - pl.get("seen", -1e9) > CALM_SEEN_S: return off_("unseen")   # review: a close target out of sight -> hold the aim
        ctx_ = self.ctx; nv_ = getattr(ctx_, "nav", None); kb_ = nv_._k(b["x"], b["z"]) if nv_ is not None else None
        if kb_ is None or nv_.grid[kb_] or b.get("bseat") == 1 or (getattr(ctx_, "on_floor", None) is not None and ctx_.on_floor(b)):
            return off_("floor")   # review: no map judgement (no nav / a building cell), an upper floor, a seat / boat - no legs there
        w_ = self.weapons.stats(i)
        if w_ is None or self.weapons.anti_armour(i) or self.slow_fire(i): return off_("weapon")
        m = self.mob(i, b, pl, now)
        if m < MOB_MIN: return off_("steady")
        d = math.hypot(t[0] - b["x"], t[2] - b["z"])
        if self.weapons.held_fire(i): mvok_ = not self.still_fire(i, b)   # review: only a weapon that fires on the move at this range strafes (else it walks without shots)
        else:
            from .weapons import steady_ok, move_spread
            dm_ = w_.get("dev_mod") or (1.0,); mvok_ = steady_ok(w_, d, move_spread(w_) * float(dm_[0] or 1.0), self.tgt_hh(b))
        if not mvok_: return off_("nofire")
        bd = pl.get("cs_band")
        if bd is None or d < bd[0] - RANGE_BAND_SLACK_M or d >= bd[1] + RANGE_BAND_SLACK_M:   # one draw per distance band (as range_pose)
            sh, lo, hi = self._move_share(d); on = random.random() < m * sh
            pl["cs_band"] = (lo, hi); pl["cs_on"] = on; ctx.inc("calm_strafe_draw_" + ("on" if on else "off"))
            if ctx.rn("calm_strafe_log") < 40:
                ctx.inc("calm_strafe_log"); ctx.log(f"CALMSTRAFE bot{i} {self.weapons.template_of(i)} target {d:.0f} m: mobility {m:.2f} x human moving share {sh:.2f} -> {'strafe' if on else 'stand'}")
        if not pl.get("cs_on"): return off_("")
        if now - pl.get("cs_ct", 0.0) >= 1.0: pl["cs_ct"] = now; ctx.inc("calm_strafe_s")   # bot-seconds
        if now < pl.get("cs_pause", 0.0): return True
        sg = pl.get("cs_g")
        if sg is not None and (math.hypot(sg[0] - b["x"], sg[1] - b["z"]) < STRAFE_REACHED_M or now >= pl.get("cs_t", 0.0)):
            pl["cs_g"] = None   # leg done -> a short pause (the weapon fires on the move here - checked above)
            pl["cs_pause"] = now + random.uniform(*CALM_PAUSE_S); ctx.inc("calm_strafe_pause"); return True
        if sg is None:
            dx, dz = t[0] - b["x"], t[2] - b["z"]; n = math.hypot(dx, dz) or 1.0; side = -pl.get("cs_sd", random.choice((-1, 1)))
            def leg_(s_): return (b["x"] + s_ * CALM_LEG_M * dz / n, b["z"] - s_ * CALM_LEG_M * dx / n)
            def bad_(g_): return ctx.crowded(i, g_[0], g_[1]) or not _grid_ok(ctx, b, g_[0], g_[1])
            g = leg_(side)
            if bad_(g):
                side = -side; g = leg_(side)
                if bad_(g): pl["cs_pause"] = now + random.uniform(*CALM_PAUSE_S); ctx.inc("calm_strafe_blocked"); return True
            pl["cs_sd"] = side; pl["cs_g"] = sg = g; pl["cs_t"] = now + CALM_LEG_S; ctx.inc("calm_strafe_legs")
        ctx.send(f"mv {i} {sg[0]:.2f} {sg[1]:.2f} 1 {CTL_MS}")
        if getattr(self, "mover", None): self.mover._wake(i, b)
        return True
    def slow_fire(self, i):
        """v36t (user 23:21: two snipers strafing in/out of cover never hit a prone player at ~66 m in 30 s): weapon data - K98Sniper
        minDev 0.0 but speedDev cap 0.8 (K98 0.25 / 1.5): moving adds far more spread than the weapon's own (current spread = minDev +
        fire + speed/turn/misc terms, weapons.py doc). Weapons firing < SLOW_RPS rounds/s (bolt-action) do not strafe and only fire when
        the bot is (nearly) still. 'speedDev[0] = cap of the speed term' is UNVERIFIED."""
        w = self.weapons.stats(i)
        return bool(w and w.get("rpm") is not None and w["rpm"] / 60.0 < SLOW_RPS)
    def strafe(self, i, b, pl, now):
        """v32: fighting in the open (no cover poses) -> sidestep left/right of the line to the target while aiming/firing (DLL 'mv';
        strafe = input slot 0, movetest 19:00). Spots are not ray-checked (a wall just stops the bot - acceptable for 2.5 m)."""
        if OPEN_MOVE_ON:   # v53w (USER 2026-11-01): caught in the open under fire -> keep moving toward cover / the objective while fighting
            # v53z (s7t18: open_move 0 times - the PC's strafe.txt is '1', so the old sidestep path ran instead): open_move wins over STRAFE_ON
            if pl.get("danger") and not pl.get("peek") and now - pl.get("rp_q", -1e9) > 0.5: self.open_move(i, b, pl, now)   # v53y: bolt-actions too (pause between legs); v59z119b: not while it drops to shoot (range_pose)
            else:
                pl.pop("omove", None)
                if not pl.get("danger"): self.calm_strafe(i, b, pl, now)   # s8t359: calm fight with base-game style weapons (rule at WPOSTURE_ON)
            return
        if not STRAFE_ON: return
        if pl.get("peek"): return   # v36z4: keep strafing while reloading in the open (user 00:13: stopped in the road)
        if not pl.get("danger"): self.ctx.inc("strafe_skip_calm"); return   # v36u: strafe only under immediate threat; calm -> stand and aim
        sg = pl.get("sg")   # v36j (user 22:03: strafe, stop, re-think): next leg as soon as the current point is reached (no timer pause);
                            # a leg also ends after STRAFE_LEG_S (wall in the way). Leg length STRAFE_M (DESIGN)
        if sg is None or math.hypot(sg[0] - b["x"], sg[1] - b["z"]) < STRAFE_REACHED_M or now >= pl.get("sw_t", 0):
            tx, _, tz = b["t"]; dx, dz = tx - b["x"], tz - b["z"]; n = math.hypot(dx, dz) or 1.0
            side = -pl.get("sd", random.choice((-1, 1)))
            g = (b["x"] + side * STRAFE_M * dz / n, b["z"] - side * STRAFE_M * dx / n)
            if self.ctx.crowded(i, g[0], g[1]):            # v36m: keep spacing - try the other side, else stay out of the crowd
                side = -side; g2 = (b["x"] + side * STRAFE_M * dz / n, b["z"] - side * STRAFE_M * dx / n)
                if not self.ctx.crowded(i, g2[0], g2[1]): g = g2
                else: side = -side; self.ctx.inc("strafe_crowded")
            pl["sd"] = side; pl["sg"] = g; pl["sw_t"] = now + STRAFE_LEG_S
            self.ctx.inc("strafes")
        self.ctx.send(f"mv {i} {pl['sg'][0]:.2f} {pl['sg'][1]:.2f} 1 {CTL_MS}")
        if getattr(self, "mover", None): self.mover._wake(i, b)
    def terrain_cover(self, i, b, tx, tz, ty_eye, rmax=None):
        """v53x: nearest spot within rmax (rings 3 / 6 / 9 / 12 m, 12 directions) where the level heightmap rises between a CROUCHED eye and the
        threat point (core.terrain_lip, ctx.terr = vnav.bin heights [V s7t4]) - cheap, no game rays; spots toward the threat score worse. -> (x, z) or None"""
        from .core import terrain_lip
        if getattr(self.ctx, "terr", None) is None: return None
        best = None; brg_t = math.atan2(tx - b["x"], tz - b["z"])
        if rmax is None: rmax = TCOVER_R_M   # v59z121: scaled by the mod's weapon lethality at start (bf42brain LETHAL)
        for sp_ in ((True, False) if (self.ctx.__dict__.get("splash") is not None and self.ctx.splash.spacing(i, COVER_SPACING_M) > COVER_SPACING_M) else (True,)):   # s8t327 review: in a splash zone the wide spacing first, then shared cover (USER 2026-11-12 cover rule)
            for R in [3.0 * n_ for n_ in range(1, int(rmax / 3.0) + 1)]:
                for k in range(12):
                    a_ = math.radians(30.0 * k); x, z = b["x"] + math.sin(a_) * R, b["z"] + math.cos(a_) * R
                    if self.ctx.crowded(i, x, z, COVER_SPACING_M, splash=sp_): continue
                    if terrain_lip(self.ctx, x, z, tx, tz, TCOVER_EYE_M, ty_eye) is None: continue
                    toward = math.cos(a_ - brg_t)          # +1 = straight at the threat
                    sc = R * (1.0 + 0.5 * max(0.0, toward))
                    if best is None or sc < best[0]: best = (sc, (x, z))
                if best: break
            if best: break
        return best[1] if best else None
    def push_or_cover(self, i, b, pl, now):
        """v53x (USER 2026-11-01: weigh the risk and the strategic situation - go straight for the flag when it must be taken asap, else for cover):
        urgency = the objective CP is not ours and within PUSH_M, or ours and enemies are on it; almost there (PUSH_NEAR_M) also counts.
        risk = known enemies within 60 m of the bot + 2 if health < 50 % + 1 if hit in the last 2 s. push if urgent and risk <= PUSH_RISK
        (near: risk <= PUSH_RISK + 1); else terrain cover within TCOVER_R_M (heightmap) toward which it moves and crouches; none -> the game-ray
        cover search (old path); nothing at all -> zig-zag toward the objective (open_move). omode push / cover / None; counted."""
        oi = self.obj_info(i) if getattr(self, "obj_info", None) else None
        risk = oi.get("risk", 0) if oi else 0
        if pl.get("danger", "").startswith("hit"): risk += 1
        hu_ = _td496.haste(self.ctx, (getattr(self.ctx, "haste_team", None) or {}).get(i)) if oi and not oi["ours"] else 0.0   # s8t496 HASTE (rule 2 at brainlib/ticketdrive.py)
        urgent = bool(oi and ((not oi["ours"] and oi["dist"] <= PUSH_M * (1.0 + 1.5 * hu_)) or (oi["ours"] and oi["enemies_on"] > 0)))
        near = bool(oi and oi["dist"] <= PUSH_NEAR_M)
        mob_ = self.mob(i, b, pl, now) if not self.slow_fire(i) else 0.0   # review: bolt-action rifles / snipers keep the cover rules
        cap_ = PUSH_RISK + (1 if hu_ >= 0.5 else 0) + (MOB_PUSH_ADD if mob_ >= MOB_MIN else 0)   # s8t359: base-game style fight takes more risk (rule at WPOSTURE_ON)
        if (urgent and risk <= cap_) or (near and risk <= cap_ + 1):
            pl["omode"] = "push"; pl.pop("cg", None); self.ctx.inc("open_push")
            if hu_ > 0.2: self.ctx.inc("tdrive_push")
            if (urgent and risk > PUSH_RISK) or (near and not urgent and risk > PUSH_RISK + 1): self.ctx.inc("open_push_mob")
            if self.ctx.rn("open_push") <= 60: self.ctx.log(f"OPENDEC bot{i} PUSH to {oi['cp']} {oi['dist']:.0f} m (ours {oi['ours']}, enemies on it {oi['enemies_on']}, risk {risk}, mobility {mob_:.2f})")
            return
        if oi is not None and mob_ >= MOB_MIN and risk <= cap_ - 1:   # s8t359: no urgent objective - press on in the open instead of the cover searches (review: risk needs obj_info)
            pl["omode"] = "push"; pl.pop("cg", None); self.ctx.inc("open_press")
            if self.ctx.rn("open_press") <= 40: self.ctx.log(f"OPENDEC bot{i} PRESS (mobility {mob_:.2f}, risk {risk}, objective {oi['cp'] if oi else '-'} {oi['dist'] if oi else 0:.0f} m)")
            return
        t = b.get("t"); cg = self.terrain_cover(i, b, t[0], t[2], t[1] + 0.6) if t else None   # threat eye = position point + EYE 0.6 (core)
        if cg is not None:
            pl["omode"] = "cover"; pl["cg"] = cg; pl["cgt"] = now; self.ctx.inc("open_tcover")
            if self.ctx.rn("open_tcover") <= 60: self.ctx.log(f"OPENDEC bot{i} COVER terrain spot {math.hypot(cg[0] - b['x'], cg[1] - b['z']):.0f} m (risk {risk}, objective {oi['cp'] if oi else '-'} {oi['dist'] if oi else 0:.0f} m)")
            return
        wf_ = getattr(self, "wood_fn", None)   # s8t335 (fightwood, rule at bf42brain._fight_wood): no terrain cover -> a wood within reach
        if wf_ is not None and t is not None and FAR_INPLACE_M is not None and math.hypot(t[0] - b["x"], t[2] - b["z"]) <= FAR_INPLACE_M \
                and now - self.__dict__.get("cfail", {}).get(i, -1e9) > WOOD_AFTER_FAIL_S:
            wf_ = None; self.ctx.inc("open_wood_wait")   # s8t335 review: the ray cover search first (rule at WOOD_AFTER_FAIL_S)
        if wf_ is not None and t is not None:
            try: wg_ = wf_(i, b, t, now)
            except Exception as e_:
                wg_ = None; self.ctx.inc("open_wood_exc")
                if self.ctx.rn("open_wood_exc") <= 3: self.ctx.log(f"OPENDEC wood exception {e_!r}")
            if wg_ is not None:
                pl["omode"] = "cover"; pl["cg"] = (wg_[0], wg_[1]); pl["cgt"] = now; pl["cwood"] = True; self.ctx.inc("open_wood" if wg_[2] > 0.5 else "open_wood_stay")
                if wg_[2] > 0.5 and self.ctx.rn("open_wood_log") < 40:
                    self.ctx.inc("open_wood_log"); self.ctx.log(f"OPENDEC bot{i} WOOD at ({wg_[0]:.0f},{wg_[1]:.0f}) {wg_[2]:.0f} m away, target {math.hypot(t[0] - b['x'], t[2] - b['z']):.0f} m (risk {risk})")
                return
        pl["omode"] = None; self.ctx.inc("open_nocover")
    def open_move(self, i, b, pl, now):
        """v53w (USER 2026-11-01: soldiers caught in the open between the two lines should move while fighting - strafing toward cover / their
        waypoint - to be harder to hit, and fire faster to suppress): zig-zag legs of OPEN_LEG_M toward the bot's objective (obj_xz callback,
        the CP its last OBJ plan walked to), alternating +-OPEN_ZIG_DEG off the straight line, while the DLL keeps aiming / firing ('mv' does not
        turn the body). No objective known -> sidestep across the line to the threat (old strafe legs). Spacing kept (ctx.crowded)."""
        g0 = self.obj_xz(i) if getattr(self, "obj_xz", None) else None
        cg = pl.get("cg")   # v53x: a terrain-cover spot chosen by push_or_cover - go straight there (short), then crouch and fight from it
        if cg is not None and pl.get("omode") == "cover":
            if math.hypot(cg[0] - b["x"], cg[1] - b["z"]) < 1.0:
                if pl.get("pose") != "crouch": self.ctx.set_pose(i, "crouch"); pl["pose"] = "crouch"; self.ctx.inc("open_cover_reached")
                pl["omove"] = now; return
            pl["sg"] = cg; pl["sw_t"] = now + OPEN_LEG_S; pl["omove"] = now; self.ctx.inc("open_move_cover")
            self.ctx.send(f"mv {i} {cg[0]:.2f} {cg[1]:.2f} 1 {CTL_MS}")
            if getattr(self, "mover", None): self.mover._wake(i, b)
            return
        sg = pl.get("sg")
        if now < pl.get("opause", 0): pl["omove"] = now; return   # v53y: bolt-action pause - still, so the shot is accurate (slow_fire rule)
        if sg is None or math.hypot(sg[0] - b["x"], sg[1] - b["z"]) < STRAFE_REACHED_M or now >= pl.get("sw_t", 0):
            if sg is not None and self.still_fire(i, b) and not pl.get("paused_leg"):   # v59z68: every weapon that is poor on the move (data), not bolt-actions only
                pl["paused_leg"] = True; pl["opause"] = now + max(OPEN_PAUSE_S, self.steady_wait(i, b, pl) + OPEN_AIM_S); self.ctx.inc("open_pause"); pl["omove"] = now; return
            pl["paused_leg"] = False
            side = -pl.get("sd", random.choice((-1, 1)))
            if g0 is not None and math.hypot(g0[0] - b["x"], g0[1] - b["z"]) > OPEN_LEG_M:
                brg = math.atan2(g0[0] - b["x"], g0[1] - b["z"]) + side * math.radians(OPEN_ZIG_DEG)
                g = (b["x"] + math.sin(brg) * OPEN_LEG_M, b["z"] + math.cos(brg) * OPEN_LEG_M); self.ctx.inc("open_move_obj")
            else:
                tx, _, tz = b["t"]; dx, dz = tx - b["x"], tz - b["z"]; n = math.hypot(dx, dz) or 1.0
                g = (b["x"] + side * STRAFE_M * dz / n, b["z"] - side * STRAFE_M * dx / n); self.ctx.inc("open_move_side")
            if self.ctx.crowded(i, g[0], g[1]):   # v58r audit: the side flip did not change the leg -> recompute it with the other side
                self.ctx.inc("open_move_crowded"); side = -side
                if g0 is not None and math.hypot(g0[0] - b["x"], g0[1] - b["z"]) > OPEN_LEG_M:
                    brg = math.atan2(g0[0] - b["x"], g0[1] - b["z"]) + side * math.radians(OPEN_ZIG_DEG); g = (b["x"] + math.sin(brg) * OPEN_LEG_M, b["z"] + math.cos(brg) * OPEN_LEG_M)
                else:
                    tx, _, tz = b["t"]; dx, dz = tx - b["x"], tz - b["z"]; n = math.hypot(dx, dz) or 1.0
                    g = (b["x"] + side * STRAFE_M * dz / n, b["z"] - side * STRAFE_M * dx / n)
            pl["sd"] = side; pl["sg"] = g; pl["sw_t"] = now + OPEN_LEG_S
        pl["omove"] = now
        self.ctx.send(f"mv {i} {pl['sg'][0]:.2f} {pl['sg'][1]:.2f} 1 {CTL_MS}")
        if getattr(self, "mover", None): self.mover._wake(i, b)
    def combat_move(self, i, b, pl, now, goal):
        """v32 (user 18:42: fire while moving into cover): walk to 'goal' with DLL 'mv' while the DLL aims at the live threat; fire is
        allowed (DLL gate) while the fire ray is clear. Returns False when it cannot be used (no visible threat / anti-armour hold)."""
        if not COMBAT_MOVE or not b.get("t") or self.at_hold(i, b) or not self.in_range(i, b): return False
        ctx = self.ctx; tx, ty, tz = b["t"]; err = wrap(bearing(b, tx, tz) - aim_hd(b))   # v40 gun yaw
        if now - pl.get("vt", 0) > VIS_EVERY_S:
            pl["vt"] = now; pl["vtb"] = b.get("tb"); ray = self.fire_ray(b, pl)
            if ray: self.visq[f"v{i}"] = (i, ray[0], ray[1])
        self.aim(i, b, pl, err, now)
        pl["pz"] = not pl.get("pz", False); held = self.weapons.held_fire(i)
        fire = 1 if (pl.get("vis") and (held or pl["pz"])) else 0
        if not held and not self.steady(i, b, pl, now, moving=True) and fire: fire = 0; ctx.inc("cmove_steady_hold")   # v59z141: no single shots on the walk unless the spread allows (weapons.steady_ok)
        c_ = self.weapons.close_in_m(i)
        if fire and held and c_ is not None and math.dist((b["x"], b["z"]), (tx, tz)) > c_:   # v58x: beyond the falloff start -> controlled bursts [D]
            w_ = self.weapons.stats(i)
            if w_ and w_.get("fire_dev") and w_.get("rpm") and w_.get("spread_deg") is not None:   # v59z68: the weapon's own spread model (burst_ok,
                if not self.burst_ok(i, b, pl, now): fire = 0; ctx.inc("cmove_burst_pause")       # incl. its movement spread) - any mod's weapons
            else:   # no spread data: the timed bursts (human SMG cadence, v59z67)
                ph_ = (now - pl.setdefault("burst0", now)) % (SMG_BURST_ON_S + SMG_BURST_OFF_S)
                if ph_ > SMG_BURST_ON_S: fire = 0; ctx.inc("cmove_burst_pause")
        pl["shot"] = bool(held and fire)   # v59z68: burst_ok's trigger state on this path too
        ctx.inc("cmove_ticks"); ctx.inc("cmove_fire", fire)
        ctx.send(f"mv {i} {goal[0]:.2f} {goal[1]:.2f} 1 {CTL_MS}"); ctx.send(f"ctl {i} 0 0 {CTL_MS} {fire} 0")
        if getattr(self, "mover", None): self.mover._wake(i, b)
        return True
    def _pitch(self, data):
        import struct
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": return
        pl = self.ctx.plan.get(int(p[1][1:]))
        if pl is not None: pl["pitch"] = struct.unpack("<f", bytes.fromhex(p[3])[:4])[0]; pl["pitch_t"] = __import__("time").time()
    @staticmethod
    def eye_h(pl):
        """v30b: eye height over the position point for the pose the bot holds (POSE_EYE; crouch/prone values UNVERIFIED design values;
        'pose check' logs show the position point itself does NOT move with the pose: y 39.42 stand and prone, run 14:31)."""
        return POSE_EYE.get(pl.get("pose") or "stand", POSE_EYE["stand"])
    def range_pose(self, i, b, pl, now):
        """v59z67 (USER 2026-11-11 'Lets do 1, 2 and 3' - 3 = human stance by weapon). FACT [V replay d8hmhsud5e, pose at the first shot of a burst with
        an enemy within 12 deg of the aim line]: StG44 prone 37 % at 30-60 m, 61 % at 60-120 m, 48 % beyond (n 16 / 26 / 72), sniper rifles prone
        43 % / 51 % at 60-120 m / beyond (n 16 / 148), bolt rifles 42 % at 60-120 m (n 14); they stand still to fire at 60 m+ (moving 0-11 %);
        SMGs stand (58-80 %; crouch 25-28 % at 60 m+). The bots never FIRE prone (COMBOS: prone is a cover pose only; game log pose_seen prone 4 %).
        Open fight (no cover / peek spot), long-range weapon (rifles, sniper rifles, assault rifles / LMGs - weapons.long_range, from the stats),
        target RANGE_POSE_M or farther, no immediate threat (then the bot moves, v53w), not pushing a flag: prone with probability
        RANGE_PRONE_P, decided once per fight; the terrain must not hide the target from a prone eye (heightmap), and a pose from which the
        target stays unseen RANGE_BLIND_S is given up (it stands again before LOST_S ends the fight) [D]. SMG crouching is not built (they close in, v36o)."""
        ctx = self.ctx; want = pl.get("rp"); tx, ty, tz = b["t"]; d = math.hypot(tx - b["x"], tz - b["z"])
        if COVER_POSE and pl.get("omode") == "cover" and pl.get("cg") is not None:   # s8t335 review (rule at COVER_POSE)
            if not pl.get("danger") and now - pl.get("odec_t", now) > COVER_RETRY_S:
                pl["omode"] = None; pl.pop("cg", None); pl.pop("cwood", None); ctx.inc("open_cover_calm_end")
            elif math.hypot(pl["cg"][0] - b["x"], pl["cg"][1] - b["z"]) < 1.0:
                if now - pl.get("rp_cs", 0.0) >= 1.0: pl["rp_cs"] = now; ctx.inc("rangepose_cover_spot")   # bot-seconds
                return
        # v59z119 HUMAN POSE BY WEAPON AND DISTANCE (USER 2026-11-16: learn from a Forgotten Hope replay how humans fire that mod's weapons - for
        # every map of the mod). FACT [V replay nnnzjz8myz (FHSW, 1211 rounds on foot, 558 bursts; pose = fire-origin height at the game's camera
        # heights), first shot of a burst, target = nearest enemy within 12 deg of the aim line, all firearms]: stand / crouch / prone
        # 67 / 22 / 9 % at 0-15 m (74 % moving), 29 / 58 / 11 % at 15-30 m (20 % moving), 18 / 70 / 10 % at 30-60 m (7 %), 9 / 67 / 23 % at
        # 60-120 m (4 %), 17 / 46 / 35 % beyond (11 %); bolt rifles crouch 69 % of all shots, the Garand 74 %. The v59z118 rule crouched only at
        # RANGE_POSE_M 60 m and beyond; 780 of 1026 aimed bot rounds in FH were fired standing. RULE [D]: where replays of the running mod exist
        # (weapons.human_pose: this weapon's band when it holds 15 bursts, else all the mod's firearms), the pose is DRAWN from the human shares
        # of the target's distance band and drawn again when the target leaves the band by RANGE_BAND_SLACK_M; no draw in a band the humans
        # fire mostly on the move (FH: inside 15 m - the bots keep their feet there); a prone draw nearer than RANGE_POSE_M counts as crouch;
        # every other condition stays (open fight only, no immediate threat, not pushing, terrain lip, blind -> stand). Without replay data:
        # the rules below.
        hp = None
        if self.weapons.stats(i) is not None and not self.weapons.anti_armour(i):
            try: hp = self.weapons.human_pose(self.weapons.template_of(i) or "", d)
            except Exception: hp = None
        bd = pl.get("rp_band")
        mob_ = self.mob(i, b, pl, now)   # s8t359: base-game style fight -> fewer crouch / prone draws (rule at WPOSTURE_ON)
        if hp is not None and (bd is None or d < bd[0] - RANGE_BAND_SLACK_M or d >= bd[1] + RANGE_BAND_SLACK_M):
            sh_ = hp[2] or (1, 0, 0)   # None = a band the humans fire on the move: stand
            if mob_ > 0.0 and (sh_[1] or sh_[2]):
                k_ = 1.0 - MOB_POSE_CUT * mob_; sh_ = (sh_[0], sh_[1] * k_, sh_[2] * k_); ctx.inc("rangepose_mob_damp")
            u = random.random() * sum(sh_); want = "stand" if u < sh_[0] else ("crouch" if u < sh_[0] + sh_[1] else "prone")
            rc_ = self.__dict__.setdefault("rp_mem", {}); m_ = rc_.get(i)
            if want == "prone" and hp[0] < RANGE_POSE_M: want = "crouch"; ctx.inc("rangepose_human_prone_near")   # prone to fire stays a pose of RANGE_POSE_M and beyond (v59z67) [D]
            if want == "prone" and (not PRONE_OK or (m_ is not None and now < m_)): want = "crouch" if sh_[1] else "stand"; ctx.inc("rangepose_repick_stand")
            if want == "prone": rc_[i] = now + RANGE_REPICK_S
            pl["rp"] = want; pl["rp_band"] = (hp[0], hp[1]); pl["rp_lip"] = None; ctx.inc("rangepose_human_" + want)
        if want is None:
            long_ = self.weapons.stats(i) is not None and self.weapons.long_range(i) and not self.weapons.anti_armour(i)   # v59z68: by the ttk model's preferred range (was 'no falloff field' - FH has one on every weapon)
            want = "prone" if (long_ and PRONE_OK and random.random() < RANGE_PRONE_P * (1.0 - MOB_POSE_CUT * mob_)) else "stand"   # s8t359: x (1 - cut x mobility)
            if want == "stand" and self.weapons.stats(i) is not None and not self.weapons.anti_armour(i):   # v59z118 (rule and facts at weapons.steadier_pose)
                from .weapons import steadier_pose
                if steadier_pose(self.weapons.stats(i)) == "crouch": want = "crouch"; ctx.inc("rangepose_pick_crouch")
            rc_ = self.__dict__.setdefault("rp_mem", {}); m_ = rc_.get(i)   # a prone pick that went blind, or whose fight ended within RANGE_REPICK_S (target
            if want == "prone" and m_ is not None and now < m_: want = "stand"; ctx.inc("rangepose_repick_stand")   # lost: LOST_S 1.5 s) -> stand in the next fights
            if want == "prone": rc_[i] = now + RANGE_REPICK_S
            pl["rp"] = want
            if long_: ctx.inc("rangepose_pick_" + want)
        # s8t332: a prone target at range -> a long-range weapon fires crouched (devMod) [D]. Review s8t332: after both draws and on this tick's want only (pl['rp']
        # unchanged), so the bot stands again when the target gets up / a standing target is taken, with no stand / crouch flicker on band re-draws; long-range
        # weapons only (SMGs / pistols close in, as the docstring says)
        if TGTPOSE_ON and want == "stand" and d >= RANGE_POSE_M and self.tgt_pose(b) == 2 and self.weapons.stats(i) is not None and self.weapons.long_range(i) \
                and not self.weapons.anti_armour(i):
            if mob_ >= MOB_MIN:   # s8t359: base-game style fight - keeps its feet (rule at WPOSTURE_ON)
                if now - pl.get("rp_ptm", 0.0) >= 1.0: pl["rp_ptm"] = now; ctx.inc("rangepose_prone_target_mob")
            else: want = "crouch"; ctx.inc("rangepose_prone_target")
        # s8t333 STEADY POSE AT RANGE (USER FH Foy 03:06: 'bots in Forgotten Hope are not very accurate'). FACTS [V log bf42brain_20261203_030619_foy_s8t333]:
        # DEVSTAT M1Garand stand 1.11 deg mean (n 92) vs crouch 0.27 (n 112); ROUND lines at 100-200 m: aim error median 0.03 deg but 2 of 117 rounds
        # inside the body box (median miss 0.62 m sideways) - the spread, not the aim; rangepose_human_stand 323 of 1062 draws (the human share holds
        # running shots) and rangepose_no_blind 334 (a prone pose that went blind -> stand). NOW [D]: (1) a 'stand' at RANGE_POSE_M+ becomes 'crouch' for a
        # weapon whose own data make standing fire clearly worse (weapons.steadier_pose: FH 76 of 137 weapons, base game none); (2) a PRONE pose that
        # goes blind drops to crouch once (rp_noprone) before the stand rule. Switch 'lrpose' (0 = as before)
        if LR_POSE and want == "stand" and d >= RANGE_POSE_M and self.weapons.stats(i) is not None and not self.weapons.anti_armour(i):
            from .weapons import steadier_pose as _sp3
            if _sp3(self.weapons.stats(i)) == "crouch": want = "crouch"; ctx.inc("rangepose_steady_crouch")
        if LR_POSE and want == "prone" and pl.get("rp_noprone"): want = "crouch"
        cur = pl.get("pose") or "stand"
        if want == "stand" and (cur == "stand" or pl.get("rp_t") is None): return   # v59z119: a pose this rule set is taken back when a new band draws 'stand'
        # v59z119b DROP AND SHOOT UNDER FIRE (USER 2026-11-16: 'Prone is allowed when underfire. Basically, prone due to incoming fire should only
        # be used when the bot is attempting to take cover behind an object or terrain, or when the bot is quickly doing it to get a more accurate
        # shot and near immediate shot on it's opponent. The reason prone is largely discouraged in the base game, is because weapons deal less
        # damage and are less accurate, thus players generally can move to cover in a safer manner as they can take multiple hits'). RULE: under
        # immediate threat the drawn crouch / prone is taken when (1) no cover is in reach and the bot is not pushing a flag (omode None - cover
        # still comes first: omode 'cover' / a found cover spot keep their own poses, and prone when hit again AT the spot stays, bf42brain
        # v59z94), (2) the weapon's own data make standing fire clearly worse (weapons.steadier_pose - FH 76 of 137 weapons, base game 0 of
        # 22: there the bots keep moving, as the user says), (3) the target is in sight and (4) the model kills it within QUICK_KILL_S from
        # that pose at this range (weapons.ttk: damage, falloff, spread). While it holds the bot does not zig-zag (strafe -> open_move) [D].
        quick = False; qwhy = "danger"
        if pl.get("danger") and want != "stand":
            if pl.get("omode") in ("push", "cover"): qwhy = "danger_" + pl["omode"]          # the flag / a cover spot in reach come first
            elif now - pl.get("seen", now) > RANGE_BLIND_S: qwhy = "danger_unseen"
            elif not pl.get("rp_bad"):
                from .weapons import steadier_pose, ttk as _ttk
                w_ = self.weapons.stats(i)
                try:
                    if not w_ or steadier_pose(w_) != "crouch": qwhy = "danger_steady"       # standing fire is not clearly worse with this weapon: keep moving
                    elif _ttk(max(1.0, d), w_, {"crouch": 1, "prone": 2}[want]) > QUICK_KILL_S: qwhy = "danger_slowkill"
                    else: quick = True
                except Exception: quick = False
                if quick: pl["rp_q"] = now
        ok = (d >= RANGE_POSE_M or pl.get("rp_band") is not None) and (not pl.get("danger") or quick) and pl.get("omode") not in ("push", "cover") and not pl.get("rp_bad") and ctx.rl_until.get(i, 0) <= now
        if quick and ok and now - pl.get("rp_qt", 0.0) >= 1.0: pl["rp_qt"] = now; ctx.inc("rangepose_quick_" + want)   # bot-seconds
        if not ok and want != "stand" and now - pl.get("rp_nt", 0.0) >= 1.0:   # v59z119: why a drawn crouch / prone is not taken (once a second per bot)
            pl["rp_nt"] = now; ctx.inc("rangepose_no_" + (qwhy if pl.get("danger") else "push" if pl.get("omode") in ("push", "cover") else "blind" if pl.get("rp_bad") else "reload" if ctx.rl_until.get(i, 0) > now else "near"))
        if ok and want != "stand" and cur != want and pl.get("rp_lip") is None:
            from .core import terrain_lip
            pl["rp_lip"] = terrain_lip(ctx, b["x"], b["z"], tx, tz, 1.0 + POSE_EYE[want], ty + 0.6) is not None
            if pl["rp_lip"]: pl["rp_bad"] = True; ctx.inc("rangepose_terrain"); ok = False
        if ok and cur == want and now - pl.get("rp_t", now) >= RANGE_SETTLE_S and now - pl.get("seen", now) > RANGE_BLIND_S:
            if LR_POSE and cur == "prone" and not pl.get("rp_noprone"):
                pl["rp_noprone"] = True; pl["rp_np_t"] = now; want = "crouch"; ctx.inc("rangepose_blind_prone")   # s8t333 (2): blind lying down -> try crouched first
            else:
                pl["rp_bad"] = True; ctx.inc("rangepose_blind"); ok = False   # nothing seen from down here (before LOST_S ends the fight)
                self.__dict__.setdefault("rp_mem", {})[i] = now + RANGE_COOL_S
        pose = want if ok else "stand"
        if pose == cur: return
        lpc = ctx.__dict__.get("pose_chg_t", {}).get(i)
        if lpc is not None and now - lpc < POSE_MIN_S: return
        ctx.set_pose(i, pose); pl["pose"] = pose; pl["rp_t"] = now; ctx.inc(f"rangepose_{pose}")
        if pose != "stand": ctx.posed.add(i)
        if ctx.stats.get("rangepose_log", 0) < 40:
            ctx.inc("rangepose_log"); ctx.log(f"RANGEPOSE bot{i} {self.weapons.template_of(i)} target {d:.0f} m: {cur} -> {pose}" + ("" if ok else f" (danger '{pl.get('danger')}' / blind / reload / near)"))
    def tgt_pose(self, b):
        """s8t332: the fight target's pose 0 / 1 / 2 (stand / crouch / prone) from perc.poses (fresh within 1.5 s), None when unknown"""
        ps_ = getattr(getattr(self, "perc", None), "poses", None); tb = b.get("tb")
        p = ps_.pose.get(tb) if (ps_ is not None and tb is not None and not isinstance(tb, tuple)) else None
        return p[0] if p is not None and __import__("time").time() - p[1] <= 1.5 else None
    def tgt_hh(self, b):
        """s8t332: the target's half-height for the gate / hit model (weapons.POSE_HALF_H by its pose; HALF_H when unknown or switch tgtpose 0)"""
        from .weapons import HALF_H, POSE_HALF_H
        if not TGTPOSE_ON: return HALF_H
        return POSE_HALF_H.get(self.tgt_pose(b), HALF_H)
    def face_wait(self, i, b, pl, now):
        """s8t335 (fsearchaim; FACT [V r335 analysis A]: a bot in FSEARCH stood a median ~0.55 s sending 'ctl i 0 0' - no turn, no aim): while its
        fight-start search runs the bot turns its gun onto the target (aimt + look, fire 0, no step) -> True when sent"""
        if b.get("t") is None: return False
        tx, ty, tz = b["t"]; err = wrap(bearing(b, tx, tz) - aim_hd(b))
        ly, _a = self.aim(i, b, pl, err, now)
        self.ctx.send(f"ctl {i} 0 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS} 0 {ly:.3f}"); self.ctx.inc("fsearch_aim_ticks"); return True
    def _sus(self, i, b, pl, tk, now):
        """s8t449 VEGFIRE (rules at perception.VEGFIRE_ON): sets pl['sus'] = the believed spot of target tk (aimed and fired at this tick:
        b['t'] moved there, his live point kept in b['t_live'] for the line-of-fire ray) or clears it"""
        ts_ = b.pop("t_sus", None); b.pop("t_live", None)
        pc = getattr(self, "perc", None); vg = pc.__dict__.get("veg") if pc is not None else None
        if vg is None or tk is None or isinstance(tk, tuple) or b.get("t") is None: pl.pop("sus", None); return
        if pl.get("vis") and not ts_:   # a real sighting (line of fire clear, no foliage hides him): the belief = where he is now
            pl["bel"] = (b["t"][0], b["t"][1], b["t"][2], now, tk); pl.pop("sus", None); return
        if not pl.get("vray"): pl.pop("sus", None); return   # no ray yet, or a wall between
        from . import perception as _pm
        bl = pl.get("bel"); bl = bl if bl is not None and bl[4] == tk else None
        m = (pc.mem.get(pc._team(i)) or {}).get(tk)
        if m is not None and (bl is None or m[3] > bl[3]): bl = (m[0], m[1], m[2], m[3], tk)
        if bl is None or now - bl[3] > _pm.SUS_S or math.hypot(bl[0] - b["x"], bl[2] - b["z"]) > _pm.SUS_MAX_M:
            if pl.pop("sus", None) is not None: self.ctx.inc("f_sus_end_old")
            return
        from .core import CHEST
        try: h = vg.hidden(b["x"], b["y"] + self.eye_h(pl), b["z"], bl[0], bl[1] + CHEST, bl[2], _pm.VEG_BLOCK_M)
        except Exception: self.ctx.inc("f_sus_exc"); pl.pop("sus", None); return
        if h < _pm.VEG_BLOCK_M:   # the believed spot is open: he would be seen there
            if pl.pop("sus", None) is not None: self.ctx.inc("f_sus_end_open")
            return
        if pl.get("sus") is None:
            self.ctx.inc("f_sus_start"); self.ctx.inc("f_sus_log")
            if self.ctx.rn("f_sus_log") <= 40: self.ctx.log(f"bot{i} SUSPECT FIRE at {tk}: believed spot ({bl[0]:.0f},{bl[2]:.0f}) {now - bl[3]:.1f} s old, {math.hypot(bl[0] - b['x'], bl[2] - b['z']):.0f} m, foliage {h:.1f} m")
        pl["sus"] = bl[:3]; pl["sus_t"] = bl[3]; b["t_live"] = b["t"]; b["t"] = bl[:3]; self.ctx.inc("f_sus_ticks")
    def sus_keep(self, i, b, tk, now):
        """s8t449 VEGFIRE: the fight's target is no longer known (perception LIVE_S) but its believed spot still holds -> b['t'] there, True"""
        if not VEGFIRE_F: return False
        from . import perception as _pm
        pl = self.ctx.plan.get(i) or {}; s_ = pl.get("sus")
        if s_ is None or pl.get("state") != "FIGHT" or pl.get("tk") != tk or now - pl.get("sus_t", -1e9) > _pm.SUS_S: return False
        b["t"] = tuple(s_); b["tb"] = tk; b["t_sus"] = True; self.ctx.inc("tgt_keep_sus"); return True
    def fire_ray(self, b, pl):
        """v30b (user 14:35: bots shoot at targets behind walls): line of fire = this pose's eye -> target chest (where the gun aims),
        cast to 0.3 m short; a soldier body hit within the last 1.5 m counts as the target (see flush). Was standing eye -> target eye,
        stopped 1 m short: a crouched/prone shooter or a target behind a low wall 'saw' over it."""
        from .core import CHEST
        hs_ = self._heli_tb(b)   # s8t444 HELIINF: a helicopter pilot - the ray to his seat stops short of the hull (perception.HELI_RAY_SHORT_M)
        from .perception import HELI_RAY_SHORT_M, HELI_EYE_Y
        tx, ty, tz = b.get("t_live") or b["t"]; st = (b["x"], b["y"] + self.eye_h(pl), b["z"]); v = (tx - st[0], ty + (HELI_EYE_Y if hs_ else CHEST) - st[1], tz - st[2])
        d = math.sqrt(v[0]**2 + v[1]**2 + v[2]**2); cut_ = HELI_RAY_SHORT_M if hs_ else 0.3
        if d <= cut_ + 0.5: return None
        k = (d - cut_) / d; return st, (v[0]*k, v[1]*k, v[2]*k)
    def _heli_tb(self, b):
        """s8t444 HELIINF -> perception's (root, height, speed, name) when this bot's target is a low helicopter's pilot, else None"""
        tb_ = b.get("tb"); p_ = getattr(self, "perc", None)
        if tb_ is None or isinstance(tb_, tuple) or p_ is None or not hasattr(p_, "heli_pilot"): return None
        return p_.heli_pilot(tb_)
    def aim(self, i, b, pl, err, now=None):
        """v24: -> (lookY, aimed). Pitch target from the elevation to the target's chest; asks for body+0x2B0 every tick."""
        from .core import EYE, CHEST
        from .weapons import HALF_W, HALF_H
        tx, ty, tz = b["t"]; d = max(0.5, math.dist((b["x"], b["z"]), (tx, tz)))
        drop_ = self.weapons.drop_m(self.weapons.template_of(i), d)   # v59z130: the held weapon's projectile fall over d (data; bullets 0)
        if drop_ > 0.05: self.ctx.inc("aim_drop")
        elev = math.degrees(math.atan2((ty + CHEST + drop_) - (b["y"] + self.eye_h(pl)), d))   # v30b: pose eye (was standing eye for all poses)
        want = -PITCH_SIGN * elev / GUN_PITCH_K        # v28: body+0x2B0 target so the GUN points at the target
        inv = self.weapons.items.inv.get(i) if getattr(self.weapons, "items", None) else None
        if inv: self.ctx.send(f"peek a{i} {inv['body'] + 0x2B0:#x} 4")
        tbv = b.get("tb")
        if tbv == "H": self.ctx.inc("aim_human")
        tb1 = 20000 if tbv == "H" else (10001 + tbv[1]) if isinstance(tbv, tuple) else ((tbv + 1) if tbv is not None else 0)
        ng = getattr(self.perc, "ngun", None) if getattr(self, "perc", None) else None
        if ng and isinstance(tbv, int) and tbv in ng:   # v50d (DLL v100): native gunner in a stationary gun -> the DLL aims at the seat point
            so = ng[tbv].get("seat_off")
            if so and self.__dict__.setdefault("_gseat", {}).get(i) != so: self._gseat[i] = so; self.ctx.send(f"gunseat {i} {so[0]:.3f} {so[1]:.3f} {so[2]:.3f}")
            tb1 = 30001 + tbv; self.ctx.inc("aim_ngun")   # v36: 'H' = human (DLL v76 humanMat)   # v34/v35e: perception target (bot / bot j's native threat)
        elif isinstance(tbv, int) and self._heli_tb(b) is not None:   # s8t444 HELIINF: a helicopter pilot - the DLL seat point (his own matrix, HELI_PILOT_UP up)
            so = (0.0, HELI_PILOT_UP, 0.0)
            if self.__dict__.setdefault("_gseat", {}).get(i) != so: self._gseat[i] = so; self.ctx.send(f"gunseat {i} {so[0]:.3f} {so[1]:.3f} {so[2]:.3f}")
            tb1 = 30001 + tbv; self.ctx.inc("aim_heli_pilot")
        self.ctx.__dict__.setdefault("aim_eye", {})[i] = self.eye_h(pl)   # v40u: rounds.py compares the launch height with this LOS eye
        # v59z171 WILD SHOTS (USER 2026-11-22 'do wild Shots'). FACTS [V bf42brain.log 19:40]: RNDX (DLL launch frame) 257 brain rounds with the aim
        # window on: |round - target| median 0.08 deg, none > 5; all 18 with it OFF: median 23 deg, 10 > 20 deg; 18 of 20 ROUND lines > 5 deg came
        # within 2 s of a fight start (10 'FMOVE arrived' -> FIGHT). [V code]: the first fight tick sends aimt + ctl fire, then the main loop's
        # stale-follower stop ('wp i 0 0', bf42brain v49f, after the per-bot loop) cleared the DLL aim window (DLL v105e 'wp' handler) and the held
        # trigger passed the DLL gate ungated at the walking heading. RULE: a follower not refreshed in this loop is stopped HERE, before the aimt
        # (DLL v105f also keeps the aim on a stop). A follower started in this same loop (wp_on == now) stays: walking while aiming (v103zs).
        wo_ = self.ctx.__dict__.get("wp_on")
        if now is not None and wo_ and wo_.get(i) is not None and wo_[i] < now:
            wo_.pop(i, None); self.ctx.send(f"wp {i} 0 0"); self.ctx.inc("wp_stop_aim")
        hh_ = self.tgt_hh(b)   # s8t332: the target's half-height by its pose (HALF_H standing / unknown)
        if hh_ < HALF_H: self.ctx.inc(f"aim_tgtpose_{'prone' if hh_ < 0.5 else 'crouch'}")
        self.ctx.send(f"aimt {i} {self.eye_h(pl):.2f} {CHEST + drop_:.2f} {GUN_PITCH_K:.2f} {HALF_W:.3f} {hh_:.3f} {CTL_MS} {tb1}")   # v31b (DLL v69): live target + DLL fire gate; v59z130 aim point raised by the drop
        tol_y = max(AIM_MIN_DEG, math.degrees(math.atan2(HALF_W, d))); tol_p = max(AIM_MIN_DEG, math.degrees(math.atan2(hh_, d)))
        pitch = pl.get("pitch")
        if pitch is None: return 0.0, abs(err) < tol_y          # pitch unknown yet: yaw only
        perr = pitch - want; ly = max(-1.0, min(1.0, perr * PITCH_GAIN))   # measured: lookY +1 lowers body+0x2B0
        perr *= GUN_PITCH_K                            # v28: gate on the gun's pitch error
        if self.ctx.stats.get("aimlog", 0) < 60 and __import__("time").time() - pl.get("alog", 0) > 2.0:   # v26 aim diagnostics
            pl["alog"] = __import__("time").time(); self.ctx.inc("aimlog")
            self.ctx.log(f"AIM bot{i} d={d:.1f} dy={ty - b['y']:+.2f} yawErr={err:+.2f} (tol {tol_y:.2f}) pitch={pitch:+.2f} want={want:+.2f} (tol {tol_p:.2f}) ly={ly:+.2f} vis={pl.get('vis')}")
        return ly, abs(err) < tol_y and abs(perr) < tol_p
    def steady(self, i, b, pl, now, moving=None):
        """v59z141: updates the bot's speed / turn / fire spread terms (weapons.steady_terms) -> True when its single-shot weapon's shot is worth
        taking now (weapons.steady_ok); moving None = the measured speed"""
        from .weapons import steady_terms, steady_ok
        w = self.weapons.stats(i); t = b.get("t")
        if not w or not t: return True
        dt = max(0.0, min(2.0, now - pl.get("st_t", now))); pl["st_t"] = now
        if moving is None: moving = getattr(self, "perc", None) is not None and self.perc.speed.get(i, 0.0) > STILL_MPS
        ph_ = pl.get("st_hd"); hd_ = b.get("hd"); pl["st_hd"] = hd_
        yr_ = (abs(wrap(hd_ - ph_)) / dt) if (ph_ is not None and hd_ is not None and dt > 0.0) else 0.0
        if self.weapons.held_fire(i): shot_ = (w["rpm"] / 60.0) * dt if (pl.get("shot") and w.get("rpm")) else 0.0   # v59z142: rounds while held
        else:
            ft_ = pl.get("fire_t"); gap_ = 60.0 / w["rpm"] if w.get("rpm") else 0.0
            shot_ = 1.0 if (ft_ is not None and ft_ > pl.get("st_ft", -1e9) and ft_ - pl.get("st_ft", -1e9) >= gap_) else 0.0
            if shot_: pl["st_ft"] = ft_
        ms, ts, fs = steady_terms(w, pl, moving, yr_, dt, {"crouch": 1, "prone": 2}.get(pl.get("pose"), 0), shot_)
        pl["spread_now"] = (w.get("spread_deg") or 0.0) + ms + ts + fs   # v59z142: the model's spread now (rounds.py DEVSTAT 'model')
        r = math.dist((b["x"], b["y"], b["z"]), t)
        return r <= SPRAY_M or steady_ok(w, r, ms + ts + fs, self.tgt_hh(b))   # s8t332: + the target's half-height by pose
    def steady_wait(self, i, b, pl):
        """v59z141: seconds to shed the walking spread at the target's range (weapons.steady_wait_s), the old settle_s when no target"""
        from .weapons import steady_wait_s
        t = b.get("t")
        if not t: return self.weapons.settle_s(i)
        return steady_wait_s(self.weapons.stats(i), math.dist((b["x"], b["y"], b["z"]), t), {"crouch": 1, "prone": 2}.get(pl.get("pose"), 0), self.tgt_hh(b))
    def burst_ok(self, i, b, pl, now):
        """v24 bursts (user 2026-10-26: automatic weapons fire bursts, not the whole magazine). Data-driven from the weapon's own spread
        model (weapons.py, VERIFIED growth/recovery): track the fire-spread term while the trigger is held (+fireDev[1] per shot at
        roundOfFire, capped at fireDev[0]; -fireDev[2]/devMod per tick); stop the burst when the per-shot hit chance at the target's
        range drops below BURST_STOP of the first-shot chance, resume when it is back above BURST_RESUME. Close targets -> long bursts,
        far targets -> short ones. Pose for devMod = stand (UNVERIFIED for crouch/prone fire)."""
        from .weapons import p_hit, TICK_S
        w = self.weapons.stats(i)
        if not w or not w.get("fire_dev") or not w.get("rpm") or w.get("spread_deg") is None: return True
        # v59z68 (USER: modular - mods): the recovery divisor devMod of the pose held (stand / crouch / prone [V weapons.py: mode = pose]) and, while
        # the bot moves, the weapon's movement spread (weapons.move_spread [U formula]) - all from the weapon's own data
        # v59z142: the spread terms come from steady() (weapons.steady_terms - one model for every weapon type): fire term per round fired while
        # the trigger is held, the turn term, and the speed term that decays after a stop (was: the instant speed); the speed term stays in the
        # reference (p0) as before - moving bursts are judged against the moving spread, the moving hold (still_fire) decides moving fire
        self.steady(i, b, pl, now)
        fs, ts = pl.get("sfs", 0.0), pl.get("sts", 0.0); base_ = w["spread_deg"] + pl.get("sms", 0.0)
        if ts > 0.5 and not pl.get("ts_c"): pl["ts_c"] = True; self.ctx.inc("turn_spread_fights")
        hh_ = self.tgt_hh(b)   # s8t332: a prone / crouched target is lower - bursts end sooner at mid range
        r = math.dist((b["x"], b["y"], b["z"]), b["t"]); p0 = p_hit(r, base_, hh_); p = p_hit(r, base_ + fs + ts, hh_)
        if ts > 0.0 and not pl.get("bfire", False) and p < res_chk(pl, now) * p0 and p_hit(r, base_ + fs, hh_) >= res_chk(pl, now) * p0: self.ctx.inc("turn_spread_hold")
        if r <= SPRAY_M: pl["bfire"] = True; return True     # v25b (user): at point-blank range just spray
        supp = pl.get("omove") is not None and now - pl["omove"] < 0.5   # v53x (USER): suppressing in the open = more, longer bursts, shorter pauses
        stop_, res_ = (BURST_STOP_SUPP, BURST_RESUME_SUPP) if supp else (BURST_STOP, BURST_RESUME)
        if pl.get("bfire") and p < stop_ * p0: pl["bfire"] = False; self.ctx.inc("bursts")
        elif not pl.get("bfire", False) and p >= res_ * p0: pl["bfire"] = True; (self.ctx.inc("supp_bursts") if supp else None)
        return pl.get("bfire", False)   # v59z143: a first call with spread left (turn / fire term from steady) set neither branch -> KeyError (sim FH, 2x)
    def flush(self):
        """Cast all queued visibility rays in one batch (v12: per-bot casts made the loop take 435-540 ms)."""
        from .core import BODY_VT
        if RAYBATCH:   # v48r: apply last tick's replies (when all in, cap 0.3 s), submit this tick's rays - never block
            pv = getattr(self, "vis_pend", None); now = __import__("time").time()
            if pv is not None and (self.ctx.ray_ready(pv[0]) or now - pv[2] > 0.3):
                self.vis_pend = None; self._flush_apply(self.ctx.ray_take(pv[0]), pv[1], BODY_VT)
            if self.visq and getattr(self, "vis_pend", None) is None:
                self.vis_pend = (self.ctx.ray_submit(self.visq, prio=0), dict(self.visq), now)   # s8t334: prio 0 = the normal queue (core.RAY_PRIO)
            self.visq.clear(); return
        if not self.visq: return
        self._flush_apply(self.ctx.cast_batch(self.visq), self.visq, BODY_VT); self.visq.clear()
    def _flush_apply(self, res, visq, BODY_VT):
        for key, (bi, org_, vec) in visq.items():
            r = res.get(key); p = self.ctx.plan.get(bi); L = math.sqrt(sum(c * c for c in vec))
            if p is not None:
                body_end = r is not None and r[0] != 0 and len(r) > 2 and r[2] == BODY_VT and r[1] >= L - 1.5   # v30b: hit the target soldier itself
                p["vis"] = r is not None and (r[0] == 0 or body_end); self.ctx.inc("visok" if p["vis"] else "visno")
                if VEGFIRE_F:   # s8t449 VEGFIRE (rules at perception.VEGFIRE_ON): the line of fire is clear of walls (vray) - foliage may still hide him
                    p["vray"] = p["vis"]; tv_ = p.get("vtb"); pc_ = getattr(self, "perc", None)
                    if p["vis"] and tv_ is not None and not isinstance(tv_, tuple) and pc_ is not None:
                        try: hv_ = pc_._veg_hid(bi, tv_, org_, vec, L)
                        except Exception: hv_ = False; self.ctx.inc("f_veg_exc")
                        if hv_: p["vis"] = False; self.ctx.inc("f_veg_hid")
                if p["vis"]: p["ever_vis"] = True   # v48u: only a real visibility-ray hit counts (begin() presets vis=True, so the old update() check
                                                    # marked every fight 'seen' on its first tick -> perc_cool set 88 times for 811 lost fights in t96g)
                tb0 = p.get("vtb"); self.ctx.inc(f"vis{'ok' if p['vis'] else 'no'}_{'nat' if tb0 is None else 'perc'}")   # v36h
                if not p["vis"] and self.ctx.stats.get("blockdbg", 0) < 150:   # v36f diagnostics: what blocks the fire visibility ray (61% blocked, run 21:53)
                    b = self.ctx.bots.get(bi); self.ctx.inc("blockdbg")
                    self.ctx.log(f"BLOCKDBG bot{bi} tb={p.get('vtb')} pose={p.get('pose')} side={bool(p.get('side'))} L={L:.1f} "
                                 f"hit={'noreply' if r is None else '%s d=%.1f vt=%s' % (r[0], r[1], r[2] if len(r) > 2 else '?')} "
                                 f"vec=({vec[0]:.1f},{vec[1]:.1f},{vec[2]:.1f}) eye={org_[1]:.2f} bodyY={b['y'] if b else 0:.2f}")
                if body_end: self.ctx.inc("vis_body_end")
