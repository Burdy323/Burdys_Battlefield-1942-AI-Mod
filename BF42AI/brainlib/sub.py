"""v59z60 SUBMARINES (USER 2026-11-10: subs added to the co-op versions of Midway / Guadalcanal 'so we can test AI using submarines';
'A - Brain only: add subs to the spawn chooser as a driver job. A bot spawns at its team's sub and presses E to get in ... lets do that and a
sub controller').
FACTS [V game files, Objects.rfa of the base game, read by this module at start for the running mod]:
  - a sub's spawn point belongs to the vehicle, not the map: Gato > lodGato > GatoComplex > GatoDriverSoldierSpawn (SpawnPoint, setGroup 79),
    Sub7C ... Sub7CDriverSoldierSpawn (setGroup 78); Conquest adds nothing; Midway's co-op SoldierSpawnTemplates re-declares both with the same
    groups. The DLL (v103o) forces setAIEnterOnSpawn 0 on every SpawnPoint -> a bot spawned there stands on the deck and must press E.
  - one seat (driver) with TorpedTubBundle: fire slot 8 (LMB = 'ctl' fire), velocity 25, magSize 2, reloadTime 10, roundOfFire 2 [vehicles json];
    Projectile Torpedo timeToLive 20 s, radius 30, floats (Torpedo_Floater) [Objects.rfa].
  - controls [vehicles json phys]: throttle slot 3 ('ctl' thr), rudder wings slot 0 ('ctlx 0'), dive planes slot 1 ('ctlx 1', DLL v103zi
    sets the mask bit for slots 1 / 2) - the dive-plane SIGN is not known [U]: learned here (dive check) and kept in learned_calib.json
    (crew.cal key '<tpl>|dive+').
  - submarineData <oxygenUsage> <oxygenFill> <oxygenDamage> <periscopeMinDepth> <periscopeMaxDepth> <maxDepth> <maxDepthDamage> = Sub7C
    0.009 0.03 1.0 10 12.5 40 5, Gato 0.009 0.03 1.0 10 19.5 40 5. WHAT the depths are measured from is NOT known [U]: this module uses water level - root height (V rows 'y')
    and logs it every 3 s (SUB lines) so a test shows the real numbers.
  - destroyers carry DepthChargeLauncher (Objects.rfa) - the danger for a sub.
DESIGN [D]: crew role 'submarine' (crew.ROLE_BY_VTYPE); the ship driver (naval.drive: sea routes, ground guard, rudder sign check, ship
avoidance) steers the sub with the mission below; this module adds depth control, the torpedo aim and the shots (naval.drive -> post()).
Mission: an enemy destroyer within EVADE_M -> run away deep; health < HOME_FRAC -> back to the own fleet surfaced; a known enemy ship (carrier
first, then battleship) -> close to ATTACK_FRAC x torpedo reach, then turn the bow onto the intercept heading and fire the two tubes;
nothing known -> patrol toward the enemy fleet's spawn at periscope depth."""
import math, os, sys, time
from .core import occupied   # s8t347 (DLL v105s pcrew)
from .naval import STEER_FULL_DEG, LEAD_S, wrap, hd_of
from .core import person_row   # s8t347

DIVE_KEY = "dive+"
SUB_COST = -3.0              # [D] spawnsel: an empty own sub is crewed first (= an empty own tank, spawnsel VEH_COST)
SUB_BOARD_M = 15.0           # [D] crew.want_board: a sub is boarded only from its own deck / right beside it (a spawn job brings the bot there)
SUB_USE_M = 4.0              # [D] press E this close (3D) to the nearest entry point (the DLL's targeted seat search takes 5 m [V bf42ai.c 'use'])
SUB_DECK_IN_M = 1.0          # [D] board walk target: this far inside the hull side, level with the entry (the entries sit at the hull edge [V data])
REACH_FRAC = 0.8             # [D] torpedo reach = this x timeToLive x launch velocity (the torpedo's own engine speed is not known [U])
ATTACK_FRAC = 0.75           # [D] stand-off from the target = this x the reach
RMIN_M = 80.0                # [D] no shot closer (torpedo blast radius 30 m [V])
FIRE_TOL_DEG = 4.0           # [D] bow within this of the intercept heading
LANE_FRIEND_M = 45.0         # [D] an own ship this close to the torpedo track -> hold fire
EVADE_M = 350.0              # [D] an enemy destroyer this close -> dive deep and run
DEEP_M, DEEP_MAX_S = 25.0, 45.0   # [D] deep-run depth (capped by maxDepth - 8 and the sea floor) / longest deep run (oxygen 0.009/s [V], units [U])
HUNT_STANDOFF_M = 700.0      # [D] no target known: patrol on a circle this far around the enemy fleet's spawn
SHIP_SEE_M = 1200.0          # [D] = crew.SHIP_SEE_M: an enemy surface ship this close counts as seen (big ships, open sea, periscope)
HOME_FRAC = 0.35             # [D] health below this -> back to the own fleet, surfaced
DEPTH_P_M, DEPTH_D_S = 3.0, 1.5   # [D] depth controller: full planes at 3 m error; depth-rate damping
FLOOR_MARGIN_M = 4.0         # [D] water kept under the keel when submerged
DIVECHK_S, DIVECHK_MIN_M, DIVECHK_TRIES, DIVECHK_WAIT_S = 6.0, 1.0, 3, 30.0   # [D] dive-plane sign check: hold / depth change needed / tries / pause
DIVE_LEARN_S = 3.0           # [D] planes held this long before a depth rate counts for the sign
PITCH_EVERY_S = 0.5          # [D] slot-1 resend
LOG_S = 3.0
RESV_EVERY_S = 5.0           # [D] v59z61: 'spawnresv' refresh (the DLL drops an entry not refreshed for 60 s)
JOB_FRESH_S = 60.0           # [D] = spawnsel.JOB_S: a sub spawn job this young names the one bot allowed to spawn on that sub
SUBDATA_DEF = (0.009, 0.03, 1.0, 10.0, 12.5, 40.0, 5.0)   # base-game values [V], used only when the template has none
# v59z62 DEPTH REFERENCE [V s8t120, a player drove the Gato on Midway]: surfaced root depth 1.19 (Sub7C 0.94); maxDepth damage (5 hp/s = the
# 7th submarineData value) began between root depth 30.8 and 32.0 = the game measures depth about 8-9 m below the root (40 - ~31.4).
# Full planes: 1.1-1.2 m/s down / up at 8-11 m/s; neutral planes hold the depth (vy 0.00); 16 m/s surfaced, 8-9 m/s submerged at full
# throttle; the Gato went to root y -15 over Midway cells whose heightmap is at its bottom (sea depth = the water level) without touching.
SUB_DEPTH_OFS_M = 8.0        # [V lower bound of 8.0-9.2] game depth = root depth + this; the Sub7C offset is not measured [U] - same value
ESUB_SEE_M, ESUB_SONAR_M, ESUB_EVADE_M, ESUB_SURF_M = 900.0, 150.0, 600.0, 3.0   # [D] v59z62g enemy subs: sight (surfaced) / sonar / evade radius / 'surfaced' root depth
OVERHEAD_PAD_M, OVERHEAD_CLEAR_M = 15.0, 2.0   # [D] v59z62j: a ship this close (beyond its hull box) counts as overhead / top clearance under its keel
UNDER_S = 20.0               # [D] v59z62: a ship blocks the way and shallows block the turn -> run deep this long (naval passes under ships then)
WATCH_FIRST_S, WATCH_HOLD_S, WATCH_GAP_S, WATCH_MAX = 20.0, 3.0, 3.0, 6   # [D] v59z62c throttle-reader watch: start / hold / pause / runs
SAFE_MARGIN_M = 2.0          # [D] root depth kept under maxDepth - offset (Gato: 30 m, 0.8 m short of the first damage seen)
OPEN_SEA_EPS_M = 0.1         # [D] sea.bin depth >= water level - this = heightmap bottom = no floor met there [V Gato] -> limit = the safe depth


def parse_cons(blobs):
    """{template name (lower): dict(type, kids, group, ttl, proj, subdata, vtype)} from ObjectTemplate .con text (later text overrides)"""
    ot = {}; cur = None
    for b in blobs:
        for raw in b.decode("latin1").replace("\r", "").split("\n"):
            p = raw.strip().split()
            if not p: continue
            c = p[0].lower()
            if c == "objecttemplate.create" and len(p) >= 3:
                cur = ot[p[2].lower()] = dict(type=p[1].lower(), kids=[], group=None, ttl=None, proj=None, subdata=None, vtype=None)
            elif c == "objecttemplate.activesafe" and len(p) >= 3: cur = ot.get(p[2].lower())
            elif cur is None: continue
            elif c == "objecttemplate.addtemplate" and len(p) >= 2: cur["kids"].append(p[1].lower())
            elif c == "objecttemplate.setgroup" and len(p) >= 2:
                try: cur["group"] = int(float(p[1]))
                except ValueError: pass
            elif c == "objecttemplate.timetolive" and len(p) >= 2:   # 'CRD_NONE/20/0/0' or a plain number
                q = p[1].split("/")
                try: cur["ttl"] = float(q[1] if len(q) > 1 else q[0])
                except ValueError: pass
            elif c == "objecttemplate.projectiletemplate" and len(p) >= 2: cur["proj"] = p[1].lower()
            elif c == "objecttemplate.setvehicletype" and len(p) >= 2: cur["vtype"] = p[1]
            elif c == "objecttemplate.submarinedata" and len(p) >= 8:
                try: cur["subdata"] = tuple(float(x) for x in p[1:8])
                except ValueError: pass
    return ot


def load_templates(here, mod, level_archives=()):
    """-> (templates of the mod chain's objects*.rfa, {spawn point name: {level folder: group}} from the level's SoldierSpawnTemplates)"""
    sys.path.insert(0, os.path.join(here, "tools")); import gamefs
    chain = gamefs.mod_chain(os.path.dirname(os.path.abspath(here)), mod or "bf1942"); ents = {}
    for f in gamefs.object_archives(chain): ents.update(gamefs.read_some(f, lambda n: n.endswith(".con")))
    ot = parse_cons(ents.values()); lv = {}
    for f in level_archives or ():
        for n, b in gamefs.read_some(f, lambda n: n.endswith("soldierspawntemplates.con")).items():
            for k, t in parse_cons([b]).items():
                if t["type"] == "spawnpoint" and t["group"] is not None: lv.setdefault(k, {})[n.split("/")[-2]] = t["group"]
    return ot, lv


def sub_info(ot, lv, tpl, vdata=None):
    """facts of one sub template: spawn groups (vehicle tree + level re-declarations), submarineData, torpedo ttl / speed / magazine"""
    k = (tpl or "").lower(); grp = set(); seen = set()
    def walk(n, d):
        t = ot.get(n)
        if t is None or d > 10 or n in seen: return
        seen.add(n)
        if t["type"] == "spawnpoint":
            if t["group"] is not None: grp.add(t["group"])
            grp.update((lv.get(n) or {}).values())
        for c in t["kids"]: walk(c, d + 1)
    walk(k, 0)
    t = ot.get(k) or {}; sd = t.get("subdata") or SUBDATA_DEF
    w = ((((vdata or {}).get("seats") or [{}])[0].get("weapons")) or [{}])[0]
    fa = ot.get((w.get("name") or "").lower()) or {}; pj = ot.get(fa.get("proj") or "") or {}
    vel = float(w.get("velocity") or 25.0); ttl = pj.get("ttl") or 20.0
    safe = sd[5] - SUB_DEPTH_OFS_M - SAFE_MARGIN_M   # v59z62: root depths (depth_of) - the submarineData depths are game depths
    pband = (max(2.0, sd[3] - SUB_DEPTH_OFS_M), max(3.5, sd[4] - SUB_DEPTH_OFS_M))
    return dict(groups=sorted(grp), subdata=sd, peri=pband, maxd=sd[5], safe=safe, vel=vel, ttl=ttl, reach=REACH_FRAC * ttl * vel,
                mag=int(w.get("mag") or 2), reload=float(w.get("reload") or 10.0), rof=float(w.get("rof") or 2.0), proj=fa.get("proj"),
                src="data" if t.get("subdata") else "default")


class Sub:
    def __init__(self, ctx, naval, crew, here, level_info=None):
        self.ctx, self.nv, self.crew = ctx, naval, crew
        self.pitch = {}; self.info = {}; self.ot = {}; self.lv = {}; self.log_t = {}
        self.last_drv = {}   # v59z62j: (sub name, team) -> the bot that drove it last
        self.desig = {}; self.resv = {}; self.resv_t = -1e9   # v59z61: sub root -> designated next driver (living bot); group -> row sent
        self.watch = {"n": 0, "next": None, "busy": False, "lbl": "", "turn": "sub"}   # v59z62c: DR0 'watchrw' on input slot 3, sub driver vs a moving ship
        ctx.on("watchrep", self._wrep); ctx.on("watch ", self._wrep)
        li = level_info or {}
        try:
            t0 = time.perf_counter(); self.ot, self.lv = load_templates(here, li.get("mod"), li.get("archives") or ())
            subs = sorted(k for k, d in (crew.vdata or {}).items() if (d or {}).get("vtype") == "VTSubmarine")
            # v59z230 / s8t330 (FACT [V bf42brain.log 12-02 14:02:14, FH Iwo_Jima]: 'SUBDATA gato: spawn groups [79]' and its first-wave 'spawnresv 79 -3' -
            # no sub on that map, and 79 there is the LVTA4's driver spawn group): only subs placed on this map (naval.json ships_on_map) reserve groups
            onmap_ = {(s_.get("tpl") or "").lower() for s_ in ((getattr(naval, "nd", None) or {}).get("ships_on_map") or [])}
            for k in subs:
                inf = self.tinfo(k)
                ctx.log(f"SUBDATA {k}: spawn groups {inf['groups'] or 'NONE'} (level re-declarations {dict((n, g) for n, g in self.lv.items() if k in n) or 'none'}), "
                        f"submarineData {inf['subdata']} ({inf['src']}), torpedo {inf['proj']} ttl {inf['ttl']:.0f} s x {inf['vel']:.0f} m/s -> reach {inf['reach']:.0f} m, "
                        f"mag {inf['mag']} reload {inf['reload']:.0f} s")
                # v59z110 + DLL v104m (USER 2026-11-15: 'Anymore than a single bot shouldn't spawn on the submarines at the match start'. FACT
                # [V log 22:32:39-48]: seven Axis bots on the Sub7C in the first wave, two on the Gato - the first 'spawnresv' goes out with
                # the first sub tick, 5 s after the wave): reserved while the brain still loads, row -3 = the first AI to spawn there keeps it
                if k not in onmap_: ctx.inc("sub_resv_notonmap"); continue   # v59z230: not on this map - its group number may be another vehicle's here
                for g_ in inf["groups"] or []: ctx.send(f"spawnresv {g_} -3"); ctx.inc("sub_resv_first")
            ctx.log(f"SUB module ready: {len(self.ot)} templates read in {time.perf_counter() - t0:.2f} s, sub templates {subs}")
        except Exception as e:
            ctx.log(f"SUB data load failed {e!r} - sub spawn groups unknown (no sub spawn jobs), base-game depth / torpedo values")

    # ------------------------------------------------------------------ facts
    def is_sub(self, v): return bool(v) and v.get("vtype") == "VTSubmarine"
    def tinfo(self, tpl):
        k = (tpl or "").lower()
        if k not in self.info: self.info[k] = sub_info(self.ot, self.lv, k, self.crew.vdata.get(k) if self.crew.vdata else None)
        return self.info[k]
    def group_for(self, v, t, groups, relaxed=False):
        """the spawn group of sub v that team t may use now (DLL 'spawngroups' rows: team / usable), else None. v59z62j relaxed: team t's group even
        while 'not usable' (sim s8t129: spawnsel_sub_nogroup 8 - the group read 'not usable' while the just-killed driver still held the seat, so his
        spawn choice at death skipped his sub; the groups refresh only every few s)"""
        for g in self.tinfo(v.get("name")).get("groups") or ():
            gv = groups.get(g)
            if (gv and gv.get("team") == t and gv.get("ok")) or relaxed: return g   # relaxed: the group is missing / not usable while the seat is held
            # (sim FACT: 'SPAWNSEL groups' lists 78 / 79 only while the subs are empty - the list refreshes every 20 s)
        return None
    def free_near(self, i, b):
        """True if an own sub with nobody aboard lies within SUB_BOARD_M of bot i (its deck)"""
        t = self.crew.team(i)
        return any(self.is_sub(w) and not occupied(w) and self.nv.veh.alive(w) and self.crew.own_team(w) == t
                   and math.hypot(w["x"] - b["x"], w["z"] - b["z"]) < SUB_BOARD_M for w in self.nv.veh.v.values())
    def depth_of(self, v):
        y = v.get("y")
        return None if y is None else self.nv.water - y
    def board_point(self, v, b):
        """-> (deck point x, z next to the nearest entry, 3D distance bot -> that entry) for the board walk"""
        d = self.crew.data(v); ents = d.get("entry_pts") or [{"pos": [0.0, 0.0, 0.0]}]
        n = math.hypot(v["fx"], v["fz"]) or 1.0; fx, fz = v["fx"] / n, v["fz"] / n; rx, rz = fz, -fx   # right = (fz, -fx) (crew.entry_point)
        best = None
        for e in ents:
            lx, ly, lz = e["pos"][0], e["pos"][1], e["pos"][2]
            wx, wz = v["x"] + rx * lx + fx * lz, v["z"] + rz * lx + fz * lz; wy = (v.get("y") or 0.0) + ly
            dd = math.sqrt((wx - b["x"]) ** 2 + (wz - b["z"]) ** 2 + ((wy - b["y"]) ** 2 if b.get("y") is not None else 0.0))
            if best is None or dd < best[0]: best = (dd, lx, lz)
        ext = (self.nv.sd(v).get("extent") or {}).get("x") or [-3.0, 3.0]
        half = max(1.0, min(abs(ext[0]), abs(ext[1])) - SUB_DECK_IN_M)
        lx = max(-half, min(half, best[1])); lz = best[2]
        return (v["x"] + rx * lx + fx * lz, v["z"] + rz * lx + fz * lz), best[0]
    def lead(self, v, f, info):
        """-> (bow heading for a torpedo to meet ship f (its V-row velocity, constant), run time s)"""
        rx, rz = f["x"] - v["x"], f["z"] - v["z"]; vx, vz = f.get("vx", 0.0) or 0.0, f.get("vz", 0.0) or 0.0; V = info["vel"]
        a = vx * vx + vz * vz - V * V; bq = 2.0 * (rx * vx + rz * vz); c = rx * rx + rz * rz; tt = None
        if abs(a) < 1e-6: tt = -c / bq if bq < 0 else None
        else:
            disc = bq * bq - 4 * a * c
            if disc >= 0:
                r_ = sorted(((-bq - math.sqrt(disc)) / (2 * a), (-bq + math.sqrt(disc)) / (2 * a)))
                tt = next((q for q in r_ if q > 0), None)
        if tt is None: return hd_of(rx, rz), math.sqrt(c) / V
        return hd_of(rx + vx * tt, rz + vz * tt), tt
    def sea_min(self, x, z, hd, L):
        """smallest sea depth (sea.bin) along heading hd for L m from (x, z)"""
        s, c = math.sin(math.radians(hd)), math.cos(math.radians(hd)); m = self.nv.depth(x, z)
        for k in range(1, int(L / 12.0) + 1): m = min(m, self.nv.depth(x + s * 12.0 * k, z + c * 12.0 * k))
        return m
    def lane_ok(self, v, t, hd, d, now):
        """-> None if the torpedo track (bow heading hd, d m) is clear, else why not"""
        s, c = math.sin(math.radians(hd)), math.cos(math.radians(hd)); x, z = v["x"], v["z"]
        for k in range(1, int(d / 12.0) + 1):
            if self.nv.depth(x + s * 12.0 * k, z + c * 12.0 * k) < 1.0: return f"shallows / land at {12 * k} m"
        for o in self.nv.team_ships(t, now, False) + [w for w in self.nv.veh.v.values() if self.is_sub(w) and w["root"] != v["root"] and self.crew.own_team(w) == t]:
            ox, oz = o["x"] - x, o["z"] - z; along = ox * s + oz * c
            if 0.0 < along < d and abs(ox * c - oz * s) < LANE_FRIEND_M: return f"own {o.get('name')} in the track"
        return None

    # ------------------------------------------------------------------ mission (naval.mission, every 5 s)
    def mission(self, i, v, st, t, now):
        """-> (goal x, z or None, bow heading at the goal or None, why) - the naval driver steers there"""
        nv = self.nv; sb = st.setdefault("sub", {}); x, z = v["x"], v["z"]; info = self.tinfo(v.get("name"))
        kn = {f["root"] for f in nv.known_enemy_ships(t, now)}   # team reports + any enemy surface ship within SHIP_SEE_M (crew rule: big ships, open sea, periscope)
        foes = [f for f in nv.team_ships(t, now, True) if f["root"] in kn or math.hypot(f["x"] - x, f["z"] - z) < SHIP_SEE_M]; sb["tgt"] = None
        dd = [f for f in foes if nv.role(f) == "destroyer" and math.hypot(f["x"] - x, f["z"] - z) < EVADE_M]
        if dd:
            f = min(dd, key=lambda f_: math.hypot(f_["x"] - x, f_["z"] - z)); df = math.hypot(f["x"] - x, f["z"] - z) or 1.0
            if sb.get("mode") != "evade": sb["deep_t0"] = now
            sb["mode"] = "evade"
            return nv.clip(x + (x - f["x"]) / df * 600.0, z + (z - f["z"]) / df * 600.0), None, f"evade {f['name']} at {df:.0f} m"
        # v59z62g (USER s8t126: 'you see me sink an enemy sub. I think the sub should have dove out of my sight in that moment unless it was going to
        # engage me'; FACT [V s8t126 SUB / SUBHUMAN]: the Sub7C (hunt, 3-4 m deep, 12-13 m/s) headed straight at the player's SURFACED Gato (depth 1.07)
        # from ~120 m and was sunk - enemy subs were neither targets nor threats): an enemy sub surfaced within ESUB_SEE_M (or any within ESUB_SONAR_M)
        # -> torpedoes if it is surfaced, tubes ready and in reach (stalk to the stand-off when farther); otherwise within ESUB_EVADE_M -> run deep, away [D]
        es = []
        for w in self.nv.veh.v.values():
            if not self.is_sub(w) or w["root"] == v["root"] or not occupied(w) or not self.nv.veh.alive(w) or self.crew.own_team(w) in (t, None, 0): continue
            dw = math.hypot(w["x"] - x, w["z"] - z); dpw = self.depth_of(w); surf = dpw is not None and dpw < ESUB_SURF_M
            if dw < ESUB_SONAR_M or (surf and dw < ESUB_SEE_M): es.append((dw, surf, w))
        if es:
            dw, surf, w = min(es, key=lambda q: q[0])
            ready = sb.get("mag", info["mag"]) > 0 or now >= sb.get("reload_until", 0)
            if surf and ready:
                sb["tgt"] = w["root"]; sb["mode"] = "attack"; self.ctx.inc("sub_vs_sub_attack")
                if dw > info["reach"]:
                    so = info["reach"] * ATTACK_FRAC
                    return nv.clip(w["x"] + (x - w["x"]) / dw * so, w["z"] + (z - w["z"]) / dw * so), None, f"stalk enemy sub {w.get('name')} at {dw:.0f} m (surfaced)"
                return (x, z), self.lead(v, w, info)[0], f"attack enemy sub {w.get('name')} at {dw:.0f} m (surfaced)"
            if dw < ESUB_EVADE_M:
                if sb.get("mode") != "evade": sb["deep_t0"] = now
                sb["mode"] = "evade"; self.ctx.inc("sub_vs_sub_evade"); dw = dw or 1.0
                return nv.clip(x + (x - w["x"]) / dw * 600.0, z + (z - w["z"]) / dw * 600.0), None, f"evade enemy sub {w.get('name')} at {dw:.0f} m ({'surfaced, tubes empty' if surf else 'submerged'})"
        own = [s for s in nv.team_ships(t, now, False) if nv.role(s) == "carrier"]
        en_tpls = [s["tpl"] for s in nv.nd.get("ships_on_map") or [] if s.get("team") not in (t, None)]
        fr = self.crew.veh.frac(v)
        if fr is not None and fr < HOME_FRAC:
            sb["mode"] = "home"
            home = (own[0]["x"], own[0]["z"]) if own else nv.spawn_pos(t, [s["tpl"] for s in nv.nd.get("ships_on_map") or [] if s.get("team") == t]) or (x, z)
            return home, None, f"damaged ({fr:.2f}) - back to the own fleet"
        if foes:
            prio = {"carrier": -400.0, "battleship": -200.0}
            f = min(foes, key=lambda f_: math.hypot(f_["x"] - x, f_["z"] - z) + prio.get(nv.role(f_), 0.0)); df = math.hypot(f["x"] - x, f["z"] - z) or 1.0
            sb["tgt"] = f["root"]; sb["mode"] = "attack"
            if df > info["reach"]:
                so = info["reach"] * ATTACK_FRAC if nv.role(f) != "destroyer" else 0.5 * (EVADE_M + info["reach"])   # [D] sim: a destroyer target at 300 m flipped attack / evade (EVADE_M 350)
                return nv.clip(f["x"] + (x - f["x"]) / df * so, f["z"] + (z - f["z"]) / df * so), None, f"stalk {f['name']} at {df:.0f} m"
            return (x, z), self.lead(v, f, info)[0], f"attack {f['name']} at {df:.0f} m"
        sb["mode"] = "hunt"
        en = nv.spawn_pos(3 - t, en_tpls)
        if en:   # [D] patrol points on a circle of HUNT_STANDOFF_M around the enemy fleet's spawn, the next one 40 deg on when reached
            de = math.hypot(en[0] - x, en[1] - z) or 1.0
            if sb.get("pa") is None: sb["pa"] = math.degrees(math.atan2(x - en[0], z - en[1]))
            gp = nv.clip(en[0] + math.sin(math.radians(sb["pa"])) * HUNT_STANDOFF_M, en[1] + math.cos(math.radians(sb["pa"])) * HUNT_STANDOFF_M)
            if math.hypot(gp[0] - x, gp[1] - z) < 120.0: sb["pa"] += 40.0 * (1 if i % 2 else -1); ctx_ = self.ctx; ctx_.inc("sub_patrol_next")
            return gp, None, f"hunt: patrol {HUNT_STANDOFF_M:.0f} m around the enemy fleet's spawn ({de:.0f} m away)"
        return (x, z), None, "hold (no enemy fleet known)"

    # ------------------------------------------------------------------ every tick (naval.drive, after the ship rules)
    def post(self, i, b, v, s, st, steer, thr, why, now):
        """depth planes, torpedo aim and shots -> (steer, thr, why)"""
        ctx = self.ctx; nv = self.nv; crew = self.crew; sb = st.setdefault("sub", {}); info = self.tinfo(v.get("name"))
        t = crew.team(i); x, z = v["x"], v["z"]; hull = b.get("hd", hd_of(v["fx"], v["fz"])); dm = self.depth_of(v)
        name = (v.get("name") or "").lower(); ctx.inc("sub_drive")
        # depth rate from the vehicle rows (y every 0.5 s)
        if dm is not None and v.get("t") is not None:
            ly = sb.get("ly")
            if ly is None or v["t"] - ly[0] >= 0.4:
                if ly is not None: sb["drate"] = 0.6 * sb.get("drate", 0.0) + 0.4 * (dm - ly[1]) / max(1e-3, v["t"] - ly[0])
                sb["ly"] = (v["t"], dm)
        drate = sb.get("drate", 0.0)
        guard = st.get("gg_t") == now or now < st.get("back_until", 0) or why.startswith("rudder check")
        # ---- torpedo attack: bow on the intercept heading, two tubes then the reload
        tgt = nv.veh.v.get(sb.get("tgt")) if sb.get("mode") == "attack" and sb.get("tgt") else None
        if tgt is not None and nv.veh.alive(tgt) and not guard:
            hI, tt = self.lead(v, tgt, info); d = math.hypot(tgt["x"] - x, tgt["z"] - z)
            if d <= info["reach"] * 1.05:
                e = wrap(hI - hull); vf = st.get("vf", 0.0)
                steer = max(-1.0, min(1.0, (e - st.get("rate", 0.0) * LEAD_S) / STEER_FULL_DEG)) * crew._sign(v, 1)
                thr = 1.0 if vf < 3.0 else 0.0   # [D] slow way on: the rudder needs it (ships turn only while moving [V CAL])
                why = f"aim {tgt.get('name')} {d:.0f} m err {e:+.0f}"; ctx.inc("sub_aim")
                if sb.get("mag") is None: sb["mag"] = info["mag"]
                if sb["mag"] <= 0 and now >= sb.get("reload_until", 0): sb["mag"] = info["mag"]
                ready = sb["mag"] > 0 and now - sb.get("shot_t", -1e9) >= 1.0 / max(0.1, info["rof"]) + 0.1
                deep_ok = dm is None or dm <= info["peri"][1] + 1.0
                if ready and abs(e) < FIRE_TOL_DEG and RMIN_M <= d <= info["reach"] and deep_ok:
                    no = self.lane_ok(v, t, hull, min(d, info["reach"]), now)
                    if no is None:
                        s["fire"] = 1; sb["mag"] -= 1; sb["shot_t"] = now; ctx.inc("sub_fire")
                        if sb["mag"] <= 0: sb["reload_until"] = now + info["reload"]
                        ctx.log(f"SUBFIRE bot{i} {v.get('name')} t{t} -> {tgt.get('name')} at {d:.0f} m, bow {hull:.0f} intercept {hI:.0f} (run {tt:.1f} s), "
                                f"depth {dm if dm is None else round(dm, 1)}, target speed {math.hypot(tgt.get('vx', 0.0) or 0.0, tgt.get('vz', 0.0) or 0.0):.1f} m/s, tubes left {sb['mag']}")
                    elif now - sb.get("nolane_t", -1e9) > 5.0: sb["nolane_t"] = now; ctx.inc("sub_hold_lane"); ctx.log(f"SUBHOLD bot{i} {v.get('name')}: no shot at {tgt.get('name')} - {no}")
        # ---- depth target
        mode = sb.get("mode"); peri = info["peri"]; keel = abs(nv.sd(v).get("keel_y") or 5.5)
        tgt_d = None   # None = surface
        safe = info.get("safe", info["maxd"] - SUB_DEPTH_OFS_M - SAFE_MARGIN_M)
        if mode == "evade" and now - sb.get("deep_t0", now) < DEEP_MAX_S: tgt_d = min(DEEP_M, safe - 3.0)
        elif mode in ("attack", "hunt", "evade"): tgt_d = peri[1] - 1.0   # v59z62: periscope depth (root), the shallow end of the band is the surface
        if "blocked by shallows" in why and mode in ("attack", "hunt", "evade"): sb["under_t"] = now; ctx.inc("sub_go_under")   # v59z62 (sim: the Gato crawled 1 m/s
        if now - sb.get("under_t", -1e9) < UNDER_S and tgt_d is not None: tgt_d = max(tgt_d, safe - 2.0); why += " | deep: under a ship"   # behind a Fletcher for 3 min) -> deep, naval passes under
        sea = self.sea_min(x, z, hull, st.get("spd", 0.0) * 10.0 + 60.0)
        lim = safe if sea >= nv.water - OPEN_SEA_EPS_M else min(safe, sea - keel - FLOOR_MARGIN_M)   # v59z62: heightmap bottom = no floor [V]
        if tgt_d is not None and tgt_d > lim: tgt_d = lim if lim >= peri[0] else None
        # v59z62j (s8t128 FACT [V SUB bot6]: the Gato passed under its own Enterprise at 24 m, then rose toward 10.5 m and wedged its tower under the
        # carrier's hull: depth 15.6, planes full rise, spd 0.0-0.4 for 2 min): a ship's hull above (its footprint + OVERHEAD_PAD_M) -> stay deep enough
        # that the sub's top clears its keel by OVERHEAD_CLEAR_M, never above it (the 'surface' target included) [D]
        top_ = ((nv.sd(v).get("extent") or {}).get("y") or [0.0, 10.5])[1]
        for o in nv.ships_now():
            if o["root"] == v["root"] or self.is_sub(o): continue
            on_ = math.hypot(o.get("fx") or 0.0, o.get("fz") or 0.0) or 1.0; ofx, ofz = (o.get("fx") or 0.0) / on_, (o.get("fz") or 1.0) / on_
            ex_ = nv.sd(o).get("extent") or {"x": [-10, 10], "z": [-60, 60]}; rx_, rz_ = x - o["x"], z - o["z"]
            al_, lt_ = rx_ * ofx + rz_ * ofz, rx_ * ofz - rz_ * ofx
            if ex_["z"][0] - OVERHEAD_PAD_M <= al_ <= ex_["z"][1] + OVERHEAD_PAD_M and abs(lt_) <= max(abs(ex_["x"][0]), abs(ex_["x"][1])) + OVERHEAD_PAD_M:
                need_ = -(nv.sd(o).get("keel_y") or -8.0) + top_ + OVERHEAD_CLEAR_M   # root depth with the top OVERHEAD_CLEAR_M under its keel (ship floats at the water line)
                if tgt_d is None or tgt_d < need_: tgt_d = min(need_, safe); why += f" | under {o.get('name')}: hold {tgt_d:.0f} m"; ctx.inc("sub_overhead_hold")
        if dm is not None and (dm > safe or dm > lim + 2.0): tgt_d = None; ctx.inc("sub_floor_guard")
        # ---- dive-plane sign: check / learn
        c_ = crew.cal.get((name, DIVE_KEY)); sign = c_[0] if c_ and c_[1] >= 1 else None
        raw = 0.0; dck = sb.get("dchk")
        if sign is None and dm is not None:
            if dck is None and now >= sb.get("dchk_next", 0) and sb.get("dchk_n", 0) < DIVECHK_TRIES and st.get("spd", 0.0) > 2.0 and lim > dm + 3.0 * DIVECHK_MIN_M and mode != "evade":   # room to dive a few m
                dck = sb["dchk"] = dict(ph=1, raw=1.0, t0=now, d0=dm); sb["dchk_n"] = sb.get("dchk_n", 0) + 1; ctx.inc("sub_divechk")
                ctx.log(f"SUBDIVECHK {v.get('name')} bot{i}: try {sb['dchk_n']} - dive planes raw +1 for {DIVECHK_S:.0f} s at depth {dm:.1f}")
            if dck is not None:
                raw = dck["raw"]
                dd_ = dm - dck["d0"]
                if now - dck["t0"] >= DIVECHK_S or abs(dd_) > DIVECHK_MIN_M or dm > lim:   # a clear change ends the check at once (no deep plunge on a shallow map)
                    res = None
                    if dd_ > DIVECHK_MIN_M: res = dck["raw"]
                    elif dd_ < -DIVECHK_MIN_M: res = -dck["raw"]
                    if res is not None:
                        crew.cal[(name, DIVE_KEY)] = [res, 3, 0]; sb.pop("dchk", None); sign = res; ctx.inc("sub_divechk_ok")
                        ctx.log(f"SUBDIVECHK {v.get('name')}: raw {dck['raw']:+.0f} changed the depth {dd_:+.1f} m in {now - dck['t0']:.1f} s -> dive sign {res:+.0f} (raw x sign = deeper)")
                    elif dck["ph"] == 1: sb["dchk"] = dict(ph=2, raw=-1.0, t0=now, d0=dm)
                    else:
                        sb.pop("dchk", None); sb["dchk_next"] = now + DIVECHK_WAIT_S; ctx.inc("sub_divechk_none")
                        ctx.log(f"SUBDIVECHK {v.get('name')}: no depth change from raw +1 / -1 (last {dd_:+.1f} m) - retry in {DIVECHK_WAIT_S:.0f} s")
            if sign is None: why += " | dive check" if dck is not None else " | surfaced (dive sign unknown)"
        if sign is not None and dm is not None:
            pd = -1.0 if tgt_d is None else max(-1.0, min(1.0, (tgt_d - dm) / DEPTH_P_M - drate * DEPTH_D_S))   # + = deeper
            raw = pd * sign
            # keep learning: planes held hard, way on, a clear depth rate
            hold = sb.get("phold")
            if hold is None or (hold[0] > 0) != (raw > 0) or abs(raw) < 0.8: sb["phold"] = (raw, now)
            elif now - hold[1] >= DIVE_LEARN_S and st.get("spd", 0.0) > 2.0 and abs(drate) > 0.3:
                obs = 1.0 if (drate > 0) == (raw > 0) else -1.0; c = crew.cal.setdefault((name, DIVE_KEY), [obs, 0, 0])
                if obs == c[0]: c[1] += 1
                else:
                    c[2] += 1
                    if c[2] >= 3 and c[2] > c[1]: c[0], c[1], c[2] = obs, c[2], 0; ctx.inc("sub_dive_flip"); ctx.log(f"SUBDIVE {v.get('name')}: dive sign flipped to {obs:+.0f}")
                sb["phold"] = (raw, now)
            if tgt_d is not None and abs(tgt_d - dm) > 2.0 and thr == 0.0 and not guard and st.get("vf", 0.0) < 2.0: thr = 1.0; why += " | way on for the planes"   # [D] planes need speed
        # ---- slot 1 (dive planes); first tick in the seat: the DLL keeps at most 4 'ctlx' slots per bot (walk / run 12 / 13 may still be held
        # from the walk to the sub) -> clear them all, ctl_drive resends the rudder (slot 0) [V bf42ai.c ctlx: 'max 4 slots', slot -1 clears]
        pv = self.pitch.get(i)
        if pv is None:   # v59z62 + DLL v104d: ctl reaches a sub driver only by the DLL's direct drive [V s8t120: thr +1 3.5 min, input slots stayed 0]
            ctx.send(f"ctlx {i} -1"); s["ctlx0"] = None; ctx.inc("sub_ctlx_clear"); ctx.send(f"ddrv {i} 1"); ctx.inc("sub_ddrv_on")
        if pv is None or abs(pv[0] - raw) > 0.05 or now - pv[1] > PITCH_EVERY_S:
            self.pitch[i] = (raw, now); ctx.send(f"ctlx {i} 1 {raw:.2f}")
        # v59z62b (s8t121 FACT [V]: DLL ddrvW 20391, VEHIN rows 5 / 6 in3 1.000 = the throttle IS in the bots' input objects, yet spd 0.0 / hd -90 for
        # 3+ min). A parked vehicle's rigid bodies sleep (R+0x94 falls ~29/s from 100, REFERENCE 2.3 / s7t2) and soldiers ignore throttle while asleep;
        # a player entering may wake it, a bot does not [U] -> wake like crew.drive / ferry do, and VPROBE every 5 s (sleep counters, input slots)
        if (thr != 0.0 or abs(steer) > 0.05 or abs(raw) > 0.05) and now - sb.get("wake_t", 0) > 0.25: sb["wake_t"] = now; ctx.send(f"vwake {i}"); ctx.inc("sub_vwake")
        if now - sb.get("probe_t", -1e9) > 5.0: sb["probe_t"] = now; ctx.send(f"vprobe {i}"); ctx.inc("sub_vprobe")
        if mode != sb.get("mode_log"): sb["mode_log"] = mode; ctx.inc("sub_mode_" + str(mode))
        if now - self.log_t.get(i, -1e9) > LOG_S:
            self.log_t[i] = now
            ctx.log(f"SUB bot{i} {v.get('name')} t{t} mode {mode} pos ({x:.0f},{z:.0f}) y {v.get('y', 0):.2f} depth {dm if dm is None else round(dm, 1)} rate {drate:+.2f} "
                    f"target {'surface' if tgt_d is None else round(tgt_d, 1)} floor-limit {lim:.1f} planes {raw:+.2f} sign {sign} hd {hull:.0f} spd {st.get('spd', 0.0):.1f} "
                    f"hp {v.get('hp')}/{v.get('hpmax')} tubes {sb.get('mag', info['mag'])} | {why}")
        return steer, thr, why

    def live_crew(self, v, skip=None):
        """v59z62j (sim s8t129 FACT: the Sub7C driver bot10 was killed; its spawn choice at the same instant skipped the Sub7C - the 0.5 s vehicle list
        still had bot10 in its crew - and took a Hatsuzuki gun post): crew members that are alive (the player counts), skip = the bot asking"""
        hl = getattr(self.ctx, "health", None)
        return [c for c in (v.get("crew") or []) if c != skip and not (isinstance(c, int) and hl is not None and hl.dead(c))] + list(v.get("pcrew") or [])
    def designee(self, v, t, now):
        """v59z61 (USER 2026-11-10: 'only bots who will get in the sub, spawn on the sub'): the ONE bot allowed to spawn on sub v - a dead bot with a
        fresh sub spawn job for it, else a designated living bot (on foot, team t, not designated for another sub) whose standing spawn preference
        is the sub; None = nobody (the sub is crewed or no bot fits)"""
        for c in v.get("crew") or []:
            if isinstance(c, int): self.last_drv[(v.get("name"), t)] = c   # v59z62j: who drove this sub (it respawns under a new root)
        if self.live_crew(v): return None
        for j, jb in (self.ctx.__dict__.get("spawn_job") or {}).items():
            if jb[0] == v["root"] and jb[2] == "sub" and now - jb[3] < JOB_FRESH_S: return j
        hl = getattr(self.ctx, "health", None); d = self.desig.get(v["root"]); b = self.ctx.bots.get(d) if d is not None else None
        # v59z62j (USER s8t128: 'Make sure bots spawn on the subs after they die and then respawn'; FACT [V s8t128 SUBDESIG / SPAWNRESV]: the designee
        # had to be a LIVING bot - when it died (the only way it spawns) it stopped qualifying and another bot was named, so its own spawn was moved off
        # the sub ('row 53 group 79 is reserved for 22 -> group 68'; designees 26, 53, 22 within 70 s, none crewed the Gato). Now a designee stays while
        # it is dead or on foot; a new one is the sub's last driver, then a dead teammate (respawns next), then a living one on foot
        dead_ = lambda i_: hl is not None and hl.dead(i_)
        ok = lambda i_, b_: b_ is not None and b_.get("kind") in (1, 2) and not person_row(i_, b_) and self.crew.team(i_) == t and (dead_(i_) or b_.get("veh") in (None, "0x00000000", "0"))
        if not ok(d, b):
            taken = {x for r_, x in self.desig.items() if r_ != v["root"]}
            jobs = {j for j, jb in (self.ctx.__dict__.get("spawn_job") or {}).items() if now - jb[3] < JOB_FRESH_S}
            free_ = [(i_, b_) for i_, b_ in sorted(self.ctx.bots.items()) if i_ not in taken and i_ not in jobs and ok(i_, b_)]
            ld_ = self.last_drv.get((v.get("name"), t))
            d = ld_ if any(i_ == ld_ for i_, _ in free_) else next((i_ for i_, _ in free_ if dead_(i_)), None)
            if d is None: d = next((i_ for i_, _ in free_), None)
            if d != self.desig.get(v["root"]): self.ctx.log(f"SUBDESIG {v.get('name')} t{t}: next driver bot{d} (standing spawn preference on the sub)"); self.ctx.inc("sub_desig")
            self.desig[v["root"]] = d
        return d
    def _wrep(self, d):
        self.ctx.inc("sub_watch_reply"); self.ctx.log(f"SUBWATCH {self.watch.get('lbl')} | {d.strip()}")
    def watch_tick(self, now):
        """v59z62c (s8t122 FACT [V VPROBE]: sub drivers' rigid bodies awake (sleep 95-100 after vwake), input slot 3 = 1.000, mask 0x31FFC53F bit 3
        set - and spd 0.0): who READS the throttle slot? DLL 'watchrw i 3' (v61: DR0 read/write on that input slot, 'watchrep' = code addresses +
        call chains). Alternates a sub driver and a moving brain-driven surface ship (its readers = the path that works), 3 s each, 6 runs."""
        w = self.watch
        if w["busy"]:
            if now - w["t"] >= WATCH_HOLD_S:
                w["busy"] = False; self.ctx.send("watchrep"); w["next"] = now + WATCH_GAP_S
            return
        if w["next"] is None: w["next"] = now + WATCH_FIRST_S
        if now < w["next"] or w["n"] >= WATCH_MAX: return
        pick = None
        if w["turn"] == "sub":
            for i in self.pitch:
                v = self.crew.vehicle_of_bot(i)
                if v is not None and self.is_sub(v): pick = (i, f"sub bot{i} {v.get('name')} spd {v.get('speed', 0.0):.1f}"); break
        else:
            mr = self.nv.__dict__.get("mover_ref")
            if mr and now - mr[1] < 2.0: pick = (mr[0], f"ship bot{mr[0]} {mr[2]} spd {mr[3]:.1f}")
        w["turn"] = "ship" if w["turn"] == "sub" else "sub"
        if pick is None: w["next"] = now + 2.0; return
        w["n"] += 1; w["busy"] = True; w["t"] = now; w["lbl"] = pick[1]; self.ctx.send(f"watchrw {pick[0]} 3"); self.ctx.inc("sub_watch")
    def tick(self, now):
        """bots that left their sub: 'ctlx' slots cleared (the DLL keeps a slot - here the dive planes - until it is changed or cleared);
        v59z61 + DLL v104c: every RESV_EVERY_S each own sub's spawn group is reserved for its designee only ('spawnresv <group> <row>', -2 = no AI)"""
        for v in self.nv.veh.v.values():   # v59z61: a HUMAN driving a sub -> SUBHUMAN once a second (surface height, dive rate, speeds: facts for the bots)
            if self.is_sub(v) and "H" in (v.get("crew") or []) and now - self.log_t.get(("H", v["root"]), -1e9) >= 1.0:
                self.log_t[("H", v["root"])] = now; dm = self.depth_of(v); self.ctx.inc("sub_human_rows")
                self.ctx.log(f"SUBHUMAN {v.get('name')} pos ({v['x']:.0f},{v['z']:.0f}) y {v.get('y', 0):.2f} depth {dm if dm is None else round(dm, 2)} "
                             f"vy {v.get('vy', 0.0):+.2f} spd {v.get('speed', 0.0):.1f} hd {hd_of(v['fx'], v['fz']):.0f} sea {self.nv.depth(v['x'], v['z']):.1f} hp {v.get('hp')}")
        self.watch_tick(now)
        if now - self.resv_t >= RESV_EVERY_S:
            self.resv_t = now
            for v in self.nv.veh.v.values():
                if not self.is_sub(v) or not self.nv.veh.alive(v): continue
                t = self.crew.own_team(v); d = self.designee(v, t, now) if t in (1, 2) else None
                for g in self.tinfo(v.get("name")).get("groups") or ():
                    r = d if d is not None else -2
                    if self.resv.get(g) != r: self.ctx.log(f"SUBRESV {v.get('name')} group {g}: " + (f"only bot{r} may spawn there" if r >= 0 else "no AI spawns there"))
                    self.resv[g] = r; self.ctx.send(f"spawnresv {g} {r}"); self.ctx.inc("sub_resv_sent")
        for i in list(self.pitch):
            b = self.ctx.bots.get(i); v = self.crew.vehicle_of_bot(i) if b and b.get("veh") not in (None, "0x00000000", "0") else None
            if v is None or not self.is_sub(v):
                self.pitch.pop(i, None); self.ctx.send(f"ctlx {i} -1"); self.ctx.send(f"ddrv {i} 0"); self.ctx.inc("sub_planes_reset")
