"""v45a approach lanes (user 12:31 step 2: 2-3 approach lanes per point, bots spread across lanes, prefer side/rear approaches).
DESIGN (values are design choices, not game facts):
- main lane = the plain nav field route to the point (unchanged behaviour).
- flank lanes = walk first to a VIA point just outside the capture radius (radius + VIA_OUT_M) at the main route's arrival bearing
  +/- FLANK_DEG, then to the point. The main bearing is where the field route from the bot crosses that ring (the side the bot would
  normally arrive from). Bearings are quantised to BRG_STEP so via fields are shared between bots (one field ~0.15 s, cached).
- a flank is a candidate only if the bot is >= MIN_DIRECT_M (walking) from the point and the via route costs <= MAX_DETOUR x direct
  + DETOUR_ADD_M.
- choice: score = route cost (m) + LANE_SPREAD_M per same-team bot already travelling that lane to that point + MAIN_EXTRA_M on main
  (the user prefers flanking).
"""
import math, os, json, sys
import random
try:   # v59z193: the wide-flank candidate pass runs on numpy when it is there (BF42AI/pylib, see naval.py); without it the Python loop
    import numpy as np
except ImportError:
    _pl = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pylib")
    if os.path.isdir(_pl) and _pl not in sys.path: sys.path.append(_pl)
    try: import numpy as np
    except ImportError: np = None
LANE_JITTER = 0.25   # [D] v59z109 0.15 -> 0.25 (USER 2026-11-15: less predictable; my judgement, no measurement); v59z55: lane cost x 0.75..1.25 at random per choice (variety; a much better lane still wins)

INF = 65535
VIA_OUT_M = 20.0   # v48z8 (USER 2026-10-31: flank significantly more, open up the battlefield): was 15
FLANK_DEG = 70.0
BRG_STEP = 15.0
MIN_DIRECT_M = 35.0   # v48z8: was 45
MAX_DETOUR, DETOUR_ADD_M = 2.2, 40.0   # v48z8: was 1.6, 20
LANE_SPREAD_M = 40.0   # v58 (USER 2026-11-02 s7t23: infantry bunched up, 5+ killed by one artillery shell - spread out, take more routes): was 25
MAIN_EXTRA_M = 140.0   # v48z8: was 30 (t96p: main 134 / left 82 / right 74 - 96 of 150 logged mains were 'field(s) pending'); v58m (USER 2026-11-02 s7t36: use all the open ground around the hill points; main 338 / flanks 146): 90 -> 140
VIA_REACH_M = 4.0
# s8t490 VIALAST. FACTS [V ORBITSTOP / CIRCLE lines of the Foy round 12-21 04:23-04:28, code]: bot17 ran round (777.7,875.0) for 24 s at 5 m/s (+1963 deg) and straight through it at least twice, bot63 round (857.7,1062.0); one unchanged
# target, 0 route points. It is the side slot (5-20 m beside) of the LAST point of a flank path: that point was passed only within 2 m of the point itself or, as a slot, with a next point on the path; since s8t473 the slot stays
# for 20 s, the mover said 'arrived' at every pass and nobody listened. RULE [D]: a man at his slot of the last point has done the path - on to the objective. Switch vialast
from . import switches as _sw490l, ticketdrive as _td496
VIALAST_ON = _sw490l.flag("vialast", True)
def last_done(b, sp_tg, vp, pass_m):
    """True when the man b stands at his side slot sp_tg = ((x, z), waypoint) of the only point left of his flank path vp"""
    return VIALAST_ON and len(vp) == 1 and sp_tg is not None and sp_tg[1] == (vp[0][0], vp[0][1]) and math.hypot(sp_tg[0][0] - b["x"], sp_tg[0][1] - b["z"]) < pass_m
# v48z9 (USER 2026-10-31: "consider all areas up to the map's out-of-bounds edge for flanking, not an arbitrary distance"): WIDE flank vias = open
# cells on a LATTICE_M lattice over the whole ACTIVE COMBAT AREA (Maps/<Level>/map.json 'combat_area' [x, z, w, h] from the level's Init.con
# 'game.setActiveCombatArea'; [U] argument order read as min x, min z, size x, size z), inset CA_INSET_M. Route cost = walking cost bot -> via (a
# field from the bot's start cell, quantised to START_Q_M so nearby bots share it) + via -> point (the precomputed point field). A via must lie
# >= VIA_MIN_OUT_M outside the capture radius and >= FLANK_MIN_DEG off the main arrival bearing (FLANK_DEG_BONUS per extra degree); the detour cap stays a COST bound
# (MAX_DETOUR x direct + DETOUR_ADD_M). Score adds LANE_SPREAD_M per same-side bot and VIA_CROWD_COST per other bot's via within VIA_CROWD_M
# (spreads bots across the area). The walk to the via follows the start field backwards (no extra field). [D] all values.
WIDE = True
LATTICE_M, CA_INSET_M, START_Q_M = 10.0, 6.0, 16.0   # v49j: start fields shared over 16 m cells (was 8) - fewer point fields
VIA_MIN_OUT_M, FLANK_MIN_DEG, FLANK_DEG_BONUS = 15.0, 60.0, 0.5   # bonus: score -0.5 m per degree beyond FLANK_MIN_DEG (wider flanks win)
VIA_CROWD_M, VIA_CROWD_COST = 30.0, 25.0
VIA_FRAC, VIA_MIN_M, VIA_MAX_M = 0.35, 40.0, 90.0   # [D] v58l: flank via at least 35 % of the direct distance from the point, clamped 40..90 m


# v53f (USER 2026-11-01 "Lets do 1 & 3", option 1; s7t3 profile: point_field 18.3 ms + lanes.choose 13.7 ms per loop, mostly the 1 m START fields): the
# start field is a COARSE field (nav.coarse_field, 4 m cells, ~1/16 of the pops); the via -> point part stays the exact 1 m CP field. The walk path to
# the via = the coarse descent's representative 1 m cells, every hop checked on the live 1 m grid (nav._los); a blocked hop is bridged by a local grid
# A* (SPLICE_EXP expansions [D]); a hop that cannot be bridged -> no path (objective_step then plans bot -> via with nav.astar_xz, as before).
COARSE = True
SPLICE_EXP = 800
CF_SCALE = 0.97   # v53f: coarse start costs ran a median 1.03x the 1 m field's (offline t53f, 1793 Tobruk pairs, p5 1.00 / p95 1.09) -> scaled back for the score
# v59x SIDE SLOPES (USER s8t28: "send more up the sideslopes"). FACT s8t28: LANE main 91 / left 29 / right 35; 13 bots sampled on opened slope
# ground; side slopes beside an approach road lie close to the main arrival bearing, so the >= FLANK_MIN_DEG test rejected them as vias. [D]: a
# lattice via on OPENED ground (the walking map's slope layer meta['slope']: 30-40 deg cells + the flat ground behind them, tools/navslope.py) only
# needs SLOPE_MIN_DEG off the main bearing and scores SLOPE_BONUS_M less; the detour cap is unchanged. Maps without a slope layer: no change.
SLOPE_MIN_DEG, SLOPE_BONUS_M = 20.0, 100.0
# v59z96 COVERED APPROACH (USER Market Garden test 4: 'Bots should avoid taking routes without object or terrain cover from the expected
# point of attack when possible. I've noticed a lot of engagements on the STNBridge Cap point that seem to be largely without cover').
# FACTS [V code + test 4 log]: a lane's score was route length, lane load and flank angle - nothing asked whether the approach can be seen;
# the threat-aware route fields (threat.py) know walls only, no terrain, and were rebuilt 13 times in 33.6 min (threat_cycles: one full set
# every ~2.6 min, 37 fields). RULE [D]: an approach is expected to be watched from the point itself when it is not ours, else from the
# nearest enemy-owned point - by eyes on a ring outside its capture radius (_eyes); a 10 m cell is EXPOSED when it lies within COVER_VIEW_M
# and neither the terrain (vnav heights, eye 1.6 m, chest 1.0 m) nor a blocked walking cell hides a man there from the 3 eyes nearest his
# bearing (cached per point and cell). Every lane pays COVER_W m of score per exposed
# metre of its final approach: main = the last COVER_LEG_M along its arrival bearing, a flank = the last COVER_LEG_M of the straight leg via -> point.
COVER_ON = True
COVER_W, COVER_STEP_M, COVER_VIEW_M, COVER_LEG_M, COVER_KEEP_M = 1.5, 10.0, 250.0, 90.0, 8.0
COVER_NEW_MAX = 120   # [D] new cells tested per lane choice (up to 3 eyes each); the rest wait for the next choice
COVER_EYE_OUT_M = 15.0   # [D] the watching eyes stand this far outside the point's capture radius (hold.OUT_RINGS 4-24 m)
JOIN_TRY = 60   # v49q [D]: chain cells (nearest first) tested for line of sight from the bot's cell
# v59z193 SPEED (USER 2026-11-26: 'Let's address the stutter'; FACT [V s8t283 sim GuadalCanal profile]: choose 67 ms per call (131 calls, 8.8 s of 85 s;
# its own loop 2.2 s, _exposed_m 3.3 s for 365596 calls = ~2800 per choice, the crowd sum 0.9 s) - one choice can hold a loop over two frames). Same
# score, found faster: the cheap part (route cost, angle tests, flank / slope bonus, lane load) for every lattice via in one numpy pass (_wide_cands);
# then the candidates in order of that part, the crowd and cover costs (both >= 0) added one by one until the next candidate's cheap part alone
# reaches the best total - none after it can win. The cover test's budget of new cells (COVER_NEW_MAX) now goes to the best candidates first.

# s8t506 BRIDGELANE (USER 2026-12-23 Amiens: 'quickly going across the main non-flank bridge would have been quicker and easier'). FACTS [V replay / log 00:59-01:11]: 24 of the 26 French
# who swam the river were on a flank lane; the start field that prices the way to a flank point is made on the block graph, which has no links - and the main bridge is a link there (as on
# 35 maps), so for a flanker the river was the only way over. RULE [D] (switch bridgelane): the price of the way to a flank point is the cheaper of the block graph's own way and the way
# over one bridge that is a link (nav.bridges(): start -> bridge -> point, both from block fields); such a lane's path ends at the bridge (self.bridge: link, near cell, far cell),
# bf42brain walks the bridge as any link and plans the rest on the far side. 0 = as before
try:
    from . import switches as _sw506; BRIDGELANE_ON = _sw506.flag("bridgelane", True)
except Exception: BRIDGELANE_ON = True
BR_GAIN, BR_FAR = 100, 1 << 28   # [D] 0.1 m: a bridge has to save 10 m

class Lanes:
    def __init__(self, ctx, nav, hits):
        self.bridge = {}; self._brl = None; self._brc = {}   # s8t506 BRIDGELANE: bot -> (link, near cell, far cell) of the lane last chosen; the bridges; start cell -> priced field
        self.expo = {}; self.eyes = {}; self.cps = None; self._cb = 0
        self.rim = set()   # v59z96: deck-rim cells (blocked on the walking map so nobody steps off a bridge) - no cover: a man on a deck is seen across them
        try:
            for key in (json.load(open(os.path.join(os.path.dirname(nav.path), "deck_rim.json"))).get("cells") or {}):
                x, z = (int(float(q)) for q in key.split(",")); k = nav._k(x + 0.5, z + 0.5)
                if k is not None: self.rim.add(k)
        except (OSError, ValueError, AttributeError, TypeError): pass   # v59z96: (eye, 10 m cell) -> exposed; cps = brainlib.cps.CPs (ownership), set by bf42brain
        self.ctx, self.nav, self.hits = ctx, nav, hits
        self.via_cache = {}   # (cp, quantised bearing) -> (x, z, k) or None
        self.paths = {}; self._lat = None; self._latn = None; self.meta = {}   # v48z11: botIdx -> (main bearing, via angle off it) of the last choose()   # v48z9: botIdx -> walk path to its wide via; lattice of candidate via cells
        self.ca = None
        self.smask = None   # v59x: opened slope ground (nav meta['slope'])
        try:
            import zlib, base64
            if nav.meta.get("slope"):
                sm = zlib.decompress(base64.b64decode(nav.meta["slope"]))
                if len(sm) == nav.w * nav.h: self.smask = sm
        except Exception: self.smask = None
        try:
            mj = json.load(open(os.path.join(os.path.dirname(nav.path), "map.json")))
            x, z, w, h = mj["combat_area"]; self.ca = (x, z, x + w, z + h)
        except (OSError, ValueError, KeyError, TypeError, AttributeError): pass

    def start_cell(self, b):
        """v49k: the shared start cell of a bot's flank start field (16 m quantisation, nearest open cell within 4 m) or None"""
        q = START_Q_M; return self.nav.open_k(math.floor(b["x"] / q) * q + q / 2, math.floor(b["z"] / q) * q + q / 2, 4)

    def prewarm(self, bots, budget_s):
        """v49k (USER 2026-10-31: build the spawn-area flank fields at the start instead of mid-game - t97a2: 1599 'field pending' waits):
        full start fields for the start cells of the given bots, the most-populated cells first, until budget_s seconds are used.
        -> (fields built, cells wanted, seconds)"""
        import time as _t
        cnt = {}
        for b in bots:
            k = self.start_cell(b)
            if k is not None: cnt[k] = cnt.get(k, 0) + 1
        t0 = _t.time(); built = 0
        if WIDE:   # v59z193: the via lattice (0.1 s on GuadalCanal) at the start, not in the round's first lane choice
            try:
                self._lattice()
                if np is not None and (not COARSE or hasattr(self.nav, "_cn")): self._lat_np()
            except Exception as e_: self.ctx.log(f"LANES lattice prewarm exception {e_!r}")
        for k in sorted(cnt, key=lambda c: -cnt[c]):
            if _t.time() - t0 > budget_s: break
            if (self.nav.coarse_field_now(k) if COARSE else self.nav.point_field_now(k)) is not None: built += 1
        if WIDE and np is not None and self._latn is None and (not COARSE or hasattr(self.nav, "_cn")):
            try: self._lat_np()
            except Exception as e_: self.ctx.log(f"LANES lattice prewarm exception {e_!r}")
        return built, len(cnt), _t.time() - t0

    def _lattice(self):
        if self._lat is not None: return self._lat
        nv = self.nav; x0, z0, x1, z1 = self.ca if self.ca else (nv.x0, nv.z0, nv.x0 + nv.w, nv.z0 + nv.h)
        x0, z0 = max(x0, nv.x0) + CA_INSET_M, max(z0, nv.z0) + CA_INSET_M; x1, z1 = min(x1, nv.x0 + nv.w) - CA_INSET_M, min(z1, nv.z0 + nv.h) - CA_INSET_M
        out = []; x = x0
        while x <= x1:
            z = z0
            while z <= z1:
                k = nv.open_k(x, z, 2)
                if k is not None and nv._clear(nv.x0 + k % nv.w + 0.5, nv.z0 + k // nv.w + 0.5, nv.x0 + k % nv.w + 0.5, nv.z0 + k // nv.w + 0.5):
                    out.append((k, nv.x0 + k % nv.w + 0.5, nv.z0 + k // nv.w + 0.5))
                z += LATTICE_M
            x += LATTICE_M
        self._lat = out; return out

    def _lat_np(self):
        """v59z193: the lattice as numpy arrays (cells, x, z, coarse nodes, opened-slope flags) - built once (needs the coarse graph: nav.ck)"""
        if self._latn is None:
            nv = self.nav; lat = self._lattice()
            K = np.array([q[0] for q in lat], dtype=np.int64); X = np.array([q[1] for q in lat], dtype=np.float64); Z = np.array([q[2] for q in lat], dtype=np.float64)
            CK = np.array([nv.ck(q[0]) for q in lat], dtype=np.int64) if COARSE else K
            S = np.array([bool(self.smask[q[0]]) for q in lat], dtype=bool) if self.smask is not None else np.zeros(len(lat), dtype=bool)
            self._latn = (K, X, Z, CK, S)
        return self._latn

    def _wide_cands(self, f, fs, cx, cz, vmin_, brg, cap, load):
        """v59z193: every lattice via that passes the wide-flank tests -> (list of (cheap score, side, x, z, k, tot, slope), order) - the cheap score =
        route cost - flank bonus + lane load - slope bonus (the crowd and cover costs come later, in choose); order = indices by cheap score"""
        nv = self.nav; cm_ = COARSE and getattr(nv, "cm", 4) > 1
        if np is not None:
            K, X, Z, CK, S = self._lat_np()
            if not len(K): return [], []
            c = np.frombuffer(f, dtype=np.uint16)[K].astype(np.float64)
            a = np.where(CK >= 0, np.frombuffer(fs, dtype=np.uint16)[np.maximum(CK, 0)], INF).astype(np.float64)
            ok = (c != INF) & (a != INF)
            if cm_: a = a * CF_SCALE
            dx, dz = X - cx, Z - cz
            ok &= np.hypot(dx, dz) >= vmin_
            ang = (np.degrees(np.arctan2(dx, dz)) - brg + 180.0) % 360.0 - 180.0
            ok &= np.abs(ang) >= np.where(S, SLOPE_MIN_DEG, FLANK_MIN_DEG)
            tot = (a + c) / 10.0
            ok &= tot <= cap
            ix = np.nonzero(ok)[0]
            if not len(ix): return [], []
            ang, tot, s_ = ang[ix], tot[ix], S[ix]
            b0 = tot - FLANK_DEG_BONUS * np.maximum(0.0, np.abs(ang) - FLANK_MIN_DEG) + LANE_SPREAD_M * np.where(ang < 0, load.get("left", 0), load.get("right", 0)) - SLOPE_BONUS_M * s_
            out = list(zip(b0.tolist(), np.where(ang < 0, "left", "right").tolist(), X[ix].tolist(), Z[ix].tolist(), K[ix].tolist(), tot.tolist(), s_.tolist()))
            return out, np.argsort(b0, kind="stable").tolist()
        out = []; ckf = nv.ck if COARSE else (lambda k_: k_)
        for k, x, z in self._lattice():
            c, a_ = f[k], (fs[ckf(k)] if ckf(k) >= 0 else INF)
            if cm_ and a_ != INF: a_ *= CF_SCALE   # v53j: block 1 (small maps) = exact 1 m costs, no scaling
            if c == INF or a_ == INF or math.hypot(x - cx, z - cz) < vmin_: continue
            ang = (math.degrees(math.atan2(x - cx, z - cz)) - brg + 180.0) % 360.0 - 180.0
            slope_ = self.smask is not None and bool(self.smask[k])
            if abs(ang) < (SLOPE_MIN_DEG if slope_ else FLANK_MIN_DEG): continue
            tot = (a_ + c) / 10.0
            if tot > cap: continue
            side = "left" if ang < 0 else "right"
            out.append((tot - FLANK_DEG_BONUS * max(0.0, abs(ang) - FLANK_MIN_DEG) + LANE_SPREAD_M * load.get(side, 0) - (SLOPE_BONUS_M if slope_ else 0.0), side, x, z, k, tot, slope_))
        return out, sorted(range(len(out)), key=lambda q: out[q][0])

    def _chain(self, fs, k, kb):
        """cells from near the bot to via cell k: descend the start field fs from k to its 0 cell, reverse, cut before the cell nearest
        the bot, line-of-sight prune (nav._los) -> [(x, z)]"""
        nv = self.nav; w, h = nv.w, nv.h; ch = [k]; cur = k
        for _ in range(4000):
            if fs[cur] == 0: break
            nb = nv.down(fs, cur)   # v59z222
            if nb == cur: break
            cur = nb; ch.append(cur)
        ch.reverse(); bx, bz = kb % w, kb // w
        # v49q (t97h: 98 STUCKPOS, bot9 at (537.2,394.1) pushed 4x into the German HQ wall): fs is the SHARED field of the 16 m start cell, so the
        # chain cell nearest the bot can lie behind a wall (corridor cell (536,393) 1 cell from kb (537,395) across the wall row 394), and the
        # LOS prune below always keeps the next cell -> the path crossed the wall. Join only at a chain cell in grid line of sight of kb
        # (nearest first, within JOIN_MAX cells); none -> None (the caller plans the via path with grid A* from the bot).
        order = sorted(range(len(ch)), key=lambda q: (ch[q] % w - bx) ** 2 + (ch[q] // w - bz) ** 2)
        j = next((q for q in order[:JOIN_TRY] if ch[q] == kb or nv._los(kb, ch[q])), None)
        if j is None: self.ctx.inc("lane_join_none"); return None
        ch = [kb] + ch[j:]
        out = []; a = 0
        ws = nv.wet_sum(ch)   # s8t506 DRYPRUNE
        while a < len(ch) - 1:
            b_ = len(ch) - 1
            while b_ > a + 1 and not nv._los_dry(ch, a, b_, ws): b_ -= 1
            out.append((nv.x0 + ch[b_] % w + 0.5, nv.z0 + ch[b_] // w + 0.5)); a = b_
        return out

    def _cchain(self, cf, k, kb):
        """v53f: walk path bot -> via cell k from the coarse start field cf -> [(x, z)] (line-of-sight pruned) or None"""
        nv = self.nav; w = nv.w; ch = nv.coarse_chain(cf, k)
        if not ch: self.ctx.inc("lane_cchain_none"); return None
        bx, bz = kb % w, kb // w
        order = sorted(range(len(ch)), key=lambda q: (ch[q] % w - bx) ** 2 + (ch[q] // w - bz) ** 2)
        j = next((q for q in order[:JOIN_TRY] if ch[q] == kb or nv._los(kb, ch[q])), None)
        if j is None: self.ctx.inc("lane_join_none"); return None
        ch = [kb] + ch[j:]; cells = [ch[0]]
        for a, b_ in zip(ch, ch[1:]):
            if a == b_: continue
            if nv._los(a, b_): cells.append(b_); continue
            sp = nv.astar_xz(nv.x0 + a % w + 0.5, nv.z0 + a // w + 0.5, nv.x0 + b_ % w + 0.5, nv.z0 + b_ // w + 0.5, max_exp=SPLICE_EXP)
            if not sp: self.ctx.inc("lane_splice_fail"); return None
            self.ctx.inc("lane_splice"); cells.extend(nv._k(x, z) for x, z in sp)
            if cells[-1] != b_: cells.append(b_)
        ws = nv.wet_sum(cells)   # s8t506 DRYPRUNE (rule in nav.py)
        out = []; a = 0   # forward line-of-sight pruning: from cell a extend while the next cell is still in sight (linear in the chain length)
        while a < len(cells) - 1:
            b_ = a + 1
            while b_ + 1 < len(cells) and nv._los_dry(cells, a, b_ + 1, ws): b_ += 1
            out.append((nv.x0 + cells[b_] % w + 0.5, nv.z0 + cells[b_] // w + 0.5)); a = b_
        return out

    def _bridges(self):
        nv = self.nav
        if not BRIDGELANE_ON or np is None or not COARSE or not getattr(nv, "bridge_li", None): return ()
        key = (len(nv.link_bad), getattr(nv, "grid_ver", 0), id(nv.links))
        if self._brl is None or self._brl[0] != key: self._brl = (key, nv.bridges()); self._brc.clear()
        return self._brl[1]
    def _bridged(self, fs, ks):
        """s8t506 BRIDGELANE: (the start field fs with the ways over a bridge in it, (index per node or -1, [(link, near cell, far cell)])) - (fs, None) without one"""
        L = self._bridges()
        if not L: return fs, None
        c = self._brc.get(ks)
        if c is not None and c[0] is fs: return c[1], c[2]
        nv = self.nav; F = np.frombuffer(fs, dtype=np.uint16); cur = np.where(F == INF, BR_FAR, F.astype(np.int32)); at = None; E = []; pend = False
        for li, a, b, c_ in L:
            for p, q in ((a, b), (b, a)):
                np_, nq = nv.ck(p), nv.ck(q)
                if np_ < 0 or nq < 0 or fs[np_] == INF: continue
                t0 = int(fs[np_]) + c_
                if t0 + BR_GAIN >= cur[nq]: continue   # no gain at its own far end: none behind it
                fq = nv.coarse_field(q)
                if fq is None: pend = True; continue
                Q = np.frombuffer(fq, dtype=np.uint16)
                if len(Q) != len(cur): continue
                t = np.where(Q == INF, BR_FAR, Q.astype(np.int32) + t0); m = t + BR_GAIN < cur
                if at is None: at = np.full(len(cur), -1, dtype=np.int16)
                cur[m] = t[m]; at[m] = len(E); E.append((li, p, q))
        r = (fs, None) if at is None else (np.minimum(cur, INF).astype(np.uint16), (at, E))
        if pend: self.ctx.inc("lane_bridge_pend"); return r
        if len(self._brc) > 60: self._brc.clear()
        self._brc[ks] = (fs,) + r; return r
    def _way_to(self, i, fs, br, k, kb):
        """the walk path bot -> flank cell k on the start field fs; over a bridge: to the bridge, the bridge itself in self.bridge"""
        s = int(br[0][self.nav.ck(k)]) if br is not None else -1
        if s < 0: return self._cchain(fs, k, kb)
        e = br[1][s]; p = self._cchain(fs, e[1], kb); self.ctx.inc("lane_bridge")
        if p is not None: self.bridge[i] = e
        return p
    def bridge_to(self, b, k):
        """s8t506 BRIDGELANE: the bridge worth taking on the way b -> cell k -> (link, near cell, far cell), None = none, 'wait' = a field is being made"""
        L = self._bridges()
        if not L: return None
        nv = self.nav; kb = nv.open_k(b["x"], b["z"]); n = nv.ck(kb) if kb is not None else -1
        if n < 0: return None
        fv = nv.coarse_field(k)
        if fv is None: return "wait"
        if n >= len(fv): return None
        best = fv[n] - BR_GAIN if fv[n] != INF else BR_FAR; r = None
        for li, a, b_, c in L:
            for p, q in ((a, b_), (b_, a)):
                nq = nv.ck(q)
                if nq < 0 or nq >= len(fv) or fv[nq] == INF or c + fv[nq] >= best: continue
                fp = nv.coarse_field(p)
                if fp is None: return "wait"
                if n < len(fp) and fp[n] != INF and fp[n] + c + fv[nq] < best: best = fp[n] + c + fv[nq]; r = (li, p, q)
        return r

    def _route_brg(self, cp, k):
        """bearing (deg, from the point centre) where the field route from cell k first comes within the via ring."""
        nv = self.nav; f = nv.field[cp]; cx, cz, rad = nv.cps[cp]; R = rad + VIA_OUT_M; cur = k
        for _ in range(3000):
            x, z = nv.x0 + cur % nv.w + 0.5, nv.z0 + cur // nv.w + 0.5
            if math.hypot(x - cx, z - cz) <= R: return math.degrees(math.atan2(x - cx, z - cz))
            nb = nv.down(f, cur)   # v59z222
            if nb == cur:
                ln_ = nv.link_next(f, cur) if hasattr(nv, "link_next") else None   # v49a: the route continues through a building
                if not ln_: return None
                nb = ln_[0]
            cur = nb
        return None

    def _via(self, cp, brg):
        q = round(brg / BRG_STEP) * BRG_STEP % 360.0
        key = (cp, q)
        if key in self.via_cache: return self.via_cache[key]
        nv = self.nav; cx, cz, rad = nv.cps[cp]; R = rad + VIA_OUT_M
        px, pz = cx + R * math.sin(math.radians(q)), cz + R * math.cos(math.radians(q))
        best = None
        for rr in (0.0, 1.0, 2.0, 3.0, 4.0):
            for a in range(0, 360, 30) if rr else (0,):
                x, z = px + rr * math.sin(math.radians(a)), pz + rr * math.cos(math.radians(a))
                k = nv._k(x, z)
                if k is None or nv.grid[k] or nv.field[cp][k] == INF or not nv._clear(x, z, x, z): continue
                best = (nv.x0 + k % nv.w + 0.5, nv.z0 + k // nv.w + 0.5, k); break
            if best: break
        self.via_cache[key] = best
        return best

    def _eye(self, cp, team):
        """v59z96: the point the approach to cp is expected to be watched from - cp itself when it is not ours, else the nearest enemy-owned
        point (its name), or None"""
        nv = self.nav; own = getattr(getattr(self, "cps", None), "owner", None) or {}
        if own.get(cp) != team: return cp
        cx, cz = nv.cps[cp][0], nv.cps[cp][1]
        e = [(math.hypot(v[0] - cx, v[1] - cz), n) for n, v in nv.cps.items() if n != cp and own.get(n) not in (None, 0, team)]
        return min(e)[1] if e else None
    def _eyes(self, src):
        """v59z96: where that point's defenders stand - 8 open cells on the ring COVER_EYE_OUT_M outside its capture radius (the flag itself
        is often walled in: from the centres of Market Garden's 6 points 0-34 % of the ground within 80 m is seen, from this ring 56-85 %)
        -> [(bearing, x, z, cell)]"""
        ey = self.eyes.get(src)
        if ey is None:
            nv = self.nav; cx, cz, r = nv.cps[src]; ey = []
            for a in range(0, 360, 45):
                x, z = cx + (r + COVER_EYE_OUT_M) * math.sin(math.radians(a)), cz + (r + COVER_EYE_OUT_M) * math.cos(math.radians(a)); k = nv.open_k(x, z, 3)
                if k is not None: ey.append((a, nv.x0 + k % nv.w + 0.5, nv.z0 + k // nv.w + 0.5, k))
            self.eyes[src] = ey
        return ey
    def _los_cover(self, k1, k2):
        """v59z96: nav._los, but a deck-rim cell hides nothing (sim Market Garden: the main lane over the iron bridge read 'exposed 0 m' -
        the rim cells along both sides of the deck blocked every sight line)"""
        nv = self.nav; w = nv.w; g = nv.grid; rim = self.rim
        x1, z1, x2, z2 = k1 % w, k1 // w, k2 % w, k2 // w; n = max(abs(x2 - x1), abs(z2 - z1))
        for q in range(1, n + 1):
            x = x1 + (x2 - x1) * q / n; z = z1 + (z2 - z1) * q / n
            for xx, zz in ((math.floor(x + 0.5), math.floor(z + 0.5)), (math.floor(x), math.floor(z)), (math.ceil(x), math.ceil(z))):
                kk = zz * w + xx
                if g[kk] and kk not in rim: return False
        return True
    def _seen(self, eye, x, z):
        """v59z96: a man in the 10 m cell of (x, z) is exposed to one of the 3 eyes of point 'eye' nearest his bearing (see COVER_ON)"""
        key = (eye, int(x // COVER_STEP_M), int(z // COVER_STEP_M)); v = self.expo.get(key)
        if v is not None: return v
        nv = self.nav; px, pz = (key[1] + 0.5) * COVER_STEP_M, (key[2] + 0.5) * COVER_STEP_M; v = False
        cx, cz = nv.cps[eye][0], nv.cps[eye][1]
        if math.hypot(px - cx, pz - cz) > COVER_VIEW_M: self.expo[key] = False; return False   # out of view: no test needed
        if self._cb <= 0: self.ctx.inc("lane_cover_later"); return False   # this choice's budget of new cells is spent: unknown counts as hidden, a later choice fills it in
        self._cb -= 1
        kp = nv.open_k(px, pz, 3)
        if kp is not None:
            ab = math.degrees(math.atan2(px - cx, pz - cz)); T = getattr(self.ctx, "terr", None)
            for a, ex, ez, ke in sorted(self._eyes(eye), key=lambda q: abs((q[0] - ab + 180.0) % 360.0 - 180.0))[:3]:
                if not self._los_cover(ke, kp): continue
                if T is not None and hasattr(T, "terrain_los"):
                    hs, hp = T.h_in(ex, ez), T.h_in(px, pz)
                    dk_ = getattr(nv, "deck", None) or {}
                    if kp in dk_: hp = dk_[kp]      # a man on a deck stands on its surface, not on the ground / water under it
                    if ke in dk_: hs = dk_[ke]
                    if hs is not None and hp is not None and not T.terrain_los((ex, ez), hs + 1.6, (px, pz), hp + 1.0): continue
                v = True; break
        if len(self.expo) < 400000: self.expo[key] = v
        self.ctx.inc("lane_cover_cells")
        return v
    def _exposed_m(self, eye, ax, az, bx, bz):
        """v59z96: metres of the straight leg a -> b (COVER_STEP_M samples) exposed to the eye"""
        L = math.hypot(bx - ax, bz - az); n = int(L / COVER_STEP_M) + 1; e = 0
        for q in range(n):
            t = (q + 0.5) / n; e += self._seen(eye, ax + (bx - ax) * t, az + (bz - az) * t)
        return e * L / n

    def choose(self, i, b, cp, team):
        """-> (lane name, via (x, z, k) or None, info str). v59z214: a lane through a spot where the team keeps losing men is replaced (killzone.py)"""
        self.bridge.pop(i, None)   # s8t506 BRIDGELANE
        r = self._round(i, b, cp, team)   # s8t490 CMDFRONT: to a point behind another enemy point: round that one
        if r is not None: return r
        r = self._choose(i, b, cp, team); kz = getattr(self, "kz", None)
        if kz is None or not kz.on or team not in (1, 2) or not kz.zones(team, kz.now) or r[2].startswith(("off-field", "near")): return r
        try: return kz.check(self, i, b, cp, team, *r)
        except Exception as e_:
            self.ctx.inc("kz_exc")
            if self.ctx.rn("kz_exc") <= 3: self.ctx.log(f"KILLZONE exception bot{i} {cp}: {e_!r}")
            return r

    def _round(self, i, b, cp, team):
        fr = getattr(self.ctx, "cmd_front", None)
        if fr is None: return None
        v = fr.lane(b, cp, team, self.nav)
        if v is None: return None
        nv = self.nav; kb = nv.open_k(b["x"], b["z"]); f = nv.field[cp]; ks = self.start_cell(b)
        if kb is None or f[kb] == INF or f[v[2]] == INF: return None
        if ks is None or f[ks] == INF: ks = kb
        fs = nv.coarse_field(ks)
        if fs is None: self.ctx.inc("lane_field_pending"); return "main", None, f"round, direct {f[kb] / 10.0:.0f} m, start field pending"
        f0_ = fs; fs, br_ = self._bridged(fs, ks)   # s8t506 BRIDGELANE
        if fs[nv.ck(v[2])] == INF: self.ctx.inc("lane_round_noway"); return None
        cx, cz, _r = nv.cps[cp]; brg = self._route_brg(cp, kb) or 0.0; a = (math.degrees(math.atan2(v[0] - cx, v[1] - cz)) - brg + 180.0) % 360.0 - 180.0
        self.paths[i] = self._way_to(i, f0_, br_, v[2], kb); self.meta[i] = (brg, a); self.ctx.inc("lane_round")
        return ("left" if a < 0 else "right"), v, f"round the point in the way: {(fs[nv.ck(v[2])] + f[v[2]]) / 10.0:.0f} m, direct {f[kb] / 10.0:.0f} m"
    def _choose(self, i, b, cp, team):
        nv = self.nav; f = nv.field[cp]; kb = nv.open_k(b["x"], b["z"])
        if kb is None or f[kb] == INF: return "main", None, "off-field"
        direct = f[kb] / 10.0
        if direct < MIN_DIRECT_M: self.ctx.inc("lane_near"); return "main", None, f"near ({direct:.0f} m)"
        brg = self._route_brg(cp, kb)
        if brg is None: return "main", None, "no route bearing"
        load = {}
        for j, pj in self.ctx.plan.items():
            if j != i and pj.get("state") == "OBJ" and pj.get("cp") == cp and self.hits.team.get(j) == team:
                load[pj.get("lane", "main")] = load.get(pj.get("lane", "main"), 0) + 1
        km_ = 0.0; kz_ = getattr(self, "kz", None)   # v59z214: the main lane pays for the kill zones it crosses
        if kz_ is not None and kz_.on and team in (1, 2):
            zs_ = kz_.zones_for(team, cp, b["x"], b["z"])
            if zs_: mf_ = kz_.main_field(team, cp); km_ = kz_.cost(zs_, kz_.descent(mf_ if mf_[kb] != INF else f, kb)); km_ = 0.0 if kz_.linked else km_
        s9_ = _td496.stale(self.ctx)   # s8t496 STALEMATE (rule 3 at brainlib/ticketdrive.py): the straight way costs more, a way round may be longer
        if s9_ > 0: self.ctx.inc("tdrive_lane_wide")
        cands = [("main", None, direct, direct + km_ + MAIN_EXTRA_M + 160.0 * s9_ + LANE_SPREAD_M * load.get("main", 0))]
        pend = 0
        eye = None; ex_main = 0.0; expo = {"main": 0.0}; self._cb = COVER_NEW_MAX
        if COVER_ON and WIDE:
            try:
                eye = self._eye(cp, team)
                if eye is not None:   # main: the last COVER_LEG_M of its approach along the arrival bearing, from COVER_KEEP_M outside the radius
                    cx0, cz0, r0 = nv.cps[cp]; sb_, cb_ = math.sin(math.radians(brg)), math.cos(math.radians(brg)); L0 = min(COVER_LEG_M, max(0.0, direct - r0))
                    ex_main = self._exposed_m(eye, cx0 + sb_ * (r0 + COVER_KEEP_M), cz0 + cb_ * (r0 + COVER_KEEP_M), cx0 + sb_ * (r0 + COVER_KEEP_M + L0), cz0 + cb_ * (r0 + COVER_KEEP_M + L0)) if L0 > COVER_STEP_M else 0.0
                    cands[0] = ("main", None, direct, cands[0][3] + COVER_W * ex_main); expo["main"] = ex_main
            except Exception as e_:
                eye = None; self.ctx.inc("lane_cover_exc")
                if self.ctx.rn("lane_cover_exc") <= 3: self.ctx.log(f"LANECOVER exception {e_!r}")
        if WIDE:
            ks = self.start_cell(b)
            if ks is None or f[ks] == INF: ks = kb
            fs = nv.coarse_field(ks) if COARSE else nv.point_field(ks)
            if fs is None: self.ctx.inc("lane_field_pending"); return "main", None, f"route brg {brg:.0f}, direct {direct:.0f} m, start field pending"
            f0_ = fs; fs, br_ = self._bridged(fs, ks)   # s8t506 BRIDGELANE
            cx, cz, rad = nv.cps[cp]; cap = (MAX_DETOUR + 0.8 * s9_) * direct + DETOUR_ADD_M + 120.0 * s9_
            # v58l (USER 2026-11-02 s7t34: Allied infantry funnel up the road although there is room to flank the hill points; FACT s7t34: the chosen
            # flank vias for hillbase_2 (573,571) were (552,552) / (602,562) = 25-30 m from the point - the score is route cost, so the nearest via
            # that passes the angle test wins and the walk to it follows the road) -> a via at least VIA_FRAC x the direct distance from the point
            # (clamped VIA_MIN_M .. VIA_MAX_M) so the flank leg leaves the road early [D]
            vmin_ = max(rad + VIA_MIN_OUT_M, min(VIA_MAX_M + 70.0 * s9_, max(VIA_MIN_M, VIA_FRAC * direct)))
            others = [pj["via"] for j, pj in self.ctx.plan.items() if j != i and pj.get("via") and pj.get("cp") == cp and self.hits.team.get(j) == team]
            best = None; cl_, order_ = self._wide_cands(f, fs, cx, cz, vmin_, brg, cap, load); nc = len(cl_); nsc_ = 0
            for q_ in order_:   # v59z193: cheapest first; crowd and cover only add, so stop once the cheap part alone reaches the best total
                b0_, side, x, z, k, tot, slope_ = cl_[q_]
                if best is not None and b0_ >= best[0]: break
                nsc_ += 1
                sc = b0_ + VIA_CROWD_COST * sum(1 for o in others if math.hypot(o[0] - x, o[1] - z) < VIA_CROWD_M)
                ex_ = 0.0
                if eye is not None:   # v59z96: the flank's leg via -> point, up to COVER_KEEP_M outside the radius
                    dv_ = math.hypot(x - cx, z - cz); f_ = (rad + COVER_KEEP_M) / dv_ if dv_ > 1e-6 else 1.0
                    g_ = min(1.0, (rad + COVER_KEEP_M + COVER_LEG_M) / dv_) if dv_ > 1e-6 else 1.0   # the last COVER_LEG_M of the leg, as for main
                    if f_ < 1.0: ex_ = self._exposed_m(eye, cx + (x - cx) * g_, cz + (z - cz) * g_, cx + (x - cx) * f_, cz + (z - cz) * f_); sc += COVER_W * ex_
                if best is None or sc < best[0]: best = (sc, side, (x, z, k), tot, slope_, ex_)
            self.ctx.inc("lane_wide_cands", nc); self.ctx.inc("lane_wide_scored", nsc_)
            if best: cands.append((best[1], best[2], best[3], best[0])); expo[best[1]] = best[5]
            pick = min(cands, key=lambda c_: c_[3] * random.uniform(1.0 - LANE_JITTER, 1.0 + LANE_JITTER))   # v59z55 (USER s8t107 #4): less predictable lanes
            if pick[1]: self.paths[i] = self._way_to(i, f0_, br_, pick[1][2], kb) if COARSE else self._chain(fs, pick[1][2], kb)
            self.meta[i] = (brg, (math.degrees(math.atan2(pick[1][0] - cx, pick[1][1] - cz)) - brg + 180.0) % 360.0 - 180.0 if pick[1] else 0.0)
            info = f"wide: route brg {brg:.0f}, direct {direct:.0f} m, {nc} via cells, " + ", ".join(f"{c_[0]} {c_[2]:.0f}/{c_[3]:.0f}" for c_ in cands)
            if best and best[4] and pick[1] is best[2]: self.ctx.inc("lane_slope_pick"); info += " | SLOPE via (opened ground)"
            if eye is not None:
                pe_ = expo.get(pick[0], 0.0); self.ctx.inc("lane_cover_less" if pe_ < ex_main - 1.0 else "lane_cover_more" if pe_ > ex_main + 1.0 else "lane_cover_same")
                info += f" | exposed to {eye}: " + ", ".join(f"{c_[0]} {expo.get(c_[0], 0.0):.0f} m" for c_ in cands)
            return pick[0], pick[1], info
        for side, name in ((-1, "left"), (1, "right")):
            v = self._via(cp, brg + side * FLANK_DEG)
            if not v: self.ctx.inc("lane_novia"); continue
            vf = nv.point_field(v[2])
            if vf is None: pend += 1; self.ctx.inc("lane_field_pending"); continue
            a, c = vf[kb], f[v[2]]
            if a == INF or c == INF: self.ctx.inc("lane_unreachable"); continue
            tot = (a + c) / 10.0
            if tot > (MAX_DETOUR + 0.8 * s9_) * direct + DETOUR_ADD_M + 120.0 * s9_: self.ctx.inc("lane_too_long"); continue
            cands.append((name, v, tot, tot + LANE_SPREAD_M * load.get(name, 0)))
        best = min(cands, key=lambda c_: c_[3] * random.uniform(1.0 - LANE_JITTER, 1.0 + LANE_JITTER))   # v59z55
        info = f"route brg {brg:.0f}, direct {direct:.0f} m, " + ", ".join(f"{c_[0]} {c_[2]:.0f}/{c_[3]:.0f}" for c_ in cands) + (f", {pend} field(s) pending" if pend else "")
        return best[0], best[1], info

    def via_field(self, v):
        return self.nav.point_field(v[2])
