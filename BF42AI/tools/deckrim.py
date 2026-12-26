"""v59z91 (USER Market Garden, 30 unattended rounds s8t162: the Allies won 30 of 30, Axis tickets 0 every time).
FACTS [V s8t162 last-round log, learned_blocks.json, bld_learned.json, level data]:
  - the walking map has ONE layer. On the Arnhem bridge the game's infantry map means the DECK (cells open over a river bed 8 m under the
    water); the building graph has nodes at deck height (40.6-42.1) AND on the ground / river bed under it (16.1-32.6). The cells beside the
    elevated deck (river, girders, the banks under the ramps) are open too, so a 2D route steps from the bank or the water 'onto' deck cells:
    bots ended up UNDER the deck (6-9 at water level under the bridge, none at deck height between z 950 and 1100), swam along under it,
    pressed against the abutments and piers, and their stuck events closed the deck cells for everybody: learned_blocks had 196 cells with
    2+ events on the bridge footprint, among them the full width at z 975 and z 1205 (terrain there 29.4 / 32.6, deck 40.6: the embankments
    under the ramps) -> the bridge was CLOSED in the 2D map, every Axis route swam ('CENSUS t1 now: vehicle 6, swim 26').
RULE [D], from data only (heightmap, water level, the infantry map's own wading depth, nav_bld nodes):
  - DECK SEED = a cell the game's map calls walkable whose terrain lies deeper under the water than the wading depth (AIpathFinding.con
    'ai.addSearchMap Infantry ... waterDepth', default 1.5 m) and that carries a building-graph node DECK_H or more above the water: only a
    structure can make such a cell walkable -> the cell means that structure's surface (top node).
    [V Market Garden: 2214 seeds; the flood gives the Arnhem deck x 1178-1195 / z 962-1216, the stone bridge x 942-949 / z ~1020-1140 and a
    92-cell structure at x 1250-1275 / z 1100-1160; the game's map already walls both ramps on land ('##' beside the deck) - the side
    entrances were cells opened later by the walk / jump / slope evidence and the swim cells beside the deck.]
  - DECK = the seeds + every open cell reached from them over neighbours whose top node is within STEP_M and DECK_H or more above its own
    ground (terrain or water, whichever is higher): the same surface followed down the ramps until it meets the ground.
  - RIM = a cell outside the deck that touches a deck cell whose surface is DECK_H or more above the rim cell's own ground: nobody steps
    between the two levels there. Rim cells are BLOCKED in the walking map (brainlib/navrules.py evidence 'deckrim', applied at brain start
    and by the bake) - the deck is entered where it meets the ground.
  A bridge over dry ground has no seed and stays as it was (building links / deck guard, Cassino).
Output Maps/<level>/deck_rim.json: 'cells' {'x,z': 1} rim cells, 'deck' {'x,z': surface height} (the brain: no swim exit under a deck, no
stuck learning from the level below, a bot under a deck walks out sideways).
usage: python deckrim.py <nav_<level>_nolinks.bin as built> <nav_bld.bin> <out deck_rim.json> <level archive> [<patch archive> ...]"""
import sys, os, json, struct, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
import navwater
import navio   # s8t501: walking maps, packed or not
DECK_H = 1.5        # [D] m: a bot cannot step up this far (jump rise ~0.9 m) - surfaces this far apart are different levels
TAIL_H = 0.45       # [D] m: s8t454
STEP_M = 0.7        # [D] m: the deck surface between neighbour cells (building graph RISE 0.6)
DEPTH_DEFAULT = 1.5
# s8t472 DRYDECK (USER 2026-12-19: 'bots getting stuck running into the railing ... on this map, and many other maps'; facts at tools/vdeck.py DRYDECK_ON):
# a bridge over a dry drop had no seed, so the walking map joined its footprint to the floor beneath and 2D routes left the deck through the railing.
# RULE [D]: the open cells of a dry span (vdeck.json 'spans', same work folder) whose building-graph top lies DECK_H+ over the terrain are seeds too;
# the deck / rim / tail rules below are the water decks' own. A span with a ground-texture road (roads.json) under its raised part is an overpass over a
# street - the street wins there (no seeds). Switch DRYDECK_ON.
DRYDECK_ON = True
# s8t474 UNDERWAY (USER 2026-12-19: '"walking along the gorge floor under the bridge now goes the long way round (326 m), because the map can't hold
# both levels" - can you make it so maps can hold both levels?'). The walking map keeps one cell per metre: a deck's cells mean the deck (its rules
# since v59z91), so the floor under it had no cells. RULE [D]: the second level is a set of passages - straight walks under a deck between two open
# dry ground cells on either side of it ('under' [ax, az, bx, bz, metres], same cells as the walking map); the brain adds them as links its fields
# and routes use, walked on foot. A passage runs over floor cells only: deck or rim cells with UNDER_HEAD_M+ of head room under the deck, dry
# (UNDER_DRY_M over the water level), slope under UNDER_SLOPE, steps under UNDER_STEP_M per metre; it crosses at least UNDER_DECK_N deck cells and
# is UNDER_MAX_M long at most; each end keeps its UNDER_KEEP shortest passages. FACT [V Alpenfestung nav_bld.bin]: the building graph has floor nodes under
# a deck (540 of its 602 dry deck / rim cells; none where a pillar / the gorge wall stands) -> every deck cell a passage crosses needs one (UNDER_NODE_LO..HI over the ground); rim cells beside the deck have none (not sampled). Water under a deck stays the swimmers' (brain SWIMUNDER).
UNDERWAY_ON = True
UNDER_HEAD_M, UNDER_DRY_M, UNDER_SLOPE, UNDER_STEP_M, UNDER_DECK_N, UNDER_MAX_M, UNDER_KEEP, UNDER_BIN = 2.4, 0.3, 0.75, 0.8, 2, 40.0, 2, 3
UNDER_NODE_LO, UNDER_NODE_HI = -0.6, 1.2
ROAD_NEAR_M = 2.0   # [D] a road row this close to a deep cell of the span = a road under it
ROAD_GAP_MIN, ROAD_GAP_F, ROAD_UNDER_N = 3.0, 0.5, 2   # [D] a road row whose own ground lies this far under the span (at least, or this share of its drop) is under it;
#   this many such rows = an overpass [V Alpenfestung gorge bridge: road rows only at its ends, at the deck's height - 0.7 / 1.6 m from raised cells]

# s8t492 OWNROAD (USER 2026-12-21 'Fix the trap'; FACT [V Alpenfestung wooden bridge (1252,1138)]: 16 road rows on the floor 3-5.6 m under it, all of them ON its axis x 1249-1253,
# z 1116-1156: the level's ground texture draws the bridge's own road along the floor. Taken for a street the span got no deck cells: its railings were walls for the men on
# the floor, a gap at its side joined deck and floor, and one man per round walked to and fro under it for 3-5 min against its abutments). RULE [D]: a street goes on low
# beyond the bridge's sides, the own road leaves the footprint only at its ends where the ground has risen to the deck -> an overpass also needs ROAD_UNDER_N road rows
# outside the footprint, within ROAD_NEXT_M of a row under it, whose ground lies as deep. Build switch ownroad.
OWNROAD_ON = True
# s8t492 UNDERSIDE [V same bridge, nav_bld.bin]: the floor under it is open to both sides from abutment to abutment (floor nodes x 1247.2-1257.0, no pillar), but the game's map closes the
# columns under the railings (1247 / 1256) beside the rim -> no portal touched the floor, no passage. RULE [D]: a cell the game's map closes, at most UNDER_SIDE_N cells
# beside the deck / rim, that carries a floor node of the building graph is floor too. Build switch underside.
UNDERSIDE_ON, UNDER_SIDE_N = True, 2
ROAD_NEXT_M = 6.0

def road_under(rows, dm, body, lvl0, y, dg, x0, z0, own=True):
    """-> (road rows on the ground dg+ m under a dry span's raised cells dm, rows as deep that go on beyond its footprint; None = not asked: s8t472 rule)"""
    h, w = dm.shape; r = int(ROAD_NEAR_M); und = []; rest = []
    for x, z in rows:
        a, b = int(z) - z0, int(x) - x0
        if not (0 <= a < h and 0 <= b < w) or y - float(lvl0[a, b]) < dg: continue
        sl = (slice(max(0, a - r), a + r + 1), slice(max(0, b - r), b + r + 1))
        if dm[sl].any(): und.append((x, z))
        elif not body[sl].any(): rest.append((x, z))
    if not own: return len(und), None
    return len(und), sum(1 for x, z in rest if any((x - u) ** 2 + (z - v) ** 2 <= (ROAD_NEXT_M + ROAD_NEAR_M) ** 2 for u, v in und))

def under_ways(deck, rim, tail, openg, water, terr, top, wl, x0, z0, h, w, gnode=None, shut=None, side=None):
    """s8t474 UNDERWAY (rule at UNDERWAY_ON) -> [[ax, az, bx, bz, metres]] straight floor passages under the decks"""
    import math
    surf = np.where(deck, top, -1e9); ds = surf.copy()
    for dz in (-1, 0, 1):
        for dx in (-1, 0, 1):
            ds = np.maximum(ds, np.roll(np.roll(surf, dz, 0), dx, 1))   # the deck's surface over a rim cell = its deck neighbours'
    gz_, gx_ = np.gradient(terr); slope = np.hypot(gx_, gz_)
    wlv = wl if wl is not None and wl > -1e8 else -1e9
    dryc = (terr >= wlv + UNDER_DRY_M) & ~water
    floor = (deck | rim) & (ds - terr >= UNDER_HEAD_M) & dryc & (slope <= UNDER_SLOPE)
    if shut is not None and gnode is not None:   # s8t492 UNDERSIDE
        near = deck | rim; d2 = ds.copy()
        for _ in range(UNDER_SIDE_N):
            n0, s0 = near.copy(), d2.copy()
            for dz in (-1, 0, 1):
                for dx in (-1, 0, 1): near |= np.roll(np.roll(n0, dz, 0), dx, 1); d2 = np.maximum(d2, np.roll(np.roll(s0, dz, 0), dx, 1))
        sd_ = near & ~deck & ~rim & ~tail & shut & gnode & (d2 - terr >= UNDER_HEAD_M) & dryc & (slope <= UNDER_SLOPE); floor |= sd_
        if side is not None: side |= sd_   # -> deck_rim.json 'side' (brain: a man under the deck walks out over them)
    if gnode is not None: floor &= gnode | ~deck   # under the deck itself a building-graph node on the floor (no pillar); the rim beside it is not sampled
    if not floor.any(): return []
    ground = openg & ~deck & ~rim & ~tail & dryc & (slope <= UNDER_SLOPE)
    portals = []
    for a, b in zip(*np.nonzero(ground)):
        for dz in (-1, 0, 1):
            for dx in (-1, 0, 1):
                c, d = a + dz, b + dx
                if (dz or dx) and 0 <= c < h and 0 <= d < w and floor[c, d] and abs(terr[a, b] - terr[c, d]) <= UNDER_STEP_M: portals.append((int(a), int(b))); break
            else: continue
            break
    bins = {}
    for a, b in portals: bins.setdefault((a // UNDER_BIN, b // UNDER_BIN), (a, b))
    reps = list(bins.values()); cand = []; S_ = int(UNDER_MAX_M) + 1; bk = {}
    for r_ in reps: bk.setdefault((r_[0] // S_, r_[1] // S_), []).append(r_)
    for a1, b1 in reps:
        for a2, b2 in [q for da in (-1, 0, 1) for db in (-1, 0, 1) for q in bk.get((a1 // S_ + da, b1 // S_ + db), ())]:
            if (a2, b2) <= (a1, b1): continue
            L = math.hypot(a2 - a1, b2 - b1)
            if L < 4.0 or L > UNDER_MAX_M: continue
            n = max(2, int(L * 2)); ok = True; nd = 0; prev = None; last = None
            for t in range(n + 1):
                fa, fb = a1 + (a2 - a1) * t / n, b1 + (b2 - b1) * t / n; ca, cb = int(round(fa)), int(round(fb))
                if (ca, cb) == last: continue
                last = (ca, cb)
                if not (floor[ca, cb] or ground[ca, cb]): ok = False; break
                if deck[ca, cb]: nd += 1
                if prev is not None and abs(terr[ca, cb] - prev) > UNDER_STEP_M * max(1.0, math.hypot(fa - pa, fb - pb)): ok = False; break
                prev, pa, pb = terr[ca, cb], fa, fb
            if ok and nd >= UNDER_DECK_N: cand.append((L, (a1, b1), (a2, b2)))
    cand.sort(); used = {}; out = []
    for L, p, q in cand:
        if used.get(p, 0) >= UNDER_KEEP or used.get(q, 0) >= UNDER_KEEP: continue
        used[p] = used.get(p, 0) + 1; used[q] = used.get(q, 0) + 1
        out.append([x0 + int(p[1]), z0 + int(p[0]), x0 + int(q[1]), z0 + int(q[0]), round(L, 1)])
    return out


def main():
    navp, bldp, outp = sys.argv[1:4]; arcs = sys.argv[4:]
    with navio.opened(navp) as f:
        n = struct.unpack("<I", f.read(4))[0]; meta = json.loads(f.read(n)); w, h, x0, z0 = meta["w"], meta["h"], meta["x0"], meta["z0"]
        grid = np.frombuffer(f.read(w * h), np.uint8).reshape(h, w)
    out = {"note": "v59z91 tools/deckrim.py: 'cells' = walking-map cells beside an elevated deck over water (blocked: navrules 'deckrim'); 'deck' = deck cell -> surface height",
           "ver": 1, "sig": [x0, z0, w, h], "deck_h": DECK_H, "cells": {}, "deck": {}}
    lw = navwater.level_water(arcs); hm, ws, ys, wl = lw.get("hm"), lw.get("ws"), lw.get("ys"), lw.get("wl")
    wm = navwater.mask_of(meta)
    sp_ = []
    try:
        from bsw import switch as _sw472; on_ = _sw472("drydeck", DRYDECK_ON)
    except Exception: on_ = DRYDECK_ON
    if on_:   # s8t472 DRYDECK
        try: sp_ = json.load(open(os.path.join(os.path.dirname(os.path.abspath(outp)), "vdeck.json"))).get("spans") or []
        except (OSError, ValueError, AttributeError): sp_ = []
    if not hm or not ws or not ys or ((wl is None or wm is None) and not sp_):
        json.dump(out, open(outp, "w")); print("no water level / height map / water layer on this map - no deck rim"); return
    if wl is None: wl = -1e9   # s8t472 DRYDECK: a map without water (only dry spans)
    depth = lw.get("depth") or DEPTH_DEFAULT
    nh = int(round((len(hm) // 2) ** 0.5)); H = np.frombuffer(hm[:2 * nh * nh], dtype="<u2").reshape(nh, nh).astype(np.float64) * (ys / 256.0); cell = ws / nh
    X, Z = np.meshgrid(x0 + np.arange(w) + 0.5, z0 + np.arange(h) + 0.5); U, V = X / cell, Z / cell
    i0 = np.clip(U.astype(int), 0, nh - 1); j0 = np.clip(V.astype(int), 0, nh - 1); i1 = np.minimum(nh - 1, i0 + 1); j1 = np.minimum(nh - 1, j0 + 1)
    fu = np.clip(U - i0, 0.0, 1.0); fv = np.clip(V - j0, 0.0, 1.0)
    terr = H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i1] * fu * (1 - fv) + H[j1, i0] * (1 - fu) * fv + H[j1, i1] * fu * fv   # navwater.deep_water's height
    raw = zlib.decompress(open(bldp, "rb").read())
    if raw[:5] != b"BFNV1": raise ValueError("not a BFNV1 file")
    nn = struct.unpack_from("<i", raw, 5)[0]; xyz = np.frombuffer(raw, dtype="<f4", count=3 * nn, offset=17).reshape(nn, 3)
    gx = np.floor(xyz[:, 0]).astype(int) - x0; gz = np.floor(xyz[:, 2]).astype(int) - z0; ok = (gx >= 0) & (gx < w) & (gz >= 0) & (gz < h)
    top = np.full((h, w), -1e9); np.maximum.at(top, (gz[ok], gx[ok]), xyz[ok, 1].astype(np.float64))
    water = (np.frombuffer(bytes(wm), np.uint8).reshape(h, w) != 0) if wm is not None else np.zeros((h, w), bool)
    openg = (grid == 0) & ~water                      # walkable in the game's own map (navwater's swim cells left out)
    lvl0 = np.maximum(terr, wl)                       # where a bot beside / under the structure would be
    elev = openg & (top - lvl0 >= DECK_H)
    seed = elev & (terr < wl - depth); wseed = seed.copy()
    if sp_:   # s8t472 DRYDECK: dry spans' raised open cells
        rd_ = []
        try: rd_ = [(float(r[0]), float(r[1])) for r in (json.load(open(os.path.join(os.path.dirname(os.path.abspath(outp)), "roads.json"))).get("rows") or [])]
        except (OSError, ValueError, AttributeError, TypeError, IndexError): rd_ = []
        try:
            from bsw import switch as _sw492; own_ = _sw492("ownroad", OWNROAD_ON)   # s8t492
        except Exception: own_ = OWNROAD_ON
        rda_ = np.array(rd_) if rd_ else np.zeros((0, 2)); nsd_ = 0
        for s_ in sp_:
            dm_ = np.zeros((h, w), bool)
            for k_ in s_.get("body") or []:
                bx_, bz_ = (int(v_) for v_ in k_.split(",")); a_, b_ = bz_ - z0, bx_ - x0
                if 0 <= a_ < h and 0 <= b_ < w: dm_[a_, b_] = True
            dm_ &= elev
            if not dm_.any(): print(f"dry span {s_.get('obj')} y {s_.get('y')}: no raised open cell on the building graph - left alone"); continue
            if len(rda_):   # a road row under the span whose own ground lies deep under it (a road leading onto the deck sits at its height)
                dg_ = max(ROAD_GAP_MIN, ROAD_GAP_F * float(s_.get("gap") or 0.0)); fp_ = np.zeros((h, w), bool)
                for k_ in s_.get("body") or []:
                    bx_, bz_ = (int(v_) for v_ in k_.split(",")); a_, b_ = bz_ - z0, bx_ - x0
                    if 0 <= a_ < h and 0 <= b_ < w: fp_[a_, b_] = True
                und_, out_ = road_under(rd_, dm_, fp_ | dm_, lvl0, float(s_.get("y") or 0.0), dg_, x0, z0, own_)
                if und_ >= ROAD_UNDER_N and out_ is not None and out_ < ROAD_UNDER_N: print(f"dry span {s_.get('obj')} y {s_.get('y')}: {und_} road rows on the ground {dg_:.1f}+ m under it, {out_} go on beyond its sides - the bridge's own road")   # s8t492 OWNROAD
                elif und_ >= ROAD_UNDER_N: print(f"dry span {s_.get('obj')} y {s_.get('y')}: {und_} road rows on the ground {dg_:.1f}+ m under it - an overpass, the street keeps its cells"); continue
            seed |= dm_; nsd_ += int(dm_.sum()); print(f"dry span {s_.get('obj')} y {s_.get('y')} over a {s_.get('gap')} m drop: {int(dm_.sum())} seed cells")
        print(f"dry spans: {len(sp_)}, seed cells {nsd_}")
    def grow(sd_):
        dk_ = sd_.copy(); st = list(zip(*np.nonzero(sd_)))
        while st:
            cz, cx = st.pop()
            for dz in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    a, b = cz + dz, cx + dx
                    if (dz or dx) and 0 <= a < h and 0 <= b < w and elev[a, b] and not dk_[a, b] and abs(top[a, b] - top[cz, cx]) <= STEP_M:
                        dk_[a, b] = True; st.append((a, b))
        return dk_
    deck = grow(seed); dry = (deck & ~grow(wseed)) if sp_ else np.zeros((h, w), bool)   # s8t472 DRYDECK: cells only the dry spans reach (brain: out sideways from under them)
    rim = np.zeros((h, w), bool)
    for cz, cx in zip(*np.nonzero(deck)):
        for dz in (-1, 0, 1):
            for dx in (-1, 0, 1):
                a, b = cz + dz, cx + dx
                if (dz or dx) and 0 <= a < h and 0 <= b < w and not deck[a, b] and top[cz, cx] - lvl0[a, b] >= DECK_H: rim[a, b] = True   # open or not: a cell the map already blocks stays blocked whatever a player walked / jumped there
    # s8t454 TAIL (USER 2026-12-17 FH Tarawa pic 4: men under the pier). FACT [V heightmap + betio_pier_m1]: where the sand rises to the deck (z 1130-1135) the deck's
    # last cells lie less than DECK_H over the ground - no deck cells by the rule above, but the 2D cell still means the deck; 'UNDERDECK ... straight out to
    # (1404.5,1130.5)' and swim exits (1404.8,1130.9) sent men from below against the deck's underside (1.3-1.6 m of head room). RULE [D]: open cells joined to
    # the deck's surface whose ground lies TAIL_H or more under it are 'tail' - no exit for a man in the water or under the deck (brainlib/nav.py)
    tail = np.zeros((h, w), bool); st = list(zip(*np.nonzero(deck))); tcand = openg & ~deck & ~rim & (top - lvl0 >= TAIL_H)
    while st:
        cz, cx = st.pop()
        for dz in (-1, 0, 1):
            for dx in (-1, 0, 1):
                a, b = cz + dz, cx + dx
                if (dz or dx) and 0 <= a < h and 0 <= b < w and tcand[a, b] and not tail[a, b] and abs(top[a, b] - top[cz, cx]) <= STEP_M: tail[a, b] = True; st.append((a, b))
    out["tail"] = {f"{x0 + int(b)},{z0 + int(a)}": round(float(top[a, b]), 2) for a, b in zip(*np.nonzero(tail))}
    out["cells"] = {f"{x0 + int(b)},{z0 + int(a)}": 1 for a, b in zip(*np.nonzero(rim))}
    out["deck"] = {f"{x0 + int(b)},{z0 + int(a)}": round(float(top[a, b]), 2) for a, b in zip(*np.nonzero(deck))}
    out["dry"] = [f"{x0 + int(b)},{z0 + int(a)}" for a, b in zip(*np.nonzero(dry))]   # s8t472 DRYDECK
    out["under"] = []
    try:
        from bsw import switch as _sw474; uw_on = _sw474("underway", UNDERWAY_ON)
    except Exception: uw_on = UNDERWAY_ON
    if uw_on and deck.any():   # s8t474 UNDERWAY (rule at UNDERWAY_ON)
        gnode = np.zeros((h, w), bool); dy_ = xyz[ok, 1].astype(np.float64) - terr[gz[ok], gx[ok]]; m_ = (dy_ > UNDER_NODE_LO) & (dy_ < UNDER_NODE_HI)
        gnode[gz[ok][m_], gx[ok][m_]] = True
        try:
            from bsw import switch as _sw493; us_ = _sw493("underside", UNDERSIDE_ON)   # s8t492
        except Exception: us_ = UNDERSIDE_ON
        sdm_ = np.zeros((h, w), bool)
        out["under"] = under_ways(deck, rim, tail, openg, water, terr, top, wl, x0, z0, h, w, gnode, (grid != 0) if us_ else None, sdm_)
        out["side"] = [f"{x0 + int(b)},{z0 + int(a)}" for a, b in zip(*np.nonzero(sdm_))]   # s8t492 UNDERSIDE
        print(f"under-deck passages: {len(out['under'])}" + (f" e.g. {out['under'][:3]}" if out["under"] else ""))
    json.dump(out, open(outp, "w"))
    zs = [z0 + int(a) for a, _ in zip(*np.nonzero(deck))]; xs = [x0 + int(b) for _, b in zip(*np.nonzero(deck))]
    print(f"deck seeds {int(seed.sum())} (open cells over water deeper than {depth} m with a node {DECK_H}+ m above it), deck cells {int(deck.sum())}"
          + (f" x {min(xs)}-{max(xs)} z {min(zs)}-{max(zs)}" if zs else "") + f", tail cells {int(tail.sum())}, rim cells {int(rim.sum())} ({int((rim & (grid == 0)).sum())} open on the map as built) (water level {wl}) -> {outp}")

if __name__ == "__main__": main()
