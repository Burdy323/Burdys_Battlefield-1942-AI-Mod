"""v39 (DLL v79): where every round really goes (user 11:45: a brain medic's MP18 rounds hit the ground in front of the user; user 11:50:
use the impact point). DLL facts (exe disassembly 2026-10-28, see bf42ai.c v79):
  'rounds <from>'  -> n,proj,W,ownerId,team,ageMs, pos xyz (launch point), fwd xyz (launch matrix forward = aim, no spread),
                      vel xyz (velocity with spread, shooter speed and the game's dt correction added).
  'impacts <from>' -> n,ageMs, this, args 1..7 (raw dwords), pos xyz (floats at arg5) of every call of hit handler 0x4AEB60.
  Owner id -> bot via hits.pid (projectile +0x120 VERIFIED, hits.py).
Per brain round (shooter in ctx.plan with a target): angle of fwd and of vel against the line launch point -> brain aim point
(b['t'] + CHEST, the point fight.aim steers at). yaw + = target is to the right... sign only matters as 'left/right', so reported
as signed degrees (round - target). pitch + = round above the aim point.
Impacts are matched by projectile pointer in ANY arg (which arg holds it is UNVERIFIED - tallied as 'imp_arg<k>'). Whether terrain
hits come through 0x4AEB60 is UNVERIFIED -> 'matched' share answers it."""
import math, time
from .vehicles import weapon_g_add, WG_MIN_M, rocket_sample, rocket_g, RA_OFF_MAX, RA_LAG   # v59z114; s8t490 ROCKETAIM
from . import switches as _swr
from . import mortarfix   # s8t500 MORTARFIX
from . import bomblearn as _bomblearn   # s8t508 BOMBLEARN
# s8t449 IMPOK (USER 2026-12-15 test: verify the mortar fix). FACTS [V bf42brain 22:51 Broken Arrow, COAXIMPACT USMortarGunBarrel]: 6 of 25 impact
# records lay 17-105 m off the aim line, e.g. 304 m out in the second of a 65 m/s shell's launch (22:52:39) - a later projectile at a reused
# object address matched the stale record; those samples kept the mortar's quartile spread over WG_SPREAD, so no weapon g was ever accepted.
# RULE [D]: an impact farther than the launch speed could carry the round in the time since launch (+ IMPOK_SLACK_S, + IMPOK_M) is not this
# round's - no sample, no impact line. Switch impok
IMPOK_ON = _swr.flag("impok", True); IMPOK_SLACK_S, IMPOK_M = 0.5, 5.0
# s8t509 OWNIMPACT. FACTS [V Amiens w551-w554]: (1) 55 of 301 bomb rounds and 33-55 rockets a round were matched with an impact no such round could have made (an older projectile's record for the
# same address, read after the new launch) - the round was dropped and its own impact, still to come, found nobody (mortars wait since s8t502); (2) 18 rounds of armed bomb runs were 'too
# fast for a bomb': the Spad's rockets leave the rack 45 m/s faster than the plane - the learner saw 4 of its 6 runs. RULE [D] (switch ownimpact): a bomb / rocket / shell whose
# impact is impossible waits on for its own one; the rack's own speed counts in the test for 'one of his bombs'.
OWNIMPACT_ON = _swr.flag("ownimpact", True)
BOMBFALL_ON = _swr.flag("bombfall", True)   # s8t468 BOMBFALL (rules at air.BOMBAIM_ON): bot bombs' real fall -> weapon_g 'bomb <weapon>'
BF_G_MIN, BF_G_MAX, BF_MIN_DROP_M, BF_MIN_T_S, BF_LOG_N = 4.0, 30.0, 12.0, 0.5, 80
WGHORIZ_ON = _swr.flag("gunwg", True)   # s8t447 GUNWG (rules at gunner.GUNWG_ON): a measured drop uses the flight time by the horizontal speed
# s8t335 WORLD GRAVITY FROM SLOW PROJECTILES ONLY (FACT [V r335 analysis C, FH Foy 2026-12-03/04]: 15 ROCKETG samples of 8.9-10.1 from K98 / G43 VFIGHT
# shots at 745 m/s ('drop below the launch line +0.04 m over 99.3 m' = position noise) filled the 15-sample median at 22:04 - mortar g fell from 27.8-28.4
# to 14.3-20.1 for the rest of the session; mortar target deaths 40 % at g >= 25 vs 16 % after): a world-g sample needs a projectile of RG_MAX_V m/s or
# less whose expected drop (seed g 14.2 x gravityModifier) over the distance is RG_MIN_DROP_M or more (rocket_gsample_fast_skip). Switch 'rgslow'.
RG_SLOW_ONLY, RG_MAX_V, RG_MIN_DROP_M = True, 300.0, 0.5

ROUND_LOG_MAX = 150           # detailed 'ROUND' lines per run
MORTAR_PEND_S = 25.0         # s8t500 MORTARIMP: a mortar's shell flies 10-15 s (it was forgotten in the air: no impact of one was ever matched)
PENDING_S = 6.0              # keep unmatched rounds this long (timeToLive of bullets read 1.0 - HANDOFF line 146; grenades 3 s)
POLL_S = 0.25


def _ang(v):
    """-> (yaw deg, pitch deg) of a direction vector (x, y, z); yaw = atan2(x, z) (same convention as the brain's headings)."""
    x, y, z = v
    return math.degrees(math.atan2(x, z)), math.degrees(math.atan2(y, math.hypot(x, z)))


def _wrap(a):
    return (a + 180.0) % 360.0 - 180.0


class Rounds:
    def __init__(self, ctx, hits):
        self.ctx, self.hits = ctx, hits
        self.rn = None; self.im = None; self._t = 0.0
        self.pending = {}        # proj ptr -> record dict
        self.nlog = 0
        self.imp = {}            # v59z45: bot -> [(time, target key, metres short of the target)] of its last impacts (fight 'rounds blocked')
        self.agg = {}            # band -> [n, sum|yawF|, sum pitchF, sum|yawV|, sum pitchV, impacts, short, sum impact dy]
        self.wn = {}             # v40f: weapon object -> rounds fired (projectiles spawned) since the brain started
        self.gs = {}; self.gsn = 0; self.gtally = {}; self.gsamples = 0; self.items = None   # v39c gun-yaw field search
        ctx.on("peek mq", self._mineprobe)
        ctx.on("rounds ", self._rounds); ctx.on("impacts ", self._impacts); ctx.on("peek r", self._gpeek)
        self.rx = None; self.rxs = []; ctx.on("rndx ", self._rndx)   # v41j (DLL v85): launch-frame aim log

    def tick(self, now):
        self.probe_tick(now)
        if now - self._t < POLL_S: return
        self._t = now
        hh = self.__dict__.setdefault("hdh", {})              # v40e: body heading history (2 samples per bot) -> turn rate at the shot
        for i, b in self.ctx.bots.items():
            if i in self.ctx.plan: hh[i] = ((now, b.get("hd", 0.0)), hh.get(i, ((now, b.get("hd", 0.0)),))[0])
        self.ctx.send(f"rounds {self.rn if self.rn is not None else 0}")
        self.ctx.send(f"impacts {self.im if self.im is not None else 0}")
        self.ctx.send(f"rndx {self.rx if self.rx is not None else 0}")
        for p in [p for p, r in self.pending.items() if now - r["t"] > (MORTAR_PEND_S if r.get("mortar") else PENDING_S)]:
            r = self.pending.pop(p); self.ctx.inc("rnd_unmatched")
            if r.get("brain"): self.ctx.inc("rnd_unmatched_brain")

    def probe_tick(self, now):
        """v52d: s6t2 - 14 mines laid, but the 'mines' query (mask 0x2000000) found no mine object near any laid spot. Read the launched
        projectile itself: vtable, category mask [+4] (does it have 0x2000000?), template [+0x4C], position +0xA4, team +0x144, owner +0x120."""
        q = self.ctx.__dict__.get("mine_probe") or []
        for k in [k for k in q if now >= k[0]]:
            q.remove(k); self.ctx.send(f"peek mq{k[1]:x}_{k[2]}_{k[3]} {k[1]:#x} 150")
    def _mineprobe(self, data):
        p = data.split()
        if len(p) < 4: return
        tag = p[1][2:]
        if p[3] == "ERR": self.ctx.log(f"MINEPROBE {tag}: object gone / unreadable (exploded or removed?)"); self.ctx.inc("mineprobe_err"); return
        import struct as _st
        raw = bytes.fromhex(p[3])
        if len(raw) < 0x148: self.ctx.log(f"MINEPROBE {tag}: short read {len(raw)}"); return
        vt, mask = _st.unpack_from("<II", raw, 0); tpl, = _st.unpack_from("<I", raw, 0x4C); x, y, z = _st.unpack_from("<3f", raw, 0xA4)
        owner, = _st.unpack_from("<I", raw, 0x120); team, = _st.unpack_from("<i", raw, 0x144); self.ctx.inc("mineprobe_ok")
        self.ctx.log(f"MINEPROBE {tag}: vt {vt:#x} mask [+4] {mask:#010x} (0x2000000 {'SET' if mask & 0x2000000 else 'clear'}) tpl {tpl:#x} pos ({x:.1f},{y:.1f},{z:.1f}) owner {owner:#x} team {team}")
    def _total(self, data):
        try: return int(data.split("total=")[1].split()[0])
        except (IndexError, ValueError): return None

    def _rounds(self, data):
        tot = self._total(data)
        if tot is None: return
        if self.rn is None: self.rn = tot; return            # only rounds fired from now on
        now = __import__("time").time()
        body = data.split("|", 1)[1].split() if "|" in data else []
        for rec in body:
            f = rec.split(",")
            if len(f) != 15: continue
            try:
                n = int(f[0]); proj = int(f[1], 16); w = int(f[2], 16); own = int(f[3]); team = int(f[4]); age = int(f[5])
                v = [float(x) for x in f[6:15]]
            except ValueError: self.ctx.inc("rnd_parse_err"); continue
            if n < self.rn: continue
            self.rn = n + 1; self.ctx.inc("rnd_all"); self.wn[w] = self.wn.get(w, 0) + 1   # v40f: real rounds per weapon object
            r = {"t": now - age / 1000.0, "own": own, "team": team, "w": w, "pos": v[0:3], "fwd": v[3:6], "vel": v[6:9]}
            i = self.hits.pid.get(own); r["bot"] = i
            if BOMBFALL_ON and i is not None:   # s8t468 BOMBFALL: a slow round (plane speed) of a bot whose bomb run is armed = one of its bombs
                ba_ = (self.ctx.__dict__.get("bomb_arm") or {}).get(i)
                if ba_ and now <= ba_["until"]:
                    sp_ = math.sqrt(sum(c * c for c in r["vel"]))
                    if 0.5 * ba_["spd"] <= sp_ <= 1.6 * ba_["spd"] + 10.0 + (float(ba_.get("rv") or 0.0) if OWNIMPACT_ON else 0.0): r["bomb"] = ba_; self.ctx.inc("bomb_round")
                    else: self.ctx.inc("bomb_round_speed_skip")
            for h_ in self.__dict__.get("round_hooks") or ():   # v59z199: more listeners (breach.py charges) - before the dodge, which skips r['charge']
                try: h_(r, proj)
                except Exception as e:
                    self.ctx.inc("round_hook_exc")
                    if self.ctx.rn("round_hook_exc") <= 3: self.ctx.log(f"ROUNDHOOK exception {e!r}")
            cb_ = self.__dict__.get("on_round")   # v59z77: grenade dodge (dodge.py) sees every launched round, humans' included
            if cb_ is not None:
                try: cb_(r, proj)
                except Exception as e:
                    self.ctx.inc("dodge_exc")
                    if self.ctx.rn("dodge_exc") <= 3: self.ctx.log(f"DODGE on_round exception {e!r}")
            gw = self.ctx.__dict__.get("gren_watch", {}).get(i)   # v40u (user 15:37: a grenade thrown opposite to its target): first round after a brain throw
            if gw and -0.2 <= r["t"] - gw[0] < 2.5:
                self.ctx.gren_watch.pop(i, None); vy, vp = _ang(r["vel"]); fy, fp = _ang(r["fwd"]); self.ctx.inc("gren_launch")
                self.ctx.log(f"GRENLAUNCH bot{i} +{r['t'] - gw[0]:.2f} s: vel yaw {vy:+.1f} pitch {vp:+.1f} | fwd yaw {fy:+.1f} | target bearing {gw[1]:+.1f} "
                             f"-> off {_wrap(vy - gw[1]):+.1f} deg | body hd {gw[2]} gun yaw {gw[3]} | W {w:#x} speed {math.hypot(*r['vel']):.1f} | proj {proj:#x}")

            tw = self.ctx.__dict__.get("throw_watch", {}).get(i)   # v52f: an engineer's mine / pack press -> the first SLOW round of that bot = the launch
            spd = math.hypot(*r["vel"])
            if tw and -0.2 <= r["t"] - tw["t"] < 1.6 and 0.3 < spd < 20.0:
                self.ctx.throw_watch.pop(i, None); self.ctx.__dict__.setdefault("throw_ok", {})[i] = (now, proj, tuple(r["pos"]), tw["kind"]); self.ctx.inc(f"throw_launch_{tw['kind']}")
                vy, vp = _ang(r["vel"])
                self.ctx.log(f"THROWLAUNCH bot{i} {tw['kind']}: +{r['t'] - tw['t']:.2f} s speed {spd:.1f} pitch {vp:+.1f} yaw {vy:+.1f} from ({r['pos'][0]:.1f},{r['pos'][1]:.1f},{r['pos'][2]:.1f}) W {w:#x} proj {proj:#x}")
                self.ctx.__dict__.setdefault("mine_probe", []).append((now + 2.0, proj, i, tw["kind"]))
            rw = self.ctx.__dict__.get("rocket_watch", {}).get(i)   # v52e: an anti-armour rocket fired by VFIGHT
            if rw and -0.2 <= r["t"] - rw["t"] < 2.5:
                self.ctx.rocket_watch.pop(i, None); r["rocket"] = rw; vy, vp = _ang(r["vel"]); self.ctx.inc("rocket_launch")
                if rw.get("el_cmd") is not None:   # v52n: launch pitch error vs the commanded pitch -> VehFight corrects the next shot (same pose/spot)
                    self.ctx.__dict__.setdefault("rocket_perr", {})[i] = dict(err=vp - rw["el_cmd"], pose=rw.get("pose"), x=rw["bx"], z=rw["bz"], now=rw["now"],
                                                                         steady=bool(rw.get("steady")))   # s8t332: vehicles.py applies only a steady shot's error
                    if not rw.get("crew") and rw.get("root") is not None and rw.get("bx") is not None and rw.get("wname") and not str(rw["wname"]).startswith("gun ") and abs(vp - rw["el_cmd"]) <= RA_OFF_MAX: rocket_sample(self.ctx, rw["wname"], "off", vp - rw["el_cmd"])   # s8t490 ROCKETAIM
                if not rw.get("crew") and str(rw.get("wname") or "").startswith("gun ") and rw.get("raw") is not None:   # v59z128: gunner MGs - launch pitch
                    lo = self.ctx.__dict__.setdefault("launch_off", {}).setdefault(rw["wname"], [])                    # vs the gun's world elevation (gunner.launch_pitch)
                    lo.append((vp - rw["raw"], 0.0)); del lo[:-15]; self.ctx.inc("gun_launch_off")
                    if rw.get("lkey"):   # v59z132: the same sample for this gun alone (gunner.launch_pitch prefers it)
                        li_ = self.ctx.launch_off.setdefault(rw["lkey"], []); li_.append((vp - rw["raw"], 0.0)); del li_[:-15]
                    if rw.get("yaw_ok") and rw.get("raw_yaw") is not None:   # v59z134: yaw launch offset (+ = right of the gun), settled aims only
                        ya_ = _wrap(vy - rw["raw_yaw"])
                        if abs(ya_) <= 3.0:
                            LY_ = self.ctx.__dict__.setdefault("launch_yaw", {})
                            for k_ in (rw["wname"], rw.get("lkey")):
                                if k_: q_ = LY_.setdefault(k_, []); q_.append(ya_); del q_[:-15]
                            self.ctx.inc("gun_launch_yaw")
                if rw.get("crew") or rw.get("arty"):   # (arty: s8t500 ARTYAIM) v53s (s7t13: 9 tank shots left 0.41-0.63 deg ABOVE the gun direction read at the shot): per-weapon launch offsets
                    lo = self.ctx.__dict__.setdefault("launch_off", {}).setdefault(rw["wname"], [])
                    lo.append((vp - rw["raw"], _wrap(vy - rw["raw_yaw"]) if rw.get("raw_yaw") is not None else 0.0)); del lo[:-15]
                    self.ctx.log(f"LAUNCHOFF {rw['wname']} pitch {vp - rw['raw']:+.2f} yaw {(_wrap(vy - rw['raw_yaw']) if rw.get('raw_yaw') is not None else 0.0):+.2f} deg (n {len(lo)})")
                    if rw.get("gy0") is not None and rw.get("gx") is not None:   # s8t429 MUZZLEY: launch height over the gun position, the climb along the barrel taken out
                        hh_ = r["pos"][1] - rw["gy0"] - math.hypot(r["pos"][0] - rw["gx"], r["pos"][2] - rw["gz"]) * math.tan(math.radians(max(-60.0, min(60.0, vp))))
                        if abs(hh_) <= 2.0:
                            lh_ = self.ctx.__dict__.setdefault("launch_h", {}).setdefault(rw["wname"], []); lh_.append(round(hh_, 2)); del lh_[:-15]; self.ctx.inc("crew_launch_h")
                            ln_ = self.ctx.__dict__.setdefault("launch_hn", {}); ln_[rw["wname"]] = ln_.get(rw["wname"], 0) + 1
                            if ln_[rw["wname"]] in (2, 15): self.ctx.log(f"LAUNCHH {rw['wname']}: leaves {sorted(lh_)[len(lh_) // 2]:+.2f} m above the gun position (n {len(lh_)}, {min(lh_):+.2f}..{max(lh_):+.2f})")
                        else: self.ctx.inc("crew_launch_h_far")
                    if rw.get("coax") and rw.get("gx") is not None and rw.get("raw_yaw") is not None:   # v59z123: the coax launch point's sideways offset from the main gun position
                        vn_ = math.hypot(r["vel"][0], r["vel"][2]) or 1.0; u_ = [r["vel"][0] / vn_, 0.0, r["vel"][2] / vn_]   # back along the round's own path to the gun's plane (removes the flight since launch)
                        dx_, dz_ = r["pos"][0] - rw["gx"], r["pos"][2] - rw["gz"]; along_ = dx_ * u_[0] + dz_ * u_[2]; dx_ -= u_[0] * along_; dz_ -= u_[2] * along_
                        h_ = math.radians(rw["raw_yaw"]); lat_ = dx_ * math.cos(h_) - dz_ * math.sin(h_)
                        if abs(lat_) <= 3.0:
                            la_ = self.ctx.__dict__.setdefault("coax_lat", {}).setdefault(rw["wname"], []); la_.append(round(lat_, 2)); del la_[:-15]
                            self.ctx.log(f"LAUNCHLAT {rw['wname']} launch point {lat_:+.2f} m {'right' if lat_ > 0 else 'left'} of the gun line (n {len(la_)}, median {sorted(la_)[len(la_) // 2]:+.2f})")
                        else: self.ctx.inc("coax_lat_far")
                self.ctx.log(f"ROCKETLAUNCH bot{i} {rw['wname']}: launch pitch {vp:+.2f} deg (planned {rw['el']:+.2f}, raw {rw['raw']:+.2f}) speed {math.hypot(*r['vel']):.1f} "
                             f"(data {rw['v']:.0f}) | launch y {r['pos'][1]:.2f} (planned eye {rw['launch_y']:.2f}) | d {rw['d']:.1f} m | proj {proj:#x}")
            if i is not None and i in self.ctx.plan:
                b = self.ctx.bots.get(i)
                if b and b.get("t") is not None: self._brain_round(i, b, r)
                if b and age < 150: self._gsearch(i, b, r, w)
            mw_ = self.ctx.__dict__.get("mortar_watch", {}).get(i)   # s8t500 MORTARIMP: the shell of the mortar shot just ordered (not the soundless blind round beside it)
            if mw_ is not None and -0.2 <= r["t"] - mw_["t"] < 2.5 and math.hypot(*r["vel"]) > 0.5 * mw_["v"]: self.ctx.mortar_watch.pop(i, None); r["mortar"] = mw_; mortarfix.launch_sample(self.ctx, mw_["name"], mw_["el"], _ang(r["vel"])[1], mw_["org"], r["pos"], r["vel"])
            self.pending[proj] = r

    def _brain_round(self, i, b, r):
        from .core import CHEST
        from .hits import dist_band
        tx, ty, tz = b["t"]; aim = (tx, ty + CHEST, tz); p = r["pos"]
        r["ley"] = p[1] - b["y"]; r["eye"] = self.ctx.__dict__.get("aim_eye", {}).get(i)   # v40u (user 15:42 sandbags): launch height vs the DLL's LOS eye
        if r["eye"] is not None:
            self.ctx.inc("eye_n"); self.ctx.inc("eye_low", int(r["ley"] < r["eye"] - 0.3)); self.ctx.inc("eye_high", int(r["ley"] > r["eye"] + 0.3))
        tv = (aim[0] - p[0], aim[1] - p[1], aim[2] - p[2]); d = math.hypot(tv[0], tv[2])
        if d < 0.5: return
        ty_, tp_ = _ang(tv); fy, fp = _ang(r["fwd"]); vy, vp = _ang(r["vel"])
        from .core import bearing
        wm = "?"                                                 # v40b: is the round's weapon the item the DLL's gunFwd picks (select index)?
        inv = self.items.inv.get(i) if self.items else None
        if inv and inv.get("slots") and inv.get("cur") is not None and 0 <= inv["cur"] < len(inv["slots"]):
            k = inv["ids"].get(inv["slots"][inv["cur"]]); wm = "same" if k is not None and k < len(inv["objs"]) and inv["objs"][k] == r["w"] else "OTHER"
        self.ctx.inc(f"rnd_w_{wm}"); r["wm"] = wm
        mv = getattr(self.ctx, "mv_last", {}).get(i); now = __import__("time").time()
        r["mvrel"] = None                                       # v40d: walk direction relative to the body heading while an 'mv' is active
        if mv and mv[3] > 0 and (mv[4] == 0 or now - mv[0] < mv[4] / 1000.0 + 0.3):
            r["mvrel"] = _wrap(bearing(b, mv[1], mv[2]) - b.get("hd", 0.0))
        h2 = self.__dict__.get("hdh", {}).get(i); r["om"] = None
        if h2 and len(h2) == 2 and h2[0][0] - h2[1][0] > 0.05: r["om"] = _wrap(h2[0][1] - h2[1][1]) / (h2[0][0] - h2[1][0])
        r.update(hd=b.get("hd", 0.0), ghd=b.get("ghd"), gy=fy, tby=bearing(b, tx, tz), lb=math.dist((p[0], p[2]), (b["x"], b["z"])))   # v39b: owner / heading check
        r.update(brain=True, tb=b.get("tb"), aim=aim, d=d, eyF=_wrap(fy - ty_), epF=fp - tp_, eyV=_wrap(vy - ty_), epV=vp - tp_)
        pl = self.ctx.plan.get(i) or {}
        r["fight"] = pl.get("state") == "FIGHT" and b.get("tb") is not None   # v40c: only these rounds are aimed by the brain (DLL aimt)
        band = dist_band(d) + ("F" if r["fight"] else ""); a = self.agg.setdefault(band, [0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0.0])
        a[0] += 1; a[1] += abs(r["eyF"]); a[2] += r["epF"]; a[3] += abs(r["eyV"]); a[4] += r["epV"]
        # v59z118 DEVSTAT (rule and facts at weapons.turn_term): the angle between the gun's forward and the round's velocity = the spread the
        # game gave THIS round, by weapon and by what the shooter was doing - checks the spread model against the game for every mod
        try:
            f_, v_ = r["fwd"], r["vel"]; nf = math.sqrt(sum(q * q for q in f_)); nv = math.sqrt(sum(q * q for q in v_))
            if nf > 1e-6 and nv > 1e-6:
                dv = math.degrees(math.acos(max(-1.0, min(1.0, sum(p_ * q for p_, q in zip(f_, v_)) / (nf * nv)))))
                pc = self.ctx.__dict__.get("pose_chg_t", {}).get(i); tn = __import__("time").time()
                wn = None
                if inv and inv.get("slots") and inv.get("cur") is not None and 0 <= inv["cur"] < len(inv["slots"]):
                    wn = inv["slots"][inv["cur"]]; bi_ = self.items.by_index(i) if self.items else {}
                    wn = bi_.get(wn) or bi_.get(inv["cur"]) or wn
                key = (str(wn), (pl.get("pose") or "stand") + ("+turn" if (r["om"] is not None and abs(r["om"]) > 25.0) else "") + ("+move" if r["mvrel"] is not None else "")
                       + ("+posechg" if (pc is not None and 0.0 <= tn - pc < 1.5) else ""))
                d_ = self.__dict__.setdefault("dev", {}).setdefault(key, [0, 0.0, 0, 0.0, 0.0, 0]); d_[0] += 1; d_[1] += dv; d_[2] += int(dv > 2.0); d_[3] = max(d_[3], dv)
                if pl.get("spread_now") is not None and len(d_) >= 6: d_[4] += float(pl["spread_now"]); d_[5] += 1   # v59z142: the brain's model spread at that time (fight.steady)
        except Exception: self.ctx.inc("devstat_exc")
        self.ctx.inc("rnd_brain")

    def dev_summary(self, top=14):
        """v59z118: 'DEVSTAT weapon state: n mean deg, share over 2 deg, max' for the states with the most rounds"""
        d = self.__dict__.get("dev") or {}
        rows = sorted(d.items(), key=lambda kv: -kv[1][0])[:top]
        return "DEVSTAT (gun forward vs round velocity, deg; model = the brain's spread terms, game units) " + (" | ".join(f"{k[0]} {k[1]}: n {a[0]} mean {a[1] / a[0]:.2f} over2 {100 * a[2] // a[0]}% max {a[3]:.1f}" + (f" model {a[4] / a[5]:.2f}" if len(a) >= 6 and a[5] else "") for k, a in rows) if rows else "no brain rounds")

    def _impacts(self, data):
        tot = self._total(data)
        if tot is None: return
        if self.im is None: self.im = tot; return
        body = data.split("|", 1)[1].split() if "|" in data else []
        for rec in body:
            f = rec.split(",")
            if len(f) != 22: continue                         # v39b (DLL v79b): pos = projectile +0xA4 at the hit, raw = floats at args 3,4,5
            try:
                n = int(f[0]); args = [int(x, 16) for x in f[2:10]]; pos = [float(x) for x in f[10:13]]; raw = [float(x) for x in f[13:22]]
            except ValueError: self.ctx.inc("imp_parse_err"); continue
            if n < self.im: continue
            self.im = n + 1; self.ctx.inc("imp_all")
            k = next((k for k, a in enumerate(args) if a in self.pending), None)
            if k is None: continue
            self.ctx.inc(f"imp_arg{k}")                       # 0 = this, 1..7 = args 1..7
            r = self.pending.pop(args[k]); self.ctx.inc("rnd_matched")
            oi_ = self.__dict__.get("on_impact")   # v59z184: gunner.on_impact - a plane gunner's round that stopped at its own plane
            if oi_ is not None and r.get("bot") is not None:
                try: oi_(r, pos)
                except Exception as e:
                    self.ctx.inc("onimp_exc")
                    if self.ctx.rn("onimp_exc") <= 3: self.ctx.log(f"ROUNDS on_impact exception {e!r}")
            if r.get("rocket") and self._rocket_impact(r, pos, args) is False and OWNIMPACT_ON: self.pending[args[k]] = r; self.ctx.inc("rnd_own_wait"); continue
            if r.get("mortar") and self._mortar_impact(r, pos) is False: self.pending[args[k]] = r   # not its impact: its own is still to come
            if r.get("bomb"):
                try:
                    if self._bomb_impact(r, pos) is False and OWNIMPACT_ON: self.pending[args[k]] = r; self.ctx.inc("rnd_own_wait"); continue
                except Exception as e_: self.ctx.inc("bomb_imp_exc"); (self.ctx.stats.get("bomb_imp_exc", 0) <= 3) and self.ctx.log(f"BOMBFALL exception {e_!r}")
            if r.get("brain"): self.ctx.inc("rnd_matched_brain")
            if r.get("brain"): self._brain_impact(r, pos, args, raw)

    def _in_blast(self, bot, ip, R):
        """s8t502: (enemies, own men) alive within R m of the impact - whether the guns achieve anything; stats mortar_blast_foe / _own / _hit (shells with an enemy in the blast)"""
        T = getattr(self.hits, "team", None) or {}; me = T.get(bot); n = [0, 0]
        if me not in (1, 2) or not R: return None
        for j, b in list(self.ctx.bots.items()):
            if j != bot and b.get("kind") and T.get(j) in (1, 2) and (b["x"] - ip[0]) ** 2 + (b["y"] - ip[1]) ** 2 + (b["z"] - ip[2]) ** 2 <= R * R: n[T[j] == me] += 1
        self.ctx.inc("mortar_blast_foe", n[0]); self.ctx.inc("mortar_blast_own", n[1]); self.ctx.inc("mortar_blast_hit", int(n[0] > 0)); return n
    def _mortar_impact(self, r, ip):
        """s8t500 MORTARIMP: where a mortar's shell came down against the point it was aimed at (nobody measured it before; the FlyingPig fired 84 shells in a round and hit nobody)"""
        m = r["mortar"]; p = r["pos"]; ux, uz = m["x"] - p[0], m["z"] - p[2]; d = math.hypot(ux, uz) or 0.1; ux /= d; uz /= d; dx, dz = ip[0] - p[0], ip[2] - p[2]
        fl = __import__("time").time() - r["t"]   # s8t502 IMPOK here too [V Amiens round 22:04]: Frz155er 'landed -111 m long ... 0.1 s' (14 of 71 kept lines under 1 s): another shell's impact, the correction must not learn from it
        if IMPOK_ON and math.hypot(dx, dz) > math.hypot(r["vel"][0], r["vel"][2]) * (fl + IMPOK_SLACK_S) + IMPOK_M: self.ctx.inc("mortar_imp_implausible"); return False
        dg_ = getattr(self.ctx, "dodge", None)
        if dg_ is not None and r.get("shell_at"): dg_.shell_hit(r, ip)   # s8t509 SHELLDODGE
        lon, lat = dx * ux + dz * uz - d, dx * uz - dz * ux; vy, vp = _ang(r["vel"]); k = self.ctx.__dict__.setdefault("mortar_imp", {}).setdefault(m["name"], [])
        k.append((round(lon, 1), round(lat, 1), round(d, 1))); del k[:-40]; self.ctx.inc("mortar_imp"); dm = m.get("dm") or d
        mortarfix.sample(self.ctx, m["name"], r["vel"], (dx, ip[1] - p[1], dz), m.get("g") or 14.7); fx_ = mortarfix.fix(self.ctx, m["name"]); lf_ = mortarfix.launch_fix(self.ctx, m["name"]); bl_ = self._in_blast(r.get("bot"), ip, m.get("R"))
        if self.ctx.stats.get("mortar_imp", 0) <= 150: self.ctx.log(f"MORTARIMP bot{r.get('bot')} {m['name']}: aimed {d:.0f} m off at height {m['y'] - p[1]:+.0f} m, landed {lon:+.0f} m long {lat:+.0f} m right of it at height {ip[1] - p[1]:+.0f} m | launch pitch {vp:.1f} (ordered {m['el']:.1f}) speed {math.hypot(*r['vel']):.1f} (data {m['v']:.0f}), {fl:.1f} s | solved for {dm:.0f} m; from now range x{fx_[0]:.2f}, drift {fx_[1]:+.1f} deg, launch {lf_[0]:+.1f} deg {lf_[1]:+.1f} m up {lf_[2]:+.1f} m on" + (f" | in its {m['R']:.0f} m blast: {bl_[0]} enemies, {bl_[1]} own" if bl_ else ""))

    def _rocket_impact(self, r, ip, args):
        """v52e: where the rocket hit vs the aim point at the shot: vertical miss (+ = high), horizontal distance launch -> impact vs the
        planned distance, flight time -> effective drop for checking gravity x gravityModifier."""
        rw = r["rocket"]; p = r["pos"]; t = rw["tgt"]; now = __import__("time").time()
        di = math.hypot(ip[0] - p[0], ip[2] - p[2]); tof = max(0.01, now - r["t"])
        # height the rocket would have at the impact distance on a straight line along its launch velocity, minus the real impact height = drop
        vh = math.hypot(r["vel"][0], r["vel"][2]) or 1.0; y_line = p[1] + r["vel"][1] / vh * di; drop = y_line - ip[1]
        if IMPOK_ON and di > vh * (tof + IMPOK_SLACK_S) + IMPOK_M: self.ctx.inc("rnd_imp_implausible"); return False   # s8t449 IMPOK (rules at IMPOK_ON)
        # height of the aim point's line at the impact distance (target at rw d) to judge high / low at the target
        dy_t = ip[1] - (p[1] + (t[1] - p[1]) * (di / max(rw["d"], 0.1)))
        self.ctx.inc("rocket_impacts"); self.ctx.inc("rocket_high" if dy_t > 0.5 else "rocket_low" if dy_t < -0.5 else "rocket_level")
        if rw.get("wname") and rw.get("v") and di >= WG_MIN_M and drop > 0:   # v59z114: this weapon's own gravity (vehicles.weapon_g)
            vs_ = math.sqrt(sum(c * c for c in r["vel"])) or 1.0   # s8t447 GUNWG: flight time by the HORIZONTAL speed (was the whole speed: g / cos^2 of the launch angle - +13 % at 20 deg)
            gw_ = 2.0 * drop / (di / max(rw["v"] * (vh / vs_ if WGHORIZ_ON else 1.0), 1.0)) ** 2
            if 3.0 <= gw_ <= 40.0: weapon_g_add(self.ctx, rw["wname"], gw_); self.ctx.inc("weapon_gsample")
        if not rw.get("crew") and rw.get("el_cmd") is not None and rw.get("root") is not None and rw.get("wname") and not str(rw["wname"]).startswith("gun ") and rw.get("gm") and rw.get("v") and RA_LAG[0] <= di <= RA_LAG[1] and drop > 0:   # s8t490 ROCKETAIM: how long it flew straight
            tf_ = di / max(rw["v"], 1.0); lag_ = tf_ - math.sqrt(2.0 * drop / (rocket_g(self.ctx) * rw["gm"]))
            if RA_LAG[2] <= lag_ <= RA_LAG[3]: rocket_sample(self.ctx, rw["wname"], "lag", lag_)
        gm = rw.get("gm")   # v52o: a gravity sample when the rocket flew (nearly) the full distance (not stopped early by something in the way)
        if gm and rw["d"] >= 30.0 and abs(di - rw["d"]) <= 0.15 * rw["d"] and drop > 0 and RG_SLOW_ONLY and (rw["v"] > RG_MAX_V or 0.5 * 14.2 * gm * (di / max(rw["v"], 1.0)) ** 2 < RG_MIN_DROP_M):
            self.ctx.inc("rocket_gsample_fast_skip")   # s8t335 (rule at RG_SLOW_ONLY)
        elif gm and rw["d"] >= 30.0 and abs(di - rw["d"]) <= 0.15 * rw["d"] and drop > 0:
            gw = 2.0 * drop / (di / max(rw["v"], 1.0)) ** 2 / gm
            if 5.0 <= gw <= 30.0: self.ctx.__dict__.setdefault("rocket_g_samples", [14.2, 13.9, 19.6]).append(round(gw, 2)); self.ctx.inc("rocket_gsample"); self.ctx.log(f"ROCKETG bot{r['bot']} world g sample {gw:.2f} m/s^2 (samples {self.ctx.rocket_g_samples[-15:]})")
        self.ctx.__dict__.setdefault("rocket_impact", {})[r["bot"]] = (time.time(), di, rw["d"])   # v57: crew.arty_gunner - shells stopped short = masked gun
        dg_ = getattr(self.ctx, "dodge", None)
        if dg_ is not None and r.get("shell_at"): dg_.shell_hit(r, ip)   # s8t509 SHELLDODGE: was it reckoned right?
        dw_ = getattr(self.ctx, "deathwhy", None)   # s8t509
        if dw_ is not None and not rw.get("coax"):
            try: n_, p_ = dw_.who(r["bot"]); dw_.impact(n_ + " shell", dw_.hits.team.get(r["bot"]), ip[0], ip[2], 8.0, time.time(), p_)
            except Exception: self.ctx.inc("deathwhy_exc")
        if rw.get("crew") and not rw.get("coax") and getattr(self, "blast", None) is not None:   # v59z98: what a main-gun round's burst does to soldiers near it (brainlib/blast.py)
            try: self.blast.note_impact(r["bot"], rw.get("wname"), ip)
            except Exception: self.ctx.inc("blast_exc")
        lx_, lz_ = t[0] - p[0], t[2] - p[2]; ll_ = math.hypot(lx_, lz_) or 1.0
        side_ = ((ip[0] - p[0]) * lz_ - (ip[2] - p[2]) * lx_) / ll_ * (min(1.0, rw["d"] / max(di, 0.1)) if di > rw["d"] else 1.0)   # v59z41: + = right of the aim line (at the target distance)
        if rw.get("coax"):   # v59z41 (USER s8t75: coax 'miss most shots to the left of their target'): side of the line launch -> aim point
            pf_ = "gunimp_" if str(rw.get("wname") or "").startswith("gun ") else "coax_imp_"   # v59z123: gunner-MG samples counted apart
            self.ctx.inc(pf_ + ("left" if side_ < -0.5 else "right" if side_ > 0.5 else "on")); self.ctx.inc(pf_ + "n")
            if pf_ == "coax_imp_": self.ctx.__dict__.setdefault("coax_side", []).append(round(side_, 2))
            if self.ctx.stats.get("coax_log", 0) < 160:
                self.ctx.inc("coax_log"); self.ctx.log(f"COAXIMPACT bot{r['bot']} {rw['wname']} target {rw['d']:.0f} m: impact {di:.0f} m, {side_:+.2f} m {'RIGHT' if side_ > 0 else 'LEFT'} of the aim line, {dy_t:+.2f} m high{(' | target moving %+.1f m/s across' % rw['tlat']) if rw.get('tlat') is not None else ''} | hit obj {args[1]:#x}")
        self.ctx.log(f"ROCKET bot{r['bot']} impact at {di:.1f} m of {rw['d']:.1f} | impact y {ip[1]:.2f} vs aim line {ip[1] - dy_t:.2f} -> {dy_t:+.2f} m "
                     f"({'HIGH' if dy_t > 0.5 else 'LOW' if dy_t < -0.5 else 'level'}) | drop below the launch line {drop:+.2f} m over {di:.1f} m "
                     f"(model g {rw['g']:.2f} -> {0.5 * rw['g'] * (di / max(rw['v'], 1)) ** 2:.2f} m) | hit obj {args[1]:#x} | flight ~{tof:.2f} s (poll-limited)")
    def _bomb_impact(self, r, ip):
        """s8t468 BOMBFALL (rules at air.BOMBAIM_ON): the bomb's launch (point, velocity = the plane's) and impact -> g_eff of the no-drag fall that
        lands there (the DLL's CCIP model): t = horizontal distance / horizontal speed, g = 2 (drop - v_down t) / t^2; + where it fell vs the aim point"""
        bw = r["bomb"]; p, v = r["pos"], r["vel"]; now = time.time(); tof = max(0.01, now - r["t"])
        vh = math.hypot(v[0], v[2])
        if vh < 10.0: self.ctx.inc("bomb_imp_slow"); return
        di = math.hypot(ip[0] - p[0], ip[2] - p[2]); drop = p[1] - ip[1]
        if IMPOK_ON and di > vh * (tof + IMPOK_SLACK_S) + IMPOK_M: self.ctx.inc("bomb_imp_implausible"); return False
        t_ = di / vh; g_ = 2.0 * (drop + v[1] * t_) / (t_ * t_) if t_ > 0.05 else None   # v[1] < 0 = the bomb leaves going down
        ok_ = g_ is not None and BF_G_MIN <= g_ <= BF_G_MAX and drop >= BF_MIN_DROP_M and t_ >= BF_MIN_T_S
        if ok_: weapon_g_add(self.ctx, "bomb " + bw["wname"], g_); self.ctx.inc("bomb_gsample")
        else: self.ctx.inc("bomb_gsample_skip")
        ax, ay, az = bw["aim"]; ux, uz = v[0] / vh, v[2] / vh; dx, dz = ip[0] - ax, ip[2] - az
        al = dx * ux + dz * uz; cr = dx * uz - dz * ux; dd = math.hypot(dx, dz)   # cr + = right of the track (heading convention atan2(x, z))
        dg_ = getattr(self.ctx, "dodge", None)
        if dg_ is not None and r.get("shell_at"): dg_.shell_hit(r, ip)   # s8t509 SHELLDODGE
        self.ctx.inc("bomb_imp"); self.ctx.inc("bomb_imp_near" if dd <= bw.get("rb", 15.0) else "bomb_imp_far")
        dw_ = getattr(self.ctx, "deathwhy", None)   # s8t509
        if dw_ is not None:
            try: dw_.impact(dw_.who(r["bot"])[0] + " bomb", dw_.hits.team.get(r["bot"]), ip[0], ip[2], bw.get("rb", 15.0), time.time())
            except Exception: self.ctx.inc("deathwhy_exc")
        bl_ = _bomblearn.of(self.ctx)   # s8t508 BOMBLEARN: kept over the rounds; corrects the next runs
        if bl_ is not None:
            try: bl_.impact(r["bot"], bw, p, v, ip, t_, g_ if ok_ else None, al, cr, now)
            except Exception as e_: self.ctx.inc("bomblearn_exc"); (self.ctx.stats.get("bomblearn_exc", 0) <= 3) and self.ctx.log(f"BOMBLEARN impact failed {e_!r}")
        if self.ctx.stats.get("bomb_imp_log", 0) < BF_LOG_N:
            self.ctx.inc("bomb_imp_log")
            self.ctx.log(f"BOMBFALL bot{r['bot']} {bw['wname']} on {bw.get('tgt')}: fell {drop:.0f} m over {di:.0f} m ({t_:.2f} s at {vh:.0f} m/s, path "
                         f"{math.degrees(math.atan2(v[1], vh)):+.0f} deg) -> g {('%.1f' % g_) if g_ is not None else '-'}{'' if ok_ else ' (not used)'} (aimed with {bw.get('g', 0.0):.1f}) | impact "
                         f"{al:+.0f} m long {cr:+.0f} m right of the aim point = {dd:.0f} m, impact y {ip[1]:.1f} vs aim y {ay:.1f}")
    def blocked(self, i, tb, now, n=3, win=15.0, short_m=15.0):
        """v59z45 -> True when bot i's last n impacts at target tb within win s all landed short_m+ short of it (terrain / a wall in the way)"""
        L_ = [q for q in self.imp.get(i, []) if now - q[0] < win and q[1] == tb]
        return len(L_) >= n and all(q[2] >= short_m for q in L_[-n:])
    def _brain_impact(self, r, ip, args, raw):
        from .hits import dist_band
        p, aim = r["pos"], r["aim"]
        di = math.hypot(ip[0] - p[0], ip[2] - p[2])            # horizontal launch -> impact
        dy = ip[1] - aim[1]                                    # impact height vs the aim point (chest)
        short = di < r["d"] - 1.0
        import time as _tm
        L_ = self.imp.setdefault(r["bot"], []); L_.append((_tm.time(), r.get("tb"), r["d"] - di)); del L_[:-6]
        a = self.agg[dist_band(r["d"]) + ("F" if r.get("fight") else "")]; a[5] += 1; a[6] += int(short); a[7] += dy
        if self.nlog < ROUND_LOG_MAX:
            self.nlog += 1
            self.ctx.log(f"ROUND bot{r['bot']}{' FIGHT' if r.get('fight') else ''} tb={r['tb']} d={r['d']:.1f} aim yaw/pitch err {r['eyF']:+.2f}/{r['epF']:+.2f} deg | with spread "
                         f"{r['eyV']:+.2f}/{r['epV']:+.2f} | impact at {di:.1f} m, dy {dy:+.2f} m vs chest{' SHORT' if short else ''} | "
                         f"launch dy {p[1] - aim[1]:+.2f} launch-pos {r.get('ley', 0):+.2f} LOS eye {r.get('eye')} | bot hd {r['hd']:+.1f} ghd {r['ghd'] if r['ghd'] is None else round(r['ghd'], 1)} gun yaw {r['gy']:+.1f} gun-hd {_wrap(r['gy'] - r['hd']):+.1f} mvrel {'-' if r['mvrel'] is None else round(r['mvrel'])} turn {'-' if r['om'] is None else round(r['om'])} dps W {r['wm']} target bearing {r['tby']:+.1f} launch-bot {r['lb']:.2f} m | "
                         f"hit this={args[0]:#x} a2={args[2]:#x} ipos {ip[0]:.1f},{ip[1]:.1f},{ip[2]:.1f} a3 {raw[0]:.2f},{raw[1]:.2f},{raw[2]:.2f} "
                         f"a4 {raw[3]:.2f},{raw[4]:.2f},{raw[5]:.2f} a5 {raw[6]:.2f},{raw[7]:.2f},{raw[8]:.2f}")

    def cur_w(self, i):
        """v40f: bot i's selected item object (items.py: slots[cur] -> id -> objs), or None while unknown."""
        inv = self.items.inv.get(i) if self.items else None
        if not inv or not inv.get("slots") or inv.get("cur") is None or not (0 <= inv["cur"] < len(inv["slots"])): return None
        k = inv["ids"].get(inv["slots"][inv["cur"]]); return inv["objs"][k] if k is not None and k < len(inv["objs"]) else None
    def _gsearch(self, i, b, r, w):
        """v39c (r60: brain rounds leave 20-80 deg off the body heading 'hd' while native rounds follow it): find where the soldier keeps
        the GUN yaw. Only samples with |gun - hd| > 5 deg (the body matrix cannot match those). Reads body 0x000-0x7FF + weapon W
        0x000-0x3FF right after the round (age < 150 ms + peek latency -> tolerance 2 deg / 0.035 rad / 0.035 sin)."""
        if self.items is None or self.gsn >= 300: return
        fy, _ = _ang(r["fwd"]); rel = _wrap(fy - b.get("hd", 0.0))
        if abs(rel) < 5.0: return
        inv = self.items.inv.get(i)
        if not inv or not inv.get("body"): return
        self.gsn += 1; n = self.gsn; self.gs[n] = (fy, rel, b.get("hd", 0.0), 3)
        self.ctx.send(f"peek r{n}.b0 {inv['body']:#x} 0x400"); self.ctx.send(f"peek r{n}.b1 {inv['body'] + 0x400:#x} 0x400")
        self.ctx.send(f"peek r{n}.w0 {w:#x} 0x400")
    def _gpeek(self, data):
        import struct
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": return
        try: n, reg = p[1][1:].split("."); n = int(n)
        except ValueError: return
        e = self.gs.get(n)
        if not e: return
        fy, rel, hd, left = e; left -= 1
        if left <= 0: self.gs.pop(n)
        else: self.gs[n] = (fy, rel, hd, left)
        if reg == "b0": self.gsamples += 1
        raw = bytes.fromhex(p[3]); base = {"b0": 0, "b1": 0x400, "w0": 0}[reg]; R = "W" if reg == "w0" else "body"
        fyr, relr = math.radians(fy), math.radians(rel)
        for k in range(len(raw) // 4):
            v = struct.unpack_from("<f", raw, 4 * k)[0]
            if v != v or abs(v) > 1e6: continue
            o = base + 4 * k; t = self.gtally
            for kind, ok in (("deg", abs(_wrap(v - fy)) < 2), ("-deg", abs(_wrap(-v - fy)) < 2), ("reldeg", abs(_wrap(v - rel)) < 2),
                             ("-reldeg", abs(_wrap(-v - rel)) < 2), ("rad", abs(v - fyr) < 0.035), ("relrad", abs(v - relr) < 0.035),
                             ("-relrad", abs(v + relr) < 0.035), ("sin", abs(v - math.sin(fyr)) < 0.035), ("cos", abs(v - math.cos(fyr)) < 0.035)):
                if ok: t[(R, o, kind)] = t.get((R, o, kind), 0) + 1
    def _rndx(self, data):
        """v41j (DLL v85 'rndx'): per round of an AI bot, read in the launch frame: q, round index, bot k, ms since the bot's last
        fire-gate open, flags (1 aimOn, 2 aimT, 4 body, aimw<<4), round fwd yaw, gunFwd yaw, body heading, bearing to the DLL aim
        target (999 = none), last gate yaw error. Logging only."""
        n = self._total(data)
        if n is None: return
        recs = data.split("|", 1)[1].split() if "|" in data else []
        for rec in recs:
            f = rec.split(",")
            if len(f) < 10: continue
            try: q, k, go, fl = int(f[0]), int(f[2]), int(f[3]), int(f[4]); fy, gy, hd, tby, ey = (float(x) for x in f[5:10])
            except ValueError: continue
            brain = k in self.ctx.plan
            sk, sv, sp = (f[10], f[11], f[12]) if len(f) >= 13 else ("-", "-", "-")   # v87: launch-matrix source kind / vt / parent vt
            self.ctx.inc(f"rxsrc_{'b' if k in self.ctx.plan else 'n'}{sk}_{sv}")
            pg, pb = _wrap(fy - gy), (_wrap(fy - hd) if hd < 900 else None); pt = _wrap(fy - tby) if tby < 900 else None
            self.rxs.append((brain, fl, go, pg, pb, pt, ey))
            self.ctx.inc("rx_brain" if brain else "rx_native")
            if self.ctx.stats.get("rxlog", 0) < 300 and (brain or self.ctx.stats.get("rxlog", 0) < 60):
                self.ctx.inc("rxlog")
                st = (self.ctx.plan.get(k) or {}).get("state")
                self.ctx.log(f"RNDX bot{k} {'brain ' + str(st) if brain else 'native'} flags {fl} gateAge {go if go < 4000000000 else 'never'} ms | "
                             f"round-gun {pg:+.2f} round-body {'%+.2f' % pb if pb is not None else '?'} round-target {'%+.2f' % pt if pt is not None else '?'} "
                             f"gateErr {ey:+.2f} | round {fy:.1f} gun {gy:.1f} body {hd:.1f} tgt {tby:.1f} | src {sk} vt {sv} pvt {sp}")
        self.rx = n
    def rx_summary(self):
        import statistics as S
        def md(v): return f"{S.median(v):+.2f}" if v else "-"
        out = []
        PN = {1: "stand", 2: "crouch", 3: "prone"}   # v41m (DLL v86): flags >> 8 = shooter pose + 1
        groups = [("brain aimT", [r for r in self.rxs if r[0] and r[1] & 2])] + \
                 [(f"brain aimT {PN[p]}", [r for r in self.rxs if r[0] and r[1] & 2 and (r[1] >> 8) == p]) for p in (1, 2, 3)] + \
                 [("brain noAimT", [r for r in self.rxs if r[0] and not r[1] & 2]), ("native", [r for r in self.rxs if not r[0]])]
        for lab, sel in groups:
            if not sel: continue
            pg = [r[3] for r in sel]; pb = [r[4] for r in sel if r[4] is not None]; pt = [r[5] for r in sel if r[5] is not None]
            ages = [r[2] for r in sel]
            out.append(f"{lab} n={len(sel)} round-gun med {md(pg)} |>2| {sum(abs(x) > 2 for x in pg)} round-body med {md(pb)} |>2| {sum(abs(x) > 2 for x in pb)} "
                       f"round-target med {md(pt)} |>2| {sum(abs(x) > 2 for x in pt)} gateAge <50/50-200/200-1000/>1000/never "
                       f"{sum(a < 50 for a in ages)}/{sum(50 <= a < 200 for a in ages)}/{sum(200 <= a < 1000 for a in ages)}/{sum(1000 <= a < 4000000000 for a in ages)}/{sum(a >= 4000000000 for a in ages)}")
        return "RNDX " + (" | ".join(out) if out else "no rndx records (DLL < v85?)")
    def summary(self):
        from .hits import BANDS
        s = self.ctx.stats; out = []
        for bn in [n + f for f in ("F", "") for _, n in BANDS]:      # v40c: 'F' = fired in a brain FIGHT with a target
            a = self.agg.get(bn)
            if not a or not a[0]: continue
            n, m = a[0], max(1, a[5])
            out.append(f"{bn}: rounds {n} |yawAim| {a[1]/n:.2f} pitchAim {a[2]/n:+.2f} |yawSpread| {a[3]/n:.2f} pitchSpread {a[4]/n:+.2f} "
                       f"impacts {a[5]} short {a[6]} meanImpactDy {a[7]/m:+.2f}")
        args = " ".join(f"{k}={v}" for k, v in sorted(s.items()) if k.startswith("imp_arg"))
        top = sorted(self.gtally.items(), key=lambda kv: -kv[1])[:15]
        self.ctx.log(f"GUNYAW samples {self.gsamples} (|gun-hd| > 5 deg): " + " ".join(f"{R}+{o:#x}:{k}={c}" for (R, o, k), c in top))
        return (f"ROUNDS all {s.get('rnd_all',0)} brain {s.get('rnd_brain',0)} (W same/other/? {s.get('rnd_w_same',0)}/{s.get('rnd_w_OTHER',0)}/{s.get('rnd_w_?',0)}) | impacts {s.get('imp_all',0)} matched {s.get('rnd_matched',0)}"
                f" (brain {s.get('rnd_matched_brain',0)}) unmatched {s.get('rnd_unmatched',0)} (brain {s.get('rnd_unmatched_brain',0)}) {args} | "
                + (" | ".join(out) if out else "no brain rounds"))
