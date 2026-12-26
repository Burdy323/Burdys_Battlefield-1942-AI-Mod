"""s8t447 VEGSIGHT - foliage blocks sight.

USER 2026-12-15 (EoD Broken Arrow test): 'Bots seemed to see through vegetation on every map - they shouldn't. Foilage/Vegetation should block
sight.' FACTS [V code + level archives]: a bot sees an enemy when the DLL's sight ray (the game's collision) reaches him (perception._vis_apply);
leaves, crowns, bushes and grass carry no collision mesh (a tree's trunk does), so every sight ray went through them. [V EoD Broken_Arrow.rfa]
vegetation.con places 2443 objects (weed_grass1_m1 400, jungle_tree15_m1 380, palmshort_m1 285, eod_tree2_m1 230 ...) and StaticObjects.con 44
trees - tall.json (planes / woods) knew those 44 only; Dak_Pek 2047 in vegetation.con. bldheights (s8t419 / s8t421) reads TreeMesh boxes (.tm
header) and vegetation.con placements, but keeps only objects 4 m or higher (no bushes / grass) and only for flight.

WHAT [D]: every placed vegetation object of the level (StaticObjects.con and the other placement .con files) - a TreeMesh template (its .tm box)
or a template named like vegetation (VEG_WORDS) - becomes a foliage cylinder (x, z, radius, y0, y1, density): a TreeMesh lower than
TREE_MIN_H = a bush (ground .. top, radius 0.8 x its half width); a taller one = a crown (from CROWN_BASE_F of its height to the top, radius
0.7 x its half width; the trunk is the game's); a named one without a box by its word class (DEFAULT). Cached in Maps/<level>/vegsight.json.
hidden(): metres of foliage the line eye -> target runs through (chord inside each cylinder whose band holds the line's height there) x its
density; perception treats a clear ray as NOT seen when that reaches VEG_BLOCK_M (rules at perception VEGSIGHT_ON).
NOT KNOWN [U]: the real leaf mass (a box is an outline, gaps remain), the terrain's undergrowth layer (painted grass, not placed objects),
scale (Object.geometry.scale is not applied)."""
import json, math, os, re, sys

VER = 1
CELL = 16.0
TREE_MIN_H = 4.0
CROWN_BASE_F = 0.35
VEG_WORDS = ("grass", "weed", "reed", "bush", "shrub", "fern", "plant", "palm", "tree", "bamboo", "hedge", "foliage", "jungle", "leaf", "leaves",
             "banana", "elephant", "undergrowth", "brush", "ivy", "vine", "flower", "crop", "wheat", "corn", "maize", "rice", "pine", "oak", "birch", "spruce")
NOT_WORDS = ("spawn", "kit", "flag", "ammo", "medic", "supply", "street", "house", "bridge", "wall", "fence", "sign", "lamp", "stone", "rock", "log_", "stump", "dead")
DEFAULT = {   # word class -> (radius, band height over the ground: (low, high), density)
    "grass": (1.5, (0.0, 1.1), 0.6), "bush": (1.5, (0.0, 1.8), 1.0), "crown": (2.5, (3.0, 9.0), 0.7)}
GRASS_W = ("grass", "weed", "reed", "wheat", "corn", "maize", "rice", "crop", "flower", "elephant")
BUSH_W = ("bush", "shrub", "fern", "plant", "hedge", "bamboo", "brush", "ivy", "vine", "banana", "undergrowth", "foliage", "leaf", "leaves")


def _klass(name):
    n = name.lower()
    if any(w in n for w in NOT_WORDS): return None
    if any(w in n for w in GRASS_W): return "grass"
    if any(w in n for w in BUSH_W): return "bush"
    if any(w in n for w in VEG_WORDS): return "crown"
    return None


def compute(here, level, log=print):
    """-> rows [x, z, r, y0, y1, density] for the level, or None (no level files)"""
    t = os.path.join(here, "tools")
    if t not in sys.path: sys.path.insert(0, t)
    from .supplyauto import level_texts
    from . import hazards as H, bldheights as BH
    import rfa, lzo
    static, cons, files = level_texts(here, level)
    if static is None and not files: return None
    O = H._objrot(); objs = list(O.statics(static)) if static else []
    try: trb = BH._tree_boxes(here, cons, files, log)
    except Exception as e_: trb = {}; log(f"VEGSIGHT {level}: tree meshes not read ({e_!r})")
    skip_ = ("/conquest", "/ctf", "/tdm", "/coop", "/singleplayer", "/gametypes", "/ai/", "/ai.con", "/menu", "/init", "/precache", "/sounds", "staticobjects.con")
    for f in files or []:   # the other placement files (vegetation.con), every template - filtered below
        try: data = open(f, "rb").read()
        except OSError: continue
        for e in rfa.entries(data):
            n = e[0].replace("\\", "/").lower()
            if not n.endswith(".con") or any(s_ in n for s_ in skip_): continue
            raw = lzo.read(data, e) if e[1] != e[2] else data[e[3]:e[3] + e[2]]
            txt = raw.decode("latin1", "replace")
            if "object.create" in txt.lower(): objs += list(O.statics(txt))
    try: terr = H._level_terrain(files)
    except Exception: terr = None
    rows = []; nb = nt = nn = 0
    for tp, pos, rot in objs:
        bx = trb.get(tp); k = _klass(tp)
        if bx is None and k is None: continue
        g = None
        if terr is not None:
            try: g = terr(pos[0], pos[2])
            except Exception: g = None
        base = pos[1] if g is None else min(pos[1], g + 0.5) if pos[1] > g else g
        if bx is not None:
            hx, hz = 0.5 * (bx[3] - bx[0]), 0.5 * (bx[5] - bx[2]); top = pos[1] + bx[4]; hgt = top - base
            if hgt <= 0.3: continue
            cx, cz = pos[0] + 0.5 * (bx[0] + bx[3]), pos[2] + 0.5 * (bx[2] + bx[5])   # yaw ignored: crowns are round enough [D]
            if hgt < TREE_MIN_H or k in ("grass", "bush"):
                rows.append([round(cx, 1), round(cz, 1), round(min(3.0, max(0.6, 0.8 * 0.5 * (hx + hz))), 2), round(base, 2), round(top, 2), 1.0 if k != "grass" else 0.6]); nb += 1
            else:
                rows.append([round(cx, 1), round(cz, 1), round(min(5.0, max(1.0, 0.7 * 0.5 * (hx + hz))), 2), round(base + CROWN_BASE_F * hgt, 2), round(top, 2), 0.7]); nt += 1
        else:
            r_, (lo, hi), dn = DEFAULT[k]
            rows.append([round(pos[0], 1), round(pos[2], 1), r_, round(base + lo, 2), round(base + hi, 2), dn]); nn += 1
    log(f"VEGSIGHT {level}: {len(rows)} foliage objects ({nb} bushes / grass by their mesh, {nt} tree crowns, {nn} by name only) of {len(objs)} placed")
    return rows


class VegSight:
    def __init__(self, rows):
        self.rows = rows; self.h = {}
        for k, r in enumerate(rows):
            c = int(math.ceil(r[2] / CELL))
            i0, j0 = int(r[0] // CELL), int(r[1] // CELL)
            for i in range(i0 - c, i0 + c + 1):
                for j in range(j0 - c, j0 + c + 1): self.h.setdefault((i, j), []).append(k)
    def hidden(self, x0, y0, z0, x1, y1, z1, stop=None):
        """metres of foliage (x density) on the line (x0, y0, z0) -> (x1, y1, z1); stops counting once 'stop' is reached"""
        dx, dz = x1 - x0, z1 - z0; L = math.hypot(dx, dz)
        if L < 0.5: return 0.0
        ux, uz = dx / L, dz / L; seen = set(); tot = 0.0
        n = int(L // (CELL * 0.5)) + 2
        for s in range(n + 1):
            a = min(L, s * CELL * 0.5); px, pz = x0 + ux * a, z0 + uz * a
            for k in self.h.get((int(px // CELL), int(pz // CELL)), ()):
                if k in seen: continue
                seen.add(k); r = self.rows[k]
                ax, az = r[0] - x0, r[1] - z0; al = ax * ux + az * uz; perp = abs(ax * uz - az * ux)
                if perp >= r[2] or al < -r[2] or al > L + r[2]: continue
                hc = math.sqrt(r[2] * r[2] - perp * perp); a0, a1 = max(0.0, al - hc), min(L, al + hc)
                if a1 <= a0: continue
                ym = y0 + (y1 - y0) * (0.5 * (a0 + a1) / L)   # the line's height inside the cylinder
                if r[3] <= ym <= r[4]:
                    tot += (a1 - a0) * r[5]
                    if stop is not None and tot >= stop: return tot
        return tot


def load(here, level, log=print):
    """-> VegSight for the level (Maps/<level>/vegsight.json, built from the level files when missing or old), or None"""
    fp = os.path.join(here, "Maps", level, "vegsight.json")
    try:
        d = json.load(open(fp))
        if d.get("_ver") == VER: return VegSight(d.get("rows") or [])
    except (OSError, ValueError): pass
    rows = compute(here, level, log)
    if rows is None: log(f"VEGSIGHT {level}: no level files - foliage does not block sight"); return None
    try:
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        json.dump({"_ver": VER, "_source": "brainlib/vegsight.py: placed vegetation (TreeMesh boxes + named bushes / grass) as foliage cylinders", "rows": rows}, open(fp, "w"))
    except OSError: pass
    return VegSight(rows)
