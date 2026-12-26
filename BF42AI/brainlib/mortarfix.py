"""s8t500 MORTARFIX - a mortar corrects its range and bearing from where its own shells came down.

FACTS [V Broodseinde server round 2026-12-22 14:15-14:27: BF1918's FlyingPig, silent until then (GUNFEED), fired 113 shells of 30 m blast at groups up
to 430 m off, the gun on its solved aim at every shot, and hit nobody; the trench mortar 11 shells, nobody]. The aim is solved on a parabola in the vacuum
(speed and gravity from the data). Their shells are bodies of 20 kg with 'drag 1.0' and a wing. Nobody saw it: rounds.py forgot a round after 6 s,
such a shell flies 13 s - no impact of a mortar was ever matched.
NOW: gunner.py notes each ordered shot (mortar_watch), rounds.py matches launch and impact (MORTARIMP lines), and after MIN_N shells of a weapon its
median range ratio (what it flew / what the same launch flies without drag) and side drift (deg) go into the next solutions; the gun holds its aim for
HOLD_S after the trigger. FIRST ROUND [V 14:44-14:46]: aimed 550 / 534 / 426 m off, landed 234 / 223 / 164 m short; corrected: 46 short, 18 and 19 m long. Nothing measured = as before; a gun that lands
where it aims keeps ratio 1. The samples hold per weapon, for both teams. SECOND [V bs506]: after the first 3 shells (161 / 175 / 188 m short) the next ones landed 3-14 m long, 5-10 m right, but every round began with
3 such shells: the ratio belongs to the weapon, so the samples are kept in mortar_learned.json (the last KEEP_N per weapon; new shells push the old ones out). Switch mortarfix. tests/test_mortarimp.py.
s8t502 LAUNCH ANGLE [V Amiens server round 2026-12-22 22:04, 17 shells]: Frz155er shells leave 0.6-0.7 deg steeper than ordered, Werfer16's 1.6-1.8 deg (as every artillery gun of the crews, s8t500 ARTYAIM); the range ratio is
right (0.99 / 0.95, it is taken against the launch), yet the French gun's shells came down 43-46 m long of 350-400 m, twice its blast. launch_sample / launch_fix: launch minus order per weapon, the median goes off the order.
MUZZLE [V second round 22:12, angle corrected]: still 19-32 m long: the solution began at the gun's origin, the shells leave ~1.8 m higher and ~4 m further on, and on a 9 deg arc a metre of height is 7 m of range. The same samples keep the rise and the way ahead.
"""
import json, math, os, time
from . import switches as _sw

MORTARFIX_ON = _sw.flag("mortarfix", True)
MIN_N, KEEP_N, K_MIN, K_MAX, YAW_MAX = 3, 15, 0.4, 1.6, 12.0   # [D]
HOLD_S = 1.6          # the aim stays this long after the trigger: BF1918's mortars fire 1.0-1.25 s later (firedelay); [V 14:45:37] trigger, new target, the barrel 10 deg round and 6 deg up, then the shell left
EL_MAX = 4.0          # deg: a launch farther than this from its order was a barrel still moving
RISE_MAX, FWD_MIN, FWD_MAX = 5.0, -3.0, 14.0   # m: a muzzle farther than this from its gun is another gun's
NEAR_F = 0.3          # a shell that came down in the first 30 % of its way hit something beside the gun
# s8t502 ONE GRAVITY FOR ARCS [V Amiens server round 22:37-22:47, 49 French shells]: 44 landed 9 m (median) from their point, the last five 13-80 m short: the solution took the round's 'world g' (vehicles.rocket_g, the median of the last 15 rockets of
# ALL weapons), which had slid from 14.2 to 12.8 - 10 % of range. The gun's own flights say 9.42 / 9.42 / 9.43 m/s^2 in three rounds (127 shells, quartiles within 0.5 %) = 13.47 x its gravityModifier 0.7. An arc is solved with this constant;
# what a weapon's shells do differently is its range ratio, and that ratio now always means the same gravity.
G_WORLD_ARC = 13.47


def arc_g(gm, now_g):
    """the gravity an arc is solved with: gm = the shell's gravityModifier, now_g = the round's world g of the moment (used with the switch off)"""
    return (G_WORLD_ARC if MORTARFIX_ON else now_g) * gm


def vacuum_range(vel, dy, g):
    """how far a shell of this launch velocity flies without drag until it is dy above its start (on the way down)"""
    vh = math.hypot(vel[0], vel[2]); q = vel[1] * vel[1] - 2.0 * g * dy
    return vh * (vel[1] + math.sqrt(max(0.0, q))) / g


PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mortar_learned.json"); SAVE_S = 20.0


def table(ctx):
    """{weapon: [(range ratio, drift)]} of this run, begun with what earlier rounds measured"""
    T = ctx.__dict__.get("mortar_fix")
    if T is None:
        T = ctx.mortar_fix = {}
        try:
            for k, v in (json.load(open(PATH, encoding="utf-8")).get("types") or {}).items():
                L = [(float(a), float(b)) for a, b in v][-KEEP_N:]
                if L and all(K_MIN / 2 <= a <= 2 * K_MAX and abs(b) <= YAW_MAX for a, b in L): T[str(k)] = L
        except (OSError, ValueError, TypeError, AttributeError): pass
    return T


def _ok(de, rise, fwd): return abs(de) <= EL_MAX and abs(rise) <= RISE_MAX and FWD_MIN <= fwd <= FWD_MAX


def launch_table(ctx):
    """{weapon: [(launch minus ordered elevation in deg, muzzle over the gun's origin, muzzle ahead of it in m)]}, kept in the same file"""
    T = ctx.__dict__.get("mortar_launch")
    if T is None:
        T = ctx.mortar_launch = {}
        try:
            for k, v in (json.load(open(PATH, encoding="utf-8")).get("launch") or {}).items():
                L = [(float(a), float(b), float(c)) for a, b, c in v][-KEEP_N:]
                if L and all(_ok(*q) for q in L): T[str(k)] = L
        except (OSError, ValueError, TypeError, AttributeError): pass
    return T


def launch_sample(ctx, name, ordered, launched, org, pos, vel):
    """one shell left pos with vel, `launched` deg up, for an order of `ordered` deg solved from org -> kept?"""
    h = math.hypot(vel[0], vel[2]) or 1.0; q = (launched - ordered, pos[1] - org[1], ((pos[0] - org[0]) * vel[0] + (pos[2] - org[2]) * vel[2]) / h)
    if not _ok(*q): return False
    L = launch_table(ctx).setdefault(name, []); L.append(q); del L[:-KEEP_N]; return True


def launch_fix(ctx, name):
    """-> (deg the shells leave steeper than ordered, m the muzzle is over the gun's origin, m ahead of it); (0, 0, 0) until MIN_N were seen"""
    L = launch_table(ctx).get(name) if MORTARFIX_ON else None
    return tuple(sorted(q[k] for q in L)[len(L) // 2] for k in range(3)) if L and len(L) >= MIN_N else (0.0, 0.0, 0.0)


def arc_fn(ctx, name, v, el, g):
    """s8t508 ARCLAUNCH: x m from the gun's origin -> the shell's height over it, for a barrel ordered to el (rad): what fix() and launch_fix() measured of the type, as gunner._indirect_target solves it"""
    mk, _ = fix(ctx, name); eo, up, on = launch_fix(ctx, name); e = el + math.radians(eo); te, c2 = math.tan(e), math.cos(e) ** 2
    def y(x): q = max(0.0, x - on) / mk; return up + q * te - g * q * q / (2.0 * v * v * c2)
    return y


def save(ctx, now=None):
    now = time.time() if now is None else now
    if now - ctx.__dict__.get("mortar_save_t", -1e9) < SAVE_S: return False
    ctx.mortar_save_t = now
    try:
        with open(PATH + ".tmp", "w", encoding="utf-8", newline="\n") as f: json.dump({"v": 1, "types": {k: [[round(a, 4), round(b, 2)] for a, b in v] for k, v in sorted(table(ctx).items())}, "launch": {k: [[round(a, 2) for a in q] for q in v] for k, v in sorted(launch_table(ctx).items())}}, f)
        os.replace(PATH + ".tmp", PATH); return True
    except OSError: return False


def sample(ctx, name, vel, way, g):
    """vel = the launch as measured, way = (dx, dy, dz) from launch to impact -> kept? (against the launch itself, not the order: a gun still turning is no drag)"""
    want = vacuum_range(vel, way[1], g); flown = math.hypot(way[0], way[2])
    if want < 1.0 or flown < NEAR_F * want: return False
    off = (math.degrees(math.atan2(way[0], way[2]) - math.atan2(vel[0], vel[2])) + 180.0) % 360.0 - 180.0
    if abs(off) > YAW_MAX: return False   # not this shell's impact
    L = table(ctx).setdefault(name, []); L.append((flown / want, off)); del L[:-KEEP_N]
    if MORTARFIX_ON: save(ctx)
    return True


def fix(ctx, name):
    """-> (range ratio, drift in deg to the right); (1, 0) until MIN_N shells were seen"""
    L = table(ctx).get(name) if MORTARFIX_ON else None
    if not L or len(L) < MIN_N: return 1.0, 0.0
    med = lambda v: sorted(v)[len(v) // 2]
    return max(K_MIN, min(K_MAX, med([a for a, _ in L]))), max(-YAW_MAX, min(YAW_MAX, med([b for _, b in L])))
