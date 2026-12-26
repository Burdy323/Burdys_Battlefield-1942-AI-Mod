"""s8t494 ROCKETPLANE / NOLIFT (user round 12-21 16:03 FH Alpenfestung). FACTS [V bf42brain.log, FH komet .con files, vehicles_FH.json]: 15 of 15 Komet take-offs ended 'no ready in 45 s - DLL phase 0
spd 0.0'. The Komet has no engine on the throttle: its rocket is a weapon on AltFire ('kometEngine': 2000 rounds at 20/s = 100 s of thrust by recoil, launch speed 0, no damage). Every pilot sat 45 s
in it, 18 sorties, the line behind it stood too.
ROCKETPLANE (switch rocketplane): a plane whose data has no engine and whose pilot seat has such a weapon flies on it - its slot goes to the DLL as the last fly argument (v107b holds the button while
the throttle wants thrust and counts the seconds), it is no bomb, and with FUEL_LOW_S left the pilot climbs away and jumps: without fuel it is a glider nobody here lands.
NOLIFT (switch nolift): a plane type that never left the ground in NOLIFT_N tries, on any map or mod, is left alone for NOLIFT_S, then tried again."""
try:
    from . import switches as _sw
    ON, NOLIFT_ON = _sw.flag("rocketplane", True), _sw.flag("nolift", True)
except Exception: ON = NOLIFT_ON = True
ALTFIRE = 23
MIN_ROF, MIN_MAG = 5.0, 100.0                              # [D] a motor burns steadily; a bomb rack / rocket rail has few rounds
# JUMP_H was 60 [V server round 18:03:57 bot16]: out at 61 m with 9 s of thrust left; at 27, 24, 20 and 16 m the game had him in the standing pose (anim 1; all 23 jumpers whose chute opened were in a falling
# one), sinking at 18-20 m/s like his plane - most likely he stood on it - no chute, dead. The thrust left takes him up first: more height to come clear of it.
FUEL_LOW_S, JUMP_H, FUEL_END_S = 9.0, 160.0, 1.5            # [D] seconds of thrust left: away and up / height enough to jump at once / jump from any height that opens the chute
CHUTE_H = 25.0
FLY_ARGS = 14                                              # optional fly arguments in front of the slot (bf42ai.c flyCmd)
NOLIFT_N, NOLIFT_S = 3, 600.0


def motor(d):
    """vehicle data d -> dict(slot, name, sec) of the weapon that drives this plane, None for a plane with an engine"""
    if not ON or not d or d.get("category") != "VCAir": return None
    p = d.get("phys")
    if not p or p.get("engines") or p.get("heli") or (p.get("controls") or {}).get("throttle"): return None
    for w in ((d.get("seats") or [{}])[0].get("weapons") or []):
        if w.get("fire_slot") == ALTFIRE and (w.get("velocity") or 0.0) <= 1.0 and (w.get("radius") or 0.0) <= 0.0 and (w.get("rof") or 0.0) >= MIN_ROF and (w.get("mag") or 0.0) >= MIN_MAG:
            return dict(slot=ALTFIRE, name=w.get("name"), sec=float(w["mag"]) / float(w["rof"]))
    return None


def of(air, W):
    """motor() of plane W, kept per type"""
    c = air.__dict__.setdefault("_motor", {}); k = (W.get("name") or "").lower()
    if k not in c:
        try: d = air.crew.data(W)
        except Exception: d = None
        if not d: return None
        c[k] = motor(d)
        if c[k]: air.ctx.log(f"AIRROCKET {W.get('name')}: no engine - flies on {c[k]['name']} (slot {c[k]['slot']}), {c[k]['sec']:.0f} s of thrust")
    return c[k]


def args(extra, m):
    """the optional fly arguments with the motor's slot behind them"""
    q = extra.split(); return " " + " ".join(q + ["0"] * (FLY_ARGS - len(q)) + [str(m["slot"])])


def fuel(air, i, b, W, st, r, h, x, y, z, now):
    """a rocket plane in the air with little thrust left -> True when this tick is dealt with"""
    m = air.motor(W)
    if m is None or not r or r.get("rk") is None or st.get("phase") in ("takeoff", "gunner", "failed", "bail", "burnhome"): return False
    left = m["sec"] - r["rk"]
    if left > FUEL_LOW_S: return False
    if h >= JUMP_H or (left <= FUEL_END_S and h >= CHUTE_H):
        air.ctx.inc("air_rocket_jump"); return air._bail(i, b, W, st, h, x, z, f"rocket fuel used up ({r['rk']:.0f} of {m['sec']:.0f} s)", now)
    import math
    hd = math.radians(r.get("hd") or 0.0); st["why"] = f"rocket fuel for {max(0.0, left):.0f} s: up, then out"
    air.fly(i, st, 2, (x + 600.0 * math.sin(hd), y + 200.0, z + 600.0 * math.cos(hd)), 60.0, 80.0, 15.0, 30.0, now=now); return True


def lifted(air, tpl):
    """a take-off of this type worked"""
    if NOLIFT_ON: air.__dict__.setdefault("_lift", {})[tpl] = 0


def stood(air, st, now):
    """a sortie ended on the ground: no lift-off within the take-off time"""
    if not NOLIFT_ON or st.get("air_t") or st.get("takeoff") is not None: return
    L = air.__dict__.setdefault("_lift", {}); t = st["tpl"]
    if L.get(t) == 0: return                               # this type flies: a blocked runway, not the type
    L[t] = L.get(t, 0) + 1
    if L[t] < NOLIFT_N: return
    air.__dict__.setdefault("_nolift", {})[t] = now + NOLIFT_S; air.ctx.inc("air_nolift")
    air.ctx.log(f"AIRNOLIFT {t}: {L[t]} take-offs, never off the ground - nobody boards one for {NOLIFT_S:.0f} s")


def refuse(air, now):
    """once per loop: the planes of a type that does not fly are refused (crew.refused, as a plane with no clear run)"""
    N = air.__dict__.get("_nolift")
    if not N: return
    for t in [t for t, u in N.items() if u <= now]: del N[t]
    for W in air.veh.v.values():
        u = N.get((W.get("name") or "").lower())
        if u is not None and air.crew.refused.get(W["root"], -1e9) < u: air.crew.refused[W["root"]] = u
