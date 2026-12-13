"""brainlib/lanebook.py - s8t435 LANEBOOK: one shared record of every one-lane stretch: who wants through it, in which direction, since when (switch lanebook)

USER 2026-12-12: 'trucks driving back meet tanks going up' (Con Thien, the south approach to Razorback). FACTS [V replay 20261212-172633 + log; bench multi.py: 4 vehicles each way over
the Razorback bridge, real map + driving code]: the lane (1186,576)-(1141,625) is 65 m long, vdrive.gate saw 45 m ahead of each vehicle - one at one end and one at the other end did not
know of each other; a vehicle that pulled aside (giveway.py) runs no plan, so its arrival mark was 4 s old and its place in the queue gone: the other side kept coming and it drove back
to the mouth into the next one (bot23 M35Open three times 17:28:38-17:29:40, bot18 M551 17:45:36). Bench: 58 of 80 vehicles through in 150 s, 51 s of standing each.
RULES [D]:
 (1) a stretch narrower than vdrive.GATE_W on the route, with openings shorter than LB_GAP_M inside it, is ONE lane along its whole length (LB_MAX_M at most); the same stretch
     found by another vehicle (either way) is the same record.
 (2) whoever comes within vdrive.GATE_NEAR_M of it with a route through it is written down with the time; the place stays while it gives way, backs off or plans anew (LB_KEEP_S).
 (3) in: nobody against us in the lane or about to enter (inside GATE_STOP_M with the go), and none of the other side wrote itself down before us - except behind one of our own
     direction that is in it, while the other side's first has waited less than LB_FAIR_S.
 (4) one that has the go and does not move for LB_IDLE_S loses its claim for LB_IDLE_OFF_S; nothing moved in the lane for LB_EMPTY_S while some wait: the earlier claims do not
     count (whoever is able to goes; FACT [bench]: the first in the queue stood wedged between trees, the bridge lay empty 40 s).
 (5) a vehicle that stands aside for the lane stays aside until it is its turn (giveway.passed -> turn)."""
import math
from . import switches as _sw
ON = _sw.flag("lanebook", True)
LB_GAP_M, LB_MAX_M, LB_KEEP_S, LB_FAIR_S, LB_IDLE_S, LB_IDLE_OFF_S, LB_EMPTY_S = 14.0, 220.0, 30.0, 12.0, 12.0, 15.0, 8.0   # [D]


class LaneBook:
    def __init__(self, vd): self.vd = vd; self.c = vd.c; self.lanes = []; self.n = 0

    # ---- the lanes ----
    def scan(self, d, pth, x, z, near, width):
        """the narrow stretch that begins within `near` m on the route: (metres to it, [(x, z) every 2 m], least width) or None"""
        p0 = d.get("p0") or (x, z); ln = self.vd.line_from(d, pth, x, z, near + LB_MAX_M + LB_GAP_M) if d.get("p0") else [(x, z)] + list(pth)
        run = None; s = 0.0; last = 0.0; wid = 99.0; nxt = 0.0
        for (ax, az), (bx, bz) in zip(ln, ln[1:]):
            L = math.hypot(bx - ax, bz - az)
            if L < 1e-6: continue
            ux, uz = (bx - ax) / L, (bz - az) / L
            while nxt <= s + L:
                qx, qz = ax + ux * (nxt - s), az + uz * (nxt - s); l_, r_ = self.vd.span(qx, qz, -uz, ux, width)
                if l_ + r_ < width:
                    if run is None:
                        if nxt > near: return None
                        run = [nxt, []]
                    if not run[1]: run[1].append((qx - ux * 0.5, qz - uz * 0.5))   # (a single narrow point still has the route's direction)
                    run[1].append((qx, qz)); last = nxt; wid = min(wid, l_ + r_); keep = len(run[1])
                elif run is not None:
                    if nxt - last > LB_GAP_M: return run[0], run[1][:keep], wid
                    run[1].append((qx, qz))
                elif nxt > near: return None
                if run is not None and nxt - run[0] > LB_MAX_M: return run[0], run[1][:keep], wid
                nxt += 2.0
            s += L
        return (run[0], run[1][:keep], wid) if run is not None else None

    @staticmethod
    def proj(P, x, z):
        """(metres off the lane's line, metres along it, its direction there)"""
        b = None; s = 0.0
        for (ax, az), (bx, bz) in zip(P, P[1:]):
            ex, ez = bx - ax, bz - az; L2 = ex * ex + ez * ez
            if L2 < 1e-9: continue
            L = math.sqrt(L2); f = max(0.0, min(1.0, ((x - ax) * ex + (z - az) * ez) / L2)); e = math.hypot(x - ax - ex * f, z - az - ez * f)
            if b is None or e < b[0] - 1e-6: b = (e, s + f * L, ex / L, ez / L)
            s += L
        return b or (math.hypot(x - P[0][0], z - P[0][1]), 0.0, 0.0, 0.0)

    def book(self, P, wid):
        """the record of the stretch P -> (lane, +1 / -1 = P runs with / against its line)"""
        ax, az = P[0]; bx, bz = P[-1]; best = None
        for L in self.lanes:
            x0, z0, x1, z1 = L["box"]
            if max(ax, bx) < x0 - 8 or min(ax, bx) > x1 + 8 or max(az, bz) < z0 - 8 or min(az, bz) > z1 + 8: continue
            a, b = (P, L["P"]) if len(P) <= len(L["P"]) else (L["P"], P)
            hit = sum(self.proj(b, qx, qz)[0] < 3.5 for qx, qz in a) / len(a)
            if hit >= 0.6 and (best is None or hit > best[0]): best = (hit, L)
        if best is None:
            L = dict(id=self.n, P=list(P), wid=wid, q={}, mv=-1e9); self.n += 1; self._box(L); self.lanes.append(L); self.c.ctx.inc("lanebook_lanes"); del self.lanes[:-400]; return L, 1
        L = best[1]
        s0 = self.proj(L["P"], ax, az); s1 = self.proj(L["P"], bx, bz); dr = 1 if s1[1] - s0[1] >= 0.0 else -1
        if abs(s1[1] - s0[1]) < 1.0:   # a short piece of it: the way along its line there
            ux, uz = bx - ax, bz - az; dr = 1 if ux * s0[2] + uz * s0[3] >= 0.0 else -1
        if len(P) > len(L["P"]) + 2: L["P"] = list(P) if dr > 0 else list(reversed(P)); L["wid"] = min(wid, L["wid"]); self._box(L)
        return L, dr
    @staticmethod
    def _box(L): xs = [p[0] for p in L["P"]]; zs = [p[1] for p in L["P"]]; L["box"] = (min(xs), min(zs), max(xs), max(zs)); L["len"] = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(L["P"], L["P"][1:]))

    def next(self, v, d, pth, x, z, now, near, width):
        """the lane ahead on the route -> (lane, direction, metres to its mouth; 0 = in it) or None; the vehicle is written down in it (and out of the one before)"""
        q = d.get("lb"); key = (id(pth), pth[-1])
        if q is not None and now - q[0] < 0.5 and q[1] == key:
            g = q[2]; g = None if g is None else (g[0], g[1], max(0.0, g[2] - math.hypot(x - q[3], z - q[4])))
        else:
            r = self.scan(d, pth, x, z, near, width); g = None
            if r is not None:
                L, dr = self.book(r[1], r[2]); off, so, _ux, _uz = self.proj(L["P"], x, z)
                g = (L, dr, 0.0 if off < 4.0 and 1.0 < so < L["len"] - 1.0 and L["len"] > 6.0 else r[0])   # in it, at a wider place (FACT [bench]: one at the bridge's end read the last narrow point as a new lane and stood aside there)
            d["lb"] = (now, key, g, x, z)
        root = v["root"]; o = d.get("lbl")
        if o is not None and (g is None or o is not g[0]): o["q"].pop(root, None); d.pop("lbl", None); d.pop("gate_t0", None); d.pop("gate_off", None)
        if g is None: return None
        L, dr, s0 = g; d["lbl"] = L; e = L["q"].get(root)
        if e is None or e["dr"] != dr or now - e["seen"] > LB_KEEP_S: e = L["q"][root] = dict(dr=dr, t=now, seen=now, s0=s0, go=-1e9, mv=now, ms=s0, inn=s0 <= 2.0 and self.deep(L, x, z)); self.c.ctx.inc("lanebook_in"); L["mv"] = now if len(L["q"]) == 1 else L["mv"]   # (the first one at an empty lane: its time starts)
        e["seen"] = now; e["s0"] = s0
        if s0 <= 2.0 and e.get("inn") and (v.get("speed") or 0.0) > 1.0: L["mv"] = now   # traffic flows through it
        return g

    def near(self, x, z, m, least=10.0):
        """(x, z) lies within m of a recorded lane of at least `least` metres (its mouths too)"""
        for L in self.lanes:
            x0, z0, x1, z1 = L["box"]
            if L["len"] >= least and x0 - m < x < x1 + m and z0 - m < z < z1 + m and self.proj(L["P"], x, z)[0] < m: return True
        return False

    def deep(self, L, x, z):
        """(x, z) lies inside the lane, not just beside its end. FACT [sim s435c 20:55:09-20:55:41]: an M163 in the middle of the bridge got a goal behind it - written down anew for the other way it waited for its turn there, 10 vehicles for it"""
        off, so, _ux, _uz = self.proj(L["P"], x, z); return off < 2.5 and 3.0 < so < L["len"] - 3.0

    def ahead(self, x, z, hull, out=12.0):
        """a vehicle inside a lane of 20 m or more -> the point `out` m past the end it heads for, else None (outside, or turned across it)"""
        h = math.radians(hull)
        for L in self.lanes:
            x0, z0, x1, z1 = L["box"]
            if L["len"] < 20.0 or not (x0 - 3 < x < x1 + 3 and z0 - 3 < z < z1 + 3) or not self.deep(L, x, z): continue
            _off, _so, ux, uz = self.proj(L["P"], x, z); al = math.sin(h) * ux + math.cos(h) * uz
            if abs(al) < 0.5: return None
            P = L["P"] if al > 0 else L["P"][::-1]; (ax, az), (bx, bz) = P[max(0, len(P) - 4)], P[-1]; n = math.hypot(bx - ax, bz - az) or 1.0
            return bx + (bx - ax) / n * out, bz + (bz - az) / n * out
        return None

    def leave(self, root, d):
        """it stops for something else (crew: waits for a tank to lead the crossing): its place is free (FACT [sim s435b 20:41:18-20:42:16]: a Willy had the bridge and waited for a tank, the M551 waited for the Willy)"""
        L = d.pop("lbl", None) if d else None
        if L is not None and L["q"].pop(root, None) is not None: self.c.ctx.inc("lanebook_leave")
        if d: d.pop("gate_t0", None); d.pop("lb", None)

    # ---- whose turn ----
    def turn(self, v, L, dr, s0, now, stop, pair, hw0):
        """-> None (go) or the vehicle that has the lane / comes first"""
        c = self.c; vd = self.vd; root = v["root"]; e = L["q"].get(root); P = L["P"]; t_me = e["t"] if e else now; me = str(root); why = None; same = False; first = None
        x0, z0, x1, z1 = L["box"]; dm_ = c.driver_of(v); tm_ = c.team(dm_) if dm_ is not None else None
        for r_, ov in c.veh.v.items():
            if r_ == root or ov.get("x") is None or not c.veh.alive(ov): continue
            if ov["x"] < x0 - 60 or ov["x"] > x1 + 60 or ov["z"] < z0 - 60 or ov["z"] > z1 + 60: continue
            if hasattr(c, "other_level") and c.other_level(v, ov): c.ctx.inc("vdrive_gate_level"); continue   # (s8t424 DECKLEVEL)
            drv = c.driver_of(ov); sp = ov.get("speed") or 0.0
            if drv is None and sp < 0.5: continue   # (a parked one is an obstacle: passing())
            s_ = (c.vs.get(r_) or {}) if hasattr(c, "vs") else {}; o = L["q"].get(r_)
            if o is not None and now - o["seen"] > LB_KEEP_S: L["q"].pop(r_, None); o = None
            if not ov.get("mobile", True) or (sp < 0.5 and o is None and not (s_.get("path") or s_.get("job"))): continue   # a manned gun, a crewed vehicle that stands with no route: no traffic
            if L["wid"] >= hw0 + vd.kind(ov)[2] + pair: continue   # the two fit past each other
            ox, oz, fx, fz = vd.pos(ov); off, so, ux, uz = self.proj(P, ox, oz)
            if sp > 1.0 and ov.get("vx") is not None: fx, fz = ov["vx"] / sp, (ov.get("vz") or 0.0) / sp   # (one that backs out comes the way it moves)
            al = (fx * ux + fz * uz) * dr
            if off < 4.0 and (o is None or (o["s0"] <= 2.0 and o.get("inn")) or (off < 2.5 and 3.0 < so < L["len"] - 3.0)):   # in it. FACT [bench]: one waiting turned at the bend before the bridge read as oncoming (its heading over the lane's end): its own column gave way to it
                if o is not None and o["dr"] == dr and not (sp > 1.0 and al < -0.5): same = same or sp > 0.5
                elif o is None and al > 0.3: same = same or sp > 0.5
                else: why = ov
                continue
            if o is None:   # a player / one with no brain driver that drives at its mouth
                if sp > 2.0 and al < -0.5 and off < 20.0 and c.ctx.bots.get(drv) is None: why = ov; c.ctx.inc("lanebook_player")
                continue
            if o["dr"] == dr or now < o.get("off", -1e9) or (tm_ is not None and drv is not None and c.team(drv) != tm_): continue   # (an enemy's place in the queue is none)
            if now - o["go"] < 0.6 and o["s0"] < stop and not (e is not None and now - e["go"] < 0.6 and s0 < o["s0"]): why = why or ov; continue   # it has the go and is about to enter
            if now - L["mv"] > LB_EMPTY_S and now - o["t"] > LB_EMPTY_S: c.ctx.inc("lanebook_empty"); continue   # it had its time
            if o["t"] < t_me - 0.05 or (abs(o["t"] - t_me) <= 0.05 and str(r_) < me):
                if first is None or o["t"] < first[0]: first = (o["t"], ov)
        if why is None and first is not None and s0 > 4.0 and not (same and now - first[0] < LB_FAIR_S): why = first[1]
        return why

    def go(self, v, d, g, now, stop, pair, max_s, off_s):
        """vdrive.plan: may v drive into the lane g? (a False is a wait before its mouth)"""
        L, dr, s0 = g; c = self.c; e = L["q"][v["root"]]
        if s0 <= 2.0 and now - e["go"] < 1.5: e["inn"] = True
        if (s0 <= 2.0 and e.get("inn")) or now < d.get("gate_off", 0.0): e["go"] = now; d["gate_by"] = None; d.pop("gate_t0", None); return True   # in it. (FACT [bench]: one that had pulled aside beside the bridge's end was 'in it' without its turn and drove on against the one coming)
        why = self.turn(v, L, dr, s0, now, stop, pair, self.vd.kind(v)[2]); d["gate_by"] = why["root"] if why is not None else None
        if why is None:
            d.pop("gate_t0", None)
            if now - e["go"] > 1.0: e["mv"] = now; e["ms"] = s0
            e["go"] = now
            if s0 < e["ms"] - 1.5: e["ms"] = s0; e["mv"] = now
            elif now - e["mv"] > LB_IDLE_S: e["off"] = now + LB_IDLE_OFF_S; e["mv"] = now; c.ctx.inc("lanebook_idle")
            return True
        t0 = d.get("gate_t0")
        if t0 is None: d["gate_t0"] = now; c.ctx.inc("vdrive_gate")
        elif now - max(t0, L["mv"]) > max_s: d["gate_off"] = now + off_s; d.pop("gate_t0", None); c.ctx.inc("vdrive_gate_max"); return True
        if now - max(t0 or now, d.get("lb_log", -1e9)) > 12.0 and c.ctx.stats.get("lanebook_waitlog", 0) < 120:   # who is waited for (nothing in the log told it)
            d["lb_log"] = now; c.ctx.inc("lanebook_waitlog"); o = L["q"].get(why["root"]); P = L["P"]
            c.ctx.log(f"LANEWAIT bot{c.driver_of(v)} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}) {s0:.0f} m before the lane ({P[0][0]:.0f},{P[0][1]:.0f})-({P[-1][0]:.0f},{P[-1][1]:.0f}) {now - (t0 or now):.0f} s: {why.get('name')} (bot{c.driver_of(why)}) at ({why['x']:.0f},{why['z']:.0f}) v {why.get('speed') or 0.0:.1f} "
                      + ("not written down" if o is None else f"{'same way' if o['dr'] == dr else 'other way'}, {o['s0']:.0f} m before it, {'in it' if o.get('inn') else 'waits'} {now - o['t']:.0f} s, last go {min(999.0, now - o['go']):.0f} s ago") + f"; {len(L['q'])} in the book")
        c.ctx.inc("vdrive_gate_wait"); return False

    def aside(self, v, st, now, stop, pair):
        """giveway: v stands aside - True while its lane is not its turn yet"""
        d = st.get("vd") or {}; L = d.get("lbl"); e = L["q"].get(v["root"]) if L is not None else None
        if e is None: return False
        e["seen"] = now
        if e["s0"] <= 2.0 and e.get("inn"): return False
        return self.turn(v, L, e["dr"], max(e["s0"], 5.0), now, stop, pair, self.vd.kind(v)[2]) is not None
