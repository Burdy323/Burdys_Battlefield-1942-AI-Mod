"""v59z47 SCORECARD (USER 2026-11-09: build the new systems 'all at once with switches' and judge each one by numbers). Every SAMPLE_S the brain
measures each team's infantry and tanks, and every LOG_S logs a SCORE line; at the end a SCORECARD summary (also tools/scorecard.py on any log).
Team measures: spacing = mean distance from each foot soldier to its nearest team-mate; bunched = share with a team-mate within BUNCH_M;
exposed = share of sampled soldiers a known enemy within EXPOSE_M sees over the terrain (vnav heights, eye 1.6 m - buildings ignored);
deaths (ab.py counters), points held; tanks: metres driven per tank-minute and share of samples standing still (< 0.5 m/s) with a bot driver.
System measures (counters): fm_* (bounds, arrivals vs timeouts, assaults), util_* (fights ended / kept, fights skipped / started), cmd_stall,
tankfm_goal, radio_dedup_*, crew_inf_halt_break. Every number is [D]."""
import math, random

SAMPLE_S, LOG_S, BUNCH_M, EXPOSE_M, EXPOSE_N = 5.0, 60.0, 4.0, 150.0, 10
PT_M, AWAY_M, CEN_LOG_S = 40.0, 60.0, 30.0   # v59z48 [D]: per-point measure radius; a tank this far from where it was first driven counts as 'away' (off its spawn / beach)
SYS_KEYS = ("crew_breakout", "tankfm_skip_breakout", "crew_goal_unreachable", "cmd_flank", "cmd_threat_armour", "spawnsel_job_veh", "spawnsel_job_gun", "spawnsel_job_post", "cmd_player_repair", "radio_dedup_roger", "cmd_hold_ahead", "tankfm_pair", "tankfm_lead", "gun_lmg_soldier", "gun_lmg_plane", "cmd_siege_pos", "cmdlearn_cap", "cmdlearn_lost", "cmd_defpos_keep_nopos", "fm_start", "fm_swap", "fm_swap_arrived", "fm_swap_timeout", "fm_assault", "fm_release", "util_fight_end", "util_fight_keep", "util_start_yes",
            "util_start_no", "cmd_stall", "tankfm_goal", "crew_inf_halt_break", "f_rounds_blocked", "rblock_skip", "fm_push_start", "fm_push_keep", "cmd_armour_push", "tankfm_skip_push", "ship_gun_station", "ship_gun_nobetter", "ship_gun_los", "deck_route_2d", "deck_route_no", "deck_stay_notarget", "deck_stay_ontarget", "deck_start", "offmap_walk_start", "obj_pick_none", "crew_tgt_at_close", "n3d_skip_swim", "learn_skip_level", "underdeck_walk_start", "swim_under_deck", "swim_exit_stall", "swim_rim_deck", "underdeck_override", "underdeck_walk_stall", "underfire_look", "underfire_cover", "underfire_nocover", "underfire_cover_obj", "underfire_nocover_zig", "underfire_cover_here", "underfire_cover_terrain", "underfire_prone", "underfire_cover_prone", "underfire_hit_start", "hit_return_fire", "hit_react_exc", "underfire_start", "underfire_engage", "swim_exit_plan", "swim_obj_stall", "learn_new")   # v59z84


class Scorecard:
    def __init__(self, ctx, hits, health, perc, veh, crew, cps, vn_fn, switches):
        self.ctx, self.hits, self.health, self.perc, self.veh, self.crew, self.cps = ctx, hits, health, perc, veh, crew, cps
        self.vn_fn = vn_fn; self.switches = switches
        self.t_s = 0.0; self.t_l = None; self.t0 = None
        self.acc = {t: dict(n=0, spacing=0.0, bunched=0.0, exp_n=0, exp_y=0, own=0.0, own_n=0) for t in (1, 2)}
        self.tank = {}   # root -> [last (x, z), metres, samples, still samples, team, first (x, z), samples away]
        self.cen = {t: {} for t in (1, 2)}; self.cen_n = {1: 0, 2: 0}; self.since = {}; self.t_cen = None   # v59z48 where each team's men are (census)
        self.pt = {}     # v59z48 (team, point) -> [samples, men, bunched share sum, spacing sum, spacing samples]
        self.rng = random.Random(7)

    def tick(self, now):
        if self.t0 is None: self.t0 = now; self.t_l = now
        if now - self.t_s < SAMPLE_S: return
        self.t_s = now
        bots = self.ctx.bots
        for t in (1, 2):
            nv_ = getattr(self.crew, "naval", None)   # soldiers on ship decks are not in the land fight (spacing / exposure)
            foot = [(b["x"], b["z"], b.get("y", 0.0)) for i, b in bots.items() if b.get("kind") == 2 and b.get("x") is not None and b.get("seated") != 1
                    and self.hits.team.get(i) == t and not self.health.dead(i) and not (nv_ is not None and nv_.on_ship(b))]
            A = self.acc[t]
            if len(foot) >= 2:
                nn = [min(math.hypot(p[0] - q[0], p[1] - q[1]) for k, q in enumerate(foot) if k != j) for j, p in enumerate(foot)]
                A["spacing"] += sum(nn) / len(nn); A["bunched"] += sum(1 for d in nn if d < BUNCH_M) / len(nn); A["n"] += 1
            vn = self.vn_fn(); mem = (self.perc.mem.get(t) or {}) if self.perc is not None else {}
            foes = [(v[0], v[2]) for v in mem.values() if now - v[3] < 15.0]
            if vn is not None and foot and foes:
                for p in self.rng.sample(foot, min(EXPOSE_N, len(foot))):
                    near = [f for f in foes if math.hypot(f[0] - p[0], f[1] - p[1]) < EXPOSE_M]
                    if not near: continue
                    A["exp_n"] += 1; h = vn.height(p[0], p[1]) + 1.6
                    if any(vn.terrain_los(f, vn.height(f[0], f[1]) + 1.6, (p[0], p[1]), h) for f in near[:4]): A["exp_y"] += 1
            if self.cps is not None: A["own"] += sum(1 for o in self.cps.owner.values() if o == t); A["own_n"] += 1   # v59z48: own sample count (a team with < 2 soldiers on foot showed 44.0)
            cpd = getattr(getattr(self.crew, "nav", None), "cps", None) or getattr(self.ctx, "cp_xy", None) or {}
            for cp, o in (self.cps.owner.items() if self.cps is not None else []):   # v59z48: own soldiers at each own point (USER s8t91: defenders bunched on Point 2)
                if o != t or cp not in cpd: continue
                cx, cz = cpd[cp][0], cpd[cp][1]; men = [p for p in foot if math.hypot(p[0] - cx, p[1] - cz) <= PT_M]
                # v59z96 (USER test 4: defenders stand inside the capture radius in the open): own men on foot INSIDE the radius of an own
                # point, counted apart for calm samples (no enemy known at the point) and contested ones (hold.contested)
                hd_ = getattr(self.ctx, "holds", None)
                if hd_ is not None and len(cpd[cp]) > 2:
                    try: con_ = hd_.contested(cp, t, now) is not None
                    except Exception: con_ = True
                    q_ = "radc" if con_ else "rad"
                    A[q_] = A.get(q_, 0) + sum(1 for p in foot if math.hypot(p[0] - cx, p[1] - cz) <= cpd[cp][2]); A[q_ + "_n"] = A.get(q_ + "_n", 0) + 1
                P = self.pt.setdefault((t, cp), [0, 0, 0.0, 0.0, 0]); P[0] += 1; P[1] += len(men)
                if len(men) >= 2:
                    nn = [min(math.hypot(p[0] - q[0], p[1] - q[1]) for k, q in enumerate(men) if k != j) for j, p in enumerate(men)]
                    P[2] += sum(1 for d in nn if d < BUNCH_M) / len(nn); P[3] += sum(nn) / len(nn); P[4] += 1
        if self.veh is not None and self.crew is not None:
            for v in self.veh.v.values():
                if self.crew.role(v) not in ("tank", "td") or not isinstance(self.crew.driver_of(v), int): continue
                r = self.tank.setdefault(v["root"], [None, 0.0, 0, 0, self.crew.own_team(v), (v["x"], v["z"]), 0])
                if r[0] is not None: r[1] += math.hypot(v["x"] - r[0][0], v["z"] - r[0][1])
                r[0] = (v["x"], v["z"]); r[2] += 1; r[3] += int((v.get("speed") or 0.0) < 0.5); r[6] += int(math.hypot(v["x"] - r[5][0], v["z"] - r[5][1]) > AWAY_M)
        try: self._census(now)
        except Exception as e: self.ctx.inc("census_exc"); (self.ctx.stats.get("census_exc", 0) <= 3) and self.ctx.log(f"CENSUS failed {e!r}")
        if now - self.t_l >= LOG_S: self.t_l = now; self.ctx.log("SCORE " + self.line(now))

    CEN_KEYS = ("ashore", "vehicle", "ship_post", "deck_wait", "deck_walk", "boat_wait", "boat_ride", "plane", "swim", "dead")
    def _census(self, now):
        """v59z48 (USER s8t91: 'too many men sitting idle in the landing crafts and on the carrier destroyer and battleships'): every sample, each
        brain soldier of a team in one class - ashore (on foot on land), vehicle (land vehicle seat), ship_post (a ship's driver / gun seat),
        deck_wait (on foot on a ship deck, no BOARD plan), deck_walk (on deck walking to a seat), boat_wait (in a landing craft that has not left:
        no ferry trip), boat_ride (in a landing craft on a trip), plane, swim, dead. Averages go in the SCORE line; a CENSUS line every CEN_LOG_S
        names the men waiting longest in the idle classes (deck_wait / boat_wait / swim) [D]."""
        cr = self.crew; nv = getattr(cr, "naval", None); fe = getattr(nv, "ferry", None) if nv is not None else None; nav = getattr(cr, "nav", None)
        if cr is None: return
        from .naval import CRAFT_VT
        cls_of = {}
        for i, b in self.ctx.bots.items():
            if b.get("kind") not in (1, 2): continue
            t = self.hits.team.get(i)
            if t not in (1, 2): continue
            if self.health.dead(i): c = "dead"
            else:
                W = cr.vehicle_of_bot(i) if (b.get("seated") == 1 or b.get("veh") not in (None, "0x00000000", "0") or b.get("kind") == 1) else None
                if W is not None:
                    k = CRAFT_VT.get(W.get("vtype"))
                    if k == "lcvp": c = "boat_ride" if (fe is not None and W["root"] in fe.st) else "boat_wait"
                    elif k == "plane": c = "plane"
                    elif nv is not None and nv.is_ship(W): c = "ship_post"
                    else: c = "vehicle"
                elif nv is not None and b.get("x") is not None and nv.on_ship(b) is not None:
                    c = "deck_walk" if (self.ctx.plan.get(i) or {}).get("state") == "BOARD" else "deck_wait"
                elif nav is not None and b.get("x") is not None and hasattr(nav, "swimming") and nav.swimming(b["x"], b["z"], b.get("y")): c = "swim"
                else: c = "ashore"
            cls_of[i] = (t, c)
            C = self.cen[t]; C[c] = C.get(c, 0) + 1
            sv = self.since.get(i)
            if sv is None or sv[0] != c: self.since[i] = (c, now)
        for t in (1, 2): self.cen_n[t] += 1
        if self.t_cen is None: self.t_cen = now
        if now - self.t_cen >= CEN_LOG_S:
            self.t_cen = now
            for t in (1, 2):
                idle = sorted(((now - self.since[i][1], i, c) for i, (tt, c) in cls_of.items() if tt == t and c in ("deck_wait", "boat_wait", "swim")), reverse=True)
                if not idle and self.ctx.stats.get("census_log_quiet", 0) > 0: continue
                self.ctx.inc("census_log_quiet")
                cnt = {}
                for tt, c in cls_of.values():
                    if tt == t: cnt[c] = cnt.get(c, 0) + 1
                self.ctx.log(f"CENSUS t{t} now: " + ", ".join(f"{k} {cnt[k]}" for k in self.CEN_KEYS if cnt.get(k))
                             + (" | waiting longest: " + ", ".join(f"bot{i} {c} {d:.0f} s" for d, i, c in idle[:6]) if idle else ""))

    def line(self, now):
        S = self.ctx.stats; out = []
        for t in (1, 2):
            A = self.acc[t]; n = max(1, A["n"])
            tk = [r for r in self.tank.values() if r[4] == t and r[2] > 1]
            mpm = sum(r[1] for r in tk) / max(1e-6, sum(r[2] for r in tk) * SAMPLE_S / 60.0) if tk else 0.0
            still = sum(r[3] for r in tk) / max(1, sum(r[2] for r in tk)) if tk else 0.0
            away = sum(r[6] for r in tk) / max(1, sum(r[2] for r in tk)) if tk else 0.0
            pts = ", ".join(f"{cp} {P[1] / P[0]:.1f} men" + (f" {P[3] / P[4]:.1f} m {100 * P[2] / P[4]:.0f}% bunched" if P[4] else "")
                            for (tt, cp), P in sorted(self.pt.items()) if tt == t and P[0] and P[1] / P[0] >= 1.0)
            cn = max(1, self.cen_n.get(t, 0)); cen = ", ".join(f"{k} {self.cen[t].get(k, 0) / cn:.1f}" for k in self.CEN_KEYS if self.cen[t].get(k))
            out.append(f"t{t}: spacing {A['spacing'] / n:.1f} m, bunched {100 * A['bunched'] / n:.0f}%, exposed {100 * A['exp_y'] / max(1, A['exp_n']):.0f}% of {A['exp_n']},"
                       f" deaths {S.get('deaths_team%d' % t, 0)}, points held avg {A['own'] / max(1, A['own_n']):.1f}, tanks {len(tk)}: {mpm:.0f} m/min, still {100 * still:.0f}%, away {100 * away:.0f}%"
                       + (f" | own points: {pts}" if pts else "") + (f" | men avg: {cen}" if cen else "")
                       + ((" | men inside the capture radius per own point: " + ", ".join(f"{nm_} {A.get(q_, 0) / A[q_ + '_n']:.2f} ({A[q_ + '_n']} samples)" for q_, nm_ in (("rad", "calm"), ("radc", "contested")) if A.get(q_ + "_n"))) if (A.get("rad_n") or A.get("radc_n")) else ""))
        mins = (now - (self.t0 or now)) / 60.0
        sysm = " ".join(f"{k}={S.get(k, 0)}" for k in SYS_KEYS)
        sw = " ".join(f"{k}={'on' if v else 'off'}" for k, v in self.switches.items())
        return f"{mins:.1f} min | " + " | ".join(out) + f" | {sysm} | switches {sw}"

    def final(self, now):
        self.ctx.log("SCORECARD " + self.line(now))
