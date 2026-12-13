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
DECK_H = 1.5        # [D] m: a bot cannot step up this far (jump rise ~0.9 m) - surfaces this far apart are different levels
STEP_M = 0.7        # [D] m: the deck surface between neighbour cells (building graph RISE 0.6)
DEPTH_DEFAULT = 1.5

def main():
    navp, bldp, outp = sys.argv[1:4]; arcs = sys.argv[4:]
    with open(navp, "rb") as f:
        n = struct.unpack("<I", f.read(4))[0]; meta = json.loads(f.read(n)); w, h, x0, z0 = meta["w"], meta["h"], meta["x0"], meta["z0"]
        grid = np.frombuffer(f.read(w * h), np.uint8).reshape(h, w)
    out = {"note": "v59z91 tools/deckrim.py: 'cells' = walking-map cells beside an elevated deck over water (blocked: navrules 'deckrim'); 'deck' = deck cell -> surface height",
           "ver": 1, "sig": [x0, z0, w, h], "deck_h": DECK_H, "cells": {}, "deck": {}}
    lw = navwater.level_water(arcs); hm, ws, ys, wl = lw.get("hm"), lw.get("ws"), lw.get("ys"), lw.get("wl")
    wm = navwater.mask_of(meta)
    if not hm or not ws or not ys or wl is None or wm is None:
        json.dump(out, open(outp, "w")); print("no water level / height map / water layer on this map - no deck rim"); return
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
    water = np.frombuffer(bytes(wm), np.uint8).reshape(h, w) != 0
    openg = (grid == 0) & ~water                      # walkable in the game's own map (navwater's swim cells left out)
    lvl0 = np.maximum(terr, wl)                       # where a bot beside / under the structure would be
    elev = openg & (top - lvl0 >= DECK_H)
    seed = elev & (terr < wl - depth)
    deck = seed.copy(); st = list(zip(*np.nonzero(seed)))
    while st:
        cz, cx = st.pop()
        for dz in (-1, 0, 1):
            for dx in (-1, 0, 1):
                a, b = cz + dz, cx + dx
                if (dz or dx) and 0 <= a < h and 0 <= b < w and elev[a, b] and not deck[a, b] and abs(top[a, b] - top[cz, cx]) <= STEP_M:
                    deck[a, b] = True; st.append((a, b))
    rim = np.zeros((h, w), bool)
    for cz, cx in zip(*np.nonzero(deck)):
        for dz in (-1, 0, 1):
            for dx in (-1, 0, 1):
                a, b = cz + dz, cx + dx
                if (dz or dx) and 0 <= a < h and 0 <= b < w and not deck[a, b] and top[cz, cx] - lvl0[a, b] >= DECK_H: rim[a, b] = True   # open or not: a cell the map already blocks stays blocked whatever a player walked / jumped there
    out["cells"] = {f"{x0 + int(b)},{z0 + int(a)}": 1 for a, b in zip(*np.nonzero(rim))}
    out["deck"] = {f"{x0 + int(b)},{z0 + int(a)}": round(float(top[a, b]), 2) for a, b in zip(*np.nonzero(deck))}
    json.dump(out, open(outp, "w"))
    zs = [z0 + int(a) for a, _ in zip(*np.nonzero(deck))]; xs = [x0 + int(b) for _, b in zip(*np.nonzero(deck))]
    print(f"deck seeds {int(seed.sum())} (open cells over water deeper than {depth} m with a node {DECK_H}+ m above it), deck cells {int(deck.sum())}"
          + (f" x {min(xs)}-{max(xs)} z {min(zs)}-{max(zs)}" if zs else "") + f", rim cells {int(rim.sum())} ({int((rim & (grid == 0)).sum())} open on the map as built) (water level {wl}) -> {outp}")

if __name__ == "__main__": main()
