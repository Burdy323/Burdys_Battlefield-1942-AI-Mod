"""v53x (USER 2026-11-01: supply data must be built automatically for any map that is loaded): when Maps/<level>/vehicles.json has no
'supply_points', read the level's archives on this PC (Mods/bf1942/Archives/bf1942/levels/<Level>.rfa, then its _000.._009 patches in order,
later files override), take StaticObjects.con and any ObjectTemplate .con files inside them (a custom map's own objects), and compute the
supply points with the stock template index Maps/supply_templates.json (tools/supplyindex.py) + those custom templates. Pure Python
(tools/rfa.py, tools/lzo.py). [U] custom objects shipped in OTHER archives (Archives/objects*.rfa) are not read."""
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
    static, cons = None, []
    for f in files:
        data = open(f, "rb").read()
        for e in rfa.entries(data):
            n = e[0].replace("\\", "/").lower()
            if not n.endswith(".con"): continue
            raw = lzo.read(data, e) if e[1] != e[2] else data[e[3]:e[3] + e[2]]
            txt = raw.decode("latin1", "replace")
            if n.endswith("/staticobjects.con"): static = txt
            elif "objecttemplate.create" in txt.lower(): cons.append(txt)
    return static, cons, files

SUPPLY_ROT = 3   # v59z221: 3 = pitch / roll of the objects and of their parts; v54: placement sign fixed (world = pos + (c*ox + s*oz, -s*ox + c*oz), VERIFIED on the infantry pathmap) -> points built before are rebuilt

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
    idx = json.load(open(os.path.join(here, "Maps", "supply_templates.json")))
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
    d["supply_points"] = pts; d["_supply_rot"] = SUPPLY_ROT; d["_supply_source"] = f"brainlib/supplyauto.py (v54) from {[os.path.basename(f) for f in files]}"
    os.makedirs(os.path.dirname(out), exist_ok=True); json.dump(d, open(out, "w"), indent=1)
    from collections import Counter
    log(f"SUPPLYAUTO {level}: {len(pts)} supply points {dict(Counter(p['kind'] for p in pts))} from {len(files)} archive(s), {len(T)} map templates -> {out}")
    return pts
