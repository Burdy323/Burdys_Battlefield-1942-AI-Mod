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
import navio   # s8t501: walking maps, packed or not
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
    import fastgrid as fg
    w, h = meta["w"], meta["h"]
    if not lw.get("hm") or not lw.get("ws") or not lw.get("ys") or lw.get("wl") is None: return bytearray(w * h)
    Y = fg.height_grid(*fg.heightmap(lw), *fg.centres(meta)); m = Y < lw["wl"] - margin
    if not any_cell: m &= fg.arr(grid, w, h) != 0
    return bytearray(m.astype("u1").tobytes())

def wade_cost(meta, grid, lw, water, deck=()):
    """s8t366 WADE COST: per-cell extra walking cost (bytes, 0.1 m units) of open, non-swim cells by water depth (deep_water's height model);
    deck cells (deck_cells) none"""
    import fastgrid as fg, numpy as np
    w, h = meta["w"], meta["h"]
    if not lw.get("hm") or not lw.get("ws") or not lw.get("ys") or lw.get("wl") is None: return bytearray(w * h)
    top = lw["wl"] - WADE_FROM_M; Y = fg.height_grid(*fg.heightmap(lw), *fg.centres(meta)); on = (fg.arr(grid, w, h) == 0) & (Y < top)
    if water is not None: on &= fg.arr(water, w, h) == 0
    for q in deck:
        if 0 <= q < w * h: on[q // w, q % w] = False
    v = np.maximum(1, np.minimum(WADE_PEN, np.rint(WADE_PEN * (top - Y) / (WADE_FULL_M - WADE_FROM_M)))); return bytearray(np.where(on, v, 0).astype("u1").tobytes())

def fields(meta, grid, water):
    """walking-cost fields (tools/navlearn.py model) with the swim cost; -> list of bytes per CP in meta['order']"""
    import fastgrid as fg
    return fg.cost_fields(meta, grid, water, wade_of(meta), [l[:3] for l in meta.get("links", [])], SWIM_MULT, {0: 0, 1: 20, 2: 8})   # s8t366 WADE COST: meta['wade']

def patch(path, archives):
    data = navio.read(path); n = struct.unpack_from("<I", data, 0)[0]; meta = json.loads(data[4:4 + n]); p = 4 + n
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
    with navio.create(tmp) as f:
        f.write(struct.pack("<I", len(hdr))); f.write(hdr); f.write(bytes(grid))
        for o in out: f.write(o)
        f.write(metric)
    os.replace(tmp, path)
    print(f"{nwat} deep-water cells opened (water level {lw.get('wl')}, infantry map depth {lw.get('depth')}), {nwade} wading cells cost more -> {path}")
    return nwat

if __name__ == "__main__":
    patch(sys.argv[1], sys.argv[2:])
