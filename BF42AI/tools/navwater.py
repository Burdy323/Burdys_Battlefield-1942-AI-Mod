"""v57 (USER 2026-11-02: "bots ... should sometimes swim as opposed to crossing bridges ... when they got in the water, they stopped and
drowned ... the pathing does not include water, but it should; make sure they get out of the water before they get damaged").
FACTS [game data]: the infantry search map is built with a water depth limit - AIpathFinding.con 'ai.addSearchMap Infantry1 0 1.5 30 1.0 ...'
= name / waterHeight / waterDepth / maxSlope / brush ... (Cassino; the file's own comment gives the field order): water deeper than 1.5 m is
BLOCKED in Infantry1Level0Map, so the walking map had no way through any river - a bot that ended up in deep water stood in a blocked cell
with no open cell near it (nav.open_k) and no route out. Water level = Init/Terrain.con GeometryTemplate.waterLevel (Cassino 72); terrain
height = Heightmap.raw (u16, row = z, height = raw * yScale / 256, cell = worldSize / side; vnavgen / REFERENCE 7.4). Soldiers:
CommonSoldierData.inc DamageFromWater 1, WaterDamageDelay 90, hpLostWhileDamageFromWater 1 (in the water longer than 90 s -> 1 hp per s [U unit]).
THIS TOOL: a cell that the infantry map blocks AND whose terrain lies more than WATER_MARGIN_M below the water level is DEEP WATER - it is
opened in the walking map, marked in meta['water'] (zlib + base64 bits), and every step INTO it costs SWIM_MULT x a walking step [D], so a
route swims only when that is clearly shorter than walking round (a bridge far away). The walking-cost fields are rebuilt (tools/navlearn.py
model: 10/14 per step, +20 / +8 next to blocked cells, no corner cutting, building links kept); the metric fields are kept as they were.
tools/bldlinks.py and tools/navlearn.py keep the swim cost when they rebuild fields. The brain keeps swimmers alive (brainlib/hazards.py).
usage: python navwater.py <nav file (updated in place)> <level archive> [<patch archive> ...]"""
import sys, os, json, struct, zlib, base64, heapq, array
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
#WATER_VER = 2         # v58d: + meta['wet'] (every cell, open or not, whose terrain lies more than WET_M under the water level)
WET_M = 0.2            # [D] v58d: s7t25 FACT (bilinear heightmap): stuck swimmers sat 1.0-1.6 m deep, aimed at 'land' cells 0.26-0.66 m under water
SWIM_MULT = 3          # [D] cost of a step into deep water = 3 walking steps
WATER_MARGIN_M = 1.0   # [D] terrain this far under the water level in a blocked cell = deep water (the map blocks deeper than waterDepth 1.5)
# s8t366 WADE COST (USER 2026-12-07 'Yes, fix it here' - the s8t365 root cause: 'the Wake nav walks wet cells at swim depth along the lagoon bank').
# FACTS [V scratchpad t363 depth.py, Wake nav + vnav, water level 95.0]: the game's infantry map blocks only water deeper than waterDepth 1.5 m, so the
# open walking map holds 25,600 wet cells 0.2-1.5 m deep at plain walking cost (1.0-1.5 m: 14,900); bot60's route to ALLIES_north_village waded ~70 m
# at 1.0-1.28 m (cells (1296.5,884.5)-(1296.5,903.5)), the swim line is ~1.32 m (root 0.97 m over the ground + nav.SWIM_Y_M 0.35, crew.PAX_WADE_M note),
# and one step aside (1293.9,886.8) is 1.44 m: he swam 75 s. RULE [D]: an open, non-swim cell deeper than WADE_FROM_M costs extra per step into it,
# rising linearly to WADE_PEN (= a swim step: 10 x (SWIM_MULT - 1)) at WADE_FULL_M (0.22 m short of the swim line - heightmap error, a slip aside)
# and staying there below it - routes take dry ground or the shallow line of a ford when one is near, and still cross where there is no other way
# (the metric fields, the 'water' mask and every swim / ride rule are unchanged). meta['wade'] = per-cell extra cost (0.1 m units, bytes), added to
# the wall penalty by every field builder (fields here / navslope, tools/bldlinks.py, tools/navlearn.py, brainlib/nav.py _pen). Switch 'wadecost'
# (0 = no 'wade' layer written, fields as before; the brain ignores a written one).
WATER_VER = 3          # s8t366: + meta['wade'] (WADE COST)
WADE_FROM_M, WADE_FULL_M, WADE_PEN = 0.8, 1.1, 10 * (SWIM_MULT - 1)
def _wade_on():
    try:
        sys.path.insert(0, os.path.dirname(HERE)); from brainlib import switches as _sw
        return _sw.flag("wadecost", True)
    except Exception: return True

def enc(mask): return base64.b64encode(zlib.compress(bytes(mask), 9)).decode()
def dec(s, sz):
    try: b = zlib.decompress(base64.b64decode(s)); return bytearray(b) if len(b) == sz else None
    except Exception: return None
def mask_of(meta):
    w = meta.get("water"); return dec(w, meta["w"] * meta["h"]) if w else None
def wade_of(meta):
    """s8t366: the per-cell wading cost (WADE COST) of a nav meta, None when it has none"""
    w = meta.get("wade"); return dec(w, meta["w"] * meta["h"]) if w else None
def deck_cells(meta, folder):
    """s8t366 review: cell indices of the bridge / pier decks over water (deck_rim.json 'deck', tools/deckrim.py) - no wading cost there (the deck is
    above the water; FACT [V review]: Market_Garden 2280, Anzio 1096, Wake 231 deck cells had the full cost). Read from folder, else, for a mapwork
    folder, from the level's Maps folder; none -> empty set. [U] low decks deckrim does not list keep the cost."""
    folder = os.path.abspath(folder); cands = [os.path.join(folder, "deck_rim.json")]
    par = os.path.dirname(folder)
    if os.path.basename(par).lower() == "mapwork": cands.append(os.path.join(os.path.dirname(par), "Maps", os.path.basename(folder), "deck_rim.json"))
    w, h, x0, z0 = meta["w"], meta["h"], meta["x0"], meta["z0"]
    for p in cands:
        try: dj = json.load(open(p))
        except (OSError, ValueError): continue
        out = set()
        for key in (dj.get("deck") or {}):
            try: xx, zz = (int(v) for v in key.split(","))
            except ValueError: continue
            if 0 <= xx - x0 < w and 0 <= zz - z0 < h: out.add((zz - z0) * w + (xx - x0))
        return out
    return set()

def level_water(archives):
    """-> dict(ws, ys, wl, depth, hm) from the level's archives (base + patches; later override)"""
    import gamefs
    ents = {}
    for f in archives:
        ents.update(gamefs.read_some(f, lambda n: n.endswith(("/init/terrain.con", "/aipathfinding.con", "/heightmap.raw"))))
    get = lambda suf: next((b for n, b in ents.items() if n.endswith(suf)), None)
    out = {"ws": None, "ys": None, "wl": None, "depth": None, "hm": get("/heightmap.raw")}
    for line in (get("/init/terrain.con") or b"").decode("latin1").splitlines():
        p = line.split()
        if len(p) >= 2:
            k = p[0].lower()
            if k == "geometrytemplate.worldsize": out["ws"] = float(p[1])
            elif k == "geometrytemplate.yscale": out["ys"] = float(p[1])
            elif k == "geometrytemplate.waterlevel": out["wl"] = float(p[1])
    for line in (get("/aipathfinding.con") or b"").decode("latin1").splitlines():
        p = line.split()
        if len(p) >= 4 and p[0].lower() == "ai.addsearchmap" and p[1].lower().startswith("infantry"):
            try: out["depth"] = float(p[3])
            except ValueError: pass
    return out

def deep_water(meta, grid, lw, any_cell=False, margin=WATER_MARGIN_M):
    """mask (bytearray) of blocked cells under the water level - WATER_MARGIN_M; v58d any_cell: every cell (open or blocked) under it -
    s7t25 FACT: open walking-map cells under the Cassino bridge lie 2.4-2.8 m under the water level (the deck is walkable in the 2D map), and
    swimmers sent to them as 'land' never got out"""
    w, h, x0, z0 = meta["w"], meta["h"], meta["x0"], meta["z0"]; sz = w * h; m = bytearray(sz)
    hm, ws, ys, wl = lw.get("hm"), lw.get("ws"), lw.get("ys"), lw.get("wl")
    if not hm or not ws or not ys or wl is None: return m
    nh = int(round((len(hm) // 2) ** 0.5)); H = array.array("H"); H.frombytes(hm[:2 * nh * nh])
    if sys.byteorder != "little": H.byteswap()
    cell = ws / nh; k = ys / 256.0; lim = wl - margin
    def height(x, z):
        u, v = x / cell, z / cell; i0, j0 = max(0, min(nh - 1, int(u))), max(0, min(nh - 1, int(v))); i1, j1 = min(nh - 1, i0 + 1), min(nh - 1, j0 + 1)
        fu, fv = max(0.0, min(1.0, u - i0)), max(0.0, min(1.0, v - j0))
        return k * (H[j0 * nh + i0] * (1 - fu) * (1 - fv) + H[j0 * nh + i1] * fu * (1 - fv) + H[j1 * nh + i0] * (1 - fu) * fv + H[j1 * nh + i1] * fu * fv)
    for gz in range(h):
        for gx in range(w):
            q = gz * w + gx
            if (any_cell or grid[q]) and height(x0 + gx + 0.5, z0 + gz + 0.5) < lim: m[q] = 1
    return m

def wade_cost(meta, grid, lw, water, deck=()):
    """s8t366 WADE COST: per-cell extra walking cost (bytes, 0.1 m units) of open, non-swim cells by water depth (deep_water's height model);
    deck cells (deck_cells) none"""
    w, h, x0, z0 = meta["w"], meta["h"], meta["x0"], meta["z0"]; m = bytearray(w * h)
    hm, ws, ys, wl = lw.get("hm"), lw.get("ws"), lw.get("ys"), lw.get("wl")
    if not hm or not ws or not ys or wl is None: return m
    nh = int(round((len(hm) // 2) ** 0.5)); H = array.array("H"); H.frombytes(hm[:2 * nh * nh])
    if sys.byteorder != "little": H.byteswap()
    cell = ws / nh; k = ys / 256.0; top = wl - WADE_FROM_M
    for gz in range(h):
        for gx in range(w):
            q = gz * w + gx
            if grid[q] or (water is not None and water[q]) or q in deck: continue
            x, z = x0 + gx + 0.5, z0 + gz + 0.5
            u, v = x / cell, z / cell; i0, j0 = max(0, min(nh - 1, int(u))), max(0, min(nh - 1, int(v))); i1, j1 = min(nh - 1, i0 + 1), min(nh - 1, j0 + 1)
            fu, fv = max(0.0, min(1.0, u - i0)), max(0.0, min(1.0, v - j0))
            y = k * (H[j0 * nh + i0] * (1 - fu) * (1 - fv) + H[j0 * nh + i1] * fu * (1 - fv) + H[j1 * nh + i0] * (1 - fu) * fv + H[j1 * nh + i1] * fu * fv)
            if y >= top: continue
            m[q] = max(1, min(WADE_PEN, int(round(WADE_PEN * (top - y) / (WADE_FULL_M - WADE_FROM_M)))))
    return m

def fields(meta, grid, water):
    """walking-cost fields (tools/navlearn.py model) with the swim cost; -> list of bytes per CP in meta['order']"""
    w, hh, X0, Z0 = meta["w"], meta["h"], meta["x0"], meta["z0"]; sz = w * hh
    near = bytearray(sz)
    for z in range(hh):
        for x in range(w):
            if grid[z * w + x]: continue
            for r in (1, 2):
                if any(not (0 <= x + ox < w and 0 <= z + oz < hh) or grid[(z + oz) * w + x + ox]
                       for oz in range(-r, r + 1) for ox in range(-r, r + 1) if max(abs(ox), abs(oz)) == r): near[z * w + x] = r; break
    PEN = {0: 0, 1: 20, 2: 8}; out = []; adj = {}
    WD = wade_of(meta) or bytes(sz)   # s8t366 WADE COST (meta['wade'], none = 0 everywhere)
    for l in meta.get("links", []): adj.setdefault(l[0], []).append((l[1], l[2])); adj.setdefault(l[1], []).append((l[0], l[2]))
    for name in meta["order"]:
        cx, cz, rad = meta["cps"][name]; d = array.array("I", [0xFFFFFFFF]) * sz; pq = []
        for z in range(int(cz - 4), int(cz + 5)):
            for x in range(int(cx - 4), int(cx + 5)):
                gx, gz = x - X0, z - Z0
                if 0 <= gx < w and 0 <= gz < hh and not grid[gz * w + gx] and (x - cx) ** 2 + (z - cz) ** 2 <= 16: d[gz * w + gx] = 0; pq.append((0, gz * w + gx))
        heapq.heapify(pq)
        while pq:
            dd, k = heapq.heappop(pq)
            if dd > d[k]: continue
            gx, gz = k % w, k // w
            for ox, oz, cst in ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14)):
                a, b = gx + ox, gz + oz
                if not (0 <= a < w and 0 <= b < hh): continue
                nn = b * w + a
                if grid[nn] or (ox and oz and (grid[gz * w + a] or grid[b * w + gx])): continue
                nd = dd + (cst * SWIM_MULT if water is not None and water[nn] else cst + PEN[near[nn]] + WD[nn])
                if nd < d[nn]: d[nn] = nd; heapq.heappush(pq, (nd, nn))
            for nn, c in adj.get(k, ()):
                if grid[nn]: continue
                if dd + c < d[nn]: d[nn] = dd + c; heapq.heappush(pq, (dd + c, nn))
        out.append(array.array("H", [65535 if v == 0xFFFFFFFF else min(v, 65534) for v in d]).tobytes())
    return out

def patch(path, archives):
    data = open(path, "rb").read(); n = struct.unpack_from("<I", data, 0)[0]; meta = json.loads(data[4:4 + n]); p = 4 + n
    w, hh = meta["w"], meta["h"]; sz = w * hh; grid = bytearray(data[p:p + sz]); p += sz
    p += 2 * sz * len(meta["order"]); metric = data[p:p + 2 * sz * len(meta.get("dist_order", []))]
    old = mask_of(meta)
    if old is not None:   # a file already patched: close the old water first (the infantry map's own state)
        for q in range(sz):
            if old[q]: grid[q] = 1
    lw = level_water(archives); m = deep_water(meta, grid, lw); nwat = sum(m)
    for q in range(sz):
        if m[q]: grid[q] = 0
    nwade = 0
    if _wade_on():   # s8t366 WADE COST before the fields are made
        wd = wade_cost(meta, grid, lw, m, deck_cells(meta, os.path.dirname(os.path.abspath(path)))); nwade = sum(1 for v in wd if v); meta["wade"] = enc(wd)
    else: meta.pop("wade", None)
    out = fields(meta, grid, m)
    dm = deep_water(meta, grid, lw, any_cell=True, margin=WET_M)   # v58d
    meta["water"] = enc(m); meta["water_ver"] = WATER_VER; meta["wet"] = enc(dm); meta.pop("deep", None)
    meta["water_info"] = {"level": lw.get("wl"), "inf_depth": lw.get("depth"), "cells": nwat, "swim_mult": SWIM_MULT, "margin": WATER_MARGIN_M, "wet_cells": sum(dm), "wet_m": WET_M,
                          "wade_cells": nwade, "wade_from_m": WADE_FROM_M, "wade_full_m": WADE_FULL_M, "wade_pen": WADE_PEN if nwade else 0}
    hdr = json.dumps(meta).encode(); tmp = path + ".wtmp"
    with open(tmp, "wb") as f:
        f.write(struct.pack("<I", len(hdr))); f.write(hdr); f.write(bytes(grid))
        for o in out: f.write(o)
        f.write(metric)
    os.replace(tmp, path)
    print(f"{nwat} deep-water cells opened (water level {lw.get('wl')}, infantry map depth {lw.get('depth')}), {nwade} wading cells cost more -> {path}")
    return nwat

if __name__ == "__main__":
    patch(sys.argv[1], sys.argv[2:])
