"""v53w offline (USER 2026-11-01: infantry should use ammo / health supply objects, vehicles the repair stations - universal for every map).
Adds 'supply_points' to Maps/<level>/vehicles.json from the level's StaticObjects.con and the game's object templates (any level, any mod):
every SupplyDepot reachable from a static object's template tree (Bundle > addTemplate children, setPosition offsets, yaw-rotated as
vehmap.py repair_points [V]). Kind from the SupplyDepot template [D, game data Objects/Buildings/Common/*]:
  workOnSoldiers 1 + addAmmoType            -> 'ammo'    (soldier ammo, e.g. AmmoboxSupplyDepot radius 3)
  workOnSoldiers 1 + setHealth rate > 0     -> 'health'  (soldier health, e.g. mediclockerRepairpoint radius 2, setHealth -1 4.0 0)
  workOnVehicles 1 + addVehicleType         -> 'vrepair' (vehicle repair, e.g. repairpoint radius 5)
  workOnVehicles 1 + addAmmoType, no addVehicleType -> 'vammo' (vehicle ammo, e.g. AmmoboxVehicleSupplyDepot radius 15)
One entry per (position, kind); team = the template's 'team' (0 = everyone).
usage: python3 supplymap.py <level dir> <Objects dir> <vehicles.json (updated in place)>"""
import sys, os, json, math, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vehcrew
lvl, objdir, outp = sys.argv[1], sys.argv[2], sys.argv[3]
def fl(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0   # v59z111: leading number only (FH '-5.384-', see tools/vehcrew.fl)
def find(name):
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if f.lower() == name.lower(): return os.path.join(dp, f)
    return None
T, _ = vehcrew.parse(objdir)
def kinds(t):
    p = t['p']; ws = fl((p.get('workonsoldiers') or ['0'])[0]) > 0; wv = fl((p.get('workonvehicles') or ['0'])[0]) > 0; out = []
    if ws and 'addammotype' in p: out.append('ammo')
    if ws and 'sethealth' in p and len(p['sethealth']) >= 2 and fl(p['sethealth'][1]) > 0: out.append('health')
    if wv and 'addvehicletype' in p: out.append('vrepair')
    if wv and 'addammotype' in p and 'addvehicletype' not in p: out.append('vammo')
    return out
import objrot
from supplymap_core import kid_frames
def depots(name, off, d=0, acc=None, R=objrot.I3):
    acc = [] if acc is None else acc; t = T.get(name)
    if not t or d > 8: return acc
    if t['type'].lower() == 'supplydepot':
        for k in kinds(t): acc.append((off, k, fl((t['p'].get('radius') or ['0'])[0]), int(fl((t['p'].get('team') or ['0'])[0])), name))
    for c, o2, R2 in kid_frames(t, off, R): depots(c, o2, d + 1, acc, R2)
    return acc
pts = []; seen = set()
for t_, pos_, rot_ in objrot.statics(open(find('StaticObjects.con'), encoding='latin1').read()):   # v59z221: yaw, pitch and roll
    if t_ not in T: continue
    R_ = objrot.mat(*rot_)
    for off, k, r, tm, tn in depots(t_, (0.0, 0.0, 0.0)):
        w = [round(q, 2) for q in objrot.add(pos_, objrot.app(R_, off))]
        key = (round(w[0]), round(w[2]), k)
        if key in seen: continue
        seen.add(key); pts.append({'kind': k, 'pos': w, 'radius': r, 'team': tm, 'object': t_, 'depot': tn})
d = json.load(open(outp)) if os.path.exists(outp) else {}
d['supply_points'] = pts; d['_supply_source'] = 'tools/supplymap.py (v53w): StaticObjects.con SupplyDepot children, kinds ammo / health / vrepair / vammo'
json.dump(d, open(outp, 'w'), indent=1)
from collections import Counter
print(len(pts), dict(Counter(p['kind'] for p in pts)))
