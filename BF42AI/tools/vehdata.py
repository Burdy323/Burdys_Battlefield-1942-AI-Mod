"""Offline (cloud), step 6 v52: vehicles, damage table and kit items from the game data -> vehicles_<mod>.json (game-wide) and
Maps/<level>/vehicles.json (vehicle spawners + tank routes).
Facts used (2026-11-01):
  - Objects.rfa: PlayerControlObject templates (hitpoints, material, setVehicleType, setVehicleCategory, aiTemplate);
    vehicle AI/Objects.con 'aiTemplatePlugIn.setStrType' (HeavyArmour / LightArmour ...), 'aiTemplatePlugIn.maxSpeed';
    hand weapons (itemIndex, projectileTemplate, velocity, magSize, velocityDependentOnHeat, heatAddWhenFire) and their projectiles
    (material, material2, radius, timeToLive); AI/Weapons.con setStrength / minRange / maxRange.
  - Game.rfa damage_system/*.con: MaterialManager.attGroup / defGroup / damageMod = the damage table; materialManagerdefine.con:
    every material is its own att / def group (material N -> group N).
  - An explosive's splash uses material2 (GrenadeAllies.con attGroup 205 = Grenade*Projectile material2 205; mines.con attGroup 232 =
    LandmineProjectile material2 232); a bullet hits with the projectile's material. [V data] Soldier def groups 40-42 (damage files
    'Infantry target').
  - Level: Conquest/ObjectSpawnTemplates.con (spawner -> template per team), Conquest/ObjectSpawns.con (spawner positions / team),
    Conquest/ControlPoints.con (CP positions), Pathfinding/Tank0Level0Map.raw (tank search map, bit 1 = blocked; AIpathFinding.con
    'addSearchMap Tank0 ... maxSlope 35 brush 3.0').
usage: python vehdata.py <Objects dir> <Game dir> <level dir> <out game json> <out map json>"""
import os, sys, re, json, math, heapq, array
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pathmap import load as load_pathmap
ROUTE_STEP_M = 4.0          # [D] keep a route point every 4 m
INF_DEF = (40, 41, 42)      # soldier defence groups (damage files: 'Infantry target')

def _int(s):
    """s8t418: the leading integer of a .con value (EoD MaterialManagerSettings writes 'MaterialManager.attGroup 23)' - the strict int() crashed modgen, EoD fell back to the base game's data); None when there is none"""
    m = re.match(r'[-+]?\d+', s or '')
    return int(m.group(0)) if m else None

def cons(root):
    import objfiles   # s8t441: a folder or <folder>.pack
    for dp, dn, fs in objfiles.walk(root):
        dn.sort(key=str.lower)   # v56: deterministic path order (with setdefault = the first definition wins; s7 check: sg44Projectile is defined in
        for f in sorted(fs, key=str.lower):   # HandWeapons/Common AND HandWeapons/Sg44 - the live game used Common's material 223) [U rule, 1 case]
            if f.lower().endswith(('.con', '.inc')): yield os.path.join(dp, f)

def parse_templates(root):
    T = {}; AI = {}; W = {}
    for path in cons(root):
        cur = None; aicur = None; wcur = None
        for line in __import__('objfiles').open_(path):
            p = line.split()
            if not p or p[0].lower() in ('rem', 'beginrem', 'endrem'): continue
            k = p[0].lower()
            if k == 'objecttemplate.create' and len(p) >= 3:
                cur = T.setdefault(p[2].lower(), {'type': p[1], 'name': p[2], 'props': {}, 'children': [], 'file': path}); continue
            if k == 'aitemplateplugin.create' and len(p) >= 3: aicur = AI.setdefault(p[2].lower(), {'kind': p[1], 'props': {}}); continue
            if k == 'aitemplate.create' and len(p) >= 2: aicur = AI.setdefault(p[1].lower(), {'kind': 'aiTemplate', 'props': {}, 'plugins': []}); continue
            if k == 'weapontemplate.create' and len(p) >= 2: wcur = W.setdefault(p[1].lower(), {'props': {}, 'strength': {}}); continue
            if k.startswith('aitemplateplugin.') and aicur is not None and len(p) >= 2: aicur['props'].setdefault(k[17:], p[1:])
            if k == 'aitemplate.addplugin' and aicur is not None and len(p) >= 2: aicur.setdefault('plugins', []).append(p[1].lower())
            if k.startswith('weapontemplate.') and wcur is not None and len(p) >= 2:
                if k == 'weapontemplate.setstrength' and len(p) >= 3: wcur['strength'][p[1]] = float(p[2])
                else: wcur['props'].setdefault(k[15:], p[1:])
            if cur is None: continue
            if k == 'objecttemplate.addtemplate' and len(p) >= 2: cur['children'].append(p[1].lower())
            elif k.startswith('objecttemplate.') and len(p) >= 2: cur['props'].setdefault(k[15:], p[1:])
    return T, AI, W

def num(v, d=None):
    try: return float(v[0].split('/')[0]) if isinstance(v, list) else float(v)
    except (TypeError, ValueError, IndexError): return d

def damage_table(game_root):
    """v56: in the game's order - materialManagerSettings.con inline rows and its 'run damage_system/<x>' files in sequence, later rows override
    (FACT: damage_system/WasserFall.con also sets attGroup 256 but is not run; the live DP cells 2.7/1.6/1 = DP.con); fallback: every file"""
    sp = None
    for dp, _, fs in os.walk(game_root):
        for f in fs:
            if f.lower() == 'materialmanagersettings.con': sp = os.path.join(dp, f)
    if sp:
        tab = {}; st = {'att': None, 'dfn': None}
        def rows(path, depth=0):
            for line in open(path, encoding='latin1'):
                p = line.split()
                if len(p) < 2 or p[0].lower() == 'rem': continue
                k = p[0].lower()
                if k == 'run' and depth < 3 and 'define' not in p[1].lower():
                    base = os.path.dirname(path); rel = p[1].replace('\\', '/')
                    rel = rel if rel.lower().endswith('.con') else rel + '.con'
                    hit = None
                    for dp2, _, fs2 in os.walk(base):
                        for f2 in fs2:
                            if os.path.relpath(os.path.join(dp2, f2), base).replace('\\', '/').lower() == rel.lower(): hit = os.path.join(dp2, f2)
                    if hit: rows(hit, depth + 1)
                elif k == 'materialmanager.attgroup': st['att'] = _int(p[1])
                elif k == 'materialmanager.defgroup': st['dfn'] = _int(p[1])
                elif k == 'materialmanager.damagemod' and st['att'] is not None and st['dfn'] is not None:
                    try: tab.setdefault(str(st['att']), {})[str(st['dfn'])] = float(p[1])
                    except ValueError: pass
        rows(sp); return tab
    tab = {}; att = dfn = None
    for path in cons(os.path.join(game_root, 'Bf1942', 'Game', 'damage_system')):
        for line in __import__('objfiles').open_(path):
            p = line.split()
            if len(p) < 2 or p[0].lower() == 'rem': continue
            k = p[0].lower()
            if k == 'materialmanager.attgroup': att = _int(p[1])
            elif k == 'materialmanager.defgroup': dfn = _int(p[1])
            elif k == 'materialmanager.damagemod' and att is not None and dfn is not None:
                try: tab.setdefault(str(att), {})[str(dfn)] = float(p[1])
                except ValueError: pass
    return tab

def subtree(T, name, seen=None):
    seen = seen if seen is not None else set()
    if name in seen or name not in T: return []
    seen.add(name); out = [name]
    for c in T[name]['children']: out += subtree(T, c, seen)
    return out

def build_game(objects, game):
    T, AI, W = parse_templates(objects); dmg = damage_table(game)
    veh = {}
    for key, t in T.items():
        if t['type'].lower() != 'playercontrolobject': continue
        pr = t['props']; ait = (pr.get('aitemplate') or [''])[0].lower(); a = AI.get(ait) or {}
        st = None; vmax = None
        for pl in a.get('plugins', []):
            pp = (AI.get(pl) or {}).get('props', {})
            if 'setstrtype' in pp: st = pp['setstrtype'][0]
            if 'maxspeed' in pp: vmax = num(pp['maxspeed'])
        sub = subtree(T, key); entries = [c for c in sub if T[c]['type'].lower() == 'entrypoint']
        pcos = [c for c in sub[1:] if T[c]['type'].lower() == 'playercontrolobject']
        veh[key] = {'name': t['name'], 'vtype': (pr.get('setvehicletype') or [None])[0], 'category': (pr.get('setvehiclecategory') or [None])[0],
                    'hp': num(pr.get('hitpoints')), 'material': int(num(pr.get('material'), -1)), 'str_type': st, 'ai_max_speed': vmax,
                    'entries': len(entries), 'seat_pcos': pcos}
    items = {}
    for key, t in T.items():
        if t['type'].lower() not in ('handfirearms',): continue
        pr = t['props']; pj = (pr.get('projectiletemplate') or [''])[0].lower(); P = (T.get(pj) or {}).get('props', {})
        rad = num(P.get('radius'), 0.0) or 0.0; m1 = int(num(P.get('material'), -1)); m2 = int(num(P.get('material2'), -1))
        att = m2 if (rad > 0 and m2 >= 0) else m1   # the group that does the area damage (thrown explosives); bullets: the projectile's
        ai = W.get((pr.get('aitemplate') or [''])[0].lower()) or {}
        items[key] = {'name': t['name'], 'item_index': int(num(pr.get('itemindex'), -1)), 'projectile': pj or None,
                      'velocity': num(pr.get('velocity')), 'mag': num(pr.get('magsize')), 'heat_dependent': num(pr.get('velocitydependentonheat'), 0) == 1,
                      'heat_add': num(pr.get('heataddwhenfire')), 'fire_delay': num(pr.get('firedelay')), 'alt_fire_once': num(pr.get('altfireonce'), 0) == 1,
                      'radius': rad, 'att': att, 'att_direct': m1, 'att_splash': (m2 if rad > 0 else -1), 'ttl': num(((P.get('timetolive') or ['/0'])[0].split('/') + ['0', '0'])[1:2]),
                      'ai_min': num(ai.get('props', {}).get('minrange')), 'ai_max': num(ai.get('props', {}).get('maxrange')), 'ai_strength': ai.get('strength', {})}
        # s8t332 (USER 2026-12-02: 'check to make sure that the bots know how to use equipment in Forgotten Hope (and subsequently, any other mod that
        # adds custom weapons/accessories) - such as the Rifle Grenades and AT Rifle Grenades'). FACTS [V FH objects .con, r332foy mod_equipment]: the
        # grenade code ignored the projectile's gravityModifier (FH Mortar-G 0.5), aimed every round 10 m short as if it bounced (a HEAT round dies on
        # impact), and booked a 3 s cooldown on a 4 s reload. Projectile physics as the files set them - the key comes with or without 'set'
        # ('sethasresponsephysics' on grenades / satchels, 'hascollisionphysics' on HEAT / rifle grenades); a missing gravityModifier is the
        # engine's 1 [U default]: gm, bounce (response physics = rolls / bounces), coll (collision physics), die_coll (dies on its first hit),
        # reload, num_mag, cam_dof (fireInCameraDof), ai_indirect, ai_thrown
        def _pp(*ks):
            for k_ in ks:
                if k_ in P: return P[k_]
            return None
        aip = ai.get('props', {})
        items[key].update({'gm': num(_pp('gravitymodifier', 'setgravitymodifier'), 1.0), 'bounce': num(_pp('hasresponsephysics', 'sethasresponsephysics'), 0) == 1,
                           'coll': num(_pp('hascollisionphysics', 'sethascollisionphysics'), 0) == 1, 'die_coll': num(_pp('dieaftercoll', 'setdieaftercoll'), 0) == 1,
                           'reload': num(pr.get('reloadtime')), 'num_mag': num(pr.get('numofmag')), 'cam_dof': num(pr.get('fireincameradof'), 1) == 1,
                           'ai_indirect': num(aip.get('indirect'), 0) == 1, 'ai_thrown': num(aip.get('isthrown'), 0) == 1})
    return {'_source': 'tools/vehdata.py from Objects.rfa + Game.rfa (base game)', 'infantry_def': list(INF_DEF),
            'vehicles': veh, 'items': items, 'damage': dmg}

def build_map(level, game):
    S = {}; cur = None
    for line in open(os.path.join(level, 'Conquest', 'ObjectSpawnTemplates.con'), encoding='latin1'):
        p = line.split()
        if len(p) >= 3 and p[0].lower() == 'objecttemplate.create': cur = S.setdefault(p[2].lower(), {})
        elif len(p) >= 3 and p[0].lower() == 'objecttemplate.setobjecttemplate' and cur is not None: cur[p[1]] = p[2].lower()
    spawns = []; cur = None
    for line in open(os.path.join(level, 'Conquest', 'ObjectSpawns.con'), encoding='latin1'):
        p = line.split()
        if len(p) < 2 or p[0].lower() == 'rem': continue   # s8t456 BARELINE (tools/tplres.py): a line with no value is skipped
        k = p[0].lower()
        if k == 'object.create' and len(p) >= 2: cur = {'spawner': p[1].lower(), 'team': 0, 'pos': None}; spawns.append(cur)
        elif k == 'object.absoluteposition' and cur is not None: cur['pos'] = [float(v) for v in p[1].split('/')]
        elif k == 'object.setteam' and cur is not None: cur['team'] = _int(p[1])
    vs = []
    for s in spawns:
        tp = S.get(s['spawner'], {}); tpl = tp.get(str(s['team'])) if s['team'] else None
        if s['spawner'] == 'machinegunspawner': continue      # stationary guns: Maps/<level>/guns.json (tools/guns.py)
        vs.append({'spawner': s['spawner'], 'team': s['team'], 'pos': s['pos'], 'template': tpl, 'templates': tp})
    cps = {}; cur = None
    for line in open(os.path.join(level, 'Conquest', 'ControlPoints.con'), encoding='latin1'):
        p = line.split()
        if len(p) >= 2 and p[0].lower() == 'object.create': cur = p[1]
        elif len(p) >= 2 and p[0].lower() == 'object.absoluteposition' and cur: cps[cur] = [float(v) for v in p[1].split('/')]
    h, pr, tiles, s, nx = load_pathmap(os.path.join(level, 'Pathfinding', 'Tank0Level0Map.raw')); Wd = s * nx
    def blocked(x, z):
        if not (0 <= x < Wd and 0 <= z < Wd): return 1
        tile = tiles[(z // s) * nx + x // s]; r, c = z % s, x % s
        return ((tile[(r*s+c)>>3] >> ((r*s+c)&7)) & 1) if isinstance(tile, bytes) else (1 if tile == -1 else 0)
    def nearest_open(x, z, rmax=25):
        for r in range(rmax):
            for dx in range(-r, r + 1):
                for dz in (-r, r) if abs(dx) != r else range(-r, r + 1):
                    if not blocked(int(x) + dx, int(z) + dz): return (int(x) + dx, int(z) + dz)
        return None
    def dijkstra(src):
        d = {src: 0}; prev = {}; pq = [(0, src)]
        while pq:
            dd, k = heapq.heappop(pq)
            if dd > d.get(k, 1e18): continue
            x, z = k
            for ox, oz, c in ((1,0,10),(-1,0,10),(0,1,10),(0,-1,10),(1,1,14),(1,-1,14),(-1,1,14),(-1,-1,14)):
                n = (x + ox, z + oz)
                if blocked(*n) or (ox and oz and (blocked(x + ox, z) or blocked(x, z + oz))): continue
                nd = dd + c
                if nd < d.get(n, 1e18): d[n] = nd; prev[n] = k; heapq.heappush(pq, (nd, n))
        return d, prev
    routes = []
    for v in vs:
        if not v['team'] or not v['pos'] or v['spawner'] not in ('lighttankspawner', 'heavytankspawner', 'apcspawner', 'scoutcarspawner'): continue
        src = nearest_open(v['pos'][0], v['pos'][2])
        if not src: continue
        d, prev = dijkstra(src)
        for cpn, cp in cps.items():
            g = nearest_open(cp[0], cp[2])
            if not g or g not in d: continue
            path = [g]
            while path[-1] != src: path.append(prev[path[-1]])
            path.reverse(); pts = [path[0]]; acc = 0.0
            for a, b in zip(path, path[1:]):
                acc += math.hypot(b[0] - a[0], b[1] - a[1])
                if acc >= ROUTE_STEP_M: pts.append(b); acc = 0.0
            if pts[-1] != path[-1]: pts.append(path[-1])
            routes.append({'team': v['team'], 'spawner': v['spawner'], 'to': cpn, 'len_m': round(d[g] / 10.0, 1), 'pts': [[p[0] + 0.5, p[1] + 0.5] for p in pts]})
    return {'_source': 'tools/vehdata.py (Conquest ObjectSpawns / ObjectSpawnTemplates / ControlPoints, Tank0Level0Map.raw)',
            'vehicle_spawns': vs, 'cps': cps, 'tank_routes': routes, 'route_step_m': ROUTE_STEP_M}

if __name__ == '__main__':
    ob, gm, lv, og, om = sys.argv[1:6]
    G = build_game(ob, gm); json.dump(G, open(og, 'w'), indent=1, sort_keys=True)
    M = build_map(lv, gm); json.dump(M, open(om, 'w'), indent=1)
    print('vehicles', len(G['vehicles']), 'items', len(G['items']), 'damage att groups', len(G['damage']),
          '| map spawns', len(M['vehicle_spawns']), 'routes', len(M['tank_routes']))
