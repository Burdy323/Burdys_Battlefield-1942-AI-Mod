"""s8t434 HULLAIM - where a shell has to go to hit a land vehicle (used by tools/vehsize.py, armorfaces.py)

USER 2026-12-12: 'Most tanks still seem to miss their targets'. FACTS [V replay 20261212-172633, 483 main-gun shots against the targets' real health]:
36 % hurt the target; the gun crews aimed 1.0 m over the position point of every vehicle. In EoD that point is about half way up the hull, so the shells
went to the hull's top edge or the turret. Damage by height over the point (side error < 1.1 m): +0.25 m 15 of 22, +0.5 33 of 56, +1.0 33 of 66, +1.25
7 of 29, +1.5 6 of 30. Shots whose path crossed a part of the target [V collision meshes]: hull with hasCollisionPhysics 77 of 135 hurt it, turret
36 of 66, a body without hasCollisionPhysics 23 of 61 (trucks and M113s 19 of 37, jeeps 3 of 24), nothing crossed 35 of 213 (blast).
And the size tools looked a mesh up by the GeometryTemplate's NAME; its 'GeometryTemplate.file' line may name another file (M60_Patton_Hull_M1 -> file
patton_hull_m1): Patton, Gaz69, M35Open, Zil131Open had no size at all, the M551's footprint was its turret.
RULES [D]: geom_files() = template name -> mesh file. aim(): a vehicle's silhouette over 12 headings on a 0.1 m grid, each cell worth the best part in it
(WT: fixed solid hull 1, turning solid part (turret, wheel) 0.9, part without collision physics 0.5); aim_y = the height whose shells (sideways SIG_X,
up / down SIG_Y) touch the most worth, the middle of the heights within 3 % of the best; aim_p = that share. ground_y = the lowest point of any part."""
import os, sys, math, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smparse, lzo, objfiles

SIG_X, SIG_Y, GRID, YAWS = 0.55, 0.40, 0.1, 12
WT = {'hull': 1.0, 'turn': 0.9, 'soft': 0.5}
SKIP = ('soldier', 'supplydepot', 'spawnpoint', 'firearms', 'projectile', 'camera', 'sound', 'emitter', 'particlesystem', 'effectbundle')


def geom_files(objdir):
    """{GeometryTemplate name: mesh file base name}, lower case (the name itself when no file line)"""
    G = {}
    for dp, _, fs in objfiles.walk(objdir):   # s8t487: a map's objects.pack too (tools/levelveh.py)
        for f in fs:
            if not f.lower().endswith(('.con', '.inc')): continue
            cur = None
            for l in objfiles.open_(os.path.join(dp, f)):
                p = l.split()
                if len(p) >= 3 and p[0].lower() == 'geometrytemplate.create': cur = p[2].lower(); G.setdefault(cur, cur)
                elif len(p) >= 2 and p[0].lower() == 'geometrytemplate.file' and cur: G[cur] = re.split(r'[\\/]', p[1])[-1].lower()
    return G


class Meshes:
    def __init__(self, ents, files): self.ents, self.files, self.c = ents, files, {}
    def col(self, g):
        """the collision meshes [(V, F, ver)] of geometry template g, or None"""
        g = g.lower(); fn = self.files.get(g) or g
        if fn not in self.c:
            de = self.ents.get(fn + '.sm') or self.ents.get(g + '.sm'); r = None
            if de:
                d, e = de
                try: r = smparse.colmeshes(lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]) or None
                except Exception: r = None
            self.c[fn] = r
        return self.c[fn]


def _num(t, k):
    try: return float((t['p'].get(k) or ['0'])[0])
    except ValueError: return 0.0


def parts(T, M, name):
    """-> [(kind, triangles [((x, y, z) * 3)])]: kind 'hull' (fixed, solid), 'turn' (solid, on a rotational bundle), 'soft' (no collision physics)"""
    out = []
    def walk(n, off, dep, solid, rot):
        t = T.get(n)
        if t is None and n + '1' in T: t = T[n + '1']
        if not t or dep > 7 or t['type'].lower() in SKIP: return
        ty = t['type'].lower(); solid = solid and _num(t, 'hascollisionphysics') > 0; rot = rot or (dep > 0 and 'rotational' in ty) or ty in ('spring', 'wing', 'landinggear', 'animatedbundle')
        if dep > 0 and ty == 'playercontrolobject': rot = True
        g = (t['p'].get('geometry') or [None])[0]; ms = M.col(g) if g else None
        if ms:
            V, F, _v = ms[min(1, len(ms) - 1)]
            if not V: V, F, _v = ms[0]
            if V and max(v[0] for v in V) - min(v[0] for v in V) < 30.0 and max(v[2] for v in V) - min(v[2] for v in V) < 30.0:
                out.append(('soft' if not solid else 'turn' if rot else 'hull', [tuple((V[q][0] + off[0], V[q][1] + off[1], V[q][2] + off[2]) for q in f[:3]) for f in F]))
        kids = t['kids']
        if 'lodobject' in ty and kids: kids = [k for k in kids if not re.search(r'(simple|wreck|internal)\d*$', k[0])] or kids[:1]
        for c, o in kids: walk(c, (off[0] + o[0], off[1] + o[1], off[2] + o[2]), dep + 1, solid, rot)
    walk(name, (0.0, 0.0, 0.0), 0, True, False)
    return out


def silhouette(tri, yaw):
    """-> {(i, j)} grid cells (GRID m) covered by the triangles seen along heading yaw (deg)"""
    s, c = math.sin(math.radians(yaw)), math.cos(math.radians(yaw)); S = set()
    for t in tri:
        p = [(v[0] * c + v[2] * s, v[1]) for v in t]; x0, x1 = min(q[0] for q in p), max(q[0] for q in p); y0, y1 = min(q[1] for q in p), max(q[1] for q in p)
        (ax, ay), (bx, by), (cx, cy) = p; det = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if abs(det) < 1e-6: continue
        for i in range(math.ceil(x0 / GRID), math.floor(x1 / GRID) + 1):
            for j in range(math.ceil(y0 / GRID), math.floor(y1 / GRID) + 1):
                if (i, j) in S: continue
                x, y = i * GRID, j * GRID; u = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) / det; v = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / det
                if u >= -1e-6 and v >= -1e-6 and u + v <= 1.0 + 1e-6: S.add((i, j))
    return S


def aim(T, M, name):
    """-> dict(aim_y, aim_p, ground_y, body_y [lowest, highest height worth a shell]) or None (no mesh at all)"""
    P = parts(T, M, name); ys = [v[1] for _, tri in P for t in tri for v in t]; row = {}
    if not ys: return None
    for k in range(YAWS):
        C = {}
        for kind, tri in P:
            for c in silhouette(tri, 180.0 * k / YAWS): C[c] = max(C.get(c, 0.0), WT[kind])
        for (i, j), w in C.items(): row[j] = row.get(j, 0.0) + w * math.exp(-0.5 * (i * GRID / SIG_X) ** 2)
    if not row: return None
    kk = GRID * GRID / (SIG_X * SIG_Y * 2 * math.pi) / YAWS; lo, hi = min(row), max(row)
    Q = {h: sum(w * kk * math.exp(-0.5 * ((j - h) * GRID / SIG_Y) ** 2) for j, w in row.items()) for h in range(lo - 5, hi + 6)}
    m = max(Q.values()); ok = [h for h in Q if Q[h] >= 0.97 * m]; r = max(row.values()); body = [j for j in row if row[j] >= 0.25 * r]
    return dict(aim_y=round(sum(ok) / len(ok) * GRID, 2), aim_p=round(m, 2), ground_y=round(min(ys), 2), body_y=[round(min(body) * GRID, 2), round(max(body) * GRID, 2)])
