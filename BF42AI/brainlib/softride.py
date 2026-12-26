"""s8t504 SOFTRIDE / SOFTDROP: men in a soft truck.
USER 2026-12-22, BF1918 Amiens: 'the Allies on this map rely too heavily and all boarding the transport truck which drives them head on into enemy AT through the bridge chokepoint and they die every single
time. In situations like this - i.e. a chokepoint, facing enemy AT without friendly support, head on assault, etc) it would be more beneficial if the soldiers fought on foot and used their weapons/flanks'.
FACTS [V log + replay of that round]: Frz_Bus (50 hp, 6 seats) lost with 6 men aboard at 23:29:41 (bomb), 6 at 23:31:56, 4 at 23:33:40; every trip read 'load -> transport: 0 passengers aboard': the bench seats
let men fire (limits -110..110 / -40..10) and crew.pax_gunseat took only a pitch span of 120 deg and more for a bench, so the five men were 'gunners' and got no order to leave (fixed there: PAXSEAT).
First_Line lies 286 m from the French spawn: 55 s on foot, 30 s of loading + 40-60 s by bus.
RULES [D], bot drivers only:
 soft = a transport (role apc) of SOFT_HP health at most that small arms hurt, that does not float, with passenger seats; truck = a jeep-class vehicle with three passenger seats or more
 softride (soft): nobody boards for a trip whose ride, up to the place where the men get out, is shorter than WORTH_M; one without a gun gets no driver for it either
 softdrop (soft, and truck with two men aboard or more): the men get out, all at once,
   DROP_M short of a point the enemy holds or stands at; before a bridge / narrow way within LANE_M whose far end enemies watch (known within FAR_R, or the point itself is that near) or where a vehicle was lost;
   before a place where the team lost a vehicle within LOSS_S; never in a narrow way, on a bridge or in the water, nor within START_M of where the trip began.
Under fire a soft truck's men jump at any speed (crew.apc_mission)."""
import math
from . import switches as _sw
SOFTRIDE_ON, SOFTDROP_ON = _sw.flag("softride", True), _sw.flag("softdrop", True)
ON = SOFTRIDE_ON or SOFTDROP_ON
SOFT_HP, WORTH_M, DROP_M, OWN_DROP_M, GUN_DROP_M = 90.0, 200.0, 180.0, 30.0, 120.0
LANE_M, FAR_R, HOT_R, LOSS_S, LOSS_R, LOSS_AHEAD_M, START_M, CLEAR_M = 70.0, 150.0, 100.0, 240.0, 50.0, 90.0, 80.0, 12.0
NARROW_M, SPAN_LIM_M = 11.0, 12.0   # a way less than NARROW_M wide between closed cells is narrow. FACT [V vnav of bf1918_amiens along the lost buses' ways]: its two bridges are 6-7 and 9-10 m wide, open road 14 m and more to each side; the level has no 'decks' and the lane book knows a lane only once a vehicle came to it


class SoftRide:
    def __init__(self, crew): self.c = crew; self.ctx = crew.ctx; self._s = {}; self._w = {}; self.n = 0

    # ---- which vehicles
    def _small(self, v):
        """a rifle / MG a soldier carries hurts vehicle v (damage table of the mod)"""
        D = getattr(self.c.veh, "data", None) or {}; m = str(v.get("material") if v.get("material") is not None else self.c.data(v).get("material")); T = D.get("damage") or {}
        return any((T.get(str(q.get("att_direct"))) or {}).get(m, 0.0) > 0.0 for q in (D.get("items") or {}).values()
                   if q.get("item_index") == 3 and not q.get("ai_thrown") and not q.get("radius") and (q.get("velocity") or 0.0) > 300.0 and (q.get("ai_strength") or {}).get("HeavyArmour", 0.0) <= 0.0)

    def soft(self, v):
        n = (v.get("name") or "").lower(); r = self._s.get(n)
        if r is None:
            d = self.c.data(v); hp = v.get("hpmax") or d.get("hp"); ss = self.c.seats(v) or []
            r = self._s[n] = bool(self.c.role(v) == "apc" and hp and hp <= SOFT_HP and not d.get("amphibious") and any((s or {}).get("role") == "passenger" for s in ss[1:]) and self._small(v))
            if r: self.ctx.log(f"SOFTRIDE {v.get('name')}: a soft transport ({hp:.0f} hp, small arms hurt it)")
        return r

    def truck(self, v): return self.c.role(v) == "jeep" and sum(1 for s in (self.c.seats(v) or [])[1:] if (s or {}).get("role") == "passenger") >= 3

    def armed(self, v): return any((s or {}).get("role") == "gunner" and (s or {}).get("weapons") for s in (self.c.seats(v) or [])[1:])

    def ammo(self, v): a = getattr(self.c, "ammo", None); return a is not None and a.seat(v) is not None

    def person(self, v): return "H" in (v.get("crew") or []) or self.c.person_drives(v)

    def owner(self, n): return self.c.cps.owner.get(n) if self.c.cps is not None else None

    # ---- (1) worth the ride?
    def worth(self, i, v, t, now):
        k = (v["root"], t); q = self._w.get(k)
        if q is None or now - q[0] > 2.0:
            n, cp = self.c.objective(t, v, "apc", now, who=i); r = True
            if cp is not None: r = math.hypot(cp[0] - v["x"], cp[1] - v["z"]) - (OWN_DROP_M if self.owner(n) == t else DROP_M) >= WORTH_M
            q = self._w[k] = (now, r, n)
        return q[1]

    def no_ride(self, i, v, t, seat, now):
        """man i does not take this seat (driver / passenger) of soft transport v: the trip is too short to be worth it"""
        if not SOFTRIDE_ON or seat == "gunner" or not self.soft(v) or self.ammo(v) or self.person(v) or (seat == "driver" and self.armed(v)): return False
        r = not self.worth(i, v, t, now)
        if r: self.__dict__.setdefault("left", {})[v.get("root")] = now   # s8t509: vehaudit knows why it stands empty
        return r

    def stay(self, i, v, st, t, pas, now):
        """it stands loading for a trip not worth it (its point changed, or it came back for more men): everyone out -> True"""
        if not SOFTRIDE_ON or not self.soft(v) or self.ammo(v) or self.person(v) or self.worth(i, v, t, now): st.pop("soft_stay", None); return False
        if now - st.setdefault("soft_stay", now) < 2.0: return False
        out = list(pas) + ([] if self.armed(v) else [i])
        if not out: return False
        for c in out: self.c.request_exit(c, "short trip - on foot", now, v["root"])
        if st.get("soft_stay_l") is None: st["soft_stay_l"] = now; self.ctx.inc("softride_foot"); self.ctx.log(f"SOFTRIDE {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}): the ride to {self._w[(v['root'], t)][2]} is too short to be worth it - {len(out)} men go on foot")
        return True

    # ---- (2) out before it is too late
    def _tight(self, x, z, ux, uz):
        """the open ground to both sides of a way along (ux, uz) is less than NARROW_M wide; a closed cell says nothing"""
        f = getattr(self.c.vn, "span", None)
        if f is None: return False
        a, b = f(x, z, uz, -ux, SPAN_LIM_M, 1.0); return 0.0 < a + b < NARROW_M

    def _narrow(self, x, z, m=2.0, u=None):
        vn = self.c.vn; lb = getattr(getattr(self.c, "vdrv", None), "lb", None)
        return bool((vn is not None and vn.k(x, z) in (vn.vd or {})) or (lb is not None and lb.near(x, z, m, 20.0)) or (u is not None and self._tight(x, z, *u)))

    def in_way(self, x, z, st=None):
        """on a bridge, at its mouth, in a narrow way (with st: on the way it drives, CLEAR_M before one too): nobody stops here"""
        tp = getattr(self.c, "tpos", None)
        if self._narrow(x, z, CLEAR_M) or (tp is not None and tp.at_mouth(x, z)): return True
        return st is not None and any(m <= CLEAR_M and self._tight(qx, qz, *u) for m, qx, qz, u in self._ahead(st, x, z, CLEAR_M))

    def _ahead(self, st, x, z, far):
        """points every 4 m along the way ahead, `far` metres of it -> (metres, x, z, its direction there)"""
        L = 0.0; px, pz = x, z
        for p in st.get("path") or ():
            d = math.hypot(p[0] - px, p[1] - pz); k = max(1, int(d // 4.0))
            if d < 1e-6: continue
            u = ((p[0] - px) / d, (p[1] - pz) / d)
            for q in range(1, k + 1): yield L + d * q / k, px + (p[0] - px) * q / k, pz + (p[1] - pz) * q / k, u
            L += d; px, pz = p[0], p[1]
            if L > far: return

    def drop(self, v, st, t, n, cp, d_cp, pas, now):
        """-> why the men of truck v get out here and now, or None"""
        if not SOFTDROP_ON or not pas or self.owner(n) == t or self.person(v): return None
        x, z = v["x"], v["z"]; s = st.get("soft0"); k = (st.get("cp"), st.get("t_mode"))
        if s is None or s[0] != k or now - s[3] > 20.0: s = st["soft0"] = [k, x, z, now]
        s[3] = now
        if now - st.get("soft_c", -1e9) < 0.4: return None
        st["soft_c"] = now
        if math.hypot(x - s[1], z - s[2]) < START_M or self.c.veh_wet(v) or self.in_way(x, z, st): return None
        E = self.c.known_enemies(t, now); hot = any(math.hypot(e[0] - cp[0], e[1] - cp[1]) < HOT_R for e in E); held = self.owner(n) in (1, 2) and self.c.role(v) == "apc"
        if d_cp <= DROP_M and (hot or held): return f"{d_cp:.0f} m short of {n}, {'enemies stand there' if hot else 'the enemy holds it'}"
        tp = getattr(self.c, "tpos", None); lost = [q for q in (tp.loss.get(t) or () if tp is not None else ()) if now - q[2] < LOSS_S]
        a = b = None
        for m, qx, qz, u in self._ahead(st, x, z, LANE_M + 200.0):
            if a is None:
                if m <= LOSS_AHEAD_M and any(math.hypot(qx - q[0], qz - q[1]) < LOSS_R for q in lost): return f"a vehicle of ours was lost {m:.0f} m ahead"
                if m > LOSS_AHEAD_M: return None
                if m <= LANE_M and self._narrow(qx, qz, u=u): a = (m, qx, qz); b = [m, qx, qz]
            elif self._narrow(qx, qz, u=u): b = [m, qx, qz]
            elif m - b[0] > 16.0: break
        if a is None or b[0] - a[0] < 8.0: return None
        near = lambda px, pz, r: math.hypot(px - b[1], pz - b[2]) < r or math.hypot(px - a[1], pz - a[2]) < r
        if any(near(e[0], e[1], FAR_R) for e in E): return f"{a[0]:.0f} m before a narrow way of {b[0] - a[0]:.0f} m that enemies watch"
        if (hot or held) and math.hypot(cp[0] - b[1], cp[1] - b[2]) < FAR_R: return f"{a[0]:.0f} m before a narrow way of {b[0] - a[0]:.0f} m that ends at {n}"
        if any(near(q[0], q[1], LOSS_R) for q in lost): return f"{a[0]:.0f} m before a narrow way where a vehicle of ours was lost"
        return None

    def note(self, v, why, pas):
        self.ctx.inc("softdrop"); self.n += 1
        if self.n <= 80: self.ctx.log(f"SOFTDROP {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}): {len(pas)} men get out - {why}")
