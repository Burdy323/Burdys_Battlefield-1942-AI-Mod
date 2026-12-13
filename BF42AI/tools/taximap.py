#!/usr/bin/env python3
"""s8t422 TAXIMAP - taxi routes for every plane stand of a map (mapbuild step 'taximap' -> Maps/<key>/taxi_routes.json; MAPGEN 33)

USER 2026-12-11: 'The taxi rules that are being applied to this map should also be applied to every map where taxi'ing is required to take
off - i.e. the map generator/bots should know how to get their planes to the runway if they need to in order to take off'.
RULES [D] (the roll itself: brainlib/taxisim.py): for each plane spawner (assets.json, helicopters left out) and each team's plane there,
with every other stand's plane of that team parked at its stand:
  - 'straight': the plane can roll RUN_M straight ahead from its stand (its airframe shape clear of the parked planes and of blocked cells of
    the walking grid: buildings, trees, fences, steep ground) -> no taxi;
  - 'taxi': else the cheapest taxisim.plan route (back up 0 / 6 / 12 m, one turning point, then onto the line) to a take-off line whose own
    RUN_M straight run is clear the same way - the other stands' lines (and 25 / 50 / 75 m along them) and the proven lines of
    takeoff_lines.json when the map was played; up to PLAN_S seconds per stand;
  - 'none': no route - logged (TAXIMAP NONE); the brain's own live plan is still tried in play.
The brain (air.taxi_plan) tries the human's demo for a stand first (human_taxi.json), then this route, then a live plan, each simulated
against what is parked there at that moment. Climb-out obstacles past the ground run are checked in play (air.runway_blocked / terrain_block).
s8t430 (USER 2026-12-12: 'none of the planes should have to taxi on this map' - FH_Bombing_The_Reich-1943): (a) maps in taxisim.NOTAXI_KEYS get no taxi
route: every stand is 'straight' (own = True: not clear for RUN_M, the reason in 'why'); (b) RWYEDGE: a steep edge falling away EDGE_MIN_M or more ahead does not
block the straight run (taxisim.edge_free); (c) two spawners within SAME_STAND_M are one stand; stands of different game modes (co-op / Conquest) are never occupied in the same round.
usage: python taximap.py <BF42AI folder> <map key> <mod> <out.json>"""
import sys, os, json, math, time
HERE_, KEY, MOD, OUT = sys.argv[1:5]
sys.path.insert(0, HERE_)
from brainlib import taxisim as T, nav as navmod

RUN_M = 220.0         # = air.RUNWAY_M (the run an untried plane needs)
PLAN_S = 3.0          # [D] search time per stand
PLANE_VTS = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")
HALF = 7.0            # = air.HALF_SPAN_M: a plane with no airframe


def jload(p, d=None):
    try: return json.load(open(p))
    except (OSError, ValueError): return d


def main():
    t00 = time.time(); md = os.path.join(HERE_, "Maps", KEY)
    assets = jload(os.path.join(md, "assets.json"), {}) or {}
    vdb = jload(os.path.join(HERE_, f"vehicles_{MOD}.json")) or jload(os.path.join(HERE_, "vehicles_bf1942.json"), {}) or {}
    vdb = vdb.get("vehicles", vdb) if isinstance(vdb, dict) else {}
    vdb = {k.lower(): v for k, v in vdb.items() if isinstance(v, dict)}
    af = (jload(os.path.join(HERE_, f"airframes_{MOD}.json")) or jload(os.path.join(HERE_, "airframes_bf1942.json"), {}) or {}).get("planes") or {}
    af = {k.lower(): v for k, v in af.items()}
    shapes = {}

    def shape(tpl):
        if tpl not in shapes:
            tr = (af.get(tpl) or {}).get("tris")
            shapes[tpl] = (T.shape_from_tris(tr) if tr else None) or (-HALF, HALF, -HALF, HALF)
        return shapes[tpl]
    N = navmod.load(HERE_, level=KEY)
    if N is None: print(f"TAXIMAP {KEY}: no walking map - planes checked against parked planes only")

    def blocked(x, z):
        k = N._k(x, z); return k is None or bool(N.grid[k])
    bl = blocked if N is not None else None
    stands = []; ys = []; modes = []   # (x, z, hd, {team: tpl}); their heights; 'coop' / 'conquest' / 'both' (assets.json)
    for q in assets.get("vehicles") or []:
        p, yw = q.get("pos"), q.get("yaw")
        if not p or yw is None: continue
        tm = {}
        for t, e in (q.get("teams") or {}).items():
            n = (e.get("name") or "").lower(); d = vdb.get(n) or {}
            if e.get("vtype") in PLANE_VTS and not (d.get("phys") or {}).get("heli"): tm[t] = n
        if tm: stands.append((float(p[0]), float(p[2]), float(yw), tm)); ys.append(float(p[1])); modes.append(str(q.get("mode") or "both"))
    VN = bld = None; notaxi = T.notaxi(KEY)   # s8t430
    try:
        from brainlib import vnav as _vn, bldheights as _bh
        VN = _vn.load(HERE_, KEY); bld = _bh.load(HERE_, KEY, print, trees=True)
    except Exception as e: print(f"TAXIMAP {KEY}: heights / buildings not read {e!r}")
    edge_on = bl is not None and VN is not None and bld is not None and bool(bld.rows) and T._flag("rwyedge")
    n_edge = [0]

    def line_blocked(sx, sz, sh):
        """the ground test for a straight run from (sx, sz): blocked cells, the falling edge of the field left out"""
        if not edge_on: return bl
        g0 = float(VN.height(sx, sz))
        def f(px, pz):
            if not bl(px, pz): return False
            if math.hypot(px - sx, pz - sz) < T.EDGE_MIN_M or N._k(px, pz) is None: return True
            if T.edge_free(VN.height, lambda u, w: bld.top_at(u, w, 1.0), g0, sh, px, pz): n_edge[0] += 1; return False
            return True
        return f
    learned = [l for l in (jload(os.path.join(md, "takeoff_lines.json"), []) or []) if isinstance(l, dict)]
    out = []; n_taxi = n_none = 0
    # s8t422 RUNWAYS (taxisim.find_runways): the longest level open strip of each airfield -> runways.json + take-off lines from both ends
    rwys = []
    if N is not None and stands:
        try:
            if VN is not None: rwys = T.find_runways([(s[0], s[1], y_) for s, y_ in zip(stands, ys)], bl, VN.height, log=lambda s: print("TAXIMAP " + s))
        except Exception as e: print(f"TAXIMAP {KEY}: runway search failed {e!r}")
    json.dump({"ver": 1, "key": KEY, "runways": rwys}, open(os.path.join(os.path.dirname(OUT), "runways.json"), "w"), indent=1)
    rlines = T.runway_lines(rwys, RUN_M * 0.75)
    print(f"TAXIMAP {KEY}: {len(stands)} plane stand(s), {len(learned)} learned line(s), {len(rwys)} runway(s) ({len(rlines)} runway lines), airframes {len(af)}")
    for si, (x, z, hd, tm) in enumerate(stands):
        for team, tpl in sorted(tm.items()):
            box = shape(tpl)
            obs = [T.obstacle(ox, oz, oh, shape(ot.get(team) or next(iter(ot.values()))), f"{ot.get(team) or next(iter(ot.values()))} (stand {oj + 1})")
                   for oj, (ox, oz, oh, ot) in enumerate(stands) if oj != si and math.hypot(ox - x, oz - z) >= T.SAME_STAND_M and (modes[oj] == modes[si] or "both" in (modes[oj], modes[si]))]   # s8t430: never parked there in the same round

            def run_clear(sx, sz, sh, skip0=T.SKIP0, run=RUN_M):
                ux, uz = math.sin(math.radians(sh)), math.cos(math.radians(sh))
                return T.sim(sx, sz, sh, [("roll", [(sx + ux * run, sz + uz * run)])], box, obs, line_blocked(sx, sz, sh), skip0=skip0)
            r0 = run_clear(x, z, hd)
            rec = dict(tpl=tpl, team=int(team) if str(team).isdigit() else team, x=round(x, 1), z=round(z, 1), hd=round(hd, 1))
            if r0["ok"]:
                out.append(dict(rec, kind="straight")); print(f"TAXIMAP STRAIGHT {tpl} team {team} at ({x:.0f},{z:.0f}) heading {hd:.0f}: {RUN_M:.0f} m clear ahead"); continue
            if notaxi:
                out.append(dict(rec, kind="straight", own=True, why=r0["why"])); print(f"TAXIMAP OWN LINE {tpl} team {team} at ({x:.0f},{z:.0f}) heading {hd:.0f}: {r0['why']} after {r0['len']:.0f} m - no taxi on this map (NOTAXI_KEYS)"); continue
            lines = [l[:5] for l in rlines]   # the runway first (pen 0 at its ends; the run checked to its end, past it the ground falls away)
            rcap = {(round(l[0], 1), round(l[1], 1), round(l[2], 1)): min(RUN_M, l[5]) for l in rlines}
            for (ox, oz, oh, ot) in stands:
                for k in range(4):
                    lines.append((ox + math.sin(math.radians(oh)) * 25.0 * k, oz + math.cos(math.radians(oh)) * 25.0 * k, oh, f"{ot.get(team) or next(iter(ot.values()))} stand line" + (f" +{25 * k} m" if k else ""), 30.0 + 10.0 * k))
            for l in learned:
                for k in range(4):
                    lines.append((l["x"] + math.sin(math.radians(l["hd"])) * 25.0 * k, l["z"] + math.cos(math.radians(l["hd"])) * 25.0 * k, l["hd"], f"{l.get('who')}'s {l.get('tpl')} line" + (f" +{25 * k} m" if k else ""), (0.0 if l.get("who") == "human" else 15.0) + 10.0 * k))
            lines = [l if l[3].startswith("runway") else l[:4] + (l[4] + T.off_runway_pen(rwys, l[0], l[1], l[2]),) for l in lines]   # s8t422: runways first
            ok_lines = [l for l in lines if math.hypot(l[0] - x, l[1] - z) >= 8.0 and run_clear(l[0], l[1], l[2], 0.0, rcap.get((round(l[0], 1), round(l[1], 1), round(l[2], 1)), RUN_M))["ok"]]
            p = T.plan(x, z, hd, box, ok_lines, obs, bl, budget_s=PLAN_S, max_sims=40000) if ok_lines else None
            if p is None:
                n_none += 1; out.append(dict(rec, kind="none", why=r0["why"]))
                print(f"TAXIMAP NONE {tpl} team {team} at ({x:.0f},{z:.0f}) heading {hd:.0f}: straight run {r0['why']} after {r0['len']:.0f} m; {len(ok_lines)} clear line(s) of {len(lines)},"
                      f" no route ({(T.plan.last[0] if ok_lines else 0)} tries, first failure {(T.plan.last[1] if ok_lines else '-')})"); continue
            n_taxi += 1
            out.append(dict(rec, kind="taxi", legs=T.legs_json(p["legs"]), label=p["label"], len=round(p["len"]), back=p["back"]))
            print(f"TAXIMAP TAXI {tpl} team {team} at ({x:.0f},{z:.0f}) heading {hd:.0f}: straight run {r0['why']} after {r0['len']:.0f} m -> {p['label']}, {p['len']:.0f} m"
                  f" (back {p['back']:.0f} m), legs {T.legs_json(p['legs'])} ({T.plan.last[0]} tries {T.plan.last[2]:.1f} s)")
    json.dump({"ver": 1, "key": KEY, "run_m": RUN_M, "runways": rwys, "stands": out}, open(OUT, "w"), indent=1)
    print(f"TAXIMAP {KEY}: {len(out)} plane(s) at {len(stands)} stand(s): {sum(1 for o in out if o['kind'] == 'straight')} straight, {n_taxi} taxi, {n_none} none in {time.time() - t00:.1f} s")
    return 0


if __name__ == "__main__": sys.exit(main())
