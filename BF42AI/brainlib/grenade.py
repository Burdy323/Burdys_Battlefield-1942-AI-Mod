"""v52 grenades (USER 2026-11-01: bots looked straight up, turned slowly right, then put the grenade away or threw it the wrong way - an
easy target; grenades not at the target. Use them on enemies in cover / buildings / hard-to-reach places, clumps, vehicles and guns, never
while exposed to an enemy shooting at the bot).
FACTS (static trace 2026-11-01, REFERENCE 2.4):
  - Fire (soldier/weapon event 6, 0x53ECDD) on a velocityDependentOnHeat weapon sets heat [W+0x268] = 1.0 and throws at once -> always the
    template velocity (25 m/s) = the old measured 'always 25 m/s'.
  - AltFire (event 7, 0x53ED56) sets the charge flag; each weapon update adds heatAddWhenFire (0.03, data) while the flag is set; the first
    update without it throws with velocity = 25 x heat (0x53CEB2). DLL v102 'gheat i h ms' holds AltFire until heat >= h, then releases.
  - Data (vehicles_bf1942.json from Objects.rfa): Grenade* velocity 25, heatAddWhenFire 0.03, fuse (timeToLive) 3 s, splash radius 15,
    splash group 205 (infantry 12/4/4, PanzerIV material 50: 2.0), AI minRange 5 / maxRange 20, fireDelay 0.8 (axis) / 1.0 (allies), mag 3.
  - The launch follows the CAMERA (fireInCameraDof 1; GRENLAUNCH: launch pitch +28.8 for body+0x2B0 +11.8 -> GUN_PITCH_K applies).
CHANGES: aim with the DLL per-frame 'aim' (camera heading, as for rifles) instead of 1 s brain ctl looks fed by a stale pitch peek (the
look-up + slow turn); strength by heat (AltFire); a ballistic lob whose flight ends before the fuse; target rules below.
UNVERIFIED: grenade gravity (9.81 x gravityModifier default 1.0 [U]); whether AltFire events repeat every update (gheat measures frames).
DESIGN [D]: CLUMP_R / CLUMP_N, MAX_M, SAFE_M, angle list, AIM_MAX_S, COOLDOWN_S."""
import math, struct, time
from .core import occupied   # s8t347 (DLL v105s pcrew)
from .core import CTL_MS
LAUNCH_CHECK, LAUNCH_CLEAR_M, LAUNCH_BLOCK_S, LAUNCH_BLOCK_M = True, 6.0, 30.0, 3.0   # v59z78 [D]
# v59z118 (USER 2026-11-16: 'Grenades are not effective against tanks in Forgotten Hope. Make sure the bots don't throw grenades at tanks in
# Forgotten Hope (just Forgotten Hope, not the base game)'). FACTS [V vehicles_<mod>.json damage tables, hand grenade vs the vehicle's armour
# material]: base game Sherman / Panzer IV / Tiger / T-34 2.0, Willys / Hanomag 3.0; Forgotten Hope 7tp / 7tpTwin 0.5, Panzer II / Panzer IV /
# Hanomag 1.0, Sherman / Tiger 0.0, Opel Blitz 4.0; tonight 3 of 4 vehicle grenades went at 7tp tanks (0.5). The rule was 'any damage at all'.
# Now from the same data, for every mod: a grenade is thrown at a vehicle only when its damage factor is at least the base game's
# grenade-on-tank factor [D threshold] - base game unchanged, no FH tank or half-track, FH trucks still.
GREN_VEH_MIN_MOD = 2.0
# s8t447 GRENVEH2 (USER 2026-12-15 EoD: "Make sure allies use grenades against vehicles, NVA/VC use Molotov Cocktails, etcs"). FACTS [V vehicles_EoD.json]:
# GrenadeAllies / GrenadeAxis / VietCong_JuiceGrenade vs Willy / Gaz69 3.0, M113 / BTR60 / M132 / M163 1.7, tanks / PT76 / BMP-1 / V-100 1.3-1.5 - under
# GREN_VEH_MIN_MOD 2.0, so no hand grenade ever went at an APC or tank (gren_veh_weak 1986-4032 per round); the Molotov 2.0-8.0 passes every one.
# RULE [D] (switch grenveh2): within GREN_VEH_CLOSE_M a grenade whose damageMod reaches GREN_VEH_CLOSE_MOD is thrown at the vehicle too
# (the AT weapons still come first in VehFight.decide); farther out GREN_VEH_MIN_MOD stays
from . import switches as _swg
from . import vehalert as _va   # s8t494
GRENVEH2_ON = _swg.flag("grenveh2", True)
GREN_VEH_CLOSE_MOD = 1.3
GREN_VEH_CLOSE_M = 35.0   # [D] v59z174: a damaging vehicle this close is thrown at even when exposed (see want_vehicle)
GRENVEH_LOG_S = 20.0   # v59z122: a GRENVEH refusal line per bot and vehicle at most this often
G = 9.81                     # fallback only; v59z28: solve() uses the measured world gravity (vehicles.rocket_g) - FACT [V Objects.rfa]: the
#                              grenade projectiles (GrenadeAllies / GrenadeAxisProjectile) set no gravityModifier (= 1)
SAFE_M, COOLDOWN_S, HIDDEN_S = 8.0, 3.0, 0.6     # [D] (SAFE_M kept from v37: no teammate this close to the target); v59z70 COOLDOWN 6 -> 3 s (below)
SAFE_K = 0.2                 # [D] v59z70: the no-teammate radius grows to this x the throw distance (55 m -> 11 m; splash radius 15 m, data)
MAX_M = 55.0                 # v59z70 (USER 2026-11-11 'Let's do 1-4' - more replay lessons). FACTS [V replay d8hmhsud5e]: 407 grenades by 33 players,
# 46 kills (as many as the Thompson, the best hand weapon) at a median 44 m, p90 56 m; nearest enemy within 25 deg of the throw: p25 34 / median 50 /
# p75 66 m, 117 of 319 a vehicle; throw pitch median +20 deg; 175 of 374 follow-up grenades of the same player within 3 s. Tobruk game test [V t134
# log]: the 48 bots threw 22 grenades in the round (18 at vehicles), limit 30 m, 6 s between grenades. Now: up to 55 m (solve() still needs the
# lob to land FUSE_MARGIN_S before the 3 s fuse: 55 m = 30 deg at 25 m/s, 2.5 s) and 3 s between grenades [was 30 m: 'beyond the AI maxRange 20']
CLUMP_R, CLUMP_N = 5.0, 2    # [D] >= 2 known enemies within 5 m of the target = a group (splash radius 15 m, data)
HIGH_M = 2.0                 # [D] target this far above the terrain = upper storey / hard-to-reach
ANGLES = (45.0, 40.0, 50.0, 35.0, 55.0, 30.0, 60.0)   # [D] lob angles tried in order
FUSE_MARGIN_S = 0.4          # [D] flight time must end this long before the 3 s fuse (data)
AIM_MAX_S, AIM_TOL_DEG, PITCH_TOL = 1.2, 4.0, 1.0      # [D] ready check (yaw from the camera, pitch raw body+0x2B0)
GHEAT_MS = 2000              # [D] gheat safety limit (heat 0.03 per update: 1.0 after ~34 updates)
# v59z71 QUICK, MOBILE THROWS (USER 2026-11-11: the 'gun on a visible lone enemy' rule exists because 'bots often would take their grenades out,
# slowly aim up, throw, and leave themselves exposed. If you fix this then more grenades would be fine. Most humans that throw grenades are also
# mobile'; + 'consider if humans are visible to their targets ... I'd imagine a lot throw grenades at targets when they're out of view').
# FACTS [V Tobruk game log t134]: 22 throws, 0.46-0.66 s from start to the trigger - then the AltFire charge (0.085 s per 0.03 heat [V v52f]: 1.5 s at
# heat 0.5, 2.8 s at 1.0) + 0.3 + fireDelay + 0.3 s, all of it standing still ('ctl 0 0') = 3.5-5 s per grenade; 7 of 25 grenade plans ended with
# the bot dead / gone. FACTS [V replay d8hmhsud5e, 407 throws]: in the second before the throw 63 % of the players ran (> 2.5 m/s), 18 % stood;
# moving before AND after 75 %; launch pitch median +20 deg (p25 10, p75 27) = a full-power throw (25 m/s at 20 deg carries 41 m; kills median
# 44 m). Their targets on foot (197): hidden by the terrain 18 %, terrain clear but 3+ blocked walking-map cells on the line 60 %, 1-2 cells 5 %,
# an open line 17 %; 59 % of the targets faced the thrower within 45 deg.
# THE HUMAN THROW [V replay, 364 grenade projectiles tracked at 10 Hz]: 280 leave at ~25 m/s (full power; first-sample speed median 23.7, p90
# 29.1 = the thrower's own run speed adds), 84 slower (charged). Full-power throws by launch pitch -> landing (time, distance) -> where the fuse
# ends: -10..5 deg: 0.60 s, 13 m -> 21 m | 5..12: 0.97 s, 24 m -> 35 m | 12..18: 1.25 s, 32 m -> 44 m | 18..24: 1.57 s, 43 m -> 53 m | 24..30:
# 1.80 s, 48 m -> 62 m | 30..40: 2.14 s, 54 m -> 65 m: the grenade rolls on a median 8-12 m after it lands, whatever the pitch (gravity from
# these flights 12.7-13.6 m/s2 = the measured world gravity 14.2 the lob solver uses [V game log: 25.0 m at 45 deg with 18.9 m/s]).
# NOW [D]: a) QUICK throw at QUICK_MIN_M or more - primary Fire = full velocity at once (static trace: Fire sets heat 1.0), no charge: the flat
# solution that LANDS ROLL_M short of the target, speed = the weapon's velocity + the bot's own speed toward the target; below that the charged
# lob as before; b) the bot keeps its movement (omni 'mv' along the way it was going, MOVE_M ahead, walking-map clear) through aim, throw and
# recovery; c) a VISIBLE lone enemy at quick range with OBST_CELLS or more blocked walking-map cells on the line (among / behind obstacles - 60 %
# of the human throws) is a grenade target; on an open line it stays the gun.
QUICK, MOBILE = True, True             # switches (bf42brain: grenquick.txt / grenmobile.txt)
QUICK_MIN_M, ROLL_M, QUICK_FIRE_S = 25.0, 10.0, 0.2   # human throw targets p10 22 m [V]; roll after landing [V 8-12 m]; Fire held this long [D]
QUICK_V_ADD = (-6.0, 6.0)              # [D] clamp of the bot's own speed along the throw (run speed)
MOVE_M, MOVE_MIN_V = 8.0, 1.0          # [D] keep running this far ahead when the bot moved at 1 m/s or more
OBST_CELLS = 3                         # [V replay: the 60 % class] blocked cells on the line thrower -> target, 1.5 m at both ends left out
# s8t332 ITEM CHOICE (USER 2026-12-02: 'check to make sure that the bots know how to use equipment in Forgotten Hope (and subsequently, any other mod
# that adds custom weapons/accessories) - such as the Rifle Grenades and AT Rifle Grenades'). FACTS [V stage vehdata gen 11 over modwork/FH,
# kits_FH.json, r332foy res_part1 mod_equipment]: name() took ONE item per bot for every target - the first charged item, else the first fixed one:
# 1German_Assault_WinterG43 (GrenadeAxis 2 + G43Grenade 1 x 1, AI 15-75 m) never fired its rifle grenade (the count of the hand grenades reached 2 ->
# gren_none_left, the rifle grenade unused); 3Jap_AntiTankHEAT fired its ArisakaGrenade (splash radius 1, AI Infantry 0 / Heavy 2 / Light 4) at
# soldiers; SatchelShort (slot 5, fuse 4 s, AI maxRange 10) and the knee mortar Mortar-G (AI 20-150 m, gravityModifier 0.5) passed the rule too.
# NOW (switch grenpick): the classified kit items (itemuse.GREN_CLASSES: hand / AT grenades, AP / AT launchers, slot >= 4) are picked per target - a
# soldier: items whose splash hurts soldiers (an AT item only when its AI strength against infantry is > 0, else it is kept for armour [D]); a vehicle:
# items whose damage against its material reaches GREN_VEH_MIN_MOD; the highest AI strength against the target type first, the old order (charged
# first, kit slot) on ties; each item in its own range window (itemuse.window: AI minRange - 5 m only when the data has none - to min(AI maxRange or
# MAX_M for a thrown item, its reach)) and with its own count used[(i, sol, item)] up to magSize x numOfMag. Timed / remote charges, mines, support
# items and the mortar never (indirect: out until a live calibration of its 0.5 gravity and camera launch [U]). Switch off = the old one-item rule.
# s8t332 BALLISTICS / TIMING (switch grenball). FACTS [V gen-11 item data]: gravityModifier differs per projectile (Mortar-G 0.5, the grenades 1); only
# bouncing charged throws roll on after landing (hand grenades 'bounce' [V v59z71 replay: 8-12 m]; ArisakaGrenade / GeballteLadung do not bounce);
# solve_quick returned the FUSE as the flight time of every item and step() led a moving vehicle by it (ArisakaGrenade at 38.8 m: fuse 10 s = a 22 m
# lead on a 2.25 m/s tank, the real flight 0.49 s); ArisakaGrenade magSize 1, reloadTime 4 s; the use was booked at the trigger press, launched or not
# (engineer.press v52f books its packs only on a confirmed launch). NOW: g x gravityModifier (gen-10 data: 1 = the old value); ROLL_M short only when
# the item rolls (itemuse.rolls: gen 11 'bounce', gen 10 the old charged-item rule); solve_quick's 4th value = the fuse for a rolling throw (it explodes
# at the fuse: the old plan) else the real flight dl / (v cos th) = the lead time on a vehicle; a launcher waits DRAW_S after its select before the
# trigger; a vehicle is aimed within atan((radius + VEH_TOL_PAD_M) / d) (>= VEH_TOL_MIN_DEG, <= AIM_TOL_DEG); the use is booked when rounds.py sees the
# launch (gren_watch popped) and a magSize-1 launcher then waits fireDelay + reloadTime (gen 11; gen 10 has no reloadTime: no wait, the old rule).
# Switch off = the old ballistics and booking at the press.
try:
    from . import switches as _sw32g
    GRENPICK_ON = _sw32g.flag("grenpick", True)
    GRENBALL_ON = _sw32g.flag("grenball", True)
except Exception: GRENPICK_ON = GRENBALL_ON = True
from . import itemuse
DRAW_S = 0.8                 # = engineer.DRAW_S [V v52f: draw delay of a selected item before its first launch]; launchers only (hand grenades: 6/6 launches without it [V])
CONFIRM_S = 3.0              # [D] rounds.py takes the bot's first round within 2.5 s of the watch time as the launch (+ the feed delay)
LONG_CHARGE_S, LONG_LEAD_S = 2.0, 1.2   # [D] a charged release planned later than 2 s after the press: the watch time moves to 1.2 s before it (v52f: launch ~0.5 s before the planned release)
UNCONF_MAX = 3               # [D] = engineer.PRESS_MAX: unconfirmed launches of one item per life before it counts as spent (a recorder that misses this bot's rounds)
VEH_TOL_PAD_M, VEH_TOL_MIN_DEG = 1.5, 1.0   # [D] vehicle aim tolerance atan((splash radius + pad) / d), at least 1 deg, at most AIM_TOL_DEG
INF = "infantry"             # name() target: a soldier (else a vehicle dict, or None = any target: the door throw)
STR_INF = "Infantry"         # AI strength key of a soldier (a vehicle: its str_type)

class Grenades:
    def __init__(self, ctx, items, hits, human, fight_mod):
        self.ctx, self.items, self.hits, self.human, self.fm = ctx, items, hits, human, fight_mod
        self.last = {}; self.used = {}; self.vis_t = {}; self.veh = None; self.perc = None; self.health = None
        self.ph = {}   # v59z71: bot -> (older sample, newer sample) of (t, x, z) >= 0.3 s apart: its way of going when a throw starts
        # s8t332: sel = bot -> (now, ix, name) of the item _common chose (start uses it); pend = bot -> pressed throw awaiting its launch (grenball);
        # ready = (bot, soldier, item) -> brain time its reload ends; unconf = (bot, soldier, item) -> unconfirmed launches
        self.sel = {}; self.pend = {}; self.ready = {}; self.unconf = {}
        # s8t332 (agent B, vehicles.VehFight.want_at_item, switch atitem): set only around one want_vehicle call - vover = (vehicle root, {item: damageMod of
        # the armour on the side the shot hits}, minimum damageMod) replaces veh.dmg / GREN_VEH_MIN_MOD for those items; vfilt(info) -> bool limits the
        # items picked for a vehicle (AT items only / no AT items). None = the A rules unchanged.
        self.vover = None; self.vfilt = None
        ctx.on("gheat ", self._gheat); ctx.on("ghrep ", lambda d: ctx.log("GHREP " + d.strip()))
    def _gheat(self, d):
        self.ctx.inc("gheat_replies")
        if self.ctx.rn("gheat_replies") <= 40: self.ctx.log("GHEAT " + d.strip())
    def name(self, i, target=None, d=None, now=None, sol=None):
        """-> (index, item name) of the item to throw / launch, or (None, None). s8t332 (switch grenpick): picked per target from the classified kit
        items (pick); target INF (a soldier), a vehicle dict, or None (any target: the old order - the door throw); d = distance (prefers items
        whose window holds it); now = brain time (an item still reloading is taken last); sol = the bot's soldier object (ctx.bots[i]['sol'] when
        None) for the per-item counts. Switch off / no item data loaded: the old rule (_name_old)."""
        if not GRENPICK_ON or self.veh is None: return self._name_old(i)
        c = self.pick(i, target, d, now, sol)
        return (c[0], c[1]) if c else (None, None)
    def _iu(self):
        return itemuse.get(self.veh, getattr(self, "weapons", None))
    def info(self, nm):
        """itemuse.item_info of a kit item (None without item data)"""
        try: return self._iu().item_info(nm) if (self.veh is not None and nm) else None
        except Exception: return None
    def cands(self, i):
        """s8t332: [(old order key, ix, name, info)] of bot i's kit items the grenade code may fire (itemuse.GREN_CLASSES from slot >= 4), in the old
        order (charged first, then kit slot); an item without item data whose name starts with 'Grenade' as before (info None)"""
        out = []
        for ix, n in self.items.by_index(i).items():
            if not n: continue
            inf = self.info(n)
            if inf is None or not inf.get("data"):
                if n.startswith("Grenade") and (self.veh is None or self.veh.item(n) is None): out.append((0, ix, n, None))
                continue
            if inf["cls"] in itemuse.GREN_CLASSES and (inf.get("slot") or 0) >= 4: out.append((0 if inf.get("heat") else 1, ix, n, inf))
        out.sort(key=lambda c: (c[0], c[1]))
        return out
    def left(self, i, sol, nm):
        """s8t332: uses left of this item in this life = magSize x numOfMag (ammo) - launches booked per item"""
        return self.ammo(nm, self.data(nm)) - self.used.get((i, sol, nm), 0)
    @staticmethod
    def inf_ok(inf):
        """s8t332: may this item go at a soldier? splash that hurts soldiers (itemuse 'ap'); an AT item also needs an AI strength against infantry > 0
        when the data gives strengths (Panzerfaust100: splash 3 m but Infantry 0 - kept for armour) [D]"""
        if inf is None: return True   # the old 'Grenade*' name rule (no item data)
        if not inf.get("ap"): return False
        if inf["cls"] in itemuse.AT_CLASSES and inf.get("str"): return (inf.get("str_inf") or 0.0) > 0
        return True
    def vdmg(self, nm, v):
        """s8t332 (agent B): damageMod of item nm against vehicle v - the hit side's value VehFight.want_at_item set (vover), else veh.dmg"""
        o = getattr(self, "vover", None)
        if o is not None and o[0] == v.get("root") and nm in o[1]: return o[1][nm]
        return self.veh.dmg(nm, v)
    def vmin(self, nm, v):
        """s8t332 (agent B): the damageMod item nm needs against vehicle v - vover's minimum for its items, else GREN_VEH_MIN_MOD"""
        o = getattr(self, "vover", None)
        if o is not None and o[0] == v.get("root") and nm in o[1]: return o[2]
        return GREN_VEH_MIN_MOD
    def pick(self, i, target=None, d=None, now=None, sol=None):
        """s8t332 -> (ix, name, info, status) or None (no item for this target). status 'ok', 'none_left' (every item spent: the first one is
        returned so _common counts gren_none_left), 'reload' (every fitting item still reloading)."""
        cs = self.cands(i)
        vf_ = getattr(self, "vfilt", None)
        if vf_ is not None and isinstance(target, dict): cs = [c for c in cs if vf_(c[3])]   # s8t332 (agent B, switch atitem)
        if not cs: return None
        if sol is None: sol = (self.ctx.bots.get(i) or {}).get("sol")
        live = [c for c in cs if self.left(i, sol, c[2]) > 0]
        if not live: return (cs[0][1], cs[0][2], cs[0][3], "none_left")
        st = None
        if target == INF:
            live = [c for c in live if self.inf_ok(c[3])]; st = STR_INF
            if not live: return None
        elif isinstance(target, dict):
            hurt = [c for c in live if (self.vdmg(c[2], target) or 0.0) >= self.vmin(c[2], target)]
            if not hurt:
                sp_ = [c for c in cs if (self.vdmg(c[2], target) or 0.0) >= self.vmin(c[2], target)]
                if sp_: return (sp_[0][1], sp_[0][2], sp_[0][3], "none_left")   # the items that hurt it are spent
                return (live[0][1], live[0][2], live[0][3], "ok")   # want_vehicle counts nodmg / weak for it
            live = hurt; st = target.get("str_type")
        if d is not None:
            inw = [c for c in live if itemuse.window(c[3])[0] <= d <= itemuse.window(c[3])[1]]
            if inw: live = inw
        live.sort(key=lambda c: (-(((c[3] or {}).get("str") or {}).get(st) or 0.0) if st else 0.0, c[0], c[1]))
        if now is not None:
            rdy = [c for c in live if self.ready.get((i, sol, c[2]), -1e9) <= now]
            if not rdy: return (live[0][1], live[0][2], live[0][3], "reload")
            live = rdy
        return (live[0][1], live[0][2], live[0][3], "ok")
    def _name_old(self, i):
        """v59z130 (USER 2026-11-18: 'the new secondary weapons (rifle grenades ...)'; FACT [V kits_XPack2.json]: GermanElite_Engineer carries
        K98RifleGrenade in slot 4 and no Grenade* - 'noitem' 12x this round): the kit item, from the item data of the running mod, that fires
        an exploding projectile an AI can aim (splash radius > 0, AI maxRange set - the explosive pack and mines have none) from a slot >= 4
        (the bazooka is slot 3); a hand grenade (charge-dependent) first. No item data: the name rule as before."""
        cand = []
        for ix, n in self.items.by_index(i).items():
            if not n: continue
            it = self.veh.item(n) if self.veh else None
            if it is None:
                if n.startswith("Grenade"): cand.append((0, ix, n))
                continue
            if (it.get("radius") or 0) > 0 and (it.get("att_splash") if it.get("att_splash") is not None else -1) >= 0 and it.get("ai_max") \
                    and (it.get("item_index") or 0) >= 4:
                cand.append((0 if it.get("heat_dependent") else 1, ix, n))
        if not cand: return (None, None)
        c = min(cand); return (c[1], c[2])
    def fixed(self, nm):
        """v59z130: a launcher with one muzzle velocity (no charge: 'heat_dependent' false - K98RifleGrenade 32 m/s, fuse 1.5 s): only the
        full-velocity shot exists, from the AI minRange (data) on"""
        it = self.veh.item(nm) if self.veh and nm else None
        return bool(it) and it.get("heat_dependent") is False
    def ammo(self, nm, dat):
        """v59z130: grenades per life = magSize x numOfMag (weapgen '_items': K98RifleGrenade 1 x 6) when known, else the item's mag"""
        w = getattr(self, "weapons", None); a = w.items_ammo(nm) if w is not None else None
        return a if a else int(dat.get("mag") or 3)
    def index(self, i): return self.name(i)[0]
    def data(self, nm):
        it = self.veh.item(nm) if self.veh else None
        return it or {"velocity": 25.0, "heat_add": 0.03, "ttl": 3.0, "ai_min": 5.0, "ai_max": 20.0, "fire_delay": 0.8, "mag": 3.0}
    def team(self, i): return self.hits.team.get(i)
    def _common(self, i, b, now, tgt, target=None):
        """shared checks -> (ix, name, d) or None (counted). s8t332 (switch grenpick): the item is picked for this target and distance (pick), its
        own count / reload / range window; the choice is kept in self.sel[i] for start(). Switch off: _common_old."""
        if not GRENPICK_ON or self.veh is None: return self._common_old(i, b, now, tgt)
        if now - self.last.get(i, -1e9) < COOLDOWN_S: return None
        lb_ = self.__dict__.get("lblk", {}).get(i)
        if lb_ and now - lb_[2] < LAUNCH_BLOCK_S and math.hypot(b["x"] - lb_[0], b["z"] - lb_[1]) < LAUNCH_BLOCK_M: self.ctx.inc("gren_spot_blocked"); return None
        if GRENBALL_ON and self.settle(i, now): self.ctx.inc("gren_wait_launch"); return None   # the last throw's launch not yet seen
        d = math.hypot(tgt[0] - b["x"], tgt[2] - b["z"])
        c = self.pick(i, target, d, now, b.get("sol"))
        if c is None: self.ctx.inc("gren_no_ap_item" if (target == INF and self.cands(i)) else "gren_no_item"); return None
        ix, nm, inf, st = c
        if st == "none_left": self.ctx.inc("gren_none_left"); return None
        if st == "reload": self.ctx.inc("gren_reload"); return None
        lo, hi = itemuse.window(inf); hi = _va.reach(inf, hi, target)   # s8t494 FAUSTREACH
        if not (lo <= d <= hi): self.ctx.inc("gren_range_far" if d > hi else "gren_range_near"); return None
        tm = self.team(i); safe_ = max(SAFE_M, SAFE_K * d)
        for j, o in self.ctx.bots.items():
            if j != i and o["kind"] == 2 and tm is not None and self.hits.team.get(j) == tm and math.hypot(o["x"] - tgt[0], o["z"] - tgt[2]) < safe_:
                self.ctx.inc("gren_teammate_near"); return None
        hr = getattr(self, "hrec", None)
        if hr is not None and tm is not None:
            for h in hr.H.values():
                if h.get("team") == tm and h.get("alive") and h.get("last") and math.hypot(h["last"][1] - tgt[0], h["last"][2] - tgt[2]) < safe_:
                    self.ctx.inc("gren_human_near"); return None
        self.sel[i] = (now, ix, nm)
        return ix, nm, d
    def _common_old(self, i, b, now, tgt):
        """shared checks -> (ix, name, d) or None (counted)."""
        if now - self.last.get(i, -1e9) < COOLDOWN_S: return None
        lb_ = self.__dict__.get("lblk", {}).get(i)   # v59z78: the launch line was blocked from this spot
        if lb_ and now - lb_[2] < LAUNCH_BLOCK_S and math.hypot(b["x"] - lb_[0], b["z"] - lb_[1]) < LAUNCH_BLOCK_M: self.ctx.inc("gren_spot_blocked"); return None
        if GRENBALL_ON and self.settle(i, now): self.ctx.inc("gren_wait_launch"); return None   # s8t332: the last throw's launch not yet seen
        ix, nm = self._name_old(i)
        if ix is None: self.ctx.inc("gren_no_item"); return None   # v59z73 diagnostics (s8t142: 2 throws, none of the soldier-target counters moved)
        dat = self.data(nm)
        if self.used.get((i, b.get("sol")), 0) >= self.ammo(nm, dat): self.ctx.inc("gren_none_left"); return None
        d = math.hypot(tgt[0] - b["x"], tgt[2] - b["z"])
        if not ((dat.get("ai_min") or 5.0) <= d <= MAX_M): self.ctx.inc("gren_range_far" if d > MAX_M else "gren_range_near"); return None
        tm = self.team(i); safe_ = max(SAFE_M, SAFE_K * d)
        for j, o in self.ctx.bots.items():
            if j != i and o["kind"] == 2 and tm is not None and self.hits.team.get(j) == tm and math.hypot(o["x"] - tgt[0], o["z"] - tgt[2]) < safe_:
                self.ctx.inc("gren_teammate_near"); return None
        hr = getattr(self, "hrec", None)   # v59z70 (review [V code]: only own BOTS were checked - the human players are not rows of ctx.bots)
        if hr is not None and tm is not None:
            for h in hr.H.values():
                if h.get("team") == tm and h.get("alive") and h.get("last") and math.hypot(h["last"][1] - tgt[0], h["last"][2] - tgt[2]) < safe_:
                    self.ctx.inc("gren_human_near"); return None
        return ix, nm, d
    def exposed(self, i, b, pl, now):
        """USER: no grenade while an enemy is shooting at the bot and it is not in cover. danger() = hit < 2 s / targeted / fired at
        toward us by a quick-killing enemy (perception.py, v36u); in cover = the cover (duck) phase of a fight from cover."""
        if self.perc is None: return False
        dg = self.perc.danger(i, b, now, self.hits)
        if not dg: return False
        in_cover = bool(pl.get("peek") and pl.get("poses") and pl.get("pose") == pl["poses"][1]) or bool(pl.get("ducked"))
        return not in_cover
    def want(self, i, b, pl, now):
        """soldier target of a FIGHT plan -> (d, kind) or None."""
        t = b.get("t"); self.track(i, b, now)
        if pl.get("vis"): self.vis_t[i] = now
        if t is None: self.ctx.inc("gren_no_target"); return None
        c = self._common(i, b, now, t, INF)   # s8t332: an item for a soldier (grenpick)
        if c is None: return None
        if self.exposed(i, b, pl, now): self.ctx.inc("gren_exposed"); return None
        kind = None; tm = self.team(i)
        mem = (self.perc.mem.get(tm) if self.perc else None) or {}
        n_near = sum(1 for e, v_ in mem.items() if not isinstance(e, tuple) and now - v_[3] < 2.0 and math.hypot(v_[0] - t[0], v_[2] - t[2]) <= CLUMP_R)
        if n_near >= CLUMP_N: kind = f"group of {n_near}"
        elif now - self.vis_t.get(i, 0) >= HIDDEN_S:
            tb_ = b.get("tb"); th = (self.ctx.bots.get(tb_) or {}).get("terr") if isinstance(tb_, int) else None   # target's terrain height (B field 17)
            kind = "high/hidden" if (th is not None and t[1] - 1.0 - th > HIGH_M) else "hidden"
        if kind is None and QUICK:   # v59z71: a visible lone enemy among / behind obstacles, at quick-throw range
            nm_ = c[1] if (GRENPICK_ON and self.veh is not None) else self.name(i)[1]   # s8t332: the item _common picked
            if nm_ and self.solve_quick(c[2], (b["y"] + self.fm.POSE_EYE["stand"]) - t[1], self.data(nm_)) is not None:
                oc_ = self.obst_cells(b, t)
                if oc_ >= OBST_CELLS: kind = f"visible behind {oc_} obstacle cells"
        if kind is None: self.ctx.inc("gren_visible_single"); return None   # a visible lone enemy in the open: use the gun
        return c[2], kind
    def want_vehicle(self, i, b, v, d, now):
        """vehicles.VehFight: a crewed enemy vehicle this bot sees; grenade splash must hurt it (damage table)."""
        # v59z122 (USER 2026-11-17, XPack2 Hellendoorn: 'infantry weren't throwing their grenades at vehicles?'. FACTS [V log 01:38-01:43]: 11
        # grenades thrown, 1 at a vehicle (a Schwimmwagen, damageMod 3.0), 0 at the Shermans / Panzer IVs; [V vehicles_XPack2.json] hand grenade
        # splash vs Sherman / Panzer IV / FlakPanzer 2.0, LVT4 3.0 - passes GREN_VEH_MIN_MOD 2.0; [V kits_XPack2.json] 41 of 58 kits carry a
        # Grenade*. The vehicle path counted none of its refusals, so why is not in the log): every refusal counted per reason (gren_veh_*) and
        # logged once per bot and vehicle every GRENVEH_LOG_S (GRENVEH lines, 60 in all) - diagnostics, no rule changed
        def why_(r, extra=""):
            self.ctx.inc("gren_veh_" + r); lk_ = self.__dict__.setdefault("_gvlog", {}); k_ = (i, v.get("root"))
            if now - lk_.get(k_, -1e9) > GRENVEH_LOG_S and self.ctx.stats.get("grenveh_log", 0) < 60:
                lk_[k_] = now; self.ctx.inc("grenveh_log"); self.ctx.log(f"GRENVEH bot{i} -> {v.get('name')} {d:.0f} m: no grenade - {r}{extra}")
            return False
        pk_ = GRENPICK_ON and self.veh is not None
        nm = self.name(i, v, d, now, b.get("sol"))[1] if pk_ else self.name(i)[1]   # s8t332: the item for this vehicle (grenpick)
        if nm is None or self.veh is None: return why_("noitem")
        x_ = f" [{nm} {(self.info(nm) or {}).get('cls', '?')}]" if pk_ else ""   # s8t332: GRENVEH lines name the item and its class
        dm = self.vdmg(nm, v)   # s8t332 (agent B): the hit side's armour when VehFight.want_at_item set it (vover), else veh.dmg as before
        if not dm: return why_("nodmg", f" ({nm} vs material {v.get('material')})" + x_)
        if dm < self.vmin(nm, v) and not (GRENVEH2_ON and d <= GREN_VEH_CLOSE_M and dm >= GREN_VEH_CLOSE_MOD and v.get("vtype") not in ("VTStationaryMG", "VTATGun")):   # v59z118; s8t447 GRENVEH2 (rule at GRENVEH2_ON)
            self.ctx.inc("gren_veh_weak"); return False
        if dm < self.vmin(nm, v): self.ctx.inc("gren_veh_close_weak")
        self.track(i, b, now)
        n0_ = dict(self.ctx.stats)
        c = self._common(i, b, now, (v["x"], v["y"], v["z"]), v)
        if c is None:
            r_ = next((k[5:] for k in ("gren_range_far", "gren_range_near", "gren_teammate_near", "gren_none_left", "gren_spot_blocked", "gren_no_item", "gren_reload", "gren_wait_launch") if self.ctx.stats.get(k, 0) > n0_.get(k, 0)), "cooldown")
            return why_(r_, x_)
        if pk_ and c[1] != nm: nm = c[1]; dm = self.vdmg(nm, v)   # s8t332: _common's pick (its own distance) is the one thrown
        pl = self.ctx.plan.get(i) or {}
        # v59z174 (USER 22:58: 'infantry was not using grenades on my tank'; FACT [V log 22:55-22:57] gren_veh_exposed +11, the tank's kills at 13-39 m):
        # the wind-up exposure rule keeps a soldier from throwing at a man who shoots at him; a vehicle this close that the grenade hurts (damage table,
        # GREN_VEH_MIN_MOD - Forgotten Hope's tanks are excluded there by their own data) is thrown at anyway - standing still under it is worse [D]
        if d > GREN_VEH_CLOSE_M and self.exposed(i, b, pl, now): self.ctx.inc("gren_exposed"); return why_("exposed", f" (danger: {pl.get('danger') or '?'})" + x_)
        if d <= GREN_VEH_CLOSE_M: self.ctx.inc("gren_veh_close")
        self.ctx.inc("gren_veh_try")
        gp = self.start(i, b, d, now, (v["x"], v["y"] + 0.5, v["z"]), f"vehicle {v['name']} (damageMod {dm})", root=v["root"])
        if gp is None: return False
        self.ctx.plan[i] = gp; return True
    def _g(self):
        try:
            from .vehicles import rocket_g; return rocket_g(self.ctx)
        except Exception: return G
    def solve(self, d, dh, dat):
        """-> (angle deg, speed, heat, flight s) for horizontal distance d, launch height above the target dh, or None.
        s8t332 (grenball): gravity x the projectile's gravityModifier (itemuse.gm_of: gen-10 data 1)"""
        vmax = dat.get("velocity") or 25.0; ttl = dat.get("ttl") or 3.0
        g_ = self._g() * (itemuse.gm_of(dat) if GRENBALL_ON else 1.0)
        if g_ <= 0: return None   # a straight-flying projectile has no lob
        for th_d in ANGLES:
            th = math.radians(th_d); den = 2 * math.cos(th) ** 2 * (d * math.tan(th) + dh)
            if den <= 0: continue
            v = math.sqrt(g_ * d * d / den); tof = d / (v * math.cos(th))
            if v <= vmax and tof <= ttl - FUSE_MARGIN_S: return th_d, v, v / vmax, tof
        return None
    def track(self, i, b, now):
        p = self.ph.get(i)
        if p is None or now - p[1][0] > 2.0: self.ph[i] = ((now, b["x"], b["z"]), (now, b["x"], b["z"]))
        elif now - p[1][0] >= 0.3: self.ph[i] = (p[1], (now, b["x"], b["z"]))
    def move_goal(self, i, b, now):
        """v59z71: where the bot runs on to during a throw: MOVE_M (or half) along its last 0.3 s+ of movement if that was MOVE_MIN_V or faster and
        the walking map is clear that far; None = it stood (it throws from where it is)"""
        p = self.ph.get(i)
        if p is None or now - p[1][0] > 1.0: return None
        dt = p[1][0] - p[0][0]; dx, dz = b["x"] - p[0][1], b["z"] - p[0][2]; L = math.hypot(dx, dz)
        if dt < 0.25 or L / max(dt, now - p[0][0]) < MOVE_MIN_V: return None
        nv = getattr(self.ctx, "nav", None)
        for m_ in (MOVE_M, MOVE_M / 2):
            gx, gz = b["x"] + dx / L * m_, b["z"] + dz / L * m_
            try:
                if nv is None or nv._clear(b["x"], b["z"], gx, gz): return gx, gz
            except Exception: return None
        return None
    def obst_cells(self, b, t):
        """blocked cells of the walking map as loaded on the line bot -> target (1 m steps, 1.5 m at both ends left out)"""
        nv = getattr(self.ctx, "nav", None)
        if nv is None: return 0
        g = getattr(nv, "grid0", None) or nv.grid; L = math.hypot(t[0] - b["x"], t[2] - b["z"]); n = max(2, int(L)); c = 0
        for q in range(1, n):
            u = q / n
            if 1.5 < L * u < L - 1.5:
                k = nv._k(b["x"] + (t[0] - b["x"]) * u, b["z"] + (t[2] - b["z"]) * u)
                if k is not None and g[k]: c += 1
        return c
    def solve_quick(self, d, dh, dat, vadd=0.0, full=False):
        """v59z71 full-velocity throw, flat solution, landing ROLL_M short of the target (it rolls on until the fuse ends) -> (angle deg, speed,
        1.0, fuse s) or None (closer than QUICK_MIN_M, out of reach, or still in the air FUSE_MARGIN_S before the fuse ends).
        v59z130: a fixed-velocity launcher (dat 'heat_dependent' False: rifle grenade) from its AI minRange, aimed AT the target (its fuse
        1.5 s leaves no roll [D]); a hand grenade as before.
        s8t332 (grenball): gravity x gravityModifier; ROLL_M short only when the item rolls (itemuse.rolls); the 4th value = the fuse for a rolling
        throw (it explodes at the fuse - the old plan), else the real flight dl / (v cos th) (the lead time on a moving vehicle); full=True ->
        (angle deg, speed, 1.0, lead s, flight s, fuse s). Switch off: the old values (4th = the fuse)."""
        fx_ = dat.get("heat_dependent") is False
        if d < ((dat.get("ai_min") or 0.0) if fx_ else QUICK_MIN_M): return None
        v = (dat.get("velocity") or 25.0) + max(QUICK_V_ADD[0], min(QUICK_V_ADD[1], vadd)); ttl = dat.get("ttl") or 3.0
        if GRENBALL_ON:
            rl_ = itemuse.rolls(dat); dl = d - ROLL_M if rl_ else d; g_ = self._g() * itemuse.gm_of(dat)
            if dl <= 0 or g_ <= 0: return None
        else: rl_ = not fx_; dl = d if fx_ else d - ROLL_M; g_ = self._g()
        a = g_ * dl * dl / (2.0 * v * v); disc = dl * dl - 4.0 * a * (a - dh)
        if a <= 0 or disc < 0: return None
        th = math.atan((dl - math.sqrt(disc)) / (2.0 * a)); fl_ = dl / (v * math.cos(th))
        if fl_ > ttl - FUSE_MARGIN_S: return None
        lead_ = fl_ if (GRENBALL_ON and not rl_) else ttl
        if full: return math.degrees(th), v, 1.0, lead_, fl_, ttl
        return math.degrees(th), v, 1.0, lead_
    def start(self, i, b, d, now, tgt=None, kind="", root=None):
        """-> a GREN plan or None. self.last[i] = now is the ATTEMPT throttle (COOLDOWN_S between plan starts, launched or not - as before); s8t332:
        the item = the one _common picked this tick (self.sel), else name(i, None, d) (the door throw: any item, the old order)"""
        t = tgt or b["t"]
        if GRENPICK_ON and self.veh is not None:
            if GRENBALL_ON and self.settle(i, now): self.ctx.inc("gren_wait_launch"); return None
            s_ = self.sel.get(i)
            if s_ and s_[0] == now: ix, nm = s_[1], s_[2]
            else:
                c_ = self.pick(i, None, d, now, b.get("sol"))
                if c_ is None or c_[3] != "ok": self.ctx.inc("gren_no_item" if c_ is None else "gren_" + c_[3]); return None
                ix, nm = c_[0], c_[1]
        else: ix, nm = self.name(i)
        dat = self.data(nm)
        dh = (b["y"] + self.fm.POSE_EYE["stand"]) - t[1]; self.last[i] = now
        mvg = self.move_goal(i, b, now) if MOBILE else None; vadd = 0.0
        if mvg:   # the bot's own speed along the throw adds to the grenade's [V replay: launch speeds up to 29 m/s]
            p_ = self.ph[i]; dt_ = max(0.25, now - p_[0][0]); L_ = math.hypot(t[0] - b["x"], t[2] - b["z"]) or 1.0
            vadd = ((b["x"] - p_[0][1]) * (t[0] - b["x"]) + (b["z"] - p_[0][2]) * (t[2] - b["z"])) / L_ / dt_
        s = self.solve_quick(d, dh, dat, vadd) if QUICK and not kind.startswith("door") else None; quick = s is not None   # v59z71
        if s is None and dat.get("heat_dependent") is not False: s = self.solve(d, dh, dat)   # v59z130: a fixed launcher has no charged lob
        if s is None: self.ctx.inc("gren_no_solution"); return None
        th, v, heat, tof = s; heat_cmd = max(0.04, heat - 0.5 * (dat.get("heat_add") or 0.03))   # release when heat reaches it (overshoot <= one step)
        if quick: self.ctx.inc("gren_quick")
        self.ctx.inc("gren_start"); self.ctx.inc("gren_kind_" + kind.split()[0].replace("/", "_"))
        if mvg: self.ctx.inc("gren_mobile")
        pl = dict(state="GREN", t0=now, tgt=t, d=d, dh=dh, th=th, v=v, heat=heat, heat_cmd=heat_cmd, tof=tof, kind=kind, root=root,
                  tb=b.get("tb") if root is None else ("V", root), ix=ix, wname=nm, fd=dat.get("fire_delay") or 0.8, quick=quick, mvg=mvg, vadd=vadd)
        if GRENPICK_ON or GRENBALL_ON:   # s8t332: what the item is (log, aim tolerance, draw wait, booking)
            inf = self.info(nm) or {}
            pl.update(cls=inf.get("cls") or ("hand_grenade" if nm and nm.startswith("Grenade") else "?"), radius=float(dat.get("radius") or 0.0),
                      fuse=dat.get("ttl"), sol=b.get("sol"), launcher=bool(inf.get("launcher")))
            if GRENPICK_ON: self.ctx.inc("gren_item_" + pl["cls"])
            if GRENBALL_ON: pl["draw"] = bool(inf.get("launcher"))
        return pl
    def step(self, i, b, pl, now):
        """One tick of a GREN plan. -> True while running, False when done."""
        ctx, fm = self.ctx, self.fm; mvg = pl.get("mvg")
        if mvg: ctx.send(f"mv {i} {mvg[0]:.2f} {mvg[1]:.2f} 1 {CTL_MS}")   # v59z71: keeps going (omni move; the look / aim stay as commanded)
        if pl.get("after"):
            if time.time() < pl["after"]:
                fire_ = 1 if (pl.get("quick") and time.time() < pl["rel_t"]) else 0   # v59z71 quick throw: Fire held QUICK_FIRE_S
                ctx.send(f"ctl {i} 0 0 {CTL_MS} {fire_} 0"); return True   # v52g: look inputs 0 during the AltFire hold (no aim controller, see below)
            ctx.send(f"aim {i} 0 0 0 0")
            if mvg: ctx.send(f"mv {i} 0 0 0 0")
            if not pl.get("quick"): ctx.send(f"ghrep {i}")
            return False
        if pl.get("root") and self.veh:   # vehicle: follow it, lead by the flight time
            v = self.veh.v.get(pl["root"])
            if v is None or not occupied(v): ctx.inc("gren_veh_gone"); ctx.send(f"aim {i} 0 0 0 0"); return False   # v59z167 (USER: no empty enemy vehicle is a target; was v52p); s8t347: + other human players (pcrew)
            n = math.hypot(v["fx"], v["fz"]) or 1.0; k = v.get("speed", 0.0) * pl["tof"]
            pl["tgt"] = (v["x"] + v["fx"] / n * k, v["y"] + 0.5, v["z"] + v["fz"] / n * k)
        t = pl["tgt"]; d = math.hypot(t[0] - b["x"], t[2] - b["z"])
        if abs(d - pl["d"]) > 1.0:   # target moved: new solution
            dh_ = (b["y"] + fm.POSE_EYE["stand"]) - t[1]; s = self.solve_quick(d, dh_, self.data(pl["wname"]), pl.get("vadd", 0.0)) if pl.get("quick") else None
            if s is None and self.data(pl["wname"]).get("heat_dependent") is not False:   # v59z71: a quick throw that left its range band (the bot moves) becomes the charged lob (v59z130: not a fixed launcher)
                s = self.solve(d, dh_, self.data(pl["wname"]))
                if pl.get("quick"): pl["quick"] = False; ctx.inc("gren_quick_to_lob")
            if s is None:
                ctx.inc("gren_no_solution"); ctx.send(f"aim {i} 0 0 0 0")
                if mvg: ctx.send(f"mv {i} 0 0 0 0")
                return False
            pl["th"], pl["v"], pl["heat"], pl["tof"] = s; pl["d"] = d; pl["heat_cmd"] = max(0.04, pl["heat"] - 0.015)
        dw_ = DRAW_S if (GRENBALL_ON and pl.get("draw")) else 0.0   # s8t332: a launcher's draw delay extends the time limits
        if now - pl["t0"] > AIM_MAX_S + 0.3 + dw_:
            ctx.inc("gren_not_ready"); ctx.log(f"GREN bot{i} not ready after {now - pl['t0']:.1f} s (item {self.items.current_name(i)}, pitch {pl.get('pitch')}, yaw err {pl.get('err')})")
            ctx.send(f"aim {i} 0 0 0 0"); hasattr(self.items, "drop") and self.items.drop(i, pl["ix"]); return False
        want_p = -fm.PITCH_SIGN * pl["th"] / fm.GUN_PITCH_K
        dx, dz = t[0] - b["x"], t[2] - b["z"]
        ctx.send(f"aim {i} {dx:.3f} {dz:.3f} {want_p:.3f} {CTL_MS}"); ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
        sel = self.items.select(i, pl["ix"], now)
        hd = b.get("ghd") if b.get("ghd") is not None else b["hd"]
        err = (math.degrees(math.atan2(dx, dz)) - hd + 180) % 360 - 180; pl["err"] = round(err, 1)
        H = self.human; rq = pl.get("prid"); body = (self.items.inv.get(i) or {}).get("body")
        if rq and rq in H._rep:
            pb = H._bytes(H._rep.pop(rq)); pl["prid"] = None; pl["pitch"] = struct.unpack("<f", pb)[0] if pb and len(pb) == 4 else None
        elif rq and now - pl.get("pt", now) > 0.3: H._rep.pop(rq, None); pl["prid"] = None; ctx.inc("gren_pitch_late")
        if body and not pl.get("prid"): pl["prid"] = H._req(body + 0x2B0, 4); pl["pt"] = now
        pitch = pl.get("pitch")
        tol_ = AIM_TOL_DEG
        if GRENBALL_ON:
            if pl.get("root") and d > 0:   # s8t332: a vehicle within the splash radius + pad (>= 1 deg, <= the old 4 deg)
                tol_ = min(AIM_TOL_DEG, max(VEH_TOL_MIN_DEG, math.degrees(math.atan((pl.get("radius", 0.0) + VEH_TOL_PAD_M) / d))))
            if dw_:   # s8t332: a launcher drawn DRAW_S after its select before the trigger (engineer.press)
                if sel and pl.get("sel_t") is None: pl["sel_t"] = now
                sel = sel and pl.get("sel_t") is not None and now - pl["sel_t"] >= DRAW_S
        ok = sel and abs(err) < tol_ and pitch is not None and abs(pitch - want_p) < PITCH_TOL
        late_ok = sel and now - pl["t0"] > AIM_MAX_S + dw_ and abs(err) < 1.5 * tol_ and pitch is not None and abs(pitch - want_p) < 2 * PITCH_TOL
        # v59z78 LAUNCH LINE (FACT [V s8t147 DODGEPRED + ROUND]: 2 of the 4 grenades whose real position was read lay 4 m and 9 m from their OWN
        # thrower 2.8 s after the launch; bot10 threw from window spot 690 'blocker within 3 m', its round's 'impact at 0.8 m' - the lob hit the wall
        # over the window and the grenade stayed in the room. No throw checked its own launch line): one game ray from the eye along the launch
        # direction (target bearing, lob angle) over LAUNCH_CLEAR_M must be free, else no grenade from this spot for LAUNCH_BLOCK_S [D]
        if LAUNCH_CHECK and pl.get("lclear") is None:
            lr = pl.get("lray")
            if lr is not None and ctx.ray_ready(lr[0]):
                r_ = ctx.ray_take(lr[0]).get("g"); pl["lray"] = None
                if r_ is not None:
                    pl["lclear"] = (r_[0] == 0)
                    if not pl["lclear"]:
                        ctx.inc("gren_launch_blocked"); self.__dict__.setdefault("lblk", {})[i] = (b["x"], b["z"], now)
                        if ctx.rn("gren_launch_blocked") <= 40: ctx.log(f"GREN bot{i} no throw: launch line (lob {pl['th']:.0f} deg) hits something {r_[1]:.1f} m out (kind {r_[0]}) at ({b['x']:.1f},{b['z']:.1f})")
                        ctx.send(f"aim {i} 0 0 0 0")
                        if mvg: ctx.send(f"mv {i} 0 0 0 0")
                        return False
            elif lr is None or now - lr[1] > 0.5:
                a_ = math.atan2(dx, dz); e_ = math.radians(pl["th"]); L_ = LAUNCH_CLEAR_M
                pl["lray"] = (ctx.ray_submit({"g": (i, (b["x"], b["y"] + fm.POSE_EYE["stand"], b["z"]), (L_ * math.cos(e_) * math.sin(a_), L_ * math.sin(e_), L_ * math.cos(e_) * math.cos(a_)))}), now)
            if pl.get("lclear") is None: return True
        if not (ok or late_ok): return True
        # v52g (s6t4: 6 of 26 launches 85-156 deg off although aligned at the start): the DLL aim steers by the camera yaw only < 250 ms after a
        # ROUND (aimw 3), else by the held item's matrix - the grenade moves in the throw wind-up, the controller chased it and turned the bot.
        # Aligned now -> aim OFF, look 0 for the hold (the body / camera keep this heading).
        ctx.send(f"aim {i} 0 0 0 0")
        if pl.get("quick"): ctx.send(f"ctl {i} 0 0 {CTL_MS} 1 0")   # v59z71: primary Fire = the full-velocity throw at once
        else: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); ctx.send(f"gheat {i} {pl['heat_cmd']:.3f} {GHEAT_MS}")
        k = (i, b.get("sol"))
        if GRENBALL_ON: n_ = self.used.get(k, 0) + 1   # s8t332: booked when the launch is seen (settle)
        else:
            self.used[k] = self.used.get(k, 0) + 1; n_ = self.used[k]
            if GRENPICK_ON and pl.get("wname"): k3_ = (i, b.get("sol"), pl["wname"]); self.used[k3_] = self.used.get(k3_, 0) + 1   # s8t332: per-item count
        ctx.inc("gren_throws")
        it_ = f" | item {pl.get('wname')} ({pl.get('cls')})" if GRENPICK_ON else ""   # s8t332: the GREN line names the item and its class
        ctx.log(f"GREN bot{i} -> {'QUICK ' if pl.get('quick') else ''}{'on the move ' if mvg else ''}{pl['kind']} target {pl['tb']} d {pl['d']:.1f} m dh {pl['dh']:+.1f} | lob {pl['th']:.0f} deg v {pl['v']:.1f} m/s heat {pl['heat']:.2f} "
                f"(cmd {pl['heat_cmd']:.2f}) flight {pl['tof']:.1f} s | pitch {pitch:+.2f} (want {want_p:+.2f}) yaw err {err:+.1f} | {now - pl['t0']:.2f} s to throw | grenade #{n_}{it_}")
        tw_ = time.time()
        # v52f MEASURED (s6t1 / s6t3 GRENLAUNCH): launch 1.41-1.76 s after the gheat for heat 0.52-0.67 = ~0.085 s per 0.03 heat step
        pl["aimcmd"] = f"aim {i} {dx:.3f} {dz:.3f} {want_p:.3f} {CTL_MS}"; pl["rel_t"] = tw_ + (QUICK_FIRE_S if pl.get("quick") else pl["heat"] / 0.03 * 0.09 + 0.3)
        dwy_ = getattr(ctx, "deathwhy", None)   # s8t509: about where and when it bursts
        if dwy_ is not None: dwy_.impact(str(pl.get("wname") or "grenade"), dwy_.hits.team.get(i), t[0], t[2], 8.0, pl["rel_t"] + pl["tof"] + 1.0)
        pl["after"] = pl["rel_t"] + pl["fd"] + 0.3   # [D] hold (<= 34 updates at >= 25/s) + fireDelay (data)
        w0_ = tw_
        if GRENBALL_ON and pl["rel_t"] - tw_ > LONG_CHARGE_S: w0_ = pl["rel_t"] - LONG_LEAD_S   # s8t332: a long charge launches after rounds.py's 2.5 s window from the press
        gw_ = (w0_, math.degrees(math.atan2(dx, dz)), b.get("hd"), b.get("ghd"))
        ctx.__dict__.setdefault("gren_watch", {})[i] = gw_   # rounds.py GRENLAUNCH
        if GRENBALL_ON:   # s8t332: the use is booked when rounds.py pops this watch (settle)
            inf_ = self.info(pl.get("wname")) or {}; dat_ = self.data(pl.get("wname"))
            rl_ = inf_.get("reload") if (dat_.get("mag") is not None and float(dat_.get("mag") or 0) == 1.0) else None
            self.pend[i] = dict(t=tw_, now=now, sol=b.get("sol"), nm=pl.get("wname"), gw=gw_, rnd=ctx.stats.get("rnd_all", 0), fd=pl["fd"], reload=rl_,
                                dl=max(CONFIRM_S, w0_ - tw_ + CONFIRM_S))
        return True
    def settle(self, i, now):
        """s8t332 (grenball): the pressed throw of bot i -> True while its launch is awaited. Launch seen (rounds.py popped the gren_watch entry of
        this press) -> booked (gren_confirmed); no launch CONFIRM_S after the watch time: the round recorder saw no round at all since the press
        (feed off / old DLL) -> booked as at the press before (gren_book_nowatch); else not booked (gren_unconfirmed) - after UNCONF_MAX of one item
        in this life it counts as spent (gren_unconf_spent)."""
        p = self.pend.get(i)
        if not p: return False
        ctx = self.ctx; gw = (ctx.__dict__.get("gren_watch") or {}).get(i)
        if gw is not p["gw"]:
            self.pend.pop(i, None)
            if gw is None: ctx.inc("gren_confirmed"); self.book(i, p)
            else: ctx.inc("gren_watch_replaced"); self.book(i, p)   # another press took the watch (not expected while pending): as before
            return False
        if time.time() - p["t"] < p["dl"]: return True
        self.pend.pop(i, None); ctx.gren_watch.pop(i, None)
        if ctx.stats.get("rnd_all", 0) == p["rnd"]: ctx.inc("gren_book_nowatch"); self.book(i, p); return False
        k3 = (i, p["sol"], p["nm"]); self.unconf[k3] = self.unconf.get(k3, 0) + 1; ctx.inc("gren_unconfirmed")
        if ctx.rn("gren_unconfirmed") <= 40: ctx.log(f"GREN bot{i} {p['nm']}: no launch seen {p['dl']:.1f} s after the press (unconfirmed {self.unconf[k3]} of {UNCONF_MAX}; item now {self.items.current_name(i)})")
        if self.unconf[k3] >= UNCONF_MAX: ctx.inc("gren_unconf_spent"); self.used[k3] = max(self.used.get(k3, 0), self.ammo(p["nm"], self.data(p["nm"])))
        return False
    def book(self, i, p):
        """s8t332: one launch of item p['nm'] by soldier p['sol']: the life's total (vehicles.want_door reads it) and the per-item count; a magSize-1
        launcher with a known reloadTime (gen 11) is ready again fireDelay + reloadTime after the press"""
        k = (i, p["sol"]); self.used[k] = self.used.get(k, 0) + 1
        if p.get("nm"):
            k3 = (i, p["sol"], p["nm"]); self.used[k3] = self.used.get(k3, 0) + 1
            if p.get("reload"): self.ready[k3] = p["now"] + (p.get("fd") or 0.0) + p["reload"]
