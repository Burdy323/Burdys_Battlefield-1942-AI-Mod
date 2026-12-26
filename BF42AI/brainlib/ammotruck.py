"""s8t496 AMMOTRUCK - trucks that throw ammunition crates (FH OpelblitzAmmo, gmcAmmo, bedfordAmmo, zis5Ammo, type94Ammo) supply their own infantry

USER 2026-12-21 (FH Goodwood): 'axis trucks would drive to an allied point, and then the driver would get out whilst the passenger sat in the seat. Is the passenger dropping the ammo crates? if a
truck is dropping ammo crates, they should do it strategically i.e. near clumps of infantry that could use the ammo, and not just randomly.'
FACTS [V replay_20261221-211448, crate2.py; FH vehicles/land/opelblitz weapons.con]: the second seat holds a 'gun' that throws a crate out of the back (LandAmmoboxProjectile, 4 m/s, 3 in the magazine,
20 s to reload); a crate refills soldiers within 3 m for 120 s, either side's; the truck itself refills soldiers within 5 m. The brain took the seat for a cannon: a lone driver changed to it when an
enemy was within 250 m, the gunner aimed at the enemy and 'fired' - 30 crates in 12.7 min, 22 with none of its own men within 10 m, many while driving, several beside an enemy. The trucks drove like
jeeps to the flag to take.
RULES [D] (switch ammotruck)
 (1) a seat weapon of a land vehicle whose projectile is an ammunition / supply box (CRATE) is no gun: nobody changes to the seat to fight, nobody aims with it.
 (2) the truck drives to groups of its own men on foot: MIN_MEN within GROUP_M, a man short of ammunition counts most, then one who fired in the last FIRED_S; men on the run and men with full
     magazines count little (server round 21:48: the first groups were men who had just spawned beside the truck); not where a crate of ours or a depot already lies, not within ENEMY_M of a known
     enemy, not in sight of a known enemy gun when there is another place; every truck another group. It parks PARK_M from them on their side away from the enemy.
 (3) standing there the man in the second seat throws one crate, two for LOW_TWO men short of ammunition; a driver alone changes the seat for it and back. While nobody there has use for one
     (USE_MIN) it waits beside them, itself a depot. A group that moves on is followed, another one is chosen only when it breaks up or the other is SWITCH_SC better after GO_KEEP_S (server round 21:58: a new group every 5-10 s, the truck zigzagged); with no use for a crate anywhere it goes with the group nearest the points to take.
 (4) crates and standing trucks are depots for our men as long as they last (supply.py): a man under NEAR_GO of his ammunition goes to one within NEAR_M, below the usual limit from farther off.
 (5) nobody in reach: it waits; an idle truck is left like any jeep.
 (6) rounds that only pass do not put the crew out (server round 21:52: thrown out, back in, thrown out five times, no crate): it drives on, or throws and drives on (STAY_FIRE_S). A hit or an enemy
     close by does; it does not park within HOT_M of a place where it was hit for HOT_S."""
import math, re
from . import switches as _sw
ON = _sw.flag("ammotruck", True)
CRATE = re.compile(r"(ammo|supply|supplies)_?(box|crate)", re.I)
CRATE_VEL = 12.0                                           # a thrown box, no shell
GROUP_M, MIN_MEN, ENEMY_M, PARK_M, OWN_M = 18.0, 3, 50.0, (11.0, 17.0, 24.0), 6.0
W_LOW, W_HALF, W_SOME, W_FIRED, W_MAN, RUN_F, W_DIST, W_SEEN = 3.0, 1.5, 0.6, 0.7, 0.3, 0.4, 1.0 / 120.0, 4.0   # a man under 30 / 60 / 90 % of his ammunition, one who fired just now, any man; on the run; a metre of the way; a parking place an enemy gun sees
FIRED_S, USE_MIN, NEEDY, KEEP_M, KEEP_W, W_FRONT = 45.0, 1.5, 10.0, 60.0, 1.5, 1.0 / 60.0
STANDS = ("FIGHT", "FMOVE", "HOLD", "OBJHOLD", "WIN", "WINHOLD", "UNDERFIRE", "HEAL", "HEALGO", "SUPPLY", "NOCOVER")
LOW, HALF, LOW_TWO = 0.30, 0.60, 4
PICK_S, MOVED_M, ARRIVE_M, NEARSTOP_M, STOP_V = 5.0, 30.0, 6.0, 14.0, 1.0
THROW_GAP_S, THROW_MAX_S, STAY_S, STAY_MAX_S, IDLE_S, FIRE_S = 1.5, 16.0, 8.0, 25.0, 25.0, 0.5   # one crate a second leaves the seat [V replay]: the button is held half a second
CRATE_S, CRATE_R, CRATE_BACK_M, TRUCK_R, CRATE_NEAR_M, DEPOT_NEAR_M = 115.0, 2.4, 4.5, 4.5, 30.0, 25.0
NEAR_GO, NEAR_M = 0.60, 30.0
HOT_M, HOT_S, STAY_FIRE_S = 40.0, 90.0, 2.0
GO_KEEP_S, SWITCH_SC, STILL_M, W_NEAR = 20.0, 3.0, 32.0, 1.0 / 60.0
_FREE = (None, "0x00000000", "0")


def strip(data, log=None):
    """vehicles.py at load: rule (1) - crate throwers out of the weapons of land vehicles' seats, kept as seat['crates']"""
    n = []
    if not ON: return n
    for k, d in (data.get("vehicles") or {}).items():
        if not isinstance(d, dict) or d.get("category") != "VCLand": continue
        for s in d.get("seats") or []:
            c = [w for w in s.get("weapons") or [] if CRATE.search(str(w.get("projectile") or "")) and (w.get("velocity") or 0.0) <= CRATE_VEL and not (w.get("radius") or 0.0)]
            if c: s["crates"] = c; s["weapons"] = [w for w in s["weapons"] if w not in c]; n.append(k)
    if n and log: log(f"AMMOTRUCK crate seats, no guns: {sorted(set(n))}")
    return n


class AmmoTruck:
    def __init__(self, ctx, crew, supply):
        self.ctx, self.cr, self.sup = ctx, crew, supply; self.tr = {}; self.crates = []; self.hots = []; self.n_log = 0; self.k = {}
        if supply is not None: supply.dyn = self.depots

    def _log(self, s):
        if self.n_log < 400: self.n_log += 1; self.ctx.log("AMMOTRUCK " + s)

    def seat(self, v):
        """index of the crate seat of vehicle v or None"""
        n = (v.get("name") or "").lower()
        if n not in self.k:
            try: ss = self.cr.seats(v) or []
            except Exception: return None
            if not ss: return None
            self.k[n] = next((j for j, s in enumerate(ss) if j > 0 and s.get("crates")), None)
        return self.k[n]

    def hot(self, v, now):
        """rule (6): the truck was hit here"""
        self.hots = [h for h in self.hots if now - h[2] < HOT_S]
        if not any(math.hypot(h[0] - v["x"], h[1] - v["z"]) < 10.0 for h in self.hots): self.hots.append((v["x"], v["z"], now)); self.ctx.inc("atruck_hot")

    def shot_at(self, v, now):
        for c in v.get("crew") or []:
            b = self.ctx.bots.get(c) if c != "H" else None
            try:
                if b is not None and self.cr.perc.danger(c, b, now, self.cr.hits): return True
            except Exception: pass
        return False

    # ---- (4) depots ----
    def depots(self, t, now):
        """our crates and standing trucks as supply points"""
        self.crates = [c for c in self.crates if now < c["until"]]
        return [c for c in self.crates if c["team"] == t] + [q["dep"] for q in self.tr.values() if q.get("dep") and q["dep"]["team"] == t and now < q["dep"]["until"]]

    # ---- (2) where to ----
    def men(self, t, now):
        """[(x, z, weight, short of ammunition, use for a crate)] of team t's men on foot, the player too"""
        out = []; T = self.cr.hits.team; f = getattr(self.sup, "frac", None); ls = getattr(getattr(self.cr, "perc", None), "last_shot", None) or {}
        for i, b in self.ctx.bots.items():
            if b.get("kind") != 2 or T.get(i) != t or b.get("veh") not in _FREE or b.get("dying") == 1 or b.get("x") is None: continue
            a = f(i, b) if f else None; lo = a is not None and a < LOW
            u = W_LOW if lo else W_HALF if a is not None and a < HALF else W_SOME if a is not None and a < 0.9 else 0.0
            if now - ls.get(i, -1e9) < FIRED_S: u += W_FIRED
            st = (self.ctx.plan.get(i) or {}).get("state"); out.append((b["x"], b["z"], (W_MAN + u) * (1.0 if st in STANDS else RUN_F), lo, u))
        return out

    def pick(self, v, t, now, g0=None):
        """-> dict(c=group's middle, p=parking place, n, low) or None"""
        M = self.men(t, now); x, z = v["x"], v["z"]
        if len(M) < MIN_MEN: return None
        E = [(e[0], e[1]) for e in self.cr.known_enemies(t, now)]; D = [(d["pos"][0], d["pos"][2]) for d in self.crates if d["team"] == t and now < d["until"]]
        S = [(p["pos"][0], p["pos"][2]) for p in getattr(self.sup, "pts", None) or [] if p.get("kind") == "ammo" and p.get("team", 0) in (0, t)]
        O = [q["g"]["c"] for r, q in self.tr.items() if r != v["root"] and q.get("g") and q.get("team") == t and now - q.get("t", -1e9) < 3.0]
        try: own = self.cr.cps.owner; F = [(c[0], c[1]) for n, c in self.cr.cp_list().items() if own.get(n) != t and (self.cr.capturable is None or n in self.cr.capturable)]
        except Exception: F = []
        C = []
        for m in M:
            G = [q for q in M if math.hypot(q[0] - m[0], q[1] - m[1]) <= GROUP_M]
            if len(G) < MIN_MEN: continue
            cx, cz = sum(q[0] for q in G) / len(G), sum(q[1] for q in G) / len(G); near = lambda L, r: any(math.hypot(q[0] - cx, q[1] - cz) < r for q in L)
            if near(D, CRATE_NEAR_M) or near(S, DEPOT_NEAR_M) or near(O, 2 * GROUP_M) or near(E, ENEMY_M): continue
            s = sum(q[2] for q in G); d = math.hypot(cx - x, cz - z); s += NEEDY - d * W_NEAR if sum(q[4] for q in G) >= USE_MIN else -min((math.hypot(cx - q[0], cz - q[1]) for q in F), default=0.0) * W_FRONT - 0.5 * d * W_DIST
            if g0 is not None and math.hypot(cx - g0["c"][0], cz - g0["c"][1]) < KEEP_M: s += KEEP_W
            C.append((s, cx, cz, len(G), sum(1 for q in G if q[3])))
        C.sort(reverse=True); done = []
        for sc, cx, cz, n, low in C:
            if any(math.hypot(cx - q[0], cz - q[1]) < 5.0 for q in done): continue
            done.append((cx, cz))
            if len(done) > 4: break
            p = self.park(v, t, cx, cz, M, E, now)
            if p is not None: return dict(c=(cx, cz), p=p, n=n, low=low, sc=sc)
        return None

    def park(self, v, t, cx, cz, M, E, now):
        """an open place PARK_M from the group, on the side away from the enemy (none known: the truck's side), clear of the men"""
        vn = getattr(self.cr, "vn", None); tp = getattr(self.cr, "tpos", None); e = min(E, key=lambda q: math.hypot(q[0] - cx, q[1] - cz), default=None); best = None
        a0 = math.atan2(cx - e[0], cz - e[1]) if e else math.atan2(v["x"] - cx, v["z"] - cz)
        for r in PARK_M:
            for k in range(12):
                a = a0 + math.radians(30.0 * k); x, z = cx + math.sin(a) * r, cz + math.cos(a) * r
                if vn is not None:
                    q = vn.k(x, z)
                    if q is None or not vn.open_c(q) or not vn.fine_open(x, z): continue
                if any(now - h[2] < HOT_S and math.hypot(h[0] - x, h[1] - z) < HOT_M for h in self.hots): continue
                if any(math.hypot(m[0] - x, m[1] - z) < OWN_M for m in M) or any(math.hypot(q[0] - x, q[1] - z) < ENEMY_M for q in E): continue
                s = 1.5 * (1.0 - math.cos(a - a0)) + (r - PARK_M[0]) * 0.08 + math.hypot(x - v["x"], z - v["z"]) * W_DIST
                if best is not None and s >= best[0]: continue
                try:
                    if tp is not None and tp.seen_at(t, x, z, now): s += W_SEEN
                except Exception: self.ctx.inc("atruck_exc")
                if best is None or s < best[0]: best = (s, (x, z))
        return best[1] if best else None

    # ---- the driver ----
    def mission(self, i, v, st, t, now):
        """crew.jeep_mission of a crate truck -> (goal, halt)"""
        x, z, sp = v["x"], v["z"], v.get("speed") or 0.0; q = self.tr.setdefault(v["root"], dict(ph=None, tp=-1e9)); q["t"], q["team"] = now, t; st["cp"] = None; st["mode"] = "supply"; g = q.get("g")
        q["dep"] = dict(kind="ammo", pos=(x, v.get("y") or 0.0, z), radius=TRUCK_R, team=t, object="truck", until=now + 1.5, dyn=True) if sp < 0.5 else None
        if q["ph"] in (None, "go") and now - q["tp"] >= PICK_S:
            q["tp"] = now; n = self.pick(v, t, now, g)
            if g is not None and self._still(g, t, now):
                if n is None or math.hypot(n["c"][0] - g["c"][0], n["c"][1] - g["c"][1]) > KEEP_M and (now - q.get("tg", now) < GO_KEEP_S or n["sc"] < g["sc"] + SWITCH_SC): n = self.again(g, v, t, now)
            if n is not g:
                if n is not None and (g is None or math.hypot(n["c"][0] - g["c"][0], n["c"][1] - g["c"][1]) > KEEP_M):
                    self.ctx.inc("atruck_go"); self._log(f"bot{i} {v.get('name')} ({x:.0f},{z:.0f}) -> {n['n']} men at ({n['c'][0]:.0f},{n['c'][1]:.0f}), {n['low']} short of ammunition, parks at ({n['p'][0]:.0f},{n['p'][1]:.0f})")
                if n is None or g is None or math.hypot(n["c"][0] - g["c"][0], n["c"][1] - g["c"][1]) > KEEP_M: q["tg"] = now
                g = q["g"] = n; q["ph"] = "go" if n else None
        if g is None:   # no group anywhere: waits IDLE_S, then the jeep rule lets the crew out
            self.ctx.inc("atruck_idle")
            if now - q.setdefault("i0", now) > IDLE_S: st.setdefault("hold_t0", now)
            return None, True
        st.pop("hold_t0", None); q.pop("i0", None)
        if q["ph"] == "go":
            d = math.hypot(g["p"][0] - x, g["p"][1] - z)
            if d > ARRIVE_M and not (sp < STOP_V and math.hypot(g["c"][0] - x, g["c"][1] - z) < NEARSTOP_M + GROUP_M and d < NEARSTOP_M): return g["p"], False
            q.update(ph="throw", w=None, ord=None, t0=now, n=0, want=2 if g["low"] >= LOW_TWO else 1, tl=-1e9)
        if q["ph"] == "throw" and q["n"] == 0 and self.use(g, t, now) < USE_MIN:   # nobody needs one yet
            self.ctx.inc("atruck_hold")
            if now - q["t0"] > STAY_MAX_S: q.update(ph=None, g=None, tp=-1e9)
            else: q["w"] = True
            return None, True
        if q["ph"] == "throw" and q.pop("w", None): q["t0"] = now
        if q["ph"] == "throw":
            if q["n"] >= q["want"] or now - q["t0"] > THROW_MAX_S: q.update(ph="stay", t0=now); self.ctx.inc("atruck_stop" if q["n"] else "atruck_nothrow")
            elif sp < STOP_V and not self._mate(v, i):   # alone: to the crate seat (the gun tick throws, then sends him back)
                so = getattr(self.cr, "solo", None)
                if so is not None and i not in so.jobs and now - q.get("sw", -1e9) > THROW_MAX_S: q["sw"] = now; so._start(i, v, "gunner", "ammo truck: throws a crate", now); self.ctx.inc("atruck_swap")
            return None, True
        if q["ph"] == "stay":
            w = now - q["t0"]; near = any(math.hypot(e[0] - x, e[1] - z) < ENEMY_M for e in self.cr.known_enemies(t, now))
            com = any((p or {}).get("state") == "SUPPLY" and math.hypot((self.ctx.bots.get(j) or {}).get("x", 1e9) - x, (self.ctx.bots.get(j) or {}).get("z", 1e9) - z) < NEAR_M for j, p in self.ctx.plan.items())
            if near or w > STAY_MAX_S or (w > STAY_S and not com) or (w > STAY_FIRE_S and self.shot_at(v, now)): q.update(ph=None, g=None, tp=-1e9)
            return None, True
        return None, True

    def use(self, g, t, now): return sum(m[4] for m in self.men(t, now) if math.hypot(m[0] - g["c"][0], m[1] - g["c"][1]) <= GROUP_M + 6.0)

    def again(self, g, v, t, now):
        """the group g where it stands now -> g itself, or a new parking place when it moved"""
        N = [m for m in self.men(t, now) if math.hypot(m[0] - g["c"][0], m[1] - g["c"][1]) <= STILL_M]; cx, cz = sum(m[0] for m in N) / len(N), sum(m[1] for m in N) / len(N)
        if math.hypot(cx - g["c"][0], cz - g["c"][1]) < 8.0: return g
        p = self.park(v, t, cx, cz, self.men(t, now), [(e[0], e[1]) for e in self.cr.known_enemies(t, now)], now)
        return dict(g, c=(cx, cz), p=p) if p is not None else g

    def _still(self, g, t, now):
        """the group is still there and nobody is at it"""
        n = sum(1 for m in self.men(t, now) if math.hypot(m[0] - g["c"][0], m[1] - g["c"][1]) <= STILL_M)
        return n >= MIN_MEN - 1 and not any(math.hypot(e[0] - g["p"][0], e[1] - g["p"][1]) < ENEMY_M for e in self.cr.known_enemies(t, now))

    def _mate(self, v, i): return any(isinstance(c, int) and c != i for c in v.get("crew") or [])

    # ---- the man in the crate seat ----
    def seat_tick(self, i, b, now):
        """gun tick -> True: bot i sits in a truck's crate seat, no gunner"""
        if not ON: return False
        v = self.cr.vehicle_of_bot(i)
        if v is None or self.seat(v) is None or str(b.get("veh")) == str(v.get("root")): return False
        so = getattr(self.cr, "solo", None); d = self.cr.driver_of(v); q = self.tr.get(v["root"])
        if d == i: return False
        if so is not None and i in so.jobs: return bool(so.check_back(i, b, now)) or True
        self.ctx.inc("atruck_seat"); fire = 0
        if q is not None and q.get("dep") and d is None: q["dep"]["until"] = now + 1.5
        if q is not None and q.get("ph") == "throw" and not q.get("w") and q["n"] < q["want"] and (v.get("speed") or 0.0) < STOP_V:
            if q.get("ord") is not None and now - q["ord"] >= FIRE_S: self._thrown(i, v, q, now)
            elif now - q["tl"] >= THROW_GAP_S: q["ord"] = q.get("ord") or now; fire = 1
        self.ctx.send(f"ctl {i} 0 0 300 {fire} 0")
        if d is None and so is not None and (q is None or q.get("ph") != "throw" or q["n"] >= q["want"] or now - q["t0"] > THROW_MAX_S) and now - (q or {}).get("bk", -1e9) > 6.0 and not self._mate(v, i):
            if q is not None: q["bk"] = now
            so._start(i, v, "driver", "ammo truck: back to the wheel", now); self.ctx.inc("atruck_back")
        return True

    def _thrown(self, i, v, q, now):
        q["n"] += 1; q["ord"] = None; q["tl"] = now; fx, fz = v.get("fx") or 0.0, v.get("fz") if v.get("fz") is not None else 1.0; n = math.hypot(fx, fz) or 1.0
        x, z = v["x"] - fx / n * CRATE_BACK_M, v["z"] - fz / n * CRATE_BACK_M; t = q["team"]; m = sum(1 for a in self.men(t, now) if math.hypot(a[0] - x, a[1] - z) < GROUP_M + PARK_M[-1])
        self.crates.append(dict(kind="ammo", pos=(x, v.get("y") or 0.0, z), radius=CRATE_R, team=t, object="crate", until=now + CRATE_S, dyn=True)); self.ctx.inc("atruck_crate")
        self._log(f"bot{i} threw crate {q['n']} of {q['want']} at ({x:.0f},{z:.0f}), {m} own men near")
