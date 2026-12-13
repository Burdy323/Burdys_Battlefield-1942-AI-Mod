"""v41 navigation (user 15:59: the brain must do all AI travel - zero native AI actions).
Facts: nav_<map>.bin is built in the cloud (buildnav.py) from the game's own infantry pathmap Pathfinding/Infantry1Level0Map.raw
(format read from the exe loader 0x725360: 5 ints, N fill presets, per 64x64 tile an int: < 0 -> 512 bytes of bits follow, else preset),
1 m cells, bit 1 = blocked (checked against logged bot positions). For every control point of the level (SinglePlayer/ControlPoints.con,
used by co-op) it holds the walking distance (0.1 m units, 8-neighbour, no corner cutting) from every open cell.
Steering: walk the field downhill from the bot's cell, then aim at the farthest of those cells that is in straight grid line of sight."""
import time, json, math, os, struct, array

INF = 65535
PF_POPS_PER_TICK = 5000   # v49l (USER OK 2026-10-31, t97b plan 8 ms): was 3000 -   # v49j (t96z profile: point_field 23% of the brain CPU, ~7.6 ms per loop): was 7000;    # [D] v48z3: heap pops per brain loop for point fields in progress (~20-25 ms; a full field ~60k pops)
FALLBACK_M = 1.5   # v41y: fallback waypoint at least this far (mover ARRIVE_M is 1.0)
COARSE_M = 4   # v53f [D] (USER 2026-11-01 option 1): flank start fields on a graph of 4 m blocks (connected pieces, see _build_coarse)
# v53j (USER 2026-11-01: "make it per map scaling"): the block size is chosen per map at start-up from its open 1 m cells (offline: Stalingrad 54566 open
# cells - 1 m field 0.25 s, 4 m blocks cost a median +9 % / p95 +17 % in its dense streets; Tobruk 484978 - 1 m field 2.1 s, 4 m blocks +3 % / +9 %) [D]:
# <= COARSE_FINE_MAX open cells -> block 1 (the graph IS the 1 m grid: same 10/14 + wall penalty steps as point_field); more -> the smallest block with
# about COARSE_NODES_TARGET nodes: max(2, ceil(sqrt(open / target))) (Tobruk -> 4), one block bigger if the built graph has > 1.5 x target nodes
COARSE_FINE_MAX, COARSE_NODES_TARGET = 100000, 40000
PRUNE_SLICE_S, PRUNE_TICK_S = 0.008, 0.015   # [D] v59z193: astar_step route pruning time per call / per brain loop for all jobs (see _prune_step)
CF_POPS_PER_TICK = 4000   # v53h [D] (s7t4: coarse lane fields waited behind 1 m door fields on the shared budget - 120 of 150 lane choices 'pending'): own per-loop pop budget
PATH_TIGHT_M, PATH_LOS_S, PATH_LOS_N = 0.8, 1.0, 2   # v59z222 [D] path_to: a corner this near is reached; the sight to the next point is looked at this often, planned anew after this many looks at a wall
PATH_RETRY_S, PATH_OFF_M, SPLICE_EXP = 3.0, 12.0, 800   # v53h [D] path_to: retry after a failed build / re-plan when the next point is this far / A* cap per bridged hop
WP_REUSE_M, WP_REUSE_S, WP_AHEAD_M = 1.0, 1.0, 1.5   # v53f [D] (USER option 3): reuse a bot's waypoint while it moved < 1 m, < 1 s old, still >= 1.5 m ahead
CLEAR_M = 0.6   # v41p DESIGN: soldier body clearance for waypoint segments (collision radius UNVERIFIED)


# v58z (s7t47: bot40 / bot33 stood 50 s at (573, 859), bot16 looped 'PRE EXIT' at (646, 866)): a through-building link a bot failed (link_bad,
# learned for every round from bld_learned.json) still CARRIED the point fields' values -> the descent's link step is skipped but no ground
# neighbour is lower = a basin at the link start. Offline Cassino: 137 basins in the 6 fields from the 55 links blocked at start, catchments up to
# 114709 cells (AxisBase), 71423 (AlliesBase, at (646, 863)), 3861-10050 (link 269/263/268/270 at (571, 859)). Fix: the fields that a bad link
# carries are rebuilt without the bad links (the nav file's exact model: 10/14 per step, +20/+8 wall penalty, deep water x SWIM, good links;
# offline 0 differing cells vs the file with no bad links, 0.30-0.39 s per field) - at start-up (cached in fields_clean.bin) and in slices
# mid-round; until a field is rebuilt a descent that ends in such a basin follows the metric field (no links -> no basins).
CLEAN_SWIM = 3                # = tools/navwater.py SWIM_MULT (cost of a step into deep water = 3 walking steps)
# s8t366 WADE COST (USER 2026-12-07 'Yes, fix it here'; facts and rule at tools/navwater.py WADE_FROM_M): meta['wade'] = per-cell extra walking cost of
# open cells in water 0.8-1.1+ m deep (up to a swim step) - added to the wall penalty table _pen (_build_pen / _pen_cell), so every field the brain
# makes (clean / open rebuilds, point fields) costs wading like the baked fields. Switch 'wadecost' (0 = the layer is ignored; tools/navwater.py
# then writes none at the next build)
# Review s8t366: (a) bridge / pier deck cells (deck_rim.json, self.deck) get no wading cost - the deck is above the water [V review: Market_Garden 2280,
# Anzio 1096, Wake 231 deck cells were at the full +20]; (b) with the layer, deep-water cells get WADE_WATER_PEN in _pen too - point_field / astar_step /
# threat._field_gen / the coarse graph have no swim branch (water = c + pen), so wading must never be dearer than swimming there; _clean_gen /
# _open_gen take their swim branch first (unchanged, = the baked fields); (c) wade_sync: a table built before the layer came (bf42brain's mid-round
# reload of a rebuilt file keeps the old _pen - never popped) gets it in place once (_pen_wade)
WADE_WATER_PEN = 20           # = tools/navwater.py WADE_PEN
try:
    from . import switches as _sw66
    WADECOST_ON = _sw66.flag("wadecost", True)
except Exception: WADECOST_ON = True
# s8t370 FASTNAV (server developer's start-up profile, for_burd/3_STARTUP_BREAKDOWN.md: _build_pen 84-109 s, _build_mask 19-22 s, NAVCLEAN 191 s on
# Guadalcanal, COARSE 13-28 s - pure-Python loops over every cell). fastnav 1: the wall-penalty table and the move mask in numpy (same bytes, checked
# offline on real maps), the start-up point-field rebuild (clean_start) as one scipy Dijkstra per field on the same cost graph (same values), the
# fields_clean.bin key on the nav file's CONTENT (crc) instead of its date, and the block graph kept per map (coarse_cache.pkl, keyed on the grid +
# wall-penalty bytes). Mid-round rebuilds stay sliced Python (one scipy call would hold a loop for seconds). fastnav 0 = all as before.
try: FASTNAV_ON = _sw66.flag("fastnav", True)
except Exception: FASTNAV_ON = True
COARSE_CACHE_VER = 1

def _np_grid(w, h, g):
    import numpy as np
    return np.frombuffer(bytes(g), dtype=np.uint8).reshape(h, w) != 0

def _mask_np(w, h, g, NB8):
    """= Nav._build_mask loop: per open cell the bits of the allowed 8-neighbour moves (in the map, open, no corner cutting) -> bytearray, None without numpy"""
    try:
        import numpy as np; b = _np_grid(w, h, g)
    except Exception: return None
    P = np.ones((h + 2, w + 2), dtype=bool); P[1:-1, 1:-1] = b
    def bl(ox, oz): return P[1 + oz:1 + oz + h, 1 + ox:1 + ox + w]   # blocked at (x+ox, z+oz); outside the map = blocked
    m = np.zeros((h, w), dtype=np.uint8)
    for j, (ox, oz, _c) in enumerate(NB8):
        ok = ~bl(ox, oz)
        if ox and oz: ok &= ~bl(ox, 0) & ~bl(0, oz)
        m |= ok.astype(np.uint8) << j
    m[b] = 0
    return bytearray(m.tobytes())

def _pen_np(w, h, g, wade, water):
    """= Nav._build_pen loop before its extra_pen step: +20 with a blocked cell (or the map edge) within 1 cell, +8 within 2, + the wading cost
    (wade[k], else WADE_WATER_PEN on deep water) capped at 255, 0 on blocked cells -> bytearray, None without numpy"""
    try:
        import numpy as np; b = _np_grid(w, h, g)
    except Exception: return None
    P = np.ones((h + 4, w + 4), dtype=bool); P[2:-2, 2:-2] = b
    n1 = np.zeros((h, w), dtype=bool); n2 = np.zeros((h, w), dtype=bool)
    for oz in range(-2, 3):
        for ox in range(-2, 3):
            s = P[2 + oz:2 + oz + h, 2 + ox:2 + ox + w]
            if max(abs(ox), abs(oz)) <= 1: n1 |= s
            n2 |= s
    pen = np.where(n1, 20, np.where(n2, 8, 0)).astype(np.int32)
    if wade is not None:
        wd = np.frombuffer(bytes(wade), dtype=np.uint8).reshape(h, w).astype(np.int32)
        add = wd
        if water is not None:
            wt = np.frombuffer(bytes(water), dtype=np.uint8).reshape(h, w)
            add = np.where(wd > 0, wd, np.where(wt > 0, WADE_WATER_PEN, 0))
        pen = np.minimum(255, pen + add)
    pen[b] = 0
    return bytearray(pen.astype(np.uint8).tobytes())
CLEAN_BUDGET_S = 0.003       # [D] mid-round rebuild slice per brain loop
CLEAN_CHUNK = 300             # heap pops between budget checks
CLEAN_VER = 2                 # v59z209: + the cells shut at start (doors / wire gates, brainlib/breach.py) in the fields_clean.bin key
# v59z209 GRID CHANGES REACH THE FIELDS (USER 2026-11-29 Omaha quick test 17:20: 'Bots still not going up the other bunker and practically all going up
# the left bunker and getting slaughtered ... No allied bots should stay loitering on the beach'). FACTS [V bf42brain.log 17:20-17:28, Maps/<level>/
# fields_clean.bin, replay_20261129-172022 (session scratchpad rep_loiter.py)]: brainlib/breach.py blocks the two omaha_bdoor slabs and the gate coil 86
# at start, then clean_start rebuilt all 5 point fields with them shut ('NAVCLEAN start: 5 of 5 ... rebuilt'): commandpost / german_base reached no
# beach cell, east_bunker 126 cells in all. DOORSTATE door 1 OPEN 17:23:30, door 0 OPEN 17:23:59, WIREGONE coil 86 17:24:29 opened the grid cells only -
# restore_links returned 0 (the door links are never in link_bad), the move masks / wall penalties / coarse graph stayed as built, so every point field
# stayed shut to the end: 553 OBJNOWAY (t2 'commandpost from (968.7,1133.4)' at the west door 48 s after it opened), every Allied east_bunker attacker
# re-picked, the bunker route spread (v59z207 LINKROUTE) found no passage and never logged, 9-27 Allied soldiers stood on the beach in every 30 s
# window, 12 of 13 lives that got off it went through the west bunker. RULES: grid_changed(cells) patches the masks / penalties around changed cells,
# gives opened cells to the coarse graph, and rebuilds EVERY point field from the live grid in slices (REGRID_BUDGET_S per loop, ~1.1 s of work on
# Omaha); grid_ver counts changes (threat.py rebuilds its fields), fields_ver counts finished rebuilds; clean_start rebuilds every field the cells
# shut at start (shut_cells) touch; restore_links rebuilds from the live grid too (field0 = as loaded = every door open) [D budget]
REGRID_BUDGET_S = 0.005
# v59z220 OPENING-ONLY REBUILD (USER 2026-12-01 Omaha test 02:30: 'Allied bots don't seem to recognize when you blow up objects (i.e. bangalore on the
# bunker doors)'). FACT [V bf42brain.log]: every NAVREGRID of the round took 16.1-17.2 s (5 fields from scratch, 324k cells each) - the bots went on by the
# fields with the door shut until then. A blast only OPENS cells / links, so values only fall: the running fields are kept and only what gets cheaper is
# re-made (Dijkstra from the cells round the change and the restored links' ends outwards, rising costs never occur) - the result is the same field
OPEN_BUDGET_S = 0.010
OPEN_SEED_R = 3                  # [D] cells round a change whose values start the wave (wall penalties change within 2 cells)
OPEN_FAR_R = 8   # [D] v58z3: m - second search radius for an open cell (s7t50 bot11 stood 54 s 4.2 m from the nearest open cell)

LAND_STEP = 8   # [D] v59z26: cells between land samples for swimmers outside the walking-map box
# v59z192 (s8t283 sim GuadalCanal, 64 bots: 11 swimmers 380-530 m out at sea for 200+ s, swim_exit_noland 8387 in 4 min, nearest_land 3407
# calls x 7 ms = the whole 80-ring search every time, loop ~190 ms; [V code] the v59z185 sea-crossing rule dropped the plan for a swim exit,
# found no land within rmax 80 m, the objective made a new plan, next tick the same - the swimmer never moved; the user's 2026-11-24 16:50
# Mimoyecques test had 'nearest land 111 m'): nearest_land(far=True) falls back to the nearest coarse land sample within FAR_LAND_M [D]
FAR_LAND_M = 1500.0
SHORE_IN_M = 2      # [D] v59z95: a swim exit lies this many cells from the nearest wet / deep-water cell (see nearest_land)
SHORE_EXTRA_R = 12  # [D] v59z95: rings searched past the first waterline cell for such an exit before the waterline cell is taken
SX_BAD_N, SX_GOOD_EXTRA_M, SX_GOOD_N = 2, 40.0, 2   # [D] v59z186 swim exits learned: stalls that make a spot bad (when > 2x its real exits) / a real exit is taken up to this much farther / real exits a spot needs to be preferred
SX_FIN = True   # s8t336 [D] guard: a learned real swim exit counts only in a cell some point's walking field reaches, never in a deck cell (note_exit / nearest_land;
# switch 'swimexitfin'). FACT [V scratchpad t336 test_s8t336 (G)]: the Foy 'good' exits (1018,1034-1038) x21 that r1-r6 booked while the brain ran without the
# deck rim DO have routes on the map as baked now (fin True; the rim cells x1015-1016 are blocked) - the guard changes nothing there; the r5 loop came from the
# missing rim data (brainlib/reload.py). [U] a building-map climb point in a rim cell (_swim_climb) is not refused.
SX_EXCL_M = 5.0   # [D] v59z225: a learned real exit within this of an excluded point (an exit this swimmer or his team stalled at, bf42brain TEAM STALL MEMORY) is skipped - was 3 m: [V s325_mimo2 + real r1 23:49:47] the quay keys (1126,948) (1130,950) (1134,952) lie 4.5 m apart and were tried one after the other
# v59z130 (USER pic 3 'bots running in and out of the water'). FACT [V replay 20261117-223529, Hellendoorn, water level 56.0]: soldier
# positions over wet cells, y - water level: 24635 samples at -0.5 (a swimmer floats there), then 463 / 151 / 178 / 181 at -0.4 / -0.3 / -0.2 /
# -0.1 and 200-336 per 0.1 m from 0.0 to +0.7 (men WADING in shallow water up a bank). The v58d rule 'below the level + 1.0 m' called every
# wading man a swimmer: the deep-water timer ran on (bot29 '142 s in deep water' while wading at a bank step) and the swim logic took over
# from his route. NOW: swimming = the body point below the water level - 0.35 m [D, between the float line and the waders]
SWIM_Y_M = -0.35

SOFT_RUN_MAX = 20   # [D] v59z146: cells of an evidence-opened run a stuck bot closes with the one it proved wrong (Nav.learn)
class Nav:
    def __init__(self, path):
        self.path = path; self.learned = {}   # v48x: learned blocked cells of this run (k -> stuck events)
        with open(path, "rb") as f: data = f.read()
        n = struct.unpack_from("<I", data, 0)[0]; self.meta = json.loads(data[4:4 + n].decode()); p = 4 + n
        self.x0, self.z0, self.w, self.h = self.meta["x0"], self.meta["z0"], self.meta["w"], self.meta["h"]
        sz = self.w * self.h; self.grid = data[p:p + sz]; p += sz
        self.cps = {k: tuple(v) for k, v in self.meta["cps"].items()}; self.field = {}
        for name in self.meta["order"]:
            a = array.array("H"); a.frombytes(data[p:p + 2 * sz]); p += 2 * sz; self.field[name] = a
        self.mfield = self.field   # v41p: metric walking distance (0.1 m); 'field' = what steering follows
        if "dist_order" in self.meta:   # v41p nav file: 'field' = walking COST with a wall penalty, then the metric fields
            self.mfield = {}
            for name in self.meta["dist_order"]:
                a = array.array("H"); a.frombytes(data[p:p + 2 * sz]); p += 2 * sz; self.mfield[name] = a
        # v49a (USER 2026-10-31: buildings in the pathfinding): through-building links (tools/bldlinks.py) = extra edges of the point fields;
        # ladj: cell -> [(other cell, cost 0.1 m, link index)]; link_bad: links that failed this run (descents skip them); wlink: set by
        # waypoint_f(links=True) when the descent's next step is a link -> (link index, from cell, to cell), else None
        self.links = self.meta.get("links", []); self.ladj = {}; self.link_bad = set(); self.wlink = None
        self.field0 = dict(self.field)   # v59z199: the point fields as loaded (restore_links; cleaning swaps arrays, never edits them in place)
        self.shut_cells = set(); self.grid_ver = 0; self.fields_ver = 0   # v59z209: cells shut at start (breach.py), grid changes / finished field rebuilds
        self.extra_pen = {}   # v59z218: cell -> extra walking cost (breach.py: the wreck wire of a blown gate - passable, it hurts), part of every wall penalty
        # v59z91 decks over water (Maps/<level>/deck_rim.json, tools/deckrim.py): cell index -> surface height of the deck the 2D cell means
        self.deck = {}; self.deck_h = 1.5
        try:
            dj_ = json.load(open(os.path.join(os.path.dirname(path), "deck_rim.json"))); self.deck_h = float(dj_.get("deck_h") or 1.5)
            x0_, z0_, w_, h_ = self.meta["x0"], self.meta["z0"], self.meta["w"], self.meta["h"]
            for key_, top_ in (dj_.get("deck") or {}).items():
                xx_, zz_ = (int(v_) for v_ in key_.split(","))
                if 0 <= xx_ - x0_ < w_ and 0 <= zz_ - z0_ < h_: self.deck[(zz_ - z0_) * w_ + (xx_ - x0_)] = float(top_)
        except (OSError, ValueError, KeyError, TypeError): pass
        # v59z186 SWIM EXITS LEARNED (USER 2026-11-24: 'a few bots in the sim were stuck against the German seawall around (1009, 994) after crossing by
        # boat ... please fix this'). FACTS [V 14 brain logs 2026-11-22..24 + 20 Mimoyecques replays, scratchpad swimexits.py / swimstall.py]: 330 brain
        # swim exits stalled at 177 spots - the Axis shore z 970-995 x 920-1060 most (40 at (1030,980), 20 at (1010,990), 11 at (950,980)): the nav has
        # no heights, so the nearest dry cell is often the top of a sea wall; soldiers (bots and the player) really left the water 165 times at 84
        # spots, e.g. (904-908,968-970) 6x, (952,984) 4x, (978,994) 3x on that same shore. Maps/<level>/swim_exits.json: '2 m cell' -> count of real
        # exits ('good', replays + this brain's runs) and of stalled brain exits ('bad'); nearest_land(learned=True) skips cells of a bad-dominant
        # spot and takes a good exit when it is at most SX_GOOD_EXTRA_M farther than the nearest dry cell [D]
        self.sx = {"good": {}, "bad": {}}; self.sx_run = {"good": {}, "bad": {}}; self.sx_badset = set()
        try:
            sj_ = json.load(open(os.path.join(os.path.dirname(path), "swim_exits.json")))
            for kind_ in ("good", "bad"):
                for key_, n_ in (sj_.get(kind_) or {}).items():
                    xx_, zz_ = (int(round(float(v_))) for v_ in key_.split(",")); self.sx[kind_][(xx_, zz_)] = int(n_)
        except (OSError, ValueError, KeyError, TypeError): pass
        for key_ in list(self.sx["bad"]): self._sx_mark(key_)
        self.water = None; self.water_info = self.meta.get("water_info")   # v57: deep-water cells opened for swimming (tools/navwater.py), bytes per cell
        if self.meta.get("water"):
            try:
                import zlib as _z, base64 as _b
                wb = _z.decompress(_b.b64decode(self.meta["water"]))
                if len(wb) == self.w * self.h: self.water = wb
            except Exception: self.water = None
        # v58d (tools/navwater.py WATER_VER 2): 'wet' = every cell whose terrain lies > 0.2 m under the water level (open or blocked); swimming and
        # exits use it (s7t25: open cells under the bridge / at the bank 0.3-3.3 m deep were picked as 'land'); wl = the level's water level
        self.wet = None; self.wl = (self.water_info or {}).get("level")
        if self.meta.get("wet"):
            try:
                import zlib as _z, base64 as _b
                wb = _z.decompress(_b.b64decode(self.meta["wet"]))
                if len(wb) == self.w * self.h: self.wet = wb
            except Exception: self.wet = None
        self.wade = None   # s8t366 WADE COST (tools/navwater.py WATER_VER 3)
        if WADECOST_ON and self.meta.get("wade"):
            try:
                import zlib as _z, base64 as _b
                wb = _z.decompress(_b.b64decode(self.meta["wade"]))
                if len(wb) == self.w * self.h: self.wade = wb
            except Exception: self.wade = None
            if self.wade is not None and any(self.wade[kk_] for kk_ in self.deck if 0 <= kk_ < len(self.wade)):   # review (a): decks are not wading ground
                self.wade = bytearray(self.wade)
                for kk_ in self.deck:
                    if 0 <= kk_ < len(self.wade): self.wade[kk_] = 0
        for li, l in enumerate(self.links):
            self.ladj.setdefault(l[0], []).append((l[1], l[2], li)); self.ladj.setdefault(l[1], []).append((l[0], l[2], li))

    def link_next(self, f, cur):
        """v49a: the link out of cell cur that a descent on field f should take (f[other] + cost below every grid step), else None
        -> (other cell, link index)"""
        if cur not in self.ladj: return None
        gx, gz = cur % self.w, cur // self.w; bg = INF * 2
        for ox, oz, c in ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14)):
            nx, nz = gx + ox, gz + oz
            if 0 <= nx < self.w and 0 <= nz < self.h and f[nz * self.w + nx] != INF: bg = min(bg, f[nz * self.w + nx] + c)
        best = None
        for o, c, li in self.ladj[cur]:
            if li in self.link_bad or f[o] == INF: continue
            if f[o] + c < bg and f[o] < f[cur] and (best is None or f[o] + c < best[0]): best = (f[o] + c, o, li)
        return (best[1], best[2]) if best else None

    def _build_mask(self):
        """v58z: per open cell a bit mask of the allowed 8-neighbour moves (in the map, open, no corner cutting); shared with threat.py"""
        if getattr(self, "_mask", None) is not None: return
        w, h, g = self.w, self.h, self.grid; mk = None
        NB8 = ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14))
        if FASTNAV_ON: mk = _mask_np(w, h, g, NB8)   # s8t370 FASTNAV: the same bytes in numpy (Gazala 16.5 s -> 0.12 s); None = no numpy
        if mk is not None:
            self._mask = mk; self._moves = tuple((1 << j, oz * w + ox, c) for j, (ox, oz, c) in enumerate(NB8)); return
        mk = bytearray(w * h)
        for k in range(w * h):
            if g[k]: continue
            gx, gz = k % w, k // w; m_ = 0
            for j, (ox, oz, c) in enumerate(NB8):
                a, b = gx + ox, gz + oz
                if 0 <= a < w and 0 <= b < h and not g[b * w + a] and not (ox and oz and (g[gz * w + a] or g[b * w + gx])): m_ |= 1 << j
            mk[k] = m_
        self._mask = mk; self._moves = tuple((1 << j, oz * w + ox, c) for j, (ox, oz, c) in enumerate(NB8))

    def bad_carried(self, f, bad):
        """v58z: True when a link in bad carries a value of field f (f[a] + cost == f[b] either way) -> f has wrong values / a basin there"""
        for li in bad:
            if not (0 <= li < len(self.links)): continue
            l = self.links[li]; fa, fb, c = f[l[0]], f[l[1]], l[2]
            if fa != INF and fb != INF and (fa + c == fb or fb + c == fa): return True
        return False

    def _clean_fields_sp(self, names, bad):
        """s8t370 FASTNAV: the point fields of _clean_gen for every name in names on one scipy graph -> {name: array('H')}, or None (no numpy / scipy,
        a link cost that is not a positive whole number, an error). Graph = _clean_gen's: from an open cell k along each allowed move (mask bit) to m
        at c * CLEAN_SWIM on deep water, else c + pen[m]; along every link not in bad to an open end at the link's cost. A link that doubles a grid
        move keeps only the cheaper of the two (scipy would add duplicate entries)."""
        try:
            import numpy as np
            from scipy.sparse import csr_matrix
            from scipy.sparse.csgraph import dijkstra
        except Exception: return None
        try:
            self._build_mask(); self._build_pen()
            w, h = self.w, self.h; N = w * h
            mk = np.frombuffer(bytes(self._mask), dtype=np.uint8); pen = np.frombuffer(bytes(self._pen), dtype=np.uint8)
            g = np.frombuffer(bytes(self.grid), dtype=np.uint8); wat = np.frombuffer(bytes(self.water), dtype=np.uint8) if self.water is not None else None
            moves = self._moves; off_j = {off: j for j, (_b, off, _c) in enumerate(moves)}
            lk = {}   # (from, to) -> cheapest link cost
            for li, l in enumerate(self.links):
                if li in bad: continue
                a, b, c = l[0], l[1], l[2]
                if not isinstance(c, int) or c <= 0: return None
                for p, q in ((a, b), (b, a)):
                    if not (0 <= p < N and 0 <= q < N) or g[q]: continue
                    if (p, q) not in lk or c < lk[(p, q)]: lk[(p, q)] = c
            over = {}   # move j -> {from cell: link cost} where a link is cheaper than that grid move
            for (p, q), c in list(lk.items()):
                j = off_j.get(q - p)
                if j is None or not (mk[p] & moves[j][0]) or abs((q % w) - (p % w)) > 1: continue
                bit, off, cm = moves[j]; gc = cm * CLEAN_SWIM if wat is not None and wat[q] else cm + int(pen[q])
                del lk[(p, q)]
                if c < gc: over.setdefault(j, {})[p] = c
            rows, cols, wts = [], [], []
            for j, (bit, off, c) in enumerate(moves):
                src = np.flatnonzero(mk & bit).astype(np.int64); dst = src + off
                cost = c + pen[dst].astype(np.float64)
                if wat is not None: cost = np.where(wat[dst] != 0, float(c * CLEAN_SWIM), cost)
                if j in over:
                    ps = np.fromiter(over[j].keys(), dtype=np.int64); pos = np.searchsorted(src, ps); cost[pos] = np.fromiter(over[j].values(), dtype=np.float64)
                rows.append(src.astype(np.int32)); cols.append(dst.astype(np.int32)); wts.append(cost)
            if lk:
                rows.append(np.fromiter((p for p, _q in lk), dtype=np.int32)); cols.append(np.fromiter((q for _p, q in lk), dtype=np.int32))
                wts.append(np.fromiter(lk.values(), dtype=np.float64))
            G = csr_matrix((np.concatenate(wts), (np.concatenate(rows), np.concatenate(cols))), shape=(N, N)); del rows, cols, wts
            out = {}
            for name in names:
                cx, cz = self.meta["cps"][name][:2]; seeds = []
                for z in range(int(cz - 4), int(cz + 5)):
                    for x in range(int(cx - 4), int(cx + 5)):
                        gx, gz = x - self.x0, z - self.z0
                        if 0 <= gx < w and 0 <= gz < h and not g[gz * w + gx] and (x - cx) ** 2 + (z - cz) ** 2 <= 16: seeds.append(gz * w + gx)
                if not seeds: out[name] = array.array("H", bytes([0xFF]) * (2 * N)); continue
                d = dijkstra(G, directed=True, indices=seeds, min_only=True)
                f = np.where(np.isinf(d), INF, np.minimum(d, 65534)).astype(np.uint16)
                a_ = array.array("H"); a_.frombytes(f.tobytes()); out[name] = a_
            return out
        except Exception as e_:
            try: self._log(f"NAVCLEAN scipy path failed {e_!r} - Python rebuild")
            except Exception: pass
            return None

    def _clean_gen(self, name, bad):
        """v58z: point field toward control point name without the links in bad (nav file model, see CLEAN_*); yields every CLEAN_CHUNK pops,
        returns the array"""
        import heapq
        self._build_mask(); self._build_pen()
        w, h, g, mk, mv, pen, wat = self.w, self.h, self.grid, self._mask, self._moves, self._pen, self.water
        cx, cz = self.meta["cps"][name][:2]; d = array.array("I", [0xFFFFFFFF]) * (w * h); pq = []
        for z in range(int(cz - 4), int(cz + 5)):
            for x in range(int(cx - 4), int(cx + 5)):
                gx, gz = x - self.x0, z - self.z0
                if 0 <= gx < w and 0 <= gz < h and not g[gz * w + gx] and (x - cx) ** 2 + (z - cz) ** 2 <= 16: d[gz * w + gx] = 0; pq.append((0, gz * w + gx))
        heapq.heapify(pq); ladj = self.ladj; pop, push = heapq.heappop, heapq.heappush; n = 0
        while pq:
            dd, k = pop(pq); n += 1
            if n % CLEAN_CHUNK == 0: yield None
            if dd > d[k]: continue
            m_ = mk[k]
            for bit, off, c in mv:
                if m_ & bit:
                    m = k + off; nd = dd + (c * CLEAN_SWIM if wat is not None and wat[m] else c + pen[m])
                    if nd < d[m]: d[m] = nd; push(pq, (nd, m))
            if k in ladj:
                for m, c, li in ladj[k]:
                    if li in bad or g[m]: continue
                    nd = dd + c
                    if nd < d[m]: d[m] = nd; push(pq, (nd, m))
        out = array.array("H", bytes(2 * w * h))
        for i0 in range(0, w * h, 10 * CLEAN_CHUNK):   # sliced too (one 328k-cell conversion = a slow loop)
            for q in range(i0, min(w * h, i0 + 10 * CLEAN_CHUNK)):
                v = d[q]; out[q] = INF if v == 0xFFFFFFFF else (v if v < 65534 else 65534)
            yield None
        return out

    def _clean_key(self, bad):
        try:
            import zlib as _z
            st = os.stat(self.path); shut_ = _z.crc32(",".join(str(k) for k in sorted(self.shut_cells)).encode()) if self.shut_cells else 0
            k_ = {"ver": CLEAN_VER, "nav_size": st.st_size, "nav_mtime": int(st.st_mtime), "bad": sorted(bad), "order": list(self.field), "shut": shut_}
            if FASTNAV_ON:   # s8t370: the nav file's content, not its date (a learning bake that rewrites the same bytes, a copy to another PC)
                if getattr(self, "_nav_crc", None) is None:
                    with open(self.path, "rb") as f_: self._nav_crc = _z.crc32(f_.read())
                del k_["nav_mtime"]; k_["nav_crc"] = self._nav_crc
            if getattr(self, "wade", None) is not None: k_["wade"] = 1   # s8t366: fields made with the wading cost (switch wadecost 0 -> another key)
            return k_
        except OSError: return None

    def _shut_touched(self, f):
        """v59z209: point field f gives a value to a cell shut at start (or to a link end on one) -> its loaded values run through a shut door / gate"""
        for k in self.shut_cells:
            if 0 <= k < len(f) and f[k] != INF: return True
        return False

    def keep_cps(self, names):
        """s8t347 (rule ROUND POINTS at brainlib/level.py): only these points stay (cps + their fields; the others' fields are freed) -> the names
        dropped. Called once at load, before anything reads the fields; an empty keep set changes nothing."""
        names = set(names or ()); drop = [k for k in self.cps if k not in names]
        if not names or not drop or not (names & set(self.cps)): return []
        for k in drop:
            self.cps.pop(k, None); self.field.pop(k, None); self.mfield.pop(k, None); self.field0.pop(k, None)
        return drop

    def clean_start(self, log=print):
        """v58z: at brain start (after the learned bad links are loaded): every point field a bad link carries is rebuilt now, or read from
        Maps/<Level>/fields_clean.bin when that file was written for the same nav file and the same bad links -> number of fields replaced.
        v59z209: also every field that reaches a cell shut at start (shut_cells: doors / wire gates, brainlib/breach.py)"""
        self.clean_n = getattr(self, "clean_n", 0); self.basin_n = getattr(self, "basin_n", 0); self._log = log
        bad = frozenset(self.link_bad); self._clean_bad = bad; self._cjob = None
        if isinstance(self.field, dict): self._build_mask(); self._build_pen()   # tables for mid-round rebuilds built now, not mid-game
        if (not bad and not self.shut_cells) or not isinstance(self.field, dict): return 0
        todo = [n for n in self.field if (bad and self.bad_carried(self.field[n], bad)) or (self.shut_cells and self._shut_touched(self.field[n]))]
        if not todo: log(f"NAVCLEAN start: {len(bad)} bad links / {len(self.shut_cells)} shut cells carry no point field"); return 0
        fp = os.path.join(os.path.dirname(self.path), "fields_clean.bin"); key = self._clean_key(bad); sz = self.w * self.h
        try:
            data = open(fp, "rb").read(); n_ = struct.unpack_from("<I", data, 0)[0]; hd = json.loads(data[4:4 + n_]); p = 4 + n_
            if key is not None and hd.get("key") == key and len(data) == p + 2 * sz * len(hd["names"]):
                for name in hd["names"]:
                    a_ = array.array("H"); a_.frombytes(data[p:p + 2 * sz]); p += 2 * sz
                    if name in self.field: self.field[name] = a_; self.clean_n += 1
                log(f"NAVCLEAN start: {len(hd['names'])} point fields without {len(bad)} bad links read from fields_clean.bin"); return len(hd["names"])
        except (OSError, ValueError, KeyError, struct.error): pass
        t0 = time.time(); out = []
        sp_ = self._clean_fields_sp(todo, bad) if FASTNAV_ON else None   # s8t370: one scipy Dijkstra per field, the same values
        if sp_ is not None:
            for name in todo: self.field[name] = sp_[name]; out.append(name); self.clean_n += 1
            todo = []
        elif FASTNAV_ON: log("NAVCLEAN start: scipy path not available - rebuilding in Python")
        for name in todo:
            g_ = self._clean_gen(name, bad)
            try:
                while True: next(g_)
            except StopIteration as e_: self.field[name] = e_.value; out.append(name); self.clean_n += 1
        dt = time.time() - t0
        if key is not None:
            try:
                hdr = json.dumps({"key": key, "names": out, "note": "v58z point fields rebuilt without the learned bad through-building links (brainlib/nav.py clean_start)"}).encode()
                with open(fp + ".tmp", "wb") as f_:
                    f_.write(struct.pack("<I", len(hdr))); f_.write(hdr)
                    for name in out: f_.write(self.field[name].tobytes())
                os.replace(fp + ".tmp", fp)
            except OSError as e_: log(f"NAVCLEAN cache not written: {e_!r}")
        log(f"NAVCLEAN start: {len(out)} of {len(self.field)} point fields rebuilt without {len(bad)} bad links{' / with %d cells shut' % len(self.shut_cells) if self.shut_cells else ''} in {dt:.1f} s ({', '.join(out)})")
        return len(out)

    def restore_links(self, lis, first=()):
        """v59z199: through-building links that are good again (a breached bunker door) leave link_bad -> number of links restored.
        v59z209: every point field is rebuilt from the live grid (regrid) - the loaded fields (field0) have every door / gate open"""
        lis = set(lis) & self.link_bad
        if not lis: return 0
        self.link_bad -= lis
        self.regrid(why=f"links {sorted(lis)} back in use", first=first, links=lis)
        return len(lis)

    def _open_gen(self, name, cells, links, bad):
        """v59z220: point field name after cells (and through-building links) OPENED: the present values stay, what gets cheaper is re-made from the
        cells within OPEN_SEED_R of a change and both ends of the links (rules at OPEN_BUDGET_S); yields every CLEAN_CHUNK pops, returns the array"""
        import heapq
        self._build_mask(); self._build_pen()
        w, h, g, mk, mv, pen, wat = self.w, self.h, self.grid, self._mask, self._moves, self._pen, self.water
        f0 = self.field[name]; d = array.array("I"); seeds = set()   # INF (65535) stays the 'no route' value: a real cost is clipped at 65534
        for i0 in range(0, len(f0), 60 * CLEAN_CHUNK): d.fromlist(f0[i0:i0 + 60 * CLEAN_CHUNK].tolist()); yield None   # sliced (one 324k-cell conversion = 10+ ms)
        for k in cells:
            cx, cz = k % w, k // w
            for oz in range(-OPEN_SEED_R, OPEN_SEED_R + 1):
                for ox in range(-OPEN_SEED_R, OPEN_SEED_R + 1):
                    xx, zz = cx + ox, cz + oz
                    if 0 <= xx < w and 0 <= zz < h: seeds.add(zz * w + xx)
        for li in links:
            if 0 <= li < len(self.links): seeds.add(self.links[li][0]); seeds.add(self.links[li][1])
        for k in list(seeds):   # (a link into an opened cell was in use all along but ended in a shut one: its far end starts the wave)
            for m, c, li in self.ladj.get(k, ()): seeds.add(m)
        yield None
        pq = [(d[k], k) for k in seeds if not g[k] and d[k] != INF]
        heapq.heapify(pq); ladj = self.ladj; pop, push = heapq.heappop, heapq.heappush; n = 0
        while pq:
            dd, k = pop(pq); n += 1
            if n % CLEAN_CHUNK == 0: yield None
            if dd > d[k]: continue
            m_ = mk[k]
            for bit, off, c in mv:
                if m_ & bit:
                    m = k + off; nd = dd + (c * CLEAN_SWIM if wat is not None and wat[m] else c + pen[m])
                    if nd > 65534: nd = 65534
                    if nd < d[m]: d[m] = nd; push(pq, (nd, m))
            if k in ladj:
                for m, c, li in ladj[k]:
                    if li in bad or g[m]: continue
                    nd = min(65534, dd + c)
                    if nd < d[m]: d[m] = nd; push(pq, (nd, m))
        out = array.array("H")
        for i0 in range(0, len(d), 60 * CLEAN_CHUNK): out.fromlist(d[i0:i0 + 60 * CLEAN_CHUNK].tolist()); yield None
        return out

    def regrid(self, why="", log=None, first=(), cells=None, links=()):
        """v59z209: EVERY point field rebuilt from the live grid without the bad links, in slices (REGRID_BUDGET_S per clean_tick), swapped in one by
        one (the names in first first); fields_ver += 1 when all are done. A rebuild already running is replaced (it started from an older grid).
        v59z220: cells (all now open) / links only opened -> the opening-only rebuild (_open_gen), unless a from-scratch rebuild is under way or a link
        went bad since the last one (that one raises values)"""
        if not isinstance(self.field, dict): return
        log = log or getattr(self, "_log", None)
        fo_ = [n for n in first if n in self.field]
        run_ = getattr(self, "_cjob", None) is not None; op_ = self.__dict__.setdefault("_open", {"cells": set(), "links": set(), "on": False})
        soft_ = (cells is not None or links) and not any(self.grid[k] for k in (cells or ())) and (not run_ or op_["on"]) \
            and not (set(self.link_bad) - set(getattr(self, "_clean_bad", frozenset()))) and getattr(self, "_mask", None) is not None
        bad = frozenset(self.link_bad); self._clean_bad = bad; todo = list(dict.fromkeys(fo_ + list(self.field))); t0 = time.time()
        self.regrid_n = getattr(self, "regrid_n", 0) + 1
        if soft_:
            if not run_: op_["cells"] = set(); op_["links"] = set()   # (a running opening-only rebuild: its openings go on with the new ones)
            op_["cells"] |= set(cells or ()); op_["links"] |= set(links); op_["on"] = True
            cs_, ls_ = frozenset(op_["cells"]), frozenset(op_["links"])
            def job(todo=todo, bad=bad):
                for name in todo:
                    f_ = yield from self._open_gen(name, cs_, ls_, bad); self.field[name] = f_; self.clean_n = getattr(self, "clean_n", 0) + 1
                self.fields_ver += 1; op_["on"] = False
                if log: log(f"NAVREGRID {len(todo)} point fields opened up ({why}) in {time.time() - t0:.1f} s ({', '.join(todo)})")
            self._cjob = job(); self._cjob_budget = OPEN_BUDGET_S; self.open_n = getattr(self, "open_n", 0) + 1; return
        op_["on"] = False
        def job(todo=todo, bad=bad):
            for name in todo:
                f_ = yield from self._clean_gen(name, bad); self.field[name] = f_; self.clean_n = getattr(self, "clean_n", 0) + 1
            self.fields_ver += 1
            if log: log(f"NAVREGRID {len(todo)} point fields rebuilt from the live walking grid ({why}) in {time.time() - t0:.1f} s ({', '.join(todo)})")
        self._cjob = job(); self._cjob_budget = REGRID_BUDGET_S

    def regridding(self):
        """v59z209: a rebuild from the live grid (regrid) is running - a field with no route now may have one in a few seconds"""
        return getattr(self, "_cjob", None) is not None and getattr(self, "_cjob_budget", None) in (REGRID_BUDGET_S, OPEN_BUDGET_S)

    def _mask_cell(self, k):
        """v59z209: _build_mask for one cell"""
        w, h, g = self.w, self.h, self.grid
        if g[k]: return 0
        gx, gz = k % w, k // w; m_ = 0
        for j, (ox, oz, c) in enumerate(((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14))):
            a, b = gx + ox, gz + oz
            if 0 <= a < w and 0 <= b < h and not g[b * w + a] and not (ox and oz and (g[gz * w + a] or g[b * w + gx])): m_ |= 1 << j
        return m_

    def _pen_cell(self, kk):
        """v59z209: _build_pen for one cell"""
        w, h, g = self.w, self.h, self.grid
        if g[kk]: return 0
        xp_ = self.extra_pen.get(kk, 0)   # v59z218
        wd_ = getattr(self, "wade", None)
        if wd_ is not None:   # s8t366 WADE COST (+ review (b): deep water as dear as the deepest wading)
            xp_ += wd_[kk] if wd_[kk] else (WADE_WATER_PEN if self.water is not None and self.water[kk] else 0)
        cx, cz = kk % w, kk // w
        for r, pp in ((1, 20), (2, 8)):
            for oz in range(-r, r + 1):
                for ox in range(-r, r + 1):
                    if max(abs(ox), abs(oz)) != r: continue
                    xx, zz = cx + ox, cz + oz
                    if not (0 <= xx < w and 0 <= zz < h) or g[zz * w + xx]: return min(255, pp + xp_)
        return min(255, xp_)

    def wade_sync(self):
        """s8t366 review (c): a wall-penalty table built before the wading layer was loaded gets it in place (once) -> cells raised"""
        wd = getattr(self, "wade", None); pen = getattr(self, "_pen", None)
        if wd is None or pen is None or getattr(self, "_pen_wade", False): return 0
        if not isinstance(pen, bytearray): pen = self._pen = bytearray(pen)
        g, wat, n = self.grid, self.water, 0
        for kk in range(len(pen)):
            if g[kk]: continue
            a_ = wd[kk] or (WADE_WATER_PEN if wat is not None and wat[kk] else 0)
            if a_: pen[kk] = min(255, pen[kk] + a_); n += 1
        self._pen_wade = True
        return n

    def _cadd(self, a, b_):
        """v59z209: coarse edge a <-> b_ (rules of _build_coarse_c) unless there is one"""
        if a == b_ or any(m == b_ for m, _ in self._cadj[a]): return False
        w = self.w; ra, rb = self._crep[a], self._crep[b_]; d = 10.0 * math.hypot(ra % w - rb % w, ra // w - rb // w)
        self._cadj[a] = tuple(self._cadj[a]) + ((b_, int(d) + self._cpen[b_]),); self._cadj[b_] = tuple(self._cadj[b_]) + ((a, int(d) + self._cpen[a]),)
        return True

    def grid_changed(self, cells, why="", log=None, first=()):
        """v59z209 (rules at REGRID_BUDGET_S): walking-grid cells changed mid-round (a door blown / standing again, a wire gate gone) -> move masks
        within 1 cell and wall penalties within 2 cells patched, opened cells joined to the coarse graph (coarse fields re-made on demand), every
        point field rebuilt from the live grid (regrid), grid_ver += 1 -> number of coarse edges added"""
        cells = {k for k in cells if 0 <= k < self.w * self.h}
        if not cells: return 0
        w, h, g = self.w, self.h, self.grid
        closed_ = getattr(self, "_mask", None) is None or any(g[k] and self._mask[k] for k in cells)   # v59z220: the move masks still hold the state before this change
        n1, n2 = set(), set()
        for k in cells:
            cx, cz = k % w, k // w
            for oz in range(-2, 3):
                for ox in range(-2, 3):
                    xx, zz = cx + ox, cz + oz
                    if 0 <= xx < w and 0 <= zz < h:
                        n2.add(zz * w + xx)
                        if abs(ox) <= 1 and abs(oz) <= 1: n1.add(zz * w + xx)
        if getattr(self, "_mask", None) is not None:   # shared with threat.py (same bytearray)
            for k in n1: self._mask[k] = self._mask_cell(k)
        if getattr(self, "_pen", None) is not None:
            if not isinstance(self._pen, bytearray): self._pen = bytearray(self._pen)
            for k in n2: self._pen[k] = self._pen_cell(k)
        added = 0
        if hasattr(self, "_cn"):
            cn = self._cn; pend = [k for k in cells if not g[k] and cn[k] < 0]
            NB8 = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
            if pend and not isinstance(self._cadj, list): self._cadj = list(self._cadj)
            while pend:
                nxt = []
                for k in pend:
                    cx, cz = k % w, k // w; nb_ = []
                    for ox, oz in NB8:
                        nx, nz = cx + ox, cz + oz
                        if not (0 <= nx < w and 0 <= nz < h): continue
                        m = nz * w + nx
                        if g[m] or cn[m] < 0 or (ox and oz and (g[cz * w + nx] or g[nz * w + cx])): continue
                        nb_.append(cn[m])
                    if not nb_: nxt.append(k); continue
                    cn[k] = nb_[0]
                    for b_ in set(nb_): added += self._cadd(nb_[0], b_)
                if len(nxt) == len(pend):   # no opened cell touches the graph: a node of its own for the first, the rest may join it
                    k = nxt.pop(0); cn[k] = len(self._crep); self._crep.append(k); self._cpen.append(0); self._cadj.append(())
                pend = nxt
            for a_ in ("_cf", "_cfjob"): self.__dict__.pop(a_, None)   # coarse fields re-made on demand (_cfprev kept for arrays callers still hold)
        self.grid_ver += 1
        self.regrid(why=why or f"{len(cells)} cells changed", log=log, first=first, cells=(None if closed_ else {k for k in cells if not g[k]}))
        return added

    def clean_tick(self, log=None):
        """v58z: once per brain loop - links that became bad this round: the fields they carry are rebuilt in slices (CLEAN_BUDGET_S) and swapped in"""
        if not isinstance(self.field, dict): return
        if getattr(self, "_cjob", None) is None:
            if len(self.link_bad) == len(getattr(self, "_clean_bad", ())): return
            bad = frozenset(self.link_bad); new = bad - getattr(self, "_clean_bad", frozenset()); self._clean_bad = bad
            todo = [n for n in self.field if self.bad_carried(self.field[n], new)]
            if not todo: return
            def job(todo=todo, bad=bad):
                for name in todo:
                    f_ = yield from self._clean_gen(name, bad); self.field[name] = f_; self.clean_n = getattr(self, "clean_n", 0) + 1
                    if log: log(f"NAVCLEAN field {name} rebuilt without {len(bad)} bad links (mid-round)")
            self._cjob = job(); self._cjob_budget = CLEAN_BUDGET_S
        t0 = time.perf_counter(); bud_ = getattr(self, "_cjob_budget", CLEAN_BUDGET_S)
        while time.perf_counter() - t0 < bud_:
            try: next(self._cjob)
            except StopIteration: self._cjob = None; break

    def _bad_basin(self, f, cur):
        """v58z: cur is the start of a bad link that leads lower on f (the descent stopped there because the link is skipped)"""
        for o, c, li in self.ladj.get(cur, ()):
            if li in self.link_bad and f[o] < f[cur]: return True
        return False

    def under_deck(self, x, z, y):
        """v59z91: the soldier at (x, y, z) (y = body point, ~1 m above the feet) is in a deck cell but deck_h or more BELOW the deck's surface:
        on the bank / in the water under a bridge - the 2D cell means the deck above him"""
        if not self.deck or y is None: return False
        k = self._k(x, z); t = self.deck.get(k) if k is not None else None
        return t is not None and (y - 1.0) < t - self.deck_h

    def learn(self, x, z, y=None):
        """v48x (USER 2026-10-31, bot48 t96k: 33 s against a wall the 2D map calls open): a stuck bot's forward ray hit a static object here ->
        count it and mark the cell blocked for the rest of this run (waypoint line-of-sight checks then avoid it). Saved by save_learned();
        tools/navlearn.py bakes cells seen in >= 2 stuck events into the walking-cost fields offline. -> True if newly blocked."""
        k = self._k(x, z)
        if k is None: return False
        if y is not None and self.deck and k in self.deck and (y - 1.0) < self.deck[k] - self.deck_h: return False   # v59z91: seen from below the deck - not a fact about the deck
        # v59z198 (FH Omaha Charlie co-op 2026-11-28 FACT [V bf42brain.log 12:55:40]: 'LEARN bot5 wall 0.33 m ahead at (995.3,956.7) vt 0x008F6400 - new
        # block' = the raised ramp of the beached Lcvp_Omaha_2; a breakable bunker door is the same kind of thing): learn_skip(x, z) -> True for a spot
        # that is a movable / breakable object (brainlib/breach.py: door slabs, landing-craft hulls) - never a learned wall [D]
        if k in (self.__dict__.get("no_learn") or ()): self.learn_skipped = getattr(self, "learn_skipped", 0) + 1; return False   # v59z199: a static room's doorway / inside (hazards.build_obstacles 'open')
        sk_ = getattr(self, "learn_skip", None)
        if sk_ is not None:
            try:
                if sk_(x, z): self.learn_skipped = getattr(self, "learn_skipped", 0) + 1; return False
            except Exception: pass
        self.learned[k] = self.learned.get(k, 0) + 1
        if self.grid[k]: return False
        if not isinstance(self.grid, bytearray): self.grid = bytearray(self.grid)
        self.grid[k] = 1
        sf_ = getattr(self, "soft", None)
        if sf_:   # v59z146 (rule at navrules WALL LINES): a stuck bot proved an evidence-opened cell wrong -> the soft run it sits in (the longer of row /
            cx_, cz_ = self.x0 + k % self.w, self.z0 + k // self.w   # column, <= SOFT_RUN_MAX cells) closes for this run too
            if (cx_, cz_) in sf_:
                runs_ = []
                for ax_, az_ in ((1, 0), (0, 1)):
                    r_ = []
                    for sg_ in (1, -1):
                        n_ = 1
                        while n_ <= SOFT_RUN_MAX and (cx_ + sg_ * ax_ * n_, cz_ + sg_ * az_ * n_) in sf_: r_.append((cx_ + sg_ * ax_ * n_, cz_ + sg_ * az_ * n_)); n_ += 1
                    runs_.append(r_)
                for qx_, qz_ in max(runs_, key=len):
                    q_ = self._k(qx_ + 0.5, qz_ + 0.5)
                    if q_ is not None and not self.grid[q_]: self.grid[q_] = 1; self.soft_shut = getattr(self, "soft_shut", 0) + 1
        return True   # (the cost tables stay as loaded mid-round, as for any learned cell: the grid itself is what the searches test)

    @staticmethod
    def _sx_key(x, z): return (int(round(x / 2.0)) * 2, int(round(z / 2.0)) * 2)
    def _sx_mark(self, key):
        """v59z186: a 2 m spot is bad-dominant when SX_BAD_N+ stalls and more than twice its real exits (spot and its 8 neighbours)"""
        nb = [(key[0] + dx, key[1] + dz) for dx in (-2, 0, 2) for dz in (-2, 0, 2)]
        b_ = sum(self.sx["bad"].get(q, 0) for q in nb); g_ = sum(self.sx["good"].get(q, 0) for q in nb)
        if b_ >= SX_BAD_N and b_ > 2 * g_: self.sx_badset.add(key)
        else: self.sx_badset.discard(key)
    def sx_bad(self, x, z):
        k = self._sx_key(x, z); return any((k[0] + dx, k[1] + dz) in self.sx_badset for dx in (-2, 0, 2) for dz in (-2, 0, 2))
    def note_exit(self, x, z, ok):
        """v59z186: a real exit from the water (ok) or a stalled exit target at (x, z) - this run, saved by save_swim_exits. s8t336 (SX_FIN): a real exit
        in a deck cell, or in an open cell no point's walking field reaches (a dead-end strip), is refused -> False (a blocked cell is booked as before:
        a climb over a wall the map calls blocked; nearest_land never sends a swimmer there)"""
        if ok and SX_FIN:
            q_ = self._k(x, z)
            if q_ is not None and (q_ in self.deck or (not self.grid[q_] and not self.fin_any(q_))): return False
        k = self._sx_key(x, z); kind = "good" if ok else "bad"
        self.sx[kind][k] = self.sx[kind].get(k, 0) + 1; self.sx_run[kind][k] = self.sx_run[kind].get(k, 0) + 1
        for dx in (-2, 0, 2):
            for dz in (-2, 0, 2):
                if (k[0] + dx, k[1] + dz) in self.sx["bad"]: self._sx_mark((k[0] + dx, k[1] + dz))
    def save_swim_exits(self):
        """v59z186: merge this run's swim exits into swim_exits.json next to the nav file"""
        if not (self.sx_run["good"] or self.sx_run["bad"]): return None
        fp = os.path.join(os.path.dirname(self.path), "swim_exits.json")
        try: old = json.load(open(fp))
        except (OSError, ValueError): old = {"note": "v59z186 swim exits: '2 m cell x,z' -> count; good = a soldier left the water there, bad = a brain exit stalled there"}
        for kind in ("good", "bad"):
            c = old.setdefault(kind, {})
            for (x, z), n in self.sx_run[kind].items(): key = f"{x},{z}"; c[key] = c.get(key, 0) + n
        with open(fp, "w", newline="\n") as fh: json.dump(old, fh, indent=0)
        return fp
    def save_learned(self):
        """merge this run's learned cells (world cell x,z -> stuck events) into learned_blocks.json next to the nav file"""
        if not self.learned: return None
        fp = os.path.join(os.path.dirname(self.path), "learned_blocks.json")
        try: old = json.load(open(fp))
        except (OSError, ValueError): old = {"note": "v48x learned blocked cells: 'x,z' world 1 m cell -> stuck events (tools/navlearn.py)", "cells": {}}
        c = old.setdefault("cells", {})
        for k, n in self.learned.items():
            key = f"{self.x0 + k % self.w},{self.z0 + k // self.w}"; c[key] = c.get(key, 0) + n
        json.dump(old, open(fp, "w"), indent=0); return fp

    def in_water(self, x, z):
        """v57: (x, z) lies in a deep-water cell (swimming)"""
        if self.water is None: return False
        k = self._k(x, z); return bool(k is not None and self.water[k])
    def is_wet(self, x, z):
        """v58d: terrain under the water level (wet mask; the v57 deep-water layer when the file has no wet mask)"""
        m = self.wet if self.wet is not None else self.water
        if m is None: return False
        k = self._k(x, z); return bool(k is not None and m[k])
    def swimming(self, x, z, y=None):
        """v58d: a soldier at (x, y, z) is in the water: a wet cell and the body below water level + SWIM_Y_M (a bot on a bridge deck over a
        wet cell is not) [D; U the body height of a swimmer]"""
        if self._k(x, z) is None:   # v59z26 (offline sim: a bot in the sea outside the walking-map box never swam): outside the box only the
            return y is not None and self.wl is not None and self.water is not None and y < self.wl + SWIM_Y_M   # body height decides [D]
        if not self.is_wet(x, z): return False
        return y is None or self.wl is None or y < self.wl + SWIM_Y_M   # v59z130: SWIM_Y_M -0.35 (see its definition)
    def box_entry(self, x, z, rmax=80):
        """v59z90: for a point OUTSIDE the box - the nearest open, dry cell inside it (x, z) or None (nearest_land; a map without a water
        layer: ring search for an open cell from the nearest box-edge cell)"""
        if self.water is not None: return self.nearest_land(x, z, rmax)
        cx, cz = min(max(int(x) - self.x0, 0), self.w - 1), min(max(int(z) - self.z0, 0), self.h - 1)
        for r in range(0, rmax + 1):
            best = None
            for dz in range(-r, r + 1):
                for dx in ((-r, r) if abs(dz) != r else range(-r, r + 1)) if r else (0,):
                    a, b = cx + dx, cz + dz
                    if 0 <= a < self.w and 0 <= b < self.h and not self.grid[b * self.w + a]:
                        d = dx * dx + dz * dz
                        if best is None or d < best[0]: best = (d, b * self.w + a)
            if best: return (self.x0 + best[1] % self.w + 0.5, self.z0 + best[1] // self.w + 0.5)
        return None
    def _shore_clear(self, a, b, n):
        """v59z95: no wet / deep-water cell within n cells of cell (a, b) (the box edge counts as clear)"""
        w, wat, wet = self.w, self.water, self.wet
        for bb in range(max(0, b - n), min(self.h, b + n + 1)):
            o = bb * w
            for aa in range(max(0, a - n), min(w, a + n + 1)):
                if wat[o + aa] or (wet is not None and wet[o + aa]): return False
        return True
    def nearest_land(self, x, z, rmax=80, exclude=(), inland=SHORE_IN_M, learned=False, far=False):
        """v59z186: learned=True (swim exits) - cells of a bad-dominant learned spot are skipped, and a learned real exit (swim_exits.json) is
        taken when it is at most SX_GOOD_EXTRA_M farther than the cell found (rule at Nav.__init__ SWIM EXITS LEARNED)
        v59z192: far=True - no land within rmax -> the nearest coarse land sample within FAR_LAND_M (far_land)"""
        # v59z219 (FACT [V Mimoyecques 23:43-23:54]: 17 men off the map were all sent to (1220.5,953.5) / (1220.5,948.5), the nearest open cell of the map's
        # east edge - a 240-cell pocket no point's field reaches): land from which some point's walking field is finite first; any land only when none is
        # within reach
        r_ = self._nearest_land(x, z, rmax, exclude, inland, learned, True)
        if r_ is None and far: r_ = self.far_land(x, z, exclude, learned, True)
        if r_ is None: r_ = self._nearest_land(x, z, rmax, exclude, inland, learned)
        if r_ is None and far: r_ = self.far_land(x, z, exclude, learned)
        if not learned or not self.sx["good"]: return r_
        d0 = math.hypot(r_[0] - x, r_[1] - z) if r_ else float(rmax)
        best = None
        for (gx, gz), n in self.sx["good"].items():
            if n < SX_GOOD_N: continue
            d = math.hypot(gx - x, gz - z)
            if d > d0 + SX_GOOD_EXTRA_M or d > rmax or (best is not None and d >= best[0]): continue
            if self.sx_bad(gx, gz) or any((gx - ex) ** 2 + (gz - ez) ** 2 < SX_EXCL_M * SX_EXCL_M for ex, ez in exclude): continue   # v59z225: SX_EXCL_M (was 3 m)
            k = self._k(gx, gz)
            if k is None or self.grid[k] or k in self.deck: continue   # (a 'deep water' cell is allowed: [V sxdbg] the real exits at (980-996,996) lie in cells the water layer calls deep - soldiers stood up there)
            if SX_FIN and not self.fin_any(k): continue   # s8t336 [D] guard (rule at SX_FIN): a learned exit in a pocket no point's field reaches is not taken - as the v59z219 search above
            best = (d, (gx + 0.0, gz + 0.0))
        return best[1] if best else r_
    def fin_any(self, q):
        """v59z219: some point's walking field (bases included) is finite at cell q"""
        for f in self.field.values():
            if f[q] != INF: return True
        return not self.field
    def _nearest_land(self, x, z, rmax=80, exclude=(), inland=SHORE_IN_M, learned=False, fin=False):
        """v57: nearest open cell that is not deep water within rmax m (ring search) -> (x, z) cell centre or None;
        v58b: cells within 3 m of an 'exclude' point (an exit the swimmer could not climb out at) are skipped
        v59z95 (FACT [V s8t163 Market Garden log + map]: 331 swim_exit_stall, haz_swim_max_s 424; bot17 came 76 m to the exit (1229.5,998.5) = the
        first dry cell at the waterline, stood 0.7 m from its centre in the wet cell beside it (terrain 0.4 m under the water level, slope 22 deg,
        a player walked across that waterline at x 1197) - 'arrived' while still counted as a swimmer = booked as a stall, and every next exit was
        the waterline cell 3 m along the bank: 51 stalls between x 1229 and 1198, never 1 m further up the bank): the exit is the nearest such
        cell with NO wet / deep cell within 'inland' cells; a waterline cell is taken only when none lies within SHORE_EXTRA_R rings of it
        (pier, islet, narrow bank) [D]"""
        if self.water is None: return None
        k0 = self._k(x, z)
        if k0 is None:   # v59z26: outside the box -> search from the nearest box-edge cell (the swimmer heads into the mapped area)
            cx, cz = min(max(int(x) - self.x0, 0), self.w - 1), min(max(int(z) - self.z0, 0), self.h - 1)
        else: cx, cz = k0 % self.w, k0 // self.w
        fb = None; fb_r = 0
        for r in range(1, rmax + 1):
            if fb is not None and r > fb_r + SHORE_EXTRA_R: break
            best = None; bestf = None
            for dz in range(-r, r + 1):
                for dx in (-r, r) if abs(dz) != r else range(-r, r + 1):
                    a, b = cx + dx, cz + dz
                    if 0 <= a < self.w and 0 <= b < self.h:
                        q = b * self.w + a
                        if not self.grid[q] and not self.water[q] and not (self.wet is not None and self.wet[q]) and q not in self.deck and not any((self.x0 + a + 0.5 - ex) ** 2 + (self.z0 + b + 0.5 - ez) ** 2 < 9.0 for ex, ez in exclude) \
                                and not (fin and not self.fin_any(q)) \
                                and not (learned and self.sx_badset and self.sx_bad(self.x0 + a + 0.5, self.z0 + b + 0.5)):   # v59z91: not a deck cell (the land under / on a bridge is no way out of the water); v59z186: not a learned stall spot
                            d = dx * dx + dz * dz
                            if inland and not self._shore_clear(a, b, inland):
                                if fb is None and (bestf is None or d < bestf[0]): bestf = (d, q)
                                continue
                            if best is None or d < best[0]: best = (d, q)
            if best: return (self.x0 + best[1] % self.w + 0.5, self.z0 + best[1] // self.w + 0.5)
            if fb is None and bestf: fb = bestf[1]; fb_r = r
        if fb is not None: return (self.x0 + fb % self.w + 0.5, self.z0 + fb // self.w + 0.5)
        if k0 is None:   # v59z26 (fixtest Midway: 19 of 200 sea points outside the box had no land within rmax of the box edge): the nearest
            ok = [p for p in self._land_pts(fin) if not any((p[0] - ex) ** 2 + (p[1] - ez) ** 2 < 9.0 for ex, ez in exclude)]   # coarse land sample
            if ok: return min(ok, key=lambda p: (p[0] - x) ** 2 + (p[1] - z) ** 2)
        return None
    def _land_pts(self, fin=False):
        """coarse land sample: open, dry, not-deck cell centres every LAND_STEP cells (built once); fin (v59z219): only those with a finite walking field"""
        if fin:
            c_ = self.__dict__.get("_land_fin")
            if c_ is None or c_[0] != (getattr(self, "fields_ver", 0), getattr(self, "clean_n", 0)):
                c_ = self._land_fin = ((getattr(self, "fields_ver", 0), getattr(self, "clean_n", 0)), [p for p in self._land_pts() if self.fin_any(self._k(p[0], p[1]))])
            return c_[1]
        pts = self.__dict__.get("_land_sample")
        if pts is None:
            pts = self._land_sample = [(self.x0 + a + 0.5, self.z0 + b + 0.5) for b in range(0, self.h, LAND_STEP) for a in range(0, self.w, LAND_STEP)
                                       if not self.grid[b * self.w + a] and not self.water[b * self.w + a] and not (self.wet is not None and self.wet[b * self.w + a]) and (b * self.w + a) not in self.deck]
        return pts
    def far_land(self, x, z, exclude=(), learned=False, fin=False):
        """v59z192: the nearest coarse land sample within FAR_LAND_M of (x, z) that is not within 3 m of an 'exclude' point (nor, learned, in a
        learned stall spot) -> (x, z) or None (see FAR_LAND_M)"""
        if self.water is None: return None
        best = None; lim = FAR_LAND_M * FAR_LAND_M
        for p in self._land_pts(fin):
            d = (p[0] - x) ** 2 + (p[1] - z) ** 2
            if d > lim or (best is not None and d >= best[0]): continue
            if exclude and any((p[0] - ex) ** 2 + (p[1] - ez) ** 2 < 9.0 for ex, ez in exclude): continue
            if learned and self.sx_badset and self.sx_bad(p[0], p[1]): continue
            best = (d, p)
        return best[1] if best else None
    def _k(self, x, z):
        gx, gz = int(x) - self.x0, int(z) - self.z0
        return gz * self.w + gx if 0 <= gx < self.w and 0 <= gz < self.h else None

    def open_k(self, x, z, r=3):
        """cell index of (x, z), or the nearest open cell within r m (bots stand ~0.5 m from walls), else None."""
        k = self._k(x, z)
        if k is not None and not self.grid[k]: return k
        h_ = self.side_hint.get((x, z)) if k is not None else None   # v59z224: the side of the thin wall this man came from (sides_tick)
        if h_ is not None and not self.grid[h_] and max(abs(h_ % self.w - k % self.w), abs(h_ // self.w - k // self.w)) <= r: return h_
        best = None
        for oz in range(-r, r + 1):
            for ox in range(-r, r + 1):
                kk = self._k(x + ox, z + oz)
                if kk is not None and not self.grid[kk]:
                    # v59z146 (Fall Weiss tent: a bot at x 797.2 in a closed wall cell; the open cells at 796 and 798 were both 1 offset away and
                    # the first one found won - the one beyond the canvas sent it through the wall): the distance from the bot to the CELL CENTRE
                    d = (self.x0 + kk % self.w + 0.5 - x) ** 2 + (self.z0 + kk // self.w + 0.5 - z) ** 2
                    if best is None or d < best[0]: best = (d, kk)
        return best[1] if best else None

    # v59z224 THE SIDE OF A THIN WALL (USER 2026-12-01 'keep going until you fix everything'). FACTS [V jam324.py: 2121 real stuck places of 23 Omaha rounds put on the real shapes with the GEN 20 map]: camouflage
    # nets, sandbags and house walls are thinner than a 1 m cell; a man hugging one stands IN the blocked cell, the open cells of both sides are equally near ((1010.2,1775.5): net at z 1774.9, cell centres 1774.5 and
    # 1776.5) and the nearest centre decided - his way started on the far side, straight through the wall (base net 222 of 424 stucks of the 02:30 round). NOW [D]: every tick each man's last open cell is kept; while he
    # stands in a blocked cell it is carried along on its own side (steps between open cells, no corner cutting, SIDE_STEPS at most) and open_k answers with it for exactly his position. Lost (a teleport, a spawn inside,
    # an upper floor) -> the nearest cell as before
    SIDE_STEPS = 5
    side_hint = {}
    def sides_tick(self, men):
        """men [(key, x, z, on the ground?)] - all men on foot, once per brain tick"""
        sd = self.__dict__.setdefault("_sides", {}); out = {}; g = self.grid; w = self.w; seen = set()
        for i, x, z, low in men:
            seen.add(i); k = self._k(x, z)
            if k is None or not low: sd.pop(i, None); continue
            if not g[k]: sd[i] = k; continue
            s = sd.get(i)
            if s is None: continue
            if g[s] or max(abs(s % w - k % w), abs(s // w - k // w)) > 1:
                s = self._side_walk(s, k, x, z)
                if s is None: del sd[i]; continue
                sd[i] = s
            out[(x, z)] = s
        for i in [i for i in sd if i not in seen]: del sd[i]
        self.side_hint = out
    def _side_walk(self, s, k, x, z):
        """the open cell beside blocked cell k on the side of cell s (reached over open cells, no corner steps) nearest to (x, z), or None"""
        g = self.grid; w = self.w; h = self.h; cx = k % w; cz = k // w
        if max(abs(s % w - cx), abs(s // w - cz)) > self.SIDE_STEPS: return None
        lvl = [s]; vis = {s}; best = None
        for _ in range(self.SIDE_STEPS + 1):
            for c in lvl:
                if not g[c] and max(abs(c % w - cx), abs(c // w - cz)) <= 1:
                    d = (self.x0 + c % w + 0.5 - x) ** 2 + (self.z0 + c // w + 0.5 - z) ** 2
                    if best is None or d < best[0]: best = (d, c)
            if best is not None: return best[1]
            nx_ = []
            for c in lvl:
                gx = c % w; gz = c // w
                for ox, oz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                    ax = gx + ox; az = gz + oz
                    if not (0 <= ax < w and 0 <= az < h): continue
                    q = az * w + ax
                    if q in vis or g[q] or (ox and oz and (g[gz * w + ax] or g[az * w + gx])): continue
                    if max(abs(ax - cx), abs(az - cz)) > self.SIDE_STEPS: continue
                    vis.add(q); nx_.append(q)
            lvl = nx_
            if not lvl: return None
        return None

    def open_fin(self, x, z, f, r=OPEN_FAR_R):
        """v59z91b: the nearest open cell within r m whose value on field f is finite (a bot in / beside an open pocket that no route reaches -
        s8t163: house spawns next to cells opened inside the footprint - is planned from the nearest cell that HAS a route), else None"""
        best = None
        for oz in range(-r, r + 1):
            for ox in range(-r, r + 1):
                kk = self._k(x + ox, z + oz)
                if kk is not None and not self.grid[kk] and f[kk] != INF:
                    d = ox * ox + oz * oz
                    if best is None or d < best[0]: best = (d, kk)
        return best[1] if best else None

    def dist(self, name, x, z):
        """walking distance in m to control point 'name' (None off the map)."""
        k = self.open_k(x, z)
        if k is None: k = self.open_k(x, z, OPEN_FAR_R)   # v58z3 (s7t50 bot11: no open cell within 3 m -> OBJNONE 1495 ticks at (529.4, 494.2))
        v = self.mfield[name][k] if k is not None else INF
        if v == INF and k is not None and self.mfield is not self.field: v = self.field[name][k]
        if v == INF:   # v59z91b: an open cell without a route (pocket) or no open cell near -> the nearest cell that has one
            k2 = self.open_fin(x, z, self.field[name])
            if k2 is not None:
                v = self.mfield[name][k2]
                if v == INF: v = self.field[name][k2]
        # v58z2 (s7t49 FACT: bot28 stood 140 s with NO plan at (559.7, 827.2), 19.5 m above the terrain (a deck over wet ground): the metric field
        # leaves deep-water cells out -> INF there for every point -> objective_pick None every time, the watchdog re-picked 5x for nothing) ->
        # the walking-cost field (swim cost, building links) gives the distance where the metric one has none (as waypoint_f's remaining distance)
        return None if v == INF else v / 10.0

    def _los(self, k1, k2):
        # v59z193 (lanes._cchain 70 % of a lane choice, all in here): the same cells in the same order, without the per-step tuples / attribute reads
        w = self.w; g = self.grid; fl = math.floor; ce = math.ceil
        x1, z1, x2, z2 = k1 % w, k1 // w, k2 % w, k2 // w; dx, dz = x2 - x1, z2 - z1
        n = max(abs(dx), abs(dz)); ca, cb = x1, z1
        for s in range(1, n + 1):
            x = x1 + dx * s / n; z = z1 + dz * s / n; a = fl(x + 0.5); b = fl(z + 0.5)
            if g[b * w + a] or g[fl(z) * w + fl(x)] or g[ce(z) * w + ce(x)]: return False
            if a != ca and b != cb and (g[cb * w + a] or g[b * w + ca]): return False   # v59z222: not between two cells that touch at a corner
            ca = a; cb = b
        return True

    def _clear(self, x1, z1, x2, z2, r=CLEAR_M, step=0.5):
        """v41p: the straight segment (x1,z1)->(x2,z2) keeps >= r m from every blocked 1 m cell (soldier body clearance).
        Samples every step m; each sample checks the 3x3 cells around it (r < 1 m)."""
        dx, dz = x2 - x1, z2 - z1; L = math.hypot(dx, dz); n = max(1, int(L / step)); g = self.grid; w = self.w
        for s in range(n + 1):
            px = x1 + dx * s / n - self.x0; pz = z1 + dz * s / n - self.z0; cx, cz = int(px), int(pz)
            for oz in (-1, 0, 1):
                zz = cz + oz
                if zz < 0 or zz >= self.h: return False
                ez = 0.0 if zz <= pz < zz + 1 else min(abs(pz - zz), abs(pz - zz - 1))
                if ez >= r: continue
                for ox in (-1, 0, 1):
                    xx = cx + ox
                    if xx < 0 or xx >= w: return False
                    if not g[zz * w + xx]: continue
                    ex = 0.0 if xx <= px < xx + 1 else min(abs(px - xx), abs(px - xx - 1))
                    if ex * ex + ez * ez < r * r: return False
        return True

    def escape(self, x, z, back_hd=None, rmax=3.0, need=0.8):
        """v41u: nearest point within rmax m (rings 0.5 m apart, 30 deg steps) that keeps >= need m from every blocked cell, else
        1.5 m opposite back_hd (deg), else None. For a bot wedged against / inside pathmap geometry."""
        r = 0.5
        while r <= rmax + 1e-6:
            best = None
            for a in range(0, 360, 30):
                px, pz = x + r * math.sin(math.radians(a)), z + r * math.cos(math.radians(a))
                if self._clear(px, pz, px, pz, r=need): best = (px, pz); break
            if best: return best
            r += 0.5
        if back_hd is not None:
            return (x - 1.5 * math.sin(math.radians(back_hd)), z - 1.5 * math.cos(math.radians(back_hd)))
        return None

    def local_path(self, x, z, tx, tz, margin=8, maxcells=4000):
        """v41x: A* on the 1 m grid from the bot to (tx, tz) inside their bounding box + margin m (8-neighbour, no corner cutting,
        wall penalty +20 / +8 like buildnav2). -> list of cell indices start..goal, or None (unreachable / too far / off map)."""
        import heapq
        ks = self.open_k(x, z); kg = self.open_k(tx, tz, r=2)
        if ks is None or kg is None: return None
        w = self.w; g = self.grid
        sx, sz, gx, gz = ks % w, ks // w, kg % w, kg // w
        x0, x1 = max(0, min(sx, gx) - margin), min(w - 1, max(sx, gx) + margin)
        z0, z1 = max(0, min(sz, gz) - margin), min(self.h - 1, max(sz, gz) + margin)
        if (x1 - x0 + 1) * (z1 - z0 + 1) > maxcells: return None
        def pen(cx, cz):
            for r, p_ in ((1, 20), (2, 8)):
                for oz in range(-r, r + 1):
                    for ox in range(-r, r + 1):
                        if max(abs(ox), abs(oz)) != r: continue
                        xx, zz = cx + ox, cz + oz
                        if not (0 <= xx < w and 0 <= zz < self.h) or g[zz * w + xx]: return p_
            return 0
        dist = {ks: 0}; prev = {}; pq = [(0, ks)]
        while pq:
            f_, k = heapq.heappop(pq)
            if k == kg: break
            cx, cz = k % w, k // w; dk = dist[k]
            for ox, oz, c in ((1,0,10),(-1,0,10),(0,1,10),(0,-1,10),(1,1,14),(1,-1,14),(-1,1,14),(-1,-1,14)):
                nx, nz = cx + ox, cz + oz
                if not (x0 <= nx <= x1 and z0 <= nz <= z1): continue
                n = nz * w + nx
                if g[n] or (ox and oz and (g[cz * w + nx] or g[nz * w + cx])): continue
                nd = dk + c + pen(nx, nz)
                if nd < dist.get(n, 1 << 30):
                    dist[n] = nd; prev[n] = k
                    heapq.heappush(pq, (nd + 10 * max(abs(nx - gx), abs(nz - gz)), n))
        if kg not in dist: return None
        path = [kg]
        while path[-1] != ks: path.append(prev[path[-1]])
        return path[::-1]

    def path_wp(self, path, x, z):
        """v41x: farthest cell of path whose segment from (x, z) keeps CLEAR_M; else the next cell after the nearest one."""
        if not path: return None
        best_i = min(range(len(path)), key=lambda j: (path[j] % self.w + self.x0 + 0.5 - x) ** 2 + (path[j] // self.w + self.z0 + 0.5 - z) ** 2)
        for j in range(len(path) - 1, best_i, -1):
            cx, cz = self.x0 + path[j] % self.w + 0.5, self.z0 + path[j] // self.w + 0.5
            if self._clear(x, z, cx, cz): return (cx, cz, j)
        j = min(best_i + 1, len(path) - 1)
        return (self.x0 + path[j] % self.w + 0.5, self.z0 + path[j] // self.w + 0.5, j)

    def new_tick(self): self._budget = PF_POPS_PER_TICK; self._cbudget = CF_POPS_PER_TICK; self._prune_left = PRUNE_TICK_S   # v53h: coarse fields have their own budget   # v45a: one new field per loop; v48z3: a pop budget shared by all fields in progress; v59z193 PRUNE_TICK_S

    def _build_pen(self):
        """per-cell wall penalty (+20 next to a blocked cell, +8 within 2), built once"""
        if hasattr(self, "_pen"): return
        w, h, g = self.w, self.h, self.grid
        wd_ = getattr(self, "wade", None)
        pen = _pen_np(w, h, g, wd_, self.water) if FASTNAV_ON else None   # s8t370 FASTNAV: ring + wade steps in numpy, same bytes (Gazala 32 s -> 0.07 s)
        if pen is not None:
            self._pen_wade = wd_ is not None
            for kk in self.extra_pen:   # as below
                if 0 <= kk < w * h and not g[kk]: pen[kk] = self._pen_cell(kk)
            self._pen = pen; return
        if True:
            pen = bytearray(w * h)
            for kk in range(w * h):
                if g[kk]: continue
                cx, cz = kk % w, kk // w; p_ = 0
                for r, pp in ((1, 20), (2, 8)):
                    hit = False
                    for oz in range(-r, r + 1):
                        for ox in range(-r, r + 1):
                            if max(abs(ox), abs(oz)) != r: continue
                            xx, zz = cx + ox, cz + oz
                            if not (0 <= xx < w and 0 <= zz < h) or g[zz * w + xx]: hit = True; break
                        if hit: break
                    if hit: p_ = pp; break
                pen[kk] = p_
            wd_ = getattr(self, "wade", None)   # s8t366 WADE COST: the wading cost joins the table (cells in extra_pen get it from _pen_cell below)
            if wd_ is not None:
                wat_ = self.water
                for kk in range(w * h):
                    if g[kk]: continue
                    if wd_[kk]: pen[kk] = min(255, pen[kk] + wd_[kk])
                    elif wat_ is not None and wat_[kk]: pen[kk] = min(255, pen[kk] + WADE_WATER_PEN)   # review (b)
            self._pen_wade = wd_ is not None
            for kk in self.extra_pen:   # s8t337 review: extra walking costs set before the table was built (stuckaudit avoid cells at brain start; breach.py) - _pen_cell holds them
                if 0 <= kk < w * h and not g[kk]: pen[kk] = self._pen_cell(kk)
            self._pen = pen
        pen = self._pen

    def astar_xz(self, sx, sz, gx, gz, max_exp=5000):
        """v48w (USER 2026-10-31: bots HUNT a target nothing nearby can see): grid A* on the same cost model as point_field (10/14 per step +
        wall penalty, no corner cutting), from the open cell at (sx, sz) to the open cell nearest (gx, gz) (5 m search: targets often stand
        in blocked cells / buildings). -> list of (x, z) cell centres after line-of-sight pruning (start excluded), or None (no path within
        max_exp expansions [D] / off the map). v59z31: = astar_start + astar_step in one go (same search)."""
        j = self.astar_start(sx, sz, gx, gz, max_exp)
        if j is None: return None
        self.astar_step(j, 1 << 30, prune_s=1e9); return j["path"]   # v59z193: the pruning done in this call too (no slice)
    def astar_start(self, sx, sz, gx, gz, max_exp=5000):
        """v59z31 (s8t62 profile: 454 synchronous hunt searches 17.4 s, SLOW loops 0.25-0.58 s while hunting on Iwo Jima): the same A* as a
        job, advanced by astar_step a slice at a time -> job dict or None (no open start / goal cell)"""
        s, t = self.open_k(sx, sz), self.open_k(gx, gz, 5)
        if s is None or t is None: return None
        self._build_pen(); w = self.w; tx, tz = t % w, t // w
        return dict(s=s, t=t, tx=tx, tz=tz, best={s: 0}, prev={s: -1}, pq=[(int(10 * math.hypot(s % w - tx, s // w - tz)), 0, s)], n=0, max=max_exp, done=False, path=None)
    def astar_step(self, job, budget, prune_s=None):
        """advance an astar_start job by up to budget expansions -> True when finished (job['path'] = list of (x, z) or None).
        v59z193: the line-of-sight pruning of a found route runs in slices too (PRUNE_SLICE_S per call, PRUNE_TICK_S per brain loop for all
        jobs; prune_s = this call's own time limit instead, astar_xz: no limit)"""
        import heapq
        if job["done"]: return True
        if job.get("pr") is not None: return self._prune_step(job, prune_s)
        w, g, pen, h_ = self.w, self.grid, self._pen, self.h; t = job["t"]; tx, tz = job["tx"], job["tz"]
        best, prev, pq = job["best"], job["prev"], job["pq"]; n = job["n"]; n_end = n + budget; found = False
        nb = ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14))
        while pq:
            if n >= n_end: job["n"] = n; return False
            _, d, k = heapq.heappop(pq)
            if k == t: found = True; break
            if d > best.get(k, 1 << 30): continue
            n += 1
            if n > job["max"]: break
            cx, cz = k % w, k // w
            for ox, oz, c in nb:
                nx, nz = cx + ox, cz + oz
                if not (0 <= nx < w and 0 <= nz < h_): continue
                m = nz * w + nx
                if g[m] or (ox and oz and (g[cz * w + nx] or g[nz * w + cx])): continue
                nd = d + c + pen[m]
                if nd < best.get(m, 1 << 30): best[m] = nd; prev[m] = k; heapq.heappush(pq, (nd + int(10 * math.hypot(nx - tx, nz - tz)), nd, m))
        job["n"] = n
        if not found or t not in prev: job["done"] = True; return True
        chain = [t]
        while prev[chain[-1]] != -1: chain.append(prev[chain[-1]])
        chain.reverse()
        job["pr"] = dict(chain=chain, out=[], a=0, b=None)   # v59z193: pruned in _prune_step slices (the search result is final)
        return self._prune_step(job, prune_s)

    def _prune_step(self, job, prune_s=None):
        """v59z193 (s8t284 sim Market Garden SLOWPROF: 'objective_step 478 ms: hold_step 478 nav.astar_step 478' - a 40000-expansion hold-slot
        route found, then its greedy line-of-sight pruning (every later cell from the far end, one _los each) all in that call): the same greedy
        pruning resumed where the last call stopped -> True when job['path'] is set"""
        pr = job["pr"]; chain = pr["chain"]; out = pr["out"]; a = pr["a"]; b_ = pr["b"]; w = self.w
        if prune_s is None:
            sl_ = min(PRUNE_SLICE_S, getattr(self, "_prune_left", PRUNE_TICK_S))
            if sl_ <= 0.0: return False   # this loop's pruning time is used up: next loop
        else: sl_ = prune_s
        t0 = time.perf_counter(); t_end = t0 + sl_; fin = True
        while a < len(chain) - 1:   # greedy line-of-sight pruning (same _los as waypoint_f)
            if b_ is None: b_ = len(chain) - 1
            while b_ > a + 1 and not self._los(chain[a], chain[b_]):
                b_ -= 1
                if time.perf_counter() > t_end: fin = False; break
            if not fin: break
            out.append((self.x0 + chain[b_] % w + 0.5, self.z0 + chain[b_] // w + 0.5)); a = b_; b_ = None
            if a < len(chain) - 1 and time.perf_counter() > t_end: fin = False; break
        if prune_s is None: self._prune_left = getattr(self, "_prune_left", PRUNE_TICK_S) - (time.perf_counter() - t0)
        if not fin: pr["a"], pr["b"] = a, b_; return False
        job["path"] = out; job["done"] = True; job["pr"] = None; return True

    def point_field_now(self, k):
        """v49k: point_field(k) completed at once, ignoring the per-loop budget (start-up prewarm only)"""
        old = getattr(self, "_budget", None); self._budget = 1 << 30
        try: return self.point_field(k)
        finally:
            if old is None: del self._budget
            else: self._budget = old

    def point_field(self, k):
        """v45a: walking-COST field (0.1 m units, same model as the CP fields: 10/14 per step, +20 next to a blocked cell, +8 within 2,
        8-neighbour, no corner cutting) toward open cell k. Cached; None while not finished.
        v48z3 (t96o2: 24 SLOW loops of 0.22-0.25 s, 'plan' segment, OBJ/OBJHOLD - one whole-map Dijkstra per loop for lane via points): the
        Dijkstra runs in slices - at most PF_POPS_PER_TICK heap pops per brain loop over all fields in progress (new_tick() refills); a field
        is returned only when complete (callers already handle None as 'pending'). Same result as the one-shot version (offline md5 check)."""
        cache = self.__dict__.setdefault("_pf", {})
        if k in cache: return cache[k]
        jobs = self.__dict__.setdefault("_pfjob", {})
        if getattr(self, "_budget", PF_POPS_PER_TICK) <= 0: return None
        import heapq
        w, h, g = self.w, self.h, self.grid
        self._build_pen(); pen = self._pen
        if k not in jobs:
            f = array.array("H", [INF]) * (w * h); f[k] = 0; jobs[k] = (f, [(0, k)])
        f, pq = jobs[k]; n = 0; lim = self._budget if hasattr(self, "_budget") else 1 << 30
        nb = ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14))
        while pq and n < lim:
            d, kk = heapq.heappop(pq); n += 1
            if d > f[kk]: continue
            cx, cz = kk % w, kk // w
            for ox, oz, c in nb:
                nx, nz = cx + ox, cz + oz
                if not (0 <= nx < w and 0 <= nz < h): continue
                m = nz * w + nx
                if g[m] or (ox and oz and (g[cz * w + nx] or g[nz * w + cx])): continue
                nd = d + c + pen[m]
                if nd < f[m] and nd < INF: f[m] = nd; heapq.heappush(pq, (nd, m))
        if hasattr(self, "_budget"): self._budget -= n
        if pq: return None
        del jobs[k]; cache[k] = f
        return f

    # ---- v53f (USER 2026-11-01 "Lets do 1 & 3", option 1): COARSE start fields for the flank lane choice ----
    # Offline t53f (Tobruk): a plain 4 m grid (open when >= 25% open) joined cells across thin walls (74 of 150 sampled via paths had a hop with no
    # 1 m path within 800 A* expansions; the real detour 36-245 m). So the coarse graph is exact: a NODE = one connected piece (8-neighbour, no corner
    # cutting, as point_field) of the open 1 m cells inside a block of self.cm x self.cm cells (v53j: per map); an EDGE joins two nodes when any of their 1 m cells are
    # neighbours. The coarse graph therefore connects exactly what the 1 m grid connects.
    def _build_coarse(self):
        """built once (start-up). _cn[k] = node of open 1 m cell k (-1 blocked); _crep[n] = node's representative cell (wall-penalty-0 cell nearest
        the node's centre, else the nearest); _cpen[n] = block x the node's mean 1 m wall penalty; _cadj[n] = [(m, step cost 0.1 m)] with step
        cost = 10 x rep-to-rep distance + _cpen[m]. Built from the start-of-run grid (learned cells do not change it; paths use the live grid)."""
        if hasattr(self, "_cn"): return
        import time as _t
        t0 = _t.time()
        ck_ = self._coarse_cache_load() if FASTNAV_ON else None   # s8t370: the block graph kept per map (coarse_cache.pkl)
        if ck_ is not None:
            self.coarse_info = ck_ + f" (read from coarse_cache.pkl in {_t.time() - t0:.1f} s)"; return
        n_open = sum(1 for c in self.grid if not c)
        C = 1 if n_open <= COARSE_FINE_MAX else max(2, int(math.ceil(math.sqrt(n_open / COARSE_NODES_TARGET))))
        self._build_coarse_c(C)
        if C > 1 and len(self._cadj) > 1.5 * COARSE_NODES_TARGET:
            for a_ in ("_cn", "_crep", "_cpen", "_cadj"): delattr(self, a_)
            C += 1; self._build_coarse_c(C)
        self.cm = C; self.coarse_info = f"block {C} m ({'= the 1 m grid' if C == 1 else 'coarse'}), {len(self._cadj)} nodes from {n_open} open 1 m cells, built in {_t.time() - t0:.1f} s"
        if FASTNAV_ON: self._coarse_cache_save()

    def _coarse_key(self):
        """s8t370: what the block graph is made from - the grid and wall-penalty bytes (learned cells, wade, extra costs all show there) + the rules"""
        import zlib as _z
        self._build_pen()
        return {"ver": COARSE_CACHE_VER, "w": self.w, "h": self.h, "grid": _z.crc32(bytes(self.grid)), "pen": _z.crc32(bytes(self._pen)),
                "fine_max": COARSE_FINE_MAX, "target": COARSE_NODES_TARGET}

    def _coarse_cache_load(self):
        """-> coarse_info text when coarse_cache.pkl matches this map's grid / penalties (the graph set on self), else None"""
        try:
            import pickle
            with open(os.path.join(os.path.dirname(self.path), "coarse_cache.pkl"), "rb") as f_: d_ = pickle.load(f_)
            if d_.get("key") != self._coarse_key(): return None
            cn = array.array("i"); cn.frombytes(d_["cn"]); rp = array.array("i"); rp.frombytes(d_["crep"])
            if len(cn) != self.w * self.h: return None
            self._cn, self._crep, self._cpen, self._cadj, self.cm = cn, rp, list(d_["cpen"]), [tuple(map(tuple, a)) for a in d_["cadj"]], int(d_["cm"])
            return d_.get("info") or f"block {self.cm} m"
        except Exception: return None

    def _coarse_cache_save(self):
        try:
            import pickle
            fp = os.path.join(os.path.dirname(self.path), "coarse_cache.pkl")
            d_ = {"key": self._coarse_key(), "cn": self._cn.tobytes(), "crep": self._crep.tobytes(), "cpen": list(self._cpen), "cadj": self._cadj,
                  "cm": self.cm, "info": self.coarse_info, "note": "s8t370 block graph (brainlib/nav.py _build_coarse) - rebuilt when the key differs"}
            with open(fp + ".tmp", "wb") as f_: pickle.dump(d_, f_, protocol=4)
            os.replace(fp + ".tmp", fp)
        except Exception: pass

    def _build_coarse_c(self, C):
        self._build_pen(); w, h, g, pen = self.w, self.h, self.grid, self._pen
        cn = array.array("i", [-1]) * (w * h); reps = []; pens = []
        NB8 = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
        for bz in range(0, h, C):
            z1 = min(h, bz + C)
            for bx in range(0, w, C):
                x1 = min(w, bx + C)
                for zz in range(bz, z1):
                    for xx in range(bx, x1):
                        k0 = zz * w + xx
                        if g[k0] or cn[k0] >= 0: continue
                        nid = len(reps); cn[k0] = nid; st = [k0]; cells = []
                        while st:
                            kk = st.pop(); cells.append(kk); cx, cz = kk % w, kk // w
                            for ox, oz in NB8:
                                nx, nz = cx + ox, cz + oz
                                if not (bx <= nx < x1 and bz <= nz < z1): continue
                                m = nz * w + nx
                                if g[m] or cn[m] >= 0 or (ox and oz and (g[cz * w + nx] or g[nz * w + cx])): continue
                                cn[m] = nid; st.append(m)
                        mx = sum(c % w for c in cells) / len(cells); mz = sum(c // w for c in cells) / len(cells)
                        reps.append(min(cells, key=lambda c: (pen[c] > 0, (c % w - mx) ** 2 + (c // w - mz) ** 2)))
                        pens.append(int(round(C * sum(pen[c] for c in cells) / len(cells))))
        adj = [dict() for _ in reps]
        for kk in range(w * h):
            a = cn[kk]
            if a < 0: continue
            cx, cz = kk % w, kk // w
            for ox, oz in ((1, 0), (0, 1), (1, 1), (-1, 1)):
                nx, nz = cx + ox, cz + oz
                if not (0 <= nx < w and nz < h): continue
                m = nz * w + nx; b_ = cn[m]
                if b_ < 0 or b_ == a or b_ in adj[a] or (ox and oz and (g[cz * w + nx] or g[nz * w + cx])): continue
                ra, rb = reps[a], reps[b_]; d = 10.0 * math.hypot(ra % w - rb % w, ra // w - rb // w)
                adj[a][b_] = int(d) + pens[b_]; adj[b_][a] = int(d) + pens[a]
        self._cn, self._crep, self._cpen, self._cadj = cn, array.array("i", reps), pens, [tuple(d.items()) for d in adj]

    def ck(self, k):
        """1 m cell -> coarse node (-1 = blocked cell)"""
        return self._cn[k]

    def coarse_field_now(self, k):
        old = getattr(self, "_cbudget", None); self._cbudget = 1 << 30
        try: return self.coarse_field(k)
        finally:
            if old is None: del self._cbudget
            else: self._cbudget = old

    def path_to(self, st, x, z, k, now, reach=2.0):
        """v53h (s7t4: the building walker's 1 m door fields = 5.5 ms/loop, 485k cells each on Tobruk; offline: grid A* to 30-80 m goals averaged 126 ms
        with 20000 expansions - too slow for one loop): coarse field FROM goal cell k (cached per k, sliced on the coarse budget, shared by every bot
        walking to k) -> the bot's 1 m path = its own cell, the representative cells along the predecessor chain, k; every hop checked on the live grid
        (_los), a blocked hop bridged by a small A* (SPLICE_EXP). Kept in dict st and followed point by point -> (target (x, z), next points), 'wait' while
        the field is pending, None when there is no route (the caller falls back). Re-plans when k changes, the path ran out away from k, or the next point
        is > PATH_OFF_M away; a failed build is retried after PATH_RETRY_S."""
        gx, gz = self.x0 + k % self.w + 0.5, self.z0 + k // self.w + 0.5; pp = st.get("pp")
        # v59z175 (USER 2026-11-22: loop time back to ~31 ms. FACT [V sim profile]: coarse_route ran in 3204 of 5671 path_to calls - 56 % re-plans, 8.5 s of
        # 77 s; [V code] the route's forward line-of-sight pruning makes pp[0] the FARTHEST visible cell, often > PATH_OFF_M away, so 'next point > PATH_OFF_M
        # away' re-planned walkers every tick): re-plan when the bot is PATH_OFF_M off the segment it walks (last reached point / plan start -> pp[0]) [D]
        pa = st.get("pa") or (x, z)
        off_ = False
        if pp:
            sx, sz = pp[0][0] - pa[0], pp[0][1] - pa[1]; L2 = sx * sx + sz * sz
            t_ = max(0.0, min(1.0, ((x - pa[0]) * sx + (z - pa[1]) * sz) / L2)) if L2 > 1e-6 else 0.0
            off_ = math.hypot(pa[0] + sx * t_ - x, pa[1] + sz * t_ - z) > PATH_OFF_M
        # v59z222 CORNERS (USER 2026-12-01 'Yes, fix them': gunners jam at walls). FACTS [V STUCKPOS lines of five real rounds]: 88 of 145 GUNWALK / MOVE stuck lines stand at a wall with the
        # target behind it ('steer wp2d 1 pts', 'clear to target False', target 9 m); [V code]: every point within reach (2 m) was popped at once - a doorway's corner 2 m away counted as
        # reached and the walker went for the point behind the wall, and nothing looked again (re-planned only PATH_OFF_M 12 m off the segment). NOW: a corner farther than PATH_TIGHT_M
        # is popped only when the point behind it is in grid sight; a next point out of sight PATH_LOS_N looks in a row (PATH_LOS_S apart) is planned anew from where the man stands
        los_ = False
        if pp and st.get("pk") == k and now - st.get("lt", -1e9) >= PATH_LOS_S:
            st["lt"] = now; st["ln"] = 0 if self._sees(x, z, pp[0]) else st.get("ln", 0) + 1
            if st["ln"] >= PATH_LOS_N: st["ln"] = 0; los_ = True; self.path_los_n = getattr(self, "path_los_n", 0) + 1
        need = st.get("pk") != k or pp is None or (not pp and math.hypot(gx - x, gz - z) > 2 * reach) or off_ or los_
        if need:
            if st.get("pk") == k and st.get("pfail") is not None and now - st["pfail"] < PATH_RETRY_S: return None
            if self.grid[k]: return None
            cf = self.coarse_field(k)
            if cf is None: return "wait"
            kb = self.open_k(x, z)
            pp = self.coarse_route(cf, kb, k) if kb is not None else None
            st["pk"] = k; st["pp"] = pp; st["pa"] = (x, z); self.path_n = getattr(self, "path_n", 0) + 1
            if pp is None: st["pfail"] = now; self.path_fail = getattr(self, "path_fail", 0) + 1; return None
            st["pfail"] = None
        while pp:
            d_ = math.hypot(pp[0][0] - x, pp[0][1] - z)
            if d_ >= reach or (len(pp) > 1 and d_ > PATH_TIGHT_M and not self._sees(x, z, pp[1])): break
            st["pa"] = pp.pop(0)
        if not pp: return (gx, gz), [(gx, gz)]
        return pp[0], pp[:6]

    def _sees(self, x, z, p):
        """v59z222: grid line of sight from where a man stands (his cell, or the open cell beside it) to the point p"""
        a = self._k(x, z)
        if a is None or self.grid[a]: a = self.open_k(x, z, 1)
        b = self._k(p[0], p[1])
        return a is not None and b is not None and self._los(a, b)

    def coarse_route(self, cf, kb, k):
        """1 m route open cell kb -> cell k on coarse field cf (built FROM k): kb, the predecessor chain's representative cells, k; hops not in grid line
        of sight bridged by A* (SPLICE_EXP expansions); forward line-of-sight pruning -> [(x, z)] (kb excluded) or None"""
        c = self._cn[kb]
        if c < 0 or c >= len(cf) or cf[c] == INF or id(cf) not in self._cfprev: return None   # v59z209: a node added after cf was made
        pv = self._cfprev[id(cf)]; ch = [kb]; c = pv[c]
        for _ in range(100000):
            if c < 0: break
            ch.append(self._crep[c]); c = pv[c]
        ch.append(k); w = self.w; cells = [ch[0]]
        for a, b_ in zip(ch, ch[1:]):
            if a == b_: continue
            if self._los(a, b_): cells.append(b_); continue
            sp = self.astar_xz(self.x0 + a % w + 0.5, self.z0 + a // w + 0.5, self.x0 + b_ % w + 0.5, self.z0 + b_ // w + 0.5, max_exp=SPLICE_EXP)
            if not sp: return None
            cells.extend(self._k(px, pz) for px, pz in sp)
            if cells[-1] != b_: cells.append(b_)
        out = []; a = 0
        while a < len(cells) - 1:
            b_ = a + 1
            while b_ + 1 < len(cells) and self._los(cells[a], cells[b_ + 1]): b_ += 1
            out.append((self.x0 + cells[b_] % w + 0.5, self.z0 + cells[b_] // w + 0.5)); a = b_
        return out

    def coarse_field(self, k):
        """walking-cost field (0.1 m units) on the coarse node graph FROM the node of open 1 m cell k -> array over nodes (INF unreached; attribute
        prev = predecessor node array via self._cfprev[k]). Cached per k; sliced on its own pop budget (v53h CF_POPS_PER_TICK); None while pending."""
        self._build_coarse()
        cache = self.__dict__.setdefault("_cf", {})
        if k in cache: return cache[k]
        jobs = self.__dict__.setdefault("_cfjob", {})
        if getattr(self, "_cbudget", CF_POPS_PER_TICK) <= 0: return None
        s = self._cn[k]
        if s < 0: return None
        import heapq
        adj = self._cadj; nn = len(adj)
        if k not in jobs:
            f = array.array("H", [INF]) * nn; pv = array.array("i", [-1]) * nn; f[s] = 0; jobs[k] = (f, pv, [(0, s)])
        f, pv, pq = jobs[k]; n = 0; lim = self._cbudget if hasattr(self, "_cbudget") else 1 << 30
        while pq and n < lim:
            d, c = heapq.heappop(pq); n += 1
            if d > f[c]: continue
            for m, cc in adj[c]:
                nd = d + cc
                if nd < f[m] and nd < INF: f[m] = nd; pv[m] = c; heapq.heappush(pq, (nd, m))
        if hasattr(self, "_cbudget"): self._cbudget -= n
        if pq: return None
        del jobs[k]; cache[k] = f; self.__dict__.setdefault("_cfprev", {})[id(f)] = pv
        return f

    def coarse_chain(self, cf, k):
        """1 m cells from the coarse field's start node to 1 m cell k (the predecessor chain's representative cells, start first, ending with k);
        None when k's node is unreached"""
        c = self._cn[k]
        if c < 0 or c >= len(cf) or cf[c] == INF or id(cf) not in self._cfprev: return None   # v59z209: a node added after cf was made
        pv = self._cfprev[id(cf)]; out = [k]; c = pv[c]
        for _ in range(100000):
            if c < 0: break
            out.append(self._crep[c]); c = pv[c]
        out.reverse(); return out

    def waypoint(self, name, x, z, steps=25, hint=None, ck=None):
        """-> (wx, wz, remaining m) toward control point 'name', or None when the bot is off the map.
        v43c: hint = the bot's last OPEN cell; used when the bot stands in a blocked cell (the nearest open cell can lie on the far side
        of a thin obstacle - oc3: bots north of the Railroads sandbags were planned from the south side and pushed into them)."""
        return self.waypoint_f(self.field[name], self.mfield[name], x, z, steps, hint, links=True, ck=ck)

    def waypoint_f(self, f, mfield, x, z, steps=25, hint=None, links=False, ck=None):
        """v45a: waypoint() on any cost field (mfield None -> remaining = cost / 10). v49a links=True: the descent stops at a through-building
        link's start cell and sets self.wlink (the caller walks the building with nav3d).
        v53f (USER option 3; s7t3 profile: waypoint_f 8.6 ms / loop, 8.1 of it the _clear checks): ck = caller key (bot index) -> the last result
        for that key is reused (wlink restored, remaining distance re-read at the bot's cell) while the same field objects are asked, the bot moved
        < WP_REUSE_M, the result is < WP_REUSE_S old and its waypoint is still >= WP_AHEAD_M away."""
        if ck is not None:
            wc = self.__dict__.setdefault("_wpc", {}); e = wc.get(ck); t_ = time.time()
            if e is not None and e[0] is f and e[1] is mfield and e[2] == links and t_ - e[5] < WP_REUSE_S \
                    and math.hypot(x - e[3], z - e[4]) < WP_REUSE_M and math.hypot(e[6][0] - x, e[6][1] - z) >= WP_AHEAD_M:
                kb_ = self._k(x, z); r_ = e[6]
                if kb_ is not None and not self.grid[kb_]:
                    src = mfield if mfield is not None else f; v_ = src[kb_] if src[kb_] != INF else f[kb_]
                    if v_ != INF: r_ = (r_[0], r_[1], v_ / 10.0)
                self.wlink = e[7]; self.wp_reused = getattr(self, "wp_reused", 0) + 1; return r_
            r_ = self._waypoint_f(f, mfield, x, z, steps, hint, links)
            if r_ is None: wc.pop(ck, None)
            else: wc[ck] = (f, mfield, links, x, z, t_, r_, self.wlink)
            self.wp_fresh = getattr(self, "wp_fresh", 0) + 1
            return r_
        return self._waypoint_f(f, mfield, x, z, steps, hint, links)

    def down(self, f, cur):
        """v59z222: the lowest neighbour of cell cur on field f, no step between two blocked cells that touch at a corner (the rule the fields are built with); cur when there is none. FACT [V sim
        s321_om1 (1124,1544)]: every descent took the lowest of the 8 neighbours - across a diagonal one-cell wall (a trench wall, sandbags, the thin walls of v59z222) the far side is 30-500
        lower, so men were sent into the wall: 75 of 100 stuck lines. A cell whose corner closed after its field was made (no lower neighbour left) descends as before"""
        w = self.w; h = self.h; g = self.grid; gx = cur % w; gz = cur // w; best = loose = cur; fb = fl_ = f[cur]
        for ox, oz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            nx = gx + ox; nz = gz + oz
            if 0 <= nx < w and 0 <= nz < h:
                v = f[nz * w + nx]
                if v < fl_: loose = nz * w + nx; fl_ = v
                if v < fb and not (ox and oz and (g[gz * w + nx] or g[nz * w + gx])): best = nz * w + nx; fb = v
        return best if best != cur or cur in self.ladj else loose

    def _waypoint_f(self, f, mfield, x, z, steps=25, hint=None, links=False):
        self.wlink = None
        k = self.open_k(x, z)
        kb = self._k(x, z)
        if kb is not None and self.grid[kb] and hint is not None and not self.grid[hint] and (x, z) not in self.side_hint \
                and math.hypot(self.x0 + hint % self.w + 0.5 - x, self.z0 + hint // self.w + 0.5 - z) <= 3.0:
            k = hint
        if k is None: k = self.open_k(x, z, OPEN_FAR_R)   # v58z3: a bot inside a blocked patch (steep rock) descends from the nearest open cell
        if k is None or f[k] == INF:
            k = self.open_fin(x, z, f)   # v59z91b (pocket cell / blocked spot with no route from its nearest open cell)
            if k is None: return None
        chain = [k]; cur = k
        for _ in range(steps):
            if links and self.ladj:
                ln_ = self.link_next(f, cur)
                if ln_: self.wlink = (ln_[1], cur, ln_[0]); break
            best = self.down(f, cur)
            if best == cur: break
            chain.append(best); cur = best
        if links and self.wlink is None and len(chain) <= steps and f[cur] != 0 and mfield is not None and mfield[k] != INF and cur in self.ladj \
                and self._bad_basin(f, cur):
            # v58z: stopped in a bad-link basin of a field not rebuilt yet -> descend the metric field (no links, so no basins)
            self.basin_n = getattr(self, "basin_n", 0) + 1; chain = [k]; cur = k
            for _ in range(steps):
                best = self.down(mfield, cur)
                if best == cur: break
                chain.append(best); cur = best
        tgt = chain[-1]
        for kk in reversed(chain):
            # v41p (35 'OBJ blocked' positions d5-h3: 21 inside a blocked cell = the cell-centre grid LOS cut corners closer than a
            # soldier passes): accept the farthest chain cell whose segment from the bot's REAL position keeps CLEAR_M from blocked cells
            if kk == k or self._clear(x, z, self.x0 + kk % self.w + 0.5, self.z0 + kk // self.w + 0.5): tgt = kk; break
        if tgt == k and len(chain) > 1:
            # nothing clear: v41y (sw2: 57 'nodrive' OBJ windows - chain[1] can be < 1 m away = mover ARRIVE_M -> 'arrived' every tick,
            # never driven) -> the first chain cell >= FALLBACK_M from the bot, else the farthest
            tgt = chain[-1]
            for kk in chain[1:]:
                if math.hypot(self.x0 + kk % self.w + 0.5 - x, self.z0 + kk // self.w + 0.5 - z) >= FALLBACK_M: tgt = kk; break
        mf = mfield[k] if mfield is not None else INF
        return (self.x0 + tgt % self.w + 0.5, self.z0 + tgt // self.w + 0.5, (mf if mf != INF else f[k]) / 10.0)


def load(here, level="stalingrad", links=True):
    # 2026-10-31 (USER: every map's files in Maps\<level>\): Maps\<Level>\nav_<level>.bin first, the old BF42AI root location as fallback
    # v49a: links=False -> nav_<level>_nolinks.bin (the same map without through-building links) when present
    cand = [os.path.join(here, "Maps", level, f"nav_{level.lower()}.bin"), os.path.join(here, "Maps", level.capitalize(), f"nav_{level.lower()}.bin"),
            os.path.join(here, f"nav_{level.lower()}.bin")]   # v55: the exact folder name first (detected keys such as XPack1_Anzio)
    if not links: cand.insert(0, os.path.join(here, "Maps", level, f"nav_{level.lower()}_nolinks.bin"))
    for p in cand:
        if os.path.exists(p): return Nav(p)
    return None
