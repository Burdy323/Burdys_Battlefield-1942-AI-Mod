"""s8t490 CMDSETTLE - a squad finishes what it was sent to do
FACTS [V 'CMD tN sqN' lines of six rounds 12-21, the USER's Alpenfestung round with them]: a defending squad got another point 5-11 times in 15 minutes, half of the orders lasted 35-60 s, 53-72 % of the changes led back to one of
its last two points: at 03:22:26 squad 1 went from the bridge to the mill and squad 5 from the mill to the bridge. An attacking squad on Goodwood was sent to escoville, emieville, cagny, back to escoville and to troarn in 2.5
minutes (300-900 m each). One attack that stalled shuffled ALL squads (Foy 04:24:43: four new targets at once). [V code]: the greedy loop of commander._plan gives the keep bonus only while a point still lacks men or has known
enemies, a squad's own place counts as 'covered' by the squads that are locked for MIN_TASK_S, and a report of two enemies that comes and goes moves a point's need between 0 and 1.3.
RULE [D] (after the greedy loop, for the squads it moved; an order to a garrison, a raid, a free capture, help for another squad are not touched):
 own -> own point: only when the other point is short of squads (its need, the highest of the last NEED_S) and his own has one to spare or is much less in need; or his own is quiet and the other is not (up to the defence cap);
 attack -> attack: not before he had the time to walk there (way / WALK_MPS + GO_S, GO_MAX_S at most), unless that attack stalled, the other point is worth BETTER more, or his men came back much nearer to the other one;
 attack -> own point: in that time only when known enemies are at it and it is short; own point -> attack: a team that attacks all out always, else only a squad to spare."""
from collections import Counter
from . import switches as _sw490c
ON = _sw490c.flag("cmdsettle", True)
GOWAY_ON, STALLHOME_ON = _sw490c.flag("goway", True), _sw490c.flag("stallhome", True)   # s8t506
NEED_S, WALK_MPS, GO_S, GO_MAX_S, BETTER, OWN_BETTER, NEAR_F, NEAR_M, LOG_N = 45.0, 3.0, 60.0, 240.0, 1.0, 0.6, 0.5, 150.0, 60


class Settle:
    def __init__(self, ctx): self.ctx = ctx; self.nh = {}; self.due = {}
    def want(self, t, need, pic, now):
        """-> {point: squads it is worth}"""
        W = {}
        for c, n in need.items():
            if pic[c]["owner"] == t:
                h = self.nh.setdefault((t, c), []); h.append((now, n)); h[:] = [q for q in h if now - q[0] <= NEED_S]; n = max(q[1] for q in h)
            W[c] = 0 if n <= 0.0 else max(1, int(n + 0.5))
        return W
    # s8t506 GOWAY. FACT [V audit, offline call and 85 CMDSETTLE lines of 16 logs]: 'the time to walk there' was 65 s for every way (776 m: 240 s by the rule): the distance was asked for when the order was given, but 'dist' holds only the squads
    # free to be sent, and one with a new order is held MIN_TASK_S. Changes from attack to attack peaked at 65-69 s; 83 of 120 came before the squad could be there. RULE [D] (switch goway): the commander notes the way with the order
    # STALLHOME. FACT [V audit, g527 03:42:50-03:45:16]: 'stalled' also let a squad go to a quiet point of its own; with one enemy point left it was sent back after 30 s: 27 squads in 17 rounds, 14 of them to a point without a known
    # enemy. RULE [D] (switch stallhome): a stalled attack frees a squad for another point to take, for an own one only as before ('called back': short of men, enemies known there)
    def _keep(self, key, k, v): self.due[key] = (k, v); return v
    def _due(self, t, s, dist, now):
        """until when the squad is on its way to / busy at the point it attacks"""
        k = (s["task"][1], s["t_task"]); q = self.due.get((t, s["id"]))
        if q is None or q[0] != k:
            d = dist.get((s["id"], k[0]))
            if d is None and GOWAY_ON:   # s8t506 GOWAY: a new order's squad is not among those 'dist' is made for: the way noted with the order
                w_ = s.get("way"); d = w_[1] if w_ is not None and w_[0] == k else None
                if d is None: return s["t_task"] + GO_MAX_S / 2   # (not known: asked again next time)
                return self._keep((t, s["id"]), k, s["t_task"] + min(GO_MAX_S, d / WALK_MPS + GO_S))
            q = self.due[(t, s["id"])] = (k, min(s["t_task"] + GO_MAX_S, now + (d or 0.0) / WALK_MPS + GO_S))
        return q[1]
    def _go(self, t, s, A, B, now, cnt, W, prio, pic, dist, push, gar, bh, siege, cap, stalled):
        """may the squad go from A to B? -> why"""
        oa, ob = pic[A]["owner"] == t, pic[B]["owner"] == t; gain = prio.get(B, 0.0) - prio.get(A, 0.0); short, spare = W[B] - cnt[B], cnt[A] - 1 - W[A]
        if B in gar: return "garrison"
        if oa and ob:
            if W[A] <= 0 < W[B] and cnt[B] < cap: return "his point is quiet"
            return "short" if short > 0 and (spare >= 0 or gain > OWN_BETTER or short > 1 - spare) else ""
        if oa: return "attack" if push or spare >= 0 or gain > OWN_BETTER else ""
        if A in siege or (bh is not None and A != bh): return "siege / beachhead"
        if stalled(A) and not (STALLHOME_ON and ob): return "stalled"
        if gain > BETTER: return "much better"
        a, b = dist.get((s["id"], A)), dist.get((s["id"], B))
        if not ob and a is not None and b is not None and b < NEAR_F * a and a - b > NEAR_M: return "nearer"
        if now >= self._due(t, s, dist, now): return "had his time"
        return "called back" if ob and short > 0 and pic[B]["enemy_w"] > 0 else ""
    def apply(self, t, now, S, out, free, need, prio, pic, dist, push=False, gar=(), bh=None, siege=(), cap=99, stalled=lambda c: False):
        """out = {squad id: point} of the greedy loop, free = the squads it placed; takes back the moves the rule does not allow"""
        if not ON: return 0
        W = self.want(t, need, pic, now); P = {}; mv = []
        for s in S.values():
            if not s["members"]: continue
            a, B = s["task"], out.get(s["id"])
            if a and a[0] == "attack" and a[1] in pic: self._due(t, s, dist, now)
            if s["id"] in free and a and B is not None and a[1] != B and a[1] in need and B in need and (a[0] == "attack") == (pic[a[1]]["owner"] != t): P[s["id"]] = a[1]; mv.append((s, a[1], B))
            elif B is not None: P[s["id"]] = B
        cnt = Counter(P.values()); n = 0
        for s, A, B in sorted(mv, key=lambda q: prio.get(q[1], 0.0) - prio.get(q[2], 0.0)):
            why = self._go(t, s, A, B, now, cnt, W, prio, pic, dist, push, gar, bh, siege, cap, stalled)
            if why: cnt[A] -= 1; cnt[B] += 1; self.ctx.inc("cmd_settle_go"); continue
            out[s["id"]] = A; n += 1; self.ctx.inc("cmd_settle_keep")
            if self.ctx.stats.get("cmd_settle_log", 0) < LOG_N and self.__dict__.setdefault("_lg", {}).get((t, s["id"])) != (A, B):
                self._lg[(t, s["id"])] = (A, B); self.ctx.inc("cmd_settle_log")
                self.ctx.log(f"CMDSETTLE t{t} sq{s['id']} stays with {s['task'][0]} {A} ({now - s['t_task']:.0f} s old; {cnt[A]} squads for {W[A]}) - not {B} ({cnt[B]} squads for {W[B]}, value {prio.get(B, 0.0) - prio.get(A, 0.0):+.1f})")
        return n
