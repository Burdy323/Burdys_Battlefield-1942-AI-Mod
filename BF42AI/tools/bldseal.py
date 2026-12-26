"""bldseal.py - s8t459 BLDSEAL at map build (USER 2026-12-17 FH Tarawa: 'Axis Bots were stuck in the main base building, which eventually ruined the
match as almost all of them could not leave ... the auditor nor the map generator corrected this issue after multiple rounds, when they both should be able
to recognize and fix the fact that an object/building is not being read').
WHY. FACTS [V replay_20261217-214429, Maps/FH_Tarawa-1943 nav_bld.bin / doors.json, scratchpad t459]: the command bunker (betio_commandbunk_m1) IS on the
building map (one piece of 8525 nodes: ground floor, inner stairs, upper floor, a stair hatch to the roof, the roof, the outside stairs). Its Japanese
spawn points ('command1' ground floor, 'command7' upper floor) reach the open map only (a) through the south door - a door object that stands all round
(the walking map shut it, the building map did not: men walked into it and stalled) or (b) up the hatch to the roof, whose two nodes are 'bridge' nodes
(navgraph: dropping on two sides - a narrow passage), which A* never enters. trapaudit.py leaves spawns 'inside a building (nav3d)' to the building map
and never asked this.
RULE [D]: for every soldier spawn, gun entry / exit and kit spawner on the building map, navgraph.seal_fix (the brain's rule too: nav3d LEARNSEAL) asks:
with every door of doors.json shut (its slab, navgraph.slab_links), does the place reach a hand-over node (flag 2) under the planning rules?
  ok      - yes;
  narrow  - only over bridge nodes: those on the way are written to 'lift' (the brain opens them at the round start: nav3d BLDSEAL);
  door    - only through a door: reported (the men wait for the door to fall);
  shut    - not even then: the building map lacks a way (a gap) - reported.
Out: bldseal.json {_ver, nav_bld_size, lift: [node ids], places: [[kind, name, x, y, z, verdict]], stats}.
usage: bldseal.py <nav_bld.bin> <level folder> <doors.json, or - = brainlib/breach.load_doors> <out bldseal.json> --key K [--root R --mod M --level L] [--vdb vehicles_<mod>.json]"""
import sys, os, json, math, time, collections
TOOLS = os.path.dirname(os.path.abspath(__file__))
LIVE_TOOLS = r"A:\Program Files (x86)\EA GAMES\Battlefield 1942\BF42AI\tools"
if not os.path.exists(os.path.join(TOOLS, "worldnav.py")) and os.path.exists(LIVE_TOOLS): sys.path.insert(0, LIVE_TOOLS); HERE = os.path.dirname(LIVE_TOOLS)
else: HERE = os.path.dirname(TOOLS)
sys.path[:0] = [TOOLS, HERE, os.path.join(HERE, "pylib")]
SEAL_VER = 1
SNAP_XZ, SNAP_DY = 1.25, (0.8, 0.4, 1.2, 0.0, 1.6)   # [D] a place point lies 0.4-1.3 m over the floor a man stands on (trapaudit SPAWN_DY)
DOOR_MID_H = 1.2                                       # brainlib/breach.py: a door's centre over its foot
PIECE_MAX = 400000                                     # [D] nodes of one building-map piece checked here (the brain: nav3d UNSEAL_PIECE_MAX 80000, at run time)
def log(s): print(s, flush=True)

def node_at(G, x, y, z):
    for dy in SNAP_DY:
        k = G.nearest(x, y - dy, z, rxz=SNAP_XZ, ry=0.5)
        if k is not None: return k
    return None

def check(G, doors, places):
    D = set()
    for d in doors: D |= G.slab_links(d["c"], d["n"], d["w"], d.get("hw", 1.0), d["c"][1] - DOOR_MID_H)
    nodes = {i: node_at(G, p["x"], p["y"], p["z"]) for i, p in enumerate(places)}
    want = [k for k in nodes.values() if k is not None]
    r = G.seal_fix(want, doors=D, want=want, piece_max=PIECE_MAX) if want else dict(lift=[], want={}, sealed0=0, sealed=0, pieces=0, nodes=0, shut=0)
    res = [(p, "ground" if nodes[i] is None else r["want"].get(nodes[i], "big")) for i, p in enumerate(places)]
    return r, res, len(D)

def nodes_3d(G, p, r=1.6):
    """s8t510: the floor a man reaches the place from: nearest in 3D (his middle is 1 m over the floor), r at most (a gun's entry radius: brainlib/gunuse.py)"""
    b = None; n = int(math.ceil(r / G.g))
    for di in range(-n, n + 1):
        for dj in range(-n, n + 1):
            for k in G.cell.get((round(p["x"] / G.g) + di, round(p["z"] / G.g) + dj), ()):
                q = G.p(k); d = math.dist((q[0], q[1] + 1.0, q[2]), (p["x"], p["y"], p["z"]))
                if d <= r and (b is None or d < b[0]): b = (d, k)
    return b[1] if b else None

def as_played(nv, wk, lvl):
    """s8t510: the walking map's cells as the brain will see them (navrules.plan at its start) without what rounds have taught it: static walls, deck rims, wire, ground the geometry opens"""
    from brainlib import navrules
    d = wk if os.path.exists(os.path.join(wk, "geo_walls.json")) else lvl; ev = navrules.evidence(lvl); ev["learned"] = {}
    if d == wk: ev["geo"] = navrules._cells(wk, "geo_walls.json"); ev["geo_open"] = navrules.geo_open(wk)
    g = bytearray(nv.grid)
    for k, v in navrules.plan(bytes(g), nv.x0, nv.z0, nv.w, nv.h, ev)[0].items(): g[k] = 1 if v else 0
    return g

def find_hops(G, init, places, key):
    """s8t510 HOPLINK (facts and rule: tools/hops.py) -> [[lower, upper], ...]"""
    import hops, pickle, geowalls, worldnav, fastgeo, tplres
    from brainlib import nav, navrules, doorcells
    lvl = os.path.join(HERE, "Maps", key); wk = os.path.join(HERE, "mapwork", key); pick = lambda n: next((p for p in (os.path.join(d, n) for d in (wk, lvl)) if os.path.exists(p)), None)
    navf, st = pick(f"nav_{key.lower()}.bin"), pick("store.pkl")
    if navf is None or st is None: log(f"hops: no walking map or no collision meshes ({navf}, {st}) - not looked for"); return None
    G.add_ladders(pick("ladders.json") or ""); nv = nav.Nav(navf); nv.grid = as_played(nv, wk, lvl); nv.set_fences(*navrules.geo_fences(wk if os.path.exists(os.path.join(wk, "geo_walls.json")) else lvl))
    so = next(os.path.join(d, f) for d, _, fs in os.walk(init) for f in fs if f.lower() == "staticobjects.con")
    H, res = hops.find(G, nv, places, lambda p: nodes_3d(G, p), doorcells.load(lvl, G.n), fastgeo.Tris(geowalls.all_tris(worldnav.objects(so), pickle.load(open(st, "rb")))[0]))
    n = collections.Counter(v for _, v, _ in res); log(f"hops: {len(H)} jumps lead to {n['hop']} places; {n['open']} places open without one, {n['closed']} closed")
    for a, b in sorted(H): log("  jump (%.2f,%.2f,%.2f) -> (%.2f,%.2f,%.2f)" % (G.p(a) + G.p(b)))
    for p, v, _ in res:
        if v == "closed": log(f"  closed: {p['kind']} {p['name']} ({p['x']:.1f},{p['y']:.1f},{p['z']:.1f})")
    return [[int(a), int(b)] for a, b in sorted(H)]

def main():
    av = sys.argv[1:]; pos = [a for a in av if not a.startswith("--")]; opt = {}
    i = 0
    while i < len(av):
        if av[i].startswith("--") and i + 1 < len(av): opt[av[i][2:]] = av[i + 1]; i += 2
        else: i += 1
    bldf, init, doorf, outp = pos[:4]; key = opt.get("key") or os.path.basename(os.path.dirname(os.path.abspath(outp)))
    lvl = os.path.join(HERE, "Maps", key); t0 = time.time()
    from brainlib.navgraph import NavGraph
    import trapaudit
    G = NavGraph(bldf)
    doors = None
    if doorf != "-" and os.path.exists(doorf):
        try: doors = json.load(open(doorf)).get("doors")
        except (OSError, ValueError): doors = None
    if doors is None:   # '-': the brain's own door list (brainlib/breach.py: Maps/<key>/doors.json, made from the level archives when missing)
        try:
            import glob, re
            from brainlib import level as _lv
            if opt.get("root") and opt.get("mod") and opt.get("level"):   # the level's archives for breach.build_doors (the brain fills this at its start)
                lv_ = os.path.join(opt["root"], "Mods", opt["mod"], "Archives", "bf1942", "levels")
                ar_ = sorted(f for f in glob.glob(os.path.join(lv_, "*.rfa")) if re.fullmatch(re.escape(opt["level"].lower()) + r"(_\d{3})?\.rfa", os.path.basename(f).lower()))
                if ar_:
                    gf_ = _lv._tools(HERE); _lv.CURRENT.clear()
                    _lv.CURRENT.update(key=key, level=opt["level"], mod=opt["mod"], mod_folder=opt["mod"], chain=gf_.mod_chain(opt["root"], opt["mod"]), archives=ar_)
            from brainlib import breach as _br
            fp_ = os.path.join(HERE, "Maps", key, "doors.json")
            try: d_ = json.load(open(fp_)); doors = d_.get("doors") if (d_.get("_ver") == _br.DOORS_VER and (d_.get("shape") or not _br.BREAKFIND_ON)) else None
            except (OSError, ValueError): doors = None
            if doors is None:
                doors = _br.build_doors(HERE, key, log, shape=True) or []
                # s8t459 BREAKFIND (rule at breach.BREAKFIND_ON): a breakable found by its shape stays only when it stands in a passage of the building map
                keep = []
                for d in doors:
                    if d.get("by") == "shape":
                        nl_ = len(G.slab_links(d["c"], d["n"], d["w"], d.get("hw", 1.0), d["c"][1] - DOOR_MID_H))
                        if not nl_: log(f"BREAKFIND {d['tpl']} (spawner {d['spawner']}) at ({d['c'][0]:.1f},{d['c'][1]:.1f},{d['c'][2]:.1f}) stands in no building-map passage - left out"); continue
                        log(f"BREAKFIND {d['tpl']} (spawner {d['spawner']}) at ({d['c'][0]:.1f},{d['c'][1]:.1f},{d['c'][2]:.1f}) team {d['team']}: a door by its shape, {nl_} building-map links in its slab")
                    keep.append(d)
                doors = keep
                if doors:   # an empty list is not written (a build without the mod's meshes must not leave one); the brain then makes its own by name
                    tmp_ = fp_ + ".tmp"
                    json.dump({"_ver": _br.DOORS_VER, "_source": "tools/bldseal.py (s8t459 BREAKFIND) from the level archives: by name + by shape in a building passage",
                               "shape": True, "doors": doors}, open(tmp_, "w"), indent=1); os.replace(tmp_, fp_)
                    log(f"wrote {fp_}: {len(doors)} doors ({sum(1 for d in doors if d.get('by') == 'shape')} by shape)")
        except Exception as e_: log(f"doors failed {e_!r}"); doors = []
    args = dict(root=opt.get("root"), mod=opt.get("mod"), level=opt.get("level"), guns=os.path.join(lvl, "guns.json"), gtpl=os.path.join(lvl, "gun_templates.json"),
                veh=os.path.join(lvl, "vehicles.json"), vdb=opt.get("vdb"))
    places = trapaudit.places(init, args)
    r, res, nd = check(G, doors, places)
    st = collections.Counter((p["kind"], v) for p, v in res)
    try: hop = find_hops(NavGraph(bldf), init, places, key)
    except Exception as e_: hop = None; log(f"hops failed {e_!r}")
    for p, v in res:
        if v not in ("ok", "ground"): log(f"  {p['kind']} {p['name']} ({p['x']:.1f},{p['y']:.1f},{p['z']:.1f}): {v}")
    out = {"_ver": SEAL_VER, "_source": "tools/bldseal.py (s8t459): building-map way out of every place with the doors shut", "key": key,
           "nav_bld_size": os.path.getsize(bldf), "doors": len(doors), "door_links": nd, "lift": sorted(int(k) for k in r["lift"]), "hops": hop or [],
           "places": [[p["kind"], p["name"], round(p["x"], 2), round(p["y"], 2), round(p["z"], 2), v] for p, v in res if v != "ground"],
           "stats": {f"{k[0]} {k[1]}": n for k, n in sorted(st.items())}, "sealed0": r["sealed0"], "sealed": r["sealed"], "secs": round(time.time() - t0, 1)}
    tmp = outp + ".tmp"; json.dump(out, open(tmp, "w"), indent=0); os.replace(tmp, outp)
    log(f"wrote {outp}: {len(places)} places, doors {len(doors)} ({nd} slab links), {len(out['lift'])} narrow-passage nodes to open, sealed {r['sealed0']} -> {r['sealed']} nodes | {out['stats']} ({time.time() - t0:.0f} s)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
