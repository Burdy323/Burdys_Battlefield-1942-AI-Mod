"""s8t417 BUILDING HEIGHTS FOR PLANES (USER 2026-12-10, Battle of Britain: 'Three spitfires attempted to strafe the same soldier I killed, and they
all collided on the same building object'; s8t415 summary 'the brain has no building height data' -> 'at 3AM tomorrow, can we implement this' and
'have the map generator also automatically find this data out for future map generations').
FACTS [V code]: planes knew the terrain (air.ground_h: the vehicle map / sea.bin) and the trees (brainlib/tall.py: positions only, TREE_H an
allowance) - no building, wall, bridge or tower height. [V tools/geowalls.py, brainlib/hazards.py] every static object's collision meshes are
readable: StaticObjects.con placements (objrot.statics: template, position, yaw / pitch / roll), the template tree (hazards._tpl_meshes: the
standardMesh parts with their offsets and turns), the .sm collision meshes (smparse.colmeshes) and the level's heightmap (hazards._level_terrain).
WHAT THIS GIVES [D]: per placed object with a collision mesh, one rectangle in the object's own yaw frame (the box of every collision mesh of every
part - tilted objects: the 8 turned box corners), its top (world y) and its height over the terrain at its centre (over its own base when that is
higher: [V Battle_of_Britain] sandbags on the Clacton cliff top read 55 m over a heightmap cell of the beach; a bridge deck = its thickness);
kept when its TOP is BLD_MIN_H or more over the terrain (walls, sandbags and fences are lower; a bridge deck over a valley stays - the rules read
the top) and the rectangle is not map-sized. Trees are not here (a TreeMesh has no standardMesh
part - brainlib/tall.py lists them). Cached in Maps/<level>/buildings.json; tools/mapbuild.py writes it as its step 'buildings' (tools/bldheights.py)
for every map it builds; the brain reads the level itself when the file is missing or older (load()).
s8t419 TREES (USER 2026-12-11: 'Make sure this also covers trees as well'). FACTS [V treeMesh.rfa, 111 .tm files, all version 3]: a TreeMesh
file starts with 3 ints (3, 0, 8) and its box (x0, y0, z0, x1, y1, z1) - bushes 1.4-1.7 m, eu_pine3 / pine6 29 m, jungle_tree8 30.6 m, trees
median 12.9 m (brainlib/tall.py allowed every tree TREE_H 25 m [U] before). Every mod has its own treemesh.rfa (FH, bf1918, EoD, XPack1, XPack2).
RULE [D]: a placed object whose template (or its geometry) is a TreeMesh gets a row from its .tm box like a building (kind 1); kept by the same
BLD_MIN_H (bushes drop out). Trees count for flight (strafe break-off, take-off climb, dive release); not for the strafe gun line (foliage [U]).
NOT KNOWN [U]: an object's real outline (an L-shaped house = its whole box); scale (Object.geometry.scale is not applied - objrot.statics does not
read it, as hazards / supplymap)."""
import json, math, os

VER = 3   # s8t419: 2 = + trees (row field 10: kind 0 building / 1 tree, their .tm box); s8t421: 3 = + trees placed outside StaticObjects.con (VEGCON)
BLD_MIN_H, BLD_MAX_HALF, CELL, LINE_STEP_M = 4.0, 400.0, 32.0, 4.0
# s8t500 LOWPOSTS: thin posts of 2.5-4 m (street lamps 3.6, timber posts 3.3) go into a list of their own, 'posts' (same fields; for vehicles only: vnav.set_posts). FACTS [V Amiens]: 20 of 28 lamps stand on
# cells the tank map calls open, buildings.json left them out ('4 m or higher'); 5.5 % of 308 jams were within 4 m of such a post, 2.3 % of the driving samples
LOWPOST_H_M, LOWPOST_HALF_M, LOWPOST_THIN_M = 2.5, 1.5, 0.6
SKIP_WORDS = ("ammo", "medic", "supply", "weaponbox", "repair", "flag", "barb", "spawn")   # tools/geowalls.SKIP_WORDS without 'door'


def _tree_boxes(here, cons, files, log=print):
    """s8t419 -> {template (lower): .tm box (x0, y0, z0, x1, y1, z1)} of the TreeMesh objects (object archives of the mod chain + the level's own
    templates; the chain's treemesh*.rfa + the level archives, later wins)"""
    import struct, gamefs
    try:
        from . import level as _lv
        chain = list(_lv.CURRENT.get("chain") or [])
    except Exception: chain = []
    if not chain: chain = gamefs.mod_chain(os.path.dirname(here), "bf1942")
    texts = []
    for f in gamefs.object_archives(chain):
        try: texts += [b.decode("latin1", "replace") for b in gamefs.read_some(f, lambda n: n.endswith(".con")).values()]
        except Exception as e_: log(f"BLDHEIGHTS trees: {os.path.basename(f)} unreadable {e_!r}")
    texts += list(cons or [])
    OT, GT = {}, {}; cur = curg = None
    for txt in texts:
        for l in txt.splitlines():
            p = l.strip().split()
            if len(p) < 2: continue
            k = p[0].lower()
            if k == "objecttemplate.create" and len(p) >= 3: cur = p[2].lower(); curg = None
            elif k == "objecttemplate.activesafe" and len(p) >= 3: cur = p[2].lower(); curg = None
            elif k == "objecttemplate.geometry" and cur: OT[cur] = p[1].lower()
            elif k == "geometrytemplate.create" and len(p) >= 3: curg = p[2].lower(); GT[curg] = [p[1].lower(), None]; cur = None
            elif k == "geometrytemplate.file" and curg: GT[curg][1] = p[1].replace("\\", "/").split("/")[-1].lower()
    tf = {g: f_ for g, (ty, f_) in GT.items() if ty == "treemesh" and f_}
    for o, g in OT.items():
        if g in tf: tf[o] = tf[g]
    arcs = []
    for md in reversed(chain):
        a = gamefs._ci(md, "Archives"); arcs += [f for f in gamefs._sorted_rfas(a) if gamefs._is_arc(f, "treemesh")]
    arcs = list(dict.fromkeys(arcs)) + list(files or []); want = set(tf.values()); bx = {}
    for f in arcs:
        try: got = gamefs.read_some(f, lambda n: n.endswith(".tm") and n.split("/")[-1][:-3] in want)
        except Exception as e_: log(f"BLDHEIGHTS trees: {os.path.basename(f)} unreadable {e_!r}"); continue
        for n, b in got.items():
            try: v = struct.unpack_from("<3i6f", b, 0)
            except struct.error: continue
            if v[0] == 3 and all(abs(q) < 500.0 for q in v[3:]): bx[n.split("/")[-1][:-3]] = list(v[3:])
    return {o: bx[f_] for o, f_ in tf.items() if f_ in bx}


def _veg_placements(files, O, trb, log=print):
    """s8t421 VEGCON (USER 2026-12-11: 'The helicopters need to be aware of trees so they can avoid crashing into them (they crashed a few times
    hitting trees this past run)'. FACTS [V EoD Operation_Hastings.rfa]: StaticObjects.con places 1642 objects and NO tree; vegetation.con places
    4183, 3945 of them trees / palms (pacific_palm_large_1_m1 1796, palmhigh_m1 775, palmshort_m1 593, eod_tree4_m1 429, jungle_plantball_m1 352)
    - buildings.json read 'StaticObjects.con' only: '0 trees 4 m or higher'. RULE [D]: every .con of the level archives except StaticObjects.con
    and the game-mode / AI / menu / init files is read for placements; an object whose template is a TreeMesh (trb) is a tree row like s8t419's.
    -> [(template, pos, rot)]"""
    import rfa, lzo
    skip_ = ("/conquest", "/ctf", "/tdm", "/coop", "/singleplayer", "/gametypes", "/ai/", "/ai.con", "/menu", "/init", "/precache", "/sounds", "staticobjects.con")
    out = []
    for f in files or []:
        data = open(f, "rb").read()
        for e in rfa.entries(data):
            n = e[0].replace("\\", "/").lower()
            if not n.endswith(".con") or any(s_ in n for s_ in skip_): continue
            raw = lzo.read(data, e) if e[1] != e[2] else data[e[3]:e[3] + e[2]]
            txt = raw.decode("latin1", "replace")
            if "object.create" not in txt.lower(): continue
            got = [q for q in O.statics(txt) if q[0] in trb]
            if got: log(f"BLDHEIGHTS trees: {len(got)} placed in {n.split('/')[-1]}"); out += got
    return out


def compute(here, level, log=print):
    """-> (rows, info) for the level: rows = [cx, cz, hx, hz, ux, uz, top y, height over the terrain, template, kind] (ux, uz = the rectangle's own x
    axis in the world; hx along it, hz across it; kind 0 building, 1 tree); rows None when the level has no StaticObjects.con"""
    from .supplyauto import level_texts
    from . import hazards as H
    static, cons, files = level_texts(here, level)
    if static is None: return None, "no StaticObjects.con in the level archives"
    O = H._objrot(); objs = O.statics(static)
    names = {t for t, _, _ in objs if not any(w in t for w in SKIP_WORDS)}
    parts, sm, _ = H._tpl_meshes(names, here, cons, log)
    import smparse
    mbox = {}   # mesh file -> its collision meshes' box (x0, y0, z0, x1, y1, z1) or None
    def _mb(mf):
        if mf in mbox: return mbox[mf]
        b = sm.get(mf + ".sm"); bx = None
        if b is not None:
            try: cm = smparse.colmeshes(b)
            except Exception: cm = []
            for V, F, _v in cm or []:
                for v in V:
                    if bx is None: bx = [v[0], v[1], v[2], v[0], v[1], v[2]]
                    else:
                        for k in range(3): bx[k] = min(bx[k], v[k]); bx[k + 3] = max(bx[k + 3], v[k])
        mbox[mf] = bx; return bx
    tbox = {}   # template -> its box in the template frame (every part's mesh box, its 8 corners turned and moved)
    for n, ms in parts.items():
        bx = None
        for mf, off, Rm in ms:
            m = _mb(mf)
            if m is None: continue
            for cx in (m[0], m[3]):
                for cy in (m[1], m[4]):
                    for cz in (m[2], m[5]):
                        w = O.add(off, O.app(Rm, (cx, cy, cz)))
                        if bx is None: bx = [w[0], w[1], w[2], w[0], w[1], w[2]]
                        else:
                            for k in range(3): bx[k] = min(bx[k], w[k]); bx[k + 3] = max(bx[k + 3], w[k])
        if bx is not None: tbox[n] = bx
    try: trb = _tree_boxes(here, cons, files, log)   # s8t419 TREES
    except Exception as e_: trb = {}; log(f"BLDHEIGHTS {level}: tree meshes not read ({e_!r})")
    nveg_ = 0
    if trb:   # s8t421 VEGCON (facts and rule at _veg_placements): trees placed by the level's other .con files
        try:
            for t_, p_, r_ in _veg_placements(files, O, trb, log): objs.append((t_, p_, r_)); nveg_ += 1
        except Exception as e_: log(f"BLDHEIGHTS {level}: vegetation files not read ({e_!r})")
    try: terr = H._level_terrain(files)
    except Exception as e_: terr = None; log(f"BLDHEIGHTS {level}: no terrain ({e_!r}) - heights over the object's own origin")
    rows = []; low = big = 0; compute.posts = []
    for t, pos, rot in objs:
        bx = tbox.get(t); kind = 0
        if bx is None: bx = trb.get(t); kind = 1
        if bx is None: continue
        yaw, pit, rol = rot
        if abs(pit) > 0.5 or abs(rol) > 0.5:   # tilted: the box corners in the yaw frame
            R = O.mat(0.0, pit, rol); q = [O.app(R, (cx, cy, cz)) for cx in (bx[0], bx[3]) for cy in (bx[1], bx[4]) for cz in (bx[2], bx[5])]
            x0, x1, y0, y1, z0, z1 = min(c[0] for c in q), max(c[0] for c in q), min(c[1] for c in q), max(c[1] for c in q), min(c[2] for c in q), max(c[2] for c in q)
        else: x0, x1, y0, y1, z0, z1 = bx[0], bx[3], bx[1], bx[4], bx[2], bx[5]
        hx, hz = 0.5 * (x1 - x0), 0.5 * (z1 - z0)
        if hx > BLD_MAX_HALF or hz > BLD_MAX_HALF: big += 1; continue
        Ry = O.mat(yaw, 0.0, 0.0); c_ = O.app(Ry, (0.5 * (x0 + x1), 0.0, 0.5 * (z0 + z1))); ax = O.app(Ry, (1.0, 0.0, 0.0))
        cx, cz = pos[0] + c_[0], pos[2] + c_[2]; top = pos[1] + y1
        g = None
        if terr is not None:
            try: g = terr(cx, cz)
            except Exception: g = None
        if top - (g if g is not None else pos[1]) < BLD_MIN_H:
            low += 1; b_ = g if g is not None else pos[1]
            if not kind and top - b_ >= LOWPOST_H_M and max(hx, hz) <= LOWPOST_HALF_M and min(hx, hz) <= LOWPOST_THIN_M and pos[1] + y0 <= b_ + 1.0:   # s8t500 LOWPOSTS
                an = math.hypot(ax[0], ax[2]) or 1.0
                compute.posts.append([round(cx, 1), round(cz, 1), round(hx, 1), round(hz, 1), round(ax[0] / an, 4), round(ax[2] / an, 4), round(top, 1), round(top - max(b_, pos[1] + y0), 1), t, 0])
            continue   # kept by its top over the terrain (a bridge deck over a valley counts)
        h = top - max(g if g is not None else pos[1], pos[1] + y0)   # its height: over its own base when that is higher (sandbags on a cliff top over a heightmap cell of the beach below; a deck = its thickness)
        an = math.hypot(ax[0], ax[2]) or 1.0
        rows.append([round(cx, 1), round(cz, 1), round(hx, 1), round(hz, 1), round(ax[0] / an, 4), round(ax[2] / an, 4), round(top, 1), round(h, 1), t, kind])
    nt_ = sum(1 for r in rows if r[9] == 1)
    info = (f"{len(rows) - nt_} buildings + {nt_} trees {BLD_MIN_H:.0f} m or higher of {len(objs)} placed ({len(tbox)} of {len(names)} templates with collision meshes, "
            f"{len(trb)} tree templates with a .tm box, {low} lower, {big} map-sized; {nveg_} trees from other .con files)")
    return rows, info


def write(fp, rows, info, level, posts=()):
    json.dump({"_ver": VER, "_source": "brainlib/bldheights.py: StaticObjects.con objects' collision meshes (box in the object's yaw frame), height over the terrain",
               "level": level, "info": info, "rows": rows, "posts": list(posts)}, open(fp, "w"))


# s8t508 SKYOBJ (switch skyobj). FACTS [V buildings.json of all maps; rounds v536-w543]: map makers left objects far up in the sky (Amiens: 2 trees 670 and 800 m over the ground, Battleaxe: a bush at 5688 km).
# They counted as standing on the ground: every bomb run at the French howitzer beside such a tree was told to release at 640-820 m, 'AIRPASS 1 m from it, 113 m above it', no bomb fell (2 runs a round).
# RULE [D]: an object whose base hangs more than SKY_M over the base of nearly all others of the map (98 %) is no obstacle for planes: they fly under it.
SKY_M = 300.0
def _sky_on():
    try:
        from . import switches as _sw
        return bool(_sw.flag("skyobj", True))
    except Exception: return True

class Bld:
    """the level's buildings for planes: a point's highest roof, the first building on a line, a blocked line"""
    def __init__(self, rows, trees=True):
        self.rows = [tuple(r) + ((0,) if len(r) < 10 else ()) for r in rows or [] if trees or len(r) < 10 or not r[9]]; self.h = {}   # s8t419: trees=False drops kind-1 rows
        self.nsky = 0; B = sorted(r[6] - r[7] for r in self.rows)   # s8t508 SKYOBJ
        if len(B) >= 5 and _sky_on():
            lim = B[int(0.98 * (len(B) - 1))] + SKY_M; n_ = len(self.rows); self.rows = [r for r in self.rows if r[6] - r[7] <= lim]; self.nsky = n_ - len(self.rows)
        self.ntrees = sum(1 for r in self.rows if r[9] == 1)
        for k, r in enumerate(self.rows):
            rr = math.hypot(r[2], r[3])
            for i in range(int((r[0] - rr) // CELL), int((r[0] + rr) // CELL) + 1):
                for j in range(int((r[1] - rr) // CELL), int((r[1] + rr) // CELL) + 1): self.h.setdefault((i, j), []).append(k)
    def _cands(self, x, z, pad):
        c = int(pad // CELL) + 1; cx, cz = int(x // CELL), int(z // CELL); seen = set()
        for i in range(cx - c, cx + c + 1):
            for j in range(cz - c, cz + c + 1):
                for k in self.h.get((i, j), ()):
                    if k not in seen: seen.add(k); yield self.rows[k]
    @staticmethod
    def _inside(r, x, z, pad):
        dx, dz = x - r[0], z - r[1]
        return abs(dx * r[4] + dz * r[5]) <= r[2] + pad and abs(-dx * r[5] + dz * r[4]) <= r[3] + pad
    def top_at(self, x, z, pad=0.0, trees=True):
        """the highest roof (world y) over (x, z) (within pad of a building), or None"""
        best = None
        for r in self._cands(x, z, pad):
            if (best is None or r[6] > best) and (trees or not r[9]) and self._inside(r, x, z, pad): best = r[6]
        return best
    def top_near(self, x, z, rad, trees=True):
        """(top y, template) of the highest building within rad of (x, z), or None"""
        best = None
        for r in self._cands(x, z, rad):
            if (best is None or r[6] > best[0]) and (trees or not r[9]) and self._inside(r, x, z, rad): best = (r[6], r[8])
        return best
    def top_sector(self, x, z, rad, b_dir=None, half_deg=70.0, trees=True):
        """(top y, template) of the highest building within rad of (x, z) whose nearest point lies within half_deg of bearing b_dir (rad, sin = x,
        from (x, z); None: all round; a building over (x, z) itself always counts), or None"""
        best = None
        for r in self._cands(x, z, rad):
            if (best is not None and r[6] <= best[0]) or (not trees and r[9]) or not self._inside(r, x, z, rad): continue
            if b_dir is not None:
                dx, dz = x - r[0], z - r[1]; a = max(-r[2], min(r[2], dx * r[4] + dz * r[5])); c = max(-r[3], min(r[3], -dx * r[5] + dz * r[4]))
                vx, vz = r[0] + a * r[4] - c * r[5] - x, r[1] + a * r[5] + c * r[4] - z
                if math.hypot(vx, vz) > 1.0 and abs((math.degrees(math.atan2(vx, vz) - b_dir) + 180.0) % 360.0 - 180.0) > half_deg: continue
            best = (r[6], r[8])
        return best
    def on_line(self, x, z, hd, length, half, d0=0.0, clear=None):
        """(distance along, template, height) of the first building within 'half' of the line from (x, z) on heading hd between d0 and length
        whose height over the terrain exceeds clear(distance) (None: any), or None"""
        hx, hz = math.sin(math.radians(hd)), math.cos(math.radians(hd)); d = max(0.0, d0)
        while d <= length:
            px, pz = x + hx * d, z + hz * d
            for r in self._cands(px, pz, half):
                if self._inside(r, px, pz, half) and (clear is None or r[7] > clear(d)): return (d, r[8], r[7])
            d += LINE_STEP_M
        return None


def load(here, level, log=print, trees=True):
    """Maps/<level>/buildings.json (tools/mapbuild.py step 'buildings'), else read from the level now and written there"""
    fp = os.path.join(here, "Maps", level, "buildings.json")
    try:
        d = json.load(open(fp))
        if d.get("_ver") == VER:
            log(f"BLDHEIGHTS {level}: {len(d.get('rows') or [])} rows from buildings.json ({d.get('info', '')}){'' if trees else ' - trees left out (switch bldtrees 0)'}"); return Bld(d.get("rows"), trees)
    except (OSError, ValueError): pass
    import time as _t
    t0 = _t.time(); rows, info = compute(here, level, log)
    if rows is None: log(f"BLDHEIGHTS {level}: {info} - planes know no buildings"); return Bld([])
    try: write(fp, rows, info, level, compute.posts)
    except OSError as e_: log(f"BLDHEIGHTS {level}: buildings.json not written ({e_!r})")
    log(f"BLDHEIGHTS {level}: {info} - read from the level in {_t.time() - t0:.1f} s -> buildings.json")
    return Bld(rows, trees)
