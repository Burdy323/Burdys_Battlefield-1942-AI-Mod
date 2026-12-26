"""s8t424 VBURN - map build step (MAPGEN 35, switch bldburn): checks the level's own vehicle map (vnav.bin from the level's Pathfinding/
Tank0Level0Map.raw) against its buildings (buildings.json, collision meshes) and writes Maps/<level>/vburn.json - every building the vehicle map
lacks (rule: brainlib/vnav.py BLDBURN at BURN_OPEN_F), the ones kept open and why. The brain applies the same rule at every start (crew.__init__,
log line VBURN), with the learned cells of the rounds played since; this step makes the check part of every map generation and its result visible
(build.log line, vburn.json) - a map whose files for the check are missing says so here instead of silently driving through its houses.
USER 2026-12-11: 'we should make sure these building errors don't happen again for future map generations'. FACT [V Maps/EoD_Operation_Hastings]:
the level's own Tank0Level0Map.raw (EoD Operation_Hastings.rfa, 2012) is 70-80 % open inside the Con Tien houses.
Usage: vburn.py <BF42AI folder> <level key> <out json>"""
import json, os, sys

def main(here, key, outp):
    sys.path.insert(0, here)
    from brainlib import vnav as vnm
    M = os.path.join(here, "Maps", key)
    rep = dict(level=key, rule="brainlib/vnav.py BLDBURN", switch=bool(vnm.BLDBURN_ON))
    miss = [n for n in ("vnav.bin", "vclear.bin", "buildings.json") if not os.path.exists(os.path.join(M, n))]
    if miss:
        rep["skipped"] = f"missing {', '.join(miss)} - the vehicle map is not checked against the buildings"
        json.dump(rep, open(outp, "w"), indent=1); print(f"vburn {key}: {rep['skipped']}"); return 0
    vn = vnm.VNav(os.path.join(M, "vnav.bin"))
    try: vn.load_learned(os.path.join(M, "vnav_learned.json"))
    except Exception as e: print(f"vburn: learned cells not read ({e!r})")
    try: vn.load_human_drive(os.path.join(M, "human_drive.json"))
    except Exception as e: print(f"vburn: human drives not read ({e!r})")
    q = vn.load_clear(os.path.join(M, "vclear.bin"))
    if q is None:
        rep["skipped"] = "vclear.bin does not fit vnav.bin (made for another box) - not checked"
        json.dump(rep, open(outp, "w"), indent=1); print(f"vburn {key}: {rep['skipped']}"); return 0
    bj = json.load(open(os.path.join(M, "buildings.json"))); rows = bj.get("rows") or []
    keep = []
    try:
        vj = json.load(open(os.path.join(M, "vehicles.json")))
        for k in ("vehicle_spawns", "vehicle_spawns_conquest"):
            keep += [(float(s["pos"][0]), float(s["pos"][1]), float(s["pos"][2])) for s in (vj.get(k) or []) if s.get("pos")]
        keep += [(float(p[0]), float(p[1]), float(p[2])) for p in (vj.get("cps") or {}).values() if p and len(p) >= 3]
    except (OSError, ValueError, TypeError, KeyError, IndexError) as e: print(f"vburn: no spawns / points to keep ({e!r})")
    po = vn.set_posts(vnm.post_rows(bj) if hasattr(vnm, "post_rows") else rows, keep)   # + s8t500 LOWPOSTS; s8t425 POSTS / POLELINE (rules at vnav.POSTS_ON): poles the tank map has too thin, pole rows along roads
    on_ = vnm.BLDBURN_ON; vnm.BLDBURN_ON = True   # the check is reported even with the switch off (the brain then leaves the map as it is)
    try: r = vn.burn_buildings(rows, keep)
    finally: vnm.BLDBURN_ON = on_
    ground = sum(1 for x in rows if len(x) > 9 and x[9] == 0)
    rep.update(counts=r, buildings_in_file=ground, lacks=getattr(vn, "burned", []), posts=po)
    json.dump(rep, open(outp, "w"), indent=1)
    print(f"vburn {key}: the vehicle map lacks {r['buildings']} of {ground} buildings ({r['m2']} m2, {r['cells']} planner cells) - the brain blocks them at start"
          f"{'' if on_ else ' (switch bldburn is OFF: it will not)'}; kept {r['keep']} (spawn / point), {r['driven']} (driven through), {r['raised']} raised / low"
          + (f"; {po['posts']} of {po['seen']} poles too thin on it (widened), {po['rows']} pole rows along roads" if po else ""))
    return 0

if __name__ == "__main__":
    if len(sys.argv) < 4: print(__doc__); sys.exit(2)
    sys.exit(main(*sys.argv[1:4]))
