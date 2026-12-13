"""v59z116 TALL OBJECTS FOR PLANES (USER quick test 2026-11-16: planes 'crashing on take off due to hitting trees', 'a lot of allied aircraft die
due to hitting trees whilst strafing. Is it possible to make it so the planes are aware of trees and buildings so they don't collide?').
FACTS [V log + DLL FLY lines, FH Fall_Weiss-1939, 8.9 min, 11 sorties]: the Bf 109 of the spawner at (767,234) died on all 3 take-offs 160 m
down its line (797,392) at 5-12 m above the ground; 3 PZL P.11 died in their strafing run at 9-22 m above the ground; the take-off check
(air.runway_blocked) reads the WALKING grid, on which a tree trunk closes at most a cell, and the strafing run breaks off 18 m above its
target. [V level files] StaticObjects.con places every tree as an object whose geometry is a TreeMesh (193 TreeMesh templates in the FH chain).
WHAT THIS GIVES [D]: the (x, z) of every tree of the level (cached in Maps/<level>/tall.json), a line test and a count round a point.
NOT KNOWN [U]: the height of a tree (the .tm files are not read) - TREE_H is an allowance, the crashes show only 'more than 12 m';
buildings are not in this list yet (their height needs the collision meshes)."""
import json, math, os, re, sys

VER = 2
TREE_H, TREE_R, CELL = 25.0, 3.0, 32.0   # [D] allowance for a tree's height / crown radius; hash cell
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def tree_templates(texts):
    """object template names (lower) whose geometry is a TreeMesh, from .con texts"""
    geo = set(); pairs = []; cur = None
    for txt in texts:
        for l in txt.splitlines():
            p = l.strip().split()
            if len(p) < 2: continue
            k = p[0].lower()
            if k == "geometrytemplate.create" and len(p) >= 3 and p[1].lower() == "treemesh": geo.add(p[2].lower())
            elif k == "objecttemplate.create" and len(p) >= 3: cur = p[2].lower()
            elif k == "objecttemplate.geometry" and cur: pairs.append((cur, p[1].lower()))
    return {o for o, g in pairs if g in geo} | geo   # a tree object usually carries its geometry's name


def trees_from_static(static, names):
    out = []; cur = None
    for l in static.splitlines():
        p = l.strip().split()
        if len(p) < 2: continue
        k = p[0].lower()
        if k == "object.create": cur = p[1].lower()
        elif k == "object.absoluteposition" and cur in names:
            n = re.findall(_NUM, p[1])
            if len(n) >= 3: out.append((round(float(n[0]), 1), round(float(n[2]), 1), 0 if "bush" in cur else 1))   # 0 = a bush by its name (FH Fall Weiss: aspen_bush1_m1 528 of 1836 objects [V])
    return out


class Tall:
    def __init__(self, trees):
        self.trees = list(trees); self.h = {}
        for x, z, k in self.trees: self.h.setdefault((int(x // CELL), int(z // CELL)), []).append((x, z, k))
    def near(self, x, z, r):
        """trees (not bushes) within r of (x, z)"""
        n = 0; c = int(r // CELL) + 1; cx, cz = int(x // CELL), int(z // CELL)
        for i in range(cx - c, cx + c + 1):
            for j in range(cz - c, cz + c + 1):
                for tx, tz, k in self.h.get((i, j), ()):
                    if k and math.hypot(tx - x, tz - z) <= r: n += 1
        return n
    def on_line(self, x, z, hd, length, half, d0=0.0):
        """distance along the line from (x, z) on heading hd to the first tree or bush within 'half' of it between d0 and length, or None"""
        hx, hz = math.sin(math.radians(hd)), math.cos(math.radians(hd)); best = None; seen = set()
        for a in range(0, int(length) + int(CELL), int(CELL)):
            px, pz = x + hx * a, z + hz * a
            for i in range(int((px - half) // CELL), int((px + half) // CELL) + 1):
                for j in range(int((pz - half) // CELL), int((pz + half) // CELL) + 1):
                    if (i, j) in seen: continue
                    seen.add((i, j))
                    for tx, tz, k in self.h.get((i, j), ()):
                        al = (tx - x) * hx + (tz - z) * hz
                        if d0 <= al <= length and abs((tx - x) * hz - (tz - z) * hx) <= half and (best is None or al < best): best = al
        return best


def load(here, level, chain, log=print):
    fp = os.path.join(here, "Maps", level, "tall.json")
    try:
        d = json.load(open(fp))
        if d.get("_ver") == VER: return Tall([tuple(q) for q in d.get("trees", [])])
    except (OSError, ValueError): pass
    from .supplyauto import level_texts
    static, cons_, files = level_texts(here, level)
    if static is None: log(f"TALL {level}: no StaticObjects.con found - planes know no trees"); return Tall([])
    t = os.path.join(here, "tools")
    if t not in sys.path: sys.path.insert(0, t)
    import gamefs
    if not chain: chain = gamefs.mod_chain(os.path.dirname(here), "bf1942")
    texts = list(cons_ or [])
    for f in gamefs.object_archives(chain):
        try: texts += [b.decode("latin1", "replace") for b in gamefs.read_some(f, lambda n: n.endswith(".con")).values()]
        except Exception as e_: log(f"TALL {os.path.basename(f)} unreadable {e_!r}")
    names = tree_templates(texts); trees = trees_from_static(static, names)
    try: json.dump({"_ver": VER, "_source": "brainlib/tall.py: StaticObjects.con objects whose geometry is a TreeMesh", "tree_templates": len(names), "trees": trees}, open(fp, "w"))
    except OSError: pass
    log(f"TALL {level}: {sum(1 for q in trees if q[2])} trees + {sum(1 for q in trees if not q[2])} bushes ({len(names)} tree templates in the mod) -> tall.json")
    return Tall(trees)
