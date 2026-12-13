"""armorfaces.py (v53k, 2026-11-01, USER: tanks fire at flanks, keep the front toward the enemy) - offline, cloud.
FACT (Sherman/PanzerIV/Tiger/M10 hull collision meshes): faces carry different materials by position - e.g. Sherman 52 at the front (z +1.8..+2.4),
51 mid / sides, 50 at the rear; Tiger 54 front, 53 mid, 51 rear - and every AT damage table gives the higher-numbered material less damage (Sherman
shell attGroup 236: 50:10 51:5 52:4 53:2.5 54:1). +z = vehicle front (driver hatch at z +1.22 on the Sherman, entry points at z +-1.2).
For each land vehicle: the hull = the geometry of its '<Name>Complex' bundle (else the first geometry), collision faces classified by their normal
(|nz| > 0.6: front / rear by the face's z, |ny| > 0.6: top / bottom by its y, else side; normal signs are not used - winding varies) -> area-weighted materials per sector.
usage: python3 armorfaces.py <Objects extract>/Objects/Vehicles/Land <dir with *.sm or standardMesh rfa list> vehicles_bf1942.json"""
import sys, os, re, math, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import smparse, rfa, lzo, hullaim

def hull_geometry(folder):
    geo = {}; cur = None; typ = None; order = []
    for fn in os.listdir(folder):
        if not fn.lower().endswith('.con'): continue
        for line in open(os.path.join(folder, fn), errors='replace'):
            m = re.match(r'\s*ObjectTemplate\.create\s+(\S+)\s+(\S+)', line, re.I)
            if m: typ, cur = m.group(1), m.group(2); order.append(cur); continue
            m = re.match(r'\s*ObjectTemplate\.geometry\s+(\S+)', line, re.I)
            if m and cur: geo[cur.lower()] = m.group(1)
    for t in order:
        if t.lower().endswith('complex') and t.lower() in geo: return geo[t.lower()]
    return next((geo[t.lower()] for t in order if t.lower() in geo), None)

def sectors(sm):
    agg = collections.defaultdict(lambda: collections.Counter())
    for V, F, ver in smparse.colmeshes(sm):
        for a, b, c, mat in F:
            A, B, C = V[a][:3], V[b][:3], V[c][:3]
            u = [B[i] - A[i] for i in range(3)]; w = [C[i] - A[i] for i in range(3)]
            n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]]; L = math.sqrt(sum(x * x for x in n))
            if L < 1e-9: continue
            nx, ny, nz = (x / L for x in n); ar = L / 2; cz = (A[2] + B[2] + C[2]) / 3; cy = (A[1] + B[1] + C[1]) / 3
            # the normal's SIGN depends on the vertex order (first run: Sherman 'front' = 50 by sign but mat 52 sits at z +1.8..+2.4) -> the
            # axis comes from the normal, the end (front / rear, top / bottom) from where the face lies
            sec = ('front' if cz > 0 else 'rear') if abs(nz) > 0.6 else ('top' if cy > 0 else 'bottom') if abs(ny) > 0.6 else 'side'
            agg[sec][mat] += ar
    return {s: {str(m): round(a, 2) for m, a in c.most_common()} for s, c in agg.items()}

def main():
    land, arcs, vj = sys.argv[1], sys.argv[2].split(','), sys.argv[3]
    meshes = {}
    for arc in arcs:
        d = open(arc, 'rb').read()
        for e in rfa.entries(d):
            n = e[0].replace('\\', '/').lower()
            if n.endswith('.sm'): meshes[n.split('/')[-1][:-3]] = (d, e)
    D = json.load(open(vj)); V = D['vehicles']; out = {}; FILES = hullaim.geom_files(land)   # s8t434: the mesh file may have another name (GeometryTemplate.file)
    for folder in sorted(os.listdir(land)):
        key = folder.lower()
        if key not in V or not os.path.isdir(os.path.join(land, folder)): continue
        g = hull_geometry(os.path.join(land, folder))
        fn = FILES.get(g.lower(), g.lower()) if g else None
        if g and fn not in meshes: fn = g.lower()
        if not g or fn not in meshes: print(folder, 'no hull mesh', g); continue
        d, e = meshes[fn]; sm = lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]
        try: sec = sectors(sm)
        except Exception as ex: print(folder, g, 'parse error', ex); continue
        dom = {s: int(max(c, key=lambda m: c[m])) for s, c in sec.items()}
        V[key]['armor'] = dict(hull=g, dominant=dom, area=sec); out[key] = dom
        print(f'{folder:12s} {g:22s} ' + ' '.join(f'{s}:{dom.get(s)}' for s in ('front', 'side', 'rear', 'top')))
    D['_source_armor'] = 'tools/armorfaces.py (v53k): hull collision faces by normal -> materials per sector (front/side/rear/top/bottom)'
    json.dump(D, open(vj, 'w'), indent=1)

if __name__ == '__main__': main()
