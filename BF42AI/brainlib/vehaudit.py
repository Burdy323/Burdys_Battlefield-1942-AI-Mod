"""s8t453 VEHICLE USE REPORT (USER 2026-12-16, after an FHSW player's notes on release 0.1 (v59z330): 'the US troops grab tanks from the base but
after driving for a while, they remain idle at a spot near the base. The germans won't even use vehicles ... the US troops tend to get stuck inside the
aircraft carrier'; the user: 'is there anyway for BF42AI to function/learn vehicles without me feeding you mods to test' -> 'Lets build' the report
and the fallbacks (crew VEHWAKE, crew / naval SHIPSTRAND)).

WHY. FACTS [V code s8t452]: the round's records say WHICH vehicle templates were never used (vehlearn 'on the map, not used this round' with one
guessed reason per template), but not how long each vehicle stood empty or parked with a driver, nor why at the time; men who never leave their spawn
(a ship deck with nothing to board waits forever beyond crew.SHIP_SWIM_CP_M) leave only SHIPHOLD lines. A player on a mod nobody tested can send one
file (Maps/<map>/audit_report.txt) - this section has to say what went wrong there without the developer having the mod.

RULES [D] (switch vehaudit; observation only - it changes no behaviour):
  SAMPLE   every SAMPLE_S each mobile vehicle row alive on the map (not objective rows, not static guns - vehlearn / ASSETS report those) is booked to
           its template and team (crew.own_team; 0 = none): alive, crewed (anyone aboard), moving (> MOVE_V m/s), parked with a brain driver (< PARK_V
           m/s) by the drive state's reason (crew.vs: mode, halt / why, goal / route), empty by the first reason that applies (EMPTY ORDER below),
           boardings (empty -> crewed). A vehicle with the local player or another human aboard is booked as 'human' only.
  EMPTY    damaged (< 25 %) / burning / a ship nobody reached the helm of / an aircraft or landing craft nobody took / no crew role for its type /
  ORDER    no side (no spawner or point gives it a team) / no point to take in its part of the vehicle map / no man of its team within boarding reach
           (crew.board_reach: 90 m base, 35 m field, the VEHWAKE reach once it waits) / men in reach, none took it.
  SPAWNS   a brain soldier's new life (a new 'sol' after the first sighting) is booked to its spawn place (the ship it stands on, else its 20 m
           square); LEFT = boarded / seated or SPAWN_HOLD_M away (or off the ship) before SPAWN_HOLD_S, HELD = still there after it (gunners at a gun
           count as left, guards and holders as held - the report says so). Deaths before either are not counted.
  DECKS    men waiting on a ship deck with nothing to board (crew.ship_hold's clock): bot-seconds and the longest wait per ship; SHIPSTRAND events
           (note(): swims / ferry trips) per ship.
  OUTPUT   Maps/<key>/vehaudit.json (totals over all rounds + the last round), a section of audit_report.txt (report), VEHAUDIT log lines at the
           round end, unresolved() for the report bundle (a type never crewed in NEVER_ROUNDS rounds).
"""
import json, os, math, time

VER = 1
SAMPLE_S = 2.0            # [D]
MOVE_V, PARK_V = 1.5, 0.5   # [D] m/s
SPAWN_HOLD_S, SPAWN_HOLD_M, SPOT_M = 120.0, 30.0, 20.0   # [D]
NEVER_ROUNDS, NEVER_MIN = 3, 5.0   # [D] unresolved: never crewed in this many rounds with at least this many minutes alive
TOP_WHY = 3
PART_CACHE_S = 30.0
ONFOOT = (None, "0x00000000", "0")


def _bump(d, k, n):
    d[k] = d.get(k, 0.0) + n


SOFT_WHY = "a soft transport, the ride is not worth it (softride)"
class VehAudit:
    def __init__(self, ctx, lvl, crew, controlled=None, log=None):
        self.ctx, self.lvl, self.crew = ctx, lvl, crew
        self.controlled = controlled or (lambda i: True)
        self.log = log or ctx.log
        self.path = os.path.join(lvl, "vehaudit.json") if lvl else None
        try: d = json.load(open(self.path)) if self.path else {}
        except (OSError, ValueError): d = {}
        if not isinstance(d, dict) or d.get("_ver") != VER: d = {"_ver": VER}
        for k_, v_ in (("rounds", 0), ("t", {}), ("spawn", {}), ("deck", {}), ("last", {}), ("hist", [])): d.setdefault(k_, v_)
        self.d = d; self.t = 0.0; self.cur = {}; self.csp = {}; self.cdk = {}; self.sp = {}; self.was = {}; self.pc = {}; self.seen0 = set()
        self.log(f"VEHAUDIT start: {d['rounds']} rounds counted on this map, {len(d['t'])} vehicle types known")

    # ---------------- helpers
    def _men(self, t):
        """own-team brain soldiers on foot: [(x, z)]"""
        out = []
        for i, b in self.ctx.bots.items():
            if b.get("kind") != 2 or b.get("x") is None or b.get("veh") not in ONFOOT or b.get("bseat") == 1: continue
            if not self.controlled(i) or self.crew.team(i) != t: continue
            out.append((b["x"], b["z"]))
        return out

    def _no_part(self, v, t, now):
        """True: no point team t does not hold lies in the vehicle's part of the vehicle map (crew.veh_useless's test, every map; cached)"""
        vn = getattr(self.crew, "vn", None)
        if vn is None or not hasattr(vn, "_parts"): return False
        own = self.crew.cps.owner if getattr(self.crew, "cps", None) is not None else {}
        k = (v["root"], round(v["x"] / 8.0), round(v["z"] / 8.0), t)
        e = self.pc.get(k)
        if e is not None and now - e[0] < PART_CACHE_S: return e[1]
        r = False
        try:
            lab = vn._parts(); kv = vn.start_cell(v["x"], v["z"], 4)
            cps = self.crew.cp_list() or {}
            goals = [(c[0], c[1]) for n, c in cps.items() if own.get(n) != t] or [(c[0], c[1]) for c in cps.values()]
            if lab is not None and kv is not None and int(lab[kv]) and goals:
                pv = int(lab[kv])
                r = not any((lambda kg: kg is not None and int(lab[kg]) == pv)(vn.nearest_open(gx, gz, 6)) for gx, gz in goals)
        except Exception: r = False
        if len(self.pc) > 400: self.pc.clear()
        self.pc[k] = (now, r); return r

    def why_empty(self, v, t, now):
        c = self.crew; vt = v.get("vtype")
        f = c.veh.frac(v)
        if f is not None and f < 0.25: return "damaged (under 25 % health)"
        try:
            if c.burning(v): return "burning"
        except Exception: pass
        nv = getattr(c, "naval", None)
        if nv is not None and nv.is_ship(v): return "ship: nobody took its helm"
        air_ = getattr(nv, "air", None) if nv is not None else None
        heli_ = air_ is not None and hasattr(air_, "is_heli") and air_.is_heli(v)
        if vt in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTLcvp") or heli_:
            return ("aircraft" if vt != "VTLcvp" else "landing craft") + (": no side" if t not in (1, 2) else ": nobody took it (pilot kit / airfield / ride rules)")
        r = c.role(v)
        if r is None: return f"no crew role for vehicle type {vt}"
        if t not in (1, 2): return "no side: no spawner or point gives it a team"
        try:
            land = c.data(v).get("category") == "VCLand" and not c.amphibious(v)
        except Exception: land = False
        if land and self._no_part(v, t, now): return "no point to take in its part of the vehicle map"
        men = self._men(t)
        dn = min((math.hypot(x - v["x"], z - v["z"]) for x, z in men), default=None)
        try: reach = c.board_reach(v, now)
        except Exception: reach = 90.0 if c.is_base(v) else 35.0
        if dn is None: return "no man of its team on foot"
        if dn > reach: return f"no man of its team within boarding reach ({reach:.0f} m)"
        if now - (getattr(getattr(c, "soft", None), "left", None) or {}).get(v.get("root"), -1e9) < 60.0: return SOFT_WHY   # s8t509 [V w551]: the French bus, 'men in reach, none took it 93 %', was reported as a fault in every bundle
        return "men in reach, none took it"

    def _why_parked(self, v):
        nv_ = getattr(self.crew, "naval", None)
        if nv_ is not None and nv_.is_ship(v):   # a ship's driver: its naval mission (SHIPMODE reason), not the land drive state
            ns_ = (getattr(nv_, "st", None) or {}).get(v["root"]) or {}
            return "ship: " + ((ns_.get("why_m") or ns_.get("why") or "-").split(" at ")[0].split(" -> ")[0])[:60]
        st = self.crew.vs.get(v["root"]) or {}
        w = st.get("halt_why") or st.get("why") or "-"
        g = "no goal" if st.get("goal") is None else ("route planning" if st.get("job") else ("no route" if not st.get("path") else "on a route"))
        return f"mode {st.get('mode') or '-'}: {w}, {g}"

    def note(self, ship, what, n=1.0):
        """SHIPSTRAND events (crew.ship_hold / naval ferry): what = 'swim' / 'ferry_s' / 'noferry'"""
        e = self.cdk.setdefault(ship or "?", {"wait": 0.0, "max": 0.0})
        _bump(e, what, n)

    # ---------------- sample
    def tick(self, now):
        if now - self.t < SAMPLE_S: return
        dt = min(now - self.t, 2.0 * SAMPLE_S) if self.t else 0.0; self.t = now
        if getattr(self.ctx, "frozen", False) or dt <= 0.0: return
        c = self.crew
        for v in list(c.veh.v.values()):
            if v.get("objective") or not v.get("mobile") or v.get("x") is None: continue
            if not c.veh.alive(v): self.was.pop(v["root"], None); continue
            try: t = c.own_team(v)
            except Exception: t = None
            t = t if t in (1, 2) else 0
            nm = (v.get("name") or "?").lower(); k = f"{nm}|{t}"
            e = self.cur.get(k)
            if e is None:
                e = self.cur[k] = {"name": v.get("name") or nm, "team": t, "vt": v.get("vtype"), "role": None, "roots": [], "alive": 0.0, "crewed": 0.0, "moving": 0.0,
                                   "parked": 0.0, "empty": 0.0, "human": 0.0, "boards": 0, "we": {}, "wp": {}, "near": []}
                try: e["role"] = c.role(v)
                except Exception: pass
            if v["root"] not in e["roots"]: e["roots"].append(v["root"])
            e["alive"] += dt
            crew_ = list(v.get("crew") or []); hum = "H" in crew_ or bool(v.get("pcrew"))
            occ = bool(crew_) or hum
            if occ and not self.was.get(v["root"], True): e["boards"] += 1
            self.was[v["root"]] = occ
            if hum: e["human"] += dt; continue
            if occ:
                e["crewed"] += dt; sp_ = abs(v.get("speed") or 0.0)
                if sp_ > MOVE_V: e["moving"] += dt
                elif sp_ < PARK_V:
                    dr = c.driver_of(v)
                    if dr is not None and self.controlled(dr) and (self.ctx.bots.get(dr) or {}).get("kind") == 2:
                        e["parked"] += dt; _bump(e["wp"], self._why_parked(v), dt)
                continue
            e["empty"] += dt
            w = self.why_empty(v, t, now); _bump(e["we"], w, dt)
            if w.startswith("no man of its team within") and len(e["near"]) < 400:
                dn = min((math.hypot(x - v["x"], z - v["z"]) for x, z in self._men(t)), default=None)
                if dn is not None: e["near"].append(round(dn))
        # spawns
        nv = getattr(c, "naval", None)
        for i, b in self.ctx.bots.items():
            if b.get("kind") != 2 or b.get("x") is None or not self.controlled(i): continue
            s = self.sp.get(i); sol = b.get("sol")
            if s is None or s[0] != sol:
                if s is None and i not in self.seen0: self.seen0.add(i); self.sp[i] = [sol, b["x"], b["z"], now, "skip", None]; continue   # met mid-life at the start
                S = nv.on_ship(b) if nv is not None else None
                lab = (f"deck of {S.get('name')}" if S is not None else f"({int(b['x'] // SPOT_M * SPOT_M)},{int(b['z'] // SPOT_M * SPOT_M)})") + f" t{c.team(i)}"
                s = self.sp[i] = [sol, b["x"], b["z"], now, None, lab, S["root"] if S is not None else None]
                self.csp.setdefault(lab, [0, 0, 0])[0] += 1
            if s[4] is not None: continue
            gone = b.get("veh") not in ONFOOT or b.get("bseat") == 1
            if not gone:
                if len(s) > 6 and s[6] is not None: gone = nv is None or nv.on_ship(b) is None
                else: gone = math.hypot(b["x"] - s[1], b["z"] - s[2]) > SPAWN_HOLD_M
            if gone: s[4] = "left"; self.csp.setdefault(s[5], [0, 0, 0])[1] += 1   # (a life that began last round counts in this one)
            elif now - s[3] > SPAWN_HOLD_S: s[4] = "held"; self.csp.setdefault(s[5], [0, 0, 0])[2] += 1
        for i in [i for i in self.sp if i not in self.ctx.bots]: self.sp.pop(i, None)
        # ship decks (crew.ship_hold's clocks: [start, ship, last])
        for i, w_ in list((c.__dict__.get("_swait") or {}).items()):
            if now - w_[2] > 3.0 or not isinstance(w_[1], dict): continue
            e = self.cdk.setdefault(w_[1].get("name") or "?", {"wait": 0.0, "max": 0.0})
            e["wait"] += dt; e["max"] = max(e["max"], now - w_[0])

    # ---------------- round end
    def round_end(self, now, why="round"):
        try: return self._round_end(now, why)
        finally: self.cur, self.csp, self.cdk = {}, {}, {}; self.was = {}

    def _round_end(self, now, why):
        cur = self.cur
        if not cur and not self.csp: return None
        if sum(e["alive"] for e in cur.values()) < 60.0 and not any(v[0] for v in self.csp.values()): return None   # nothing played
        d = self.d; d["rounds"] += 1; R = d["rounds"]
        last = {}
        for k, e in cur.items():
            e = dict(e); nr = len(e.pop("roots")); nr_ = e.pop("near")
            e["n"] = nr; e["near_med"] = sorted(nr_)[len(nr_) // 2] if nr_ else None
            last[k] = e
            T = d["t"].setdefault(k, {"name": e["name"], "team": e["team"], "vt": e["vt"], "role": e["role"], "r": 0, "alive": 0.0, "crewed": 0.0, "moving": 0.0,
                                      "parked": 0.0, "empty": 0.0, "human": 0.0, "boards": 0, "we": {}, "wp": {}, "never": 0})
            T["r"] += 1; T["role"] = e["role"] or T.get("role")
            for f in ("alive", "crewed", "moving", "parked", "empty", "human"): T[f] = round(T[f] + e[f], 1)
            T["boards"] += e["boards"]
            T["never"] = T["never"] + 1 if (e["crewed"] <= 0 and e["human"] <= 0 and e["we"].get(SOFT_WHY, 0.0) < 0.3 * max(e["empty"], 1.0)) else 0   # s8t509: left standing on purpose is no fault
            for f in ("we", "wp"):
                for a, n in e[f].items(): _bump(T[f], a, round(n, 1))
                T[f] = dict(sorted(T[f].items(), key=lambda q: -q[1])[:8])
        d["last"] = {"r": R, "time": time.strftime("%Y-%m-%d %H:%M"), "why": why, "t": last, "spawn": self.csp, "deck": self.cdk}
        for lab, (n, l_, h_) in self.csp.items():
            S = d["spawn"].setdefault(lab, [0, 0, 0]); S[0] += n; S[1] += l_; S[2] += h_
        for nm, e in self.cdk.items():
            S = d["deck"].setdefault(nm, {})
            for f, n in e.items(): S[f] = round(max(S.get(f, 0.0), n) if f == "max" else S.get(f, 0.0) + n, 1)
        al = sum(e["alive"] for e in cur.values()); cr = sum(e["crewed"] + e["human"] for e in cur.values())
        d["hist"] = (d["hist"] + [[R, time.strftime("%Y-%m-%d %H:%M"), len(cur), round(100.0 * cr / max(al, 1.0))]])[-30:]
        self._save()
        nev = [k for k, e in last.items() if e["crewed"] <= 0 and e["human"] <= 0 and e["alive"] > 60.0 and e["team"]]   # t0 (no side): said apart
        ns0 = sum(1 for e in last.values() if not e["team"])
        pk = sorted(last.items(), key=lambda q: -q[1]["parked"])[:3]
        self.log(f"VEHAUDIT {why} end ({R} rounds): {len(last)} vehicle types, crewed {100.0 * cr / max(al, 1.0):.0f} % of vehicle time; never crewed: "
                 + (", ".join(f"{last[k]['name']} t{last[k]['team']} ({self._top(last[k]['we'], 1)})" for k in nev[:6]) or "none")
                 + (f" (+ {ns0} types with no side)" if ns0 else "")
                 + "; parked longest: " + (", ".join(f"{e['name']} t{e['team']} {e['parked'] / 60:.1f} min ({self._top(e['wp'], 1)})" for _, e in pk if e["parked"] > 30) or "none")
                 + "; spawns held: " + (", ".join(f"{lab} {h}/{n}" for lab, (n, l_, h) in sorted(self.csp.items(), key=lambda q: -q[1][2])[:4] if h) or "none"))
        return True

    def _save(self):
        if not self.path: return
        try:
            tmp = self.path + ".tmp"; json.dump(self.d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.path)
        except OSError as e: self.log(f"VEHAUDIT vehaudit.json not written {e!r}")

    @staticmethod
    def _top(w, n=TOP_WHY):
        tot = sum(w.values()) or 1.0
        return "; ".join(f"{a} {100.0 * s / tot:.0f} %" for a, s in sorted(w.items(), key=lambda q: -q[1])[:n]) or "-"

    # ---------------- report
    def report(self):
        d = self.d; L = []
        lst = d.get("last") or {}
        L.append(f"Vehicle use (brainlib/vehaudit.py, switch vehaudit; {d['rounds']} rounds counted on this map, last round {lst.get('time', '-')}).")
        L.append("  Per vehicle type and team (t0 = no side): minutes alive / crewed / moving / parked with a bot driver / empty, boardings; why parked")
        L.append("  and why empty, as shares of that time. Last round first, then all rounds.")
        rows = sorted((lst.get("t") or {}).items(), key=lambda q: (not q[1]["team"], -q[1]["alive"]))   # sided vehicles first, then t0
        for k, e in rows[:30]:
            L.append(f"  {e['name']} t{e['team']} ({e.get('role') or e.get('vt') or '?'}, {e.get('n', 1)} vehicles): alive {e['alive'] / 60:.1f}, crewed {e['crewed'] / 60:.1f}"
                     f" (+ humans {e['human'] / 60:.1f}), moving {e['moving'] / 60:.1f}, parked {e['parked'] / 60:.1f}, empty {e['empty'] / 60:.1f} min, boarded {e['boards']}x"
                     + (" - NEVER CREWED" if e["crewed"] <= 0 and e["human"] <= 0 else ""))
            if e["parked"] > 30: L.append(f"      parked: {self._top(e['wp'])}")
            if e["empty"] > 30: L.append(f"      empty: {self._top(e['we'])}" + (f" (nearest own man median {e['near_med']} m)" if e.get("near_med") is not None else ""))
        tot = sorted(d["t"].items(), key=lambda q: -q[1]["alive"])
        if tot:
            L.append("  All rounds:")
            for k, T in tot[:30]:
                L.append(f"  {T['name']} t{T['team']}: {T['r']} rounds, crewed {100.0 * (T['crewed'] + T['human']) / max(T['alive'], 1.0):.0f} % of {T['alive'] / 60:.0f} min,"
                         f" parked {T['parked'] / 60:.1f} min, boarded {T['boards']}x" + (f", not crewed the last {T['never']} rounds" if T.get("never") else "")
                         + (f" | empty: {self._top(T['we'], 2)}" if T["empty"] > 60 else ""))
        sp = [(lab, v) for lab, v in (lst.get("spawn") or {}).items() if v[2] >= 3 and v[2] >= 0.5 * max(1, v[1] + v[2])]
        L.append(f"  Spawns men did not leave last round (still within {SPAWN_HOLD_M:.0f} m / on the ship after {SPAWN_HOLD_S / 60:.0f} min; guards and"
                 " holders count, men at a gun count as gone): " + (", ".join(f"{lab} {v[2]} of {v[0]}" for lab, v in sorted(sp, key=lambda q: -q[1][2])[:8]) or "none"))
        dk = lst.get("deck") or {}
        if dk:
            L.append("  Ship decks last round (men with nothing to board): " + "; ".join(
                f"{nm}: {e.get('wait', 0.0):.0f} bot-s waiting, longest {e.get('max', 0.0):.0f} s" + (f", swam ashore {e['swim']:.0f}" if e.get("swim") else "")
                + (f", ferried {e['ferry_s'] / 60:.1f} min" if e.get("ferry_s") else "") + (f", no ferry station {e['noferry']:.0f}x" if e.get("noferry") else "")
                for nm, e in sorted(dk.items(), key=lambda q: -q[1].get("wait", 0.0))[:6]))
        try:   # s8t453 SHIP WALK CHECK (tools/navalgen.py walk_check, map build) + TRAPFIX moves this run
            nv_ = getattr(self.crew, "naval", None); sh_ = ((getattr(nv_, "nd", None) or {}).get("ships") or {}) if nv_ is not None else {}
            wc_ = [(t, e["walk_check"]) for t, e in sorted(sh_.items()) if isinstance(e.get("walk_check"), dict) and e.get("spawnpoints")]   # ships men spawn on
            if sh_ and not any("walk_check" in e for e in sh_.values()):
                L.append("  Ship walk check (map build): not in this map's naval.json (built before MAPGEN 42) - it is redone at the next start.")
            for t, w in wc_[:10]:
                bad_ = [s_ for s_ in (w.get("spawns") or []) if s_.get("verdict") not in ("ok", None)]
                L.append(f"  Ship walk check (map build) {t}: {w.get('verdict')}; ways off {w.get('ways_off')}; {w.get('trapped_nodes', '?')} of {w.get('nodes', '?')} deck"
                         " nodes lead nowhere" + ("" if not bad_ else " | " + "; ".join(f"{s_.get('name')} {s_.get('pos')}: {s_.get('verdict')} ({s_.get('why', '')})" for s_ in bad_[:4])))
            tn_ = getattr(nv_, "trapped_n", None)
            if tn_: L.append("  Men moved off a deck piece with no way off this run (naval TRAPFIX / SPAWNFIX): " + ", ".join(f"{k} {v}" for k, v in tn_.most_common(6)))
        except Exception as e_: L.append(f"  Ship walk check: report failed {e_!r}")
        L.append("  Switches: vehaudit (this report), vehwake (wider boarding reach for vehicles left empty), shipstrand (stranded ship decks: swim / ferry),"
                 " trapfix (men on a deck piece with no way off are moved; map build switch shipwalk); delete vehaudit.json to start afresh.")
        return L

    def unresolved(self):
        out = []
        for k, T in self.d["t"].items():
            if T.get("never", 0) >= NEVER_ROUNDS and T["alive"] >= NEVER_MIN * 60.0 and T.get("team"):   # (t0 = no side: craft hung on ships etc.)
                out.append(f"{T['name']} t{T['team']} not crewed in the last {T['never']} rounds ({T['alive'] / 60:.0f} min alive): {self._top(T['we'], 2)}")
        for nm, e in ((self.d.get("last") or {}).get("deck") or {}).items():   # s8t509: the last round's (the all-time maximum never cleared)
            if e.get("max", 0.0) > 300.0: out.append(f"men waited on the deck of {nm} up to {e['max']:.0f} s with nothing to board")
        return out
