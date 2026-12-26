"""v58o (USER 2026-11-02 handoff s7: if the climb test shows bots climb 30-40 deg, open those slopes in the walking map automatically for every
map). FACTS s7t37 (v58n climb test, Cassino; heightmap slope = bilinear Heightmap.raw, central difference over +-1 m, yScale checked against
the bots' own heights: 0.604 vs Terrain.con 0.6, residual -0.8..+0.3 m):
  - bots walked at 3.0-3.8 m/s up slopes of 35.6 / 37.3 / 37.5 / 37.8 deg (uphill toward the target); seg 0 / 1 reached the end over cells of
    36-39 deg (magnitude);
  - stalls (< 0.5 m/s, then stopped): 40.4 deg (seg 4), 42.5-45 deg (seg 2); seg 3 crawled 0.2-0.8 m/s on 34-40 deg [cause not separated];
  - the game's infantry map (AIpathFinding.con 'ai.addSearchMap Infantry1 0 1.5 30 ...' = maxSlope 30 on Cassino) blocks 98-99.7 % of dry
    cells steeper than 30 deg; 43 % of dry 0-10 deg cells are blocked too (objects, buildings, edges) -> a low-slope blocked cell is NOT a
    slope block and stays blocked.
RULE [D]: a dry cell (not in meta['wet']) that the walking map blocks, whose slope lies between the map's own infantry maxSlope and
OPEN_MAX_DEG, and that does not touch (8 neighbours) a blocked cell flatter than OBJ_EDGE_DEG (= the edge of an object / building footprint
that runs into the slope), is opened. Learned cells (learned_blocks.json >= 2 events) stay blocked. Objects on open slopes that the infantry
map blocked for both reasons cannot be told apart here: the learning layer (brainlib/navauto.py, NAVLEARN) blocks them after 2 stuck events.
meta['slope'] = mask of the opened cells (zlib + base64), meta['slope_ver'], meta['slope_info']; a re-patch closes the old mask first.
Walking-cost fields are rebuilt with tools/navwater.fields (swim cost + building links kept) and the metric fields are rebuilt too (10 / 14
per step, no corner cutting, no links, deep water excluded = buildnav3 + navwater state), so walking distances count the new ground.
v3 (USER s8t25: 'I never saw a single Allied/Axis bot go up or down the slopes to the left and right of the road between the first and second
axis point, despite being able to run up said slopes'). FACTS s8t26 (v59v round-trip climb test on those slopes, CLIMB lines): DOWN reached on
all 5 lines (max 35 / 39 / 42 / 44 / 52 deg); UP: 4.0-4.1 m/s over 38-40 deg cells, 3.0-3.4 m/s over 35-41 deg (reached), 0.6-0.8 m/s and then
stalled over 43-47 deg (52-deg line), 2.1 -> 0.8 m/s over 46-49 deg. s7t37: one stall at 40.4 deg (cause not separated) -> OPEN_MAX_DEG 40.
FACTS s8t25 (Cassino nav file + heightmap): the game's infantry map has ONE connected open area (122,547 cells); 86,882 of its 97,787 blocked
cells flatter than 25 deg lie in 15 blobs of >= 500 cells that touch open ground with 0-1.7 % of their cells (object / building blobs: 33-45 %),
with 0-2 static objects inside -> ground the game's generator never reached from ai.setMapSpawnPoints within its maxSlope (behind steep bands),
not object footprints. v3 RULE [D]: a blocked dry flat cell (< maxSlope) of an AREA blob (>= AREA_MIN cells, touching cells / size <
AREA_TOUCH), not within OBJ_R of a static object (StaticObjects.con), inside the combat area
(game.setActiveCombatArea, COMBAT_MARGIN_M in), is a candidate too;
the OBJ_EDGE test (steep cell next to a flat blocked cell) only counts flat blocked cells outside area blobs. Then the v2 connectivity flood.
SHORELAND (s8t437, USER XP2 Essen 2026-12-13: 'all the allied bots sat idle at the main spawn' / 'bots can swim (It's a narrow river)'). FACTS [V Essen
level files + nav file + bf42brain.log 02:06]: the game's infantry map was made from ONE start point (495, 857) on the city's island; the whole bank of
the Allied main base (1255, 870) across the river is blocked. The area rule took it as a candidate (703327 cells), navwater had opened the river
(deeper than 1 m) - but the strip between them, 0.2 to 1 m under water, is neither: too shallow to swim, too wet for this tool. So the bank was not
connected and shut again: 'OBJNONE ... no objective reachable' for every Allied bot, LVT4 / C47 / AW52 boardings 'no path'. Banks of at most 40 deg lie at
(668, 900) and (622, 811). RULE [D]: an area that holds a PLAYED point (a control point or a soldier spawn of any mode whose own cell is blocked) also
opens the shallow cells (wet, not deep, at most OPEN_MAX_DEG steep) joined to it, at most SHORE_STRIP steps from its dry cells. The objects on it come
from the game's amphibious map where that covers the ground (AMPH_BRUSH_M = 4 m round every object [V 49-cell holes of single trees, mesh outlines
+ 4 m]): its closed holes, shrunk to INF_BRUSH_M (the infantry map's own brush) round the object, stay shut.
usage: python navslope.py <nav file (updated in place)> <level archive> [<patch archive> ...]"""
import sys, os, json, struct, heapq, array, math
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import navwater
import navio   # s8t501: walking maps, packed or not
SLOPE_VER = 5   # v5: areas whose boundary with open ground is flat (< BOUND_FLAT_DEG median: fences / walls) keep the v3 ring (s8t29 Stalingrad); v4: no touching-ring exclusion + building links in the metric fields (s8t28); v3: unreached flat areas behind walkable slopes (s8t26); 40 deg; v2: v58r: only cells connected to the walking map's existing open ground (v1 left 14256 of 23152 opened Cassino cells in isolated pockets)
OPEN_MAX_DEG = 40.0     # [D] s8t26: up 3.0-4.1 m/s to 40-41 deg, stalls from 43 deg; s7t37 one stall at 40.4 (v2: 36)
OBJ_EDGE_DEG = 25.0     # [D] s7t37: dry blocked cells 20-25 deg are 62 % blocked, 30-32 deg 98 % -> flatter blocked neighbours = footprints
MAXSLOPE_DEFAULT = 30.0 # Cassino value; used when the level has no Infantry search map line
DD = 1.0                # m, central difference step
AREA_MIN, AREA_TOUCH, OBJ_R, COMBAT_MARGIN_M = 500, 0.05, 4.0, 10.0
SHORE_STRIP, AMPH_BRUSH_M, INF_BRUSH_M = 12, 4, 1   # s8t437 SHORELAND (docstring)
BOUND_FLAT_DEG = 8.0   # [D] v5: median slope of an area's cells touching open ground; s8t29: Cassino areas 14.4-25.7, Stalingrad's fenced block 1.9   # [D] v3: s8t25 blob distribution (areas touch <= 1.7 %, objects 33-45 %); object disc radius (m)

def level_info(archives):
    """navwater.level_water + the infantry maxSlope (ai.addSearchMap name waterHeight waterDepth maxSlope ...)"""
    import gamefs
    lw = navwater.level_water(archives); ms = None; ents = {}
    for f in archives: ents.update(gamefs.read_some(f, lambda n: n.endswith("/aipathfinding.con")))
    for b in ents.values():
        for line in b.decode("latin1").splitlines():
            p = line.split()
            if len(p) >= 5 and p[0].lower() == "ai.addsearchmap" and p[1].lower().startswith("infantry"):
                try: ms = float(p[4])
                except ValueError: pass
    lw["maxslope"] = ms
    objs = []   # v3: static object positions (x, z)
    so = {}
    for f in archives: so.update(gamefs.read_some(f, lambda n: n.endswith("/staticobjects.con")))
    for b in so.values():
        for line in b.decode("latin1").splitlines():
            p = line.split()
            if len(p) >= 2 and p[0].lower() == "object.absoluteposition":
                try: v = [float(t) for t in p[1].split("/")[:3]]; objs.append((v[0], v[2]))
                except (ValueError, IndexError): pass
    lw["objs"] = objs
    import ghostobj
    lw["played"], lw["amph"] = (played_points(archives), amph_holes(archives)) if ghostobj.shore_on() else (None, None)   # s8t437 SHORELAND
    ca = None   # v3: game.setActiveCombatArea a b c d (Init.con) - read as (min x, min z, max x, max z) AND as (x, z, width, depth); the overlap of
    ini = {}    # both readings is kept (Cassino '128 128 896 896': world 1024 -> 128..896 either way within the world)
    for f in archives: ini.update(gamefs.read_some(f, lambda n: n.endswith("/init.con")))
    for b in ini.values():
        for line in b.decode("latin1").splitlines():
            p = line.split()
            if len(p) >= 5 and p[0].lower() == "game.setactivecombatarea":
                try: a, c, d, e = (float(t) for t in p[1:5]); ca = (a, c, min(d, a + d), min(e, c + e))
                except ValueError: pass
    lw["combat"] = ca; return lw

def played_points(archives):
    """s8t437: (x, z) of the soldier spawns of every mode of the level (SoldierSpawns.con); the control points are in the nav file"""
    import gamefs
    out = []; ents = {}
    for f in archives: ents.update(gamefs.read_some(f, lambda n: n.endswith("/soldierspawns.con")))
    for b in ents.values():
        for line in b.decode("latin1").splitlines():
            p = line.split()
            if len(p) >= 2 and p[0].lower() == "object.absoluteposition":
                try: v = [float(t) for t in p[1].split("/")[:3]]; out.append((v[0], v[2]))
                except (ValueError, IndexError): pass
    return out

def amph_holes(archives):
    """s8t437: the game's amphibious path map (level archives, Pathfinding/Amphibius*Level0Map.raw) -> (its open ground, holes of mesh-less objects (tools/ghostobj.py) included, its closed holes = objects + 4 m
    and steep places inside that ground), both bool arrays [z][x] of 1 m cells, or None (no such map / unreadable)"""
    try:
        import gamefs, pathmap, tempfile, numpy as np
        from scipy import ndimage as nd
        ents = {}
        for f in archives: ents.update(gamefs.read_some(f, lambda n: "/amphibius" in n and n.endswith("level0map.raw")))
        if not ents: return None
        fd, tp = tempfile.mkstemp(suffix=".raw")
        try:
            with os.fdopen(fd, "wb") as t: t.write(list(ents.values())[-1])
            h_, pr, tiles, s, nx = pathmap.load(tp)
        finally: os.remove(tp)
        W = s * nx; g = np.ones((W, W), bool)
        for ti, t in enumerate(tiles):
            tz, tx = divmod(ti, nx)
            g[tz * s:(tz + 1) * s, tx * s:(tx + 1) * s] = np.unpackbits(np.frombuffer(t, np.uint8), bitorder="little").reshape(s, s).astype(bool) if isinstance(t, bytes) else t == -1
        lab, k = nd.label(g, structure=np.ones((3, 3)))
        if k < 1 or not (~g).any(): return None
        so = {}
        for f in archives: so.update(gamefs.read_some(f, lambda n: n.endswith("/staticobjects.con")))
        import ghostobj
        out_ = lab == int(np.argmax(np.bincount(lab.ravel())[1:])) + 1
        hole = ghostobj.solid_holes(g & ~out_, [o for b in so.values() for o in ghostobj.names(b.decode("latin1"))]); return ~out_ & ~hole, hole
    except Exception as e: print(f"amphibious map not used ({e!r})"); return None

def slopes(meta, lw):
    """slope in degrees of every cell's middle (central difference over +-DD m), float32"""
    import fastgrid as fg, numpy as np
    hm = fg.heightmap(lw); X, Z = fg.centres(meta); f = lambda x, z: fg.height_grid(*hm, x, z)
    gx = (f(X + DD, Z) - f(X - DD, Z)) / (2 * DD); gz = (f(X, Z + DD) - f(X, Z - DD)) / (2 * DD); return np.degrees(np.arctan(np.hypot(gx, gz))).astype(np.float32).ravel()

def learned_cells(meta, lvl_dir, mn=2):
    s = set()
    try: cells = json.load(open(os.path.join(lvl_dir, "learned_blocks.json"))).get("cells", {})
    except (OSError, ValueError): return s
    for key, ev in cells.items():
        if ev < mn: continue
        try: x, z = (int(v) for v in key.split(","))
        except ValueError: continue
        gx, gz = x - meta["x0"], z - meta["z0"]
        if 0 <= gx < meta["w"] and 0 <= gz < meta["h"]: s.add(gz * meta["w"] + gx)
    return s

def area_mask(meta, grid, sl, maxs, wet, objs, combat=None, played=None, amph=None):
    """v3: -> (area: bytearray, 1 = flat blocked cell of an AREA blob; cand: candidate cells of those blobs, info dict)"""
    import fastgrid as fg, numpy as np
    from scipy import ndimage as nd
    w, h = meta["w"], meta["h"]; sz = w * h; blk = fg.arr(grid, w, h) != 0; S = np.asarray(sl, np.float32).astype(np.float64).reshape(h, w); wt = fg.arr(wet, w, h) != 0 if wet is not None else np.zeros((h, w), bool)
    flat = blk & ~wt & (S < maxs); touch = flat & fg.ring_any(~blk, 1, False); lab, nblob = nd.label(flat, structure=np.ones((3, 3))); area = np.zeros((h, w), np.uint8); nare = nenc = nsho = 0
    shut = np.zeros((h, w), bool); strip = np.zeros((h, w), bool); known = np.zeros((h, w), bool); pl_ = set()   # s8t437 SHORELAND: blocked cells a control point / a soldier spawn stands on
    for x_, z_ in (list(played) + [(c_[0], c_[1]) for c_ in meta.get("cps", {}).values()] if played is not None else ()):   # None = switch shoreland 0
        a_, b_ = int(math.floor(x_ - meta["x0"])), int(math.floor(z_ - meta["z0"]))
        if 0 <= a_ < w and 0 <= b_ < h and blk[b_, a_]: pl_.add((b_, a_))
    nc = np.bincount(lab.ravel(), minlength=nblob + 1); nt = np.bincount(lab.ravel(), weights=touch.ravel(), minlength=nblob + 1); big = [b for b in range(1, nblob + 1) if nc[b] >= AREA_MIN and nt[b] < AREA_TOUCH * nc[b]]
    _, first = np.unique(lab.ravel(), return_index=True); first = dict(zip(np.unique(lab.ravel()).tolist(), first.tolist()))
    for b in sorted(big, key=lambda b: first[b]):
        own = lab == b; nare += 1; ts = np.sort(S[own & touch]); med = float(ts[len(ts) // 2]) if len(ts) else 99.0
        enclosed = med < BOUND_FLAT_DEG   # v5: the game stopped at FLAT ground = fences / walls around it (Stalingrad yard), not at a slope
        if enclosed: nenc += 1
        if not enclosed and wet is not None and any(own[q] for q in pl_):   # s8t437 SHORELAND
            nsho += 1; fr = own; may = blk & wt & (S <= OPEN_MAX_DEG)
            for _ in range(SHORE_STRIP):
                nx_ = fg.ring_any(fr, 1, False) & may & ~strip
                if not nx_.any(): break
                strip |= nx_; fr = nx_
            if amph:
                hole = amph[1]; core = hole & (nd.distance_transform_edt(hole) > AMPH_BRUSH_M - INF_BRUSH_M); x0_, z0_ = meta["x0"], meta["z0"]; H_ = core.shape[0]
                A_ = core[z0_:z0_ + h, x0_:x0_ + w]; e = A_.shape; shut[:e[0], :e[1]] |= A_ & own[:e[0], :e[1]]
                B_ = ~hole[z0_:z0_ + h, x0_:x0_ + w] & amph[0][z0_:z0_ + h, x0_:x0_ + w]; known[:e[0], :e[1]] |= B_ & own[:e[0], :e[1]]   # the game's own map knows this ground: no 4 m disc (OBJ_R) there
        area[own] = 2 if enclosed else 1
    near_obj = np.zeros((h, w), bool); r = int(math.ceil(OBJ_R))
    for (ox_, oz_) in objs:
        cx, cz = int(math.floor(ox_ - meta["x0"])), int(math.floor(oz_ - meta["z0"]))
        if not (-r <= cx < w + r and -r <= cz < h + r): continue
        for dz in range(-r, r + 1):
            for dx in range(-r, r + 1):
                a, b = cx + dx, cz + dz
                if 0 <= a < w and 0 <= b < h and dx * dx + dz * dz <= OBJ_R * OBJ_R: near_obj[b, a] = True
    M_ = COMBAT_MARGIN_M; cand = (area > 0) & ~shut & (~near_obj | known) & ~((area == 2) & (touch | fg.ring_any(touch, 1, False)))   # v4: no ring (s8t28: it walled the road off from the opened hillside); v5: enclosed areas keep it
    if combat: X, Z = fg.centres(meta); cand &= (combat[0] + M_ <= X) & (X <= combat[2] - M_) & (combat[1] + M_ <= Z) & (Z <= combat[3] - M_)
    cand |= strip   # s8t437 SHORELAND: the shallow water at a played bank
    return area, cand, {"blobs": int(nblob), "areas": nare, "enclosed": nenc, "shore": nsho, "strip": int(strip.sum()), "area_cells": int((area > 0).sum()), "objects": len(objs)}

def open_mask(meta, grid, sl, maxs, wet, learned, area=None):
    import fastgrid as fg, numpy as np
    w, h = meta["w"], meta["h"]; lo = min(maxs, OPEN_MAX_DEG); blk = fg.arr(grid, w, h) != 0; S = np.asarray(sl, np.float32).astype(np.float64).reshape(h, w); m = blk & (lo <= S) & (S <= OPEN_MAX_DEG)
    if wet is not None: m &= fg.arr(wet, w, h) == 0
    for q in learned: m[q // w, q % w] = False
    e = blk & (S < OBJ_EDGE_DEG)
    if area is not None: e &= area == 0
    return m & ~fg.ring_any(e, 1, False)

def connected(meta, grid, m):
    """v58r: flood fill (8 neighbours, no corner cutting = the field rules) from every open cell that was open BEFORE this patch, through the
    opened cells; opened cells it never reaches are closed again in grid and dropped from the mask -> new mask. s7t40 FACT: v1 opened 23152
    Cassino cells, 14256 of them unreachable from every control point (the file had 0 unreachable open cells before) - an A* toward a spot that
    snapped into such a pocket ran its full 40000 expansions (~0.2 s in the cloud) and the brain logged 0.25-0.36 s slow ticks"""
    import fastgrid as fg, numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    free = grid == 0; old = free & ~m; ids = np.flatnonzero(m); no = np.full(m.size, -1, np.int64); no[ids] = np.arange(len(ids)); seed = np.zeros(len(ids), bool); P, Q = [], []; h, w = m.shape
    for dx, dz, _ in fg.DIRS:
        ok = fg.shift(free, dx, dz, False)
        if dx and dz: ok = ok & fg.shift(free, dx, 0, False) & fg.shift(free, 0, dz, False)
        v = ok.ravel()[ids]; t = ids[v] + dz * w + dx; a = np.flatnonzero(v); o = old.ravel()[t]; seed[a[o]] = True; P.append(a[~o]); Q.append(no[t[~o]])
    P, Q = np.concatenate(P), np.concatenate(Q); out = np.zeros(m.shape, bool)
    if len(ids):
        n, lab = connected_components(coo_matrix((np.ones(len(P), np.uint8), (P, Q)), shape=(len(ids), len(ids))), directed=False); good = np.zeros(n, bool); good[lab[seed]] = True; out.flat[ids[good[lab]]] = True
    grid[m & ~out] = 1; return out

def metric_fields(meta, grid, water):
    """v4: building links (meta['links'], cost in 0.1 m) are edges too, as in the walking-cost fields (s8t28 FACT: without them the metric
    distance from (560, 830) at the Cassino bridge to hillbase_1 was 435 m, with them 288 m - the bridge deck is a link)"""
    import fastgrid as fg
    return fg.metric_fields(meta, grid, water, [l[:3] for l in meta.get("links", [])])

def patch(path, archives, lw=None, sl=None):
    import fastgrid as fg, numpy as np
    data = navio.read(path); n = struct.unpack_from("<I", data, 0)[0]; meta = json.loads(data[4:4 + n]); p = 4 + n
    w, hh = meta["w"], meta["h"]; sz = w * hh; grid = bytearray(data[p:p + sz])
    old = navwater.dec(meta["slope"], sz) if meta.get("slope") else None
    if old is not None:   # close the old opening first (the infantry map's own state)
        grid = bytearray((fg.arr(grid, w, hh) | (fg.arr(old, w, hh) != 0)).tobytes())
    lw = lw or level_info(archives)
    if not lw.get("hm") or not lw.get("ws") or not lw.get("ys"): raise RuntimeError("no heightmap / worldSize / yScale in the level archives")
    maxs = lw.get("maxslope") or MAXSLOPE_DEFAULT
    box = (meta["x0"], meta["z0"], w, hh)
    if sl is None or sl[0] != box: sl = (box, slopes(meta, lw))   # reused for the level's other nav files with the same box
    wet = navwater.dec(meta["wet"], sz) if meta.get("wet") else None
    learned = learned_cells(meta, os.path.dirname(os.path.abspath(path)))
    area, cand, ainfo = area_mask(meta, grid, sl[1], maxs, wet, lw.get("objs") or [], lw.get("combat"), lw.get("played"), lw.get("amph"))
    m = open_mask(meta, grid, sl[1], maxs, wet, learned, area)
    nsteep = int(m.sum())
    for q in learned: cand[q // w, q % w] = False
    m = m | cand; grid = fg.arr(grid, w, hh).copy(); grid[m] = 0; nraw = int(m.sum()); m = connected(meta, grid, m); nop = int(m.sum()); grid = bytearray(grid.tobytes())   # v58r: closes the opened cells not reached from the old open ground
    water = navwater.mask_of(meta)
    if meta.get("wade"):   # s8t366 WADE COST: made again on the grid as opened here (cells this step opens are wading ground too), before the fields
        wd_ = navwater.wade_cost(meta, grid, lw, water, navwater.deck_cells(meta, os.path.dirname(os.path.abspath(path)))); meta["wade"] = navwater.enc(wd_)
        if isinstance(meta.get("water_info"), dict): meta["water_info"]["wade_cells"] = sum(1 for v_ in wd_ if v_)
    cost = navwater.fields(meta, grid, water); metric = metric_fields(meta, grid, water)
    meta["slope"] = navwater.enc(m.astype("u1").tobytes()); meta["slope_ver"] = SLOPE_VER
    nflat = int((m.ravel() & (np.asarray(sl[1], np.float32).astype(np.float64) < maxs)).sum())
    meta["slope_info"] = {"cells": nop, "candidates": nraw, "maxslope": maxs, "open_max_deg": OPEN_MAX_DEG, "obj_edge_deg": OBJ_EDGE_DEG, "dd": DD,
                          "steep_candidates": nsteep, "flat_opened": nflat, "area": ainfo, "combat": lw.get("combat"), "area_min": AREA_MIN, "area_touch": AREA_TOUCH, "obj_r": OBJ_R}
    hdr = json.dumps(meta).encode(); tmp = path + ".stmp"
    with navio.create(tmp) as f:
        f.write(struct.pack("<I", len(hdr))); f.write(hdr); f.write(bytes(grid))
        for o in cost: f.write(o)
        for o in metric: f.write(o)
    os.replace(tmp, path)
    print(f"{nop} cells opened ({nop - nflat} steep {maxs:g}-{OPEN_MAX_DEG:g} deg, {nflat} flat unreached ground; {nraw - nop} isolated candidates left closed; {ainfo}) -> {path}")
    return nop, lw, sl

if __name__ == "__main__":
    patch(sys.argv[1], sys.argv[2:])
