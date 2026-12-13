"""v59z226 / s8t326 EXPECTED APPROACH of an own point (USER 2026-12-01 after the 23:06 Mimoyecques round, pic 1: 'squads of defending bots would stand in
the open by the flags they were defending, waiting for the enemy, as opposed to taking cover in positions where they anticipated the enemy coming from and
being prepared to fight the anticipated attacking enemies ... Can you create that behavior').
FACTS [V replay_20261201-230640 + bf42brain.log 23:06-23:22; scratchpad p326\\defence\\ana reptrack.py / rep_calais.py / cover_calais.py / spotdirs.py]:
  - calais_neutral (1071,906), a GARRISON (sq2 / sq4 / sq3, 'holds on the point'): Axis men stood still within 40 m of the flag for 1026 two-second samples;
    30 % of them at the barracks' west doorway (spots 40919 / 40927 / 40935, (1071-1073.5, 890-893), 13-16 m south of the flag), picked for 'threat -16 deg
    (enemy spawn)' = the LCVP spawn alliesAILCVPSpawn_9 653 m north ACROSS THE SEA (HOLD / HOLDSPOT lines 23:07:11-23:11:27). The Allies came from 180-300 deg:
    player-seconds 30-200 m from the flag 210-300 deg 6645 of 8534 (0-30 deg 388); their shots toward the flag from 20-250 m 180-240 deg 237 of 332; the men
    who killed Axis soldiers within 60 m of the flag stood 18 / 32 / 49 m away (quartiles), 180-240 deg 19 of 40.
  - Lines from the attackers' 150 real firing points to a crouched torso (the level's collision spans + Heightmap.raw): the doorway cells open to 42-58 %
    of them (spots.bin: torso free 29-60 m toward -135..-45 deg - a 'window' for -16 and for 180 alike), the supply building / barracks inside 0-4 %.
  - [V code] hold.threat(): a known enemy within 120 m (team memory lives perception.MEM_S 8 s) -> the walk in from an enemy point (none: the Allies held only
    their base across the sea until 23:12:23, again 23:12:57-23:14:33) -> the nearest enemy spawn in a straight line. The memory bearing (150-166 deg, HOLD
    23:07:51-23:08:17) came and went with each sighting; 23:08:27 the holders were back on -16. The commander's squad positions used the same kind of
    fallback ('toward enemy spawn 9', V3_Complex facing 1 deg).
  - Earlier Mimoyecques rounds (11-30 23:41 / 23:50): the Allies came at calais from 60-90 deg (east, 3223 / 1461 player-seconds); the players' routes in
    human_strategy.json (hstrat, 11-22) come in at -150 and 86 deg - the approach differs per round, the sea side never.
RULE [D]: every APP_TICK_S each team keeps per own point a 12-sector (APP_SECT deg) weight of where its enemies were: every enemy the team memory reported
since the last sample (seen / heard / hit us - perception refreshes the entry each time) or a known crewed enemy vehicle (x APP_VEH_W), APP_R_MIN..APP_R_MAX from the point, x min(1, APP_NEAR_M /
distance) (the near ones are the danger), decaying with half-life APP_HALF_S; and where the man stood who killed one of its soldiers within APP_LOSS_R of
the point (loss(): hits.last_hit, the human for a hit by him) x APP_LOSS_W, half-life APP_LOSS_HALF_S. Priors (x APP_PRIOR_W in all, at least APP_PRIOR_SHARE of the whole weight): this map's learned
approach of earlier rounds (cmdlearn.json 'appr', its rounds up to APP_PRIOR_ROUNDS) + 1 per on-foot route the enemy's players took to the point (hstrat,
where the route comes within APP_HS_IN_M); and the walk in from the enemy point nearest by walking (x APP_ROUTE_W, at least APP_ROUTE_SHARE of the whole weight). approaches() = up to APP_N peaks
APP_SEP_DEG apart with a share >= APP_MIN_SHARE (bearing, share, live weight, the sightings' mean position) of the team's OWN points. Used by hold.py
(with no enemy known near the point a holder faces the approach the fewest holders face per share - the existing cover / window search then picks cover
from that side), commander._threat (squad positions face the live main approach) and bf42brain hold_step (re-slot when it swings). At the end of a match
the round's sightings go into cmdlearn.json (old rounds x APP_LEARN_KEEP) and the live picture starts afresh. Switch defcover (0 = the old threat chain)."""
import math
from .core import occupied   # s8t347 (DLL v105s pcrew)

APP_TICK_S, APP_FRESH_S, APP_HALF_S = 2.0, 2.5, 150.0   # [D] sample period / at the first sample a memory report this fresh counts (then: reported since the last sample) / half-life of a sighting (the W attack lasted 23:16-23:22, lulls of 1-3 min)
APP_R_MIN, APP_R_MAX, APP_NEAR_M, APP_VEH_W = 15.0, 250.0, 50.0, 2.0   # [V rep_calais: Allied fire at the flag from 20-250 m; killers 18 / 32 / 49 m away] -> weight min(1, APP_NEAR_M / d) / [D] a vehicle = commander VEH_ENEMY_W
APP_LOSS_R, APP_LOSS_W, APP_LOSS_HALF_S, APP_LOSS_HIT_S, APP_HUMAN_HIT_M = 60.0, 15.0, 300.0, 5.0, 450.0   # [D] a man lost this near a point / counts as 15 sighting-samples / remembered longer / his last hit this fresh / = perception.HUMAN_HIT_M
APP_SECT, APP_N, APP_MIN_SHARE, APP_SEP_DEG = 30, 3, 0.2, 60.0   # [D] sector width / approaches kept / least share / least separation (= commander DEF_REPOS_BRG)
APP_LIVE_MIN = 3.0   # [D] live weight (3 sighting-samples) before the approach may move holders (hold.app_check) / give the commander a position
APP_PRIOR_W, APP_ROUTE_W = 4.0, 3.0   # [D] weight of the learned approach of earlier rounds / of the walk in from the nearest enemy point
APP_PRIOR_SHARE, APP_ROUTE_SHARE = 0.2, 0.15   # [D] ... at least these shares of the whole weight (with both): a few holders keep watching the other ways in (calais: E in the 11-30 rounds; 23:18 the C47 paratroopers came down south while the ground attack came from the west)
APP_PRIOR_ROUNDS, APP_HS_IN_M = 3, 50.0   # [D] learned rounds count up to this many players' routes / a players' route's bearing where it comes this near the flag (hstrat routes start 60+ m out)
APP_LEARN_KEEP, APP_LEARN_MIN = 0.6, 20.0   # [D] share old rounds keep / least round weight at a point before it is learned
APP_LOG_N = 80
APP_SKIP_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTDestroyer", "VTBattleship", "VTCarrier", "VTSubmarine")   # s8t326 review: planes and ships are no ground approach
APP_PRIM_SWAP = 1.5   # [D] s8t326 review: the commander's main approach changes only for this much more live weight (or when the old one is gone)
NS = 360 // APP_SECT


def wrap(a): return (a + 180.0) % 360.0 - 180.0
def sector(brg): return int(((brg % 360.0) + APP_SECT / 2.0) // APP_SECT) % NS


class Approaches:
    def __init__(self, ctx, nav, cps, perc, veh=None, crew=None, learn=None, route_fn=None, cmd=None):
        self.ctx, self.nav, self.cps, self.perc, self.veh, self.crew, self.learn, self.route_fn, self.cmd = ctx, nav, cps, perc, veh, crew, learn, route_fn, cmd
        self.on = True; self.h = {}; self.t = None; self.cache = {}; self.logged = {}

    def _e(self, key):
        e = self.h.get(key)
        if e is None: e = self.h[key] = dict(W=[0.0] * NS, SS=[0.0] * NS, SC=[0.0] * NS, SX=[0.0] * NS, SZ=[0.0] * NS, R=[0.0] * NS, K=[0.0] * NS, KS=[0.0] * NS, KC=[0.0] * NS)
        return e

    def _add(self, E, b, w, x, z, kill=False):
        s = sector(b); sb, cb = math.sin(math.radians(b)), math.cos(math.radians(b))
        if kill: E["K"][s] += w; E["KS"][s] += w * sb; E["KC"][s] += w * cb
        else: E["W"][s] += w; E["SS"][s] += w * sb; E["SC"][s] += w * cb; E["SX"][s] += w * x; E["SZ"][s] += w * z
        E["R"][s] += w

    def tick(self, now):
        if not self.on: return
        if self.t is not None and now - self.t < APP_TICK_S: return
        tp = self.t; dt = (now - tp) if tp is not None else 0.0; self.t = now; self.cache = {}
        f = 0.5 ** (dt / APP_HALF_S) if dt > 0 else 1.0; fk = 0.5 ** (dt / APP_LOSS_HALF_S) if dt > 0 else 1.0
        for e in self.h.values():
            for k in ("W", "SS", "SC", "SX", "SZ"): e[k] = [v * f for v in e[k]]
            for k in ("K", "KS", "KC"): e[k] = [v * fk for v in e[k]]
        cpd = getattr(self.nav, "cps", None) or {}; own = getattr(self.cps, "owner", {}) or {}
        for t in (1, 2):
            pts = [c for c, o in own.items() if o == t and c in cpd]
            if not pts: continue
            seen = []
            for e, v in ((getattr(self.perc, "mem", {}) or {}).get(t) or {}).items():
                if (v[3] > tp) if tp is not None else (now - v[3] <= APP_FRESH_S): seen.append((v[0], v[2], 1.0))   # reported since the last sample
            try:
                kn_ = (getattr(self.veh, "known", None) or {}).get(t) or {}
                for v in (self.veh.known_for(t, now) if self.veh is not None else []):
                    ot = self.crew.own_team(v) if self.crew is not None else None
                    if ot in (None, 0, t) or not occupied(v) or v.get("vtype") in APP_SKIP_VT: continue
                    k_ = kn_.get(v.get("root"))   # s8t326 review: once per sighting (vehicles.known keeps it MEM_S 6 s = 3 samples), like a soldier's report
                    if k_ is None or (k_[0] <= tp if tp is not None else now - k_[0] > APP_FRESH_S): continue
                    seen.append((v["x"], v["z"], APP_VEH_W))
            except Exception: self.ctx.inc("defc_veh_exc")
            for c in pts:
                cx, cz = cpd[c][0], cpd[c][1]; E = None
                for x, z, w in seen:
                    d = math.hypot(x - cx, z - cz)
                    if d < APP_R_MIN or d > APP_R_MAX: continue
                    if E is None: E = self._e((t, c))
                    self._add(E, math.degrees(math.atan2(x - cx, z - cz)), w * min(1.0, APP_NEAR_M / d), x, z)
                if E is not None: self.ctx.inc("defc_samples")
                self._log(t, c, now)
        self.ctx.inc("defc_ticks")

    def loss(self, team, x, z, i, now):
        """own man i of team lost at (x, z) (bf42brain VANISH): where the man stood who hit him last (hits.last_hit; 'H' / unknown = the human when he is
        an enemy within APP_HUMAN_HIT_M, as perception._mate_hits) -> APP_LOSS_W at his bearing from every own point within APP_LOSS_R -> True if counted"""
        if not self.on or team not in (1, 2): return False
        P = self.perc; hits = getattr(P, "hits", None); lh = (getattr(hits, "last_hit", None) or {}).get(i) if hits is not None else None
        if not lh or len(lh) < 4 or now - lh[0] > APP_LOSS_HIT_S: return False
        if lh[2] in ("air", "ship") or lh[1] == team: self.ctx.inc("defc_loss_skip"); return False   # s8t326 review: a plane / ship kill or friendly fire says nothing about the ground approach
        sh = lh[3]; p = None
        try:
            if sh is None or sh == "H":
                hb = P._hb() if hasattr(P, "_hb") else None
                if hb and P._team("H") not in (None, team) and math.hypot(hb["x"] - x, hb["z"] - z) <= APP_HUMAN_HIT_M: p = (hb["x"], hb["z"])
            else:
                o = P._obj(sh) if hasattr(P, "_obj") else None
                if o is not None: p = (o["x"], o["z"])
        except Exception: p = None
        if p is None: self.ctx.inc("defc_loss_noshooter"); return False
        cpd = getattr(self.nav, "cps", None) or {}; own = getattr(self.cps, "owner", {}) or {}; n = 0
        for c, o in own.items():
            if o != team or c not in cpd or math.hypot(cpd[c][0] - x, cpd[c][1] - z) > APP_LOSS_R: continue
            d = math.hypot(p[0] - cpd[c][0], p[1] - cpd[c][1])
            if d < APP_R_MIN or d > APP_R_MAX: continue
            self._add(self._e((team, c)), math.degrees(math.atan2(p[0] - cpd[c][0], p[1] - cpd[c][1])), APP_LOSS_W, p[0], p[1], kill=True); n += 1
        self.cache = {}
        if n: self.ctx.inc("defc_loss")
        return bool(n)

    def live(self, t, cp):
        e = self.h.get((t, cp)); return (sum(e["W"]) + sum(e["K"])) if e else 0.0

    def prior(self, t, cp):
        """learned sector weights of earlier rounds: cmdlearn.json teams/<t>/appr/<cp> (x its rounds, up to APP_PRIOR_ROUNDS) + 1 per on-foot route the
        enemy's players took to this point (hstrat, the route's bearing where it comes within APP_HS_IN_M of the flag) - None when nothing is known"""
        P = [0.0] * NS; n = 0; L = self.learn
        try:
            if L is not None and getattr(L, "on", True):
                a = (((L.d.get("teams") or {}).get(str(t)) or {}).get("appr") or {}).get(cp) or {}; w = a.get("w")
                if w and len(w) == NS and sum(w) > 0:
                    k = min(APP_PRIOR_ROUNDS, max(1, int(a.get("n", 1)))); sw = sum(w); n += 1
                    for s in range(NS): P[s] += k * float(w[s]) / sw
        except Exception: self.ctx.inc("defc_prior_exc")
        try:
            hs = getattr(self.cmd, "hstrat", None) if self.cmd is not None else None; c = (getattr(self.nav, "cps", None) or {}).get(cp)
            if hs is not None and c is not None:
                for pts in hs.routes(3 - t, cp):
                    q = next((p for p in pts if math.hypot(p[0] - c[0], p[1] - c[1]) <= APP_HS_IN_M), None)
                    if q is not None: P[sector(math.degrees(math.atan2(q[0] - c[0], q[1] - c[1])))] += 1.0; n += 1
        except Exception: self.ctx.inc("defc_prior_exc")
        return P if n and sum(P) > 0 else None

    def approaches(self, t, cp, now):
        """-> [dict(brg, share, w, live, x, z, why)] best first (cached per tick); [] when off / nothing known / not the team's point"""
        if not self.on or (getattr(self.cps, "owner", {}) or {}).get(cp) != t: return []
        key = (t, cp); c = self.cache.get(key)
        if c is not None: return c
        e = self.h.get(key); z0 = [0.0] * NS
        W = [a + b for a, b in zip(e["W"], e["K"])] if e else list(z0); SS = [a + b for a, b in zip(e["SS"], e["KS"])] if e else list(z0); SC = [a + b for a, b in zip(e["SC"], e["KC"])] if e else list(z0)
        LW = list(W); lv = sum(W); src = []
        if lv > 0: src.append(f"live {lv:.1f}" + (f" incl. losses {sum(e['K']):.1f}" if e and sum(e["K"]) > 0.05 else ""))
        pr = self.prior(t, cp)
        if pr:
            tot = sum(pr); src.append("learned"); pw = max(APP_PRIOR_W, APP_PRIOR_SHARE * lv / (1.0 - APP_PRIOR_SHARE - APP_ROUTE_SHARE))
            for s in range(NS):
                w = pw * pr[s] / tot; W[s] += w; SS[s] += w * math.sin(math.radians(s * APP_SECT)); SC[s] += w * math.cos(math.radians(s * APP_SECT))
        rb = None
        if self.route_fn is not None:
            try: rb = self.route_fn(cp, t)
            except Exception: rb = None
        if rb is not None:
            rw = max(APP_ROUTE_W, APP_ROUTE_SHARE * lv / (1.0 - APP_PRIOR_SHARE - APP_ROUTE_SHARE)); s = sector(rb); W[s] += rw; SS[s] += rw * math.sin(math.radians(rb)); SC[s] += rw * math.cos(math.radians(rb)); src.append(f"route {rb:.0f}")
        tot = sum(W); out = []
        if tot <= 0: self.cache[key] = out; return out
        used = set()
        for s in sorted(range(NS), key=lambda q: -W[q]):
            if len(out) >= APP_N: break
            if s in used or W[s] <= 0.0: continue
            grp = [q % NS for q in (s - 1, s, s + 1) if q % NS not in used]; w = sum(W[q] for q in grp)
            if w < APP_MIN_SHARE * tot: continue   # the peak with its two neighbours (an attack on a fan splits over sectors)
            b = math.degrees(math.atan2(sum(SS[q] for q in grp), sum(SC[q] for q in grp)))
            if any(abs(wrap(b - o["brg"])) < APP_SEP_DEG for o in out): used.update(grp); continue
            used.update(grp); lw = sum(LW[q] for q in grp); sw_ = sum(e["W"][q] for q in grp) if e else 0.0
            x = z = None
            if e and sw_ > 0: x = sum(e["SX"][q] for q in grp) / sw_; z = sum(e["SZ"][q] for q in grp) / sw_
            out.append(dict(brg=b, w=w, live=lw, x=x, z=z, why=" + ".join(src)))
        sw = sum(o["w"] for o in out)
        for o in out: o["share"] = o["w"] / sw if sw > 0 else 0.0
        self.cache[key] = out; return out

    def primary(self, t, cp, now):
        """the main approach when it rests on this round's sightings (live >= APP_LIVE_MIN, a mean position known), else None"""
        L = self.approaches(t, cp, now)
        if not L or self.live(t, cp) < APP_LIVE_MIN: return None
        a = max(L, key=lambda o: o["live"])
        pb_ = self.__dict__.setdefault("prim", {}).get((t, cp))   # s8t326 review: hysteresis (the DEFAPP leader flipped 95 -> -77 deg between two lines)
        if pb_ is not None:
            o_ = min(L, key=lambda q: abs(wrap(q["brg"] - pb_)))
            if abs(wrap(o_["brg"] - pb_)) < APP_SEP_DEG / 2.0 and o_["x"] is not None and a["live"] < APP_PRIM_SWAP * o_["live"]: a = o_
        if a["x"] is None: return None
        self.prim[(t, cp)] = a["brg"]; return a

    def _log(self, t, c, now):
        L = self.approaches(t, c, now)
        if not L: return
        sig = (len(L), round(L[0]["brg"] / 30.0))
        if self.logged.get((t, c)) == sig: return
        self.logged[(t, c)] = sig; self.ctx.inc("defc_change")
        if self.ctx.stats.get("defc_log", 0) < APP_LOG_N:
            self.ctx.inc("defc_log")
            self.ctx.log(f"DEFAPP t{t} {c}: " + ", ".join(f"{o['brg']:.0f} deg {o['share'] * 100:.0f}% (live {o['live']:.1f})" for o in L) + f" | {L[0]['why']}")

    def export(self, learn):
        """end of a match (cmdlearn.save: round end / brain stop): this round's sightings / losses per (team, point) -> learn.d teams/<t>/appr/<cp> = {w: 12
        shares, n: rounds}; then the live picture starts afresh (the next round's points start over)"""
        n = 0
        for (t, c), e in self.h.items():
            r = e["R"]; tot = sum(r)
            if tot < APP_LEARN_MIN: continue
            T = learn._team(t).setdefault("appr", {}); old = T.get(c) or {}; ow = old.get("w"); new = [q / tot for q in r]
            if ow and len(ow) == NS and sum(ow) > 0:
                so = sum(ow); new = [APP_LEARN_KEEP * ow[s] / so + (1.0 - APP_LEARN_KEEP) * new[s] for s in range(NS)]
            T[c] = {"w": [round(q, 4) for q in new], "n": int(old.get("n", 0)) + 1}; n += 1
            e["R"] = [0.0] * NS
        if n: self.ctx.log(f"DEFAPP learned approaches of {n} point / team pairs -> cmdlearn.json")
        self.h = {}; self.cache = {}; self.logged = {}; self.prim = {}
        return n
