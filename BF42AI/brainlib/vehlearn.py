"""s8t339 VEHICLE / EMPLACEMENT LEARNER (USER 2026-12-04: 'could you add a similar rule that analyzes vehicles and how you think they should behave
based off the data, and also can figure out vehicle/emplacement behavior through trial and error over multiple rounds? For example, I played a BF1918
mod round a few days ago on "bf1918_broodseinde". The bots did not use the vehicles nor most of the emplacements. Could the brain/map generator figure
out how to use them on their own?').

FACTS [V Broodseinde logs 2026-12-03 + vehicles_bf1918.json]:
 - the vehicle list was empty all round (veh_rows 0) - fixed by brainlib/tilequery.py; with no list no vehicle gun, crew or artillery rule ran;
 - the data holds vehicles the rules would not take even with a list: MarkISupplyMGSpawn (vtype TTMunitionsPanzer - no crew role for that vtype:
   never boarded); MarkIHowitzer (static: its gun in seat 0 plus a 'Craner' passenger seat - gunuse took one-seat guns only); the Scherenfernrohr
   (a marker scope: velocity 0, no damage - taken as an MG since 'max(velocity) or 1000'); the mortars (Werfer16 40 m/s ~160 m, 6in26cwt 105 m/s
   ~1100 m) counted soldiers at 15..120 m whatever their reach.

RULES [D]:
 PROFILE  every vehicle template met on the map gets a profile from its mod data: mobile, weapon seats, class (static: mg / aa / field_gun (splash
          cannon) / mortar (indirect only) / short (flame, < 60 m/s) / gun / spotter (no damage) / none; mobile: the crew role, or a filled one),
          reach (ballistic at the seat's best elevation, capped at IND_MAX_M for splash weapons, DIRECT_MAX_M else). VEHPROFILE log lines and
          Maps/<key>/veh_profile.json.
 FILL     (switch vrolefill) a mobile land vehicle whose vtype has no crew role gets one: a splash cannon (>= 2 m, >= 200 m/s, < 2 rounds/s) -> tank;
          a weapon seat and passenger seats -> apc; no weapon -> jeep. Candidates (best first) become trial arms.
 MULTI    (switch vgunmulti) a static vehicle with exactly one weapon seat - seat 0, the seat its entry gives first - is a gun like the one-seat guns
          (MarkIHowitzer); a static vehicle whose weapons do no damage (spotter) is no gun - and (gunuse.info) a MAP gun whose data has no muzzle
          velocity or fires markers (Scherenfernrohr, FH Stationary_Binoculars, GoliathRadio, BF1918 SulkyGunner).
 REACH    the soldier range of mortars / flame guns / splash field guns comes from their reach: indirect-only IND_MIN_M .. min(reach, IND_MAX_M); a
          field gun 15 m .. max(120 m, min(reach, FIELD_MAX_M)); a flame gun 5 m .. min(120 m, reach). AA guns / MGs / plain guns keep 15..120 m
          (gunuse info() 'rmin' / 'rmax'; 'rcap' = the reach, the most the eager arm may count).
 TRIAL    (switch vtrial) per map and gun template two arms: 'normal' (the gunuse rules) and 'eager' (walk limit x2, soldier range x1.5 up to the
          reach, the expected approach counts for every gun kind, an attacker leaves its objective at one enemy less). One arm per template and
          round: the arm with less exposure until both have VT_MIN_ROUNDS rounds (and VT_MIN_MIN bot-minutes when used), then the kept one, the other
          re-checked every VT_RECHECK-th round. Arm score = (kill credits - 0.5 x crew deaths - 0.5 x walk deaths) per bot-minute (walk + seated).
          Kill credit, judged RESOLVE_S after the death is seen (hit rows come late): the enemy whose hit row (HIT_S before .. RESOLVE_S after) names
          a bot that sat in a gun then; shells leave no hit rows -> a death with no fresh hit is shared by the enemy splash guns that fired within
          CREDIT_S, reach him and aimed at him or at a man within splash + TGT_NEAR_M of him. 'eager' is kept when its score beats normal's by
          VT_BETTER x and VT_ABS, or - normal barely used - when it beats the map's rifleman rate (infantry kill credits per infantry bot-minute).
          OFF: an MG template (OFF_CLS - only bullets leave hit rows) whose pooled score per SEATED minute stays under min(OFF_RATE, OFF_BASE_SHARE x
          the rifleman rate) after OFF_MIN_MIN seated bot-minutes (VT_MIN_MIN in each arm) is OFF on this map (no walkers) until the rules version
          changes or OFF_RETRY rounds pass; then its old totals count a quarter. vtrial 0 ignores OFF. Mobile templates with a filled role: the
          candidate roles are the arms. A round cut by the brain stop counts as a round only after STOP_ROUND_MIN minutes.
          Second review: keys are the template of the team that walks / sits (byTeam pco); a stock MG template without 'kind' is an MG (OFF applies);
          crew / walk deaths wait GRACE_PRE_S and the ones in the last GRACE_PRE_S before a round reset are dropped, none count GRACE_POST_S after it
          (the restart ends every session, not as a death); a round the brain ran one team only (A/B mode) is not counted; mortar / field-gun
          shells: aim points of the last AIM_KEEP shots within CREDIT_S + IND_TOF_S count, crew-seat (crew.bs) targets too.
 REPORT   per template: rounds on the map, walks / entries / seated minutes, shots, credits, deaths, arm scores, verdict; templates never used with the
          reason the rules give. A section of Maps/<key>/audit_report.txt; Maps/<key>/vehlearn.json holds the counts.
"""
import os, json, math, time
from . import howitzer as _how   # s8t502 HOWITZER

VT_MIN_ROUNDS, VT_MIN_MIN, VT_RECHECK, VT_BETTER, VT_ABS = 3, 6.0, 5, 1.25, 0.05   # [D]
HIT_S, CREDIT_S = 3.0, 6.0                                                         # [D]
OFF_MIN_MIN, OFF_RATE, OFF_BASE_SHARE, OFF_RETRY = 15.0, 0.05, 0.25, 12            # [D]
IND_MIN_EL, IND_MIN_M, IND_MAX_M, DIRECT_MAX_M = 30.0, 30.0, 600.0, 400.0          # [D] IND_MIN_EL = gunner.IND_MIN_EL's idea (an indirect seat cannot aim lower)
FIELD_MAX_M, RESOLVE_S, TGT_NEAR_M = 300.0, 3.0, 15.0                               # [D] review s8t339: field-gun soldier range cap; deaths judged this
                                                                                    # long after the VANISH (hit rows come 1-2 s late); area credit only
                                                                                    # within splash + TGT_NEAR_M of the gun's own target
OFF_CLS = ("mg",)                                                                   # [D] review s8t339: OFF only where kills leave hit rows (bullets)
STOP_ROUND_MIN = 8.0                                                                # [D] review s8t339: a round cut by the stop counts from this long
GRACE_PRE_S, GRACE_POST_S = 6.0, 15.0                                               # [D] second review: deaths this close before / after a round reset are the restart's
IND_TOF_S, AIM_KEEP = 25.0, 8                                                       # [D] second review: shell flight time allowed for mortar / field-gun aim points; aim points kept
RULE = 339
SHIP_VT = ("VTCarrier", "VTDestroyer", "VTBattleship", "VTSubmarine")
PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")
STATIC_CLS = ("mg", "aa", "field_gun", "mortar", "short", "gun")


def _f(x, d=0.0):
    try: return float(x) if x is not None else d
    except (TypeError, ValueError): return d


def _dmg(w):
    return _f(w.get("velocity")) > 0.0 and (_f(w.get("att_direct"), -1.0) >= 0.0 or _f(w.get("att_splash"), -1.0) >= 0.0 or (w.get("att_direct") is None and w.get("att_splash") is None))


def _els(s):
    p = s.get("pitch") or {}; o = _f(p.get("base")) if _how.HOWITZER_ON else 0.0   # s8t502: the barrel's tilt on its mount
    lo = -(_f(p.get("max")) + o) if p.get("max") is not None else 0.0   # pitch: negative = up (gunner.indirect: elevation = -pitch)
    hi = -(_f(p.get("min")) + o) if p.get("min") is not None else 0.0
    return min(lo, hi), max(lo, hi)


def reach_of(w, s, g=9.81):
    v = _f(w.get("velocity")); gm = w.get("gravity_mod"); gm = 1.0 if gm is None else _f(gm, 1.0)
    rad = _f(w.get("radius"))
    if v <= 0.0: return 0.0
    if gm <= 0.0: return DIRECT_MAX_M
    lo, hi = _els(s); el = min(max(45.0, max(lo, 1.0)), max(hi, 1.0))
    r = v * v * math.sin(math.radians(2.0 * el)) / (g * gm)
    return min(r, IND_MAX_M if rad >= 2.0 else DIRECT_MAX_M)


def profile(name, d, g=9.81, role=None):
    """template name + its vehicles_<mod>.json entry -> profile dict (rules at PROFILE / FILL)"""
    seats = [s for s in (d.get("seats") or []) if isinstance(s, dict)]
    vt = d.get("vtype"); cat = d.get("category")
    mobile = (bool(d.get("ai_max_speed")) or vt in SHIP_VT) and vt != "VTStationaryMG"
    if not mobile and vt != "VTStationaryMG" and bool((d.get("phys") or {}).get("heli")):   # s8t479 HELIMOBILE: the row rule (vehicles.is_mobile), same switch
        from . import switches as _sw79; mobile = _sw79.flag("helimobile", True)
    ws_ = [(si, s, [w for w in (s.get("weapons") or []) if isinstance(w, dict)]) for si, s in enumerate(seats)]
    ws_ = [q for q in ws_ if q[2]]
    P = dict(name=name, vtype=vt, mobile=mobile, seats=len(seats), wseats=[q[0] for q in ws_], pax=sum(1 for s in seats if s.get("role") == "passenger"),
             drive=d.get("drive") is not None, hp=_f(d.get("hp")), cls="none", reach=0.0, indirect=False, direct=False, splash=0.0, vel=0.0, cand=[], role=role, entries=bool(d.get("entry_pts")))
    dm = [(si, s, w) for si, s, ws in ws_ for w in ws if _dmg(w)]
    if not mobile:
        if not ws_: P["cls"] = "none"; return P
        if not dm: P["cls"] = "spotter"; return P
        si0 = 0 if 0 in P["wseats"] else P["wseats"][0]
        main = [(si, s, w) for si, s, w in dm if si == si0] or dm
        s0 = main[0][1]; lo, hi = _els(s0)
        vmax = max(_f(w.get("velocity")) for _, _, w in main); rof = max(_f(w.get("rof")) for _, _, w in main); rad = max(_f(w.get("radius")) for _, _, w in main)
        P.update(vel=vmax, splash=rad, reach=max(reach_of(w, s, g) for _, s, w in main), indirect=lo >= IND_MIN_EL, direct=lo <= 0.0 <= hi or (lo == hi == 0.0))
        h_ = _how.arc_gun(s0)   # s8t502 HOWITZER: a barrel that cannot be laid level
        if h_ is not None: P.update(arc=h_, indirect=True, direct=False, cls="mortar", reach=_how.reach(h_, g)[1]); return P
        if lo >= IND_MIN_EL: P["cls"] = "mortar"
        elif hi >= 60.0 and vmax >= 250.0: P["cls"] = "aa"
        elif rad >= 5.0 and vmax >= 80.0: P["cls"] = "field_gun"
        elif vmax < 60.0: P["cls"] = "short"
        elif rof >= 3.0: P["cls"] = "mg"
        else: P["cls"] = "gun"
        return P
    if role is not None: P["cls"] = role; P["cand"] = [role]; return P
    if vt in PLANE_VT or vt in SHIP_VT or (cat not in (None, "VCLand")) or d.get("amphibious") or not d.get("drive"): P["cls"] = "other"; return P   # the crew driver needs drive data
    big = any(_f(w.get("radius")) >= 2.0 and _f(w.get("velocity")) >= 200.0 and _f(w.get("rof")) < 2.0 for _, _, w in dm)
    if big and P["hp"] >= 50.0: P["cand"] = ["tank", "apc"] if P["pax"] else ["tank"]
    elif dm and P["pax"]: P["cand"] = ["apc", "jeep"]
    elif dm: P["cand"] = ["tank", "jeep"] if P["hp"] >= 50.0 else ["jeep"]
    else: P["cand"] = ["jeep"]
    P["cls"] = "fill:" + P["cand"][0]
    return P


# s8t344 ARMED MOUNT (USER 2026-12-05: 'Ideally this is fixed so bots automatically recognize any vehicle/emplacement on any map automatically'). FACTS [V
# tools/assetaudit.py over the 16 built maps + session scratchpad t344 static344.py over every vehicles_<mod>.json]: FH Ha-Go_Pillbox (FH Iwo Jima, 4 spawners:
# a buried Ha-Go turret, VTLightTank, no engine) has its 37 mm in seat 0 (full traverse) AND a bow MG in seat 1 - MULTI took a static vehicle only with ONE armed
# seat, and crew boards mobile vehicles only, so no rule could ever send a man to it; the same build in the data: FH LVTA4_TurretGunner_PCO1, BF1918
# Garford_PutilovGun / Kanonenwaggon / Mark4_NoEngine. NOW [D]: a static vehicle whose FIRST seat is armed (a static class) is a gun - its seat 0 (the
# seat its first entry gives), whatever the other seats carry; the other seats stay free (a later man may take one by 'use'). Switch vgunarmed (0 = MULTI only).
try:
    from . import switches as _sw44
    ARMED_ON = _sw44.flag("vgunarmed", True)   # switch vgunarmed
except Exception: ARMED_ON = True


def armed_mount(p):
    """profile p is a static vehicle whose seat 0 is its gun: MULTI (only seat 0 armed) or, with ARMED_ON, seat 0 armed among others (ARMED MOUNT)"""
    if not p or p.get("mobile") or p.get("cls") not in STATIC_CLS: return False
    ws = p.get("wseats") or []
    return ws == [0] or (ARMED_ON and bool(ws) and ws[0] == 0)


def range_for(p, g=14.2, k=1.0):
    """profile p -> (rmin, rmax, reach) soldier range of a static gun template (REACH), None when the data say nothing new. Review s8t339: only
    mortars, flame guns and splash field guns - an AA gun / MG / plain gun keeps gunuse's 15..120 m (its gunner counts a far soldier only when
    he is seen or within 120 m, GUN_KNOWN_KEEP_M); a direct-fire field gun up to FIELD_MAX_M. s8t344: a module function (tools/assetaudit.py uses it)"""
    if not p or p.get("mobile") or p.get("cls") not in ("mortar", "short", "field_gun"): return None
    r = p.get("reach") or 0.0
    if p.get("arc"):   # s8t502 HOWITZER: what its elevations reach; k = the range its own shells showed (mortarfix)
        a, b = _how.reach(p["arc"], g, k); return (a, max(a + 20.0, min(b, IND_MAX_M)), b)
    if p.get("indirect"): return (IND_MIN_M, max(IND_MIN_M + 20.0, min(r, IND_MAX_M)), r)
    if p.get("cls") == "short": return (5.0, max(20.0, min(120.0, r)), r)
    return (15.0, max(120.0, min(r, FIELD_MAX_M)), min(r, IND_MAX_M))


class VehLearn:
    def __init__(self, ctx, lvl, mod, veh, crew, gunner, gunuse, hits, controlled=None, fill=True, multi=True, trial=True, log=None):
        self.ctx, self.lvl, self.mod, self.veh, self.crew, self.gunner, self.gunuse, self.hits = ctx, lvl, mod, veh, crew, gunner, gunuse, hits
        self.controlled = controlled or (lambda i: True); self.fill_on, self.multi_on, self.trial_on = fill, multi, trial
        self.log = log or ctx.log; self.path = os.path.join(lvl, "vehlearn.json") if lvl else None
        try: d = json.load(open(self.path)) if self.path else {}
        except (OSError, ValueError): d = {}
        if not isinstance(d, dict) or d.get("_ver") != 1: d = {"_ver": 1}
        d.setdefault("rounds", 0); d.setdefault("t", {}); d.setdefault("base", {"k": 0.0, "m": 0.0})
        self.d = d; self.prof = {}; self.sess = {}; self.cur = {}; self.arm_cur = {}; self.t = 0.0; self.logged = set(); self.notes = {}
        self.inf = {"k": 0.0, "m": 0.0}; self.vt_seen = {}; self.gk_cache = {}; self.dq = []; self.t_r0 = time.time()
        # second review: judge_ok() -> False while the brain runs one team only (A/B: the other team's deaths never reach death(), so no gunner could
        # earn a credit - such rounds are not counted, set by bf42brain); deaths wait GRACE_PRE_S in dpend (a round reset drops the restart's mass deaths)
        self.judge_ok = None; self.ab_round = False; self.t_reset = -1e9; self.dpend = []
        try:
            from .vehicles import rocket_g as _rg; self.g = float(_rg(ctx)) or 9.81
        except Exception: self.g = 9.81
        n_off = sum(1 for r in d["t"].values() if r.get("off")); n_pick = sum(1 for r in d["t"].values() if r.get("pick"))
        self.log(f"VEHLEARN start: {d['rounds']} rounds counted on this map, {len(d['t'])} templates known, arms kept {n_pick}, off {n_off}"
                 f" (fill {'on' if fill else 'off'}, multi-seat guns {'on' if multi else 'off'}, trials {'on' if trial else 'off'})")

    # ---------------- data
    def data(self, name):
        try: return ((self.veh.data.get("vehicles") or {}).get((name or "").lower())) or {}
        except Exception: return {}

    def prof_of(self, name, role=None):
        n = (name or "").lower()
        p = self.prof.get(n)
        if p is None:
            d = self.data(n)
            try: p = profile(n, d, self.g, role)
            except Exception as e: p = dict(name=n, cls="none", mobile=False, cand=[], reach=0.0, err=repr(e))
            self.prof[n] = p
            if n not in self.logged and len(self.logged) < 120:
                self.logged.add(n)
                self.log(f"VEHPROFILE {n}: {'mobile' if p.get('mobile') else 'static'} {p.get('vtype')} class {p.get('cls')}, seats {p.get('seats')} (weapon seats {p.get('wseats')},"
                         f" passengers {p.get('pax')}), reach {p.get('reach', 0.0):.0f} m{', indirect only' if p.get('indirect') else ''}{', candidates ' + str(p.get('cand')) if p.get('cand') and not role else ''}")
        return p

    # ---------------- rules the other modules ask
    def role_fill(self, v):
        """crew.role fallback: a mobile land vehicle whose vtype has no role -> the arm role (FILL), else None"""
        if not self.fill_on: return None
        p = self.prof_of(v.get("name"))
        if not p.get("mobile") or not p.get("cand"): return None
        k = "v:" + p["name"]
        self.cur_k(k)
        return self.arm(k, p["cand"]) or p["cand"][0]

    def multi_gun(self, name, d):
        """gunuse.sync_vehicle_guns: True when a static multi-seat vehicle is a gun (MULTI; s8t344 ARMED_MOUNT)"""
        if not self.multi_on: return False
        p = self.prof_of(name)
        return armed_mount(p)

    def spotter(self, name):
        p = self.prof_of(name)
        return (not p.get("mobile")) and p.get("cls") in ("spotter", "none")

    def range_of(self, name):
        """-> (rmin, rmax, reach) soldier range of a static gun template (REACH), None when the data say nothing new (range_for)"""
        p = self.prof_of(name); k = 1.0
        if p.get("arc"):
            from . import mortarfix as _mf; k = _mf.fix(self.ctx, p["arc"].get("name"))[0]
        return range_for(p, self.g, k)

    def gun_key(self, gi, team=None):
        """template key of gun gi: 'v:<vehicle>' or 'g:<pco>' - second review: the pco of the team that walks / sits (byTeam), as gunuse.info and
        limits key it (was: the first team's, so two teams' templates were pooled and one OFF stopped both)"""
        if gi is None: return None
        try: row = self.gunner.map[gi]
        except (IndexError, TypeError, AttributeError): return None
        c = self.gk_cache.get((gi, team))
        if c is not None and c[0] is row: return c[1]
        k = None
        n = row.get("vname") or (((self.veh.v.get(row.get("veh")) or {}).get("name")) if row.get("veh") else None)
        if n: k = "v:" + str(n).lower()
        else:
            by = row.get("byTeam") or {}
            e = (by.get(str(team)) if team is not None else None) or next(iter(by.values()), None) or {}
            if e.get("pco"): k = "g:" + str(e["pco"]).lower()
        self.gk_cache[(gi, team)] = (row, k)
        return k

    def gun_arm(self, gi, team=None):
        """gunuse: 'normal' / 'eager' / 'off' for gun gi this round"""
        k = self.gun_key(gi, team)
        if k is None: return "normal"
        self.cur_k(k)
        return self.arm(k, ("normal", "eager"))

    # ---------------- arms
    def arm(self, k, arms):
        a = self.arm_cur.get(k)
        if a is not None: return a
        r = self.d["t"].setdefault(k, {"arms": {}, "rounds": 0})
        arms = list(arms)
        if r.get("off") and self.trial_on:   # review s8t339: vtrial 0 also ignores an OFF kept earlier (it stays in the file)
            o = r["off"]
            if o.get("rule") != RULE or self.d["rounds"] - o.get("r0", 0) >= OFF_RETRY:
                r.pop("off", None); r.pop("pick", None)
                for a_ in (r.get("arms") or {}).values():   # review s8t339: judged again on new data - the old totals count a quarter, rounds from 0
                    for f_ in ("seat_s", "walk_s", "shots", "cred", "bm"): a_[f_] = round(a_.get(f_, 0.0) * 0.25, 2)
                    for f_ in ("walks", "enter", "fail", "wdeath", "cdeath", "hits"): a_[f_] = int(a_.get(f_, 0) * 0.25)
                    a_["r"] = 0
                self.log(f"VEHLEARN {k}: OFF lifted ({'new rules' if o.get('rule') != RULE else str(OFF_RETRY) + ' rounds passed'}) - tried again (old totals x0.25)")
            else: self.arm_cur[k] = "off"; return "off"
        if not self.trial_on or len(arms) < 2: a = arms[0]
        elif r.get("pick") in arms:
            a = r["pick"]
            if self.d["rounds"] % VT_RECHECK == VT_RECHECK - 1: a = next(x for x in arms if x != r["pick"])   # the re-check round
        else:
            A = r["arms"]; a = min(arms, key=lambda x: (A.get(x, {}).get("r", 0), A.get(x, {}).get("bm", 0.0), arms.index(x)))
        self.arm_cur[k] = a
        return a

    # ---------------- record
    def cur_k(self, k):
        c = self.cur.get(k)
        if c is None: c = self.cur[k] = dict(seat_s=0.0, walk_s=0.0, walks=0, enter=0, fail=0, wdeath=0, cdeath=0, cred=0.0, shots=0.0, hits=0, why={})
        return c

    def on_gun(self, what, i, w, outcome, why, now):
        """gunuse listener: what 'gun', outcome pick / mounted / abandon / died"""
        k = self.gun_key(w.get("gi"), self.hits.team.get(i))
        if k is None: return
        c = self.cur_k(k)
        if outcome == "pick": c["walks"] += 1
        elif outcome == "mounted": c["enter"] += 1
        elif outcome == "died":   # second review: waits GRACE_PRE_S (a round reset drops it); none right after a reset (the restart's respawn)
            if now - self.t_reset >= GRACE_POST_S: self.dpend.append((now, k, "wdeath"))
        elif outcome == "abandon":
            c["fail"] += 1; w_ = str(why or "?").split(" (")[0][:48]; c["why"][w_] = c["why"].get(w_, 0) + 1

    def _seat_key(self, i, b):
        s = (getattr(self.gunner, "st", None) or {}).get(i)
        if s is not None and s.get("sp") is not None:
            for gi, row in enumerate(self.gunner.map or []):
                if row is s["sp"]: return self.gun_key(gi, self.hits.team.get(i)), s
        try: W = self.crew.vehicle_of_bot(i)
        except Exception: W = None
        if W is not None and W.get("name"): return "v:" + str(W["name"]).lower(), s
        return None, s

    def _shots(self, i, s):
        if s is not None: return _f(s.get("shots"))
        bs = getattr(self.crew, "bs", None) or {}
        return _f((bs.get(i) or {}).get("shots"))

    def tick(self, now):
        if now - self.t < 1.0: return
        dt = min(2.0, now - self.t) if self.t > 0 else 1.0; self.t = now
        if self.dq: self._resolve(now)
        self._flush(now, GRACE_PRE_S)
        if self.judge_ok is not None:
            try:
                if not self.judge_ok(): self.ab_round = True
            except Exception: pass
        if getattr(self.ctx, "frozen", False): return
        for j, w in list((getattr(self.gunuse, "walk", None) or {}).items()):
            k = self.gun_key(w.get("gi"), self.hits.team.get(j))
            if k: self.cur_k(k)["walk_s"] += dt
        here = set()
        for i, b in list(self.ctx.bots.items()):
            if not self.controlled(i) or b.get("x") is None: continue
            seated = b.get("veh") not in (None, "0x00000000", "0") or b.get("bseat") == 1
            if not seated:
                if b.get("kind") == 2 and b.get("dying") in (0, None): self.inf["m"] += dt / 60.0
                continue
            k, s = self._seat_key(i, b)
            if k is None: continue
            here.add(i); S = self.sess.get(i); sh = self._shots(i, s)
            src = s if s is not None else (getattr(self.crew, "bs", None) or {}).get(i)   # review s8t339: the shot counter's owner (gunner state / crew seat)
            if S is None or S["k"] != k or S["sol"] != b.get("sol"):
                if S is not None: self._end(i, S, False, now)
                S = self.sess[i] = dict(k=k, sol=b.get("sol"), sh0=sh, sh=sh, h0=self.hits.by_bot.get(i, 0), fire=-1e9, team=self.hits.team.get(i), x=b["x"], z=b["z"], t0=now, src=src, aims=[])
            elif S.get("src") is not src:   # a new gunner state / a seat swap in the same vehicle: its counter starts elsewhere - fold, rebase, no 'fire'
                self.cur_k(S["k"])["shots"] += max(0.0, S["sh"] - S["sh0"]); S["sh0"] = S["sh"] = sh; S["src"] = src
            if sh > S["sh"] + 1e-6:
                S["fire"] = now
                tp_ = self._tpos((src or {}).get("tgt") if isinstance(src, dict) else None)   # second review: where this shot was aimed (a shell lands 20 s later)
                if tp_ is not None: S.setdefault("aims", []).append((now, tp_[0], tp_[1])); S["aims"] = S["aims"][-AIM_KEEP:]
            S["sh"] = sh; S["x"], S["z"] = b["x"], b["z"]
            self.cur_k(k)["seat_s"] += dt
        for i in [i for i in self.sess if i not in here]:
            S = self.sess.pop(i); b = self.ctx.bots.get(i)
            self._end(i, S, b is None or b.get("sol") != S["sol"] or b.get("dying") not in (0, None), now)
        try:   # templates on the map this round (for 'never used')
            for v in self.veh.v.values():
                n = (v.get("name") or "").lower()
                if n: self.vt_seen[n] = self.vt_seen.get(n, 0.0) + dt
        except Exception: pass

    def _end(self, i, S, died, now=None):
        c = self.cur_k(S["k"])
        c["shots"] += max(0.0, S["sh"] - S["sh0"]); c["hits"] += max(0, self.hits.by_bot.get(i, 0) - S["h0"])
        if died:   # second review: waits GRACE_PRE_S in dpend (a round reset drops it); none right after a reset
            now = time.time() if now is None else now
            if now - self.t_reset >= GRACE_POST_S: self.dpend.append((now, S["k"], "cdeath"))

    def _flush(self, now, keep_s):
        """deaths older than keep_s go into this round's totals"""
        if not self.dpend: return
        rest = []
        for e in self.dpend:
            if now - e[0] >= keep_s: self.cur_k(e[1])[e[2]] += 1
            else: rest.append(e)
        self.dpend = rest

    def _tpos(self, tg):
        """(x, z) of a gun target: a soldier key (gunner.perc) or a vehicle root ('0x...', crew.bs targets)"""
        if tg is None: return None
        try:
            if isinstance(tg, str) and tg.startswith("0x"):
                v = (getattr(self.veh, "v", None) or {}).get(tg); return (v["x"], v["z"]) if v else None
            o = self.gunner.perc._obj(tg); return (o["x"], o["z"]) if o else None
        except Exception: return None

    def _tpl_lc(self):
        t = getattr(self.gunner, "tpl", None) or {}
        c = self.__dict__.get("_tlc")
        if c is None or c[0] != len(t): c = self._tlc = (len(t), {str(k).lower(): v for k, v in t.items() if isinstance(v, dict)})
        return c[1]

    def _spl(self, k):
        """-> (splash radius, reach) of a template key: vehicle keys from the profile, map-gun keys from the gun data (review s8t339: 'g:' keys
        had no splash, so a map field gun never got an area credit)"""
        if k.startswith("v:"):
            p = self.prof.get(k[2:]) or {}; return (p.get("splash") or 0.0), (p.get("reach") or 0.0)
        t = self._tpl_lc().get(k[2:]) or {}
        return _f(t.get("radius")), 0.0

    def _cls(self, k):
        if k.startswith("v:"): return (self.prof.get(k[2:]) or {}).get("cls")
        t = self._tpl_lc().get(k[2:])
        return None if t is None else t.get("kind", "mg")   # second review: gunuse.info's default (stock guns_bf1942 MG templates have no 'kind')

    def death(self, i, x, z, now):
        """a VANISHed brain soldier (bf42brain): his own seat session ends; the kill is judged RESOLVE_S later (review s8t339: hit rows arrive 1-2 s
        after the death is seen) against the gun sessions that existed now"""
        tv = self.hits.team.get(i)
        S = self.sess.pop(i, None)
        if now - self.t_reset < GRACE_POST_S:   # second review: the round restart's respawn - no death, no credit
            if S is not None: self._end(i, S, False, now)
            return
        if S is not None: self._end(i, S, True, now)
        keys = {j: S2["k"] for j, S2 in self.sess.items() if S2.get("team") not in (None, tv)}
        snap = []
        for j, S2 in self.sess.items():
            if S2.get("team") in (None, tv): continue
            win = CREDIT_S + (IND_TOF_S if self._cls(S2["k"]) in ("mortar", "field_gun") else 0.0)   # second review: a shell's flight time
            if now - S2["fire"] > win: continue
            spl, rch = self._spl(S2["k"])
            if spl < 2.0: continue   # bullets leave hit rows - only splash guns get shared credits
            if rch and math.hypot(x - S2["x"], z - S2["z"]) > rch + spl + 10.0: continue
            src = S2.get("src"); tg = src.get("tgt") if isinstance(src, dict) else None; tp = None   # second review: crew.bs seats too (tank main guns)
            if now - S2["fire"] > CREDIT_S: tg = None   # an old shot: only its own aim point counts
            if tg is not None and tg != i: tp = self._tpos(tg)
            aims = [(a[1], a[2]) for a in S2.get("aims") or () if now - a[0] <= win]
            snap.append((S2["k"], tg, tp, spl, aims))
        self.dq.append((now, i, x, z, tv, keys, snap))

    def _resolve(self, now, force=False):
        while self.dq and (force or now - self.dq[0][0] >= RESOLVE_S):
            t, i, x, z, tv, keys, snap = self.dq.pop(0)
            lh = self.hits.last_hit.get(i)
            if lh and len(lh) > 3 and t - HIT_S <= lh[0] <= t + RESOLVE_S + 1.0:
                sh = lh[3]
                if isinstance(sh, int) and sh in keys and lh[1] != tv: self.cur_k(keys[sh])["cred"] += 1.0; self.ctx.inc("vl_credit_hit"); continue
                if isinstance(sh, int) and lh[2] == "inf" and lh[1] != tv: self.inf["k"] += 1.0
                continue
            # no fresh hit row: a shell. Shared by the splash guns that fired lately and aimed at him or at a man near him
            cands = [k for k, tg, tp, spl, aims in snap if tg == i or (tp is not None and math.hypot(tp[0] - x, tp[1] - z) <= spl + TGT_NEAR_M)
                     or any(math.hypot(ax - x, az - z) <= spl + TGT_NEAR_M for ax, az in aims)]
            for k in cands: self.cur_k(k)["cred"] += 1.0 / len(cands)
            if cands: self.ctx.inc("vl_credit_area")

    # ---------------- round end
    @staticmethod
    def _score(a):
        bm = a.get("bm", 0.0)
        if bm <= 0.0: return None
        return (a.get("cred", 0.0) - 0.5 * a.get("cdeath", 0) - 0.5 * a.get("wdeath", 0)) / bm

    def base_rate(self):
        b = self.d["base"]; return (b["k"] / b["m"]) if b.get("m", 0.0) >= 5.0 else None

    def round_end(self, now, why="round"):
        try: return self._round_end(now, why)
        finally:
            self.vt_last = dict(self.vt_seen) if self.vt_seen else self.__dict__.get("vt_last", {})
            self.cur = {}; self.arm_cur = {}; self.vt_seen = {}; self.inf = {"k": 0.0, "m": 0.0}; self.t_r0 = time.time()
            # second review: every session ends here (not died) - the restart's new soldiers start new sessions; deaths / respawns in the next
            # GRACE_POST_S are the restart's (no false crew / walk deaths, no mass-vanish credits)
            self.sess = {}; self.dpend = []; self.dq = []; self.ab_round = False
            if why != "stop": self.t_reset = now

    def _round_end(self, now, why):
        if why != "stop":   # second review: deaths seen in the last GRACE_PRE_S before the reset are the restart's mass vanish
            self.dpend = [e for e in self.dpend if now - e[0] >= GRACE_PRE_S]; self.dq = [e for e in self.dq if now - e[0] >= GRACE_PRE_S]
        self._flush(now, 0.0)
        if self.dq: self._resolve(now, force=True)
        for i, S in list(self.sess.items()): self._end(i, S, False, now)
        self.sess = {}
        if self.ab_round:   # second review: the brain ran one team only for part of this round - no gunner could earn a credit
            self.log(f"VEHLEARN {why} end: not counted (the brain ran one team only - A/B mode)"); self.ctx.inc("vl_ab_skip"); return []
        if not self.cur and self.inf["m"] < 1.0: return []
        # review s8t339: a round cut by the brain stop (quit, map change, the slow-reload hand-over) adds its totals but counts as a round only when it
        # ran STOP_ROUND_MIN minutes - the next brain's rest of the same round would count it twice
        full_ = why != "stop" or time.time() - self.t_r0 >= STOP_ROUND_MIN * 60.0
        d = self.d; out = []
        if full_: d["rounds"] += 1
        d["base"]["k"] = d["base"].get("k", 0.0) * 0.9 + self.inf["k"]; d["base"]["m"] = d["base"].get("m", 0.0) * 0.9 + self.inf["m"]
        base = self.base_rate()
        for k, c in self.cur.items():
            arm = self.arm_cur.get(k, "normal"); r = d["t"].setdefault(k, {"arms": {}, "rounds": 0})
            if full_: r["rounds"] = r.get("rounds", 0) + 1
            a = r["arms"].setdefault(arm, {})
            for f in ("seat_s", "walk_s", "shots", "cred"): a[f] = round(a.get(f, 0.0) + c[f], 2)
            for f in ("walks", "enter", "fail", "wdeath", "cdeath", "hits"): a[f] = a.get(f, 0) + c[f]
            if full_: a["r"] = a.get("r", 0) + 1
            a["bm"] = round((a.get("seat_s", 0.0) + a.get("walk_s", 0.0)) / 60.0, 2)
            wy = a.setdefault("why", {})
            for w_, n_ in c["why"].items(): wy[w_] = wy.get(w_, 0) + n_
            a["why"] = dict(sorted(wy.items(), key=lambda e: -e[1])[:6])
            if self.trial_on and arm != "off" and full_: out += self._judge(k, r, base)
        if self.path:
            try:
                tmp = self.path + ".tmp"; json.dump(d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.path)
            except OSError as e: self.log(f"VEHLEARN vehlearn.json not written {e!r}")
            try:
                pp = os.path.join(self.lvl, "veh_profile.json"); tmp = pp + ".tmp"; pr_ = {n: p for n, p in self.prof.items() if n in self.vt_seen or ("v:" + n) in self.cur}
                if pr_: json.dump(pr_, open(tmp, "w"), indent=1); os.replace(tmp, pp)   # s8t509: a brain that saw no vehicle (the seconds after a server restart) leaves the last one's profiles
            except OSError: pass
        use = sorted(self.cur.items(), key=lambda e: -(e[1]["seat_s"] + e[1]["walk_s"]))[:8]
        self.log(f"VEHLEARN {why} end ({d['rounds']} rounds): " + "; ".join(f"{k} [{self.arm_cur.get(k, 'normal')}] walks {c['walks']} in {c['enter']} seat {c['seat_s'] / 60:.1f} min cred {c['cred']:.1f} deaths {c['cdeath']}+{c['wdeath']}" for k, c in use)
                 + (" | " + "; ".join(out) if out else "") + (f" | rifleman rate {base:.2f}/min" if base is not None else ""))
        return out

    def _judge(self, k, r, base):
        A = r["arms"]; names = list(A)
        cand = None
        if k.startswith("v:"):
            p = self.prof.get(k[2:]) or {}
            if p.get("mobile") and p.get("cand") and len(p["cand"]) > 1: cand = list(p["cand"])
        arms = cand or ["normal", "eager"]
        if any(A.get(x, {}).get("r", 0) < VT_MIN_ROUNDS for x in arms): return []
        sc = {x: self._score(A.get(x, {})) for x in arms}; bm = {x: A.get(x, {}).get("bm", 0.0) for x in arms}
        out = []; old = r.get("pick")
        # OFF (review s8t339): only templates whose kills leave hit rows (OFF_CLS: MGs - a shell / AT / AA / vehicle kill is not seen), judged on
        # SEATED minutes (walks that fail are the failure ledger's: one unreachable copy must not switch off the reachable ones), walk deaths count
        sm = {x: A.get(x, {}).get("seat_s", 0.0) / 60.0 for x in arms}; pool_sm = sum(sm.values())
        pool = (sum(A.get(x, {}).get("cred", 0.0) - 0.5 * A.get(x, {}).get("cdeath", 0) - 0.5 * A.get(x, {}).get("wdeath", 0) for x in arms) / pool_sm) if pool_sm > 0 else None
        if (pool is not None and not cand and self._cls(k) in OFF_CLS and pool_sm >= OFF_MIN_MIN and all(sm[x] >= VT_MIN_MIN for x in arms)
                and pool < min(OFF_RATE, OFF_BASE_SHARE * base if base else OFF_RATE)):
            r["off"] = {"r0": self.d["rounds"], "rule": RULE, "score": round(pool, 3)}; r.pop("pick", None)
            self.ctx.inc("vl_off"); return [f"OFF {k}: {pool:.2f} credits per seated minute after {pool_sm:.0f} seated bot-min (rifleman {base if base is not None else 0.0:.2f}) - no walkers on this map for {OFF_RETRY} rounds"]
        a0, a1 = arms[0], arms[1]
        s0, s1 = sc[a0], sc[a1]
        pick = a0
        if s1 is not None and bm[a1] >= VT_MIN_MIN:
            if s0 is not None and bm[a0] >= VT_MIN_MIN:
                if s1 >= VT_BETTER * max(s0, 0.0) and s1 - s0 >= VT_ABS: pick = a1
            elif base is not None and s1 >= VT_BETTER * base and s1 >= VT_ABS: pick = a1
        r["pick"] = pick
        if pick != old:
            self.ctx.inc("vl_pick")
            out.append(f"PICK {k}: {pick} ({a0} {('%.2f' % s0) if s0 is not None else '-'}/min over {bm[a0]:.0f} bot-min, {a1} {('%.2f' % s1) if s1 is not None else '-'}/min over {bm[a1]:.0f})")
        return out

    # ---------------- report
    def report(self):
        d = self.d; L = [f"Vehicles and emplacements (brainlib/vehlearn.py, {d['rounds']} rounds on this map): arms normal / eager (static guns) or crew roles (filled), score = credits per bot-minute"]
        b = self.base_rate(); L.append(f"  rifleman rate (infantry kill credits per infantry bot-minute): {('%.2f' % b) if b is not None else 'not enough data'}")
        for k, r in sorted(d["t"].items(), key=lambda e: -sum(a.get("bm", 0.0) for a in e[1].get("arms", {}).values()))[:30]:
            A = r.get("arms", {}); v = "OFF" if r.get("off") else (r.get("pick") or "trial")
            parts = []
            for x, a in A.items():
                s = self._score(a)
                parts.append(f"{x}: {a.get('r', 0)} rds, walks {a.get('walks', 0)} in {a.get('enter', 0)}, seated {a.get('seat_s', 0.0) / 60:.1f} min, shots {a.get('shots', 0.0):.0f}, credits {a.get('cred', 0.0):.1f},"
                             f" deaths {a.get('cdeath', 0)} seated / {a.get('wdeath', 0)} walking, score {('%.2f' % s) if s is not None else '-'}" + (f", fails {a.get('why')}" if a.get("why") else ""))
            L.append(f"  {k} [{v}] " + " | ".join(parts))
        used = {k[2:] for k, r in d["t"].items() if k.startswith("v:") and any(a.get("seat_s", 0.0) > 0 or a.get("walks", 0) > 0 for a in (r.get("arms") or {}).values())}
        never = []
        for n, secs in sorted((self.vt_seen or self.__dict__.get("vt_last") or {}).items(), key=lambda e: -e[1]):
            if n in used: continue
            p = self.prof_of(n); never.append(f"{n} ({self._why_not(n, p)})")
        if never: L.append("  on the map, not used this round: " + "; ".join(never[:20]))
        L.append("  switches: vehlearn (this learner), vrolefill (roles for unknown vehicle types), vgunmulti (multi-seat static guns), vgunarmed (static guns with more weapon seats), vtrial (arms / OFF); delete vehlearn.json to start afresh")
        return L

    def _why_not(self, n, p):
        if p.get("mobile"):
            try: r = self.crew.role({"name": n, "vtype": p.get("vtype")})
            except Exception: r = None
            if r is None: return f"mobile {p.get('vtype')}: no crew role" + ("" if self.fill_on else " (vrolefill 0)")
            return f"crew role {r}: never boarded (no free crew near / not wanted)"
        if p.get("cls") in ("spotter", "none"): return f"static {p.get('cls')}: not a gun"
        if p.get("wseats") and p.get("wseats") != [0] and not (ARMED_ON and p.get("wseats")[0] == 0): return "static: its first seat has no weapon" + ("" if ARMED_ON else " / more than one weapon seat (vgunarmed 0)")
        if p.get("seats", 0) > 1 and not self.multi_on: return "static multi-seat (vgunmulti 0)"
        if not p.get("entries"): return "no entry points in the data"
        return "a gun: never wanted (no enemies known in its arc / reach, no point to defend, none attacked in its range - see ASSETS in audit_report.txt)"
