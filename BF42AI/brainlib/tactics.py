"""v59z47 TACTICAL LAYER (USER 2026-11-09: 'squads should create a more tactical, dynamic environment but it seems to have made the AI dumber/more
predictable'; 'Lets build it all at once with switches'). Three switchable systems, each with its own counters / log lines (scorecard.py):
  squadfm  FIRE AND MOVEMENT: an attacking squad splits into fire teams A / B. The MOVING team gets the next covered position FM_BOUND_M ahead along
           its LANE toward the point; the OVERWATCH team holds its positions and fights from them; when the movers are in place (or FM_BOUND_MAX_S)
           the roles swap. Positions go through the existing hold system (commander.def_pos -> hold slots spaced along a line facing the threat, cover
           / bunker / window spots within FM_SLOT_R), so walking, crouching, facing and fighting are the proven code. Squads attacking the same point
           get lanes FM_LANE_SEP_M apart that meet FM_MEET_M from it; inside FM_ASSAULT_M the squad assaults the point (normal OBJ walk).
  tankfm   TANKS WITH THE SQUADS: each own tank (bot driver) supports the nearest fire-and-movement squad within TANK_SUPPORT_M: its commander goal
           (crew cmd_goal) is a point TANK_BACK_M behind that squad's moving team, refreshed every bound - tanks advance with the infantry.
  cmdaxes  STALLED ATTACKS: a squad attacking one point that gained < STALL_GAIN_M in STALL_S while losing >= STALL_LOSSES men marks that point
           stalled for its team STALL_HOLD_S; the commander's planning then prefers other enemy points (a flank) - commander._plan.
Every number is [D]."""
import math, time
from .core import occupied   # s8t347 (DLL v105s pcrew)
from .crew import BREAKOUT_M as _BO_M   # v59z52
from . import switches as _sw490t, ticketdrive as _td496
# s8t490 FMNOBACK. FACT [V Alpenfestung 07:46:52-07:47:09]: two M10s 20-30 m past the bridge got 'supports sq5: 50 m behind its moving team' and turned round, back into the exit where four more tanks and
# two half-tracks were coming out - one Ar234 bomb took five vehicles; 13 of 34 such orders in 8 rounds pointed back (29-102 m). The rule of v59z52 looks at the TEAM (not more than 30 m behind the tank), not at
# the place 20 / 50 m behind the team: now a place more than TANK_BEHIND_OK_M behind the tank is no order - it goes on with its own mission. Switch fmnoback
try: FMNOBACK_ON = _sw490t.flag("fmnoback", True)
except Exception: FMNOBACK_ON = True
# s8t493 FMDRY [V server round 12-21 15:01 FH Alpenfestung: 'FM t2 sq3 ... team B moves to (1217,438)', bot34 swam at (1218.4,437.7) 35 s later; 28 of 430 positions in 8 rounds
# lay in deep water]: deep water is an OPEN cell of the nav (men can swim), so the gorge below the bridge was a 'covered position' - the lower, the better hidden.
# RULE (switch fmdry): a team position never lies in deep water, a deck over it is fine; no dry place ahead at all = no halt there, the squad runs on (as at a blown gate).
try: FMDRY_ON = _sw490t.flag("fmdry", True)
except Exception: FMDRY_ON = True

FM_BOUND_M, FM_BOUND_MAX_S, FM_ARRIVE_FRAC, FM_ARRIVE_M = 30.0, 25.0, 0.6, 5.0
FM_SLOT_R = 18.0              # hold slots within this of a team's position (DEF_SLOT_R 40 for defence)
FM_START_M = 320.0            # fire and movement starts when the squad is this near (straight) its point
FM_ASSAULT_M = 45.0           # the front team this near the point -> assault (normal objective walk)
FM_MEET_M, FM_LANE_SEP_M = 70.0, 45.0
FM_MIN_FOOT = 3
# v59z78 OPEN GROUND (USER Tobruk test s8t147: 'if soldiers are attacking through an open field ... the bots should move quicker and more urgently
# due to a lack of cover and exposure to enemy fire'). FACTS: [V replay d8hmhsud5e] 7 on-foot crossings by 6 Axis players from 300 m to 80 m of
# the nearest first-line flag: median 56 s = 3.9 m/s of ground gained, path speed 5.7 m/s, standing still 0 % of the time. [V s8t147 FM lines]
# the bots' fire-and-movement bounds gained 1.7-2.2 m/s (sq1 318 -> 81 m in 135 s, sq2 320 -> 58 m in 120 s, sq3 273 -> 60 m in 126 s) with one
# fire team halted at any time; moving bots run at 5-7 m/s [V N3P]. SCORECARD: Axis soldiers 83 % in sight of a known enemy. The bound's cover
# score only tests ONE threat point. Now [D]: a bound position counts as COVERED only if a crouched soldier there is hidden by the terrain from
# the threat point AND from every known enemy within FM_EXPOSE_M (nearest FM_EXPOSE_N). No covered position for the next bound -> the squad
# RUSHES: nobody halts, every man walks (runs) to the point as in an assault; every FM_RUSH_CHECK_S the squad looks again and goes back to
# bounds when a covered position lies ahead (not before FM_RUSH_MIN_S), or assaults inside FM_ASSAULT_M.
FM_EXPOSE_M, FM_EXPOSE_N, FM_RUSH_CHECK_S, FM_RUSH_MIN_S = 250.0, 8, 3.0, 6.0
# v59z211 (USER 2026-11-29 test 21:25, pics 2-4: 'bottlenecks i.e. bots blocking hallways is still a big problem in the bunkers'). FACTS [V replay
# 20261129-212530, session scratchpad rep_stillbunk.py; bf42brain.log FM lines]: 3067 Allied soldier-seconds standing still (< 1 m in 5 s) in / at the
# bunkers, 2576 of them with no Axis soldier within 25 m, 2433 neighbour-seconds of other Allied men within 2 m of them; STILL lines there: 'OBJHOLD
# (squad defence of commandpost)' = fire-team positions; 21 of 114 bound positions lay within 8 m of a through-building link end (the bunkers' doors and
# stair exits: (945,1149) 3.5 m, (942,1133), (941,1141), (954,1139)) - the building / bunker spot bonus (+1.5) drew them there. NOW: no bound position
# within FM_LINK_CLEAR_M of a link end [D]
FM_LINK_CLEAR_M = 8.0
# v59z218 (USER 2026-11-30 Omaha test 23:02: 'Left flank had a huge bottleneck around this rock and bots were not able to pass'). FACT [V bf42brain.log]:
# 'FM t2 sq4 starts fire and movement on commandpost ... team A overwatch at (865,1156)', 'covered position (867,1157)' = positions inside the 1.5 m
# gap of the blown gate coil (866.6,1158.8): a squad queued at the choke halted there, men stood crouched in the only way. No fire-team start, position
# or rush-end within breach.GATE_CLEAR_M of a blown gate; a squad whose position lies there goes back to walking [D]
FM_RUSH = True                # switch fmrush
# s8t506 FMREAL (USER 2026-12-23 Amiens: 'instead of ... going past the tanks and quickly getting over the water, they instead stalled and wasted a lot of time crossing'). FACTS [V 60 saved
# rounds, all mods: fm_swap_arrived 58, fm_swap_timeout 323]: 85 % of the bounds ended by the clock - the moving team counted every man of the squad on foot, also one 173 m away, who can
# never be in place in 25 s, and gave him the team's position too. [V replay 00:59-01:11]: the positions lay on the near bank and in the shallows - low ground is hidden ground: (703,693),
# (711,829), (712,831), (727,761); two men stood 31 s 'in overwatch' at the mouth of the main bridge, 245 m from their point, no enemy in range. RULES [D] (switch fmreal): (1) the teams are
# the men within FM_CORE_M of the squad's middle - fewer than FM_MIN_FOOT of them: no bounds; the others walk; (2) nobody halts in water, or where the way on crosses deep water or a
# bridge within FM_CROSS_M: over first; (3) no bounds while no known enemy is within FM_FIRE_M and the point is farther than FM_POINT_M. 0 = as before
try:
    from . import switches as _sw506; FMREAL_ON = _sw506.flag("fmreal", True)
except Exception: FMREAL_ON = True
FM_CORE_M, FM_CORE_KEEP_M, FM_CROSS_M, FM_FIRE_M, FM_POINT_M, FM_QUIET_S = 45.0, 70.0, 60, 170.0, 110.0, 6.0
TANK_SUPPORT_M, TANK_BACK_M = 300.0, 20.0
TANK_PAIR_M = 150.0            # v59z79 [D]: a tank takes up a squad within this; one it already follows is kept out to TANK_SUPPORT_M
TANK_KEEP_S, TANK_TAKEN_M, TANK_SIDE_M, TANK_PIN_N, TANK_LEAD_M = 40.0, 150.0, 12.0, 2, 10.0
TANK_ORDER_KEEP_S, TANK_GOAL_MOVE_K = 90.0, 0.15   # [D] v59z120: = cmdsupport.CMD_GOAL_S (an armour order outranks the pairing); support spot rewritten past 15 % of the distance
TANK_PUSH = True               # switch tankpush
TANK_PUSH_M, TANK_PUSH_SQ_M, TANK_PUSH_AHEAD_M, TANK_PUSH_KEEP_S = 150.0, 250.0, 15.0, 12.0   # v59z84 [D] (_push): own crewed tank within 150 m of the squad's attack point, that much nearer it than the squad, squad within 250 m of the tank
TANK_FLANK_AHEAD_M, TANK_LAG_S, TANK_LAG_GAIN_M, TANK_LAG_NEAR_M, TANK_SOLO_S = 40.0, 45.0, 25.0, 60.0, 120.0   # [D] v59z115: see _tanks 'TANK / INFANTRY BALANCE'
# v59z214 A TANK DESTROYER SUPPORTS FROM THE HALT (USER 2026-11-30 Anzio: the StuG 'does not fire enough but rather moves constantly'. FACTS [V log
# 00:26:43-00:27:43, bot37's StuG]: TANKFM gave it 10 support spots in 60 s ('20 m behind its moving team' (971,1513) (982,1523) (1018,1550) ... (953,1478)
# behind it), each a new route; 00:27:29 'pushes on ALONE to OpenSpawnPoint_o_bunker' - into 2 Grants and 2 bazookas at 63 m): a tank destroyer stands
# TD_BACK_M behind its squad's moving team, keeps a support spot TD_SPOT_S (unless the team left it more than TD_SPOT_MOVE_M behind), and never pushes on alone [D]
TD_BACK_M, TD_SPOT_S, TD_SPOT_MOVE_M = 50.0, 20.0, 80.0
TANK_BEHIND_OK_M = 30.0   # [D] v59z52: a tank supports a team at most this much farther from its point than the tank   # v59z48 [D] (_tanks)
STALL_S, STALL_GAIN_M, STALL_LOSSES, STALL_LOSS_WIN_S, STALL_HOLD_S, STALL_MIN_TASK_S = 100.0, 25.0, 3, 150.0, 180.0, 120.0
LOG_MAX = 300


class SquadFM:
    def __init__(self, cmd, fm_on=True, tank_on=True, axes_on=True):
        self.cmd, self.ctx = cmd, cmd.ctx
        self.fm_on, self.tank_on, self.axes_on = fm_on, tank_on, axes_on
        self.st = {}          # (team, squad id) -> state dict
        self.stall = {}       # (team, cp) -> time marked stalled
        self.t = 0.0

    # ---------- helpers ----------
    def _cp(self, cp):
        c = (self.cmd.nav.cps or {}).get(cp); return (c[0], c[1]) if c else None
    def _open(self, x, z):
        k = self.cmd.nav._k(x, z); return k is not None and not self.cmd.nav.grid[k]
    def _wet(self, x, z):
        """s8t493 FMDRY: deep water without a deck above it"""
        nv = self.cmd.nav; wa = getattr(nv, "water", None)
        if not FMDRY_ON or wa is None: return False
        k = nv._k(x, z); return bool(k is not None and wa[k] and k not in (getattr(nv, "deck", None) or ()))
    def _link_ends(self):
        """v59z211: (x, z) of every through-building link end (doors, stair exits), cached"""
        le_ = self.__dict__.get("_le")
        if le_ is None:
            nv = self.cmd.nav; le_ = []
            try: le_ = [(nv.x0 + l[q] % nv.w + 0.5, nv.z0 + l[q] // nv.w + 0.5) for l in (getattr(nv, "links", None) or []) for q in (0, 1)]
            except Exception: le_ = []
            self._le = le_
        return le_
    def _crossing(self, cp, x, z):
        """s8t506 FMREAL (2): (x, z) lies in water, or the way from there to cp crosses deep water or a bridge within FM_CROSS_M (kept per 4 m square)"""
        nv = self.cmd.nav; wa = getattr(nv, "water", None); f = getattr(nv, "field", {}).get(cp)
        if not FMREAL_ON or wa is None or f is None: return False
        C = self.__dict__.setdefault("_crs", {}); key = (cp, int(x) >> 2, int(z) >> 2); c = C.get(key)
        if c is not None and c[0] is f: return c[1]
        k = nv.open_k(x, z); r = False
        if k is not None and f[k] != 65535:
            dk = getattr(nv, "deck", None) or {}; dd = getattr(nv, "deck_dry", None) or (); br = set(getattr(nv, "bridge_li", None) or ()); wet = getattr(nv, "wet", None); wd = getattr(nv, "wade", None)
            r = bool(wa[k] or (wet is not None and wet[k]) or (wd is not None and wd[k])) and k not in dk
            for _ in range(FM_CROSS_M):
                if r or f[k] == 0: break
                ln = nv.link_next(f, k); m = ln[0] if ln else nv.down(f, k)
                if m == k: break
                r = bool(wa[m]) or (m in dk and m not in dd) or bool(ln and ln[-1] in br); k = m
        if len(C) > 3000: C.clear()
        C[key] = (f, r); return r
    def _core(self, s, foot):
        """s8t506 FMREAL (1): the men of the squad on foot who are together (FM_CORE_M; one who is in stays in up to FM_CORE_KEEP_M) -> their list; s['fm_tm'] = man -> team"""
        P = {m: (self.ctx.bots[m]["x"], self.ctx.bots[m]["z"]) for m in foot}; old = s.get("fm_tm") or {}
        if not P: s["fm_tm"] = {}; return []
        best = max(P, key=lambda m: (sum(1 for q in P.values() if math.hypot(q[0] - P[m][0], q[1] - P[m][1]) <= FM_CORE_M), m in old, -m)); c = P[best]
        core = sorted(m for m, q in P.items() if math.hypot(q[0] - c[0], q[1] - c[1]) <= (FM_CORE_KEEP_M if m in old else FM_CORE_M))
        tm = {m: old[m] for m in core if m in old}
        for m in core:
            if m not in tm: n = list(tm.values()); tm[m] = "A" if n.count("A") <= n.count("B") else "B"
        n = list(tm.values())
        if len(n) >= 2 and not (n.count("A") and n.count("B")): tm[core[-1]] = "B" if n[0] == "A" else "A"
        s["fm_tm"] = tm; return core
    def _quiet(self, t, cp, x, z, now):
        """s8t506 FMREAL (3): nobody to cover against: no known enemy within FM_FIRE_M of (x, z), the point FM_POINT_M or more away"""
        c = self._cp(cp)
        if c and math.hypot(c[0] - x, c[1] - z) < FM_POINT_M: return False
        try: return not any(math.hypot(e[0] - x, e[1] - z) < FM_FIRE_M for e in self.cmd.crew.known_enemies(t, now))
        except Exception: return False
    def team_of(self, s, i):
        if FMREAL_ON and s.get("fm_tm") is not None: return s["fm_tm"].get(i)   # s8t506: None = not with the squad
        mem = sorted(m for m in s["members"]); L = s.get("leader")
        if L in mem: mem.remove(L); mem.insert(0, L)
        return "A" if mem.index(i) % 2 == 0 else "B"
    def stalled(self, t, cp, now):
        x = self.stall.get((t, cp)); return x is not None and now - x < STALL_HOLD_S

    def role(self, i):
        """-> 'move' / 'over' / None for bot i (utility arbiter)"""
        k = self.cmd.of.get(i)
        if not k: return None
        S = self.st.get(k)
        if not S or S.get("phase") != "fm": return None
        s = self.cmd.sq[k[0]].get(k[1])
        if not s or i not in s["members"] or self.cmd.ordered(i, self.t): return None
        if self.team_of(s, i) is None: return None   # s8t506 FMREAL
        return "move" if self.team_of(s, i) == S["mover"] else "over"

    def _threat(self, t, cp, now, frm):
        try: T, _ = self.cmd._threat(t, cp, now)
        except Exception: T = None
        return T or self._cp(cp) or frm

    def _choke(self, x, z):
        """v59z218: (x, z) lies within GATE_CLEAR_M of a blown wire gate (brainlib/breach.py)"""
        br = getattr(self.ctx, "breach", None)
        try: return br is not None and br.gates_open() and br.gate_near(x, z) is not None
        except Exception: return False
    def _bound(self, t, s, S, frm, now):
        """next covered team position FM_BOUND_M from frm toward the squad's lane"""
        cp = s["task"][1]; c = self._cp(cp); vn = getattr(self.cmd.crew, "vn", None)
        dcp = math.hypot(c[0] - frm[0], c[1] - frm[1])
        if dcp > FM_MEET_M:
            lx, lz = c[0] + S["n"][0] * S["off"], c[1] + S["n"][1] * S["off"]   # the lane's end near the point
            hs_ = self.cmd.__dict__.get("hstrat"); en_ = hs_.entry(t, cp) if (hs_ is not None and hs_.flank_squad(t, cp, now) == s["id"]) else None   # v59z86: the side the players came in from (brainlib/hstrat.py); v59z87: the one flank squad only
            if en_ is not None and dcp > math.hypot(en_[0] - c[0], en_[1] - c[1]) + FM_BOUND_M: lx, lz = en_; self.ctx.inc("fm_lane_player")
            if math.hypot(lx - frm[0], lz - frm[1]) < FM_BOUND_M: lx, lz = c
        else: lx, lz = c
        dx, dz = lx - frm[0], lz - frm[1]; d = math.hypot(dx, dz) or 1.0; ux, uz = dx / d, dz / d
        step = min(FM_BOUND_M, max(10.0, dcp - FM_ASSAULT_M + 10.0))
        px, pz = frm[0] + ux * step, frm[1] + uz * step
        if self._crossing(cp, px, pz): self.ctx.inc("fmreal_cross"); self._cov = False; return (px, pz), 0.0   # s8t506 FMREAL (2): over first (rush)
        T = self._threat(t, cp, now, (lx, lz)); spots = getattr(getattr(self.cmd, "holds", None), "spots", None)
        try: kn = [(e[0], e[1]) for e in self.cmd.crew.known_enemies(t, now)] if FM_RUSH and vn is not None else []
        except Exception: kn = []
        best = None; le_ = self._link_ends(); kz = getattr(self.ctx, "kz_losses", None)
        for along in (-8.0, 0.0, 8.0):
            for lat in (-15.0, -10.0, -5.0, 0.0, 5.0, 10.0, 15.0):
                x, z = px + ux * along - uz * lat, pz + uz * along + ux * lat
                if not self._open(x, z) or self.cmd.nav.dist(cp, x, z) is None: continue
                if self._wet(x, z) or self._crossing(cp, x, z): self.ctx.inc("fmdry_skip"); continue   # s8t493 FMDRY, s8t506 FMREAL
                if le_ and any(abs(ex_ - x) < FM_LINK_CLEAR_M and abs(ez_ - z) < FM_LINK_CLEAR_M and math.hypot(ex_ - x, ez_ - z) < FM_LINK_CLEAR_M for ex_, ez_ in le_):
                    self.ctx.inc("fm_link_clear_skip"); continue   # v59z211: not in a bunker doorway / at its stair exit
                if self._choke(x, z): self.ctx.inc("fm_gate_clear_skip"); continue   # v59z218: not in the opening of a blown gate
                sc = -0.03 * abs(lat) - 0.02 * abs(along)
                kz_ = kz(t, x, z, now) if kz is not None else 0   # v59z214 (lanes.KZ_ON): own men lost round this spot in the last minutes
                if kz_: sc -= min(4.0, 0.8 * kz_); self.ctx.inc("fm_kz_pen")
                if vn is not None:
                    h = vn.height(x, z); hT = vn.height(T[0], T[1]) + 1.2
                    low = vn.terrain_los(T, hT, (x, z), h + 0.7); high = vn.terrain_los(T, hT, (x, z), h + 1.7)
                    if not low: sc += 2.0                 # crouched behind a crest / mound
                    if not low and high: sc += 1.0        # ... and can rise to fire
                    cov = not low
                    if cov and kn:   # v59z78: hidden (crouched) from every known enemy within FM_EXPOSE_M too
                        nr = sorted((math.hypot(e[0] - x, e[1] - z), e) for e in kn)[:FM_EXPOSE_N]
                        cov = not any(d_ < FM_EXPOSE_M and vn.terrain_los(e, vn.height(e[0], e[1]) + 1.6, (x, z), h + 0.7) for d_, e in nr)
                    if cov: sc += 1.0
                else: cov = True          # no height data: as before (no rush)
                if spots is not None and hasattr(spots, "near") and next(iter(spots.near(x, z, 10.0)), None) is not None: sc += 1.5   # building / bunker spot
                if kz_ >= 3: cov = False   # v59z214: nobody stops in a kill zone - the squad runs on (its walk goes round it)
                if best is None or sc > best[0]: best = (sc, x, z, cov)
        if best is None: self._cov = not self._choke(px, pz) and not self._wet(px, pz); return (px, pz), 0.0   # v59z218: every candidate at a blown gate -> no halt (rush)
        self._cov = best[3] or not FM_RUSH; return (best[1], best[2]), best[0]

    # ---------- per bot ----------
    def pos_for(self, i, now):
        """-> (x, z, y, bearing to the threat, 'FM ...') for a member of a fire-and-movement squad, None otherwise (commander.def_pos)"""
        if not self.fm_on: return None
        if now < self.__dict__.get("skip", {}).get(i, 0.0): return None   # v59z78: gave up a fire-team position it could not reach (bf42brain hold_step) -> objective walk
        k = self.cmd.of.get(i); S = self.st.get(k) if k else None
        if not S or S.get("phase") != "fm": return None
        s = self.cmd.sq[k[0]].get(k[1])
        if not s or i not in s["members"]: return None
        tm = self.team_of(s, i); cp = s["task"][1]
        if tm is None: self.ctx.inc("fmreal_far"); return None   # s8t506 FMREAL (1): not with the squad - he walks to the point
        c = S["ctr"][tm]
        T = self._threat(k[0], cp, now, self._cp(cp))
        vn = getattr(self.cmd.crew, "vn", None); y = vn.height(c[0], c[1]) if vn else 0.0
        return (c[0], c[1], y, math.degrees(math.atan2(T[0] - c[0], T[1] - c[1])),
                f"FM sq{s['id']} team {tm} {'moving' if tm == S['mover'] else 'overwatch'} toward {cp}")

    # ---------- tick ----------
    def tick(self, now):
        if now - self.t < 0.5: return
        self.t = now; cm = self.cmd
        live = set()
        for t in (1, 2):
            if not cm.active.get(t): continue
            for sid, s in list(cm.sq[t].items()):   # v59z202 (17:04:28 'CMD tick exception RuntimeError dictionary changed size during iteration' here): a release inside may change the squads
                k = (t, sid); live.add(k)
                try: self._squad(t, s, k, now)
                except Exception as e: self.ctx.inc("fm_exc"); (self.ctx.stats.get("fm_exc", 0) <= 3) and self.ctx.log(f"FM squad tick failed {e!r}")
        for k in [k for k in self.st if k not in live]: self.st.pop(k, None)
        if self.tank_on: self._tanks(now)

    def _release(self, s, team, why):
        n = 0
        for m in s["members"]:
            if self.cmd.ordered(m, self.t): continue   # v59z219: he obeys the player
            if team is not None and self.team_of(s, m) != team: continue
            pm = self.ctx.plan.get(m)   # holders of a position, and travellers still walking to the point (sim: 9 of 12 bounds timed out '0/2' - OBJ walkers never re-picked)
            if pm and pm.get("state") in ("OBJHOLD", "OBJ"): self.cmd.release(m); n += 1   # sim: OBJHOLD entered at the point (no defpos) kept bots 27-57 m off
        if n: self.ctx.inc("fm_release")
        return n

    def _squad(self, t, s, k, now):
        cm = self.cmd; S = self.st.get(k); task = s.get("task")
        # v59z56 (USER s8t109: 'Bots struggled to follow me'; FACT [V log 22:40:56-22:42:37]: sq5 got PLAYER FOLLOW, then in the same second 'FM t2 sq5 starts
        # fire and movement' 300 m away and released its holders at every bound): a player order wins; v59z219: for the men who have it (cmdsupport.porder)
        foot = [m for m in s["members"] if cm._foot(m) and not cm.ordered(m, now)]
        if not task or task[0] != "attack" or not self._cp(task[1]):
            if S and S.get("phase") == "fm": self._release(s, None, "task")
            self.st.pop(k, None); return
        cp = task[1]; c = self._cp(cp)
        if hasattr(cm, "is_siege") and cm.is_siege(t, cp):   # v59z48: a siege (enemy-only point) holds vantage positions - no bounds, no stall marks
            if S and S.get("phase") == "fm": self._release(s, None, "siege")
            self.st.pop(k, None); return
        if S is None or S["cp"] != cp:
            S = self.st[k] = dict(cp=cp, phase="approach", t0=now, best=None, t_best=now, dead={m for m in s["members"] if cm.health.dead(m)}, losses=[], log_t=0.0)   # v59z219: the men dead before the order are no losses of it
        # losses + progress (cmdaxes)
        for m in s["members"]:
            if cm.ordered(m, now): continue   # v59z219
            dd = cm.health.dead(m)
            if dd and m not in S["dead"]: S["dead"].add(m); S["losses"].append(now)
            elif not dd: S["dead"].discard(m)
        S["losses"] = [x for x in S["losses"] if now - x < STALL_LOSS_WIN_S]
        dmin = min((math.hypot(cm.ctx.bots[m]["x"] - c[0], cm.ctx.bots[m]["z"] - c[1]) for m in foot), default=None)
        if dmin is not None and (S["best"] is None or dmin < S["best"] - STALL_GAIN_M): S["best"] = dmin; S["t_best"] = now
        if len(foot) < 2 and any(cm.ordered(m, now) for m in s["members"]): S["t0"] = S["t_best"] = now   # v59z219: the squad follows the player - no stall
        if self.axes_on and S["best"] is not None and S["best"] < FM_START_M and now - S["t0"] > STALL_MIN_TASK_S and now - S["t_best"] > STALL_S and len(S["losses"]) >= STALL_LOSSES and not self.stalled(t, cp, now):
            self.stall[(t, cp)] = now; self.ctx.inc("cmd_stall")
            self.ctx.log(f"CMD t{t} STALL sq{s['id']} attack {cp}: best {S['best']:.0f} m, no {STALL_GAIN_M:.0f} m gain in {now - S['t_best']:.0f} s, "
                         f"{len(S['losses'])} men lost in {STALL_LOSS_WIN_S:.0f} s -> {cp} marked stalled {STALL_HOLD_S:.0f} s (commander prefers other points)")
            S["t0"] = now; S["t_best"] = now; S["losses"] = []
            cm._plan(t, now, "attack stalled")
            return
        if not self.fm_on: return
        ref = cm._ref(s)
        if FMREAL_ON:   # s8t506 (1)
            core = self._core(s, foot)
            if S["phase"] in ("approach", "fm"):
                foot = core
                if core: ref = (sum(cm.ctx.bots[m]["x"] for m in core) / len(core), sum(cm.ctx.bots[m]["z"] for m in core) / len(core))
        pt_ = self._push(t, c, ref) if (TANK_PUSH and len(foot) >= 2 and S["phase"] in ("approach", "fm", "rush")) else None   # v59z84
        if pt_ is not None:
            dref_ = math.hypot(ref[0] - c[0], ref[1] - c[1]); new_ = S.get("push") != pt_[0]["root"] or now - S.get("push_t", -1e9) > TANK_PUSH_KEEP_S
            S["push"] = pt_[0]["root"]; S["push_t"] = now; self.ctx.inc("fm_push_ticks")
            if S["phase"] != "rush" and dref_ > FM_ASSAULT_M:
                if "u" not in S: S.update(u=(0.0, 1.0), n=(1.0, 0.0), off=0.0, mover="B", ctr={}, swaps=0, arrive=0)
                was_ = S["phase"]; S["phase"] = "rush"; S["rush_t"] = now; S["rush_chk"] = now; n_ = self._release(s, None, "tank push"); new_ = True
                self.ctx.inc("fm_push_start")
            else: was_, n_ = S["phase"], 0
            if new_ and self.ctx.stats.get("fm_push_log", 0) < 120:
                self.ctx.inc("fm_push_log")
                self.ctx.log(f"FM t{t} sq{s['id']} FOLLOWS {pt_[0].get('name')} onto {cp}: the tank is {pt_[1]:.0f} m from the point, the squad {dref_:.0f} m ({len(foot)} on foot, was '{was_}')"
                             f" -> no bounds, nobody halts ({n_} holders released)")
        if S["phase"] == "approach":
            if ref is None or len(foot) < FM_MIN_FOOT or math.hypot(ref[0] - c[0], ref[1] - c[1]) > FM_START_M: return
            if self._choke(ref[0], ref[1]): self.ctx.inc("fm_gate_no_start"); return   # v59z218: the squad is queued at a blown gate - walk on, no halt
            if FMREAL_ON and self._quiet(t, cp, ref[0], ref[1], now): self.ctx.inc("fmreal_quiet"); return   # s8t506 (3)
            if FMREAL_ON and self._crossing(cp, ref[0], ref[1]): self.ctx.inc("fmreal_no_start"); return   # s8t506 (2)
            if self._wet(ref[0], ref[1]): self.ctx.inc("fmdry_no_start"); return   # s8t493 FMDRY: the squad's middle is over deep water - walk on, nobody covers from there
            d = math.hypot(c[0] - ref[0], c[1] - ref[1]) or 1.0; u = ((c[0] - ref[0]) / d, (c[1] - ref[1]) / d)
            same = sorted(q["id"] for q in cm.sq[t].values() if q.get("task") and q["task"][0] == "attack" and q["task"][1] == cp)
            j = same.index(s["id"]) if s["id"] in same else 0
            off = (j - (len(same) - 1) / 2.0) * FM_LANE_SEP_M
            S.update(phase="fm", u=u, n=(-u[1], u[0]), off=off, mover="B", ctr={"A": ref}, t_swap=now, swaps=0, arrive=0)
            S["ctr"]["B"], sc = self._bound(t, s, S, ref, now)
            if not self._cov: return self._rush(t, s, S, now, sc, "at the start")
            self.ctx.inc("fm_start"); self._release(s, None, "start")
            self.ctx.log(f"FM t{t} sq{s['id']} starts fire and movement on {cp}: {len(foot)} on foot, {math.hypot(ref[0] - c[0], ref[1] - c[1]):.0f} m out, lane offset {off:+.0f} m,"
                         f" team A overwatch at ({ref[0]:.0f},{ref[1]:.0f}), team B moves to ({S['ctr']['B'][0]:.0f},{S['ctr']['B'][1]:.0f}) cover score {sc:.1f}")
            return
        hu_ = _td496.haste(self.ctx, t); asl_ = FM_ASSAULT_M + 45.0 * hu_   # s8t496 HASTE: a bleeding team storms from farther out and bounds faster
        if S["phase"] == "rush":   # v59z78: nobody halts on open ground
            if ref is None or len(foot) < 2: S["phase"] = "approach"; return
            if math.hypot(ref[0] - c[0], ref[1] - c[1]) <= asl_:
                S["phase"] = "assault"; self.ctx.inc("fm_assault"); self.ctx.log(f"FM t{t} sq{s['id']} ASSAULT {cp}: {math.hypot(ref[0] - c[0], ref[1] - c[1]):.0f} m from the point after a rush of {now - S['rush_t']:.0f} s"); return
            if now - S.get("rush_chk", 0.0) < FM_RUSH_CHECK_S or now - S["rush_t"] < FM_RUSH_MIN_S: return
            if now - S.get("push_t", -1e9) < TANK_PUSH_KEEP_S: self.ctx.inc("fm_push_keep"); return   # v59z84: behind a tank that pushes on the point - no return to bounds
            S["rush_chk"] = now; nxt, sc = self._bound(t, s, S, ref, now)
            if not self._cov: return
            S.update(phase="fm", mover="B", ctr={"A": nxt, "B": nxt}, t_swap=now); self.ctx.inc("fm_rush_end"); self._release(s, None, "rush end")
            self.ctx.log(f"FM t{t} sq{s['id']} rush over after {now - S['rush_t']:.0f} s: covered position ({nxt[0]:.0f},{nxt[1]:.0f}) cover score {sc:.1f}, {math.hypot(nxt[0] - c[0], nxt[1] - c[1]):.0f} m from {cp} - bounds again")
            return
        if S["phase"] != "fm": return
        if any(self._choke(q_[0], q_[1]) for q_ in S["ctr"].values()):   # v59z218: a position at a blown gate (the gate went while the squad stood there): back to walking
            S["phase"] = "approach"; self.ctx.inc("fm_gate_release"); self._release(s, None, "gate"); return
        if len(foot) < 2:
            S["phase"] = "approach"; self._release(s, None, "too few"); return
        if FMREAL_ON:   # s8t506 (3): nobody left to cover against
            if not self._quiet(t, cp, ref[0], ref[1], now): S["quiet_t"] = now
            elif now - S.setdefault("quiet_t", now) > FM_QUIET_S: S["phase"] = "approach"; S.pop("quiet_t", None); self.ctx.inc("fmreal_end"); self._release(s, None, "quiet"); return
        front = min(S["ctr"].values(), key=lambda q: math.hypot(q[0] - c[0], q[1] - c[1]))
        if math.hypot(front[0] - c[0], front[1] - c[1]) <= asl_:
            S["phase"] = "assault"; n_ = self._release(s, None, "assault"); self.ctx.inc("fm_assault")   # (front team at the point)
            self.ctx.log(f"FM t{t} sq{s['id']} ASSAULT {cp}: front team {math.hypot(front[0] - c[0], front[1] - c[1]):.0f} m from the point after {S['swaps']} bounds ({n_} holders released)")
            return
        mv = S["mover"]; tgt = S["ctr"][mv]
        mem = [m for m in foot if self.team_of(s, m) == mv]
        if not mem:   # v59z219: the moving team has no man left (dead, following the player) - the other one takes the bound, nobody waits out FM_BOUND_MAX_S
            other = "A" if mv == "B" else "B"
            S["ctr"][other] = tgt; S["mover"] = other; S["t_swap"] = now; self.ctx.inc("fm_swap_empty"); self._release(s, other, "bound"); return
        near = sum(1 for m in mem if math.hypot(cm.ctx.bots[m]["x"] - tgt[0], cm.ctx.bots[m]["z"] - tgt[1]) <= FM_SLOT_R + FM_ARRIVE_M
                   and (self.ctx.plan.get(m) or {}).get("state") in ("OBJHOLD", "FIGHT", "HOLD"))
        arrived = mem and near >= max(1, math.ceil(FM_ARRIVE_FRAC * len(mem)))
        if arrived or now - S["t_swap"] > FM_BOUND_MAX_S * (1.0 - 0.5 * hu_):
            other = "A" if mv == "B" else "B"
            nxt, sc = self._bound(t, s, S, front, now)
            if not self._cov: return self._rush(t, s, S, now, sc, f"after {S['swaps']} bounds")
            S["ctr"][other] = nxt; S["mover"] = other; S["t_swap"] = now; S["swaps"] += 1; S["arrive"] += int(bool(arrived))
            S["to_run"] = 0 if arrived else S.get("to_run", 0) + 1   # v59z48: bound timeouts in a row (tank LEAD rule)
            self.ctx.inc("fm_swap"); self.ctx.inc("fm_swap_" + ("arrived" if arrived else "timeout"))
            self._release(s, other, "bound")
            if self.ctx.stats.get("fm_log", 0) < LOG_MAX:
                self.ctx.inc("fm_log")
                dg_ = "" if arrived else " [" + ", ".join(f"bot{m} {math.hypot(cm.ctx.bots[m]['x'] - tgt[0], cm.ctx.bots[m]['z'] - tgt[1]):.0f} m {(self.ctx.plan.get(m) or {}).get('state', '-')}" for m in mem) + "]"
                self.ctx.log(f"FM t{t} sq{s['id']} bound {S['swaps']}: team {mv} {'in place' if arrived else 'timed out'} ({near}/{len(mem)}){dg_}, team {other} moves to "
                             f"({nxt[0]:.0f},{nxt[1]:.0f}) cover score {sc:.1f}, {math.hypot(nxt[0] - c[0], nxt[1] - c[1]):.0f} m from {cp}")

    def _rush(self, t, s, S, now, sc, when):
        """v59z78: the next bound has no covered position -> every man of the squad runs on toward the point (normal objective walk)"""
        if "u" not in S: S.update(u=(0.0, 1.0), n=(1.0, 0.0), off=0.0, mover="B", ctr={}, swaps=0, arrive=0)
        S["phase"] = "rush"; S["rush_t"] = now; S["rush_chk"] = now; n_ = self._release(s, None, "rush"); self.ctx.inc("fm_rush")
        if self.ctx.stats.get("fm_log", 0) < LOG_MAX:
            self.ctx.inc("fm_log"); c = self._cp(S["cp"]); ref = self.cmd._ref(s)
            self.ctx.log(f"FM t{t} sq{s['id']} RUSH toward {S['cp']} {when}: no position ahead is hidden from the known enemies (best cover score {sc:.1f})"
                         f"{', %.0f m out' % math.hypot(ref[0] - c[0], ref[1] - c[1]) if ref and c else ''} -> nobody halts ({n_} holders released)")

    def _push(self, t, c, ref):
        """v59z84 (USER Iwo test s8t156: 'the allied INF could have followed in the tanks more aggressively as the tanks pushed on the points'.
        FACTS [V s8t156 log, 14.8 min]: US tanks stood within 60 m of BUNKERS in 26 of their 375 VDRV lines; the 28 commander pictures (every
        30 s) show 'BUNKERS enemy f0', 'midbase enemy f0', 'TopBASE enemy f0' every time = no US soldier on foot within 50 m of them; US fire and
        movement: 27 starts, 48 bounds (27 timed out), 44 rushes, 4 assaults; TANKFM 65 of 71 goals '20 m behind its moving team', the tank on
        average 100 m from that team; a tank breaking out (tankfm_skip_breakout 1427 ticks) follows no squad and no squad followed it):
        an own crewed tank / tank destroyer (the player's too) that is within TANK_PUSH_M of the squad's attack point, at least
        TANK_PUSH_AHEAD_M nearer to it than the squad, with the squad within TANK_PUSH_SQ_M of it -> (vehicle, its distance to the point) [D]"""
        cm = self.cmd; crew = cm.crew; veh = getattr(cm, "veh", None)
        if not TANK_PUSH or crew is None or veh is None or ref is None or c is None: return None
        dr = math.hypot(ref[0] - c[0], ref[1] - c[1]); best = None
        for v in veh.v.values():
            try:
                if not occupied(v) or not veh.alive(v) or crew.own_team(v) != t or crew.role(v) not in ("tank", "td"): continue
            except Exception: continue
            dv = math.hypot(v["x"] - c[0], v["z"] - c[1])
            if dv > TANK_PUSH_M or dv > dr - TANK_PUSH_AHEAD_M or math.hypot(v["x"] - ref[0], v["z"] - ref[1]) > TANK_PUSH_SQ_M: continue
            if best is None or dv < best[1]: best = (v, dv)
        return best
    def _tk_c(self, k, S):
        """v59z79 (FACTS [V s8t148]: tankfm_pair 47 in 7.2 min for 6 tanks; the Tiger was sent behind sq2 / sq1 / sq3 in turn, each 181-218 m off
        to its side, while those squads went in and out of the v59z78 'rush' phase, which dropped the pairing): the point a tank follows - the
        moving team's position in bounds, the squad's own position while it rushes; None = no squad to follow"""
        if S.get("phase") == "fm": return S["ctr"][S["mover"]]
        if S.get("phase") == "rush":
            s = self.cmd.sq[k[0]].get(k[1]); return self.cmd._ref(s) if s else None
        return None

    def _tanks(self, now):
        """v59z48 (USER s8t91: 'better at getting the tanks off the beach, but only one at a time made it off'. FACTS [V s8t91 log]: both Shermans
        took the SAME goal 13 times (each tank picked the nearest moving team, e.g. 20:47:18 bot24 + bot45 'supports sq5: to (853,1225)'), the
        supported squad changed between sq3 / sq4 / sq5 every 5-25 s (goals 100+ m apart -> rev_turn 53, back 21) and 21 of 29 bounds timed out,
        so a tank 20 m behind a stuck team stayed on the beach (bot45 x 799-836 for 3 min)). Now [D]: one tank per squad where possible (a squad
        that already has a tank costs TANK_TAKEN_M), the pairing is kept TANK_KEEP_S, two tanks on one squad get opposite sides (TANK_SIDE_M),
        and after TANK_PIN_N bound timeouts in a row the tank LEADS: its goal is the moving team's own position + TANK_LEAD_M toward the point."""
        cm = self.cmd; crew = cm.crew
        if crew is None: return
        pair = self.__dict__.setdefault("_pair", {}); used = {}
        tanks = cm._own_vehicles(1, ("tank", "td")) + cm._own_vehicles(2, ("tank", "td"))
        alive = {v["root"] for v, _ in tanks}
        for r in [r for r in pair if r not in alive]: pair.pop(r, None)
        for v, drv in tanks:   # kept pairings first (they count against their squad)
            pr = pair.get(v["root"]); S = self.st.get(pr[0]) if pr else None
            if pr and S is not None and self._tk_c(pr[0], S) is not None and now - pr[1] < TANK_KEEP_S: used.setdefault(pr[0], []).append(v["root"])
        for v, drv in tanks:
            t = crew.own_team(v); pr = pair.get(v["root"]); S0 = self.st.get(pr[0]) if pr else None
            if any(S_.get("push") == v["root"] and now - S_.get("push_t", -1e9) < TANK_PUSH_KEEP_S for S_ in self.st.values()):   # v59z84: the tank a squad follows onto a point keeps its own objective
                pair.pop(v["root"], None); self.ctx.inc("tankfm_skip_push"); continue
            if pr and S0 is not None and self._tk_c(pr[0], S0) is not None and now - pr[1] < TANK_KEEP_S: key = pr[0]
            else:
                best = None
                vs0 = crew.vstate(v); hm = vs0.get("home")
                if hm is not None and math.hypot(v["x"] - hm[0], v["z"] - hm[1]) <= _BO_M and crew.breakout(vs0, v, t, crew.role(v), now) is not None:
                    pair.pop(v["root"], None); self.ctx.inc("tankfm_skip_breakout"); continue   # v59z52: a tank breaking out off its start follows no squad
                for k, S in self.st.items():
                    if k[0] != t: continue
                    c = self._tk_c(k, S)
                    if c is None: continue
                    d = math.hypot(c[0] - v["x"], c[1] - v["z"])
                    if d >= (TANK_SUPPORT_M if (pr and pr[0] == k) else TANK_PAIR_M): continue   # v59z79: a NEW pairing only with a squad within TANK_PAIR_M
                    cpk = self._cp(S["cp"])
                    if cpk is not None and math.hypot(c[0] - cpk[0], c[1] - cpk[1]) > math.hypot(v["x"] - cpk[0], v["z"] - cpk[1]) + TANK_BEHIND_OK_M: continue   # v59z52: never back to a team behind the tank
                    sc = d + TANK_TAKEN_M * len([r for r in used.get(k, []) if r != v["root"]])
                    if best is None or sc < best[0]: best = (sc, k)
                if best is None: pair.pop(v["root"], None); continue
                key = best[1]
                if not pr or pr[0] != key: pair[v["root"]] = (key, now); self.ctx.inc("tankfm_pair")
                else: pair[v["root"]] = (key, pr[1] if now - pr[1] < TANK_KEEP_S else now)
                if v["root"] not in used.setdefault(key, []): used[key].append(v["root"])   # sim: a renewed pairing was missing here -> both tanks of a squad lost their sides for one tick
            S = self.st[key]; sid = key[1]; c = self._tk_c(key, S); cpx = self._cp(S["cp"]) or c
            dx, dz = cpx[0] - c[0], cpx[1] - c[1]; dd = math.hypot(dx, dz) or 1.0; ux, uz = dx / dd, dz / dd
            mates = sorted(set(used.get(key, [])) | {v["root"]}); side = 0.0
            if len(mates) > 1: side = TANK_SIDE_M * (1.0 if mates.index(v["root"]) % 2 == 0 else -1.0)
            lead = S.get("to_run", 0) >= TANK_PIN_N
            td_ = crew.role(v) == "td"   # v59z214 (TD_BACK_M)
            if td_: lead = False
            back = -TANK_LEAD_M if lead else (TD_BACK_M if td_ else TANK_BACK_M)
            # v59z115 TANK / INFANTRY BALANCE (USER 2026-11-17: 'there should be a balance. Last night, the infantry was advanced ahead of the tanks,
            # they just were using a flank and the tanks didn't account for that. Also, if it just is armor advancing and the infantry is really
            # lagging behind and not getting up to them in a reasonable fashion, they should just take the push themselves'. FACTS [V round 2]:
            # TANKFM goals '20 m behind its moving team' 9.9 per minute; tank path 145 m/min, net 64 m/min; a tank looks only at the ONE squad it
            # is paired with (within TANK_PAIR_M of it)). Two rules [D]:
            #   FLANK - another squad attacking the same point is TANK_FLANK_AHEAD_M or more nearer to it than the tank's own team: the tank moves
            #           up its own axis until it is level with THAT squad (TANK_BACK_M behind its distance), not behind its own team;
            #   SOLO  - the tank's team has not come TANK_LAG_GAIN_M nearer to the point in TANK_LAG_S while the tank is up with it (not more than
            #           TANK_LAG_NEAR_M farther from the point): the tank takes the point as its own goal for TANK_SOLO_S (the v59z84 push rule
            #           lets a squad follow a tank onto a point), then pairs again.
            dcp = dd; dvp = math.hypot(v["x"] - cpx[0], v["z"] - cpx[1]); lg = self.__dict__.setdefault("_lag", {}); so = self.__dict__.setdefault("_solo", {})
            L = lg.get(v["root"])
            if L is None or L[0] != key or dcp < L[2] - TANK_LAG_GAIN_M: L = lg[v["root"]] = (key, now, dcp)
            try: ours = cm.cps.owned_by(S["cp"]) == t
            except Exception: ours = False
            if not td_ and now >= so.get(v["root"], 0.0) and now - L[1] > TANK_LAG_S and dvp <= dcp + TANK_LAG_NEAR_M and not ours and cpx is not c:
                so[v["root"]] = now + TANK_SOLO_S; lg.pop(v["root"], None); self.ctx.inc("tankfm_solo")
                if self.ctx.rn("tankfm_solo") <= 40: self.ctx.log(f"TANKFM {v.get('name')} (bot{drv}) pushes on ALONE to {S['cp']} for {TANK_SOLO_S:.0f} s: sq{sid} came less than {TANK_LAG_GAIN_M:.0f} m nearer in {TANK_LAG_S:.0f} s ({dcp:.0f} m out, the tank {dvp:.0f} m)")
            vs_o = crew.vstate(v); og_ = vs_o.get("cmd_goal")
            if og_ is not None and (crew.order_live(vs_o, now) if hasattr(crew, "order_live") else (vs_o.get("cmd_goal_src") in ("cmd", "player") and now - og_[2] < TANK_ORDER_KEEP_S)):   # v59z141: the order's own life (crew.order_life)
                self.ctx.inc("tankfm_skip_order"); continue   # v59z120: an armour order / a player order is not overwritten by the pairing (cmdsupport)
            if now < so.get(v["root"], 0.0):
                vs = crew.vstate(v); old = self.__dict__.setdefault("_tg", {}).get(v["root"]); lg.pop(v["root"], None)
                if ours: so.pop(v["root"], None)
                elif old is None or math.hypot(old[0] - cpx[0], old[1] - cpx[1]) > 10.0 or now - old[2] > 20.0:
                    vs["cmd_goal"] = (cpx[0], cpx[1], now); vs["cmd_goal_src"] = "tanksolo"; self._tg[v["root"]] = (cpx[0], cpx[1], now); self.ctx.inc("tankfm_solo_goal")
                continue
            fl_ = None
            for s2 in (cm.sq.get(t) or {}).values():
                if s2.get("id") == sid or not s2.get("task") or s2["task"][0] != "attack" or s2["task"][1] != S["cp"]: continue
                r2 = cm._ref(s2)
                if r2 is None: continue
                d2 = math.hypot(r2[0] - cpx[0], r2[1] - cpx[1])
                if fl_ is None or d2 < fl_[0]: fl_ = (d2, s2.get("id"))
            flank = fl_ is not None and fl_[0] < dcp - TANK_FLANK_AHEAD_M and not lead and not td_
            if flank: back = -(dcp - fl_[0] - TANK_BACK_M); self.ctx.inc("tankfm_flank")
            g = (c[0] - ux * back - uz * side, c[1] - uz * back + ux * side)
            if not self._open(g[0], g[1]): g = (c[0] - ux * back, c[1] - uz * back)
            vs = crew.vstate(v); old = self.__dict__.setdefault("_tg", {}).get(v["root"])
            if FMNOBACK_ON and cpx is not c and math.hypot(g[0] - cpx[0], g[1] - cpx[1]) > dvp + TANK_BEHIND_OK_M:   # s8t490 FMNOBACK
                if vs.get("cmd_goal_src") == "tankfm": vs.pop("cmd_goal", None)
                self._tg.pop(v["root"], None); self.ctx.inc("tankfm_noback"); continue
            if hasattr(crew, "goal_bad") and crew.goal_bad(vs, g, now):   # v59z51: the planner found that spot unreachable -> the team's own position, then halfway
                alt = [q for q in ((c[0], c[1]), ((c[0] + v["x"]) / 2.0, (c[1] + v["z"]) / 2.0)) if self._open(q[0], q[1]) and not crew.goal_bad(vs, q, now)]
                self.ctx.inc("tankfm_goal_bad")
                if not alt: continue
                g = alt[0]
            # v59z120 (FACT [V log, same round]: PanzerII bot4 300 m from sq1 got 7 support spots in 40 s as sq1 walked west ('20 m behind its
            # moving team' (606,353) -> (599,343) -> (587,345) -> (485,394) -> (450,410) -> (424,424) -> (382,442)); each new spot was a new route plan,
            # the route across the river changed sides - the tank drove 50 m north, then 90 m south (VDRV 00:03:09-00:04:04): a spot is rewritten
            # when it moved more than TANK_GOAL_MOVE_K of the tank's distance to it (at least 10 m, as before) or after 20 s [D]
            gmv_ = max(10.0, TANK_GOAL_MOVE_K * math.hypot(g[0] - v["x"], g[1] - v["z"]))
            if td_ and old is not None and len(old) > 3 and now - old[3] < TD_SPOT_S and math.hypot(old[0] - g[0], old[1] - g[1]) < TD_SPOT_MOVE_M:   # v59z214: the spot stays (its order is only kept fresh)
                self.ctx.inc("tankfm_td_keep")
                if now - old[2] > 15.0 and vs.get("cmd_goal") is not None and vs.get("cmd_goal_src") == "tankfm": vs["cmd_goal"] = (old[0], old[1], now); self._tg[v["root"]] = (old[0], old[1], now, old[3])
                continue
            if old is None or math.hypot(old[0] - g[0], old[1] - g[1]) > gmv_ or now - old[2] > 20.0:   # sim: crew pops a reached goal - remember our own
                vs["cmd_goal"] = (g[0], g[1], now); vs["cmd_goal_src"] = "tankfm"; self._tg[v["root"]] = (g[0], g[1], now, now); self.ctx.inc("tankfm_goal"); self.ctx.inc("tankfm_lead" if lead else "tankfm_follow")
                if self.ctx.stats.get("tankfm_log", 0) < 160 and (old is None or math.hypot(old[0] - g[0], old[1] - g[1]) > 10.0):
                    self.ctx.inc("tankfm_log")
                    self.ctx.log(f"TANKFM {v.get('name')} (bot{drv}) supports sq{sid}: to ({g[0]:.0f},{g[1]:.0f}), " + (f"LEADS {TANK_LEAD_M:.0f} m ahead of its pinned moving team ({S.get('to_run', 0)} bound timeouts in a row)" if lead else f"LEVEL with sq{fl_[1]} on the flank ({fl_[0]:.0f} m from the point; its own team {dcp:.0f} m)" if flank else f"{TD_BACK_M if td_ else TANK_BACK_M:.0f} m behind its moving team")
                                 + (f", side {side:+.0f} m ({len(mates)} tanks on this squad)" if side else "") + f", {math.hypot(c[0] - v['x'], c[1] - v['z']):.0f} m away")
