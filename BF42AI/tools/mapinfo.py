"""Offline (cloud): per-map facts from the level's Init.con into Maps/<level>/map.json (merged, existing keys kept):
view_distance = Game.setViewDistance, fog = [renderer.fogLinearStart, renderer.fogLinearEnd]. (combat_area is written by the v48z9 step.)
usage: python mapinfo.py <extracted level dir (contains Init.con)> <Maps/<level>/map.json>"""
import sys, os, json, re
lvl, out = sys.argv[1], sys.argv[2]
m = json.load(open(out)) if os.path.exists(out) else {}
ini = os.path.join(lvl, "Init.con")
if not os.path.exists(ini): ini = next((os.path.join(lvl, f) for f in os.listdir(lvl) if f.lower() == "init.con"), ini)   # v55: any case
for line in open(ini, encoding="latin1"):
    p = line.split()
    if len(p) < 2: continue
    k = p[0].lower()
    if k == "game.setviewdistance": m["view_distance"] = float(p[1])
    elif k in ("renderer.foglinearstart", "renderer.fogstart"): m.setdefault("fog", [None, None])[0] = float(p[1])   # v58y: Cassino writes renderer.fogstart / fogend
    elif k in ("renderer.foglinearend", "renderer.fogend"): m.setdefault("fog", [None, None])[1] = float(p[1])
    elif k == "game.setactivecombatarea" and len(p) >= 5 and "combat_area" not in m:   # v55 (was a separate v48z9 step)
        m["combat_area"] = [float(v) for v in p[1:5]]; m["note"] = "Init.con game.setActiveCombatArea (argument order [U] min x, min z, size x, size z)"
m["note_view"] = "view_distance / fog from Init.con (tools/mapinfo.py)"
json.dump(m, open(out, "w")); print(m)
