"""s8t498 TOPKILLER (USER 'trace the road to the Mill and the Panther'). FACTS [V brain logs FH Alpenfestung-1945, server rounds 12-21 23:47 / 12-22 00:06 / 00:31]: one PantherG crew (bot31) had a part in 14 Allied vehicle
losses in 9 min, nearly all with one round from 120-250 m, from the ground behind the mill. In 23 of 31 kill lines an Allied crew had picked the killer as a target in the last minute, a round went at it in 7; one AT soldier hunted it in 14 min.
No Allied bomb run was ever flown at a vehicle: air.bomb_target takes a squad's standing request first, a new one goes out every 60 s and stands 60 s, so on a contested map the pilots' own choice (known enemy vehicles) never came
up: 18 of 18 dives at 'request .. Lumbermill_Cpoint'. The squads' tank requests took the enemy vehicle NEAREST to the point, never the dangerous one.
RULE [D]: an enemy vehicle that knocked out KILL_N different vehicles of ours within KILL_KEEP_S is a top killer. While our team knows its place (seen, or it killed again, within KILL_SEEN_S) it comes first: for a pilot with bombs (at
most KILL_RUNS runs at one time, none with our own men within KILL_OWN_M of it) and for the tanks the commander sends.
s8t507 COUNTERBAT. FACTS [V 4 Amiens rounds, scratch guns.py / slope3.py]: the German howitzers 680-860 m behind the slope killed most of the French there and lost no hit point in any round; only a tank's main gun was ever counted as a
killer, and every French bomb run went to the front. RULE [D] (switch counterbat): a man lost within a shell's blast at the time it lands counts for the gun that fired it. A gun that cost us CB_N men within KILL_KEEP_S is found by its fire:
one pilot with bombs at a time (CB_RUNS) goes for it, after the top killers above and before the squads' requests, while it fired within CB_FIRE_S."""
import math
from . import switches as _sw

KILLERS_ON = _sw.flag("topkiller", True)
COUNTERBAT_ON, CB_N, CB_RUNS, CB_FIRE_S = _sw.flag("counterbat", True), 4, 1, 30.0
KILL_N, KILL_KEEP_S, KILL_SEEN_S, KILL_RUNS, KILL_RUN_S, KILL_OWN_M = 2, 240.0, 20.0, 2, 45.0, 25.0


class Killers:
    def __init__(self, ctx, crew): self.ctx, self.crew = ctx, crew; self.k = {}; self.seen = {}; self.runs = {}; self.said = set(); self.sh = []; self.men = {}; self.fire_t = {}

    def shell(self, root, team, x, z, R, t_land, now):
        """s8t507 COUNTERBAT: a howitzer / mortar (vehicle root) of `team` fired at (x, z), the shell lands at t_land"""
        dw = getattr(self.ctx, "deathwhy", None)   # s8t509
        if dw is not None: v_ = self.crew.veh.v.get(root) or {}; dw.impact(str(v_.get("name") or "howitzer") + " shell", team, x, z, R, t_land, (v_.get("x"), v_.get("z")))
        if not COUNTERBAT_ON or team not in (1, 2): return
        self.sh = [q for q in self.sh if now - q[5] < 4.0][-60:]; self.sh.append((root, team, x, z, R, t_land)); self.fire_t[root] = now

    def lost(self, t, x, z, now):
        """a man of team t died at (x, z): credited to the enemy shell that landed there just now"""
        if not COUNTERBAT_ON: return
        c = [((q[2] - x) ** 2 + (q[3] - z) ** 2, q[0]) for q in self.sh if q[1] == 3 - t and -1.0 <= now - q[5] <= 2.5 and (q[2] - x) ** 2 + (q[3] - z) ** 2 <= (q[4] + 3.0) ** 2]
        if not c: return
        r = min(c)[1]; M = self.men.setdefault((t, r), []); M[:] = [q for q in M if now - q <= KILL_KEEP_S] + [now]; self.ctx.inc("killer_shell_men")
        if len(M) >= CB_N and (t, r, len(M) // CB_N) not in self.said:
            self.said.add((t, r, len(M) // CB_N)); v = self.crew.veh.v.get(r) or {}; self.ctx.log(f"COUNTERBAT t{t}: the {v.get('name')} at ({v.get('x') or 0:.0f},{v.get('z') or 0:.0f}) cost us {len(M)} men in {KILL_KEEP_S:.0f} s")

    def batteries(self, t, now):
        """-> [(men, vehicle row)] of the enemy guns that cost team t CB_N men and still fire, the worst first"""
        out = []
        for (tt, r), M in self.men.items():
            v = self.crew.veh.v.get(r); n = sum(1 for q in M if now - q <= KILL_KEEP_S) if tt == t else 0
            if n >= CB_N and v is not None and now - self.fire_t.get(r, -1e9) <= CB_FIRE_S and self.crew.veh.alive(v) and (v.get("crew") or v.get("pcrew")) and self.crew.own_team(v) not in (None, 0, t): out.append((n, v))
        return sorted(out, key=lambda q: -q[0]) if COUNTERBAT_ON else []

    def shot(self, i, victim, now):
        """bot i's main gun hit vehicle 'victim' (row): called for every round that hurt it"""
        if not KILLERS_ON or (victim.get("hp") or 0.0) > 0.0: return
        W = self.crew.vehicle_of_bot(i); ti, tv = self.crew.team(i), self.crew.own_team(victim)
        if W is None or tv in (None, 0) or tv == ti: return
        K = self.k.setdefault(W["root"], {}); self.seen[(tv, W["root"])] = now
        old = K.get(victim["root"]); K[victim["root"]] = (now, tv)
        if old is None or now - old[0] > 5.0:   # two guns / two lines for one wreck count once
            n = self.count(W["root"], tv, now); self.ctx.inc("killer_kills")
            if n >= KILL_N and (W["root"], n) not in self.said:
                self.said.add((W["root"], n)); self.ctx.log(f"TOPKILLER t{tv}: enemy {W.get('name')} (bot{i}) at ({W['x']:.0f},{W['z']:.0f}) knocked out {n} of our vehicles in {KILL_KEEP_S:.0f} s")

    def count(self, root, t, now): return sum(1 for q in (self.k.get(root) or {}).values() if q[1] == t and now - q[0] <= KILL_KEEP_S)

    def tick(self, now):
        """once per loop: the team's sightings of the vehicles that killed"""
        if not self.k: return
        for r in [r for r, K in self.k.items() if r not in self.crew.veh.v or all(now - q[0] > KILL_KEEP_S for q in K.values())]: self.k.pop(r); [self.seen.pop(q, None) for q in ((1, r), (2, r))]
        for t in (1, 2):
            kn = self.crew.veh.known.get(t) or {}
            for r in self.k:
                e = kn.get(r)
                if e: self.seen[(t, r)] = max(e[0], self.seen.get((t, r), -1e9))

    def top(self, t, now):
        """-> [(kills, vehicle row)] of the enemy's top killers whose place team t knows, most kills first"""
        if not KILLERS_ON: return []
        out = []
        for r in self.k:
            v = self.crew.veh.v.get(r); n = self.count(r, t, now)
            if n < KILL_N or v is None or not self.crew.veh.alive(v) or not (v.get("crew") or v.get("pcrew")) or self.crew.own_team(v) in (None, 0, t): continue
            if now - self.seen.get((t, r), -1e9) <= KILL_SEEN_S: out.append((n, v))
        return sorted(out, key=lambda q: -q[0])

    HUNT_M, HUNT_NEAR_M = 220.0, 80.0   # [D] AT men: a top killer is hunted from this far (others vehicles.VHUNT_M 150) and counts this much nearer than it is
    def roots(self, t, now):
        """the top killers team t can go for now, as a set of vehicle roots (AT men, vehicles.VehFight.hunt)"""
        return {v["root"] for _, v in self.top(t, now)} if KILLERS_ON else set()
    def bomb(self, i, t, now):
        """-> the vehicle row pilot i shall bomb, or None"""
        bt_ = self.batteries(t, now); rs_ = {v["root"] for _, v in bt_}; busy_ = {j for r in rs_ for j, t0 in (self.runs.get(r) or {}).items() if now - t0 <= KILL_RUN_S}
        for n, v in self.top(t, now) + bt_:
            if v["root"] in rs_ and i not in busy_ and len(busy_) >= CB_RUNS: self.ctx.inc("killer_bat_full"); continue   # s8t507: one pilot at a time, the others stay with the front
            R = self.runs.setdefault(v["root"], {})
            for j in [j for j, t0 in R.items() if now - t0 > KILL_RUN_S]: R.pop(j)
            if i not in R and len(R) >= KILL_RUNS: self.ctx.inc("killer_bomb_full"); continue
            if any(b.get("x") is not None and self.crew.team(j) == t and j != i and b.get("kind") == 2 and b.get("veh") in (None, "0x00000000", "0") and math.hypot(b["x"] - v["x"], b["z"] - v["z"]) < KILL_OWN_M for j, b in self.ctx.bots.items()):
                self.ctx.inc("killer_bomb_own"); continue
            R[i] = now; self.ctx.inc("killer_bomb"); self.ctx.log(f"TOPKILLER t{t}: pilot bot{i} goes for {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}), {n} {'men lost to its shells' if v['root'] in rs_ else 'kills'}"); return v
        return None
