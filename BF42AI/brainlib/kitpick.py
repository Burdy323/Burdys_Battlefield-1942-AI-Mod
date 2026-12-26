"""s8t332 KIT PICK-UP FOR INFANTRY (USER 2026-12-02 21:42 FH Battle_Of_Foy: 'Bots did not seem to pick up any of the weapons pre-spawned on the map (I picked
up an MG42 to show how you use it)').
FACTS [V replay 20261202-214219 + bf42brain_214218.log; scratchpad r332foy\\foy_pickup\\*.py]:
- bots picked up 0 kits all round; the only 2 pick-ups were the user's (4German_Support_WinterMg42 at t 629.94 and 839.59: 0.46-0.80 m from the kit, the
  old kit dropped in the same tick); 476 of 478 kit removals were the 30 s lifetime of dropped kits.
- 31 kits lay on the map at t 0 (3 MG42, 3 Panzerschreck, Panzerfausts, StG44s, sniper and medic kits); German bots came within 5 m of a spawner kit 81
  times (36 at the FOY_NORTH MG42); a crewed M4A1 was within 350 m of a Panzerschreck kit for 369-427 s.
- the DLL side works (v104p 'gkits' lists the kits on the ground - the replies ran all round; 'kitpick <i> <ms>' holds input slot 25, the G key; the game
  takes the nearest kit within 1.1 m, 2 s between pick-ups) and was proven on same-team pilot kits (v59z115 KITPICK ... TOOK, Fall Weiss).
- the brain's only pick-up was the pilot-kit detour before boarding a plane (crew.kit_detour_start); kitsel.ground_kits returned pilot / crew kits with
  a parachute only. Foy has no planes -> 0 'kitpick' commands.
RULE [D]: a bot on foot that is idle (HOLD / OBJ / OBJHOLD / WINHOLD, no fight wanted, no enemy seen) looks every KITGO_CHECK_S at the kits on the ground
within KITGO_HOLD_M (holding) / KITGO_OBJ_M (on its way) of it, |dy| < KITGO_DY_M, not a pilot / crew kit, no known enemy within KITGO_ENEMY_M of the kit,
no other picker. Kit score from the mod's data (weapons_<mod>.json stats of its items): its best firearm by kind (MG 4, automatic rifle 3, SMG 2.5,
semi-automatic rifle 2, sniper rifle 1.5, bolt rifle 1, pistol 0.3) + KITGO_AT_BONUS when the kit has an anti-armour weapon (weapons.anti_armour_name) and
the team knows a crewed enemy tank / APC / armoured car (kitsel AT_TANK_TYPES + AT_LIGHT_TYPES) within KITGO_ARMOUR_M of the bot (knives do not count as firearms). The bot's own kit is scored the same way from its items. A kit at least
KITGO_GAIN better -> plan KITGO: walk there, stop within KITGO_USE_M, press the key every KP_PRESS_S (at most KP_TRIES), TOOK when a 'gkits' list newer than
the press no longer has the kit; the kit it dropped (a new kit of its old template within 1.5 m) is not taken back. A medic / engineer / AT bot keeps its
kit unless the new one has that role too or another own bot of that role is within KITGO_ROLE_M. One pick-up per life, KITGO_COOL_S between tries.
Cross-team pick-ups are allowed; whether the game lets a bot take the other team's kit is [U] - a refusal ends 'gives up' after KP_TRIES presses.
Switch kitpick (0 = off)."""
import math, time
from .core import occupied   # s8t347 (DLL v105s pcrew)
KITGO_CHECK_S, KITGO_HOLD_M, KITGO_OBJ_M, KITGO_DY_M, KITGO_ENEMY_M = 2.0, 25.0, 12.0, 1.5, 35.0   # [D]
KITGO_AT_BONUS, KITGO_ARMOUR_M, KITGO_GAIN, KITGO_ROLE_M = 4.5, 350.0, 1.0, 80.0                    # [D] AT_BONUS: a Panzerschreck kit (P38 0.3 + 4.5) beats an MG42 (4) while enemy armour is known
KITGO_USE_M, KITGO_MAX_S, KITGO_COOL_S, KITGO_BAD_S, KITGO_LOG_N = 0.8, 40.0, 60.0, 120.0, 200     # [D] USE_M = crew KP_USE_M (the game takes within 1.1 m)
KITGO_ARRIVE_M = 0.25   # [D] mover arrival radius on the last metre (its default ARRIVE_M 1.0 would stop the bot outside KITGO_USE_M)
# s8t338 STUCK USE (FACTS [V Foy rounds 2026-12-04 15:30-18:47, stuck ledger + logs]: the map's top stuck spot (840,1016) = 62 of 72 stuck events on the
# walk to kit axiskit9 (840.1,47.0,1017.4); all 45 KITGO STUCKPOS lines there stood 0.9-1.0 m from the kit ('target ... 1.0 m', pathmap ahead 11111) -
# just outside KITGO_USE_M 1.0 - and pushed into the clutter round it; 10 walks there took the kit, 2 gave up on the 40 s limit): a man the Mover found
# stuck (pl 'stucks' / 'stuck_t') within KITGO_GAME_M of the kit presses the key from where he stands (the game takes within 1.1 m - the comment at
# KITGO_USE_M; a refusal ends the walk after KP_TRIES presses as before) [D]. Switch kitstuckuse.
KITGO_GAME_M, KITGO_STUCK_T_S = 1.1, 3.0   # [D]
NEAR_KIT_M = 5.0   # [D] s8t339: failaudit 'kit_near' - a walk that ends this near goes straight on to the kit (= failaudit.NEAR_KIT_M)
try:
    from . import switches as _sw38
    STUCK_USE = _sw38.flag("kitstuckuse", True)
except Exception: STUCK_USE = True
# s8t336 (FACT [V r1-r2 logs; scratchpad t336 check:village kit.py]: axiskit9 at (840.08,47.04,1017.42) lies in the bed of a cart (eu_cart_m1); walkers stop
# ~1.0 m from it against the cart - 26 walks: 2 took it after ~30 s, 2 hit the 40 s limit, 21 ended 3.0-3.7 m short at once; the game takes the nearest kit
# within 1.1 m): the key is pressed from 1.0 m (KITGO_USE_M) [D]. Switch 'kituse' (0 = 0.8 m as before).
try:
    from . import switches as _sw36
    if _sw36.flag("kituse", True): KITGO_USE_M = 1.0
except Exception: pass
KP_PRESS_S, KP_TRIES, KP_CHECK_S, GKITS_AFTER_S = 2.3, 3, 0.5, 2.3                                 # [D] as crew.py's v59z115 pilot-kit detour
STATES = ("HOLD", "OBJ", "OBJHOLD", "WINHOLD")
ROLE_KEEP = ("medic", "engineer", "at")


# s8t506 PISTOLRANK. FACTS [V weapons_*.json; 20 server rounds]: every pistol has a velocity of 330-500 (P38, Colt 400, C96 430, EoD's flare pistol 500), every repeating rifle 600 or more; 'below 400 = a pistol' missed them, so a
# pistol (2.0, 'fires fast') stood above a bolt-action rifle (1.0) and a sniper rifle (1.5): BF1918 riflemen gave their M98 / K88 for a C96 14 times. RULE [D] (switch pistolrank): below 600 with 4 or more shots a second = a pistol, 0.3
PISTOLRANK_ON = _sw38.flag("pistolrank", True) if "_sw38" in globals() else True
def gun_tier(w):
    """weapon stats (weapons_<mod>.json entry) -> firearm score [D], None for a non-firearm"""
    if not isinstance(w, dict) or not w.get("roundOfFire") or not w.get("velocity") or not w.get("soldierCells"): return None
    v, rof, auto, mag = float(w["velocity"]), float(w["roundOfFire"]), not w.get("fireOnce"), float(w.get("magSize") or 0.0)
    if mag < 0.0 or v < 100.0: return None   # a knife / bayonet (FH KnifeAxis: velocity 50, magSize -1)
    if auto and v >= 600.0 and mag >= 50.0: return 4.0
    if auto and v >= 600.0: return 3.0
    if auto: return 2.5
    if PISTOLRANK_ON and w.get("pellets"): return 1.0   # a shotgun (BF1918 Auto5: 358 m/s) is no pistol
    if v < 400.0 or (PISTOLRANK_ON and v < 600.0 and rof >= 4.0): return 0.3   # s8t506 PISTOLRANK
    if (w.get("zoomFov") or 1.0) <= 0.2: return 1.5
    if rof >= 4.0: return 2.0
    return 1.0


class KitPick:
    def __init__(self, ctx, kitsel, items, weapons, veh, perc, hits, mover, walk):
        self.ctx, self.ks, self.items, self.weapons, self.veh, self.perc, self.hits, self.mover, self.walk = ctx, kitsel, items, weapons, veh, perc, hits, mover, walk
        self.check = {}; self.cool = {}; self.life = {}; self.bad = {}; self._wl = None; self._sc = {}
        self.fa = None; self.limits = None; self.listeners = []   # s8t339: failure ledger rules (kit_near / kit_off), learned pick-up reach, end listeners (set by bf42brain)
    def _fresh(self, pl):
        """s8t339: the time of the newest complete ground-kit list that covered this kit (tiled lists: its tile's, brainlib/tilequery.py)"""
        f = getattr(self.ks, "kit_fresh_t", None)
        if f is None: return self.ks.gk_t
        try: return f(pl["x"], pl["z"], pl.get("obj"))   # second review: the kit's own home tile
        except Exception: return self.ks.gk_t
    def _game_m(self):
        """s8t339 (limits KIT): the distance a stuck man presses from - learned, else KITGO_GAME_M"""
        if self.limits is None: return KITGO_GAME_M
        try: return self.limits.kit_press_m(KITGO_GAME_M)
        except Exception: return KITGO_GAME_M

    # ---------- scores ----------
    def _wdb(self):
        if self._wl is None:
            db = getattr(self.weapons, "db", None) or {}
            self._wl = {k.lower(): v for k, v in db.items()}
        return self._wl
    def _at(self, n):
        try: return bool(self.weapons.anti_armour_name(n))
        except Exception: return False
    def score_items(self, names, armour):
        """item names -> (score, why) [D]"""
        db = self._wdb(); best = (0.0, "no firearm"); at_ = None
        for n in names or ():
            if not n: continue
            if self._at(n): at_ = n; continue
            g_ = gun_tier(db.get(n.lower()))
            if g_ is not None and g_ > best[0]: best = (g_, n)
        sc, why = best
        if at_ and armour: sc += KITGO_AT_BONUS; why += f" + {at_} (enemy armour known)"
        return sc, why
    def kit_items(self, name):
        d = (getattr(self.ks, "kitdata", None) or {}).get((name or "").lower())
        return list(d.get("items") or []) if d else None
    def _role(self, names):
        try:
            from .kitsel import role_of_items
            return role_of_items(list(names or []), at=self._at)
        except Exception: return None

    # ---------- the wish ----------
    def _armour(self, t, x, z, now):
        try:
            from .kitsel import AT_TANK_TYPES, AT_LIGHT_TYPES   # review s8t332: armour = the types kitsel counts (tanks, APCs, armoured cars) - not MG nests,
            arm_ = AT_TANK_TYPES + AT_LIGHT_TYPES               # AA guns, mortars / Pak (VTArtillery), jeeps or trucks (USER Foy: 'emplacement MG's, mortars, etc don't require bazookas')
            for v in self.veh.known_for(t, now):
                if self.veh.vteam(v) in (None, 0, t) or not occupied(v) or not self.veh.alive(v): continue
                if v.get("vtype") not in arm_: continue
                if math.hypot(v["x"] - x, v["z"] - z) <= KITGO_ARMOUR_M: return True
        except Exception: return False
        return False
    def _enemy_near(self, t, x, z, now):
        for e, m in (self.perc.mem.get(t) or {}).items():   # bots by index, the human as ('h', j)
            if now - m[3] > 10.0: continue
            if math.hypot(m[0] - x, m[2] - z) < KITGO_ENEMY_M: return True
        return False
    def want(self, i, b, pl, now):
        """-> a KITGO plan dict or None (called for idle bots on foot with no enemy in sight)"""
        ks = self.ks
        if ks is None or not ks.gk or now - self.check.get(i, -1e9) < KITGO_CHECK_S or now < self.cool.get(i, 0.0): return None
        self.check[i] = now
        if b.get("veh") not in (None, "0x00000000", "0") or b.get("dying") not in (0, None) or b.get("x") is None: return None
        st_ = (pl or {}).get("state")
        if pl is not None and st_ not in STATES: return None
        if self.life.get(i) == b.get("sol"): return None   # one pick-up per life
        t = self.hits.team.get(i)
        if t not in (1, 2): return None
        r_ = KITGO_OBJ_M if st_ == "OBJ" else KITGO_HOLD_M
        taken = {q.get("obj") for j, q in self.ctx.plan.items() if j != i and isinstance(q, dict) and q.get("state") == "KITGO"}
        taken |= {q["kp"].get("obj") for j, q in self.ctx.plan.items() if j != i and isinstance(q, dict) and isinstance(q.get("kp"), dict)}   # the pilot-kit detour's kits
        cands = []
        from .kitsel import special_of_name
        for o, k in ks.gk.items():
            if o in taken or now < ks.gk_bad.get(o, 0.0) or now < self.bad.get((i, o), 0.0) or special_of_name(k[0]): continue
            if self.__dict__.get("shut_kits") and any(abs(p[0] - k[1]) <= 1.5 and abs(p[2] - k[3]) <= 1.5 for p in self.shut_kits): self.ctx.inc("kitgo_skip_trap"); continue   # s8t337 (trapuse): out of a body's reach (traps.json)
            if self.fa is not None and self.fa.kit_rule(k[1], k[3]) == "off": self.ctx.inc("kitgo_skip_failaudit"); continue   # s8t339 (failaudit kit_off)
            d = math.hypot(k[1] - b["x"], k[3] - b["z"])
            if d > r_ or (b.get("y") is not None and abs(k[2] - b["y"]) > KITGO_DY_M): continue
            cands.append((d, o, k))
        if not cands: return None
        own = list((self.items.by_index(i) or {}).values())
        if not own: return None
        arm = self._armour(t, b["x"], b["z"], now)
        s0, w0 = self.score_items(own, arm); best = None
        for d, o, k in sorted(cands, key=lambda q: q[0]):
            its = self.kit_items(k[0])
            if not its: continue
            s1, w1 = self.score_items(its, arm)
            if s1 < s0 + KITGO_GAIN or self._enemy_near(t, k[1], k[3], now): continue
            if best is None or s1 - 0.05 * d > best[0]: best = (s1 - 0.05 * d, d, o, k, s1, w1)
        if best is None: return None
        _, d, o, k, s1, w1 = best
        r0, r1 = self._role(own), self._role(self.kit_items(k[0]))
        if r0 in ROLE_KEEP and r1 != r0:
            near_ = any(j != i and self.hits.team.get(j) == t and bj.get("kind") == 2 and math.hypot(bj["x"] - b["x"], bj["z"] - b["z"]) <= KITGO_ROLE_M
                        and self._role(list((self.items.by_index(j) or {}).values())) == r0 for j, bj in self.ctx.bots.items())
            if not near_: self.ctx.inc("kitgo_keep_role"); self.cool[i] = now + KITGO_COOL_S / 2.0; return None
        self.ctx.inc("kitgo_start"); bk = ks.bot_kit(i) if hasattr(ks, "bot_kit") else None
        if self.ctx.stats.get("kitgo_start", 0) <= KITGO_LOG_N:
            self.ctx.log(f"KITPICK bot{i} ({bk[1] if bk else '?'}, {w0} {s0:.1f}) goes for {k[0]} ({w1} {s1:.1f}) at ({k[1]:.1f},{k[3]:.1f}), {d:.1f} m ({st_ or 'no plan'})")
        return dict(state="KITGO", obj=o, name=k[0], x=k[1], y=k[2], z=k[3], t0=now, tries=0, tp=-1e9, pressed=None, path=None, goal=None,
                    old=(bk[1] if bk else None), s0=s0, s1=s1, prev=(dict(pl) if pl else None))

    # ---------- the walk and the key ----------
    def step(self, i, b, pl, now):
        """-> None while busy, else (ok, why) - the caller ends the plan"""
        ks = self.ks; ctx = self.ctx
        if ks is None: return (False, "no kit module")
        cur = ks.gk.get(pl["obj"]); here = cur is not None and cur[0] == pl["name"] and math.hypot(cur[1] - pl["x"], cur[3] - pl["z"]) < 3.0
        if pl["pressed"] is not None and self._fresh(pl) > pl["pressed"] + KP_CHECK_S:   # a ground-kit list newer than the press (s8t339: of the kit's own tile)
            if self.limits is not None and pl.get("press_d") is not None and (not here or pl["press_d"] >= 0.8):   # s8t339 (limits KIT): took / refused at this distance (a refusal nearer than 0.8 m is a team / kit rule, not reach)
                try: self.limits.kit_press(pl["press_d"], not here)
                except Exception: pass
            if not here:
                ks.set_picked(i, pl["name"], b.get("sol")); self.life[i] = b.get("sol")
                for o, k in ks.gk.items():   # the kit it dropped: not taken back
                    if pl.get("old") and k[0] == pl["old"] and math.hypot(k[1] - b["x"], k[3] - b["z"]) < 1.5: self.bad[(i, o)] = now + KITGO_BAD_S
                try: self.items._last[i] = -1e9   # re-read its items at once
                except Exception: pass
                return (True, "the kit is off the ground")
            if pl["tries"] >= KP_TRIES and pl.pop("stuck_use", None):   # s8t338 review: refused from the stuck spot (1.0-1.1 m) -> once more the old way (walk the last centimetres), the kit stays open to the others
                pl["stuck_use_done"] = True; pl["tries"] = 0; pl["pressed"] = None; ctx.inc("kitgo_stuck_refused"); return None
            if pl["tries"] >= KP_TRIES: ks.gk_bad[pl["obj"]] = now + KITGO_BAD_S; return (False, "still on the ground (the game refused: team / kit rule [U], or not within 1.1 m)")
            pl["pressed"] = None
        if not here and pl["pressed"] is None: return (False, "the kit is gone (someone else took it or it expired)")
        if now - pl["t0"] > KITGO_MAX_S: self.bad[(i, pl["obj"])] = now + KITGO_BAD_S; return (False, "time limit")
        d = math.hypot(pl["x"] - b["x"], pl["z"] - b["z"])
        gm_ = self._game_m()   # s8t339 (limits KIT): learned reach (+ a little while exploring), else KITGO_GAME_M
        su_ = STUCK_USE and d < gm_ and not pl.get("stuck_use_done") and (pl.get("stuck_use") or (pl.get("stucks", 0) >= 1 and now - pl.get("stuck_t", -1e9) < KITGO_STUCK_T_S))   # s8t338 STUCK USE
        if d < KITGO_USE_M or su_:
            if su_ and d >= KITGO_USE_M and not pl.get("stuck_use"):
                pl["stuck_use"] = True; ctx.inc("kitgo_stuck_use")
                if ctx.rn("kitgo_stuck_use") <= 40: ctx.log(f"KITPICK bot{i} stuck {d:.2f} m from {pl['name']} at ({pl['x']:.1f},{pl['z']:.1f}) - presses the key from here (presses from up to {gm_:.2f} m)")
            ctx.send(f"ctl {i} 0 0 300 0 0")
            if pl["pressed"] is None and now - pl["tp"] > KP_PRESS_S:
                pl["tp"] = now; pl["pressed"] = time.time(); pl["tries"] += 1; pl["press_d"] = round(d, 2); ctx.send(f"kitpick {i} 250"); ctx.inc("kitgo_press"); ks._gkt = now - GKITS_AFTER_S
                try: ks.__dict__.setdefault("gk_watch", {})[pl["obj"]] = (pl["x"], pl["z"], now + 15.0)   # s8t339: its tile is asked first (tiled kit lists)
                except Exception: pass
            return None
        if d < 1.5:   # the last metre straight at the kit (the walk ends within its own near radius)
            pl["target"] = (pl["x"], pl["z"]); pl["wp2d_pts"] = [(pl["x"], pl["z"])]; pl["arrive_m"] = KITGO_ARRIVE_M; self.mover.step(i, b, pl, now); return None
        r = self.walk(i, b, pl, (round(pl["x"], 1), round(pl["z"], 1)), now)
        if r == "nopath": self.bad[(i, pl["obj"])] = now + KITGO_BAD_S; return (False, "no path")
        if r == "arrived":   # review s8t332: the walk ends at the open cell nearest the kit (up to 5 m off for a kit in a blocked cell) and never replans
            if d < 3.0 or (d < NEAR_KIT_M and self.fa is not None and self.fa.kit_rule(pl["x"], pl["z"]) == "near"):   # s8t339 (failaudit kit_near): straight on from up to 5 m
                pl["target"] = (pl["x"], pl["z"]); pl["wp2d_pts"] = [(pl["x"], pl["z"])]; pl["arrive_m"] = KITGO_ARRIVE_M; self.mover.step(i, b, pl, now); return None
            self.bad[(i, pl["obj"])] = now + KITGO_BAD_S; ctx.inc("kitgo_walk_short"); return (False, f"the walk ends {d:.1f} m short of the kit")
        return None
    def end(self, i, pl, now, ok, why):
        self.cool[i] = now + (KITGO_COOL_S if not ok else 5.0)
        self.ctx.inc("kitgo_ok" if ok else "kitgo_fail")
        for f_ in self.listeners:   # s8t339 (brainlib/failaudit.py on_kit)
            try: f_(i, pl, ok, why, now)
            except Exception: self.ctx.inc("kitgo_listener_exc")
        if self.ctx.stats.get("kitgo_ok", 0) + self.ctx.stats.get("kitgo_fail", 0) <= KITGO_LOG_N:
            self.ctx.log(f"KITPICK bot{i} {'TOOK' if ok else 'gives up'} {pl['name']} after {now - pl['t0']:.0f} s, {pl['tries']} key press(es): {why}")
