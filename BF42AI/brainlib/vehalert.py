"""s8t494 SOLDIERS AND ENEMY ARMOUR (USER 2026-12-21, FH Alpenfestung: 'I stole a puma and drove up to an enemy point. All of the enemy soldiers then either ran at me or ignored me -
none took any evasive maneuvers (i.e. hide) or used any AT weapons against me').
FACTS [V bf42brain.log 16:21-16:23 + replay 160337, scratchpad p3 puma3.py / atopp.py / creep.py / hidegeo.py]:
 (1) five men stood in UNDERFIRE (a rifle 230 m away) for up to 8 s while the Puma came from 95 to 40 m: the main loop leaves that state's tick before VehFight.decide;
 (2) bot54 (Panzerfaust30, reach 30 m) sat in VCOVER while the Puma passed him at 17 m: VCOVER neither looks for a shot nor looks again whether its spot still hides him;
 (3) 34 of 117 hides went at 0.6-2.6 m/s: the crouch of the fight before was kept on the way to the hiding spot;
 (4) 23 of 92 hiding spots lay nearer the vehicle than the man did; 18 of 50 hides from a moving vehicle had it > 8 m nearer to the spot 8 s later;
 (5) Panzerfaust men: 1563 refusals, all but a few 'range far' (they saw tanks at 80-500 m), 30 s within reach in 37 min, 2 shots, both aimed within 1 deg, one took a Sherman from 100 to
     20 hp; VHUNT asks for a firearm-class launcher (Bazooka): no Axis hunt at all;
 (6) bot21 (the man in the picture, satchel charges) started his run at 36 m '90 deg off its facing' - off the HULL's; the turret pointed at him;
 (7) after 'held cover' a man got up and walked on toward the vehicle 2 s before it was looked at again.
RULES [D], each with its own switch (0 = as before):
 tankalert  a man in UNDERFIRE / HEALGO / SUPPLY / KITGO who sees crewed enemy armour within COVER_M, nearer than what he reacts to (or within ALERT_M), runs decide() at once;
 hiderun    he runs upright to his hiding spot (over RUN_MIN_M);
 vcovfire   in VCOVER he looks every FIRE_LOOK_S whether his AT weapon / charge can be used now;
 rehide     in VCOVER: the vehicle sees his spot again, or has moved REHIDE_MOVE_M while he runs -> the next spot is searched while he goes on (at most REHIDE_N per hide); 'held cover' with
            the vehicle still near -> looked at again after HOLD_COOL_S; defenders get a hiding budget too (DEF_CAP_S, then DEF_PUSH_S);
 hidemove   a hiding spot must also be out of sight of where the vehicle will be in AHEAD_S; the distance counts to both places; no 'ground gained' for a spot nearer to it;
 hidekeep   a finished hiding search still counts when man / vehicle moved KEEP_BOT_M / KEEP_VEH_M since it began (was 2 m / 1 m: lost for moving vehicles, searched again);
 armournear armour within TANKFIRST_M is hidden from even with an enemy soldier in sight, when that one is farther off than INF_NEAR_M;
 fausthunt  men with an AT launcher in the grenade slots (Panzerfaust) stalk known armour within FHUNT_M to a spot inside their reach, on its side / rear; they hide when its gun points at
            them (gun_off) farther out than their reach + FRUSH_M; an armour's own crew does not end a hunt;
 faustreach a launcher may fire at slow armour up to REACH_K x its AI range (velocity 80 m/s: 0.6 s of flight at 45 m);
 huntnopath a hunt that found no way to a firing spot is not started again for HUNT_NOPATH_S (server round 12-21 17:18: bot8 in a room the walking map cannot leave started 9 in a minute, each
            ended his walk to the door); hiding goes on at once (was: no look at vehicles at all for 4 s);
 satgun     a charge run at armour with a turret starts only behind its GUN (ctx.gun_hd: the crews' gun headings), or within SAT_RUSH_M when the gun's heading is not known."""
import math
from . import switches as _sw
from . import vehfire as _vf   # s8t495
_f = lambda n: _sw.flag(n, True)
TANKALERT_ON, HIDERUN_ON, VCOVFIRE_ON, REHIDE_ON, HIDEMOVE_ON, HIDEKEEP_ON = _f("tankalert"), _f("hiderun"), _f("vcovfire"), _f("rehide"), _f("hidemove"), _f("hidekeep")
TANKFIRST_ON, FAUSTHUNT_ON, FAUSTREACH_ON, SATGUN_ON = _f("armournear"), _f("fausthunt"), _f("faustreach"), _f("satgun")
HUNTNOPATH_ON = _f("huntnopath")
HUNT_NOPATH_S = 20.0
ALERT_STATES = ("UNDERFIRE", "HEALGO", "SUPPLY", "KITGO")
ALERT_M, ALERT_CLOSER_M = 60.0, 5.0
RUN_MIN_M, FIRE_LOOK_S = 4.0, 0.25
REHIDE_MOVE_M, REHIDE_N, REHIDE_SEEN_S, HOLD_COOL_S, DEF_CAP_S, DEF_PUSH_S = 12.0, 5, 0.8, 0.3, 40.0, 12.0
AHEAD_S, AHEAD_MIN_V, AHEAD_MAX_M = 2.5, 1.5, 30.0
KEEP_BOT_M, KEEP_VEH_M = 3.0, 6.0
NEARER_M, KEEP_OFF_M, KEEP_OFF_COST = 45.0, 15.0, 20.0
TANKFIRST_M, INF_NEAR_M = 50.0, 25.0
FHUNT_M, FHUNT_MAX_PER, FHUNT_MAX_V, FRUSH_M, AMBUSH_HOLD_S = 90.0, 2, 4.0, 15.0, 1.0
REACH_K, REACH_V = 1.5, 2.0
SAT_RUSH_M, SAT_GUN_DEG, GUN_ON_DEG, GUN_HD_S = 18.0, 45.0, 35.0, 1.0
ARMOUR_VTS = ("VTHeavyTank", "VTLightTank", "VTArmoredCar", "VTTankHunter")
wrap = lambda a: (a + 180.0) % 360.0 - 180.0


def ahead(v):
    """where vehicle v will be in AHEAD_S (x, y, z), None = it stands"""
    if not HIDEMOVE_ON or (v.get("speed") or 0.0) < AHEAD_MIN_V: return None
    dx, dy, dz = ((v.get(k) or 0.0) * AHEAD_S for k in ("vx", "vy", "vz")); L = math.hypot(dx, dz)
    if L < AHEAD_MIN_V * AHEAD_S * 0.5: return None
    f = min(1.0, AHEAD_MAX_M / L); return v["x"] + dx * f, v["y"] + dy * f, v["z"] + dz * f


def kept(ck, b):
    """hidekeep: ck = (x, z, vehicle x, y, z) at the start of the search - still good for bot row b (b['t'] = the vehicle now)?"""
    t = b["t"]; return math.hypot(ck[0] - b["x"], ck[1] - b["z"]) <= KEEP_BOT_M and math.hypot(ck[2] - t[0], ck[4] - t[2]) <= KEEP_VEH_M


def turret_free(data, v):
    """a gun of this vehicle turns all round (seat yaw limits 0 / 0 = none, or over 200 deg)"""
    for s in ((data or {}).get("vehicles") or {}).get((v.get("name") or "").lower(), {}).get("seats") or []:
        y = s.get("yaw") if isinstance(s, dict) else None
        if not y or not any(isinstance(w, dict) and (w.get("velocity") or 0) > 0 for w in s.get("weapons") or []): continue
        lo, hi = y.get("min") or 0.0, y.get("max") or 0.0
        if lo == hi == 0.0 or hi - lo > 200.0: return True
    return False


def gun_off(ctx, data, v, x, z, now):
    # s8t495 GUNDIR: + the guns players hold in it (vehfire.player_guns); of several known guns the one that points nearest
    """deg between vehicle v's gun and the direction to (x, z): the crew's gun heading, else the hull's for a gun fixed in it, None = a turret whose heading is not known (a player's)"""
    g = (ctx.__dict__.get("gun_hd") or {}).get(v.get("root"))
    hs = _vf.player_guns(ctx, v)
    if hs: ctx.inc("gundir_used")
    if g is not None and now - g[0] <= GUN_HD_S: hs.append(g[1])
    elif hs: pass
    elif turret_free(data, v): return None
    else: hs.append(math.degrees(math.atan2(v["fx"], v["fz"])))
    a = math.degrees(math.atan2(x - v["x"], z - v["z"])); return min(abs(wrap(a - h)) for h in hs)


def note_gun(ctx, root, hd, now):
    """crew.turret: the main gun of vehicle root points at hd"""
    ctx.__dict__.setdefault("gun_hd", {})[root] = (now, hd)


def charge_ok(ctx, data, v, b, d, now):
    """satgun: may a man with a charge run at crewed vehicle v from here?"""
    if not SATGUN_ON or d <= SAT_RUSH_M or not turret_free(data, v): return True
    o = gun_off(ctx, data, v, b["x"], b["z"], now)
    return o is not None and o >= SAT_GUN_DEG


def reach(inf, hi, v):
    """faustreach: the far end of launcher inf's range window (hi) against vehicle v"""
    if not FAUSTREACH_ON or not inf or inf.get("cls") != "at_launcher" or not isinstance(v, dict) or (v.get("speed") or 0.0) > REACH_V: return hi
    r = hi * REACH_K; return r if inf.get("reach") is None else max(hi, min(r, inf["reach"]))


def threat_d(pl, b):
    """how far off is what this plan reacts to (m), 1e9 = not known"""
    t = (pl or {}).get("threat"); return math.hypot(t[0] - b["x"], t[2] - b["z"]) if t else 1e9
