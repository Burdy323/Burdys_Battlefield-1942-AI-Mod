"""v59z128b tools/replayclip.py <replay.ndjson> <vehicles_<mod>.json> [nav.bin] - clipping measured from a replay (0.5 s samples):
soldier-soldier overlap (on foot, horizontal < SS_M, |dy| < 1.2 m), soldier inside a vehicle footprint (on foot, footprint shrunk SHRINK_M,
height within the hull), vehicle-vehicle footprint overlap (oriented boxes), soldiers deep inside blocked walking-grid cells (nav.bin given:
the cell and its 8 neighbours blocked = inside a static object or very steep ground). Episodes = consecutive samples of the same pair."""
import json, math, sys, collections
SS_M, SHRINK_M, STEP_S = 0.45, 0.3, 0.5
def fwd(q):
    x, y, z, w = q; return (2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y))
def corners(p, f, fp, s=0.0):
    n = math.hypot(f[0], f[2]) or 1.0; fx, fz = f[0] / n, f[2] / n; rx, rz = fz, -fx
    x0, x1, z0, z1 = fp[0] + s, fp[1] - s, fp[2] + s, fp[3] - s
    return [(p[0] + rx * a + fx * b, p[2] + rz * a + fz * b) for a, b in ((x0, z0), (x1, z0), (x1, z1), (x0, z1))]
def local(p, f, x, z):
    n = math.hypot(f[0], f[2]) or 1.0; fx, fz = f[0] / n, f[2] / n; dx, dz = x - p[0], z - p[2]
    return dx * fz - dz * fx, dx * fx + dz * fz
def sat(a, b):
    for poly in (a, b):
        for i in range(4):
            (x1, z1), (x2, z2) = poly[i], poly[(i + 1) % 4]; nx, nz = z2 - z1, x1 - x2
            pa = [nx * x + nz * z for x, z in a]; pb = [nx * x + nz * z for x, z in b]
            if max(pa) <= min(pb) or max(pb) <= min(pa): return False
    return True
def main(fn, vfn, navfn=None, cps=None):
    V = json.load(open(vfn))["vehicles"]; nav = None
    if navfn:
        sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), ".."))
        from brainlib.nav import Nav; nav = Nav(navfn)
    tm, pos, rot, seat, team = {}, {}, {}, {}, {}
    nxt = 0.0; samples = 0; ss = collections.Counter(); sv = collections.Counter(); vv = collections.Counter(); sb = collections.Counter()
    ep = {"ss": set(), "sv": set(), "vv": set()}; prevpairs = {"ss": set(), "sv": set(), "vv": set()}; where = collections.defaultdict(collections.Counter); human = collections.Counter()
    def near_cp(x, z):
        if not cps: return "?"
        n, (cx, cz) = min(cps.items(), key=lambda kv: math.hypot(kv[1][0] - x, kv[1][1] - z)); return n if math.hypot(cx - x, cz - z) < 80 else "elsewhere"
    for l in open(fn):
        o = json.loads(l); k = o["k"]
        if k == "o": tm[o["id"]] = o["tmpl"]
        elif k == "d": pos.pop(o["id"], None); rot.pop(o["id"], None)   # destroyed (wrecks / dead soldiers) leave the test
        elif k == "p":
            for r in o["p"]: seat[r[0]] = (r[2], r[3]); team[r[0]] = r[1]   # delta rows (only the players that changed)
        elif k == "s":
            for r in o["o"]: pos[r[0]] = (r[1], r[2], r[3]); rot[r[0]] = r[4:8]
            if o["t"] < nxt: continue
            nxt = o["t"] + STEP_S; samples += 1
            foot = [(pid, so) for pid, (so, root) in seat.items() if so == root and tm.get(so, "").endswith("Soldier") and so in pos]
            vehs = []
            for vid, t_ in tm.items():
                d = V.get(t_.lower())
                if d and d.get("footprint") and vid in pos and vid in rot: vehs.append((vid, t_, d))
            cur = {"ss": set(), "sv": set(), "vv": set()}
            for i in range(len(foot)):
                pa = pos[foot[i][1]]
                for j in range(i + 1, len(foot)):
                    pb = pos[foot[j][1]]
                    if abs(pa[1] - pb[1]) < 1.2 and math.hypot(pa[0] - pb[0], pa[2] - pb[2]) < SS_M:
                        key = tuple(sorted((foot[i][0], foot[j][0]))); cur["ss"].add(key); ss[near_cp(pa[0], pa[2])] += 1
                        if 255 in key: human["ss"] += 1
                for vid, t_, d in vehs:
                    pv = pos[vid]; f = fwd(rot[vid]); fp = d["footprint"]; hy = d.get("hull_y") or [-0.5, 2.5]
                    if math.hypot(pa[0] - pv[0], pa[2] - pv[2]) > 8: continue
                    lx, lz = local(pv, f, pa[0], pa[2])
                    if fp[0] + SHRINK_M < lx < fp[1] - SHRINK_M and fp[2] + SHRINK_M < lz < fp[3] - SHRINK_M and hy[0] - 1.8 < pa[1] - pv[1] < hy[1]:
                        cur["sv"].add((foot[i][0], vid)); sv[near_cp(pa[0], pa[2])] += 1; where["sv"][t_] += 1
                        if foot[i][0] == 255: human["sv"] += 1
                if nav is not None:
                    blk = 0
                    for dx in (-1, 0, 1):
                        for dz in (-1, 0, 1):
                            kk = nav._k(pa[0] + dx, pa[2] + dz)
                            if kk is None or nav.grid[kk]: blk += 1
                    if blk == 9: sb[near_cp(pa[0], pa[2])] += 1
            for a in range(len(vehs)):
                for b in range(a + 1, len(vehs)):
                    va, vb = vehs[a], vehs[b]; pa, pb = pos[va[0]], pos[vb[0]]
                    if math.hypot(pa[0] - pb[0], pa[2] - pb[2]) > 12 or abs(pa[1] - pb[1]) > 3: continue
                    if sat(corners(pa, fwd(rot[va[0]]), va[2]["footprint"], 0.2), corners(pb, fwd(rot[vb[0]]), vb[2]["footprint"], 0.2)):
                        cur["vv"].add((va[0], vb[0])); vv[near_cp(pa[0], pa[2])] += 1; where["vv"][va[1] + "/" + vb[1]] += 1
            for kk in cur:
                for pr in cur[kk] - prevpairs[kk]: ep[kk].add((pr, samples))
            prevpairs = cur
    mins = samples * STEP_S / 60.0
    print(f"replay {fn.split('/')[-1]}: {samples} samples ({mins:.1f} min, every {STEP_S} s)")
    for name, c, e in (("soldier-soldier overlap", ss, ep["ss"]), ("soldier inside a vehicle", sv, ep["sv"]), ("vehicle-vehicle overlap", vv, ep["vv"])):
        print(f"  {name}: {sum(c.values())} pair-samples, {len(e)} episodes | by place {dict(c.most_common(6))}")
    print(f"  with the human (pid 255): soldier-soldier {human['ss']}, soldier-in-vehicle {human['sv']} pair-samples")
    print(f"  soldier-in-vehicle by vehicle {dict(where['sv'].most_common(6))} | vehicle pairs {dict(where['vv'].most_common(6))}")
    if nav is not None: print(f"  soldier samples deep inside blocked grid cells: {sum(sb.values())} | by place {dict(sb.most_common(6))}")
    return ss, sv, vv, ep
if __name__ == "__main__":
    a = sys.argv[1:]
    cps = {"Allied_Airfield": (322.3, 821.9), "Allied_Village": (574.5, 933.4), "AlliesBase": (697.5, 771.9), "AxisBase": (291.2, 476.7), "Axis_Airfield": (669.4, 473.9), "Axis_Village": (346.3, 248.3), "Hellendoorn": (493.3, 651.6)} if "hellendoorn" in " ".join(a).lower() or True else None
    main(a[0], a[1], a[2] if len(a) > 2 else None, cps)
