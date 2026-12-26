"""s8t508 BOMBLEARN (USER 2026-12-23: 'shouldn't the self-auditor correct the bombers attacks on the howitzers?').
FACTS [V 90 round logs]: (1) a bomb's fall was learned only when WG_MIN_N = 8 bombs of one weapon landed in ONE round and the samples lived in memory:
Breguet14Bombs got there in 1 of 27 rounds, Breguet14Blank 0 of 18, Albatros 0 of 15 -> always aimed with the default 15 although 14.0-14.5 was measured every
round. (2) where a bomb fell (long / right of the aim point) was written to the log and never used: bf110 +18 m long round after round.
RULES [D]: every bomb of a bot gives its fall; every RUN (the bombs one plane let go within RUN_S) its mean error against the point it was sent to, less the
correction it already flew with. Both are kept per mod and bomb weapon in FILE over all rounds (the last KEEP). The fall is used from G_MIN bombs on. The error is
used from B_MIN runs on, only when its median is B_M or more AND twice its own uncertainty; the aim moves by it, at most B_MAX. Not counted: bombs that burst at
their own plane, a target that moved, a run let go far off its solution (the last-height release, up to 45 m off by design) - no aim point mends those.
The correction looks at the last RKEEP runs only, and it is checked too: WORSE_N runs in a row that would have been nearer without it -> all but those runs are forgotten
([V round w541]: 15 m learned for the Caudron while its steering was still at fault; mended the same day, the plane would have flown on with a wrong correction).
BOMBAUDIT lines (every AUDIT_S and at the round's end): bombs, share within the bomb's radius, median miss, bursts at the own plane, correction in use."""
import json, math, os, time
from . import switches as _sw
try: ON = _sw.flag("bomblearn", True)
except Exception: ON = True
FILE = "bomb_learned.json"
KEEP, G_MIN, G_SPREAD, B_MIN, B_M, B_MAX, RUN_S, PRED_L, PRED_R, STILL_MS, AUDIT_S = 40, 5, 0.25, 6, 4.0, 25.0, 4.0, 20.0, 25.0, 1.0, 300.0
RKEEP, WORSE_N, WORSE_M = 12, 3, 2.0
OWN_T_S, OWN_UP_M = 0.9, 12.0   # a burst this soon after the release and this high above the target = at the own plane

def med(L):
    q = sorted(L); n = len(q); return 0.5 * (q[(n - 1) // 2] + q[n // 2])

class BombLearn:
    def __init__(self, ctx, path=None, mod=None):
        if mod is None:
            try:
                from . import level as _lv; mod = str(_lv.CURRENT.get("mod") or "unknown").lower()
            except Exception: mod = "unknown"
        self.ctx, self.mod = ctx, mod; self.path = path or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), FILE)
        self.all, self.runs, self.now_, self.said, self.t_audit = {}, {}, {}, {}, None; self.worse = {}
        try:
            if os.path.exists(self.path):
                with open(self.path, encoding="utf-8") as f: d = json.load(f)
                if isinstance(d, dict): self.all = d
        except Exception as e_: ctx.log(f"BOMBLEARN {FILE} unreadable {e_!r} - starting empty")
        n = len(self.all.get(mod) or {})
        if n: ctx.log(f"BOMBLEARN {n} bomb types known for mod {mod} ({FILE})")
    def row(self, w, make=False):
        M = self.all.setdefault(self.mod, {}) if make else (self.all.get(self.mod) or {})
        return M.setdefault(w, {"g": [], "al": [], "cr": []}) if make else (M.get(w) or {})
    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f: json.dump(self.all, f, indent=1, sort_keys=True)
            os.replace(tmp, self.path)
        except Exception as e_:
            self.ctx.inc("bomblearn_save_exc"); (self.ctx.stats.get("bomblearn_save_exc", 0) <= 2) and self.ctx.log(f"BOMBLEARN save failed {e_!r}")
    def g(self, w):
        """learned fall of bomb weapon w (m/s2) or None"""
        L = sorted(self.row(w).get("g") or ()); n = len(L)
        return med(L) if n >= G_MIN and L[(3 * n) // 4] - L[n // 4] <= 2 * G_SPREAD * med(L) else None
    def bias(self, w):
        """-> (long, right) m the bombs of w fall beside the point they are sent to; 0 where that is not clear yet"""
        out = []
        for k in ("al", "cr"):
            L = self.row(w).get(k) or []; n = len(L); v = 0.0
            if n >= B_MIN:
                m = med(L); se = 1.2533 * 1.4826 * med([abs(x - m) for x in L]) / math.sqrt(n)
                if abs(m) >= B_M and abs(m) > 2.0 * se: v = max(-B_MAX, min(B_MAX, m))
            out.append(v)
        return tuple(out)
    def shift(self, w, x, z, tx, tz, now):
        """-> (tx, tz, (long, right) moved): the point a plane at (x, z) is sent to so that its bombs fall on (tx, tz)"""
        self.close(now); bl, br = self.bias(w); d = math.hypot(tx - x, tz - z)
        if (not bl and not br) or d < 1.0: return tx, tz, (0.0, 0.0)
        ux, uz = (tx - x) / d, (tz - z) / d
        if self.said.get(w) != (round(bl), round(br)):
            self.said[w] = (round(bl), round(br)); self.ctx.log(f"BOMBLEARN {w}: falls {bl:+.0f} m long {br:+.0f} m right of the aim ({len(self.row(w).get('al') or ())} runs) - the aim moves by {-bl:+.0f} / {-br:+.0f} m")
        self.ctx.inc("bomblearn_shift"); return tx - bl * ux - br * uz, tz - bl * uz + br * ux, (-bl, -br)
    def impact(self, bot, bw, p, v, ip, t_, g_, al, cr, now):
        """one bomb of a bot (rounds._bomb_impact): launch p, v, impact ip, fall time t_, fall g_ (None = not measurable), al / cr = m long / right of the aim"""
        w = bw["wname"]; S = self.now_.setdefault(w, dict(n=0, near=0, own=0, miss=[], al=[], cr=[])); S["n"] += 1; ay = bw["aim"][1]
        if t_ < OWN_T_S and ip[1] > ay + OWN_UP_M: S["own"] += 1; self.ctx.inc("bomb_own_burst"); return "own"
        dd = math.hypot(al, cr); S["miss"].append(dd); S["al"].append(al); S["cr"].append(cr); S["near"] += dd <= bw.get("rb", 15.0)
        if g_ is not None: L = self.row(w, True)["g"]; L.append(round(g_, 2)); del L[:-KEEP]
        self.close(now); R = self.runs.get(bot)
        if R is None or R["w"] != w: R = self.runs[bot] = dict(w=w, t0=now, t=now, al=[], cr=[], pl=[], pr=[], sh=bw.get("sh") or (0.0, 0.0), mv=False)
        g = float(bw.get("g") or 15.0); vh = math.hypot(v[0], v[2]); h = max(0.0, p[1] - ay); tI = (v[1] + math.sqrt(v[1] * v[1] + 2.0 * g * h)) / g; dx, dz = p[0] + v[0] * tI - bw["aim"][0], p[2] + v[2] * tI - bw["aim"][2]; ux, uz = v[0] / vh, v[2] / vh
        R["t"] = now; R["al"].append(al); R["cr"].append(cr); R["pl"].append(dx * ux + dz * uz); R["pr"].append(dx * uz - dz * ux); R["mv"] = R["mv"] or float(bw.get("mv") or 0.0) > STILL_MS
        return "run"
    def close(self, now, force=False):
        """runs whose last bomb fell RUN_S ago: their mean error is one sample"""
        for bot in [b for b, R in self.runs.items() if force or now - R["t"] > RUN_S]:
            R = self.runs.pop(bot); m = lambda k: sum(R[k]) / len(R[k])
            if not R["mv"] and abs(m("pl") - R["sh"][0]) <= PRED_L and abs(m("pr") - R["sh"][1]) <= PRED_R:
                q = self.row(R["w"], True)
                for k, s in (("al", R["sh"][0]), ("cr", R["sh"][1])):
                    q[k].append(round(m(k) - s, 1)); del q[k][:-RKEEP]; B = self.worse; b_ = (R["w"], k)
                    B[b_] = B.get(b_, 0) + 1 if s and abs(m(k)) > abs(m(k) - s) + WORSE_M else 0
                    if B[b_] >= WORSE_N: del q[k][:-WORSE_N]; B[b_] = 0; self.ctx.inc("bomblearn_dropped"); self.ctx.log(f"BOMBLEARN {R['w']}: the correction of {s:+.0f} m ({'long' if k == 'al' else 'right'}) made {WORSE_N} runs worse - dropped")
                self.ctx.inc("bomblearn_run")
            else: self.ctx.inc("bomblearn_run_moving" if R["mv"] else "bomblearn_run_offline")
            self.save()
    def audit(self, now, final=False):
        if self.t_audit is None: self.t_audit = now
        if not final and now - self.t_audit < AUDIT_S: return
        self.t_audit = now; self.close(now, force=final)
        for w, S in sorted(self.now_.items()):
            if not S["n"]: continue
            f = len(S["miss"]); g = self.g(w); bl, br = self.bias(w)
            self.ctx.log(f"BOMBAUDIT {w}: {S['n']} bombs" + (f", {S['near'] * 100 // f} % within the blast radius, median miss {med(S['miss']):.0f} m (long {med(S['al']):+.0f}, right {med(S['cr']):+.0f})" if f else "")
                         + f", {S['own']} burst at the own plane | learned fall {('%.1f' % g) if g else '-'}, correction {-bl:+.0f} / {-br:+.0f} m from {len(self.row(w).get('al') or ())} runs")
        if final: self.now_ = {}

def of(ctx):
    """the one learner of this brain (None = switch off)"""
    if not ON: return None
    L = ctx.__dict__.get("bomb_learner")
    if L is None: L = ctx.bomb_learner = BombLearn(ctx)
    return L
