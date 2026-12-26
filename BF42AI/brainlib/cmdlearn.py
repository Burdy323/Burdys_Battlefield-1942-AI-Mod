"""v59z48 COMMANDER LEARNING (USER s8t91: 'as you do with the bots learning pathfinding ... and learning/getting better each time they play, lets do
that with AI commanders as well - every match they play, both sides learn from what does and does not work. This can constantly evolve for more
interesting rounds.'). Switch cmdlearn. One file per map: Maps/<level>/cmdlearn.json (next to learned_blocks.json), written when the brain stops
(the same place the nav / vehicle learning is saved [V s8t91 log 20:52:29]). Three things are learned, per team (1 / 2) of that map:
  1. DOCTRINE (how the commander weighs its choices): each match each team plays one doctrine = a set of knobs over the commander's numbers
     (attack / defence weight, concentration OVER_PEN, front capacity, defence range / forward distance, siege priority). The pick is UCB1 over the
     match scores so far (untried first): the better a doctrine did, the more often it is played, but the others still come up now and then.
     After EVO_AFTER matches a MUTATED copy of the best doctrine (every knob x 0.8-1.25) joins the pool once every evolved doctrine has been
     played EVO_MIN_N times (at most EVO_MAX; then the worst evolved one is dropped) - so the pool keeps evolving.
     Match score of a team = (its points held avg - the enemy's) / capturable points + (enemy deaths - own deaths) / (all deaths + 1), range -2..2.
  2. ATTACK POINTS: per point - attack episodes (a squad got the attack task), captures during an episode, men lost while attacking, seconds.
     att_mul() scales that point's attack priority 0.6..1.4 from its smoothed capture rate (prior 1 of 2) and its losses per capture.
  3. DEFENCE POSITIONS: per point and 25 m cell of a squad's committed defence / siege position - seconds held, men lost there, points lost while
     held. pos_bonus() adds up to +-POS_W score to a vantage candidate: fewer losses per minute than the point's average -> plus.
Facts used [V code]: commander squads / tasks / dcommit, cps.owner, health.dead, ctx.stats deaths_team1/2, v59z53 live tickets (tickets.py frac). Every number is [D]."""
import json, math, os, random, time

DOCTRINES = {
    "balanced": {},
    "concentrate": {"over_pen": 1.0, "att_w": 1.1, "focus_n": 1.0},
    "spread": {"over_pen": 0.2, "flank_w": 1.1, "focus_n": 3.0},
    "forward": {"def_range": 40.0, "def_dist_w": 0.02, "att_w": 1.15},
    "elastic": {"def_range": 90.0, "def_dist_w": 0.10, "front_cap": 1.0, "def_w": 1.15},
    "pressure": {"uncap_prio": 1.3, "att_w": 1.05},
}
KNOB_DEFAULT = {"att_w": 1.0, "def_w": 1.0, "over_pen": 0.5, "front_cap": 0.5, "def_range": 60.0, "def_dist_w": 0.05, "uncap_prio": 0.9, "flank_w": 0.95, "focus_n": 2.0}
KNOB_RANGE = {"att_w": (0.6, 1.6), "def_w": (0.6, 1.6), "over_pen": (0.0, 1.5), "front_cap": (0.2, 1.5), "def_range": (30.0, 130.0),
              "def_dist_w": (0.0, 0.2), "uncap_prio": (0.3, 1.8), "flank_w": (0.5, 1.3), "focus_n": (1.0, 4.0)}
UCB_C = 0.6                  # exploration weight
MIN_MATCH_S = 120.0          # shorter matches do not count
EVO_AFTER, EVO_MAX, EVO_MIN_N = 6, 4, 3
TICK_S = 5.0
CELL_M = 25.0
POS_W, POS_MIN_S = 10.0, 60.0
ATT_MIN_TRIES, ATT_RATE_W, ATT_COST_W = 2, 0.8, 0.2
# s8t509 ATTLEARN. FACT [V the stored tables of 45 maps / teams]: a 'try' is booked at every new squad order, 18,516 tries against 186 captures -> 262 of 295 attack points stood at the lowest weight 0.6: nothing learned, every
# attack 40 % less wanted than a defence. RULE [D] (switch attlearn): captures per squad-second under the order, against this team's mean over its points on this map; ATT_S0 squad-seconds of the mean are added to each point (little time = near 1.0),
# three times the mean = +ATT_UP, a third = -ATT_UP; soldiers lost per squad-second the same way with ATT_LOSS_W. Fewer than ATT_CAPS_MIN captures on the map = 1.0. A table over ATT_FADE_S squad-seconds counts half (old rounds fade).
ATT_S0, ATT_UP, ATT_LOSS_W, ATT_CAPS_MIN, ATT_FADE_S = 600.0, 0.3, 0.1, 2, 20000.0
try:
    from . import switches as _sw509; ATTLEARN_ON = _sw509.flag("attlearn", True)
except Exception: ATTLEARN_ON = True
HIST_N = 30
def forced(t):
    """s8t497 (tests only): 'cmddoctrine = 1 evo4; 2 elastic' fixes a team's doctrine. FACT [V Alpenfestung 12-21 / 12-22]: 1.8-2.4 enemy dead a minute with evo5 / balanced on the other side, 3.1-4.8 with evo1 / evo4 / elastic: two rounds are comparable only with the same doctrines"""
    from . import switches as _sw497
    try: return next((r[1] for r in _sw497.rows("cmddoctrine") if len(r) == 2 and r[0] == str(t)), None)
    except OSError: return None
GLOBAL_FILE = "cmdlearn_global.json"   # v59z54c (USER s8t106): doctrine results shared by every map (BF42AI folder)
PRIOR_W, PRIOR_MIN_N = 1.0, 2          # [D] the shared mean counts as PRIOR_W matches once it has PRIOR_MIN_N matches


class CmdLearn:
    def __init__(self, ctx, cmd, path, on=True, seed=None):
        self.ctx, self.cmd, self.path, self.on = ctx, cmd, path, on
        self.rng = random.Random(seed if seed is not None else time.time())
        self.d = {"note": "v59z48 brainlib/cmdlearn.py - commander learning per map", "matches": 0, "teams": {}, "history": []}
        try:
            if path and os.path.exists(path):
                d = json.load(open(path))
                if isinstance(d, dict) and isinstance(d.get("teams"), dict): self.d.update(d)
        except (OSError, ValueError) as e: ctx.log(f"CMDLEARN load failed {e!r} - starting fresh")
        # v59z54c SHARED STRATEGY TABLE (USER s8t106: 'Island strategies probably won't transfer over to a map like Tobruk, but it could give
        # insight into overall flanking strategies and the like'): every scored match also goes into BF42AI/cmdlearn_global.json under its
        # SITUATION = '<naval|land>|<att|def|even>' (map with ships or not; the team starts with fewer / more / as many points as the enemy,
        # vehicles.json cp_team) and the wider 'any|<role>' / 'any|any'. A map's untried doctrines are tried best-shared-first, and a doctrine's
        # map mean is blended with the shared mean as PRIOR_W pseudo-matches - the map's own results take over as they come in [D].
        self.gpath = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(path))), GLOBAL_FILE) if path else None
        self.g = {"note": "v59z54c brainlib/cmdlearn.py - doctrine results of every map by situation", "situations": {}}
        try:
            if self.gpath and os.path.exists(self.gpath):
                g_ = json.load(open(self.gpath))
                if isinstance(g_, dict) and isinstance(g_.get("situations"), dict): self.g.update(g_)
        except (OSError, ValueError) as e: ctx.log(f"CMDLEARN shared table load failed {e!r}")
        self.doc = {}; self.t0 = None; self.t_tick = 0.0
        self.ep = {}           # (team, squad id) -> [cp, t0] current attack episode
        self.own_acc = {1: 0.0, 2: 0.0}; self.n_acc = 0
        self.owner = {}        # cp -> last owner seen
        self.dead = set()      # bots counted dead (death edge)
        self.d0 = {1: 0, 2: 0}   # v59z53f: deaths at this match's start (ctx.stats counts the whole brain run)
        if not (self.g.get("situations") or {}) and self.d.get("teams"):   # v59z54c: first run - seed the shared table from this map's results so far
            n_ = 0
            for ts, T0 in (self.d.get("teams") or {}).items():
                for name, st0 in ((T0 or {}).get("doctrine") or {}).items():
                    if name in DOCTRINES and st0.get("n", 0) > 0:
                        sit = self.situation(int(ts)); role = sit.split("|")[1]
                        for key in {sit, f"any|{role}", "any|any"}:
                            d = self.g["situations"].setdefault(key, {}).setdefault(name, {"n": 0, "sum": 0.0}); d["n"] += st0["n"]; d["sum"] = round(d["sum"] + st0["sum"], 4)
                        n_ += st0["n"]
            if n_: ctx.log(f"CMDLEARN shared table seeded from this map: {n_} team-matches")
        for t in (1, 2): self._pick(t)

    # ---------- store ----------
    def _team(self, t):
        T = self.d["teams"].setdefault(str(t), {})
        T.setdefault("doctrine", {}); T.setdefault("attack", {}); T.setdefault("defend", {}); T.setdefault("pos", {}); T.setdefault("evo", {})
        return T

    def situation(self, t):
        """'<naval|land>|<att|def|even>' for team t on this map (None parts -> 'any')"""
        try:
            nv = getattr(getattr(self.cmd, "crew", None), "naval", None)
            kind = "naval" if (nv is not None and (getattr(nv, "nd", {}) or {}).get("ships_on_map")) else "land"
            ct = ((getattr(getattr(self.cmd, "veh", None), "mapd", {}) or {}).get("cp_team") or {})
            mine = sum(1 for v in ct.values() if v == t); theirs = sum(1 for v in ct.values() if v == 3 - t)
            role = "att" if mine < theirs else "def" if mine > theirs else "even"
        except Exception: kind, role = "any", "any"
        return f"{kind}|{role}"
    def _gstats(self, t, name):
        """(n, mean) of a doctrine in the shared table: the team's own situation first, then any|role, then any|any"""
        sit = self.situation(t); role = sit.split("|")[1]; S = self.g.get("situations") or {}
        for key in (sit, f"any|{role}", "any|any"):
            d = (S.get(key) or {}).get(name)
            if d and d.get("n", 0) >= PRIOR_MIN_N: return d["n"], d["sum"] / d["n"], key
        return 0, 0.0, None
    def _gadd(self, t, name, sc):
        if name not in DOCTRINES: return   # evolved doctrines are this map's own mutations
        sit = self.situation(t); role = sit.split("|")[1]; S = self.g.setdefault("situations", {})
        for key in {sit, f"any|{role}", "any|any"}:
            d = S.setdefault(key, {}).setdefault(name, {"n": 0, "sum": 0.0}); d["n"] += 1; d["sum"] = round(d["sum"] + sc, 4)

    def pool(self, t):
        T = self._team(t); p = dict(DOCTRINES); p.update(T["evo"]); return p

    def _pick(self, t):
        if not self.on: self.doc[t] = "balanced"; return
        T = self._team(t); pool = self.pool(t); st = T["doctrine"]
        untried = [n for n in pool if (st.get(n) or {}).get("n", 0) == 0]
        gp = {n: self._gstats(t, n) for n in pool}
        if untried:
            known = [n for n in untried if gp[n][0] > 0]
            if known:   # v59z54c: the best doctrine in the shared table first
                name = max(known, key=lambda n: (gp[n][1], self.rng.random())); why = f"untried here, shared {gp[name][2]} mean {gp[name][1]:+.2f} over {gp[name][0]} matches"
            else: name = self.rng.choice(sorted(untried)); why = "untried"
        else:
            N = sum(st[n]["n"] for n in pool); best = None
            for n in sorted(pool):
                gn_, gm_, _ = gp[n]; w_ = PRIOR_W if gn_ > 0 else 0.0
                m = (st[n]["sum"] + w_ * gm_) / (st[n]["n"] + w_); u = m + UCB_C * math.sqrt(math.log(N + 1) / st[n]["n"]) + self.rng.uniform(0.0, 0.01)
                if best is None or u > best[0]: best = (u, n, m)
            name = best[1]; why = f"UCB {best[0]:.2f} (mean {best[2]:+.2f} over {st[name]['n']} matches)"
        f_ = forced(t)   # s8t497: a round for a comparison
        if f_ in pool: name = f_; why = "switch cmddoctrine"
        self.doc[t] = name
        self.ctx.log(f"CMDLEARN t{t} doctrine '{name}' ({why}) knobs {self.knobs(t)} | pool: " + ", ".join(
            f"{n} {(st.get(n) or {}).get('n', 0)}x {((st[n]['sum'] / st[n]['n']) if (st.get(n) or {}).get('n') else 0.0):+.2f}" for n in sorted(pool)))

    def knobs(self, t):
        k = dict(KNOB_DEFAULT); k.update(self.pool(t).get(self.doc.get(t, "balanced"), {})); return k

    def knob(self, t, name, default):
        """the doctrine's value for this knob (default = the commander's own constant; switch off -> default)"""
        if not self.on: return default
        return self.knobs(t).get(name, default)

    # ---------- learned weights ----------
    def att_mul(self, t, cp):
        if not self.on: return 1.0
        a = self._team(t)["attack"].get(cp)
        if ATTLEARN_ON: return self.att_rate(self._team(t)["attack"], cp)
        if not a or a.get("tries", 0) < ATT_MIN_TRIES: return 1.0
        rate = (a.get("caps", 0) + 1.0) / (a["tries"] + 2.0); cost = a.get("loss", 0) / (a.get("caps", 0) + 1.0)
        return max(0.6, min(1.4, 1.0 + ATT_RATE_W * (rate - 0.5) - ATT_COST_W * min(1.0, cost / 10.0)))

    @staticmethod
    def att_rate(tab, cp):
        """s8t509 ATTLEARN (rule at ATT_S0): the weight of attack point cp from a team's table {point: {tries, caps, secs, loss}}"""
        A = [q for q in tab.values() if q.get("secs", 0.0) > 0.0]; a = tab.get(cp)
        if not a or a.get("secs", 0.0) <= 0.0 or len(A) < 2: return 1.0
        C, T, L = (sum(q.get(k, 0) for q in A) for k in ("caps", "secs", "loss"))
        if C < ATT_CAPS_MIN: return 1.0
        def rel(k, tot): m = tot / T; return max(-1.0, min(1.0, math.log((a.get(k, 0) + m * ATT_S0) / (a["secs"] + ATT_S0) / m) / math.log(3.0))) if tot > 0 else 0.0
        return 1.0 + ATT_UP * rel("caps", C) - ATT_LOSS_W * rel("loss", L)

    @staticmethod
    def _cell(x, z): return f"{int(x // CELL_M)},{int(z // CELL_M)}"

    def _rate(self, c): return (c.get("loss", 0) + 3.0 * c.get("lost", 0) + 1.0) / (c.get("secs", 0.0) / 60.0 + 1.0)

    def pos_bonus(self, t, cp, x, z):
        if not self.on: return 0.0
        P = self._team(t)["pos"].get(cp) or {}
        c = P.get(self._cell(x, z))
        if not c or c.get("secs", 0.0) < POS_MIN_S: return 0.0
        rs = [self._rate(q) for q in P.values() if q.get("secs", 0.0) >= POS_MIN_S]
        avg = sum(rs) / len(rs) if rs else self._rate(c)
        return POS_W * max(-1.0, min(1.0, math.log(max(1e-3, avg) / max(1e-3, self._rate(c)))))

    # ---------- per-match bookkeeping ----------
    def tick(self, now):
        if not self.on: return
        if self.t0 is None: self.t0 = now; self.t_tick = now
        if now - self.t_tick < TICK_S: return
        dt = now - self.t_tick; self.t_tick = now; cm = self.cmd
        cps = getattr(cm.cps, "owner", {}) or {}
        cap = [c for c in (cm.nav.cps or {})]
        for t in (1, 2): self.own_acc[t] += sum(1 for c in cap if cps.get(c) == t)
        self.n_acc += 1
        # deaths (edge) -> the squad's attack point / defence cell
        died = []
        for t in (1, 2):
            for s in cm.sq[t].values():
                for m in s["members"]:
                    if m not in cm.ctx.bots and (cm.__dict__.get("_seen") or {}).get(t, {}).get(m, -1e9) < cm.t_plan[t]: continue   # v59z219: the dead stay in their squad now - the old counting (rows in the game at the last plan), so the stored ratings stay comparable
                    dd = cm.health.dead(m)
                    if dd and m not in self.dead: self.dead.add(m); died.append((t, s))
                    elif not dd: self.dead.discard(m)
        for t, s in died:
            tk = s.get("task")
            if not tk: continue
            if tk[0] == "attack": self._team(t)["attack"].setdefault(tk[1], {}).setdefault("loss", 0); self._team(t)["attack"][tk[1]]["loss"] += 1
            dc = s.get("dcommit")
            if dc and dc[0] == tk[1]: c = self._pcell(t, tk[1], dc[1]); c["loss"] = c.get("loss", 0) + 1
        # attack episodes, defence seconds, position seconds
        for t in (1, 2):
            T = self._team(t)
            for sid, s in cm.sq[t].items():
                k = (t, sid); tk = s.get("task")
                if tk and tk[0] == "attack":
                    ep = self.ep.get(k)
                    if ep is None or ep[0] != tk[1]:
                        self.ep[k] = [tk[1], now]; a = T["attack"].setdefault(tk[1], {}); a["tries"] = a.get("tries", 0) + 1
                    a = T["attack"].setdefault(tk[1], {}); a["secs"] = a.get("secs", 0.0) + dt
                else: self.ep.pop(k, None)
                if tk and tk[0] != "attack":
                    dd_ = T["defend"].setdefault(tk[1], {}); dd_["secs"] = dd_.get("secs", 0.0) + dt
                dc = s.get("dcommit")
                if tk and dc and dc[0] == tk[1]: c = self._pcell(t, tk[1], dc[1]); c["secs"] = c.get("secs", 0.0) + dt
        # ownership changes -> captures / losses
        for c in cap:
            o = cps.get(c); po = self.owner.get(c, o); self.owner[c] = o
            if o == po or o not in (1, 2): continue
            T = self._team(o); atk = [sid for (t, sid), ep in self.ep.items() if t == o and ep[0] == c]
            if atk:
                a = T["attack"].setdefault(c, {}); a["caps"] = a.get("caps", 0) + 1
                self.ctx.inc("cmdlearn_cap"); self.ctx.log(f"CMDLEARN t{o} captured {c} (squads {atk} attacking) - attack record {a}")
            if po in (1, 2):
                L = self._team(po); dd_ = L["defend"].setdefault(c, {}); dd_["lost"] = dd_.get("lost", 0) + 1
                for s in cm.sq[po].values():
                    dc = s.get("dcommit"); tk = s.get("task")
                    if tk and tk[1] == c and dc and dc[0] == c: q = self._pcell(po, c, dc[1]); q["lost"] = q.get("lost", 0) + 1
                self.ctx.inc("cmdlearn_lost"); self.ctx.log(f"CMDLEARN t{po} lost {c} - defence record {dd_}")

    def _pcell(self, t, cp, p):
        return self._team(t)["pos"].setdefault(cp, {}).setdefault(self._cell(p[0], p[1]), {})

    # ---------- end of match ----------
    def match_score(self, t, now):
        S = self.ctx.stats; n = max(1, self.n_acc); ncap = max(1, len(self.cmd.nav.cps or {}))
        own, en = self.own_acc[t] / n, self.own_acc[3 - t] / n
        dO, dE = S.get(f"deaths_team{t}", 0) - self.d0.get(t, 0), S.get(f"deaths_team{3 - t}", 0) - self.d0.get(3 - t, 0)
        sc = (own - en) / ncap + (dE - dO) / (dE + dO + 1.0)
        tk = getattr(self.cmd, "tk", None)   # v59z53 live tickets: + (own share of starting tickets left - enemy share) [D; each side's own start]
        fO, fE = (tk.frac(t), tk.frac(3 - t)) if tk is not None else (None, None)
        if fO is not None and fE is not None: sc += fO - fE
        return sc, own, en, dO, dE

    def new_match(self, now):
        """v59z53f (USER s8t103: overnight runs - 'score and save the commanders' learning at the end of every round'): after save(), start the
        next match: fresh accumulators, death baselines, a doctrine pick per team (UCB over the updated pool)"""
        S = self.ctx.stats
        self.t0 = None; self.t_tick = 0.0; self.ep = {}; self.own_acc = {1: 0.0, 2: 0.0}; self.n_acc = 0; self.owner = {}; self.dead = set()
        self.d0 = {t: S.get(f"deaths_team{t}", 0) for t in (1, 2)}
        for t in (1, 2): self._pick(t)
        self.ctx.log("CMDLEARN new match: " + ", ".join(f"t{t} doctrine '{self.doc.get(t)}'" for t in (1, 2)))

    def _tkdesc(self, t):
        tk = getattr(self.cmd, "tk", None)
        if tk is None or tk.frac(t) is None or tk.frac(3 - t) is None: return ""
        return f", tickets left {100 * tk.frac(t):.0f}% vs {100 * tk.frac(3 - t):.0f}%"

    def save(self, now):
        if not self.on or not self.path: return None
        dur = (now - self.t0) if self.t0 is not None else 0.0
        if ATTLEARN_ON:   # s8t509: old rounds fade
            for t in (1, 2):
                A = self._team(t)["attack"]
                if sum(q.get("secs", 0.0) for q in A.values()) > ATT_FADE_S:
                    for q in A.values(): q.update({k: round(0.5 * v, 1) for k, v in q.items() if k in ("tries", "caps", "secs", "loss")})
        summ = {"when": time.strftime("%Y-%m-%d %H:%M"), "secs": round(dur)}
        if dur >= MIN_MATCH_S:
            self.d["matches"] = self.d.get("matches", 0) + 1
            for t in (1, 2):
                ab_ = getattr(self.cmd, "ab", None)   # v59z54: a team the native AI played this match teaches its commander nothing
                if ab_ is not None and ab_.mode != "both" and ab_.brain_team() != t:
                    self.ctx.log(f"CMDLEARN t{t} played by the native AI (AB mode {ab_.mode}) - no doctrine score"); continue
                sc, own, en, dO, dE = self.match_score(t, now); T = self._team(t); name = self.doc.get(t, "balanced")
                st = T["doctrine"].setdefault(name, {"n": 0, "sum": 0.0}); st["n"] += 1; st["sum"] = round(st["sum"] + sc, 4)
                self._gadd(t, name, sc)   # v59z54c shared table
                summ[f"t{t}"] = {"doctrine": name, "score": round(sc, 3), "points": round(own, 2), "deaths": dO}
                self.ctx.log(f"CMDLEARN t{t} match score {sc:+.2f} (points held avg {own:.2f} vs {en:.2f}, deaths {dO} vs {dE}{self._tkdesc(t)}) -> doctrine '{name}' now {st['n']}x mean {st['sum'] / st['n']:+.2f}")
                self._evolve(t)
            self.d["history"] = (self.d.get("history") or [])[-(HIST_N - 1):] + [summ]
        else: self.ctx.log(f"CMDLEARN match {dur:.0f} s < {MIN_MATCH_S:.0f} s - doctrine scores not counted (point / position records kept)")
        ap_ = getattr(self.cmd, "appr", None)   # v59z226: this match's expected approaches per point (brainlib/approach.py) -> teams/<t>/appr
        if ap_ is not None:
            try: ap_.export(self)
            except Exception as e_: self.ctx.log(f"DEFAPP export failed {e_!r}")
        try:
            tmp = self.path + ".tmp"; json.dump(self.d, open(tmp, "w"), indent=1); os.replace(tmp, self.path)
        except OSError as e: self.ctx.log(f"CMDLEARN save failed {e!r}"); return None
        if self.gpath:
            try:
                tmp = self.gpath + ".tmp"; json.dump(self.g, open(tmp, "w"), indent=1); os.replace(tmp, self.gpath)
            except OSError as e: self.ctx.log(f"CMDLEARN shared table save failed {e!r}")
        return self.path

    def _evolve(self, t):
        T = self._team(t); st = T["doctrine"]
        if sum(v["n"] for v in st.values()) < EVO_AFTER: return
        if any((st.get(n) or {}).get("n", 0) < EVO_MIN_N for n in T["evo"]): return   # one unproven evolved doctrine at a time
        played = [(v["sum"] / v["n"], n) for n, v in st.items() if v["n"] >= EVO_MIN_N and n in self.pool(t)]
        if not played: return
        best = max(played)[1]; base = dict(KNOB_DEFAULT); base.update(self.pool(t)[best])
        if len(T["evo"]) >= EVO_MAX:
            ev = [(st[n]["sum"] / st[n]["n"], n) for n in T["evo"] if (st.get(n) or {}).get("n", 0) >= EVO_MIN_N]
            if not ev: return
            worst = min(ev)[1]
            if worst == best: return
            T["evo"].pop(worst, None); self.ctx.log(f"CMDLEARN t{t} dropped evolved doctrine '{worst}' (mean {min(ev)[0]:+.2f})")
        k = 1 + max([int(n[3:]) for n in T["evo"] if n[3:].isdigit()] + [int(n[3:]) for n in st if n.startswith("evo") and n[3:].isdigit()] + [0])
        new = {}
        for kn, v in base.items():
            lo, hi = KNOB_RANGE[kn]; new[kn] = round(max(lo, min(hi, v * self.rng.uniform(0.8, 1.25))), 3)
        T["evo"][f"evo{k}"] = new
        self.ctx.log(f"CMDLEARN t{t} new evolved doctrine 'evo{k}' from '{best}': {new}")
