"""v53 offline (cloud, 2026-11-01, step 7 vehicle AI): crew / drive facts per land vehicle from Objects.rfa -> merged into vehicles_<mod>.json
under each vehicle key: 'drive', 'seats', 'entry_pts'. Facts used [V data]:
  - Engine template: setInputToYaw / setInputToRoll (c_PIYaw = slot 0 steer, c_PIThrottle = slot 3; enum order exe 0x730C70, REFERENCE 3.1),
    setEngineType c_ETTank / c_ETCar; wheels (RotationalBundle setInputToYaw c_PIYaw) steer cars. Vehicle AI 'Mobile' plug-in: driveTurnControl
    PIYaw / driveThrottleControl PIThrottle, maxSpeed, turnRadius, vehicleNumber (0 for every land vehicle) .
  - Seats = PlayerControlObjects of the subtree (root = driver seat; nested PCOs = gunner / passenger seats, the DLL root walk [o+0x50]).
  - Seat weapons = FireArms under the seat (not under a nested PCO); fire input setInputFire (c_PIAltFire = slot 23), default c_PIFire (slot 8)
    [V: tank coax Coaxial_MG42 setInputFire c_PIAltFire; weaponTemplate.weaponFire PIFire / PIAltFire]. Gun bundles: RotationalBundle with
    setInputToYaw c_PIMouseLookX (4) / setInputToPitch c_PIMouseLookY (5), min / max rotation, max speed (deg/s).
  - Projectile: material (direct), material2 + radius (splash), gravityModifier (missing -> not in the data [U default]).
  - EntryPoint children: position (setPosition after addTemplate, relative to the parent chain) + setEntryRadius.
usage: python3 vehcrew.py <Objects dir> <vehicles_<mod>.json (updated in place)>"""
import os, sys, json, re
PI = {'c_piyaw': 0, 'c_pipitch': 1, 'c_piroll': 2, 'c_pithrottle': 3, 'c_pimouselookx': 4, 'c_pimouselooky': 5, 'c_pifire': 8, 'c_pialtfire': 23, 'c_pinone': 55}
def pin(v):
    v = v.lower()
    if v in PI: return PI[v]
    try: return int(v)
    except ValueError: return None
def fl(v):
    # v59z111 (FACT [V Maps/FH_Iwo_Jima/build.log 2026-11-09]: navalgen / laddergen / survey stopped with "could not convert string to float:
    # '-5.384-'" - Forgotten Hope objects/Vehicles/Air/Wellington/Physics.con line 54 'setRotation -5.004/-5.384-/0.473'): the leading NUMBER of
    # the field only (sign, digits, one point, exponent), whatever follows it [D: read like C atof]
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0
def vec(s): v = [fl(x) for x in s.split('/')]; return (v + [0.0, 0.0, 0.0])[:3]
def parse(root):
    import objfiles   # s8t441: a folder or <folder>.pack
    T = {}; AI = {}
    for dp, _, fs in objfiles.walk(root):
        for f in sorted(fs):
            if not f.lower().endswith(('.con', '.inc')): continue
            cur = None; ai = None; tp = None
            for line in objfiles.open_(os.path.join(dp, f)):
                p = line.split()
                if not p or p[0].lower() in ('rem', 'beginrem', 'endrem'): continue
                k = p[0].lower()
                if k == 'objecttemplate.create' and len(p) >= 3: cur = T.setdefault(p[2].lower(), {'type': p[1], 'name': p[2], 'p': {}, 'kids': []}); continue
                if k == 'objecttemplate.activesafe' and len(p) >= 3: cur = T.get(p[2].lower()); continue
                if k == 'aitemplateplugin.create' and len(p) >= 3: ai = AI.setdefault(p[2].lower(), {'kind': p[1], 'p': {}}); continue
                if k.startswith('aitemplateplugin.') and ai is not None and len(p) >= 2: ai['p'].setdefault(k[17:], p[1]); continue
                if k == 'aitemplate.create': tp = AI.setdefault('template:' + p[1].lower(), {'kind': 'template', 'p': {}, 'plugs': []}) if len(p) >= 2 else None; continue
                if k == 'aitemplate.addplugin' and tp is not None and len(p) >= 2: tp['plugs'].append(p[1].lower()); continue
                if cur is None: continue
                if k == 'objecttemplate.setrotation' and len(p) >= 2 and cur['kids']: cur['krot'][-1] = tuple(([fl(v) for v in p[1].split('/')[:3]] + [0.0, 0.0, 0.0])[:3])   # v59z221: the part's own turn (supply / repair depots: supplymap_core.kid_frames)
                if k == 'objecttemplate.addtemplate' and len(p) >= 2: cur['kids'].append([p[1].lower(), [0.0, 0.0, 0.0]]); cur.setdefault('krot', []).append((0.0, 0.0, 0.0))
                elif k == 'objecttemplate.setposition' and len(p) >= 2 and cur['kids']: cur['kids'][-1][1] = vec(p[1])
                elif k.startswith('objecttemplate.') and len(p) >= 2: cur['p'].setdefault(k[15:], p[1:])
    return T, AI
def walk(T, name, pos, out, d=0, stop_pco=True, top=True):
    t = T.get(name)
    # v59z113 (FACT [V FH objects.rfa + Fall Weiss round 2026-11-16]: 'ObjectTemplate.addTemplate lodopelblitz' + 'ObjectTemplate.setRandomGeometries 2'
    # - Forgotten Hope's random hull: the templates are named lodopelblitz1 / lodopelblitz2, none 'lodopelblitz'; the walk ended there, so the
    # Opel Blitz, Bedford, GMC, ZiS-5 and 55 more vehicles had 1 seat and NO entry point in vehicles_FH.json - 61 walks to an Opel Blitz ended
    # 'blocked', none was boarded): a child that does not exist is read as its first numbered variant [D: the variants share seats and entries]
    if t is None and name + '1' in T: name = name + '1'; t = T[name]
    if not t or d > 12: return
    if not top and stop_pco and t['type'].lower() == 'playercontrolobject': out.append(('pco', name, pos)); return
    out.append((t['type'].lower(), name, pos))
    for c, off in t['kids']: walk(T, c, [pos[0] + off[0], pos[1] + off[1], pos[2] + off[2]], out, d + 1, stop_pco, False)
def has_ramp(T, name):
    """s8t354 (FACT [V FH / bf1942 / XPack1 / XPack2 / bf1918 Objects]: every landing-craft ramp - Lcvp_Ramp, ItLcvp_Ramp, DaihatsuLanding1, LCT_MK5_Ramp,
    LVT-4Ramp - is a RotationalBundle on the driver's c_PIPitch in the craft's own tree; RiverboatTransport, barkasse, rafts, elco80 have none):
    True when the driver's part (nested seats not walked) holds a RotationalBundle turned by c_PIPitch - on a landing craft its ramp"""
    nodes = []; walk(T, name, [0.0, 0.0, 0.0], nodes)
    return any(ty == 'rotationalbundle' and n in T and pin((T[n]['p'].get('setinputtopitch') or ['c_PINone'])[0]) == 1 for ty, n, _ in nodes)
def heat_of(p):
    """s8t428 COAXHEAT (rules at brainlib/crew.COAXHEAT_ON): {'heat_add': heat per round, 'heat_cool': cooling per second, 'heat_delay': s locked once overheated}
    of a FireArms template's properties - {} when the gun does not heat (FACT [V EoD Coaxial_PK]: heatAddWhenFire 0.05, coolDownPerSec 0.3, timeDelayOnOverHeat 2)"""
    a_ = fl((p.get('heataddwhenfire') or ['0'])[0])
    if a_ <= 0.0: return {}
    return {'heat_add': a_, 'heat_cool': fl((p.get('cooldownpersec') or ['0'])[0]), 'heat_delay': fl((p.get('timedelayonoverheat') or ['0'])[0])}
def heat_merge(objdir, jpath):
    """s8t428: adds heat_of() to the seat weapons of an existing vehicles_<mod>.json by weapon name (nothing else changes) -> (weapons with heat, all)"""
    T, _ = parse(objdir); J = json.load(open(jpath)); n = m = 0
    for v in J['vehicles'].values():
        for st in v.get('seats') or []:
            for w in st.get('weapons') or []:
                t = T.get((w.get('name') or '').lower()); m += 1
                if t and t['type'].lower() == 'firearms':
                    h_ = heat_of(t['p'])
                    if h_: w.update(h_); n += 1
    json.dump(J, open(jpath, 'w'), indent=1, sort_keys=True); return n, m
def seat_info(T, name):
    nodes = []; walk(T, name, [0.0, 0.0, 0.0], nodes)
    weapons = []; yaw = pitch = None; entries = []; nested = []
    for ty, n, pos in nodes:
        t = T[n] if n in T else None; p = t['p'] if t else {}
        if ty == 'pco': nested.append(n); continue
        if ty == 'firearms':
            pj = (p.get('projectiletemplate') or [''])[0].lower(); P = (T.get(pj) or {}).get('p', {})
            weapons.append({'name': t['name'], 'fire_slot': pin((p.get('setinputfire') or ['c_PIFire'])[0]), 'projectile': pj or None,
                            'velocity': fl((p.get('velocity') or ['0'])[0]), 'rof': fl((p.get('roundoffire') or ['0'])[0]), 'mag': fl((p.get('magsize') or ['0'])[0]),
                            'reload': fl((p.get('reloadtime') or ['0'])[0]), 'att_direct': int(fl((P.get('material') or ['-1'])[0])),
                            'att_splash': int(fl((P.get('material2') or ['-1'])[0])) if fl((P.get('radius') or ['0'])[0]) > 0 else -1,
                            'radius': fl((P.get('radius') or ['0'])[0]), 'gravity_mod': fl(P['gravitymodifier'][0]) if 'gravitymodifier' in P else None, 'prox': fl((P.get('explodenearenemydistance') or ['0'])[0])})   # s8t434: prox = explodes this near an enemy
            # v59z142 (USER 2026-11-20: dispersion for all weapon types, mod to mod). FACT [V objects.rfa]: vehicle / stationary FireArms set
            # setMinDev / setFireDev / setDevMod too (FH 338 of 588 such templates, bf1942 8 of 64); only what the files set is written
            for k_, nm_, n_ in (('setmindev', 'min_dev', 1), ('setfiredev', 'fire_dev', 3), ('setdevmod', 'dev_mod', 3)):
                v_ = p.get(k_)
                if v_ and len(v_) >= n_:
                    try: x_ = [float(q) for q in v_[:n_]]
                    except ValueError: continue
                    weapons[-1][nm_] = x_[0] if n_ == 1 else x_
            weapons[-1].update(heat_of(p))
        elif ty == 'rotationalbundle':
            iy = pin((p.get('setinputtoyaw') or ['c_PINone'])[0]); ip = pin((p.get('setinputtopitch') or ['c_PINone'])[0])
            mn = vec((p.get('setminrotation') or ['0/0/0'])[0]); mx = vec((p.get('setmaxrotation') or ['0/0/0'])[0]); sp = vec((p.get('setmaxspeed') or ['0/0/0'])[0])
            if iy == 4 and yaw is None: yaw = {'bundle': t['name'], 'min': mn[0], 'max': mx[0], 'max_speed': sp[0]}
            # v59z123 (FACT [V XPack2 Objects.rfa]: LVT4 SideLeftBrowning = the YAW bundle with setInputToPitch 5 and pitch 0/0; its child
            # WaterBuffalo_Browning_console pitches -45..+20 - the seat was stored with pitch 0/0 and its MG never fired): a later bundle in
            # the walk with a real pitch range replaces a 0/0 one [D]
            if ip == 5 and (pitch is None or (abs(pitch['max'] - pitch['min']) < 0.5 and abs(mx[1] - mn[1]) >= 0.5)): pitch = {'bundle': t['name'], 'min': mn[1], 'max': mx[1], 'max_speed': sp[1]}
        elif ty == 'entrypoint': entries.append({'pos': [round(v, 3) for v in pos], 'radius': fl((p.get('setentryradius') or ['0'])[0])})
    if pitch is not None and weapons:   # s8t468 GUNMOUNT (rule at fire_mount)
        m_ = fire_mount(T, pitch['bundle'].lower())
        if m_ is not None: pitch['mount'] = m_
        b_ = base_pitch(T, name, pitch['bundle'].lower())   # s8t502 HOWITZER (rule at base_pitch)
        if b_ is not None: pitch['base'] = b_
    return weapons, yaw, pitch, entries, nested
MOUNT_MIN_DEG, MOUNT_SKEW_DEG = 0.5, 5.0
def fire_mount(T, bundle, acc=(0.0, 0.0, 0.0), d=0):
    """s8t468 GUNMOUNT (USER FH Crete 2026-12-19: 'jeep MG gunners constantly point their guns straight in the air and fire as opposed to engaging
    the infantry right in front of them'). FACTS [V FH objects/Vehicles/Land/WillyMG/Objects.con]: RotationalBundle willyBrowningPoint (pitch
    0..100, c_PIMouseLookY) carries 'addTemplate Browning' + 'setRotation 0/-70/0' - the barrel sits 70 deg UP on its mount; [V replay
    20261219-101712 + bf42brain.log]: bot29's mount read +3.4 deg (joint quaternion 3.4 deg) while every bot round left 50-79 deg up (the human's
    10-20 deg); GUNLOFF measured +66..+76 deg and dropped it (cap 60). Survey [V modwork/*/objects]: FordGPA / SAS Willy Browning -70, Sahariana
    Breda -40, Wurfgerat 40 -38.6, EoD ZPU2 -34.1 (the s8t443 BIGLOFF +34.2), EoD mortars -30 (s8t447 +30.8), bf1918 Stokes -90 / Werfer -37.
    RULE [D]: -> the pitch (BF convention, + = down) of the first FireArms below the pitch bundle, summed over the setRotation of each part on
    the way; None when it is under MOUNT_MIN_DEG or the parts turn it in yaw / roll by more than MOUNT_SKEW_DEG (tank MGs reversed by yaw 180 =
    the brain's gsign rule). The brain adds it to the mount reading and the limits (gunner.py, switch gunmount)."""
    t = T.get(bundle)
    if not t or d > 8: return None
    kr = t.get('krot') or []
    for k, (c, _off) in enumerate(t['kids']):
        r = kr[k] if k < len(kr) else (0.0, 0.0, 0.0); a = tuple(acc[j] + r[j] for j in range(3))
        if c not in T and c + '1' in T: c = c + '1'
        ct = T.get(c)
        if not ct: continue
        ty = ct['type'].lower()
        if ty == 'playercontrolobject': continue
        if ty == 'firearms':
            yw = (a[0] + 180.0) % 360.0 - 180.0
            if abs(yw) > MOUNT_SKEW_DEG or abs(a[2]) > MOUNT_SKEW_DEG or abs(a[1]) < MOUNT_MIN_DEG: return None
            return round(a[1], 2)
        m = fire_mount(T, c, a, d + 1)
        if m is not None: return m
    return None
def base_pitch(T, name, bundle):
    """s8t502 HOWITZER (USER BF1918 Amiens 2026-12-22: 'The french bots were not using their artillery. They'd get in, wait about 15 seconds, and then
    get out without firing a shot'). FACTS [V modwork/bf1918/objects Frz155er/Objects.con]: Frz155erGunBase carries 'addTemplate Frz155erCannonBase' +
    'setRotation 0/-10/0' and Frz155erCannonBase pitches -6..+6 - the barrel moves between 4 and 16 deg UP, never level; [V bf42brain.log 21:19:32]
    'yaw 0.0 pitch 0.0 ... gunY +0.17' = 10 deg up at bundle pitch 0; the brain took -6..+6 for the barrel: 'level fire, soldiers 15..248 m', no enemy
    there from the airfield, the crews left after 20 s. All heavy guns of BF1918 are built like this (6in26cwt, Bel120er, Frz155er, Ger150er and their
    batteries 10 deg, 21cmMrs 6, 18pdr 5; survey scratchpad tilt.py). RULE [D]: -> the pitch (BF convention, + = down) the pitch bundle itself is set at,
    summed over the setRotation of each part from the seat's object 'name' down to it; None when it is under MOUNT_MIN_DEG or a part turns it in yaw /
    roll by more than MOUNT_SKEW_DEG. True barrel limits = bundle limits + base + mount."""
    def go(n, acc, d):
        t = T.get(n)
        if not t or d > 10: return None
        kr = t.get('krot') or []
        for k, (c, _off) in enumerate(t['kids']):
            r = kr[k] if k < len(kr) else (0.0, 0.0, 0.0); a = tuple(acc[j] + r[j] for j in range(3))
            if c not in T and c + '1' in T: c = c + '1'
            if c == bundle: return a
            ct = T.get(c)
            if not ct or ct['type'].lower() == 'playercontrolobject': continue
            q = go(c, a, d + 1)
            if q is not None: return q
        return None
    a = go(name.lower(), (0.0, 0.0, 0.0), 0)
    if a is None or abs((a[0] + 180.0) % 360.0 - 180.0) > MOUNT_SKEW_DEG or abs(a[2]) > MOUNT_SKEW_DEG or not MOUNT_MIN_DEG <= abs(a[1]) < 89.0: return None   # 89: FH a26 180 / EoD sr71 90 = a bundle turned round, no tilt
    return round(a[1], 2)
def nested_pcos(T, name, base):
    """s8t353 SEAT POSITION (USER FH Stalingrad 2026-12-06 'bots ... can't board'. FACT [V modwork/FH Riverboat/Objects.con]: RiverboatTransport adds
    Riverboat_Passenger_PCO1-4 at 1.0/2.15/2.0, -1.0/2.15/2.0, 1.0/2.15/-2.0, -1.0/2.15/-2.0 and each PCO's RiverboatEntry (radius 6) sits at the PCO's own
    origin; [V bf42brain.log 16:39 DLL noentry diags] the game's free entries were at those spots (local (+-1.0, +1.9 / -2.1), 2.2 m over the root) while
    seat_info - walked from each nested PCO at 0/0/0 - wrote (0,0,0) for all four): the PCOs nested under PCO 'name' (the walk stops at each) with their
    position in the vehicle frame = base + the setPosition offsets down the template chain (rotations ignored, as for every walk here)"""
    nodes = []; walk(T, name, list(base), nodes)
    return [(n, [round(c, 3) for c in pos]) for ty, n, pos in nodes if ty == 'pco']
def seat_order(T, key):
    """s8t353: [(pco template, position in the vehicle frame)] in the order main() lists the seats (root first, then breadth first).
    s8t511 SEATLOOP (player report 2026-12-27, BattleGroup42: the first start never ended, modgen at ~6 GB in this file): BG42's submarine subviiccoop has ITSELF among its seats, the seats
    were followed for ever. A seat that is already above itself in the chain is no seat; the same template twice side by side (two equal passenger seats) stays two seats"""
    out = [(key, [0.0, 0.0, 0.0])]; q = [(s, sp, (key,)) for s, sp in nested_pcos(T, key, (0.0, 0.0, 0.0))]
    while q:
        s, sp, up = q.pop(0)
        if s in up: continue
        out.append((s, sp)); q += [(n, np_, up + (s,)) for n, np_ in nested_pcos(T, s, sp)]
    return out
def drive_info(T, AI, root):
    nodes = []; walk(T, root, [0.0, 0.0, 0.0], nodes)
    eng = None; wheel_steer = 0
    for ty, n, pos in nodes:
        p = T[n]['p'] if n in T else {}
        if ty == 'engine' and eng is None:
            eng = {'name': T[n]['name'], 'type': (p.get('setenginetype') or [None])[0], 'yaw_slot': pin((p.get('setinputtoyaw') or ['c_PINone'])[0]),
                   'roll_slot': pin((p.get('setinputtoroll') or ['c_PINone'])[0]), 'max_speed': vec((p.get('setmaxspeed') or ['0/0/0'])[0]),
                   'torque': fl((p.get('settorque') or ['0'])[0]), 'gears': int(fl((p.get('setnumberofgears') or ['0'])[0]))}
        if ty == 'rotationalbundle' and pin((p.get('setinputtoyaw') or ['c_PINone'])[0]) == 0: wheel_steer += 1
    if eng is None: return None
    eng['steer_slot'] = 0 if (eng['yaw_slot'] == 0 or wheel_steer) else None; eng['throttle_slot'] = 3 if eng['roll_slot'] == 3 else None
    eng['steer_wheels'] = wheel_steer
    return eng
def main(objdir, jpath):
    T, AI = parse(objdir); J = json.load(open(jpath)); V = J['vehicles']; n = 0
    mob = {k: v['p'] for k, v in AI.items() if v['kind'].lower() == 'mobile'}
    for key, v in V.items():
        if key not in T or T[key]['type'].lower() != 'playercontrolobject': continue
        dr = drive_info(T, AI, key)
        w0, y0, p0, e0, _n = seat_info(T, key); so_ = seat_order(T, key)   # s8t353: each seat's PCO position in the vehicle frame ('entries' stay PCO-local - the brain adds 'pco_pos', switch seatpos)
        seats = [{'pco': T[key]['name'], 'role': 'driver', 'weapons': w0, 'yaw': y0, 'pitch': p0, 'pco_pos': so_[0][1]}]
        for s, sp in so_[1:]:   # s8t511: one list of seats for both (was: a second loop of its own, endless on a seat inside itself)
            w, y, p, e, _n = seat_info(T, s)
            seats.append({'pco': T[s]['name'], 'role': 'gunner' if w else 'passenger', 'weapons': w, 'yaw': y, 'pitch': p, 'entries': e, 'pco_pos': sp})
        mk = next((k for k in mob if k == key + 'mobile' or k == (v.get('name') or '').lower() + 'mobile' or k == key + '_mobile'), None)
        mp = mob.get(mk, {}) if mk else {}
        # s8t488 (FACT [V game files]: a vehicle names its AI template (ObjectTemplate.aiTemplate) and that one its plug-ins (aiTemplate.addPlugIn); the name guess above found
        # nothing for vehicles that share another's template - FH 147, bf1918 96, EoD 23, e.g. u47, fletcher2, lcvp_omaha; where both find one they agree but for 1 of 542):
        # the real link first. ai_template = its name, None = the game's own AI does not know the vehicle and queues no input for its driver (the DLL does: inqfill / flyfeed)
        at_ = (T[key]['p'].get('aitemplate') or [None])[0]; v['ai_template'] = at_
        for q_ in (AI.get('template:' + (at_ or '').lower()) or {}).get('plugs') or []:
            if q_ in mob and 'turnradius' in mob[q_]: mp = mob[q_]
        v['drive'] = dr; v['seats'] = seats; v['entry_pts'] = e0
        # v59z125 (USER 2026-11-17: 'The kubelwagon and LVT's can drive on water'. FACT [V XPack2 Objects.rfa]: LVT4 and Schwimmwagen are the only
        # land vehicles whose template tree holds FloatingBundle objects (WaterBuffalo_Floater ...); a floating bundle is what keeps a body up in water): amphibious
        nodes_ = []; walk(T, key, [0.0, 0.0, 0.0], nodes_, 0, False)
        v['amphibious'] = any(ty in ('floater', 'floatingbundle') for ty, _, _ in nodes_)
        if v.get('vtype') == 'VTLcvp': v['ramp'] = has_ramp(T, key)   # s8t354: landing craft only (a tank's barrel pitches on c_PIPitch too)
        v['ai_mobile'] = {'turn_radius': fl(mp['turnradius']) if 'turnradius' in mp else None, 'vehicle_number': int(fl(mp['vehiclenumber'])) if 'vehiclenumber' in mp else None}
        n += 1
    J['_source_crew'] = 'tools/vehcrew.py (v53): drive / seats / entry_pts / ai_mobile from Objects.rfa'
    json.dump(J, open(jpath, 'w'), indent=1, sort_keys=True); print('vehicles updated', n)
if __name__ == '__main__': main(sys.argv[1], sys.argv[2])
