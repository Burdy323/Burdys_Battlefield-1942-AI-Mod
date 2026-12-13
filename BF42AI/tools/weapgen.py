"""v56 (USER 2026-11-02 stage 2: game data for every mod automatically). weapons_<mod>.json entries for every HandFireArms template, from the
game files instead of live tplprops reads. FACTS [game data, Objects/HandWeapons/*/Objects.con + Common/Weapons.con, Game/materialManager*.con]:
the firearm template carries magSize, numOfMag, reloadtime, roundOfFire, zoomFov, velocity, setFireDev (3), setDevMod (3), setMinDev,
setTurnDev (4), setSpeedDev (4), setMiscDev (3), projectileTemplate, aiTemplate; the projectile carries material, timeToLive (CRD_x/value/..),
gravityModifier, radius, minDamage, distToStartLoseDamage, distToMinDamage; materialManagerdefine.con gives each material's materialDamage;
the damage table (materialManager settings / damage_system) gives cell[att][def]. Same keys as the live-read weapons_bf1942.json (weapons.py
docstring); 'cells' = the att row of the projectile material, 'soldierCells' = defs 40 / 41 / 42. A value the files do not set is left out
(the live json holds the game's defaults for those - [U] defaults). Checked against the 16 live-read base-game weapons (tools/modgen.py)."""
import os, re

def _f(v):
    try: return float(str(v).split("/")[0])
    except (TypeError, ValueError): return None

def _num(v):
    x = _f(v)
    return int(x) if x is not None and x == int(x) and abs(x) < 1e6 else x

def material_damage(game_dir):
    """{material: materialDamage} from every materialManagerdefine*.con under game_dir"""
    out = {}; cur = None
    for dp, _, fs in os.walk(game_dir):
        for f in fs:
            if not (f.lower().startswith("materialmanagerdefine") and f.lower().endswith(".con")): continue
            for line in open(os.path.join(dp, f), encoding="latin1"):
                p = line.split()
                if len(p) < 2: continue
                k = p[0].lower()
                if k == "materialmanager.material": cur = p[1]
                elif k == "materialmanager.materialdamage" and cur is not None: out[cur] = _f(p[1])
    # v59z130 (XPack2 Shotgun: material 259 had no materialDamage - FACT [V XPack2 Game.rfa]: XPack2 sets it inside damage_system/Shotgun.con
    # ('MaterialManager.material 259' ... 'materialDamage 5'), no define file does): a material no define file sets takes the value from the
    # other .con files under game_dir (sorted walk; a define value is never replaced - base-game values unchanged)
    extra = {}
    for dp, _, fs in sorted(os.walk(game_dir)):
        for f in sorted(fs):
            if not f.lower().endswith(".con") or f.lower().startswith("materialmanagerdefine"): continue
            cur = None
            for line in open(os.path.join(dp, f), encoding="latin1"):
                p = line.split()
                if len(p) < 2: continue
                k = p[0].lower()
                if k == "materialmanager.material": cur = p[1]
                elif k == "materialmanager.materialdamage" and cur is not None and cur not in out and _f(p[1]) is not None: extra.setdefault(cur, _f(p[1]))
    out.update(extra)
    return out

def _block(path, name):
    """lines of the 'ObjectTemplate.create <type> <name>' block in path (to the next create), lowercase-keyed splits"""
    out = []; on = False
    try:
        for line in open(path, encoding="latin1"):
            p = line.split()
            if not p: continue
            k = p[0].lower()
            if k == "objecttemplate.create":
                if on: break
                on = len(p) >= 3 and p[2].lower() == name.lower(); continue
            if on and k not in ("rem", "beginrem", "endrem"): out.append(p)
    except OSError: pass
    return out

_ad = {}
def ALLDEF(dmg):
    k = id(dmg)
    if k not in _ad: _ad[k] = sorted({g for r in dmg.values() for g in r}, key=int)
    return _ad[k]

def build(T, dmg, mdmg):
    """T = vehdata.parse_templates()[0]; dmg = vehdata.damage_table(); mdmg = material_damage() -> {template name: entry}"""
    out = {}
    lists = {"setfiredev": ("fireDev", 3), "setdevmod": ("devMod", 3), "setturndev": ("turnDev", 4), "setspeeddev": ("speedDev", 4), "setmiscdev": ("miscDev", 3)}
    for key, t in T.items():
        if t["type"].lower() != "handfirearms": continue
        pr = t["props"]; ix = _f((pr.get("itemindex") or [None])[0])
        # v56: kit slots >= 4 (grenades 4, explosive pack 4, mines / binoculars / medpack 5, repair 6, detonator 11 - game data) are not guns;
        # weapons.best_firearm treats any entry with damage cells as a firearm, the live-read bf1942 file has none of them
        if ix is not None and ix >= 4: continue
        e = {"source": "game files (tools/weapgen.py)"}
        for k, name in (("magsize", "magSize"), ("numofmag", "numOfMag"), ("reloadtime", "reloadTime"), ("roundoffire", "roundOfFire"),
                        ("zoomfov", "zoomFov"), ("velocity", "velocity")):
            if k in pr and _f(pr[k][0]) is not None: e[name] = _num(pr[k][0])
        if "setmindev" in pr and _f(pr["setmindev"][0]) is not None: e["minDev"] = _num(pr["setmindev"][0])
        # v59z142 (USER 2026-11-20: the dispersion logic for all weapons, mod to mod). FACT [V objects.rfa bf1942 + FH]: 'ObjectTemplate.fireOnce 1'
        # is set on the single-shot weapons (K98, Colt ...) and absent on the automatic ones (Mp40, Thompson ...) - the game's own fire mode.
        # Always written (0 = absent) so the brain can tell 'automatic' from 'old file without the key'
        e["fireOnce"] = 1 if ("fireonce" in pr and str(pr["fireonce"][0]).strip().lower() in ("1", "c_true", "true", "1.0")) else 0   # 'c_True' seen in some mods' files
        for k, (name, n) in lists.items():
            if k in pr and len(pr[k]) >= n and all(_f(x) is not None for x in pr[k][:n]): e[name] = [_num(x) for x in pr[k][:n]]
        pj = (pr.get("projectiletemplate") or [None])[0]
        if pj:
            e["projectileTemplate"] = pj; P = (T.get(pj.lower()) or {}).get("props", {})
            if "material" in P:
                m = str(int(_f(P["material"][0]))); e["material"] = int(m)
                if mdmg.get(m) is not None: e["materialDamage"] = mdmg[m]
                row = dmg.get(m)
                if row:   # every defence group of the table, 0 where this row sets none (= the live matdump row)
                    e["cells"] = {g: row.get(g, 0.0) for g in ALLDEF(dmg)}; e["soldierCells"] = {g: row[g] for g in ("40", "41", "42") if g in row}
            for k, name in (("gravitymodifier", "gravityModifier"), ("radius", "radius"), ("mindamage", "minDamage"),
                            ("disttostartlosedamage", "distToStartLoseDamage"), ("disttomindamage", "distToMinDamage")):
                if k in P and _f(P[k][0]) is not None: e[name] = _num(P[k][0])
            if "timetolive" in P:
                parts = P["timetolive"][0].split("/")
                if len(parts) >= 2 and _f(parts[1]) is not None: e["timeToLive"] = _num(parts[1])
        # v59z130 (USER 2026-11-18: 'make sure bots know how to use Shotguns in XPack 2 ... along with the new secondary weapons (rifle grenades,
        # throwable knives) ... learned with each new mod loading'). FACTS [V XPack2 Objects.rfa]: Shotgun = 5 x 'addFireArmsPosition <pos> <rot>'
        # (rot 0/-1/0, -0.5/1/0, 0.5/1/0, -1/-0.5/0, 1/-0.5/0) and setBlastAmmoCount 1 - one trigger pull fires a projectile per position;
        # CommandoKnife / EliteKnife = a magSize 5 throw (CommandoKnifeThrowProjectile, velocity 30, no gravityModifier) with a child FireArms
        # 'CommandoKnifeStab' (magSize -1, setInputFire c_PIAltFire) = the stab on AltFire. Props keep only the first value of a key, so the
        # positions are counted from the template's own block. 'pellets' = [[yaw, pitch] per position] when there are 2 or more;
        # 'altMelee' = a child FireArms with magSize < 0 and AltFire input ('stabMaterial' = its projectile material); 'thrown' = the projectile
        # sets no gravityModifier and the gun velocity is under THROWN_V_MAX
        pos = [q for q in _block(t.get("file", ""), t["name"]) if q[0].lower() == "objecttemplate.addfirearmsposition"]
        if len(pos) >= 2:
            rots = []
            for q in pos:
                r_ = [_f(x) for x in (q[2].split("/") if len(q) > 2 else [])]
                rots.append([r_[0] or 0.0, r_[1] or 0.0] if len(r_) >= 2 and None not in r_[:2] else [0.0, 0.0])
            e["pellets"] = rots
        for ch in t.get("children") or []:
            C = T.get(ch) or {}; cp = C.get("props", {})
            if (C.get("type") or "").lower() == "firearms" and _f((cp.get("magsize") or [None])[0]) is not None and _f(cp["magsize"][0]) < 0 \
                    and "altfire" in str((cp.get("setinputfire") or [""])[0]).lower():
                sp_ = (cp.get("projectiletemplate") or [None])[0]
                SP = (T.get(str(sp_).lower()) or {}).get("props", {})
                # s8t332 (USER FH Iwo 2026-12-02 equipment check). FACT [V FH objects/handweapons/katana]: the Katana's AltFire child KatanaYellFireArm
                # fires YellProjectile (hasCollisionPhysics 0, material 60, a banzai yell) - the real cut is Fire; the old rule took the yell as the
                # stab, so a Katana bot pressed AltFire and did no damage. Now: an AltFire child counts as the stab only when its projectile collides
                # and its material hurts soldiers (a damage row with a soldier cell > 0, materialDamage > 0 where known)
                coll_ = _f((SP.get("hascollisionphysics") or SP.get("sethascollisionphysics") or ["1"])[0])
                sm_ = str(int(_f(SP["material"][0]))) if ("material" in SP and _f(SP["material"][0]) is not None) else None
                hurt_ = sm_ is not None and any((dmg.get(sm_) or {}).get(g, 0.0) > 0.0 for g in ("40", "41", "42")) and (mdmg.get(sm_) is None or mdmg.get(sm_) > 0)
                if coll_ == 0 or not hurt_: e["noAltMelee"] = C.get("name"); continue
                e["altMelee"] = C.get("name")
                if sm_ is not None: e["stabMaterial"] = int(sm_)
        if pj and e.get("velocity") is not None and float(e["velocity"]) < THROWN_V_MAX and "gravityModifier" not in e and not e.get("radius"):
            e["thrown"] = True
        out[t["name"]] = e
    # v59z130: kit items in slots >= 4 that fire a projectile (grenades, rifle grenades, explosive packs): ammo only, under '_items' (no top-level
    # entry - weapons.best_firearm must not see them as guns)
    it = {}
    for key, t in T.items():
        if t["type"].lower() != "handfirearms": continue
        pr = t["props"]; ix = _f((pr.get("itemindex") or [None])[0])
        if ix is None or ix < 4: continue
        a = {k2: _num(pr[k][0]) for k, k2 in (("magsize", "magSize"), ("numofmag", "numOfMag")) if k in pr and _f(pr[k][0]) is not None}
        if a: it[t["name"]] = a
    if it: out["_items"] = it
    return out

THROWN_V_MAX = 60.0   # [D] v59z130: a hand projectile slower than this with no gravityModifier set is thrown (knife 30, grenades 25; guns 200+)
