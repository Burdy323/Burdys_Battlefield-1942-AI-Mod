"""v59z69 STRIP SURVEY (USER 2026-11-11: 'make sure everything we are building now off of the player replays is built into the mod so future map
generations already assume these kind of paths, know where to jump'). FACTS [V replay d8hmhsud5e vs the Tobruk walking map]: of the 8244 blocked
cells the players walked, 6030 lie 1 cell from open ground and 5297 in strips of blocked cells <= 3 cells wide between open cells; 305 of the
468 cells they only jumped over lie in such strips; of the 15392 thin-strip cells within 2 m of walked ground 5602 were walked or jumped. The
walking map comes from the game's own AI path map: it blocks what the game's bots cannot WALK - narrow gaps, sandbag rows, low obstacles.
What the replay showed for one map this module finds on EVERY map with the game's collision rays, while the round runs:
- scan (sliced): every strip of 1..W_MAX blocked cells between two open cells along the 4 axes of the walking map as loaded (nav.grid0);
- probe the strips near living bots, PEND_N at a time: 1) down rays: the floor under both ends and under every strip cell (an end that does
  not stand on the terrain itself - a building floor, a deck, under a low roof - = 'w': the 2D map cannot tell the storey; ends differing by
  more than SLOPE_MAX x their distance, or a strip cell more than DITCH_M below them = 'w'); 2) rays end to end at knee / jump-clear height on
  three lines (centre, +-LAT_M) and at ankle / chest / head height on the centre line:
  nothing hit = 'g' (a gap the path map closed), only ankle / knee rays hit an OBJECT = 'j' (a low obstacle: jump, rise 0.92 m [V REFERENCE]; replay
  jumps carry a median 5.2 m and start a median 0.9 m before the obstacle [V d8hmhsud5e, 328 obstacle jumps]), else 'w' (wall);
  a soldier body in a ray = asked again later; a parked vehicle reads as 'w' (the strip stays closed - the safe side);
- results -> Maps/<level>/strip_survey.json ('res' strip -> code, 'cells' of g / j strips). At the NEXT start navauto / the bake open those
  cells (not cells the bots learned blocked) and the mover gets a jump link in both directions over every 'j' strip.
[U] until a game test: whether every obstacle that stops a soldier is hit by these rays (barbed wire, thin beams). SURVEYCHECK logs how the
codes agree with the cells replay players walked / jumped; two bot stuck events on an opened cell block it again (learned_blocks)."""
import os, json, math
from .core import BODY_VT
from . import navfile   # s8t501 NAVPACK
W_MAX, AXES = 3, ((1, 0), (0, 1))   # [D] strips up to 3 cells: 64 % of the walked blocked cells [V]. v59z70: the 2 grid axes only - a diagonal strip's side
# rays clip the corner cells beside it, and a diagonal step needs both of those open anyway (no corner cutting), where the axis strips see it
SCAN_PER_TICK, PEND_N, QUEUE_MAX, NEAR_BUCKET, RAY_WAIT_S = 250, 3, 8, 64, 1.0   # [D] scan slices <= 2.6 ms [V Tobruk 35258 strips, 250 slices]; 3 strips in flight (<= 27 rays of the 64 per tick), none while 8+ rays wait
H_ANKLE, H_KNEE, H_CLEAR, H_CHEST, H_HEAD, LAT_M = 0.15, 0.4, 0.85, 1.3, 1.75, 0.35   # knee / clear = move.py's stuck-jump rays [V v51d HJUMP]; LAT_M [D] body half width
DOWN_UP_M, DOWN_LEN_M = 2.0, 6.0   # [D] floor rays start 2 m above the terrain height (under a roof of 2 m+) and reach 4 m below it
SLOPE_MAX, DITCH_M = 0.73, 0.6   # floor difference of the two ends per metre between them = 36 deg, the walking map's own slope limit (tools/navslope.py); v59z70 [V sim with
# the replay world model]: 107 of 110 strips players WALKED that read 'wall' failed the old 0.35 - their slopes 0.36-0.66, none over 0.73. DITCH_M [D]: a strip cell this far below both ends

def strip_cells(key):
    ax, az, bx, bz = (int(q) for q in key.split(","))
    n = max(abs(bx - ax), abs(bz - az)); sx, sz = (bx - ax) // n, (bz - az) // n
    return [(ax + sx * k, az + sz * k) for k in range(1, n)]

class Survey:
    def __init__(self, ctx, nav, lvl):
        self.ctx, self.nav = ctx, nav; self.path = os.path.join(lvl, "strip_survey.json"); self.lvl = lvl
        self.sig = [nav.x0, nav.z0, nav.w, nav.h]; g = None
        try:   # the walking map before any learned cell: <nav>_prelearn.bin (kept by the first bake, tools/navlearn_auto.py), else the map as loaded
            import struct
            with navfile.opened(nav.path[:-4] + "_prelearn.bin") as fh:
                n = struct.unpack("<I", fh.read(4))[0]; m = json.loads(fh.read(n))
                if [m["x0"], m["z0"], m["w"], m["h"]] == self.sig: g = fh.read(nav.w * nav.h)
        except (OSError, ValueError, KeyError): g = None
        if g is None or len(g) != nav.w * nav.h: g = getattr(nav, "grid0", None) or bytes(nav.grid)
        self.grid = bytes(g).translate(bytes([0]) + bytes([1]) * 255)
        try: d = json.load(open(self.path))
        except (OSError, ValueError): d = {}
        # v59z90: results are keyed by world cells - they stay valid when the walking-map box only GREW (tools/buildnav3.py box_ver 2 takes the
        # spawn points in): the old box inside the new one counts as the same map
        so_ = d.get("sig")
        grew_ = isinstance(so_, list) and len(so_) == 4 and so_ != self.sig and so_[0] >= self.sig[0] and so_[1] >= self.sig[1] \
            and so_[0] + so_[2] <= self.sig[0] + self.sig[2] and so_[1] + so_[3] <= self.sig[1] + self.sig[3]
        self.res = dict(d.get("res") or {}) if (so_ == self.sig or grew_) else {}
        try: self.hw = set(json.load(open(os.path.join(lvl, "human_walk.json"))).get("cells") or {})   # v59z72: strips players walked are probed first
        except (OSError, ValueError): self.hw = set()   # (a walked cell opens only once the rays confirm it - brainlib/navrules.py)
        # v59z175 STRIP PRIOR (USER 2026-11-22: 'Build the new-map strip prior from the shared object data'; [V tools/tplprior.py hold-one-map-out]: gap / jump
        # strip cells carry between maps through the static object templates - 36 % of the predicted cells right, 13 % of a map's strip cells found, at
        # (2 instances, 5 %)): strips through Maps/<key>/strip_prior.json cells are probed right after the replay-walked ones; the rays still decide
        # every code (a wrong prediction costs one probe) [D]
        try: self.prior = set(json.load(open(os.path.join(lvl, "strip_prior.json"))).get("cells") or {})
        except (OSError, ValueError): self.prior = set()
        self.todo_pr = {}; self.prior_keys = set(); self.nprior = 0
        self.todo_p = {}
        self.n0 = len(self.res); self.todo = {}; self.ntodo = 0; self.pend = []; self.scan = self._scan(); self.rr = 0; self.done_scan = False; self.nfound = 0
    def _open(self, gx, gz): return 0 <= gx < self.nav.w and 0 <= gz < self.nav.h and not self.grid[gz * self.nav.w + gx]
    def _scan(self):
        g, w, h, nv = self.grid, self.nav.w, self.nav.h, self.nav; n = 0; sz = w * h
        G = int.from_bytes(g, "little"); full = (1 << (8 * sz)) - 1
        for dx, dz in AXES:
            s = dx + dz * w   # candidates in one pass of big-integer logic: blocked cells whose neighbour one step back is open (row wrap checked below)
            cand = ((G & ~((G << (8 * s)) if s > 0 else (G >> (-8 * s)))) & full).to_bytes(sz, "little"); k = -1
            yield None
            while True:
                k = cand.find(b"\x01", k + 1)
                if k < 0: break
                gx, gz = k % w, k // w; n += 1
                if n % SCAN_PER_TICK == 0: yield None
                if not self._open(gx - dx, gz - dz): continue          # this cell is the first blocked one after an open cell A
                m = next((j for j in range(1, W_MAX + 1) if self._open(gx + dx * j, gz + dz * j)), None)
                if m is None: continue
                ax, az, bx, bz = gx - dx + nv.x0, gz - dz + nv.z0, gx + dx * m + nv.x0, gz + dz * m + nv.z0
                key = f"{ax},{az},{bx},{bz}"
                if key in self.res: continue
                sc_ = [f"{c[0]},{c[1]}" for c in strip_cells(key)]
                if self.hw and any(q in self.hw for q in sc_): q_ = self.todo_p
                elif self.prior and any(q in self.prior for q in sc_): q_ = self.todo_pr; self.prior_keys.add(key); self.nprior += 1   # v59z175
                else: q_ = self.todo
                q_.setdefault((ax // NEAR_BUCKET, az // NEAR_BUCKET), []).append(key); self.ntodo += 1; self.nfound += 1
        self.done_scan = True
        self.ctx.log(f"SURVEY scan done: {self.nfound} thin strips left to probe on this map ({self.n0} known from earlier rounds), {self.nprior} of them through strip-prior cells (probed first after replay-walked ones)")
    def _floor0(self, x, z, b):
        T = getattr(self.ctx, "terr", None); hT = T.h_in(x, z) if T is not None else None
        return hT if hT is not None else b["y"] - 1.0
    def tick(self, now):
        if self.scan is not None:
            try: next(self.scan)
            except StopIteration: self.scan = None
        ctx = self.ctx
        for p in list(self.pend):
            if ctx.ray_ready(p["gm"]): self.pend.remove(p); self._reply(p, ctx.ray_take(p["gm"]), now)
            elif now - p["t"] > RAY_WAIT_S: self.pend.remove(p); ctx.ray_take(p["gm"]); self._requeue(p["key"]); ctx.inc("survey_timeout")
        if len(self.pend) >= PEND_N or not (self.todo or self.todo_p or self.todo_pr) or len(ctx.__dict__.get("rq") or ()) + len(ctx.__dict__.get("rq2") or ()) > QUEUE_MAX: return   # s8t334 review: + the searches' queue (core.RAY_PRIO)
        bots = [(i, b) for i, b in ctx.bots.items() if b.get("kind") == 2 and b.get("x") is not None and b.get("veh") in (None, "0x00000000", "0")]
        if not bots: return
        self.rr += 1; bi, b = bots[self.rr % len(bots)]; cx, cz = int(b["x"]) // NEAR_BUCKET, int(b["z"]) // NEAR_BUCKET; key = None
        for td in (self.todo_p, self.todo_pr, self.todo):
            for ox, oz in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                L = td.get((cx + ox, cz + oz))
                if L:
                    key = L.pop(); self.ntodo -= 1
                    if not L: td.pop((cx + ox, cz + oz), None)
                    break
            if key is not None: break
        if key is None: return
        ax, az, bx, bz = (int(q) for q in key.split(","))
        pts = {"a": (ax, az), "b": (bx, bz)}; pts.update({f"m{j}": c for j, c in enumerate(strip_cells(key))})
        y0 = {nm: self._floor0(c[0] + 0.5, c[1] + 0.5, b) + DOWN_UP_M for nm, c in pts.items()}
        gm = ctx.ray_submit({nm: (bi, (c[0] + 0.5, y0[nm], c[1] + 0.5), (0.0, -DOWN_LEN_M, 0.0)) for nm, c in pts.items()})
        self.pend.append(dict(key=key, st=1, gm=gm, t=now, y0=y0, bi=bi)); ctx.inc("survey_rays", len(pts))
    def _requeue(self, key):
        ax, az = (int(q) for q in key.split(",")[:2]); self.todo.setdefault((ax // NEAR_BUCKET, az // NEAR_BUCKET), []).insert(0, key); self.ntodo += 1
    def _set(self, key, code):
        self.res[key] = code; self.ctx.inc("survey_" + code)
        if key in self.prior_keys: self.ctx.inc("survey_prior_" + code)   # v59z175: how often the prior's strips really are gaps / jumps
    def _reply(self, p, r, now):
        ctx = self.ctx; key = p["key"]; ax, az, bx, bz = (int(q) for q in key.split(","))
        if any(v is not None and v[2] == BODY_VT for v in r.values()): self._requeue(key); ctx.inc("survey_body"); return
        if p["st"] == 1:
            if any(v is None for v in r.values()): self._requeue(key); return
            if any(not v[0] for v in r.values()): self._set(key, "w"); ctx.inc("survey_nofloor"); return
            if r["a"][0] != 2 or r["b"][0] != 2: self._set(key, "w"); ctx.inc("survey_objfloor"); return   # [D] only ends standing on the TERRAIN (no floor / roof / deck: the 2D map cannot tell the storey)
            fl = {nm: p["y0"][nm] - v[1] for nm, v in r.items()}; ya, yb = fl["a"], fl["b"]
            dx, dz = bx - ax, bz - az; L = math.hypot(dx, dz)
            if abs(ya - yb) > SLOPE_MAX * L: self._set(key, "w"); ctx.inc("survey_step"); return
            if any(nm[0] == "m" and v < min(ya, yb) - DITCH_M for nm, v in fl.items()): self._set(key, "w"); ctx.inc("survey_ditch"); return
            px, pz = -dz / L * LAT_M, dx / L * LAT_M; bi = p["bi"]; req = {}
            for nm, o in (("l", -1.0), ("c", 0.0), ("r", 1.0)):
                for hn, hh in (("k", H_KNEE), ("j", H_CLEAR)):
                    req[nm + hn] = (bi, (ax + 0.5 + px * o, ya + hh, az + 0.5 + pz * o), (dx, yb - ya, dz))
            for nm, hh in (("an", H_ANKLE), ("ch", H_CHEST), ("hd", H_HEAD)): req[nm] = (bi, (ax + 0.5, ya + hh, az + 0.5), (dx, yb - ya, dz))
            self.pend.append(dict(key=key, st=2, gm=ctx.ray_submit(req), t=now)); ctx.inc("survey_rays", len(req)); return
        if any(v is None for v in r.values()): self._requeue(key); return
        hit = {k_: bool(v[0]) for k_, v in r.items()}; obj = {k_: v[0] == 1 for k_, v in r.items()}
        # v59z70 (sim with the replay world model [V]: of the strips players WALKED 356 read 'jump' - the ankle / knee rays, straight from floor to
        # floor, cut the TERRAIN where the ground bulges between the ends): at ankle / knee height only an OBJECT is an obstacle (kind 1); the
        # ground itself is walked (its slope is the map's slope layer). At clear / chest / head height terrain still counts (a bank).
        knee = obj["lk"] or obj["ck"] or obj["rk"] or obj["an"]; high = hit["lj"] or hit["cj"] or hit["rj"] or hit["ch"] or hit["hd"]
        if not knee and (hit["lk"] or hit["ck"] or hit["rk"] or hit["an"]): self.ctx.inc("survey_terrain_low")
        self._set(key, "w" if high else "j" if knee else "g")
    def save(self):
        """merge into strip_survey.json; -> (strips known, new this run, g, j, w) and the SURVEYCHECK line when replay cells exist"""
        if len(self.res) == self.n0: return None
        cells = cells_of(self.res)
        d = {"note": "v59z69 brainlib/survey.py: thin blocked strips probed with game rays: res 'ax,az,bx,bz' (open end cells) -> g gap / j jump / w wall; cells = blocked cells of g / j strips",
             "sig": self.sig, "res": self.res, "cells": cells}
        try:
            tmp = self.path + ".tmp"; json.dump(d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.path)
        except OSError as e: self.ctx.log(f"SURVEY write failed {e!r}"); return None
        c = {q: sum(1 for v in self.res.values() if v == q) for q in "gjw"}
        s_ = self.ctx.stats; pr_ = f" | strip-prior strips probed: gap {s_.get('survey_prior_g', 0)} jump {s_.get('survey_prior_j', 0)} wall {s_.get('survey_prior_w', 0)}" if self.prior_keys else ""
        self.ctx.log(f"SURVEY {len(self.res)} strips probed in all (+{len(self.res) - self.n0} this run, {self.ntodo} to go{'' if self.done_scan else ', scan unfinished'}): gap {c['g']}, jump {c['j']}, wall {c['w']}; asked again: soldier in a ray {self.ctx.stats.get('survey_body', 0)}, no reply {self.ctx.stats.get('survey_timeout', 0)} -> {self.path}{pr_}")
        try:   # agreement with what replay players did (levels with replay data)
            hw = set((json.load(open(os.path.join(self.lvl, "human_walk.json"))).get("cells") or {}))
            hj = set((json.load(open(os.path.join(self.lvl, "human_jumps.json"))).get("cells") or {}))
        except (OSError, ValueError): hw = hj = None
        if hw is not None:
            cw = {q: 0 for q in "gjw"}; cj = {q: 0 for q in "gjw"}
            for key, code in self.res.items():
                cs = [f"{x},{z}" for x, z in strip_cells(key)]
                if all(q in hw for q in cs): cw[code] += 1
                elif all(q in hj or q in hw for q in cs): cj[code] += 1
            self.ctx.log(f"SURVEYCHECK strips whose blocked cells replay players WALKED: gap {cw['g']} jump {cw['j']} wall {cw['w']} | strips they crossed with a JUMP: gap {cj['g']} jump {cj['j']} wall {cj['w']}")
        self.n0 = len(self.res); return len(self.res), c

def cells_of(res):
    """'x,z' -> 'g' | 'j' for the cells of gap / jump strips; v59z72: a cell that ANY strip through it reads as wall is left out (a cell can be
    clear along one axis and hold an object across the other - s8t141 [V]: 42 of the 44 probed stuck spots had a 'wall' strip)"""
    cells = {}; wall = set()
    for key, code in res.items():
        if code in ("g", "j"):
            for x, z in strip_cells(key): cells[f"{x},{z}"] = "j" if (code == "j" or cells.get(f"{x},{z}") == "j") else "g"
        else:
            for x, z in strip_cells(key): wall.add(f"{x},{z}")
    for k in wall: cells.pop(k, None)
    return cells
def load_cells(lvl):
    """strip_survey.json cells {'x,z': 'g' | 'j'} (navauto / navlearn bake) or {}"""
    try: return json.load(open(os.path.join(lvl, "strip_survey.json"))).get("cells") or {}
    except (OSError, ValueError): return {}
def load_links(lvl):
    """jump links (take-off x, z, direction x, z, key) in both directions over every 'j' strip; take-off = the centre of the open end cell"""
    try: res = json.load(open(os.path.join(lvl, "strip_survey.json"))).get("res") or {}
    except (OSError, ValueError): return []
    out = []
    from . import navrules as _nr   # v59z100: no link across a fence object (unless a player jumped it there) and none that failed for good
    fence = _nr.fence_cells(lvl); bad = _nr.jump_failed(lvl)
    try: hj = json.load(open(os.path.join(lvl, "human_jumps.json"))).get("cells") or {}
    except (OSError, ValueError): hj = {}
    for key, code in res.items():
        if code != "j": continue
        if fence and any(f"{x},{z}" in fence and not hj.get(f"{x},{z}") for x, z in _nr.strip_cells(key)): continue
        ax, az, bx, bz = (int(q) for q in key.split(",")); dx, dz = bx - ax, bz - az; L = math.hypot(dx, dz)
        if f"s{key}" not in bad: out.append((ax + 0.5, az + 0.5, dx / L, dz / L, f"s{key}"))
        if f"s{bx},{bz},{ax},{az}" not in bad: out.append((bx + 0.5, bz + 0.5, -dx / L, -dz / L, f"s{bx},{bz},{ax},{az}"))
    return out
