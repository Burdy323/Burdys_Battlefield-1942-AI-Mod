"""s8t337 STUCK LEDGER WITH SELF-CHECKED REMEDIES (USER 2026-12-04: 'I will be releasing this mod, so I want the mod to be able to audit and fix issues on its own
without having to come to you for tests'). The map build's trap audit (tools/trapaudit.py) finds the stuck spots the collision meshes show; this finds the
rest from the bots' own play, on any map, and tries a fix per spot that it keeps only when the numbers say it helped.
WHY. FACTS [V s8t334-s8t336 Foy rounds + sims; HANDOFF s8t320-s8t336]: every stuck fix so far started with a developer reading STUCKMAP / STUCKPOS lines; some
causes the meshes cannot show (a vehicle parked in the way, collision the game has and the meshes lack, men crowding one door), and the brain's own learning
(learned walls, link shut-offs) is never checked against the result.
RULE [D]:
  - RECORD: each stuck event (move.py: a 1.5 s window with throttle and < 0.3 m progress) adds STUCK_EV_S to its 2 m spot, with what the brain knows there
    (trap cell / small-object cell / blocked cell / building-map node / swimming / vehicle near / soldier near / open) and the walk it was on (state, gun, kit).
    Every Mover step adds the time since the man's last step to his spot (review: gun / kit / rescue walks are not in ctx.plan, their stucks are booked all
    the same): rate = stuck s / present s over the same men, so a busy spot is not taken for a trap.
  - PROBLEM: a spot with >= PROBLEM_S stuck seconds (old rounds weigh DECAY less each round), a rate >= PROBLEM_RATE and stucks in >= PROBLEM_ROUNDS rounds.
  - REMEDY LADDER, one rung at a time (at most MAX_TRIALS spots on trial): trap_off (the spot holds trap-audit cells / links: switch them off), avoid (its 1 m
    cells cost AVOID_PEN more to walk - nav._pen_cell, point fields rebuilt: routes go round), gun_off / kit_off (half or more of its stucks were on the walk
    to one gun / one map kit spawner: nobody is sent there - last, as the gun / kit is lost to the bots).
  - VERIFY: a trial runs TRIAL_ROUNDS rounds (counted only in brains that ran with it) and TRIAL_PRESENT_S of presence (or TRIAL_MAX_ROUNDS); it is KEPT when
    the spot's stuck rate fell to KEEP_RATIO of the rate before or less (or nobody got stuck), else REVERTED and the next rung is tried later.
  - REPORT: Maps/<key>/audit_report.txt (top spots, causes, remedies kept / reverted) for players and the developer; SELFAUDIT log lines.
  Files: Maps/<key>/stuck_audit.json (atomic writes at every round end and at the stop; read by brainlib/navrules ('trap_off') and trapuse).
  Switches: stuckaudit (record + report), selffix (remedies; 0 = record only)."""
import json, os, math, time

VER = 1
SPOT_M = 2.0
STUCK_EV_S = 1.5        # move.py progress window (now - pr[0] > 1.5)
WAIT_R = 8.0            # s8t500 _drop_waits
DECAY = 0.85            # [D] old totals per finished round
PROBLEM_S = 60.0        # [D]
PROBLEM_RATE = 0.10     # [D]
PROBLEM_ROUNDS = 2      # [D]
TRIAL_ROUNDS, TRIAL_PRESENT_S, TRIAL_MAX_ROUNDS = 3, 120.0, 8   # [D]
KEEP_RATIO = 0.5        # [D] 'the rate halves'
MAX_TRIALS = 12         # [D]
AVOID_PEN = 40          # [D] nav.extra_pen units (10 = 1 m of walking)
SPOT_KEEP = 3000        # [D] spots kept in the file (most stuck first)
NEAR_SOLDIER_M, NEAR_VEH_M = 1.2, 4.0
TOP_N = 6
RUNGS = ("trap_off", "avoid3d", "avoid", "gun_off", "kit_off")   # review: the gentle remedies first; s8t509: avoid3d
# s8t509 AREAJUDGE (check of all self-auditors). FACTS [V stuck_audit.json of 35 maps, brain logs w541-w550]: (1) a remedy was judged on its own 2 m square: 29 of 34 'kept' verdicts rest on under 120 s of presence, trap_off at Amiens (1190,966) was kept on 0 s in
# 8 rounds while the square beside it stayed stuck 38 % of the time - it had closed the way out of a spawn place; a kept remedy was never looked at again. (2) A spot for which no remedy fits (men in blocked cells) or whose last one was reverted was not
# reported: 22 such spots, 2 reported. (3) 'avoid' acts on the walking map only, 15 of the 25 worst spots lie on the building map (houses, trenches): no remedy at all. RULES [D] (switch areajudge): (a) before / after are the stuck shares of the spot and
# the squares round it (as / ap: this round's, old rounds decayed); too little presence after TRIAL_MAX_ROUNDS keeps a detour or a closed gun, never a trap_off; (b) a kept remedy whose surroundings are a problem again after KEPT_N rounds is
# taken back; (c) avoid3d: the building map's nodes in the square cost AVOID3_COST times their length more (NavGraph.ncost; a way that has no other way stays open), for spots with BLD_SHARE of their stucks on the building map; 'avoid' not above BLD_ONLY;
# (d) unresolved() names every problem spot with no remedy left.
KEPT_N, AVOID3_COST, BLD_SHARE, BLD_ONLY = 3, 3.0, 0.5, 0.9
try:
    from . import switches as _sw509; AREA_ON = _sw509.flag("areajudge", True)
except Exception: AREA_ON = True
# s8t338 REMEDY BY CAUSE (FACT [V Foy stuck_audit.json after 10 rounds]: the first trial was trap_off at (840,1016), where 1 of 72 stuck events was in a
# trap-audit cell - the spot's stucks were the walk to kit axiskit9 into small-object cells; a trial costs 3+ rounds of the spot): trap_off only where
# TRAP_SHARE or more of the spot's stuck events touched a trap-audit cell; a trial the current rules would not give is dropped at the next start (not
# 'tried' - the spot gets the next rung that fits) [D]
# review: only a trial the old rule gave (no 'rule' 338 in its record) is dropped - a running trap_off hides its own cells from the 'trap cell' cause
# (they are off), so its share can only fall while it runs; a dropped spot gets no new remedy in the brain that dropped it (navrules / trapuse took
# its trap_off at the map load, before the ledger starts) [D]
TRAP_SHARE = 0.3
RULE_VER = 338


def spot_key(x, z): return f"{int(math.floor(x / SPOT_M) * SPOT_M)},{int(math.floor(z / SPOT_M) * SPOT_M)}"
def spot_xy(key):
    a, b = key.split(","); return float(a) + SPOT_M / 2, float(b) + SPOT_M / 2
def _bump(d, k, n=1):
    d[k] = d.get(k, 0) + n
def _top(d, n=TOP_N): return dict(sorted(d.items(), key=lambda e: -e[1])[:n])


class Ledger:
    def __init__(self, ctx, lvl, nav=None, traps=None, mover=None, gunuse=None, kitpick=None, fix=True, log=None):
        self.ctx, self.lvl, self.nav, self.mover, self.gunuse, self.kitpick, self.fix = ctx, lvl, nav, mover, gunuse, kitpick, fix
        self.log = log or (ctx.log if ctx is not None else print); self.path = os.path.join(lvl, "stuck_audit.json")
        try: d = json.load(open(self.path))
        except (OSError, ValueError): d = {}
        if not isinstance(d, dict) or d.get("_ver") != VER: d = {}
        for k_, v_ in (("rounds", 0), ("spots", {}), ("trap_off", {}), ("gun_off", []), ("kit_off", []), ("avoid", {}), ("remedies", {}), ("tried", {}), ("history", [])):
            d.setdefault(k_, v_)
        d["_ver"] = VER   # read back by the next brain (another version = a fresh ledger)
        self.d = d; self.cur = {}; self.meta = {}; self.last = {}; self.regrid_due = False; self.rn = None; self.live = set(); self.t0 = time.time(); self.hold = set()
        self.traps = traps or {}; self.trapc = set()
        for k_ in list((self.traps.get("open") or {})) + list((self.traps.get("jump") or {})):
            if k_ in d["trap_off"]: continue
            try: x_, z_ = (int(v) for v in k_.split(",")); self.trapc.add((x_, z_))
            except ValueError: pass

    # ---------------- start
    def apply(self):
        """at brain start: the remedies on file act in this brain (trap_off already acted through navrules / trapuse while the map loaded)"""
        d = self.d; n_av = 0
        if not self.fix: return
        if self.nav is not None and d["avoid"]:
            ks = []
            for ck in d["avoid"]:
                try: x_, z_ = (int(v) for v in ck.split(","))
                except ValueError: continue
                k = self.nav._k(x_ + 0.5, z_ + 0.5)
                if k is not None: self.nav.extra_pen[k] = max(self.nav.extra_pen.get(k, 0), AVOID_PEN); ks.append(k); n_av += 1
            self._pen_patch(ks)   # (the table is built after this at brain start - nav._build_pen reads extra_pen; the fields are rebuilt at the first tick)
        if self.gunuse is not None and d["gun_off"]:
            self.gunuse.shut_pts = list(getattr(self.gunuse, "shut_pts", None) or []) + [(float(g[0]), float(g[1])) for g in d["gun_off"]]
        if self.kitpick is not None and d["kit_off"]:
            self.kitpick.shut_kits = list(self.kitpick.__dict__.get("shut_kits") or []) + [(float(k[0]), float(k[1]), float(k[2])) for k in d["kit_off"]]
        for e in d.get("avoid3d") or []: self._pen3(e, 1.0)
        drop = [k for k, r in d["remedies"].items() if r.get("state") == "trial" and r.get("rule", 0) < RULE_VER and not self._fits(r.get("rung"), d["spots"].get(k))]   # s8t338 REMEDY BY CAUSE
        self.hold = set(drop)
        for k in drop:
            r = d["remedies"].pop(k); self._undo(k, r)
            for c in (r.get("data") or {}).get("cells") or ():
                try: x_, z_ = (int(v) for v in c.split(",")); self.trapc.add((x_, z_)) if r.get("rung") == "trap_off" else None
                except ValueError: pass
            self.log(f"SELFAUDIT trial {r.get('rung')} at ({k}) dropped: the rules no longer give it ({100 * self._share(d['spots'].get(k), 'trap cell'):.0f} % of its stucks in trap cells, {100 * TRAP_SHARE:.0f} % needed) - not counted as tried; "
                     f"it acts no more from the next start, no new remedy there in this brain")
            if self.ctx is not None: self.ctx.inc("selfaudit_drop")
        if drop: self._save()
        self.live = {k for k, r in d["remedies"].items() if r.get("state") == "trial"}
        st = {}
        for r in d["remedies"].values(): _bump(st, f"{r['rung']} {r.get('state')}")
        self.log(f"SELFAUDIT start: {d['rounds']} rounds counted, {len(d['spots'])} stuck spots known, remedies {st or 'none'}; avoid cells {n_av}, guns off {len(d['gun_off'])}, "
                 f"kits off {len(d['kit_off'])}, trap cells off {len(d['trap_off'])}; trials running in this brain {len(self.live)}")

    # ---------------- record
    def tick(self, now):
        """main loop: the point fields are rebuilt once after an avoid change (at brain start: here, after nav.clean_start, which drops a running rebuild)"""
        if self.regrid_due and self.nav is not None and hasattr(self.nav, "regrid"):
            self.regrid_due = False
            try: self.nav.regrid(why="self-audit avoid cells", log=self.log)
            except Exception as e: self.log(f"SELFAUDIT regrid failed {e!r}")

    def seen(self, i, b, now):
        """every Mover step of a man on foot (move.py): the time since his last step (at most 1 s) is presence at his 2 m spot"""
        if getattr(self.ctx, "frozen", False): self.last.pop(i, None); return   # s8t338 (rules at brainlib/freeze.py): a pause / the quit is no presence
        t = self.last.get(i); self.last[i] = now
        if t is None: return
        dt = now - t; x = b.get("x")
        if dt <= 0.0 or dt > 1.0 or x is None: return
        k = spot_key(x, b["z"]); e = self.cur.get(k)
        if e is None: e = self.cur[k] = [0.0, 0.0, 0]
        e[1] += dt

    def _pen_patch(self, ks):
        """review: the wall-penalty table takes extra_pen only through nav._pen_cell - those cells are patched in place (never the table dropped: breach.py's
        wire costs live in it, threat.py shares the move masks, a rebuild costs seconds in the main loop); the point fields are rebuilt at the next tick"""
        nv = self.nav
        if nv is None: return
        pen = nv.__dict__.get("_pen")
        if pen is not None:
            if not isinstance(pen, bytearray): pen = nv._pen = bytearray(pen)
            for q in ks:
                if 0 <= q < len(pen): pen[q] = nv._pen_cell(q)
        self.regrid_due = True

    def cause(self, i, b):
        x, z = b["x"], b["z"]; out = []; cx, cz = int(math.floor(x)), int(math.floor(z))
        if self.trapc and any((cx + a, cz + c) in self.trapc for a in (-1, 0, 1) for c in (-1, 0, 1)): out.append("trap cell")
        mv = self.mover
        if mv is not None and getattr(mv, "obst", None) and (cx, cz) in mv.obst: out.append("small object")
        nv = self.nav
        if nv is not None:
            k = nv._k(x, z)
            if k is not None and nv.grid[k]: out.append("blocked cell")
            try:
                if nv.swimming(x, z, b.get("y")): out.append("swimming")
            except Exception: pass
        try:
            if mv is not None and getattr(mv, "bldnode", None) is not None and mv.bldnode(b): out.append("building node")
        except Exception: pass
        for j, o in (getattr(self.ctx, "bots", {}) or {}).items():
            if j == i or o.get("x") is None: continue
            d_ = math.hypot(o["x"] - x, o["z"] - z)
            if o.get("kind") == 1 and d_ <= NEAR_VEH_M and "vehicle near" not in out: out.append("vehicle near")
            elif o.get("kind") == 2 and d_ <= NEAR_SOLDIER_M and o.get("dying") in (0, None) and "soldier near" not in out: out.append("soldier near")
        return out or ["open"]

    def waited(self, b):
        """s8t500 RIDEWAIT (audit.py): a man waits here for a ride on purpose"""
        k = spot_key(b["x"], b["z"]); w = self.__dict__.setdefault("waits", {}); w[k] = w.get(k, 0) + 1

    def _drop_waits(self):
        """round end: cells to avoid and stuck records within WAIT_R of a place where men waited for a ride and nobody was stuck this round are dropped (they came from the waiting itself)"""
        w = [spot_xy(k) for k in self.__dict__.pop("waits", {})]; d = self.d; out = []
        if not w: return out
        near = lambda k: any(math.hypot(spot_xy(k)[0] - x, spot_xy(k)[1] - z) <= WAIT_R for x, z in w) and not (self.cur.get(k) or [0.0])[0]
        for k, rm in list(d["remedies"].items()):
            if rm.get("rung") == "avoid" and near(k): self._undo(k, rm); del d["remedies"][k]; out.append(k)
        for k in [k for k in d["spots"] if near(k)]: del d["spots"][k]
        if self.ctx is not None and out: self.ctx.inc("selfaudit_waitdrop", len(out))
        return [f"DROPPED avoid at {len(out)} places where men wait for a ride: {' '.join('(' + k + ')' for k in out[:6])}"] if out else []

    def stuck(self, i, b, pl, now):
        """one stuck event of bot i (move.py)"""
        if getattr(self.ctx, "frozen", False): return   # s8t338 (move.py books none while frozen - kept here for any other caller)
        k = spot_key(b["x"], b["z"]); e = self.cur.get(k)
        if e is None: e = self.cur[k] = [0.0, 0.0, 0]
        e[0] += STUCK_EV_S; e[2] += 1
        m = self.meta.setdefault(k, {"c": {}, "st": {}, "g": {}, "k": {}})
        for c in self.cause(i, b): _bump(m["c"], c)
        if b.get("y") is not None: m["y"] = round(b["y"], 1)
        st = (pl or {}).get("state") or "none"; _bump(m["st"], st)
        gw = (getattr(self.gunuse, "walk", None) or {}).get(i) if self.gunuse is not None else None
        if gw and isinstance(gw.get("inf"), dict):
            p_ = gw["inf"].get("pos") or [None, None, None]
            if p_[0] is not None: _bump(m["g"], f"{p_[0]:.1f},{p_[2]:.1f}")
        if st == "KITGO" and pl.get("x") is not None: _bump(m["k"], f"{pl['x']:.1f},{pl.get('y') or 0.0:.1f},{pl['z']:.1f}")
        if self.ctx is not None: self.ctx.inc("selfaudit_stuck")

    # ---------------- round end
    def round_end(self, now, why="round"):
        """merge this round, judge trials, start new ones, write the file + the report (the round's records are dropped whatever happens - review)"""
        try: return self._round_end(now, why)
        finally: self.cur, self.meta = {}, {}

    def _round_end(self, now, why):
        d = self.d; sp = d["spots"]; cur, meta = self.cur, self.meta
        tot_s = sum(e[0] for e in cur.values()); tot_p = sum(e[1] for e in cur.values())
        if tot_p < 30.0 and tot_s <= 0: self.cur, self.meta = {}, {}; return None   # nothing played (a stop right after a start)
        self.last_round = (tot_s, tot_p)   # s8t339: brainlib/swtrial.py reads the round's totals
        d["rounds"] += 1; R = d["rounds"]
        for v in sp.values(): v["s"] *= DECAY; v["p"] *= DECAY; v["n"] *= DECAY
        for k, e in cur.items():
            v = sp.get(k)
            if v is None:
                if e[0] <= 0 and k not in d["remedies"]: continue
                v = sp[k] = {"s": 0.0, "p": 0.0, "n": 0.0, "r": 0, "last": 0, "c": {}, "st": {}, "g": {}, "k": {}}
            v["s"] += e[0]; v["p"] += e[1]; v["n"] += e[2]
            if e[0] > 0: v["r"] += 1; v["last"] = R
            m = meta.get(k)
            if m:
                for f in ("c", "st", "g", "k"):
                    for a, n in m[f].items(): _bump(v[f], a, n)
                    v[f] = _top(v[f])
                if m.get("y") is not None: v["y"] = m["y"]
        if AREA_ON:
            for k, v in sp.items():
                if v["s"] >= 0.5 * PROBLEM_S or k in d["remedies"] or v.get("ap"): S, P = self._area(k); v["as"] = round(DECAY * v.get("as", 0.0) + S, 1); v["ap"] = round(DECAY * v.get("ap", 0.0) + P, 1)
        if len(sp) > SPOT_KEEP:
            keep = set(sorted(sp, key=lambda k_: -sp[k_]["s"])[:SPOT_KEEP]) | set(d["remedies"])
            for k_ in list(sp):
                if k_ not in keep: del sp[k_]
        lines = []
        lines += self._drop_waits()
        if self.fix: lines += self._trials(R) + self._new(R)
        hist = d["history"]; hist.append([R, round(tot_s), round(tot_p), time.strftime("%Y-%m-%d %H:%M")]); d["history"] = hist[-60:]
        self._save(); self._report(tot_s, tot_p)
        top = sorted(cur.items(), key=lambda e: -e[1][0])[:6]
        self.log(f"SELFAUDIT {why} end ({R} rounds counted): stuck {tot_s:.0f} bot-s of {tot_p:.0f} on foot ({100.0 * tot_s / max(tot_p, 1.0):.1f} %); top "
                 + " ".join(f"({k}) {e[0]:.0f}s/{e[1]:.0f}s" for k, e in top if e[0] > 0) + (" | " + "; ".join(lines) if lines else ""))
        self.cur, self.meta = {}, {}
        return lines

    def _area(self, k):
        """s8t509 AREAJUDGE: this round's (stuck s, present s) of spot k and the eight squares round it"""
        a, b = (int(q) for q in k.split(",")); m = int(SPOT_M); E = [self.cur.get(f"{a + i},{b + j}") for i in (-m, 0, m) for j in (-m, 0, m)]
        return sum(e[0] for e in E if e), sum(e[1] for e in E if e)
    def _pen3(self, e, sign):
        """avoid3d entry e = [x, z, y, spot]: the building-map nodes of its square dearer (sign 1) or as before (-1)"""
        G = getattr(getattr(self.ctx, "nav3d", None) or self.__dict__.get("nav3d"), "pg", None)
        if G is None or not hasattr(G, "ncost"): return 0
        n = 0; r = int(math.ceil(SPOT_M / 2 / G.g)); i0, j0 = round(e[0] / G.g), round(e[1] / G.g)
        for i in range(i0 - r, i0 + r + 1):
            for j in range(j0 - r, j0 + r + 1):
                for q in G.cell.get((i, j), ()):
                    if e[2] is None or abs(G.p(q)[1] - (e[2] - 1.0)) <= 1.5: G.ncost[q] += sign * AVOID3_COST; n += 1
        if n and sign: G.__dict__["_ec"] = None; self.ctx.inc("selfaudit_avoid3d")   # the kept link costs
        return n
    def _problem(self, k, v, R): return v["s"] >= PROBLEM_S and self._rate(v["s"], v["p"]) >= PROBLEM_RATE and v["r"] >= PROBLEM_ROUNDS and v["last"] == R
    def _next(self, k, v):
        """-> (the next remedy to try at spot k, its data), (None, None) = none left"""
        tried = set(self.d["tried"].get(k, ()))
        for rg in RUNGS:
            data = None if rg in tried else self._make(rg, k, v)
            if data is not None: return rg, data
        return None, None
    def _rate(self, s, p): return s / max(p, s, 1e-6) if (s > 0 or p > 0) else 0.0
    def unresolved(self):
        """s8t339 (brainlib/bundle.py): spots still a problem after two or more remedies were tried and reverted"""
        d = self.d; sp = d["spots"]; R = d["rounds"]; out = []
        if AREA_ON:
            for k, v in sorted(sp.items(), key=lambda e: -e[1]["s"]):
                if k in d["remedies"] or k in self.hold or not self._problem(k, v, R) or self._next(k, v)[0] is not None: continue
                tr = d["tried"].get(k); out.append(f"stuck spot ({k}): {', '.join(tr) + ' tried and reverted' if tr else 'no remedy fits'}, stuck {100 * self._rate(v['s'], v['p']):.0f} % of the time there, {v['s']:.0f} s, causes {', '.join(list(v['c'])[:3])}, walks {', '.join(list(v['st'])[:2])}")
            return out[:12]
        for k, tr in d["tried"].items():
            v = sp.get(k)
            if v and k not in d["remedies"] and v.get("last") == R and len(tr) >= 2 and self._rate(v["s"], v["p"]) >= PROBLEM_RATE:
                out.append(f"stuck spot ({k}): {', '.join(tr)} tried and reverted, stuck {100 * self._rate(v['s'], v['p']):.0f} % of the time there")
        return out
    @staticmethod
    def _share(v, cause):
        """s8t338: share of spot v's stuck events with this cause (every event books one walk state and its causes)"""
        if not v: return 0.0
        n = sum((v.get("st") or {}).values())
        return (v.get("c") or {}).get(cause, 0) / n if n > 0 else 0.0
    def _fits(self, rung, v):
        """s8t338 REMEDY BY CAUSE: does the cause rule let this rung act on spot v (the data rules stay in _make)"""
        if rung == "trap_off": return self._share(v, "trap cell") >= TRAP_SHARE
        if rung == "avoid3d": return AREA_ON and self._share(v, "building node") >= BLD_SHARE
        if rung == "avoid" and AREA_ON: return self._share(v, "building node") < BLD_ONLY
        return True

    def _trials(self, R):
        d = self.d; out = []
        for k, rm in list(d["remedies"].items()):
            if AREA_ON and rm.get("state") == "kept":   # (b)
                S, P = self._area(k); rm["ks"] = round(DECAY * rm.get("ks", 0.0) + S, 1); rm["kp"] = round(DECAY * rm.get("kp", 0.0) + P, 1); rm["kn"] = rm.get("kn", 0) + 1; q = self._rate(rm["ks"], rm["kp"])
                if rm["kn"] >= KEPT_N and rm["ks"] >= PROBLEM_S and q >= PROBLEM_RATE and q > KEEP_RATIO * rm.get("b3", rm["base"]):
                    self._undo(k, rm); d["tried"].setdefault(k, []).append(rm["rung"]); del d["remedies"][k]; self.ctx is None or self.ctx.inc("selfaudit_takenback")
                    out.append(f"TAKEN BACK {rm['rung']} at ({k}): kept in round {rm.get('r1')}, the place and what is round it are stuck {100 * q:.0f} % of the time again")
                continue
            if rm.get("state") != "trial": continue
            if k not in self.live and rm["rung"] not in ("avoid", "avoid3d", "gun_off", "kit_off"): continue   # trap_off acts only from the next brain start
            e = self.cur.get(k) or [0.0, 0.0, 0]; a3 = AREA_ON and "b3" in rm; e = self._area(k) if a3 else e; rm["ts"] += e[0]; rm["tp"] += e[1]; rm["tr"] += 1
            if rm["tr"] < TRIAL_ROUNDS or (rm["tp"] < TRIAL_PRESENT_S and rm["tr"] < TRIAL_MAX_ROUNDS): continue   # (little traffic after TRIAL_MAX_ROUNDS = the walks went elsewhere: kept)
            after = self._rate(rm["ts"], rm["tp"])
            if a3: good = after <= KEEP_RATIO * rm["b3"] and (rm["tp"] >= TRIAL_PRESENT_S or rm["rung"] != "trap_off")
            else: good = rm["ts"] <= 0 or after <= KEEP_RATIO * rm["base"]
            if good:
                rm["state"] = "kept"; rm["after"] = round(after, 3); rm["r1"] = R; out.append(f"KEPT {rm['rung']} at ({k}): stuck rate {100 * rm['b3' if a3 else 'base']:.0f} % -> {100 * after:.0f} %")
                if self.ctx is not None: self.ctx.inc("selfaudit_kept")
            else:
                self._undo(k, rm); d["tried"].setdefault(k, []).append(rm["rung"]); del d["remedies"][k]
                out.append(f"REVERTED {rm['rung']} at ({k}): stuck rate {100 * rm['b3' if a3 else 'base']:.0f} % -> {100 * after:.0f} % (not halved)")
                if self.ctx is not None: self.ctx.inc("selfaudit_reverted")
        return out

    def _new(self, R):
        d = self.d; sp = d["spots"]; out = []
        active = sum(1 for r in d["remedies"].values() if r.get("state") == "trial")
        cand = [k for k, v in sp.items() if k not in d["remedies"] and k not in self.hold and v["s"] >= PROBLEM_S and self._rate(v["s"], v["p"]) >= PROBLEM_RATE and v["r"] >= PROBLEM_ROUNDS and v["last"] == R]
        for k in sorted(cand, key=lambda k_: -sp[k_]["s"]):
            if active >= MAX_TRIALS: break
            v = sp[k]; rung, data = self._next(k, v)
            if rung is None: continue
            rm = {"rung": rung, "state": "trial", "r0": R, "base": round(self._rate(v["s"], v["p"]), 3), "ts": 0.0, "tp": 0.0, "tr": 0, "data": data, "rule": RULE_VER}
            if AREA_ON and v.get("ap"): rm["b3"] = round(self._rate(v["as"], v["ap"]), 3)
            d["remedies"][k] = rm; self._do(k, rm); active += 1
            out.append(f"TRIAL {rung} at ({k}): stuck {v['s']:.0f} s / {v['p']:.0f} s on foot ({100 * rm['base']:.0f} %), causes {', '.join(list(v['c'])[:3])}")
            if self.ctx is not None: self.ctx.inc("selfaudit_trial")
        return out

    def _make(self, rung, k, v):
        """the remedy's data for spot k, or None when the rung does not apply there"""
        x, z = spot_xy(k); cells = [f"{int(math.floor(x)) + a},{int(math.floor(z)) + c}" for a in (-1, 0) for c in (-1, 0)]
        if not self._fits(rung, v): return None   # s8t338 REMEDY BY CAUSE
        if rung == "trap_off":   # (cells / links another spot's trial holds are left to it - review)
            off = self.d["trap_off"]
            tc = [f"{cx},{cz}" for cx, cz in self.trapc if abs(cx + 0.5 - x) <= 2.0 and abs(cz + 0.5 - z) <= 2.0 and f"{cx},{cz}" not in off]
            tl = [str(l[4]) for l in (self.traps.get("links") or []) if len(l) > 4 and (math.hypot(float(l[0]) - x, float(l[1]) - z) <= 2.5) and str(l[4]) not in off]
            return {"cells": tc, "links": tl} if (tc or tl) else None
        if rung in ("gun_off", "kit_off"):
            f = v["g"] if rung == "gun_off" else v["k"]
            if not f: return None
            a, n = max(f.items(), key=lambda e: e[1])
            if n < 0.5 * max(v["n"], 1.0): return None
            pos = [float(q) for q in a.split(",")]
            if rung == "kit_off" and not any(len(r) > 4 and abs(float(r[2]) - pos[0]) <= 1.5 and abs(float(r[4]) - pos[2]) <= 1.5 for r in (self.traps.get("kits") or [])):
                return None   # review: a map kit spawner only (traps.json kits) - a dropped kit is gone soon, its place would stay off
            return {"pos": pos}
        if rung == "avoid3d":
            e = [x, z, v.get("y")]; G = getattr(getattr(self.ctx, "nav3d", None), "pg", None); n = 0 if G is None or v.get("y") is None else self._pen3(e, 0.0)
            return {"pos": e} if n else None
        if rung == "avoid":
            if self.nav is None: return None
            ok = [c for c in cells if (lambda k_: k_ is not None and not self.nav.grid[k_])(self.nav._k(float(c.split(",")[0]) + 0.5, float(c.split(",")[1]) + 0.5))]
            return {"cells": ok} if ok else None
        return None

    def _do(self, k, rm):
        d = self.d; data = rm["data"]; r = rm["rung"]
        if r == "trap_off":
            for c in data.get("cells") or (): d["trap_off"][c] = k
            for l in data.get("links") or (): d["trap_off"][l] = k
        elif r == "gun_off":
            d["gun_off"].append(data["pos"][:2] + [k])
            if self.gunuse is not None: self.gunuse.shut_pts = list(getattr(self.gunuse, "shut_pts", None) or []) + [tuple(data["pos"][:2])]
        elif r == "kit_off":
            p = data["pos"]; d["kit_off"].append(p[:3] + [k])
            if self.kitpick is not None: self.kitpick.shut_kits = list(self.kitpick.__dict__.get("shut_kits") or []) + [tuple(p[:3])]
        elif r == "avoid3d": d.setdefault("avoid3d", []).append(data["pos"][:3] + [k]); self._pen3(data["pos"], 1.0)
        elif r == "avoid":
            ks = []
            for c in data.get("cells") or ():
                d["avoid"][c] = k
                if self.nav is not None:
                    q = self.nav._k(float(c.split(",")[0]) + 0.5, float(c.split(",")[1]) + 0.5)
                    if q is not None: self.nav.extra_pen[q] = max(self.nav.extra_pen.get(q, 0), AVOID_PEN); ks.append(q)
            self._pen_patch(ks)

    def _undo(self, k, rm):
        d = self.d; r = rm["rung"]
        if r == "trap_off": d["trap_off"] = {c: s for c, s in d["trap_off"].items() if s != k}
        elif r == "gun_off":
            d["gun_off"] = [g for g in d["gun_off"] if g[-1] != k]
            if self.gunuse is not None:
                p = tuple(rm["data"]["pos"][:2]); self.gunuse.shut_pts = [q for q in (getattr(self.gunuse, "shut_pts", None) or []) if tuple(q) != p]
        elif r == "kit_off":
            d["kit_off"] = [g for g in d["kit_off"] if g[-1] != k]
            if self.kitpick is not None:
                p = tuple(rm["data"]["pos"][:3]); self.kitpick.shut_kits = [q for q in (self.kitpick.__dict__.get("shut_kits") or []) if tuple(q) != p]
        elif r == "avoid3d":
            for e in [e for e in d.get("avoid3d") or [] if e[-1] == k]: self._pen3(e, -1.0); d["avoid3d"].remove(e)
        elif r == "avoid":
            gone = [c for c, s in d["avoid"].items() if s == k]; d["avoid"] = {c: s for c, s in d["avoid"].items() if s != k}
            if self.nav is not None:
                ks = []
                for c in gone:
                    q = self.nav._k(float(c.split(",")[0]) + 0.5, float(c.split(",")[1]) + 0.5)
                    if q is not None and self.nav.extra_pen.get(q) == AVOID_PEN: self.nav.extra_pen.pop(q, None); ks.append(q)
                self._pen_patch(ks)

    # ---------------- files
    def _save(self):
        try:
            tmp = self.path + ".tmp"; json.dump(self.d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.path)
        except OSError as e: self.log(f"SELFAUDIT stuck_audit.json not written {e!r}")

    def _report(self, tot_s, tot_p):
        d = self.d; sp = d["spots"]; L = []
        L.append(f"BF42AI self-audit report - {os.path.basename(self.lvl)} - {time.strftime('%Y-%m-%d %H:%M')}")
        L.append("Written by the brain at every round end (brainlib/stuckaudit.py). Spot = a 2 m square (x,z of its corner). Stuck time = time a brain-led soldier")
        L.append("pushed on without moving; on foot = time the brain walked soldiers through that square. Older rounds count %.0f %% less each round." % (100 * (1 - DECAY)))
        L.append("")
        t = self.traps
        if t:
            st = t.get("stats") or {}
            L.append(f"Map build trap audit (traps.json): {len(t.get('open') or {})} cells opened, {len(t.get('jump') or {})} jump cells, {len(t.get('links') or [])} jump links; "
                     + ", ".join(f"{k} {v}" for k, v in sorted(st.items())))
            for r in (t.get("guns") or []):
                if len(r) > 7 and r[7] == "shut": L.append(f"  gun {r[0]} at ({r[2]:.0f},{r[3]:.0f}) no body way found: {r[8]} (skipped only with switch trapshut 1)")
            for r in (t.get("kits") or []):
                if len(r) > 5 and r[5] == "shut": L.append(f"  kit {r[0]} at ({r[2]:.0f},{r[4]:.0f}) no body room found: {r[6]} (skipped only with switch trapshut 1)")
        else: L.append("Map build trap audit: no traps.json yet (written by the map build, generator 22).")
        L.append("")
        L.append(f"Stuck ledger: {d['rounds']} rounds counted, {len(sp)} spots with stucks. Last round: stuck {tot_s:.0f} bot-s of {tot_p:.0f} bot-s on foot ({100.0 * tot_s / max(tot_p, 1.0):.1f} %).")
        L.append("Rounds (number, stuck bot-s, on-foot bot-s, time): " + ", ".join(f"{h[0]}:{h[1]}/{h[2]}" for h in d["history"][-12:]))
        L.append("")
        L.append("Top stuck spots:")
        for k in sorted(sp, key=lambda k_: -sp[k_]["s"])[:20]:
            v = sp[k]; rm = d["remedies"].get(k); rs = ""
            if rm: rs = f" | remedy {rm['rung']} {rm['state']}" + (f" ({rm['tr']} trial rounds, {100 * rm['base']:.0f} % before)" if rm["state"] == "trial" else f" ({100 * rm['base']:.0f} % -> {100 * rm.get('after', 0):.0f} %)")
            if d["tried"].get(k): rs += f" | tried, did not help: {', '.join(d['tried'][k])}"
            L.append(f"  ({k})  stuck {v['s']:.0f} s / on foot {v['p']:.0f} s = {100 * self._rate(v['s'], v['p']):.0f} %, in {v['r']} rounds | causes "
                     + ", ".join(f"{a} {n}" for a, n in list(v["c"].items())[:4]) + " | walks " + ", ".join(f"{a} {n}" for a, n in list(v["st"].items())[:3]) + rs)
        L.append("")
        kept = [(k, r) for k, r in d["remedies"].items() if r["state"] == "kept"]; tri = [(k, r) for k, r in d["remedies"].items() if r["state"] == "trial"]
        L.append(f"Remedies kept ({len(kept)}): " + ("; ".join(f"{r['rung']} ({k}) {100 * r['base']:.0f}% -> {100 * r.get('after', 0):.0f}%" for k, r in kept) or "none"))
        L.append(f"Remedies on trial ({len(tri)}): " + ("; ".join(f"{r['rung']} ({k}) {r['tr']}/{TRIAL_ROUNDS} rounds" for k, r in tri) or "none"))
        L.append(f"Tried and reverted: " + ("; ".join(f"({k}) {', '.join(v)}" for k, v in d["tried"].items()) or "none"))
        L.append("")
        L.append("Switches (switches.txt): trapaudit (map build step), trapuse (use traps.json), trapshut (skip the guns / kits above), stuckaudit (this ledger + report), selffix (remedies; 0 = record only).")
        L.append("To start the ledger of this map afresh, delete stuck_audit.json in this folder while the game is closed.")
        for fn in (getattr(self.ctx, "audit_sections", None) or []) if self.ctx is not None else []:   # s8t339: the other ledgers' sections (failaudit, vehlearn, limits, breaker, swtrial)
            try: L += [""] + [str(x) for x in (fn() or [])]
            except Exception as e: L += ["", f"(a report section failed: {e!r})"]
        try:
            p = os.path.join(self.lvl, "audit_report.txt"); tmp = p + ".tmp"; open(tmp, "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n"); os.replace(tmp, p)
        except OSError as e: self.log(f"SELFAUDIT audit_report.txt not written {e!r}")
