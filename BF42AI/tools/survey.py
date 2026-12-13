import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import rfa, lzo, smparse, tplres, pickle
A = '/mnt/user-data/uploads/Battlefield 1942/Mods/bf1942/Archives/'
arch = {}
# v55: BF_MESH_RFAS = mesh archives in load order (os.pathsep-separated; later overrides); default = the cloud copies of the base game's
for f in [p for p in os.environ.get('BF_MESH_RFAS', os.pathsep.join(A + n for n in ('standardMesh.rfa', 'StandardMesh_001.rfa'))).split(os.pathsep) if p]:
    d = open(f, 'rb').read(); f = os.path.basename(f)
    for e in rfa.entries(d):
        if e[0].lower().endswith('.sm'): arch[e[0].split('/')[-1][:-3].lower()] = (f, d, e)   # _001 later -> overrides [U: load order]
names = set(l.split()[1] for l in open(sys.argv[1], encoding='latin1') if l.strip().lower().startswith('object.create') and len(l.split()) > 1)
files = set(m[0] for n in names for m in tplres.meshes(n) if m[3] == '1')
store = {}
for f in sorted(files):
    if f not in arch: print(f, 'MISSING'); continue
    src, d, e = arch[f]; b = lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]
    try: cm = smparse.colmeshes(b)
    except Exception as ex: print(f, 'ERR', ex); continue
    store[f] = cm; print('%-28s %-22s v%d ncol %d' % (f, src, b[0], len(cm)), [(len(V), len(F), ver) for V, F, ver in cm])
pickle.dump(store, open(sys.argv[2], 'wb'))
