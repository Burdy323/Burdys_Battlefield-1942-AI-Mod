"""s8t374 FIELD JOBS - airfield waiters (AIRWALK, every map) and the raid guard (RAIDGUARD, objective rounds). Both give men a commander order
(cmdsupport.give_order, the player-order channel: the man walks straight to the order's spot from up to ORDER_DIRECT_M and holds there).

AIRWALK (USER Battle of Britain test 2026-12-08 21:26: 'Allies still are not taking their planes nor moving near the airfield to idle for one until it
arrives'). FACTS [V bf42brain.log, replay_20261208-212612]: 23 Axis sorties, 0 Allied; the four Spitfires stand at (883,1546) / (937,1551) /
(1580,1683) / (1644,1683), the nearest Allied spawn points 160-300 m away (factory, radar stations); spawnsel offers a plane as a spawn job only with
an own spawn point within JOB_NEAR_M 120 m (_near_own) and crew.want_board only within BOARD_BASE_M 90 m - so no Allied bot ever came for one; the
Allied bots stood at the factory and its AA guns (5051 + 3339 half-seconds). RULES [D]: a plane SPAWNER = a vehicle spawner of this round's layout
with a plane of its team seen parked on land within AW_SP_M (remembered when the plane is gone - destroyed planes respawn there); STRANDED = no own
spawn point within spawnsel.JOB_NEAR_M. Each stranded spawner gets one WAITER: the nearest free brain soldier of its team on foot within AW_M of it
(not busy, no player order, the kit gate passed when a plane stands there), ordered to a spot AW_SLOT_M from the spawner on his side; when a plane
stands there his board check runs at once (crew.want_board takes it within BOARD_BASE_M). The job ends when he is in a vehicle, dead, under another
order, or after AW_JOB_S; then the next man. At most a third of the team's men on foot wait at once.

RAIDGUARD (USER same test: '... If axis players bail out over the english island ... The allies should be aware of this threat and counter it').
RULES [D]: on an objective round, an enemy soldier ON FOOT the team knows of (perception memory, seen within RG_SEEN_S) within RG_M of an own target,
of a stranded plane spawner or of an own parked plane is a RAIDER; the RG_MEN nearest free brain soldiers of the team on foot within RG_FROM_M of
him get a 'guard' order to his last known spot (moved with him when he moves RG_MOVE_M; their fights start as usual when they see him); the order
ends when he is dead / not seen for RG_SEEN_S / gone from every asset. At most RG_MAX raiders guarded per team.
Switches airwalk / raidguard (0 = no such orders)."""
import math
from . import switches as _sw
from .core import person_row

try: AIRWALK_ON, RAIDGUARD_ON = _sw.flag("airwalk", True), _sw.flag("raidguard", True)
except Exception: AIRWALK_ON = RAIDGUARD_ON = True
AW_EVAL_S, AW_M, AW_JOB_S, AW_SLOT_M, AW_SP_M, AW_ORDER_S, AW_TEAM_FRAC, AW_RECHECK_S = 5.0, 380.0, 240.0, 14.0, 25.0, 30.0, 0.34, 30.0
# s8t375 FIELDRIDE (USER 2026-12-08: 'they can walk, but they should take a jeep when ideal and when crossing a large distance (which is often on this
# map)'). RULES [D]: a waiter takes a free own jeep (crew role jeep, not taken / claimed / burning / refused, >= 25 % health, its vehicle-map part
# that of the airfield) within AW_JEEP_M of him when walk-to-it + drive (straight lines at AW_WALK_MPS / AW_JEEP_MPS) + AW_RIDE_OVER_S beats walking
# by AW_RIDE_GAIN and his walk is over AW_RIDE_M; with a jeep the waiter may come from AW_RIDE_MAX_M (the fastest arrival is picked); the ride:
# crew.FIELDRIDE_ON (want_board pin, jeep_mission drive + drop); a lost ride is tried again every AW_RIDE_RETRY_S, a man beyond AW_M with no jeep
# hands the job on. Switch fieldride.
AW_RIDE_M, AW_JEEP_M, AW_RIDE_MAX_M, AW_WALK_MPS, AW_JEEP_MPS, AW_RIDE_OVER_S, AW_RIDE_GAIN, AW_RIDE_S, AW_RIDE_RETRY_S = 150.0, 100.0, 1000.0, 3.5, 12.0, 15.0, 0.8, 150.0, 20.0
# s8t506 STRANDKNOW. FACT [V 15 server rounds, audit]: 'STRANDED = no own spawn point near' was decided at the round's start, when no spawn point is known yet: 2-5 men a round set off for an airfield and were called back at the
# recheck 30 s later (35 'spawner no longer stranded'). RULE [D] (switch strandknow): no verdict before a spawn point of that team is known (asked again after 3 s). 0 = as before
STRANDKNOW_ON = _sw.flag("strandknow", True)
try: FIELDRIDE_ON = _sw.flag("fieldride", True)
except Exception: FIELDRIDE_ON = True
# s8t379 OBJIDLE (USER BoB quick test 2026-12-08: 'some bots stand completely still and do nothing for large passes of time instead of moving towards
# objectives, planes, AA guns, etc. When an allied pilot bails out over the axis airfield island, they should move towards the airfield and attempt to
# kill enemy soldiers'. FACTS [V bf42brain.log 22:54-23:01]: 97 of 100 STILL lines 'plan None' (bot33 t1 170 s, bot44 / bot53 t2 110 s at Clacton);
# [V code] bf42brain objective_pick has no point to give on an objective round (CAPTURABLE = ()) -> OBJNONE, the man stands). RULES [D], every
# OI_EVAL_S on objective rounds, for a brain soldier on foot with no plan and no order (objfield._free): on ground where the enemy has an airfield
# (learned plane spawner) or a target and his team none (vehicle-map part) -> raid: the nearest enemy airfield, else target, a slot OI_RAID_M out on
# a per-man bearing (FIGHT takes over on contact; an engineer's OBJDEMO, a thief's STEAL as before); on own ground -> the nearest own plane spawner
# with fewer than OI_QUEUE idle men (slot ring OI_QUEUE_M + 5 m per man), else the nearest own target with fewer than OI_GUARD men (ring OI_GUARD_M);
# slots beyond OI_LEG_M are a leg OI_LEG_M along the straight line (open walking cell; the order channel walks <= 400 m). Orders last OI_ORDER_S, then
# he is idle again and re-picked. Two men landed together get different bearings (FACT: two Ju88 gunners bailed 1 m apart and acted in step).
# Switch objidle.
OI_EVAL_S, OI_RAID_M, OI_QUEUE, OI_QUEUE_M, OI_GUARD, OI_GUARD_M, OI_LEG_M, OI_ORDER_S = 5.0, 30.0, 3, 16.0, 3, 18.0, 330.0, 90.0
try: OBJIDLE_ON = _sw.flag("objidle", True)
except Exception: OBJIDLE_ON = True
# s8t379 PLANEFIRST (USER 2026-12-08: 'bots should prioritize getting in planes first over AA guns'). RULES [D] (every map): gunuse picks no man for a
# gun while a free own plane he may take (crew.plane_free_near: kit_gate, nobody walking to it) is parked within gunuse.PLANEFIRST_M; every
# PF_EVAL_S a brain man in an AA gun leaves it for such a plane within PF_LEAVE_M when no free own man on foot is nearer to that plane (his board
# check runs at once). Switch planefirst.
PF_EVAL_S, PF_LEAVE_M = 3.0, 100.0
try: PLANEFIRST_ON = _sw.flag("planefirst", True)
except Exception: PLANEFIRST_ON = True
RG_EVAL_S, RG_M, RG_MEN, RG_SEEN_S, RG_FROM_M, RG_MOVE_M, RG_MAX, RG_ORDER_S = 3.0, 160.0, 2, 30.0, 380.0, 30.0, 3, 90.0
BUSY = ("BOARD", "VFIGHT", "FIGHT", "FMOVE", "UNDERFIRE", "HEAL", "HEALGO", "REPAIR", "GREN", "SWIM", "VHUNT", "VEXP", "STEAL", "DISARM", "MINE",
        "GUNWALK", "BREACH", "LCEXIT")
FOOT = (None, "0x00000000", "0")


class ObjField:
    def __init__(self, ctx, crew, veh, cmd, spawnsel):
        self.ctx, self.crew, self.veh, self.cmd, self.ss = ctx, crew, veh, cmd, spawnsel
        self.sp = {}      # (team, x, z) -> spawner dict(t, x, z, name, stranded, chk)
        self.jobs = {}    # spawner key -> dict(i, sol, t0, o, name)
        self.rg = {}      # (team, enemy row) -> dict(o, t0, x, z, why)
        self.t_aw = self.t_rg = 0.0

    def tick(self, now):
        if self.cmd is None: return
        if AIRWALK_ON and now - self.t_aw >= AW_EVAL_S:
            self.t_aw = now
            try: self.airwalk(now)
            except Exception as e: self.ctx.inc("airwalk_exc"); (self.ctx.stats.get("airwalk_exc", 0) <= 3) and self.ctx.log(f"AIRWALK tick failed {e!r}")
            self.ctx.field_wait = {jb["i"]: k for k, jb in self.jobs.items()}   # s8t376: crew.want_board - waiters board only a plane or their ride jeep
        if PLANEFIRST_ON and hasattr(self.crew, "plane_free_near"):
            self.ctx.plane_free_near = self.crew.plane_free_near
            if now - getattr(self, "t_pf", -1e9) >= PF_EVAL_S:
                self.t_pf = now
                try: self.planefirst(now)
                except Exception as e: self.ctx.inc("planefirst_exc"); (self.ctx.stats.get("planefirst_exc", 0) <= 3) and self.ctx.log(f"PLANEFIRST tick failed {e!r}")
        if OBJIDLE_ON and getattr(self.ctx, "objmode", None) is not None and now - getattr(self, "t_oi", -1e9) >= OI_EVAL_S:
            self.t_oi = now
            try: self.objidle(now)
            except Exception as e: self.ctx.inc("objidle_exc"); (self.ctx.stats.get("objidle_exc", 0) <= 3) and self.ctx.log(f"OBJIDLE tick failed {e!r}")
        if RAIDGUARD_ON and getattr(self.ctx, "objmode", None) is not None and now - self.t_rg >= RG_EVAL_S:
            self.t_rg = now
            try: self.raidguard(now)
            except Exception as e: self.ctx.inc("raidguard_exc"); (self.ctx.stats.get("raidguard_exc", 0) <= 3) and self.ctx.log(f"RAIDGUARD tick failed {e!r}")

    # ---- helpers ----
    def _free(self, j, b, t, now, idle_ok=False):
        """a brain soldier of team t on foot, not busy, under no order"""
        if b.get("kind") != 2 or b.get("x") is None or b.get("veh") not in FOOT or b.get("seated") == 1 or self.crew.team(j) != t: return False
        if person_row(j, b): return False
        nv = getattr(self.crew, "naval", None)
        if nv is not None and nv.on_ship(b) is not None: return False
        if any(jb["i"] == j for jb in self.jobs.values()): return False
        pl = self.ctx.plan.get(j)
        if pl and (pl.get("state") in BUSY or pl.get("bld") or pl.get("air")): return False
        if idle_ok and j in (self.__dict__.get("ijobs") or {}): return True   # s8t379: an OBJIDLE man may be taken for a waiter / guard job
        return not self.cmd.ordered(j, now)

    def _order(self, men, now, until, t, x, z, kind, why):
        for m in men:   # s8t379: an OBJIDLE man taken for a field job - his idle order ends first
            if (self.__dict__.get("ijobs") or {}).pop(m, None) is not None: self.cmd.drop_man(m); self.ctx.inc("objidle_taken")
        hd = 0.0
        return self.cmd.give_order(list(men), now, kind=kind, until=until, team=t, x=x, z=z, brg=hd, why=why, bot=True)   # bot: not a player order (cmdsupport skips it in the radio 'go' / squad_ordered)

    def _mine(self, i, o):
        return (self.cmd.__dict__.get("porder") or {}).get(i) is o

    # ---- FIELDRIDE (s8t375, rule at FIELDRIDE_ON) ----
    def _adopt(self, i, b, jb, now):
        """s8t376: the waiter sits in a jeep's driver seat that is not his ride (he boarded it before the job) -> it becomes his ride"""
        if not FIELDRIDE_ON or not jb.get("slot"): return False
        for v in self.veh.v.values():
            cr = v.get("crew") or []
            if cr and cr[0] == i and self.crew.role(v) == "jeep":
                self.ctx.__dict__.setdefault("field_ride", {})[i] = dict(jeep=v["root"], x=jb["slot"][0], z=jb["slot"][1], t0=now, until=now + AW_RIDE_S, boarded=True)
                self.ctx.inc("airwalk_ride_adopt"); self.ctx.log(f"FIELDRIDE bot{i} drives {v.get('name')} {v['root']} he sat in to the {jb['name']} airfield spot"); return True
        return False
    def _riding(self, i):
        """the jeep of bot i's field ride while he sits in it"""
        fr = (self.ctx.__dict__.get("field_ride") or {}).get(i)
        W = self.veh.v.get(fr["jeep"]) if fr else None
        return W is not None and i in (W.get("crew") or [])
    def _jeep_for(self, j, b, t, gx, gz, now):
        """-> (travel s, jeep) of the free own jeep within AW_JEEP_M of bot j that gets him to (gx, gz) fastest - walk to it + drive (straight lines,
        AW_WALK_MPS / AW_JEEP_MPS) + AW_RIDE_OVER_S - when that beats walking by AW_RIDE_GAIN; None for a walk under AW_RIDE_M"""
        crew, veh = self.crew, self.veh
        d0 = math.hypot(gx - b["x"], gz - b["z"])
        if d0 <= AW_RIDE_M: return None
        claimed = {fr["jeep"] for fr in (self.ctx.__dict__.get("field_ride") or {}).values()} | {p_.get("root") for p_ in self.ctx.plan.values() if p_ and p_.get("state") == "BOARD"}
        lab = None; pg = None
        try:
            vn = crew.vn; lab = vn._parts() if vn is not None else None
            kg = vn.nearest_open(gx, gz, 6) if lab is not None else None; pg = int(lab[kg]) if kg is not None else None
        except Exception: lab = None
        best = None
        for v in veh.v.values():
            if crew.role(v) != "jeep" or v.get("x") is None or v["root"] in claimed or not veh.alive(v) or v.get("crew") or v.get("pcrew") or (v.get("speed") or 0.0) > 1.5: continue
            dj = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
            if dj > AW_JEEP_M or crew.own_team(v) not in (t, None) or now - crew.refused.get(v["root"], -1e9) < 60.0 or crew.burning(v): continue
            if (veh.frac(v) if hasattr(veh, "frac") and veh.frac(v) is not None else 1.0) < 0.25: continue   # s8t376: no veh_useless test (it now marks every Allied jeep)
            if pg is not None:
                try:
                    kv = crew.vn.nearest_open(v["x"], v["z"], 4)
                    if kv is None or int(lab[kv]) != pg: continue   # no road for it to the airfield
                except Exception: pass
            tt = dj / AW_WALK_MPS + math.hypot(gx - v["x"], gz - v["z"]) / AW_JEEP_MPS + AW_RIDE_OVER_S
            if tt < AW_RIDE_GAIN * d0 / AW_WALK_MPS and (best is None or tt < best[0]): best = (tt, v)
        return best
    def _ride(self, i, jr, slot, now, name):
        tt, v = jr
        self.ctx.__dict__.setdefault("field_ride", {})[i] = dict(jeep=v["root"], x=slot[0], z=slot[1], t0=now, until=now + AW_RIDE_S)
        self.crew.board_t[i] = -1e9; self.ctx.inc("airwalk_ride")
        self.ctx.log(f"FIELDRIDE bot{i} takes {v.get('name')} {v['root']} at ({v['x']:.0f},{v['z']:.0f}) to the {name} airfield spot ({slot[0]:.0f},{slot[1]:.0f}), ~{tt:.0f} s")

    # ---- AIRWALK ----
    def airwalk(self, now):
        crew, veh = self.crew, self.veh
        nv = getattr(crew, "naval", None); air = getattr(nv, "air", None) if nv is not None else None
        if air is None or self.ss is None: return
        from .air import PLANE_TYPES
        cpd = crew.cp_list() or {}; own = crew.cps.owner if crew.cps is not None else {}
        present = {}   # spawner key -> plane parked there
        for W in veh.v.values():
            if W.get("vtype") not in PLANE_TYPES or not veh.alive(W) or W.get("x") is None or (W.get("speed") or 0.0) > 1.0: continue
            if nv.craft_ship(W) is not None: continue
            best = None
            for s in crew.mode_spawns():
                p_ = s.get("pos")
                if not p_ or len(p_) < 3: continue
                d_ = math.hypot(p_[0] - W["x"], p_[2] - W["z"])
                if d_ <= AW_SP_M and (best is None or d_ < best[0]): best = (d_, p_)
            if best is None: continue
            t = crew.own_team(W)
            if t is None: t = crew.plane_home_team(W, own, cpd)
            if t not in (1, 2) or W.get("crew") or W.get("pcrew"):
                if t in (1, 2): present[(t, round(best[1][0]), round(best[1][2]))] = None   # crewed: not free, but the spawner is known
                continue
            k = (t, round(best[1][0]), round(best[1][2])); present[k] = W
            for k2 in [k2 for k2 in self.sp if k2[1:] == k[1:] and k2[0] != t]:   # review s8t374 [3]: the spawner changed hands - the other team's entry goes
                self.sp.pop(k2, None); jb2 = self.jobs.pop(k2, None)
                if jb2 is not None and self._mine(jb2["i"], jb2["o"]): self.cmd.drop_man(jb2["i"])
            if k not in self.sp:
                self.sp[k] = dict(t=t, x=best[1][0], z=best[1][2], name=W.get("name"), stranded=None, chk=-1e9)
        for k, e in self.sp.items():
            if now - e["chk"] >= AW_RECHECK_S:
                e["chk"] = now; st_ = not self.ss._near_own(e["t"], e["x"], e["z"])
                if st_ and STRANDKNOW_ON and not any(g_["team"] == e["t"] and g_["pts"] for g_ in self.ss.groups.values()): st_ = False; e["chk"] = now - AW_RECHECK_S + 3.0; self.ctx.inc("airwalk_unknown_yet")   # s8t506 STRANDKNOW
                if st_ and any(own.get(n_) not in (None, 0, e["t"]) for n_, c_ in cpd.items() if math.hypot(c_[0] - e["x"], c_[1] - e["z"]) < 150.0): st_ = False   # review s8t374 [3]: an airfield the enemy holds gets no waiter
                if st_ != e["stranded"]: self.ctx.inc("airwalk_sp_log")
                if st_ != e["stranded"] and self.ctx.rn("airwalk_sp_log") <= 30:
                    self.ctx.log(f"AIRWALK t{e['t']} {e['name']} spawner at ({e['x']:.0f},{e['z']:.0f}): " + ("STRANDED - no own spawn point within "
                                 f"{getattr(__import__('brainlib.spawnsel', fromlist=['x']), 'JOB_NEAR_M', 120):.0f} m, a waiter goes there" if st_ else "an own spawn point is near (spawn jobs serve it)"))
                e["stranded"] = st_
        # jobs: end / refresh
        for k, jb in list(self.jobs.items()):
            i = jb["i"]; b = self.ctx.bots.get(i); why = None
            if b is None or b.get("x") is None or (jb.get("sol") and b.get("sol") != jb["sol"]): why = "waiter dead"
            elif b.get("veh") not in FOOT and not self._riding(i) and not self._adopt(i, b, jb, now): why = "boarded"
            elif not self._mine(i, jb["o"]): why = "another order"
            elif now - jb["t0"] > AW_JOB_S: why = "time limit"
            elif not self.sp.get(k, {}).get("stranded"): why = "spawner no longer stranded"
            if why:
                self.jobs.pop(k, None); self.ctx.inc("airwalk_end_" + why.split()[0])
                if self._mine(i, jb["o"]): self.cmd.drop_man(i)
                (self.ctx.__dict__.get("field_ride") or {}).pop(i, None)
                self.ctx.log(f"AIRWALK t{self.sp.get(k, {}).get('t')} bot{i} at the {jb['name']} spawner: done - {why} after {now - jb['t0']:.0f} s")
                continue
            jb["o"]["until"] = now + AW_ORDER_S
            if FIELDRIDE_ON and b.get("veh") in FOOT and jb.get("slot"):   # s8t375 FIELDRIDE: a jeep when it saves time (a new try after a lost ride)
                fr_ = (self.ctx.__dict__.get("field_ride") or {}).get(i)
                dsl_ = math.hypot(jb["slot"][0] - b["x"], jb["slot"][1] - b["z"])
                if fr_ is None and now - jb.get("ride_t", -1e9) >= AW_RIDE_RETRY_S:
                    jb["ride_t"] = now; jr_ = self._jeep_for(i, b, self.sp[k]["t"], jb["slot"][0], jb["slot"][1], now)
                    if jr_ is not None: self._ride(i, jr_, jb["slot"], now, jb["name"])
                    elif dsl_ > AW_M + 20.0:   # picked for a ride from beyond the walking range and no jeep now: the next man
                        self.jobs.pop(k, None); self.cmd.drop_man(i); self.ctx.inc("airwalk_end_noride")
                        self.ctx.log(f"AIRWALK bot{i} at the {jb['name']} spawner: done - no jeep for his {dsl_:.0f} m ride"); continue
            W = present.get(k)
            if W is not None and b.get("veh") in FOOT and math.hypot(W["x"] - b["x"], W["z"] - b["z"]) <= 90.0 and now - jb.get("bt", -1e9) >= 10.0:
                jb["bt"] = now; crew.board_t[i] = -1e9; self.ctx.inc("airwalk_board_nudge")   # a plane stands there and he is on foot: his board check now (s8t376: again every 10 s)
        # new jobs
        for t in (1, 2):
            foot = [(j, b) for j, b in self.ctx.bots.items() if b.get("kind") == 2 and self.crew.team(j) == t and b.get("veh") in FOOT and b.get("x") is not None]
            cap = max(1, int(AW_TEAM_FRAC * len(foot)))
            for k, e in self.sp.items():
                if e["t"] != t or not e["stranded"] or k in self.jobs: continue
                if sum(1 for kk in self.jobs if kk[0] == t) >= cap: break
                W = present.get(k, False)
                if W is None: continue   # crewed / taken right now
                if W and any(p_ and p_.get("state") == "BOARD" and p_.get("root") == W["root"] for p_ in self.ctx.plan.values()): continue
                best = None   # (travel s, d, man, row, jeep ride or None): on foot within AW_M, by jeep (FIELDRIDE) within AW_RIDE_MAX_M
                for j, b in foot:
                    d = math.hypot(b["x"] - e["x"], b["z"] - e["z"])
                    if d > (AW_RIDE_MAX_M if FIELDRIDE_ON else AW_M) or (best is not None and d / AW_JEEP_MPS >= best[0]) or not self._free(j, b, t, now, idle_ok=True): continue
                    if W and not crew.kit_gate(j, t, W, "pilot", now): continue
                    jr_ = self._jeep_for(j, b, t, e["x"], e["z"], now) if FIELDRIDE_ON else None
                    tt_ = jr_[0] if jr_ is not None else (d / AW_WALK_MPS if d <= AW_M else None)
                    if tt_ is not None and (best is None or tt_ < best[0]): best = (tt_, d, j, b, jr_)
                if best is None: continue
                tt_, d, j, b, jr_ = best
                sx, sz = e["x"] + (b["x"] - e["x"]) / max(d, 1.0) * AW_SLOT_M, e["z"] + (b["z"] - e["z"]) / max(d, 1.0) * AW_SLOT_M
                o = self._order([j], now, now + AW_ORDER_S, t, sx, sz, "airfield", f"waiting for a {e['name']} at its airfield")
                self.jobs[k] = dict(i=j, sol=b.get("sol"), t0=now, o=o, name=e["name"], slot=(sx, sz), ride_t=now); self.ctx.inc("airwalk_start")
                self.ctx.log(f"AIRWALK t{t} bot{j} -> the {e['name']} spawner at ({e['x']:.0f},{e['z']:.0f}), {d:.0f} m ({'by ' + jr_[1].get('name', 'jeep') if jr_ else 'on foot'}, ~{tt_:.0f} s): "
                             + ("a plane stands there" if W else "waits there for the next plane"))
                if jr_ is not None: self._ride(j, jr_, (sx, sz), now, e["name"])

    # ---- PLANEFIRST (s8t379) ----
    def planefirst(self, now):
        crew = self.crew
        for W in self.veh.v.values():
            if W.get("mobile") or W.get("x") is None: continue
            nm = (W.get("name") or "").lower()
            if not (nm.startswith("aa") or "_aa" in nm or "flak" in nm or "bofors" in nm): continue
            for i in [c for c in (W.get("crew") or []) if isinstance(c, int)]:
                b = self.ctx.bots.get(i)
                if b is None or b.get("kind") != 2 or b.get("x") is None: continue
                t = crew.team(i); P = crew.plane_free_near(i, b, t, now, PF_LEAVE_M, False)
                if P is None: continue
                dp = math.hypot(P["x"] - b["x"], P["z"] - b["z"])
                if any(crew.team(j) == t and bj.get("kind") == 2 and bj.get("veh") in FOOT and bj.get("x") is not None and math.hypot(P["x"] - bj["x"], P["z"] - bj["z"]) < dp
                       and not (self.ctx.plan.get(j) or {}).get("state") in BUSY for j, bj in self.ctx.bots.items() if j != i): continue
                crew.request_exit(i, f"plane first: {P.get('name')} free {dp:.0f} m away", now); crew.board_t[i] = -1e9; self.ctx.inc("planefirst_leave")
                self.ctx.log(f"PLANEFIRST bot{i} t{t} leaves {W.get('name')} at ({W['x']:.0f},{W['z']:.0f}) for the free {P.get('name')} {dp:.0f} m away")

    # ---- OBJIDLE (s8t379) ----
    def _part(self, x, z, r=6):
        vn = getattr(self.crew, "vn", None)
        if vn is None: return None
        try:
            lab = vn._parts(); k = vn.nearest_open(x, z, r)
            return int(lab[k]) if (lab is not None and k is not None) else None
        except Exception: return None
    def _leg(self, bx, bz, sx, sz):
        """the slot, or a leg OI_LEG_M toward it snapped to an open walking cell"""
        d = math.hypot(sx - bx, sz - bz)
        if d <= OI_LEG_M: return sx, sz, False
        lx, lz = bx + (sx - bx) / d * OI_LEG_M, bz + (sz - bz) / d * OI_LEG_M
        nv = getattr(self.crew, "nav", None)
        try:
            k = nv.open_k(lx, lz, 12) if nv is not None else None
            if k is not None: lx, lz = nv.x0 + k % nv.w + 0.5, nv.z0 + k // nv.w + 0.5
        except Exception: pass
        return lx, lz, True
    def objidle(self, now):
        om = self.ctx.objmode; ij = self.__dict__.setdefault("ijobs", {})
        for j in [j for j, e in ij.items() if not self._mine(j, e["o"]) or now > e["o"].get("until", 0)]: ij.pop(j, None)
        cnt = {}
        for e in ij.values(): cnt[e["key"]] = cnt.get(e["key"], 0) + 1
        for j, b in self.ctx.bots.items():
            if j in ij or self.ctx.plan.get(j) is not None: continue
            t = self.crew.team(j)
            if t not in (1, 2) or not self._free(j, b, t, now): continue
            pm = self._part(b["x"], b["z"], 4)
            same = (lambda x, z: pm is None or self._part(x, z) == pm)
            esp = [(e["x"], e["z"], f"{e['name']} airfield") for e in self.sp.values() if e["t"] != t and same(e["x"], e["z"])]
            etg = [(q[1][0], q[1][2], q[0] if isinstance(q[0], str) else "target") for q in om.enemy_targets(t) if same(q[1][0], q[1][2])]
            osp = [(e["x"], e["z"], f"{e['name']} spawner") for e in self.sp.values() if e["t"] == t and same(e["x"], e["z"])]
            otg = [(q[1], q[2], q[0]) for q in om.own_targets(t) if same(q[1], q[2])]
            ang = (j * 137.5) % 360.0   # a per-man bearing (men landed together split)
            pick = None
            if (esp or etg) and not (osp or otg):
                gx, gz, nm = min(esp or etg, key=lambda q: math.hypot(q[0] - b["x"], q[1] - b["z"])); kind = "raid"; key = ("raid", round(gx), round(gz))
                pick = (gx + OI_RAID_M * math.sin(math.radians(ang)), gz + OI_RAID_M * math.cos(math.radians(ang)), nm, kind, key)
            else:
                for lst, kind, cap, ring in ((osp, "queue", OI_QUEUE, OI_QUEUE_M), (otg, "guard", OI_GUARD, OI_GUARD_M)):
                    for gx, gz, nm in sorted(lst, key=lambda q: math.hypot(q[0] - b["x"], q[1] - b["z"])):
                        key = (kind, round(gx), round(gz)); n = cnt.get(key, 0)
                        if n >= cap: continue
                        r = ring + 5.0 * n
                        pick = (gx + r * math.sin(math.radians(ang)), gz + r * math.cos(math.radians(ang)), nm, kind, key); break
                    if pick: break
            if pick is None: self.ctx.inc("objidle_none"); continue
            sx, sz, nm, kind, key = pick
            lx, lz, leg = self._leg(b["x"], b["z"], sx, sz)
            o = self._order([j], now, now + (40.0 if leg else OI_ORDER_S), t, lx, lz, kind, f"{kind}: {nm}")
            ij[j] = dict(o=o, key=key); cnt[key] = cnt.get(key, 0) + 1; self.ctx.inc("objidle_" + kind)
            if self.ctx.rn("objidle_log") < 120:
                self.ctx.inc("objidle_log")
                self.ctx.log(f"OBJIDLE bot{j} t{t} at ({b['x']:.0f},{b['z']:.0f}) idle -> {kind} {nm}: slot ({sx:.0f},{sz:.0f}) {math.hypot(sx - b['x'], sz - b['z']):.0f} m" + (f", leg to ({lx:.0f},{lz:.0f})" if leg else ""))

    # ---- RAIDGUARD ----
    def raidguard(self, now):
        crew, om = self.crew, self.ctx.objmode
        pm = getattr(crew, "perc", None)
        if pm is None: return
        from .air import PLANE_TYPES
        for t in (1, 2):
            assets = [(n, x, z) for n, x, z, f, k in om.own_targets(t)]
            assets += [(f"{e['name']} spawner", e["x"], e["z"]) for e in self.sp.values() if e["t"] == t and e.get("stranded")]
            assets += [(W.get("name"), W["x"], W["z"]) for W in self.veh.v.values() if W.get("vtype") in PLANE_TYPES and self.veh.alive(W) and W.get("x") is not None
                       and (W.get("speed") or 0.0) < 1.0 and crew.own_team(W) in (t, None) and not W.get("crew")]
            if not assets: continue
            mem = pm.mem.get(t) or {}
            raiders = {}
            for e, m in mem.items():
                if isinstance(e, tuple) or now - m[3] > RG_SEEN_S: continue
                eb = self.ctx.bots.get(e)
                if eb is None or eb.get("veh") not in FOOT or crew.team(e) in (None, t): continue
                a = min(((math.hypot(m[0] - ax, m[2] - az), n) for n, ax, az in assets), key=lambda q: q[0])
                if a[0] <= RG_M: raiders[e] = (m[0], m[2], a[1], a[0])
            for (tt, e), g in list(self.rg.items()):
                if tt != t: continue
                r = raiders.get(e)
                if r is None or not any(self._mine(m_, g["o"]) for m_ in list(g["o"]["men"])):
                    self.rg.pop((tt, e), None); self.ctx.inc("raidguard_end")
                    if g["o"]["until"] > now: self.cmd.end_order(g["o"], "raider gone" if r is None else "guards gone")
                    continue
                g["o"]["until"] = now + RG_ORDER_S
                if math.hypot(r[0] - g["x"], r[1] - g["z"]) >= RG_MOVE_M:   # he moved: the guards' spot moves with him
                    g["x"], g["z"] = r[0], r[1]; g["o"]["x"], g["o"]["z"] = r[0], r[1]
                    for m_ in list(g["o"]["men"]):
                        pm_ = self.ctx.plan.get(m_)
                        if pm_ and pm_.get("state") == "OBJHOLD": self.cmd.release(m_)
                    self.ctx.inc("raidguard_move")
            n_now = sum(1 for k_ in self.rg if k_[0] == t)
            for e, (ex, ez, an, ad) in sorted(raiders.items(), key=lambda q: q[1][3]):
                if (t, e) in self.rg: continue
                if n_now >= RG_MAX: break
                men = sorted(((math.hypot(b["x"] - ex, b["z"] - ez), j) for j, b in self.ctx.bots.items() if self._free(j, b, t, now, idle_ok=True)), key=lambda q: q[0])
                men = [j for d, j in men if d <= RG_FROM_M][:RG_MEN]
                if not men: self.ctx.inc("raidguard_nomen"); continue
                o = self._order(men, now, now + RG_ORDER_S, t, ex, ez, "guard", f"enemy soldier {ad:.0f} m from {an}")
                self.rg[(t, e)] = dict(o=o, t0=now, x=ex, z=ez); n_now += 1; self.ctx.inc("raidguard_start")
                self.ctx.log(f"RAIDGUARD t{t}: enemy soldier {e} on foot at ({ex:.0f},{ez:.0f}), {ad:.0f} m from {an} -> bots {men} go for him")
