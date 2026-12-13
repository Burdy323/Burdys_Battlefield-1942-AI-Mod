"""v59r LAND LADDERS for every map (USER 2026-11-05: 'make sure all of this logic is applied to prior maps we've ran (Tobruk, Cassino,
Stalingrad) - i.e. ladder usage ...'). mapbuild FAST step 'laddergen' (MAPGEN_VER 5): Maps/<key>/ladders.json.
FACTS [V s8t22 level archives]: StaticObjects.con: Stalingrad 6 x ladder_10m_m1, Cassino 2 x ladder_10m_m1, Tobruk none as a top-level object.
Ships: ladders are meshes named *_lad_* (navalgen). Here: every static object's template tree (tplres, composed transforms as navalgen.walk),
every mesh named 'ladder*' or '*_lad_*' with a collision mesh -> world bounds of that collision mesh = the ladder: centre (x, y, z), top_y,
bottom_y, the object's forward (x, z) [the climbing side is not known - U]. Ship templates are not static objects (ObjectSpawners) -> naval.json.
usage: laddergen.py <level folder (Init.con + StaticObjects.con)> <out ladders.json>"""
import os, sys, re, json
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import rfa, lzo, smparse, tplres, worldnav

lvl, outp = sys.argv[1], sys.argv[2]

def fl(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0   # v59z111: leading number only (FH '-5.384-', see tools/vehcrew.fl)

def find(rel):
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if os.path.relpath(os.path.join(dp, f), lvl).replace('\\', '/').lower() == rel.lower(): return os.path.join(dp, f)
    return None

A = '/mnt/user-data/uploads/Battlefield 1942/Mods/bf1942/Archives/'
arch = {}
for f in [p for p in os.environ.get('BF_MESH_RFAS', os.pathsep.join(A + n for n in ('standardMesh.rfa', 'StandardMesh_001.rfa'))).split(os.pathsep) if p]:
    if not os.path.exists(f): continue
    d = open(f, 'rb').read()
    for e in rfa.entries(d):
        if e[0].lower().endswith('.sm'): arch[e[0].split('/')[-1][:-3].lower()] = (d, e)
_cm = {}
def colmesh(f):
    if f not in _cm:
        r = None
        if f in arch:
            d, e = arch[f]
            try: r = smparse.colmeshes(lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]])
            except Exception: r = None
        _cm[f] = r
    return _cm[f]

def is_ladder(f): return bool(f) and (f.startswith('ladder') or '_lad_' in f)

def walk(name, P, R, depth, acc):
    t = tplres.OT.get(name.lower())
    if t is None or depth > 8: return
    f = (tplres.GT[t['geom']]['file'] if t['geom'] in tplres.GT else None) if t['geom'] else None
    acc.append((name.lower(), f, P, R, t['coll']))
    kids = t['kids'][:1] if t['type'].lower() == 'lodobject' else t['kids']
    for k, pos, rot in kids:
        pos = (list(pos) + [0.0, 0.0, 0.0])[:3]; rot = tuple((list(rot) + [0.0, 0.0, 0.0])[:3])
        walk(k, P + R @ np.array(pos, float), R @ (worldnav.rotm(*rot) if rot != (0, 0, 0) else np.eye(3)), depth + 1, acc)

so = find('StaticObjects.con')
objs = []; cur = None
for line in open(so, encoding='latin1'):
    p = line.split()
    if not p: continue
    k = p[0].lower()
    if k == 'object.create' and len(p) >= 2: cur = {'tpl': p[1].lower(), 'pos': (0.0, 0.0, 0.0), 'rot': (0.0, 0.0, 0.0)}; objs.append(cur)
    elif cur and k == 'object.absoluteposition' and len(p) >= 2: cur['pos'] = tuple((fl(v) for v in p[1].split('/')))
    elif cur and k == 'object.rotation' and len(p) >= 2: cur['rot'] = tuple((fl(v) for v in p[1].split('/')))

out = []; seen = set(); nomesh = 0
for o in objs:
    acc = []; R0 = worldnav.rotm(*((list(o['rot']) + [0, 0, 0])[:3])); walk(o['tpl'], np.array(o['pos'], float), R0, 0, acc)
    for nm, f, P, R, co in acc:
        if not is_ladder(f) and not is_ladder(nm): continue
        cm = colmesh(f) if f else None
        if not cm: nomesh += 1; continue
        Vt, Ft, _ = cm[-1]; L = np.array([v[:3] for v in Vt], float)
        if not len(L): nomesh += 1; continue
        W = (R @ L.T).T + P; lo, hi = W.min(0), W.max(0); c = (lo + hi) / 2; fw = R @ np.array([0, 0, 1.0])
        key = tuple(np.round(c, 1))
        if key in seen: continue
        seen.add(key)
        out.append({'tpl': o['tpl'], 'mesh': f, 'centre': [round(float(v), 2) for v in c], 'top_y': round(float(hi[1]), 2), 'bottom_y': round(float(lo[1]), 2),
                    'size': [round(float(v), 2) for v in (hi - lo)], 'fwd': [round(float(fw[0]), 3), round(float(fw[2]), 3)]})
json.dump({'ladders': out, 'objects': len(objs), 'ladder_meshes_without_collision': nomesh}, open(outp, 'w'), indent=1)
print('ladders %d (objects %d, ladder meshes without a collision mesh %d)' % (len(out), len(objs), nomesh))
for l in out: print('  %-16s %-22s centre %s y %.2f..%.2f size %s' % (l['tpl'], l['mesh'], l['centre'], l['bottom_y'], l['top_y'], l['size']))
