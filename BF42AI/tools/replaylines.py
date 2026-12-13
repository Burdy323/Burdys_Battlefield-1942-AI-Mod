"""v59z129 tools/replaylines.py <replay.ndjson> <vehicles_<mod>.json> <Maps/<level>/takeoff_lines.json> - ground take-offs in a replay (a plane
standing still, then 3 m above that point - who flew it: pid 255 = 'human', else 'replay') merged into the map's proven take-off lines
(brainlib/air.py learn_line rules: same type, start within 8 m, heading within 15 deg -> one line). Planes = vtype VTFighter / bombers."""
import json, math, sys, os
PLANES = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")
def main(fn, vfn, out):
    V = json.load(open(vfn))["vehicles"]; tm, drv, st, found = {}, {}, {}, []
    for l in open(fn):
        o = json.loads(l); k = o["k"]
        if k == "o": tm[o["id"]] = o["tmpl"]
        elif k == "p":
            for r in o["p"]:
                if r[2] == r[3]: drv[r[2]] = r[0]
        elif k == "s":
            for r in o["o"]:
                t = tm.get(r[0]); d = V.get((t or "").lower())
                if not d or d.get("vtype") not in PLANES: continue
                x, y, z = r[1], r[2], r[3]; s = st.get(r[0])
                if s is None or (abs(x - s["lx"]) + abs(z - s["lz"]) < 0.05 and abs(y - s["y0"]) < 1.0 and not s.get("gone")):
                    st[r[0]] = s = dict(x0=x, y0=y, z0=z, lx=x, lz=z, gone=False) if (s is None or math.hypot(x - s["lx"], z - s["lz"]) < 0.05) else s
                if y > s["y0"] + 3.0 and not s.get("gone"):
                    run = math.hypot(x - s["x0"], z - s["z0"])
                    if 10.0 <= run <= 2000.0: found.append(dict(tpl=t.lower(), x0=s["x0"], z0=s["z0"], x1=x, z1=z, who="human" if drv.get(r[0]) == 255 else "replay", t=o["t"]))
                    s["gone"] = True
                if s.get("gone") and abs(y - s["y0"]) < 0.5 and math.hypot(x - s["x0"], z - s["z0"]) < 2.0: s["gone"] = False   # respawned on its spawner
                s["lx"], s["lz"] = x, z
    lines = json.load(open(out)) if os.path.exists(out) else []
    for f in found:
        hd = math.degrees(math.atan2(f["x1"] - f["x0"], f["z1"] - f["z0"])); run = math.hypot(f["x1"] - f["x0"], f["z1"] - f["z0"])
        ln = next((q for q in lines if q["tpl"] == f["tpl"] and math.hypot(q["x"] - f["x0"], q["z"] - f["z0"]) <= 8.0 and abs((q["hd"] - hd + 180) % 360 - 180) <= 15.0), None)
        if ln is None: ln = dict(tpl=f["tpl"], x=round(f["x0"], 1), z=round(f["z0"], 1), hd=round(hd, 1), run=round(run, 1), n=0, who=f["who"]); lines.append(ln)
        n = ln["n"]; ln["run"] = round((ln["run"] * n + run) / (n + 1), 1); ln["n"] = min(n + 1, 50)
        if f["who"] == "human": ln["who"] = "human"
        print(f"t {f['t']:.0f} {f['tpl']} {f['who']}: ({f['x0']:.0f},{f['z0']:.0f}) heading {hd:.0f} run {run:.0f} m")
    json.dump(lines, open(out, "w"), indent=0); print(f"{len(found)} take-offs -> {len(lines)} lines in {out}")
if __name__ == "__main__": main(*sys.argv[1:4])
