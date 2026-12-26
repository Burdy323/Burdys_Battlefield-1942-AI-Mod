"""v59z219 POCKET: men on ground that leads nowhere on foot get out by the water.
USER 2026-12-01 Mimoyecques pic 1: 'Allied Bots were landing here and getting stuck under the bridge, and getting stuck on the land beneath the bridge
with nowhere to go.' FACTS [V replays 20261130-234111 / -235034, DLL ROSTER, walking map (scratchpad strip313.py)]: 13 + 4 Allied bots came to the strip
(1190-1245, 930-975) and 12 + 2 stood there to the end of the round (up to 430 s each, 3220 + 1350 bot-seconds; 16 more in 8 earlier rounds). The map box
ends at x 1221, the strip's flat floor is closed in the game's own map, and the only way the fields knew was a 48-54 deg bank under the bridge that men
slide off (body y 41, the top needs 44.5). In 27 replays nobody ever left it on foot; the men who got out swam west along the shore. WATCHDOG never
freed them: at (1192,937) they swing 1-3 m up and down the bank (not 'still'), at (1219,960) every 1.5 s re-pick restarts its clock.
RULES [D], for a brain bot on foot, on dry ground, seeing no enemy, in plan none / OBJ / OBJHOLD away from his point:
- he is in a POCKET when for NOWAY_S he stayed within R_M and no open cell within nav.OPEN_FAR_R has a finite walking field to any point (own base
  included), or when for STEEP_S he travelled (OBJ) without leaving R_M and his route's next STEEP_AHEAD_M climb ground steeper than STEEP (surface
  slope, bilinear heights) over STEEP_RUN or more cells. Never near an own spawn point (SPAWN_M) or a landing-craft spawner (CRAFT_M) - men waiting
  there for a ride are where they should be - nor on a deck, under water or more than AGL_M above the terrain.
- v59z225: a man in a FIGHT is taken by the no-way rule too (not by the steep one) when he saw no enemy with his own eyes for FIGHT_BLIND_S
  (perception.seen; a hit by an unseen attacker counts as seen) - a fight nobody can fight from there; his fight plan ends as the walk out starts.
  A fight he sees is a real one: he stays.
- way out: the cheapest walk over the terrain (1 m steps, uphill only where the surface slope is <= CLIMB, downhill free, the walking map's blocked cells
  allowed - it is wrong here) within REACH_M to a land cell that has a field, else to an open deep-water cell whose field leads ashore within SWIM_M of
  swimming (2.1 m/s; the game's water damage starts after 90 s). He walks it leg by leg; no progress for STALL_S -> that spot is out, a new way. From the water he travels on by the point's field; crew.swim_wet
  and the waiting rule leave him alone for FREE_S.
- learning: STEEP_N men stuck the second way within 12 m of each other, BANK_WATCH_S after the first, and no man (bot, player) seen to come from the foot
  of that climb to its top in that time -> the steep, dry, not-deck cells of the bank (within BANK_M of the route's climb) close on the live map, the
  point fields are rebuilt and the cells are saved with the learned blocks (a bank nobody can climb)."""
import math, heapq, time
from . import nav as _nm
CHK_S, R_M, NOWAY_S, STEEP_S = 1.0, 15.0, 20.0, 40.0
STEEP, STEEP_RUN, STEEP_AHEAD_M, CLIMB = math.tan(math.radians(46.0)), 2, 25.0, math.tan(math.radians(42.0))
SPAWN_M, CRAFT_M, AGL_M, REACH_M, SWIM_M, FREE_S = 60.0, 150.0, 2.5, 80.0, 175.0, 110.0
STALL_S, STALL_M, LEG_M, WALK_MAX_S, AGAIN_S = 4.0, 1.0, 3.0, 60.0, 20.0
WAY_KEEP_S, WAY_NEAR_M, SEARCH_GAP_S = 60.0, 5.0, 1.5
STEEP_N, BANK_M, BANK_MAX, BANK_WATCH_S, LAND_AHEAD_M = 2, 4.0, 60, 90.0, 120.0
DROP_FREE, DROP_BAN, DROP_RUN_M, FOOT_M, FOOT_AGL_M, OWN_M, NOWAY_SPAWN_M, EXIT_FAR_M = 1.2, 1.45, 8.0, 8.0, 1.6, 60.0, 12.0, 40.0
NB8 = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414))
CTL_MS = 400
# s8t341 FAR WAY OUT (USER 2026-12-05 Broodseinde: 'no bots entered them because bots got stuck in the trenches'). FACTS [V bf42brain.log 02:11:16-02:13; scratchpad
# t341 pit341.py]: bot35 left the British mortar at (611.6,841.4) ('GUNNER ... leaves after 25 s'), then 'OBJNONE ... no objective reachable on the walking map' and
# 'POCKET ... no open ground within 8 m has a way to any point -> no way out found' every 20 s, 123 STILL lines there; the walking map's blocked region round the
# pit holds 139175 cells (x 427-872, z 482-1130 - the British trench system), the nearest open cell with a field lies 79 m away - beyond what way_out searches
# (REACH_M 80 m of terrain walk, 9000 pops ~ 53 m, 40 field blocks). NOW [D]: when that search finds nothing for a man whose own cell is blocked, one more
# search of FAR_REACH_M / FAR_POPS / FAR_BLOCKS (once per place: the found way is shared as before, marked far; the 'POCKET FAR' log line gives its time).
# Review s8t341 [D]: the far search runs in slices (FAR_SLICE_S per brain tick, one far search at a time, FAR_GAP_S between starts, dropped after
# FAR_JOB_MAX_S; ~0.5 s in one piece would hold every bot's commands); 'nothing found' is kept FAR_NOWAY_S per FAR_NOWAY_M block; only a way the far
# search found walks long (WALK_MAX_S x 2.5) and re-searches far on a stall - after the usual search failed; the block cap counts only blocks with a
# field (open blocks without one used it up). Switch pocketfar.
FAR_REACH_M, FAR_POPS, FAR_BLOCKS = 170.0, 36000, 160
FAR_SLICE_S, FAR_JOB_MAX_S, FAR_GAP_S, FAR_NOWAY_S, FAR_NOWAY_M = 0.03, 20.0, 5.0, 300.0, 20.0
try:
    from . import switches as _sw41
    FAR_ON = _sw41.flag("pocketfar", True)
except Exception: FAR_ON = True
# s8t494 POOLSWIM. FACTS [V server round 12-21 18:11:44-18:27 FH Alpenfestung, scratchpad p3 pk.py / pk2.py]: bot42 (no parachute) came down with his burning B-26 on the 50 deg bank of the gorge at
# (1326,997), ground 20 m, water level 20 m; that water has no point field at all (1700 of the map's 24600 deep cells), so the search ended at its edge ('no way out found', 0 ms) and he pressed at the
# bank for 16 min (115 STUCKPOS; bot35 07:54 the same place). 55 m of swimming south a bank under 42 deg leads to open ground with fields. RULE [D]: when the search met water without a field and found
# nothing, it runs once more with that water as a way (at its surface, at most SWIM_M of it); he follows the way leg by leg, also while he swims (swum). Switch poolswim.
POOL_COST = 1.5   # (a swum metre against a walked one)
try: POOL_ON = _sw41.flag("poolswim", True)
except Exception: POOL_ON = True
# v59z225 (s8t325): the rules took plans none / OBJ / OBJHOLD only - a man stranded in a FIGHT stayed (real round 2 bot15: 80 s in FIGHT at (1232,966)
# on the strip, 23:52:45-23:54:10). FACTS [V 30 real brain logs 11-27..12-01, STILL lines = 20 s+ standing]: of 98 STILL lines in plan FIGHT 79 had an
# own sighting within 1.5 s (bot15's three among them, 'seen 61 0.7-0.9s': a real fight - left alone), 16 within 10 s, 3 none for 10+ s (13-62 s, Omaha
# beach, men with a way on foot) [D]: FIGHT_BLIND_S with no own sighting = no fight from there; FIGHT_STATES = the fight plans a walk out of a fight
# ends (a batched fight search may land one at the end of a tick)
FIGHT_BLIND_S, FIGHT_STATES = 10.0, ("FIGHT", "FMOVE", "PRE")


class Pocket:
    def __init__(self, ctx, nav, crew, mover, perc, team_of, owner_of, capturable, spawnsel=None):
        self.ctx, self.nav, self.crew, self.mover, self.perc = ctx, nav, crew, mover, perc
        self.team_of, self.owner_of, self.capturable, self.spawnsel = team_of, owner_of, capturable, spawnsel
        self.rec = {}     # bot -> dict(sol, x, z, t (last check), nw, st (seconds))
        self.out = {}     # bot -> dict(sol, path, k, t0, pr, blk, kind, swim)
        self.free = {}    # bot -> (sol, until): swims out of a pocket (crew.swim_wet / wet_hold leave it alone)
        self.next = {}    # bot -> earliest next way-out search
        self.sites = []   # climbs men got stuck under: dict(lo, hi, t, men, at, passed, shut)
        self.closed = 0
        self.noway_req = {}   # bot -> point its route cannot reach (a bank, no way out of there): the main loop gives it another point (obj_noway)
        self._hc = {}; self._gc = {}; self._ws = -1e9; self.ways = []   # terrain heights / slopes asked for (they never change) / last search / [(x, z, team, t, way, y, cp, far)]
        self.fjob = None; self._fjt = None; self._wsf = -1e9; self.farno = {}   # s8t341: the running far search (sliced) / its last tick / last far start / (team, bx, bz) -> until
    # ------------------------------------------------------------------ tests
    def h(self, x, z):
        """terrain height, bilinear over the level's own height samples (sea.bin = water level - Heightmap.raw; vnav's heights are re-sampled at its cell
        centres: the 48-54 deg bank at (1190,938) reads 38 deg there)"""
        nv = getattr(self.crew, "naval", None); s = getattr(nv, "sea", None)
        if s is None:
            vn = getattr(self.crew, "vn", None)
            if vn is None or not (vn.x0 <= x < vn.x0 + vn.w * vn.c and vn.z0 <= z < vn.z0 + vn.h * vn.c): return None
            return vn.height(x, z)
        u, v = x / nv.cell, z / nv.cell; n = nv.side
        if not (0.0 <= u < n - 1 and 0.0 <= v < n - 1): return None
        i, j = int(u), int(v); fu, fv = u - i, v - j
        return nv.water - (float(s[j, i]) * (1 - fu) * (1 - fv) + float(s[j, i + 1]) * fu * (1 - fv) + float(s[j + 1, i]) * (1 - fu) * fv + float(s[j + 1, i + 1]) * fu * fv)
    def bank_between(self, x, z, gx, gz):
        """the straight line (x, z) -> (gx, gz) climbs STEEP_RUN m or more of ground steeper than STEEP, rising > 0.8 m"""
        L = math.hypot(gx - x, gz - z); n_ = max(1, int(L / 0.5)); run = 0.0; h0 = hp = self.h(x, z)
        for s_ in range(1, n_ + 1):
            px, pz = x + (gx - x) * s_ / n_, z + (gz - z) * s_ / n_; h_ = self.h(px, pz)
            if h_ is None: return False
            if self.slope(px, pz) >= STEEP and h_ >= (hp if hp is not None else h_):
                if run == 0.0: h0 = hp if hp is not None else h_
                run += L / n_
                if run >= STEEP_RUN - 0.5 and h_ - h0 > 0.8: return True
            else: run = 0.0
            hp = h_
        return False
    def slope(self, x, z):
        a, b, c, d = self.h(x + 1.0, z), self.h(x - 1.0, z), self.h(x, z + 1.0), self.h(x, z - 1.0)
        if a is None or b is None or c is None or d is None: return 0.0
        return math.hypot((a - b) * 0.5, (c - d) * 0.5)
    def fin(self, k):
        return not self.nav.field or any(f[k] != _nm.INF for f in self.nav.field.values())
    def has_way(self, x, z):
        n = self.nav; k = n._k(x, z)
        if k is not None and not n.grid[k] and self.fin(k): return True
        best = []   # the open cells with a field within OPEN_FAR_R, nearest first: one he can step to without climbing a bank nobody climbs
        R = _nm.OPEN_FAR_R; w = n.w
        for oz in range(-R, R + 1):
            for ox in range(-R, R + 1):
                q = n._k(x + ox, z + oz)
                if q is not None and not n.grid[q] and self.fin(q): best.append((ox * ox + oz * oz, q))
        best.sort()
        return any(not self.bank_between(x, z, n.x0 + q % w + 0.5, n.z0 + q // w + 0.5) for _, q in best[:12])
    def _waiting(self, b, t, noway=False):
        """an own spawn point or an own landing-craft spawner is near: he may wait here. noway (no field at all where he stands): only a man still at his
        spawn point itself - men who wait at a base stand on ground with a field (0 of ~4900 logged standing men [V]), the one logged no-way man off
        the strip (Anzio bot27, 250 s) stood 139 m from a craft spawner"""
        for s in () if noway else (getattr(self.crew, "spawns", None) or []):
            tp = str((s.get("templates") or {}).get(str(t)) or (s.get("templates") or {}).get(t) or "").lower()
            if ("lcvp" in tp or "daihatsu" in tp) and math.hypot(s["pos"][0] - b["x"], s["pos"][2] - b["z"]) < CRAFT_M: return True
        r = NOWAY_SPAWN_M if noway else SPAWN_M
        for v in (getattr(self.spawnsel, "groups", None) or {}).values():
            if v.get("team") != t: continue
            if any(math.hypot(p[0] - b["x"], p[2] - b["z"]) < r for p in v.get("pts") or []): return True
        return False
    def _descend(self, f, k, metres):
        """-> [cells] of the descent on field f from cell k (8 neighbours, links followed), at most 'metres' long"""
        n = self.nav; out = [k]; m = 0.0; seen = {k}
        while m < metres and f[k] > 0:
            x, z = k % n.w, k // n.w; best = k
            for dx, dz, c in NB8:
                a, b = x + dx, z + dz
                if not (0 <= a < n.w and 0 <= b < n.h): continue
                q = b * n.w + a
                if n.grid[q] or (dx and dz and (n.grid[z * n.w + a] or n.grid[b * n.w + x])): continue
                if f[q] < f[best]: best = q
            if best == k:
                ln = n.link_next(f, k)
                if ln is None or ln[0] in seen: break
                best = ln[0]
            if best in seen: break
            m += math.hypot(best % n.w - x, best // n.w - z); k = best; seen.add(k); out.append(k)
        return out
    def steep_ahead(self, f, k, metres=STEEP_AHEAD_M):
        """-> ([cells], cell beyond) of the first steep climb the route takes within 'metres' (STEEP_RUN or more cells in a row, rising > 0.8 m from the
        cell before it), else ([], None)"""
        n = self.nav; run = []; h0 = None; hp = None; ds = self._descend(f, k, metres + 6.0); m = 0.0; pq = k
        for j, q in enumerate(ds):
            m += math.hypot(q % n.w - pq % n.w, q // n.w - pq // n.w); pq = q
            x, z = n.x0 + q % n.w + 0.5, n.z0 + q // n.w + 0.5; h_ = self.h(x, z)
            if h_ is None: return [], None
            st = q not in n.deck and not (n.water is not None and n.water[q]) and self.slope(x, z) >= STEEP
            if st:
                if not run:
                    if m > metres: return [], None
                    h0 = hp if hp is not None else h_
                run.append((q, h_))
            if not st or j == len(ds) - 1:
                if len(run) >= STEEP_RUN and run[-1][1] - h0 > 0.8: return [c for c, _ in run], ds[min(len(ds) - 1, j + 3)]
                run = []
            hp = h_
        return [], None
    # ------------------------------------------------------------------ way out
    def _foe_fields(self, t):
        n = self.nav; own = self.owner_of() or {}
        f_ = [n.field[c] for c in self.capturable() if c in n.field and own.get(c) != t]
        return f_ or list(n.field.values())
    def swim_len(self, f, k, hops=False):
        """metres of deep water the descent on f from water cell k swims before it stands on dry open ground whose own way on climbs no bank, None when it
        does not within SWIM_M; hops = building links out of the water count too (their start lies 3.5-7 m UNDER water at the Mimoyecques quay
        (1115,938): a swimmer hangs there)"""
        n = self.nav; m = 0.0; p = k
        for q in self._descend(f, k, SWIM_M + 60.0):
            s_ = math.hypot(q % n.w - p % n.w, q // n.w - p // n.w)
            if s_ > 1.5 and not hops and (n.water[p] or (n.wet is not None and n.wet[p])): return None
            m += s_; p = q
            if not n.water[q] and not (n.wet is not None and n.wet[q]): return m if m <= SWIM_M and not self.steep_ahead(f, q, 80.0)[0] else None
        return None
    def learned_exit(self, x, z, b):
        """-> (x, z, m) of a learned real swim exit (nav.sx) a swimmer at (x, z) reaches straight over deep water within SWIM_M, EXIT_FAR_M or more from where
        the man stands, the most proven one; None without one"""
        n = self.nav; best = None
        for key, g in n.sx["good"].items():
            if g < _nm.SX_GOOD_N or n.sx["bad"].get(key, 0) > g: continue
            gx, gz = float(key[0]), float(key[1]); d = math.hypot(gx - x, gz - z)
            if not 10.0 < d <= SWIM_M or math.hypot(gx - b["x"], gz - b["z"]) < EXIT_FAR_M: continue
            k = n._k(gx, gz)
            if k is None or n.grid[k] or k in n.deck: continue
            q_ = max(1, int(d / 2.0))
            if not all(n.in_water(x + (gx - x) * s / q_, z + (gz - z) * s / q_) for s in range(1, q_)): continue
            if best is None or (g, -d) > best[0]: best = ((g, -d), (gx, gz, d))
        return best[1] if best else None
    def _drop_m(self, path):
        """the longest stretch (m) of path that falls more than DROP_FREE m per m"""
        run = mx = 0.0
        for a, c in zip(path, path[1:]):
            ha, hc = self.h(*a), self.h(*c); d = math.hypot(c[0] - a[0], c[1] - a[1]) or 1.0
            run = run + d if ha is not None and hc is not None and (ha - hc) / d > DROP_FREE else 0.0; mx = max(mx, run)
        return mx
    def way_out(self, b, t, blk=(), fs=None, reach=REACH_M, pops_max=9000, blocks=40):
        """-> (kind 'land' | 'water', [(x, z)...], swim m, learned exit or None) or None: a Dijkstra over the terrain (rules in the header); fs = the fields
        that must lead on (default: the enemy's points); s8t341: reach / pops_max / blocks = the search's size (FAR_REACH_M ...); run in one piece"""
        g = self._way_gen(b, t, blk, fs, reach, pops_max, blocks)
        while True:
            try: next(g)
            except StopIteration as e_: return e_.value
    def _way_gen(self, b, t, blk, fs, reach, pops_max, blocks, swim=False):
        """way_out as a generator (s8t341: yields every 512 pops - the far search runs in slices, _far_tick); returns way_out's value"""
        n = self.nav; x0, z0 = int(math.floor(b["x"])), int(math.floor(b["z"])); fs = fs or self._foe_fields(t)
        pool = False; wet_ = lambda h: swim and h <= n.wl - 1.0   # s8t494 POOLSWIM: swum at the surface
        d = {(x0, z0): 0.0}; prev = {}; pq = [(0.0, x0, z0)]; hc, gc = self._hc, self._gc; pops = 0; tried = 0; lc = {}; wb = set(); wbest = None; wlast = None; nbk = [0]
        def good(k):   # a field that leads on without a bank nobody climbs (looked at once per 4 m block that has a field; s8t341 review: only those count)
            b4 = (k % n.w // 4, k // n.w // 4)
            if b4 not in lc:
                fin_ = [f for f in fs if f[k] != _nm.INF]
                if not fin_: return False   # (no field at this cell: the block's other cells may have one)
                if nbk[0] >= blocks: return False
                nbk[0] += 1; lc[b4] = any(not self.steep_ahead(f, k, LAND_AHEAD_M)[0] for f in fin_)
            return lc[b4]
        def ht(c):
            if c not in hc: hc[c] = self.h(c[0] + 0.5, c[1] + 0.5)
            return max(hc[c], n.wl - 1.0) if swim and hc[c] is not None else hc[c]
        def sl(c):
            if c not in gc: gc[c] = self.slope(c[0] + 0.5, c[1] + 0.5)
            return gc[c]
        if len(hc) > 150000: hc.clear(); gc.clear()
        while pq and pops < pops_max:
            dd, x, z = heapq.heappop(pq)
            if dd > d.get((x, z), 1e9): continue
            pops += 1; k = n._k(x + 0.5, z + 0.5); dist = math.hypot(x - x0, z - z0)
            if not pops & 511: yield   # (a slice point)
            if k is not None and not n.grid[k] and k not in n.deck and dist > 4.0:
                wat = bool(n.water is not None and n.water[k])
                if not wat and not (n.wet is not None and n.wet[k]) and good(k):
                    pth = self._back(prev, (x, z))
                    if swim:
                        m_ = sum(math.hypot(q[0] - p_[0], q[1] - p_[1]) for p_, q in zip(pth, pth[1:]) if wet_(ht((int(q[0]), int(q[1])))))
                        if m_ <= SWIM_M and self._drop_m([q for q in pth if not wet_(ht((int(q[0]), int(q[1]))))]) <= DROP_RUN_M: return "swim", pth, m_, None
                    elif self._drop_m(pth) <= DROP_RUN_M: return "land", pth, 0.0, None
                    lc[(k % n.w // 4, k // n.w // 4)] = False   # (down a cliff: not this way)
                if wat and not swim and tried < 24 and (x // 8, z // 8) not in wb:   # the water: one cell per 8 m block, the shortest walk + swim (a swim metre counts 1.5)
                    tried += 1; wb.add((x // 8, z // 8)); best = None; ex_ = None
                    for f in fs:
                        if f[k] == _nm.INF: continue
                        m = self.swim_len(f, k)
                        if m is not None and (best is None or m < best): best = m
                    if best is None:
                        ex_ = self.learned_exit(x + 0.5, z + 0.5, b); pool = pool or all(f[k] == _nm.INF for f in fs)
                        if ex_ is not None: best = ex_[2]
                    if best is not None and (wbest is None or dd + 1.5 * best < wbest[0]): wbest = (dd + 1.5 * best, (x, z), best, ex_)
                    elif best is None and wlast is None:   # the last resort: a field that leaves the water by a building link
                        m = min((q for q in (self.swim_len(f, k, True) for f in fs if f[k] != _nm.INF) if q is not None), default=None)
                        if m is not None: wlast = ((x, z), m)
            if wbest is not None and dd > wbest[0] - 1.5 * min(wbest[2], 60.0): break   # no later cell can be much better
            h_ = ht((x, z))
            if h_ is None: continue
            if not swim and n.wl is not None and h_ < n.wl - 1.5 and (k is None or (n.water is not None and n.water[k])): continue   # deep water is an end, not a way
            for dx, dz, c in NB8:
                q = (x + dx, z + dz)
                if math.hypot(q[0] - x0, q[1] - z0) > reach or q in blk: continue
                hq = ht(q)
                if hq is None: continue
                up = (hq - h_) / c
                if up > 0.05 and (sl(q) > CLIMB or up > CLIMB): continue
                low_ = n.wl is not None and hq < n.wl + 3.0   # (the last metres into the water may fall)
                if up < -DROP_BAN and dd > 3.0 and not low_: continue   # not over a cliff
                nd = dd + c * (POOL_COST if wet_(hq) else 1.0 + 2.0 * max(0.0, up)) + (10.0 * c if up < -DROP_FREE and not low_ else 0.0)
                if nd < d.get(q, 1e9): d[q] = nd; prev[q] = (x, z); heapq.heappush(pq, (nd, q[0], q[1]))
        if wbest is not None: return "water", self._back(prev, wbest[1]), wbest[2], wbest[3]
        if wlast is not None: return "water", self._back(prev, wlast[0]), wlast[1], None
        if pool and POOL_ON and not swim:
            self.ctx.inc("pocket_pool"); return (yield from self._way_gen(b, t, blk, fs, reach, pops_max, blocks, True))
        return None
    @staticmethod
    def _back(prev, c):
        out = [c]
        while c in prev: c = prev[c]; out.append(c)
        out.reverse(); return [(x + 0.5, z + 0.5) for x, z in out]
    # ------------------------------------------------------------------ per tick
    def swims(self, i, b, now):
        """crew.swim_wet / wet_hold: bot i is on its way out of a pocket"""
        f_ = self.free.get(i)
        return f_ is not None and f_[0] == b.get("sol") and now < f_[1]
    def _blind(self, i, now):
        """v59z225: seconds since bot i last saw an enemy with his own eyes (perception.seen - perception counts a hit by an unseen attacker as seen), 1e9 = never"""
        sv = (getattr(self.perc, "seen", None) or {}).get(i)
        return now - sv[1] if sv else 1e9
    def _end_fight(self, i):
        """v59z225 (review s8t325): a fight plan he cannot fight ends the way fighter.stand ends one - Reload / Run / Walk overrides back to 0, the aim
        controller released, pose stand, out of ctx.posed / rl_until (a left Reload hold / posed entry made the next release() a 600 ms hold); only
        'mv' is left to the walk, which steers him in the same tick"""
        self.ctx.plan.pop(i, None)
        for sl in (24, 13, 12): self.ctx.send(f"ctlx {i} {sl} 0")
        self.ctx.send(f"aim {i} 0 0 0 0")
        sp_ = getattr(self.ctx, "set_pose", None)
        if sp_ is not None: sp_(i, "stand")
        getattr(self.ctx, "rl_until", {}).pop(i, None); getattr(self.ctx, "posed", set()).discard(i)
    def _far_tick(self, now):
        """s8t341: one FAR_SLICE_S slice of the running far search (self.fjob); at its end _far_end"""
        j = self.fjob
        if now - j["t0"] > FAR_JOB_MAX_S: self.fjob = None; self.ctx.inc("pocket_far_timeout"); self._far_end(j, None, now, True); return
        t1 = time.perf_counter(); t_end = t1 + FAR_SLICE_S; j["sl"] += 1
        try:
            while time.perf_counter() < t_end: next(j["gen"])
        except StopIteration as e_:
            j["cpu"] += time.perf_counter() - t1; self.fjob = None; self._far_end(j, e_.value, now, False); return
        except Exception as e_:
            self.fjob = None; self.ctx.inc("pocket_far_exc")
            if self.ctx.stats.get("pocket_far_exc", 0) <= 3: self.ctx.log(f"POCKET FAR exception {e_!r}")
            self._far_end(j, None, now, True); return
        j["cpu"] += time.perf_counter() - t1
    def _far_end(self, j, w, now, cut):
        """s8t341: a far search ended (cut = timed out / failed, nothing learned about the place): 'new' -> self.ways (marked far; nothing found -> farno),
        'stall' -> that walk goes on by the new way or ends"""
        i = j["i"]
        if not cut: self.ctx.inc("pocket_far_found" if w else "pocket_far_noway")
        if self.ctx.stats.get("pocket_far_found", 0) + self.ctx.stats.get("pocket_far_noway", 0) <= 40:
            self.ctx.log(f"POCKET FAR bot{i} t{j['t']} at ({j['x']:.1f},{j['y']:.1f},{j['z']:.1f}) {j['kind']}: {j['why']} -> "
                         + ("cut off" if cut else (f"out by {'land' if w[0] == 'land' else 'the water'} at ({w[1][-1][0]:.0f},{w[1][-1][1]:.0f}), {len(w[1])} m walk" if w else "no way out found"))
                         + f" ({j['cpu'] * 1000:.0f} ms in {j['sl']} slices, {now - j['t0']:.1f} s)")
        if j["kind"] == "new":
            if cut: return
            self.ways.append((j["x"], j["z"], j["t"], now, w, j["y"], None, bool(w)))
            if not w: self.farno[(j["t"], int(j["x"] // FAR_NOWAY_M), int(j["z"] // FAR_NOWAY_M))] = now + FAR_NOWAY_S
            self.next.pop(i, None)   # he takes the way (or the 'no way') at his next check
            return
        o = self.out.get(i)
        if o is not j["o"]: return   # that walk ended meanwhile
        o["wait"] = False
        if not w: self.out.pop(i, None); self.rec.pop(i, None); self.ctx.inc("pocket_walk_giveup"); return
        o.update(path=w[1], k=0, kind=w[0], swim=w[2], exit=w[3], pr=[now, o["pr"][1], o["pr"][2]])
    def step(self, i, b, pl, now):
        """one tick for an on-foot, dry, unseated brain bot that sees no enemy -> True while it walks out of a pocket"""
        if self.fjob is not None and now != self._fjt: self._fjt = now; self._far_tick(now)   # s8t341: one slice of the far search per brain tick
        o = self.out.get(i)
        if o is not None:
            ag_ = bool(o.get("fight") and pl and pl.get("state") in FIGHT_STATES and o["sol"] == b.get("sol") and self._blind(i, now) >= FIGHT_BLIND_S)   # v59z225: a fight plan landed again (a batched search), still nothing in sight - he walks on
            if o["sol"] != b.get("sol") or (pl and not ag_ and pl.get("state") not in ("OBJ", "OBJHOLD", "MOVE", "HOLD", "WINHOLD", "NOCOVER")) or now - o["t0"] > WALK_MAX_S * (2.5 if o.get("far") or o["kind"] == "swim" else 1.0): self.out.pop(i, None); self.rec.pop(i, None)   # s8t341: a far way out walks up to 170 m
            else:   # (review s8t325: the fight plan is ended only when the walk goes on - ended walks leave the main loop's pl as it is)
                if ag_: self._end_fight(i); self.ctx.inc("pocket_fight_again")
                return self._walk(i, b, now, o)
        r = self.rec.get(i)
        if r is not None and now - r["t"] < CHK_S: return False
        if not self.nav.field: return False
        t = self.team_of(i)
        if t not in (1, 2) or b.get("y") is None: return False
        stt = pl.get("state") if pl else None
        if r is None or r["sol"] != b.get("sol") or math.hypot(b["x"] - r["x"], b["z"] - r["z"]) > R_M or now - r["t"] > 30.0:
            self.rec[i] = dict(sol=b.get("sol"), x=b["x"], z=b["z"], t=now, nw=0.0, st=0.0); return False
        dt = min(3.0, now - r["t"]); r["t"] = now
        fgt_ = stt == "FIGHT"   # v59z225: a fight he cannot fight from here - the no-way rule only (FIGHT_BLIND_S)
        if stt not in (None, "OBJ", "OBJHOLD") and not fgt_: return False
        if pl and (pl.get("bld") or pl.get("climb") or pl.get("air") or pl.get("lad")): return False
        n = self.nav; k = n._k(b["x"], b["z"])
        if stt == "OBJHOLD":   # he holds on purpose: at his point, at a window, where the player ordered him
            c_ = (n.cps or {}).get(pl.get("cp"))
            if pl.get("slot3") or pl.get("climbed") or str(pl.get("dp_src") or "").startswith("ORDER") or pl.get("why") == "player order" or c_ is None or math.hypot(c_[0] - b["x"], c_[1] - b["z"]) < c_[2] + OWN_M:
                r["nw"] = 0.0; return False
        if n.deck and k in n.deck: return False
        te = b.get("terr")
        if te is not None and (b["y"] - te > AGL_M or (n.wl is not None and te < n.wl)): return False
        fs_ = None
        if self.has_way(b["x"], b["z"]) if k is not None else False:
            r["nw"] = 0.0
            if stt != "OBJ" or pl.get("cp") not in n.field or pl.get("stage") or pl.get("rgw"): return False
            if te is not None and b["y"] - te > FOOT_AGL_M: return False   # he stands on an object, not on the bank
            f = n.field[pl["cp"]]; k0 = n.open_k(b["x"], b["z"])
            if k0 is None or f[k0] == _nm.INF: k0 = n.open_fin(b["x"], b["z"], f)
            if k0 is None: return False
            r["st"] += dt
            if r["st"] < STEEP_S or now < self.next.get(i, 0.0): return False
            run, beyond = self.steep_ahead(f, k0)
            if not run: r["st"] = STEEP_S * 0.5; return False
            why = f"its route to {pl['cp']} climbs {len(run)} m of ground steeper than 46 deg at ({n.x0 + run[0] % n.w:.0f},{n.z0 + run[0] // n.w:.0f})"
            if math.hypot(n.x0 + run[0] % n.w + 0.5 - b["x"], n.z0 + run[0] // n.w + 0.5 - b["z"]) < FOOT_M: self._learn_bank(i, b, run, beyond, pl["cp"], now)
            fs_ = [f]
        else:
            r["st"] = 0.0; r["nw"] += dt
            if r["nw"] < NOWAY_S or now < self.next.get(i, 0.0): return False
            why = "no open ground within 8 m has a way to any point" if k is not None else "off the walking map"
            if fgt_:   # v59z225: only a fight he does not see (a fight he sees is a real one - he stays)
                bl_ = self._blind(i, now)
                if bl_ < FIGHT_BLIND_S: return False
                why += f"; in a FIGHT ({pl.get('why')}) with no enemy in his own sight for " + ("ever" if bl_ >= 1e8 else f"{bl_:.0f} s")
        if self._waiting(b, t, fs_ is None): r["nw"] = r["st"] = 0.0; self.next[i] = now + AGAIN_S; return False
        self.ways = [q for q in self.ways if now - q[3] < WAY_KEEP_S]; wcp_ = pl["cp"] if fs_ else None
        w = next((q for q in self.ways if q[2] == t and q[6] == wcp_ and math.hypot(q[0] - b["x"], q[1] - b["z"]) < WAY_NEAR_M and abs(q[5] - b["y"]) < 2.0), None)
        wf_ = False
        if w is not None: wf_ = bool(w[7]); w = w[4]; self.ctx.inc("pocket_way_reused")
        else:
            if self.fjob is not None and self.fjob["kind"] == "new" and self.fjob["i"] == i: return False   # s8t341: his far search is still running (slices)
            if now - self._ws < SEARCH_GAP_S: return False   # one search (up to ~0.13 s the first time at a place) at a time
            self._ws = now; w = self.way_out(b, t, (), fs_)
            if not w and FAR_ON and fs_ is None and (k is None or n.grid[k]):   # s8t341 FAR WAY OUT: off the walking map and nothing within the usual search
                fk_ = (t, int(b["x"] // FAR_NOWAY_M), int(b["z"] // FAR_NOWAY_M))
                if self.farno.get(fk_, -1e9) > now: why += "; the far search found nothing here lately"
                elif self.fjob is None and now - self._wsf >= FAR_GAP_S:   # one far search at a time, in slices: _far_tick writes self.ways
                    self._wsf = now; self.ctx.inc("pocket_far_start")
                    self.fjob = dict(kind="new", i=i, t=t, x=b["x"], y=b["y"], z=b["z"], t0=now, cpu=0.0, sl=0, why=why,
                                     gen=self._way_gen(dict(b), t, (), None, FAR_REACH_M, FAR_POPS, FAR_BLOCKS))
                    return False
                else: self.next[i] = now + FAR_GAP_S; return False   # another man's far search runs: his turn later
            self.ways.append((b["x"], b["z"], t, now, w, b["y"], wcp_, False))
        self.next[i] = now + AGAIN_S
        self.ctx.inc("pocket_found" if w else "pocket_noway")
        if self.ctx.stats.get("pocket_found", 0) + self.ctx.stats.get("pocket_noway", 0) <= 60:
            self.ctx.log(f"POCKET bot{i} t{t} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) plan {stt}: {why} -> " + (f"out by {'land' if w[0] == 'land' else 'the water'} at ({w[1][-1][0]:.0f},{w[1][-1][1]:.0f}), {len(w[1])} m walk" + (f", {w[2]:.0f} m swim" if w[0] == "water" else "") if w else "no way out found"))
        if not w:
            if fs_: self.noway_req[i] = pl["cp"]   # another point for him (main loop)
            return False
        self.out[i] = dict(sol=b.get("sol"), path=w[1], k=0, t0=now, pr=[now, b["x"], b["z"]], blk=set(), kind=w[0], swim=w[2], exit=w[3], fs=fs_, lw=now, fight=fgt_,
                           far=wf_)   # s8t341 (review): a way the far search found walks longer and re-searches far on a stall
        r_ = self._walk(i, b, now, self.out[i])
        if r_ and fgt_ and self.ctx.plan.get(i) is pl:   # v59z225: the fight ends as the walk out starts (as fighter.stand ends it; the walk steers him)
            self._end_fight(i); self.ctx.inc("pocket_fight_out")
        return r_
    def _walk(self, i, b, now, o):
        p = o["path"]
        if math.hypot(p[o["k"]][0] - b["x"], p[o["k"]][1] - b["z"]) > 15.0: self.out.pop(i, None); self.rec.pop(i, None); return False   # he was somewhere else meanwhile (a ride)
        if now - o["lw"] > 1.0: o["pr"] = [now, b["x"], b["z"]]   # a pause (heal, a look at an enemy) is no stall
        o["lw"] = now
        if o.get("wait"):   # s8t341: his far re-search runs (slices) - he waits where he stalled
            if self.fjob is not None and self.fjob.get("o") is o: o["pr"] = [now, b["x"], b["z"]]; return True
            o["wait"] = False
        while o["k"] < len(p) - 1 and math.hypot(p[o["k"]][0] - b["x"], p[o["k"]][1] - b["z"]) < LEG_M: o["k"] += 1
        gx, gz = p[o["k"]]
        if o["k"] >= len(p) - 1 and math.hypot(gx - b["x"], gz - b["z"]) < 1.5:
            self._done(i, b, now, o); return False
        pr = o["pr"]
        if math.hypot(b["x"] - pr[1], b["z"] - pr[2]) >= STALL_M: o["pr"] = [now, b["x"], b["z"]]
        elif now - pr[0] > STALL_S and now - self._ws >= SEARCH_GAP_S:   # (one search at a time: without the slot he keeps pushing)
            self._ws = now; self.ctx.inc("pocket_walk_stall")
            for dx in range(-1, 2):
                for dz in range(-1, 2): o["blk"].add((int(math.floor(gx)) + dx, int(math.floor(gz)) + dz))
            w = self.way_out(b, self.team_of(i), o["blk"], o["fs"]) if len(o["blk"]) < 60 else None   # s8t341 (review): the usual search first, also on a far way
            if not w and o.get("far") and FAR_ON and len(o["blk"]) < 60:   # then the far one, in slices (_far_tick updates this walk)
                if self.fjob is None and now - self._wsf >= FAR_GAP_S:
                    self._wsf = now; o["wait"] = True; self.ctx.inc("pocket_far_stall")
                    self.fjob = dict(kind="stall", i=i, o=o, t=self.team_of(i), x=b["x"], y=b["y"], z=b["z"], t0=now, cpu=0.0, sl=0, why="a stall on a far way out",
                                     gen=self._way_gen(dict(b), self.team_of(i), set(o["blk"]), o["fs"], FAR_REACH_M, FAR_POPS, FAR_BLOCKS))
                else: o["pr"] = [now, b["x"], b["z"]]   # another far search runs: he pushes on and asks again at the next stall
                return True
            if not w: self.out.pop(i, None); self.rec.pop(i, None); self.ctx.inc("pocket_walk_giveup"); return False
            o.update(path=w[1], k=0, kind=w[0], swim=w[2], exit=w[3], pr=[now, b["x"], b["z"]]); p = o["path"]; gx, gz = p[0] if len(p) < 2 else p[1]
        err = (math.degrees(math.atan2(gx - b["x"], gz - b["z"])) - b.get("hd", 0.0) + 180.0) % 360.0 - 180.0
        if b.get("pose") in (1, 2) and now - o.get("pt", -1e9) > 1.5: o["pt"] = now; self.ctx.set_pose(i, "stand")
        self.ctx.send(f"ctl {i} 0.00 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS}"); self.ctx.send(f"mv {i} {gx:.2f} {gz:.2f} 1 400"); self.mover._wake(i, b); self.ctx.inc("pocket_walk_ticks")
        if o["kind"] in ("water", "swim") and i not in self.free: self.free[i] = (b.get("sol"), now + FREE_S)
        return True
    def _done(self, i, b, now, o):
        self.out.pop(i, None); self.rec.pop(i, None); self.ctx.inc("pocket_out_" + o["kind"])
        if o["kind"] == "water":
            self.free[i] = (b.get("sol"), now + FREE_S); e = o.get("exit")
            if e: self.ctx.plan[i] = dict(state="MOVE", target=(e[0], e[1]), land=(e[0], e[1]), t0=now, why="swim exit: out of a dead end", swim_exit=True, bad=[], prog=[now, b["x"], b["z"]])   # a proven exit: bf42brain swims him there
        if self.ctx.stats.get("pocket_out_land", 0) + self.ctx.stats.get("pocket_out_water", 0) <= 60: self.ctx.log(f"POCKET bot{i} out at ({b['x']:.1f},{b['z']:.1f}) after {now - o['t0']:.0f} s ({o['kind']})")
    def swum(self, i, b, now):
        """bot i swims (main loop): the walk to the water is over; s8t494 POOLSWIM: -> True while his way goes on through the water (he is driven here)"""
        o = self.out.get(i)
        if o is not None:
            if o["sol"] == b.get("sol") and o["kind"] == "swim" and now - o["t0"] <= WALK_MAX_S * 2.5: self.ctx.inc("pocket_swim_ticks"); return self._walk(i, b, now, o)
            if o["sol"] == b.get("sol") and o["kind"] == "water": self._done(i, b, now, o)
            else: self.out.pop(i, None); self.rec.pop(i, None)
    # ------------------------------------------------------------------ learning
    def watch(self, pos, now):
        """pos = [(key, x, y, z)] of every soldier on foot, about twice a second: a man who comes from the foot of a watched climb to its top passed it"""
        if not self.sites: return
        for s in self.sites:
            if s["passed"]: continue
            for key, x, y, z in pos:
                yb = y - 1.0 if y is not None else None
                if now - s["at"].get(key, -1e9) < 12.0 and math.hypot(x - s["hi"][0], z - s["hi"][1]) < BANK_M + 2.0 and (yb is None or yb >= s["hh"] - 0.5):
                    s["passed"] = True; self.ctx.inc("pocket_bank_passed"); break
                if math.hypot(x - s["lo"][0], z - s["lo"][1]) < BANK_M + 2.0 and (yb is None or yb < min(s["lo"][2] + 2.0, s["hh"] - 0.8)): s["at"][key] = now
    def _learn_bank(self, i, b, run, beyond, cp, now):
        if getattr(self.ctx, "frozen", False): return   # s8t338 (rules at brainlib/freeze.py): the world stands still (pause / quit) - nothing counted (no bank closed)
        n = self.nav; w = n.w
        wx = lambda q: (n.x0 + q % w + 0.5, n.z0 + q // w + 0.5)
        lo, hi = wx(run[0]), wx(beyond if beyond is not None else run[-1])
        s = next((q for q in self.sites if math.hypot(q["lo"][0] - lo[0], q["lo"][1] - lo[1]) < 12.0), None)
        if s is None:
            if len(self.sites) >= 12: return
            s = dict(lo=(lo[0], lo[1], self.h(*lo) or 0.0), hi=hi, hh=self.h(*hi) or self.h(*lo) or 0.0, t=now, men={}, at={}, passed=False, shut=False); self.sites.append(s)
        s["men"][i] = now
        if s["passed"] or s["shut"] or len(s["men"]) < STEEP_N or now - s["t"] < BANK_WATCH_S: return
        cells = set(); R = int(BANK_M)
        for q in run:
            qx, qz = q % w, q // w
            for dx in range(-R, R + 1):
                for dz in range(-R, R + 1):
                    a, c = qx + dx, qz + dz
                    if not (0 <= a < w and 0 <= c < n.h) or dx * dx + dz * dz > BANK_M * BANK_M: continue
                    k = c * w + a
                    if n.grid[k] or k in n.deck or (n.water is not None and n.water[k]) or k in (n.__dict__.get("no_learn") or ()): continue
                    if self.slope(n.x0 + a + 0.5, n.z0 + c + 0.5) >= STEEP: cells.add(k)
        s["shut"] = True
        if not cells or len(cells) > BANK_MAX: self.ctx.inc("pocket_bank_skip"); return
        if not isinstance(n.grid, bytearray): n.grid = bytearray(n.grid)
        for k in cells: n.grid[k] = 1; n.learned[k] = n.learned.get(k, 0) + 2
        self.closed += len(cells); self.ctx.inc("pocket_bank_closed", len(cells))
        self.ctx.log(f"POCKET bank at ({lo[0]:.0f},{lo[1]:.0f}) -> ({hi[0]:.0f},{hi[1]:.0f}): {len(s['men'])} men could not climb it, nobody did in {now - s['t']:.0f} s - {len(cells)} cells steeper than 46 deg closed (learned), walking fields rebuilt")
        try: n.grid_changed(cells, "pocket bank", self.ctx.log, first=(cp,))
        except Exception as e: self.ctx.inc("pocket_regrid_exc"); self.ctx.log(f"POCKET regrid failed {e!r}")
