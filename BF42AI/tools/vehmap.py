"""v53 offline (cloud, 2026-11-01): Maps/<level>/vehicles.json for any level (tools/vehdata.py build_map did this for Stalingrad with a Python
Dijkstra on the 1024 m map; Tobruk's 4096 m maps need scipy). Same keys as before + per-mode spawn lists:
  vehicle_spawns = co-op (SinglePlayer/ folder - the mode the tests run, HANDOFF 'co-op'); vehicle_spawns_conquest = Conquest/;
  cps = SinglePlayer/ControlPoints.con positions (+ cp_radius, cp_team from ControlPointTemplates.con 'team' = the initial owner, 0 neutral);
  s8t347: cps = the points of EVERY mode (tools/cpmodes.py), cp_modes = the modes per point, cp_by_mode = the cp_* keys per mode (its points only),
  vehicle_spawns_<mode> for the modes besides co-op / Conquest (tdm, ctf, objectivemode), spawner 'mode', tank routes from every mode's spawners;
  tank_routes = shortest paths on Pathfinding/Tank0Level0Map.raw (1 m, no corner cutting) from every co-op vehicle spawner to every CP, a point
  every ROUTE_STEP_M (engineer.py lays mines on ENEMY routes; vnav.py plans live). Spawner facts: ObjectSpawnTemplates setObjectTemplate <team> <tpl>,
  ObjectSpawns absolutePosition / rotation (yaw -> fwd (sin, cos) [V vp1]) / setTeam.
  repair_points = SupplyDepot children with addVehicleType lines (= vehicle repair / resupply pads, e.g. landrep1_supply > repairpoint at 0/0/9,
  radius 5) of the level's StaticObjects, world = object position + yaw-rotated offset (REFERENCE 7.4 placement, yaw part [V]).
usage: python3 vehmap.py <level dir> <out vehicles.json> [<Objects dir>]"""
import sys, os, json, math, re
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from pathmap import load
from conpos import pos3   # v59z137: Mimoyecques '907.196/56.1322.616.016' (tools/conpos.py)
ROUTE_STEP_M = 4.0
lvl, outp = sys.argv[1], sys.argv[2]; objdir = sys.argv[3] if len(sys.argv) > 3 else None
def find(rel):
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if os.path.relpath(os.path.join(dp, f), lvl).replace('\\', '/').lower() == rel.lower(): return os.path.join(dp, f)
    return None
def fl(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0   # v59z111: leading number only (FH '-5.384-', see tools/vehcrew.fl)
def spawns(folder, mode=None):
    S = {}; cur = None; tp = find(folder + '/ObjectSpawnTemplates.con'); sp = find(folder + '/ObjectSpawns.con')
    if not tp or not sp: return []
    for line in open(tp, encoding='latin1'):
        p = line.split()
        if len(p) >= 3 and p[0].lower() == 'objecttemplate.create': cur = S.setdefault(p[2].lower(), {})
        elif len(p) >= 3 and p[0].lower() == 'objecttemplate.setobjecttemplate' and cur is not None: cur[p[1]] = p[2].lower()
    out = []; cur = None
    for line in open(sp, encoding='latin1'):
        p = line.split()
        if len(p) < 2 or p[0].lower() == 'rem': continue   # s8t456 BARELINE (tools/tplres.py): a line with no value is skipped
        k = p[0].lower()
        if k == 'object.create' and len(p) >= 2: cur = {'spawner': p[1].lower(), 'team': 0, 'pos': None, 'yaw': 0.0, 'osid': None}; out.append(cur)
        elif k == 'object.absoluteposition' and cur is not None: v3 = pos3(p[1]); cur['pos'] = [round(v, 3) for v in v3] if v3 else None
        elif k == 'object.rotation' and cur is not None: cur['yaw'] = fl(p[1].split('/')[0])
        elif k == 'object.setteam' and cur is not None: cur['team'] = int(p[1])
        elif k == 'object.setosid' and cur is not None and len(p) >= 2: cur['osid'] = int(fl(p[1]))   # v59z138: -> the CP with objectSpawnerId = this
    # v59z138 (USER 2026-11-19: Mimoyecques had 0 tank routes - FACT: all 62 vehicle spawners carry no Object.setTeam; each has Object.setOSId N and
    # the CP template with ObjectTemplate.objectSpawnerId N owns it, so the spawner spawns the template of that CP's current owner). Linked per mode
    # folder (its own ControlPointTemplates.con), named as the co-op CP list (cps) so the brain can match the live owner (cps.owner).
    osid_cp = {}; cur_ = None; ct = find(folder + '/ControlPointTemplates.con')
    for line in (open(ct, encoding='latin1') if ct else ()):
        p = line.split()
        if len(p) >= 3 and p[0].lower() == 'objecttemplate.create': cur_ = p[2].lower() if p[1].lower() == 'controlpoint' else None
        elif len(p) >= 2 and cur_ and p[0].lower() == 'objecttemplate.objectspawnerid': osid_cp.setdefault(int(fl(p[1])), cur_)
    cpname = {k.lower(): k for k in cps}
    cpname.update({t_: n_ for n_, d_ in _CPM['tpl'].items() for m_, t_ in d_.items() if m_ == mode})   # s8t347: this mode's template -> the merged point name
    vs = []
    for s in out:
        if s['spawner'] == 'machinegunspawner' or not s['pos']: continue      # stationary guns: guns.json (tools/guns.py)
        tp_ = S.get(s['spawner'], {}); y = math.radians(s['yaw'])
        vs.append({'spawner': s['spawner'], 'team': s['team'], 'pos': s['pos'], 'yaw': s['yaw'], 'fwd': [round(math.sin(y), 4), round(math.cos(y), 4)],
                   'template': tp_.get(str(s['team'])) if s['team'] else None, 'templates': tp_, 'osid': s['osid'],
                   'cp': cpname.get(osid_cp.get(s['osid'], '')), 'mode': mode})
    return vs
# s8t347 (rule at tools/cpmodes.py, switch cpmodes): the points of EVERY mode folder (one merged list, names as nav_<level>.bin 'cps'); each point's
# radius / team / unableToChangeTeam / onlyTakeableByTeam from its own mode's templates ('cp_*' = the first mode that has it - co-op first, as before;
# 'cp_by_mode' = per mode, only its points; brainlib/level.mode_view puts the running mode's in front)
import cpmodes
_CPM = cpmodes.read(lvl)
cps = dict(_CPM['cps'])
def cpi(n, mode=None): return cpmodes.info(_CPM, n, mode) if n in _CPM['cps'] else {}
_rel = lambda d_: os.path.relpath(d_, lvl).replace('\\', '/')
coop = spawns(_rel(_CPM['dirs']['singleplayer']), 'singleplayer') if 'singleplayer' in _CPM['dirs'] else spawns('singleplayer', 'singleplayer')
conq = spawns(_rel(_CPM['dirs']['conquest']), 'conquest') if 'conquest' in _CPM['dirs'] else spawns('Conquest', 'conquest')
other = {m_: spawns(_rel(d_), m_) for m_, d_ in _CPM['dirs'].items() if m_ not in ('singleplayer', 'conquest')}
h, pr, tiles, s, nx = load(find('Pathfinding/Tank0Level0Map.raw')); W = s * nx
g = np.zeros((W, W), np.uint8)
for ti, tile in enumerate(tiles):
    tz, tx = divmod(ti, nx)
    if isinstance(tile, bytes): g[tz*s:(tz+1)*s, tx*s:(tx+1)*s] = np.unpackbits(np.frombuffer(tile, np.uint8), bitorder='little').reshape(s, s)
    else: g[tz*s:(tz+1)*s, tx*s:(tx+1)*s] = 1 if tile == -1 else 0
allsp = coop + conq + [v for L_ in other.values() for v in L_]   # s8t347: every mode's spawners
pts = [v['pos'] for v in allsp] + list(cps.values())
X0 = max(0, int(min(p[0] for p in pts)) - 300); Z0 = max(0, int(min(p[2] for p in pts)) - 300)
X1 = min(W, int(max(p[0] for p in pts)) + 300); Z1 = min(W, int(max(p[2] for p in pts)) + 300); w, hh = X1 - X0, Z1 - Z0
grid = g[Z0:Z1, X0:X1]; openm = grid == 0; idx = np.arange(w * hh).reshape(hh, w); rows, cols, wt = [], [], []
for ox, oz, c in ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14)):
    zs0, zs1 = max(0, -oz), hh - max(0, oz); xs0, xs1 = max(0, -ox), w - max(0, ox)
    src = openm[zs0:zs1, xs0:xs1] & openm[zs0 + oz:zs1 + oz, xs0 + ox:xs1 + ox]
    if ox and oz: src &= openm[zs0:zs1, xs0 + ox:xs1 + ox] & openm[zs0 + oz:zs1 + oz, xs0:xs1]
    rows.append(idx[zs0:zs1, xs0:xs1][src]); cols.append(idx[zs0 + oz:zs1 + oz, xs0 + ox:xs1 + ox][src]); wt.append(np.full(int(src.sum()), c, np.float64))
G = csr_matrix((np.concatenate(wt), (np.concatenate(rows), np.concatenate(cols))), shape=(w * hh, w * hh))
def nearest_open(x, z, rmax=25):
    gx, gz = int(x) - X0, int(z) - Z0
    for r in range(rmax):
        for dz in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if max(abs(dx), abs(dz)) != r: continue
                a, b = gx + dx, gz + dz
                if 0 <= a < w and 0 <= b < hh and openm[b, a]: return b * w + a
    return None
routes = []
# v58j (USER 2026-11-02 s7t33: the M10 drove alone down the bridge and turned to face its own rear; FACT: Cassino tank_routes had 12 routes, all
# team 2 - the co-op spawn list holds no mobile Axis vehicle, the StuG / Wespe / M10 the game spawned are in the Conquest list only) -> routes from
# the mobile spawners of BOTH lists (duplicates by team + position dropped)
_seen_sp = {}; route_spawns = []   # s8t347: team + position -> the game modes that place this spawner (a route keeps them: 'modes')
def _spk(v): return (v['team'], round(v['pos'][0]), round(v['pos'][2])) if v.get('pos') else None
for v in allsp:
    k_ = _spk(v)
    if k_ is None: continue
    if k_ not in _seen_sp: _seen_sp[k_] = set(); route_spawns.append(v)
    _seen_sp[k_].add(str(v.get('mode') or 'singleplayer').lower())
T = AI = None
if objdir:
    import vehcrew
    T, AI = vehcrew.parse(objdir)
def ground(tpl):
    """v59z138: the template's engine is c_ETTank / c_ETCar (tools/vehcrew.drive_info) [V Mimoyecques: sherman / flakpanzer / t95 / sturmtiger tank,
    r75 / hd_xa42 car, lcvp ship, c47 / goblin / aw52 plane, pak40 / flak38 / aa_allies no engine]"""
    if T is None or not tpl or tpl.lower() not in T: return False
    e = vehcrew.drive_info(T, AI, tpl.lower())
    return bool(e) and str(e.get('type')).lower() in ('c_ettank', 'c_etcar')
def route_teams(v):
    """v59z138: [(team, cp or None)] the spawner can spawn for - its setTeam; else (team 0) every team with a template while its linked CP can be
    theirs: an uncapturable CP -> its initial owner only; a capturable CP -> each team the CP is takeable by (onlyTakeableByTeam). No CP link -> none."""
    if v['team']: return [(v['team'], None)]
    c = v.get('cp')
    if not c: return []
    ci_ = cpi(c, v.get('mode')); t0 = ci_.get('team', 0)   # s8t347: the point's template in the spawner's own mode
    ts = [t0] if ci_.get('fixed') else [t for t in (1, 2) if t == t0 or ci_.get('only', 0) in (0, t)]
    # a team whose template is in no object file gets no routes [V Mimoyecques: lighttankspawner team 1 'panzer' - no template in bf1942 + XPack2
    # Objects; the game log names no Panzer; what the game spawns there [U]]
    return [(t, c) for t in ts if t and v['templates'].get(str(t)) and (T is None or v['templates'][str(t)].lower() in T)]
for v in route_spawns:
    rt_ = route_teams(v)
    # v59z138: + any spawner whose vehicle has a tank / car engine (Mimoyecques flakpanzerspawner = FlakPanzer / Sherman, scoutbikespawner = R75 /
    # HD XA42; USER 2026-11-17: flak tanks are tanks); the name list stays so no earlier route is lost
    if not rt_ or (v['spawner'] not in ('lighttankspawner', 'heavytankspawner', 'apcspawner', 'scoutcarspawner', 'willyspawner', 'artilleryspawner')
                   and not any(ground(v['templates'].get(str(t_))) for t_, _ in rt_)): continue
    src = nearest_open(v['pos'][0], v['pos'][2])
    if src is None: continue
    dist, pred = dijkstra(G, directed=True, indices=src, return_predecessors=True)
    for cpn, cp in cps.items():
        gk = nearest_open(cp[0], cp[2])
        if gk is None or not np.isfinite(dist[gk]): continue
        path = [gk]
        while path[-1] != src: path.append(int(pred[path[-1]]))
        path.reverse(); keep = [path[0]]; acc = 0.0
        for a, b in zip(path, path[1:]):
            acc += math.hypot(b % w - a % w, b // w - a // w)
            if acc >= ROUTE_STEP_M: keep.append(b); acc = 0.0
        if keep[-1] != path[-1]: keep.append(path[-1])
        pts_ = [[X0 + k % w + 0.5, Z0 + k // w + 0.5] for k in keep]
        for t_, c_ in route_teams(v):   # v59z138: 'cp' = the CP whose owner spawns this vehicle (brain: valid while cps.owner[cp] == team)
            routes.append(dict({'team': t_, 'spawner': v['spawner'], 'to': cpn, 'len_m': round(float(dist[gk]) / 10.0, 1), 'pts': pts_,
                                'modes': sorted(_seen_sp[_spk(v)])}, **({'cp': c_} if c_ else {})))   # s8t347: brainlib/level.mode_view keeps this round's
reps = []
if objdir:
    import objrot   # v59z221: pitch / roll of the object and of its parts
    from supplymap_core import kid_frames, harms
    def depots(name, off, d=0, acc=None, R=objrot.I3):
        acc = [] if acc is None else acc; t = T.get(name)
        if not t or d > 8: return acc
        if t['type'].lower() == 'supplydepot' and 'addvehicletype' in t['p'] and not harms(t): acc.append((off, fl((t['p'].get('radius') or ['0'])[0])))
        for c, o2, R2 in kid_frames(t, off, R): depots(c, o2, d + 1, acc, R2)
        return acc
    for t_, pos_, rot_ in objrot.statics(open(find('StaticObjects.con'), encoding='latin1').read()):   # v59z199 case-blind; v59z137: unreadable position -> no depot; v59z221 (an object without a rotation line counts too)
        if t_ not in T: continue
        R_ = objrot.mat(*rot_)
        for off, r in depots(t_, (0.0, 0.0, 0.0)): reps.append({'object': t_, 'pos': [round(q, 2) for q in objrot.add(pos_, objrot.app(R_, off))], 'radius': r})
def cpkeys(names, mode=None):
    return {'cp_radius': {k: cpi(k, mode).get('radius') for k in names}, 'cp_team': {k: cpi(k, mode).get('team', 0) for k in names},
            'cp_capturable': {k: not cpi(k, mode).get('fixed', False) for k in names}, 'cp_only_team': {k: cpi(k, mode).get('only', 0) for k in names}}
out = dict({'_source': 'tools/vehmap.py (v53): SinglePlayer (co-op) + Conquest ObjectSpawns / ObjectSpawnTemplates, ControlPoints(+Templates) of every mode (s8t347), Tank0Level0Map.raw',
       'vehicle_spawns': coop, 'vehicle_spawns_conquest': conq, 'cps': cps}, **cpkeys(cps),
       **{'cp_modes': _CPM['modes'], 'cp_by_mode': {m_: cpkeys([k for k in cps if m_ in _CPM['modes'][k]], m_) for m_ in _CPM['dirs']},   # s8t347
          'tank_routes': routes, 'route_step_m': ROUTE_STEP_M, 'repair_points': reps, 'route_spawns': 'every mode (v58j coop+conquest, s8t347 all)'},
       **{f'vehicle_spawns_{m_}': L_ for m_, L_ in other.items()})
json.dump(out, open(outp, 'w'), indent=1); print('co-op spawns', len(coop), 'conquest', len(conq), {m_: len(L_) for m_, L_ in other.items()}, 'cps', len(cps), {k: _CPM['modes'][k] for k in cps}, 'routes', len(routes), 'repair points', reps)
