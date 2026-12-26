"""v59z221 LEARNED BUILDING ROUTES SURVIVE A REBUILT MAP (USER 2026-11-29: 'rounds don't require as much plays for bots to learn'): bld_learned.json holds
node pairs of nav_bld.bin and link numbers of the walking file, tied to their sizes (brainlib/navauto._sig) - a map built again started from nothing.
Every learned pair / link is found again in the new files by where it lies: a node by its place (NODE_M across, NODE_DY up), a through-building link by
its two end nodes (LINK_M, either way round); what is not there any more is dropped. Written only when the old file belongs to the old map files.
usage: python bldcarry.py old_nav_bld.bin old_nav.bin new_nav_bld.bin new_nav.bin bld_learned.json"""
import sys, os, json, math, struct, zlib, array, collections
import navio   # s8t501: walking maps, packed or not
NODE_M, NODE_DY, LINK_M = 0.1, 0.15, 1.5   # the graph's nodes stand on a 0.25 m raster: a node is the same one only at its very place


def nodes(path):
    """[(x, y, z)] of a nav_bld.bin (BFNV1: tools/navpack.py)"""
    raw = zlib.decompress(open(path, "rb").read())
    if raw[:5] != b"BFNV1": raise ValueError("not a BFNV1 file")
    n, g, ni = struct.unpack_from("<ifI", raw, 5); a = array.array("f"); a.frombytes(raw[17:17 + 12 * n])
    return [(a[3 * k], a[3 * k + 1], a[3 * k + 2]) for k in range(n)]


def links(path):
    with navio.opened(path) as fh: n = struct.unpack("<I", fh.read(4))[0]; return json.loads(fh.read(n)).get("links") or []


def carry(old_bld, old_nav, new_bld, new_nav, lf, log=print):
    try: d = json.load(open(lf))
    except (OSError, ValueError): log("nothing learned yet"); return None
    sg = d.get("sig") or {}; Lo, Ln = links(old_nav), links(new_nav)
    if sg.get("nav_bld_size") != os.path.getsize(old_bld) or sg.get("links") != len(Lo): log(f"bld_learned.json {sg} does not belong to the old map files ({os.path.getsize(old_bld)}, {len(Lo)} links) - left alone"); return None
    No, Nn = nodes(old_bld), nodes(new_bld); grid = collections.defaultdict(list)
    for k, (x, y, z) in enumerate(Nn): grid[(int(math.floor(x)), int(math.floor(z)))].append(k)
    memo = {}
    def find(p, rm, dy):
        key = (p, rm)
        if key in memo: return memo[key]
        best = None; r = int(math.ceil(rm)); cx, cz = int(math.floor(p[0])), int(math.floor(p[2]))
        for a in range(-r, r + 1):
            for b in range(-r, r + 1):
                for k in grid.get((cx + a, cz + b), ()):
                    q = Nn[k]; e = math.hypot(q[0] - p[0], q[2] - p[2])
                    if e <= rm and abs(q[1] - p[1]) <= dy and (best is None or e + abs(q[1] - p[1]) < best[0]): best = (e + abs(q[1] - p[1]), k)
        memo[key] = best[1] if best else None; return memo[key]
    P = {}; lost = 0
    for key, ev in (d.get("pblk") or {}).items():
        u, w = (int(v) for v in key.split(","))
        a, b = (find(No[u], NODE_M, NODE_DY), find(No[w], NODE_M, NODE_DY)) if u < len(No) and w < len(No) else (None, None)
        if a is None or b is None or a == b: lost += 1; continue
        k2 = f"{min(a, b)},{max(a, b)}"; P[k2] = max(P.get(k2, 0), ev)
    L = {}; llost = 0
    for key, ev in (d.get("link_bad") or {}).items():
        li = int(key); best = None
        if li < len(Lo):
            A, B = No[Lo[li][3]], No[Lo[li][4]]
            for j, l in enumerate(Ln):
                a, b = Nn[l[3]], Nn[l[4]]
                for p, q in ((a, b), (b, a)):
                    e1, e2 = math.dist(A, p), math.dist(B, q)
                    if e1 <= LINK_M and e2 <= LINK_M and (best is None or e1 + e2 < best[0]): best = (e1 + e2, j)
        if best is None: llost += 1
        else: L[str(best[1])] = max(L.get(str(best[1]), 0), ev)
    new = dict(d); new.update(sig={"nav_bld_size": os.path.getsize(new_bld), "links": len(Ln), "rules": sg.get("rules")}, pblk=P, link_bad=L, link_at={},   # s8t441: places are written anew (navauto.save_bld)
                              carried=f"tools/bldcarry.py: {len(P)} of {len(d.get('pblk') or {})} node pairs, {len(L)} of {len(d.get('link_bad') or {})} links")
    tmp = lf + ".tmp"; json.dump(new, open(tmp, "w"), indent=0); os.replace(tmp, lf)
    log(f"carried over: {len(P)} of {len(d.get('pblk') or {})} learned node pairs ({lost} gone), {len(L)} of {len(d.get('link_bad') or {})} learned links ({llost} gone); nodes {len(No)} -> {len(Nn)}, links {len(Lo)} -> {len(Ln)}")
    return len(P), len(L)


if __name__ == "__main__":
    carry(*sys.argv[1:6]); sys.exit(0)
