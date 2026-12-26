"""v44a hold slots (user 12:31: bots that reach a point without combat idle in one clump, no cover, facing anywhere -> easy targets;
they should spread out and take cover from the direction they expect the enemy). DESIGN (values are design choices):
- threat bearing (no omniscience): team perception memory (enemies the TEAM saw/heard in the last MEM_S within MEM_M of the point) ->
  bearing to the nearest; else the route an enemy walks from the nearest enemy-owned CP (incl. bases) into this point (descend this
  point's nav field from that CP; bearing of the route point APPROACH_M before the centre).
- slot: rings RINGS m around the centre (inside the capture radius), open + CLEAR_M clear, >= SPACING_M from other holders' slots;
  score prefers cover (a blocked cell 0.8-2.0 m from the slot toward the threat), then short walk.
- holder: walks to its slot, turns to face the threat, crouches."""
import math
from .approach import APP_LIVE_MIN, wrap as _awrap   # v59z226
try:
    from . import switches as _swh; _GROUNDSLOT_ON = _swh.flag("groundslot", True)   # s8t458 GROUNDSLOT
except Exception: _GROUNDSLOT_ON = True
from . import slotstuck as _slotstuck   # s8t498 SLOTSTUCK (rules at brainlib/slotstuck.py)
# s8t506 SLOTKEEP (audit). FACTS [V 20 rounds / 15 maps]: 16,839 positions given out, 3,313 reached (Wake 8 %, Tobruk 9 %, Crete 48-55 %): every short fight ends the hold and the next choice knew
# nothing of the last - Amiens bot48 01:01:52-01:02:29: slots 8, 82, 107, 82 m from the flag. RULE [D] (switch slotkeep): the man's last position at this point is tried again for SLOTKEEP_S and
# worth SLOTKEEP_BONUS metres, unless the point went calm / contested since, the squad's place moved SLOTKEEP_MOVE_M, or he was hit at it (within SLOTKEEP_HIT_M). 0 = as before
# s8t506 FLAGFIRST (audit). FACTS [V, same rounds]: 843 men on foot were assigned to own points with an enemy within 50 m of the flag, 301 of them were within 50 m; 13 of 19 points lost with 5+
# men assigned had 0-1 man near the flag (Broodseinde 16:09:41 Springfield: 19 men in 3 squads, sent 45-105 m away 15 s before). The rule 'into the capture radius when a capture starts' (v59z96)
# took a new slot, but round the squad's position again. RULE [D] (switch flagfirst): while an enemy is at an own point the nearest men within FLAG_CALL_M take slots at the FLAG, FLAG_PER per
# known enemy there (FLAG_MIN-FLAG_MAX); the others keep the squad's position. A player's order comes first. 0 = as before
try: from . import switches as _sw506h; SLOTKEEP_ON, FLAGFIRST_ON = _sw506h.flag("slotkeep", True), _sw506h.flag("flagfirst", True)
except Exception: SLOTKEEP_ON = FLAGFIRST_ON = True
SLOTKEEP_S, SLOTKEEP_BONUS, SLOTKEEP_MOVE_M, SLOTKEEP_HIT_M = 60.0, 40.0, 30.0, 12.0
FLAG_CALL_M, FLAG_PER, FLAG_MIN, FLAG_MAX = 150.0, 2, 3, 8
from . import deckrun as _deckrun486   # s8t486 DECKRUN (rules at brainlib/deckrun.py)

HHOLD_MIN_S, HHOLD_FULL_S, HHOLD_BONUS_M = 20.0, 60.0, 20.0   # [D] v59z69: a human hold cell counts from 20 s (or 2+ players); worth up to 20 m of walk at 60 s
MEM_S, MEM_M, APPROACH_M = 20.0, 120.0, 25.0
RINGS = (3.0, 5.0, 7.0, 9.0, 11.0)
SPACING_M = 4.0
POINT_SPACING_M, POINT_OPEN_PEN, POINT_OUT_RINGS = 6.0, 50.0, (0.0, 4.0, 8.0, 12.0, 16.0)   # v59z48 [D] point holds: spacing, open-slot penalty (m of walk), rings beyond the capture radius when the inner rings are full
HOLD_T_BRG_Q = 5.0    # v53i [D]: bearing step of the cached terrain-cover test
HOLD_T_FAR_M = 60.0
VIEW_ON, VIEW_PEN_M, VIEW_GOOD = True, 45.0, 0.4   # v59z80 [D]: a slot that sees nothing of the approach costs 45 m of walk (cover is worth POINT_OPEN_PEN 50); 'good' = sees 40 %+
VIEW_RANGES, VIEW_FAN_DEG = (40.0, 80.0, 120.0, 160.0), (-25.0, 0.0, 25.0)
DEF_RINGS = (3.0, 6.0, 9.0, 12.0, 15.0, 18.0)   # v59z40 [D]: slot rings around a squad defence position (commander.DEF_SLOT_R 20) - v59z41: replaced by DEF_LINE
DEF_LINE = tuple(o for k in range(0, 6) for o in ((k * 8.0, -k * 8.0) if k else (0.0,)))   # v59z41 [D]: slots along the front, 0, +-8 ... +-40 m from the position
# v59z96 DEFEND FROM COVER OUTSIDE THE CAPTURE RADIUS (USER Market Garden test 4: 'a lot of bots, on Market Garden & Iwo Jima, stand within
# the radius of the cap when defending a point - usually this is out of cover ... Bots should instead position themselves in places of cover
# preventing soldiers from reaching the radius of the cap ... bots should only expose themselves when defending, when a cap starts being
# captured and they need to be in the radius to stop a capture'. FACTS [V code]: a point hold took ring slots 3-11 m from the flag (RINGS,
# inside the radius), slots beyond it only at +25 m of score; a bot counted as arrived only radius - 3 m from the flag; a squad defence line
# (+-40 m around its position) was free to cross the radius. [V test 4 log] hold_open 3209 of 10423 slots had no cover.)
# RULE [D]: an OWN point with no enemy known at it is CALM (contested() -> None): its holders take slots OUTSIDE the radius (OUT_RINGS
# beyond it, all round; cover, then view of the approach, then walk - as before), squad-defence slots inside the radius are dropped, and
# a bot arrives OUT_ARRIVE_M before the radius. The point is CONTESTED when it is not ours, or the team knows an enemy within CAP_IN_M of
# the radius (perception memory younger than CAP_MEM_S), and for CAP_CALM_S after: holders then take the slots inside the radius
# (bf42brain.hold_step re-slots them both ways).
# v59z97 (USER 2026-11-14, on the rule above: 'Bots should prefer to be in the radius of the cap if there are windows/buildings/objects that
# adequately cover the direction in which the enemy is attacking from. The other bots who don't have any cover to choose from though should
# follow the new rule'): on a calm point the order is 1. a window spot inside the radius, 2. a slot inside the radius with an OBJECT toward
# the threat (_obj_cover: a blocked walking cell 0.8-2.0 m away on the threat bearing and on one of the bearings +-15 deg; worth
# IN_COVER_BONUS_M of walk), 3. a window spot / covered slot in the band outside the radius, 4. an open slot outside it. A slot inside
# the radius WITHOUT such an object is never taken while the point is calm (a terrain rise alone counts as cover only outside).
IN_COVER_BONUS_M = 40.0
OUT_ON = True
OUT_RINGS = (4.0, 9.0, 14.0, 19.0, 24.0)
OUT_ARRIVE_M = 26.0
OUT_COVER_N = 40   # [D] v59z96: of the open cells in the outer band with a blocked cell 1-2 m toward the threat (_cover_cells), the nearest N to the bot are candidates too
CAP_MEM_S, CAP_IN_M, CAP_CALM_S = 8.0, 6.0, 15.0
DEF_DEPTHS = (0.0, 4.0, -4.0, 8.0, -8.0)   # v59z96 [D]: squad defence slots this far in front of / behind the line (was 0, +-4) - more places to find cover
DEF_SPACING_M = 7.0   # v59z41 [D]: defenders at least this far apart   # v53h [D]: distance of the assumed threat eye for the terrain-cover test of a slot
# v59z226 / s8t326 DEFEND FROM COVER TOWARD THE EXPECTED APPROACH (rules + facts at brainlib/approach.py; switch defcover): with no enemy known near the
# point (the memory bearing stays first - test_calais_defence.py: its slots faced the next minutes' attackers 8 of 8) a holder's threat is the expected
# approach (this round's sightings / losses round the point, the learned approach of earlier rounds and the players' routes, the walk in from the
# enemy's point) instead of the route / enemy-spawn fallback (calais 23:07-23:14: the LCVP spawn across the sea, -16 deg; the doorway spots picked for it
# were open to 42-58 % of the attackers' real firing points); each holder takes the approach the fewest holders face for its share, and the cover /
# window / view search below then works for that side. [V test_calais_defence.py: this slot search, the real spots.bin, a collision-span walking map, the
# round's Allies as the team memory]: at the two spawn moments (23:07:30 / 23:13:30) 0 -> 10 of 16 holders face the side the next 3 min of Allies came from,
# exposure to the round's firing points 0.34 -> 0.26; with an enemy known near (23:08:30 / 23:17:30 / 23:20:00) the old slots; 23:15:30 (old: the walk in from
# V3_Complex, south) worse, 0.18 -> 0.29 - the C47 paratroopers came down south at 23:18.


class Holds:
    def __init__(self, ctx, nav, cps, perc, hits, spots=None):
        self.ctx, self.nav, self.cps, self.perc, self.hits = ctx, nav, cps, perc, hits
        self.spots = spots       # v48n: brainlib.spots.Spots (Maps/<level>/spots.bin) or None
        self.slots = {}          # bot -> (cp, x, z, covered)
        self.appr = {}           # (cp, source cp) -> bearing deg
        self.cap_t = {}          # v59z96: (cp, team) -> last time an enemy was known at the point
        self.calm = {}           # v59z96: bot -> True when its slot was picked for a calm own point (outside the radius)
        self.expect = None       # v59z226: brainlib.approach.Approaches (bf42brain wiring) or None (self.appr is the route-bearing cache)
        self.app_of = {}         # v59z226: bot -> (cp, approach bearing it was given, time)

    def load_human(self, lvl):
        """v59z69 (USER 'Lets do 1-6' - 3 defender positions; FACT [V replay d8hmhsud5e]: 4058 s of players standing still on foot within 100 m of a
        flag their team held, 266 2 m cells, 46 with >= 20 s or 2+ players): replay_learned.json 'hold' -> {(point, team): [(x, z, seconds)]} for
        cells with HHOLD_MIN_S or 2+ players; assign() offers them as slots with a bonus. -> number of positions"""
        self.hpos = {}
        try:
            from .learnstore import replay_learned, nplayers
            for key, e in replay_learned(lvl, "hold").items():
                if e[0] < HHOLD_MIN_S and nplayers(e[1]) < 2: continue   # s8t347: a player count or a legacy name list
                cxz, tm, cell = key.split("|"); fx, fz = (float(q) for q in cxz.split(",")); x, z = (float(q) for q in cell.split(","))
                n = min(self.nav.cps, key=lambda c: math.hypot(self.nav.cps[c][0] - fx, self.nav.cps[c][1] - fz), default=None)
                if n is None or math.hypot(self.nav.cps[n][0] - fx, self.nav.cps[n][1] - fz) > 8.0: continue
                self.hpos.setdefault((n, int(tm)), []).append((x + 1.0, z + 1.0, e[0]))
        except Exception as e_: self.ctx.log(f"HOLDLEARN load failed {e_!r}")
        return sum(len(v) for v in self.hpos.values())
    def _approach(self, cp, src):
        key = (cp, src)
        if key in self.appr: return self.appr[key]
        nv = self.nav; f = nv.field[cp]; cx, cz, r = nv.cps[cp]; sx, sz, _ = nv.cps[src]
        k = nv.open_k(sx, sz); best = None
        if k is not None and f[k] != 65535:
            cur = k
            for _ in range(2000):
                x, z = nv.x0 + cur % nv.w + 0.5, nv.z0 + cur // nv.w + 0.5
                if math.hypot(x - cx, z - cz) <= APPROACH_M: best = math.degrees(math.atan2(x - cx, z - cz)); break
                nb = nv.down(f, cur)   # v59z222
                if nb == cur:
                    ln_ = nv.link_next(f, cur) if hasattr(nv, "link_next") else None   # v49a: the route continues through a building
                    if not ln_: break
                    nb = ln_[0]
                cur = nb
        self.appr[key] = best
        return best

    def contested(self, cp, team, now):
        """v59z96 -> why (str) the point needs its holders INSIDE the capture radius, or None = calm own point (hold outside, in cover)"""
        if not OUT_ON or cp not in self.nav.cps: return "off"
        own = getattr(self.cps, "owner", {}).get(cp)
        if own != team: return "not ours"
        cx, cz, r = self.nav.cps[cp]; lim = (r + CAP_IN_M) ** 2
        for e, v in getattr(self.perc, "mem", {}).get(team, {}).items():
            if now - v[3] <= CAP_MEM_S and (v[0] - cx) ** 2 + (v[2] - cz) ** 2 <= lim: self.cap_t[(cp, team)] = now; return "enemy at the point"
        t0 = self.cap_t.get((cp, team))
        if t0 is not None and now - t0 < CAP_CALM_S: return "enemy was at the point"
        return None

    def flag_call(self, i, b, cp, team, now):
        """s8t506 FLAGFIRST -> True: an enemy is at own point cp and man i is one of the nearest who are needed at the flag"""
        if not FLAGFIRST_ON or cp not in self.nav.cps or self.contested(cp, team, now) not in ("enemy at the point", "enemy was at the point"): return False
        cx, cz, r = self.nav.cps[cp]; d = math.hypot(b["x"] - cx, b["z"] - cz)
        if d > FLAG_CALL_M: return False
        n = sum(1 for v in getattr(self.perc, "mem", {}).get(team, {}).values() if now - v[3] <= CAP_CALM_S and math.hypot(v[0] - cx, v[2] - cz) <= r + CAP_IN_M)
        have = 0
        for j, v in self.live(cp):
            if j == i: continue
            q = self.ctx.bots.get(j)
            if math.hypot(v[1] - cx, v[2] - cz) <= r or (q is not None and math.hypot(q["x"] - cx, q["z"] - cz) < d): have += 1
        return have < min(FLAG_MAX, max(FLAG_MIN, FLAG_PER * n))
    def _kept(self, i, b, cp, calm, cx, cz, now):
        """s8t506 SLOTKEEP -> (x, z) of the man's last position here while it still counts, else None"""
        m = self.__dict__.setdefault("mem506", {}).get(i)
        if not SLOTKEEP_ON or m is None or m[0] != cp or m[3] != calm or now - m[4] > SLOTKEEP_S or math.hypot(m[5] - cx, m[6] - cz) > SLOTKEEP_MOVE_M: return None
        h = (getattr(getattr(self, "hits", None), "last_hit", None) or {}).get(i)
        if h and h[0] > m[4] and math.hypot(b["x"] - m[1], b["z"] - m[2]) < SLOTKEEP_HIT_M: self.mem506.pop(i, None); self.ctx.inc("hold_keep_hit"); return None
        return m[1], m[2]
    def _obj_cover(self, x, z, brg):
        """v59z97: an object adequately covers (x, z) from the threat bearing - a blocked walking cell 0.8-2.0 m away on the bearing and on
        brg - 15 or brg + 15 -> distance (m) of the nearer one on the bearing, else None"""
        g = self.nav.grid; _k = self.nav._k
        def hit(a):
            s_, c_ = math.sin(math.radians(a)), math.cos(math.radians(a))
            for d in (0.8, 1.2, 1.6, 2.0):
                k = _k(x + s_ * d, z + c_ * d)
                if k is not None and g[k]: return d
            return None
        d0 = hit(brg)
        return d0 if (d0 is not None and (hit(brg - 15.0) is not None or hit(brg + 15.0) is not None)) else None

    def _cover_cells_in(self, cp, brg):
        """v59z97: the open cells (2 m lattice) INSIDE the capture radius (2 m or more from the flag, 1 m inside the edge) that an object covers
        from the threat bearing (_obj_cover) - cached per point and 15 deg bearing step"""
        cc = self.__dict__.setdefault("_cci", {}); key = (cp, int(round(brg / 15.0)) % 24); out = cc.get(key)
        if out is None:
            nv = self.nav; cx, cz, r = nv.cps[cp]; out = []; qb = key[1] * 15.0; hi = (r - 1.0) ** 2
            for z in range(int(cz - r), int(cz + r) + 1, 2):
                for x in range(int(cx - r), int(cx + r) + 1, 2):
                    d2 = (x + 0.5 - cx) ** 2 + (z + 0.5 - cz) ** 2
                    if d2 < 4.0 or d2 > hi: continue
                    k = nv._k(x + 0.5, z + 0.5)
                    if k is None or nv.grid[k]: continue
                    if self._obj_cover(x + 0.5, z + 0.5, qb) is not None: out.append((x + 0.5, z + 0.5))
            cc[key] = out; self.ctx.inc("hold_cover_cells_built")
        return out

    def _cover_cells(self, cp, brg):
        """v59z96 (offline, Market Garden: the 120 ring points beyond the niceblock radius gave 0 covered slots of 8, the church 3): the open
        cells (2 m lattice) between radius + 2 and radius + OUT_RINGS[-1] of the point that have a blocked walking cell 1-2 m toward the
        threat bearing (15 deg steps) - cached per point and bearing step"""
        cc = self.__dict__.setdefault("_cc", {}); key = (cp, int(round(brg / 15.0)) % 24); out = cc.get(key)
        if out is None:
            nv = self.nav; cx, cz, r = nv.cps[cp]; s_, c_ = math.sin(math.radians(key[1] * 15.0)), math.cos(math.radians(key[1] * 15.0)); out = []
            R = r + OUT_RINGS[-1]; lo, hi = (r + 2.0) ** 2, R * R
            for z in range(int(cz - R), int(cz + R) + 1, 2):
                for x in range(int(cx - R), int(cx + R) + 1, 2):
                    d2 = (x + 0.5 - cx) ** 2 + (z + 0.5 - cz) ** 2
                    if d2 <= lo or d2 > hi: continue
                    k = nv._k(x + 0.5, z + 0.5)
                    if k is None or nv.grid[k]: continue
                    for d in (1.0, 2.0):
                        kk = nv._k(x + 0.5 + s_ * d, z + 0.5 + c_ * d)
                        if kk is not None and nv.grid[kk]: out.append((x + 0.5, z + 0.5)); break
            cc[key] = out; self.ctx.inc("hold_cover_cells_built")
        return out

    def route_brg(self, cp, team):
        """v59z226: the bearing of the walk in from the enemy point nearest by walking (threat()'s route fallback) or None - approach.py route prior"""
        if cp not in self.nav.cps: return None
        best = None
        for src, own in self.cps.owner.items():
            if own in (None, 0, team) or src == cp or src not in self.nav.cps: continue
            k = self.nav.open_k(*self.nav.cps[src][:2]); f = self.nav.mfield[cp]
            d = f[k] if k is not None else 65535
            if d != 65535 and (best is None or d < best[0]): best = (d, src)
        return self._approach(cp, best[1]) if best else None

    def _app_pick(self, cp, team, now, i):
        """v59z226: (bearing, src) of the expected approach for holder i - the one the fewest other holders of the point face for its share. None when
        off / nothing known"""
        A = self.expect
        if A is None or not A.on: return None
        L = A.approaches(team, cp, now)
        if not L: return None
        n_ = [0] * len(L)
        for j, v in self.live(cp):
            ab_ = self.app_of.get(j)
            if j == i or not ab_ or ab_[0] != cp: continue
            n_[min(range(len(L)), key=lambda q: abs(_awrap(L[q]["brg"] - ab_[1])))] += 1
        k = min(range(len(L)), key=lambda q: ((n_[q] + 1.0) / max(0.05, L[q]["share"]) ** 2, q))   # s8t326 review: share squared - fewer men to a small approach (calais 23:15:30: 2 -> 1 of 8 to a 22 % one)
        if i is not None: self.app_of[i] = (cp, L[k]["brg"], now)
        self.ctx.inc("defc_pick_live" if A.live(team, cp) >= APP_LIVE_MIN else "defc_pick_prior")
        return L[k]["brg"], f"expected approach {k + 1}/{len(L)} {L[k]['share'] * 100:.0f}% ({L[k]['why']})"

    def app_check(self, cp, team, now, brg):
        """v59z226 (bf42brain hold_step): -> (bearing of the current expected approach nearest brg, degrees off) once this round's sightings decide
        (APP_LIVE_MIN) and no enemy is known near the point (then the memory bearing rules), else None"""
        A = self.expect
        if A is None or not A.on or brg is None or A.live(team, cp) < APP_LIVE_MIN or self._mem_near(cp, team, now) is not None: return None
        L = A.approaches(team, cp, now)
        if not L: return None
        o = min(L, key=lambda q: abs(_awrap(q["brg"] - brg))); return o["brg"], abs(_awrap(o["brg"] - brg))

    def _mem_near(self, cp, team, now):
        """the nearest enemy of the team memory (MEM_S) within MEM_M of the point -> (d, x, z) or None (v59z226: threat() and app_check())"""
        cx, cz, r = self.nav.cps[cp]; near = None
        for e, v in getattr(self.perc, "mem", {}).get(team, {}).items():
            if now - v[3] > MEM_S: continue
            d = math.hypot(v[0] - cx, v[2] - cz)
            if d <= MEM_M and (near is None or d < near[0]): near = (d, v[0], v[2])
        return near

    def threat(self, cp, team, now, i=None):
        """-> (bearing deg from the point centre, source str) or (None, None). v59z226: i = the holder (spread over the expected approaches)"""
        cx, cz, r = self.nav.cps[cp]
        near = self._mem_near(cp, team, now)
        if near:
            if i is not None: self.app_of.pop(i, None)   # s8t326 review: a memory slot is no expected-approach slot (the spread counts app_of)
            return math.degrees(math.atan2(near[1] - cx, near[2] - cz)), "memory"
        ap_ = self._app_pick(cp, team, now, i)   # v59z226: nobody near now -> the expected approach (this round's sightings / losses, the learned one, the walk in)
        if ap_ is not None: return ap_
        best = None
        for src, own in self.cps.owner.items():
            if own in (None, 0, team) or src == cp or src not in self.nav.cps: continue
            k = self.nav.open_k(*self.nav.cps[src][:2]); f = self.nav.mfield[cp]
            d = f[k] if k is not None else 65535
            if d != 65535 and (best is None or d < best[0]): best = (d, src)
        if best:
            b = self._approach(cp, best[1])
            if b is not None: return b, f"route from {best[1]}"
        # v59z82 (USER Iwo test s8t154: 'no bots were in the bunkers overlooking the beach, and most still sat behind the ridge not overlooking
        # the beach as the allies landed'. FACTS [V s8t154 HOLD lines 00:36:02-00:36:05]: every TopBASE / BUNKERS holder got 'threat - deg (None)'
        # - the enemy owns no point at the start (it comes from ships), so assign() scored no cover, no view and no window spot): with no
        # known enemy and no enemy point, the threat is the bearing to the NEAREST enemy spawn point (ships, a carrier, a base)
        try:
            grp = getattr(getattr(getattr(self.ctx, "cmd", None), "spawnsel", None), "groups", None) or {}
            sp_ = [(math.hypot(q[0] - cx, q[2] - cz), q[0], q[2]) for g in grp.values() if g.get("team") not in (None, 0, team) for q in g.get("pts") or ()]
        except Exception: sp_ = []
        if sp_:
            d_, qx, qz = min(sp_); self.ctx.inc("hold_threat_spawn")
            return math.degrees(math.atan2(qx - cx, qz - cz)), "enemy spawn"
        return None, None

    def _covered(self, x, z, brg):
        s, c = math.sin(math.radians(brg)), math.cos(math.radians(brg))
        for d in (0.8, 1.2, 1.6, 2.0):
            k = self.nav._k(x + s * d, z + c * d)
            if k is not None and self.nav.grid[k]: return d
        # v53h (USER 2026-11-01: rely more on terrain elevation for cover - Tobruk): no object -> a terrain rise toward the expected threat within
        # TERRAIN_NEAR_M of a CROUCHED eye (holders crouch at their slot) on the heightmap; the threat eye is taken HOLD_T_FAR_M out on the bearing
        # at standing eye height above its terrain [D]
        T = getattr(self.ctx, "terr", None)
        if T is not None:
            # v53i (s7t5 profile: this test = 3.4 ms/loop, 1.0 M heightmap reads; slot points are fixed rings around each point): result cached per
            # slot point (0.5 m) and bearing quantised to HOLD_T_BRG_Q deg (the test uses the quantised bearing, so a cached answer is the same answer)
            q = int(round(brg / HOLD_T_BRG_Q)) % int(360 / HOLD_T_BRG_Q); key = (round(x * 2), round(z * 2), q); tc = self.__dict__.setdefault("_tcov", {})
            if key in tc: self.ctx.inc("hold_terrain_cache"); d = tc[key]
            else:
                from .core import terrain_lip
                qs, qc = math.sin(math.radians(q * HOLD_T_BRG_Q)), math.cos(math.radians(q * HOLD_T_BRG_Q))
                fx, fz = x + qs * HOLD_T_FAR_M, z + qc * HOLD_T_FAR_M; hf = T.h_in(fx, fz)
                d = terrain_lip(self.ctx, x, z, fx, fz, 1.0 + 0.12, hf + 1.65) if hf is not None else None
                if len(tc) < 200000: tc[key] = d
            if d is not None: self.ctx.inc("hold_terrain_cover"); return d
        return None

    def _view(self, x, z, brg):
        """v59z80 FIELD OF FIRE (USER Iwo test s8t150: the defenders 'should all be overlooking the beach when the allies hit the beach ... Too
        many of them sit idle by the flags ... behind a hill' instead of 'using the elevation to fire in the direction the enemy is coming'.
        FACTS [V s8t150 STILL lines + the level heightmap]: 33 spots where Japanese holders stayed 20 s+ (all crouched): from 27 of them the
        terrain hides EVERY one of the 15 spots where US soldiers stood within 200 m of the beach flag (26 when the holder stands up); 16 of the
        33 within 25 m of their flag. [V code] a slot's score was cover (hidden from the threat bearing) + walk - nothing asked for a view):
        -> share (0..1) of the approach a STANDING eye at the slot sees over the terrain: VIEW_RANGES x VIEW_FAN_DEG points along the threat
        bearing, a soldier's chest there. Cached per 0.5 m slot point and HOLD_T_BRG_Q bearing step. None without height data."""
        T = getattr(self.ctx, "terr", None)
        if T is None or not hasattr(T, "terrain_los"): return None
        q = int(round(brg / HOLD_T_BRG_Q)) % int(360 / HOLD_T_BRG_Q); key = (round(x * 2), round(z * 2), q); vc = self.__dict__.setdefault("_vcache", {})
        if key in vc: return vc[key]
        h0 = T.h_in(x, z)
        if h0 is None: return None
        n = seen = 0
        for da in VIEW_FAN_DEG:
            a = math.radians(q * HOLD_T_BRG_Q + da); sa, ca = math.sin(a), math.cos(a)
            for r in VIEW_RANGES:
                px, pz = x + sa * r, z + ca * r; hp = T.h_in(px, pz)
                if hp is None: continue
                n += 1; seen += bool(T.terrain_los((px, pz), hp + 1.0, (x, z), h0 + 1.65))
        v = (seen / n) if n else None
        if len(vc) < 200000: vc[key] = v
        return v

    def assign(self, i, b, cp, team, now, center=None):
        """pick a slot for bot i at point cp -> (x, z, covered, threat bearing, src) or None.
        v59z40: center = (x, z, y, bearing, why, radius) from the commander's defence position -> slots around it (radius) facing the bearing."""
        nv = self.nav; cx, cz, rad = nv.cps[cp]; px0, pz0, prad = cx, cz, rad
        calm = self.contested(cp, team, now) is None; self.calm[i] = calm   # v59z96
        if center is not None: cx, cz, cy_c, brg, src, rad = center[0], center[1], center[2], center[3], "squad defence", center[5] + 2.0
        else: brg, src = self.threat(cp, team, now, i)   # v59z226: i -> spread over the expected approaches
        taken = [(v[1], v[2]) for j, v in self.live(cp) if j != i]
        nogo_ = _slotstuck.nogo(self, i, now)   # s8t498 SLOTSTUCK: positions this man could not reach
        best = None; why = {"ring": 0, "grid": 0, "clear": 0, "spacing": 0, "ok": 0}
        if center is None: cands = ((cx + rr * math.sin(math.radians(a)), cz + rr * math.cos(math.radians(a))) for rr in RINGS if rr <= rad - 2.0 for a in range(0, 360, 15))
        else:   # v59z41 (USER s8t75: defenders 'still bunched up too much'): a firing line across the threat bearing, DEF_SPACING_M apart
            ux, uz = math.sin(math.radians(brg + 90.0)), math.cos(math.radians(brg + 90.0)); fx, fz = math.sin(math.radians(brg)), math.cos(math.radians(brg))
            cands = ((cx + ux * o + fx * dp, cz + uz * o + fz * dp) for o in DEF_LINE if abs(o) <= rad for dp in DEF_DEPTHS)   # v59z47: a fire team's narrower line (rad 20)
        spacing = POINT_SPACING_M if center is None else DEF_SPACING_M   # v59z48 (USER s8t91: 'Japanese defending Point 2 still too bunched up, in the open'. FACT [V s8t91 log 20:45:41]: after an air raid 7 holders of BUNKERS_Cpoint took point slots 4.0-7.1 m apart within 6 m of the centre - point rings 3-11 m, spacing 4 m)
        sp27_ = self.ctx.__dict__.get("splash")   # v59z227 (brainlib/splash.py, switch splashsp): a calm point under splash fire spreads its holders SPLASH_HOLD_M apart
        if sp27_ is not None:
            s27_ = sp27_.hold_spacing(team, cx, cz, spacing, calm, now)
            if s27_ > spacing: spacing = s27_; self.ctx.inc("hold_splash_spacing")
        cands = list(cands)
        if center is None: cands += [(cx + (rad + rr) * math.sin(math.radians(a)), cz + (rad + rr) * math.cos(math.radians(a))) for rr in (OUT_RINGS if calm else POINT_OUT_RINGS) for a in range(0, 360, 15)]
        why["radius"] = 0
        if center is None and calm and brg is not None:   # v59z96: + the cells of the outer band that have an object between them and the threat
            try:
                cands += sorted(self._cover_cells(cp, brg), key=lambda q: (q[0] - b["x"]) ** 2 + (q[1] - b["z"]) ** 2)[:OUT_COVER_N]
                cands += sorted(self._cover_cells_in(cp, brg), key=lambda q: (q[0] - b["x"]) ** 2 + (q[1] - b["z"]) ** 2)[:OUT_COVER_N]   # v59z97: object-covered cells inside the radius
            except Exception: self.ctx.inc("hold_cover_cells_exc")
        if center is None and not calm and brg is not None:
            # v59z102 (USER Market Garden test 8: 'more allied infantry caught in the open without cover ... in the middle town spawn'. FACTS [V
            # test 8 / test 7 logs]: of the logged HOLD lines of that point, all 'contested / not ours', 26 of 33 had 'cover none' (test 7: 21
            # of 29) - inside the radius only the fixed ring points were tried, and the Allies held it the whole round with 6.6 men on
            # average (test 7: 3.5)): the object-covered cells inside the radius are candidates here too, and count as covered
            try: cands += sorted(self._cover_cells_in(cp, brg), key=lambda q: (q[0] - b["x"]) ** 2 + (q[1] - b["z"]) ** 2)[:OUT_COVER_N]
            except Exception: self.ctx.inc("hold_cover_cells_exc")
        hum_ = {}   # v59z69: human hold positions of this point / team inside the search area -> candidates with a bonus
        for hx, hz, hs in (getattr(self, "hpos", None) or {}).get((cp, team), ()):
            if math.hypot(hx - cx, hz - cz) <= (rad + (OUT_RINGS if calm else POINT_OUT_RINGS)[-1] if center is None else rad): hum_[(hx, hz)] = HHOLD_BONUS_M * min(1.0, hs / HHOLD_FULL_S)
        cands += list(hum_); kp_ = self._kept(i, b, cp, calm, cx, cz, now)   # s8t506 SLOTKEEP
        if kp_ is not None: cands.append(kp_)
        gl_ = False   # s8t458 GROUNDSLOT (switch groundslot; facts at bf42brain PIEROUT): a man at ground level gets no slot in a deck or rim cell - that slot is UNDER the deck
        if _GROUNDSLOT_ON and getattr(nv, "deck", None) and b.get("y") is not None:   # (the Tarawa pier: men sent to slots under it stalled at its pile frames); one on the deck keeps them
            k0_ = nv._k(b["x"], b["z"]); t0_ = nv.deck.get(k0_) if k0_ is not None else None
            gl_ = t0_ is None or (b["y"] - 1.0) < t0_ - nv.deck_h
        rim_ = getattr(nv, "deck_rim", None) or set()
        open_pen = POINT_OPEN_PEN   # v59z52 (USER s8t97: 'Bots still were not in cover at cap point 2'; FACT [V s8t97]: hold_open 461 vs hold_cover 797 = 37 % open): squad defence slots too (was 30)
        rund_ = _deckrun486.cells(nv)   # s8t486 DECKRUN: no squad position on a short bridge men run across
        for x, z in cands:
            if True:
                k = nv._k(x, z)
                if k is None or nv.grid[k]: why["grid"] += 1; continue
                if k in rund_: why["grid"] += 1; self.ctx.inc("hold_rundeck_skip"); continue
                if gl_ and any(q_ in nv.deck or q_ in rim_ for q_ in (k, k - 1, k + 1, k - nv.w, k + nv.w)): why["grid"] += 1; self.ctx.inc("hold_groundslot_skip"); continue   # s8t458 GROUNDSLOT (+ the cell beside: the deck overhangs it)
                if center is not None and getattr(nv, "water", None) is not None and nv.water[k] and k not in (getattr(nv, "deck", None) or ()): why["grid"] += 1; continue   # v59z219: no slot in deep water (those cells are open for swimmers)
                if not nv._clear(x, z, x, z): why["clear"] += 1; continue
                inr_ = calm and (x - px0) ** 2 + (z - pz0) ** 2 <= (prad + 1.0) ** 2
                if inr_ and (brg is None or self._obj_cover(x, z, brg) is None): why["radius"] += 1; continue   # v59z96: not inside the radius of a calm own point - v59z97: unless an object covers the slot from the threat
                if any(math.hypot(x - tx, z - tz) < spacing for tx, tz in taken): why["spacing"] += 1; continue
                if nogo_ and any(math.hypot(x - tx, z - tz) < _slotstuck.NOGO_R for tx, tz in nogo_): why["spacing"] += 1; self.ctx.inc("hold_nogo_skip"); continue
                why["ok"] += 1
                cov = self._covered(x, z, brg) if brg is not None else None
                if not cov and not calm and center is None and brg is not None and (x - px0) ** 2 + (z - pz0) ** 2 <= (prad + 1.0) ** 2:   # v59z102
                    cov = self._obj_cover(x, z, brg)
                    if cov: self.ctx.inc("hold_contested_objcover")
                vw = self._view(x, z, brg) if (VIEW_ON and brg is not None) else None
                sc = (0 if cov else open_pen) + math.hypot(x - b["x"], z - b["z"]) + (VIEW_PEN_M * (1.0 - vw) if vw is not None else 0.0)
                if center is None and not calm and math.hypot(x - cx, z - cz) > rad - 2.0: sc += 25.0   # v59z48: outside the capture radius only when the inner rings are full or open
                if inr_: sc -= IN_COVER_BONUS_M   # v59z97: a covered slot inside the radius is preferred
                hb_ = hum_.get((x, z))
                if hb_: sc -= hb_
                if kp_ is not None and x == kp_[0] and z == kp_[1]: sc -= SLOTKEEP_BONUS
                if best is None or sc < best[0]: best = (sc, x, z, cov, bool(hb_), vw, inr_)
        self.__dict__.setdefault("view", {})[i] = best[5] if best else None
        if best and best[5] is not None: self.ctx.inc("hold_view_blind" if best[5] <= 0.0 else "hold_view_some" if best[5] < VIEW_GOOD else "hold_view_good")
        self.why = dict(why, taken=len(taken))   # v44b: reject counts of the last assign (hold_noslot cause)
        cy = getattr(self.cps, "ypos", {}).get(cp) if center is None else cy_c
        if self.spots is not None and brg is not None and cy is not None:
            # v48n (USER: tactical spot score on every storey): a WINDOW spot (eyes see >= 15 m toward the threat, torso covered) within
            # rad - 2 m in 3D of the point (capture radius 2D or 3D [U] -> 3D is inside either way) beats a ring slot (cover only, view unknown) [D]
            taken3 = [(v[1], v[4] if len(v) > 4 else cy, v[2]) for j, v in self.live(cp) if j != i] + [(x_, cy, z_) for x_, z_ in nogo_]
            sb = self.spots.best(cx, cy, cz, rad - 2.0, brg, taken3, b["x"], b["y"] - 1.0, b["z"], up=True)   # v49h: defenders prefer upper-storey windows
            if sb is None and calm and center is None and not (best and best[6]):   # v59z97: no window inside the radius and no object-covered slot there -> a window in the band outside it
                sb = self.spots.best(cx, cy, cz, rad + OUT_RINGS[-1], brg, taken3, b["x"], b["y"] - 1.0, b["z"], up=True)
            if sb:
                x, y, z = self.spots.p(sb[1])
                if calm: self.ctx.inc("hold_calm_window_in" if (x - px0) ** 2 + (z - pz0) ** 2 <= (prad + 1.0) ** 2 else "hold_calm_window_out")
                self.slots[i] = (cp, x, z, True, y, sb[2], sb[1])
                return x, z, 1.0, brg, src, (y, sb[2], sb[1])
        if not best: return None
        if calm: self.ctx.inc("hold_calm_in_cover" if best[6] else "hold_calm_out_cover" if best[3] else "hold_calm_out_open")   # v59z97
        if best[4]: self.ctx.inc("hold_human_pos")
        self.slots[i] = (cp, best[1], best[2], best[3] is not None)
        t0_ = now
        if kp_ is not None: self.ctx.inc("hold_keep_same" if (best[1], best[2]) == kp_ else "hold_keep_other")
        if kp_ is not None and (best[1], best[2]) == kp_: t0_ = self.mem506[i][4]
        self.__dict__.setdefault("mem506", {})[i] = (cp, best[1], best[2], calm, t0_, cx, cz)
        return best[1], best[2], best[3], brg, src, None

    def drop(self, i): self.slots.pop(i, None); self.app_of.pop(i, None)   # s8t326 review: app_of too

    def live(self, cp):
        """slots of bots still holding this point (a slot is freed when its bot leaves OBJHOLD)."""
        pl = self.ctx.plan
        return [(j, v) for j, v in self.slots.items() if v[0] == cp and (pl.get(j) or {}).get("state") == "OBJHOLD" and (pl.get(j) or {}).get("cp") == cp]

    def stats(self):
        """per point: holders, min / mean pairwise spacing, covered share."""
        out = {}
        for cp in {v[0] for v in self.slots.values()}:
            pts = [(v[1], v[2], v[3]) for j, v in self.live(cp)]
            if not pts: continue
            ds = [math.hypot(a[0] - c[0], a[1] - c[1]) for n, a in enumerate(pts) for c in pts[n + 1:]]
            out[cp] = (len(pts), min(ds) if ds else None, sum(ds) / len(ds) if ds else None, sum(p[2] for p in pts) / len(pts))
        return out
