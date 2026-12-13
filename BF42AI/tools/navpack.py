# Prune + pack the building-nav graph: keep components that touch terrain; drop open-terrain nodes (2D nav covers them)
# except entry nodes (terrain next to a structure node or under a structure). Output: compact npz (x,y,z,flags + CSR links).
import sys, json, collections, numpy as np
g = json.load(open(sys.argv[1])); N = np.array(g['nodes'], float); E = np.array(g['edges'], int); G = g['grid']
n = len(N); adj = [[] for _ in range(n)]
for a, b in E: adj[a].append(b); adj[b].append(a)
comp = -np.ones(n, int); c = 0
for s in range(n):
    if comp[s] >= 0: continue
    st = [s]; comp[s] = c
    while st:
        u = st.pop()
        for w in adj[u]:
            if comp[w] < 0: comp[w] = c; st.append(w)
    c += 1
hasg = np.zeros(c, bool); hasg[comp[N[:, 3] == 1]] = True
col = collections.defaultdict(list)
for k in range(n): col[(round(N[k, 0] / G), round(N[k, 2] / G))].append(k)
covered = np.zeros(n, bool)
for ks in col.values():
    if len(ks) > 1: covered[min(ks, key=lambda k: N[k, 1])] = True
ground = N[:, 3] == 1; struct = ~ground
nearS = np.array([any(struct[m] for m in adj[k]) for k in range(n)])
keep = hasg[comp] & (struct | covered | nearS)
# entry flag: kept terrain node that also has an open-terrain neighbour (where the 2D nav hands over)
entry = np.array([keep[k] and ground[k] and any(ground[m] and not keep[m] for m in adj[k]) for k in range(n)])
new = -np.ones(n, int); new[keep] = np.arange(keep.sum())
ptr = [0]; ind = []
for k in np.nonzero(keep)[0]:
    nb = [new[m] for m in adj[k] if keep[m]]; ind += nb; ptr.append(len(ind))
deg = np.array([len(a) for a in adj]); edge = deg < 8                                   # full graph, before pruning
edge2 = np.array([edge[k] or any(edge[m] for m in adj[k]) for k in range(n)])
flags = (ground[keep] * 1) | (entry[keep] * 2) | (covered[keep] * 4) | (edge[keep] * 8) | (edge2[keep] * 16)
np.savez_compressed(sys.argv[2], xyz=N[keep, :3].astype(np.float32), flags=flags.astype(np.uint8), ptr=np.array(ptr, np.int32), ind=np.array(ind, np.int32), grid=np.float32(G))
print('components', c, 'touching terrain', int(hasg.sum()), 'nodes kept', int(keep.sum()), 'of', n, 'links', len(ind) // 2,
      'struct', int((struct & keep).sum()), 'entry', int(entry.sum()), 'dropped unreachable struct', int((struct & ~hasg[comp]).sum()))
# pure-stdlib copy for the brain (no numpy on the PC assumed): zlib( b'BFNV1' + <ifI n, nlinks2, grid> + f32 xyz*3n + u8 flags n + i32 ptr n+1 + i32 ind )
import struct, zlib, array
xyz = array.array('f', N[keep, :3].astype(np.float32).ravel().tolist()); fl_ = array.array('B', flags.astype(np.uint8).tolist())
pa = array.array('i', ptr); ia = array.array('i', [int(v) for v in ind])
raw = b'BFNV1' + struct.pack('<ifI', int(keep.sum()), float(G), len(ia)) + xyz.tobytes() + fl_.tobytes() + pa.tobytes() + ia.tobytes()
open(sys.argv[3], 'wb').write(zlib.compress(raw, 6)); print('wrote', sys.argv[3], len(raw), 'raw bytes')
