"""fixtest.py <BF42AI folder> <Level> [...] - condensed offline checks of the brain v59z26 fixes on each map's real data (no game, no simulator).
A MINES   candidate mine spots (enemy tank-route points within MINE_OURCP_M of a CP, the engineer's spot source) with the old rule vs the new
          own-route rule; a spot 'cuts' an own route when the tank-map A* from that route's start to its end fails with the crew planner's mine
          block (MINE_R + 0.71 cell around the mine) and succeeds without it.
B SPAWN   every vehicle spawn plans to every CP through the real Crew.plan / plan_step with all other spawns parked (their VEH_BLOCK_R footprint
          blocked, as in the game at round start): 'no path' count with the retry disabled (old) vs enabled (new).
C SWIM    points 5-150 m outside the walking-map box: Nav.swimming at water level - 0.3 m (expect True) / + 5 m (expect False), and
          Nav.nearest_land found (expect a point) - only maps whose walking map has a water layer.
D POSE    Poses.tick with bots carrying a B-row pose: peeks sent (expect 0 for bots, 1 for the human)."""
import sys, os, json, math, time, glob, random, types
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, HERE)
from brainlib.vnav import VNav
import brainlib.nav as navmod
from brainlib import crew as CR, engineer as EN, pose as PO

def full_path(vn, sx, sz, gx, gz, extra=None, dyn=None):
    j = vn.start(sx, sz, gx, gz, extra, dyn=dyn)
    if j is None: return None
    vn.step(j, 10 ** 7); return j["path"]

def test_mines(vn, md):
    routes = md.get("tank_routes") or []; cps = [(c[0], c[2]) if isinstance(c, (list, tuple)) else (c["x"], c["z"]) for c in (md.get("cps") or {}).values()]
    rad = CR.MINE_R + vn.c * 0.71; out = {}
    for t in (1, 2):
        own = [r for r in routes if r["team"] == t]; own_pts = [p for r in own for p in r["pts"]]
        cand = []
        for r in routes:
            if r["team"] == t: continue
            for k in range(2, len(r["pts"]) - 1):
                x, z = r["pts"][k]
                if min((math.hypot(x - cx, z - cz) for cx, cz in cps), default=1e9) > EN.MINE_OURCP_M: continue
                if any(math.hypot(x - a, z - b) < EN.MINE_SPACING_M for a, b in cand): continue
                cand.append((x, z))
        uniq = {}
        for r in own: uniq.setdefault((round(r["pts"][0][0]), round(r["pts"][0][1]), round(r["pts"][-1][0]), round(r["pts"][-1][1])), r)
        base = {k: full_path(vn, k[0], k[1], k[2], k[3]) is not None for k in uniq}
        eng = types.SimpleNamespace(crew=types.SimpleNamespace(vn=vn), veh=types.SimpleNamespace(mapd=md), ctx=types.SimpleNamespace(log=lambda m: None))
        op = None
        while op is None: op = EN.Engineer._own_paths(eng, t)
        old_cut = new_cut = new_n = 0; ex_new = []
        for (x, z) in cand:
            keep = EN.Engineer._mine_ok_own(eng, x, z, t, op); new_n += keep
            blk = vn.cells_around(x, z, rad); ext = lambda kk: None if kk in blk else 0.0
            cut = False
            for key, r in uniq.items():
                if not base[key]: continue
                if full_path(vn, key[0], key[1], key[2], key[3], ext) is None: cut = True; break
            old_cut += cut
            if keep and cut: new_cut += 1; ex_new.append((round(x), round(z)))
        out[t] = dict(candidates_old=len(cand), cut_old=old_cut, candidates_new=new_n, cut_new=new_cut, own_routes=len(uniq),
                      own_routes_ok=sum(base.values()), new_cut_at=ex_new[:5])
    return out

def test_spawn(vn, md):
    return {lst: _spawn_list(vn, md, [s for s in (md.get(lst) or []) if s.get("pos")]) for lst in ("vehicle_spawns", "vehicle_spawns_conquest") if md.get(lst)}

def _spawn_list(vn, md, sp):   # one spawn list at a time (the game runs one mode's spawners; both lists together = ghost duplicates)
    cps = [(c[0], c[2]) if isinstance(c, (list, tuple)) else (c["x"], c["z"]) for c in (md.get("cps") or {}).values()]
    vehs = {k: dict(root=k, x=s["pos"][0], z=s["pos"][2], mobile=True) for k, s in enumerate(sp)}
    stats = {}
    stub = types.SimpleNamespace(vn=vn, n_log=10 ** 9, extra_fn=lambda t, role, now: (None, set()),
                                 veh=types.SimpleNamespace(v=vehs, alive=lambda v: True),
                                 ctx=types.SimpleNamespace(inc=lambda k, n=1: stats.__setitem__(k, stats.get(k, 0) + n), log=lambda m: None))
    res = {"old_fail": 0, "new_fail": 0, "plans": 0, "fixed_at": []}
    for k, v in vehs.items():
        for g in cps:
            if math.hypot(g[0] - v["x"], g[1] - v["z"]) < 20: continue
            for mode in ("old", "new"):
                st = {"name": sp[k].get("template")}
                CR.Crew.plan(stub, st, v, g, 1, "tank", time.time(), "test")
                if mode == "old": st["dyn_retry"] = True
                while st.get("job"): CR.Crew.plan_step(stub, st, 10 ** 6)
                ok = bool(st.get("path"))
                if mode == "old": o_ok = ok; res["old_fail"] += not ok
                else:
                    res["new_fail"] += not ok
                    if ok and not o_ok and len(res["fixed_at"]) < 6: res["fixed_at"].append((sp[k].get("template"), round(v["x"]), round(v["z"])))
            res["plans"] += 1
    res["retries"] = stats.get("crew_plan_dynretry", 0); return res

def test_swim(nav):
    if nav.water is None or nav.wl is None: return "no water layer"
    rnd = random.Random(1); x0, z0, x1, z1 = nav.x0, nav.z0, nav.x0 + nav.w, nav.z0 + nav.h
    lo = hi = land = 0; n = 200
    for _ in range(n):
        side = rnd.randrange(4); d = rnd.uniform(5, 150); u = rnd.random()
        x, z = [(x0 - d, z0 + u * (z1 - z0)), (x1 + d, z0 + u * (z1 - z0)), (x0 + u * (x1 - x0), z0 - d), (x0 + u * (x1 - x0), z1 + d)][side]
        lo += nav.swimming(x, z, nav.wl - 0.3); hi += nav.swimming(x, z, nav.wl + 5.0); land += nav.nearest_land(x, z) is not None
    return dict(points=n, swimming_low=lo, swimming_high=hi, land_found=land, water_level=nav.wl)

def test_pose():
    sent = []
    ctx = types.SimpleNamespace(bots={i: dict(kind=2, pose=i % 3) for i in range(60)}, send=sent.append, on=lambda *a: None, inc=lambda *a: None, log=lambda m: None)
    items = types.SimpleNamespace(inv={i: {"body": 0x1000 + i} for i in range(60)}); human = types.SimpleNamespace(pos=(0, 0, 0), body=0x9000)
    p = PO.Poses(ctx, items, human); p.base = 0x500000; p.cnt = 10; p.tick(time.time()); n1 = len(sent)
    ok = all(p.pose[i][0] == i % 3 for i in range(60))
    ctx.bots[5]["pose"] = -1; sent.clear(); p.tick(time.time())
    return dict(peeks_60_bots_known=n1, poses_from_B_ok=ok, peeks_one_unknown=len(sent), sent=sent)

if __name__ == "__main__":
    root = sys.argv[1]
    print("POSE", test_pose())
    for lv in sys.argv[2:]:
        d = os.path.join(root, "Maps", lv); md = json.load(open(os.path.join(d, "vehicles.json")))
        vn = VNav(os.path.join(d, "vnav.bin")); t0 = time.time()
        print(f"== {lv} (tank-map cell {vn.c} m)")
        print("  MINES", test_mines(vn, md), f"{time.time() - t0:.0f} s"); t0 = time.time()
        print("  SPAWN", test_spawn(vn, md), f"{time.time() - t0:.0f} s")
        nav = navmod.load(root, level=lv, links=True)
        print("  SWIM", test_swim(nav) if nav is not None else "no walking map")
