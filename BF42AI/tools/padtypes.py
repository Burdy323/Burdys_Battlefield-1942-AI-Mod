"""s8t506 PADTYPES (audit; facts at brainlib/crew.py PADTYPES_ON): which vehicles each repair point of a map repairs.
A SupplyDepot repairs only the vehicles of its addVehicleType lines (name, ammo, health per second, ...); tools/vehmap.py kept the place and
the radius but not the names, and also took depots that HURT vehicles (health below 0: Forgotten Hope's 'axiskiller10m' round the bases,
the gas and fire clouds of BF1918) for repair points.
usage: padtypes.py <vehicles.json of the map> <objects folder> <out json>
-> {"pads": [{"pos", "radius", "object", "types": [vehicle names, lower case]}]}, types empty = repairs nothing, null = not known"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def scan(objdir):
    """{depot name: {vehicle: health per second}} from every .con / .inc under objdir (the first bytes test keeps it fast)"""
    import objfiles
    out = {}
    for dp, _, fs in objfiles.walk(objdir):
        for f in fs:
            if not f.lower().endswith((".con", ".inc")): continue
            L = list(objfiles.open_(os.path.join(dp, f)))
            if not any("addvehicletype" in l.lower() for l in L): continue
            cur = None
            for line in L:
                p = line.split()
                if not p: continue
                k = p[0].lower()
                if k == "objecttemplate.create": cur = p[2].lower() if len(p) >= 3 and p[1].lower() == "supplydepot" else None
                elif k == "objecttemplate.activesafe" and len(p) >= 3: cur = p[2].lower()
                elif k == "objecttemplate.addvehicletype" and cur and len(p) >= 4:
                    try: out.setdefault(cur, {})[p[1].lower()] = float(p[3])
                    except ValueError: pass
    return out


def under(T, name, d=0):
    """the SupplyDepots under template name -> [(depot name, radius)]"""
    t = T.get(name); out = []
    if not t or d > 8: return out
    if t["type"].lower() == "supplydepot":
        try: r = float((t["p"].get("radius") or ["0"])[0])
        except ValueError: r = 0.0
        out.append((name, r))
    for k in t["kids"]: out += under(T, k[0], d + 1)
    return out


def types(points, T, dep):
    """points = [(object, depot or None, radius)] -> [sorted names of the vehicles it repairs]"""
    out = []
    for obj, depot, r in points:
        if not depot and (obj or "").lower() not in T: out.append(None); continue   # not known: any vehicle, as before
        ds = [depot] if depot else [n for n, q in under(T, (obj or "").lower()) if abs(q - (r or 0.0)) < 0.5]
        out.append(sorted({v for n in ds for v, h in (dep.get(n) or {}).items() if h > 0}))
    return out


def main(vj, objdir, outp):
    import vehcrew
    d = json.load(open(vj)); P = d.get("repair_points") or []
    pts = [(p.get("object"), None, p.get("radius")) for p in P]
    if not P:   # as crew.Crew.__init__: the supply points' repair pads
        P = [p for p in d.get("supply_points") or [] if p.get("kind") == "vrepair"]; pts = [(p.get("object"), (p.get("depot") or "").lower() or None, p.get("radius")) for p in P]
    if P:
        T = vehcrew.parse(objdir)[0] if any(q[1] is None for q in pts) else {}; ty = types(pts, T, scan(objdir))
    else: ty = []
    json.dump({"_source": "tools/padtypes.py (s8t506)", "pads": [{"pos": p["pos"], "radius": p.get("radius"), "object": p.get("object"), "types": t} for p, t in zip(P, ty)]}, open(outp, "w"))
    print(len(P), "repair points,", sum(1 for t in ty if t), "repair a vehicle:", ", ".join(sorted({"%s x%d" % (p.get("object"), len(t or ())) for p, t in zip(P, ty)}))[:300])


if __name__ == "__main__": main(*sys.argv[1:4])
