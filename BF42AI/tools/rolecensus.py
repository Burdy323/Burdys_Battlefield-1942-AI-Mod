"""s8t479 ROLE CENSUS (USER 2026-12-20 'work through all six', item 3 data half): what the BRAIN believes every vehicle of a mod is, with checks.

    py tools\\rolecensus.py [mod ...]        (no mod = every vehicles_<mod>.json)   -> reports\\rolecensus_<mod>.txt, one summary line per mod

FACT [V s8t467]: FH had NO transport plane for months - its Ju-52 / C-47s carry a Jumplight + SupplyboxGun on the pilot seat, so
air.is_transport said 'armed' and every transport rule (Mimoyecques spawn gate, WETHOLD rides, paradrops) was silently off in FH. One line
'FH transports 0' would have shown it the day FH was generated. This tool runs the brain's OWN classifiers (crew ROLE_BY_VTYPE, air.is_transport /
pilot_wpns / tool_wpn / bomb_wpn on stand-ins) over the mod's vehicles (templates with str_type + hp: seat parts / shell objects left out) and prints the role table plus CENSUS flags:
  pilot-as-gun    a plane / helicopter with an engine whose brain row is not mobile: the main loop runs its pilot as a fixed gun (s8t479)
  transport-name  a plane named like a transport (c47 / ju52 / dakota / li-2 / waco / gotha / glider / transport) that is not a transport
  no-transport    planes with >= 2 passenger seats exist but no transport at all
  immobile-armour a jeep / apc / tank type with an AI speed but no engine (drive) in the data - it can never be driven (pillboxes /
                  bunkers typed as tanks have neither and count as static guns)
  no-seats        a vehicle the brain cannot board (no seats in the data)
  no-role         a vehicle type with seats that no brain module takes (role None, not a plane / ship / static gun)
Read by tools/preflight.py (WARN with the flag count for the tested map's mod) and tests/test_census.py."""
import json, os, re, sys, types

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
PLANES = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")
SHIPS = ("VTLcvp", "VTBattleship", "VTCarrier", "VTDestroyer", "VTSubmarine")
STATIC = ("VTStationaryMG", "VTAAGun", "AAGun", "VTDefGun")
LANDMOVE = ("jeep", "apc", "tank", "td")
TRANSPORT_NAME = re.compile(r"c-?47|ju-?52|dakota|li-?2|waco|glider|transport|horsa", re.I)   # not 'gotha': the BF1918 Gotha is a bomber


def _air_stub(full):
    from brainlib import air as A
    vd = {k.lower(): v for k, v in (full.get("vehicles") or {}).items() if isinstance(v, dict)}
    crew = types.SimpleNamespace(vdata=vd)
    crew.data = lambda v: vd.get((v.get("name") or "").lower()) or {}
    crew.seats = lambda v: crew.data(v).get("seats") or []
    ctx = types.SimpleNamespace(inc=lambda *a_, **k_: None, log=lambda *a_, **k_: None)
    a = types.SimpleNamespace(crew=crew, veh=types.SimpleNamespace(data=full), ctx=ctx)
    for f in ("is_transport", "pilot_wpns", "tool_wpn", "bomb_wpn"):
        setattr(a, f, getattr(A.Air, f).__get__(a))
    return a, vd


def census(mod):
    full = json.load(open(os.path.join(HERE, f"vehicles_{mod}.json")))
    from brainlib.crew import ROLE_BY_VTYPE
    from brainlib.vehicles import is_mobile
    a, vd = _air_stub(full); rows = []; flags = []
    for n, d in sorted(vd.items()):
        if d.get("hp") is not None and (d.get("vtype") in PLANES or d.get("category") == "VCAir") and d.get("drive") is not None and not is_mobile(d) \
                and any(q.get("role") == "driver" for q in (d.get("seats") or [])) and d.get("entry_pts"):   # s8t479 soak: the FH Flettner (no str_type, so before that filter); entry points = men can board it (remote / bomb-run / static planes have none)
            flags.append(("pilot-as-gun", n, f"{d.get('vtype')}: a pilot seat and an engine, but the brain row is not mobile (no AI max speed) - its pilot is run as a fixed gun"))
        if not d.get("str_type") or d.get("hp") is None: continue   # seat parts (PCOs), shell 'vehicles' and other sub-objects are no vehicles
        vt = d.get("vtype"); seats = d.get("seats") or []; mob = d.get("drive") is not None
        pax = sum(1 for q in seats if q.get("role") == "passenger")
        role = ROLE_BY_VTYPE.get(vt)
        if vt in PLANES or (d.get("category") == "VCAir"):
            W = {"name": n}
            tr = a.is_transport(W); armed = bool(a.pilot_wpns(W)); bomb = a.bomb_wpn(W) is not None   # an exception here is a census bug: let it show
            role = "transport" if tr else ("bomber" if bomb else ("plane" if armed else "plane-unarmed"))
            if TRANSPORT_NAME.search(n) and not tr: flags.append(("transport-name", n, f"named like a transport, classed {role} (pax seats {pax})"))
        elif vt in SHIPS: role = "ship" if vt != "VTLcvp" else "craft"
        elif vt in STATIC or (not mob and role in (None, "arty")): role = "static-gun" if seats else "static"
        elif role in LANDMOVE and not mob:
            if d.get("ai_max_speed"): flags.append(("immobile-armour", n, f"{vt} role {role} has an AI speed but no engine (drive) in the data"))
            role = "static-gun" if seats else "static"   # pillboxes / bunkers / destroyable houses typed as tanks (vehlearn ARMED MOUNT: a gun)
        if not seats and role not in ("static", "static-gun"): flags.append(("no-seats", n, f"{vt} role {role}: no seats in the data - nobody can board it"))
        if role is None and seats: flags.append(("no-role", n, f"vtype {vt}: seats but no brain role"))
        rows.append((n, vt, role, mob, len(seats), pax))
    planes = [r for r in rows if r[2] in ("transport", "bomber", "plane", "plane-unarmed")]
    if any(r[5] >= 2 for r in planes) and not any(r[2] == "transport" for r in planes):
        flags.append(("no-transport", "-", f"{sum(1 for r in planes if r[5] >= 2)} planes with 2+ passenger seats, 0 transports"))
    return rows, flags


def write(mod, rows, flags):
    from collections import Counter
    cnt = Counter(r[2] for r in rows)
    L = [f"ROLE CENSUS {mod}: {len(rows)} templates - " + ", ".join(f"{k} {v}" for k, v in sorted(cnt.items(), key=lambda kv: -kv[1]))]
    L += [f"CENSUS {f[0]} {f[1]}: {f[2]}" for f in flags] or ["CENSUS no flags"]
    L += ["", "template | vtype | role | engine | seats | passenger seats"] + [f"{r[0]} | {r[1]} | {r[2]} | {'yes' if r[3] else 'no'} | {r[4]} | {r[5]}" for r in rows]
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    open(os.path.join(HERE, "reports", f"rolecensus_{mod}.txt"), "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")
    return L[0], len(flags)


def main(argv):
    mods = argv or sorted(f[9:-5] for f in os.listdir(HERE) if f.startswith("vehicles_") and f.endswith(".json"))
    for m in mods:
        try: rows, flags = census(m)
        except (OSError, ValueError) as e: print(f"{m}: no vehicle data ({e!r})"); continue
        head, nf = write(m, rows, flags)
        print(head + f" | {nf} flag{'s' if nf != 1 else ''}" + ("" if not nf else " -> reports\\rolecensus_" + m + ".txt"))
        for f in flags[:6]: print(f"   {f[0]:15} {f[1]}: {f[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
