"""v59z227 / s8t327 SPLASH THREAT - men spread out under fire from splash guns (USER 2026-12-02 after the 02:00 Mimoyecques round: 'Look at what I did with
the Pak 40 - I killed a lot of Axis infantry that were bunched up. ... nor did I see the AI axis infantry spreading out enough at the threat of my Pak40 which
was killing them. Please address both behaviors.').
FACTS [V replay 20261202-020018 + bf42brain log of that round, scratchpad p327/pak40/ana pakshots.py / bunchtime.py / killstate.py / defcstack.py]: the human
fired 12 Pak40 shells in 46 s (02:07:13-02:07:59) from (963,618) at men 74-85 m away and killed 8; all the time 4-7 Axis stood within 30 m of his impact area
(944,692), ALL inside the gun's +-26 deg arc, in pairs 1.1-5 m apart (t 424-428 s, 442-450 s), and more kept walking in on the same lane; the Axis team learned
of him by vision only at 02:07:39 and no UNDERFIRE line named him while he sat in the gun. The game's hit rows name the shooter of every hp drop (hits.py
'last_hit' shooter 'H' / bot) - nothing turned them into spacing. [V code] spacing rules: ctx.crowded 2.5 m in cover / 5 m open / 1 m tight pass (core.py),
hold ring slots 6-7 m (hold.py), window spots 1.5 m (spots.py) - none reacts to splash fire. Splash reach [V replay]: Pak40 hp drops credited to the shooter
lay 0-16 m from the computed impact (share of men damaged 0.52 at 0-2 m, 0.29-0.36 at 2-6 m, 0.20-0.32 at 6-14 m, 0.09 at 16-18 m, 0.02 at 18-20 m); the
splash takes at most 80 % of a full man (Game.rfa material 134 x 8 vs soldiers; replay: full -> hurt drops max 26 / 30) - kills come from a direct hit or
from the next shell on the men it wounded (49 of the round's 63 Pak40 kills were wounded men finished).
RULE [D] (switch splashsp): per team, the splash threats against it: impact points (an AT / mortar shell of a brain gunner aimed at its men - gunner.py; a
hit on its men from a splash-gun vehicle: AT gun, coastal gun, tank, tank hunter, artillery / flak vehicle, a bot's or the human's - bf42brain _splash_hit)
kept SPLASH_MEM_S, and the guns that fired them: position, base bearing, half arc + SPLASH_ARC_PAD_DEG (a turret that hit / killed a man: +-SPLASH_TURRET_HALF_DEG
toward him; the brain gunners' cones as before), reach
SPLASH_GUN_M. A point is in the zone when within SPLASH_NEAR_M of a fresh impact or inside a fresh gun's cone. In the zone (per bot, re-tested every
SPLASH_CACHE_S): every spot-spacing test (ctx.crowded: fire / cover / peek / strafe spots) uses r x SPLASH_SPACING_K, at most
SPLASH_SPACING_MAX_M, never less than r (cover 2.5 -> 7.5 m, open 5 -> 8 m); the tight pass (1 m) and, where every cover spot round a man fails the wide
test, the cover searches' normal spacing stay (s8t327 review: the USER 2026-11-12 cover rule - shared cover beats 8 m in the open in front of the gun, whose
healthy-man kills are all direct hits); calm point holders' ring slots keep SPLASH_HOLD_M apart (a
contested point keeps its old slots - the capture radius needs its men). No fresh threat -> the normal spacing returns by itself. Cost: at most SPLASH_MAX_EV
events per team, one zone test per bot per SPLASH_CACHE_S. SPLASH lines name each new gun threat (at most SPLASH_LOG_N)."""
import math, time

SPLASH_MEM_S = 30.0          # [D] a gun firing every 2.9 s (Pak40 roundOfFire 0.35 [V guns_XPack2.json]) keeps its threat fresh; the human fired 12 shells in 46 s [V]
SPLASH_NEAR_M = 20.0         # [V replay: Pak40 hp drops 0-16 m from the computed impact, 2 % of the men at 18-20 m] men this close to a fresh impact are in the zone
SPLASH_GUN_M = 300.0         # [V 3 Mimoyecques rounds: AI Pak40 kills beyond 300 m 2 in 114 shells; Pak40MainGun aiTemplate maxRange 250] a gun's cone reach
SPLASH_ARC_PAD_DEG = 10.0    # [D] added to the gun's half arc (Pak40Mount -26..26 [V data]); a gun with no arc (turret) -> the whole circle
SPLASH_SPACING_K, SPLASH_SPACING_MAX_M = 3.0, 8.0   # [D] crowded r x K, capped: 8 m keeps a second man out of the 0-6 m band where the splash hurts a third to half of the men [V above]
SPLASH_HOLD_M = 10.0         # [D] calm point holders' ring-slot spacing in the zone (was POINT_SPACING_M 6 / DEF_SPACING_M 7)
SPLASH_CACHE_S, SPLASH_MAX_EV, SPLASH_LOG_N = 0.5, 16, 200
SPLASH_VTS = ("VTATGun", "VTDefGun", "VTArtillery", "VTHeavyTank", "VTLightTank", "VTTankHunter")   # vehicle types whose crews' hits on soldiers count as splash fire [D] (tank MG hits included - a tank is a splash threat anyway)
# s8t327 review (blocker): the DLL hit rows carry almost no shell damage - 0 of the human's 16 Pak40 hp drops and 2 of 151 AI Pak40 hp drops reached
# hits.py (his 24 Sherman MG drops all did) [V review pakhitfeed.py / hshots.py, 12-02 02:00]; his Pak40 fire made no perception 'shot' report either. So
# a LOSS also marks a splash threat: a man of team t killed (VANISH) - or wounded by >= SPLASH_WOUND_HP (health reads, every 2 s) - within SPLASH_LOSS_M of
# a crewed enemy splash vehicle and inside its arc (+ SPLASH_ARC_PAD_DEG) -> an impact at him, that gun's cone, and his team learns of its crew. Wounds
# count only for guns with a narrow arc (AT / coastal guns: a turret's all-round 300 m would turn every rifle wound near an enemy tank into a splash zone).
SPLASH_LOSS_M = 300.0        # = SPLASH_GUN_M
SPLASH_KEEP_R_M = 1.0        # s8t327 review: crowded radii up to this (the tight pass for scarce cover) stay as they are in a zone
SPLASH_TURRET_HALF_DEG = 20.0   # [D] s8t327 sim s327_mimo1: a turret's whole circle (FlakPanzer 8 of 20 SPLASH lines) put most of the attack area in a zone (crowded_rejected 3179 -> 11102); a
                                # gun that turns all round and hit / killed a man gets a cone toward him: +-this + SPLASH_ARC_PAD_DEG
SPLASH_WOUND_HP = 5.0        # [D] a health read this much lower than the last one (30 hp men; Pak40 splash up to 80 % of a man [V Game.rfa])


def _wrap(a): return (a + 180.0) % 360.0 - 180.0


def in_arc(gx, gz, hd, lo, hi, x, z, reach=SPLASH_LOSS_M, pad=SPLASH_ARC_PAD_DEG):
    """s8t327 review: (x, z) within reach of a gun at (gx, gz) whose hull heading is hd (deg) and seat yaw arc lo..hi (deg, relative; a span of 359 or
    more = all round) widened by pad -> True"""
    dx, dz = x - gx, z - gz
    if dx * dx + dz * dz > reach * reach: return False
    if hi - lo >= 359.0: return True
    return abs(_wrap(math.degrees(math.atan2(dx, dz)) - hd - (lo + hi) / 2.0)) <= (hi - lo) / 2.0 + pad


class Splash:
    def __init__(self, ctx, hits=None):
        self.ctx, self.hits = ctx, hits
        self.guns = {1: {}, 2: {}}   # team under fire -> {gun key: (t, gx, gz, base bearing, half arc incl. pad, reach)}
        self.imp = {1: [], 2: []}    # team under fire -> [(t, x, z)] impact points / hit men, oldest first
        self.cache = {}              # bot -> (t, zone kind or None)

    def note_gun(self, team, key, gx, gz, brg, half, reach, now, why=""):
        """a splash gun at (gx, gz) fired at team's men: base bearing brg (deg), half arc (deg, >= 180 = all round), reach (m, None = SPLASH_GUN_M)"""
        if team not in (1, 2) or gx is None or gz is None: return
        G = self.guns[team]; old = G.get(key); new_ = old is None or now - old[0] > SPLASH_MEM_S
        G[key] = (now, float(gx), float(gz), float(brg), min(180.0, float(half) + SPLASH_ARC_PAD_DEG), float(reach or SPLASH_GUN_M))
        if len(G) > SPLASH_MAX_EV:
            for k_ in sorted(G, key=lambda q: G[q][0])[:len(G) - SPLASH_MAX_EV]: G.pop(k_, None)
        self.ctx.inc("splash_gun_note")
        if new_:
            self.ctx.inc("splash_gun_new")
            if self.ctx.stats.get("splash_gun_new", 0) <= SPLASH_LOG_N:
                self.ctx.log(f"SPLASH t{team} under fire from {why or key} at ({gx:.0f},{gz:.0f}): bearing {brg:.0f} +-{G[key][4]:.0f} deg, reach {G[key][5]:.0f} m - its men there keep "
                             f"{SPLASH_SPACING_MAX_M:.0f} m apart for {SPLASH_MEM_S:.0f} s")

    def note_impact(self, team, x, z, now):
        """a splash shell came down / a man was hit by a splash gun at (x, z) - team's men within SPLASH_NEAR_M are in the zone"""
        if team not in (1, 2) or x is None or z is None: return
        L = self.imp[team]; L.append((now, float(x), float(z))); self.ctx.inc("splash_impact_note")
        while L and (now - L[0][0] > SPLASH_MEM_S or len(L) > SPLASH_MAX_EV): L.pop(0)

    def zone(self, team, x, z, now):
        """-> 'impact' / 'gun' when (x, z) is in a fresh splash zone of team's enemies, else None"""
        if team not in (1, 2): return None
        r2 = SPLASH_NEAR_M * SPLASH_NEAR_M
        for t, ix, iz in self.imp[team]:
            if now - t <= SPLASH_MEM_S and (ix - x) ** 2 + (iz - z) ** 2 <= r2: return "impact"
        for t, gx, gz, brg, half, reach in self.guns[team].values():
            if now - t > SPLASH_MEM_S: continue
            dx, dz = x - gx, z - gz
            if dx * dx + dz * dz > reach * reach: continue
            if half >= 180.0 or abs(_wrap(math.degrees(math.atan2(dx, dz)) - brg)) <= half: return "gun"
        return None

    def spacing(self, i, r, now=None):
        """ctx.crowded's radius for bot i: r x SPLASH_SPACING_K capped SPLASH_SPACING_MAX_M (never below r) while the bot stands in a splash zone, else r.
        s8t327 review: r <= SPLASH_KEEP_R_M (core TIGHT_SPACING_M 1 m, the USER 2026-11-12 'forego the spacing rule when cover is involved' pass for scarce
        cover) is never widened"""
        if r <= SPLASH_KEEP_R_M: return r
        now = time.time() if now is None else now; c = self.cache.get(i)
        if c is None or now - c[0] > SPLASH_CACHE_S:
            b = self.ctx.bots.get(i); tm = self.hits.team.get(i) if self.hits is not None else None
            z_ = self.zone(tm, b["x"], b["z"], now) if (b is not None and b.get("x") is not None and tm in (1, 2)) else None
            c = self.cache[i] = (now, z_)
            if z_: self.ctx.inc("splash_zone_" + z_)
        if not c[1]: return r
        return max(r, min(SPLASH_SPACING_MAX_M, r * SPLASH_SPACING_K))

    def hold_spacing(self, team, x, z, spacing, calm, now):
        """hold.assign's slot spacing at a point centred (x, z): SPLASH_HOLD_M while the point is calm and in team's splash zone, else unchanged"""
        if not calm or spacing >= SPLASH_HOLD_M: return spacing
        return SPLASH_HOLD_M if self.zone(team, x, z, now) else spacing
