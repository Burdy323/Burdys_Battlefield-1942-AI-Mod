"""v53w SUPPLY (USER 2026-11-01: infantry should recognise the map's ammo / health replenish objects and use them when low; vehicles the repair
stations - universal for every map). Data: Maps/<level>/vehicles.json 'supply_points' (tools/supplymap.py: SupplyDepot children of the level's
static objects; kind ammo / health / vrepair / vammo, radius, team 0 = everyone) [D, game data].
Infantry need: health fraction (health.hp) below SUP_HP_GO, or rounds left in the current weapon (DLL v102u B field 48) below SUP_AMMO_GO of
the most seen for that weapon this life (a soldier spawns full). The game refills a soldier standing inside the depot radius (workOnSoldiers)."""
import math, time

SUP_HP_GO, SUP_HP_DONE = 0.55, 0.95        # [D] go below / leave at this health fraction
SUP_AMMO_GO, SUP_AMMO_DONE = 0.30, 0.90    # [D] go below / leave at this fraction of the weapon's most rounds seen this life
SUP_SEEK_M = {"health": 80.0, "ammo": 100.0}   # [D] walk at most this far to a depot
SUP_ENEMY_M = 35.0                         # [D] not to a depot with a known enemy soldier this close
# s8t506 SUPROOM. FACT [V 12 server rounds, audit]: 36 of 61 walks to a medical locker ended 'no path after 0.0 s', always at the same lockers (Wake (978,830) 8x, (1360,737) 6x, Hastings (1193,899) 9x, Bocage (879,842) 7x):
# they stand in rooms whose floor is open on the walking map but closed off from the street, so the 'shut' test (no open cell within the radius) did not send the men to the building map. RULE [D] (switch suproom): a depot
# with SUP_ROOM_N walks without a path counts as shut: walked to on the building map, or left out when that knows no way. 0 = as before
from . import switches as _sw506s
SUP_ROOM_ON, SUP_ROOM_N = _sw506s.flag("suproom", True), 2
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
# s8t444 SUPUP (USER 2026-12-14 Charlie Don't Surf, pics 1-2: bots stuck at the stilt huts). FACTS [V round 20:54 log]: 'SUPPLY bot8 -> health depot mediclocker
# at (1064,886)' = inside a stilt hut (vhouse02 at (1064.7,885.2)): the locker (y 39.7) stands on the hut's raised inner floor ~1.9 m over the ground, the
# space under it is too low to walk (the map build walls it: geo_walls.json); 26 of the 37 STUCKPOS lines at that hut were SUPPLY walks pressing against
# the hut's front. The supply walk was 2D (walking map): it never climbed. USER (same day): 'the huts can be entered, and their depots would be above the
# ground level as they're on elevated buildings'. RULES [D] (switch supup): a depot is UP when (a) no open walking-map cell lies within its radius -
# SUP_SNAP_IN_M, or (b) it stands so high over the ground under it (vehicle-map terrain, Supply.ground set by bf42brain) that a man standing there is
# outside its radius. An UP depot is walked to on the building map (ladders / stairs: bf42brain bwalk, the gun walk's way) to its node (Supply.bnode =
# bf42brain _gun_bnode, a node a man can get to from the street); with no such node it is skipped (counter supply_skip_shut). Counters supply_up_walk,
# supply_up_*. 0 = as before. USER (same day): 'some depots are on other levels of the building that don't require a ladder to reach but simply
# stairs' - the building map is a stair map first (nav3d: floors, stair runs; ladders are extra links), so a depot on an upper storey reached by stairs is
# walked to the same way; an upper-storey depot whose floor has open walking-map cells under it (a second storey over an open ground floor) is caught by
# (b), not by (a).
try: SUP_UP_ON = _swsup.flag("supup", True)
except Exception: SUP_UP_ON = True
SUP_MAN_Y = 1.0   # [V s8t323] a man standing on the ground reads 1.0 m over the terrain

# s8t496 SUPDRY (audit of the USER's Goodwood round). FACTS [V log]: every trip to an ammunition box in the last 14 logs (4 on Goodwood, box (526,801)) ended 'not refilled inside the radius' after 15 s, the log did not say how many
# rounds came. [V FH ammobox/objects.con]: addAmmoType 1 (rifles, MGs) stock 400, 15 a second, 1 back a second; 2-4 (pistols / rockets / grenades) stock 6-10, ~1 a second, back 0.2 / 0.001 a second: a box runs dry. RULE [D] (switch
# supdry): he stays while rounds still come in (SUP_MAX_S for the trip as before) and leaves after SUP_DRY_S without one; a box that gave nothing is left out by everyone for SUP_DRY_BAD_S. Every man beside a box / crate / truck is
# measured (SUPREFILL lines, counters supply_meas_ok / supply_meas_none). 0 = as before.
# THE CAUSE [V server round 22:33, SUPREFILL]: all five trips read '4 -> 4 of 50' (once of 200): men who had just taken a dead man's Panzerschreck / PIAT (4 rockets, full), measured against the rifle they had held in the same slot;
# a real refill works (bot15 40 -> 50 of 50 in 1 s). So: more rounds gone at once than SUP_SWAP_N or SUP_SWAP_PS a second = another weapon, the most-seen number starts over (counter supply_swap).
# A NEW LIFE starts over too [V server round 22:46: bot12, two trips '4 -> 4 of 180' with his own bazooka kit]: the game gives a new soldier an old one's address, so 'sol' alone does not tell lives apart; no row for SUP_LIFE_S or dying = a new life.
try: SUP_DRY_ON = _swsup.flag("supdry", True)
except Exception: SUP_DRY_ON = True
SUP_DRY_S, SUP_DRY_BAD_S, SUP_MEAS_S = 7.0, 120.0, 6.0
SUP_SWAP_N, SUP_SWAP_PS, SUP_LIFE_S = 6, 30.0, 1.5

from . import ammotruck as _at
class Supply:
    def __init__(self, ctx, health, hits, veh, perc):
        self.ctx, self.health, self.hits, self.veh, self.perc = ctx, health, hits, veh, perc
        self.pts = [p for p in (veh.mapd.get("supply_points") or []) if p.get("kind") in ("ammo", "health")]
        self.amax = {}; self.cool = {}
        ctx.log(f"SUPPLY {len(self.pts)} soldier depots ({sum(1 for p in self.pts if p['kind'] == 'ammo')} ammo, {sum(1 for p in self.pts if p['kind'] == 'health')} health)")
    def track(self, now=None):
        """most rounds seen per (bot, life, item) - the 'full' reference for the ammo fraction"""
        n_ = 0; now = time.monotonic() if now is None else now; A = self.__dict__.setdefault("_am", {}); L = self.__dict__.setdefault("_seen", {}); tp = self.__dict__.get("_tt", now); self._tt = now   # tp = the look before this one (a slow loop is no new life)
        for i, b in self.ctx.bots.items():
            am, ci = b.get("ammo"), b.get("citem")
            if SUP_DRY_ON:
                if b.get("dying") == 1 or tp - L.get(i, tp) > SUP_LIFE_S:
                    for d in (self.amax, A):
                        for q in [q for q in d if q[0] == i]: del d[q]
                L[i] = now
            if am is None or am < 0 or ci is None or ci < 0: continue
            n_ += 1
            k = (i, b.get("sol"), ci); p = A.get(k[:1] + k[2:])
            if SUP_DRY_ON and p is not None and p[0] == k and p[1] - am > max(SUP_SWAP_N, SUP_SWAP_PS * (now - p[2])): self.amax[k] = am; self.ctx.inc("supply_swap")   # another weapon in the slot
            A[k[:1] + k[2:]] = (k, am, now)
            if am > self.amax.get(k, 0): self.amax[k] = am
        if n_ > self.ctx.stats.get("ammo_rows_max", 0): self.ctx.stats["ammo_rows_max"] = n_   # v53y: how many bots report ammo (DLL v102u field 48)
    def comes(self, i, b, pl, now):
        """s8t496 SUPDRY: a man inside an ammunition depot's radius -> None = stays, else why he leaves"""
        a = b.get("ammo"); q = pl.get("amq")
        if q is None or b.get("citem") != q["it"]: q = pl["amq"] = dict(a0=a, a=a, t=now, it=b.get("citem"))
        if a is not None and q["a"] is not None and a > q["a"]: q["t"] = now
        q["a"] = a
        if now - q["t"] <= SUP_DRY_S: return None
        mx = self.amax.get((i, b.get("sol"), b.get("citem")), 0); got = (a or 0) - (q["a0"] or 0)
        if got <= 0: self.__dict__.setdefault("dry", {})[self._dkey(pl.get("c") or pl["goal"])] = now + SUP_DRY_BAD_S; self.ctx.inc("supply_dry")
        return f"no more rounds come ({q['a0']} -> {a} of {mx}, item {b.get('citem')})"
    @staticmethod
    def _dkey(c): return (round(c[0], 1), round(c[-1], 1))
    def measure(self, now):
        """s8t496 SUPDRY: once a second - do rounds come to the men who stand beside a depot?"""
        if now - self.__dict__.get("_mt", -1e9) < 1.0: return
        self._mt = now; M = self.__dict__.setdefault("_meas", {})
        for i, b in self.ctx.bots.items():
            f = self.frac(i, b) if b.get("veh") in (None, "0x00000000", "0") and b.get("dying") != 1 else None; q = M.get(i)
            if q is None and (f is None or f > 0.85): continue
            p = None
            if f is not None:
                L = self.pts + (self.dyn(self.hits.team.get(i), now) if getattr(self, "dyn", None) is not None else [])
                p = next((p for p in L if p["kind"] == "ammo" and abs(p["pos"][0] - b["x"]) < p["radius"] and abs(p["pos"][2] - b["z"]) < p["radius"] and math.hypot(p["pos"][0] - b["x"], p["pos"][2] - b["z"]) < p["radius"] - 0.3), None)
            if q is not None and (p is None or b.get("citem") != q["it"] or b.get("ammo", 0) >= 0.97 * q["mx"]):
                M.pop(i); a = b.get("ammo") if b.get("citem") == q["it"] else q["a"]
                if a is not None and (a > q["a0"] + 1 or now - q["t"] >= SUP_MEAS_S):
                    ok = a > q["a0"] + 1; self.ctx.inc("supply_meas_ok" if ok else "supply_meas_none")
                    if self.ctx.stats.get("supply_meas_ok", 0) + self.ctx.stats.get("supply_meas_none", 0) <= 80: self.ctx.log(f"SUPREFILL bot{i} at {q['o']} ({q['p'][0]:.0f},{q['p'][-1]:.0f}): {q['a0']} -> {a} of {q['mx']} in {now - q['t']:.0f} s, item {q['it']}")
            elif q is None and p is not None: M[i] = dict(t=now, a0=b["ammo"], a=b["ammo"], mx=self.amax.get((i, b.get("sol"), b.get("citem")), 0), it=b.get("citem"), o=p.get("object"), p=p["pos"])
            elif q is not None: q["a"] = b.get("ammo")
    def frac(self, i, b):
        """rounds left as a share of the most seen in this life, None = not known"""
        am, ci = b.get("ammo"), b.get("citem")
        if am is None or am < 0 or ci is None or ci < 0: return None
        mx = self.amax.get((i, b.get("sol"), ci), 0); return am / mx if mx >= 4 else None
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
        dyn_ = self.dyn(self.hits.team.get(i), now) if getattr(self, "dyn", None) is not None else []   # s8t496 AMMOTRUCK (rule 4 at brainlib/ammotruck.py): thrown crates / standing ammo trucks
        if now < self.cool.get(i, 0) or not (self.pts or dyn_) or b.get("veh") not in (None, "0x00000000", "0") or b.get("dying") == 1: return None
        kind = self.need(i, b); pts_ = self.pts + dyn_ if dyn_ else self.pts
        if kind is None and dyn_:
            f_ = self.frac(i, b)
            if f_ is not None and f_ < _at.NEAR_GO:
                pts_ = [p for p in dyn_ if math.hypot(p["pos"][0] - b["x"], p["pos"][2] - b["z"]) < _at.NEAR_M]
                if pts_: kind = "ammo"; self.ctx.inc("atruck_near_go")
        if kind is None: return None
        t = self.hits.team.get(i); enemies = []
        for e, m in (self.perc.mem.get(t) or {}).items():
            if isinstance(e, tuple) or now - m[3] > 10.0: continue
            o = self.perc._obj(e); enemies.append((o["x"], o["z"]) if o else (m[0], m[2]))
        best = None; bad_ = self.__dict__.setdefault("bad", {}) if SUP_SNAP_ON else {}
        for p in pts_:
            if p["kind"] != kind or p.get("team", 0) not in (0, t): continue
            if kind == "ammo" and self.__dict__.get("dry", {}).get(self._dkey(p["pos"]), 0.0) > now: self.ctx.inc("supply_dry_skip"); continue   # s8t496 SUPDRY
            d = math.hypot(p["pos"][0] - b["x"], p["pos"][2] - b["z"])
            if d > SUP_SEEK_M[kind] or any(math.hypot(p["pos"][0] - ex, p["pos"][2] - ez) < SUP_ENEMY_M for ex, ez in enemies): continue
            if SUP_SNAP_ON and now - bad_.get(self._bad_key(p, b["x"], b["z"]), -1e9) < SUP_BAD_S: self.ctx.inc("supply_nopath_skip"); continue   # s8t368 SUPPLYSNAP
            nd_ = None
            if SUP_UP_ON and (self._up(p, b) or self._shut(p) or (SUP_ROOM_ON and self.__dict__.get("nopath_n", {}).get((p.get("object"), p["pos"][0], p["pos"][2]), 0) >= SUP_ROOM_N)):   # s8t444 SUPUP: on a raised floor -> the building map, or skipped
                nd_ = self._bnode(p)
                if nd_ is None: self.ctx.inc("supply_skip_shut"); continue
            if best is None or d < best[0]: best = (d, p, nd_)
        if best is None: self.cool[i] = now + 5.0; return None
        d, p, nd_ = best; self.ctx.inc(f"supply_start_{kind}")
        if p.get("dyn"): self.ctx.inc("atruck_walk")
        if nd_ is not None:
            self.ctx.inc("supply_up_walk")
            self.ctx.log(f"SUPPLY bot{i} -> {kind} depot {p['object']} at ({p['pos'][0]:.0f},{p['pos'][1]:.1f},{p['pos'][2]:.0f}) {d:.0f} m on a raised floor - walks there on the building map (node ({nd_[0]:.1f},{nd_[1]:.1f},{nd_[2]:.1f}))")
            return dict(state="SUPPLY", kind=kind, goal=(p["pos"][0], p["pos"][2]), r=p["radius"], t0=now, tin=None, b3=tuple(nd_), py=float(p["pos"][1]), obj=p.get("object"), s0=(b["x"], b["z"]), c=(p["pos"][0], p["pos"][2]))
        g_ = self._snap(p) if SUP_SNAP_ON else None   # s8t368 SUPPLYSNAP: an open cell inside the radius when the centre is blocked
        self.ctx.log(f"SUPPLY bot{i} -> {kind} depot {p['object']} at ({p['pos'][0]:.0f},{p['pos'][2]:.0f}) {d:.0f} m (radius {p['radius']})" + (f" - walks to the open cell ({g_[0]:.1f},{g_[1]:.1f}) inside it" if g_ else ""))
        pl = dict(state="SUPPLY", kind=kind, goal=(p["pos"][0], p["pos"][2]), r=p["radius"], t0=now, tin=None)
        if SUP_SNAP_ON:
            pl["obj"] = p.get("object"); pl["s0"] = (b["x"], b["z"]); pl["c"] = pl["goal"]
            if g_: pl["goal"] = g_; self.ctx.inc("supply_goal_snap")
        return pl
    def _up(self, p, b):
        """s8t444 SUPUP (b): a man standing on the ground under the depot is outside its radius (bwalk takes a man already up there straight on)"""
        g_ = getattr(self, "ground", None)
        if g_ is None: return False
        try:
            py_, gy_, r_ = float(p["pos"][1]), float(g_(p["pos"][0], p["pos"][2])), float(p.get("radius") or 0.0)
            return py_ - (gy_ + SUP_MAN_Y) > r_
        except Exception: return False
    def _bnode(self, p):
        """s8t444 SUPUP: (x, floor y, z) of the building-map node at the depot a man can get to from the street, or None"""
        f_ = getattr(self, "bnode", None)
        if f_ is None: return None
        try: return f_(p["pos"][0], p["pos"][1], p["pos"][2])
        except Exception: self.ctx.inc("supply_up_exc"); return None
    def _shut(self, p):
        """s8t444 SUPUP (a): no open walking-map cell within the depot radius - SUP_SNAP_IN_M (the 2D walk cannot get in)"""
        nav = getattr(self.ctx, "nav", None)
        if nav is None or getattr(nav, "grid", None) is None: return False
        cx, cz = p["pos"][0], p["pos"][2]; k = nav._k(cx, cz)
        if k is None or not nav.grid[k]: return False
        return self._snap(p) is None
    def _bad_key(self, p, x, z):
        return (p.get("object"), p["pos"][0], p["pos"][2], int(x // SUP_BAD_CELL_M), int(z // SUP_BAD_CELL_M))
    def bad_note(self, pl, now):
        """s8t368 SUPPLYSNAP: a 'no path' trip -> that depot is skipped from that start cell for SUP_BAD_S"""
        if not SUP_SNAP_ON or pl.get("s0") is None or pl.get("c") is None: return
        p = {"object": pl.get("obj"), "pos": (pl["c"][0], 0.0, pl["c"][1])}
        self.__dict__.setdefault("bad", {})[self._bad_key(p, pl["s0"][0], pl["s0"][1])] = now; self.ctx.inc("supply_nopath_mark")
        n_ = self.__dict__.setdefault("nopath_n", {}); q_ = (p["object"], p["pos"][0], p["pos"][2]); n_[q_] = n_.get(q_, 0) + 1   # s8t506 SUPROOM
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
