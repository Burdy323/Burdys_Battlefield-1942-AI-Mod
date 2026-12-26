"""s8t332 ONE ITEM CLASSIFIER FOR EVERY MOD (USER 2026-12-02: 'check to make sure that the bots know how to use equipment in Forgotten Hope (and
subsequently, any other mod that adds custom weapons/accessories) - such as the Rifle Grenades and AT Rifle Grenades'; FH Foy 2026-12-02: bots launched 0
satchels in the round, r332foy res_satchel).
Each kit item gets ONE class from the mod's own data (vehicles_<mod>.json 'items' + 'damage', weapons_<mod>.json), not from its name:
  firearm, melee           an item with damage cells in the weapons json (what weapons.best_firearm / melee_index use); 'at' = weapons.anti_armour_name
  at_launcher, ap_launcher a slot >= 4 projectile that is not charged by heat or leaves at >= LAUNCHER_MIN_V (rifle grenades, Panzerfaust, HEAT)
  hand_grenade, at_grenade a slot >= 4 projectile thrown with a charge (heat-dependent, slower than LAUNCHER_MIN_V)
  indirect                 a charged, not thrown item with AI indirect fire or AI minRange >= INDIRECT_MIN_M (FH knee mortar Mortar-G)
  timed_charge             slow (<= CHARGE_MAX_V), splash radius >= CHARGE_MIN_RADIUS_M, fuse TIMED_MIN_FUSE_S..TIMED_MAX_FUSE_S, not heat-dependent
  remote_charge            the same with a longer fuse (ExpPack 240 / 720 s: it waits for the Detonator)
  mine                     velocity <= MINE_MAX_V and fuse >= MINE_MIN_TTL_S (Landmine)
  heal / repair / detonator the exact names MedPack / RepairPack / Detonator (the game itself looks those names up)
  support                  no projectile, a projectile that dies at once, or one that hurts nothing (Binoculars, Spotter* airstrikes, *Deploy, AmmoPack)
  unknown                  no item data (a kit part: helmet, pack, Chutedisabler) or a projectile with no use above (FH SuicideBomb: 'selfkill')
Anti-armour ('at') = the item's direct or splash row passes the SAME test as weapons.anti_armour_name (share of the armour materials >= AT_MIN_SHARE2 and
mean cell >= AT_MIN_CELL, constants imported from weapons.py). 'at_main' = it is MEANT for armour: its AI strength against armour is above its strength
against infantry (data), or - no AI strength in the data - its direct hit is anti-armour (a shaped charge). Anti-personnel ('ap') = its splash cell
against a soldier defence > 0 and splash radius >= AP_MIN_RADIUS_M (materialDamage of slot >= 4 items is not in the data [U]: taken as > 0).
FACTS [V stage tools/vehdata.py gen 11 over modwork/FH + vehicles / weapons / kits_<mod>.json, 2026-12-03]:
  - FH hand grenades (GrenadeAllies / Axis, Grenade97, MillsGrenade ...): heat-dependent 25 m/s, fuse 3 s, radius 15, bounce, AI minRange 5, AI 'indirect 1'
    AND 'isThrown 1'; AI strength Infantry 5 / LightArmour 1; splash armour share 0.05 (not anti-armour).
  - Base game / XPack GrenadeAllies: splash armour share 0.62 mean 1.07 (PASSES the armour test), AI strength Heavy 1 / Light 2 / Infantry 2 -> not
    at_main: stays a hand grenade (base-game kit roles unchanged).
  - FH rifle grenades (G43Grenade, K98Grenade, No4Grenade ...): fixed 80 m/s, radius 6-10, AI 15-75 m, magSize 1 x numOfMag 1; SpringfieldGrenade the same
    with AI 'indirect 1' at 30-70 m (a fixed launcher the flat solver aims directly - NOT indirect here).
  - ArisakaGrenade: fixed 80 m/s, radius 1, direct row armour share 0.23 mean 3.98, AI Heavy 2 / Light 4 / Infantry 0, 1 x 6, reload 4 s -> at_launcher,
    not ap (radius 1). Panzerfaust30 / 100: 80 / 140 m/s, radius 1 / 3, AI Infantry 0 -> at_launcher.
  - GeballteLadung / No73 / RPG43: heat-dependent 15-20 m/s, radius 12-16, direct row anti-armour, AI Heavy 2 / Light 4 / Infantry 1, AI 'indirect 1' and
    'isThrown 1' -> at_grenade (thrown; hurts infantry too).
  - Mortar-G: heat-dependent 35 m/s, gravityModifier 0.5, AI 20-150 m, AI 'indirect 1', not thrown, fireInCameraDof 0 -> indirect.
  - Satchel / SatchelGer / SatchelBrit: 6 m/s, fuse 9 s, radius 12, no AI range; SatchelShort*: fuse 4 s, AI maxRange 10; Type99MagneticATGrenade fuse 8 s;
    Bangalore fuse 5 s, radius 15 (splash armour share 0.20 mean 8.9) -> timed_charge. ExpPack 6 m/s, fuse 720 s (FH) / 240 s (base) -> remote_charge.
  - FH SuicideBomb: 1 m/s, fuse 0.1 s, radius 25 -> 'unknown' + selfkill (it would explode in the thrower's hand).
  - Spotter* (airstrike callers): 60-80 m/s, projectile timeToLive 0; *Deploy: no damage at all; Binoculars / AmmoPack: no projectile -> support.
Gen-10 data (vehicles_<mod>.json made before modgen GEN_VER 11: no gm / bounce / coll / die_coll / reload / num_mag / cam_dof / ai_indirect / ai_thrown):
  gm -> GM_DEFAULT 1 (the engine default, the old grenade code's assumption); bounce -> heat-dependent (the old 'a charged throw rolls' rule); reload,
  num_mag -> None (ammo from weapons '_items' or the item's magSize); ai_indirect / ai_thrown -> False (indirect then = heat-dependent with AI minRange
  >= INDIRECT_MIN_M: Mortar-G still indirect). The classes of the base game / XPacks are the same with either generation.
API (agent B / grenade.py / kitsel.py): get(veh, weapons) -> ItemUse (memoised per data pair); ItemUse.item_info(name) -> dict or None,
classify(name) -> class, kit_classes(names) -> {name: class}, of_class(names, *classes) -> [(name, info)], at_item(name) (kit role 'at'),
window(info) (the grenade range window); module helpers gm_of(item dict), rolls(item dict), reach_m(...); charge_used(ctx, i, sol, name) /
charge_book(ctx, i, sol, name, n) - the one per-life charge count of breach.py and engineer.py (s8t332, agent B)."""
import math
from .weapons import AT_MIN_SHARE2, AT_MIN_CELL, armour_defs   # the anti-armour test of weapons.anti_armour_name - reused, not copied

CLASSES = ("firearm", "melee", "at_launcher", "ap_launcher", "hand_grenade", "at_grenade", "indirect", "timed_charge", "remote_charge", "mine",
           "heal", "repair", "detonator", "support", "unknown")
GREN_CLASSES = ("hand_grenade", "at_grenade", "ap_launcher", "at_launcher")   # what grenade.py may fire (indirect stays out until a live calibration)
AT_CLASSES = ("at_launcher", "at_grenade")
CHARGE_CLASSES = ("timed_charge", "remote_charge")
NAMED = {"MedPack": "heal", "RepairPack": "repair", "Detonator": "detonator"}   # exact names: the game looks them up (medic / engineer.idx)
LAUNCHER_MIN_V = 30.0       # [D spec] a heat-dependent item this fast is launched, not thrown (rifle grenades 80, Mortar-G 35; hand grenades 25 m/s)
AP_MIN_RADIUS_M = 3.0       # [D spec] splash radius that counts against soldiers (HEAT / Panzerfaust30 1 m: no)
INDIRECT_MIN_M = 20.0       # [D spec] a charged item whose AI minRange is this or more fires indirect (Mortar-G 20; hand grenades 5, GeballteLadung 10)
CHARGE_MAX_V = 10.0         # [D] slow charges: satchels / Bangalore / ExpPack 6 m/s [V]
CHARGE_MIN_RADIUS_M = 8.0   # [D] the charge rules of breach.charge_item (radius >= 8)
TIMED_MIN_FUSE_S = 2.0      # [D] a shorter fuse explodes in the thrower's hand (FH SuicideBomb 0.1 s, radius 25 [V])
TIMED_MAX_FUSE_S = 30.0     # [D spec] a longer fuse waits for a detonator (ExpPack 240 / 720 s [V])
MINE_MAX_V, MINE_MIN_TTL_S = 3.0, 60.0   # [D spec] Landmine 3 m/s (base) / 0.005 (FH), fuse 360 s [V]
GM_DEFAULT = 1.0            # gen-10 data has no gravityModifier: the engine default 1 [U], the old grenade code's assumption
MIN_RANGE_DEFAULT_M = 5.0   # an item without an AI minRange (ai_min None) - the old grenade default; a real 0.0 stays 0.0
LAUNCH_H_M = 1.6            # [D] launch height above the target for the reach estimate (standing eye)
G_FALLBACK = 14.2           # measured world gravity (vehicles.ROCKET_G_SEED median) when vehicles.py cannot be imported
INF_DEF = (40, 41, 42)      # soldier defence groups when the data has no 'infantry_def' (vehdata.INF_DEF)
STR_INF, STR_ARM = "Infantry", ("HeavyArmour", "LightArmour")
CACHE_MAX = 4


def _f(v, d=None):
    try: return None if v is None else float(v)
    except (TypeError, ValueError): return d


def gm_of(it):
    """projectile gravityModifier of a raw item dict (gen 11 'gm'); gen 10 / no item -> GM_DEFAULT"""
    g = _f((it or {}).get("gm"))
    return GM_DEFAULT if g is None else g


def rolls(it):
    """does a throw of this raw item dict roll on after it lands (grenade.py aims ROLL_M short)? Gen 11: the projectile bounces (response physics) and is
    thrown with a charge; gen 10 (no 'bounce') / no item: not a fixed-velocity launcher = the old rule (v59z71 / v59z130)"""
    it = it or {}
    if it.get("heat_dependent") is False: return False   # a fixed launcher is aimed AT the target (v59z130: K98RifleGrenade's 1.5 s fuse leaves no roll)
    if "bounce" in it: return bool(it.get("bounce"))
    return True


def g_world():
    try:
        from .vehicles import ROCKET_G_SEED
        s = sorted(ROCKET_G_SEED); return float(s[len(s) // 2])
    except Exception: return G_FALLBACK


def reach_m(v, gm=GM_DEFAULT, ttl=None, h=LAUNCH_H_M, roll=0.0, g=None):
    """horizontal reach of a launch at v m/s from h m above the target at the best angle (no drag, g = world g x gm), the flight ending before
    ttl - grenade.FUSE_MARGIN_S when a fuse is known; + roll (a throw that rolls on). None without a velocity."""
    v = _f(v)
    if not v or v <= 0: return None
    g = (g_world() if g is None else g) * (gm if gm is not None else GM_DEFAULT)
    try:
        from .grenade import FUSE_MARGIN_S as fm_
    except Exception: fm_ = 0.4
    tmax = (ttl - fm_) if (ttl and ttl > fm_) else None
    if g <= 0: return (v * ttl + roll) if ttl else None   # a straight flight (bullet-like): as far as it lives
    best = 0.0
    for a in range(0, 76):
        th = math.radians(a); vx, vy = v * math.cos(th), v * math.sin(th)
        t = (vy + math.sqrt(vy * vy + 2.0 * g * max(0.0, h))) / g
        if tmax is not None and t > tmax: continue
        best = max(best, vx * t)
    return best + roll


def window(info):
    """grenade range window (lo, hi) of an item_info dict: lo = AI minRange (MIN_RANGE_DEFAULT_M only when the data has none); hi = min(AI maxRange,
    reach) for a launcher, min(grenade.MAX_M, reach) for a thrown item (v59z70: hand grenades out to 55 m, beyond their AI maxRange). info None (no item
    data, the old 'Grenade*' name rule) -> (5, MAX_M)"""
    try:
        from .grenade import MAX_M as mx_
    except Exception: mx_ = 55.0
    if not info: return (MIN_RANGE_DEFAULT_M, mx_)
    lo = info.get("ai_min"); lo = MIN_RANGE_DEFAULT_M if lo is None else lo
    if info.get("launcher"): hi = info.get("ai_max") or mx_
    else: hi = mx_
    r = info.get("reach")
    if r is not None: hi = min(hi, r)
    return (lo, hi)


# s8t506 KITGREN. FACTS [V 14 server rounds, audit]: BF1918's hand grenades (GrenadeGer, F1Gren, MillsBomb: AI strength armour 7.5, infantry 4) hurt armour a little, so they are 'at_grenade' here and made 212 of its 491 kits 'at':
# 'KITSEL learned Frz_Soldier / Frz_Support / Ger_Soldier / Ger_Support = at' in every round. The riflemen and light machine gunners fell under the small AT share, the only 'assault' kit left was the officer (pistol, 55 m): 280 of
# 516 French and 143 of 378 German lives on Amiens, 0.07 hits a minute against 0.32 (rifle) and 0.74 (scout). RULE [D] (switch kitgren): a grenade the game's AI also throws at men (infantry strength KITGREN_INF or more; true
# anti-tank grenades have 1.0) does not make a KIT anti-tank. Throwing it at a vehicle stays as it is. 0 = as before
try:
    from . import switches as _sw506i
    KITGREN_ON = _sw506i.flag("kitgren", True)
except Exception: KITGREN_ON = True
KITGREN_INF = 3.0


class ItemUse:
    """item classes for one (vehicle data, weapon data) pair; item_info is memoised per lower-case name (static data)"""
    def __init__(self, veh, weapons=None):
        self.veh, self.weapons = veh, weapons
        self.data = getattr(veh, "data", None) or {}
        self.db = getattr(weapons, "db", None) or {}
        a_ = getattr(weapons, "_armour", None) if weapons is not None else None
        self.arm = set(a_) if a_ is not None else (armour_defs(self.db) if self.db else set())
        self.inf = [str(x) for x in (self.data.get("infantry_def") or INF_DEF)]
        self.dtab = self.data.get("damage") or {}
        self._memo = {}

    # ---- rows of the damage table ----
    def _row(self, a):
        try: a = int(a)
        except (TypeError, ValueError): return None
        return None if a < 0 else (self.dtab.get(str(a)) or {})

    def _row_at(self, a):
        """the anti_armour_name test on one attack row"""
        row = self._row(a)
        if not row or not self.arm: return False
        nz = [row.get(d) for d in self.arm if row.get(d)]
        return bool(nz) and len(nz) >= AT_MIN_SHARE2 * len(self.arm) and sum(nz) / len(nz) >= AT_MIN_CELL

    def _row_inf(self, a):
        row = self._row(a)
        return max([row.get(d) or 0.0 for d in self.inf] or [0.0]) if row else 0.0

    def _item(self, name):
        try: return self.veh.item(name) if self.veh is not None else None
        except Exception: return None

    def _w(self, name, tpl):
        w = self.db.get(name) if name else None
        if not isinstance(w, dict) and tpl: w = self.db.get(tpl)
        return w if isinstance(w, dict) else None

    def _ammo(self, name, tpl, it, gen11):
        w = self.weapons; a = None
        if w is not None and hasattr(w, "items_ammo"):
            try: a = w.items_ammo(name) or (w.items_ammo(tpl) if tpl and tpl != name else None)
            except Exception: a = None
        mag = _f((it or {}).get("mag"))
        if not a and mag and mag > 0:
            nm_ = _f((it or {}).get("num_mag")) if gen11 else None
            a = int(mag * max(1.0, nm_ or 1.0))
        return a

    # ---- the classifier ----
    def item_info(self, name):
        if not name: return None
        k = name.lower()
        if k in self._memo: return self._memo[k]
        r = self._info(name); self._memo[k] = r
        return r

    def variants(self, name):
        """FH random kit items: the kit names 'RandomGerGrenadier100Faust', the data holds 'RandomGerGrenadier100Faust1'..'3' (items) or
        'RandomMarineEngineer1'..'3' (weapons json) [V vehicles_FH / weapons_FH.json]: the variant names (template case), [] for a plain item"""
        k = (name or "").lower(); n = len(k); out = []
        if not k: return out
        for kk, it in (self.data.get("items") or {}).items():
            if len(kk) > n and kk.startswith(k) and kk[n:].isdigit(): out.append((it or {}).get("name") or kk)
        seen = {x.lower() for x in out}
        for kk in self.db:
            if len(kk) > n and kk.lower().startswith(k) and kk[n:].isdigit() and kk.lower() not in seen: out.append(kk)
        return sorted(out, key=str.lower)

    def _random(self, name, vs):
        """a random kit item = the class its variants share ('unknown' when they differ); 'at' / 'ap' only when every variant has it"""
        infs = [self.item_info(x) for x in vs]
        infs = [x for x in infs if x]
        cl = {x["cls"] for x in infs}
        cls = cl.pop() if len(cl) == 1 else "unknown"
        return dict(name=name, key=name.lower(), data=False, gen=infs[0]["gen"] if infs else 10, cls=cls, variants=[x["name"] for x in infs],
                    variant_cls={x["name"]: x["cls"] for x in infs}, at=bool(infs) and all(x["at"] for x in infs),
                    at_main=bool(infs) and all(x["at_main"] for x in infs), ap=bool(infs) and all(x["ap"] for x in infs), selfkill=False,
                    slot=None, velocity=None, fuse=None, ttl=None, radius=0.0, gm=GM_DEFAULT, gm_known=False, bounce=False, rolls=False, reload=None,
                    mag=None, num_mag=None, ammo=None, ai_min=None, ai_max=None, str={}, str_inf=0.0, str_arm=0.0, heat=False, launcher=False,
                    thrown=False, indirect=False, cam_dof=None, fire_delay=None, at_direct=False, inf=0.0, inf_direct=0.0, reach=None,
                    why="random pick of " + ", ".join(f"{x['name']} ({x['cls']})" for x in infs))

    def _info(self, name):
        it = self._item(name)
        tpl = (it or {}).get("name") or name
        w = self._w(name, tpl)
        if it is None and w is None and name not in NAMED:
            vs = self.variants(name)
            if vs: return self._random(name, vs)
        gen11 = bool(it) and "gm" in it
        heat = bool((it or {}).get("heat_dependent"))
        v = _f((it or {}).get("velocity")); ttl = _f((it or {}).get("ttl")); rad = _f((it or {}).get("radius"), 0.0) or 0.0
        slot = (it or {}).get("item_index")
        try: slot = int(slot) if slot is not None else None
        except (TypeError, ValueError): slot = None
        st_ = {kk: (_f(vv, 0.0) or 0.0) for kk, vv in ((it or {}).get("ai_strength") or {}).items()}
        s_inf = st_.get(STR_INF, 0.0); s_arm = max([st_.get(x, 0.0) for x in STR_ARM] or [0.0])
        a_dir, a_spl = (it or {}).get("att_direct"), (it or {}).get("att_splash")
        at_d, at_s = self._row_at(a_dir), self._row_at(a_spl)
        inf_s = self._row_inf(a_spl) if rad > 0 else 0.0
        inf_d = self._row_inf(a_dir)
        launcher = (not heat) or (v is not None and v >= LAUNCHER_MIN_V)
        thrown_ai = bool((it or {}).get("ai_thrown"))
        ai_min = _f((it or {}).get("ai_min")); ai_max = _f((it or {}).get("ai_max"))
        indirect = heat and not thrown_ai and (bool((it or {}).get("ai_indirect")) or (ai_min or 0.0) >= INDIRECT_MIN_M)
        gm = gm_of(it); rl = rolls(it) and not launcher if it else True
        at = at_d or at_s
        at_main = at and ((s_arm > s_inf) if (s_arm or s_inf) else at_d)
        ap = inf_s > 0 and rad >= AP_MIN_RADIUS_M
        info = dict(name=tpl, key=name.lower(), data=it is not None, gen=11 if gen11 else 10, slot=slot, velocity=v, fuse=ttl, ttl=ttl, radius=rad,
                    gm=gm, gm_known=gen11, bounce=bool(it.get("bounce")) if (it and "bounce" in it) else heat, rolls=rl,
                    reload=_f((it or {}).get("reload")) if gen11 else None, mag=_f((it or {}).get("mag")),
                    num_mag=_f((it or {}).get("num_mag")) if gen11 else None, ammo=self._ammo(name, tpl, it, gen11),
                    ai_min=ai_min, ai_max=ai_max, str=st_, str_inf=s_inf, str_arm=s_arm, heat=heat, launcher=launcher, thrown=not launcher,
                    indirect=indirect, cam_dof=(it or {}).get("cam_dof") if gen11 else None, fire_delay=_f((it or {}).get("fire_delay")),
                    at=at, at_direct=at_d, at_main=at_main, ap=ap, inf=inf_s, inf_direct=inf_d, selfkill=False, reach=None, cls="unknown", why="",
                    variants=[], variant_cls={})
        if v and v > 0 and it is not None:
            info["reach"] = reach_m(v, gm, ttl, roll=(self._roll_m() if rl else 0.0))
        cls, why = self._cls(name, tpl, it, w, info)
        info["cls"], info["why"] = cls, why
        if cls in ("firearm", "melee") and w is not None:   # firearms: the brain's own anti-armour rule
            try: info["at"] = bool(self.weapons.anti_armour_name(tpl if tpl in self.db else name)) if self.weapons is not None else False
            except Exception: pass
            info["at_main"] = info["at"]
        return info

    @staticmethod
    def _roll_m():
        try:
            from .grenade import ROLL_M; return ROLL_M
        except Exception: return 10.0

    def _cls(self, name, tpl, it, w, f):
        nm_ = NAMED.get(name) or NAMED.get(tpl)
        if nm_: return nm_, "exact name (the game looks it up)"
        if w is not None and w.get("cells"):
            if (isinstance(w.get("magSize"), int) and w["magSize"] < 0) or w.get("altMelee"): return "melee", "weapons json melee (magSize < 0 / altMelee)"
            return "firearm", "weapons json damage cells"
        if it is None: return "unknown", "no item data (kit part)"
        v, ttl, rad = f["velocity"], f["ttl"], f["radius"]
        if not v or v <= 0: return "support", "no projectile / velocity"
        if ttl is not None and ttl <= 0: return "support", "projectile dies at once (timeToLive 0)"
        harmless = not f["at"] and f["inf"] <= 0 and f["inf_direct"] <= 0 and not rad
        if harmless: return "support", "hurts nothing (no soldier / armour damage, no splash)"
        slot = f["slot"]
        if slot is not None and 0 <= slot < 4:   # slots 1-3 = knife / pistol / primary: a weapon even without a weapons json entry
            return ("melee", "slot < 4, short-lived slow projectile") if (ttl is not None and ttl < 0.2 and v < 100.0) else ("firearm", "slot < 4 (no weapons json entry)")
        heat = f["heat"]
        if v <= MINE_MAX_V and ttl is not None and ttl >= MINE_MIN_TTL_S and rad > 0: return "mine", "slow, long-lived explosive"
        a_spl = it.get("att_splash")
        if v <= CHARGE_MAX_V and rad >= CHARGE_MIN_RADIUS_M and a_spl is not None and a_spl >= 0 and not heat and ttl is not None and ttl > 0:
            if ttl > TIMED_MAX_FUSE_S: return "remote_charge", f"slow charge, fuse {ttl:g} s (detonator)"
            if ttl >= TIMED_MIN_FUSE_S: return "timed_charge", f"slow charge, fuse {ttl:g} s"
            f["selfkill"] = True
            return "unknown", f"slow charge with a {ttl:g} s fuse, radius {rad:g} m - explodes in the thrower's hand (selfkill)"
        if f["indirect"]: return "indirect", "charged, not thrown, AI indirect / minRange >= %g" % INDIRECT_MIN_M
        if f["launcher"]:
            if f["at_main"]: return "at_launcher", "launched, meant for armour"
            if f["ap"]: return "ap_launcher", "launched, splash hurts soldiers"
            if f["at"]: return "at_launcher", "launched, hurts armour"
            return "unknown", "launched, no soldier splash and not anti-armour"
        if f["at_main"]: return "at_grenade", "thrown, meant for armour"
        if f["ap"]: return "hand_grenade", "thrown, splash hurts soldiers"
        if f["at"]: return "at_grenade", "thrown, hurts armour"
        return "unknown", "thrown, no soldier splash and not anti-armour"

    def classify(self, name):
        inf = self.item_info(name)
        return inf["cls"] if inf else "unknown"

    def kit_classes(self, names):
        """{name: class} for a kit's item names (kit parts -> 'unknown')"""
        return {n: self.classify(n) for n in (names or ()) if n}

    def of_class(self, names, *classes):
        """[(name, info)] of the kit's items in these classes, kit order"""
        out = []
        for n in (names or ()):
            inf = self.item_info(n) if n else None
            if inf and inf["cls"] in classes: out.append((n, inf))
        return out

    def at_item(self, name):
        """kitsel role 'at' (s8t332): an AT launcher / AT grenade, or a timed charge whose blast passes the armour test (satchels, Type 99 magnetic)"""
        inf = self.item_info(name)
        if not inf: return False
        if KITGREN_ON and inf["cls"] == "at_grenade" and (inf.get("str_inf") or 0.0) >= KITGREN_INF: self.kitgren = getattr(self, "kitgren", 0) + 1; return False   # s8t506 KITGREN
        return inf["cls"] in AT_CLASSES or (inf["cls"] == "timed_charge" and bool(inf["at"]))

    def window(self, name):
        return window(self.item_info(name))


_CACHE = {}


# s8t332 (agent B) ONE CHARGE COUNT PER LIFE: breach.py (doors / wire) and engineer.py (timed charges at guns and vehicles, switch timedcharge) throw
# the same kit items (FH Satchel / Type99MagneticATGrenade pass both rules [V vehicles_FH.json]); each booked its own count (breach.used per bot,
# engineer.packs_used per bot) so a man could throw his 2 satchels at a gun and then be sent to a door with '2 left'. Now both book every confirmed
# launch here, per (bot, soldier object = life, item name lower case), in ctx.charges_used.
def charge_used(ctx, i, sol, name):
    """launches of item 'name' booked for bot i in the life of soldier object sol (0 when none)"""
    c = getattr(ctx, "__dict__", {}).get("charges_used") or {}
    return c.get((i, sol, (name or "").lower()), 0)


def charge_book(ctx, i, sol, name, n=1):
    """book n launches of item 'name' for bot i / soldier sol -> the new total"""
    c = ctx.__dict__.setdefault("charges_used", {}); k = (i, sol, (name or "").lower())
    c[k] = c.get(k, 0) + n
    return c[k]


def get(veh, weapons=None):
    """the memoised classifier of this (vehicle data, weapon data) pair - a new json (mod switch) gets a new one"""
    k = (id(getattr(veh, "data", None)), id(getattr(weapons, "db", None)), id(veh), id(weapons))
    iu = _CACHE.get(k)
    if iu is None:
        if len(_CACHE) >= CACHE_MAX: _CACHE.clear()
        iu = _CACHE[k] = ItemUse(veh, weapons)
    return iu
