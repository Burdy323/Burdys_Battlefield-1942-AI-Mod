"""Offline (cloud): stationary guns from the game data -> guns_<mod>.json (game-wide) and Maps/<level>/guns.json (spawners).
Facts: Objects.rfa .con files (ObjectTemplate.create / addTemplate / setPosition / setVehicleType / setEntryRadius / setSoldierExitLocation,
FireArms heatAddWhenFire / coolDownPerSec / timeDelayOnOverHeat / roundOfFire / velocity / setFireDev / setMinDev, RotationalBundle
setMinRotation / setMaxRotation / setMaxSpeed); level ObjectSpawnTemplates.con (ObjectSpawner setObjectTemplate <team> <tpl>) and
ObjectSpawns.con (Object.create <spawner> / absolutePosition / rotation). REFERENCE 2.6.
usage: python guns.py <Objects dir (extracted)> <level dir (extracted)> <out game json> <out map json>"""
import os, sys, re, json, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from conpos import pos3   # v59z137 (tools/conpos.py)
REAR_M = 2.0   # [D] rear approach point behind the entry (t98d/t98f: bots got in from there; USER: guns are entered from the rear)
def _num(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0   # s8t418: EoD e_SmokeIdleDark 'setPosition -/0.0/-30' - a bare '-' is 0 (atof), as in the other tools
def vec(s): return [_num(v) for v in s.split('/')]   # v53: Tobruk ObjectSpawns has '0.0884857s' (leading number kept)
def parse_objects(root):
    import objfiles   # s8t441: a folder or <folder>.pack
    T = {}; cur = None; last_child = None
    for dp, _, fs in objfiles.walk(root):
        for f in fs:
            if not f.lower().endswith('.con'): continue
            for line in objfiles.open_(os.path.join(dp, f)):
                p = line.split()
                if not p or p[0].lower() == 'rem': continue
                k = p[0].lower()
                if k == 'objecttemplate.create' and len(p) >= 3:
                    cur = T.setdefault(p[2].lower(), {'type': p[1], 'name': p[2], 'props': {}, 'children': []}); last_child = None
                elif cur is None: continue
                elif k == 'objecttemplate.addtemplate' and len(p) >= 2:
                    last_child = {'t': p[1].lower(), 'pos': [0, 0, 0]}; cur['children'].append(last_child)
                elif k == 'objecttemplate.setposition' and len(p) >= 2 and last_child is not None: last_child['pos'] = vec(p[1])
                elif k.startswith('objecttemplate.') and len(p) >= 2: cur['props'].setdefault(k[15:], p[1:])
    return T
def walk(T, name, off, out, depth=0):
    t = T.get(name)
    if not t or depth > 6: return
    out.append((t, off))
    for c in t['children']: walk(T, c['t'], [off[i] + c['pos'][i] for i in range(3)], out, depth + 1)
def fnum(t, k, i=0, d=None):
    v = t['props'].get(k.lower()); 
    try: return float(v[i]) if v else d
    except (ValueError, IndexError): return d
GUN_TYPES = {'VTStationaryMG': 'mg', 'VTATGun': 'at'}   # v57 (USER 2026-11-02: the Pak 40 works like a stationary MG but fires shells) - vehicleType -> gunner mode

def guns(T):
    G = {}
    for key, t in T.items():
        vt = t['props'].get('setvehicletype')
        if t['type'].lower() != 'playercontrolobject' or not vt or vt[0] not in GUN_TYPES: continue
        parts = []; walk(T, key, [0, 0, 0], parts)
        g = {'pco': t['name'], 'vehicleType': vt[0], 'kind': GUN_TYPES[vt[0]]}
        ex = t['props'].get('setsoldierexitlocation'); g['exit'] = vec(ex[0]) if ex else None
        bundles = []
        for pt, off in parts[1:]:
            ty = pt['type'].lower()
            if ty == 'entrypoint' and 'entry' not in g: g['entry'] = off; g['entryRadius'] = fnum(pt, 'setEntryRadius')
            elif ty == 'seatobject' and 'seat' not in g: g['seat'] = off   # the gunner's seat (PCO-local), REFERENCE 2.6: body = seat point when seated
            elif ty == 'rotationalbundle':
                mn = pt['props'].get('setminrotation'); mx = pt['props'].get('setmaxrotation'); sp = pt['props'].get('setmaxspeed')
                bundles.append({'name': pt['name'], 'min': vec(mn[0]) if mn else None, 'max': vec(mx[0]) if mx else None, 'maxSpeed': vec(sp[0]) if sp else None})
            elif ty == 'firearms' and 'weapon' not in g:
                g['weapon'] = pt['name']
                for k in ('roundOfFire', 'velocity', 'heatAddWhenFire', 'coolDownPerSec', 'timeDelayOnOverHeat', 'magSize', 'reloadTime'): g[k] = fnum(pt, k)
                pj = (pt['props'].get('projectiletemplate') or [None])[0]   # v57: the round (explosive shell for AT guns): gravity, material, splash
                P = T.get(pj.lower()) if pj else None
                if P:
                    g['projectile'] = P['name']; g['gravityModifier'] = fnum(P, 'gravityModifier'); g['material'] = fnum(P, 'material')
                    g['material2'] = fnum(P, 'material2'); g['radius'] = fnum(P, 'radius')
                g['minDev'] = fnum(pt, 'setMinDev')
                fd = pt['props'].get('setfiredev'); g['fireDev'] = [float(v) for v in fd[:3]] if fd else None
        g['bundles'] = bundles
        G[t['name']] = g
    return G
def spawns(level, mode='singleplayer'):
    tpl = {}; cur = None
    for f in ('ObjectSpawnTemplates.con',):
        for dp, _, fs in os.walk(level):
            for ff in fs:
                if ff.lower() != f.lower() or os.path.basename(dp).lower() != mode: continue   # s8t347: the mode's own folder (was: any path with 'singleplayer')
                for line in open(os.path.join(dp, ff), encoding='latin1'):
                    p = line.split()
                    if len(p) >= 3 and p[0].lower() == 'objecttemplate.create': cur = tpl.setdefault(p[2].lower(), {}) if p[1].lower() == 'objectspawner' else None
                    elif cur is not None and len(p) >= 3 and p[0].lower() == 'objecttemplate.setobjecttemplate': cur[int(p[1])] = p[2]
                    elif cur is not None and len(p) >= 2 and p[0].lower() == 'objecttemplate.teamonvehicle':   # s8t332: the gun is that team's only (FH Iwo nambu92tripodspawner: 1)
                        try: cur['_tov'] = int(float(p[1]))
                        except ValueError: pass
    out = []; obj = None
    for dp, _, fs in os.walk(level):
        for ff in fs:
            if ff.lower() != 'objectspawns.con' or os.path.basename(dp).lower() != mode: continue
            for line in open(os.path.join(dp, ff), encoding='latin1'):
                p = line.split()
                if len(p) >= 2 and p[0].lower() == 'object.create': obj = {'spawner': p[1], 'teams': tpl.get(p[1].lower(), {})}; out.append(obj)
                elif obj and len(p) >= 2 and p[0].lower() == 'object.absoluteposition':
                    v3 = pos3(p[1])   # v59z137: Mimoyecques Pak40 '907.196/56.1322.616.016'; unreadable -> no 'pos' -> spawner skipped
                    if v3: obj['pos'] = v3
                elif obj and len(p) >= 2 and p[0].lower() == 'object.rotation': obj['rot'] = vec(p[1])
    return out
if __name__ == '__main__':
    import objrot
    objdir, lvldir, outg, outm = sys.argv[1:5]
    T = parse_objects(objdir); G = guns(T)
    json.dump(G, open(outg, 'w'), indent=1)
    S = []
    # s8t347 (USER 2026-12-05 step 5: the map data of the running game mode; rule at tools/cpmodes.py, switch cpmodes): the gun spawners of EVERY mode
    # folder (was SinglePlayer/ only), one entry per spawner + position, 'modes' = the modes that place it (brainlib/gunner.py keeps the running mode's)
    import cpmodes
    _md = list(cpmodes.mode_dirs(lvldir)) if cpmodes._on() else ['singleplayer']
    seen = {}
    for m_ in _md or ['singleplayer']:
        for o in spawns(lvldir, m_):
            if 'pos' not in o: continue
            k_ = (o['spawner'].lower(), round(o['pos'][0]), round(o['pos'][2]))
            if k_ in seen: seen[k_]['_modes'].append(m_); continue
            o['_modes'] = [m_]; seen[k_] = o
    for o in seen.values():
        tov = o['teams'].get('_tov')   # s8t332 (brainlib/gunuse.py ERAD_ON): teamOnVehicle -> 'teamLock'
        tm = {str(k): v for k, v in o['teams'].items() if k != '_tov' and v.lower() in {g.lower() for g in G}}
        if not tm or 'pos' not in o: continue
        yaw = o.get('rot', [0, 0, 0])[0]; fx, fz = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))   # [V] vp1: rot -137.83 -> PCO fwd (-0.67, -0.74)
        rx, rz = fz, -fx                                                                                          # [V] vp1: right row (-0.74, 0, 0.67)
        by = {}
        for team, tn in tm.items():                                     # the spawned template depends on the team -> entry per team template
            g0 = G[next(n for n in G if n.lower() == tn.lower())]; e = g0.get('entry') or [0, 0, 0]
            ent = [o['pos'][0] + rx * e[0] + fx * e[2], o['pos'][1] + e[1], o['pos'][2] + rz * e[0] + fz * e[2]]
            if objrot.tilted((list(o.get('rot') or []) + [0.0, 0.0, 0.0])[:3]): ent = list(objrot.add(o['pos'], objrot.app(objrot.mat(*(list(o['rot']) + [0.0, 0.0, 0.0])[:3]), e)))   # v59z221: a gun on a leaning mount
            by[team] = {'pco': g0['pco'], 'entry': [round(v, 3) for v in ent], 'rear': [round(ent[0] - REAR_M * fx, 3), round(ent[2] - REAR_M * fz, 3)]}
        S.append({'spawner': o['spawner'], 'pos': o['pos'], 'yaw': yaw, 'fwd': [round(fx, 4), round(fz, 4)], 'byTeam': by, 'modes': o['_modes']})
        if tov in (1, 2): S[-1]['teamLock'] = tov
    json.dump({'guns': S}, open(outm, 'w'), indent=1)
    print(len(G), 'stationary gun templates;', len(S), 'gun spawners')
