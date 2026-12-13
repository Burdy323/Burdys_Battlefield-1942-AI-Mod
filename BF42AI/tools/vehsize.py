"""v54 offline: land-vehicle footprints from the game's collision meshes -> vehicles_bf1942.json 'footprint' [x0, x1, z0, z1] (vehicle-local
metres, z forward). For each land vehicle: walk its ObjectTemplate tree (addTemplate children + setPosition offsets, depth <= 5, soldiers /
projectiles / effects skipped), take every geometry's FIRST collision mesh (standardMesh.rfa .sm, tools/smparse.py) and keep the union of
their x / z extents (parts > 30 m ignored). Rotating parts (turrets) are taken at their rest pose [U: hull-only would be smaller].
usage: python3 vehsize.py <Objects dir> <standardMesh.rfa> <vehicles_bf1942.json (updated in place)>"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vehcrew, rfa, lzo, smparse, hullaim
objdir, rfap, outp = sys.argv[1], sys.argv[2], sys.argv[3]
T, _ = vehcrew.parse(objdir)
ents = {}   # v56: rfap may be several archives (os.pathsep-separated, load order: a later one overrides)
for _rp in [x for x in rfap.split(os.pathsep) if x]:
    _d = open(_rp, 'rb').read()
    for e in rfa.entries(_d): ents[e[0].lower().replace('\\', '/').split('/')[-1]] = (_d, e)
cache = {}; FILES = hullaim.geom_files(objdir); MESH = hullaim.Meshes(ents, FILES)   # s8t434: GeometryTemplate.file (rules in hullaim.py)
SKIP = ('soldier', 'supplydepot', 'spawnpoint', 'firearms', 'projectile', 'camera', 'sound', 'emitter', 'particlesystem', 'effectbundle')
def bounds(g):
    if g in cache: return cache[g]
    de = ents.get(FILES.get(g.lower(), g.lower()) + '.sm') or ents.get(g.lower() + '.sm'); r = None
    if de:
        d, e = de; b = lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]
        try:
            ms = smparse.colmeshes(b)
            if ms and ms[0][0]: V = ms[0][0]; r = (min(v[0] for v in V), max(v[0] for v in V), min(v[2] for v in V), max(v[2] for v in V), min(v[1] for v in V), max(v[1] for v in V))
        except Exception: pass
    cache[g] = r; return r
def walk(n, off, dep, acc):
    t = T.get(n)
    if not t or dep > 5 or t['type'].lower() in SKIP: return
    g = (t['p'].get('geometry') or [None])[0]
    if g:
        b = bounds(g)
        if b and (b[1] - b[0]) < 30 and (b[3] - b[2]) < 30: acc.append((b[0] + off[0], b[1] + off[0], b[2] + off[2], b[3] + off[2], b[4] + off[1], b[5] + off[1]))
    for c, o in t['kids']: walk(c, (off[0] + o[0], off[1] + o[1], off[2] + o[2]), dep + 1, acc)
J = json.load(open(outp)); n = 0
for name, v in J['vehicles'].items():
    if v.get('category') not in ('VCLand', 'Land'): continue
    acc = []; walk(name, (0.0, 0.0, 0.0), 0, acc)
    for k_ in ('aim_y', 'aim_p', 'ground_y', 'body_y'): v.pop(k_, None)
    try: v.update(hullaim.aim(T, MESH, name) or {})   # s8t434 HULLAIM: where a shell has to go
    except Exception as e_: print('hullaim', name, repr(e_))
    if not acc: continue
    fp = [round(min(a[0] for a in acc), 2), round(max(a[1] for a in acc), 2), round(min(a[2] for a in acc), 2), round(max(a[3] for a in acc), 2)]
    if v.get('vtype') in ('VTHeavyTank', 'VTLightTank', 'VTTankHunter', 'VTApc') and abs(fp[0] + fp[1]) > 0.6:   # s8t434: a tank is as wide to the left as to the right - a loose part on one side (FH King Tiger: -2.0 .. +3.5) is no hull
        w_ = min(-fp[0], fp[1]); fp[0], fp[1] = (-w_, w_) if w_ > 0.8 else (fp[0], fp[1])
    # v59z28 (USER s8t59: bazookas missed a half-track every shot): the vertical extent of the parts at least 0.3 m tall (wheels / flat parts
    # skipped) = 'hull_y' [y0, y1] vehicle-local metres above the position point - the brain aims at the lower-middle of it (open-topped
    # half-tracks / jeeps were missed by an aim point 1.0 m above the position point: M3A1 hull -0.75..1.30, Kubelwagen -0.45..0.44)
    ys = [(a[4], a[5]) for a in acc if a[5] - a[4] >= 0.3]
    if ys: v['hull_y'] = [round(min(y[0] for y in ys), 2), round(max(y[1] for y in ys), 2)]
    if fp[1] - fp[0] < 0.3 or fp[3] - fp[2] < 0.3: continue   # a tripod / pole only (stationary guns) -> the brain's per-type default
    v['footprint'] = fp; n += 1
J['_footprint_source'] = 'tools/vehsize.py (v54; v59z28 hull_y; s8t434 mesh file names, aim_y / aim_p / ground_y / body_y by tools/hullaim.py): union of the template tree collision meshes (standardMesh.rfa)'
json.dump(J, open(outp, 'w'), indent=1)
print(n, 'land vehicles with a footprint')
