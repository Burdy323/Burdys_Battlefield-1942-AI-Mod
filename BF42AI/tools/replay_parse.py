"""BF1942 bfstats replay (.ndjson v5) -> per-player tracks / events. Track position = the vehicle while seated (seat netIds map to the vehicle
root: the same vehicle on a seat switch, else the nearest lower known vehicle id within 12) [D heuristic]."""
import json, math, collections
SOLDIER_SFX = ("Soldier",)
def load(path):
    L = [json.loads(l) for l in open(path)]
    R = dict(names={}, team={}, tmpl={}, otype={}, kills=[], deaths=[], shots=[], cps={}, cpch=[], tickets=[], track=collections.defaultdict(list),
             seat=collections.defaultdict(list), anims={}, end=L[-1].get('t', 0.0))
    for o in L:
        if o['k'] == 'roster':
            for r in o['p']: R['names'][r[0]] = r[3]; R['team'][r[0]] = r[1]
        elif o.get('e') == 'createPlayer': R['names'][o['pid']] = o['name']; R['team'][o['pid']] = o['team']
        elif o.get('e') == 'setTeam': R['team'][o['pid']] = o['team']
        elif o['k'] == 'o': R['tmpl'][o['id']] = o['tmpl']; R['otype'][o['id']] = o.get('maxhp')
        elif o.get('e') == 'createObject': R['tmpl'].setdefault(o['netId'], o['tmpl'])
    known_v = sorted(i for i, t in R['tmpl'].items() if not t.endswith(SOLDIER_SFX))
    def root_of(nid, prev):
        if nid in R['tmpl'] and not R['tmpl'][nid].endswith(SOLDIER_SFX): return nid
        if prev is not None: return prev
        c = [i for i in known_v if nid - 12 <= i < nid]
        return c[-1] if c else nid
    pos = {}; soldier = {}; inveh = {}; stance = {}; last = {}
    for o in L:
        k = o['k']; t = o.get('t', 0.0)
        if k == 'anim': R['anims'] = {s[0]: s[1] for s in o['states']}
        elif k == 's':
            for r in o['o']: pos[r[0]] = (r[1], r[2], r[3], r[4], r[5], r[6], r[7])
            for pid in list(soldier):
                nid = inveh.get(pid) or soldier[pid]
                if nid in pos and t - last.get(pid, -9) >= 0.5:
                    last[pid] = t; p = pos[nid]; R['track'][pid].append((round(t, 2), p[0], p[1], p[2], R['tmpl'].get(nid, '?') if pid in inveh else 'foot'))
        elif k == 'st':
            for r in o['o']: stance[r[0]] = r[2]
        elif k == 'p':   # v59z124: recorders without player events (local games, build Oct 18 2026) - player rows [pid, team, seat obj, root obj, seat no, ?]:
            for r in o['p']:   # [V replay_20261117-121210]: on foot seat obj == root obj == the soldier; a DRIVER controls the vehicle root itself
                pid = r[0]; R['team'][pid] = r[1]; R['names'].setdefault(pid, f"pid{pid}")   # (seat == root, a vehicle template); seat k = root + k
                if r[2] == r[3] and (R['tmpl'].get(r[2]) or 'Soldier').endswith(SOLDIER_SFX):
                    if pid in inveh: R['seat'][pid].append(('out', t, inveh.pop(pid), None))
                    soldier[pid] = r[2]
                elif inveh.get(pid) != r[3]:   # a seat (driver: seat == root)
                    inveh[pid] = r[3]; R['seat'][pid].append(('in', t, r[3], r[2])); R.setdefault('seatno', {})[(pid, t)] = r[4]
        elif k == 'cp':
            if 'name' in o: R['cps'][o['id']] = (o['tmpl'], o['pos'])
            if t > 0: R['cpch'].append((t, o['id'], o.get('team')))
        elif k == 'tk': R['tickets'].append((t, o['v']))
        elif k == 'f':
            R['shots'].append((t, o['pid'], o['w'], o['p'], o['d']))
        e = o.get('e')
        if e == 'control': soldier[o['pid']] = o['netId']; inveh.pop(o['pid'], None)
        elif e == 'destroyPlayer': soldier.pop(o['pid'], None); inveh.pop(o['pid'], None)
        elif e == 'enterVehicle':
            prev = inveh.get(o['pid']) if R['seat'][o['pid']] and abs(R['seat'][o['pid']][-1][1] - t) < 0.05 else None
            rt = root_of(o['netId'], prev); inveh[o['pid']] = rt; R['seat'][o['pid']].append(('in', t, rt, o['netId']))
        elif e == 'exitVehicle':
            if o['pid'] in inveh: R['seat'][o['pid']].append(('out', t, inveh.pop(o['pid']), None))
        elif e == 'score' and o['kind'] in (3, 5):
            a, v = o['pid'], o['victim']
            def where(p): nid = inveh.get(p) or soldier.get(p); q = pos.get(nid); return (q[0], q[1], q[2], R['tmpl'].get(nid, '?') if p in inveh else 'foot') if q else None
            if o['kind'] == 3:
                vs = soldier.get(v); R['kills'].append(dict(t=t, a=a, v=v, w=o.get('weaponName') or '?', pa=where(a), pv=where(v),
                                                           vst=R['anims'].get(stance.get(vs)), ast=R['anims'].get(stance.get(soldier.get(a)))))
            else: R['deaths'].append(dict(t=t, v=a, by=v))
    return R
def d2(a, b): return math.hypot(a[0] - b[0], a[2] - b[2])
