#!/usr/bin/env python3
"""v59z167 airframes_<mod>.json - per plane template: its own collision triangles (vehicle frame) and, per gunner seat PCO, the gun's
mount (pivot = the FireArms' parent node, yaw0 = the mount's yaw on the plane, muzzle = the FireArms offset). Read by gunner.ff_block to
test the barrel line against the plane's own airframe (USER 2026-11-22: 'C47 gunner still shot his own plane').
FACTS [V XPack2 objects/vehicles/air/c47/objects.con]: C47Browning_PCO1 at (0.2,0,-6) rotation 90/0/0 in C47Complex, C47BrowningPoint
(0.4,0.31,-0.3) in it, browning (FireArms) at (0,0,0.4) in C47BrowningRotation2; C47Complex > lodC47Cockpit > C47CockpitExternal geometry
c47_fus_m1 (no offset); [V StandardMesh.rfa c47_fus_m1.sm] collision meshes (16 v / 28 f) and (142 v / 202 f).
RULES [D, checked on the 17:00 round]: the FIRST collision mesh of each geometry (as tools/vehsize.py); a LodObject keeps its first child only;
soldiers / spawn points / cameras / entry points / seats / sounds / effects / projectiles / FireArms skipped; other PCOs (gun seats) are walked
for their FireArms but their geometry is skipped; part transforms: position + yaw (setRotation 90 turns z onto +x [V C47 passenger seats:
left bench x -0.4 rotation 90 / right bench x 1.2 rotation -90 = both facing inward]); a mesh on a node with pitch or roll is left out (logged).
s8t488: run by tools/modgen.py at every build of the mod's data (was: only when the file was missing, by the map build - FH's was a month old). Planes it left out: a mesh
name with a folder (bf1918 'Air/felixstowe_fus_blau'), a plane listed as a scout car (FH ju87f, bf1918 granate: category VCAir with an engine counts now), a body tilted
2 deg (FH ar196: a plane with nothing left takes parts tilted up to TILT_MAX as level, 0.2 m off at 6 m).
usage: python airframe.py <mod> [out.json]   (run from BF42AI; game folder = its parent)"""
import sys, os, json, math
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(HERE, "tools"))
import gamefs, rfa, lzo, smparse
MOD = sys.argv[1] if len(sys.argv) > 1 else "bf1942"
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, f"airframes_{MOD}.json")
TILT_MAX = 3.0
PLANE_VTS = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")
SKIP = ("soldier", "spawnpoint", "camera", "entrypoint", "seatobject", "sound", "emitter", "particlesystem", "effectbundle", "projectile", "supplydepot")
chain = gamefs.mod_chain(os.path.dirname(HERE), MOD)

def f3(s):
    try: q = [float(x) for x in s.split("/")]; return (q + [0.0, 0.0, 0.0])[:3]
    except ValueError: return [0.0, 0.0, 0.0]
T = {}; G = {}
for a in gamefs.object_archives(chain):
    for n, b in gamefs.read_some(a, lambda n: n.endswith(".con")).items():
        cur = None; last = None; gcur = None
        for raw in b.decode("latin1").replace("\r", "").split("\n"):
            p = raw.strip().split()
            if not p: continue
            c = p[0].lower()
            if c == "objecttemplate.create" and len(p) >= 3: cur = T[p[2].lower()] = dict(type=p[1].lower(), geom=None, kids=[]); last = None
            elif c == "objecttemplate.activesafe" and len(p) >= 3: cur = T.get(p[2].lower()); last = None
            elif c == "geometrytemplate.create" and len(p) >= 3: gcur = p[2].lower(); G[gcur] = p[2].lower()
            elif c == "geometrytemplate.file" and len(p) >= 2 and gcur: G[gcur] = p[1].lower().replace('\\', '/').split('/')[-1]
            elif cur is None: continue
            elif c == "objecttemplate.addtemplate" and len(p) >= 2: last = [p[1].lower(), [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]; cur["kids"].append(last)
            elif c == "objecttemplate.setposition" and len(p) >= 2 and last is not None: last[1] = f3(p[1])
            elif c == "objecttemplate.setrotation" and len(p) >= 2 and last is not None: last[2] = f3(p[1])
            elif c == "objecttemplate.geometry" and len(p) >= 2: cur["geom"] = p[1].lower()
SM = {}
for a in gamefs.mesh_archives(chain):
    d = open(a, "rb").read()
    for e in rfa.entries(d):
        k = e[0].lower().replace("\\", "/").split("/")[-1]
        if k.endswith(".sm"): SM[k[:-3]] = (d, e)
SIG = {}   # geometry -> marks of its collision meshes
def col0(geom):
    f = G.get(geom, geom); de = SM.get(f)
    if not de: return None
    d, e = de; b = lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]
    try: ms = smparse.colmeshes(b)
    except Exception: return None
    SIG[geom] = [(len(q[0]), len(q[1])) for q in ms if q[0]]
    return ms[0] if ms and ms[0][0] else None
def rot(yaw, p):
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw)); return [p[0] * c + p[2] * s, p[1], -p[0] * s + p[2] * c]
TILT = [1.0]
def walk(name, pos, yaw, tilt, dep, acc, guns, notes, in_pco):
    t = T.get(name)
    if not t or dep > 8 or t["type"] in SKIP: return
    if t["type"] == "firearms":
        if in_pco: guns.setdefault(in_pco[0], dict(pivot=[round(v, 3) for v in in_pco[1]], yaw0=round(in_pco[2] % 360.0, 2), muzzle=round(math.sqrt(sum(v * v for v in in_pco[3])), 3)))
        return
    if t["geom"] and not in_pco:
        if tilt > TILT[0]: notes.append(f"{name} ({t['geom']}) tilted {tilt:.0f} deg - left out")
        else:
            m = col0(t["geom"])
            if m and any(g_ != t["geom"] and SIG[t["geom"]][0][1] >= 60 and SIG[t["geom"]][0] != SIG[g_][0] and SIG[t["geom"]][0] in SIG[g_][1:] for g_ in set(acc["meshes"])): notes.append(f"{name} ({t['geom']}) carries another part's mesh - left out"); m = None   # s8t488: bf1918 felixstowe_prop holds the fuselage's
            if m:
                V, F = m[0], m[1]
                W = [[pos[k] + q[k] for k in range(3)] for q in (rot(yaw, v[:3]) for v in V)]
                acc["tris"] += [[round(x, 3) for x in W[f[0]] + W[f[1]] + W[f[2]]] for f in F if max(f[:3]) < len(W)]; acc["meshes"].append(t["geom"])
    kids = t["kids"][:1] if t["type"] == "lodobject" else t["kids"]
    for k, kp, kr in kids:
        cp = [pos[j] + v for j, v in enumerate(rot(yaw, kp))]; cy = yaw + kr[0]; ct = tilt + abs(kr[1]) + abs(kr[2])
        kt = T.get(k) or {}
        pco_ = in_pco
        if kt.get("type") == "playercontrolobject" and dep >= 0: pco_ = [k, None, None, None]
        elif in_pco and kt.get("type") == "firearms": pco_ = [in_pco[0], pos, yaw, kp]   # the FireArms' parent node = the pivot, its offset = the muzzle
        walk(k, cp, cy, ct, dep + 1, acc, guns, notes, pco_)
vj = json.load(open(os.path.join(HERE, f"vehicles_{MOD}.json")))["vehicles"]
out = {"_source": f"tools/airframe.py {MOD}: first collision mesh per geometry, position + yaw transforms, gun seat mounts (FireArms parent / offset)", "planes": {}}
for name, v in sorted(vj.items()):
    if name not in T or not (v.get("vtype") in PLANE_VTS or (v.get("category") == "VCAir" and v.get("drive"))): continue
    acc = {"tris": [], "meshes": []}; guns = {}; notes = []
    walk(name, [0.0, 0.0, 0.0], 0.0, 0.0, 0, acc, guns, notes, None)
    if not acc["tris"] and v.get("drive"):
        TILT[0] = TILT_MAX; acc = {"tris": [], "meshes": []}; guns = {}; notes = []; walk(name, [0.0, 0.0, 0.0], 0.0, 0.0, 0, acc, guns, notes, None); TILT[0] = 1.0
    if acc["tris"]: out["planes"][name] = dict(tris=acc["tris"], meshes=acc["meshes"], guns=guns, notes=notes)
    print(f"{name}: {len(acc['tris'])} tris from {acc['meshes']}, guns {guns}" + (f", {notes}" if notes else ""))
json.dump(out, open(OUT, "w"), separators=(",", ":"))
print(f"written {OUT}: {len(out['planes'])} planes")
