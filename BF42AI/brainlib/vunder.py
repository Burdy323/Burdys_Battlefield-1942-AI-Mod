"""brainlib/vunder.py - s8t495 VUNDER: vehicles UNDER a bridge (switch vunder)

FACTS [V server round 17:46:49-17:49:13 FH Alpenfestung, Wespe bot0; Maps/<level>/vdeck.json 'spans', vnav.bin]: the vehicle map has one layer - the strip (1248-1255,1116-1159) is the
bridge's road (y 52.5) with closed cells along both sides; the gorge floor under it lies at 46.6-50 m. Stuck beside the bridge at (1264,1151) the Wespe's way-out search (escape.HullSearch)
took the nearest open ground, 10 m back - the ROAD cells, from below. Its next route followed the bridge along the gorge floor to where the ground climbs to the deck (1252,1122): 2 min,
6 VSTUCK, 11 searches, each ending on road cells under the deck again, until a Cromwell shot it.
RULES [D] (a hull is under a deck when its origin is UNDER_M or more below the road over it):
 (1) for a hull below the road's level the deck's cells are no open ground for a way out, and those with less than CLEAR_M between ground and deck are solid
 (2) a hull under a deck whose sides are closed on the map (no way out from there but the road) looks for a way out at once, no route is planned from there
 (3) under a deck the map lets it pass (a road under a bridge): the cells where the ground climbs to the deck are closed to its route
 (4) a bridge of this kind has mouths too: tankpos knew the ends of the 'decks' only and chose the firing position (1242.6,1153.1) beside this one's north end"""
import json, math
from . import switches as _sw
ON = _sw.flag("vunder", True)
UNDER_M, CLEAR_M, THICK_M, STEP_M, WAIT_S, AGAIN_S, SPAN_MIN_M = 1.5, 2.6, 0.6, 2.4, 0.6, 4.0, 15.0   # [D] CLEAR_M: a tank's height; THICK_M: road to underside


def load(vn, path):
    """vdeck.json's decks and dry spans -> vn.dky {(x, z) 1 m cell: road height}, vn.dkb = their boxes"""
    vn.dky = {}; vn.dkb = []; vn.dkm = []; vn._vu = {}
    if not ON: return 0
    try: j = json.load(open(path))
    except (OSError, ValueError): return 0
    for d in list(j.get("decks") or []) + list(j.get("spans") or []):
        c = {}
        for k, v in (d.get("cells") or {}).items(): a, b = k.split(","); c[(int(a), int(b))] = float(v[0])
        for k in d.get("body") or []: a, b = k.split(","); c.setdefault((int(a), int(b)), float(d.get("y") or 0.0))
        if not c: continue
        vn.dky.update(c); vn.dkb.append((min(a for a, _ in c), min(b for _, b in c), max(a for a, _ in c), max(b for _, b in c)))
    for d in j.get("spans") or []:   # (4)
        c = {tuple(int(q) for q in k.split(",")) for k in list(d.get("cells") or {}) + list(d.get("body") or [])}
        if not c: continue
        x0, z0, x1, z1 = min(a for a, _ in c), min(b for _, b in c), max(a for a, _ in c) + 1, max(b for _, b in c) + 1; w, h = x1 - x0, z1 - z0
        if max(w, h) < SPAN_MIN_M or max(w, h) < 1.8 * min(w, h) or len(c) < 0.7 * w * h: continue   # no road over it, or a slanting one (those are 'decks' as well)
        x, z = 0.5 * (x0 + x1), 0.5 * (z0 + z1); vn.dkm += [(x, float(z0)), (x, float(z1))] if h > w else [(float(x0), z), (float(x1), z)]
    return len(vn.dkb)


def over(vn, x, z, y):
    """the road height over a hull (origin y) that stands under a deck, else None"""
    q = getattr(vn, "dky", None)
    if not q or y is None: return None
    d = q.get((int(math.floor(x)), int(math.floor(z))))
    return d if d is not None and d - y >= UNDER_M else None


def mask(hs, vn, y, amph=False):
    """rule (1): marks the decks over this hull's level in a way-out search (escape.HullSearch: occ = solid, opn = open ground, 0.5 m cells); not for one that swims"""
    from .escape import W
    bx = getattr(vn, "dkb", None)
    if not ON or not bx or y is None or amph: return 0
    n = 0; R = W * 0.5
    for x0, z0, x1, z1 in bx:
        if x1 + 1 < hs.ox or x0 > hs.ox + R or z1 + 1 < hs.oz or z0 > hs.oz + R: continue
        for x in range(max(x0, int(hs.ox)), min(x1, int(hs.ox + R)) + 1):
            for z in range(max(z0, int(hs.oz)), min(z1, int(hs.oz + R)) + 1):
                d = vn.dky.get((x, z))
                if d is None or d - y < UNDER_M: continue
                g = vn.height(x + 0.5, z + 0.5); low = g is not None and d - THICK_M - g < CLEAR_M; n += 1
                i0, j0 = int(round((x - hs.ox) * 2)), int(round((z - hs.oz) * 2))
                for j in (j0, j0 + 1):
                    for i in (i0, i0 + 1):
                        if 0 <= i < W and 0 <= j < W:
                            b = 1 << (j * W + i); hs.opn &= ~b
                            if low: hs.occ |= b
    if n: hs.C.clear()
    return n


def _low(vn, k):
    """the deck cell k has no room for a vehicle on the ground under it"""
    x, z = vn.wp(k); d = vn.dky.get((int(math.floor(x)), int(math.floor(z))))
    if d is None: return False
    g = vn.height(x, z); return g is None or d - THICK_M - g < CLEAR_M


def closed(vn, x, z):
    """from the ground under the deck at (x, z): (True, None) = the map has no way out but the road; (False, cells) = it has one, cells = those where the ground climbs to the deck"""
    k0 = vn.k(x, z); q = vn._vu.get(k0)
    if q is not None: return q
    from .vnav import EDGE_DIRS
    dk = lambda k: tuple(int(math.floor(c)) for c in vn.wp(k)) in vn.dky
    low = set(); out = False; seen = {k0}; Q = [k0]; w = vn.w
    for k in Q:
        if len(Q) > 400: break
        for di, (ox, oz) in enumerate(EDGE_DIRS):
            a, b = k % w + ox, k // w + oz; n = b * w + a
            if not (0 <= a < w and 0 <= b < vn.h) or n in seen or vn.grid[n] or (vn.wall is not None and (vn.wall[k] >> di) & 1): continue
            if ox and oz and (vn.grid[(k // w) * w + a] or vn.grid[b * w + k % w]): continue
            if dk(n):
                seen.add(n)
                if _low(vn, n): low.add(n)
                else: Q.append(n)
            else:
                (x1, z1), (x2, z2) = vn.wp(k), vn.wp(n); h1, h2 = vn.height(x1, z1), vn.height(x2, z2); seen.add(n)
                if h1 is not None and h2 is not None and abs(h1 - h2) <= STEP_M: out = True
                else: low.add(n)
    q = vn._vu[k0] = (not out, None if not out else frozenset(low)); return q


def soften(vn, ex, x, z, y):
    """rule (3): the route search's cost with the climb to the deck closed, for a hull that starts under it"""
    if not ON or over(vn, x, z, y) is None: return ex
    shut, low = closed(vn, x, z)
    if shut or not low: return ex
    def f(k): return None if k in low else (ex(k) if ex else 0.0)
    return f


def tick(c, i, v, st, x, z, hull, now):
    """rule (2) -> True: a way out from under the deck is being looked for / driven (escape)"""
    d = over(c.vn, x, z, v.get("y")) if ON and c.vn is not None else None
    if d is None: st.pop("vu_t", None); return False
    if st.get("wayout") is not None or st.get("gvw") is not None or c.esc is None or c.water_mode(v): return False
    t = st.setdefault("vu_t", now)
    if now - t < WAIT_S or now - st.get("vu_try", -1e9) < AGAIN_S or not closed(c.vn, x, z)[0]: return False
    st["vu_try"] = now; c.ctx.inc("vunder_out")
    if not c.esc.leave(i, v, st, x, z, hull, now): return False
    if c.ctx.rn("vunder_out") <= 40: c.ctx.log(f"VUNDER bot{i} {v.get('name')} at ({x:.1f},{z:.1f}) y {v['y']:.1f}: under the bridge (road {d:.1f}), its sides closed on the map - a way out first")
    return True
