"""v59 offline / per mod (USER 2026-11-03: "built into auto-generation when you launch a mod, new map, etc - generating the necessary maps for
custom/new ships, planes, etc, as the game already does with terrain vehicles and weapons"). Adds 'phys' to every AIR and SEA vehicle of
vehicles_<mod>.json from the mod chain's own object files, so a mod's custom planes / ships get their controls and physics with no manual step.
FACTS used [V data, bf1942 Objects.rfa]: control surfaces are Wing templates under the vehicle root with setInputToPitch <c_PI...> - the input
names which control moves them (Corsair: tail flaps c_PIPitch = elevator, outer wing flaps c_PIRoll = ailerons, rudder c_PIYaw; ships: rudder +
hull wing c_PIYaw); the Engine has setInputToRoll c_PIThrottle, setEngineType c_ETPlane / c_ETShip, setTorque, setDifferential, rpm range in
setMin/MaxRotation z, setGearUp, setNoPropellerEffectAtSpeed; FloatingBundle setFloatMaxLift / MinLift; root mass / drag / inertiaModifier;
landing craft ramp = RotationalBundle with setInputToPitch c_PIPitch (Lcvp_Ramp 0..90 deg, 45 deg/s; USER: Up arrow lowers it).
Slot numbers = REFERENCE 3.1 (0 Yaw, 1 Pitch, 2 Roll, 3 Throttle). Measured responses (rates, speeds) live in vehcal_<mod>.json / are learned
live - this file only holds what the game files state.
usage: python3 vehphys.py <Objects dir> <vehicles_<mod>.json (updated in place)>"""
import sys, os, json, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vehcrew
pin, fl, vec = vehcrew.pin, vehcrew.fl, vehcrew.vec
SLOT_NAME = {0: 'yaw', 1: 'pitch', 2: 'roll', 3: 'throttle'}

def phys(T, root, sea=True):
    nodes = []; vehcrew.walk(T, root, [0.0, 0.0, 0.0], nodes)   # stops at nested PCOs (gunner seats keep their own bundles)
    rp = T[root]['p']
    out = {'mass': fl(rp['mass'][0]) if 'mass' in rp else None, 'drag': fl(rp['drag'][0]) if 'drag' in rp else None,
           'inertia_mod': vec(rp['inertiamodifier'][0]) if 'inertiamodifier' in rp else None,
           'engines': [], 'wings': [], 'floaters': [], 'ramps': [], 'gears': 0, 'controls': {}}
    for ty, n, pos in nodes:
        t = T.get(n); p = t['p'] if t else {}
        if ty == 'engine':
            out['engines'].append({'name': t['name'], 'type': (p.get('setenginetype') or [None])[0],
                                   'inputs': {k[10:]: pin(p[k][0]) for k in ('setinputtoroll', 'setinputtoyaw', 'setinputtopitch') if k in p},
                                   'torque': fl((p.get('settorque') or ['0'])[0]), 'differential': fl((p.get('setdifferential') or ['0'])[0]),
                                   'rpm_min': vec((p.get('setminrotation') or ['0/0/0'])[0])[2], 'rpm_max': vec((p.get('setmaxrotation') or ['0/0/0'])[0])[2],
                                   'gear_up': fl(p['setgearup'][0]) if 'setgearup' in p else None,
                                   'no_prop_effect_speed': fl(p['setnopropellereffectatspeed'][0]) if 'setnopropellereffectatspeed' in p else None, 'pos': pos})
        elif ty == 'wing':
            out['wings'].append({'name': t['name'], 'slot': pin((p.get('setinputtopitch') or ['c_PINone'])[0]),
                                 'wing_lift': fl((p.get('setwinglift') or ['0'])[0]), 'flap_lift': fl((p.get('setflaplift') or ['0'])[0]),
                                 'min': vec((p.get('setminrotation') or ['0/0/0'])[0])[1], 'max': vec((p.get('setmaxrotation') or ['0/0/0'])[0])[1],
                                 'max_speed': vec((p.get('setmaxspeed') or ['0/0/0'])[0])[1], 'pos': pos})
        elif ty == 'floatingbundle':
            out['floaters'].append({'name': t['name'], 'max_lift': fl((p.get('setfloatmaxlift') or ['0'])[0]), 'min_lift': fl((p.get('setfloatminlift') or ['0'])[0]), 'pos': pos})
        elif sea and ty == 'rotationalbundle' and pin((p.get('setinputtopitch') or ['c_PINone'])[0]) == 1:   # [V] B17_MG4 (air) is a gun, not a ramp
            out['ramps'].append({'name': t['name'], 'min': vec((p.get('setminrotation') or ['0/0/0'])[0])[1], 'max': vec((p.get('setmaxrotation') or ['0/0/0'])[0])[1],
                                 'max_speed': vec((p.get('setmaxspeed') or ['0/0/0'])[0])[1], 'pos': pos})
        elif ty == 'landinggear': out['gears'] += 1
    # s8t418 HELI (USER 2026-12-11 'Yes, build it' - helicopter support). FACTS [V EoD_Huey Objects.con / Physics.con]: a helicopter is a VCAir PCO on
    # plane physics whose lift comes from engines on c_PIThrottle pointing UP (HoverEngine rotation 0/270/0, setAutomaticReset 1, rpm -150..150 + a
    # HoverEngineStatic 400..800 that keeps its throttle), whose pitch / roll come from a RotationalBundle taking BOTH c_PIPitch and c_PIRoll (the
    # EngineRack that tilts the rotor) and which has NO moving elevator / aileron wing. Matches every EoD helicopter (Huey family, Cobra, Loach,
    # Mi-4 / Mi-8) and FH's Flettner; not one plane of bf1942 / XPack1 / XPack2 / FH / bf1918 / EoD (bf1918's balloon matches too - a failed sortie
    # refuses it like a plane). Planes always move pitch / roll with wings.
    tilt_ = 0
    for ty, n, pos in nodes:
        if ty != 'rotationalbundle': continue
        p = (T.get(n) or {}).get('p') or {}
        if {1, 2} <= {pin(p[k][0]) for k in ('setinputtoroll', 'setinputtopitch') if k in p}: tilt_ += 1
    pr_wing_ = any(w['slot'] == 2 and w['max'] != w['min'] for w in out['wings'])   # an aileron = a plane; a pitch wing alone does not count (EoD ch-47 'Dive_Wing' on pitch beside its tilt rotor)
    thr_eng_ = sum(1 for e in out['engines'] if 3 in e['inputs'].values())
    out['heli'] = bool(not sea and thr_eng_ and tilt_ and not pr_wing_)
    out['tilt_bundles'] = tilt_
    c = out['controls']
    for e in out['engines']:
        for _, s in e['inputs'].items():
            if s == 3: c['throttle'] = 3
    for w in out['wings']:
        if w['slot'] in SLOT_NAME and w['slot'] != 3:
            c.setdefault(SLOT_NAME[w['slot']] + '_surfaces', []).append(w['name'])
    if out['ramps']: c['ramp'] = 1
    return out

TURN_MAX_DEG = 60.0
def turning(T, root):
    """s8t488: the tightest circle of a wheeled vehicle / half-track, from the game files: distance between the steered axles and the others / tan(wheel lock)
    -> {radius, k (1/m), wheelbase, lock} or None (tracks only, no wheels). A spring under a RotationalBundle on c_PIYaw is a steered wheel. FACT [V 18 replays,
    12 types; learned gains of drive_learned.json]: the tightest curves driven are 0.6 - 1.0 of k (Willys 0.24 of 0.26, Hanomag 0.18 of 0.19, M35 0.12 of 0.17)"""
    st, fx = [], []
    def kids(n):
        if n in T: return [n]
        out = []
        while f'{n}{len(out) + 1}' in T: out.append(f'{n}{len(out) + 1}')   # setRandomGeometries: every variant has the same wheels
        return out[:1]
    def go(n, z, lock, d):
        for q in kids(n):
            t = T[q]; ty = t['type'].lower(); p = t['p']
            if d > 8 or (d and ty == 'playercontrolobject'): return
            if ty == 'rotationalbundle' and pin((p.get('setinputtoyaw') or ['c_PINone'])[0]) == 0: lock = max(abs(vec((p.get(k) or ['0/0/0'])[0])[0]) for k in ('setminrotation', 'setmaxrotation'))
            if ty == 'spring': (st if lock else fx).append((z, lock))
            for c, o in t['kids']: go(c, z + o[2], lock, d + 1)
    go(root, 0.0, 0.0, 0)
    if not st or not fx: return None
    wb = abs(sum(q[0] for q in st) / len(st) - sum(q[0] for q in fx) / len(fx)); lock = min(TURN_MAX_DEG, max(q[1] for q in st))
    if wb < 0.5: return None
    k = math.tan(math.radians(lock)) / wb
    return dict(radius=round(1.0 / k, 2), k=round(k, 3), wheelbase=round(wb, 2), lock=lock)

def main(objdir, jpath):
    T, _ = vehcrew.parse(objdir); J = json.load(open(jpath)); n = 0
    nt = 0
    for key, v in J['vehicles'].items():
        if key in T and v.get('category') == 'VCLand' and v.get('drive'):
            tu = turning(T, key); nt += bool(tu)
            if tu: v['turn'] = tu
            else: v.pop('turn', None)
        if v.get('category') not in ('VCAir', 'VCSea', 'Air', 'Sea') or key not in T: continue
        v['phys'] = phys(T, key, v.get('category') in ('VCSea', 'Sea')); n += 1
    J['_source_phys'] = 'tools/vehphys.py (v59): air / sea controls + physics from the object files (per mod, automatic in modgen)'
    json.dump(J, open(jpath, 'w'), indent=1, sort_keys=True); print('air/sea vehicles with phys', n, '| wheeled land vehicles with a turning circle', nt)

if __name__ == '__main__': main(sys.argv[1], sys.argv[2])
