"""v59r LAND LADDERS for every map (USER 2026-11-05: 'make sure all of this logic is applied to prior maps we've ran (Tobruk, Cassino,
Stalingrad) - i.e. ladder usage ...'). mapbuild FAST step 'laddergen' (MAPGEN_VER 5): Maps/<key>/ladders.json.
FACTS [V s8t22 level archives]: StaticObjects.con: Stalingrad 6 x ladder_10m_m1, Cassino 2 x ladder_10m_m1, Tobruk none as a top-level object.
Ships: ladders are meshes named *_lad_* (navalgen). Here: every static object's template tree (tplres, composed transforms as navalgen.walk),
every mesh named 'ladder*' or '*_lad_*' with a collision mesh -> world bounds of that collision mesh = the ladder: centre (x, y, z), top_y,
bottom_y, the object's forward (x, z) [the climbing side is not known - U]. Ship templates are not static objects (ObjectSpawners) -> naval.json.
s8t510 LADDER MATERIAL. FACTS [V 4554 collision meshes of bf1942 / BF1918 / FH, scratch mats.py]: the game knows a ladder by the surface material of its collision
faces - 192 wood, 193 metal, 195 rope / net - and only ladders and climbing nets carry them (195 also three small props under CLIMB_MIN_M); names do not tell:
Broodseinde's 79 'trench_ladder' and 2 'woodladder_4m_m1' were never found (1 of 82), so every trench there was closed for the bots. RULE [D]: 'climbs' = every
static object's faces of these materials, CLIMB_MIN_M high or more: foot and head (the middle of its lowest / highest CLIMB_END_M), 'n' = the way one climbs
(x, z; from the foot to the head where the ladder leans, else across its flat side - 'lean' 0: either side), read by brainlib/navgraph.add_ladders.
'ladders' (found by name, for the men who hang on one: brainlib/ladders.py) as before.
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

LADDER_MATS = (192, 193, 195); CLIMB_MIN_M, CLIMB_END_M, LEAN_M = 0.9, 0.35, 0.15   # [V] / [D] (s8t510, rule at the top)
def climb(cm, P, R):
    """the climbable faces of a collision mesh in the world -> dict, or None"""
    V, F = cm[-1][0], cm[-1][1]; ix = [i for f in F if len(f) > 3 and f[3] in LADDER_MATS for i in f[:3]]
    if not ix: return None
    Q = (R @ np.array([V[i][:3] for i in ix], float).T).T + P; lo, hi = float(Q[:, 1].min()), float(Q[:, 1].max())
    if hi - lo < CLIMB_MIN_M: return None
    U = np.unique(np.round(Q, 3), axis=0); a, b = U[U[:, 1] < lo + CLIMB_END_M].mean(0), U[U[:, 1] > hi - CLIMB_END_M].mean(0); d = np.array([b[0] - a[0], b[2] - a[2]]); ln = float(np.hypot(*d))
    T = Q.reshape(-1, 3, 3); N = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); s = np.sum((N[:, 0] + 1j * N[:, 2]) ** 2 / np.maximum(np.hypot(N[:, 0], N[:, 2]), 1e-9)); th = np.angle(s) / 2; n = np.array([np.cos(th), np.sin(th)])   # across its flat side: the axis most of its surface faces
    if ln > LEAN_M:
        if n @ d < 0: n = -n
        if n @ d < 0.7 * ln: n = d / ln
    else: ln = 0.0
    r2 = lambda q: [round(float(v), 2) for v in q]
    return {'foot': r2((a[0], lo, a[2])), 'head': r2((b[0], hi, b[2])), 'n': [round(float(v), 3) for v in n], 'lean': round(ln, 2)}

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

out = []; seen = set(); nomesh = 0; climbs = []; cseen = set()
for o in objs:
    acc = []; R0 = worldnav.rotm(*((list(o['rot']) + [0, 0, 0])[:3])); walk(o['tpl'], np.array(o['pos'], float), R0, 0, acc)
    for nm, f, P, R, co in acc:
        cm = colmesh(f) if f else None; q = climb(cm, P, R) if cm else None   # s8t510 LADDER MATERIAL
        if q and tuple(q['foot'] + q['head']) not in cseen: cseen.add(tuple(q['foot'] + q['head'])); climbs.append(dict(tpl=o['tpl'], mesh=f, **q))
        if not is_ladder(f) and not is_ladder(nm): continue
        if not cm: nomesh += 1; continue
        Vt, Ft, _ = cm[-1]; L = np.array([v[:3] for v in Vt], float)
        if not len(L): nomesh += 1; continue
        W = (R @ L.T).T + P; lo, hi = W.min(0), W.max(0); c = (lo + hi) / 2; fw = R @ np.array([0, 0, 1.0])
        key = tuple(np.round(c, 1))
        if key in seen: continue
        seen.add(key)
        out.append({'tpl': o['tpl'], 'mesh': f, 'centre': [round(float(v), 2) for v in c], 'top_y': round(float(hi[1]), 2), 'bottom_y': round(float(lo[1]), 2),
                    'size': [round(float(v), 2) for v in (hi - lo)], 'fwd': [round(float(fw[0]), 3), round(float(fw[2]), 3)]})
json.dump({'ladders': out, 'climbs': climbs, 'objects': len(objs), 'ladder_meshes_without_collision': nomesh}, open(outp, 'w'), indent=1)
print('ladders %d (objects %d, ladder meshes without a collision mesh %d)' % (len(out), len(objs), nomesh))
print('climbs %d: %s' % (len(climbs), ', '.join('%s x%d' % (m, sum(1 for c in climbs if c['mesh'] == m)) for m in sorted({c['mesh'] for c in climbs}))))
for l in out: print('  %-16s %-22s centre %s y %.2f..%.2f size %s' % (l['tpl'], l['mesh'], l['centre'], l['bottom_y'], l['top_y'], l['size']))
