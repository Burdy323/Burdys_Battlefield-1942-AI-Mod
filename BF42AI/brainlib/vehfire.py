"""s8t495: shots of vehicles and manned guns count as being shot at, and a player's gun points where it points.
USER 2026-12-21: 'Soldiers don't count shots from vehicles as being shot at. / They can't tell where your turret points, so they act as if it points
at them.' FACTS [V round 16:03 FH Alpenfestung, log + replay replay_20261221-160337]: the DLL's shot recorder ('shots', perception.last_shot) hears
the fire key of a soldier's body. The player in a vehicle was never in it: ~150 rounds from the Puma 16:21:26-16:22:41 at men 41-89 m away and ~250
from the Cromwell to 16:29 raised no alarm (on foot he raised dozens). Bot crews are in it, but count within DANGER_M 80 m and when the driver's row
faces the man: 251 of 956 alarms named a man in a vehicle. The rounds passed within 8 m of an enemy on foot in 722 spells (one per man and 4 s) -
608 of them from more than 80 m. The 'rounds' recorder (DLL v79) names owner, muzzle and direction of EVERY round.
RULES [D] (switch vehfire):
 (1) a round of a man who sits in a vehicle or gun (no aircraft: they have their own rules) that passes within MISS_M of an enemy on foot, up to
     RANGE_M, straight fire only (lobbed shells steeper than LOB do not pass anybody): he is being shot at from there for perception.DANGER_SHOT_S;
 (2) the player's own rounds from a vehicle also set last_shot (muzzle flash through foliage, the gun he crews, his seat in a gunship);
 (3) the cone rule 'human fires toward us' reads the heading of his gun while he sits in a vehicle (DLL v107c 'S' row), and only within the
     distance of the rule for bots: farther out (1) decides."""
import math, time
from . import switches as _sw
_f = lambda n: _sw.flag(n, True)
ON, GUNDIR_ON = _f("vehfire"), _f("gundir")
MISS_M, RANGE_M, NEAR_M, VERT_M, LOB, G_MAX, V_MIN = 8.0, 300.0, 3.0, 6.0, 0.25, 14.2, 40.0
SAME_S, SPELL_S, LOG_N = 0.12, 4.0, 60   # one test per shooter in SAME_S; a new spell after SPELL_S of quiet


def seated(b): return b is not None and (b.get("kind") == 1 or b.get("veh") not in (None, "0x00000000", "0"))


def passes(px, py, pz, vx, vy, vz, x, y, z):
    """a round from p with velocity v and a man standing at (x, y, z): metres to the shooter, or None when it goes by farther off than MISS_M"""
    h = math.hypot(vx, vz)
    if h < V_MIN or vy / h > LOB: return None
    ax, az = x - px, z - pz; al = (ax * vx + az * vz) / h
    if not NEAR_M < al <= RANGE_M or abs(ax * vz - az * vx) / h > MISS_M: return None
    line = py + al * vy / h; c = y + 0.8   # its gravity is not known here (0 .. the game's 14.2): the man's height lies between the straight line and the full fall
    return al if line - 0.5 * G_MAX * (al / h) ** 2 - VERT_M <= c <= line + VERT_M else None


# s8t498 NESTPRIO. FACTS [V FH Foy server round 12-22 04:11-04:22, and four more on 12-21 with 245-344 : 26-114 dead]: one MG 42 at the windmill, manned by the same man for ten minutes, fired 2270 rounds and hit 107 Allied soldiers 90-250 m off;
# mounted machine guns made 145 of the 223 hits on them, rifle against rifle was even (0.28 : 0.26 hits a minute on foot). Nobody knocked the gun out: a soldier aims at the NEAREST enemy he sees, and in a fight he looks only for
# enemies clearly nearer than his man. RULE [D]: the man behind a machine-gun nest (vehicles.mg_nest) that fired in the last NEST_FIRE_S is looked at first and counts NEST_PRIO_M nearer in the choice of target (perception.pick), never nearer than
# NEST_FREE_M - whoever stands closer goes first - and only for a man whose weapon reaches him. Counters nest_look, pick_nest. Switch nestprio
try:
    from . import switches as _sw98p; NESTPRIO_ON = _sw98p.flag("nestprio", True)
except Exception: NESTPRIO_ON = True
NEST_FIRE_S, NEST_PRIO_M, NEST_FREE_M = 6.0, 60.0, 25.0
def _mg_nest(v):
    from .vehicles import mg_nest   # not at import: vehicles is the bigger module
    return mg_nest(v)


class VehFire:
    def __init__(self, ctx, hits, perc, vehs=None):
        self.ctx, self.hits, self.perc, self.vehs = ctx, hits, perc, vehs
        self.at = {}   # soldier -> (time, shooter key, metres, name of the vehicle)
        self._t = {}; self._sp = {}
        self.nests = {}   # s8t498 NESTPRIO: man behind a machine-gun nest -> (time of his last round, team)

    def shooter(self, r):
        """-> (key as perception knows it, team) of the round's owner when he sits in a vehicle or gun, else (None, None)"""
        e = r.get("bot"); bots = self.ctx.bots
        if e is not None:
            return (e, self.perc._team(e)) if seated(bots.get(e)) else (None, None)
        own = r.get("own")
        if own is None: return None, None
        if self.hits.is_local_human(own): return ("H", self.perc._team("H")) if self.in_vehicle() else (None, None)
        k = 1000 + (own & 255)   # core.PERSON_ROW0: another human player
        return (k, bots[k].get("team")) if seated(bots.get(k)) else (None, None)

    def in_vehicle(self):
        """the player sits in a vehicle or gun"""
        return bool(getattr(self.ctx, "human_gun", None)) or self.crewed("H") is not None

    def crewed(self, e):
        for v in list(getattr(self.vehs, "v", {}).values()):
            if e in (v.get("crew") or ()) or e in (v.get("pcrew") or ()): return v
        return None

    def on_round(self, r, proj=None):
        if not ON: return
        e, t = self.shooter(r)
        if e is None: return
        now = r["t"]; self.ctx.inc("vehfire_rounds")
        if e == "H":
            if now - self.perc.last_shot.get(e, -1e9) > 3.0: self.perc.__dict__.setdefault("_shot0", {})[e] = now
            self.perc.last_shot[e] = max(now, self.perc.last_shot.get(e, -1e9)); self.ctx.inc("vehfire_human"); self.check(r)
        if now - self._t.get(e, -1e9) < SAME_S: return
        self._t[e] = now
        if self.perc._air(e): self.ctx.inc("vehfire_air"); return
        if t not in (1, 2): t = r.get("team")
        if t not in (1, 2): return
        (px, py, pz), (vx, vy, vz) = r["pos"], r["vel"]; nm = None
        if NESTPRIO_ON:
            v = self.crewed(e)
            if v is not None and _mg_nest(v): self.nests[e] = (now, t); self.ctx.inc("nest_rounds")
        for i, b in self.ctx.bots.items():
            if b.get("kind") != 2 or b.get("person") or b.get("x") is None or seated(b): continue
            d = passes(px, py, pz, vx, vy, vz, b["x"], b["y"], b["z"])
            if d is None or self.perc._team(i) in (None, t): continue
            if nm is None: v = self.crewed(e); nm = (v or {}).get("name") or "gun"
            self.at[i] = (now, e, d, nm); self.ctx.inc("vehfire_near")
            if now - self._sp.get(i, -1e9) > SPELL_S:
                self.ctx.inc("vehfire_spell"); self.ctx.inc("vehfire_spell_human" if e == "H" else "vehfire_spell_bot")
                if self.ctx.rn("vehfire_spell") <= LOG_N or (e == "H" and self.ctx.rn("vehfire_spell_human") <= LOG_N):
                    self.ctx.log(f"VEHFIRE bot{i}: a round of {'the human' if e == 'H' else e}'s {nm} goes by from {d:.0f} m")
            self._sp[i] = now

    def check(self, r):
        """the player's round against the heading the DLL gives for his gun: gundir_ok within 10 deg, else gundir_off (a turning turret, a second gun); HUMANGUN lines"""
        g = getattr(self.ctx, "human_gun", None); (vx, vy, vz) = r["vel"]
        if g is None or math.hypot(vx, vz) < V_MIN: self.ctx.inc("gundir_none"); return
        a, c = math.degrees(math.atan2(vx, vz)), math.degrees(math.atan2(g[0], g[2])); o = abs((a - c + 180.0) % 360.0 - 180.0)
        self.ctx.inc("gundir_ok" if o <= 10.0 else "gundir_off")
        if self.ctx.rn("gundir_ok") + self.ctx.rn("gundir_off") <= 20 or (o > 10.0 and self.ctx.rn("gundir_off") <= 20):
            v = self.crewed("H") or {}; h = math.degrees(math.atan2(v.get("fx") or 0.0, v.get("fz") or 0.0)) if v else 999.0
            self.ctx.log(f"HUMANGUN {v.get('name') or '?'}: his round leaves at {a:.0f} deg, the gun's heading reads {c:.0f}, the hull {h:.0f}")

    def nest(self, e, team, now):
        """s8t498 NESTPRIO: e mans an enemy machine-gun nest of 'team' that fired just now"""
        q = self.nests.get(e)
        return NESTPRIO_ON and q is not None and q[1] not in (None, team) and now - q[0] < NEST_FIRE_S

    def of(self, i, now, max_s):
        """what danger() says about it: (metres, reason) or None"""
        q = self.at.get(i) if ON else None
        if q is None or now - q[0] >= max_s: return None
        return q[2], f"{'human' if q[1] == 'H' else q[1]} fires toward us from a {q[3]}"


def human_dir(ctx, vf):
    """-> (heading vector x z the player's shots go, he sits in a vehicle)"""
    hf = getattr(ctx, "human_fwd", None)
    if not ON or vf is None or not vf.in_vehicle(): return hf, False
    g = getattr(ctx, "human_gun", None) if GUNDIR_ON else None
    return ((g[0], g[2]) if g is not None and math.hypot(g[0], g[2]) > 0.05 else hf), True


def player_guns(ctx, v):
    """gundir: the headings (deg) of the guns players hold in vehicle v (DLL v107c: the S row for the player of this PC, field 51-53 of the others' rows)"""
    if not GUNDIR_ON: return []
    gs = [getattr(ctx, "human_gun", None)] if "H" in (v.get("crew") or ()) else []
    gs += [(ctx.bots.get(p) or {}).get("vgun") for p in v.get("pcrew") or ()]
    return [math.degrees(math.atan2(g[0], g[2])) for g in gs if g is not None and math.hypot(g[0], g[2]) > 0.05]
