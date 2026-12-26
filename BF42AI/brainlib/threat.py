"""v49o (USER 2026-10-31: bots should use buildings / cover pre-emptively when moving toward known enemies) - THREAT-AWARE ROUTES.
Per team, every THREAT_S: the enemy positions the team knows (perception team memory, younger than MEM_S, clustered to CLUSTER_M) mark 4 m
EXPOSURE cells: cells reached by radial rays (v49p; was one nav._los per cell) from an enemy cluster within EXPO_R on the 1 m walking map (walls block).
Then per capturable point a team cost field = the point-field cost model (10/14 per step, wall penalty, no corner cutting) + EXPO_COST
for entering an exposed cell + the through-building links (inside a building = not exposed). Exposure and fields are built in slices
(THREAT_POPS heap pops or RAYS_PER_YIELD exposure rays per brain loop - ARCHITECTURE §0) and swapped in when complete; until then the static point field is used.
waypoint(team, cp, ...) = nav.waypoint_f on the team field (links on). All values [D]."""
import math, heapq, array
try: from brainlib.oneway import code as _lc   # s8t510 ONEWAY
except ImportError: from oneway import code as _lc   # (the map tools load the modules by themselves)
INF = 65535
NB = ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14))
THREAT_S, MEM_S, CLUSTER_M, EXPO_R, EXPO_CELL, EXPO_COST, THREAT_POPS, MAX_CLUSTERS = 10.0, 12.0, 6.0, 90.0, 4, 30, 600, 10
NRAY, RAY_STEP, RAYS_PER_YIELD = 240, 0.7, 60   # v49p [D]: 1.5 deg apart = 2.4 m at 90 m (< the 4 m cell)
# v59z62f (USER s8t125: 'if bots are not engaged in direct combat and are trying to get to a point on the map with combat surrounding it, they should
# generally always take the route that has the least exposure from flanking fire/threats ... If they need to get somewhere quickly, then they can
# weight the risks and take more open routes, but I continue to kill unaware bots on their flanks'; FACT [V s8t124 HUMANHIT / HUMANSUM]: the player's
# hits on bots came from 76-169 m (kill_m_avg 612 incl. vehicles) - beyond the old 45 m exposure radius; and an UNSEEN shooter is never in the team's
# memory, so the old field (known enemies < 12 s only) left those routes 'safe'). Now [D]: exposure out to 90 m, a known enemy costs 30 per cell
# (was 15), plus PROBABLE threats at PROB_COST: enemies the team knew in the last PROB_MEM_S (own history - perception forgets after 8 s),
# enemy-held control points and the trusted human firing spots (self.probable, set by bf42brain). Urgent movers skip the field (bf42brain).
PROB_COST, PROB_MEM_S, MAX_PROB = 12, 90.0, 8
DEATH_MIN, DEATH_COST = 2, 8   # [D] v59z69: an 8 m cell where 2+ players of the team died on foot (replays) costs 8 per 1 m step for that team
# s8t334 CONCEALED ROUTES IN A LETHAL MOD (USER FH Foy 2026-12-03: bots 'advancing in the open and not utilizing cover whilst advancing/concealment
# (i.e. the forrests on both sides of the road)'; facts in brainlib/conceal.py): with self.conceal set (bf42brain, lethal mods, switch 'concealroute')
# (1) a wood stops an exposure ray after FOREST_STOP wood cells (4 m) and the wood cells it reaches cost a third (the treeline is seen, not the wood
# behind it); (2) a KNOWN enemy cluster (not the probable ones) also casts NRAY_LONG rays every LONG_STEP m out to self.long_r (the soldiers' sight,
# at most LONG_R_MAX): open cells beyond EXPO_R cost EXPO_LONG_COST - a long-range rifle across an open field makes the wood beside it the cheaper
# way (offline on Foy's own data, analysis B: +2 % length, -62 % metres in the shooter's sight). Rays sample the walking map (walls / trunks stop
# them, every LONG_STEP m - a thin wall can be missed), no terrain (a rise does not hide). Base game (no conceal): unchanged. All values [D].
NRAY_LONG, LONG_STEP, LONG_R_MAX, EXPO_LONG_COST, FOREST_STOP = 360, 2.0, 250.0, 20, 2
CELLS_PER_YIELD = 2000   # [D] s8t334 review: about 4 ms of _cellcost per brain loop
OWN_WOOD_M = 20.0        # [D] s8t334 review: a known enemy IN a wood sees out through this much of it (the wood mask reaches 8-12 m past the last
OWN_WOOD_M2 = OWN_WOOD_M * OWN_WOOD_M   # trees, conceal.BOX; was: blind after FOREST_STOP cells - 0 open cells in view from 3 cells deep)
# s8t367 WETEXPO (USER 2026-12-08 Wake test: 'Bots should avoid swimming in water if they suspect they may be targeted shortly/are under active fire.
# I noticed some bots attempting wide flanks in the water, which is okay and they should, but they're doing so kind of recklessly and then being
# caught unable to defend themselves in the water'). FACTS [V code]: a swimmer cannot fire, crouch or take cover, yet an exposed swim cell cost the
# same exposure as an exposed dry one; [V Wake 2026-12-07 23:49 log]: 175 SWIM lines, 56 'slid off the dry route'. RULE [D] (switch wetexpo): an
# exposed swim cell (nav.water) costs WET_EXPO_MULT times its exposure, a wading cell (nav.wade, s8t366) in proportion to its wade cost - a flank
# through water the enemy cannot see stays as cheap as before. 0 = as before
try:
    from . import switches as _sw67; WETEXPO_ON = _sw67.flag("wetexpo", True)
except Exception: WETEXPO_ON = True
WET_EXPO_MULT, WADE_FULL_PEN = 3, 20   # WADE_FULL_PEN = nav.WADE_WATER_PEN (a wade cell at its full cost counts as swimming)

class Threat:
    def __init__(self, ctx, nav, perc, cps):
        self.ctx, self.nav, self.perc, self.cps = ctx, nav, perc, list(cps)
        self.f = {}; self.job = None; self.dead = None; self.want = None; self.last_ex = {}; self.queue = []; self.next_t = 0.0
        self.hist = {1: [], 2: []}; self.probable = None   # v59z62f: (x, z, t) of past known clusters per team; probable(team, now) -> [(x, z)]
        self.conceal = None; self.long_r = None   # s8t334: brainlib/conceal.Conceal and the long-range exposure radius (bf42brain, lethal mods)
        self.cw, self.ch = (nav.w + EXPO_CELL - 1) // EXPO_CELL, (nav.h + EXPO_CELL - 1) // EXPO_CELL
        self._prep(); self._rays()   # v49p: move masks (~0.25 s) and ray offsets at brain start, not mid-game
    def load_deaths(self, lvl):
        """v59z69 (USER 'Lets do 1-6' - 5 death map; FACT [V replay d8hmhsud5e]: 437 on-foot deaths in 332 8 m cells): replay_learned.json 'deaths'
        -> per team the exposure cells (4 m) of 8 m cells with DEATH_MIN or more deaths of that team get DEATH_COST (below a probable threat's
        PROB_COST): routes of that team prefer other ground when they have the choice. -> cells per team"""
        self.death = {1: {}, 2: {}}
        try:
            from .learnstore import replay_learned
            nv = self.nav
            for key, n in replay_learned(lvl, "deaths").items():
                t, x, z = (int(float(q)) for q in key.split(","))
                if t not in self.death or n < DEATH_MIN: continue
                for ox in (0, EXPO_CELL):
                    for oz in (0, EXPO_CELL):
                        gx, gz = x + ox - nv.x0, z + oz - nv.z0
                        if 0 <= gx < nv.w and 0 <= gz < nv.h: self.death[t][(gz // EXPO_CELL) * self.cw + gx // EXPO_CELL] = DEATH_COST
        except Exception as e_: self.ctx.log(f"DEATHMAP load failed {e_!r}")
        return {t: len(v) for t, v in self.death.items()}
    def _clusters(self, team, now):
        out = {}
        for e, v in (self.perc.mem.get(team) or {}).items():
            if now - v[3] > MEM_S or (isinstance(e, int) and self.dead is not None and self.dead(e)): continue
            q = (round(v[0] / CLUSTER_M), round(v[2] / CLUSTER_M)); c = out.setdefault(q, [0.0, 0.0, 0]); c[0] += v[0]; c[1] += v[2]; c[2] += 1
        cl = sorted(((c[0] / c[2], c[1] / c[2], c[2]) for c in out.values()), key=lambda c: -c[2])
        return cl[:MAX_CLUSTERS]
    def _rays(self):
        """v49p: NRAY rays from a cell centre, cell offsets every RAY_STEP m out to EXPO_R; a diagonal move also lists the corner cell first
        (blocked corner = blocked ray, like nav._los checking floor / ceil points)"""
        if hasattr(self, "_rl"): return self._rl
        rl = []
        for a in range(NRAY):
            dx, dz = math.sin(2 * math.pi * a / NRAY), math.cos(2 * math.pi * a / NRAY); pts = []; px = pz = 0; t = RAY_STEP
            while t <= EXPO_R:
                ox, oz = math.floor(0.5 + dx * t), math.floor(0.5 + dz * t)
                if (ox, oz) != (px, pz):
                    if ox != px and oz != pz: pts.append((ox, pz))
                    pts.append((ox, oz)); px, pz = ox, oz
                t += RAY_STEP
            rl.append(tuple(pts))
        self._rl = rl; return rl
    def _rays_long(self):
        """s8t334: NRAY_LONG rays, a 1 m cell offset every LONG_STEP m out to self.long_r; flag = beyond EXPO_R (the long-range part)"""
        if getattr(self, "_rll_r", None) == self.long_r: return self._rll
        rl = []; R = min(LONG_R_MAX, float(self.long_r or 0.0))
        for a in range(NRAY_LONG):
            dx, dz = math.sin(2 * math.pi * a / NRAY_LONG), math.cos(2 * math.pi * a / NRAY_LONG); pts = []; prev = None; t = LONG_STEP
            while t <= R:
                q = (math.floor(0.5 + dx * t), math.floor(0.5 + dz * t))
                if q != prev: pts.append((q[0], q[1], t > EXPO_R)); prev = q
                t += LONG_STEP
            rl.append(tuple(pts))
        self._rll, self._rll_r = rl, self.long_r; return rl
    def _expo_gen(self, team, now):
        """generator: exposure (bytearray over the 4 m cells) of team's known enemy clusters; v49p: radial rays on the walking map
        (was one grid LOS per 4 m cell: ~5 ms per loop in t97f2); yields after every RAYS_PER_YIELD rays"""
        nv = self.nav; w, h, g = nv.w, nv.h, nv.grid; ex = bytearray(self.cw * self.ch); n = 0; E, cw = EXPO_CELL, self.cw
        known = [(x, z) for x, z, _ in self._clusters(team, now)]
        hs = self.hist[team]; hs[:] = [q for q in hs if now - q[2] <= PROB_MEM_S] + [(x, z, now) for x, z in known]
        prob = [(q[0], q[1]) for q in hs if now - q[2] > MEM_S]
        try: prob += list(self.probable(team, now) or ()) if self.probable else []
        except Exception as e_: self.ctx.inc("threat_prob_exc"); prob = prob
        pq_ = []
        for x, z in prob:   # one source per CLUSTER_M x 3 cell, not within CLUSTER_M of a known enemy
            if any(abs(x - a) < 3 * CLUSTER_M and abs(z - b) < 3 * CLUSTER_M for a, b in known + pq_): continue
            pq_.append((x, z))
        self.ctx.inc(f"threat_prob_src_t{team}", len(pq_[:MAX_PROB]))
        fo = self.conceal.fo if self.conceal is not None else None   # s8t334: wood cells (same 4 m grid)
        lng = fo is not None and bool(self.long_r) and self.long_r > EXPO_R
        for (x, z), cost in [(k, EXPO_COST) for k in known] + [(k, PROB_COST) for k in pq_[:MAX_PROB]]:
            ke = nv.open_k(x, z, 3)
            if ke is None: continue
            gx, gz = ke % w, ke // w
            if fo is None:
                for ray in self._rays():
                    for ox, oz in ray:
                        a, b = gx + ox, gz + oz
                        if not (0 <= a < w and 0 <= b < h) or g[b * w + a]: break
                        c_ = (b // E) * cw + a // E
                        if ex[c_] < cost: ex[c_] = cost
                    n += 1
                    if n % RAYS_PER_YIELD == 0: yield None
                continue
            cf = cost // 3
            own0 = fo[(gz // E) * cw + gx // E] == 1   # review: a source in a wood sees out through OWN_WOOD_M of it (its treeline + the mask's margin)
            for ray in self._rays():   # s8t334: a wood stops the ray after FOREST_STOP of its cells; those cells cost a third
                nf = 0; lf = -1; own = own0
                for ox, oz in ray:
                    a, b = gx + ox, gz + oz
                    if not (0 <= a < w and 0 <= b < h) or g[b * w + a]: break
                    c_ = (b // E) * cw + a // E
                    if fo[c_]:
                        if own:
                            if ox * ox + oz * oz > OWN_WOOD_M2: break
                        else:
                            if c_ != lf: nf += 1; lf = c_
                            if nf > FOREST_STOP: break
                        if ex[c_] < cf: ex[c_] = cf
                        continue
                    own = False   # out of the source's own wood: a later wood counts FOREST_STOP cells
                    if ex[c_] < cost: ex[c_] = cost
                n += 1
                if n % RAYS_PER_YIELD == 0: yield None
            if not lng or cost != EXPO_COST: continue
            cl_ = EXPO_LONG_COST // 3; nl = 0
            for ray in self._rays_long():   # s8t334: a known enemy's long-range sight (open cells beyond EXPO_R)
                nf = 0; lf = -1; own = own0
                for ox, oz, far in ray:
                    a, b = gx + ox, gz + oz
                    if not (0 <= a < w and 0 <= b < h) or g[b * w + a]: break
                    c_ = (b // E) * cw + a // E
                    if fo[c_]:
                        if own:
                            if ox * ox + oz * oz > OWN_WOOD_M2: break
                        else:
                            if c_ != lf: nf += 1; lf = c_
                            if nf > FOREST_STOP: break
                        if far and ex[c_] < cl_: ex[c_] = cl_
                        continue
                    own = False
                    if far and ex[c_] < EXPO_LONG_COST: ex[c_] = EXPO_LONG_COST; nl += 1
                n += 1
                if n % RAYS_PER_YIELD == 0: yield None
            self.ctx.inc("threat_long_cells", nl); self.ctx.inc("threat_long_src")
        for c_, cost in (getattr(self, "death", None) or {}).get(team, {}).items():   # v59z69: where this team's players died most (replays)
            if c_ < len(ex) and ex[c_] < cost: ex[c_] = cost
        return ex
    def _prep(self):
        """v49p: once - per open cell a bit mask of the allowed 8-neighbour moves (in the map, open, no corner cutting)"""
        if hasattr(self, "_mask"): return
        if hasattr(self.nav, "_build_mask"): self.nav._build_mask(); self._mask, self._moves = self.nav._mask, self.nav._moves; return   # v58z: one mask, shared with nav.clean_*
        nv = self.nav; w, h, g = nv.w, nv.h, nv.grid; mk = bytearray(w * h)
        for k in range(w * h):
            if g[k]: continue
            gx, gz = k % w, k // w; m_ = 0
            for j, (ox, oz, c) in enumerate(NB):
                a, b = gx + ox, gz + oz
                if 0 <= a < w and 0 <= b < h and not g[b * w + a] and not (ox and oz and (g[gz * w + a] or g[b * w + gx])): m_ |= 1 << j
            mk[k] = m_
        self._mask = mk; self._moves = tuple((1 << j, oz * w + ox, c) for j, (ox, oz, c) in enumerate(NB))
    def _cellcost_gen(self, ex):
        """v49p: entry cost per cell = wall penalty + the cell's exposure cost (v59z62f: EXPO_COST known / PROB_COST probable) on 4 m cells;
        s8t334 (review): yields every CELLS_PER_YIELD exposed cells (the long-range exposure marks far more cells)"""
        nv = self.nav; nv._build_pen(); cc = bytearray(nv._pen); w, h, E = nv.w, nv.h, EXPO_CELL; n = 0
        wat_ = getattr(nv, "water", None) if WETEXPO_ON else None; wd_ = getattr(nv, "wade", None) if WETEXPO_ON else None   # s8t367 wetexpo
        if wat_ is not None and len(wat_) != w * h: wat_ = None
        if wd_ is not None and len(wd_) != w * h: wd_ = None
        for ci in range(len(ex)):
            if not ex[ci]: continue
            cx, cz = (ci % self.cw) * E, (ci // self.cw) * E; e_ = ex[ci]
            for z in range(cz, min(cz + E, h)):
                for x in range(cx, min(cx + E, w)):
                    k_ = z * w + x; a_ = e_
                    if wat_ is not None and wat_[k_]: a_ = e_ * WET_EXPO_MULT
                    elif wd_ is not None and wd_[k_]: a_ = e_ + (e_ * (WET_EXPO_MULT - 1) * min(wd_[k_], WADE_FULL_PEN)) // WADE_FULL_PEN
                    cc[k_] = min(255, cc[k_] + a_)
            n += 1
            if n % CELLS_PER_YIELD == 0: yield None
        return cc
    def _cellcost(self, ex):
        """the whole of _cellcost_gen at once (tools/navcheck.py)"""
        g_ = self._cellcost_gen(ex)
        try:
            while True: next(g_)
        except StopIteration as s_: return s_.value
    def _field_gen(self, cp, cc):
        """walking-cost field toward point cp on cell costs cc (same model as nav.point_field / the nav file, + links); yields every THREAT_POPS pops"""
        nv = self.nav; w, h, g = nv.w, nv.h, nv.grid; self._prep(); mk, mv = self._mask, self._moves
        if getattr(nv, "helper", None) is not None:   # s8t442 SECONDCORE (brainlib/secondcore.py)
            f_ = yield from nv.helper.field(nv.cp_seeds(*nv.cps[cp][:2]), bytes(cc), False, frozenset(nv.link_bad), False, False)
            if f_ is not None: return f_
        cx, cz, rad = nv.cps[cp]; d = array.array('H', [INF]) * (w * h); pq = []
        for z in range(int(cz - 4), int(cz + 5)):
            for x in range(int(cx - 4), int(cx + 5)):
                gx, gz = x - nv.x0, z - nv.z0
                if 0 <= gx < w and 0 <= gz < h and not g[gz * w + gx] and (x - cx) ** 2 + (z - cz) ** 2 <= 16: d[gz * w + gx] = 0; pq.append((0, gz * w + gx))
        heapq.heapify(pq); n = 0; ladj, bad = nv.ladj, nv.link_bad; pop, push = heapq.heappop, heapq.heappush
        while pq:
            dd, k = pop(pq); n += 1
            if n % THREAT_POPS == 0: yield None
            if dd > d[k]: continue
            m_ = mk[k]
            for bit, off, c in mv:
                if m_ & bit:
                    m = k + off; nd = dd + c + cc[m]
                    if nd < d[m] and nd < INF: d[m] = nd; push(pq, (nd, m))
            if k in ladj:
                for m, c, li in ladj[k]:
                    if li in bad or _lc(li, nv.links[li], m) in bad: continue
                    nd = dd + c
                    if nd < d[m] and nd < INF: d[m] = nd; push(pq, (nd, m))
        return d
    def _work(self):
        """one team at a time: exposure, then one field per point the team is travelling to (v49p: self.want(team); a team whose exposure
        did not change since its last fields keeps them)"""
        for team in (1, 2):
            ex = yield from self._expo_gen(team, self._now)
            ne = len(ex) - ex.count(0); self.ctx.inc(f"threat_expo_cells_t{team}", ne)
            # v59z86 / v59z87 (brainlib/hstrat.py): the players' approach routes to a point get a field of their OWN (self.fa), built beside the
            # ordinary one (self.f) and also when no enemy is known; waypoint() gives it to the members of the one flank squad only
            ap = getattr(self, "strat", None); fa = self.__dict__.setdefault("fa", {}); fav = self.__dict__.setdefault("fav", {})
            want = [cp for cp in self.cps if self.want is None or cp in self.want(team)]
            apw = [cp for cp in want if ap is not None and ap.has(team, cp) and ap.flank_squad(team, cp, self._now) is not None]   # only while a squad attacks that point (sim: fields were built for points the team merely walked to)
            norm = want if ne else []   # nothing known / nothing exposed -> the static field is the same route
            for cp in self.cps:
                if cp not in norm: self.f.pop((team, cp), None)
                if cp not in apw: fa.pop((team, cp), None); fav.pop((team, cp), None)
            if not norm and not apw: self.last_ex[team] = None; continue
            same = self.last_ex.get(team) == ex
            todo = [cp for cp in norm if not (same and (team, cp) in self.f)]
            todo_a = [cp for cp in apw if not (same and (team, cp) in fa and fav.get((team, cp)) == ap.nroutes(team, cp))]
            if not todo and not todo_a: self.ctx.inc("threat_same"); continue
            self.last_ex[team] = ex; cc = yield from self._cellcost_gen(ex); yield None
            for cp in todo:
                f = yield from self._field_gen(cp, cc)
                self.f[(team, cp)] = f; self.ctx.inc("threat_fields")
            for cp in todo_a:
                cc_ = ap.apply(team, cp, cc)
                if cc_ is cc: continue
                yield None
                f = yield from self._field_gen(cp, cc_)
                fa[(team, cp)] = f; fav[(team, cp)] = ap.nroutes(team, cp); self.ctx.inc("threat_fields_approach")
    def tick(self, now):
        self._now = now
        gv_ = getattr(self.nav, "grid_ver", 0)
        if gv_ != self.__dict__.get("_gv", 0):   # v59z209 (nav.py REGRID_BUDGET_S): a door / wire gate changed the walking grid -> every team field again
            self._gv = gv_; self.job = None; self.next_t = now; self.f.clear(); self.last_ex.clear()
            for a_ in ("fa", "fav"): self.__dict__.get(a_, {}).clear()
            self.ctx.inc("threat_regrid")
        if self.job is None and now >= self.next_t:
            self.next_t = now + THREAT_S; self.job = self._work(); self.ctx.inc("threat_cycles")
        if self.job is not None:
            try: next(self.job)
            except StopIteration: self.job = None
    def waypoint(self, team, cp, x, z, hint=None, ck=None):
        fa_ = self.__dict__.get("fa", {}).get((team, cp)) if ck is not None else None   # v59z87: the players' way in - the flank squad's men only (ck = the bot)
        if fa_ is not None:
            ap = getattr(self, "strat", None)
            if ap is not None and ap.uses(team, cp, ck):
                self.ctx.inc("threat_wp_approach")
                return self.nav.waypoint_f(fa_, self.nav.mfield[cp], x, z, hint=hint, links=True, ck=ck)
        f = self.f.get((team, cp))
        if f is None: return self.nav.waypoint(cp, x, z, hint=hint, ck=ck)
        self.ctx.inc("threat_wp")
        return self.nav.waypoint_f(f, self.nav.mfield[cp], x, z, hint=hint, links=True, ck=ck)   # v53f ck: per-bot waypoint reuse (nav.waypoint_f)
