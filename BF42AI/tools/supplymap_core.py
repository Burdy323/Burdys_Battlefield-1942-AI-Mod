"""v53x shared supply-depot logic (tools/supplyindex.py offline, brainlib/supplyauto.py at runtime). Facts as tools/supplymap.py [D, game data]."""
import math, re, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import objrot   # v59z221: pitch / roll
def fl(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0   # v59z111: leading number only (FH '-5.384-', see tools/vehcrew.fl)
def harms(t):
    """s8t512 KILLZONE. FACT [V FH objects, FH_Falaise_Pocket-1944]: 'axiskiller30m' and 'PushCageKillInside' are SupplyDepots too ('addVehicleType 7tp -1 -10 0' = health taken; a real pad '-1 4 0')
    and 5 of them stood in that map's list of repair pads"""
    v = t['p'].get('addvehicletype') or []; return len(v) >= 3 and fl(v[2]) < 0
def kinds(t):
    p = t['p']; ws = fl((p.get('workonsoldiers') or ['0'])[0]) > 0; wv = fl((p.get('workonvehicles') or ['0'])[0]) > 0; out = []
    if ws and 'addammotype' in p: out.append('ammo')
    if ws and 'sethealth' in p and len(p['sethealth']) >= 2 and fl(p['sethealth'][1]) > 0: out.append('health')
    if wv and 'addvehicletype' in p: out.append('vkill' if harms(t) else 'vrepair')
    if wv and 'addammotype' in p and 'addvehicletype' not in p: out.append('vammo')
    return out
def flat(T, name, off=(0.0, 0.0, 0.0), d=0, acc=None, R=objrot.I3):
    """[[ox, oy, oz, kind, radius, team, depot]] of every SupplyDepot under template name (v59z221: the parts' rotations composed down the tree)"""
    acc = [] if acc is None else acc; t = T.get(name)
    if not t or d > 8: return acc
    if t['type'].lower() == 'supplydepot':
        for k in kinds(t): acc.append([round(off[0], 3), round(off[1], 3), round(off[2], 3), k, fl((t['p'].get('radius') or ['0'])[0]), int(fl((t['p'].get('team') or ['0'])[0])), name])
    for c, o2, R2 in kid_frames(t, off, R): flat(T, c, o2, d + 1, acc, R2)
    return acc
def kid_frames(t, off, R):
    """v59z221: [(child template, offset, rotation)] in the frame of the tree's root"""
    kr = t.get('krot') or []
    return [(c, objrot.add(off, objrot.app(R, o)), objrot.mul(R, objrot.mat(*kr[i])) if i < len(kr) and any(kr[i]) else R) for i, (c, o) in enumerate(t['kids'])]
def points(static_text, index):
    """supply_points from a StaticObjects.con text and {template: flat list}; world = position + the offset turned by yaw, pitch and roll (v59z221;
    yaw sign [V vehmap.py, infantry pathmap along wire axes 654/654])"""
    pts, seen = [], set()
    for t, pos, rot in objrot.statics(static_text):
        if t not in index: continue
        R = objrot.mat(*rot)
        for ox, oy, oz, k, r, tm, dn in index[t]:
            w = [round(q, 2) for q in objrot.add(pos, objrot.app(R, (ox, oy, oz)))]
            key = (round(w[0]), round(w[2]), k)
            if key in seen: continue
            seen.add(key); pts.append({'kind': k, 'pos': w, 'radius': r, 'team': tm, 'object': t, 'depot': dn})
    return pts
def parse_text(texts):
    """ObjectTemplate definitions from .con texts (vehcrew.parse rules) -> T"""
    T = {}
    for txt in texts:
        cur = None
        for line in txt.splitlines():
            p = line.split()
            if not p or p[0].lower() in ('rem', 'beginrem', 'endrem'): continue
            k = p[0].lower()
            if k == 'objecttemplate.create' and len(p) >= 3: cur = T.setdefault(p[2].lower(), {'type': p[1], 'name': p[2], 'p': {}, 'kids': []}); continue
            if k == 'objecttemplate.activesafe' and len(p) >= 3: cur = T.get(p[2].lower()); continue
            if cur is None: continue
            if k == 'objecttemplate.addtemplate' and len(p) >= 2: cur['kids'].append([p[1].lower(), [0.0, 0.0, 0.0]]); cur.setdefault('krot', []).append((0.0, 0.0, 0.0))
            elif k == 'objecttemplate.setrotation' and len(p) >= 2 and cur['kids']: cur['krot'][-1] = objrot.vec3(p[1])   # v59z221
            elif k == 'objecttemplate.setposition' and len(p) >= 2 and cur['kids']: cur['kids'][-1][1] = [fl(v) for v in (p[1].split('/') + ['0', '0'])[:3]]
            elif k.startswith('objecttemplate.') and len(p) >= 2: cur['p'].setdefault(k[15:], p[1:])
    return T
