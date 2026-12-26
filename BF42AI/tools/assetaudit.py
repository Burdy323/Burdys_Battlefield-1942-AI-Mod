"""assetaudit.py - s8t344 ASSET AUDIT at map build (USER 2026-12-05 after the FH_Battle_Of_Stalingrad quick test: 'make sure the fix is built into the map
generator so this doesn't happen again. I'm noticing that a lot of maps routinely have vehicles/emplacements that bots don't board or recognize. Ideally
this is fixed so bots automatically recognize any vehicle/emplacement on any map automatically').
WHY. FACTS [V session scratchpad t344 usage344.py over all 150 brain logs 2026-11-20..12-05 (VEHS crew samples, GUNNER mounts)]: templates with many
samples and NO bot aboard: FH Stalingrad Howitzer105mm (2 at the Soviet base, 14 samples), Broodseinde 6in26cwt / Ger150er_Batterie / L24Fahrpanzer /
Flammenbunker / Vickers_MG_Graben / Stationary_Parabellum; low: FH Omaha Defgun150mm 4.7 %, Mimoyecques Wasserfall 4.2 %, Foy mortars 8 %. The brain
RECOGNISED them all (GUNUSE vehicle gun lines, VEHPROFILE field_gun / gun / mg) - what it lacked was a REASON: a gun was worth a man only for known enemies
in its arc with a free man within 25 m, or to defend a point the team holds within 200 m. The Stalingrad howitzers stand at the Soviet base (not
capturable), every objective is across the river (the Docks 200 m off, inside their +-20 deg arc and 300 m soldier range) - the Soviets had nothing to
defend there and never saw a German within reach, so nobody was ever sent. Nobody could see that from the map data before a round was played.
RULE [D]: after the vehicle / gun steps this step lists every gun a man can sit in (guns.json map guns + static gun vehicles of vehicles.json, the
gunuse.sync_vehicle_guns rules) and every vehicle spawner template, and decides per team, from the map alone, when the brain's rules can ever use it:
  gun      holder (a point the team can hold within HOLD_CP_M), defence (one within EXPECT_CP_M), SUPPORT (a point the team can attack within the gun's
           soldier range - gunuse info() rmin..rmax, vehlearn REACH - inside its traverse arc (+-GUN_ARC_SLACK for guns under 40 deg), with a line of fire
           over the terrain for a direct-fire gun: the shell's low arc (gravity G_WORLD x the weapon's modifier) clears the Heightmap to at least one of
           LOS_PTS points round the point at man height - from the muzzle height in the data (muzzle_dy: hull top / seat offset; review s8t344: a
           fixed 1.2 m vetoed tall guns and guns in pits, Iwo Defgun / Foy Flak18 / Mimoyecques AA), the gun's own ground (2 heightmap cells) left
           out, LOS_TOL_M slack), coast (sea within COAST_SEA_M in the arc), air (an AA gun and the other team has planes);
           none of them -> 'idle' with the reason (it gets a man only when enemies stand in its arc while a free man is within 25 m);
           (holder / defence: only points that change hands - a base nobody can take never gets a defending squad; coast: only when the other team
           has boats / ships / landing craft on the map; a gun without level fire needs no line of fire - its shell flies the high arc)
  vehicle  the module that drives it (crew role by vehicle type / filled role, air, naval, submarine, landing craft), a kit spawner (kits_<mod>.json:
           brainlib/kitpick.py), a map gun (a guns.json gun within 3 m - gunuse takes it as that), or why none can (no data in vehicles_<mod>.json,
           no seat, no entry point, no weapon in the first seat of a static vehicle, a spotter scope). Static vehicles whose first seat is armed are
           guns with more seats too (vehlearn ARMED MOUNT, switch vgunarmed: FH Ha-Go_Pillbox).
The brain reads assets.json (brainlib/assets.py): the support rule (gunuse, switch gunsupport) offers a point only where this step found a line of fire;
the start log lists idle guns / unusable vehicles (ASSETS lines) and audit_report.txt carries them with this round's use.
Out: assets.json (ASSET_VER). Terrain only (buildings do not block the line of fire here [U]).
usage: assetaudit.py <level folder> <vehicles.json> <guns.json> <gun_templates.json> <Heightmap.raw> <out assets.json> --here <BF42AI dir> --mod M [--key K]
       [--vlevel <vehicles_level.json>] [--objects <extracted object templates dir>]"""
import sys, os, json, math, time
TOOLS = os.path.dirname(os.path.abspath(__file__))
LIVE_TOOLS = r"A:\Program Files (x86)\EA GAMES\Battlefield 1942\BF42AI\tools"
if not os.path.exists(os.path.join(TOOLS, "worldnav.py")) and os.path.exists(LIVE_TOOLS): HERE = os.path.dirname(LIVE_TOOLS)   # a staged copy
else: HERE = os.path.dirname(TOOLS)
ASSET_VER = 2   # review s8t344: 2 = muzzle height from the data, the gun's own ground left out by heightmap cells, LOS_TOL_M
HOLD_CP_M, EXPECT_CP_M, EXPECT_MIN_M = 40.0, 200.0, 15.0       # = brainlib/gunuse.py
GUN_MIN_M, GUN_MAX_M, COAST_SEA_M = 15.0, 120.0, 1200.0        # = brainlib/gunuse.py
GUN_ARC_SLACK, ARC_IN = 20.0, 5.0                              # = bf42brain _gun_reason (5 deg inside a wide arc, 20 deg outside a narrow one)
IND_MIN_EL = 25.0                                              # = brainlib/gunner.py (lowest elevation of an indirect-fire seat)
G_WORLD = 14.2                                                 # [V vehicles.ROCKET_G_SEED / weapon_g_learned: rocket drops ~14.2 m/s2]
MUZZLE_DY, TARGET_DY = 1.2, 1.2                                # [D] muzzle over a seat / entry point, a man's chest over the ground
MUZZLE_BELOW_TOP_M, MUZZLE_FALLBACK_M = 0.5, 2.5               # [D] review s8t344: muzzle this far under the hull top (vehsize hull_y); no data at all
LOS_STEP, LOS_END_M = 2.0, 3.0                                 # [D] path samples / ends left out (the gun's own mound, the target's own ground)
LOS_GUN_CELLS, LOS_TOL_M = 2.0, 1.0                            # [D] review s8t344: heightmap cells left out at the gun end; terrain up to this far over the path still passes
LOS_PTS = 5                                                    # [D] the point's centre + 4 at half its radius (at least 4 m)
WATER_DY = 1.5                                                 # [D] terrain this far under the water level is sea for the coast test
PLANE_VTS = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")
SHIP_ROLE = {"VTCarrier": "carrier", "VTDestroyer": "destroyer", "VTBattleship": "battleship"}
ROLE_BY_VTYPE = {"VTScoutCar": "jeep", "VTApc": "apc", "VTArtillery": "arty", "VTLightTank": "tank", "VTHeavyTank": "tank",
                 "VTArmoredCar": "tank", "VTTankHunter": "td", **SHIP_ROLE, "VTSubmarine": "submarine"}   # = brainlib/crew.py ROLE_BY_VTYPE


def log(s): print(s, flush=True)


def wrap(a): return (a + 180.0) % 360.0 - 180.0


def terrain_con(lvl):
    ws = ys = wl = None
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if f.lower() == "terrain.con" and os.path.basename(dp).lower() == "init" and ws is None:
                for l in open(os.path.join(dp, f), encoding="latin1"):
                    p = l.split()
                    if len(p) < 2: continue
                    k = p[0].lower()
                    try:
                        if k == "geometrytemplate.worldsize": ws = float(p[1])
                        elif k == "geometrytemplate.yscale": ys = float(p[1])
                        elif k == "geometrytemplate.waterlevel": wl = float(p[1])
                    except ValueError: pass
    return ws, ys, wl


class Terrain:
    """the Heightmap.raw grid (= tools/worldnav.Terrain: u16 x yScale / 256, cell = worldSize / side), bilinear, clamped at the edge"""
    def __init__(self, raw, world, yscale):
        import numpy as np
        n = int(round((len(raw) // 2) ** 0.5)); self.n = n; self.cell = world / n
        self.h = np.frombuffer(raw, "<u2")[:n * n].reshape(n, n).astype(float) * (yscale / 256.0)

    def y(self, x, z):
        u, v = min(max(x / self.cell, 0.0), self.n - 1.0), min(max(z / self.cell, 0.0), self.n - 1.0)
        i0, j0 = int(u), int(v); fu, fv = u - i0, v - j0; i1, j1 = min(i0 + 1, self.n - 1), min(j0 + 1, self.n - 1); H = self.h
        return float(H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i1] * fu * (1 - fv) + H[j1, i0] * (1 - fu) * fv + H[j1, i1] * fu * fv)


def line_of_fire(T, gx, gy, gz, tx, tz, vel, gm):
    """True when the low-arc path from the muzzle (gx, gy, gz) to a man at (tx, tz) clears the terrain by no worse than LOS_TOL_M (the arc's rise over the
    chord: g d^2 / 8 v^2, at most a quarter of the distance; vel 0 / unknown -> the straight line). Review s8t344: the gun's own ground is left out for
    max(LOS_END_M, LOS_GUN_CELLS heightmap cells) - bilinear heights round a gun in a pit / on a mound read 3 m+ of 'terrain' 8 m out (Iwo Defgun)"""
    ty_ = T.y(tx, tz) + TARGET_DY; d = math.hypot(tx - gx, tz - gz)
    e_gun, e_tgt = max(LOS_END_M, LOS_GUN_CELLS * T.cell), max(LOS_END_M, T.cell)
    if d < e_gun + e_tgt: return True
    apex = min(0.25 * d, G_WORLD * (gm if gm is not None else 1.0) * d * d / (8.0 * vel * vel)) if vel and vel > 0 else 0.0
    n = max(2, int(d / LOS_STEP))
    for k in range(1, n):
        s = k / n
        if d * s < e_gun or d * (1.0 - s) < e_tgt: continue
        px, pz = gx + (tx - gx) * s, gz + (tz - gz) * s; py = gy + (ty_ - gy) * s + 4.0 * apex * s * (1.0 - s)
        if T.y(px, pz) > py + LOS_TOL_M: return False
    return True


def muzzle_dy(d=None, tpl=None):
    """review s8t344: the muzzle's height over the gun's position from the data - a vehicle: its hull top (vehsize hull_y) less MUZZLE_BELOW_TOP_M, else its
    first entry point + MUZZLE_DY; a map gun: its template's seat offset + MUZZLE_DY; at least MUZZLE_DY; nothing known -> MUZZLE_FALLBACK_M"""
    try:
        if d is not None:
            hy = d.get("hull_y")
            if hy and len(hy) > 1 and hy[1] is not None: return max(MUZZLE_DY, float(hy[1]) - MUZZLE_BELOW_TOP_M)
            ep = (d.get("entry_pts") or [None])[0]
            if ep and ep.get("pos") and len(ep["pos"]) > 1: return max(MUZZLE_DY, float(ep["pos"][1]) + MUZZLE_DY)
            return MUZZLE_FALLBACK_M
        if tpl is not None and tpl.get("seat") and len(tpl["seat"]) > 1: return max(MUZZLE_DY, float(tpl["seat"][1]) + MUZZLE_DY)
    except (TypeError, ValueError): pass
    return MUZZLE_DY if tpl is not None else MUZZLE_FALLBACK_M


TYPE_SCAN_S = 60.0   # [D] the full scan of the extracted templates for names a template folder did not give stops after this long


def template_types(odir, names):
    """{name lower: (ObjectTemplate type, file)} for the names, from the extracted object templates (.con): the template's own folder first
    (objects/.../<Name>/objects.con), then every file (TYPE_SCAN_S at most)"""
    import re
    want = {n for n in names if n}; out = {}
    import objfiles   # s8t441: a folder or <folder>.pack
    if not odir or not objfiles.isdir(odir) or not want: return out
    rx = re.compile(rb"(?im)^\s*ObjectTemplate\.create\s+(\w+)\s+(\S+)")

    def scan(p):
        try: b = objfiles.data(p)
        except OSError: return
        bl = b.lower()
        if not any(w.encode("latin1") in bl for w in want - set(out)): return
        for m in rx.finditer(b):
            n = m.group(2).decode("latin1").lower()
            if n in want and n not in out: out[n] = (m.group(1).decode("latin1"), os.path.relpath(p, odir))
    files = []
    for dp, _, fs in objfiles.walk(odir):
        for f in fs:
            if f.lower().endswith(".con"): files.append(os.path.join(dp, f))
    for p in files:
        if os.path.basename(os.path.dirname(p)).lower() in want: scan(p)
    t0 = time.time()
    for p in files:
        if len(out) == len(want) or time.time() - t0 > TYPE_SCAN_S: break
        scan(p)
    return out


def range_for(p):
    """the soldier range (rmin, rmax) gunuse gives a vehicle gun: brainlib/vehlearn.range_for (REACH) - None -> 15..120 m"""
    try:
        from brainlib.vehlearn import range_for as _rf
        r = _rf(p)
    except Exception: r = None
    return (r[0], r[1]) if r else (GUN_MIN_M, GUN_MAX_M)


def main():
    a = sys.argv[1:]
    if len(a) < 6: print(__doc__); return 2
    lvl, vjp, gjp, gtp, hmp, outp = a[:6]; opt = {}
    k = 6
    while k < len(a):
        if a[k].startswith("--") and k + 1 < len(a): opt[a[k][2:]] = a[k + 1]; k += 2
        else: k += 1
    here = opt.get("here") or HERE; mod = opt.get("mod") or "bf1942"; key = opt.get("key") or os.path.basename(os.path.dirname(outp))
    t0 = time.time()
    sys.path.append(here); sys.path.append(os.path.join(here, "pylib"))   # appended: a staged brainlib on PYTHONPATH comes first
    from brainlib import vehlearn as VL
    ws, ys, wl = terrain_con(lvl)
    T = Terrain(open(hmp, "rb").read(), ws or 1024.0, ys or 0.7)
    vj = json.load(open(vjp))
    try: gj = json.load(open(gjp)).get("guns") or []
    except (OSError, ValueError): gj = []
    def data_path(base):   # = brainlib/level.data_path: the running mod's file, else the base game's
        p_ = os.path.join(here, f"{base}_{mod}.json") if mod.lower() != "bf1942" else None
        return p_ if p_ and os.path.exists(p_) else os.path.join(here, f"{base}_bf1942.json")
    gt = {}
    for p_ in (gtp, data_path("guns")):   # the map's gun_templates.json, then the brain's own guns_<mod>.json (brainlib/gunner.py reads only that one) - it wins
        try: gt.update({str(k_).lower(): v_ for k_, v_ in json.load(open(p_)).items() if isinstance(v_, dict)})
        except (OSError, ValueError, AttributeError): pass
    dbp = data_path("vehicles")
    db = (json.load(open(dbp)).get("vehicles") or {})
    db = {str(k_).lower(): v_ for k_, v_ in db.items()}
    if opt.get("vlevel"):   # tools/levelveh.py: the level's own vehicles (= brainlib/vehicles.py, switch levelveh)
        try:
            for k_, v_ in (json.load(open(opt["vlevel"])).get("vehicles") or {}).items():
                if str(k_).lower() not in db and isinstance(v_, dict): db[str(k_).lower()] = v_
        except (OSError, ValueError): pass
    try: kits = {str(k_).lower() for k_ in (json.load(open(data_path("kits"))).get("kits") or {})}   # kit spawners: brainlib/kitpick.py picks them up
    except (OSError, ValueError, AttributeError): kits = set()
    cps = vj.get("cps") or {}; crad = vj.get("cp_radius") or {}; cteam = vj.get("cp_team") or {}; ccap = vj.get("cp_capturable") or {}; conly = vj.get("cp_only_team") or {}

    # a point squads defend / men hold: one the team can own that can change hands (a base nobody can take is never defended by a squad task)
    def can_hold(c, t): return bool(ccap.get(c)) and conly.get(c) in (0, None, t)
    def can_attack(c, t): return bool(ccap.get(c)) and conly.get(c) in (0, None, t)

    spawns = [(s, "coop") for s in vj.get("vehicle_spawns") or []] + [(s, "conquest") for s in vj.get("vehicle_spawns_conquest") or []]
    planes_of = {1: False, 2: False}; boats_of = {1: False, 2: False}
    for s, _m in spawns:
        for tm, tp in (s.get("templates") or {}).items():
            d_ = db.get(str(tp or "").lower())
            if not d_ or str(tm) not in ("1", "2"): continue
            if d_.get("vtype") in PLANE_VTS or d_.get("vtype") == "VTCarrier": planes_of[int(tm)] = True
            if d_.get("vtype") in ("VTLcvp", "VTSubmarine") or d_.get("vtype") in SHIP_ROLE: boats_of[int(tm)] = True   # = gunuse.arc_enemies coast targets
    G = []      # guns
    V = []      # vehicle spawner templates

    def gun_uses(gx, gy, gz, hd, lo, hi, full, kind, direct, ind, rmin, rmax, vel, gm, t, sup_able=True, mdy=MUZZLE_DY):
        """sup_able = gunuse.support_gun (a land gun or a vehicle mortar); a gun without level fire needs no line of fire (high arc); mdy = muzzle_dy()"""
        u = {"holder": [], "defence": [], "support": [], "nolos": [], "coast": False, "air": False}
        wide = hi - lo >= 40.0
        for c, p in cps.items():
            if not isinstance(p, (list, tuple)) or len(p) < 3: continue
            d = math.hypot(p[0] - gx, p[2] - gz)
            if can_hold(c, t) and d <= HOLD_CP_M: u["holder"].append(c)
            if can_hold(c, t) and d <= EXPECT_CP_M: u["defence"].append(c)
            if not can_attack(c, t) or not sup_able: continue
            if not max(rmin, EXPECT_MIN_M) <= d <= rmax: continue
            rel = wrap(math.degrees(math.atan2(p[0] - gx, p[2] - gz)) - hd); m = ARC_IN if wide else -GUN_ARC_SLACK
            if not (full or lo + m <= rel <= hi - m): continue
            if ind or not direct: ok = True
            else:
                r_ = max(4.0, 0.5 * float(crad.get(c) or 8.0)); pts = [(p[0], p[2])] + [(p[0] + r_ * math.sin(math.radians(b)), p[2] + r_ * math.cos(math.radians(b))) for b in (0, 90, 180, 270)][:LOS_PTS - 1]
                my_ = max(gy + mdy, T.y(gx, gz) + MUZZLE_DY)   # a gun's pivot can sit under the heightmap (Defgun: hull 5..8 m over it) - its muzzle never does
                ok = any(line_of_fire(T, gx, my_, gz, x_, z_, vel, gm) for x_, z_ in pts)
            (u["support"] if ok else u["nolos"]).append([c, round(d), round(rel)])
        if kind == "coast" and not ind and wl is not None:
            sea = False; b0, b1 = (-180.0, 180.0) if full else (lo, hi)
            b = b0
            while b <= b1 and not sea:
                hr = math.radians(hd + b); r = 30.0
                while r <= COAST_SEA_M:
                    if T.y(gx + r * math.sin(hr), gz + r * math.cos(hr)) < wl - WATER_DY: sea = True; break
                    r += 20.0
                b += 5.0
            u["coast"] = sea and boats_of.get(3 - t, False); u["sea"] = sea
        if kind == "aa": u["air"] = planes_of.get(3 - t, False)
        why = []
        if u["holder"]: why.append("holder of " + ",".join(u["holder"]))
        if u["defence"]: why.append("defence of " + ",".join(u["defence"]) + " (when a squad defends it)")
        if u["support"]: why.append("support fire at " + ",".join(f"{c} {d} m" for c, d, _r in u["support"]) + " (when the team attacks it)")
        if u["coast"]: why.append("coast (sea in its arc, enemy boats / ships on the map)")
        if u["air"]: why.append("air (enemy planes on the map)")
        if why: u["verdict"] = "; ".join(why)
        else:
            nb = []
            if u["nolos"]: nb.append("terrain blocks its line of fire to " + ",".join(f"{c} {d} m" for c, d, _r in u["nolos"]))
            nb.append(f"no point that changes hands within {EXPECT_CP_M:.0f} m" + (f", none to attack within {max(rmin, EXPECT_MIN_M):.0f}..{rmax:.0f} m in its arc" if sup_able else ", no support fire (no level fire)")
                      + ((", no sea in its arc" if not u.get("sea") else ", no enemy boats / ships") if kind == "coast" and not ind else "") + (", no enemy planes" if kind == "aa" else ""))
            u["verdict"] = "idle: " + "; ".join(nb) + " - manned only with enemies in its arc and a free man within 25 m"
        return u

    # ---- map guns (guns.json; gunuse info())
    for gi, q in enumerate(gj):
        by = q.get("byTeam") or {}; pos = q.get("pos") or [0, 0, 0]; lk = q.get("teamLock")
        ent = {"src": "map", "idx": gi, "spawner": q.get("spawner"), "pos": [round(float(v), 2) for v in pos], "yaw": round(float(q.get("yaw") or 0.0), 1), "teams": {}}
        for ts in ("1", "2"):
            e = by.get(ts)
            if e is None:
                if lk not in (None, 0, "0") or not by: continue
                e = next(iter(by.values()))
            t = int(ts); pco = str(e.get("pco") or ""); tp = gt.get(pco.lower()) or {}
            b = (tp.get("bundles") or [{}])[0]
            if tp and (("velocity" in tp and not tp.get("velocity")) or "marker" in str(tp.get("projectile") or "").lower()):
                ent["teams"][ts] = {"name": pco, "verdict": "not a gun: a spotter scope (no muzzle velocity / marker rounds) - never manned", "spotter": True}; continue
            lo, hi = (b.get("min") or [-70.0])[0], (b.get("max") or [70.0])[0]
            full = b.get("min") is not None and b.get("max") is not None and (abs(hi - lo) < 0.5 or hi - lo >= 359.0)
            if full: lo, hi = -185.0, 185.0
            kind = tp.get("kind", "mg"); vel = float(tp.get("velocity") or 0.0); gm = tp.get("gravityModifier")
            dir_ = bool(tp.get("direct")) if kind in ("coast", "aa") else True   # = gunuse.info / land_gun: a map 'coast' / 'aa' gun is a land gun only when its data says level fire
            sup_ = kind in ("mg", "at") or dir_
            mdy_ = muzzle_dy(tpl=tp)
            u = gun_uses(pos[0], pos[1], pos[2], float(q.get("yaw") or 0.0), lo, hi, full, kind, dir_, False, GUN_MIN_M, GUN_MAX_M, vel, gm, t, sup_, mdy_)
            u.update(name=pco, kind=kind, lo=lo, hi=hi, rmin=GUN_MIN_M, rmax=GUN_MAX_M, direct=dir_, ind=False, muzzle=round(mdy_, 2))
            ent["teams"][ts] = u
        G.append(ent)
    # ---- vehicle spawner templates (gunuse.sync_vehicle_guns / crew / air / naval)
    seen = {}
    for s, md in spawns:
        pos = s.get("pos") or [0, 0, 0]
        if not s.get("templates") and not s.get("template"): continue
        k_ = (round(pos[0]), round(pos[2]))
        tpl = {str(tm): str(tp).lower() for tm, tp in (s.get("templates") or {}).items() if tp and str(tp).lower() not in ("none", "")}
        if not tpl and s.get("template") and str(s["template"]).lower() != "none": tpl = {"0": str(s["template"]).lower()}
        if k_ in seen:
            old = seen[k_]
            if old["mode"] != md: old["mode"] = "both"
            for tm, n in tpl.items(): old["teams"].setdefault(tm if tm in ("1", "2") else "0", {"name": n})
            continue
        ent = {"src": "veh", "spawner": s.get("spawner"), "pos": [round(float(v), 2) for v in pos], "yaw": round(float(s.get("yaw") or 0.0), 1), "mode": md, "cp": s.get("cp"),
               "teams": {(tm if tm in ("1", "2") else "0"): {"name": n} for tm, n in tpl.items()}}
        seen[k_] = ent; V.append(ent)
    mg_at = []   # map guns (guns.json) - a vehicle gun within 3 m of one is that map gun (= gunuse.sync_vehicle_guns)
    for q in gj:
        p_ = q.get("pos") or [0, 0, 0]; mg_at.append((float(p_[0]), float(p_[2])))
    unk = {r["name"] for e in V for r in e["teams"].values() if r["name"] not in db and r["name"] not in kits}
    ttypes = template_types(opt.get("objects"), unk) if unk else {}
    for ent in V:
        gun_ = None
        on_map_gun = any(math.hypot(x_ - ent["pos"][0], z_ - ent["pos"][2]) < 3.0 for x_, z_ in mg_at)
        for ts, r in ent["teams"].items():
            n = r["name"]; d = db.get(n)
            if d is None:
                if on_map_gun: r.update(handler="map gun (guns.json)"); continue
                if n in kits: r.update(handler="kit (kitpick)"); continue
                ty_, f_ = ttypes.get(n, (None, None))
                r["type"] = ty_
                if ty_ and ty_.lower() == "supplydepot": r.update(handler="supply depot (brainlib/supplyauto)"); continue
                if ty_ and ty_.lower() == "kit": r.update(handler="none", why=f"a kit ({f_}) the mod's kit data lacks - kitpick cannot judge it (brainlib/kitdata.py reads the mod archives)"); continue
                if ty_ and ty_.lower() == "playercontrolobject":
                    r.update(handler="none", why=f"a vehicle template ({f_}) neither {os.path.basename(dbp)} nor the level vehicle data (tools/levelveh.py) has"); continue
                if ty_: r.update(handler=f"object ({ty_})"); continue
                r.update(handler="none", why=f"'{n}' is in no vehicle / kit data" + (" and no extracted .con template creates it (probably nothing spawns there)" if opt.get("objects") else "")); continue
            try: p = VL.profile(n, d, G_WORLD)   # = vehlearn (its g: rocket_g, the seed median 14.2 at start)
            except Exception as e_: r.update(handler="none", why=f"profile failed {e_!r}"); continue
            vt = d.get("vtype"); seats = [q for q in (d.get("seats") or []) if isinstance(q, dict)]
            static = d.get("drive") is None and not p.get("mobile")
            r["vtype"] = vt; r["cls"] = p.get("cls")
            if static and on_map_gun: r.update(handler="map gun (guns.json)"); continue
            if not seats: r.update(handler="none", why="no seat"); continue
            if not d.get("entry_pts"): r.update(handler="none", why="no entry point - nobody can get in"); continue
            if static:
                try: multi = len(seats) > 1 and VL.armed_mount(p)   # = vehlearn.multi_gun (MULTI + s8t344 ARMED MOUNT)
                except AttributeError: multi = len(seats) > 1 and p.get("cls") in VL.STATIC_CLS and p.get("wseats") == [0]
                if vt in PLANE_VTS or vt in SHIP_ROLE: r.update(handler="none", why=f"static {vt}"); continue
                if not seats[0].get("weapons") or (len(seats) != 1 and not multi):
                    r.update(handler="none", why="static, no gun in the first seat" if not seats[0].get("weapons") else f"static, {len(seats)} seats and not a one-gun mount"); continue
                if p.get("cls") in ("spotter", "none"): r.update(handler="none", why="spotter scope / no damage - no gun"); continue
                st = seats[0]; vel = max(float(w.get("velocity") or 0.0) for w in st["weapons"]) or 1000.0
                pit = st.get("pitch") or {}; yw = st.get("yaw") or {}
                kind = "aa" if vel >= 250.0 and float(pit.get("min", 0.0) or 0.0) <= -60.0 else ("coast" if vel < 250.0 else "mg")   # = gunuse.sync_vehicle_guns
                direct = pit.get("min") is not None and pit.get("max") is not None and pit["min"] <= 0.0 <= pit["max"] and abs(pit["max"] - pit["min"]) >= 0.5
                ind = pit.get("max") is not None and -float(pit["max"]) >= IND_MIN_EL   # = gunner.indirect: lowest elevation = -pitch max
                lo, hi = float(yw.get("min", -70.0) if yw.get("min") is not None else -70.0), float(yw.get("max", 70.0) if yw.get("max") is not None else 70.0)
                full = yw.get("min") is not None and yw.get("max") is not None and (abs(hi - lo) < 0.5 or hi - lo >= 359.0)
                if full: lo, hi = -185.0, 185.0
                if p.get("arc"): direct, ind = False, True   # s8t502 HOWITZER (brainlib/howitzer.py): a barrel that cannot be laid level fires over the ground
                rmin, rmax = range_for(p)
                w0 = max(st["weapons"], key=lambda w: float(w.get("velocity") or 0.0)); gm = w0.get("gravity_mod")
                t_ = int(ts) if ts in ("1", "2") else 0
                us = {}; mdy_ = muzzle_dy(d=d)
                sup_ = kind == "mg" or ((kind in ("coast", "aa")) and direct) or (kind == "coast" and not direct)   # = gunuse.support_gun (land gun / vehicle mortar)
                for tt in ((t_,) if t_ in (1, 2) else (1, 2)):
                    us[str(tt)] = gun_uses(ent["pos"][0], ent["pos"][1], ent["pos"][2], ent["yaw"], lo, hi, full, kind, direct, ind, rmin, rmax, vel, gm, tt, sup_, mdy_)
                u = us.get(ts) or us["1"]
                u.update(kind=kind, lo=lo, hi=hi, rmin=rmin, rmax=rmax, direct=bool(direct), ind=bool(ind), multi=bool(multi), muzzle=round(mdy_, 2))
                if ts not in ("1", "2"): u["t2"] = {k2: us["2"][k2] for k2 in ("holder", "defence", "support", "nolos", "coast", "air", "verdict")}   # a template for no team: team 2's uses (brainlib/assets.py)
                r.update(handler="gun", **u)
                gun_ = True
                continue
            if vt in PLANE_VTS: r.update(handler="air"); continue
            if vt in SHIP_ROLE: r.update(handler="naval:" + SHIP_ROLE[vt]); continue
            if vt == "VTSubmarine": r.update(handler="submarine"); continue
            if vt == "VTLcvp": r.update(handler="craft (landing craft / boat)"); continue
            role = ROLE_BY_VTYPE.get(vt)
            if role: r.update(handler="crew:" + role); continue
            if p.get("cand"): r.update(handler="crew:" + p["cand"][0] + " (filled)", cand=p["cand"]); continue
            r.update(handler="none", why=f"mobile {vt} ({d.get('category')}): no crew role for this vehicle type, none filled (class {p.get('cls')})")
        if gun_: ent["gun"] = True
    # ---- summary
    n_idle = n_unusable = 0; L = []
    for e in G + [v for v in V if v.get("gun")]:
        for ts, u in e["teams"].items():
            if u.get("handler") not in (None, "gun"): continue
            if str(u.get("verdict", "")).startswith("idle"):
                n_idle += 1; L.append(f"IDLE gun {u.get('name')} t{ts} at ({e['pos'][0]:.0f},{e['pos'][2]:.0f}): {u['verdict']}")
    for e in V:
        for ts, r in e["teams"].items():
            if r.get("handler") == "none":
                n_unusable += 1; L.append(f"NONE vehicle {r['name']} t{ts} at ({e['pos'][0]:.0f},{e['pos'][2]:.0f}) ({e.get('spawner')}): {r.get('why')}")
    sup = sum(1 for e in G + V for u in e["teams"].values() if u.get("support"))
    out = {"_ver": ASSET_VER, "key": key, "mod": mod, "vdb": os.path.basename(dbp), "made": time.strftime("%Y-%m-%d %H:%M:%S"), "water": wl,
           "guns": G + [v for v in V if v.get("gun")], "vehicles": [v for v in V if not v.get("gun")],
           "summary": {"map_guns": len(G), "vehicle_guns": sum(1 for v in V if v.get("gun")), "vehicle_spawners": sum(1 for v in V if not v.get("gun")),
                       "idle_gun_teams": n_idle, "unusable_vehicle_teams": n_unusable, "support_gun_teams": sup}}
    tmp = outp + ".tmp"; json.dump(out, open(tmp, "w"), indent=1); os.replace(tmp, outp)
    for l in L: log(l)
    log(f"assets {key}: {len(G)} map guns, {out['summary']['vehicle_guns']} gun vehicles, {out['summary']['vehicle_spawners']} vehicle spawners; "
        f"{n_idle} idle gun/team pairs, {n_unusable} unusable vehicle/team pairs, {sup} gun/team pairs with support targets ({time.time() - t0:.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
