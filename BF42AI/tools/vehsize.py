"""v54 offline: land-vehicle footprints from the game's collision meshes -> vehicles_<mod>.json 'footprint' [x0, x1, z0, z1] (vehicle-local
metres, z forward). For each land vehicle: walk its ObjectTemplate tree (addTemplate children + setPosition offsets, depth <= 5, soldiers /
projectiles / effects skipped), take every geometry's FIRST collision mesh (standardMesh.rfa .sm, tools/smparse.py) and keep the union of
their x / z extents (parts > 30 m ignored). Rotating parts (turrets) are taken at their rest pose [U: hull-only would be smaller].
s8t487 (USER 2026-12-20: 'make it so every mod automatically has these values calculated when you load said mod for the first time'): run by
tools/modgen.py at a mod's first load, by tools/levelveh.py for a vehicle only one map ships. FACTS [V vehicles_FH.json + modwork/FH/objects]: 13 FH
land vehicles had no size - gmc, bedford, opelblitz, zis5 (+ their ammo trucks), five '...random' tanks: 'ObjectTemplate.setRandomGeometries 2' - the
child 'lodgmc' exists only as lodgmc1 / lodgmc2 (the game picks one) and the walk ended there. RULES: a child that does not exist is its
numbered variant with the largest box (the game picks one: FH 'pantherdkingtigerrandom' is a Panther of 6.6 m or a King Tiger of 7.5 m; seats and aim
heights are the first one's, tools/vehcrew.walk, hullaim.parts); a vehicle's wreck, far model and cockpit are no part of the living hull (as
hullaim.parts since s8t434): the wreck's barrel or thrown track made 53 of FH's 186 land drivers too big (Valentine II 14.3 m long instead of 6.7,
IS-2 10.4 / 7.1, King Tiger 9.5 / 7.5, Sherman 3.0 m wide instead of 2.4). [V 12 replays 12-17 .. 12-20, pairs of driving vehicles within 0.5 m of
touching]: real vehicles cannot stand in each other - boxes overlapping > 0.3 m with / without the wreck: Sherman 19 / 0 of 46, Sherman105mm 44 / 3 of
160, PantherG 101 / 17 of 197, OpelBlitz 7 / 0 of 11, and the smaller boxes still touch (Sherman 0.17 m deep at most). A part whose first collision mesh is empty gives its next one; a vehicle that drives on land
but is listed as a boat or a plane (FH lvt4, EoD vespa: a car / tank engine on the throttle, no submarine) gets its footprint too, nothing else.
usage: python3 vehsize.py <Objects dir> <standardMesh.rfa[;more, a later one overrides]> <vehicles_<mod>.json (updated in place)>"""
import sys, os, json, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vehcrew, rfa, lzo, smparse, hullaim
SKIP = ('soldier', 'supplydepot', 'spawnpoint', 'firearms', 'projectile', 'camera', 'sound', 'emitter', 'particlesystem', 'effectbundle')


def mesh_index(rfap):
    """{mesh file name: (archive bytes, entry)} of several archives (os.pathsep-separated, load order: a later one overrides)"""
    ents = {}
    for _rp in [x for x in rfap.split(os.pathsep) if x and os.path.isfile(x)]:
        _d = open(_rp, 'rb').read()
        for e in rfa.entries(_d): ents[e[0].lower().replace('\\', '/').split('/')[-1]] = (_d, e)
    return ents


def living(t):
    """a template's children without the wreck / far model / cockpit of a LodObject"""
    kids = t['kids']
    return ([k for k in kids if not re.search(r'(simple|wreck|internal)\d*$', k[0])] or kids[:1]) if 'lodobject' in t['type'].lower() else kids


class Sizer:
    def __init__(self, T, ents, files): self.T, self.ents, self.files, self.cache = T, ents, files, {}
    def variants(self, n):
        """[n], or its numbered variants (setRandomGeometries) when there is no template n"""
        if n in self.T: return [n]
        out = []
        while f'{n}{len(out) + 1}' in self.T: out.append(f'{n}{len(out) + 1}')
        return out
    def mesh(self, g): return self.ents.get(self.files.get(g.lower(), g.lower()) + '.sm') or self.ents.get(g.lower() + '.sm')
    def bounds(self, g):
        if g in self.cache: return self.cache[g]
        de = self.mesh(g); r = None
        if de:
            d, e = de
            try:
                b = lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]; V = next((m[0] for m in smparse.colmeshes(b) if m[0]), None)
                if V: r = (min(v[0] for v in V), max(v[0] for v in V), min(v[2] for v in V), max(v[2] for v in V), min(v[1] for v in V), max(v[1] for v in V))
            except Exception: pass
        self.cache[g] = r; return r
    def parts(self, n, off=(0.0, 0.0, 0.0), dep=0, acc=None):
        """-> [(x0, x1, z0, z1, y0, y1)] of every part of vehicle n, vehicle-local"""
        acc = [] if acc is None else acc; vs = self.variants(n)
        if len(vs) > 1:
            def area(a): return min(max(q[1] for q in a), -min(q[0] for q in a)) * (max(q[3] for q in a) - min(q[2] for q in a)) if a else -99.0   # even width: a loose part on one side is no hull (footprint)
            acc += max((self.parts(q, off, dep, []) for q in vs), key=area); return acc
        t = self.T.get(vs[0]) if vs else None
        if not t or dep > 5 or t['type'].lower() in SKIP: return acc
        g = (t['p'].get('geometry') or [None])[0]
        if g:
            b = self.bounds(g)
            if b and (b[1] - b[0]) < 30 and (b[3] - b[2]) < 30: acc.append((b[0] + off[0], b[1] + off[0], b[2] + off[2], b[3] + off[2], b[4] + off[1], b[5] + off[1]))
        for c, o in living(t): self.parts(c, (off[0] + o[0], off[1] + o[1], off[2] + o[2]), dep + 1, acc)
        return acc


def boat_box(S, n):
    """s8t488: [x0, x1, z0, z1, y0, y1] of boat n's hull = its largest living part (a loose raft or gun beside it is not the hull), or None. FACT [V]: Lcvp 3.4 x 10.9 m,
    Fletcher 115, Gato 98, LCT Mk5 39 x 10.6. A field of its own: 'footprint' makes a vehicle a land obstacle for the brain"""
    best = None; q = [(n, (0.0, 0.0, 0.0), 0)]
    while q:
        m, off, dep = q.pop(0); vs = S.variants(m); t = S.T.get(vs[0]) if vs else None
        if not t or dep > 5 or t['type'].lower() in SKIP: continue
        g = (t['p'].get('geometry') or [None])[0]; b = S.bounds(g) if g else None
        if b:
            a = (b[1] - b[0]) * (b[3] - b[2])
            if best is None or a > best[0]: best = (a, [round(b[i] + off[j], 2) for i, j in ((0, 0), (1, 0), (2, 2), (3, 2), (4, 1), (5, 1))])
        q += [(c, (off[0] + o[0], off[1] + o[1], off[2] + o[2]), dep + 1) for c, o in living(t)]
    return best[1] if best and best[1][3] - best[1][2] >= 1.0 else None


def on_land(v):
    """'land' = a land vehicle by its category; 'drives' = listed as a boat / plane but it drives on land; None"""
    if v.get('category') in ('VCLand', 'Land'): return 'land'
    return 'drives' if drives(v) and v.get('vtype') != 'VTSubmarine' else None   # (a plane's wheel engine has no throttle of its own)


def footprint(acc, vtype):
    """[x0, x1, z0, z1] of the parts, or None (a tripod / pole only)"""
    fp = [round(min(a[0] for a in acc), 2), round(max(a[1] for a in acc), 2), round(min(a[2] for a in acc), 2), round(max(a[3] for a in acc), 2)]
    if vtype in ('VTHeavyTank', 'VTLightTank', 'VTTankHunter', 'VTApc') and abs(fp[0] + fp[1]) > 0.6:   # s8t434: a tank is as wide to the left as to the right - a loose part on one side (FH King Tiger: -2.0 .. +3.5) is no hull
        w_ = min(-fp[0], fp[1]); fp[0], fp[1] = (-w_, w_) if w_ > 0.8 else (fp[0], fp[1])
    return None if fp[1] - fp[0] < 0.3 or fp[3] - fp[2] < 0.3 else fp   # (stationary guns: the brain's per-type default)


def drives(v): return (v.get('drive') or {}).get('type') in ('c_ETCar', 'c_ETTank') and (v.get('drive') or {}).get('throttle_slot') is not None


def size_all(T, ents, files, vehicles):
    """footprint / hull_y / aim_y / aim_p / ground_y / body_y into every land vehicle of vehicles -> (number with a footprint, [vehicles that drive on land and have none])"""
    S = Sizer(T, ents, files); MESH = hullaim.Meshes(ents, files); n = 0; none = []   # s8t434: GeometryTemplate.file (rules in hullaim.py)
    for name, v in vehicles.items():
        kind = on_land(v)
        if v.get('category') in ('VCSea', 'Sea') and v.get('drive'):
            hb = boat_box(S, name)
            if hb: v['hull_box'] = hb
            else: v.pop('hull_box', None)
        if not kind: continue
        acc = S.parts(name); fp = footprint(acc, v.get('vtype')) if acc else None
        if fp is None and drives(v): none.append(name)
        if kind == 'land':
            for k_ in ('aim_y', 'aim_p', 'ground_y', 'body_y'): v.pop(k_, None)
            try: v.update(hullaim.aim(T, MESH, name) or {})   # s8t434 HULLAIM: where a shell has to go
            except Exception as e_: print('hullaim', name, repr(e_))
            # v59z28 (USER s8t59: bazookas missed a half-track every shot): the vertical extent of the parts at least 0.3 m tall (wheels / flat parts
            # skipped) = 'hull_y' [y0, y1] vehicle-local metres above the position point - the brain aims at the lower-middle of it (open-topped
            # half-tracks / jeeps were missed by an aim point 1.0 m above the position point: M3A1 hull -0.75..1.30, Kubelwagen -0.45..0.44)
            ys = [(a[4], a[5]) for a in acc if a[5] - a[4] >= 0.3] or ([(a[4], a[5]) for a in acc] if drives(v) else [])   # s8t487: FH's Goliath is flatter than 0.3 m, its height came from the wreck
            if ys: v['hull_y'] = [round(min(y[0] for y in ys), 2), round(max(y[1] for y in ys), 2)]
        if fp is not None: v['footprint'] = fp; n += 1
    return n, none


def main(objdir, rfap, outp):
    T, _ = vehcrew.parse(objdir); J = json.load(open(outp)); n, none = size_all(T, mesh_index(rfap), hullaim.geom_files(objdir), J['vehicles'])
    J['_footprint_source'] = 'tools/vehsize.py (v54; v59z28 hull_y; s8t434 mesh file names, aim_y / aim_p / ground_y / body_y by tools/hullaim.py; s8t487 random variants, all land drivers): union of the template tree collision meshes (standardMesh.rfa)'
    J['_no_footprint'] = sorted(none); json.dump(J, open(outp, 'w'), indent=1)
    print(n, 'land vehicles with a footprint;', len(none), 'that drive on land have none (default size):', ', '.join(sorted(none)) or '-')


if __name__ == '__main__': main(*sys.argv[1:4])
