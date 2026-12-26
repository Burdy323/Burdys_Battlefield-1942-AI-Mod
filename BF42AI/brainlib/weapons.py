"""Data-driven weapon profiles: engagement ranges come from each weapon's own stats, never from a class label,
so the same code works for the base game and for mods (whatever values the running game has loaded).

Raw stats per weapon template are cached in weapons_<mod>.json (keys = game property names, read live with
'bf42tool tplprops <template>' / 'matdump', session 2026-10-26, Berlin, base game):
  magSize, numOfMag, reloadTime, roundOfFire, velocity, zoomFov, fireDev [3 args in con order], minDev,
  speedDev [4], miscDev [3], turnDev [4], projectileTemplate, and for the projectile: timeToLive (CRD value),
  gravityModifier, material, materialDamage, minDamage, distToStartLoseDamage, distToMinDamage.
Damage (VERIFIED by disassembly of hit handler 0x4AEB60 + v57 'dmgrep' of 79 soldier hits, 2026-10-26):
  per hit = materialDamage(projectile material) x falloff(distance) x cell[att(material)][def(hit material)]; soldier body hits
  only ever hit def materials 40/41/42 with angle factor 1.0 -> 'soldierCells' in the json. falloff: 1 up to distToStartLoseDamage,
  linear to minDamage at distToMinDamage, minDamage beyond (0x542E80).
  TARGET_HP = 30: soldier templates hitPoints = maxHitPoints = 30 (tplhp). UNVERIFIED that damage is subtracted from that field.
  HIT_FRAC: share of hits on 40/41/42 measured in that run (11/16/52 of 79) - bot aim, small sample; which body part each is: UNVERIFIED.
  roundOfFire = rounds per second: v53 firepulse emptied 24-25 rounds in a 3 s hold from 32-round SMGs (roundOfFire 9-10).
UNVERIFIED: spread_deg = minDev (unit assumed degrees).
Spread (VERIFIED by disassembly 2026-10-26; template offsets = setter base, cross-checked with the game's own export 0x53A110):
  current = minDev + fireTerm + speed/turn/misc terms (0x5523A1). Per shot fireTerm += fireDev[1] capped at fireDev[0] (0x53DDE0);
  per tick fireTerm -= fireDev[2] * (1/D), floor 0 (0x552378); D = template +0x58C/+0x590/+0x594 ('devMod' in the json), picked by mode
  0x4F6CA0 (owner flags bit 0x20 -> 1, 0x40 -> 2) (VERIFIED by disassembly, session 2 2026-10-26). MEASURED (firelog, 6 bots): drop per tick
  = fireDev[2]/D exactly (Mp40 0.05 = 0.06/1.2 and 0.0667 = 0.06/0.9, Sg44 0.05 = 0.03/0.6, DP 0.06 = 0.03/0.5, DP 0.0353 = 0.03/0.85).
  Mode = pose: forced stand -> 0, forced crouch -> 1, forced prone -> 2 (1 sample each; one forced crouch still read 0). Ticks ~29.8/s
  (TICK_S, sample spacing 33.6 ms); whether ticks follow the render frame rate is UNVERIFIED.
  Shot interval: rof 9 fires every 4 ticks (7.0-7.5 rounds/s measured on Mp40, Mp18, DP, Sg44 vs roundOfFire 9) -> modelled as
  ceil(1/(rof*TICK_S)) ticks (UNVERIFIED for other rates, e.g. Thompson 10 -> 3 ticks).
  Shot direction (0x53CF06): two uniform offsets in [-spread, +spread] x 0.01 x velocity on two perpendicular axes
  -> lateral miss at range r uniform in +-r*spread/100 per axis (spread unit = 0.01 rad). Movement/turn terms ignored (bots fire paused).
Model (design choices, tunable; target size UNVERIFIED):
  per shot p_hit(r, spread) = min(1, HALF_W/(r*spread/100)) * min(1, HALF_H/(r*spread/100))
  ttk(r) = time to deliver TARGET_HP expected damage with sustained fire (spread growth, recovery between shots, reloads)
  preferred = largest r with ttk <= max(PREF_TTK, PREF_REL x the weapon's best ttk); maximum = largest r with ttk <= MAX_TTK, capped by speed*ttl and view distance
High damage + accuracy with low rate of fire -> long ranges; low damage/accuracy with high rate of fire -> short (user rule 2026-10-26).
"""
import json, math, os, struct, time
from .core import HERE, person_row
from . import switches as _sw
# s8t333 (USER FH Foy 03:06: 'bots in Forgotten Hope are not very accurate, nor do they engage at longer distances ... Weapons in Forgotten Hope
# (especially rifles) are very accurate and deadly at range ... This applies for other mods too such as FHSW, BF1918'). FACTS [V log
# bf42brain_20261203_030619_foy_s8t333, ttk model on weapons_FH.json]: 'TGTRANGE bot5 target 52 at 349 m is beyond the reach of every weapon it
# carries (200 m)' - the FH M1Garand reached 200 m, the G43 180 m, the K98 305 m: ttk() fired every gun at its full rate of fire, so a semi-automatic
# rifle (rof 6-8) stacked fireDev 2.25 per round and rated itself worse than a bolt rifle; but a single-shot weapon only fires through the steady-aim
# gate (fight.steady / steady_ok: the hit chance at least STEADY_FRAC of a steady shot), i.e. the bots pace it. NOW [D]: ttk of a single-shot weapon
# (fire_mode 'single') waits after each round until the fire term has recovered to what the gate passes at that range (at least the rate-of-fire
# interval) - the model fires the way the bots do. Base game: K98 / No4 have no fireDev, M1Garand recovers between rounds anyway.
# switch 'pacedttk' (0 = every gun at its full rate, as before)
PACED_TTK = _sw.flag("pacedttk", True)
# s8t333 (same USER note: 'they did not seem to react to my threat nor fire back until they got way too close'). FACTS [V same log]: 'WEAPON K98:
# bots close in to 71 m (22 human kills on foot, median 39 m)' and 'bot26 ADVANCE advance: 106 m > 71 m (K98)' while the user hit bots at 102-191 m:
# the v59z109 rule (an attacker closes in to the distance of 75 % of the human kills with its weapon - from base-game BAR data, USER 'fight closer')
# sent K98 riflemen walking toward a rifleman who kills in one hit at 300 m. NOW [D]: in a lethal mod (Weapons.lethality, the cover factor: firearms
# kill in fewer hits than in the base game - FH 2.20, base game / XPack 1.0) a LONG-RANGE weapon (long_range: preferred ttk range >= LONG_PREF_M) has
# no human-distance close-in - it fights from its own range; SMGs keep their falloff close-in (close_in_m) and the base game keeps v59z109.
# switch 'lethaladv' (0 = the human kill distance for every weapon, as before)
LETHAL_ADV = _sw.flag("lethaladv", True)
LETHAL_LONG_MIN = 1.5   # [D] cover factor from which a mod counts as lethal (FH 2.20; base game, XPack1, XPack2 1.0)

HALF_W, HALF_H = 0.29, 0.95         # MEASURED (hitbox 2, raym mask 0x2, 0.05 m grid, 2 standing bots, session 2 2026-10-26): body -1.05..+0.85 m
                                    # rel. position point, front area 1.11 m2 -> equal-area box 0.58 x 1.9 m (side view 0.99 m2 -> HALF_W 0.26).
TARGET_HP = 30.0                    # soldier template hitPoints (tplhp 2026-10-26); application UNVERIFIED
HIT_FRAC = {"40": 11/79, "41": 16/79, "42": 52/79}   # measured v57 dmgrep (79 soldier hits)
PREF_TTK, PREF_REL, MAX_TTK, R_MIN, R_STEP, MAX_SHOTS = 2.0, 1.5, 6.0, 5.0, 5.0, 200
TICK_S = 0.0336    # MEASURED spread update period (firelog/firedt samples, session 2 2026-10-26)
POSES = ("stand", "crouch", "prone")   # devMod index = 0x4F6CA0 mode (see module doc)

# s8t332 (USER FH Iwo 21:21 'the Axis bots seemed to struggle to hit me whilst I was prone'). FACTS [V replay 20261202-212127, r332\prone_aim]: the
# bots aimed at the middle of the lying body (lateral 0.00-0.04 m, dy -0.60..-0.80 vs the body centre -0.75), 24 rounds -> 0 hits, 0.56 expected
# from the measured DEVSTAT spread (1.69 for the same rounds at a standing body) = chance; but HALF_H (standing) served every target pose, so the
# DLL fire gate (aimt half-height) let a Type99 burst go 0.65-0.75 m over the prone body and the burst / steady-shot rules rated a prone man as
# a standing one. NOW: half-height by the target's pose [D: crouched body -0.97..+0.25 m, prone ~0.5 m high - design, only standing measured];
# switch 'tgtpose' (0 = HALF_H for every pose, as before)
POSE_HALF_H = {0: HALF_H, 1: 0.61, 2: 0.25}

def p_hit(r, spread, hh=HALF_H):
    e = max(r, 0.1) * max(spread, 1e-4) / 100.0
    return min(1.0, HALF_W / e) * min(1.0, hh / e)

def _ov(o, e, h):
    lo, hi = max(o - e, -h), min(o + e, h); return max(0.0, hi - lo) / (2.0 * e)

def p_hit_off(r, spread, oy, op):
    """v59z130: p_hit for a pellet fired at rotation offset (oy yaw, op pitch) from the aim line, read in the same units as minDev [U - the
    offset unit is not disassembled]: the spread square shifted by r x offset / 100"""
    e = max(r, 0.1) * max(spread, 1e-4) / 100.0; k = max(r, 0.1) / 100.0
    return min(1.0, _ov(k * oy, e, HALF_W)) * min(1.0, _ov(k * op, e, HALF_H))

def shot_hits(r, spread, w):
    """expected soldier hits of one trigger pull: one projectile, or one per 'pellets' fire position (weapgen v59z130: XPack2 Shotgun 5)"""
    pp = w.get("pellets")
    if pp and len(pp) >= 2: return sum(p_hit_off(r, spread, q[0], q[1]) for q in pp)
    return p_hit(r, spread)

def one_shot_m(w):
    """v59z130: farthest range (R_STEP steps) where one trigger pull's expected damage kills (TARGET_HP) - None if it never does"""
    if not w or w.get("damage") is None or w.get("spread_deg") is None: return None
    best = None; r = R_MIN
    while r <= 300.0:
        if shot_hits(r, w["spread_deg"], w) * damage_at(w, r) >= TARGET_HP: best = r
        else: break
        r += R_STEP
    return best

def damage_at(w, r):
    """Expected damage per soldier hit at range r (falloff from 0x542E80 x expected cell over HIT_FRAC)."""
    d = w["damage"]
    s0, s1, mn = w.get("fall_start"), w.get("fall_min"), w.get("min_damage")
    if mn is not None and mn < 1.0 and s0 and s1 and r > s0:
        f = mn if r >= s1 else 1.0 - (1.0 - mn) * (r - s0) / (s1 - s0)
        d *= f
    return d

# v59z68 (USER 2026-11-11: 'for things such as fire bursts, weapon behaviors ... make sure it's modular so bots adapt to other weapons in mods (for
# example, forgotten hopes weapons have much more recoil and are far less accurate when the player is moving)'). FACTS [V weapons_bf1942.json vs
# weapons_FH.json]: fireDev (cap, per shot, recovery) vanilla Mp40 [2, 0.35, 0.06] / Sg44 [3.5, 0.25, 0.03], FH Mp40 [10, 1.5, 0.4] / Sg44 [10, 1.2, 0.3] /
# K98 [5, 2.25, 0.12]; speedDev vanilla Mp40 [0.8, 0.2, 0.2, 0.1] / K98 [1.5, 0.4, 0.4, 0.1], FH Mp40 [6, 0.5, 1, 0.3] / K98 [8, 0.5, 0.5, 0.5] /
# Bren [12, ...] / Mg42 [15, ...]; FH distToStartLoseDamage = 1 on 115 of 136 weapons (falloff from the muzzle to minDamage 0.1 at 125-500 m).
# The movement term was ignored ('bots fire paused'). MODEL [U - the speed term's formula is not disassembled]: speedDev read like fireDev =
# [cap, add (forward), add (strafe), recovery per tick]; a moving shooter's spread = minDev + cap, a stopped one sheds cap / recovery ticks.
# Check against the Tobruk replay [V]: with MOVE_FIRE_MIN 0.5 (fight.py) the vanilla SMG fires on the move up to ~48 m, the StG44 up to ~19 m;
# human SMG users fired moving 75 % / 59 % / 19 % at 0-30 / 30-60 / 60-120 m, StG44 users 66 % / 31 % / 11 %.
THROW_DROP_K = 0.25   # [D] v59z130 see Weapons.throw_m
G_WORLD = 14.2        # v59z130: measured world gravity [V game log, grenade.py: 25.0 m at 45 deg with 18.9 m/s]; vehicles.rocket_g is the live value
LONG_PREF_M = 72.0   # [D] a weapon whose preferred range (ttk model) reaches this is a long-range weapon: vanilla Mp40 / Thompson 60, Colt 25, Sg44 75, Bar 90,
                     # K98 135, sniper 300; FH Thompson 45, PPSh 40, Mp40 70, Sg44 85, Mg42 110, Garand 125, Bren 140, K98 200 [V _ranges(view 300)]
HUMAN_KILL_MIN_N, HUMAN_KILL_PCT, HUMAN_CLOSE_MIN_M = 8, 0.75, 20.0   # [D] v59z109
CLOSE_START_MIN_M, CLOSE_KEEP = 5.0, 0.75   # [D] a falloff that starts within 5 m (FH: 1 m) is read at the range that keeps 75 % of the damage
LETHAL_MAX = 2.5   # [D] v59z121: largest cover factor (weapons.lethality)
HUMAN_POSE_BANDS, HUMAN_POSE_MIN_N, HUMAN_MOVE_MAJ = (0.0, 15.0, 30.0, 60.0, 120.0), 15, 0.5   # [D] v59z119 target-distance bands (m) of the human first-shot poses; a band counts from 15 bursts; no pose from a band fired mostly on the move
# v59z118 TURN SPREAD AND FIRING POSE (USER 2026-11-16: 'Infantry seem worse in Forgotten Hope. I suspect it is due to the AI not understanding
# the recoil of the weapons and the hit zone'). FACTS: [V logs] hits per brain round FH 11 % / 5 % vs Market Garden 30 % / 25 %; 50 m+: FH 22-26
# soldier hits for 11825-15792 fire pulses, Market Garden 312-372 for 13528-15896; 780 of 1026 aimed FH rounds were fired standing.
# [V game files] K98 base game: turnDev [0,0,0,0], fireDev [0,0,0], devMod [1, 0.7, 0.5], velocity 1000, no gravity, no falloff; FH: turnDev
# [5, 0.4, 0.4, 0.4], fireDev [5, 2.25, 0.12], speedDev [8, ...], miscDev [18, 8, 0.35], devMod [1.5, 1, 0.9], velocity 745, gravityModifier 0.5,
# damage falling from 1 m to 10 % at 500 m. The brain used fireDev / speedDev / devMod / the body-part damage cells; turnDev and miscDev not.
# [V static BF1942.exe 0x551F50, the per-tick spread update; D = devMod of the pose (0x4F6CA0: stand / crouch / prone), eps 0.01]:
#   spread = minDev + fire + speed + turn + misc (0x5523A1), every term recovers rec / D per tick, floor 0, and is capped at D x cap;
#   turn  (tpl +0x560..56C): X = D x (|MouseLookY| x add1 + |MouseLookX| x add2); X > 0 and below the cap: + X x D per tick;
#   speed (tpl +0x570..57C): the same with 'Throttle input pressed' -> add1, 'strafe input pressed' -> add2 (input, not velocity);
#   misc  (tpl +0x580..588): + D x add on a flag passed by the caller [U which event sets it - DEVSTAT '+posechg' rounds will show].
# So a standing FH rifleman who has just swung his aim carries up to 1.5 x 5 = 7.5 deg of spread for ~1 s; crouched the growth needs a
# swing four times faster (D^3) and the cap is 5. [V DLL] MouseLookX 1 = 85 deg/s. [U] the con order -> memory order of the two 'add'
# values (equal in every FH weapon looked at). Base game: turnDev is zero on all its weapons -> nothing changes there.
LOOK_DPS = 85.0
POSE_GAIN_MIN = 1.0   # [D] crouch to fire when (devMod stand - devMod crouch) x (turn cap + fire add per shot) is at least this many minDev
def turn_term(w, ts, yaw_dps, dt, pose=0):
    """-> the turn-spread term (deg) after dt s at yaw rate yaw_dps, from ts"""
    td = (w or {}).get("turn_dev")
    try:
        if not td or len(td) < 4 or not float(td[0]): return 0.0
        cap, add, rec = float(td[0]), float(td[2]), float(td[3])
    except (TypeError, ValueError): return 0.0
    dm = w.get("dev_mod") or (1.0,); D = float((dm[pose] if pose < len(dm) else dm[0]) or 1.0)
    lx = abs(yaw_dps) / LOOK_DPS; n = max(0.0, dt) / TICK_S
    if lx > 0.01 and ts < D * cap: ts = min(D * cap, ts + (D * D * add * lx - rec / D) * n)
    else: ts -= rec / D * n
    return max(0.0, ts)
def steadier_pose(w):
    """-> 'crouch' when this weapon's own data make standing fire clearly worse than crouched fire, else None"""
    try:
        dm = (w or {}).get("dev_mod"); sp = w.get("spread_deg") if w else None
        if not dm or len(dm) < 2 or sp is None: return None
        td = w.get("turn_dev") or [0.0]; fd = w.get("fire_dev") or [0.0, 0.0]
        gain = (float(dm[0]) - float(dm[1])) * (float(td[0] or 0.0) + float(fd[1] or 0.0))
        return "crouch" if gain >= POSE_GAIN_MIN * max(float(sp), 0.05) else None
    except (TypeError, ValueError, IndexError): return None
def move_spread(w):
    sd = (w or {}).get("speed_dev")
    try: return float(sd[0]) if sd else 0.0
    except (TypeError, ValueError, IndexError): return 0.0
def move_pen(w, r):
    """first-shot hit chance of a MOVING shooter / a still one at range r (1.0 when unknown)"""
    if not w or w.get("spread_deg") is None: return 1.0
    p0 = p_hit(r, w["spread_deg"]); return 1.0 if p0 <= 0.0 else p_hit(r, w["spread_deg"] + move_spread(w)) / p0
# s8t359 WEAPON POSTURE (USER 2026-12-06 after an XPack1 Husky round: 'I notice the AI steady themselves more whilst aiming ... Make sure though, that
# when running weapons equivalent to the base game's weapons/Xpack1/Xpack2 ... the bots strafe a bit more and are a bit more aggressive. ... the
# Forgotten Hope bots ... more cautious/strafe less/crouch more ... because their weapons are both more accurate and more deadly. ... in the base game
# ... the weapons are not accurate nor are 1 shot kills. Make sure this bot behavior regarding what it is facing weapon wise and what it is handling
# weapon wise is applied to all BF42 mods'). FACTS [V bf42brain.log round end 20:12, XPack1_husky]: rangepose_human_crouch 104 / prone 100 / stand 380
# (the XPack1 replay data of s8t358), still_fire_data 1641, rangepose_prone_target 252, open_move_cover 1149 vs open_move_obj 259; a calm open fight
# never moved in any mod (fight.strafe). [V weapon files, model_inputs; scratch t359\wstats.py]: hits to kill a soldier - base game / XPack1 / XPack2
# guns 1.7-8.3 (no gun kills in one pull, XPack2 Shotgun within 25 m), FH 46 of 111 guns kill in one pull (K98 0.56, Sg44 1.18, Mp40 1.87), bf1918
# 52 of 81. The old FH switch was one value per MOD (Weapons.lethality, bf42brain LETHAL_*), the same for every weapon of the mod.
# MODEL [D]: lethality index of a weapon at range r = the base game's median hits to kill / this weapon's hits to kill per trigger pull at r, clamped
# 1 .. LETHAL_MAX (base-game guns 1.0-1.47, FH rifles / MGs 2.5); caution = (index - POSTURE_LO) / (POSTURE_HI - POSTURE_LO) clamped 0..1. A fight's
# MOBILITY m = 1 - max(caution of the held weapon, caution of the faced weapon): 1 = base-game style weapons on both sides (strafe, press), 0 = FH
# style (steady, cover; the old behaviour). The faced weapon: an enemy soldier's held item (template_of); a man in a vehicle or gun = caution 1; the
# local player (weapon not read) or an unknown weapon = the mod's cover factor (Weapons.lethality: FH 2.2, base game / XPacks 1.0) or the median index
# of the mod's firearms at r, the higher. The fight rules read m (fight.py WPOSTURE_ON);
# m 0 (switch off, held weapon unknown / anti-armour) gives the old behaviour everywhere. Switch 'wposture'.
# Review s8t359: the index also takes damage per second against the base game's strongest gun; neither side's caution is below the MOD's own
# (caution of the cover factor Weapons.lethality - FH / bf1918 -> 1: the old FH behaviour everywhere there; base game / XPacks -> 0, the weapons
# decide); a close-in weapon (shotgun, falloff SMG) inside its close-in range takes no caution of its own; the player on a map gun / in a vehicle is
# faced with caution 1 (fight.mob).
POSTURE_ON = _sw.flag("wposture", True)
POSTURE_LO, POSTURE_HI = 1.25, 2.0
_BASE_HTK = {}
def htk_median(db):
    """s8t359: median hits to kill a soldier (TARGET_HP / model damage) over a weapon file's entries with damage, spread and rate of fire (the set
    Weapons.lethality counts) - None under 5 entries"""
    import statistics
    v = []
    for raw in (db or {}).values():
        m = model_inputs(raw) if isinstance(raw, dict) else None
        if m and m.get("damage") and m.get("spread_deg") is not None and m.get("rpm"): v.append(TARGET_HP / m["damage"])
    return statistics.median(v) if len(v) >= 5 else None
def _base_db():
    if "db" not in _BASE_HTK:
        try: _BASE_HTK["db"] = json.load(open(os.path.join(HERE, "weapons_bf1942.json")))
        except (OSError, ValueError): _BASE_HTK["db"] = {}
    return _BASE_HTK["db"]
def base_htk():
    """s8t359: the base game's median hits to kill (weapons_bf1942.json, 2.51) - 2.5 when that file is missing; cached"""
    if "v" not in _BASE_HTK: _BASE_HTK["v"] = htk_median(_base_db())
    return _BASE_HTK["v"] or 2.5
def base_dps():
    """s8t359 review: the base game's STRONGEST damage per second (muzzle damage x rounds per second; Bar1918 / Type99 95.8) - 96.0 without the file"""
    if "dps" not in _BASE_HTK:
        v = []
        for raw in _base_db().values():
            m = model_inputs(raw) if isinstance(raw, dict) else None
            if m and m.get("damage") and m.get("spread_deg") is not None and m.get("rpm"): v.append(m["damage"] * m["rpm"] / 60.0)
        _BASE_HTK["dps"] = max(v) if len(v) >= 5 else None
    return _BASE_HTK["dps"] or 96.0
def lethal_index(w, r):
    """s8t359 (rule at POSTURE_ON): -> lethality index 1.0 .. LETHAL_MAX of model weapon w at r m, None without damage / spread data. The higher of
    base median hits to kill / own hits per pull, and (review) own damage per second at r / the base game's strongest (rate of fire counts: FH Thompson
    2.5; every base-game gun <= 1.0 on this term)"""
    if not w or not w.get("damage") or w.get("spread_deg") is None: return None
    pp = w.get("pellets"); dmg = damage_at(w, r) * (shot_hits(r, w["spread_deg"], w) if (pp and len(pp) >= 2) else 1.0)
    if dmg <= 0.0: return 1.0
    return max(1.0, min(LETHAL_MAX, max(base_htk() * dmg / TARGET_HP, dmg * (w.get("rpm") or 0.0) / 60.0 / base_dps())))
def caution(L):
    """s8t359: lethality index -> caution 0..1 (None stays None)"""
    return None if L is None else max(0.0, min(1.0, (L - POSTURE_LO) / (POSTURE_HI - POSTURE_LO)))
# v59z141 STEADY AIM (USER 2026-11-20 FH Fall Weiss: 'The AI Infantry in Forgotten Hope could use some refinements to their accuracy. Note how
# accurate I was with the K98 as I'd steady my aim and allow the reticle to shrink before firing'). FACTS [V bf42brain.log DEVSTAT = angle between
# the gun's forward and the round's velocity]: K98 rounds fired standing still mean 0.09 deg (n 4), on the move 4.91 / 4.99 deg (n 6 / 5, 100 %
# over 2 deg); Wz29 still 0.55-1.33, moving 4.85-4.98; WalterP38 moving 1.88-1.93; counters: cmove_fire 978 trigger presses while walking
# (fight.combat_move: no spread check at all for single-shot weapons) vs pulses 1502; the old hold (slow_fire_moving_hold) skipped any bot under
# threat and looked only at the current speed (the speed term needs ~1 s to decay after a stop). [V static 0x551F50, rule at turn_term]: every
# spread term recovers rec / D per tick and is capped at D x cap. Model [D]: per bot the speed term (input = moving: + D x D x add per tick, else
# - rec / D), the turn term (turn_term) and the fire term (+ D x add per round, - rec / D) on top of minDev; a single-shot weapon fires only
# when the hit chance at the target's range is at least STEADY_FRAC of a fully steady shot (point blank: always). Automatic weapons keep burst_ok.
STEADY_FRAC = 0.7
# v59z142 FIRE MODE FROM THE GAME'S DATA (USER 2026-11-20: 'Make sure this logic is applied to all weapons/weapon types so dispersion levels can be
# applied mod to mod'). FACTS [V objects.rfa]: 'ObjectTemplate.fireOnce 1' on single-shot weapons (bf1942 K98, Colt, Garand ...: 12 of 20), absent
# or 0 on automatic ones (bf1942 Mp40, Thompson, Bar1918, JohnsonLMG, Type99, DP, Mp18, Sg44; FH 45 incl. Mp40, Thompson, PPSh, Bren, Mg34 /
# Mg42); [V weapons_<mod>.json before]: 'heldFire' (held trigger measured to keep firing, firelog 2026-10-26) only on bf1942 Mp40 / Mp18 / DP /
# Sg44 and the XPack2 copies - every FH automatic weapon and the bf1942 Thompson / BAR / Johnson / Type99 were fired one press at a time
# (pulsing halved the rate, v18). Rule [D]: automatic = measured heldFire, or fireOnce 0 in the mod's files with damage cells (a gun);
# single = fireOnce 1; files without the key (old json) = single (the old behaviour). Automatic -> held trigger + bursts (fight.burst_ok),
# single -> the steady-aim gate (fight.steady); both read the same spread terms (steady_terms).
def fire_mode(raw):
    """-> ('auto' | 'single', 'measured' | 'data' | 'default') for a weapons_<mod>.json entry"""
    raw = raw if isinstance(raw, dict) else {}
    if raw.get("heldFire"): return "auto", "measured"
    fo = raw.get("fireOnce")
    if fo is None: return "single", "default"
    if not fo and (raw.get("soldierCells") or raw.get("cells")): return "auto", "data"
    return "single", "data"
def steady_terms(w, st, moving, yaw_dps, dt, pose=0, shot=0.0):
    """-> (speed, turn, fire) spread terms after dt s (st = the bot's dict, updated in place: 'sms', 'sts', 'sfs'); shot = rounds fired in dt.
    Fire term [V 0x53DDE0 / 0x552378, firelog]: + fireDev[1] per round capped at fireDev[0], - fireDev[2] / D per tick (cap also held to D x cap
    [U] for D < 1, rule at turn_term); speed term as turn_term with throttle input [V static, formula U]"""
    dm = (w or {}).get("dev_mod") or (1.0,)
    try: D = float((dm[pose] if pose < len(dm) else dm[0]) or 1.0)
    except (TypeError, ValueError): D = 1.0
    n = max(0.0, min(2.0, dt)) / TICK_S
    sd = (w or {}).get("speed_dev"); ms = st.get("sms", 0.0)
    try:
        if sd and len(sd) > 3 and float(sd[0]):
            cap, add, rec = float(sd[0]), float(sd[1]), float(sd[3])
            ms = min(D * cap, ms + D * D * add * n) if moving else max(0.0, ms - rec / D * n)
        else: ms = 0.0
    except (TypeError, ValueError): ms = 0.0
    ts = turn_term(w, st.get("sts", 0.0), yaw_dps, dt, pose)
    fd = (w or {}).get("fire_dev"); fs = st.get("sfs", 0.0)
    try:
        if fd and len(fd) > 2 and float(fd[0]):
            cap, add, rec = float(fd[0]), float(fd[1]), float(fd[2])
            fs = max(0.0, fs - rec / D * n)
            if shot: fs = min(min(cap, D * cap), fs + add * float(shot))
        else: fs = 0.0
    except (TypeError, ValueError): fs = 0.0
    st["sms"], st["sts"], st["sfs"] = ms, ts, fs
    return ms, ts, fs
def steady_ok(w, r, extra, hh=HALF_H):
    """a single-shot weapon's shot is worth taking at range r with this much extra spread (deg); hh = the target's half-height (s8t332)"""
    if not w or w.get("spread_deg") is None: return True
    b = float(w["spread_deg"]); p0 = p_hit(r, b, hh)
    return p0 <= 0.0 or p_hit(r, b + max(0.0, extra), hh) >= STEADY_FRAC * p0
def steady_x(r, b, hh=HALF_H, frac=None):
    """s8t333: the largest extra spread (deg) a shot at range r from a weapon of base spread b may carry and still pass steady_ok
    (s8t444: frac = another share of the steady hit chance, e.g. the burst stop / resume of fight.burst_ok)"""
    fr_ = STEADY_FRAC if frac is None else frac
    p0 = p_hit(r, b, hh)
    if p0 <= 0.0: return 0.0
    hi = max(1.0, 20.0 * b)
    if p_hit(r, b + hi, hh) >= fr_ * p0: return hi
    lo = 0.0
    for _ in range(18):
        mid = 0.5 * (lo + hi)
        if p_hit(r, b + mid, hh) >= fr_ * p0: lo = mid
        else: hi = mid
    return lo
def steady_wait_s(w, r, pose=0, hh=HALF_H):
    """seconds a shooter that stopped walking needs before steady_ok at range r (speed term from its cap); 0 when unknown"""
    sd = (w or {}).get("speed_dev"); dm = (w or {}).get("dev_mod") or (1.0,)
    try:
        if not sd or len(sd) < 4 or not float(sd[0]) or not float(sd[3]) or w.get("spread_deg") is None: return 0.0
        D = float((dm[pose] if pose < len(dm) else dm[0]) or 1.0); top = D * float(sd[0]); rec = float(sd[3]) / D
    except (TypeError, ValueError): return 0.0
    lo, hi = 0.0, top
    if steady_ok(w, r, top, hh): return 0.0
    for _ in range(24):   # largest speed term that still passes
        mid = 0.5 * (lo + hi)
        if steady_ok(w, r, mid, hh): lo = mid
        else: hi = mid
    return (top - lo) / rec * TICK_S
def settle_s(w):
    """seconds a shooter that stopped needs to shed the movement spread (cap / recovery per tick x TICK_S); 0 when unknown"""
    sd = (w or {}).get("speed_dev")
    try: return float(sd[0]) / float(sd[3]) * TICK_S if sd and len(sd) > 3 and sd[3] else 0.0
    except (TypeError, ValueError): return 0.0

# s8t444 BURSTTTK (USER 2026-12-14 Charlie Don't Surf: 'Bots don't seem to engage at far enough distances with these weapons in Eve of Destruction. For
# example, I didn't notice infantry firing at each other over the bridge despite me having longer range kills. Bots instead just ran at me whilst getting
# shot.'). FACTS [V weapons_EoD.json through ranges(w, 350) - session scratchpad eodrange.py]: (preferred, maximum) m standing / prone - M16 (100, 110) /
# (105, 115), XM177 the same, AK47 (105, 120) / (120, 130), M60 / RPD (75, 120) / (165, 210); ttk prone at 200 m M16 23.6 s, AK47 16.9 s, at 300 m M16
# inf - while M14_Singleshot / SKS / M1Garand (single shots, paced since s8t333) read (350, 350). ttk modelled an automatic weapon as one held trigger
# (the fire term grows to its cap and every later round flies wide) but the bots fire it in bursts (fight.burst_ok: a burst stops when the hit chance
# falls under BURST_STOP x the steady one and resumes at BURST_RESUME x) - the model left out the pauses that make an M16 hit at 200 m. With fight's
# in_range / advance_m reading these maxima, an M16 bot 150 m from its target ran at it instead of firing. RULE [D] (switch burstttk): an automatic
# weapon's ttk = the better of held fire and the burst rhythm (rounds until the hit chance is under TTK_BURST_STOP of the steady one, then the wait
# until it is back at TTK_BURST_RESUME; = fight.BURST_STOP / BURST_RESUME). 0 = held fire only, as before.
BURST_TTK_ON = _sw.flag("burstttk", True)
TTK_BURST_STOP, TTK_BURST_RESUME = 0.4, 0.95   # = fight.BURST_STOP, BURST_RESUME
def ttk(r, w, pose=0):
    """Expected seconds to kill at range r with sustained (held) fire from a still shooter in pose 0/1/2 (stand/crouch/prone)."""
    if w.get("rpm") is None or w.get("spread_deg") is None or w.get("damage") is None: return float("inf")   # v56b (s7t22: 81 exceptions - a mod weapon without minDev in its files reached ttk through fight.sidearm): unknown stats = no modelled kill
    t_ = _ttk(r, w, pose)
    if BURST_TTK_ON and w.get("single") is False: t_ = min(t_, _ttk(r, w, pose, burst=True))   # s8t444 BURSTTTK: an automatic weapon fired in bursts
    return t_
def _ttk(r, w, pose=0, burst=False):
    rof = w["rpm"] / 60.0; ticks = max(1, math.ceil(round(1.0 / (rof * TICK_S), 3))); dt = ticks * TICK_S; dmg = damage_at(w, r)
    cap, add, rec = (w.get("fire_dev") or [0.0, 0.0, 0.0])[:3]
    rec_tick = rec / (w.get("dev_mod") or (1.0, 1.0, 1.0))[pose]
    fire, done, t, mag = 0.0, 0.0, 0.0, w.get("mag") or 10**9
    xs = steady_x(r, w["spread_deg"]) if (PACED_TTK and w.get("single") and rec_tick > 0 and add) else None   # s8t333: paced single shots
    xb = (steady_x(r, w["spread_deg"], frac=TTK_BURST_STOP), steady_x(r, w["spread_deg"], frac=TTK_BURST_RESUME)) if (burst and rec_tick > 0 and add) else None   # s8t444
    for n in range(MAX_SHOTS):
        done += shot_hits(r, w["spread_deg"] + fire, w) * dmg   # v59z130: pellets
        if done >= TARGET_HP: return t
        fire = min(cap, fire + add) if cap > 0 else fire
        if xb is not None: k = ticks if fire <= xb[0] else max(ticks, math.ceil((fire - xb[1]) / rec_tick - 1e-9))   # s8t444: burst over -> wait for the resume
        else: k = ticks if xs is None or fire <= xs else max(ticks, math.ceil((fire - xs) / rec_tick - 1e-9))   # s8t333: wait until the gate passes
        t += k * TICK_S; fire = max(0.0, fire - rec_tick * k)
        if (n + 1) % mag == 0: t += w.get("reload") or 0.0; fire = 0.0   # reload >> recovery time for every weapon read
    return float("inf")

ENABLE_RANGES = True    # v18: user OK'd the numbers 2026-10-26 (stand/crouch/prone table in HANDOFF session 2).

_RCACHE = {}   # v48s (step 3 profile t96d: ranges() = 61% of the brain's CPU, ~150 ttk() runs per call): pure function of (stats, view, pose)
def _key(v): return tuple(v) if isinstance(v, list) else v

REACH_KEEP_S = 2.0
def ranges(w, view=None, pose=0):
    """-> (preferred, maximum) metres, or None if the stats needed are unknown (or ENABLE_RANGES is off). Memoised (same inputs = same result)."""
    if not ENABLE_RANGES: return None
    if not w: return _ranges(w, view, pose)
    k = (tuple(sorted((a, _key(v)) for a, v in w.items())), view, pose)
    if k not in _RCACHE: _RCACHE[k] = _ranges(w, view, pose)
    return _RCACHE[k]

# s8t490 FOGREACH. FACTS [V soak 12-21 04:52-05:08, FH_Omaha_Charlie, fog -5..283 m = sight 139 m]: the reach is tried in steps of R_STEP, so every rifle ended at 135 m, while the MG crews fire at men to the full 139 m
# (perception.CREW_SOLDIER_M): 171 of the first 171 Allied dead fell 136-138 m from their killer, 'TGTRANGE ... at 137 m is beyond the reach of every weapon it carries (135 m)', the Allies hit nobody in 6 minutes (0 : 171).
# RULE: a weapon that still kills at the last step before the sight limit reaches the sight limit itself. Switch fogreach
try: FOGREACH_ON = _sw.flag("fogreach", True)
except Exception: FOGREACH_ON = True
def _ranges(w, view=None, pose=0):
    if not w or any(w.get(k) is None for k in ("damage", "rpm", "spread_deg", "dev_mod")): return None
    cap = 2000.0
    if w.get("speed") and w.get("ttl"): cap = min(cap, w["speed"] * w["ttl"])
    if view: cap = min(cap, view)
    pref = mx = None; r = R_MIN
    best = min(ttk(R_MIN, w, pose), ttk(R_MIN + R_STEP, w, pose))
    pref_t = max(PREF_TTK, PREF_REL * best)   # v17: relative to the weapon's own best (a bolt rifle can never kill in 2 s)
    while r <= cap:
        t = ttk(r, w, pose)
        if t <= pref_t: pref = r
        if t <= MAX_TTK: mx = r
        r += R_STEP
    if FOGREACH_ON and view and cap == view and mx is not None and mx < cap < mx + R_STEP and ttk(cap, w, pose) <= MAX_TTK:
        if pref == mx: pref = cap
        mx = cap
    return (pref or R_MIN, mx or R_MIN)

def model_inputs(raw):
    """Raw game properties -> model inputs. Unit mappings are UNVERIFIED (see module doc); damage None until verified."""
    if not raw: return None
    rof, cells, md = raw.get("roundOfFire"), raw.get("soldierCells"), raw.get("materialDamage")
    dmg = None if not cells or md is None else md * sum(HIT_FRAC[g] * c for g, c in cells.items() if g in HIT_FRAC)
    return dict(damage=dmg, rpm=None if rof is None else rof * 60.0, spread_deg=raw.get("minDev"), fire_dev=raw.get("fireDev"), dev_mod=raw.get("devMod"),
                mag=raw.get("magSize"), reload=raw.get("reloadTime"), speed_dev=raw.get("speedDev"), turn_dev=raw.get("turnDev"), misc_dev=raw.get("miscDev"),
                speed=raw.get("velocity"), ttl=raw.get("timeToLive"), min_damage=raw.get("minDamage"),
                fall_start=raw.get("distToStartLoseDamage"), fall_min=raw.get("distToMinDamage"),
                pellets=tuple(tuple(q) for q in raw["pellets"]) if raw.get("pellets") else None,   # v59z130 (tuples: ranges() memo key)
                single=(fire_mode(raw)[0] == "single") if PACED_TTK else None)   # s8t333: ttk paces single shots (rule at PACED_TTK)

# v22 anti-armour rule (user 2026-10-26: 'the bazooka should only be used against enemy vehicles, not infantry'), from data only:
# each weapon's json 'cells' = the damage-cell row of its projectile's attack material against every defence material (matdump).
# Armour materials = defence materials that some weapon damages but at least ARMOUR_ZERO_SHARE of the weapons cannot (cell 0).
# A weapon is anti-armour if it damages at least AT_MIN_SHARE of the armour materials. Berlin result: armour = defs 46-57, 65, 66, 72;
# Bazooka/Panzershreck (att 226) 15/15 -> anti-armour; DP/Sg44 2/15 (0.1 on 46 and 72), other small arms 0/15. That these defence
# materials belong to vehicles is UNVERIFIED (material names not read).
ARMOUR_ZERO_SHARE, AT_MIN_SHARE = 2 / 3, 0.5     # DESIGN CHOICES (v22)
AT_MIN_SHARE2, AT_MIN_CELL = 0.10, 1.0           # [D] v59z111: see Weapons.anti_armour_name (AT_MIN_SHARE is no longer used there)
def armour_defs(db):
    rows = [w["cells"] for w in db.values() if isinstance(w, dict) and w.get("cells")]
    if len(rows) < 3: return set()
    defs = {d for r in rows for d, c in r.items() if c}
    return {d for d in defs if sum(1 for r in rows if not r.get(d)) >= ARMOUR_ZERO_SHARE * len(rows)}

# s8t498 DEVDEF. FACTS [V EoD objects/handweapons/svd, m40, m21: no setMinDev / setDevMod line; FH and BF1918 pistols (Colt, WalterP38, TT33, Webley ..): no setDevMod; the base game's K98Sniper / No4Sniper write neither and the live
# read of the running game gave minDev 0, devMod 1/1/1, fireDev 0/0/0 = what the game takes for a missing line; Hue 12-22: 'sidearm SmithWessonModel12 at 33 m (ttk 0.9 s vs M40 inf s)', 'IDLE sees 6 at 82.7 m weapon=SVD', scouts
# 'reach 45 m']: without these values ranges() / ttk() know nothing, so a sniper's reach was his pistol's (45 m): no fire beyond, and the pistol out at 40 m. RULE: a firearm (projectile of DEVDEF_V m/s and more, so no rocket, blade
# or deploy kit) without the lines gets the game's defaults when the file is loaded. Switch devdef
DEVDEF_V = 150.0
try: DEVDEF_ON = _sw.flag("devdef", True)
except Exception: DEVDEF_ON = True
def dev_defaults(db):
    """-> db, the firearms without accuracy lines filled with the game's defaults"""
    if not DEVDEF_ON: return db
    for q in db.values():
        if not isinstance(q, dict) or not isinstance(q.get("velocity"), (int, float)) or q["velocity"] < DEVDEF_V or not q.get("soldierCells"): continue
        for k, v in (("minDev", 0.0), ("devMod", [1, 1, 1]), ("fireDev", [0.0, 0.0, 0.0])):
            if q.get(k) is None: q[k] = v if not isinstance(v, list) else list(v)
    return db

class Weapons:
    """Per-mod cache of weapon stats keyed by the weapon's template name (the join key between game memory and mod files).
    Template name per bot is resolved from memory with peeks (chain verified by weapdump v55):
      botrep weap=W -> weapon=[W+0x14] -> template=[weapon+0x4C] -> name = std::string at template+0x8 (text at +0xC)."""
    def __init__(self, ctx, mod="bf1942"):
        self.ctx, self.mod = ctx, mod
        self.path = os.path.join(HERE, f"weapons_{mod}.json")
        try: self.db = dev_defaults(json.load(open(self.path)))
        except (OSError, ValueError): self.db = {}
        self.log_modes()
        self.view = None    # view distance of the running map (UNKNOWN until read from the game)
        self.names = {}     # W (wrapper ptr, hex str) -> template name, or None while resolving
        ctx.on("peek w", self._on_peek)
    def log_modes(self):
        """v59z142: DISPMODE line - fire modes of the loaded file's guns (fire_mode); 'default' = a file without fireOnce (made before GEN_VER 10)"""
        try:
            import collections as _c; fm_ = _c.Counter("/".join(fire_mode(r)) for k, r in self.db.items() if isinstance(r, dict) and (r.get("soldierCells") or r.get("cells")) and r.get("roundOfFire"))
            self.ctx.log(f"DISPMODE {os.path.basename(self.path)}: " + ", ".join(f"{k} {v}" for k, v in sorted(fm_.items())) + " (auto = held trigger + bursts, single = steady-aim gate; tools/dispcheck.py compares with the base game)")
        except Exception: pass
    def save(self): json.dump(self.db, open(self.path, "w"), indent=1, sort_keys=True)
    def _ask(self, w, step, addr, n): self.ctx.send(f"peek w{w}.{step} {addr:#x} {n:#x}")
    def _on_peek(self, data):
        p = data.split()                      # 'peek w<W>.<step> <addr> <hex>' or '... ERR unreadable'
        if len(p) < 4: return
        w, step = p[1][1:].split(".")
        if p[3] == "ERR": self.names[w] = "?"; self.ctx.inc("wnameErr"); return
        b = bytes.fromhex(p[3])
        if step in ("0", "1"):
            self._ask(w, int(step) + 1, struct.unpack("<I", b)[0] + (0x4C if step == "0" else 0x8), 4 if step == "0" else 0x1C)
        elif step == "2":                       # MSVC7 std::string: +4 buf[16] / ptr, +0x14 size, +0x18 capacity
            n, cap = struct.unpack_from("<II", b, 0x14)
            if n > 64: self.names[w] = "?"; return
            if cap < 16: self.names[w] = b[4:4 + n].decode("ascii", "replace")
            else: self._ask(w, 3, struct.unpack_from("<I", b, 4)[0], n)
        elif step == "3": self.names[w] = b.decode("ascii", "replace")
        if self.names.get(w): self.ctx.log(f"weapon {self.names[w]} (W=0x{w}) stats {'known' if self.names[w] in self.db else 'NOT in ' + os.path.basename(self.path)}")
    def template_of(self, i):
        it = getattr(self, "items", None)        # v23: the selected item (body+0x3E8) beats botrep's W, which can lag a switch
        if it is not None:
            n = it.current_name(i)
            if n: return n
        w = self.ctx.botrep.get(i, {}).get("weap", "0x00000000")[2:].upper()
        if not w or int(w, 16) == 0: return None
        if w not in self.names: self.names[w] = None; self._ask(w, 0, int(w, 16) + 0x14, 4)
        return self.names[w]
    def mag_of(self, i):
        """v36z2: botrep 'mag' comes from the DLL's cached mag pointer of weapon W (bf42ai.c onWeap: cached only when the NATIVE AI evaluates
        0x7AE440 for its active weapon). After a brain weapon switch W - and so mag - still belongs to the old weapon (run 23:55: bot20
        P38 'empty after reload' right after Panzershreck -> P38). -> mag only when W's resolved name equals the selected item, else None."""
        rep = self.ctx.botrep.get(i, {}); mag = rep.get("mag")
        if mag is None or mag == "?": return None
        w = rep.get("weap", "0x00000000")[2:].upper()
        wn = self.names.get(w) if w and int(w, 16) else None
        it = getattr(self, "items", None); cur = it.current_name(i) if it is not None else None
        if wn is None or cur is None: return mag if cur is None else None
        if wn != cur:
            self.ctx.inc("mag_stale")
            if self.ctx.rn("mag_stale") <= 20: self.ctx.log(f"bot{i} mag {mag} belongs to {wn}, holding {cur} -> mag unknown")
            return None
        return mag
    def prefetch(self, now, every=3.0, budget=4):
        """v19: resolve every infantry bot's weapon before it fights (brain v18 run: 14 of 39 fights started with ranges 'unknown'
        because botrep was only sent once a bot fought). botrep per bot every <every> s (also catches respawn weapon changes), <=budget per tick."""
        rq = self.__dict__.setdefault("_rq", {})
        for i, b in self.ctx.bots.items():
            if b["kind"] != 2 or person_row(i, b): continue   # s8t347: a human player's row - the DLL answers 'botrep err'
            if i in self.ctx.botrep: self.template_of(i)
            if budget > 0 and now - rq.get(i, 0) > every: rq[i] = now; budget -= 1; self.ctx.send(f"botrep {i}")
    def stats(self, i): return model_inputs(self.db.get(self.template_of(i) or ""))
    def held_fire(self, i):
        """True only for weapons where held fire was MEASURED to keep firing (json 'heldFire'; firelog 2026-10-26: Mp40, Mp18, DP, Sg44
        7.0-7.5 rounds/s). Others keep the pulsed trigger: v53 firepulse showed one shot per press (8/7-round mags) and fire-on-release (5-round)."""
        return fire_mode(self.db.get(self.template_of(i) or "", {}))[0] == "auto"
    def fire_mode(self, i): return fire_mode(self.db.get(self.template_of(i) or "", {}))
    def anti_armour(self, i): return self.anti_armour_name(self.template_of(i))
    def anti_armour_name(self, name):
        """v22: True if this weapon damages armour materials (see armour_defs); None while unknown. v59z175 (sim profile: 1.26 M calls, 12.6 M generator
        steps over the armour materials = 6.8 s of 77 s): a known answer is memoised per name (static weapon data); None is not, so a later entry counts"""
        mc = self.__dict__.setdefault("_aan", {}); r = mc.get(name)
        if r is not None: return r
        r = self._anti_armour_name(name)
        if r is not None: mc[name] = r
        return r
    def _anti_armour_name(self, name):
        w = self.db.get(name or "")
        if not isinstance(w, dict) or not w.get("cells"): return None
        if not hasattr(self, "_armour"): self._armour = armour_defs(self.db)
        # v59z111 (first Forgotten Hope test. FACTS [V weapons_FH.json, 125 weapons with cells, 123 armour materials - FH grades armour by
        # thickness]: share of the armour materials a weapon damages - Panzershreck 0.48, Bazooka 0.36, Piat 0.33, PTRD / PTRS 0.24,
        # PzB35(p) / M35 0.20, Boys 0.15, the flamethrower FMW35 0.88, every other weapon 0.00; the v22 rule 'at least AT_MIN_SHARE (half) of
        # them' named ONLY the flamethrower anti-armour - no FH AT weapon would have been chosen against a vehicle, and the flamethrower never
        # against a soldier. Mean cell over the armour materials a weapon does damage: AT weapons 2.9-10.1, FMW35 0.27; base game Bazooka /
        # Panzershreck 2.94 (13 of 13 materials); XPack1 Bazooka 3.71 (15 of 16), the LMGs 0.1 on 2 of 16, M1Garand / Type5 1.0 on 1 of 16):
        # anti-armour = it damages at least AT_MIN_SHARE2 (a tenth) of the armour materials AND those take at least its nominal damage on
        # average (mean cell >= AT_MIN_CELL) [D both]. Which vehicle it can hurt stays the per-target test (vehicles.dmg: the weapon's
        # material against the vehicle's). Base game / XPack1 result unchanged (Bazooka, Panzershreck) [V the three weapons_*.json].
        nz = [c for c in (w["cells"].get(d) for d in self._armour) if c]
        return bool(self._armour) and len(nz) >= AT_MIN_SHARE2 * len(self._armour) and sum(nz) / len(nz) >= AT_MIN_CELL
    def anti_armour_item(self, name, veh=None):
        """s8t332 (USER 2026-12-02: 'make sure that the bots know how to use equipment in Forgotten Hope ... such as the Rifle Grenades and AT Rifle
        Grenades'): anti-armour for the KIT ROLE (kitsel.role_of_items only) = a firearm anti_armour_name names, or a slot >= 4 item the item
        classifier (itemuse.at_item) reads as an AT launcher / AT grenade / armour-hurting timed charge (3Jap_AntiTankHEAT's ArisakaGrenade, the FH
        satchels). anti_armour_name itself stays firearm-only: fight.py (anti_armour of the held item -> fire it at a vehicle as a gun), crew.py (AT
        soldier = a held AT firearm) and kitpick call it, and a slot >= 4 item fired through the firearm path would never launch. veh = the Vehicles
        object (item data); without one only firearms count (the old answer)."""
        if self.anti_armour_name(name): return True
        veh = veh if veh is not None else getattr(self, "veh", None)
        if veh is None or not name: return False
        try:
            from . import itemuse
            return bool(itemuse.get(veh, self).at_item(name))
        except Exception: return False
    def best_firearm(self, i, anti_armour, exclude=()):
        """v23: select index of bot i's best firearm of the wanted kind (anti-armour or not), ranked by the stats model's maximum
        range (ties: preferred range). Firearm = item with damage cells in the weapons json. None if the bot has none / unknown."""
        it = getattr(self, "items", None)
        if it is None: return None
        best = None
        for ix, name in it.by_index(i).items():
            w = self.db.get(name)
            if name in exclude or not isinstance(w, dict) or not w.get("cells") or bool(self.anti_armour_name(name)) != anti_armour: continue
            # v59z114 (USER 2026-11-16, FH round 2: 'Riflemen were taking their knives out instead of engaging with their rifles at short range').
            # FACTS [V log + weapons_FH.json]: 'switching M35 -> KnifeAllies (index 1) for a unresolved target' 17 bots, 'PzB35(p) -> GermanShovel'
            # 13; rush_ticks 30736 - bot5 ran at a man 76 m away with its knife; the FH knives / shovels carry damage cells (magSize -1), so
            # for an AT-rifle man with a soldier target the knife was his 'best firearm that is not anti-armour'): a melee item is no firearm
            if (isinstance(w.get("magSize"), int) and w["magSize"] < 0) or w.get("altMelee"): continue   # v59z130: a throw-knife is the knife (melee_index)
            r = ranges(model_inputs(w), self.view) or (0.0, 0.0)
            if best is None or (r[1], r[0]) > best[0]: best = ((r[1], r[0]), ix)
        return None if best is None else best[1]
    def melee_index(self, i):
        """v25: select index of a melee item = json magSize < 0 (unlimited, e.g. KnifeAllies magSize -1 from tplprops). None if unknown.
        v59z130: or an item whose stab is its AltFire child (weapgen 'altMelee': XPack2 CommandoKnife / EliteKnife = throw on Fire, stab on AltFire)"""
        it = getattr(self, "items", None)
        for ix, name in (it.by_index(i).items() if it else ()):
            w = self.db.get(name)
            if isinstance(w, dict) and ((isinstance(w.get("magSize"), int) and w["magSize"] < 0) or w.get("altMelee")): return ix
        return None
    def knife_kind(self, name):
        """v59z130 -> 'alt' (stab = AltFire, Fire throws), 'fire' (plain melee) or None"""
        w = self.db.get(name or "")
        if not isinstance(w, dict): return None
        if w.get("altMelee"): return "alt"
        return "fire" if isinstance(w.get("magSize"), int) and w["magSize"] < 0 else None
    def throw_m(self, name):
        """v59z130: reach of a THROWN item (weapgen 'thrown': knife 30 m/s, gravity 1 [V grenade flights]) aimed by raising the aim point =
        where the flat-fire drop g d^2 / (2 v^2) is THROW_DROP_K x d (about 14 deg up) [D]; 0 when not thrown"""
        w = self.db.get(name or "")
        if not isinstance(w, dict) or not w.get("thrown") or not w.get("velocity"): return 0.0
        return THROW_DROP_K * 2.0 * float(w["velocity"]) ** 2 / G_WORLD
    def drop_m(self, name, d):
        """v59z130 (USER: 'Primary/Secondary weapons and how they handle based off of their attributes should all be learned with each new mod'):
        the fall of the held weapon's projectile over a flat shot of d metres = g x gravityModifier x (d / v)^2 / 2 from the data (no
        gravityModifier set = 1 [V grenade flights, grenade.py]); bullets with gravityModifier 0 -> 0"""
        w = self.db.get(name or "")
        if not isinstance(w, dict) or not w.get("velocity"): return 0.0
        gm = w.get("gravityModifier"); gm = 1.0 if gm is None else float(gm)
        if gm <= 0: return 0.0
        t = d / max(1.0, float(w["velocity"])); return 0.5 * G_WORLD * gm * t * t
    def items_ammo(self, name):
        """v59z130: magSize x numOfMag of a slot >= 4 item (weapgen '_items': K98RifleGrenade 1 x 6) or None"""
        a = (self.db.get("_items") or {}).get(name or "")
        if not isinstance(a, dict) or a.get("magSize") is None or int(a["magSize"]) <= 0: return None   # v59z131: magSize -1 (binoculars / detonator in the rebuilt file) = no count
        return int(a["magSize"]) * max(1, int(a.get("numOfMag") or 1))
    def close_in_m(self, i):
        """v59z130: a weapon that fires several pellets per trigger pull (XPack2 Shotgun) closes in to where one pull kills (one_shot_m, model)"""
        w0 = self.db.get(self.template_of(i) or "")
        if isinstance(w0, dict) and w0.get("pellets"):
            o_ = one_shot_m(model_inputs(w0))
            if o_: return float(o_)
        return self._close_in_m(i)
    def _close_in_m(self, i):
        """v36o (user 22:45: SMGs should get close before firing): the distance the held weapon wants to fight from = its projectile's
        distToStartLoseDamage (damage falls off beyond it; Mp40/Mp18/Thompson 40 m, pistols 20 m). None = no falloff in the data
        (rifles, assault rifles) -> no need to close in. 'No field = no falloff' is UNVERIFIED."""
        w = self.db.get(self.template_of(i) or "")
        v = w.get("distToStartLoseDamage") if isinstance(w, dict) else None
        if not v: return None
        if float(v) >= CLOSE_START_MIN_M: return float(v)
        # v59z68 (FH: every hand weapon loses damage from 1 m on - this rule made a K98 a 'close in to 1 m' weapon): long-range weapons by the ttk
        # model never close in; the others fight from where CLOSE_KEEP of the damage is left (FH Mp40 / PPSh 56 m, Thompson / Colt 35 m)
        if self.long_range(i): return None
        mn, s1 = w.get("minDamage"), w.get("distToMinDamage")
        if mn is None or s1 is None or mn >= CLOSE_KEEP or s1 <= v: return None
        return float(v) + (1.0 - CLOSE_KEEP) / (1.0 - mn) * (float(s1) - float(v))
    def data_mod(self):
        """v59z119: the mod whose weapon file is loaded (weapons_<mod>.json - bf42brain switches self.path to the running mod's file)"""
        b = os.path.basename(self.path)
        return b[8:-5] if b.startswith("weapons_") and b.endswith(".json") else self.mod
    def human_fire(self):
        """v59z119 (USER 2026-11-16: learn from a Forgotten Hope replay how humans use that mod's weapons - kill distances, stance at the first
        shot, fire on the move, bursts - for every map of the mod). replay_global.json 'fire' -> <mod> (tools/replayfire.py; per weapon template:
        kill_m, bursts [target m or -1, pose 0/1/2, moving, rounds]). -> dict(kill = {weapon: sorted kill distances}, pose = {weapon: per band
        [stand, crouch, prone] counts of first shots}, pool = the same counts over every firearm of the mod (a spread value in its data, not
        anti-armour)) for the mod whose weapons are loaded, or None when no replay of that mod has been learned. Cached per mod."""
        m = self.data_mod(); c = self.__dict__.get("_hfire")
        if c is None or c[0] != m:
            d = None
            try:
                from .learnstore import replay_global
                fa_ = replay_global(HERE, "fire") or {}   # v59z120: the game's '+game fh' gives 'fh' - the file names the mod 'FH' (case ignored)
                fr = fa_.get(m) or next((v for k, v in fa_.items() if k.lower() == str(m).lower() and isinstance(v, dict)), None)
                if isinstance(fr, dict) and fr.get("weapons"):
                    nb = len(HUMAN_POSE_BANDS); d = dict(kill={}, pose={}, pool=[[0, 0, 0] for _ in range(nb)], move=[[0, 0] for _ in range(nb)], replays=len(fr.get("replays") or {}))
                    for w, e in fr["weapons"].items():
                        d["kill"][w] = sorted(float(q) for q in e.get("kill_m") or [])
                        raw = self.db.get(w); P = d["pose"][w] = [[0, 0, 0] for _ in range(nb)]
                        fa = isinstance(raw, dict) and raw.get("minDev") is not None and not self.anti_armour_name(w)
                        for b in e.get("bursts") or []:
                            if len(b) < 4 or b[0] < 0 or b[1] not in (0, 1, 2): continue
                            k = max(j for j in range(nb) if b[0] >= HUMAN_POSE_BANDS[j]); P[k][b[1]] += 1
                            if fa: d["pool"][k][b[1]] += 1; d["move"][k][0] += 1 if b[2] else 0; d["move"][k][1] += 1
                    self.ctx.log(f"HUMANFIRE mod {m}: {d['replays']} replay(s), {len(d['kill'])} weapons; firearms' first shots stand / crouch / prone by target distance: " +
                                 ", ".join(f"{HUMAN_POSE_BANDS[k]:.0f} m+ {p[0]}/{p[1]}/{p[2]} (moving {d['move'][k][0]})" for k, p in enumerate(d["pool"])))
            except Exception as e_: self.ctx.log(f"HUMANFIRE read failed {e_!r}"); d = None
            self._hfire = c = (m, d); self.__dict__.pop("_hclose", None)
        return c[1]
    def lethality(self):
        """v59z121 (USER 2026-11-17: 'Make the cover aspect scale with weapon damage (i.e. mods with higher damage weapons prefer cover more than
        other mods/the base game)'. FACT [V weapon files, model_inputs damage vs TARGET_HP 30]: hits to kill a soldier, median over the firearms -
        base game 2.51 (16 weapons), XPack1 2.51 (20), FH 1.14 (119): FH K98 0.5, Thompson 1.1, Mp40 1.6; base K98 1.7, Thompson / Mp40 4.2):
        -> base-game median / this mod's median, clamped 1.0 .. LETHAL_MAX (FH 2.2, base game and XPack1 1.0); cached"""
        c = self.__dict__.get("_lethal")
        if c is not None and c[0] == self.path: return c[1]
        import statistics
        def med(db):
            v = []
            for raw in db.values():
                m = model_inputs(raw) if isinstance(raw, dict) else None
                if m and m.get("damage") and m.get("spread_deg") is not None and m.get("rpm"): v.append(TARGET_HP / m["damage"])
            return statistics.median(v) if len(v) >= 5 else None
        try: base = med(json.load(open(os.path.join(HERE, "weapons_bf1942.json"))))
        except (OSError, ValueError): base = None
        own = med(self.db); L = 1.0 if not base or not own else max(1.0, min(LETHAL_MAX, base / own))
        self._lethal = (self.path, L)
        self.ctx.log(f"LETHAL {os.path.basename(self.path)}: firearms kill a soldier in {own if own is None else round(own, 2)} hits (median; base game {base if base is None else round(base, 2)}) -> cover factor {L:.2f}")
        return L
    def _lcache(self):
        c = self.__dict__.setdefault("_lidx", {})
        if c.get("_path") != self.path: c.clear(); c["_path"] = self.path
        return c
    def lethal_of(self, name, r):
        """s8t359: lethality index (rule at POSTURE_ON) of weapon template 'name' at r m, per R_STEP band (band middle); None without data"""
        c = self._lcache(); k = (name or "", int(max(0.0, r) // R_STEP))
        if k not in c:
            raw = self.db.get(k[0]); c[k] = lethal_index(model_inputs(raw), k[1] * R_STEP + R_STEP / 2.0) if isinstance(raw, dict) else None
        return c[k]
    def _firearm_names(self):
        c = self._lcache()
        if "_fa" not in c:
            c["_fa"] = [n for n, raw in self.db.items() if isinstance(raw, dict) and raw.get("minDev") is not None and raw.get("roundOfFire")
                        and model_inputs(raw) and model_inputs(raw).get("damage") and not self.anti_armour_name(n)]
        return c["_fa"]
    def mod_lethal_at(self, r):
        """s8t359: median lethality index of the loaded mod's firearms (spread + rate of fire, not anti-armour) at r m - a faced weapon not known"""
        c = self._lcache(); k = ("_mod", int(max(0.0, r) // R_STEP))
        if k not in c:
            import statistics
            v = [x for x in (self.lethal_of(n, r) for n in self._firearm_names()) if x is not None]
            c[k] = statistics.median(v) if v else 1.0
        return c[k]
    def posture(self, i, e, r):
        """s8t359 (rule at POSTURE_ON): -> (m, own caution, faced caution, faced source) for bot i fighting e ('H', a ctx.bots index, or a tuple =
        a vehicle target) at r m. m 0.0 = the old behaviour: switch off, the held weapon unknown, without data or anti-armour"""
        if not POSTURE_ON: return 0.0, None, None, "off"
        own = self.template_of(i)
        if not own or self.anti_armour_name(own): return 0.0, None, None, "own?"
        co = caution(self.lethal_of(own, r))
        if co is None: return 0.0, None, None, "own?"
        ci_ = self.close_in_m(i)   # review: a close-in weapon (shotgun, SMG falloff) is not a reason to hold still inside its own close range - the faced weapon decides there
        if ci_ is not None and r <= ci_: co = 0.0
        ct, src = None, "mod"
        if isinstance(e, tuple): ct, src = 1.0, "vehicle"
        elif isinstance(e, int) and e in self.ctx.bots:
            eb = self.ctx.bots.get(e) or {}
            if eb.get("veh") not in (None, "0x00000000", "0") or eb.get("seated") == 1: ct, src = 1.0, "vehicle"
            else:
                en = self.template_of(e)
                if en:
                    ct = caution(self.lethal_of(en, r))
                    if ct is not None: src = en
        if ct is None: ct = caution(max(self.mod_lethal_at(r), self.lethality()))   # test t359: the FH firearms' median at 50 m is only 1.37 (SMGs / pistols with falloff) - the cover factor (FH 2.2) keeps the player's unknown weapon an FH one
        # review [V t359/review fh_pairs.py, dps_max.py]: per weapon FH SMGs / pistols still score base-game style (Mp40 caution 0.19 at 30 m, every FH SMG
        # 0 at 120 m - falloff; the model has no 'accurate'), so FH bot-vs-bot SMG fights turned mobile against the USER's 'Forgotten Hope bots ... more
        # cautious'. Floor: neither side's caution is below the MOD's (caution of Weapons.lethality, the cover factor: FH 2.2 / bf1918 2.5 -> 1 = the old
        # behaviour there; base game / XPacks 1.0 -> 0, the weapons decide) [D]
        cm_ = caution(self.lethality()) or 0.0
        if cm_ > max(co, ct): src += "/mod floor"
        co, ct = max(co, cm_), max(ct, cm_)
        return 1.0 - max(co, ct), co, ct, src
    def posture_report(self):
        """s8t359: WPOSTURE line once per weapon file - how many of the mod's firearms are base-game style (caution <= 0.5) at 30 / 100 m"""
        c = self._lcache()
        if c.get("_rep"): return
        c["_rep"] = True
        try:
            fa = self._firearm_names(); out = []
            for r in (30.0, 100.0):
                cs = [caution(self.lethal_of(n, r)) for n in fa]; cs = [x for x in cs if x is not None]
                out.append(f"{r:.0f} m: {sum(1 for x in cs if x <= 0.5)} of {len(cs)} base-game style (mod median index {self.mod_lethal_at(r):.2f})")
            self.ctx.log(f"WPOSTURE {os.path.basename(self.path)}: base-game median hits to kill {base_htk():.2f}; firearms " + "; ".join(out) +
                         f" - a fight's mobility = 1 - the higher caution of the held and the faced weapon (index {POSTURE_LO}..{POSTURE_HI} -> caution 0..1)")
        except Exception as e_: self.ctx.log(f"WPOSTURE report failed {e_!r}")
    def human_pose(self, name, d):
        """v59z119: -> (band lo, band hi, (stand, crouch, prone) counts) of the human first shots with this weapon at target distance d - the
        weapon's own counts when the band holds HUMAN_POSE_MIN_N bursts, else those of all the mod's firearms, else None (no replay data).
        Counts None = a band where the humans mostly fire ON THE MOVE (HUMAN_MOVE_MAJ of the firearms' first shots; FH 0-15 m: 74 %): the
        pose a man is in when a close fight starts is not a pose he picked to shoot from - there the bots keep their feet [D]."""
        hf = self.human_fire()
        if not hf: return None
        nb = len(HUMAN_POSE_BANDS); k = max(j for j in range(nb) if d >= HUMAN_POSE_BANDS[j] or j == 0)
        lo = HUMAN_POSE_BANDS[k]; hi = HUMAN_POSE_BANDS[k + 1] if k + 1 < nb else 1e9
        mv = hf["move"][k]
        if mv[1] >= HUMAN_POSE_MIN_N and mv[0] >= HUMAN_MOVE_MAJ * mv[1]: return lo, hi, None
        for src in ((hf["pose"].get(name) or [None] * nb)[k], hf["pool"][k]):
            if src and sum(src) >= HUMAN_POSE_MIN_N: return lo, hi, tuple(src)
        return None
    def human_close_m(self, name):
        """v59z109 (USER 2026-11-15 'fight closer'. FACT [V replay 2vbg7sjgfc]: Bar1918 16 kills at a median 22 m, 90 % within 37 m - a weapon
        the ttk model calls long-range (preferred 90 m)): the distance within which HUMAN_KILL_PCT of the human on-foot kills with this weapon
        were made, at least HUMAN_CLOSE_MIN_M; None under HUMAN_KILL_MIN_N kills. v59z119: the kills of the RUNNING mod's replays
        (replay_global.json 'fire' -> <mod>, tools/replayfire.py - the same template name has other data in another mod: FH K98 745 m/s with
        drop and spread growth, base game 1000 m/s without); a mod with no replay of its own keeps the name-keyed list 'kill_m' (v59z109)."""
        hf = self.human_fire()
        c = self.__dict__.setdefault("_hclose", {})
        if name not in c:
            how = ""
            try:
                from .learnstore import replay_global
                kg_ = sorted(float(q) for q in (replay_global(HERE, "kill_m") or {}).get(name) or [])
                d = list(hf["kill"].get(name) or []) if hf else kg_
                # s8t359 (USER: base-game style weapons 'a bit more aggressive'; FACT: the first XPack1 replay (s8t358) held Bar1918 6 kills and no Type99,
                # so its 'fire' entry dropped their v59z109 close-in 30 / 33 m - attackers stopped closing in): the mod's own kills under HUMAN_KILL_MIN_N
                # are joined by the name-keyed base-game list when the weapon is base-game style (lethality index at 50 m under LETHAL_LONG_MIN) [D]
                if hf and len(d) < HUMAN_KILL_MIN_N and kg_ and POSTURE_ON and (self.lethal_of(name, 50.0) or LETHAL_MAX) < LETHAL_LONG_MIN:
                    how = f" - {len(d)} of this mod's + {len(kg_)} base-game kills"; d = sorted(d + kg_)
            except Exception: d = []
            c[name] = max(HUMAN_CLOSE_MIN_M, d[min(len(d) - 1, int(len(d) * HUMAN_KILL_PCT))]) if len(d) >= HUMAN_KILL_MIN_N else None
            if c[name] is not None: self.ctx.log(f"WEAPON {name}: bots close in to {c[name]:.0f} m ({len(d)} human kills on foot, median {d[len(d) // 2]:.0f} m{how})")
        return c[name]
    def advance_m(self, i):
        """v59z109: the distance an ATTACKER closes in to before it stands and fights - the falloff rule (close_in_m), else the human kill
        distance of the held weapon when the replays have enough of them"""
        c = self.close_in_m(i)
        if c is not None: return c
        if LETHAL_ADV and self.long_range(i) and self.lethality() >= LETHAL_LONG_MIN:
            n_ = self.template_of(i) or ""; lg_ = self.__dict__.setdefault("_lethal_adv_log", set())
            if n_ not in lg_ and self.human_close_m(n_) is not None:
                lg_.add(n_); self.ctx.log(f"WEAPON {n_}: lethal mod (cover factor {self.lethality():.2f}) - a long-range weapon fights from its own range (no close-in to the human kill distance)")
            return None
        return self.human_close_m(self.template_of(i) or "")
    def long_range(self, i):
        """v59z68: the held weapon's preferred range (ttk model, view-capped) is LONG_PREF_M or more - from the stats, no class names; cached per template"""
        t = (self.template_of(i) or "", self.view); c = self.__dict__.setdefault("_long", {})
        if t not in c:
            r = _ranges(model_inputs(self.db.get(t[0])), self.view) if isinstance(self.db.get(t[0]), dict) else None
            c[t] = bool(r and r[0] >= min(LONG_PREF_M, (self.view or 1e9) - R_STEP))
        return c[t]
    def move_pen(self, i, r): return move_pen(self.stats(i), r)
    def settle_s(self, i): return settle_s(self.stats(i))
    def reach_m(self, i, smg_fire_m=None, smg_min_falloff=None):
        """v59z127: the farthest distance any FIREARM bot i carries can engage at (ranges() maximum per carried weapon; SMG rule of fight.in_range
        when smg_* given) - the weapon in hand can be a pistol for a moment (sim: a WalterP38 holder 'could not reach' 30 m). None = nothing known."""
        it = getattr(self, "items", None); names = set(it.by_index(i).values()) if it is not None else set()
        cur = self.template_of(i)
        if cur: names.add(cur)
        best = None
        c_ = self.__dict__.setdefault("_rm", {}); now_ = time.monotonic()   # s8t506: a weapon's reach is kept REACH_KEEP_S (it was worked out for every man in every loop)
        for n in names:
            k_ = (n, self.view, smg_fire_m, smg_min_falloff); q_ = c_.get(k_)
            if q_ is None or now_ - q_[0] > REACH_KEEP_S or q_[1] is not self.db: q_ = c_[k_] = (now_, self.db, self._reach_of(n, smg_fire_m, smg_min_falloff))
            m = q_[2]
            if m is not None: best = m if best is None or m > best else best
        return best
    def _reach_of(self, n, smg_fire_m, smg_min_falloff):
        """reach_m() for one weapon name"""
        w = self.db.get(n or "")
        if not isinstance(w, dict) or not w.get("velocity"): return None
        r = ranges(model_inputs(w), self.view)
        if r is None: return None
        m = r[1]; f_ = w.get("distToStartLoseDamage")
        if smg_fire_m is not None and f_ and float(f_) >= (smg_min_falloff or 0.0): m = max(m, smg_fire_m)
        return m
    def ranges(self, i, pose=0):
        """(preferred, maximum) for bot i firing from pose 0/1/2, or None while the weapon's stats are unknown (callers keep v12 behaviour)."""
        return ranges(self.stats(i), self.view, pose)
