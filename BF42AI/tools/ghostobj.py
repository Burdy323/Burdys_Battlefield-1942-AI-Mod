"""s8t437 SHORELAND helper (tools/navslope.py, tools/vnavgen.py): closed holes of the game's amphibious path map that hold nothing solid.
FACT [V Essen StaticObjects.con + Objects.con]: 'AlliedAirplaneAmmoXPack2' at (1256.5, 837.5) and four more along z 837 are invisible plane ammo pads - a
bundle without geometry and collision round a SupplyDepot - and the game's path tool closed 13 m round each: the AW52's own stand (1258, 839) and the spawn
point botspawn1_AW52 (1229.5, 838.4) lay in such holes ('TAXIMAP NONE aw52 ... rolls into blocked ground after 3 m'). RULE [D]: a hole with static
objects in it (GAP_M round it) none of which has a mesh (tplres.meshes) is open ground."""
GAP_M = 1
def shore_on():
    """switch shoreland (brainlib/switches.py): the shore rules of navslope / vnavgen; 0 = the next build of a map leaves them out"""
    try:
        import sys; h_ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if h_ not in sys.path: sys.path.append(h_)
        from brainlib import switches; return bool(switches.flag("shoreland", True))
    except Exception: return True
def names(text):
    """[(template, x, z)] of a StaticObjects.con text"""
    out = []; cur = None
    for line in text.splitlines():
        p = line.split()
        if len(p) < 2: continue
        k = p[0].lower()
        if k == "object.create": cur = p[1]
        elif k == "object.absoluteposition" and cur:
            try: v = [float(t) for t in p[1].split("/")[:3]]; out.append((cur, v[0], v[2]))
            except (ValueError, IndexError): pass
            cur = None
    return out
def solid_holes(hole, objs):
    """hole: bool array [z][x] of 1 m cells; objs: names(...) -> hole without the holes that hold only mesh-less objects (hole itself when the templates
    cannot be read: BF_OBJ_RFAS not set)"""
    try:
        import os, numpy as np
        from scipy import ndimage as nd
        if not objs or not os.environ.get("BF_OBJ_RFAS"): return hole
        import tplres
        lab, n = nd.label(hole, structure=np.ones((3, 3))); H, W = hole.shape; mesh = {}; kinds = {}
        for t, x, z in objs:
            a, b = int(x), int(z)
            if not (GAP_M <= a < W - GAP_M and GAP_M <= b < H - GAP_M): continue
            ls = set(int(v) for v in np.unique(lab[b - GAP_M:b + GAP_M + 1, a - GAP_M:a + GAP_M + 1])) - {0}
            if not ls: continue
            if t not in mesh:
                try: mesh[t] = bool(tplres.meshes(t))
                except Exception: mesh[t] = True   # unknown template: solid
            for l in ls: kinds.setdefault(l, set()).add(mesh[t])
        gh = [l for l, k in kinds.items() if k == {False}]
        return hole & ~np.isin(lab, gh) if gh else hole
    except Exception as e: print(f"ghost objects not looked at ({e!r})"); return hole
