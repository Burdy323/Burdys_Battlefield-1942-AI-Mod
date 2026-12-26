"""armorfaces.py (v53k, 2026-11-01, USER: tanks fire at flanks, keep the front toward the enemy) - offline, cloud.
FACT (Sherman/PanzerIV/Tiger/M10 hull collision meshes): faces carry different materials by position - e.g. Sherman 52 at the front (z +1.8..+2.4),
51 mid / sides, 50 at the rear; Tiger 54 front, 53 mid, 51 rear - and every AT damage table gives the higher-numbered material less damage (Sherman
shell attGroup 236: 50:10 51:5 52:4 53:2.5 54:1). +z = vehicle front (driver hatch at z +1.22 on the Sherman, entry points at z +-1.2).
For each land vehicle: the hull = the geometry of its '<Name>Complex' bundle (else the first geometry), collision faces classified by their normal
(|nz| > 0.6: front / rear by the face's z, |ny| > 0.6: top / bottom by its y, else side; normal signs are not used - winding varies) -> area-weighted materials per sector.
s8t488 (USER 2026-12-21: gaps found and made right when a mod is loaded, without Claude): the folder rule left 38 of FH's 186 land drivers with no armour (two
vehicles in one folder, a mesh in the second geometry, names with a slash) and gave 10 more that of a small part - a truck's tailgate, the Sahariana's windshield, the
WillySAS's jerry cans. fill(): a land driver with none, or with one from a part under FILL_FRAC of its largest one, takes the largest living hull part of its template
tree (no wheel, turret, seat, wreck, far model). [V all mods]: the largest part IS the folder rule's hull on 137 of the 148 FH vehicles that had one.
usage: python3 armorfaces.py <Objects extract>/Objects/Vehicles/Land|- <dir with *.sm or standardMesh rfa list> vehicles_bf1942.json [<Objects extract>]"""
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

FILL_FRAC = 0.4
def fill(objdir, rfap, V):
    """-> ([(vehicle, geometry)] filled, [land drivers still without])"""
    import vehsize, vehcrew
    T, _ = vehcrew.parse(objdir); Z = vehsize.Sizer(T, vehsize.mesh_index(rfap), hullaim.geom_files(objdir)); C = {}; got, left = [], []
    def sec(g):
        if g not in C:
            de = Z.mesh(g); C[g] = None
            if de:
                try: C[g] = sectors(lzo.read(*de) if de[1][1] != de[1][2] else de[0][de[1][3]:de[1][3] + de[1][2]])
                except Exception as ex: print(g, 'parse error', ex)
        return C[g]
    def area(s): return sum(sum(c.values()) for c in s.values()) if s else 0.0
    def tree(n, dep, acc):
        for q in Z.variants(n):
            t = T[q]; ty = t['type'].lower()
            if dep > 5 or ty in vehsize.SKIP or ty in ('spring', 'engine', 'wing') or (dep and ty in ('playercontrolobject', 'rotationalbundle')): continue
            g = (t['p'].get('geometry') or [None])[0]
            if g and sec(g): acc.append((area(sec(g)), g))
            for c, _o in vehsize.living(t): tree(c, dep + 1, acc)
        return acc
    for k, v in V.items():
        if not (vehsize.on_land(v) and vehsize.drives(v)): continue
        best = max(tree(k, 0, []), default=None); cur = v.get('armor')
        if best and (not cur or area(cur.get('area')) < FILL_FRAC * best[0]):
            s_ = sec(best[1]); v['armor'] = dict(hull=best[1], dominant={s: int(max(c, key=lambda m: c[m])) for s, c in s_.items()}, area=s_); got.append((k, best[1]))
        elif not cur: left.append(k)
    return got, left

def main():
    land, arcs, vj = sys.argv[1], sys.argv[2].split(','), sys.argv[3]
    meshes = {}
    for arc in arcs:
        d = open(arc, 'rb').read()
        for e in rfa.entries(d):
            n = e[0].replace('\\', '/').lower()
            if n.endswith('.sm'): meshes[n.split('/')[-1][:-3]] = (d, e)
    D = json.load(open(vj)); V = D['vehicles']; out = {}; FILES = hullaim.geom_files(land) if land != '-' else {}   # s8t434: the mesh file may have another name (GeometryTemplate.file)
    for folder in sorted(os.listdir(land)) if land != '-' else []:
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
    if len(sys.argv) > 4:
        got, left = fill(sys.argv[4], os.pathsep.join(arcs), V); D['_no_armor'] = left
        print('filled', len(got), ' '.join(f'{k}:{g}' for k, g in got), '| still none', len(left), ' '.join(left))
    D['_source_armor'] = 'tools/armorfaces.py (v53k; s8t488 largest hull part where the folder rule finds none / a small part): hull collision faces by normal -> materials per sector (front/side/rear/top/bottom)'
    json.dump(D, open(vj, 'w'), indent=1)

if __name__ == '__main__': main()
