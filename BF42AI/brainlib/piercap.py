"""s8t460 PIERCAP - taking a point that stands on a raised deck over the water (a pier) from under the deck.

USER 2026-12-18 (FH Tarawa 23:41 round): 'Study my cap of the pier with the LVT4. Bots should exhibit similar behavior - I drove up to the
point, everyone got out, I hid under the pier whilst I capped the pier. Quick and effective.'

FACTS [V replay_20261217-234148 + bf42brain.log 23:41-23:57 + the Tarawa maps; scratchpad t460/pier.py, near.py, piermap.py]:
- the Pier point stands ON the pier deck at (1406.2, 63.68, 1092.8), radius 15, timeToGetControl 10 (Conquest/ControlPointTemplates.con);
- the player drove LVT4 3949 along the reef and stopped it in 1.6-1.9 m of water beside the deck's west edge, 8.5 m from the point (23:52:03);
  the 5 bots aboard got out (23:52:08.9) and stood 11.5-13 m from the point, the player got out (23:52:10.6), swam 4 m and stood on the sand
  under the deck at (1400.5-1403.5, 61.7-62.1, 1088.9-1090.1), 4-6 m from the point; the point went neutral at 23:52:10.3 and Allied at
  23:52:20.2 - men inside the radius in a vehicle or under the deck count;
- under the deck the building map has ground nodes (sand 0-0.6 m under the water at x 1401-1406, z 1081-1092); the walking map knows only
  the deck's top there (its deck cells) and blocks the pile line at x 1398-1401;
- bot LVT4s sent to the Pier stopped at APCDECK's goal 14 m from the point (the ring nearest the vehicle, at the radius' edge) - bot6's
  LVT4 sat at 15.6 m (23:43:54-23:44:25) and went back for troops; men who got out beside the deck swam on toward other goals.

RULES [D] (switch piercap; 0 = none of it): for a point that stands on a raised deck (a walking-map deck cell within 4 m, as APCDECK) the
capture spots are the building-map ground nodes under the deck (floor between the water level - WADE_M and the water level + 1.5 m, a
floor 2-8 m over them) within the point's radius - IN_M in 3D, on open walking-map cells; a man of a team that may take the point, below
the deck, within its radius (or with it as his objective within NEAR_M of the radius) walks or swims straight to the nearest free spot,
crouches there and fights from it (fight.begin with a fixed pose, as a window spot) until his team holds the point or MAX_S; a spot he
cannot reach (STALL_M in STALL_S) is skipped (3 tries, then he holds where he is inside the radius). The landing-craft side (crew.py
_deck_cp_goal / apc_mission / passenger): the APC parks beside the deck within the radius and everyone gets out, the driver too.
"""
import math

WADE_M, IN_M, NEAR_M, MAX_S, COOL_S, CHECK_S = 0.9, 2.5, 10.0, 90.0, 60.0, 0.5   # [D]
ARRIVE_M, STALL_S, STALL_M, TRIES, GAP_M, MAX_N = 1.0, 4.0, 1.0, 3, 1.5, 8   # [D]
FROM = (None, "OBJ", "OBJHOLD", "HOLD", "MOVE", "NOCOVER", "HUNT", "BREAK", "CAPHOLD")   # plans a capture hold may take over (no fights, boarding, repairs...)


class PierCap:
    def __init__(self, ctx, nav, nav3d, cps, team_of, capturable, cp_only, mover, fighter, perc, release, mv_stop, ctl_ms, ypos=None):
        self.ctx, self.nav, self.nav3d, self.cps, self.team_of = ctx, nav, nav3d, cps, team_of
        self.capturable, self.cp_only, self.mover, self.fighter, self.perc = capturable, cp_only or {}, mover, fighter, perc
        self.release, self.mv_stop, self.ctl_ms = release, mv_stop, ctl_ms
        self.hold = {}; self.cool = {}; self.chk = {}; self.pts = {}
        self._build(ypos or {})

    # ---- capture spots, once per point ----
    def _deck_point(self, x, z):
        nv = self.nav; dk = getattr(nv, "deck", None)
        return bool(dk) and any(nv._k(x + dx, z + dz) in dk for dx in range(-4, 5) for dz in range(-4, 5) if dx * dx + dz * dz <= 16)

    def _build(self, ypos):
        nv = self.nav; G = getattr(self.nav3d, "pg", None)
        if nv is None or G is None or not getattr(nv, "deck", None) or nv.wl is None: return
        for n, c in (nv.cps or {}).items():
            if self.capturable is not None and n not in self.capturable: continue
            cx, cz = c[0], c[1]; rad = c[2] if len(c) > 2 and c[2] else 15.0
            if not self._deck_point(cx, cz): continue
            cy = ypos.get(n)
            if cy is None:
                k = nv._k(cx, cz); cy = nv.deck.get(k) if k is not None else None
            if cy is None: continue
            sp = self._spots(G, cx, cy, cz, rad)
            self.pts[n] = dict(x=cx, y=cy, z=cz, rad=rad, spots=sp)
            self.ctx.log(f"PIERCAP {n} at ({cx:.0f},{cy:.1f},{cz:.0f}) stands on a raised deck: {len(sp)} capture spots under it within its {rad:.0f} m radius"
                         + (f", nearest the point ({sp[0][0]:.1f},{sp[0][1]:.1f},{sp[0][2]:.1f}) {sp[0][3]:.1f} m" if sp else " - none, no capture hold there"))
            self.ctx.inc("piercap_points"); self.ctx.inc("piercap_spots", len(sp))

    def _spots(self, G, cx, cy, cz, rad):
        nv = self.nav; wl = nv.wl; out = []; per = max(1, int(round(1.0 / G.g)))
        for ix in range(int(cx - rad), int(cx + rad) + 1):
            for iz in range(int(cz - rad), int(cz + rad) + 1):
                if math.hypot(ix + 0.5 - cx, iz + 0.5 - cz) > rad: continue
                k = nv._k(ix + 0.5, iz + 0.5)
                if k is None or nv.grid[k]: continue   # (an open walking-map cell: no building rescue there)
                g0i, g0j = int(math.floor(ix / G.g)), int(math.floor(iz / G.g)); ys = []
                for di in range(per):
                    for dj in range(per):
                        for q in G.cell.get((g0i + di, g0j + dj), ()):
                            fy = G.xyz[3 * q + 1]
                            if wl - WADE_M <= fy <= wl + 1.5: ys.append(fy)
                if not ys: continue
                ys.sort(); fy = ys[len(ys) // 2]
                if not self._roof(G, ix + 0.5, iz + 0.5, fy): continue
                d3 = math.dist((ix + 0.5, fy + 1.0, iz + 0.5), (cx, cy, cz))
                if d3 <= rad - IN_M: out.append((ix + 0.5, fy, iz + 0.5, d3))
        out.sort(key=lambda s: s[3]); return out

    @staticmethod
    def _roof(G, x, z, fy):
        gi, gj = round(x / G.g), round(z / G.g); rr = int(math.ceil(1.25 / G.g))
        for di in range(-rr, rr + 1):
            for dj in range(-rr, rr + 1):
                for q in G.cell.get((gi + di, gj + dj), ()):
                    if fy + 2.0 <= G.xyz[3 * q + 1] < fy + 8.0: return True
        return False

    def has_spots(self, n):
        p = self.pts.get(n); return bool(p and p["spots"])

    # ---- the men ----
    def _foe_point(self, n, t):
        own = self.cps.owner if self.cps is not None else {}
        o = own.get(n)   # s8t461 (log 12:31:20: bot45 t1 took a hold of the Pier 'was None' - its owner not read yet - and it ended 'point taken after 0 s'): a known owner only
        return o is not None and o != t and self.cp_only.get(n) in (None, 0, t)

    def want(self, i, b, pl, now):
        """-> the deck point bot i should hold the capture of now, or None"""
        t = self.team_of(i)
        if t not in (1, 2) or b.get("y") is None or b.get("x") is None: return None
        if (pl.get("state") if pl else None) not in FROM: return None
        for n, p in self.pts.items():
            if not p["spots"] or not self._foe_point(n, t) or self.cool.get((i, n), 0.0) > now: continue
            d2 = math.hypot(b["x"] - p["x"], b["z"] - p["z"])
            if d2 > p["rad"] + NEAR_M or b["y"] > p["y"] - 1.0: continue   # on the deck's top: the normal objective walk
            inside = math.dist((b["x"], b["y"], b["z"]), (p["x"], p["y"], p["z"])) <= p["rad"] - 0.5
            if not (inside or (pl and pl.get("cp") == n)): continue
            if sum(1 for h in self.hold.values() if h["n"] == n) >= MAX_N: self.ctx.inc("piercap_full"); continue
            return n
        return None

    def _pick(self, i, b, n, bad):
        p = self.pts[n]; taken = [h["spot"] for j, h in self.hold.items() if j != i and h["n"] == n and h.get("spot")]
        best = None
        for s in p["spots"]:
            if (s[0], s[2]) in bad or any(math.hypot(s[0] - q[0], s[2] - q[2]) < GAP_M for q in taken): continue
            d = math.hypot(s[0] - b["x"], s[2] - b["z"])
            if best is None or d < best[0]: best = (d, s)
        return best[1] if best else None

    def _end(self, i, why, now, cool=True):
        h = self.hold.pop(i, None)
        if h is None: return
        if cool: self.cool[(i, h["n"])] = now + COOL_S
        pl = self.ctx.plan.get(i)
        if pl and pl.get("state") == "CAPHOLD": self.release(i); self.ctx.plan.pop(i, None)
        self.ctx.inc("piercap_end_" + why.split()[0])
        if self.ctx.rn("piercap_log") < 120: self.ctx.inc("piercap_log"); self.ctx.log(f"PIERCAP bot{i} ends the capture hold of {h['n']}: {why} after {now - h['t0']:.0f} s")

    def step(self, i, b, pl, now):
        """-> True when it drove bot i this tick (the main loop goes on to the next bot)"""
        h = self.hold.get(i)
        if h is not None and h["sol"] != b.get("sol"): self._end(i, "died", now, cool=False); h = None
        t = self.team_of(i)
        if h is not None:
            if not self._foe_point(h["n"], t): self._end(i, "point taken", now, cool=False); return False
            if now - h["t0"] > MAX_S: self._end(i, "timeout", now); return False
            st = pl.get("state") if pl else None
            if st not in FROM: self.ctx.inc("piercap_other_plan"); return False   # a fight / dodge / boarding runs; the hold goes on after it
        else:
            if now - self.chk.get(i, -1e9) < CHECK_S: return False
            self.chk[i] = now
            n = self.want(i, b, pl, now)
            if n is None: return False
            sp = self._pick(i, b, n, ())
            p = self.pts[n]
            if sp is None:
                if math.dist((b["x"], b["y"], b["z"]), (p["x"], p["y"], p["z"])) > p["rad"] - 0.5: self.cool[(i, n)] = now + COOL_S; return False
                sp = (b["x"], b["y"] - 1.0, b["z"], 0.0)
            h = self.hold[i] = dict(n=n, spot=sp, t0=now, sol=b.get("sol"), pt=now, px=b["x"], pz=b["z"], bad=set(), tries=0, at=None)
            self.ctx.inc("piercap_start")
            if self.ctx.rn("piercap_log") < 120:
                self.ctx.inc("piercap_log")
                self.ctx.log(f"PIERCAP bot{i} t{t} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) -> holds the capture of {n} from under its deck at ({sp[0]:.1f},{sp[1]:.1f},{sp[2]:.1f}), "
                             f"{math.hypot(sp[0] - b['x'], sp[2] - b['z']):.0f} m away, {math.dist((sp[0], sp[1] + 1.0, sp[2]), (p['x'], p['y'], p['z'])):.1f} m from the point (was {(pl or {}).get('state')})")
        if not pl or pl.get("state") != "CAPHOLD":
            if pl: self.release(i)
            pl = self.ctx.plan[i] = dict(state="CAPHOLD", cp=h["n"], t0=now, target=None, why=f"capture of {h['n']} from under its deck")
        sx, sz = h["spot"][0], h["spot"][2]; d = math.hypot(sx - b["x"], sz - b["z"])
        if d > ARRIVE_M and h["at"] is None:
            if now - h["pt"] > STALL_S:
                if math.hypot(b["x"] - h["px"], b["z"] - h["pz"]) < STALL_M:
                    h["tries"] += 1; h["bad"].add((sx, sz)); self.ctx.inc("piercap_stall")
                    p = self.pts[h["n"]]; inside = math.dist((b["x"], b["y"], b["z"]), (p["x"], p["y"], p["z"])) <= p["rad"] - 0.5
                    sp = self._pick(i, b, h["n"], h["bad"]) if h["tries"] < TRIES else None
                    if sp is None:
                        if not inside: self._end(i, "no way to a spot", now); return False
                        sp = (b["x"], b["y"] - 1.0, b["z"], 0.0)
                    h["spot"] = sp; sx, sz = sp[0], sp[2]; d = math.hypot(sx - b["x"], sz - b["z"])
                    if self.ctx.rn("piercap_log") < 120: self.ctx.inc("piercap_log"); self.ctx.log(f"PIERCAP bot{i} stalled on the way (try {h['tries']}) -> spot ({sx:.1f},{sp[1]:.1f},{sz:.1f})")
                h["pt"], h["px"], h["pz"] = now, b["x"], b["z"]
            if d > ARRIVE_M:
                pl["target"] = (sx, sz); pl.pop("wp2d_pts", None); self.mover.step(i, b, pl, now); self.ctx.inc("piercap_walk_ticks"); return True
        if h["at"] is None:
            h["at"] = now; self.mv_stop(i); self.ctx.inc("piercap_arrived")
            if not self._swimming(b): self.ctx.set_pose(i, "crouch")
            if self.ctx.rn("piercap_log") < 120: self.ctx.inc("piercap_log"); self.ctx.log(f"PIERCAP bot{i} at its spot ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) for {h['n']} after {now - h['t0']:.0f} s")
        if d > 3.0: h["at"] = None; return True   # pushed off the spot: back to it next tick
        sv = self.perc.seen.get(i) if self.perc is not None else None
        if sv is not None and now - sv[1] < 0.5 and b.get("t") is not None and not self._swimming(b):
            self.ctx.inc("piercap_fight"); self.fighter.begin(i, now, f"capture hold of {h['n']} under its deck", True, ("crouch", "crouch")); return True
        p = self.pts[h["n"]]; brg = math.degrees(math.atan2(p["x"] - b["x"], p["z"] - b["z"])) if math.hypot(p["x"] - b["x"], p["z"] - b["z"]) > 2.0 else b.get("hd", 0.0)
        err = (brg - b.get("hd", 0.0) + 180.0) % 360.0 - 180.0
        self.ctx.send(f"ctl {i} 0 {max(-1.0, min(1.0, err / 30.0)):.3f} {self.ctl_ms}"); self.ctx.inc("piercap_hold_ticks"); return True

    def _swimming(self, b):
        nv = self.nav
        return getattr(nv, "water", None) is not None and nv.swimming(b["x"], b["z"], b.get("y"))
