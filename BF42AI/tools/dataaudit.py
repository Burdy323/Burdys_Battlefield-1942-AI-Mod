"""v59z124 DATA AUDIT (USER 2026-11-17, item 2: catch data faults without a game round - the LVT gun seats stored with pitch 0/0 made their MGs
silent and nothing noticed until the user did). Static checks on the generated per-mod files (vehicles_ / weapons_ / guns_ / kits_<mod>.json)
and on every built map folder (Maps/<level>): what the brain needs from each record to drive, board, aim and fire. Works on every mod and
map present; nothing in it names a map or a mod. Each finding: severity E (the brain cannot use the record as meant) / W (suspicious),
file, record, what is wrong. A finding is a lead: some are true game facts (a seat that really cannot tilt) - the evidence says which.
usage: python3 tools/dataaudit.py [BF42AI folder] [--mod NAME] [--json OUT]"""
import json, os, re, sys, collections

LAND_SEA = ("VCLand", "VCSea")
MELEE_OR_TOOL = re.compile(r"knife|horn|binocular|wrench|medic|pack|kit|flag|mine|grenade|smoke|parachute", re.I)
DROPPED = re.compile(r"bomb|torpedo|depthcharge|dummy", re.I)   # released, not fired: velocity 0 is the game's own value

def load(fp):
    try: return json.load(open(fp))
    except (OSError, ValueError): return None

def audit_vehicles(fp, out):
    D = load(fp)
    if not D: out.append(("E", fp, "-", "unreadable / missing")); return set(), set()
    V = D.get("vehicles") or {}; dmg = D.get("damage") or {}; items = set((D.get("items") or {}).keys())
    ad = D.get("att_damage") or {}; audit_measures(fp, D, V, out)
    names = set(V); pco_child = {p.lower() for v in V.values() for p in (v.get("seat_pcos") or [])}
    for k, v in V.items():
        if k in pco_child: continue   # a seat template listed on its own (its vehicle carries it)
        cat, vt, seats = v.get("category"), v.get("vtype"), v.get("seats") or []
        if seats and not vt and v.get("drive") is not None and cat in LAND_SEA + ("VCAir",): out.append(("W", fp, k, "drivable with seats but no vtype (role unknown to the brain)"))
        if cat in LAND_SEA and v.get("drive") is not None:
            if not v.get("entry_pts"): out.append(("E", fp, k, "drivable but no entry points (bots cannot board)"))
            if v.get("hp") is None: out.append(("W", fp, k, "drivable but no hp"))
        if cat == "VCAir" and seats and seats[0].get("role") == "driver" and v.get("drive") is not None:
            ph = v.get("phys") or {}
            if not (ph.get("wings") or []): out.append(("W", fp, k, "plane without wings in phys (take-off / flight model has nothing)"))
            if not (ph.get("controls") or {}): out.append(("W", fp, k, "plane without control surfaces in phys"))
        for si, st in enumerate(seats):
            if not isinstance(st, dict): continue
            ws = [w for w in (st.get("weapons") or []) if not MELEE_OR_TOOL.search(w.get("name") or "")]
            if not ws: continue
            p, y = st.get("pitch") or {}, st.get("yaw") or {}
            pilot_fixed = cat == "VCAir" and st.get("role") == "driver"   # a plane's forward guns: aimed with the plane
            hull_gun = si == 0 and st.get("role") == "driver" and cat in LAND_SEA   # a driver's fixed hull gun (casemate)
            if p and abs((p.get("max") or 0.0) - (p.get("min") or 0.0)) < 0.5 and not pilot_fixed:
                out.append(("E" if st.get("role") == "gunner" else "W", fp, f"{k} / {st.get('pco')}", f"armed seat cannot tilt: pitch {p.get('min')}..{p.get('max')} (bundle {p.get('bundle')}) - its gunner finds no target inside the arc"))
            if not p and not y and not pilot_fixed and not hull_gun and st.get("role") == "gunner":
                out.append(("W", fp, f"{k} / {st.get('pco')}", "gunner seat with no gun bundles (no yaw / pitch data)"))
            for w in ws:
                if not w.get("velocity") and (w.get("att_direct") or -1) >= 0 and not DROPPED.search(w.get("name") or ""):
                    out.append(("W", fp, f"{k} / {w.get('name')}", "weapon velocity 0 / missing (lead and arc cannot be computed)"))
                a = w.get("att_direct")
                if a is not None and a >= 0 and str(a) not in dmg and str(a) in ad and not ad[str(a)]: continue   # s8t488: it does no damage in the game either (a deploy item, a mine layer, a starter)
                if a is not None and a >= 0 and str(a) not in dmg: out.append(("W", fp, f"{k} / {w.get('name')}", f"attack material {a} not in the damage table (velocity {w.get('velocity')})"))
                elif (w.get("velocity") or 0) and w["velocity"] < 5.0: out.append(("W", fp, f"{k} / {w.get('name')}", f"weapon velocity {w['velocity']} m/s (a dummy? the brain would aim it as a gun)"))
    return names, items

def audit_measures(fp, D, V, out):
    """s8t488: what modgen measures - only for data that has it (gen 17+)"""
    import modcheck
    if not any("ai_template" in v for v in V.values()): return
    try: AF = json.load(open(fp.replace("vehicles_", "airframes_")))["planes"]
    except (OSError, ValueError, KeyError): AF = None
    dmg = D.get("damage") or {}; worn = set(); att = set()
    for k, v in V.items():
        if modcheck.land(v):
            f = v.get("footprint")
            for q in ("footprint", "armor", "hull_y"):
                if not v.get(q): out.append(("W", fp, k, f"land vehicle without {q}: the brain uses one default for all"))
            if f and abs(f[0] + f[1]) > 1.0: out.append(("W", fp, k, f"hull {f[0]} .. {f[1]} m wide is lopsided (a loose part taken for the hull?)"))
            if f and not (0.5 <= f[1] - f[0] <= 12.0 and 0.8 <= f[3] - f[2] <= 40.0): out.append(("W", fp, k, f"hull {f[1] - f[0]:.1f} x {f[3] - f[2]:.1f} m is not a vehicle's"))
            worn |= {str(x) for x in ((v.get("armor") or {}).get("dominant") or {}).values()}
        elif modcheck.boat(v) and not v.get("hull_box"): out.append(("W", fp, k, "boat without a hull size"))
        elif v.get("category") == "VCAir" and (v.get("drive") or {}).get("throttle_slot") is not None and AF is not None and k not in AF: out.append(("W", fp, k, "aircraft without an outline (others keep a 14 m square clear)"))
        for s in v.get("seats") or []: att |= {str(w["att_direct"]) for w in s.get("weapons") or [] if (w.get("att_direct") or -1) >= 0 and (w.get("velocity") or 0) > 0}
    miss = {a: sorted(x for x in worn if x not in dmg[a]) for a in att if a in dmg}; miss = {a: x for a, x in miss.items() if x}
    if miss: out.append(("I", fp, "damage table", f"{sum(len(x) for x in miss.values())} pairs of a vehicle gun's material and a vehicle's armour have no row in the game's table (counted as no damage): " + "; ".join(f"{a} on {', '.join(x[:8])}" for a, x in sorted(miss.items())[:12])))

def audit_weapons(fp, out):
    W = load(fp)
    if W is None: return set()
    for k, w in W.items():
        if not isinstance(w, dict) or k.startswith("_") or MELEE_OR_TOOL.search(k): continue   # v59z130: "_items" (ammo of slot >= 4 items)
        if "no file template in this mod" in str(w.get("source")): continue   # s8t488: a base-game entry kept beside the mod's own
        if not w.get("velocity"): out.append(("W", fp, k, "hand weapon velocity 0 / missing"))
        if not w.get("cells") and not w.get("soldierCells"): out.append(("W", fp, k, "no damage cells (lethality / armour checks see 0)"))
    return set(k.lower() for k in W)

def audit_guns(fp, vnames, out):
    G = load(fp)
    if G is None: return set()
    for k, g in G.items():
        if not isinstance(g, dict): continue
        if not g.get("velocity") and g.get("vehicleType") != "VTStationaryMG": out.append(("W", fp, k, "map gun without projectile velocity"))
        b = g.get("bundles") or []
        if b and not any(abs(bd["max"][1] - bd["min"][1]) > 0.5 for bd in b if isinstance(bd.get("max"), list) and isinstance(bd.get("min"), list)): out.append(("W", fp, k, "map gun: no bundle with a pitch range"))
    return set(k.lower() for k in G)

def audit_kits(fp, wnames, items, out):
    K = load(fp)
    if not K: return
    for k, kit in (K.get("kits") or {}).items():
        its = kit.get("items") or []
        weap = [i for i in its if i.lower() in wnames or i.lower() in items]
        if not weap: out.append(("W", fp, k, f"kit has no known weapon among {its[:6]}"))

def audit_maps(here, mods, out):
    md = os.path.join(here, "Maps")
    if not os.path.isdir(md): return
    for lv in sorted(os.listdir(md)):
        d = os.path.join(md, lv)
        if not os.path.isdir(d): continue
        if not os.path.exists(os.path.join(d, "map.json")): out.append(("W", d, lv, "built map folder without map.json"))
        bj = load(os.path.join(d, "build.json")) or {}
        if bj and bj.get("ok") is False: out.append(("E", d, lv, "build.json says the build failed"))
        gj = load(os.path.join(d, "guns.json"))
        if gj:
            mod = lv.split("_", 1)[0] if "_" in lv and lv.split("_", 1)[0] in mods else "bf1942"
            known = mods.get(mod, {}).get("guns", set()) | mods.get(mod, {}).get("veh", set())
            if known:
                for g in gj.get("guns") or []:
                    for t, bt in (g.get("byTeam") or {}).items():
                        if (bt.get("pco") or "").lower() not in known: out.append(("W", d, lv, f"map gun at {g.get('pos')} team {t}: '{bt.get('pco')}' not in the {mod} data"))

def run(here, only=None, maps=True):
    out = []; mods = {}
    fs = os.listdir(here)
    for f in sorted(fs):
        m = re.match(r"vehicles_(.+)\.json$", f)
        if not m or (only and m.group(1).lower() != only.lower()): continue
        mod = m.group(1); vp = os.path.join(here, f)
        vn, items = audit_vehicles(vp, out)
        wn = audit_weapons(os.path.join(here, f"weapons_{mod}.json"), out)
        gn = audit_guns(os.path.join(here, f"guns_{mod}.json"), vn, out)
        audit_kits(os.path.join(here, f"kits_{mod}.json"), wn | {i.lower() for i in items}, items, out)
        mods[mod] = dict(veh=vn, guns=gn)
    if maps: audit_maps(here, mods, out)
    return out

if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    here = a[0] if a else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    only = sys.argv[sys.argv.index("--mod") + 1] if "--mod" in sys.argv else None
    out = run(here, only)
    by = collections.Counter((s, os.path.basename(fp)) for s, fp, _, _ in out)
    for (s, fp), n in sorted(by.items()): print(f"{s} {fp}: {n}")
    print()
    for s, fp, rec, msg in sorted(out, key=lambda q: (q[0], q[1], q[2])): print(f"{s} {os.path.basename(fp)} | {rec} | {msg}")
    print(f"\ndataaudit: {sum(1 for q in out if q[0] == 'E')} E, {sum(1 for q in out if q[0] == 'W')} W")
    if "--json" in sys.argv: json.dump(out, open(sys.argv[sys.argv.index("--json") + 1], "w"), indent=1)
