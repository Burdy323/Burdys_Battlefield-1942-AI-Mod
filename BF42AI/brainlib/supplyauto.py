"""v53x (USER 2026-11-01: supply data must be built automatically for any map that is loaded): when Maps/<level>/vehicles.json has no
'supply_points', read the level's archives on this PC (Mods/bf1942/Archives/bf1942/levels/<Level>.rfa, then its _000.._009 patches in order,
later files override), take StaticObjects.con and any ObjectTemplate .con files inside them (a custom map's own objects), and compute the
supply points with the stock template index Maps/supply_templates.json (tools/supplyindex.py) + those custom templates. Pure Python
(tools/rfa.py, tools/lzo.py). s8t512 SUPPLYINDEX. FACT [V
player's log 2026-12-27 'SUPPLYAUTO failed FileNotFoundError ... SUPPLY 0 soldier depots'; the packages 0.1 - 0.2.1]: the index lay in Maps/, which no release ships - no player's bots knew an ammo box
or a medic cabinet; and it held the base game's templates only. Now supply_<mod>.json in the main folder, made by tools/modgen.py from the mod's own objects (its whole chain)."""
import os, sys, json, glob, re

def level_texts(here, level):
    """v54: (StaticObjects.con text or None, [ObjectTemplate .con texts], [archive paths]) from the level's archives on this PC, base first,
    patches after (sorted names: X.rfa < X_000.rfa < X_003.rfa; later files override). Shared with brainlib/hazards.py."""
    tools = os.path.join(here, "tools")
    if tools not in sys.path: sys.path.insert(0, tools)
    import rfa, lzo
    root = os.path.dirname(here); lv = os.path.join(root, "Mods", "bf1942", "Archives", "bf1942", "levels")
    try:   # v55: the detected level's own archives (any mod - brainlib/level.py)
        from . import level as _lv
        cur = _lv.CURRENT if _lv.CURRENT.get("key") == level else None
    except Exception: cur = None
    files = list(cur["archives"]) if cur else sorted(f for f in glob.glob(os.path.join(lv, "*.rfa")) if re.fullmatch(re.escape(level.lower()) + r"(_\d{3})?\.rfa", os.path.basename(f).lower()))
    static, cons, dep = None, [], 99   # s8t513: dep = folder depth of the file taken: a game mode's own copy (Ctf/StaticObjects.con) is not the level's
    for f in files:
        data = open(f, "rb").read()
        for e in rfa.entries(data):
            n = e[0].replace("\\", "/").lower()
            if not n.endswith(".con"): continue
            raw = lzo.read(data, e) if e[1] != e[2] else data[e[3]:e[3] + e[2]]
            txt = raw.decode("latin1", "replace")
            if n.endswith("/staticobjects.con"):
                if n.count("/") <= dep: static, dep = txt, n.count("/")
            elif "objecttemplate.create" in txt.lower(): cons.append(txt)
    if static is not None and "object.create" not in static.lower():   # s8t513 MODEFILES (tools/gamefs.py)
        import gamefs
        L = gamefs.read_entries(files, lambda n: n.endswith("/staticobjects.con"))
        static = L[min(L, key=lambda n: n.count("/"))][1].decode("latin1", "replace")
    return static, cons, files

def index(here, log=print):
    """{template: [[ox, oy, oz, kind, radius, team, depot]]} of the loaded mod, else of the base game -> (index, file name or None, True: the mod's own - the points need no second look)"""
    try:
        from . import level as _lv
        mod = _lv.CURRENT.get("mod")
    except Exception: mod = None
    for f in ([f"supply_{mod}.json"] if mod else []) + ["supply_bf1942.json", os.path.join("Maps", "supply_templates.json")]:
        try: return json.load(open(os.path.join(here, f))), f, f == f"supply_{mod or 'bf1942'}.json"
        except (OSError, ValueError): pass
    log("SUPPLYAUTO no supply_<mod>.json - only the map's own templates are known"); return {}, None, False
SUPPLY_ROT = 4   # s8t512: 4 = the mod's own index; v59z221: 3 = pitch / roll of the objects and of their parts; v54: placement sign fixed (world = pos + (c*ox + s*oz, -s*ox + c*oz), VERIFIED on the infantry pathmap) -> points built before are rebuilt

def build(here, level, log=print):
    tools = os.path.join(here, "tools")
    if tools not in sys.path: sys.path.insert(0, tools)
    import supplymap_core as S
    out = os.path.join(here, "Maps", level, "vehicles.json")
    try: d = json.load(open(out))
    except (OSError, ValueError): d = {}
    if d.get("supply_points") is not None and d.get("_supply_rot") == SUPPLY_ROT: return d.get("supply_points")
    static, cons, files = level_texts(here, level)
    if not files: log(f"SUPPLYAUTO no archive for level {level}"); return d.get("supply_points")
    if static is None: log(f"SUPPLYAUTO {level}: no StaticObjects.con in {[os.path.basename(f) for f in files]}"); return d.get("supply_points")
    idx, src, own = index(here, log)
    T = S.parse_text(cons)
    if T:   # custom templates: flatten with stock entries for children the map does not define
        def flat_c(name, off=(0.0, 0.0, 0.0), dpt=0, acc=None, R=S.objrot.I3):
            acc = [] if acc is None else acc
            if dpt > 8: return acc
            t = T.get(name)
            if t is None:
                for ox, oy, oz, k, r, tm, dn in idx.get(name, []): acc.append([*S.objrot.add(off, S.objrot.app(R, (ox, oy, oz))), k, r, tm, dn])
                return acc
            if t["type"].lower() == "supplydepot":
                for k in S.kinds(t): acc.append([off[0], off[1], off[2], k, S.fl((t["p"].get("radius") or ["0"])[0]), int(S.fl((t["p"].get("team") or ["0"])[0])), name])
            for c, o2, R2 in S.kid_frames(t, off, R): flat_c(c, o2, dpt + 1, acc, R2)
            return acc
        for name in T:
            a = flat_c(name)
            if a: idx[name] = a
    pts = S.points(static, idx)
    bad = {n for n, a in idx.items() if any(e[3] == "vkill" for e in a) and not any(e[3] == "vrepair" for e in a)}; rp = d.get("repair_points") or []   # s8t512 KILLZONE (tools/supplymap_core.harms)
    if any((p.get("object") or "").lower() in bad for p in rp):
        d["repair_points"] = [p for p in rp if (p.get("object") or "").lower() not in bad]; log(f"SUPPLYAUTO {level}: {len(rp) - len(d['repair_points'])} of {len(rp)} repair points take health - left out")
    d["supply_points"] = pts; d["_supply_rot"] = SUPPLY_ROT if own else 0; d["_supply_source"] = f"brainlib/supplyauto.py (s8t512, {src}) from {[os.path.basename(f) for f in files]}"
    os.makedirs(os.path.dirname(out), exist_ok=True); json.dump(d, open(out, "w"), indent=1)
    from collections import Counter
    log(f"SUPPLYAUTO {level}: {len(pts)} supply points {dict(Counter(p['kind'] for p in pts))} from {len(files)} archive(s), {len(T)} map templates -> {out}")
    return pts
