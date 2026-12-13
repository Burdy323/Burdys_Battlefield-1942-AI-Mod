"""v59z230 / s8t330 PILOTS-ONLY SHIP SPAWNS (USER 2026-12-02 FH Iwo Jima test: 'Allied bots are spawning on the carrier despite there not being transport
ships. As a result, a lot get stranded on the carrier. Only bots who are going to use the carrier/use the planes on the carrier should spawn on the carrier
in this case as otherwise, they're stranded').
FACTS [V BF42AI_20261202_140220_r1.log, replay_20261202-140200, bf42brain.log of that round; scratchpad p330 spawnhook.py / carrier_spawn.py / iwo_groups.py]:
- FH Iwo_Jima singleplayer: the US spawn groups are 72 / 73 (Bunker_Hill: bunker_hill_aircraftsoldierspawn / _lcvpsoldierspawn), 81 (LCI(R) decks), 84 (in
  the LVT4), 79 (in the LVTA4) and the neutral points 6 / 12. Bunker_Hill's own spawners make only planes (2 Hellcat, 2 Corsair-R, SBD - Maps/<level>/naval.json
  'spawners'); 'craft on this ship: none' all round.
- ~23 US spawns on the carrier: 15 in the first wave (replay t 25-36 s - the brain's first spawn picks came later), 8 after a pick the game refused
  ('SPAWNPREF row 11 group 84 refused' - the LVT4 was gone - so the AI kept its own group, the carrier), the rest the brain's plane picks; 117 'SHIPHOLD ...
  nothing free to board - waits on deck'.
NOW [D] (switch shipresv): every ship on the map for this mode (naval.json ships_on_map) whose spawners make only planes for its team gets its spawn
groups (the template tree's SpawnPoints + the level's re-declarations, read as sub.py reads a sub's) reserved with DLL v105p 'spawnresv <group> -4' at load
(before the first wave) and every RESV_EVERY_S: only a bot whose fresh brain pick is that group spawns there - spawnsel picks it only for a plane or a post
on that ship (ctx.pilot_groups); any other AI goes to the nearest usable own group, or waits (at most 120 s, the DLL) when there is none.
Logs: SHIPRESV lines. Undo: switch shipresv = 0 (the DLL then never sees -4)."""
import time

RESV_EVERY_S = 5.0     # [D] = sub.RESV_EVERY_S (the DLL drops an entry not refreshed for 60 s)
GROUP_FOR_PAD_M = 10.0   # [D] a plane / post job inside a plane-only ship's hull box (+ this) names its group (Bunker_Hill: x -22..22, z -145..140 [V naval.json])
PLANE_VTS = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")


def ship_groups(ot, lv, tpl):
    """the spawn groups of ship template tpl: SpawnPoints in its template tree (+ the level's re-declarations of those points, every mode)"""
    grp = set(); seen = set()
    def walk(n, d):
        t = ot.get(n)
        if t is None or d > 10 or n in seen: return
        seen.add(n)
        if t.get("type") == "spawnpoint":
            if t.get("group") is not None: grp.add(int(t["group"]))
            grp.update(int(g) for g in (lv.get(n) or {}).values())
        for c in t.get("kids") or (): walk(c, d + 1)
    walk((tpl or "").lower(), 0)
    return sorted(grp)


def plane_only(ship, team, vdata):
    """-> (True, [plane templates]) when ship data 'ship' has spawners and every one of them makes a plane (or nothing) for team; else (False, [...])"""
    sp = ship.get("spawners") or []; tpls = []
    if not sp: return False, tpls
    for s in sp:
        tp = ((s.get("tpls") or {}).get(str(team)) or "").lower()
        if not tp or tp == "none": continue
        tpls.append(tp)
        if (vdata.get(tp) or {}).get("vtype") not in PLANE_VTS: return False, tpls
    return bool(tpls), tpls


class ShipResv:
    def __init__(self, ctx, naval, crew, here, level_info=None, ot_lv=None):
        self.ctx, self.nv, self.crew = ctx, naval, crew; self.groups = {}; self.t = -1e9
        li = level_info or {}; mode = (li.get("mode") or "").lower()
        mode_ = "coop" if mode in ("singleplayer", "coop", "") else mode
        nd = getattr(naval, "nd", None) or {}; ships = nd.get("ships") or {}
        om = [s for s in nd.get("ships_on_map") or [] if s.get("mode") == mode_] or list(nd.get("ships_on_map") or [])
        vd = getattr(crew, "vdata", None) or {}
        cands = []
        for s in om:
            tpl = (s.get("tpl") or "").lower(); tm = s.get("team")
            if tm not in (1, 2) or tpl not in ships or (vd.get(tpl) or {}).get("vtype") == "VTSubmarine": continue
            ok, pl = plane_only(ships[tpl], tm, vd)
            if ok: cands.append((tpl, tm, pl))
        if not cands:
            ctx.log("SHIPRESV no plane-only ship on this map - ship spawns as before"); ctx.__dict__["pilot_groups"] = set(); return
        ot, lv = ot_lv if ot_lv else (None, None)
        if ot is None:
            from brainlib.sub import load_templates
            ot, lv = load_templates(here, li.get("mod"), li.get("archives") or ())
        for tpl, tm, pl in cands:
            gs = ship_groups(ot, lv, tpl)
            for g in gs: self.groups[g] = (tpl, tm)
            ctx.log(f"SHIPRESV {tpl} t{tm}: spawn groups {gs or 'NONE FOUND'} - its spawners make only planes ({', '.join(sorted(set(pl)))}): only the brain's picks for "
                    f"a plane / a post on it spawn there (DLL v105p 'spawnresv <group> -4'); the others go to another own group or wait for one")
        ctx.__dict__["pilot_groups"] = set(self.groups); ctx.__dict__["pilot_group_for"] = self.group_for; ctx.__dict__["pilot_group_ship"] = dict(self.groups)
        self.send(time.time())

    def close(self):
        """review s8t330: the brain is stopping - drop the reservations at once (the DLL would keep them 60 s)"""
        for g in self.groups: self.ctx.send(f"spawnresv {g} -1000")
        self.groups = {}

    def group_for(self, t, x, z):
        """-> the reserved group of team t's plane-only ship whose hull box (naval.json 'extent' + GROUP_FOR_PAD_M, in the ship's frame) holds (x, z) - a
        plane / post job on its deck - or None. The DLL learns a group's points only from spawns there, and with the reservation nobody else spawns
        there, so spawnsel's 'nearest known point' search would never find it"""
        ships = (getattr(self.nv, "nd", None) or {}).get("ships") or {}
        for W in self.nv.veh.v.values():
            nm = (W.get("name") or "").lower()
            if W.get("x") is None or not self.nv.veh.alive(W): continue
            gs = sorted(g for g, (tpl, tm) in self.groups.items() if tpl == nm and tm == t)
            if not gs: continue
            ex = (ships.get(nm) or {}).get("extent") or {}; ax = ex.get("x") or [-25.0, 25.0]; az = ex.get("z") or [-150.0, 150.0]
            fx, fz = W.get("fx", 0.0), W.get("fz", 1.0); n = (fx * fx + fz * fz) ** 0.5 or 1.0; fx, fz = fx / n, fz / n
            dx, dz = x - W["x"], z - W["z"]; lx, lz = dx * fz - dz * fx, dx * fx + dz * fz   # right = (fz, -fx) (crew / hullwalk frame)
            if ax[0] - GROUP_FOR_PAD_M <= lx <= ax[1] + GROUP_FOR_PAD_M and az[0] - GROUP_FOR_PAD_M <= lz <= az[1] + GROUP_FOR_PAD_M: return gs[0]
        return None

    def send(self, now):
        self.t = now
        for g in self.groups: self.ctx.send(f"spawnresv {g} -4"); self.ctx.inc("shipresv_sent")

    def tick(self, now):
        if self.groups and now - self.t >= RESV_EVERY_S: self.send(now)
