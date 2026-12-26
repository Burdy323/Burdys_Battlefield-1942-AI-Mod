"""s8t339 PER-MAP SWITCH TRIALS (USER 2026-12-04, item 4: a new rule that clearly hurts on one map is switched off there by itself).
FACT: the unstuck rules of s8t335 - s8t338 were made from Foy / Omaha / Iwo evidence; on another map a rule can make men stick more (a pit jump in a
trench maze, a rescan in a crowd) and only the developer could see it.
RULE [D] (switch swtrial): on a map whose men on foot are stuck START_SHARE % of the time or more (the stuck ledger's round totals, last 3 rounds),
one switch of ELIGIBLE (unstuck rules read after the level is known) at a time is tried: brain starts alternate ON / OFF (a block = one brain start;
the flag is read once at start); rounds with MIN_FOOT_S+ bot-seconds on foot count. With MIN_ROUNDS rounds in both: OFF is KEPT for this map when its
pooled stuck share is KEEP_RATIO x ON's or less, KEEP_PP percentage points lower, AND every OFF round on its own is under ON's pooled share (review
s8t339: three rounds each from different brains are noisy - the stuck ledger's own remedies start and stop between them); else the rule stays ON.
Then the next switch. A switch the user set to 0 in switches.txt is never trialled. The overlay changes only this brain's reading of switches.txt.
Verdicts are not for good (review s8t339): an OFF verdict is tried again after VERDICT_RETRY rounds, every verdict when the build fingerprint changes
(brain code / the map's build.json - an update or a map rebuild, brainlib/breaker.fingerprint) or the rules version (RULE). A trial ends 'stays ON'
after MAX_STARTS brain starts, and its OFF phase is skipped while NOROUND_MAX starts in a row brought no round totals (no stuck ledger).
Maps/<key>/sw_trial.json; SWTRIAL log lines; a section of audit_report.txt."""
import os, json, time

ELIGIBLE = ("pitjump", "wedgerot", "wedgesortn", "rescan", "n3dblkwalk", "lastopenall", "rescidle", "kitstuckuse")
START_SHARE, MIN_FOOT_S, MIN_ROUNDS, MAX_STARTS = 1.0, 600.0, 5, 20   # [D] START_SHARE in %
KEEP_RATIO, KEEP_PP = 0.7, 0.3                                        # [D]
VERDICT_RETRY, NOROUND_MAX = 20, 3                                     # [D] review s8t339
RULE = 509   # s8t509: 5 rounds each instead of 3 - drawn from the real shares of 35 maps, a switch that does nothing got an OFF verdict in 6-24 % of the trials with 3


class SwTrial:
    def __init__(self, lvl, sw, log=print, here=None):
        self.lvl, self.sw, self.log = lvl, sw, log; self.path = os.path.join(lvl, "sw_trial.json"); self.ov = {}
        try: d = json.load(open(self.path))
        except (OSError, ValueError): d = {}
        if not isinstance(d, dict) or d.get("_ver") != 1: d = {"_ver": 1}
        fp = None
        if here:
            try:
                from .breaker import fingerprint as _fp; fp = _fp(here, lvl)
            except Exception: fp = None
        if d.get("rule") != RULE or (fp and d.get("fp") and d.get("fp") != fp):
            if d.get("verdict"): log(f"SWTRIAL {'new rules' if d.get('rule') != RULE else 'new build (an update / a map rebuild)'}: earlier verdicts cleared - tried again")
            d["verdict"] = {}; d["data"] = {}; d["cur"] = None; d["phase"] = None; d["rule"] = RULE
        if fp: d["fp"] = fp
        for k_, v_ in (("verdict", {}), ("data", {}), ("cur", None), ("hist", []), ("phase", None), ("vr", {}), ("rounds", 0), ("noround", 0)): d.setdefault(k_, v_)
        for n, v in list(d["verdict"].items()):   # an OFF verdict is tried again after VERDICT_RETRY rounds
            if v == "off" and d["rounds"] - d["vr"].get(n, d["rounds"]) >= VERDICT_RETRY:
                d["verdict"].pop(n, None); d["vr"].pop(n, None); d["data"].pop(n, None); log(f"SWTRIAL {n}: OFF verdict {VERDICT_RETRY} rounds old - tried again")
        self.d = d

    def _share(self, s, p): return 100.0 * s / p if p > 0 else 0.0

    def overlay(self):
        """at brain start, right after the level is known: OFF verdicts + this block's trial phase -> switches.values() of this brain"""
        d = self.d; vals = self.sw.values(); ov = {}
        for n, v in d["verdict"].items():
            if v == "off" and vals.get(n, "1").strip() != "0": ov[n] = "0"
        h = d["hist"][-3:]
        hs = self._share(sum(q[0] for q in h), sum(q[1] for q in h)) if h else 0.0
        if d["cur"] is None and len(h) >= 2 and hs >= START_SHARE:
            nxt = next((n for n in ELIGIBLE if n not in d["verdict"] and vals.get(n, "1").strip() != "0"), None)
            if nxt: d["cur"] = nxt; d["data"][nxt] = {"on": [0.0, 0.0, 0], "off": [0.0, 0.0, 0], "starts": 0, "on_r": [], "off_r": []}; self.log(f"SWTRIAL {nxt}: trial starts (stuck {hs:.1f} % of on-foot time over the last {len(h)} rounds)")
        c = d["cur"]
        if c is not None and d["data"].get(c, {}).get("starts", 0) >= MAX_STARTS:   # review s8t339: ended here too (round_end may never come)
            d["verdict"][c] = "on"; d["vr"][c] = d["rounds"]; d["cur"] = None; d["phase"] = None; self.log(f"SWTRIAL {c}: not enough rounds in {MAX_STARTS} starts - stays ON"); c = None
        if c is not None:
            dt = d["data"].setdefault(c, {"on": [0.0, 0.0, 0], "off": [0.0, 0.0, 0], "starts": 0, "on_r": [], "off_r": []})
            ph = "off" if d.get("phase") == "on" else "on"
            if dt["on"][2] >= MIN_ROUNDS and dt["off"][2] < MIN_ROUNDS: ph = "off"
            elif dt["off"][2] >= MIN_ROUNDS and dt["on"][2] < MIN_ROUNDS: ph = "on"
            if ph == "off" and d.get("noround", 0) >= NOROUND_MAX:   # review s8t339: no round totals came for a while (no stuck ledger?) - no blind OFF blocks
                ph = "on"; self.log(f"SWTRIAL {c}: {d['noround']} starts without round totals - this block ON")
            d["phase"] = ph; dt["starts"] += 1
            if ph == "off": ov[c] = "0"
        d["noround"] = d.get("noround", 0) + 1
        vals.update(ov); self.ov = ov; self._save()
        self.log(f"SWTRIAL start: verdicts {d['verdict'] or 'none'}; " + (f"trial {c} block {d['data'][c]['starts']} {d['phase'].upper()} (rounds on {d['data'][c]['on'][2]}, off {d['data'][c]['off'][2]})" if c else "no trial running")
                 + (f"; switched off for this map: {sorted(k for k, v in ov.items())}" if ov else ""))
        return ov

    def round_end(self, tot_s, tot_p):
        d = self.d; out = []
        if tot_p <= 0: return out
        d["noround"] = 0; d["rounds"] = d.get("rounds", 0) + 1
        d["hist"].append([round(tot_s), round(tot_p)]); d["hist"] = d["hist"][-12:]
        c = d["cur"]
        if c is not None and d.get("phase") in ("on", "off") and tot_p >= MIN_FOOT_S:
            dt = d["data"][c]; q = dt[d["phase"]]; q[0] += tot_s; q[1] += tot_p; q[2] += 1
            dt.setdefault(d["phase"] + "_r", []).append(round(self._share(tot_s, tot_p), 3))
            on, off = dt["on"], dt["off"]
            if on[2] >= MIN_ROUNDS and off[2] >= MIN_ROUNDS:
                s_on, s_off = self._share(on[0], on[1]), self._share(off[0], off[1])
                every_ = all(x < s_on for x in dt.get("off_r") or [s_off])
                v = "off" if (s_off <= KEEP_RATIO * s_on and s_on - s_off >= KEEP_PP and every_) else "on"
                d["verdict"][c] = v; d["vr"][c] = d["rounds"]; d["cur"] = None; d["phase"] = None
                out.append(f"SWTRIAL {c}: stuck {s_on:.2f} % with it, {s_off:.2f} % without (OFF rounds {dt.get('off_r')}) -> "
                           + ("OFF on this map (from the next start; tried again after %d rounds or an update / rebuild)" % VERDICT_RETRY if v == "off" else "stays ON"))
        if c is not None and d["cur"] == c and d["data"][c]["starts"] >= MAX_STARTS:
            d["verdict"][c] = "on"; d["vr"][c] = d["rounds"]; d["cur"] = None; d["phase"] = None; out.append(f"SWTRIAL {c}: not enough rounds in {MAX_STARTS} starts - stays ON")
        self._save()
        for l in out: self.log(l)
        return out

    def _save(self):
        try:
            tmp = self.path + ".tmp"; json.dump(self.d, open(tmp, "w"), indent=1); os.replace(tmp, self.path)
        except OSError: pass

    def report(self):
        d = self.d; L = [f"Switch trials on this map (brainlib/swtrial.py): verdicts " + (", ".join(f"{k} {v.upper()}" for k, v in d["verdict"].items()) or "none")]
        c = d.get("cur")
        if c:
            dt = d["data"].get(c) or {}
            L.append(f"  running: {c} - this brain {(d.get('phase') or '?').upper()}; ON {dt.get('on', [0, 0, 0])[2]} rounds {self._share(*dt.get('on', [0, 0, 0])[:2]):.2f} % stuck, OFF {dt.get('off', [0, 0, 0])[2]} rounds {self._share(*dt.get('off', [0, 0, 0])[:2]):.2f} %")
        else:
            h = d["hist"][-3:]; L.append(f"  no trial running (starts at {START_SHARE:.1f} % stuck; last rounds {self._share(sum(q[0] for q in h), sum(q[1] for q in h)) if h else 0.0:.2f} %)")
        L.append(f"  eligible: {', '.join(ELIGIBLE)}; OFF verdicts are tried again after {VERDICT_RETRY} rounds or an update / map rebuild; switch swtrial 0 = no trials and no overlay; delete sw_trial.json to start afresh")
        return L
