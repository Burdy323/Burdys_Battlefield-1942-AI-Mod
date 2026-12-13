"""s8t374 OBJDEMO spots from human replays: python tools/replaydemo.py <map key> <replay.ndjson ...>
-> Maps/<key>/demo_spots.json {spots: {template lower | 'family:<last name part>': {off: [lx, lz], n, hits: [...]}}}.

USER Battle of Britain test 2026-12-08 21:26: 'throwing demos through the door of the radar station at the end - that's where you damage radar
stations / defguns with demos'. FACTS [V replay_20261208-212612.ndjson]: player 255 threw 2 ExpPacks at t 367.0 / 368.5 from (509.3, 105.0, 1378.8)
facing -z (the door of Clacton_RadarTower, spawner (509.16, 1370.23), yaw 180) - its hp 599.1 -> 521.8 at t 371.7 with attacker 255 ('a' row third
field). RULES [D]: a throw of an explosive item (name has ExpPack / TNT / Satchel / Dynamite / Charge) within DEMO_R_M of a target's spawner, followed
within DEMO_WIN_S by a drop of >= DEMO_MIN_HP on that target credited to the thrower = a hit; the thrower's position goes into the target's own frame
(the spawner's yaw from Maps/<key>/objectives.json, ver 2); the spot is the mean of the hits per template and per family (the template's last name
part - 'radartower' for the four towers)."""
import json, math, os, sys

DEMO_R_M, DEMO_WIN_S, DEMO_MIN_HP = 25.0, 12.0, 10.0
DEMO_W = ("expack", "exppack", "tnt", "satchel", "dynamite", "charge")


def main(argv):
    if len(argv) < 3: print(__doc__); return 2
    key, files = argv[1], argv[2:]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    od = json.load(open(os.path.join(here, "Maps", key, "objectives.json")))
    if od.get("_ver", 1) < 2: print("objectives.json has no yaw (ver < 2): start the brain once on this map (objmode rebuilds it)"); return 1
    T = od.get("targets") or []
    hits = {}
    for f in files:
        ids, hp, throws, drops = {}, {}, [], []
        for line in open(f, errors="replace"):
            try: r = json.loads(line)
            except ValueError: continue
            k = r.get("k")
            if k == "o":
                for t_ in T:
                    if str(r.get("tmpl", "")).lower() in (t_["tpl"].lower(), t_["name"].lower()): ids[r["id"]] = t_
            elif k == "f":
                for q in (r.get("f") or [r]):
                    w = str(q.get("w") or "").lower()
                    if q.get("p") and any(s in w for s in DEMO_W): throws.append((r["t"], q.get("pid"), q["p"], q.get("w")))
            elif k == "a":
                for row in r.get("a") or []:
                    if row[0] in ids:
                        o = hp.get(row[0]); hp[row[0]] = row[1]
                        if o is not None and o - row[1] >= DEMO_MIN_HP: drops.append((r["t"], row[0], o - row[1], row[2] if len(row) > 2 else None))
        for tt, pid, p, w in throws:
            for oid, t_ in ids.items():
                if math.hypot(p[0] - t_["x"], p[2] - t_["z"]) > DEMO_R_M: continue
                if not any(oid == d[1] and tt < d[0] <= tt + DEMO_WIN_S and d[3] in (pid, None) for d in drops): continue
                a = math.radians(t_.get("yaw") or 0.0); dx, dz = p[0] - t_["x"], p[2] - t_["z"]
                lx, lz = dx * math.cos(a) - dz * math.sin(a), dx * math.sin(a) + dz * math.cos(a)
                hit = dict(replay=os.path.basename(f), t=tt, pid=pid, w=w, target=t_["name"], off=[round(lx, 2), round(lz, 2)])
                for kk in (t_["tpl"].lower(), "family:" + t_["tpl"].lower().split("_")[-1]): hits.setdefault(kk, []).append(hit)
                print("hit", hit)
    spots = {k: dict(off=[round(sum(h["off"][0] for h in v) / len(v), 2), round(sum(h["off"][1] for h in v) / len(v), 2)], n=len(v), hits=v) for k, v in hits.items()}
    out = os.path.join(here, "Maps", key, "demo_spots.json")
    json.dump({"_source": "tools/replaydemo.py (s8t374)", "replays": [os.path.basename(f) for f in files], "spots": spots}, open(out, "w"), indent=1)
    print(f"{len(spots)} spot keys -> {out}"); return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
