"""s8t494 ROOMEXIT (switch roomexit): out of a closed-off room by its door before a walk on the ground map starts.
FACT [V server round 2026-12-21 17:19 FH Alpenfestung]: men respawn inside the gun room of the Lumbermill (35 open cells, walls all round on the walking map, the real door known to the building map only). Travel to a
point leaves it by a building link; a walk to a window or a guard spot has no links: Nav.path_to finds nothing, the old fallback started from the nearest cell that has a way - behind the wall. bot52 pushed at the south
wall for 20 s (5 STUCKPOS), bot37 'no walking route' three times, then the same wall.
At the door he goes on to the first open cell outside (OUT_S at most) [V round 17:43 bot20: 'there' 1 m before the door, no route from the doorstep either, moved aside back into the room, every 20 s].
RULE [D]: a walk that found no route, by a man on the building map whose open ground (4-connected, no links) ends within ROOM_N cells: the building map takes him to the nearest street door with open ground outside that
room; then the walk is planned again. Nothing found = as before. Not tried again within COOL_S; MAX_S at most."""
import math
try:
    from .switches import flag as _f
except ImportError:
    from switches import flag as _f
ON = _f("roomexit", True)
ROOM_N, MAX_S, COOL_S, STALE_S, GRID_S, OUT_S, OUT_R = 400, 20.0, 15.0, 1.0, 20.0, 4.0, 2


# s8t509 GUNOUT (switch gunout). FACT [V 7 server rounds on Amiens: 17 of 358 men who left a gun stood jammed at it, 229 s in all, up to 39 s each; places (908,736), (1444,1140), (1017,811) in 4-6 rounds]: guns inside a
# trench wall / a house are reached over the building map; getting up, the man stands in a blocked cell of the walking map, whose nearest open cell lies beyond the wall. The building rescue took him out, but only after 3
# jams within 9 s, and a side step between them started the count anew. RULE [D]: for GUNOUT_S after leaving a seat, in a blocked cell and on the building map, the first jam is enough.
GUNOUT_ON, GUNOUT_S = _f("gunout", True), 15.0


def jams_needed(ctx, nav, n3, i, b, now, n):
    """how many jams at one spot call the building rescue: n, or 1 for a man who just got up from a gun inside a wall"""
    t = (getattr(ctx, "seat_left", None) or {}).get(i)
    if not GUNOUT_ON or t is None or not 0.0 <= now - t <= GUNOUT_S: return n
    k = nav._k(b["x"], b["z"])
    if k is None or not nav.grid[k] or n3.on_map(b) is None: return n
    ctx.inc("rescue_gunout"); return 1


def room(nav, x, z, n=ROOM_N):
    """the open cells a man at (x, z) can walk to without links, None = more than n of them (no room) or none"""
    best = None   # the open cell nearest to him by distance (pressed at a wall: his side of it; open_k goes by scan order)
    for ox in (-1, 0, 1):
        for oz in (-1, 0, 1):
            k = nav._k(x + ox, z + oz)
            if k is None or nav.grid[k]: continue
            d = math.hypot(math.floor(x + ox) + 0.5 - x, math.floor(z + oz) + 0.5 - z)
            if best is None or d < best[0]: best = (d, k)
    if best is None: return None
    k0 = best[1]
    g, w = nav.grid, nav.w; seen = {k0}; st = [k0]; m = len(g)
    while st:
        c = st.pop()
        for q in (c + 1, c - 1, c + w, c - w):
            if 0 <= q < m and q not in seen and not g[q]:
                seen.add(q); st.append(q)
                if len(seen) > n: return None
    return seen


class RoomExit:
    def __init__(self, ctx, nav, nav3d, team, drive, stop):
        """team(i); drive(i, b, pl, now): one mover step; stop(i): stand"""
        self.ctx, self.nav, self.n3, self.team, self.drive, self.stop = ctx, nav, nav3d, team, drive, stop; self.run, self.cool, self.ex = {}, {}, {}

    def exits(self, cells):
        """street doors whose open ground lies outside the room; kept GRID_S per room"""
        nv, G = self.nav, self.n3.pg; out = set(); ex = getattr(self.n3, "exits", None) or (); w = nv.w
        c_ = self.__dict__.get("_xz")
        if c_ is None or c_[0] is not ex: c_ = self._xz = (ex, [(u, G.p(u)[0], G.p(u)[2]) for u in ex])
        x0, x1 = nv.x0 + min(k % w for k in cells) - 2, nv.x0 + max(k % w for k in cells) + 3; z0, z1 = nv.z0 + min(cells) // w - 2, nv.z0 + max(cells) // w + 3
        for u, x, z in c_[1]:
            if not (x0 <= x <= x1 and z0 <= z <= z1): out.add(u); continue   # not at this room: open ground of its own (attach_doors)
            for ox, oz in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                k = nv._k(x + ox, z + oz)
                if k is not None and not nv.grid[k] and k not in cells: out.add(u); break
        return out

    def outside(self, cells, x, z):
        """the middle of the open cell outside the room nearest to the door at (x, z)"""
        nv = self.nav; best = None
        for ox in range(-OUT_R, OUT_R + 1):
            for oz in range(-OUT_R, OUT_R + 1):
                k = nv._k(x + ox, z + oz)
                if k is None or nv.grid[k] or k in cells: continue
                px, pz = math.floor(x + ox) + 0.5, math.floor(z + oz) + 0.5; d = math.hypot(px - x, pz - z)
                if best is None or d < best[0]: best = (d, px, pz)
        return best[1:] if best else None

    def start(self, i, b, now):
        """a walk found no route: -> True when he is in a closed-off room and now on his way to its door"""
        if not ON or i in self.run or now < self.cool.get(i, 0.0): return i in self.run
        G = getattr(self.n3, "pg", None); t = self.team(i)
        if G is None or t not in (1, 2) or b.get("y") is None: return False
        self.cool[i] = now + COOL_S; s = self.n3.on_map(b)
        if s is None: return False
        c = room(self.nav, b["x"], b["z"])
        if c is None: self.ctx.inc("roomexit_open"); return False
        key = min(c); e = self.ex.get(key)
        if e is None or now - e[0] > GRID_S: e = self.ex[key] = (now, self.exits(c))
        raw = G.to_exit(s, blocked=self.n3.blk(t), exits=e[1]) if e[1] else None
        if not raw or len(raw) < 2: self.ctx.inc("roomexit_none"); return False
        L_ = sum(math.dist(G.p(a), G.p(d)) for a, d in zip(raw, raw[1:]))   # s8t509: a way of 106 m (w560, w562 Broodseinde) had 20 s and was given up half-way every time
        q = G.p(raw[-1]); self.n3.leave(i, now, "room"); self.ctx.inc("roomexit_start")
        self.run[i] = dict(t0=now, max=max(MAX_S, 8.0 + L_ / 2.5), last=now, sol=b.get("sol"), goal=(q[0], q[1], q[2]), cells=c, out=self.outside(c, q[0], q[2]), pl=dict(state="BLKEXIT", t0=now, target=None))
        if self.ctx.stats.get("roomexit_start", 0) <= 40: self.ctx.log(f"ROOMEXIT bot{i} in a closed-off room of {len(c)} cells at ({b['x']:.1f},{b['z']:.1f}): no way on the ground map -> door ({q[0]:.1f},{q[2]:.1f}) {sum(math.dist(G.p(a), G.p(d)) for a, d in zip(raw, raw[1:])):.0f} m by the building map")
        return True

    def end(self, i, now, why):
        r = self.run.pop(i, None)
        if r is None: return
        self.n3.leave(i, now, "room"); self.stop(i); self.ctx.inc("roomexit_" + why)
        if self.ctx.stats.get("roomexit_" + why, 0) <= 20: self.ctx.log(f"ROOMEXIT bot{i} {why} after {now - r['t0']:.1f} s")

    def step(self, i, b, now):
        """-> True while the building map drives him"""
        r = self.run.get(i)
        if r is None: return False
        if r["sol"] != b.get("sol") or now - r["last"] > STALE_S: self.end(i, now, "dropped"); return False   # respawned / another task had him
        r["last"] = now
        if now - r["t0"] > r.get("max", MAX_S): self.end(i, now, "timeout"); return False
        if "tout" in r:   # past the door: straight on to the open ground
            k = self.nav._k(b["x"], b["z"]); there = k is not None and not self.nav.grid[k] and k not in r["cells"]
            if there or now - r["tout"] > OUT_S: self.end(i, now, "done" if there else "door"); return False
            if not r.get("thru") and math.hypot(r["goal"][0] - b["x"], r["goal"][2] - b["z"]) < 0.4: r["thru"] = True   # through the middle of the door first ('DONE' comes up to 1 m before it)
            r["pl"]["orb_mv"] = now + 0.5; r["pl"]["target"] = r["out"] if r.get("thru") else (r["goal"][0], r["goal"][2]); self.drive(i, b, r["pl"], now); return True
        t = self.n3.step(i, b, r["pl"], now, self.team(i), goal=r["goal"])
        if t == "DONE" and r["out"] is not None:
            self.n3.leave(i, now, "room"); self.stop(i); r["tout"] = now; r["pl"] = dict(state="BLKEXIT", t0=now, target=None, arrive_m=0.3); return True
        if t in ("DONE", "GROUND", "OLD"): self.end(i, now, "done" if t == "DONE" else "ground"); return False
        if t: r["pl"]["target"] = t; self.drive(i, b, r["pl"], now)
        else: self.stop(i)
        return True
