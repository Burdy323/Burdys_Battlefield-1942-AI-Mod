"""v59z221 ONE ROTATION FOR EVERY PLACED OBJECT (USER 2026-12-01: '"map generator ignores tilt" make sure that is no longer the case'). FACTS [V session
scratchpad tilt_survey.py, 123 levels of this game folder]: 15706 of 192806 static objects are pitched / rolled more than 1 deg (1587 wire coils, 1313
fences, 245 supply objects, 1045 rocks, 11516 others), and object templates turn their own parts (beds, lockers, crates inside houses: 180/-90/30).
Placement of static objects and of template parts: yaw / pitch / roll in degrees -> R = Ry(yaw) @ Rx(pitch) @ Rz(roll), world = pos + R v (the model of
tools/worldnav.rotm, checked in s8t306 / s8t314: the tilted sandbag's arm lies where the bots got stuck). Pure Python: used by the brain (hazards, breach,
supplyauto) and by the map build (tplres, supplymap_core, vehmap, guns, tplprior)."""
import math
I3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
TILT_DEG = 1.0


def mat(yaw=0.0, pitch=0.0, roll=0.0):
    """3 x 3 rotation (rows) of a placement 'yaw/pitch/roll' in degrees"""
    y, p, r = (math.radians(q) for q in (yaw, pitch, roll))
    cy, sy, cp, sp, cr, sr = math.cos(y), math.sin(y), math.cos(p), math.sin(p), math.cos(r), math.sin(r)
    return ((cy * cr + sy * sp * sr, -cy * sr + sy * sp * cr, sy * cp), (cp * sr, cp * cr, -sp), (-sy * cr + cy * sp * sr, sy * sr + cy * sp * cr, cy * cp))


def mul(a, b):
    return tuple(tuple(a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j] for j in range(3)) for i in range(3))


def app(R, v):
    return (R[0][0] * v[0] + R[0][1] * v[1] + R[0][2] * v[2], R[1][0] * v[0] + R[1][1] * v[1] + R[1][2] * v[2], R[2][0] * v[0] + R[2][1] * v[1] + R[2][2] * v[2])


def add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def euler(R):
    """(yaw, pitch, roll) in degrees with mat(yaw, pitch, roll) == R"""
    cp = math.hypot(R[0][2], R[2][2]); p = math.atan2(-R[1][2], cp)
    if cp < 1e-7: return (math.degrees(math.atan2(-R[2][0], R[0][0])), math.degrees(p), 0.0)   # straight up / down: yaw and roll are one turn
    return (math.degrees(math.atan2(R[0][2], R[2][2])), math.degrees(p), math.degrees(math.atan2(R[1][0], R[1][1])))


def vec3(txt, d=(0.0, 0.0, 0.0)):
    """'a/b/c' (missing parts = 0; garbage behind a number is ignored) -> 3 floats"""
    import re
    out = []
    for q in str(txt).split("/")[:3]:
        m = re.match(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", q); out.append(float(m.group(0)) if m else 0.0)
    return tuple((out + list(d)[len(out):])[:3]) if out else tuple(d)


def wrap(a): return (a + 180.0) % 360.0 - 180.0


def tilted(rot, deg=TILT_DEG):
    """a placement (yaw, pitch, roll) leans more than deg"""
    return abs(wrap(rot[1])) > deg or abs(wrap(rot[2])) > deg


def tilt_rect(fp, rot, y0=0.0, y1=1.0):
    """rectangle fp (x0, x1, z0, z1) in an object's own frame, y0..y1 high -> the rectangle its leaning box covers in the object's YAW frame (seen from
    above; the same numbers for an object that stands upright)"""
    if not tilted(rot): return tuple(fp)
    M = mat(0.0, rot[1], rot[2]); xs, zs = [], []
    for lx in (fp[0], fp[1]):
        for lz in (fp[2], fp[3]):
            for ly in (y0, y1): w = app(M, (lx, ly, lz)); xs.append(w[0]); zs.append(w[2])
    return (min(xs), max(xs), min(zs), max(zs))


def statics(text):
    """[(template lower case, (x, y, z), (yaw, pitch, roll))] of a StaticObjects.con / ObjectSpawns.con text (case-blind; objects without a readable
    position are left out)"""
    out, cur = [], None
    for line in text.replace("\r", "").split("\n"):
        p = line.split()
        if len(p) < 2: continue
        c = p[0].lower()
        if c == "object.create":
            if cur and cur[1] is not None: out.append(tuple(cur))
            cur = [p[1].lower(), None, (0.0, 0.0, 0.0)]
        elif cur is None: continue
        elif c == "object.absoluteposition":
            q = p[1].split("/")
            if len(q) >= 3: cur[1] = vec3(p[1])
        elif c == "object.rotation": cur[2] = vec3(p[1])
    if cur and cur[1] is not None: out.append(tuple(cur))
    return out
