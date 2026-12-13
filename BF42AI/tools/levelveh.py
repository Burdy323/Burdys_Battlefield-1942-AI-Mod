"""levelveh.py - s8t344 LEVEL VEHICLES (USER 2026-12-05: 'Ideally this is fixed so bots automatically recognize any vehicle/emplacement on any map
automatically'). FACTS [V tools/modgen.py; session scratchpad t344 typescan344.py over mapwork/*/objects]: vehicles_<mod>.json is made from the mod's
object archives only (modgen extracts objects*.rfa), so a vehicle a level ships inside its own archive has no seats / guns / entry points in the brain:
crew, gunuse and the vehicle learner skip it (FH Omaha Charlie's level templates AltSpawn01 / WestAllied are PlayerControlObjects in
levels/Omaha_Charlie-Sector-1944/objects; custom maps often ship their own vehicles). RULE [D]: every template a vehicle spawner of this map names that
the mod's vehicle data lacks is built from the map's extracted object templates (mapwork/<key>/objects = the chain's objects + the level's own) with the
modgen tools (vehdata.build_game, vehcrew seats / guns / entry points, vehphys air / sea physics) -> Maps/<key>/vehicles_level.json; the brain adds
them to its vehicle data at start (brainlib/vehicles.py, switch levelveh) and the asset audit reads them (tools/assetaudit.py --vlevel). No missing
template -> an empty file at once. Armour faces / footprints (armorfaces / vehsize, mesh tools) are not made here [U]: defaults apply.
usage: levelveh.py <objects dir> <game dir> <vehicles.json> <vehicle data json> <out vehicles_level.json> [--kits <kits json> ...]"""
import sys, os, json, time
TOOLS = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, TOOLS)
LV_VER = 1


def main():
    a = sys.argv[1:]
    if len(a) < 5: print(__doc__); return 2
    od, gd, vjp, dbp, outp = a[:5]; t0 = time.time()
    vj = json.load(open(vjp))
    try: db = {str(k).lower() for k in (json.load(open(dbp)).get("vehicles") or {})}
    except (OSError, ValueError): db = set()
    for kp in a[a.index("--kits") + 1:] if "--kits" in a else ():   # kit spawners (kits_<mod>.json) are no vehicles - not looked for
        try: db |= {str(k).lower() for k in (json.load(open(kp)).get("kits") or {})}
        except (OSError, ValueError): pass
    names = set()
    for s in (vj.get("vehicle_spawns") or []) + (vj.get("vehicle_spawns_conquest") or []):
        for t in (s.get("templates") or {}).values():
            n = str(t or "").lower()
            if n and n != "none" and n not in db: names.add(n)
    out = {"_ver": LV_VER, "_source": "tools/levelveh.py (s8t344): vehdata.build_game + vehcrew + vehphys over the map's extracted object templates",
           "data": os.path.basename(dbp), "wanted": sorted(names), "vehicles": {}}
    if names and os.path.isdir(od):
        import vehdata, vehcrew
        G = vehdata.build_game(od, gd if os.path.isdir(gd) else od)
        V = {str(k).lower(): v for k, v in (G.get("vehicles") or {}).items() if str(k).lower() in names}
        if V:
            tmp = outp + ".work"; json.dump({"vehicles": V}, open(tmp, "w"))
            vehcrew.main(od, tmp)
            try:
                import vehphys; vehphys.main(od, tmp)
            except Exception as e_: print(f"vehphys failed {e_!r} (air / sea physics left out)")
            V = json.load(open(tmp)).get("vehicles") or {}
            os.remove(tmp)
        out["vehicles"] = V
    tmpo = outp + ".tmp"; json.dump(out, open(tmpo, "w"), indent=1, sort_keys=True); os.replace(tmpo, outp)
    print(f"level vehicles: {len(names)} spawner templates missing from {os.path.basename(dbp)}, {len(out['vehicles'])} built from the map's templates "
          f"{sorted(out['vehicles'])[:20]}; not found as vehicles: {sorted(names - set(out['vehicles']))[:20]} ({time.time() - t0:.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
