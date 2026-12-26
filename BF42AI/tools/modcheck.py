"""s8t488 MODCHECK (USER 2026-12-21: 'can you tell me anymore useful data that could be added into the mod generator so these data inconsistencies are automatically found
and made correct when someone loads the mod without claude?' - 'Lets build all.'): the last step of tools/modgen.py.
fill(J): a vehicle the mesh / template steps could not measure takes the value of its nearest relative in the same mod (same vehicle type, closest hp) instead of the
brain's one default for all; every such value is named in v['estimated']. Nothing measured is ever replaced.
report(...): what was measured / estimated / is still open, in plain words -> modwork/<mod>/selfcheck.txt (+ .json), one line in modgen.log. Findings come from
tools/dataaudit.py, which the brain also runs at every start (DATAAUDIT line of bf42brain.log).
usage: python tools/modcheck.py <mod>   (the report again, from the files as they are)"""
import copy, json, os, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(HERE, "tools") not in sys.path: sys.path.insert(0, os.path.join(HERE, "tools"))
SHIP_R_PER_L, SHIP_R_MIN = 0.4, 30.0   # [V game files]: a ship's AI turn radius is 0.36 - 0.43 of its length (carriers, destroyers), landing craft 30

def drives(v):
    d = v.get("drive") or {}; return d.get("type") in ("c_ETCar", "c_ETTank") and d.get("throttle_slot") is not None
def land(v): return v.get("category") in ("VCLand", "Land") and drives(v)
def boat(v): return v.get("category") in ("VCSea", "Sea") and (v.get("drive") or {}).get("throttle_slot") is not None
def _near(V, k, has):
    """the relative of k that has the value: same vtype, closest hp (then name, so it is the same one every time)"""
    v = V[k]; hp = v.get("hp") or 0.0
    c = [(abs((q.get("hp") or 0.0) - hp), n) for n, q in V.items() if n != k and q.get("vtype") == v.get("vtype") and v.get("vtype") and has(q) and not q.get("estimated")]
    return min(c)[1] if c else None

def fill(J):
    """-> [(vehicle, field, taken from)]"""
    V = J.get("vehicles") or {}; out = []
    for v in V.values(): v.pop("estimated", None)
    for k in sorted(V):
        v = V[k]; todo = []
        if land(v): todo = [("footprint", lambda q: land(q) and q.get("footprint")), ("hull_y", lambda q: land(q) and q.get("hull_y")), ("armor", lambda q: land(q) and q.get("armor"))]
        elif boat(v): todo = [("hull_box", lambda q: boat(q) and q.get("hull_box"))]
        for f, has in todo:
            if v.get(f): continue
            n = _near(V, k, has)
            if n: v[f] = copy.deepcopy(V[n][f]); v.setdefault("estimated", {})[f] = n; out.append((k, f, n))
        if boat(v) and not (v.get("ai_mobile") or {}).get("turn_radius"):
            hb = v.get("hull_box"); r = max(SHIP_R_MIN, round(SHIP_R_PER_L * (hb[3] - hb[2]), 0)) if hb else None
            if r: v.setdefault("ai_mobile", {})["turn_radius"] = r; v.setdefault("estimated", {})["turn_radius"] = "its length"; out.append((k, "turn_radius", "its length"))
    return out

def report(here, mod, work, J, log=print):
    import dataaudit
    V = J.get("vehicles") or {}; L = [k for k in V if land(V[k])]; B = [k for k in V if boat(V[k])]
    est = [(k, f, n) for k in sorted(V) for f, n in sorted((V[k].get("estimated") or {}).items())]
    fnd = [q for q in dataaudit.run(here, mod, maps=False)]
    noai = sorted(k for k, v in V.items() if (v.get("drive") or {}).get("throttle_slot") is not None and "ai_template" in v and not v["ai_template"])
    try: af = len(json.load(open(os.path.join(here, f"airframes_{mod}.json")))["planes"])
    except (OSError, ValueError, KeyError): af = 0
    n = {s: sum(1 for q in fnd if q[0] == s) for s in "EWI"}
    T = [f"BF42AI self-check of the mod data: {mod}, {time.strftime('%Y-%m-%d %H:%M')}", "",
         f"Measured from the game files: {sum(1 for k in L if V[k].get('footprint') and 'footprint' not in (V[k].get('estimated') or {}))} of {len(L)} land vehicles with a size, "
         f"{sum(1 for k in L if V[k].get('armor') and 'armor' not in (V[k].get('estimated') or {}))} with armour, {sum(1 for k in L if V[k].get('turn'))} wheeled ones with a turning circle, "
         f"{sum(1 for k in B if V[k].get('hull_box') and 'hull_box' not in (V[k].get('estimated') or {}))} of {len(B)} boats with a size, {af} aircraft outlines.", "",
         f"Estimated from a relative ({len(est)}): the files gave no value, a similar vehicle's is used."] + [f"  {k}: {f} from {n_}" for k, f, n_ in est] + ["",
         f"Vehicles the game's own AI does not know ({len(noai)}): the DLL queues their bots' input (switches inqfill, flyfeed): {', '.join(noai) or '-'}", "",
         f"Could not be put right here ({n['E']} errors, {n['W']} warnings):"] + [f"  {'ERROR' if s == 'E' else 'warning'} {r}: {m}" for s, _f, r, m in sorted(fnd, key=lambda q: (q[0], q[2])) if s != "I"] + ["",
         f"For information ({n['I']}):"] + [f"  {r}: {m}" for s, _f, r, m in fnd if s == "I"]
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "selfcheck.txt"), "w", encoding="utf-8") as f: f.write("\n".join(T) + "\n")
    st = dict(estimated=est, no_ai_template=noai, errors=n["E"], warnings=n["W"], findings=[(s, r, m) for s, _f, r, m in fnd])
    with open(os.path.join(work, "selfcheck.json"), "w") as f: json.dump(st, f, indent=1)
    log(f"SELFCHECK {mod}: {len(est)} values estimated, {len(noai)} vehicles without the game's AI, {n['E']} errors, {n['W']} warnings left (modwork/{mod}/selfcheck.txt)")
    return st

if __name__ == "__main__":
    mod_ = sys.argv[1]; report(HERE, mod_, os.path.join(HERE, "modwork", mod_), json.load(open(os.path.join(HERE, f"vehicles_{mod_}.json"))))
