"""s8t441 BORDERLEARN: what a round teaches about the border of the map (switch borderlearn, 0 = off).
USER 2026-12-13: 'make it so the brain can learn from this and future mistakes aren't made without requiring you to fix them map to map.'
Three lessons, none of them tied to a map:
 1. TURNS (every map, learned_calib.json '<plane>|edge'): how many metres wider a real border turn of this plane type gets than the brain reckoned
    (note_turn, called by air.edge_guard_b when the turn is over). The guard adds that to its margin (extra, at most EXTRA_MAX). A crew that stayed
    OVER_S or longer outside adds STEP_M at once and takes OVER_CUT seconds off the time attackers may spend outside ('<plane>|edgeout').
 2. UNKNOWN DEADLY GROUND (Maps/<level>/border_learned.json 'out'): men who lose health step by step in a flying / driving / floating vehicle that is
    not hit, and nobody shot them, are outside for the game. FACT [V BF1942.exe, bounds.py]: the damage begins 10 s after the crossing, so every spot
    from 9 s before their first loss on was outside. Those spots (R_OUT) join the border of this map from that moment on and in every later round.
 3. GROUND THAT IS NOT DEADLY ('safe'): SAFE_N men who stayed SAFE_S outside the known border without losing health -> those spots are inside; a
    learned 'out' spot is dropped the first time somebody lives there that long.
    s8t490 BORDERDEEP (switch borderdeep). FACTS [V Maps/*/border_learned.json]: one crew that lost health for another reason (fire on board) put 22 'deadly' spots 30-280 m INSIDE the border of FH Alpenfestung (10 on Crete): walls in the air
    over the Axis airfield, every plane that took off there circled. RULE: a spot more than DEEP_M inside the border of the level's files counts only after a second loss there (DEEP_N); nearer to it one is enough, as before.
Each crew that is lost or stays too long outside writes one BORDERLOSS line: where, how long, what the guard was doing."""
import collections, json, math, os
try:
    from . import switches as _sw
    ON = _sw.flag("borderlearn", True)
except Exception: ON = True
STEP_S, KEEP_S = 0.5, 26.0
OVER_S = 9.0                            # [V] the game counts 10 s; from 9 s on it was luck
EXTRA_MAX, STEP_M = 60.0, 20.0          # [D] never a big avoidance distance (USER 2026-12-10)
OVER_CUT, OUT_BACK = 2.0, 0.25          # [D]
DRAIN_N, DRAIN_HP, HIT_FREE_S = 4, 8.0, 9.0   # [D] health losses in a row / their sum (of 30) / no hit on him this long
BIG_LOSS = 0.5                          # [D] one loss bigger than this share of the sum = a blast (grenade, flak), not the border's steady drain
BEFORE_S = 9.0                          # [V] 10 s of grace, 1 s spare
R_OUT, R_SAFE = 30.0, 30.0
SAFE_S, SAFE_N = 22.0, 2
MAX_SPOTS = 400
DEEP_M, DEEP_N = 60.0, 2                # [D] s8t490 BORDERDEEP
try: DEEP_ON = _sw.flag("borderdeep", True)
except Exception: DEEP_ON = True

class BorderLearn:
    def __init__(self, ctx, veh, lvl, bnd):
        self.ctx, self.veh, self.bnd = ctx, veh, bnd; self.T = {}; self._t = 0.0; self.hot = set(); self.done = {}; self.turns = 0
        self.fp = os.path.join(lvl, "border_learned.json"); self.d = {"ver": 1, "out": [], "safe": [], "events": []}
        try:
            q = json.load(open(self.fp))
            if q.get("ver") == 1: self.d.update(q)
        except (OSError, ValueError): pass
        self.apply()
        if self.d["out"] or self.d["safe"]:
            ctx.log(f"BORDERLEARN {len(self.d['out'])} spots learned as out of bounds on this map, {sum(s[3] >= SAFE_N for s in self.d['safe'])} as safe"
                    + (f", {sum(not self.counts(s) for s in self.d['out'])} of them deep inside the border wait for a second loss" if DEEP_ON else ""))
    def cal(self): return self.ctx.__dict__.setdefault("crew_cal", {})
    # -- lesson 1: the turns of each plane type
    def extra(self, tpl):
        c = self.cal().get((tpl, "edge")) if ON else None
        return 0.0 if not c or c[1] < 2 else max(0.0, min(EXTRA_MAX, float(c[0])))
    def out_cut(self, tpl):
        c = self.cal().get((tpl, "edgeout")) if ON else None
        return 0.0 if not c else max(0.0, float(c[0]))
    def note_turn(self, tpl, reckoned, real, out_s):
        if not ON or not tpl: return
        e = max(-40.0, min(120.0, reckoned - real)); c = self.cal().get((tpl, "edge")); n = int(c[1]) if c else 0
        v = e if n == 0 else c[0] + (0.5 if e > c[0] else 0.2) * (e - c[0])   # wider than thought: learned fast, forgotten slowly
        self.cal()[(tpl, "edge")] = [round(min(EXTRA_MAX, v), 1), min(n + 1, 5), 0]; self.turns += 1; self.ctx.inc("border_turn_learn")
        o = self.cal().get((tpl, "edgeout"))
        if o and 0.0 <= out_s < OVER_S - 2.0 and o[0] > 0.0:   # s8t509: a turn that stayed inside gives time back as well (it never did: 10 of 23 types stood at 5 s)
            self.cal()[(tpl, "edgeout")] = [round(max(0.0, o[0] - OUT_BACK), 2), o[1], 0]
    def overstay(self, tpl):
        c = self.cal().get((tpl, "edge")); n = int(c[1]) if c else 0; v = min(EXTRA_MAX, max(0.0, c[0] if c else 0.0) + STEP_M)
        self.cal()[(tpl, "edge")] = [round(v, 1), max(2, n), 0]; o = self.cal().get((tpl, "edgeout"))
        self.cal()[(tpl, "edgeout")] = [round(min(5.0, (o[0] if o else 0.0) + OVER_CUT), 2), 1, 0]; return v
    # -- lessons 2 and 3: the ground
    def counts(self, s):
        """s8t490 BORDERDEEP: learned spot s = [x, z, radius, losses] is used as out of bounds"""
        return not DEEP_ON or s[3] >= DEEP_N or self.bnd is None or not hasattr(self.bnd, "dist0") or self.bnd.dist0(s[0], s[1]) <= DEEP_M
    def apply(self):
        if self.bnd is not None and hasattr(self.bnd, "learned"): self.bnd.learned([s[:3] for s in self.d["out"] if self.counts(s)], [s[:3] for s in self.d["safe"] if s[3] >= SAFE_N])
    def save(self):
        self.d["events"] = self.d["events"][-30:]; self.d["out"] = self.d["out"][-MAX_SPOTS:]; self.d["safe"] = self.d["safe"][-MAX_SPOTS:]
        try:
            with open(self.fp + ".tmp", "w") as f: json.dump(self.d, f, indent=0)
            os.replace(self.fp + ".tmp", self.fp)
        except OSError as e: self.ctx.log(f"BORDERLEARN not saved: {e!r}")
    def tick(self, now, st_of, hp, last_hit):
        """once per loop (works every STEP_S): st_of = bot -> its flight (air.st), hp = health.hp, last_hit = hits.last_hit"""
        if not ON or now - self._t < STEP_S or getattr(self.ctx, "frozen", False): return
        self._t = now; B = self.bnd; hot = set(); seen = set()
        for i, b in self.ctx.bots.items():
            x, z, root = b.get("x"), b.get("z"), b.get("veh")
            if x is None or z is None or b.get("dying") == 1: continue
            if root in (None, "0", "0x00000000"): root = None
            W = self.veh.v.get(root) if root else None; seen.add(i); r = self.T.get(i)
            if r is None or r["sol"] != b.get("sol"):
                if r is not None: self.lost(i, r, now)
                r = self.T[i] = dict(sol=b.get("sol"), q=collections.deque(), hp=[], since=None, vh=[], over=False)
            q = r["q"]; h = hp.get(i); known = B is not None and B.out0(x, z); air = bool(W and (W.get("spd") or W.get("speed") or 0.0) > 12.0)
            q.append((now, x, z, known, root)); r["name"] = W.get("name") if W else None; r["air"] = air or r.get("air", False); r["st"] = st_of.get(i) or r.get("st")
            while q and now - q[0][0] > KEEP_S: q.popleft()
            if not known: r["since"] = None
            elif r["since"] is None: r["since"] = now
            if h is not None and (not r["hp"] or h[2] > r["hp"][-1][0]):
                r["hp"].append((h[2], h[0])); r["hp"] = r["hp"][-60:]
            if W is not None and W.get("hp") is not None:
                if not r["vh"] or r["vh"][-1][1] != W["hp"] or r["vh"][-1][2] != root: r["vh"].append((now, W["hp"], root)); r["vh"] = r["vh"][-12:]
            r["hit"] = (last_hit.get(i) or (0.0,))[0]
            if W is not None and ((r["since"] is not None and now - r["since"] > 6.0) or self.drain(r, now)[0] >= 1): hot.add(i)
            if W is not None and r["since"] is not None and now - r["since"] >= OVER_S and not r["over"] and st_of.get(i) is not None: r["over"] = True; self.event(i, r, now, "still flying")
            if B is not None and now - q[0][0] >= SAFE_S and B.out(x, z) and not b.get("inv"): self.safe(i, r, now, h)
        for i in [k for k in self.T if k not in seen]: self.lost(i, self.T.pop(i), now)
        self.hot = hot
    def drain(self, r, now):
        """(number of health losses, their sum, time of the first) of the last KEEP_S that nothing explains: not hit, the vehicle not hit either"""
        n = 0; s = 0.0; t0 = None; big = 0.0
        for a, b in zip(r["hp"], r["hp"][1:]):
            if b[0] < now - KEEP_S or b[1] >= a[1] - 0.05: continue
            if any(v[0] > a[0] - 2.0 and v[0] < b[0] + 1.0 for v in r["vh"][1:]) or abs(r.get("hit", 0.0) - b[0]) < 2.5: return 0, 0.0, None
            n += 1; s += a[1] - b[1]; big = max(big, a[1] - b[1]); t0 = a[0] if t0 is None else t0
        if n >= DRAIN_N and big > BIG_LOSS * s: return 1, s, t0
        return n, s, t0
    def lost(self, i, r, now):
        if not r["q"]: return
        n, s, t0 = self.drain(r, now); out = now - r["since"] if r["since"] is not None else 0.0; root = r["q"][-1][4]
        if root is None: return
        if out >= OVER_S - 1.0:
            if not r["over"]: self.event(i, r, now, "lost")
            return
        if not r.get("air") or n < DRAIN_N or s < DRAIN_HP or now - r.get("hit", 0.0) < HIT_FREE_S or t0 is None: return
        if any(v[0] > t0 - 2.0 for v in r["vh"][1:]): return
        if self.done.get(root, -1e9) > now - 10.0: return
        self.done[root] = now; new = []; again = set()
        for t, x, z, known, rt in r["q"]:
            if t < t0 - BEFORE_S or rt != root: continue
            if any(math.hypot(x - o[0], z - o[1]) < 0.6 * R_OUT for o in self.d["out"] + new):
                for o in self.d["out"]:   # s8t490 BORDERDEEP: a second loss over a known spot
                    if o not in new and id(o) not in again and math.hypot(x - o[0], z - o[1]) < 0.6 * R_OUT: again.add(id(o)); o[3] += 1
                continue
            new.append([round(x, 1), round(z, 1), R_OUT, 1])
        if not new and not again: return
        for o in new: self.d["safe"] = [p for p in self.d["safe"] if math.hypot(p[0] - o[0], p[1] - o[1]) > R_SAFE]
        self.d["out"] += new; self.d["events"].append([round(now), "unknown ground", r.get("name"), round(r["q"][-1][1]), round(r["q"][-1][2])]); self.apply(); self.save(); self.ctx.inc("border_ground_learn")
        self.ctx.log(f"BORDERLOSS bot{i} {r.get('name')} died at ({r['q'][-1][1]:.0f},{r['q'][-1][2]:.0f}) without a hit ({n} health losses, {s:.0f} of 30) where the map data says inside"
                     f" - {len(new)} spots along its last {now - t0 + BEFORE_S:.0f} s are out of bounds for this map from now on")
    def event(self, i, r, now, what):
        st = r.get("st") or {}; q = r["q"]; t_in = r["since"]; a = next((p for p in q if p[0] >= t_in), q[-1]); far = min((self.bnd.dist(p[1], p[2]) for p in q if p[0] >= t_in), default=0.0)
        tpl = st.get("tpl"); v = self.overstay(tpl) if tpl and r.get("air") else None; self.ctx.inc("border_loss")
        if tpl and r.get("air") and getattr(self, "on_loss", None) is not None:   # s8t470 TURNLEARN: a loss out of bounds teaches a steeper border turn
            try: self.on_loss(tpl, now - t_in, what)
            except Exception as e_: self.ctx.log(f"BORDERLOSS TURNLEARN lesson failed {e_!r}")
        self.d["events"].append([round(now), what, r.get("name"), round(a[1]), round(a[2])]); self.save()
        self.ctx.log(f"BORDERLOSS bot{i} {r.get('name')} {what}: {now - t_in:.0f} s out of bounds since ({a[1]:.0f},{a[2]:.0f}), now ({q[-1][1]:.0f},{q[-1][2]:.0f}), up to {-far:.0f} m outside; flight phase {st.get('phase')},"
                     f" border turn {'on' if st.get('edge_dir') is not None else 'off'}, wanted: {st.get('why')}" + (f" - {tpl} keeps {v:.0f} m more from now on" if v is not None else ""))
    def safe(self, i, r, now, h):
        if not r["hp"] or r["hp"][-1][0] < now - 6.0 or any(b[1] < a[1] - 0.05 for a, b in zip(r["hp"], r["hp"][1:]) if b[0] > now - SAFE_S): return
        P = [p for p in r["q"] if p[0] >= now - SAFE_S]
        if not P or now - P[0][0] < SAFE_S - 2.0 or any(not self.bnd.out(p[1], p[2]) for p in P): return
        hit = [o for o in self.d["out"] if any(math.hypot(p[1] - o[0], p[2] - o[1]) < o[2] for p in P)]; chg = bool(hit)
        if hit: self.d["out"] = [o for o in self.d["out"] if o not in hit]
        new = False
        for p in P[::8]:
            if not p[3]: continue
            new = True
            o = next((o for o in self.d["safe"] if math.hypot(p[1] - o[0], p[2] - o[1]) < R_SAFE), None)
            if o is None: self.d["safe"].append([round(p[1], 1), round(p[2], 1), R_SAFE, 1, str(r["sol"])])
            elif o[4] != str(r["sol"]): o[3] += 1; o[4] = str(r["sol"]); chg = chg or o[3] == SAFE_N
        r["q"].clear()
        if new and not chg: self.save()
        if chg: self.apply(); self.save(); self.ctx.inc("border_safe_learn"); self.ctx.log(f"BORDERLEARN bot{i} lived {SAFE_S:.0f} s at ({P[-1][1]:.0f},{P[-1][2]:.0f}) unharmed: that ground is in bounds ({len(hit)} learned spots dropped)")
