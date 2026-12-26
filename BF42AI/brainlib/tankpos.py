"""s8t489 TANKPOS - what the known enemy guns can see, used by our vehicles: routes, firing positions, hiding places

USER 2026-12-21 (FH Alpenfestung, 9.7 min): 'allied tanks just repeatedly drive into the enemy kill zone as it's on a road as opposed to flanking, using cover/terrain, and giving them the
best chance to kill enemy armor. This is most likely why the allies stall on this map.' and 'Half tracks ... don't want to charge in against enemy AT but simultaneously they shouldn't be
abandoning their safe positions to hide behind a tank, exposing themselves in the process.'
FACTS [V bf42brain.log + replay 00:59-01:09]: 12 of 14 lost Allied tanks burned in one patch (1165-1190, 595-690) where the road leaves the bridge, hit from 65-250 m by a Pak40 at (1167,780),
Panthers, StuGs and a Brummbar. All had taken the same road line one at a time with the flag itself as goal ('cmd:cmd' / 'breakout'), and first saw the enemy ~2 s before the hit. [V offline,
the map's own heights] the ground from the bridge to (1185,590) is hidden from those guns; right behind the crest lies an arc of cells from which a tank shows its turret only, west of it a hidden
pocket that leads to their flank. Nobody used either: [V code] the route cost knew only the distance to a gun seen in the last 12 s (120 m), a road is half as dear as open ground, no rule kept
where tanks had died, and the rule 'flank AT guns' looks for VTATGun while Forgotten Hope's guns are VTArtillery.
RULES [D]
 (1) MEMORY: each side remembers the enemy tanks / tank hunters / anti-tank guns its men have seen where they were last seen: MEM_MOVE_S for vehicles, MEM_GUN_S for fixed guns, until dead or empty;
     and for LOSS_S the places where its own armour was destroyed.
 (2) SIGHT MAP: for the place of such a gun a sweep over the map's heights says for every 4 m cell within SHED_R: hidden / only a turret shows / the hull shows. One sweep per loop, kept per place.
 (3) ROUTES (switch exporoute): tank, tank hunter and half-track routes pay per metre in those guns' sight (hull W_HULL, turret W_TURRET, at most W_MAX), round own losses, and - near the enemy -
     along the ways other own vehicles drive right now, so they come from several sides. A route planned before a gun was known is planned again when its way ahead lies in sight.
 (4) FIRING POSITIONS (switch firepos): an attacking tank / tank hunter with such a gun ahead drives to a cell where that gun sees its turret at most, its own gun reaches it (range, depression on
     that slope), preferring the gun's side or rear, a hidden way there, and other bearings than its mates; game rays check the choice (buildings, trees). It fights from there, changes the place after
     a hit, and drives on once nothing is left to shoot at. With no gun known yet it stops the same way for a look at the point it attacks when such a place lies beside its route.
 (5) HALF-TRACKS (switch apcstay): they flee only from guns that can see them, to the nearest hidden cell they can drive to straight, and never drive back to get behind a tank.
Terrain only: buildings count as transparent for (3), so a route may be dearer than it had to be, never cheaper."""
import math
from . import switches as _sw489, ticketdrive as _td496
# s8t506 MOVEDGUN (audit of 15 rounds): 226 firing positions set, 71 reached, 67 dropped 'moved gun - it sees that place now' a median of 5 s after setting off, the next one chosen in the same tick (Tobruk
# 02:43:21-43 PanzerIV bot7: 4 places in 22 s, 90-115 m away). RULE [D] (switch movedgun): after such a drop MG_OFF_S on the way as before, then only places within FN_FREE_M for MG_NEAR_S. 0 = as before
MOVEDGUN_ON, MG_OFF_S, MG_NEAR_S = _sw489.flag("movedgun", True), 8.0, 30.0
GUNGONE_ON, GUNGONE_M = _sw489.flag("gungone", True), 20.0   # s8t506: rule in _hold
FPDROP_ON = _sw489.flag("fpdrop", True)
FIREPOS_ON = _sw489.flag("firepos", True); EXPOROUTE_ON = _sw489.flag("exporoute", True); APCSTAY_ON = _sw489.flag("apcstay", True)
# s8t490 FPWATCH (soak round 12-21 02:33 [V]: five Allied tanks died standing at a place that hid them from the Pak40 - in the open sight of a PantherG their side knew): a place counts every known gun, not only
# the four nearest, and a tank that another known gun can hit there takes another place, else goes out of sight - unless it has that gun in sight and its shell goes through
WATCH_ON = _sw489.flag("fpwatch", True); WATCH_S, WATCH_FAR_M, WATCH_AGAIN_S, WATCH_DMG = 15.0, 500.0, 6.0, 3.0
# s8t490 FPNEAR. FACTS [V six soak rounds, 206 drives to a firing place]: 58 of the 164 places against a TANK lay more than 120 m off (264 m through the enemy's Lumbermill for one Panther): 18-24 % of them were ever reached (after 39-66 s), 23 ended 'it sees that
# place now' because the Panther had driven on, 15 % of the tanks died on the way; places within 120 m were reached twice as often in 14-19 s. Against fixed guns far places work (85 / 70 % reached, 0 dead over 60 m). RULE [D]: against a gun that moves (not seen
# standing for FN_STILL_S) a place lies at most FN_MAX_M away, every metre over FN_FREE_M costs FN_W more, and a tank last seen more than FN_OLD_S ago (and not standing then) is no reason to look for one. Switch fpnear
NEAR_ON = _sw489.flag("fpnear", True); FN_MAX_M, FN_FREE_M, FN_W, FN_STILL_S, FN_STILL_M, FN_OLD_S = 130.0, 60.0, 0.8, 10.0, 6.0, 15.0
# s8t509 FPREACH / FPWADE. FACTS [V nine Amiens rounds, 155 places chosen, 106 drives, scratch fp509.py / fpt509.py / hitd509.py / fpsim509.py]: 11 drives reached the place. Nobody stopped to shoot on the way (guessed in s8t508); 28 ended because the
# gun had lost its crew, 23 in a close tank fight, 22 with 'water', the first moment the tank drove into the ford on its way (229 m to drive, 146 left). And the way was long: a place had to lie within the fog's middle (154 m) of the gun although the
# crews shoot at guns and tanks as far as ENGAGE_M (110 of 390 shells from beyond 160 m, 31 % hits there, 25 % nearer). RULES [D]: (switch fpreach) a place may lie as far from the gun as the crews shoot, capped at the view distance: on the real map
# the same cases need 71 m of driving instead of 130; (switch fpwade) a ford on the way does not end the drive, only a new place is not chosen in the water. 0 = as before
FPREACH_ON, FPWADE_ON = _sw489.flag("fpreach", True), _sw489.flag("fpwade", True)
ON = FIREPOS_ON or EXPOROUTE_ON or APCSTAY_ON
MEM_MOVE_S, MEM_GUN_S, LOSS_S = 45.0, 150.0, 150.0
SHED_R, NRAY, HULL_H, GUN_H = 320.0, 512, 1.2, 2.3          # sweep radius / rays; heights over the ground of a tank's hull (half of it) and of its turret
EYE_TANK, EYE_GUN, APC_H = 2.0, 1.2, 1.8                    # the enemy gun's height: vehicle / fixed gun; a half-track's top
SHED_KEEP_S, SHED_MAX = 90.0, 48
W_HULL, W_TURRET, W_MAX, W_LOSS, LOSS_R0, LOSS_R1 = 2.5, 0.6, 6.0, 2.0, 20.0, 45.0
W_AXIS, AXIS_NEAR_M, Q = 0.8, 280.0, 1.0 / 16.0             # a way another own vehicle drives, counted within AXIS_NEAR_M of a known gun / a loss
REPLAN_M, REPLAN_S, REPLAN_AHEAD_M = 50.0, 8.0, 250.0       # hull metres in sight more than planned -> a new route, at most this often
FP_FAR_M, FP_SPOT_M, FP_MIN_M, FP_BEHIND_M = 340.0, 280.0, 55.0, 60.0   # gun this near -> a firing position; spot at most this far from us; nearest range; farther from our goal than we are: at most
FP_REACH_M, FP_NOSEE_S, FP_QUIET_S, FP_PEEK_S, FP_MAX_S, FP_FIGHT_S = 2.5, 3.5, 12.0, 6.0, 75.0, 120.0
FP_CREEP_M, FP_CREEP_N, FP_OFF_S, FP_OLD_S, FP_TRY_S, FP_SEP_M = 3.0, 4, 25.0, 90.0, 4.0, 18.0
# the last metres count (sim 01:40-01:42 [V offline over the map's heights]: from 13 of 24 places the tank's own shell passed less than 0.2 m over its crest or went into it: the 4 m cells are too coarse,
# and a tank that stopped 5 m short stood too low): own muzzle -> the target's middle must clear the ground by CLR_MIN, best CLR_BEST; the hull must lie HULL_LOW under the enemy gun's line
MUZ_H, AIM_GUN, AIM_TANK, CLR_MIN, CLR_BEST, HULL_LOW, FINE_M = 2.1, 1.0, 1.3, 0.25, 0.55, 0.1, 9.0   # [V round 00:59, launch heights over the ground: M4A1 2.22, M10 2.50, M19 2.21, PantherG 2.25, StuG3G 1.76]
FP_NOHIT_N = 4                                             # [V round 12-21 00:59, 107 tank shells at vehicles / guns: 49 of 61 hits were the first shell, none came after more than 4 misses] so many misses in a row from one place = another place
FP_CHAIN_N, FP_CHAIN_S = 3, 150.0                           # so many places in a row against guns that stay out of sight, then on to the point
PEEK_R, PEEK_MIN_M, PEEK_MAX_M, PEEK_AGAIN_S = 45.0, 100.0, 260.0, 120.0
FP_CLOSE_M = 90.0                                           # enemy armour seen nearer than this: the close fight's own rules
HIDE_R, HIDE_KEEP_S = 170.0, 20.0
# s8t498 HIDEHOLD. FACTS [V Bocage soak 2026-12-22 01:43:23-01:43:54, GOALFLIP lines of six rounds]: three enemy tanks were moving, so the hidden place a M3A1 drove to came into sight of one of
# them every 1-2 s: nine new places in 30 s, one 77 m the other way, and in the second between two searches no place at all - for that second it drove on toward the enemy (GOALFLIP apchide <->
# apc:support / transport: 4-15 a round, on every map). RULE [D] (switch hidehold): on its way to a place that has come into sight it keeps going there until a search finds a better one;
# places away from the old one cost HIDE_TURN_W a metre
HIDEHOLD_ON = _sw489.flag("hidehold", True); HIDE_TURN_W = 0.7
# s8t508 SLOWSHELL. FACT [V vehicles_*.json]: this module took only guns whose shell leaves with GUN_VEL_MIN = 300 m/s for guns. That is Forgotten Hope's data; in BF1942, both expansions and EoD every
# fixed gun fires at 65-150 m/s, in BF1918 81 of 86 at 100-160 (the Ger77er at 100, with 0.3 of the gravity), so there no gun ever had a price for its sight or was answered from a firing position; and
# the Ger77er, which its crew can push at 0.9 m/s, was no fixed gun either. RULE [D] (switch slowshell): a gun counts when it fires flat: 300 m/s; or an anti-tank / coastal gun; or a field gun whose barrel
# goes up to FLAT_UP deg at most and that reaches FLAT_R at 10 deg. Howitzers, mortars and rocket launchers do not. A gun its crew pushes (crew._walks) is a fixed one. Also used by crew.gun_back
SLOWSHELL_ON = _sw489.flag("slowshell", True); FLAT_UP, FLAT_R, FLAT_G = 30.0, 250.0, 14.4
GUN_VT = ("VTATGun", "VTDefGun", "VTArtillery")
def flat_gun(cr, ev):
    """vehicle row ev is a gun that stands on the ground and fires its shells flat"""
    vt, n = ev.get("vtype"), (ev.get("name") or "").lower()
    if vt not in GUN_VT or (vt == "VTArtillery" and ev.get("mobile") and not cr._walks(n)): return False
    c = cr.__dict__.setdefault("_flatg", {})
    if n not in c:
        r = False
        for s_ in cr.data(ev).get("seats") or []:
            up = -float((s_.get("pitch") or {}).get("min") or 0.0)
            for w in s_.get("weapons") or []:
                u = float(w.get("velocity") or 0.0); gm = w.get("gravity_mod"); gm = 1.0 if gm is None else max(0.05, float(gm))
                if w.get("fire_slot") != 8 or (w.get("rof") or 0.0) >= BITE_ROF or u < BITE_VEL or w.get("att_direct") is None: continue
                r = r or u >= GUN_VEL_MIN or vt != "VTArtillery" or (up <= FLAT_UP and u * u * 0.342 / (FLAT_G * gm) >= FLAT_R)
        c[n] = r
    return c[n]
# s8t508 MAPGUNS (USER 2026-12-23: 'Do the tanks' - the French tanks at the crest west of the river on BF1918 Amiens). FACTS [V 15 server rounds, scratch flankval.py]: the 30 French tanks of the
# opening minute drove straight over the crest into the view of 3-4 Ger77er field guns 210-300 m off: they lived 46 s (median), dealt 4 hp of damage on average, 2 s east of the river. No gun had been
# seen yet, so the routes had no price for their sight; the later tanks, whose side knew the guns, went round by the north: 112 s, 17.5 hp, 46 s east of the river. RULE [D] (switch mapguns): a gun
# that is fixed to the ground stands where the map put it, and who plays the map knows the place. Routes (3) count every such gun that lies nearest to a point the enemy holds, or that he mans, from the
# start of the round until it is destroyed or our men sit at it: the MG_NEAR_N nearest to our crewed tanks / half-tracks within MG_FAR_M. Firing positions (4) and all shooting still need it SEEN.
# s8t509 GUNSIDE. FACT [V w560 BF1918 Broodseinde]: 'TANKPOS team 2: 14 fixed enemy guns ...: 6in26cwt (600,820), 6in26cwt (598,840)' - the British base has no flag, the flag nearest to its own two howitzers is the German one of
# Springfield, so British tanks priced and waited for their own guns. RULE [D] (switch gunowner): a gun nobody serves belongs to the owner of the flag its spawner hangs on (Maps/<level>/vehicles.json 'cp'); no such flag: the nearest.
GUNSIDE_ON = _sw489.flag("gunowner", True)


def gun_side(cr, v, own, C):
    """the side (1 / 2 / None) of a fixed gun nobody serves; own = flag -> owner, C = [(x, z, owner)] of the flags"""
    if GUNSIDE_ON:
        D = getattr(cr.veh, "mapd", None) or {}; M = cr.__dict__.setdefault("_gun_cp", {}); r = v["root"]
        if r not in M:
            q = min(((math.hypot(s["pos"][0] - v["x"], s["pos"][2] - v["z"]), str(s["cp"])) for s in (D.get("vehicle_spawns") or []) + (D.get("vehicle_spawns_conquest") or []) if s.get("pos") and s.get("cp")), default=None)
            M[r] = q[1].lower() if q is not None and q[0] <= 8.0 else None
        n = M[r]
        if n is not None:
            t = next((o for k, o in own.items() if str(k).lower() == n), None)
            if t not in (1, 2) and not any(str(k).lower() == n for k in own): t = next((o for k, o in (D.get("cp_team") or {}).items() if str(k).lower() == n), None)   # a base without a flag of its own
            if t in (1, 2): return t
    return min(C, key=lambda c: math.hypot(c[0] - v["x"], c[1] - v["z"]))[2] if C else None


MAPGUNS_ON = _sw489.flag("mapguns", True); MG_NEAR_N, MG_FAR_M, MG_EVERY_S, MG_STAND_M = 16, 900.0, 3.0, 4.0
MOUTH_M = 35.0                                             # nobody waits, hides or takes a firing position this near a bridge's end (sim 01:39:53: a half-track hid at (1206,482), 12 m past the exit)
GUN_VEL_MIN = 300.0; BITE_ROF, BITE_VEL, BITE_HP = 3.0, 80.0, 2.0   # a gun that counts: slower than this a second, a shell faster than this, at least this many hp from a tank's side
FACE_COS, W_NODMG, W_LESSDMG, W_EDGE, APCW_AHEAD_M, APCW_SEEN_M, APCW_MAX_S, APCW_GO_S = 0.6, 200.0, 90.0, 30.0, 70.0, 12.0, 45.0, 40.0
np = None
def _np():
    global np
    if np is None:
        try: import numpy; np = numpy
        except Exception: np = False
    return np or None
# s8t490 HITSTAY. FACT [V 11 server rounds 12-21, scratch hitleave.py]: of the tanks that left their firing place because they were hit there 60 % were dead within 20 s (4-10 s later), with 0.10 shots in the 12 s after:
# the way to the next place starts with a turn on the spot, side to the gun that just hit (bot57 06:30:24 after a 6 hp scratch of a Puma, bot11 05:41:39, bot16 06:30:29). 104 hp of a StuG go with ONE shell of an M4A1: who shoots
# first lives. RULE [D]: after a scratch (< HIT_SCRATCH_HP), or while a known gun / tank its shell can hurt has it in sight (then the tank has that one in sight too), it stays and shoots; it leaves when nobody it could hurt sees it
# - somebody it does not know of hit it. Four shells without effect (FP_NOHIT_N) still end it. Switch hitstay
HITSTAY_ON = _sw489.flag("hitstay", True); HIT_SCRATCH_HP, HIT_STAY_S = 12.0, 12.0   # [D]; HIT_STAY_S: no 'another gun sees it there' move meanwhile (fpwatch)
def hd_of(dx, dz): return math.degrees(math.atan2(dx, dz))
def wrap(a): return (a + 180.0) % 360.0 - 180.0


class Heights:
    """the vehicle map's heights as an array + the sweep (2)"""
    def __init__(self, vn, n):
        self.n = n; self.vn = vn; self.w, self.h, self.c = vn.w, vn.h, float(vn.c)
        self.H = n.asarray(vn.hgt, dtype=n.float32).reshape(self.h, self.w)
        ns = int(SHED_R // self.c); a = n.arange(NRAY, dtype=n.float32) * (2.0 * math.pi / NRAY); d = n.arange(1, ns + 1, dtype=n.float32)
        self.rx, self.rz, self.rd = n.sin(a)[:, None] * d[None, :], n.cos(a)[:, None] * d[None, :], d * self.c   # in cells
        g = n.arange(-ns, ns + 1); dx, dz = n.meshgrid(g, g); q = n.hypot(dx, dz).astype(n.float32); self.ns = ns
        self.ir = (n.rint(n.arctan2(dx, dz) * (NRAY / (2.0 * math.pi))).astype(n.int32)) % NRAY
        self.jd = n.clip(n.ceil(q).astype(n.int32) - 2, -1, ns - 1); self.qd = n.maximum(q, 0.5) * self.c; self.inside = q <= ns
        gz_, gx_ = n.gradient(self.H, self.c); self.gx, self.gz = gx_, gz_
    def at(self, x, z):
        """vn.height for arrays"""
        n = self.n; u = n.clip((x - self.vn.x0) / self.c - 0.5, 0.0, self.w - 1.001); v = n.clip((z - self.vn.z0) / self.c - 0.5, 0.0, self.h - 1.001); i, j = u.astype(n.int32), v.astype(n.int32); a, b = u - i, v - j; H = self.H
        return (H[j, i] * (1 - a) + H[j, i + 1] * a) * (1 - b) + (H[j + 1, i] * (1 - a) + H[j + 1, i + 1] * a) * b
    def clear(self, x, z, up, gx, gz, gy):
        """arrays x, z: how far the line from 'up' m over the ground there to (gx, gy, gz) stays above the ground at least (m; negative = it runs into it); not the first 2 and the last 5 m"""
        n = self.n; x, z = n.atleast_1d(x).astype(n.float64), n.atleast_1d(z).astype(n.float64); y = self.at(x, z) + up; D = n.maximum(n.hypot(gx - x, gz - z), 8.0)
        f = (2.0 + (D[:, None] - 7.0) * (n.arange(64) / 63.0)[None, :]) / D[:, None]
        return (y[:, None] + (gy - y)[:, None] * f - self.at(x[:, None] + (gx - x)[:, None] * f, z[:, None] + (gz - z)[:, None] * f)).min(axis=1)
    def shed(self, x, z, eye):
        """gun 'eye' m over the ground at (x, z) -> (first column, first row, array of 0 hidden / 1 a turret shows / 2 the hull shows; cells off the map 0)"""
        n = self.n; vn = self.vn; i0, j0 = int((x - vn.x0) // self.c), int((z - vn.z0) // self.c); i0 = min(max(i0, 0), self.w - 1); j0 = min(max(j0, 0), self.h - 1); H = self.H
        e = float(H[j0, i0]) + eye; fx = n.clip(self.rx + i0, 0, self.w - 1.001); fz = n.clip(self.rz + j0, 0, self.h - 1.001)
        ix, iz = fx.astype(n.int32), fz.astype(n.int32); ux, uz = fx - ix, fz - iz
        hh = (H[iz, ix] * (1 - ux) + H[iz, ix + 1] * ux) * (1 - uz) + (H[iz + 1, ix] * (1 - ux) + H[iz + 1, ix + 1] * ux) * uz
        hor = n.maximum.accumulate((hh - e) / self.rd[None, :], axis=1)
        hor = n.concatenate([hor, n.full((NRAY, 1), -9.0, dtype=hor.dtype)], axis=1)   # index -1: nothing in between
        a, b = j0 - self.ns, i0 - self.ns; m = 2 * self.ns + 1
        r0, r1, c0, c1 = max(a, 0), min(a + m, self.h), max(b, 0), min(b + m, self.w)
        s = (slice(r0 - a, r1 - a), slice(c0 - b, c1 - b)); L = hor[self.ir[s], self.jd[s]]; hc = H[r0:r1, c0:c1]; q = self.qd[s]
        out = ((hc + GUN_H - e) / q >= L).astype(n.uint8); out += ((hc + HULL_H - e) / q >= L); out[~self.inside[s]] = 0
        return c0, r0, out


class TankPos:
    def __init__(self, crew):
        self.cr = crew; self.ctx = crew.ctx; self.mem = {1: {}, 2: {}}; self.loss = {1: [], 2: []}; self.sheds = {}; self.hts = None; self.live = {}; self.plc = {1: {}, 2: {}}; self.stood = {}; self.t_plc = -1e9   # MAPGUNS
        from .artyprep import ArtyPrep; self.prep = ArtyPrep(self)   # s8t509
        self.t_mem = 0.0; self.t_pick = 0.0; self.emap = {}; self.old = {}; self.nlog = 0; self._lab = None; self.names = {}; self.miss = {}; self.muz = {}
    # ------------------------------------------------------------------ (1) memory
    def _log(self, s, n=160):
        if self.nlog < n: self.nlog += 1; self.ctx.log(s)
    def heights(self):
        vn = self.cr.vn; n = _np()
        if vn is None or n is None or not getattr(vn, "hgt", None): return None
        if self.hts is None or self.hts.vn is not vn: self.hts = Heights(vn, n); self.sheds = {}; self.emap = {}; self._lab = None
        return self.hts
    def bite(self, gun, victim):
        """hp one round of vehicle type 'gun' takes from the side of vehicle type 'victim' (its heavy weapons; no machine guns)"""
        k_ = ((gun or "").lower(), (victim or "").lower()); c = self.__dict__.setdefault("_bite", {})
        if k_ not in c:
            r = 0.0
            for s_ in (self.cr.vdata.get(k_[0]) or {}).get("seats") or []:
                for w in s_.get("weapons") or []:
                    if w.get("fire_slot") == 8 and (w.get("rof") or 0.0) < BITE_ROF and (w.get("velocity") or 0.0) >= BITE_VEL and w.get("att_direct") is not None: r = max(r, self.cr.face_dmg(w["att_direct"], victim, "side"))
            c[k_] = r
        return c[k_]
    def kind(self, ev, t):
        """'tank' / 'gun' for an enemy vehicle row that hurts one of team t's tanks, 'car' for one only a half-track fears, None = no matter"""
        vt = ev.get("vtype"); fixed = vt in ("VTATGun", "VTDefGun") or (vt == "VTArtillery" and (not ev.get("mobile") or (SLOWSHELL_ON and self.cr._walks((ev.get("name") or "").lower())))); r = self.cr.role(ev)
        if not fixed and r not in ("tank", "td"): return None
        if fixed and SLOWSHELL_ON:
            if not flat_gun(self.cr, ev): return None   # s8t508
        elif fixed and not any(w.get("fire_slot") == 8 and (w.get("velocity") or 0.0) >= GUN_VEL_MIN for s_ in (self.cr.data(ev).get("seats") or []) for w in s_.get("weapons") or []): return None   # howitzers, flak without a flat shell
        if any(self.bite(ev.get("name"), n) >= BITE_HP for n in self.names.get(t) or ()): return "gun" if fixed else "tank"
        return None if fixed else "car"
    def tick(self, now):
        """once per loop: the memories (2 times a second), one sweep"""
        if not ON or self.heights() is None: return
        cr = self.cr; V = cr.veh.v
        if now - self.t_mem >= 0.5:
            self.t_mem = now; self.names = {1: set(), 2: set()}
            for v in V.values():
                if cr.role(v) in ("tank", "td") and (v.get("crew") or v.get("pcrew")) and cr.veh.vteam(v) in (1, 2): self.names[cr.veh.vteam(v)].add(v.get("name"))
            for t in (1, 2):
                M = self.mem[t]
                for r, k in (cr.veh.known.get(t) or {}).items():
                    ev = V.get(r)
                    if not ev or not (ev.get("crew") or ev.get("pcrew")) or not cr.veh.alive(ev) or cr.veh.vteam(ev) != 3 - t: continue
                    kd = self.kind(ev, t)
                    if kd is None: continue
                    o = M.get(r)
                    if o is not None and kd != "car": o["kind"] = kd   # (which of ours are out changes)
                    if o is None: self.ctx.inc("tankpos_threat"); o = M[r] = dict(root=r, kind=kd, name=ev.get("name"), t0=now)
                    if o.get("t") != k[0]:
                        o.update(t=k[0], x=ev["x"] if now - k[0] < 1.0 else k[1], z=ev["z"] if now - k[0] < 1.0 else k[3], fx=ev.get("fx") or 0.0, fz=ev.get("fz") if ev.get("fz") is not None else 1.0)
                        a = o.get("an")   # FPNEAR: since when it stands where it stands
                        if a is None or math.hypot(o["x"] - a[0], o["z"] - a[1]) > FN_STILL_M: o["an"] = (o["x"], o["z"], k[0])
                for r in [r for r, o in M.items() if now - o["t"] > (MEM_GUN_S if o["kind"] == "gun" else MEM_MOVE_S) or r not in V or not cr.veh.alive(V[r])
                          or (now - o["t"] < 2.0 and not (V[r].get("crew") or V[r].get("pcrew")))]: del M[r]
                self.loss[t] = [q for q in self.loss[t] if now - q[2] < LOSS_S]
            for r, v in V.items():   # own armour destroyed: where
                al = cr.veh.alive(v); o = self.live.get(r)
                if al and (v.get("crew") or v.get("pcrew")) and cr.role(v) in ("tank", "td", "apc"): self.live[r] = (now, cr.veh.vteam(v))
                elif not al and o is not None:
                    del self.live[r]
                    if now - o[0] < 8.0 and o[1] in (1, 2):
                        self.loss[o[1]].append((v["x"], v["z"], now)); self.ctx.inc("tankpos_loss")
                        self._log(f"TANKPOS team {o[1]} lost {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}) - {sum(1 for q in self.loss[o[1]] if math.hypot(q[0] - v['x'], q[1] - v['z']) < LOSS_R1)} there lately, routes keep away")
            for r in [r for r, o in self.live.items() if r not in V or now - o[0] > 30.0]: del self.live[r]
            if len(self.sheds) > SHED_MAX or any(now - q[0] > SHED_KEEP_S for q in self.sheds.values()):
                for k in sorted(self.sheds, key=lambda k: self.sheds[k][0])[:max(0, len(self.sheds) - SHED_MAX)] + [k for k, q in self.sheds.items() if now - q[0] > SHED_KEEP_S]: self.sheds.pop(k, None)
        if MAPGUNS_ON and EXPOROUTE_ON and now - self.t_plc >= MG_EVERY_S: self.placed(now)
        for t in (1, 2):   # one sweep per loop
            for o in list(self.mem[t].values()) + list(self.plc[t].values()):
                if self._key(o) not in self.sheds: self._sweep(o["x"], o["z"], EYE_GUN if o["kind"] == "gun" else EYE_TANK, now); return
    def _key(self, o): return self._k(o["x"], o["z"], EYE_GUN if o["kind"] == "gun" else EYE_TANK)
    def _k(self, x, z, eye): c = self.hts.c if self.hts is not None else 4.0; return int(x // c), int(z // c), eye
    def _sweep(self, x, z, eye, now):
        k = self._k(x, z, eye); q = self.sheds.get(k)
        if q is None: self.ctx.inc("tankpos_sweeps"); q = self.sheds[k] = [now, self.hts.shed(x, z, eye)]
        q[0] = now; return q[1]
    def sight(self, o, now, make=False):
        """the sweep of remembered gun o, None while it is not made yet"""
        q = self.sheds.get(self._key(o))
        if q is None: return self._sweep(o["x"], o["z"], EYE_GUN if o["kind"] == "gun" else EYE_TANK, now) if make else None
        q[0] = now; return q[1]
    def state(self, s, x, z):
        """0 hidden / 1 turret / 2 hull at (x, z) in sweep s"""
        vn = self.cr.vn; i, j = int((x - vn.x0) // vn.c) - s[0], int((z - vn.z0) // vn.c) - s[1]
        return int(s[2][j, i]) if 0 <= j < s[2].shape[0] and 0 <= i < s[2].shape[1] else 0
    def moves(self, o):
        """FPNEAR: a remembered tank that was not seen standing at one place for FN_STILL_S"""
        return NEAR_ON and o["kind"] == "tank" and (o.get("an") is None or o.get("t", 0.0) - o["an"][2] < FN_STILL_S)
    def threats(self, t, now, kinds=("tank", "gun")): return [o for o in self.mem.get(t, {}).values() if o["kind"] in kinds]
    def placed(self, now):
        """s8t508 MAPGUNS: the fixed guns either side has to reckon with, seen or not"""
        self.t_plc = now; cr = self.cr; V = cr.veh.v; own = cr.cps.owner if cr.cps is not None else {}; C = [(c[0], c[1], own.get(n_)) for n_, c in (cr.cp_list() or {}).items()]; old = self.plc; self.plc = {1: {}, 2: {}}; G = []
        for r in [r for r in self.stood if r not in V]: del self.stood[r]
        for r, ev in V.items():
            if ev.get("vtype") not in GUN_VT or not cr.veh.alive(ev): continue
            p = self.stood.setdefault(r, (ev["x"], ev["z"]))
            if math.hypot(ev["x"] - p[0], ev["z"] - p[1]) <= MG_STAND_M: G.append((r, ev, p))   # one that was moved is no fixed gun any more
        if not G: return
        for t in (1, 2):
            mine = [(v["x"], v["z"]) for v in V.values() if (v.get("crew") or v.get("pcrew")) and cr.veh.vteam(v) == t and cr.role(v) in ("tank", "td", "apc")]; L = []
            if not mine or not self.names.get(t): continue
            for r, ev, p in G:
                if ev.get("crew") or ev.get("pcrew"): foe = cr.veh.vteam(ev) == 3 - t
                else: foe = gun_side(cr, ev, own, C) == 3 - t   # s8t509 GUNSIDE
                d = min(math.hypot(p[0] - a, p[1] - b) for a, b in mine)
                if foe and d <= MG_FAR_M and self.kind(ev, t) == "gun": L.append((d, r, ev, p))
            L.sort(key=lambda q: q[0])
            for d, r, ev, p in L[:MG_NEAR_N]:
                o = self.plc[t][r] = old[t].get(r) or dict(root=r, kind="gun", name=ev.get("name"), t0=now, t=now, x=p[0], z=p[1], fx=ev.get("fx") or 0.0, fz=ev.get("fz") if ev.get("fz") is not None else 1.0, placed=True); o["t"] = now
            n_ = len(self.plc[t])
            if n_ and not old[t]: self.ctx.inc("tankpos_mapguns"); self._log(f"TANKPOS team {t}: {n_} fixed enemy guns of this map count for its routes from now on: " + ", ".join(f"{o['name']} ({o['x']:.0f},{o['z']:.0f})" for o in list(self.plc[t].values())[:8]))
    def watchers(self, t, now):
        """the guns the routes reckon with: those our men saw + the fixed ones (MAPGUNS)"""
        T = self.threats(t, now); M = self.mem.get(t, {}); return T + [o for r, o in self.plc.get(t, {}).items() if r not in M]
    # ------------------------------------------------------------------ (3) routes
    def cost_map(self, t, now):
        """team t's price per metre (x 16) of every cell as bytes, None = nothing known"""
        T = self.watchers(t, now); L = self.loss[t]
        if not T and not L: return None
        c = self.emap.get(t); key = (tuple(sorted(self._key(o) for o in T if self._key(o) in self.sheds)), len(L), L[-1][2] if L else 0.0, int(now // 20.0))
        if c is not None and c[0] == key: return c[1]
        n = np; h = self.hts; A = n.zeros((h.h, h.w), dtype=n.float32); vn = self.cr.vn
        for o in T:
            s = self.sight(o, now)
            if s is None: continue
            q = s[2]; A[s[1]:s[1] + q.shape[0], s[0]:s[0] + q.shape[1]] += n.array((0.0, W_TURRET, W_HULL), dtype=n.float32)[q]
        n.minimum(A, W_MAX, out=A)
        for x, z, tl in L:
            r = int(LOSS_R1 // h.c) + 1; i0, j0 = int((x - vn.x0) // h.c), int((z - vn.z0) // h.c); a0, a1, b0, b1 = max(j0 - r, 0), min(j0 + r + 1, h.h), max(i0 - r, 0), min(i0 + r + 1, h.w)
            if a0 >= a1 or b0 >= b1: continue
            zz, xx = n.mgrid[a0:a1, b0:b1]; d = n.hypot(vn.x0 + (xx + 0.5) * h.c - x, vn.z0 + (zz + 0.5) * h.c - z)
            A[a0:a1, b0:b1] += W_LOSS * (1.0 - 0.6 * (now - tl) / LOSS_S) * n.clip((LOSS_R1 - d) / (LOSS_R1 - LOSS_R0), 0.0, 1.0)
        B = n.clip(A / Q, 0, 255).astype(n.uint8).tobytes(); self.emap[t] = (key, B); self.ctx.inc("tankpos_maps"); return B
    def wrap(self, ex, v, t, role, now):
        """rule (3): cost function ex of a route search for vehicle v -> the same + the sight prices"""
        if not EXPOROUTE_ON or role not in ("tank", "td", "apc") or ex is None or not hasattr(ex, "d") or self.heights() is None: return ex
        B = self.cost_map(t, now)
        if B is None: return ex
        near = [(o["x"], o["z"]) for o in self.watchers(t, now)] + [(q[0], q[1]) for q in self.loss[t]]; A = None; vn = self.cr.vn; w = vn.w; add = int(W_AXIS * (1.0 + 1.5 * _td496.stale(self.ctx)) / Q)   # s8t496 STALEMATE: spread wider
        for r, ov in self.cr.veh.v.items():   # the ways of the others
            if r == v["root"] or not (ov.get("crew") or ov.get("pcrew")): continue
            p = (self.cr.vs.get(r) or {}).get("path")
            if not p or self.cr.veh.vteam(ov) != t or self.cr.role(ov) not in ("tank", "td", "apc"): continue
            px, pz = ov["x"], ov["z"]; seen = set()
            for qx, qz in ((q[0], q[1]) for q in p[:30]):
                m = max(1, int(math.hypot(qx - px, qz - pz) // vn.c))
                for s in range(m):
                    x, z = px + (qx - px) * s / m, pz + (qz - pz) * s / m
                    if not any(abs(x - a) < AXIS_NEAR_M and abs(z - b) < AXIS_NEAR_M for a, b in near): continue
                    k = vn.k(x, z)
                    if k is not None: seen.update((k, k + 1, k - 1, k + w, k - w))
                px, pz = qx, qz
            if seen:
                if A is None: A = bytearray(B)
                for k in seen:
                    if 0 <= k < len(A): A[k] = min(255, A[k] + add)
        if A is not None: B = bytes(A); self.ctx.inc("tankpos_axis")
        def f(k):
            e = ex(k); return None if e is None else e + B[k] * Q
        f.d = ("expo", B, Q, ex.d); self.ctx.inc("tankpos_routes"); return f
    def hull_m(self, t, pts, x, z, now, far=REPLAN_AHEAD_M):
        """metres of the way (x, z) -> pts within the next 'far' m on which a known gun sees the hull"""
        S = [s for s in (self.sight(o, now) for o in self.watchers(t, now)) if s is not None]; out = L = 0.0
        if not S: return 0.0
        for p in pts:
            d = math.hypot(p[0] - x, p[1] - z); m = max(1, int(d // 4.0))
            for i in range(m):
                q = (x + (p[0] - x) * (i + 0.5) / m, z + (p[1] - z) * (i + 0.5) / m)
                if any(self.state(s, *q) == 2 for s in S): out += d / m
                L += d / m
                if L > far: return out
            x, z = p[0], p[1]
        return out
    def replan(self, v, st, t, role, now):
        """rule (3): the way ahead has come into a gun's sight since it was planned -> True"""
        if not EXPOROUTE_ON or role not in ("tank", "td", "apc") or not st.get("path") or st.get("job") is not None or self.hts is None or now - st.get("ex_chk", -1e9) < 1.0: return False
        st["ex_chk"] = now; p = st["path"]; m = self.hull_m(t, p, v["x"], v["z"], now); k = st.get("goal"); o = st.get("ex_m")
        if o is None or o[0] != k or m < o[1]: o = st["ex_m"] = [k, m, o[2] if o is not None else -1e9]   # best so far on this goal
        if m - o[1] < REPLAN_M or now - o[2] < REPLAN_S or st.get("narrow"): return False
        if self.at_bridge(v["x"], v["z"]): self.ctx.inc("tankpos_bridge_noplan"); return False   # over the bridge first (a precaution: a new route cannot leave the deck; NOT the cause of the slow crossings in the sim - h1 replanned there and took 21 s, c3 did not and took 78 s)
        try:
            if self.cr._deck_out(v, v["x"], v["z"]) is not None: return False
        except Exception: pass
        o[1] = m; o[2] = now; self.ctx.inc("tankpos_replan"); self._log(f"TANKPOS {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}): {m:.0f} m of its way ahead lie in the sight of a known gun - new route"); return True
    # ------------------------------------------------------------------ (4) firing positions
    def _open(self):
        vn = self.cr.vn; return np.frombuffer(bytes(vn.grid), dtype=np.uint8).reshape(vn.h, vn.w) == 0
    def _part(self, x, z):
        """(part map, this place's part) of the vehicle map, or (None, 0)"""
        vn = self.cr.vn; lab = vn._parts()
        if lab is None: return None, 0
        k = vn.start_cell(x, z); return (lab.reshape(vn.h, vn.w), int(lab[k])) if k is not None else (None, 0)
    def _attack(self, v, st, t, role, now):
        """the point this vehicle attacks (name, (x, z, radius)), None = it defends / no point"""
        cr = self.cr; own = cr.cps.owner if cr.cps is not None else {}; cg = st.get("cmd_goal")
        if cg is not None:
            for n_, c in (cr.cp_list() or {}).items():
                if own.get(n_) == t and math.hypot(c[0] - cg[0], c[1] - cg[1]) < 60.0: return None
        n_, cp = cr.objective(t, v, role, now)
        return None if cp is None or own.get(n_) == t else (n_, cp)
    def _pitch_ok(self, v, slope, el):
        pl = (self.cr.seats(v) or [{}])[0].get("pitch") or {}; lo, hi = -(pl.get("max") if pl.get("max") else 8.0) + 1.0, -(pl.get("min") if pl.get("min") else -15.0) - 1.0
        return (el - slope >= lo) & (el - slope <= hi)
    def muzzle(self, v, y):
        """crew: the driver's main gun fires at height y -> the muzzle's height over the ground for this type (a standing vehicle)"""
        if self.hts is None or abs(v.get("speed") or 0.0) > 0.5 or y is None: return
        h = y - self.cr.vn.height(v["x"], v["z"])
        if 1.0 < h < 3.5: q = self.muz.setdefault((v.get("name") or "").lower(), []); q.append(h); del q[:-9]
    def muz_h(self, v):
        q = self.muz.get((v.get("name") or "").lower()); return sorted(q)[len(q) // 2] if q and len(q) >= 3 else MUZ_H
    def lines(self, v, x, z, o, need=False):
        """arrays x, z -> (own shell's clearance over the ground to o's middle, the enemy gun's line to our hull: its clearance; < 0 = the hull is hidden)"""
        gy = float(self.hts.at(np.float64(o["x"]), np.float64(o["z"]))); eye = o.get("eye") or (EYE_GUN if o["kind"] == "gun" else EYE_TANK)
        m = self.hts.clear(x, z, self.muz_h(v), o["x"], o["z"], gy + (AIM_GUN if o["kind"] == "gun" else AIM_TANK))
        if not need: return m, self.hts.clear(x, z, HULL_H, o["x"], o["z"], gy + eye)
        h = np.full(m.shape, 9.0); u = np.nonzero(m >= CLR_MIN)[0]   # (the second line only where the first is good)
        if len(u): h[u] = self.hts.clear(x[u], z[u], HULL_H, o["x"], o["z"], gy + eye)
        return m, h
    def fine(self, v, x, z, o):
        """from (x, z) along the line to gun o: the nearest place within FINE_M with a clear shot and the hull hidden -> metres (> 0 = toward the gun), None = none"""
        D = math.hypot(o["x"] - x, o["z"] - z)
        if D < 20.0: return None
        s = np.arange(-FINE_M, FINE_M + 0.1, 0.5); ux, uz = (o["x"] - x) / D, (o["z"] - z) / D; m, h = self.lines(v, x + ux * s, z + uz * s, o); ok = (m >= CLR_MIN) & (h <= -HULL_LOW)
        for i in np.nonzero(ok)[0]:
            if not self.cr.vn.fine_open(x + ux * float(s[i]), z + uz * float(s[i])): ok[i] = False
        if not ok.any(): return None
        if ok[np.abs(s) < 0.01].any(): return 0.0
        q = np.abs(s) + 3.0 * np.abs(m - CLR_BEST) + 99.0 * ~ok; return float(s[int(q.argmin())])
    def pick(self, v, st, t, T, goal, now, peek=False):
        """the 8 best firing positions of v against the guns T -> [(score, x, z, gun)]"""
        n = np; h = self.hts; vn = self.cr.vn; x, z = v["x"], v["z"]; opn = self._open(); lab, me = self._part(x, z); out = []
        mates = [(ov["x"], ov["z"], (self.cr.vs.get(r) or {}).get("fp")) for r, ov in self.cr.veh.v.items()
                 if r != v["root"] and (ov.get("crew") or ov.get("pcrew")) and self.cr.veh.alive(ov) and self.cr.veh.vteam(ov) == t and self.cr.role(ov) in ("tank", "td")]
        taken = [(m[2]["spot"] if m[2] else (m[0], m[1])) for m in mates]; old = [q for q in st.get("fp_old") or () if now - q[2] < FP_OLD_S]
        rng = min(260.0, self.reach_m()); S = {id(o): self._sweep(o["x"], o["z"], o.get("eye") or (EYE_GUN if o["kind"] == "gun" else EYE_TANK), now) for o in T}
        W = [(o, self.sight(o, now)) for o in self.threats(t, now) if all(o is not q for q in T) and math.hypot(o["x"] - x, o["z"] - z) < WATCH_FAR_M] if WATCH_ON else []   # the other known guns (their sweep is there or not)
        W = [q for q in W if q[1] is not None]; S.update((id(o), q) for o, q in W); ALL = list(T) + [o for o, q in W]
        dg0 = math.hypot(goal[0] - x, goal[1] - z); att = self.cr.main_att(v.get("name")); shown = any(self.state(s, x, z) == 2 for s in S.values()); vx, vz = v.get("fx") or 0.0, v.get("fz") if v.get("fz") is not None else 1.0
        for o in T:
            c0, r0, q = S[id(o)]; H = h.H[r0:r0 + q.shape[0], c0:c0 + q.shape[1]]; ok = (q == 1) & opn[r0:r0 + q.shape[0], c0:c0 + q.shape[1]]
            if lab is not None and me: ok &= lab[r0:r0 + q.shape[0], c0:c0 + q.shape[1]] == me
            jj, ii = n.nonzero(ok)
            if not len(jj): continue
            cx, cz = vn.x0 + (ii + c0 + 0.5) * h.c, vn.z0 + (jj + r0 + 0.5) * h.c; d = n.hypot(cx - o["x"], cz - o["z"]); ds = n.hypot(cx - x, cz - z); dg = n.hypot(cx - goal[0], cz - goal[1])
            m = (d >= FP_MIN_M) & (d <= rng) & (ds <= FP_SPOT_M) & ((dg <= dg0 + FP_BEHIND_M) | (ds < 40.0))
            mv_ = self.moves(o)
            if mv_: m &= ds <= (FN_FREE_M if now - st.get("fp_mg", -1e9) < MG_NEAR_S else FN_MAX_M)   # s8t506 MOVEDGUN
            for ax, az in taken: m &= n.hypot(cx - ax, cz - az) > FP_SEP_M
            for e in self.mouths(): m &= n.hypot(cx - e[0], cz - e[1]) >= MOUTH_M
            for q_ in old: m &= n.hypot(cx - q_[0], cz - q_[1]) > 25.0
            hy = H[jj, ii]; ex, ez = (o["x"] - cx) / d, (o["z"] - cz) / d; oy = float(h.H[min(max(int((o["z"] - vn.z0) // h.c), 0), h.h - 1), min(max(int((o["x"] - vn.x0) // h.c), 0), h.w - 1)]) + 1.2
            slope = n.degrees(n.arctan(h.gx[jj + r0, ii + c0] * ex + h.gz[jj + r0, ii + c0] * ez)); el = n.degrees(n.arctan2(oy - hy - GUN_H, d)); m &= self._pitch_ok(v, slope, el)
            u = n.nonzero(m)[0]
            if not len(u): continue
            jj, ii = jj[u], ii[u]; cx, cz, d, ds, ex, ez = cx[u], cz[u], d[u], ds[u], ex[u], ez[u]; sc = ds * (2.0 if shown else 1.0) + 0.5 * n.maximum(0.0, d - 180.0) + n.maximum(0.0, 90.0 - d) + 0.7 * n.maximum(0.0, dg[u] - dg0)
            if mv_: sc = sc + FN_W * n.maximum(0.0, ds - FN_FREE_M)
            nb = sum((q[n.clip(jj + b_, 0, q.shape[0] - 1), n.clip(ii + a_, 0, q.shape[1] - 1)] == 2).astype(n.float32) for a_, b_ in ((1, 0), (-1, 0), (0, 1), (0, -1))); sc = sc + W_EDGE * nb   # a stop a few metres off must not show the hull
            tn = ((cx - x) * vx + (cz - z) * vz) / (n.maximum(ds, 1.0) * (math.hypot(vx, vz) or 1.0)); sc = sc + (25.0 if shown else 10.0) * ((tn < 0.3) & ~((tn < -0.7) & (ds < 45.0)))   # turning takes time, a short way back does not
            if not peek:   # the gun's front / side / rear
                fn = math.hypot(o["fx"], o["fz"]) or 1.0; fc = -(ex * o["fx"] + ez * o["fz"]) / fn; fd = [self.cr.face_dmg(att, o.get("name"), k_) if att is not None else 1.0 for k_ in ("front", "side", "rear")] if o["kind"] == "tank" else [1.0] * 3; mx = max(fd) or 1.0
                pf = [W_NODMG if q_ <= 0.0 else W_LESSDMG * (1.0 - min(1.0, 2.0 * q_ / mx)) for q_ in fd]   # a face our shell does not go through is no target
                sc = sc + n.where(fc > FACE_COS, pf[0], n.where(fc < -FACE_COS, pf[2] - 40.0, pf[1] - 30.0))
            for ax, az in taken:   # other bearings than the mates that see it
                if math.hypot(ax - o["x"], az - o["z"]) < 300.0:
                    bx, bz = o["x"] - ax, o["z"] - az; bn = math.hypot(bx, bz) or 1.0; sc = sc + 35.0 * ((ex * bx + ez * bz) / bn > 0.9)
            for p in ALL:
                if p is o: continue
                s2 = S[id(p)]; a, b = ((cx - vn.x0) // h.c).astype(int) - s2[0], ((cz - vn.z0) // h.c).astype(int) - s2[1]; w = (a >= 0) & (b >= 0) & (a < s2[2].shape[1]) & (b < s2[2].shape[0])
                sc = sc + n.array((0.0, 10.0, 120.0))[n.where(w, s2[2][n.clip(b, 0, s2[2].shape[0] - 1), n.clip(a, 0, s2[2].shape[1] - 1)], 0)]
            for lx, lz, tl in self.loss[t]: sc = sc + 60.0 * (n.hypot(cx - lx, cz - lz) < 22.0) * (1.0 - (now - tl) / LOSS_S)
            u = n.argsort(sc)[:100]; cx, cz, sc, ex, ez = cx[u], cz[u], sc[u], ex[u], ez[u]   # the exact lines, also a little before / behind the cell's middle
            sb = n.array((0.0, 1.5, -1.5)); fx_, fz_ = (cx[:, None] + ex[:, None] * sb).ravel(), (cz[:, None] + ez[:, None] * sb).ravel(); mc, hc = self.lines(v, fx_, fz_, o, True)
            q_ = n.where((mc >= CLR_MIN) & (hc <= -HULL_LOW), 40.0 * n.abs(mc - CLR_BEST), 1e6).reshape(-1, 3); b_ = q_.argmin(axis=1); r_ = n.arange(len(u)); q_ = q_[r_, b_]; g_ = q_ < 1e5
            if not g_.any(): continue
            cx, cz, sc = fx_.reshape(-1, 3)[r_, b_][g_], fz_.reshape(-1, 3)[r_, b_][g_], (sc + q_)[g_]
            u = n.argsort(sc)[:60]   # the way there: metres in sight on the straight line
            cx, cz, sc = cx[u], cz[u], sc[u]; f = (n.arange(24) + 0.5) / 24.0; wx, wz = x + (cx - x)[:, None] * f, z + (cz - z)[:, None] * f; ex_ = n.zeros(len(cx))
            for p in ALL:
                s2 = S[id(p)]; a, b = ((wx - vn.x0) // h.c).astype(int) - s2[0], ((wz - vn.z0) // h.c).astype(int) - s2[1]; w = (a >= 0) & (b >= 0) & (a < s2[2].shape[1]) & (b < s2[2].shape[0])
                ex_ = n.maximum(ex_, (n.where(w, s2[2][n.clip(b, 0, s2[2].shape[0] - 1), n.clip(a, 0, s2[2].shape[1] - 1)], 0) == 2).mean(axis=1))
            sc = sc + 1.5 * ex_ * n.hypot(cx - x, cz - z)
            for i in n.argsort(sc)[:12]: out.append((float(sc[i]), float(cx[i]), float(cz[i]), o))
        out.sort(key=lambda q: q[0]); res = []
        for q in out:
            if any(math.hypot(q[1] - p[1], q[2] - p[2]) < 9.0 for p in res) or not self.cr.spot_ok(q[1], q[2]): continue
            res.append(q)
            if len(res) >= 8: break
        return res
    def range_m(self):
        """how far a crew sees / shoots on this map"""
        from . import perception as pm
        return min(260.0, (pm.VEH_FOG_M or pm.VIEW_M or 260.0)) - 6.0
    def reach_m(self):
        """s8t509 FPREACH: how far a tank crew shoots at guns and tanks on this map (crew.ENGAGE_M, capped at the view distance)"""
        from . import perception as pm
        return max(self.range_m(), pm.view_cap(260.0) - 6.0) if FPREACH_ON else self.range_m()
    def _ask(self, i, st, C, now):
        """game rays for the choices C: hull hidden and gun sees (buildings, trees) - answered some loops later"""
        vn = self.cr.vn; req = {}; Ls = []
        for m, (sc, x, z, o) in enumerate(C):
            hy = vn.height(x, z); ty = vn.height(o["x"], o["z"]) + (1.2 if o["kind"] != "tank" else 1.6); L2 = 0.0
            for key, yy in (("h", HULL_H), ("g", MUZ_H)):
                dx, dy, dz = o["x"] - x, ty - hy - yy, o["z"] - z; L2 = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0; f = max(L2 - 4.0, 0.5) / L2; req[f"{key}{m}"] = (i, (x, hy + yy, z), (dx * f, dy * f, dz * f))
            Ls.append(L2 - 4.0)
        st["fpj"] = dict(gm=self.ctx.ray_submit(req), t=now, C=C, L=Ls); self.ctx.inc("rays", len(req)); self.ctx.inc("tankpos_jobs")
    def _answer(self, st, now):
        """-> the first choice the rays confirm, None = none, False = not answered yet"""
        j = st["fpj"]
        if not (self.ctx.ray_ready(j["gm"]) or now - j["t"] > 1.0): return False
        from .core import BODY_VT
        rr = self.ctx.ray_take(j["gm"]); st["fpj"] = None; second = None
        for m, c in enumerate(j["C"]):
            h, g = rr.get(f"h{m}"), rr.get(f"g{m}")
            if h is None or g is None: continue
            if not (g[0] == 0 or g[1] >= j["L"][m] - 3.0): continue
            if h[0] != 0 and (len(h) < 3 or h[2] != BODY_VT): return c
            if second is None: second = c   # the gun reaches it, the hull shows a little (the map's cells are 4 m wide)
        return second
    def _set(self, i, v, st, c, peek, name, now):
        sc, x, z, o = c; st["fp"] = dict(spot=(x, z), gun=o.get("root"), gx=o["x"], gz=o["z"], name=name, t0=now, at=None, act=now, creep=0, peek=peek, d0=math.hypot(x - v["x"], z - v["z"]))
        self.ctx.inc("firepos_peek" if peek else "firepos_set")
        self._log(f"FIREPOS bot{i} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}) -> ({x:.0f},{z:.0f}) {math.hypot(x - v['x'], z - v['z']):.0f} m, hull hidden from {name} at ({o['x']:.0f},{o['z']:.0f}) {math.hypot(o['x'] - x, o['z'] - z):.0f} m" + (" - a look first" if peek else ""))
    def _end(self, i, v, st, why, now, off=FP_OFF_S):
        f = st.pop("fp", None); st["fp_off"] = now + off; st["fpj"] = None; self.ctx.inc("firepos_end_" + why.split()[0])
        if FPDROP_ON and st.get("gc") is not None and st.get("gc_src") == "firepos" and not st.get("narrow"): st.pop("gc"); self.ctx.inc("firepos_goal_drop")   # s8t506 FPDROP (rule at crew.FPDROP_ON)
        if f is not None:
            if f["at"] is not None: st["fp_old"] = [q for q in st.get("fp_old") or () if now - q[2] < FP_OLD_S][-4:] + [(f["spot"][0], f["spot"][1], now)]
            self._log(f"FIREPOS bot{i} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}) leaves ({f['spot'][0]:.0f},{f['spot'][1]:.0f}): {why}, {now - f['t0']:.0f} s")
        return None
    def mission(self, i, v, st, t, now, role, tgt):
        """rule (4) -> (goal, halt) or None = the other rules"""
        r = self._mission(i, v, st, t, now, role, tgt)
        if r is None and st.get("fp") is None and now - st.get("fp_move", -1e9) < 1.5: st["gsrc"] = "firepos"; return None, True   # hit there: the next place is being looked for
        return r
    def _mission(self, i, v, st, t, now, role, tgt):
        if not FIREPOS_ON or role not in ("tank", "td") or self.hts is None: return None
        x, z = v["x"], v["z"]; f = st.get("fp"); seen = tgt is not None and bool(tgt.get("seen")); arm = seen and bool(tgt.get("armour"))
        if self.cr.veh_wet(v):
            if f is None: return None
            if not FPWADE_ON or f["at"] is not None: return self._end(i, v, st, "water", now)
            self.ctx.inc("firepos_wade")   # s8t509 FPWADE
        att = st.get("fp_at")
        if att is None or now - att[0] > 1.5: att = st["fp_at"] = (now, self._attack(v, st, t, role, now))
        if att[1] is None: return self._end(i, v, st, "defends", now, 5.0) if f is not None else None
        T = [o for o in self.threats(t, now) if math.hypot(o["x"] - x, o["z"] - z) < FP_FAR_M]
        if f is not None: return self._hold(i, v, st, f, T, t, now, role, tgt, seen, arm, att[1])
        if self.at_bridge(x, z): st["fpj"] = None; return None   # over the bridge first: no new goal in its mouth
        if arm and math.hypot(tgt["x"] - x, tgt["z"] - z) < FP_CLOSE_M: return None
        if st.get("fpj"):
            c = self._answer(st, now)
            if c is not False: st.pop("fp_move", None)
            if c is False: return None
            if c is None: st["fp_try"] = now; self.ctx.inc("firepos_noray"); self._log(f"FIREPOS bot{i} {v.get('name')} at ({x:.0f},{z:.0f}): none of the chosen places passed the sight rays", 90); return None
            self._set(i, v, st, c, st["fp_pk"], c[3].get("name"), now); return self._hold(i, v, st, st["fp"], T, t, now, role, tgt, seen, arm, att[1])
        if now - st.get("fp_try", -1e9) < FP_TRY_S or now - self.t_pick < 0.3: return None
        T = [o for o in T if now >= st.get("fp_off", 0.0) or o["t0"] > st.get("fp_off", 0.0) - FP_OFF_S]   # just left one: only a new gun counts
        T = [o for o in T if not (self.moves(o) and now - o.get("t", now) > FN_OLD_S)]   # FPNEAR: it is somewhere else by now
        pk = False
        if not T:
            if self.threats(t, now): return None
            n_, cp = att[1]; dc = math.hypot(cp[0] - x, cp[1] - z); p = st.get("path")
            if _td496.haste(self.ctx, t) >= 0.5: self.ctx.inc("tdrive_nopeek"); return None   # s8t496 HASTE
            if not p or not PEEK_MIN_M < dc < PEEK_MAX_M + 80.0 or now - (st.get("fp_pkd") or {}).get(n_, -1e9) < PEEK_AGAIN_S or now < st.get("fp_off", 0.0): return None
            T = [dict(kind="cp", eye=EYE_TANK, root=None, name=n_, x=cp[0], z=cp[1], fx=0.0, fz=1.0)]; pk = True
        st["fp_try"] = self.t_pick = now; T = sorted(T, key=lambda o: math.hypot(o["x"] - x, o["z"] - z))[:4]; C = self.pick(v, st, t, T, att[1][1], now, pk)
        if pk:   # only a place beside its way
            q = [(x, z)] + [(a[0], a[1]) for a in st["path"][:20]]
            C = [c for c in C if math.hypot(c[1] - x, c[2] - z) < 140.0 and min(_seg(c[1], c[2], q[k], q[k + 1]) for k in range(len(q) - 1)) < PEEK_R]
            st.setdefault("fp_pkd", {})[att[1][0]] = now if C else now - PEEK_AGAIN_S + 6.0
        if not C:
            self.ctx.inc("firepos_none")
            if not pk: self._log(f"FIREPOS bot{i} {v.get('name')} at ({x:.0f},{z:.0f}): no place against {[o['name'] for o in T]}", 90)
            return None
        st["fp_pk"] = pk; self._ask(i, st, C, now); return None
    def shot(self, i, hit):
        """crew.shot_check: a main-gun shell of driver i at a vehicle / gun hurt it or not"""
        self.miss[i] = 0 if hit else self.miss.get(i, 0) + 1
    def _hold(self, i, v, st, f, T, t, now, role, tgt, seen, arm, att):
        x, z = v["x"], v["z"]; d = math.hypot(f["spot"][0] - x, f["spot"][1] - z); gun = self.mem[t].get(f["gun"]) if f["gun"] is not None else None
        if not f["peek"] and gun is None and not T: return self._end(i, v, st, "clear - no known gun left", now, 5.0)
        if gun is not None: f["gx"], f["gz"] = gun["x"], gun["z"]
        hb = hd_of(f["gx"] - x, f["gz"] - z)
        if seen: hb = hd_of(tgt["x"] - x, tgt["z"] - z) if arm else hb
        if f["at"] is None:
            if self.cr.goal_bad(st, f["spot"], now): return self._end(i, v, st, "noroute to it", now, 6.0)
            if now - f["t0"] > 25.0 + f["d0"] / 2.0: return self._end(i, v, st, "late - not reached", now)
            if arm and math.hypot(tgt["x"] - x, tgt["z"] - z) < FP_CLOSE_M and d > 30.0: return self._end(i, v, st, "close enemy armour", now, 10.0)
            # s8t506 GUNGONE. FACT [V audit, 10 logs, 89 places reached]: in 33 the ground stood between the tank and the gun on arrival, the gun had driven on; 16 ended 'quiet' after 349 s in all (g527 03:40:01: the Tiger 90 m further). RULE [D]
            # (switch gungone): the drive ends also when the gun moved GUNGONE_M since the choice and cannot be hit from that place any more
            if gun is not None: f.setdefault("g0", (gun["x"], gun["z"]))
            if GUNGONE_ON and gun is not None and now - f["t0"] > 4.0 and math.hypot(gun["x"] - f["g0"][0], gun["z"] - f["g0"][1]) > GUNGONE_M and self.state(self.sight(gun, now, True), *f["spot"]) == 0 and not self.at_bridge(x, z):
                self.ctx.inc("firepos_gun_gone")
                if MOVEDGUN_ON: st["fp_mg"] = now
                return self._end(i, v, st, "gun gone - out of sight from there", now, MG_OFF_S if MOVEDGUN_ON else 0.0)
            if gun is not None and self.state(self.sight(gun, now, True), *f["spot"]) == 2 and now - f["t0"] > 4.0 and not self.at_bridge(x, z):
                if MOVEDGUN_ON: st["fp_mg"] = now
                return self._end(i, v, st, "moved gun - it sees that place now", now, MG_OFF_S if MOVEDGUN_ON else 0.0)
            if d > FP_REACH_M and not (d < 9.0 and (v.get("speed") or 0.0) < 0.4 and now - f["t0"] > 3.0 and not st.get("job")): self.ctx.inc("firepos_drive"); st["gsrc"] = "firepos"; return f["spot"], False
            f["at"] = f["act"] = now; f["pos"] = (x, z); self.miss[i] = 0; self.ctx.inc("firepos_at"); self._log(f"FIREPOS bot{i} {v.get('name')} in position at ({x:.0f},{z:.0f}) after {now - f['t0']:.0f} s, {f['name']} {math.hypot(f['gx'] - x, f['gz'] - z):.0f} m")
        self.ctx.inc("firepos_ticks"); fire = now - st.get("main_t", -1e9) < 6.0
        if seen or fire: f["act"] = now; f["saw"] = True
        hit = self.cr._hull_dmg(v, now); hp_, f["hp"] = f.get("hp"), v.get("hp")
        if HITSTAY_ON and hit > f["at"] and now - hit < 3.0 and not f["peek"] and hit > f.get("hit_t", 0.0):   # each hit is weighed once
            f["hit_t"] = hit; f["hit_ok"] = None; loss = hp_ - f["hp"] if hp_ is not None and f["hp"] is not None and hp_ > f["hp"] else 99.0   # (99 = not known)
            o = next((o for o in self.watched(v, x, z, t, now) if self.hurts(v, o, x, z) >= WATCH_DMG), None)
            if loss < HIT_SCRATCH_HP or o is not None:
                f["hit_ok"] = hit; f["act"] = now; f["w_off"] = max(f.get("w_off", 0.0), now + HIT_STAY_S); self.ctx.inc("firepos_hit_stay"); self._log(f"FIREPOS bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) hit there (-{loss:.0f} hp, {f['hp'] or 0:.0f} left): stays, " + (f"{o['name']} {math.hypot(o['x'] - x, o['z'] - z):.0f} m in its sight" if o is not None else "a scratch"))
        if hit > f["at"] and now - hit < 3.0 and not f["peek"] and f.get("hit_ok") != hit:   # hit here: another place
            self.ctx.inc("firepos_hit"); self._end(i, v, st, "hit there - another place", now, 0.0); st["fp_try"] = -1e9; st["fp_move"] = now; st["gsrc"] = "firepos"; return None, True
        if WATCH_ON and not f["peek"] and f.get("cg") is None:   # another known gun sees the hull here
            if now >= f.get("w_t", 0.0): f["w_t"] = now + 0.5; f["w"] = self.watched(v, x, z, t, now, f["gun"])
            w = f.get("w")
            if w:
                o = w[0]; self.ctx.inc("firepos_watched"); duel = arm and tgt.get("key") == o["root"] and self.hurts(v, o, x, z) >= WATCH_DMG; hb = hd_of(o["x"] - x, o["z"] - z)
                if duel: self.ctx.inc("firepos_watch_duel")
                elif not f.get("alt") and now >= f.get("w_off", 0.0): f["alt"] = f"{o['name']} sees it there"; f["w_off"] = now + WATCH_AGAIN_S; f["watch"] = True; self.ctx.inc("firepos_watch_leave")
        if self.miss.get(i, 0) >= FP_NOHIT_N and not f["peek"]:   # its shells do nothing from here (an embrasure, a wall the map does not know)
            self.miss[i] = 0; self.ctx.inc("firepos_nohit"); f["alt"] = "no hit from there"
        hu_ = 1.0 - 0.6 * _td496.haste(self.ctx, t)   # s8t496 HASTE: a bleeding team's tank waits less
        if now - f["at"] > (FP_FIGHT_S if seen else FP_MAX_S) * hu_: return self._end(i, v, st, "long enough", now)
        if now - f["act"] > (FP_PEEK_S if f["peek"] else FP_QUIET_S) * hu_:
            if f["peek"] or gun is None: return self._end(i, v, st, "quiet - drives on", now)
            f["act"] = now; f["alt"] = "quiet"   # the gun is still there, only out of sight: another place against it, not on into its sight
        if f.get("alt"):   # another place - but the cover here is given up only for a better one (sim 01:49:07: an M10 left its place, found no other and drove out into the open)
            c_ = st.setdefault("fp_n", [0, now])
            if now - c_[1] > FP_CHAIN_S: c_[0], c_[1] = 0, now
            if c_[0] >= FP_CHAIN_N and not f.get("watch"): return self._end(i, v, st, f["alt"] + " - drives on", now)
            if st.get("fpj"):
                c = self._answer(st, now)
                if c is None:
                    if f.pop("watch", None) and self._cover(i, v, st, f, t, now): return st["fp"]["spot"], False
                    f["alt"] = None; self.ctx.inc("firepos_alt_none")
                elif c is not False:
                    self._end(i, v, st, f["alt"] + " - another place", now, 0.0); c_[0] += 1; c_[1] = now; self._set(i, v, st, c, False, c[3].get("name"), now); st["gsrc"] = "firepos"; return st["fp"]["spot"], False
            elif now - self.t_pick >= 0.3:
                self.t_pick = now; keep = st.get("fp_old"); st["fp_old"] = list(keep or ()) + [(f["spot"][0], f["spot"][1], now)]
                C = self.pick(v, st, t, sorted(T, key=lambda o: math.hypot(o["x"] - x, o["z"] - z))[:4], att[1], now) if T else []; st["fp_old"] = keep
                if C: self._ask(i, st, C, now)
                else:
                    if f.pop("watch", None) and self._cover(i, v, st, f, t, now): return st["fp"]["spot"], False
                    f["alt"] = None; self.ctx.inc("firepos_alt_none")
        if gun is not None and f.get("adj", 0) < 3 and f.get("cg") is None and now >= f.get("adj_t", 0.0):   # not where it should stand: the hull shows or the own shell would go into the crest - the metre or two that are missing
            s = self.fine(v, x, z, gun); f["adj_t"] = now + 2.0
            if s is not None and abs(s) >= 1.0:
                D = math.hypot(gun["x"] - x, gun["z"] - z); f["cg"] = (x + (gun["x"] - x) / D * (s + math.copysign(0.5, s)), z + (gun["z"] - z) / D * (s + math.copysign(0.5, s))); f["ct"] = now; f["fine"] = True; f["adj"] = f.get("adj", 0) + 1; self.ctx.inc("firepos_adjust")
        if not f.get("saw") and f.get("cg") is None and f["creep"] < FP_CREEP_N and now - max(f["at"], f.get("ct", 0.0)) > FP_NOSEE_S:   # nothing in sight: a little farther up
            b = math.radians(hd_of(f["gx"] - x, f["gz"] - z)); q = (x + math.sin(b) * FP_CREEP_M, z + math.cos(b) * FP_CREEP_M); f["creep"] += 1; f["ct"] = now
            s = self.sight(gun, now, True) if gun is not None else None
            if self.cr.vn.fine_open(*q) and (s is None or self.state(s, *q) < 2): f["cg"] = q; self.ctx.inc("firepos_creep")
        if f.get("cg") is not None:
            if math.hypot(f["cg"][0] - x, f["cg"][1] - z) > 1.0 and now - f["ct"] < 4.0 and (not seen or f.get("fine")): st["gsrc"] = "firepos"; return f["cg"], False
            f["cg"] = None; f["fine"] = False; f["adj_t"] = now + 1.0
        st["face_hd"] = hb; st["face_armour"] = True; st["gsrc"] = "firepos"; return None, True
    def watched(self, v, x, z, t, now, skip=None):
        """the known guns / tanks whose shell reaches the hull at (x, z) over the terrain, the nearest first (gun 'skip' left out)"""
        out = []; R1, R2 = self.range_m() + 10.0, self.reach_m() + 10.0   # s8t509: a fixed gun's crew takes vehicles up to the fog's middle (gunner.py), a tank's farther
        for o in self.threats(t, now):
            d = math.hypot(o["x"] - x, o["z"] - z)
            if o["root"] == skip or not 5.0 < d < (R2 if o["kind"] == "tank" else R1) or (o["kind"] == "tank" and now - o["t"] > WATCH_S) or self.bite(o["name"], v.get("name")) < BITE_HP: continue
            gy = float(self.hts.at(np.float64(o["x"]), np.float64(o["z"]))) + (EYE_GUN if o["kind"] == "gun" else EYE_TANK)
            if float(np.min(self.hts.clear(np.array([x]), np.array([z]), HULL_H, o["x"], o["z"], gy))) > 0.1: out.append((d, o))
        return [o for d, o in sorted(out, key=lambda q: q[0])]
    def hurts(self, v, o, x, z):
        """damage factor of v's shell on the face gun o shows to (x, z)"""
        att = self.cr.main_att(v.get("name"))
        if att is None: return 0.0
        if o["kind"] != "tank": return 99.0
        L = math.hypot(x - o["x"], z - o["z"]) or 1.0; n = math.hypot(o["fx"], o["fz"]) or 1.0; c = ((x - o["x"]) * o["fx"] + (z - o["z"]) * o["fz"]) / (L * n)
        return self.cr.face_dmg(att, o["name"], "front" if c > FACE_COS else "rear" if c < -FACE_COS else "side")
    def _cover(self, i, v, st, f, t, now):
        """no other firing position: out of the sight of every known gun -> True: st['fp'] is that place"""
        h = self.hide(v, st, t, now)
        if h is None: return False
        self._end(i, v, st, f.get("alt") or "seen there", now, 0.0); st["fp"] = dict(spot=(h[0], h[1]), gun=f["gun"], gx=f["gx"], gz=f["gz"], name=f["name"], t0=now, at=None, act=now, creep=FP_CREEP_N, peek=False, d0=math.hypot(h[0] - v["x"], h[1] - v["z"]), adj=3)
        st["gsrc"] = "firepos"; self.ctx.inc("firepos_cover"); self._log(f"FIREPOS bot{i} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}) goes out of sight to ({h[0]:.0f},{h[1]:.0f})"); return True
    # ------------------------------------------------------------------ (5) half-tracks
    def sees(self, o, x, z, now, y=APC_H):
        """can gun / vehicle row o see a half-track at (x, z)? (terrain only, True when unknown; kept 0.4 s)"""
        vn = self.cr.vn; C = self.__dict__.setdefault("_sees", {}); k = (o.get("root"), int(x // 2), int(z // 2)); q = C.get(k)
        if q is not None and now - q[0] < 0.4: return q[1]
        if len(C) > 300: C.clear()
        r = True if vn is None else self._los(o, x, z, y); C[k] = (now, r); return r
    def _los(self, o, x, z, y):
        vn = self.cr.vn; eye = EYE_TANK if o.get("mobile", True) else EYE_GUN
        return vn.terrain_los((o["x"], o["z"]), vn.height(o["x"], o["z"]) + eye, (x, z), vn.height(x, z) + y)
    def mouths(self): return [e for d in getattr(self.cr.vn, "vdecks", None) or [] for e in d["ends"]] + list(getattr(self.cr.vn, "dkm", None) or ())   # s8t495 VUNDER (4): + bridges the tank map has as a lane
    def at_mouth(self, x, z, r=MOUTH_M): return any(math.hypot(x - e[0], z - e[1]) < r for e in self.mouths())
    def at_bridge(self, x, z): return self.at_mouth(x, z) or self.cr.vn.k(x, z) in (self.cr.vn.vd or {})
    def _feared(self, t, now): return [o for o in self.mem.get(t, {}).values()]
    def seen_at(self, t, x, z, now): return any(self.state(s, x, z) >= 1 for s in (self.sight(o, now) for o in self._feared(t, now)) if s is not None)
    def apc_short(self, v, st, t, now):
        """rule (5): a half-track in cover whose way ahead comes into a known gun's sight -> True: it stops here (at most APCW_MAX_S, then drives on for APCW_GO_S)"""
        if not APCSTAY_ON or self.hts is None or not st.get("path") or now < st.get("apcw_go", 0.0): return False
        c = st.get("apcw_c")
        if c is None or now - c[0] > 0.5:
            x, z = v["x"], v["z"]; r = False; S = [s for s in (self.sight(o, now) for o in self._feared(t, now)) if s is not None]; lb = getattr(getattr(self.cr, "vdrv", None), "lb", None)
            if self.cr.vn.k(x, z) in (self.cr.vn.vd or {}) or self.at_mouth(x, z) or (lb is not None and lb.near(x, z, 12.0)): S = []   # not on a bridge, at its end, in a lane: on out of it first
            if S and not any(self.state(s, x, z) for s in S):
                L = m = 0.0; px, pz = x, z
                for p in st["path"]:
                    d = math.hypot(p[0] - px, p[1] - pz); k = max(1, int(d // 4.0))
                    for i in range(k):
                        q = (px + (p[0] - px) * (i + 0.5) / k, pz + (p[1] - pz) * (i + 0.5) / k); L += d / k
                        if L > APCW_AHEAD_M: break
                        if any(self.state(s, *q) for s in S): m += d / k
                    px, pz = p[0], p[1]
                    if L > APCW_AHEAD_M or m >= APCW_SEEN_M: break
                r = m >= APCW_SEEN_M
            c = st["apcw_c"] = (now, r)
        if not c[1]: return False
        if now - st.get("apcw_l", -1e9) > 5.0: st["apcw_t"] = now; self.ctx.inc("apc_short"); self._log(f"APCSHORT {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}): the way ahead comes into a known gun's sight - stops in cover")
        st["apcw_l"] = now
        if now - st["apcw_t"] > APCW_MAX_S: st["apcw_go"] = now + APCW_GO_S; self.ctx.inc("apc_short_go"); return False
        return True
    def hide(self, v, st, t, now, cp=None):
        """the nearest cell no known gun sees, straight to drive to (so never back over a bridge), not in a lane -> (x, z) or None"""
        if not APCSTAY_ON or self.hts is None or self.cr.vn is None: return None
        x, z = v["x"], v["z"]; T = self._feared(t, now); fx, fz = v.get("fx") or 0.0, v.get("fz") if v.get("fz") is not None else 1.0
        h_ = st.get("hide"); old = None
        if h_ is not None and now - h_[2] < HIDE_KEEP_S and not self.cr.goal_bad(st, h_, now):
            if not self.seen_at(t, h_[0], h_[1], now): return h_[0], h_[1]
            if HIDEHOLD_ON and math.hypot(h_[0] - x, h_[1] - z) > 6.0: old = (h_[0], h_[1])   # s8t498 HIDEHOLD: still on his way there
        def keep():
            if old is not None: self.ctx.inc("apc_hide_hold")
            return old
        if now - st.get("hide_try", -1e9) < 1.0: return keep()
        st["hide_try"] = now; n = np; h = self.hts; vn = self.cr.vn; r = int(HIDE_R // h.c); i0, j0 = int((x - vn.x0) // h.c), int((z - vn.z0) // h.c)
        a0, a1, b0, b1 = max(j0 - r, 0), min(j0 + r + 1, h.h), max(i0 - r, 0), min(i0 + r + 1, h.w)
        if a0 >= a1 or b0 >= b1: return keep()
        opn = self._open(); ok = opn[a0:a1, b0:b1].copy(); vis = n.zeros(opn.shape, dtype=bool)
        for o in T:
            s = self.sight(o, now, True); q = s[2]; vis[s[1]:s[1] + q.shape[0], s[0]:s[0] + q.shape[1]] |= q >= 1
        ok &= ~vis[a0:a1, b0:b1]; jj, ii = n.nonzero(ok)
        if not len(jj): return keep()
        cx, cz = vn.x0 + (ii + b0 + 0.5) * h.c, vn.z0 + (jj + a0 + 0.5) * h.c; d = n.hypot(cx - x, cz - z); sc = d.copy(); m = (d > 6.0) & (d < HIDE_R)
        for o in T: do = n.hypot(cx - o["x"], cz - o["z"]); m &= do > 60.0
        for e in self.mouths(): m &= n.hypot(cx - e[0], cz - e[1]) >= MOUTH_M
        if cp is not None: sc = sc + 0.4 * n.maximum(0.0, n.hypot(cx - cp[0], cz - cp[1]) - math.hypot(cp[0] - x, cp[1] - z))
        if old is not None: sc = sc + HIDE_TURN_W * n.hypot(cx - old[0], cz - old[1])
        k = getattr(vn, "vd", None) or {}; on0 = vn.k(x, z) in k
        if on0: sc = sc + 60.0 * (((cx - x) * fx + (cz - z) * fz) < 0.0)   # on a bridge: no turning round
        for r_, ov in self.cr.veh.v.items():
            if r_ != v["root"] and math.hypot(ov["x"] - x, ov["z"] - z) < HIDE_R + 20.0: m &= n.hypot(cx - ov["x"], cz - ov["z"]) > 8.0
        u = n.nonzero(m)[0]
        if not len(u): return keep()
        u = u[n.argsort(sc[u])[:160]]; cx, cz = cx[u], cz[u]; f = (n.arange(40) + 0.5) / 40.0
        line = opn[n.clip(((z + (cz - z)[:, None] * f - vn.z0) // h.c).astype(int), 0, h.h - 1), n.clip(((x + (cx - x)[:, None] * f - vn.x0) // h.c).astype(int), 0, h.w - 1)].mean(axis=1) >= 0.95
        lb = getattr(getattr(self.cr, "vdrv", None), "lb", None)
        for a, b, g in zip(cx.tolist(), cz.tolist(), line.tolist()):
            if not g or not self.cr.spot_ok(a, b) or (lb is not None and lb.near(a, b, 12.0)): continue
            if k:   # over a bridge (but for the one it stands on)
                on = on0; bad = False
                for s in range(1, 41):
                    dk = vn.k(x + (a - x) * s / 40.0, z + (b - z) * s / 40.0) in k
                    if dk and not on: bad = True; break
                    on = dk
                if bad: continue
            if self.cr.goal_bad(st, (a, b), now): continue
            st["hide"] = (a, b, now); self.ctx.inc("apc_hide"); self._log(f"APCHIDE {v.get('name')} at ({x:.0f},{z:.0f}): hidden place ({a:.0f},{b:.0f}) {math.hypot(a - x, b - z):.0f} m off, out of the sight of {len(T)} known gun(s)"); return a, b
        self.ctx.inc("apc_hide_none"); return keep()
    def counters(self): return dict(threats={t: len(m) for t, m in self.mem.items()}, losses={t: len(q) for t, q in self.loss.items()}, sweeps=len(self.sheds))


def _seg(x, z, a, b):
    """distance of (x, z) from the stretch a-b"""
    dx, dz = b[0] - a[0], b[1] - a[1]; L = dx * dx + dz * dz; f = max(0.0, min(1.0, ((x - a[0]) * dx + (z - a[1]) * dz) / L)) if L > 0 else 0.0
    return math.hypot(x - a[0] - dx * f, z - a[1] - dz * f)
