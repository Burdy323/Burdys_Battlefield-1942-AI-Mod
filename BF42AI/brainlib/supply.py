"""v53w SUPPLY (USER 2026-11-01: infantry should recognise the map's ammo / health replenish objects and use them when low; vehicles the repair
stations - universal for every map). Data: Maps/<level>/vehicles.json 'supply_points' (tools/supplymap.py: SupplyDepot children of the level's
static objects; kind ammo / health / vrepair / vammo, radius, team 0 = everyone) [D, game data].
Infantry need: health fraction (health.hp) below SUP_HP_GO, or rounds left in the current weapon (DLL v102u B field 48) below SUP_AMMO_GO of
the most seen for that weapon this life (a soldier spawns full). The game refills a soldier standing inside the depot radius (workOnSoldiers)."""
import math

SUP_HP_GO, SUP_HP_DONE = 0.55, 0.95        # [D] go below / leave at this health fraction
SUP_AMMO_GO, SUP_AMMO_DONE = 0.30, 0.90    # [D] go below / leave at this fraction of the weapon's most rounds seen this life
SUP_SEEK_M = {"health": 80.0, "ammo": 100.0}   # [D] walk at most this far to a depot
SUP_ENEMY_M = 35.0                         # [D] not to a depot with a known enemy soldier this close
SUP_WAIT_S, SUP_MAX_S, SUP_COOL_S = 15.0, 60.0, 30.0   # [D] wait inside the radius / whole trip limit / per-bot cooldown after a trip
# s8t368 SUPPLYSNAP (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log]: bot37 01:30:32 (19 m) / 01:31:07 (15 m), bot55 01:31:43 (75 m) / 01:32:14
# (67 m): 'SUPPLY ... mediclocker at (978,830)' then 'SUPPLY end ... health: no path after 0.0 s' (8 such ends); the (1339,1197) locker failed for bot42 /
# bot30 too (bot11 refilled there 01:29:30). [V code] want() takes the nearest depot by straight line with no memory, the goal is the locker object's own
# centre. RULE [D] (switch supplysnap): the walk goal is the nearest open walking-map cell within the depot radius less SUP_SNAP_IN_M when the centre cell
# is blocked (arrival still = inside the radius round the centre; counter supply_goal_snap); a 'no path' end marks (depot, SUP_BAD_CELL_M start cell) bad
# for SUP_BAD_S - want() takes the next-nearest depot (counter supply_nopath_skip). 0 = as before.
try:
    from . import switches as _swsup
    SUP_SNAP_ON = _swsup.flag("supplysnap", True)
except Exception: SUP_SNAP_ON = True
SUP_BAD_S, SUP_BAD_CELL_M, SUP_SNAP_IN_M, SUP_SNAP_STEP_M = 180.0, 32.0, 0.6, 0.25   # SUP_SNAP_IN_M = supply_step's arrival margin (r - 0.6); the walk's last metre goes straight (bf42brain supply_step)

class Supply:
    def __init__(self, ctx, health, hits, veh, perc):
        self.ctx, self.health, self.hits, self.veh, self.perc = ctx, health, hits, veh, perc
        self.pts = [p for p in (veh.mapd.get("supply_points") or []) if p.get("kind") in ("ammo", "health")]
        self.amax = {}; self.cool = {}
        ctx.log(f"SUPPLY {len(self.pts)} soldier depots ({sum(1 for p in self.pts if p['kind'] == 'ammo')} ammo, {sum(1 for p in self.pts if p['kind'] == 'health')} health)")
    def track(self):
        """most rounds seen per (bot, life, item) - the 'full' reference for the ammo fraction"""
        n_ = 0
        for i, b in self.ctx.bots.items():
            am, ci = b.get("ammo"), b.get("citem")
            if am is None or am < 0 or ci is None or ci < 0: continue
            n_ += 1
            k = (i, b.get("sol"), ci)
            if am > self.amax.get(k, 0): self.amax[k] = am
        if n_ > self.ctx.stats.get("ammo_rows_max", 0): self.ctx.stats["ammo_rows_max"] = n_   # v53y: how many bots report ammo (DLL v102u field 48)
    def need(self, i, b):
        h = self.health.hp.get(i)
        if h and h[1] > 0 and h[0] > 0 and h[0] / h[1] < SUP_HP_GO: return "health"
        am, ci = b.get("ammo"), b.get("citem")
        if am is not None and am >= 0 and ci is not None and ci >= 0:
            mx = self.amax.get((i, b.get("sol"), ci), 0)
            if mx >= 4 and am / mx < SUP_AMMO_GO: return "ammo"
        return None
    def done(self, i, b, kind):
        if kind == "health":
            h = self.health.hp.get(i); return bool(h and h[1] > 0 and h[0] / h[1] >= SUP_HP_DONE)
        am, ci = b.get("ammo"), b.get("citem"); mx = self.amax.get((i, b.get("sol"), ci), 0)
        return am is not None and mx > 0 and am / mx >= SUP_AMMO_DONE
    def want(self, i, b, now):
        """-> plan dict for a SUPPLY trip or None"""
        if now < self.cool.get(i, 0) or not self.pts or b.get("veh") not in (None, "0x00000000", "0") or b.get("dying") == 1: return None
        kind = self.need(i, b)
        if kind is None: return None
        t = self.hits.team.get(i); enemies = []
        for e, m in (self.perc.mem.get(t) or {}).items():
            if isinstance(e, tuple) or now - m[3] > 10.0: continue
            o = self.perc._obj(e); enemies.append((o["x"], o["z"]) if o else (m[0], m[2]))
        best = None; bad_ = self.__dict__.setdefault("bad", {}) if SUP_SNAP_ON else {}
        for p in self.pts:
            if p["kind"] != kind or p.get("team", 0) not in (0, t): continue
            d = math.hypot(p["pos"][0] - b["x"], p["pos"][2] - b["z"])
            if d > SUP_SEEK_M[kind] or any(math.hypot(p["pos"][0] - ex, p["pos"][2] - ez) < SUP_ENEMY_M for ex, ez in enemies): continue
            if SUP_SNAP_ON and now - bad_.get(self._bad_key(p, b["x"], b["z"]), -1e9) < SUP_BAD_S: self.ctx.inc("supply_nopath_skip"); continue   # s8t368 SUPPLYSNAP
            if best is None or d < best[0]: best = (d, p)
        if best is None: self.cool[i] = now + 5.0; return None
        d, p = best; self.ctx.inc(f"supply_start_{kind}")
        g_ = self._snap(p) if SUP_SNAP_ON else None   # s8t368 SUPPLYSNAP: an open cell inside the radius when the centre is blocked
        self.ctx.log(f"SUPPLY bot{i} -> {kind} depot {p['object']} at ({p['pos'][0]:.0f},{p['pos'][2]:.0f}) {d:.0f} m (radius {p['radius']})" + (f" - walks to the open cell ({g_[0]:.1f},{g_[1]:.1f}) inside it" if g_ else ""))
        pl = dict(state="SUPPLY", kind=kind, goal=(p["pos"][0], p["pos"][2]), r=p["radius"], t0=now, tin=None)
        if SUP_SNAP_ON:
            pl["obj"] = p.get("object"); pl["s0"] = (b["x"], b["z"]); pl["c"] = pl["goal"]
            if g_: pl["goal"] = g_; self.ctx.inc("supply_goal_snap")
        return pl
    def _bad_key(self, p, x, z):
        return (p.get("object"), p["pos"][0], p["pos"][2], int(x // SUP_BAD_CELL_M), int(z // SUP_BAD_CELL_M))
    def bad_note(self, pl, now):
        """s8t368 SUPPLYSNAP: a 'no path' trip -> that depot is skipped from that start cell for SUP_BAD_S"""
        if not SUP_SNAP_ON or pl.get("s0") is None or pl.get("c") is None: return
        p = {"object": pl.get("obj"), "pos": (pl["c"][0], 0.0, pl["c"][1])}
        self.__dict__.setdefault("bad", {})[self._bad_key(p, pl["s0"][0], pl["s0"][1])] = now; self.ctx.inc("supply_nopath_mark")
    def _snap(self, p):
        """s8t368 SUPPLYSNAP -> (x, z) of the nearest open walking-map cell within the depot radius - SUP_SNAP_IN_M of its centre when the centre's
        cell is blocked / off the map, else None (the centre is the goal as before)"""
        nav = getattr(self.ctx, "nav", None)
        if nav is None or getattr(nav, "grid", None) is None: return None
        cx, cz = p["pos"][0], p["pos"][2]; k = nav._k(cx, cz)
        if k is not None and not nav.grid[k]: return None
        rr = max(SUP_SNAP_STEP_M, float(p.get("radius") or 0.0) - SUP_SNAP_IN_M); n = int(rr / SUP_SNAP_STEP_M); best = None
        for a in range(-n, n + 1):
            for c in range(-n, n + 1):
                dx, dz = a * SUP_SNAP_STEP_M, c * SUP_SNAP_STEP_M; dd = math.hypot(dx, dz)
                if dd > rr or (best is not None and dd >= best[0]): continue
                k2 = nav._k(cx + dx, cz + dz)
                if k2 is None or nav.grid[k2] or (hasattr(nav, "is_wet") and nav.is_wet(cx + dx, cz + dz)): continue
                best = (dd, (cx + dx, cz + dz))
        return best[1] if best else None
