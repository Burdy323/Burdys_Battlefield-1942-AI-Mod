"""s8t498 BANKOUT + GAPKEEP: men at the foot of a bank, and closures that shut a man in.
FACTS [V Wake soak 2026-12-22, w1.log, Heightmap.raw]: at the airfield an open cell with a 40 deg side slope (1472,743) lies over the end of a gully (ground 114.3 m, bottom 111.3 m at
(1472,740)). bot29, bot61 and bot36 slid down one after another; the map knew 'the side he came from' (nav.side_hint, made for thin walls) and sent each back up the 45 deg corner for 3-42 s
until he was shot (18 STUCKPOS), though the gully is open to the east and every SCAN said so. Bocage 01:46:13: bot52 slid 13 m into the river and pushed at the 52 deg bank for 29 s. A man
can slide down where he cannot climb: his own side is no way back then.
Second [V, same round 01:34:57]: bot41 pushed at a bank beside a one-cell way between two slopes, LEARN closed that cell and the ground he stood on had no way out any more: 351 s idle.
RULES [D]: BANKOUT (switch bankout) - a stuck man on closed ground with a bank in front (move.py LEARN bank) leaves a mark (place, heading; MARK_S long). Men on closed ground within MARK_M
of a mark walk to the open cell within REACH_M that costs the least (metres + RISE_W x metres it lies higher), never within BAN_DEG of a marked heading, never over a cell the way-out map
calls shut. The open cell he slid from is closed for this run after SLIP_N slides (it stays open when that would cut the ground in two).
GAPKEEP (switch gapkeep) - a learned closure that leaves the man who learned it on a patch of less than PATCH_N cells, which was larger before, is taken back."""
import math, time
from . import switches as _sw

BANKOUT_ON = _sw.flag("bankout", True); GAPKEEP_ON = _sw.flag("gapkeep", True)
MARK_M, MARK_S, REACH_M, BAN_DEG, RISE_W, SLIP_N, PATCH_N = 2.5, 240.0, 9, 50.0, 3.0, 2, 1500


def patch(nav, k, n=PATCH_N):
    """how many open cells hang together with cell k (no squeezing between two closed corners), at most n"""
    g, w, h = nav.grid, nav.w, nav.h
    if g[k]: return 0
    seen = {k}; q = [k]
    while q and len(seen) < n:
        c = q.pop(); cx, cz = c % w, c // w
        for ox, oz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            x, z = cx + ox, cz + oz
            if not (0 <= x < w and 0 <= z < h): continue
            p = z * w + x
            if p in seen or g[p] or (ox and oz and (g[cz * w + x] or g[z * w + cx])): continue
            seen.add(p); q.append(p)
    return min(len(seen), n)


def learn(nav, x, z, y, mx, mz):
    """nav.learn for a man at (mx, mz) -> True when the cell is newly closed. GAPKEEP: not when that shuts him in"""
    new = nav.learn(x, z, y)
    if not new or not GAPKEEP_ON: return new
    k = nav._k(x, z); s = nav.open_k(mx, mz, 1)
    if s is None or patch(nav, s) >= PATCH_N: return new
    nav.grid[k] = 0
    if patch(nav, s) < PATCH_N: nav.grid[k] = 1; return new        # (it was small before)
    nav.learned[k] -= 1
    if nav.learned[k] <= 0: del nav.learned[k]
    nav.gap_kept = getattr(nav, "gap_kept", 0) + 1; return False


class BankOut:
    def __init__(self, ctx, nav, hf=None):
        self.ctx, self.nav, self.hf, self.marks, self.slips, self.on = ctx, nav, hf, [], {}, {}
    def bank(self, i, x, z, hd, now):
        """man i is stuck at (x, z) with a bank in front, heading hd (deg)"""
        nav = self.nav; k = nav._k(x, z) if nav is not None else None
        if not BANKOUT_ON or k is None or not nav.grid[k]: return
        self.marks = [m for m in self.marks if now - m["t"] < MARK_S]; m = next((m for m in self.marks if math.hypot(m["x"] - x, m["z"] - z) <= MARK_M), None)
        if m is None: m = dict(x=x, z=z, hds=[], men=set(), t=now); self.marks.append(m)
        m["t"] = now
        if all(abs((hd - a + 180) % 360 - 180) > 15 for a in m["hds"]): m["hds"].append(hd)
        if i in m["men"]: return
        m["men"].add(i); self.ctx.inc("bank_marks"); c = (getattr(nav, "_crumbs", None) or {}).get(i); s = c[0][2] if c and len(c[0]) > 2 else None
        if s is None or nav.grid[s]: return
        n = self.slips[s] = self.slips.get(s, 0) + 1
        if n >= SLIP_N:
            nb = [q for q in (s + 1, s - 1, s + nav.w, s - nav.w) if 0 <= q < len(nav.grid) and not nav.grid[q]]; was = [patch(nav, q) for q in nb]; sx, sz = nav.x0 + s % nav.w + 0.5, nav.z0 + s // nav.w + 0.5
            if nav.learn(sx, sz):
                if any(patch(nav, q) < min(b, PATCH_N) - 1 for q, b in zip(nb, was)): nav.grid[s] = 0; self.ctx.inc("bank_slip_kept")
                else: self.ctx.inc("bank_slip_closed"); self.ctx.log(f"BANKOUT ({sx:.1f},{sz:.1f}): {n} men slid down from this cell - closed for this run")
    def out(self, m, x, z, y):
        """-> (x, z, metres, cell) of the open cell to walk to, or None"""
        nav = self.nav; wo = getattr(nav, "wayout", None); cx, cz = int(math.floor(x)), int(math.floor(z)); best = None; f = None if y is None else y - 1.0; F = next(iter((getattr(nav, "field", None) or {}).values()), None)
        for oz in range(-REACH_M, REACH_M + 1):
            for ox in range(-REACH_M, REACH_M + 1):
                px, pz = cx + ox + 0.5, cz + oz + 0.5; d = math.hypot(px - x, pz - z)
                if d > REACH_M or (best is not None and d >= best[0]): continue
                k = nav._k(px, pz)
                if k is None or nav.grid[k] or (F is not None and F[k] == 65535): continue
                a = math.degrees(math.atan2(px - x, pz - z))
                if any(abs((a - h + 180) % 360 - 180) < BAN_DEG for h in m["hds"]): continue
                r = 0.0
                if self.hf is not None and f is not None:
                    g = self.hf(px, pz); r = 0.0 if g is None else max(0.0, g - f)
                s = d + RISE_W * r
                if best is not None and s >= best[0]: continue
                if wo is not None:
                    c0, c1 = wo.cell(x, z), wo.cell(px, pz)
                    if c0 is None or c1 is None or not wo.clear(c0[0], c0[1], c1[0], c1[1]): continue
                best = (s, px, pz, d, k)
        return None if best is None else best[1:]
    def hints(self, men, now):
        """men [(i, x, z, y)] on foot, once per brain tick after nav.sides_tick / legsight.hints"""
        if not BANKOUT_ON or not self.marks: self.on.clear(); return 0
        nav = self.nav; n = 0; on = {}
        for i, x, z, y in men:
            k = nav._k(x, z); e = self.on.get(i)
            if k is None or not nav.grid[k]: continue
            if e is not None:       # on his way out already: until he stands on open ground (or is somewhere else altogether)
                if nav.grid[e[3]] or math.hypot(e[0] - x, e[1] - z) > REACH_M + 2.0 or now - e[4] > 12.0: e = None
            if e is None:
                m = next((m for m in self.marks if now - m["t"] < MARK_S and math.hypot(m["x"] - x, m["z"] - z) <= MARK_M), None); o = self.out(m, x, z, y) if m is not None else None
                if o is None: continue
                e = o + (now,); self.ctx.inc("bank_out")
                if self.ctx.rn("bank_out") <= 40: self.ctx.log(f"BANKOUT bot{i} at ({x:.1f},{z:.1f}) at the foot of a bank (heading {', '.join(f'{h:.0f}' for h in m['hds'])}) -> out by ({o[0]:.1f},{o[1]:.1f}) {o[2]:.1f} m")
            on[i] = e
            if n == 0: nav.side_hint, nav.deep = dict(nav.side_hint), dict(nav.deep)
            d = math.hypot(e[0] - x, e[1] - z); nav.side_hint[(x, z)] = e[3]; nav.deep[(x, z)] = (e[0], e[1], d, e[3]); n += 1; self.ctx.inc("bank_out_ticks")
        self.on = on; return n
