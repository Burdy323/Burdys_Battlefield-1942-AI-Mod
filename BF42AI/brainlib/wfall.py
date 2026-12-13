"""v59z190 WASSERFALL - the bots fire the Wasserfall and fly its rocket (USER 2026-11-25 09:21 Mimoyecques test: 'The bots should know how to use the
Wasserfall rocket - you can see me using it').
FACTS [V XPack2 Objects archives, tools/gamefs.py]:
  - Wasserfall (VTArtillery, wasserfallspawner at V3_Complex (1042.2,86.9,443.1), SpawnDelay 120): Wasserfall_Ramp_Rot yaw on c_PIMouseLookX
    (20 deg/s), Wasserfall_Ramp pitch 0..70 on c_PIMouseLookY (15 deg/s), WasserfallFireArmsBundle (default c_PIFire) fires the projectile
    template WasserfallRocket at 45 m/s, magSize 1, reloadtime 20, disableWhenFired 1; sonar radius 410 (radar mode); its AI template:
    isAntiAircraft 1, weapon strength Air 10 / Infantry 5 / LightArmour 2 / HeavyArmour 0.
  - WasserfallRocket = a PlayerControlObject, VTFighter: wings on c_PIPitch / c_PIRoll / c_PIYaw like a plane, an Engine; WasserFallGuns on
    c_PIAltFire, AltFireOnce, magSize 1, DestroyVehicleWhenNoAmmo 1, 25 positions -> WasserFallProjectile 400 m/s, ttl 1.5 s, fireDev 10 /
    minDev 15 deg (one shotgun burst, then the rocket is gone); AI maxSpeed 160, turnRadius 55; hp 10.
  - [V bf42brain.log 09:29:06-15 + replay 20261125-092152] the player sat in the launcher 3 s, fired; the game moved him into the rocket
    ('HUMANVEH entered WasserfallRocket (VTFighter)') which went straight up (1042,94) -> (1042,142) in 0.6 s, 73-107 m/s, turned west over
    (965,218,422) and dived into the ground at (831,74,407) 4.5 s after the launch; 2 s later he was back in the launcher.
  - [V bf42brain.log] 8 bots boarded the launcher ('BOARD ... Wasserfall (arty, base) as driver'); the gunner code took it for a gun ('weapon None
    limits (0.0, 0.0, 0.0, 70.0)', gunY +1.00 = the rocket points straight up at ramp pitch 0) and swung it at ground targets below its arc; it
    never fired.
  - [V bf42ai.c flyCmd / flyTick] 'fly' modes 1 TAKEOFF (the only one with the roll / pitch / yaw sign pulses - an unknown sign gives that axis
    no output in modes 2-5), 2 FLYTO, 3 PURSUE (lead on the target's velocity), 4 DIVE (phase 1 dive at T, 'bomb release' = AltFire slot 23 at
    the release height, then pull-out); 'alt i ms' = AltFire held (slot 23).
DESIGN [D, untested in a game]: the launcher bot picks a target every second - an enemy plane in the air within WF_PLANE_M (air.enemy_planes:
seen or team-known), else a known enemy land vehicle or a group of >= WF_GROUP_N known soldiers (none of ours within WF_FF_M) WF_GROUND_MIN_M..
WF_GROUND_M away - and fires (ramp left vertical, as the player did) once per WF_RELOAD_S; with nothing for WF_IDLE_S it leaves. In the rocket:
TAKEOFF mode until the DLL knows the roll and pitch signs (stored per template afterwards, air.learn_signs), then PURSUE a plane / DIVE at a
ground target; burst (alt) within WF_BURST_M of a plane or when it passes after coming within WF_PASS_M, within WF_GROUND_BURST_M of a ground
target (the DIVE's own release fires it too), and at WF_MAX_S whatever. WFALL lines log every launch, each second of flight and the result."""
import math, time

LAUNCHER, ROCKET = "wasserfall", "wasserfallrocket"
PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")
WF_PLANE_M = 900.0
WF_GROUND_MIN_M, WF_GROUND_M, WF_GROUP_R, WF_GROUP_N, WF_FF_M = 120.0, 450.0, 12.0, 3, 25.0
WF_RELOAD_S, WF_FIRE_MS, WF_IDLE_S, WF_PICK_S = 21.0, 400, 90.0, 1.0
WF_BURST_M, WF_PASS_M, WF_GROUND_BURST_M, WF_MAX_S = 30.0, 70.0, 35.0, 25.0
WF_SPD, WF_REL_H, WF_DIVE_DEG, WF_LEARN_MAX_S, WF_LOG_S = 140.0, 40.0, 50.0, 6.0, 1.0


def _d3(a, b): return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


class Wasserfall:
    def __init__(self, ctx, naval):
        self.ctx, self.nv, self.crew, self.veh = ctx, naval, naval.crew, naval.veh
        self.job = {}   # bot -> the current shot: kind / target / launch time / flight state
        self.lst = {}   # bot -> launcher state (root, last fire, last target time)

    @property
    def air(self): return getattr(self.nv, "air", None)

    @staticmethod
    def is_launcher(W): return bool(W) and (W.get("name") or "").lower() == LAUNCHER

    @staticmethod
    def is_rocket(W): return bool(W) and (W.get("name") or "").lower() == ROCKET

    # ------------------------------------------------------------------ targets
    def _ground_y(self, x, z, dflt):
        vn = getattr(self.crew, "vn", None)
        try: return float(vn.height(x, z)) if vn is not None else dflt
        except Exception: return dflt

    def pick(self, i, t, P, now):
        """-> (kind 'plane' / 'ground', key, (x, y, z), name) or None"""
        a = self.air
        if a is not None:
            for v in a.enemy_planes(i, t, P[0], P[1], P[2], now):
                if _d3(P, (v["x"], v["y"], v["z"])) <= WF_PLANE_M: return ("plane", v["root"], (v["x"], v["y"], v["z"]), v.get("name"))
        try: kn = self.crew.known_enemies(t, now)
        except Exception: kn = []
        own = [(bj["x"], bj["z"]) for j, bj in self.ctx.bots.items() if bj.get("x") is not None and self.crew.team(j) == t]
        def ff(x, z): return any(math.hypot(x - q[0], z - q[1]) < WF_FF_M for q in own)
        for d, e in sorted(((math.hypot(e[0] - P[0], e[1] - P[2]), e) for e in kn if e[2] == "vehicle"), key=lambda q: q[0]):
            v = self.veh.v.get(e[3])
            if v is None or v.get("vtype") in PLANE_VT or not (WF_GROUND_MIN_M <= d <= WF_GROUND_M) or ff(v["x"], v["z"]): continue
            return ("ground", e[3], (v["x"], v.get("y") if v.get("y") is not None else self._ground_y(v["x"], v["z"], P[1]), v["z"]), v.get("name"))
        sol = [e for e in kn if e[2] == "soldier" and WF_GROUND_MIN_M <= math.hypot(e[0] - P[0], e[1] - P[2]) <= WF_GROUND_M]
        best = None
        for e in sol:
            n = sum(1 for q in sol if math.hypot(q[0] - e[0], q[1] - e[1]) <= WF_GROUP_R)
            if n >= WF_GROUP_N and (best is None or n > best[0]) and not ff(e[0], e[1]): best = (n, e)
        if best is not None:
            e = best[1]; return ("ground", ("grp", e[3]), (e[0], self._ground_y(e[0], e[1], P[1]), e[1]), f"{best[0]} soldiers")
        return None

    # ------------------------------------------------------------------ the launcher
    def seat_step(self, i, b, now):
        """seated bot i (bf42brain wfall_step, before the crew / gunner code): True when it mans a Wasserfall launcher or flies its rocket and this
        module drove it. The rocket is not in vehicles_<mod>.json (a projectile template) -> its row is not 'mobile', so crew.native_seat / craft_tick
        would not see it and the gun code would press E ('no gun fields') - hence here, ahead of them [V vehicles.py mobile = data ai_max_speed]"""
        if b.get("veh") in (None, "0x00000000", "0"): return False
        W = self.crew.vehicle_of_bot(i)
        if self.is_launcher(W): return self.launcher_step(i, b, now, W)
        if self.is_rocket(W) and b.get("veh") == W["root"]: return self.rocket_step(i, b, W, now)
        return False

    def launcher_step(self, i, b, now, W=None):
        """seated bot i: True when it mans a Wasserfall launcher (this module drives it), else False"""
        if W is None:
            if b.get("veh") in (None, "0x00000000", "0"): return False
            W = self.crew.vehicle_of_bot(i)
        if not self.is_launcher(W): return False
        t = self.crew.team(i); s = self.lst.get(i)
        if s is None or s["root"] != W["root"]:
            s = self.lst[i] = dict(root=W["root"], t0=now, fire_t=-1e9, tgt_t=now, pick_t=-1e9, tgt=None, n=0)
            self.ctx.inc("wfall_man"); self.ctx.log(f"WFALL bot{i} t{t} mans the Wasserfall at ({W['x']:.0f},{W.get('y', 0):.0f},{W['z']:.0f})")
        j = self.job.get(i)
        if j is not None and j.get("flown"): self.end_flight(i, j, now, "back in the launcher")
        P = (W["x"], W.get("y") or 0.0, W["z"])
        if now - s["pick_t"] >= WF_PICK_S: s["pick_t"] = now; s["tgt"] = self.pick(i, t, P, now)
        tg = s["tgt"]
        if tg is not None: s["tgt_t"] = now
        ammo = b.get("gammo")
        ready = now - s["fire_t"] >= WF_RELOAD_S and (ammo is None or ammo >= 1)
        if tg is not None and ready:
            s["fire_t"] = now; s["n"] += 1; s["hold_t"] = now + 0.5   # no zero-input hold over the 400 ms press
            self.job[i] = dict(kind=tg[0], key=tg[1], pos=tg[2], name=tg[3], t_fire=now, launcher=W["root"], flown=False, dmin=1e9, log_t=-1e9, n=s["n"])
            self.ctx.send(f"ctl {i} 0 0 {WF_FIRE_MS} 1 0"); self.ctx.inc("wfall_launch_" + tg[0])
            self.ctx.log(f"WFALL bot{i} t{t} launches at {tg[3]} ({tg[0]}) {_d3(tg[2], P):.0f} m from the launcher (shot {s['n']}, ammo {ammo})")
            return True
        if tg is None and now - s["tgt_t"] > WF_IDLE_S:
            self.ctx.send(f"use {i}"); self.ctx.inc("wfall_idle_leave"); self.lst.pop(i, None)
            ref_ = getattr(self.crew, "refused", None)
            if isinstance(ref_, dict): ref_[W["root"]] = now + WF_IDLE_S   # nobody re-boards it at once (want_board skips a refused root 60 s)
            self.ctx.log(f"WFALL bot{i} leaves the Wasserfall: nothing to fire at for {WF_IDLE_S:.0f} s ({s['n']} shots)")
            return True
        if now - s.get("hold_t", -1e9) > 0.3: s["hold_t"] = now; self.ctx.send(f"ctl {i} 0 0 400 0 0")
        return True

    # ------------------------------------------------------------------ the rocket
    def rocket_step(self, i, b, W, now):
        """bot i drives rocket W -> True (handled every tick it sits in it)"""
        a = self.air
        if a is None: return False
        t = self.crew.team(i); j = self.job.get(i)
        if j is None or j.get("rocket") not in (None, W["root"]):   # a rocket with no launch record (a takeover) - pick from here
            tg = self.pick(i, t, (W["x"], W.get("y") or 0.0, W["z"]), now)
            j = self.job[i] = dict(kind=tg[0] if tg else None, key=tg[1] if tg else None, pos=tg[2] if tg else None, name=tg[3] if tg else None,
                                   t_fire=now, launcher=None, flown=False, dmin=1e9, log_t=-1e9, n=0)
        st = j.setdefault("st", dict(i=i, tpl=ROCKET, why="wasserfall", root=W["root"]))
        if not j["flown"]:
            # the planes' shared pitch prior (air.sign_prior) is not taken for the rocket: its pitch surfaces are not a plane's copy [V Physics.con] -
            # the DLL's TAKEOFF air pulse measures it on the first flight, learn_signs keeps it
            pf_ = a.__dict__.setdefault("_pfail", {}); pf_[ROCKET] = max(pf_.get(ROCKET, 0), 99)
            j["flown"] = True; j["rocket"] = W["root"]; j["t_air"] = now; j["sg0"] = tuple(a.signs(ROCKET)); self.ctx.inc("wfall_fly")
            self.ctx.log(f"WFALL bot{i} flies the rocket at ({W['x']:.0f},{W.get('y', 0):.0f},{W['z']:.0f}) toward {j['name']} ({j['kind']}), stored signs {j['sg0']}")
        if now - a.repq.get(i, -1e9) > 0.2: a.repq[i] = now; self.ctx.send(f"flyrep {i}")
        r = a.rep.get(i) or {}
        fresh = bool(r) and not r.get("off") and time.time() - r.get("t", 0.0) < 1.0
        P = (r["x"], r["y"], r["z"]) if fresh else (W["x"], W.get("y") or 0.0, W["z"])
        age = now - j["t_air"]
        if j["kind"] == "plane":
            T = self.veh.v.get(j["key"])
            if T is None or not self.veh.alive(T):
                tg = next(((v["root"], v) for v in a.enemy_planes(i, t, P[0], P[1], P[2], now) if _d3(P, (v["x"], v["y"], v["z"])) <= WF_PLANE_M), None)
                if tg is not None: j["key"], T = tg; j["name"] = T.get("name"); j["dmin"] = 1e9
                else: T = None
            if T is not None: j["pos"] = (T["x"], T["y"], T["z"])
        elif j["kind"] == "ground" and not isinstance(j["key"], tuple):
            V = self.veh.v.get(j["key"])
            if V is not None and self.veh.alive(V): j["pos"] = (V["x"], V.get("y") if V.get("y") is not None else j["pos"][1], V["z"])
        d = _d3(P, j["pos"]) if j["pos"] is not None else None
        if d is not None: j["dmin"] = min(j["dmin"], d)
        why = None
        if j["pos"] is None or (j["kind"] == "plane" and T is None): why = "no target"
        elif age > WF_MAX_S: why = f"{WF_MAX_S:.0f} s flight limit"
        elif j["kind"] == "plane" and d <= WF_BURST_M: why = f"{d:.0f} m from {j['name']}"
        elif j["kind"] == "plane" and j["dmin"] <= WF_PASS_M and d > j["dmin"] + 8.0: why = f"passing {j['name']} (closest {j['dmin']:.0f} m)"
        elif j["kind"] == "ground" and d <= WF_GROUND_BURST_M: why = f"{d:.0f} m from {j['name']}"
        if why is not None and now - j.get("alt_t", -1e9) > 0.5:
            j["alt_t"] = now; j["burst"] = why; self.ctx.send(f"alt {i} 300"); self.ctx.inc("wfall_burst")
            self.ctx.log(f"WFALL bot{i} bursts the rocket: {why} - {age:.1f} s up, at ({P[0]:.0f},{P[1]:.0f},{P[2]:.0f})")
        sg_ = r.get("signs") if fresh else None
        known_ = (sg_ is not None and sg_[0] != 0 and sg_[1] != 0) or (a.signs(ROCKET)[0] != 0 and a.signs(ROCKET)[1] != 0)
        if sg_ is not None: j["sg"] = sg_
        if not known_ and age < WF_LEARN_MAX_S:
            j["phase"] = "learn"; a.fly(i, st, 1, (P[0], P[1], P[2]), WF_SPD, 1.0, 1.0, 0.0, now=now)   # TAKEOFF: already in the air -> sign pulses
        elif j["pos"] is None: j["phase"] = "none"
        elif j["kind"] == "plane": j["phase"] = "pursue"; a.fly(i, st, 3, j["pos"], WF_SPD, 400.0, 300.0, 5.0, j["key"], now=now)
        else:
            j["phase"] = "dive"; a.fly(i, st, 4, j["pos"], WF_SPD, WF_REL_H, WF_DIVE_DEG, max(80.0, P[1] - j["pos"][1]), now=now)
        if now - j["log_t"] >= WF_LOG_S:
            j["log_t"] = now
            self.ctx.log(f"WFALL bot{i} rocket {j['phase']} {age:.1f} s at ({P[0]:.0f},{P[1]:.0f},{P[2]:.0f}) spd {r.get('spd', W.get('speed', 0.0)) or 0.0:.0f}"
                         f" pitch {r.get('pitch', 0.0) or 0.0:.0f} -> {j['name']} {'' if d is None else f'{d:.0f} m'} signs {sg_}")
        return True

    def end_flight(self, i, j, now, why):
        """the rocket is gone (burst / crash / the bot left it): log the shot, keep the signs the DLL found, free the fly slot"""
        self.job.pop(i, None)
        a = self.air
        if a is not None:
            self.ctx.send(f"fly {i} 0 0")
            sg = j.get("sg")
            if sg: a.learn_signs(ROCKET, tuple(int(q) for q in sg), ok=True, sg0=j.get("sg0"))
        hit_ = None
        if j.get("kind") == "plane":
            T = self.veh.v.get(j.get("key")); hit_ = "target destroyed" if (T is None or not self.veh.alive(T)) else "target still flying"
        self.ctx.inc("wfall_shot_end")
        self.ctx.log(f"WFALL bot{i} shot {j.get('n')} over ({why}): {j.get('kind')} {j.get('name')}, closest {j.get('dmin', 1e9):.0f} m, burst {j.get('burst') or 'none (crashed / destroyed)'}"
                     f", {now - j.get('t_air', now):.1f} s of flight{', ' + hit_ if hit_ else ''}")
