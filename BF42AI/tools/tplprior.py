"""v59z175 TEMPLATE PRIORS - hold-one-map-out measurement (USER 2026-11-22: 'is it possible to refine the brain AI when it comes to generating new map
data so that it doesn't take a large number of rounds for the bots to learn cover, how to navigate buildings, different routes, valid routes ... from
the data we have already acquired'; 'lets ... do the hold-one-map-out measurement').
IDEA: per-map learning is stored in world cells, which do not carry to another map; the static OBJECTS do - maps place the same templates
(ladders.json: guardtow_m1 on 3 maps, bunker2_m1 on 4, repport_tan1_m1 on 3). Every learned cell near an object is moved into that object's own
frame (template, local x / z, 1 m cells); a new map gets every template's learned cells stamped onto its instances.
MEASUREMENT: for each map M, the template library is built from all OTHER maps; its prediction for M is compared with what M actually learned.
  coverage   share of M's learned cells within ASSIGN_M of a static object (the most a template prior could ever explain)
  tpl_known  share of M's object instances whose template occurs on another map with learned data of that kind
  recall     share of M's learned cells with a predicted cell within 1 m
  precision  share of predicted cells with a learned cell of M within 1 m (a LOWER bound - M's data covers only where its bots / players went)
  chance     the same precision for the prediction shifted 6 m (4 directions, mean) - spatial clustering alone; lift = precision / chance
A predicted local cell needs >= MIN_INST instances that learned it and a share >= MIN_SHARE of the template's instances on those maps.
Data kinds: blocked (learned_blocks.json, bots stuck), walked (human_walk.json, cells players walked that the map had blocked), jump
(human_jumps.json cells), strip (strip_survey.json gap / jump strips opened), spot (human_spots.json, cells players held / fought from).
Objects: Init level folder StaticObjects.con (mapwork/<key>/level, else the level archive of levels_index.json); top-level Object.create only
(children ride with their template); yaw, pitch and roll from Object.rotation (tools/objrot.py; v59z221): a cell is the point of the object's own floor
plane over it, an object leaning more than LEAN_MAX is left out (its floor plane stands on edge).
usage: tplprior.py [--maps a,b,...] [--json out.json] [--inst N] [--share F]      (measurement)
       tplprior.py --build <key|key,key|all> [--out file]                       (v59z175: Maps/<key>/strip_prior.json for the strip survey)"""
import os, sys, json, math, re, collections
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, HERE)
ASSIGN_M, MIN_INST, MIN_SHARE, SHIFT_M = 16.0, 2, 0.15, 6.0
KINDS = {"blocked": "learned_blocks.json", "walked": "human_walk.json", "jump": "human_jumps.json", "strip": "strip_survey.json", "spot": "human_spots.json"}

def fl(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0

def parse_static(text):
    objs = []; cur = None
    for line in text.splitlines():
        p = line.split()
        if not p: continue
        k = p[0].lower()
        if k == "object.create" and len(p) >= 2: cur = {"tpl": p[1].lower(), "pos": (0.0, 0.0, 0.0), "rot": (0.0, 0.0, 0.0)}; objs.append(cur)
        elif cur and k == "object.absoluteposition" and len(p) >= 2: cur["pos"] = tuple(fl(v) for v in p[1].split("/"))
        elif cur and k == "object.rotation" and len(p) >= 2: cur["rot"] = tuple(fl(v) for v in p[1].split("/"))
    return [(o["tpl"], o["pos"][0], o["pos"][2], (tuple(o["rot"]) + (0.0, 0.0, 0.0))[:3]) for o in objs if len(o["pos"]) >= 3]

_LI = None
def level_index():
    global _LI
    if _LI is None:
        try: _LI = (json.load(open(os.path.join(ROOT, "levels_index.json"))) or {}).get("levels") or {}
        except (OSError, ValueError): _LI = {}
    return _LI

def objects_of(key):
    """-> [(tpl, x, z, yaw)] or None"""
    wk = os.path.join(ROOT, "mapwork", key, "level")
    if os.path.isdir(wk):
        for dp, _, fs in os.walk(wk):
            for f in fs:
                if f.lower() == "staticobjects.con": return parse_static(open(os.path.join(dp, f), encoding="latin1").read())
    li = level_index(); kl = key.lower()
    cands = [k for k in li if k.split("|", 1)[-1].lower() == kl or (k.split("|")[0] + "_" + k.split("|", 1)[-1]).lower() == kl]
    cands.sort(key=lambda k: 0 if k.startswith("bf1942|") else 1)
    for k in cands:
        arcs = [a for a in li[k].get("archives") or [] if os.path.exists(a)]
        if not arcs: continue
        import gamefs
        ent = gamefs.read_entries(arcs, want=lambda n: n.endswith("/staticobjects.con") or n == "staticobjects.con")
        for n, (_, data) in ent.items(): return parse_static(data.decode("latin1"))
    return None

def learned_of(key):
    out = {}
    for kind, fn in KINDS.items():
        p = os.path.join(ROOT, "Maps", key, fn)
        if not os.path.exists(p): continue
        try: d = json.load(open(p))
        except (OSError, ValueError): continue
        cells = d.get("cells") if isinstance(d, dict) else None
        if not cells: continue
        s = set()
        for c in cells:
            try: x, z = (int(round(float(q))) for q in c.split(",")[:2]); s.add((x, z))
            except ValueError: pass
        if s: out[kind] = s
    return out

class ObjIndex:
    def __init__(self, objs):
        self.objs = objs; self.b = collections.defaultdict(list)
        for k, (tpl, x, z, yaw) in enumerate(objs): self.b[(int(x // 32), int(z // 32))].append(k)
    def nearest(self, x, z, r=ASSIGN_M):
        bx, bz = int(x // 32), int(z // 32); best = None
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for k in self.b.get((bx + dx, bz + dz), ()):
                    _, ox, oz, _ = self.objs[k]; d = (ox - x) ** 2 + (oz - z) ** 2
                    if d <= r * r and (best is None or d < best[0]): best = (d, k)
        return best[1] if best else None

LEAN_MAX = 45.0   # [D] v59z221
def _plane(rot):
    """v59z221: 2 x 2 (world x, z from the object's floor plane x, z) and its inverse, None for an object standing on edge"""
    k = tuple(round(q, 3) for q in rot); c = _plane.__dict__.setdefault("c", {})
    if k not in c:
        import objrot
        R = objrot.mat(*rot); a, b, d, e = R[0][0], R[0][2], R[2][0], R[2][2]; det = a * e - b * d
        c[k] = None if max(abs(objrot.wrap(rot[1])), abs(objrot.wrap(rot[2]))) > LEAN_MAX or abs(det) < 0.2 else ((a, b, d, e), (e / det, -b / det, -d / det, a / det))
    return c[k]
def to_local(o, x, z):
    _, ox, oz, rot = o; m = _plane(rot); dx, dz = x - ox, z - oz
    if m is None: return None
    i = m[1]; return (int(round(i[0] * dx + i[1] * dz)), int(round(i[2] * dx + i[3] * dz)))
def to_world(o, lx, lz):
    _, ox, oz, rot = o; m = _plane(rot)
    if m is None: return None
    f = m[0]; return (int(round(ox + f[0] * lx + f[1] * lz)), int(round(oz + f[2] * lx + f[3] * lz)))

def near_hit(cell, S):
    x, z = cell
    return any((x + a, z + c) in S for a in (-1, 0, 1) for c in (-1, 0, 1))

BUILD_KIND, BUILD_INST, BUILD_SHARE = "strip", 2, 0.05   # [V hold-one-map-out 2026-11-22: strip 36 % precision / 13 % recall at (2, 5 %) - the survey verifies
#   every predicted strip with game rays, so recall counts more than precision for a probe order]

def build(target_keys, kind=BUILD_KIND, inst=BUILD_INST, share=BUILD_SHARE, out_one=None):
    """v59z175 NEW-MAP STRIP PRIOR (USER 2026-11-22: 'Build the new-map strip prior from the shared object data? - build this please'): for each target
    map, the strip (gap / jump) cells every OTHER map's verified survey learned near its objects, stamped onto the target's instances of the same
    templates -> Maps/<key>/strip_prior.json {'cells': {'x,z': [instances, share]}}; brainlib/survey.py probes the strips through those cells first"""
    keys = sorted(k for k in os.listdir(os.path.join(ROOT, "Maps")) if os.path.isdir(os.path.join(ROOT, "Maps", k)))
    src = {}
    for k in keys:
        L = learned_of(k)
        if kind not in L: continue
        objs = objects_of(k)
        if not objs: continue
        idx = ObjIndex(objs); inst_ = collections.defaultdict(set)
        for c in L[kind]:
            j = idx.nearest(c[0], c[1])
            if j is not None and to_local(objs[j], c[0], c[1]) is not None: inst_[j].add(to_local(objs[j], c[0], c[1]))
        src[k] = dict(objs=objs, inst=inst_, tpls=collections.Counter(o[0] for o in objs))
    print(f"  library maps with '{kind}' data: {sorted(src)}")
    done = 0
    for k in target_keys:
        objs = objects_of(k)
        if not objs: print(f"  {k}: no StaticObjects.con - no prior"); continue
        lib = collections.defaultdict(collections.Counter); ninst = collections.Counter(); used = []
        for k2, m2 in src.items():
            if k2 == k: continue
            used.append(k2)
            for tpl, n in m2["tpls"].items(): ninst[tpl] += n
            for j, cells in m2["inst"].items():
                for c in cells: lib[m2["objs"][j][0]][c] += 1
        P = {}; tpls_hit = set()
        for o in objs:
            for c, n in (lib.get(o[0]) or {}).items():
                sh = n / max(1, ninst[o[0]])
                if n >= inst and sh >= share:
                    w = to_world(o, c[0], c[1])
                    if w is None: continue
                    key_ = f"{w[0]},{w[1]}"; tpls_hit.add(o[0])
                    if key_ not in P or P[key_][0] < n: P[key_] = [n, round(sh, 3)]
        outp = out_one or os.path.join(ROOT, "Maps", k, "strip_prior.json")
        json.dump({"note": "v59z175 tools/tplprior.py: gap / jump strip cells learned near the same static object templates on other maps (object frame); "
                           "'x,z' -> [instances that learned it, share of the template's instances]; brainlib/survey.py probes strips through these first",
                   "kind": kind, "min_inst": inst, "min_share": share, "source_maps": used, "templates": len(tpls_hit),
                   "objects": len(objs), "cells": P}, open(outp, "w"), separators=(",", ":"))
        done += 1; print(f"  {k}: {len(P)} predicted cells from {len(tpls_hit)} templates ({len(objs)} objects, library {len(used)} maps) -> {outp}")
    return done

def main():
    global MIN_INST, MIN_SHARE
    args = sys.argv[1:]; only = None; jout = None
    if "--build" in args:
        tg = args[args.index("--build") + 1]; out_one = args[args.index("--out") + 1] if "--out" in args else None
        keys = sorted(k for k in os.listdir(os.path.join(ROOT, "Maps")) if os.path.isdir(os.path.join(ROOT, "Maps", k))) if tg == "all" else tg.split(",")
        n = build(keys, out_one=out_one if tg != "all" else None); sys.exit(0 if n else 1)
    if "--maps" in args: only = set(args[args.index("--maps") + 1].split(","))
    if "--inst" in args: MIN_INST = int(args[args.index("--inst") + 1])
    if "--share" in args: MIN_SHARE = float(args[args.index("--share") + 1])
    if "--json" in args: jout = args[args.index("--json") + 1]
    keys = sorted(k for k in os.listdir(os.path.join(ROOT, "Maps")) if os.path.isdir(os.path.join(ROOT, "Maps", k)) and (only is None or k in only))
    M = {}
    for k in keys:
        L = learned_of(k)
        if not L: continue
        objs = objects_of(k)
        if not objs: print(f"  {k}: learned {sorted(L)} but no StaticObjects.con found - skipped"); continue
        idx = ObjIndex(objs); per = {}
        for kind, S in L.items():
            inst = collections.defaultdict(set); near = set()
            for c in S:
                j = idx.nearest(c[0], c[1])
                if j is None: continue
                if to_local(objs[j], c[0], c[1]) is None: continue
                near.add(c); inst[j].add(to_local(objs[j], c[0], c[1]))
            per[kind] = dict(S=S, near=near, inst=inst)
        M[k] = dict(objs=objs, idx=idx, per=per, tpls=collections.Counter(o[0] for o in objs))
        print(f"  {k}: {len(objs)} objects, {len(M[k]['tpls'])} templates, learned " + ", ".join(f"{kd} {len(v['S'])}" for kd, v in per.items()))
    # ---- self-check of the frame: ladders.json centres in their tower's frame must agree across instances / maps
    lad = collections.defaultdict(list)
    for k, m in M.items():
        p = os.path.join(ROOT, "Maps", k, "ladders.json")
        if not os.path.exists(p): continue
        for Ld in json.load(open(p)).get("ladders") or []:
            c = Ld["centre"]; j = m["idx"].nearest(c[0], c[2], 30.0)
            if j is not None and m["objs"][j][0] == Ld["tpl"]: lad[Ld["tpl"]].append((k, to_local(m["objs"][j], c[0], c[2])))
    for tpl, v in sorted(lad.items()):
        loc = collections.Counter(q[1] for q in v); print(f"  FRAME CHECK {tpl}: {len(v)} ladders on {len({q[0] for q in v})} maps -> local offsets {dict(loc.most_common(4))}")
    # ---- hold one map out
    res = {}; tot = collections.defaultdict(lambda: collections.Counter())
    for k, m in M.items():
        res[k] = {}
        for kind, pk in m["per"].items():
            lib = collections.defaultdict(collections.Counter); ninst = collections.Counter(); maps_with = set()
            for k2, m2 in M.items():
                if k2 == k or kind not in m2["per"]: continue
                maps_with.add(k2)
                for tpl, n in m2["tpls"].items(): ninst[tpl] += n
                for j, cells in m2["per"][kind]["inst"].items():
                    tpl = m2["objs"][j][0]
                    for c in cells: lib[tpl][c] += 1
            P = set(); inst_known = 0
            for o in m["objs"]:
                cs = lib.get(o[0])
                if not cs: continue
                inst_known += 1
                for c, n in cs.items():
                    if n >= MIN_INST and n / max(1, ninst[o[0]]) >= MIN_SHARE: P.add(to_world(o, c[0], c[1]))
            S = pk["S"]; near = pk["near"]
            hit_S = sum(1 for c in S if near_hit(c, P)); hit_P = sum(1 for c in P if near_hit(c, S))
            ch = []
            for sx, sz in ((SHIFT_M, 0), (-SHIFT_M, 0), (0, SHIFT_M), (0, -SHIFT_M)):
                Ps = {(c[0] + int(sx), c[1] + int(sz)) for c in P}; ch.append(sum(1 for c in Ps if near_hit(c, S)) / max(1, len(Ps)))
            r = dict(learned=len(S), near=len(near), coverage=len(near) / max(1, len(S)), tpl_known=inst_known / max(1, len(m["objs"])), predicted=len(P),
                     recall=hit_S / max(1, len(S)), recall_near=sum(1 for c in near if near_hit(c, P)) / max(1, len(near)), precision=hit_P / max(1, len(P)),
                     chance=sum(ch) / len(ch), train_maps=len(maps_with))
            r["lift"] = r["precision"] / r["chance"] if r["chance"] > 0 else None
            res[k][kind] = r
            t = tot[kind]; t["learned"] += len(S); t["near"] += len(near); t["hitS"] += hit_S; t["P"] += len(P); t["hitP"] += hit_P; t["maps"] += 1
    print(f"\nHOLD-ONE-MAP-OUT (assign {ASSIGN_M:.0f} m, a predicted cell needs >= {MIN_INST} instances and >= {MIN_SHARE:.0%} of the template's instances)")
    for k, rr in res.items():
        for kind, r in rr.items():
            print(f"  {k:30s} {kind:8s} learned {r['learned']:6d} near objects {r['coverage']:5.0%} | tpl known {r['tpl_known']:5.0%} | predicted {r['predicted']:6d} "
                  f"recall {r['recall']:5.0%} (near {r['recall_near']:5.0%}) precision {r['precision']:5.0%} chance {r['chance']:5.0%} lift {('%.1f' % r['lift']) if r['lift'] else '-':>4} | trained on {r['train_maps']} maps")
    print("\nALL MAPS (cell-weighted)")
    for kind, t in tot.items():
        print(f"  {kind:8s} maps {t['maps']:2d} learned {t['learned']:7d} near objects {t['near'] / max(1, t['learned']):5.0%} recall {t['hitS'] / max(1, t['learned']):5.0%} "
              f"precision {t['hitP'] / max(1, t['P']):5.0%} (predicted {t['P']})")
    if jout: json.dump(res, open(jout, "w"), indent=1)

if __name__ == "__main__":
    main()
