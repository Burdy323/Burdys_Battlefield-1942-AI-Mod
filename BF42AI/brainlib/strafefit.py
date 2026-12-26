"""s8t498 STRAFEFIT: a strafing target the plane can really line up on.

FACTS [V bf42brain.log, four FH Alpenfestung-1945 server rounds 2026-12-21/22]: the game's border leaves a strip ~500 m wide there. The planes spent
31-44 % of their flying time in 'FLYTO (map edge)'. A gun run always took the NEAREST known soldier (Air.strafe_target), also one beside or behind
the plane: the turn onto him led to the border, the border guard turned the plane away, the run went on, the next border turn ... 18 of 59 runs ended
in the 75 s time limit (3 of those 18 fired a shot), the other 41 took 16-35 s and 32 fired.
RULE [D]: the way to each of the nearest FIT_N candidates is flown on paper - a turn at FIT_BANK towards him, then straight on. He counts when the
plane is lined up FIT_LINE_M before him, the way stays FIT_IN_M inside the border, and past him a turn (either side) keeps the plane inside (up to
FIT_OUT_S seconds outside, as the border guard allows a gun run). Of those the one reached first is taken. None: no gun run now - the next tick
asks again from the plane's new place. A run that needs a FIT_EDGES-th border turn is given up. Without border data only the turn counts.
Switch strafefit (0 = the nearest target, as before)."""
import math

try:
    from . import switches as _sw; FIT_ON = _sw.flag("strafefit", True)
except Exception: FIT_ON = True
FIT_N, FIT_BANK, FIT_LINE_M, FIT_LINE_DEG, FIT_IN_M, FIT_OUT_S, FIT_MAX_S, FIT_BREAK_M, FIT_EDGES = 8, 48.0, 230.0, 9.0, 15.0, 3.0, 22.0, 85.0, 3   # [D] (runs that fired began 240-275 m out [V])
DT = 0.5


def way(x, z, vx, vz, tx, tz, bnd=None, bank=0.0, kf=1.0):
    """-> (seconds to the break-off, distance at which the nose is on the target m, least distance to the border m) of the flown-on-paper way, or None
    when the plane circles round the target. kf: this plane type's measured turn rate / the reckoned one (turnlearn.kf, FH planes ~1.5)"""
    v = max(30.0, math.hypot(vx, vz)); h = math.atan2(vx, vz); wm = kf * 9.81 * math.tan(math.radians(FIT_BANK)) / v; w = max(-wm, min(wm, 9.81 * math.tan(math.radians(max(-70.0, min(70.0, bank)))) / v))
    t = 0.0; line = None; mn = 1e9
    while t < FIT_MAX_S:
        dx, dz = tx - x, tz - z; d = math.hypot(dx, dz)
        if d <= FIT_BREAK_M: return (t, line, mn, x, z, h, v) if line is not None else None
        e = (math.atan2(dx, dz) - h + math.pi) % (2.0 * math.pi) - math.pi
        if abs(e) <= math.radians(FIT_LINE_DEG): line = d if line is None else line
        else: line = None
        wt = max(-wm, min(wm, e / DT)); w += max(-wm * DT, min(wm * DT, wt - w))   # about a second from level to the full turn
        h += w * DT; x += math.sin(h) * v * DT; z += math.cos(h) * v * DT; t += DT
        if bnd is not None: mn = min(mn, bnd.dist(x, z))
    return None


def fits(x, z, vx, vz, tx, tz, bnd=None, bank=0.0, roll=40.0, kf=1.0):
    """-> seconds to the break-off when a gun run on (tx, tz) can be flown from here, else None"""
    q = way(x, z, vx, vz, tx, tz, bnd, bank, kf)
    if q is None or q[1] < FIT_LINE_M: return None
    if bnd is not None:
        t, _, mn, x1, z1, h1, v1 = q
        if mn < FIT_IN_M: return None
        o = [bnd.turn(x1, z1, math.sin(h1) * v1, math.cos(h1) * v1, 0.0, s, FIT_BANK, roll, lag=1.0, kf=kf, need=5.5 * v1) for s in (1, -1)]
        if not any(m >= 0.0 or s <= FIT_OUT_S for m, s in o): return None
    return q[0]


def pick(cands, r, bnd=None, kf=1.0):
    """cands: [(distance, ...)]; r: the plane's own report (x, z, vx, vz, bank) -> (index of the target reached first, how many were tried)"""
    best = None; n = 0
    for k in sorted(range(len(cands)), key=lambda q: cands[q][0])[:FIT_N]:
        pt = cands[k][-1]; n += 1; s = fits(r["x"], r["z"], r["vx"], r["vz"], pt[0], pt[2], bnd, r.get("bank") or 0.0, kf=kf)
        if s is not None and (best is None or s < best[0]): best = (s, k)
    return (None if best is None else best[1]), n
