"""v59x SHIP LADDER FACES (USER s8t28: 'lets go back to Midway and the ladder issue'). mapbuild FAST step 'ladderaxis' (MAPGEN_VER 6), after
navalgen: adds to every ladder of Maps/<key>/naval.json its face normal and width (ship-template x/z), in place; navalgen.py writes the same
fields on fresh builds. FACTS [V s8t28, standardMesh.rfa]: shokaku_lad_01..04_m1 collision meshes = ONE vertical plane 0.62 m wide (local x
-0.31..0.31), 0.04 m thick (local z -0.02..0.02), 2.9-5.7 m tall (local y); 8 vertices / 4 faces, normals local -z and +z -> the climbable
surface is that plane and a soldier must walk INTO it (along -/+ local z) within its 0.62 m width. Shokaku #12 (lad_03): deck nodes at its foot
lie on BOTH sides (nearest 0.13 m from the centre); #11 / #13 / #14 / #9 / #3: one side only [V deck_shokaku.bin]. The bots aimed at the
centre from wherever the path arrived (s8t23: 1.4-2.3 m off, -x side) -> no latch. normal = R @ (0, 0, 1) (xz, unit), width = mesh x extent.
usage: ladderaxis.py <naval.json (updated in place)>   (env BF_OBJ_RFAS / BF_MESH_RFAS as navalgen)"""
import sys, os, json, math
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tplres, rfa, lzo, smparse, worldnav

path = sys.argv[1]
nd = json.load(open(path))
arch = {}
for f in [p for p in os.environ.get('BF_MESH_RFAS', '').split(os.pathsep) if p] or ['/mnt/user-data/uploads/Battlefield 1942/Mods/bf1942/Archives/standardMesh.rfa',
                                                                                   '/mnt/user-data/uploads/Battlefield 1942/Mods/bf1942/Archives/StandardMesh_001.rfa']:
    if not os.path.exists(f): continue
    d = open(f, 'rb').read()
    for e in rfa.entries(d):
        if e[0].lower().endswith('.sm'): arch[e[0].split('/')[-1][:-3].lower()] = (d, e)

def colmesh(f):
    if f not in arch: return None
    d, e = arch[f]
    try: return smparse.colmeshes(lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]])
    except Exception: return None

SKIP = ('soldier', 'spawnpoint', 'objectspawner', 'supplydepot', 'firearms', 'projectile', 'camera', 'sound', 'emitter', 'particlesystem',
        'effectbundle', 'entrypoint', 'seatobject')
def walk(name, P, R, depth, acc):   # = navalgen.walk (template tree, composed transforms, LodObject -> first child)
    t = tplres.OT.get(name.lower())
    if t is None or depth > 8: return
    typ = t['type'].lower()
    acc.append(((tplres.GT[t['geom']]['file'] if t['geom'] in tplres.GT else None) if t['geom'] else None, P, R))
    if typ in SKIP: return
    for k, pos, rot in (t['kids'][:1] if typ == 'lodobject' else t['kids']):
        pos = (list(pos) + [0.0, 0.0, 0.0])[:3]; rot = tuple((list(rot) + [0.0, 0.0, 0.0])[:3])
        walk(k, P + R @ np.array(pos, float), R @ (worldnav.rotm(*rot) if rot != (0, 0, 0) else np.eye(3)), depth + 1, acc)

done = miss = 0
for tpl, sd in (nd.get('ships') or {}).items():
    L = sd.get('ladders') or []
    if not L: continue
    acc = []; walk(tpl, np.zeros(3), np.eye(3), 0, acc); found = []
    for f, P, R in acc:
        if not f or not ('_lad_' in f or f.startswith('ladder')): continue
        cm = colmesh(f)
        if not cm: continue
        V = np.array([v[:3] for v in cm[-1][0]], float)
        if not len(V): continue
        W = (R @ V.T).T + P; c = (W.min(0) + W.max(0)) / 2; n = R @ np.array([0, 0, 1.0]); h = math.hypot(n[0], n[2]) or 1.0
        found.append((f, c, (n[0] / h, n[2] / h), float(V[:, 0].max() - V[:, 0].min())))
    for l in L:
        best = min(found, key=lambda q: float(np.linalg.norm(q[1] - np.array(l['centre']))) + (0 if q[0] == l['mesh'] else 100), default=None)
        if best is None or float(np.linalg.norm(best[1] - np.array(l['centre']))) > 0.1: miss += 1; continue
        l['normal'] = [round(best[2][0], 3), round(best[2][1], 3)]; l['width'] = round(best[3], 2); done += 1
nd.setdefault('notes', {})['ladder_normal'] = "v59x ladderaxis.py: ladder face normal (ship-template x, z) + width; walk INTO the plane along -/+ normal"
tmp = path + '.tmp'; json.dump(nd, open(tmp, 'w'), indent=1); os.replace(tmp, path)
print('ladders with a face normal %d, not matched %d' % (done, miss))
