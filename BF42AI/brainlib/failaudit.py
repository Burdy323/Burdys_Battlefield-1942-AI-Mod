"""s8t339 FAILURE LEDGER (USER 2026-12-04, item 1 of the self-sufficiency list: the stuck ledger for more failure kinds).
The stuck ledger (brainlib/stuckaudit.py) books men who push without moving. Many failures are no stuck: a walk to a gun that times out in a
trench maze, a final approach that stops 2 m short of the entry, a kit walk that ends short, a gunner who sits and never fires.
FACT [V Broodseinde 2026-12-03]: ~115 MG-nest picks a round, 12 entries - 57 'walk timeout', 14 'final approach timeout', 7 'no route'.

SUBJECTS [D]:
 gun   per gun (position, 1 m) and team: tries (walks that ended in an entry or a reach failure), entries, failures by cause (walk timeout / final
       approach / no route / building map), deaths on the way (not a reach failure); 'silent' = a gunner seated SILENT_S+ with an enemy known within
       SILENT_M and no round fired (report only).
 kit   per kit position: tries, took, failures by cause (walk short / no path / time limit / refused).
 more  this round's counters of the run-time code with 'stall' / 'stuck' / 'unreach' / 'noway' in their name (swims, vehicle drivers, hold slots
       ...): report only - their code has its own fallbacks.
PROBLEM a subject with >= PROB_TRIES tries over >= PROB_ROUNDS rounds whose success share is PROB_SHARE or less (tries decay DECAY per round).
REMEDIES (switch selffix as the stuck ledger; one rung at a time per subject, MAX_TRIALS at once):
 gun   'more_time'    walk / final approach time x2 - first when walk timeouts lead
       'entry_target' straight at the entry (no rear point first), E pressed from reach + ENTRY_EXTRA_M - first when final approach timeouts lead
       'gun_off'      this team sends nobody to that gun (also at once when 'no route' leads) - kept until the rules change or OFF_RETRY rounds pass
 kit   'kit_near'     a walk that ends within NEAR_KIT_M goes straight on to the kit (was: given up at 3 m) - first when 'walk short' leads
       'kit_off'      nobody walks to that kit (until the rules change or OFF_RETRY rounds)
 A trial runs TRIAL_ROUNDS rounds with >= TRIAL_MIN tries; KEPT when the success share reaches KEEP_GAIN x the share before and KEEP_ABS more (or
 every try succeeded), else REVERTED and the next rung is tried later. Subjects with every rung tried (or off) are 'unresolved' (report bundle).
Maps/<key>/fail_audit.json; a section of audit_report.txt; FAILAUDIT log lines. Switch failaudit."""
import os, json, math, time

PROB_TRIES, PROB_ROUNDS, PROB_SHARE = 6.0, 2, 0.34     # [D]
# s8t509 WHYFADE. FACT [V fail_audit.json of 35 maps]: tries fade by the round, their causes did not - for 146 of 275 guns the causes counted were 1.5 x the failures still counted, so what failed long ago chose the remedy; 'building map' (he stood in a house / trench
# route) had no remedy order of its own and got more time first, which cannot help a man who stands (more_time: 6 kept, 14 taken back). RULE (switch whyfade): causes fade with the tries, never more of them than failures; 'building map' -> another way in, then no gun
try:
    from . import switches as _sw509; WHYFADE_ON = _sw509.flag("whyfade", True)
except Exception: WHYFADE_ON = True
# s8t509 WALKRULES. FACT [V w560, Broodseinde]: the walking rules led every man away from the guns at (600,820) and (598,840); the ledger answered with 'gun_off' for the first (12 rounds without a try) and would have kept it with the fault
# gone. RULE [D]: the ledger holds the number of the walking rules it was counted under (WALK); another number: every gun that is failing starts fresh - counts, tried remedies, trials and 'gun_off' dropped, remedies that proved themselves stay.
try: WALK = sum(n for s, n in (("wayin", 1), ("freshdeck", 2), ("otherway", 4), ("ladderlink", 8), ("hoplink", 16)) if _sw509.flag(s, True))
except Exception: WALK = 0
TRIAL_ROUNDS, TRIAL_MIN, MAX_TRIALS = 3, 4.0, 6        # [D]
KEEP_GAIN, KEEP_ABS = 1.5, 0.15                        # [D]
OFF_RETRY, DECAY, KEEP_SUBJ = 12, 0.85, 400            # [D]
SILENT_S, SILENT_M = 60.0, 150.0                       # [D]
ENTRY_EXTRA_M, NEAR_KIT_M = 0.5, 5.0                   # [D]
GUN_RUNGS = ("more_time", "entry_target", "gun_off")
# s8t340 REAR BLOCKED (USER 2026-12-04 'Yes fix the notes you'd change'). FACT [V Broodseinde 2026-12-04]: 94 gun walks ended 'no open cell near the
# rear point' - the gun stands in ground the walking map shuts, a fact about the map's data, not about any start; it was booked 'no route', whose
# only rung is gun_off (nobody sent for OFF_RETRY rounds). Now its own cause 'rear blocked': first 'entry_target' (gunuse then searches open
# ground REARFB_FAR_M round the entry instead of REARFB_M and walks straight in), then 'more_time', then gun_off. Switch fanorear (0 = as before).
# Review s8t340: only while gunuse's rear fallback (switch gunrearfb) is on too - without it entry_target / more_time cannot change such a walk;
# the rule version follows the switches (339 = the old ledger, nothing lifted), and the 339 -> 340 step lifts gun 'off' remedies only (no kit
# rule changed).
try:
    from . import switches as _sw40
    RB_ON = _sw40.flag("fanorear", True) and _sw40.flag("gunrearfb", True)
except Exception: RB_ON = True
RULE = 340 if RB_ON else 339   # s8t340: new rules - a gun 'off' kept under 339 is tried again


def _rule_lifts(rm):
    """an 'off' remedy kept under older rules is tried again; review s8t340: a kit_off kept under 339 stays (the 340 rules changed gun causes only)"""
    r_ = rm.get("rule")
    if r_ == RULE: return False
    return not ({r_, RULE} == {339, 340} and rm.get("rung") == "kit_off")   # second review: either way (a switch turned off again too)
KIT_RUNGS = ("kit_near", "kit_off")


def gun_cause(why):
    w = (why or "").lower()
    if w.startswith("walk timeout") or w == "timeout": return "walk timeout"
    if w.startswith("final approach"): return "final approach"
    if w.startswith("no open cell"): return "rear blocked" if RB_ON else "no route"   # s8t340 (RB_ON)
    if w.startswith("no route"): return "no route"
    if w.startswith("stood") and "building" in w: return "building map"
    if w.startswith("stood still") and "on the walk" in w: return "walk stall"   # s8t342 GWSTILL (gunuse): such walks ran on into 'walk timeout' before
    return None   # taken / enemy near / refused / noentry: no reach failure


def kit_cause(why):
    w = (why or "").lower()
    if "short of the kit" in w: return "walk short"
    if w.startswith("no path"): return "no path"
    if w.startswith("time limit"): return "time limit"
    if w.startswith("still on the ground"): return "refused"
    return None   # gone / no kit module


class FailAudit:
    def __init__(self, ctx, lvl, fix=True, perc=None, gunner=None, hits=None, log=None):
        self.ctx, self.lvl, self.fix, self.perc, self.gunner, self.hits = ctx, lvl, fix, perc, gunner, hits
        self.log = log or ctx.log; self.path = os.path.join(lvl, "fail_audit.json")
        try: d = json.load(open(self.path))
        except (OSError, ValueError): d = {}
        if not isinstance(d, dict) or d.get("_ver") != 1: d = {"_ver": 1}
        for k_, v_ in (("rounds", 0), ("subj", {}), ("rem", {}), ("tried", {}), ("more", {})): d.setdefault(k_, v_)
        self.d = d; self.cur = {}; self.sil = {}; self.t = 0.0; self.rules_g = {}; self.rules_k = {}
        for k, rm in list(d["rem"].items()):   # an 'off' kept under older rules or long enough ago: tried again
            if rm.get("rung") in ("gun_off", "kit_off") and ((rm.get("state") == "kept" and (_rule_lifts(rm) or d["rounds"] - rm.get("r1", 0) >= OFF_RETRY))
                                                            or (RB_ON and rm.get("rung") == "gun_off" and rm.get("state") == "trial" and rm.get("rule") != RULE)):   # s8t340: + a gun_off still on trial under older rules
                d["rem"].pop(k, None); d["tried"].pop(k, None); self.log(f"FAILAUDIT {rm.get('rung')} at {k} lifted ({'new rules' if (_rule_lifts(rm) or rm.get('state') == 'trial') else str(OFF_RETRY) + ' rounds'}) - tried again")
        if (d.get("rule") or 339) != RULE:
            # s8t340 (FACT [V Broodseinde 2026-12-04 23:33:54]: 'TRIAL gun_off at gun|2|600,820 ... causes {'no route': 62}' - every one a 'no open cell' walk, booked
            # 'no route' by the 339 mapping). Second review: only the gun cause that moved is touched - 339 -> 340: a gun's 'no route' count cannot be split
            # into real 'no route' and 'no open cell' walks, so it is dropped (tries / successes and every other cause kept); 340 -> 339 (a switch turned
            # off): 'rear blocked' folds back into 'no route' (its 339 name). Kit causes did not change. A 339 ledger has no 'rule' key (= 339).
            n_ = 0
            for v_ in d["subj"].values():
                w_ = v_.get("why")
                if v_.get("kind") != "gun" or not isinstance(w_, dict): continue
                if RULE == 340 and "no route" in w_: w_.pop("no route"); n_ += 1
                elif RULE == 339 and "rear blocked" in w_: w_["no route"] = w_.get("no route", 0) + w_.pop("rear blocked"); n_ += 1
            if n_: self.log(f"FAILAUDIT rules {d.get('rule') or 339} -> {RULE}: " + (f"the 'no route' counts of {n_} guns dropped (339 booked 'no open cell' walks there)" if RULE == 340 else f"'rear blocked' of {n_} guns counted as 'no route' again"))
            d["rule"] = RULE
        if d.get("walk", 0) != WALK: self._walk_rules(d)
        self._rebuild()
        nt = sum(1 for r in d["rem"].values() if r.get("state") == "trial"); nk = sum(1 for r in d["rem"].values() if r.get("state") == "kept")
        self.log(f"FAILAUDIT start: {d['rounds']} rounds counted, {len(d['subj'])} subjects, remedies on trial {nt}, kept {nk} (remedies {'on' if fix else 'record only'})")

    def _walk_rules(self, d):
        """s8t509 WALKRULES (rule at WALK)"""
        n = 0
        for k, v in list(d["subj"].items()):
            rm = d["rem"].get(k)
            if v.get("kind") != "gun" or rm is not None and rm.get("state") == "kept" and rm.get("rung") != "gun_off": continue
            if rm is None and not d["tried"].get(k) and self._share(v) > PROB_SHARE: continue
            d["subj"].pop(k); d["rem"].pop(k, None); d["tried"].pop(k, None); n += 1
        for k, rm in list(d["rem"].items()):
            if rm.get("rung") == "gun_off" and k not in d["subj"]: d["rem"].pop(k); d["tried"].pop(k, None); n += 1
        self.log(f"FAILAUDIT walking rules {d.get('walk', 0)} -> {WALK}: {n} failing guns counted afresh"); d["walk"] = WALK

    def _rebuild(self):
        self.rules_g = {}; self.rules_k = {}
        if not self.fix: return
        for k, rm in self.d["rem"].items():
            s = self.d["subj"].get(k) or {}; p = s.get("pos") or [0.0, 0.0]
            if s.get("kind") == "gun": self.rules_g.setdefault((s.get("team"), round(p[0]), round(p[1])), set()).add(rm["rung"].replace("gun_", ""))
            elif s.get("kind") == "kit": self.rules_k[(round(p[0]), round(p[1]))] = rm["rung"].replace("kit_", "")

    # ---------------- what the walkers ask
    def gun_rules(self, team, gx, gz):
        """-> set of 'more_time' / 'entry_target' / 'off' acting on this team's walks to the gun at (gx, gz)"""
        if not self.rules_g: return ()
        for a in (0, -1, 1):
            for c in (0, -1, 1):
                r = self.rules_g.get((team, round(gx) + a, round(gz) + c))
                if r: return r
        return ()

    def kit_rule(self, x, z):
        if not self.rules_k: return None
        for a in (0, -1, 1):
            for c in (0, -1, 1):
                r = self.rules_k.get((round(x) + a, round(z) + c))
                if r: return r
        return None

    # ---------------- record
    def _c(self, key, kind, pos, team=None):
        c = self.cur.get(key)
        if c is None: c = self.cur[key] = {"kind": kind, "pos": [round(float(q), 1) for q in pos], "team": team, "t": 0, "ok": 0, "why": {}, "dead": 0, "silent": 0}
        return c

    def _froze(self, t0, now):
        """review s8t339: did the world freeze (pause / the quit, brainlib/freeze.py) while this walk ran? The walkers' timers run on through a
        freeze (the quit froze ~30 s, longer than the 15 s final approach), so such a time-out is no reach failure"""
        if getattr(self.ctx, "frozen", False) or self.__dict__.get("_fz0") is not None: return True
        t0 = t0 if t0 is not None else now - 120.0
        return any(e >= t0 - 1.0 for s, e in self.__dict__.get("frz", ()))

    def on_gun(self, what, i, w, outcome, why, now):
        """gunuse listener (pick / mounted / abandon / died)"""
        inf = w.get("inf") or {}; p = inf.get("pos")
        if not p: return
        team = self.hits.team.get(i) if self.hits is not None else None
        key = f"gun|{team}|{p[0]:.0f},{p[2]:.0f}"
        if outcome == "abandon" and gun_cause(why) and self._froze(w.get("t0"), now): self.ctx.inc("fa_frozen_skip"); return
        c = self._c(key, "gun", (p[0], p[2]), team)
        if outcome == "mounted": c["t"] += 1; c["ok"] += 1
        elif outcome == "died": c["dead"] += 1
        elif outcome == "abandon":
            cs = gun_cause(why)
            if cs: c["t"] += 1; c["why"][cs] = c["why"].get(cs, 0) + 1

    def on_kit(self, i, pl, ok, why, now):
        """kitpick end listener"""
        if pl.get("x") is None: return
        key = f"kit|{pl['x']:.0f},{pl['z']:.0f}"
        if not ok and kit_cause(why) and self._froze(pl.get("t0"), now): self.ctx.inc("fa_frozen_skip"); return
        c = self._c(key, "kit", (pl["x"], pl["z"]))
        if ok: c["t"] += 1; c["ok"] += 1; return
        cs = kit_cause(why)
        if cs: c["t"] += 1; c["why"][cs] = c["why"].get(cs, 0) + 1

    def frz_tick(self, now):
        """the freeze intervals _froze() reads - every main-loop pass (second review: its own call from bf42brain, so a breaker trip of the
        silent-gunner tick cannot stop it)"""
        fz_ = bool(getattr(self.ctx, "frozen", False)); z0 = self.__dict__.get("_fz0")
        if fz_ and z0 is None: self._fz0 = now
        elif not fz_ and z0 is not None:
            self._fz0 = None; L = self.__dict__.setdefault("frz", []); L.append((z0, now)); L[:] = [q for q in L if now - q[1] < 900.0][-20:]

    def tick(self, now):
        """silent gunners (report only, every 2 s)"""
        if now - self.t < 2.0 or self.gunner is None: return
        self.t = now
        if getattr(self.ctx, "frozen", False): return
        st = getattr(self.gunner, "st", None) or {}
        for i in [i for i in self.sil if i not in st]: self.sil.pop(i, None)
        for i, s in list(st.items()):
            sp = s.get("sp")
            if not sp or not sp.get("pos"): continue
            q = self.sil.get(i)
            if q is None or q[0] is not s: self.sil[i] = [s, now, float(s.get("shots") or 0.0), False]; continue
            if q[3]: continue
            if float(s.get("shots") or 0.0) > q[2] + 0.5: q[1] = now; q[2] = float(s.get("shots") or 0.0); continue
            if now - q[1] < SILENT_S: continue
            team = self.hits.team.get(i) if self.hits is not None else None; gx, gz = sp["pos"][0], sp["pos"][2]
            near = any(not isinstance(e, tuple) and now - m[3] < 8.0 and math.hypot(m[0] - gx, m[2] - gz) <= SILENT_M for e, m in ((getattr(self.perc, "mem", None) or {}).get(team) or {}).items())
            if near:
                q[3] = True; c = self._c(f"gun|{team}|{gx:.0f},{gz:.0f}", "gun", (gx, gz), team); c["silent"] += 1; self.ctx.inc("fa_silent")
                if self.ctx.rn("fa_silent") <= 20: self.log(f"FAILAUDIT silent gunner bot{i} at ({gx:.0f},{gz:.0f}): {now - q[1]:.0f} s seated, an enemy known within {SILENT_M:.0f} m, no round fired")

    # ---------------- round end
    def round_end(self, now, why="round"):
        try: return self._round_end(now, why)
        finally: self.cur = {}

    def _round_end(self, now, why):
        d = self.d; S = d["subj"]
        more = {}
        try:
            for k in list(self.ctx.stats):
                if any(w in k for w in ("stall", "stuck", "unreach", "noway")) and not k.startswith(("selfaudit", "fa_")):
                    n = self.ctx.rn(k)
                    if n: more[k] = n
        except Exception: pass
        if not self.cur and not more: return []
        d["rounds"] += 1; R = d["rounds"]
        d["more"] = dict(sorted(more.items(), key=lambda e: -e[1])[:24])
        for v in S.values():
            v["t"] *= DECAY; v["ok"] *= DECAY
            if WHYFADE_ON:   # s8t509
                n_ = sum(v["why"].values()); f_ = min(DECAY, max(0.0, v["t"] - v["ok"]) / n_) if n_ > 0 else 1.0
                v["why"] = {a: round(q * f_, 2) for a, q in v["why"].items() if q * f_ >= 0.05}
        for k, c in self.cur.items():
            v = S.get(k)
            if v is None: v = S[k] = {"kind": c["kind"], "pos": c["pos"], "team": c["team"], "t": 0.0, "ok": 0.0, "why": {}, "r": 0, "last": 0, "dead": 0, "silent": 0}
            v["t"] += c["t"]; v["ok"] += c["ok"]; v["dead"] = v.get("dead", 0) + c["dead"]; v["silent"] = v.get("silent", 0) + c["silent"]
            for w_, n_ in c["why"].items(): v["why"][w_] = v["why"].get(w_, 0) + n_
            if c["t"] > 0: v["r"] += 1; v["last"] = R
        if len(S) > KEEP_SUBJ:
            keep = set(sorted(S, key=lambda k_: -S[k_]["t"])[:KEEP_SUBJ]) | set(d["rem"])
            for k_ in list(S):
                if k_ not in keep: del S[k_]
        out = []
        if self.fix: out += self._trials(R) + self._new(R)
        self._rebuild()
        try:
            tmp = self.path + ".tmp"; json.dump(d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.path)
        except OSError as e: self.log(f"FAILAUDIT fail_audit.json not written {e!r}")
        top = sorted(self.cur.items(), key=lambda e: -(e[1]["t"] - e[1]["ok"]))[:6]
        self.log(f"FAILAUDIT {why} end ({R} rounds): " + "; ".join(f"{k} {c['ok']}/{c['t']} {c['why'] or ''}" for k, c in top if c["t"]) + (" | " + "; ".join(out) if out else ""))
        return out

    def _share(self, v): return (v["ok"] / v["t"]) if v.get("t", 0) > 0 else 1.0

    def _trials(self, R):
        d = self.d; out = []
        for k, rm in list(d["rem"].items()):
            if rm.get("state") != "trial": continue
            c = self.cur.get(k) or {"t": 0, "ok": 0}; rm["tt"] += c["t"]; rm["to"] += c["ok"]; rm["tr"] += 1
            if rm["rung"] in ("gun_off", "kit_off"):
                rm["state"] = "kept"; rm["r1"] = R; out.append(f"KEPT {rm['rung']} at {k} (nobody is sent; tried again after {OFF_RETRY} rounds or new rules)"); continue
            if rm["tr"] < TRIAL_ROUNDS or rm["tt"] < TRIAL_MIN:
                if rm["tr"] < 2 * TRIAL_ROUNDS: continue
                if rm["tt"] <= 0: rm["state"] = "kept"; rm["r1"] = R; out.append(f"KEPT {rm['rung']} at {k} (no more tries: the walks went elsewhere)"); continue
            after = rm["to"] / max(rm["tt"], 1e-6)
            if rm["to"] >= rm["tt"] - 1e-6 or (after >= KEEP_GAIN * rm["base"] and after - rm["base"] >= KEEP_ABS):
                rm["state"] = "kept"; rm["r1"] = R; rm["after"] = round(after, 3); self.ctx.inc("fa_kept")
                out.append(f"KEPT {rm['rung']} at {k}: success {100 * rm['base']:.0f} % -> {100 * after:.0f} %")
            else:
                d["tried"].setdefault(k, []).append(rm["rung"]); del d["rem"][k]; self.ctx.inc("fa_reverted")
                out.append(f"REVERTED {rm['rung']} at {k}: success {100 * rm['base']:.0f} % -> {100 * after:.0f} %")
        return out

    def _new(self, R):
        d = self.d; S = d["subj"]; out = []
        active = sum(1 for r in d["rem"].values() if r.get("state") == "trial")
        cand = [k for k, v in S.items() if k not in d["rem"] and v["t"] >= PROB_TRIES and v["r"] >= PROB_ROUNDS and v["last"] == R and self._share(v) <= PROB_SHARE]
        for k in sorted(cand, key=lambda k_: -(S[k_]["t"] - S[k_]["ok"])):
            if active >= MAX_TRIALS: break
            v = S[k]; tried = set(d["tried"].get(k, ())); top = max(v["why"].items(), key=lambda e: e[1])[0] if v["why"] else None
            if v["kind"] == "gun":
                order = ["gun_off"] if top == "no route" else (["entry_target", "more_time", "gun_off"] if top in ("final approach", "rear blocked") else
                                                               (["entry_target", "gun_off"] if top == "walk stall" or (WHYFADE_ON and top == "building map") else list(GUN_RUNGS)))   # s8t340: + rear blocked; s8t342: + walk stall (more time cannot help a stall)
            else:
                order = ["kit_near", "kit_off"] if top == "walk short" else ["kit_off"]
            rung = next((r for r in order if r not in tried), None)
            if rung is None: continue
            d["rem"][k] = {"rung": rung, "state": "trial", "r0": R, "base": round(self._share(v), 3), "tt": 0.0, "to": 0.0, "tr": 0, "rule": RULE}
            active += 1; self.ctx.inc("fa_trial")
            out.append(f"TRIAL {rung} at {k}: success {100 * self._share(v):.0f} % of {v['t']:.0f} tries, causes {v['why']}")
        return out

    def unresolved(self):
        d = self.d; out = []
        for k, v in d["subj"].items():
            rm = d["rem"].get(k)
            if rm and rm.get("rung") in ("gun_off", "kit_off"): out.append(f"{k}: given up ({rm['rung']}) after {', '.join(d['tried'].get(k, [])) or 'no other rung'}")
            elif not rm and v.get("last") == d["rounds"] and v["t"] >= PROB_TRIES and self._share(v) <= PROB_SHARE and set(d["tried"].get(k, ())) >= set(GUN_RUNGS if v["kind"] == "gun" else KIT_RUNGS):
                out.append(f"{k}: every remedy tried, success still {100 * self._share(v):.0f} %")
        return out

    def report(self):
        d = self.d; S = d["subj"]; L = [f"Failure ledger (brainlib/failaudit.py, {d['rounds']} rounds): gun / kit walks that end without an entry / pick-up (tries decay {100 * (1 - DECAY):.0f} % a round)"]
        for k in sorted(S, key=lambda k_: -(S[k_]["t"] - S[k_]["ok"]))[:20]:
            v = S[k]; rm = d["rem"].get(k); rs = ""
            if rm: rs = f" | remedy {rm['rung']} {rm['state']}" + (f" ({rm['tr']}/{TRIAL_ROUNDS} rounds, {100 * rm['base']:.0f} % before)" if rm["state"] == "trial" else "")
            if d["tried"].get(k): rs += f" | tried, did not help: {', '.join(d['tried'][k])}"
            L.append(f"  {k} at ({v['pos'][0]:.0f},{v['pos'][1]:.0f}): {v['ok']:.1f} of {v['t']:.1f} tries succeeded, causes {v['why'] or '-'}, deaths on the way {v.get('dead', 0)}, silent gunners {v.get('silent', 0)}{rs}")
        if d.get("more"): L.append("  last round's stall / stuck counters (report only): " + ", ".join(f"{k} {n}" for k, n in d["more"].items()))
        u = self.unresolved()
        if u: L.append("  unresolved (in the report bundle): " + "; ".join(u[:12]))
        L.append("  switches: failaudit (this ledger), selffix (remedies); delete fail_audit.json to start afresh")
        return L
