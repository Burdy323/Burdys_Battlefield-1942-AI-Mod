# Prune + pack the building-nav graph: keep components that touch terrain; drop open-terrain nodes (2D nav covers them)
# except entry nodes (terrain next to a structure node or under a structure). s8t441: array code, same file.
# usage: navpack.py <graph.bin (worldnav.write_graph) or the older graph.json> <nav_bld.bin>
import sys, os, json, struct, zlib
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import fastgeo
def read(path):
    with open(path, 'rb') as f:
        k = f.read(5)
        if k == b'BFGR2':   # s8t441: packed (worldnav.write_graph)
            b = f.read(); m = struct.unpack_from('<I', b, 0)[0]; meta = json.loads(b[4:4 + m]); x, y, z, g, a, c = fastgeo.unpack(b, 4 + m); G = meta['grid']; return np.stack([x * G, y / 1000, z * G, g], 1), np.stack([a, c], 1), G
        if k != b'BFGR1': g = json.load(open(path)); return np.array(g['nodes'], float).reshape(-1, 4), np.array(g['edges'], np.int64).reshape(-1, 2), g['grid']
        k, n, m = struct.unpack('<III', f.read(12)); meta = json.loads(f.read(k)); return np.frombuffer(f.read(32 * n), '<f8').reshape(n, 4), np.frombuffer(f.read(8 * m), '<i4').reshape(m, 2).astype(np.int64), meta['grid']
N, E, G = read(sys.argv[1]); n = len(N); src, dst = E.ravel(), E[:, ::-1].ravel()   # both ways, in the order the links come
c, comp = connected_components(coo_matrix((np.ones(len(E), np.uint8), (E[:, 0], E[:, 1])), shape=(n, n)), directed=False)
some = lambda v: np.bincount(src, weights=v[dst], minlength=n) > 0   # any neighbour with v
ground = N[:, 3] == 1; struct_ = ~ground; hasg = np.zeros(c, bool); hasg[comp[ground]] = True; i, j = np.rint(N[:, 0] / G).astype(np.int64), np.rint(N[:, 2] / G).astype(np.int64); covered = np.zeros(n, bool)
if n:
    o = np.lexsort((np.arange(n), N[:, 1], j, i)); new_ = np.r_[True, (np.diff(i[o]) != 0) | (np.diff(j[o]) != 0)]; st = np.flatnonzero(new_); covered[o[st[np.diff(np.r_[st, n]) > 1]]] = True   # the lowest of a column with several floors
keep = hasg[comp] & (struct_ | covered | some(struct_))
entry = keep & ground & some(ground & ~keep)   # entry flag: kept terrain node that also has an open-terrain neighbour (where the 2D nav hands over)
new = -np.ones(n, np.int64); nk = int(keep.sum()); new[keep] = np.arange(nk); m = keep[src] & keep[dst]; s, d = new[src[m]], new[dst[m]]; o = np.argsort(s, kind='stable'); ind = d[o]; ptr = np.r_[0, np.cumsum(np.bincount(s, minlength=nk))]
edge = np.bincount(src, minlength=n) < 8; edge2 = edge | some(edge)   # full graph, before pruning
flags = (ground[keep] * 1) | (entry[keep] * 2) | (covered[keep] * 4) | (edge[keep] * 8) | (edge2[keep] * 16)
print('components', c, 'touching terrain', int(hasg.sum()), 'nodes kept', nk, 'of', n, 'links', len(ind) // 2, 'struct', int((struct_ & keep).sum()), 'entry', int(entry.sum()), 'dropped unreachable struct', int((struct_ & ~hasg[comp]).sum()))
# for the brain: zlib( b'BFNV1' + <ifI n, nlinks2, grid> + f32 xyz*3n + u8 flags n + i32 ptr n+1 + i32 ind )
raw = b'BFNV1' + struct.pack('<ifI', nk, float(G), len(ind)) + N[keep, :3].astype('<f4').tobytes() + flags.astype(np.uint8).tobytes() + ptr.astype('<i4').tobytes() + ind.astype('<i4').tobytes()
with fastgeo.passing(sys.argv[-1]) as f: f.write(zlib.compress(raw, 1))
print('wrote', sys.argv[-1], len(raw), 'raw bytes')