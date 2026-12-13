"""s8t371 OBJECTIVE MAPS - maps won by destroying targets, not by taking flags (USER 2026-12-08: 'Can you make the bots work on objective maps i.e.
Coral Sea and Battle of Britain? ... so really the germans just need to bomb the objectives and the allies just need to shoot down german planes and
repair said objectives' / Coral Sea: 'both sides try and sink each others carrier. The carriers don't move').

FACTS [V scratchpad t371, this PC's level archives]:
  - Battle_of_Britain ObjectiveMode/ObjectiveSpawnerTemplates.con: five 'ObjectTemplate.create DestroyTargetObjective DestroyX' with setTargetName
    Factory01 / RadarTower01-04, ObjectiveName (Factory, East_Harwick_RadarTower ...), setTeam 1 (the attacker); ObjectiveSpawners.con creates the
    spawners britain_FactorySpawner / East_Harwick_RadarTower_Spawner ... with Object.setName <target name>, setTeam 2; objectiveManager.setDefender 2.
    SinglePlayer and Conquest ObjectSpawns.con create the same spawners ('Allied Objective Spawners'), their ObjectSpawnTemplates spawn radartower /
    Britain_Factory_AI. The targets are PlayerControlObjects with armour (RadarTower HitPoints 600, Factory_Objective 1000) and no entry point - so no
    'vehs' row; DLL v105w 'objs <id> x y z r 0 +<template>' gives their root object and hp (OBJHP).
  - Coral_Sea: Conquest only, no ControlPoints.con at all; carrierSpawner_1 (team 1, Hiryu) / carrierSpawner_2 (team 2, Hornet) - PlayerControlObjects
    with hitpoints 1200 that DO have 'vehs' rows (ships).
RULES [D]:
  - TARGETS: the DestroyTargetObjective targets of the level (any mode), placed where the RUNNING mode's files create their spawners (else where the
    objective mode does), the defender = the spawner's team. A level without them and without a capturable point: every team's carriers are the
    targets (CARRIER RULE: 'sink the other's carrier'), read live from the vehicle list.
  - The brain plays such a round with no capturable point (CAPTURABLE empty): the targets become rows of the vehicle table (vtype VTObjective,
    the defender's team, hp from the DLL, speed 0, no seats) - engineers repair them (engineer.want_repair), bombers see their damage.
  - Bombers of the attacking team pick a live enemy target (air.bomb_target: distance weighted by remaining hp, spread by a per-bot offset);
    fighters patrol over the team's most threatened own target (air.cap) and chase the enemy planes they see as before.
  - Defenders: a dead bot is sent to spawn by a damaged own target as a repair engineer (spawnsel, the ship-repair job and kit), at most REPAIR_N
    per target.
  - s8t430 OBJGUN (USER 2026-12-12 FH_Bombing_The_Reich-1943: 'like Battle of Britain, it's an objective map where the allies have to destroy the axis
    targets'). FACTS [V level files, bf42brain.log 13:54:47]: its four factories (1300 hp) are in co-op ENTERABLE flak guns (Factory1_Flak18/36 ...,
    VTAAGun, real 'vehs' rows), as BoB's radar towers are (AAGun); [V code vehicles.py extra_rows]: the target's row has the same root and REPLACED the
    vehicle's row - crew always '-', forward vector always (0,1), vtype VTObjective ([V BoB log 12-10 23:22]: 'Clacton_RadarTower ... crew -' with bots in
    it). RULE: the target row takes over the vehicle's forward vector and, under names only the gun logic reads, its crew (gun_crew / gun_pcrew) and vtype
    (gun_vt); 'crew' stays empty - a target is never an 'enemy vehicle' to duel with. Switch objgun.
Switch objmode (0 = s8t370: such rounds go to the game's own AI, objstepaside)."""
import json, math, os, time

OBJ_VER = 2   # s8t374: + yaw (Object.rotation of the target's spawner) for the demo spots
POLL_S = 2.0            # [D] objs query per target
OBJ_R_M = 30.0          # [D] query sphere radius around the target's spawner
STAND_M = 5.0           # [D] engineer stand-off from a target's origin (the game repairs the nearest friendly armour within its radius + 2 m)
REPAIR_START = 0.97     # [D] engineers repair an own target below this hp fraction
REPAIR_SEEK_M = 400.0   # [D] an engineer walks this far to a damaged own target
REPAIR_JOB_FRAC = 0.9   # [D] a dead defender is sent to repair a target below this fraction
REPAIR_N = 2            # [D] repair engineers per target (on it or sent to it)
AIM_DY = 3.0            # [D] bomb aim height over a target's origin
CARRIER_DY = 15.0       # [D] carrier deck height over its root (air.bomb_target, naval.json depots at local y 15)
SPREAD_M = 350.0
FOCUS_DMG, FOCUS_KEEP_S = 0.97, 240.0
ROTATE_FINISH = 0.35   # s8t382: a target under this hp fraction is finished off even by a plane that just attacked it   # s8t380 FOCUS: a target under this hp fraction draws every bomber; else the focus holds this long
try:
    from . import switches as _swf
    FOCUS_ON = _swf.flag("objpress", True)
except Exception: FOCUS_ON = True        # [D] per-bot target offset (bombers do not all pick the same target)
# s8t389 BOMBPLAN (USER BoB test 2026-12-10: 'The Axis target selection is too predictable. There should be some strategy to it ... maybe focus on the
# factory one round, maybe the furthest radar station? Have the commanders divert planes to where the threat is the greatest, and divert planes to
# alternate routes if one target has too many enemy planes around it (a couple of planes go to a different radar station)'. FACT [V bf42brain.log
# 23:10-00:00]: every round 'OBJFOCUS ... (nearest)' Clacton -> West Harwick -> East Harwick, the same order). RULES [D]: (a) each team draws one plan
# per round (objmode instance) from PLAN_KINDS: nearest / farthest (from where its first bomber picked) / factory first / quiet (fewest enemy fighters
# within DIVERT_R); the plan picks each new focus; (b) the 'greatest threat' = a target the enemy is repairing (its hp rose within REPAIR_PRIO_S while
# under FOCUS_DMG) - it becomes the focus first; then the current focus until it falls (no FOCUS_KEEP_S timeout), then the most damaged, then the plan;
# (c) DIVERSION: with >= DIVERT_N enemy fighters airborne within DIVERT_R of the focus, every third bomber (every second with >= 2 x DIVERT_N) by bot
# number takes the target with the fewest such fighters (nearest on a tie) when it has fewer - the team focus is not moved. Switch bombplan.
PLAN_KINDS = ("nearest", "farthest", "factory", "quiet")
# s8t394 REPLAN (USER BoB 2026-12-10: 'the axis were targeting the factory. However ... every plane failed and instead of changing routes +
# strategy, they kept going and dying'. FACT [V bf42brain.log 01:44-01:49]: OBJPLAN factory, the focus held until the target fell - Ju88s died on
# the run-in with full racks). RULES [D]: a plane of team t that dies on a run-in (no release) at an objective target is a loss (air note_loss);
# REPLAN_N losses on the focus within REPLAN_S while its health fell by less than REPLAN_DMG -> that target is avoided for REPLAN_AVOID_S (unless
# it is the only one), the team switches to another plan kind (OBJREPLAN). Switch replan.
REPLAN_N, REPLAN_S, REPLAN_DMG, REPLAN_AVOID_S = 3, 180.0, 0.10, 150.0
# s8t396 INTRUDER (USER BoB 2026-12-10: 'If Axis players parachute onto the allied island, allied infantry/planes should target them I.e. if they
# man an AA gun and start shooting down spitfires. This same behavior should be replicated on the axis island if any allied players bail out over
# it.' FACT [V replay_20261210-133329]: a team-1 soldier fired the Allied AA gun at (1716,1683) 340 times; no Allied bot reacted). RULES [D],
# every INTR_EVERY_S for each team t: its GROUND = within INTR_R of its own objective targets, its control points and its parked planes; an
# INTRUDER = an enemy soldier (on foot or in a ground gun / vehicle seat, not a plane) on that ground whom the team knows (team memory < INTR_MEM_S),
# who sits within INTR_GUN_M of a gun that fired at its planes (< INTR_MEM_S), or who is within INTR_SEE_M of one of its soldiers; each intruder
# gets up to INTR_N hunters: the nearest own soldiers on foot within INTR_HUNT_M in a calm state (HOLD / OBJ / OBJHOLD / WINHOLD / MOVE / none)
# -> a HUNT plan (tmax INTR_HUNT_S) at it (OBJINTRUDER); fighters strafe intruders (air INTRUDER). Switch intruder.
INTR_EVERY_S, INTR_R, INTR_MEM_S, INTR_GUN_M, INTR_SEE_M, INTR_N, INTR_HUNT_M, INTR_HUNT_S = 2.0, 500.0, 30.0, 8.0, 200.0, 2, 800.0, 180.0
# s8t398 (USER two BoB rounds 14:15-14:48: FACTS [V logs/bf42brain_*_r1/_r2]: 2158 / 1786 OBJINTRUDER lines, 2002 / 3371 hunts ended 'nopath'
# at 0.0 s and were re-sent every 2 s; t1 (Axis) 'hunted' Allied soldiers at the Allied base / Clacton / Felixstowe and BF109s strafed them
# instead of bombing ('AIRINTRUDER bot29 BF109 strafes intruder 28 on our ground at (509,1370)'): the Spitfire spawners make planes for both
# teams, so parked Spitfires were Axis 'ground'). RULES [D]: a team's ground = its own targets + the control points it owns (no parked planes);
# a hunter gets the hunt only with a walk path to the intruder (self.path_fn, the 2D nav A*), else that pair waits INTR_NOPATH_S; a pair
# already sent is not re-logged within INTR_RELOG_S.
INTR_NOPATH_S, INTR_RELOG_S = 30.0, 30.0
try:   # s8t408: the import first (the flag was read before 'switches' was imported -> NameError -> always on)
    from . import switches as _swr; INTRUDER_ON = _swr.flag("intruder", True)
except Exception: INTRUDER_ON = True
# s8t408 TOWERFIRST (BoB 20:20-20:53 on s8t407, two rounds: towers fell (1, then 3) but the Factory never did (min 617 / 949 hp) and cost the most -
# deaths within 500 m: Bf109 26 at the Factory (towers 16-27 each), Ju88 15 (towers 4-8); 'OBJPLAN t1 ... plan: factory' opened round 1 and
# 'OBJREPLAN t1 4 planes lost on the run at Factory for little damage' 2 min later; 'focus on Factory (being repaired, hp 820)' - the Factory
# stands by the Allied base, so it is nearly always 'being repaired'. It has 1000 hp and a field-AA ring; a tower 600 hp and one gun.)
# RULE [D]: while any other target stands, the Factory is no bomb pick (focus, plan, repair priority, rotation) unless it is below
# TOWERFIRST_FAC_F of its hp. Switch towerfirst.
TOWERFIRST_FAC_F = 0.5
try: TOWERFIRST_ON = _swr.flag("towerfirst", True)
except Exception: TOWERFIRST_ON = True
try:
    from . import switches as _swr; REPLAN_ON = _swr.flag("replan", True)
except Exception: REPLAN_ON = True
DIVERT_R, DIVERT_N, REPAIR_PRIO_S = 100.0, 2, 30.0   # s8t389c USER 2026-12-10: diversion radius 100 m (s8t389b 80, s8t389 700)
try:
    from . import switches as _swp
    BOMBPLAN_ON = _swp.flag("bombplan", True)
except Exception: BOMBPLAN_ON = True
GONE_S = 6.0            # [D] a target with no object in its sphere this long after it had one = destroyed
GONE_POLL_S = 15.0      # [D] a destroyed target is still queried this often (respawned -> played again)
DEMO_STAND_M = 8.0      # [D] s8t374: demo throw stand-off with no learned spot / entry point (the human threw from 8.8 m at Clacton's door)

try:
    from . import switches as _sw
    OBJMODE_ON = _sw.flag("objmode", True)
except Exception: OBJMODE_ON = True
try: OBJGUN_ON = _sw.flag("objgun", True)
except Exception: OBJGUN_ON = True


def _con_entries(files):
    """{lower archive path: text} of every .con entry (base first, patches after; 'beginrem' ... 'endrem' blocks emptied)"""
    import sys
    tools = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
    if tools not in sys.path: sys.path.insert(0, tools)
    import rfa, lzo
    out = {}
    for f in files:
        try: data = open(f, "rb").read()
        except OSError: continue
        for e in rfa.entries(data):
            n = e[0].replace("\\", "/").lower()
            if not n.endswith(".con"): continue
            raw = lzo.read(data, e) if e[1] != e[2] else data[e[3]:e[3] + e[2]]
            lines, skip = [], False
            for line in raw.decode("latin1", "replace").splitlines():
                k = (line.split() or [""])[0].lower()
                if k == "beginrem": skip = True
                elif k == "endrem": skip = False
                elif not skip and k != "rem": lines.append(line)
            out[n] = "\n".join(lines)
    return out

def _mode_of(path):
    """'bf1942/levels/x/singleplayer/objectspawns.con' -> 'singleplayer' ('' for a file at the level's top)"""
    p = path.split("/")
    try: i = p.index("levels")
    except ValueError: return ""
    return p[i + 2] if len(p) > i + 3 else ""

def parse(ents, mode):
    """-> [target dict] (rule TARGETS) from {path: text}; mode = the running game mode (any case)"""
    mode = (mode or "").lower()
    goals = {}          # target name -> (attacker team, objective name)
    for path, txt in ents.items():
        cur = None
        for line in txt.splitlines():
            p = line.split()
            if len(p) < 2: continue
            k = p[0].lower()
            if k == "objecttemplate.create": cur = [p[2] if len(p) > 2 else None, None, None, None] if p[1].lower() == "destroytargetobjective" else None
            elif cur is not None and k == "objecttemplate.settargetname": cur[1] = p[1]; goals[p[1].lower()] = cur
            elif cur is not None and k == "objecttemplate.objectivename": cur[2] = p[1]
            elif cur is not None and k == "objecttemplate.setteam":
                try: cur[3] = int(p[1])
                except ValueError: pass
    if not goals: return []
    spawn_of = {}       # target name -> (spawner, (x, y, z), team) from 'Object.create S ... Object.setName T'
    creates = {}        # spawner (lower) -> [(mode, (x, y, z), team)]
    tpls = {}           # spawner (lower) -> {mode: {team: template}}
    defender = None
    for path, txt in ents.items():
        md = _mode_of(path); cur = None; ct = None
        for line in txt.splitlines():
            p = line.split()
            if not p: continue
            k = p[0].lower()
            if k == "objectivemanager.setdefender" and len(p) > 1:
                try: defender = int(p[1])
                except ValueError: pass
            elif k == "object.create" and len(p) > 1:
                cur = [p[1], None, None, md, 0.0]; creates.setdefault(p[1].lower(), []).append(cur)   # [spawner, (x, y, z), team, mode folder, yaw]
            elif k == "object.absoluteposition" and cur is not None and len(p) > 1:
                try: cur[1] = tuple(float(v) for v in p[1].split("/")[:3])
                except ValueError: pass
            elif k == "object.rotation" and cur is not None and len(p) > 1:   # s8t374: lowercase compare (fh-object-rotation-case)
                try: cur[4] = float(p[1].split("/")[0])
                except ValueError: pass
            elif k == "object.setteam" and cur is not None and len(p) > 1:
                try: cur[2] = int(p[1])
                except ValueError: pass
            elif k == "object.setname" and cur is not None and len(p) > 1 and p[1].lower() in goals: spawn_of[p[1].lower()] = cur
            elif k == "objecttemplate.create": ct = p[2].lower() if len(p) > 2 and p[1].lower() == "objectspawner" else None
            elif k == "objecttemplate.setobjecttemplate" and ct is not None and len(p) > 2:
                try: tpls.setdefault(ct, {}).setdefault(md, {})[int(p[1])] = p[2]
                except ValueError: pass
    out = []
    for tname, (gid, _t, oname, att) in goals.items():
        so = spawn_of.get(tname)
        if so is None: continue
        sp = so[0].lower()
        here_ = [c for c in creates.get(sp, []) if c[1] is not None and c[3] == mode]   # the running mode's own placement first
        if not here_: here_ = [so] if so[1] is not None else [c for c in creates.get(sp, []) if c[1] is not None]
        if not here_: continue
        c = here_[0]; team = c[2] if c[2] in (1, 2) else (so[2] if so[2] in (1, 2) else (defender if defender in (1, 2) else (3 - att if att in (1, 2) else 2)))
        tm = tpls.get(sp) or {}; tt = tm.get(mode) or next(iter(tm.values()), {})
        tpl = tt.get(team) or next(iter(tt.values()), None) or sp
        out.append(dict(name=oname or tname, target=tname, spawner=so[0], tpl=tpl, x=c[1][0], y=c[1][1], z=c[1][2], team=team, yaw=(c[4] if len(c) > 4 else 0.0)))
    return out

def load(here, info, log=print):
    """Maps/<key>/objectives.json (built from the level archives when missing / older / for another mode) -> [target dict]"""
    if not info: return []
    fp = os.path.join(here, "Maps", info["key"], "objectives.json"); mode = (info.get("mode") or "").lower()
    try:
        d = json.load(open(fp))
        if d.get("_ver") == OBJ_VER and d.get("mode") == mode: return d.get("targets") or []
    except (OSError, ValueError): pass
    try: tg = parse(_con_entries(info.get("archives") or []), mode)
    except Exception as e: log(f"OBJMODE targets not read from the level archives: {e!r}"); return []
    try:
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        json.dump({"_ver": OBJ_VER, "_source": "brainlib/objmode.py parse (s8t371) from the level archives", "mode": mode, "targets": tg}, open(fp, "w"), indent=1)
    except OSError as e: log(f"OBJMODE objectives.json not saved {e!r}")
    return tg


class ObjMode:
    """the running objective round: targets, their live state, the vehicle-table rows (rules in the module doc)"""
    def __init__(self, ctx, veh, targets, log=None):
        self.ctx, self.veh = ctx, veh
        self.T = [dict(t, key=f"obj:{t['name']}", root=None, hp=None, hpmax=None, seen=None, gone=False) for t in targets]
        self.carrier_rule = not self.T
        self.t_poll = 0.0; self.t_log = 0.0; self.nohp = None
        ctx.on("objs Ob", self._on)
        self.log = log or ctx.log

    # ---- live state ----
    def tick(self, now):
        try: self.intruder_tick(now)   # s8t396 INTRUDER
        except Exception as e_:
            self.ctx.inc("objmode_intruder_exc")
            if (self.ctx.stats.get("objmode_intruder_exc", 0) if hasattr(self.ctx, "stats") else 9) <= 3: self.log(f"OBJINTRUDER failed {e_!r}")
        if now - self.t_poll >= POLL_S and self.T:
            self.t_poll = now
            for k, T in enumerate(self.T):
                if T["gone"] and now - T.get("gpoll", -1e9) < GONE_POLL_S: continue   # review s8t371: a destroyed target is still looked for - a mode may respawn it
                if T["gone"]: T["gpoll"] = now
                self.ctx.send(f"objs Ob{k} {T['x']:.1f} {T['y']:.1f} {T['z']:.1f} {OBJ_R_M:.0f} 0 +{str(T['tpl']).lower()}")
        if now - self.t_log >= 60.0:
            self.t_log = now
            if self.T: self.log("OBJMODE " + " | ".join(f"{T['name']} t{T['team']} " + ("destroyed" if T["gone"] else f"hp {T['hp'] if T['hp'] is None else round(T['hp'])}/{T['hpmax']}") for T in self.T))
            else: self.log("OBJMODE carriers " + " | ".join(f"{v['name']} t{self._team(v)} hp {v.get('hp')}" for v in self.carriers()))

    def _on(self, data):
        lines = data.splitlines()
        if not lines: return
        h = lines[0].split()
        if len(h) < 2 or not h[1].startswith("Ob"): return
        try: k = int(h[1][2:])
        except ValueError: return
        if k >= len(self.T) or "err" in h: self.ctx.inc("objmode_objs_err"); return
        T = self.T[k]; now = time.time(); best = None; anyrow = False
        for line in lines[1:]:
            p = line.split()
            if len(p) < 7 or p[0] != "B": continue
            anyrow = True
            if "root" not in p: self.nohp = True; continue   # a DLL before v105w: no hp
            try:
                r = p[p.index("root") + 1]; i_ = p.index("hp")
                hp = None if p[i_ + 1] == "-" else float(p[i_ + 1]); hm = None if p[i_ + 2] == "-" else float(p[i_ + 2])
            except (ValueError, IndexError): continue
            if int(r, 16) == 0: continue
            if best is None or (hp is not None and best[1] is None): best = (r, hp, hm)
        if best is not None:
            self.nohp = False; T["root"] = best[0]; T["seen"] = now; T["key"] = best[0]
            if best[1] is not None:
                if T["hp"] is not None and best[1] > T["hp"] + 0.3 and T["hp"] > 0: T["rep_t"] = time.time()   # s8t389 BOMBPLAN (b): the enemy repairs it
                T["hp"], T["hpmax"] = best[1], (best[2] or T["hpmax"])   # review s8t371: 'hp - -' keeps the last known hp
            if T["gone"] and T["hp"] is not None and T["hp"] > 0 and best[1] is not None:
                T["gone"] = False; self.log(f"OBJMODE {T['name']} is back (respawned, hp {T['hp']:.0f})"); self.ctx.inc("objmode_respawned")
            if T["hp"] is not None and T["hp"] <= 0 and not T["gone"]: T["gone"] = True; self.log(f"OBJMODE {T['name']} destroyed (hp {T['hp']})"); self.ctx.inc("objmode_destroyed")
        elif T["seen"] is not None and now - T["seen"] > GONE_S and not T["gone"] and not anyrow:
            T["gone"] = True; T["hp"] = 0.0; self.log(f"OBJMODE {T['name']} destroyed (its object left the scene)"); self.ctx.inc("objmode_destroyed")

    @staticmethod
    def own_facts(row, old):
        """s8t430 OBJGUN (rule in the module doc): row = a target's row, old = the row of the same root it replaces - the vehicle's own, or the last
        target row (a tile reply without this vehicle) -> row with the vehicle's forward vector, gun_crew, gun_pcrew, gun_vt"""
        if not OBJGUN_ON or not old: return row
        ob_ = bool(old.get("objective"))
        if ob_ and "gun_vt" not in old: return row   # never had a vehicle row (no entry point: BoB's factory)
        if old.get("fx") is not None: row["fx"], row["fy"], row["fz"] = old["fx"], old.get("fy", 0.0), old["fz"]
        row["gun_crew"] = list(old.get("gun_crew" if ob_ else "crew") or [])
        row["gun_pcrew"] = list(old.get("gun_pcrew" if ob_ else "pcrew") or [])
        row["gun_vt"] = old.get("gun_vt" if ob_ else "vtype")
        return row

    def rows(self, now):
        """vehicle-table rows of the targets (rule: VTObjective; a destroyed one hp 0, so veh.alive() is False)"""
        out = {}
        for T in self.T:
            out[T["key"]] = dict(root=T["key"], name=T["tpl"], x=T["x"], y=T["y"], z=T["z"], fx=0.0, fy=0.0, fz=1.0, team=T["team"],
                                 hp=(0.0 if T["gone"] else T["hp"]), hpmax=T["hpmax"], crew=[], pcrew=[], speed=0.0, vx=0.0, vz=0.0, vy=0.0, t=now, ua=0,
                                 material=None, vtype="VTObjective", str_type=None, mobile=False, objective=True, stand_m=STAND_M, oname=T["name"])
        return out

    # ---- queries ----
    crew = None   # set by bf42brain (crew.own_team: an empty carrier's team from its spawner)
    map_key = None   # s8t374: set by bf42brain (LEVEL_INFO key) - Maps/<key>/demo_spots.json
    def _team(self, v):
        try:
            vt = self.veh.vteam(v)
            return vt if vt in (1, 2) or self.crew is None else self.crew.own_team(v)
        except Exception: return None
    def carriers(self):
        return [v for v in self.veh.v.values() if v.get("vtype") == "VTCarrier" and v.get("y") is not None]
    def frac(self, T):
        return (T["hp"] / T["hpmax"]) if T.get("hp") is not None and T.get("hpmax") else None
    def enemy_targets(self, t):
        """[(name, (x, y, z), root or key, dy, hp, frac)] of live targets team t must destroy"""
        out = []
        if self.T:
            for T in self.T:
                if T["gone"] or T["team"] == t: continue
                out.append((T["name"], (T["x"], T["y"] + AIM_DY, T["z"]), T["key"], AIM_DY, T["hp"], self.frac(T)))
        else:
            for v in self.carriers():
                vt = self._team(v)
                if vt in (1, 2) and vt != t and self.veh.alive(v):
                    out.append((v["name"], (v["x"], v["y"] + CARRIER_DY, v["z"]), v["root"], CARRIER_DY, v.get("hp"), self.veh.frac(v)))
        return out
    def own_targets(self, t):
        """[(name, x, z, frac or None, key)] of the live targets team t defends"""
        if self.T: return [(T["name"], T["x"], T["z"], self.frac(T), T["key"]) for T in self.T if not T["gone"] and T["team"] == t]
        return [(v["name"], v["x"], v["z"], self.veh.frac(v), v["root"]) for v in self.carriers() if self._team(v) == t and self.veh.alive(v)]
    def bomb_pick(self, t, x, z, salt=0):
        """air.bomb_target for team t at (x, z) -> (name, pt, root, dy, hp) or None: the nearest live enemy target, weighted by its remaining hp
        (a damaged one is nearer) plus a per-bot offset of up to SPREAD_M (salt = the bot index)"""
        best = None
        tg_ = self.enemy_targets(t)
        if TOWERFIRST_ON and tg_:   # s8t408 TOWERFIRST (rule at TOWERFIRST_ON)
            nf_ = [q for q in tg_ if "factory" not in str(q[0]).lower()]
            if nf_ and len(nf_) < len(tg_) and not any("factory" in str(q[0]).lower() and q[5] is not None and q[5] < TOWERFIRST_FAC_F for q in tg_): tg_ = nf_
        av_ = (getattr(self.ctx, "__dict__", {}) or {}).get("_bomb_avoid") or set()   # s8t382 ROTATE (rules in brainlib/air.py)
        if av_:
            k_ = [q for q in tg_ if q[0] not in av_ or (q[5] is not None and q[5] < ROTATE_FINISH)]
            if k_ and len(k_) < len(tg_): tg_ = k_; av_ = True
            else: av_ = False
        if FOCUS_ON and tg_:   # s8t380 FOCUS (rules at FOCUS_ON in brainlib/air.py OBJPRESS): one target per team until it falls
            import time as _t
            fc = self.__dict__.setdefault("_focus", {}); now_ = _t.time(); cur = fc.get(t)
            dmg = [q for q in tg_ if q[5] is not None and q[5] < FOCUS_DMG]
            if BOMBPLAN_ON and av_ is not True:   # s8t389 BOMBPLAN (rules at BOMBPLAN_ON)
                return self._plan_pick(t, x, z, salt, tg_, dmg, fc, now_)
            if av_ is True: pick = min(tg_, key=lambda q: math.hypot(q[1][0] - x, q[1][2] - z) * (0.5 + (q[5] if q[5] is not None else 1.0))); why = None   # s8t384: a rotating plane takes the nearest (damage-weighted)
            elif dmg: pick = min(dmg, key=lambda q: q[5]); why = "damaged"
            elif cur and now_ - cur[1] < FOCUS_KEEP_S and any(q[0] == cur[0] for q in tg_): pick = next(q for q in tg_ if q[0] == cur[0]); why = None
            else: pick = min(tg_, key=lambda q: math.hypot(q[1][0] - x, q[1][2] - z)); why = "nearest"
            if (not cur or cur[0] != pick[0]) and av_ is not True:   # s8t382: a plane's own rotation does not move the team's focus
                fc[t] = (pick[0], now_)
                if why and getattr(self.ctx, "log", None): self.ctx.log(f"OBJFOCUS t{t} bombers focus on {pick[0]} ({why}, hp {pick[4]})")
            name, pt, root, dy, hp, f = pick; return (name, pt, root, dy, hp)
        for k, (name, pt, root, dy, hp, f) in enumerate(tg_):
            d = math.hypot(pt[0] - x, pt[2] - z) * (0.5 + (f if f is not None else 1.0)) + ((salt * 7 + k * 13) % 11) / 10.0 * SPREAD_M
            if best is None or d < best[0]: best = (d, (name, pt, root, dy, hp))
        return best[1] if best else None
    def fighters_near(self, t, px, pz):
        """s8t389 -> number of airborne enemy (of team t) fighters within DIVERT_R of (px, pz)"""
        n = 0; veh = self.veh
        for v in (getattr(veh, "v", None) or {}).values():
            if v.get("vtype") != "VTFighter" or v.get("x") is None or (v.get("speed") or 0.0) < 15.0: continue
            try:
                if not veh.alive(v): continue
                vt = veh.vteam(v)
            except Exception: continue
            if vt in (1, 2) and vt != t and math.hypot(v["x"] - px, v["z"] - pz) <= DIVERT_R: n += 1
        return n
    def home_anchors(self, t):
        """s8t396 INTRUDER -> [(x, z)] of team t's ground: own objective targets, own control points, own parked planes"""
        out = [(q[1], q[2]) for q in self.own_targets(t)]
        cr = getattr(self, "crew", None)
        if cr is not None:
            try:
                own = cr.cps.owner if getattr(cr, "cps", None) is not None else {}
                # s8t398: a point with no live owner (BoB 'Allied_Base ... contested / not ours' for an Allied bot) -> the side in its name
                def side_(n_): l_ = n_.lower(); return 1 if 'axis' in l_ else 2 if ('allied' in l_ or 'allies' in l_) else None
                out += [(c[0], c[1]) for n, c in (cr.cp_list() or {}).items() if (own.get(n) if own.get(n) in (1, 2) else side_(n)) == t]
            except Exception: pass
        return out   # s8t398: no parked planes (BoB's Spitfire spawners make planes for both teams)
    def intruders(self, t, now):
        """s8t396 INTRUDER -> [(key, x, y, z, why)] enemy soldiers on team t's ground the team knows of (rules at INTR_EVERY_S)"""
        cr = getattr(self, "crew", None); pc = getattr(cr, "perc", None) if cr is not None else None
        if pc is None: return []
        anc = self.home_anchors(t)
        g_ = self.__dict__.setdefault("_intr_g", {})
        if g_.get(t) != anc: g_[t] = anc; self.log(f"OBJINTRUDER t{t} ground: {len(anc)} anchor(s) {[(round(a[0]), round(a[1])) for a in anc]} (radius {INTR_R:.0f} m)")
        if not anc: return []
        mem = pc.mem.get(t) or {}; af = getattr(self.ctx, "aa_fire", None) or {}
        guns = [(q[2], q[3]) for q in af.values() if q[1] == 3 - t and now - q[0] < INTR_MEM_S]
        own = [(o["x"], o["z"]) for e, o in pc._soldiers() if pc._team(e) == t and o.get("x") is not None]
        out = []
        for e, o in pc._soldiers():
            te = pc._team(e)
            if te not in (1, 2) or te == t or o.get("x") is None: continue
            if not any(math.hypot(o["x"] - ax, o["z"] - az) < INTR_R for ax, az in anc): continue
            m_ = mem.get(e)
            if m_ is not None and now - m_[3] < INTR_MEM_S: why = "known"
            elif any(math.hypot(o["x"] - gx, o["z"] - gz) < INTR_GUN_M for gx, gz in guns): why = "on a gun firing at our planes"
            elif any(math.hypot(o["x"] - sx, o["z"] - sz) < INTR_SEE_M for sx, sz in own): why = "seen near our men"
            else: continue
            out.append((e, o["x"], o.get("y") or 0.0, o["z"], why))
        return out
    def intruder_target(self, t, x, z):
        """s8t396 INTRUDER -> strafe target (name, key, 'soldier', (x, y, z)) of the nearest intruder on team t's ground, else None"""
        L_ = (self.__dict__.get("_intr") or {}).get(t) or []
        if not L_: return None
        q = min(L_, key=lambda q: math.hypot(q[1] - x, q[3] - z))
        return (f"intruder {q[0]}", q[0], "soldier", (q[1], q[2], q[3]))
    def intruder_tick(self, now):
        """s8t396 INTRUDER: find each team's intruders and send hunters"""
        if not INTRUDER_ON or now - self.__dict__.get("_intr_t", -1e9) < INTR_EVERY_S: return
        self._intr_t = now; cr = getattr(self, "crew", None); pc = getattr(cr, "perc", None) if cr is not None else None
        if pc is None: return
        I_ = self.__dict__.setdefault("_intr", {}); plan = self.ctx.plan; bots = self.ctx.bots
        for t in (1, 2):
            L_ = I_[t] = self.intruders(t, now)
            for q in L_:
                e = q[0]; n_ = sum(1 for p in plan.values() if p and p.get("state") == "HUNT" and p.get("tk") == e)
                if n_ >= INTR_N: continue
                cand = []
                for i, b in bots.items():
                    if b.get("kind") != 2 or b.get("veh") not in (None, "0x00000000", "0") or pc._team(i) != t or b.get("x") is None: continue
                    if (plan.get(i) or {}).get("state") not in (None, "HOLD", "OBJ", "OBJHOLD", "WINHOLD", "MOVE"): continue
                    d = math.hypot(b["x"] - q[1], b["z"] - q[3])
                    if d <= INTR_HUNT_M: cand.append((d, i))
                C_ = self.__dict__.setdefault("_intr_cool", {}); S_ = self.__dict__.setdefault("_intr_sent", {}); pf_ = getattr(self, "path_fn", None); k_ = 0
                for d, i in sorted(cand):
                    if k_ >= INTR_N - n_: break
                    if now < C_.get((i, e), -1e9): continue
                    p_ = None
                    if pf_ is not None:
                        try: p_ = pf_(bots[i]["x"], bots[i]["z"], q[1], q[3])
                        except Exception: p_ = None
                        if not p_: C_[(i, e)] = now + INTR_NOPATH_S; self.ctx.inc("objmode_intruder_nopath"); continue
                    k_ += 1
                    plan[i] = dict(state="HUNT", target=None, t0=now, why=f"intruder {e}", tk=e, goal=(q[1], q[3]), path=(list(p_) if p_ else None), tmax=INTR_HUNT_S)
                    self.ctx.inc("objmode_intruder_hunt")
                    if now - S_.get((i, e), -1e9) >= INTR_RELOG_S: S_[(i, e)] = now; self.log(f"OBJINTRUDER t{t} bot{i} hunts intruder {e} at ({q[1]:.0f},{q[3]:.0f}) {d:.0f} m away ({q[4]})")
    def note_loss(self, t, name):
        """s8t394 REPLAN: a plane of team t died on its run-in at target name"""
        import time as _t
        T = self._tgt(name)
        if T is None: return
        self.__dict__.setdefault("_losses", {}).setdefault(t, []).append((_t.time(), name, self.frac(T)))
    def _plan_pick(self, t, x, z, salt, tg_, dmg, fc, now_):
        """s8t389 BOMBPLAN (rules at BOMBPLAN_ON) -> (name, pt, root, dy, hp) for a bomber of team t at (x, z)"""
        import random as _r
        pl = self.__dict__.setdefault("_plan", {})
        if t not in pl:
            pl[t] = dict(kind=_r.choice(PLAN_KINDS), ref=(x, z))
            self.ctx.inc("objmode_plan_" + pl[t]["kind"]); self.log(f"OBJPLAN t{t} bombers' plan this round: {pl[t]['kind']} (from ({x:.0f},{z:.0f}))")
        P = pl[t]; rx, rz = P["ref"]; cur = fc.get(t)
        if REPLAN_ON:   # s8t394 REPLAN (rules at REPLAN_N)
            bad = P.setdefault("bad", {}); ls_ = self.__dict__.setdefault("_losses", {}).setdefault(t, [])
            ls_[:] = [q for q in ls_ if now_ - q[0] < REPLAN_S]
            if cur:
                L_ = [q for q in ls_ if q[1] == cur[0]]; T_ = self._tgt(cur[0])
                if len(L_) >= REPLAN_N and T_ is not None and (L_[0][2] if L_[0][2] is not None else 1.0) - (self.frac(T_) if self.frac(T_) is not None else 1.0) < REPLAN_DMG:
                    import random as _r2
                    bad[cur[0]] = now_; old_ = P["kind"]; P["kind"] = _r2.choice([k for k in PLAN_KINDS if k != old_]); fc.pop(t, None); cur = None
                    ls_[:] = [q for q in ls_ if q[1] != L_[0][1]]; self.ctx.inc("objmode_replan")
                    self.log(f"OBJREPLAN t{t} {len(L_)} planes lost on the run at {L_[0][1]} for little damage - avoiding it {REPLAN_AVOID_S:.0f} s, plan {old_} -> {P['kind']}")
            ok_ = [q for q in tg_ if now_ - bad.get(q[0], -1e9) > REPLAN_AVOID_S]
            if ok_ and len(ok_) < len(tg_): tg_ = ok_; dmg = [q for q in dmg if q in ok_]
        dref = lambda q: math.hypot(q[1][0] - rx, q[1][2] - rz)
        rep_ = [q for q in tg_ if q[5] is not None and q[5] < FOCUS_DMG and now_ - (self._tgt(q[0]) or {}).get("rep_t", -1e9) < REPAIR_PRIO_S]
        if rep_: pick = min(rep_, key=lambda q: q[5]); why = "being repaired"
        elif cur and any(q[0] == cur[0] for q in tg_): pick = next(q for q in tg_ if q[0] == cur[0]); why = None
        elif dmg: pick = min(dmg, key=lambda q: q[5]); why = "damaged"
        else:
            k = P["kind"]
            if k == "farthest": pick = max([q for q in tg_ if "factory" not in q[0].lower()] or tg_, key=dref)   # the farthest radar station / non-factory target
            elif k == "factory":   # s8t430: of several factories (FH Bombing the Reich: all four) one drawn per round, not always the first in the file
                fa_ = [q for q in tg_ if "factory" in q[0].lower()]
                pick = fa_[int(P.setdefault("draw", _r.random()) * len(fa_))] if fa_ else min(tg_, key=dref)
            elif k == "quiet": pick = min(tg_, key=lambda q: (self.fighters_near(t, q[1][0], q[1][2]), dref(q)))
            else: pick = min(tg_, key=dref)
            why = "plan " + k
        if not cur or cur[0] != pick[0]:
            fc[t] = (pick[0], now_)
            if why: self.log(f"OBJFOCUS t{t} bombers focus on {pick[0]} ({why}, hp {pick[4]})")
        n_ = self.fighters_near(t, pick[1][0], pick[1][2]) if len(tg_) > 1 else 0
        if n_ >= DIVERT_N and int(salt or 0) % (2 if n_ >= 2 * DIVERT_N else 3) == 0:   # (c) DIVERSION
            alt = min((q for q in tg_ if q[0] != pick[0]), key=lambda q: (self.fighters_near(t, q[1][0], q[1][2]), math.hypot(q[1][0] - x, q[1][2] - z)))
            na_ = self.fighters_near(t, alt[1][0], alt[1][2])
            if na_ < n_:
                self.ctx.inc("objmode_divert"); self.log(f"OBJDIVERT t{t} bot{salt}: {n_} enemy fighters over {pick[0]} -> diverted to {alt[0]} ({na_} there)")
                pick = alt
        name, pt, root, dy, hp, f = pick; return (name, pt, root, dy, hp)
    def _tgt(self, name):
        for T in self.T:
            if T["name"] == name: return T
        return None
    def cap_centre(self, t, foes=()):
        """air.cap for team t -> (x, z) of the own target to patrol over: the one nearest a known enemy plane, else the most damaged; a team
        with no target of its own: over the enemy target most worth bombing; None = no target at all"""
        own = self.own_targets(t)
        if not own:   # the attacker's fighters sweep over the enemy target most worth bombing (escort: the defenders' fighters meet them there)
            en = self.enemy_targets(t)
            if not en: return None
            e = min(en, key=lambda q: (q[5] if q[5] is not None else 1.0))
            return (e[1][0], e[1][2])
        if foes:
            return min(((math.hypot(o[1] - fx, o[2] - fz), (o[1], o[2])) for o in own for fx, fz in foes), key=lambda q: q[0])[1]
        o = min(own, key=lambda o: (o[3] if o[3] is not None else 1.0))
        return (o[1], o[2])
    def target_of(self, key):
        """s8t374 -> the target dict whose vehicle-table key / root is key, or None"""
        for T in self.T:
            if T["key"] == key or T.get("root") == key or "obj:" + T["name"] == key: return T   # review s8t374 [7]: the key turns into the DLL root after its first reply
        return None
    def demo_spot(self, T, fx, fz):
        """s8t374 OBJDEMO (rule at engineer.OBJDEMO_ON) -> ((x, z) the thrower stands on, how) for target T: the human throw spot of its template
        (Maps/<key>/demo_spots.json from tools/replaydemo.py: a human's explosive pack that took hp off a target of this template / family, in the
        target's own frame, rotated by its spawner's yaw), else the template's entry point (vehicles json), else DEMO_STAND_M from its origin on the
        side of (fx, fz)"""
        ds = self.__dict__.get("_ds")
        if ds is None:
            ds = {}
            try:
                here = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); key = self.map_key
                if key: ds = (json.load(open(os.path.join(here, "Maps", key, "demo_spots.json"))) or {}).get("spots") or {}
            except (OSError, ValueError): ds = {}
            self._ds = ds
        tl = str(T.get("tpl") or "").lower(); fam = tl.split("_")[-1]
        e = ds.get(tl) or ds.get("family:" + fam)
        a = math.radians(T.get("yaw") or 0.0)
        def w_(lx, lz): return (T["x"] + lx * math.cos(a) + lz * math.sin(a), T["z"] - lx * math.sin(a) + lz * math.cos(a))
        if e and e.get("off"): return w_(e["off"][0], e["off"][1]), f"human throw spot ({e.get('n', 1)} hit(s))"
        try:
            vd = ((getattr(self.veh, "data", None) or {}).get("vehicles") or {}).get(tl) or {}
            ep = [q.get("pos") for q in (vd.get("entry_pts") or []) if q.get("pos")]
            if ep: return w_(ep[0][0], ep[0][2]), "its entry point"
        except Exception: pass
        d = math.hypot(fx - T["x"], fz - T["z"]) or 1.0
        return (T["x"] + (fx - T["x"]) / d * DEMO_STAND_M, T["z"] + (fz - T["z"]) / d * DEMO_STAND_M), "its near side"
    def repair_need(self, t):
        """-> [(frac, name, x, z, key)] of own targets below REPAIR_JOB_FRAC, most damaged first"""
        return sorted((o[3], o[0], o[1], o[2], o[4]) for o in self.own_targets(t) if o[3] is not None and o[3] < REPAIR_JOB_FRAC)
