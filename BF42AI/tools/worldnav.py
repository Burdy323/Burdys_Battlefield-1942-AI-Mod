# World building-nav builder. Facts used: REFERENCE 7.2b (.sm layout, placement yaw, terrain). DESIGN values marked [D]; [U] unverified.
import sys, os, math, re, json, time, collections, pickle
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import tplres
GRID = 0.25; UPNY = 0.64; HEAD = 1.8; STEP0 = 0.10; SLOPE = 1.19; CLEAR = (0.4, 0.9, 1.4)   # [D] as smgraph.py
ZONE_AREA = 4.0; ZONE_H = 1.0; MARGIN = 2.0                                               # [D] structure = >= 4 m2 standable >= 1 m up
YSCALE = float(os.environ.get('BF_YSCALE', '0.7')) / 256   # [V] terrain fit (Stalingrad Terrain.con yScale 0.7); v53 Tobruk: BF_YSCALE 0.6
WORLD = float(os.environ.get('BF_WORLD', '1024'))            # v53: Terrain.con worldSize (Stalingrad 1024, Tobruk 4096); cell = world / heightmap side
def fl(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0   # v59z111: leading number only (FH '-5.384-', see tools/vehcrew.fl)
def objects(path):
    out = []; cur = None
    for l in open(path, encoding='latin1'):
        p = l.strip().split()
        if len(p) < 2: continue
        c = p[0].lower()   # v59z199: case-blind - FH Omaha_Charlie-Sector-1944 writes 'Object.Rotation' (1569 of 1569 objects), read as yaw 0 before
        if c == 'object.create': cur = {'t': p[1], 'pos': (0, 0, 0), 'rot': (0, 0, 0), 'scale': (1, 1, 1)}; out.append(cur)
        elif cur and c == 'object.absoluteposition': cur['pos'] = tuple(fl(v) for v in p[1].split('/'))
        elif cur and c == 'object.rotation': cur['rot'] = tuple(fl(v) for v in p[1].split('/'))
        elif cur and c == 'object.geometry.scale': cur['scale'] = tuple(fl(v) for v in p[1].split('/'))
    return out
def rotm(yaw, pitch, roll):
    y, p, r = (math.radians(v) for v in (yaw, pitch, roll))
    Ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])   # [V] yaw sign (smfit)
    Rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])   # [V s8t306 / s8t314] pitch axis/sign (= tools/objrot.mat)
    Rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])   # [V s8t306 / s8t314] roll axis/sign
    return Ry @ Rx @ Rz                                                                          # [V s8t306 / s8t314] order
class Terrain:
    def __init__(self, raw):
        n = int(round((len(raw) // 2) ** 0.5)); self.n = n; self.cell = WORLD / n   # v53: side from the file size (Stalingrad 256, Tobruk 1024)
        self.h = np.frombuffer(raw, '<u2').reshape(n, n).astype(float) * YSCALE
    def y(self, x, z):
        u, v = min(max(x / self.cell, 0.0), self.n - 1.0), min(max(z / self.cell, 0.0), self.n - 1.0)   # v59z213: clamped (FH Iwo_Jima has objects past the grid edge: IndexError 512)
        i0, j0 = int(u), int(v); fu, fv = u - i0, v - j0; i1, j1 = min(i0 + 1, self.n - 1), min(j0 + 1, self.n - 1); H = self.h
        return H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i1] * fu * (1 - fv) + H[j1, i0] * (1 - fu) * fv + H[j1, i1] * fu * fv
def build(objfile, colstore, terrain_raw):
    T = Terrain(terrain_raw); objs = objects(objfile); tris = []; owner = []; zones = []
    for oi, o in enumerate(objs):
        R = rotm(*o['rot']) @ np.diag(o['scale']); P = np.array(o['pos'])
        for f, off, rot, coll in tplres.meshes(o['t']):
            if coll != '1' or f not in colstore or not colstore[f] or isinstance(off[0], str): continue
            V, F, _ = colstore[f][-1]   # [D, V for stalingrad1_m1] soldier collision = LAST collision mesh
            L = np.array([v[:3] for v in V]); Rk = rotm(*rot) if rot != (0, 0, 0) else np.eye(3)
            W = (R @ (Rk @ L.T + np.array(off)[:, None])).T + P
            idx = np.array([f_[:3] for f_ in F]); t = W[idx]; tris.append(t); owner += [oi] * len(t)
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); a = 0.5 * np.linalg.norm(n, axis=1); ny = np.abs(n[:, 1]) / (2 * a + 1e-12)
            hgt = t[:, :, 1].mean(1) - P[1]
            if a[(ny >= UPNY) & (hgt >= ZONE_H)].sum() >= ZONE_AREA:
                zones.append([W[:, 0].min() - MARGIN, W[:, 2].min() - MARGIN, W[:, 0].max() + MARGIN, W[:, 2].max() + MARGIN, [oi]])
    tris = np.concatenate(tris); owner = np.array(owner)
    merged = False   # per-structure zones, stitched later by grid key
    while merged:
        merged = False
        for i in range(len(zones)):
            for j in range(i + 1, len(zones)):
                a, b = zones[i], zones[j]
                if a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]:
                    zones[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]), a[4] + b[4]]; del zones[j]; merged = True; break
            if merged: break
    return objs, tris, owner, zones, T
class Zone:
    def __init__(self, tris, box, T):
        x0, z0, x1, z1 = box[:4]; tb0 = tris.min(1); tb1 = tris.max(1)
        sel = (tb1[:, 0] >= x0) & (tb0[:, 0] <= x1) & (tb1[:, 2] >= z0) & (tb0[:, 2] <= z1); self.t = tris[sel]
        A, B, C = self.t[:, 0], self.t[:, 1], self.t[:, 2]; n = np.cross(B - A, C - A); n /= np.linalg.norm(n, axis=1)[:, None] + 1e-12
        self.up = np.abs(n[:, 1]) >= UPNY; self.A, self.B, self.C = A, B, C; self.T = T; self.box = box
        self.lo = self.t.min(1); self.hi = self.t.max(1); self.bk = collections.defaultdict(list)
        for k in range(len(self.t)):
            for i in range(int(math.floor(self.lo[k, 0])), int(math.floor(self.hi[k, 0])) + 1):
                for j in range(int(math.floor(self.lo[k, 2])), int(math.floor(self.hi[k, 2])) + 1): self.bk[(i, j)].append(k)
        self.bk = {k: np.array(v) for k, v in self.bk.items()}
    def cand(self, x0, z0, x1, z1):
        s = [self.bk[(i, j)] for i in range(int(math.floor(min(x0, x1))), int(math.floor(max(x0, x1))) + 1)
             for j in range(int(math.floor(min(z0, z1))), int(math.floor(max(z0, z1))) + 1) if (i, j) in self.bk]
        return np.unique(np.concatenate(s)) if s else np.zeros(0, int)
    def vhits(self, x, z, ks):
        a, b, c = self.A[ks], self.B[ks], self.C[ks]
        den = (b[:, 2] - c[:, 2]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 2] - c[:, 2]); ok = np.abs(den) > 1e-9; den = np.where(ok, den, 1)
        l1 = ((b[:, 2] - c[:, 2]) * (x - c[:, 0]) + (c[:, 0] - b[:, 0]) * (z - c[:, 2])) / den
        l2 = ((c[:, 2] - a[:, 2]) * (x - c[:, 0]) + (a[:, 0] - c[:, 0]) * (z - c[:, 2])) / den; l3 = 1 - l1 - l2
        ins = ok & (l1 >= -1e-6) & (l2 >= -1e-6) & (l3 >= -1e-6)
        return (l1 * a[:, 1] + l2 * b[:, 1] + l3 * c[:, 1])[ins], ks[ins]
    def blocked(self, p, q):
        ks = self.cand(p[0], p[2], q[0], q[2])
        if not len(ks): return False
        A, B, C = self.A[ks], self.B[ks], self.C[ks]; d = q - p; e1 = B - A; e2 = C - A; h = np.cross(d, e2); a = (e1 * h).sum(1)
        ok = np.abs(a) > 1e-9; f = np.where(ok, 1 / np.where(ok, a, 1), 0); s = p - A; u = f * (s * h).sum(1); qq = np.cross(s, e1)
        v = f * (qq * d).sum(1); t = f * (e2 * qq).sum(1)
        return bool(np.any(ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-4) & (t < 1 - 1e-4)))
    def graph(self):
        x0, z0, x1, z1 = self.box[:4]; xs = np.arange(math.floor(x0 / GRID) * GRID, x1, GRID); zs = np.arange(math.floor(z0 / GRID) * GRID, z1, GRID)
        nodes = []; cell = collections.defaultdict(list)
        for i, x in enumerate(xs):
            for j, z in enumerate(zs):
                ks = self.cand(x, z, x, z); hs, hk = self.vhits(x, z, ks) if len(ks) else (np.zeros(0), ks)
                ty = self.T.y(x, z); surf = [(ty, 1)] + [(float(y), 0) for y, k in zip(hs, hk) if self.up[k] and y > ty + 0.05]
                for y, g in sorted(set((round(y, 3), g) for y, g in surf)):
                    if np.any((hs > y + 0.05) & (hs < y + HEAD)) or (g == 0 and y < ty - 0.05): continue
                    cell[(i, j)].append(len(nodes)); nodes.append((float(x), y, float(z), g))
        adj = collections.defaultdict(set)
        for (i, j), ks in cell.items():
            for di, dj in ((1, 0), (0, 1), (1, 1), (1, -1)):
                for m in cell.get((i + di, j + dj), []):
                    for k in ks:
                        x, y, z, _ = nodes[k]; x2, y2, z2, _ = nodes[m]
                        if abs(y2 - y) > STEP0 + math.hypot(x2 - x, z2 - z) * SLOPE: continue
                        if any(self.blocked(np.array([x, y + h, z]), np.array([x2, y2 + h, z2])) for h in CLEAR): continue
                        adj[k].add(m); adj[m].add(k)
        return nodes, adj
if __name__ == '__main__':
    objfile, store, hm, out = sys.argv[1:5]
    objs, tris, owner, zones, T = build(objfile, pickle.load(open(store, 'rb')), open(hm, 'rb').read())
    print('objects', len(objs), 'triangles', len(tris), 'zones', len(zones))
    for z in zones: print(' zone %.0f..%.0f x %.0f..%.0f' % (z[0], z[2], z[1], z[3]), sorted(collections.Counter(objs[i]['t'] for i in z[4]).items()))
    if len(sys.argv) > 5:
        key = {}; N = []; E = set(); Zs = []; tt = time.time()
        for zi, zb in enumerate(zones):
            t0 = time.time(); Z = Zone(tris, zb, T); nodes, adj = Z.graph(); loc = []
            for x, y, z, g in nodes:
                k = (round(x / GRID), round(z / GRID), round(y * 10))
                if k not in key: key[k] = len(N); N.append([round(x, 3), round(y, 3), round(z, 3), g])
                loc.append(key[k])
            for a, bs in adj.items():
                for b_ in bs:
                    if loc[a] != loc[b_]: E.add((min(loc[a], loc[b_]), max(loc[a], loc[b_])))
            Zs.append({'box': [round(v, 1) for v in zb[:4]], 'objs': [objs[i]['t'] for i in zb[4]]})
            print('zone %d %s tris %d nodes %d %.1f s' % (zi, objs[zb[4][0]]['t'], len(Z.t), len(nodes), time.time() - t0), flush=True)
        json.dump({'grid': GRID, 'nodes': N, 'edges': sorted(E), 'zones': Zs}, open(out, 'w'))
        print('TOTAL nodes', len(N), 'edges', len(E), '%.0f s' % (time.time() - tt))
