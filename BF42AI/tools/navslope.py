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
usage: python navslope.py <nav file (updated in place)> <level archive> [<patch archive> ...]"""
import sys, os, json, struct, heapq, array, math
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import navwater
SLOPE_VER = 5   # v5: areas whose boundary with open ground is flat (< BOUND_FLAT_DEG median: fences / walls) keep the v3 ring (s8t29 Stalingrad); v4: no touching-ring exclusion + building links in the metric fields (s8t28); v3: unreached flat areas behind walkable slopes (s8t26); 40 deg; v2: v58r: only cells connected to the walking map's existing open ground (v1 left 14256 of 23152 opened Cassino cells in isolated pockets)
OPEN_MAX_DEG = 40.0     # [D] s8t26: up 3.0-4.1 m/s to 40-41 deg, stalls from 43 deg; s7t37 one stall at 40.4 (v2: 36)
OBJ_EDGE_DEG = 25.0     # [D] s7t37: dry blocked cells 20-25 deg are 62 % blocked, 30-32 deg 98 % -> flatter blocked neighbours = footprints
MAXSLOPE_DEFAULT = 30.0 # Cassino value; used when the level has no Infantry search map line
DD = 1.0                # m, central difference step
AREA_MIN, AREA_TOUCH, OBJ_R, COMBAT_MARGIN_M = 500, 0.05, 4.0, 10.0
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

def height_fn(lw):
    hm, ws, ys = lw.get("hm"), lw.get("ws"), lw.get("ys")
    if not hm or not ws or not ys: return None
    nh = int(round((len(hm) // 2) ** 0.5)); H = array.array("H"); H.frombytes(hm[:2 * nh * nh])
    if sys.byteorder != "little": H.byteswap()
    cell = ws / nh; k = ys / 256.0
    def height(x, z):
        u, v = x / cell, z / cell; i0, j0 = max(0, min(nh - 1, int(u))), max(0, min(nh - 1, int(v))); i1, j1 = min(nh - 1, i0 + 1), min(nh - 1, j0 + 1)
        fu, fv = max(0.0, min(1.0, u - i0)), max(0.0, min(1.0, v - j0))
        return k * (H[j0 * nh + i0] * (1 - fu) * (1 - fv) + H[j0 * nh + i1] * fu * (1 - fv) + H[j1 * nh + i0] * (1 - fu) * fv + H[j1 * nh + i1] * fu * fv)
    return height

def slopes(meta, height):
    w, h, x0, z0 = meta["w"], meta["h"], meta["x0"], meta["z0"]; out = array.array("f", bytes(4 * w * h))
    for gz in range(h):
        z = z0 + gz + 0.5
        for gx in range(w):
            x = x0 + gx + 0.5
            gxv = (height(x + DD, z) - height(x - DD, z)) / (2 * DD); gzv = (height(x, z + DD) - height(x, z - DD)) / (2 * DD)
            out[gz * w + gx] = math.degrees(math.atan(math.hypot(gxv, gzv)))
    return out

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

def area_mask(meta, grid, sl, maxs, wet, objs, combat=None):
    """v3: -> (area: bytearray, 1 = flat blocked cell of an AREA blob; cand: candidate cells of those blobs, info dict)"""
    w, h = meta["w"], meta["h"]; sz = w * h; flat = bytearray(sz)
    for q in range(sz):
        if grid[q] and not (wet is not None and wet[q]) and sl[q] < maxs: flat[q] = 1
    def nb(q):
        gx, gz = q % w, q // w
        for ox in (-1, 0, 1):
            for oz in (-1, 0, 1):
                a, b = gx + ox, gz + oz
                if (ox or oz) and 0 <= a < w and 0 <= b < h: yield b * w + a
    touch = bytearray(sz)
    for q in range(sz):
        if flat[q] and any(not grid[n] for n in nb(q)): touch[q] = 1
    lab = [0] * sz; area = bytearray(sz); nblob = nare = nenc = 0
    for q0 in range(sz):
        if not flat[q0] or lab[q0]: continue
        nblob += 1; lab[q0] = nblob; st = [q0]; cells = []
        while st:
            k = st.pop(); cells.append(k)
            for n in nb(k):
                if flat[n] and not lab[n]: lab[n] = nblob; st.append(n)
        nt = sum(touch[k] for k in cells)
        if len(cells) >= AREA_MIN and nt < AREA_TOUCH * len(cells):
            nare += 1
            ts = sorted(sl[k] for k in cells if touch[k]); med = ts[len(ts) // 2] if ts else 99.0
            enclosed = med < BOUND_FLAT_DEG   # v5: the game stopped at FLAT ground = fences / walls around it (Stalingrad yard), not at a slope
            if enclosed: nenc += 1
            for k in cells: area[k] = 2 if enclosed else 1
    near_obj = bytearray(sz); r = int(math.ceil(OBJ_R))
    for (ox_, oz_) in objs:
        cx, cz = int(math.floor(ox_ - meta["x0"])), int(math.floor(oz_ - meta["z0"]))
        for dz in range(-r, r + 1):
            for dx in range(-r, r + 1):
                a, b = cx + dx, cz + dz
                if 0 <= a < w and 0 <= b < h and dx * dx + dz * dz <= OBJ_R * OBJ_R: near_obj[b * w + a] = 1
    cand = bytearray(sz); M_ = COMBAT_MARGIN_M
    for q in range(sz):
        if area[q] and not near_obj[q] and not (area[q] == 2 and (touch[q] or any(touch[n] for n in nb(q)))):   # v4: no ring (s8t28: it walled the road off from the opened hillside); v5: the ring stays for ENCLOSED areas
            if combat:
                x, z = meta["x0"] + q % w + 0.5, meta["z0"] + q // w + 0.5
                if not (combat[0] + M_ <= x <= combat[2] - M_ and combat[1] + M_ <= z <= combat[3] - M_): continue
            cand[q] = 1
    return area, cand, {"blobs": nblob, "areas": nare, "enclosed": nenc, "area_cells": sum(1 for v_ in area if v_), "objects": len(objs)}

def open_mask(meta, grid, sl, maxs, wet, learned, area=None):
    w, h = meta["w"], meta["h"]; m = bytearray(w * h); lo = min(maxs, OPEN_MAX_DEG)
    for q in range(w * h):
        if not grid[q] or (wet is not None and wet[q]) or q in learned: continue
        s = sl[q]
        if not (lo <= s <= OPEN_MAX_DEG): continue
        gx, gz = q % w, q // w; edge = False
        for oz in (-1, 0, 1):
            for ox in (-1, 0, 1):
                a, b = gx + ox, gz + oz
                if (ox or oz) and 0 <= a < w and 0 <= b < h and grid[b * w + a] and sl[b * w + a] < OBJ_EDGE_DEG and not (area and area[b * w + a]): edge = True
        if not edge: m[q] = 1
    return m

def connected(meta, grid, m):
    """v58r: flood fill (8 neighbours, no corner cutting = the field rules) from every open cell that was open BEFORE this patch, through the
    opened cells; opened cells it never reaches are closed again in grid and dropped from the mask -> new mask. s7t40 FACT: v1 opened 23152
    Cassino cells, 14256 of them unreachable from every control point (the file had 0 unreachable open cells before) - an A* toward a spot that
    snapped into such a pocket ran its full 40000 expansions (~0.2 s in the cloud) and the brain logged 0.25-0.36 s slow ticks"""
    w, h = meta["w"], meta["h"]; sz = w * h; seen = bytearray(sz); st = []
    for q in range(sz):
        if not grid[q] and not m[q]: seen[q] = 1; st.append(q)
    while st:
        k = st.pop(); gx, gz = k % w, k // w
        for ox, oz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            a, b = gx + ox, gz + oz
            if not (0 <= a < w and 0 <= b < h): continue
            nn = b * w + a
            if seen[nn] or grid[nn] or not m[nn]: continue
            if ox and oz and (grid[gz * w + a] or grid[b * w + gx]): continue
            seen[nn] = 1; st.append(nn)
    out = bytearray(sz)
    for q in range(sz):
        if m[q]:
            if seen[q]: out[q] = 1
            else: grid[q] = 1
    return out

def metric_fields(meta, grid, water):
    """v4: building links (meta['links'], cost in 0.1 m) are edges too, as in the walking-cost fields (s8t28 FACT: without them the metric
    distance from (560, 830) at the Cassino bridge to hillbase_1 was 435 m, with them 288 m - the bridge deck is a link)"""
    w, hh, X0, Z0 = meta["w"], meta["h"], meta["x0"], meta["z0"]; sz = w * hh; out = []
    adj = {}
    for l in meta.get("links", []): adj.setdefault(l[0], []).append((l[1], l[2])); adj.setdefault(l[1], []).append((l[0], l[2]))
    blk = lambda q: grid[q] or (water is not None and water[q])
    for name in meta.get("dist_order", []):
        cx, cz, rad = meta["cps"][name]; d = array.array("I", [0xFFFFFFFF]) * sz; pq = []
        for z in range(int(cz - 4), int(cz + 5)):
            for x in range(int(cx - 4), int(cx + 5)):
                gx, gz = x - X0, z - Z0
                if 0 <= gx < w and 0 <= gz < hh and not blk(gz * w + gx) and (x - cx) ** 2 + (z - cz) ** 2 <= 16: d[gz * w + gx] = 0; pq.append((0, gz * w + gx))
        heapq.heapify(pq)
        while pq:
            dd, k = heapq.heappop(pq)
            if dd > d[k]: continue
            gx, gz = k % w, k // w
            for ox, oz, cst in ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14)):
                a, b = gx + ox, gz + oz
                if not (0 <= a < w and 0 <= b < hh): continue
                nn = b * w + a
                if blk(nn) or (ox and oz and (blk(gz * w + a) or blk(b * w + gx))): continue
                if dd + cst < d[nn]: d[nn] = dd + cst; heapq.heappush(pq, (dd + cst, nn))
            for nn, cst in adj.get(k, ()):
                if not blk(nn) and dd + cst < d[nn]: d[nn] = dd + cst; heapq.heappush(pq, (dd + cst, nn))
        out.append(array.array("H", [65535 if v == 0xFFFFFFFF else min(v, 65534) for v in d]).tobytes())
    return out

def patch(path, archives, lw=None, sl=None):
    data = open(path, "rb").read(); n = struct.unpack_from("<I", data, 0)[0]; meta = json.loads(data[4:4 + n]); p = 4 + n
    w, hh = meta["w"], meta["h"]; sz = w * hh; grid = bytearray(data[p:p + sz])
    old = navwater.dec(meta["slope"], sz) if meta.get("slope") else None
    if old is not None:   # close the old opening first (the infantry map's own state)
        for q in range(sz):
            if old[q]: grid[q] = 1
    lw = lw or level_info(archives); height = height_fn(lw)
    if height is None: raise RuntimeError("no heightmap / worldSize / yScale in the level archives")
    maxs = lw.get("maxslope") or MAXSLOPE_DEFAULT
    box = (meta["x0"], meta["z0"], w, hh)
    if sl is None or sl[0] != box: sl = (box, slopes(meta, height))   # reused for the level's other nav files with the same box
    wet = navwater.dec(meta["wet"], sz) if meta.get("wet") else None
    learned = learned_cells(meta, os.path.dirname(os.path.abspath(path)))
    area, cand, ainfo = area_mask(meta, grid, sl[1], maxs, wet, lw.get("objs") or [], lw.get("combat"))
    m = open_mask(meta, grid, sl[1], maxs, wet, learned, area)
    nsteep = sum(m)
    for q in range(sz):
        if cand[q] and q not in learned: m[q] = 1
    for q in range(sz):
        if m[q]: grid[q] = 0
    nraw = sum(m); m = connected(meta, grid, m); nop = sum(m)   # v58r: closes the opened cells not reached from the old open ground
    water = navwater.mask_of(meta)
    if meta.get("wade"):   # s8t366 WADE COST: made again on the grid as opened here (cells this step opens are wading ground too), before the fields
        wd_ = navwater.wade_cost(meta, grid, lw, water, navwater.deck_cells(meta, os.path.dirname(os.path.abspath(path)))); meta["wade"] = navwater.enc(wd_)
        if isinstance(meta.get("water_info"), dict): meta["water_info"]["wade_cells"] = sum(1 for v_ in wd_ if v_)
    cost = navwater.fields(meta, grid, water); metric = metric_fields(meta, grid, water)
    meta["slope"] = navwater.enc(m); meta["slope_ver"] = SLOPE_VER
    nflat = sum(1 for q in range(sz) if m[q] and sl[1][q] < maxs)
    meta["slope_info"] = {"cells": nop, "candidates": nraw, "maxslope": maxs, "open_max_deg": OPEN_MAX_DEG, "obj_edge_deg": OBJ_EDGE_DEG, "dd": DD,
                          "steep_candidates": nsteep, "flat_opened": nflat, "area": ainfo, "combat": lw.get("combat"), "area_min": AREA_MIN, "area_touch": AREA_TOUCH, "obj_r": OBJ_R}
    hdr = json.dumps(meta).encode(); tmp = path + ".stmp"
    with open(tmp, "wb") as f:
        f.write(struct.pack("<I", len(hdr))); f.write(hdr); f.write(bytes(grid))
        for o in cost: f.write(o)
        for o in metric: f.write(o)
    os.replace(tmp, path)
    print(f"{nop} cells opened ({nop - nflat} steep {maxs:g}-{OPEN_MAX_DEG:g} deg, {nflat} flat unreached ground; {nraw - nop} isolated candidates left closed; {ainfo}) -> {path}")
    return nop, lw, sl

if __name__ == "__main__":
    patch(sys.argv[1], sys.argv[2:])
