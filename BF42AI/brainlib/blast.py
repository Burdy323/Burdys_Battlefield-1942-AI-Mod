"""v59z98 BLAST (USER Market Garden test 5: 'Tanks are still not very good against infantry - especially the tiger ... if a tank is targeting an
infantry unit that then hides behind an object, terrain, etc - the tank could fire it's cannon to try and get the kill from the blast radius -
i.e. if an infantry unit is hiding in a house, firing a cannon round into the house could kill the infantry').
FACTS [V Objects.rfa, base game]: TigerProjectile / T34Projectile material 239 / 238, material2 207, NO 'ObjectTemplate.radius' line;
ShermanProjectile / PanzerIVProjectile material2 206, no radius line; M10Projectile (material2 207) / PriestProjectile / WespeProjectile
radius 15. Damage table: attack material 207 against the soldier materials 40-42 = 8.0. So the tank shells carry a splash material but the
data gives no radius - what the game uses then is [U]. [V test 5 log] main-gun shots at soldiers in 17.7 min: Sherman 16, Tiger 1,
PanzerIV 1; the main gun fires only at a SEEN target (crew.turret 'fine').
THIS MODULE measures the blast instead of assuming it: at every impact of a bot crew's main-gun round (rounds._rocket_impact) each enemy
soldier on foot within OBS_M of the impact point is noted with his health; OBS_WAIT_S later the health is read again -> one observation
(distance, damage) per soldier and weapon. radius(weapon, data radius) = the data radius when the data has one, else the SECOND largest
distance at which damage was observed once there are MIN_DMG_OBS such observations beyond DIRECT_M (one stray hit by another weapon in the
same seconds does not set it), capped at MAX_R; 0 until then. The table is kept in blast_learned.json (game folder, all maps) and logged
at the end of a round (BLASTLEARN). crew.turret uses radius() for the shot at a hidden soldier's cover. All values [D].
v59z99 (USER 2026-11-14, asked whether Tiger and Sherman shells kill with near misses: 'they kill within the blast radius, so 10 meters or
so'): until a gun's blast has been measured, a tank / tank destroyer main gun without a data radius is planned with crew.BLAST_SEED_R
10 m [stated by the user, not measured]; the measured radius replaces it as soon as MIN_DMG_OBS observations exist."""
import json, math, os, random, time

OBS_M, OBS_WAIT_S, DIRECT_M, MIN_DMG_OBS, MAX_R, KEEP_N = 15.0, 2.6, 1.5, 3, 12.0, 60
FILE = "blast_learned.json"
# s8t509 BLASTFIT. FACT [V blast_learned.json, 44 weapons]: the radius was the second-largest distance of a hurt soldier, and a soldier 12-15 m from the impact lost health to something else in about every third case - 35 of 44 weapons
# had drifted to the 12 m limit. RULE [D] (switch blastfit): soldiers hurt per distance band (BANDS) against the share hurt at 12-15 m (BACK_M, at least BACK_N of them); the radius ends with the farthest band that is clearly above it
# (FIT_UP and one standard error, and everything nearer together two); no such band = not known (the caller's figure). Both lists together keep 2 x KEEP_N samples and lose the old ones in proportion, so their ratio stays true.
BANDS, BACK_M, BACK_N, FIT_UP, FIT_N = (1.5, 4.0, 6.0, 8.0, 10.0, 12.0), (12.0, 15.1), 8, 0.15, 5
try:
    from . import switches as _sw509; BLASTFIT_ON = _sw509.flag("blastfit", True)
except Exception: BLASTFIT_ON = True
def fit(dmg, none):
    """-> blast radius (m) from the distances of hurt / unhurt soldiers, 0 = not known"""
    c = lambda L, a, b: sum(a <= d < b for d in L); g, h = c(dmg, *BACK_M), c(none, *BACK_M)
    if g + h < BACK_N: return 0.0
    p0 = (g + 0.5) / (g + h + 1.0); r = 0.0; se = lambda n: math.sqrt(p0 * (1.0 - p0) * (1.0 / n + 1.0 / (g + h)))
    for a, b in zip(BANDS, BANDS[1:]):   # the band itself, and everything from the first band to its end
        k = c(dmg, a, b); n = k + c(none, a, b); K = c(dmg, BANDS[0], b); N = K + c(none, BANDS[0], b)
        if n >= FIT_N and k / n >= p0 + max(FIT_UP, se(n)) and K / N >= p0 + 2.0 * se(N): r = b
    return r


class Blast:
    def __init__(self, ctx, hits, health, here):
        self.ctx, self.hits, self.health = ctx, hits, health
        self.path = os.path.join(here, FILE); self.pend = []; self.tab = {}; self.dirty = False
        try:
            d = json.load(open(self.path))
            for w, e in (d.get("weapons") or {}).items(): self.tab[w] = {"dmg": [tuple(q) for q in e.get("dmg") or []][-2 * KEEP_N:], "none": [float(q) for q in e.get("none") or []][-2 * KEEP_N:]}
        except (OSError, ValueError, TypeError, AttributeError): pass

    def note_impact(self, shooter, weapon, ip):
        """a bot crew's main-gun round of 'weapon' burst at ip (x, y, z): note the enemy soldiers on foot within OBS_M"""
        ts = self.hits.team.get(shooter); now = time.time(); n = 0
        if ts not in (1, 2) or not weapon: return 0
        for j, bj in self.ctx.bots.items():
            if bj.get("kind") != 2 or bj.get("veh") not in (None, "0x00000000", "0") or self.hits.team.get(j) in (None, ts): continue
            d = math.sqrt((bj["x"] - ip[0]) ** 2 + (bj["y"] - ip[1]) ** 2 + (bj["z"] - ip[2]) ** 2)
            if d > OBS_M: continue
            h = self.health.hp.get(j)
            if not h or h[0] <= 0.0 or now - h[2] > 3.0: continue   # no fresh health reading: no observation
            self.pend.append((now + OBS_WAIT_S, weapon, j, d, h[0], bj.get("sol"))); n += 1
            getattr(self.health, "hot", set()).add(j)
        self.ctx.inc("blast_impacts"); self.ctx.inc("blast_noted", n)
        return n

    def tick(self, now):
        if not self.pend or self.pend[0][0] > now: return
        keep = []
        for due, w, j, d, hp0, sol in self.pend:
            if due > now: keep.append((due, w, j, d, hp0, sol)); continue
            h = self.health.hp.get(j); bj = self.ctx.bots.get(j)
            if not h or h[2] < due - OBS_WAIT_S: self.ctx.inc("blast_obs_nohp"); continue   # no reading since the impact
            hp1 = 0.0 if (bj is None or bj.get("sol") != sol) else max(0.0, h[0])       # gone / respawned = dead
            dmg = round(hp0 - hp1, 1); e = self.tab.setdefault(w, {"dmg": [], "none": []})
            if BLASTFIT_ON:
                if dmg > 0.5: e["dmg"] = e["dmg"] + [(round(d, 1), dmg)]; self.ctx.inc("blast_obs_dmg")
                else: e["none"] = e["none"] + [round(d, 1)]; self.ctx.inc("blast_obs_none")
                while len(e["dmg"]) + len(e["none"]) > 2 * KEEP_N: e["dmg" if random.random() * (len(e["dmg"]) + len(e["none"])) < len(e["dmg"]) else "none"].pop(0)
            elif dmg > 0.5: e["dmg"] = (e["dmg"] + [(round(d, 1), dmg)])[-KEEP_N:]; self.ctx.inc("blast_obs_dmg")
            else: e["none"] = (e["none"] + [round(d, 1)])[-KEEP_N:]; self.ctx.inc("blast_obs_none")
            self.dirty = True
            if self.ctx.stats.get("blast_log", 0) < 80:
                self.ctx.inc("blast_log"); self.ctx.log(f"BLASTOBS {w}: soldier bot{j} {d:.1f} m from the impact, health {hp0:.0f} -> {hp1:.0f}" + (" (direct hit range)" if d < DIRECT_M else ""))
        self.pend = keep

    def learned(self, weapon):
        e = self.tab.get(weapon)
        if not e: return 0.0
        if BLASTFIT_ON: return fit([q[0] for q in e["dmg"]], e["none"])
        ds = sorted(d for d, _ in e["dmg"] if d >= DIRECT_M)
        return min(MAX_R, ds[-2]) if len(ds) >= MIN_DMG_OBS else 0.0

    def radius(self, weapon, data_radius, seed=0.0):
        """blast radius (m) to plan with: the game data's when it has one, else the measured one, else 'seed' (v59z99: the player's figure
        for a tank's main gun, crew.BLAST_SEED_R) - 0 = not known"""
        if data_radius and data_radius > 0: return float(data_radius)
        m = self.learned(weapon)
        return m if m > 0 else float(seed or 0.0)

    def save(self, log=None):
        if log is not None:
            for w, e in sorted(self.tab.items()):
                ds = sorted(d for d, _ in e["dmg"]); log(f"BLASTLEARN {w}: {len(e['dmg'])} observations with damage (distances {ds[-8:]}), {len(e['none'])} without (nearest {sorted(e['none'])[:5]}) -> radius {self.learned(w):.1f} m")
        if not self.dirty: return
        try:
            json.dump({"note": "v59z98 brainlib/blast.py: per main-gun weapon, soldiers near a shell impact - 'dmg' [distance m, health lost], 'none' [distance m]", "weapons": {w: {"dmg": [list(q) for q in e["dmg"]], "none": e["none"]} for w, e in self.tab.items()}}, open(self.path, "w"))
            self.dirty = False
        except OSError: pass
