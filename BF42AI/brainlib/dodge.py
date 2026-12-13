"""v59z77 GRENADE DODGE (USER 2026-11-12, after the 1 m cover-sharing exception: 'to counter the risk of grenades in such situations, maybe
make the bots run away from grenades if they notice one coming at them'; 'Let's build them now and add it to the Iwo test').

FACTS used:
  [V] every launched round reaches the brain within POLL_S 0.25 s (rounds.py: launch point, velocity with the thrower's speed, owner, team,
      projectile pointer) - grenades of bots AND humans, both teams.
  [V logs t141 / t143] 75 bot grenades left at 8-29 m/s (full power 25); [V replay d8hmhsud5e] human throws up to 29 m/s; mine / pack throws
      2.9-3.1 m/s (THROWLAUNCH); KnifeProjectile and the rockets are 50 m/s (weapons_*.json); bullets and shells are 100s of m/s.
      -> a round launched at V_MIN..V_MAX is treated as a hand grenade [D: the speed is the test - no weapon name is read, so it holds for
      every mod; in the stock game nothing else of the infantry is launched in that band. UNVERIFIED for vehicle weapons of mods].
  [V replay, 364 grenades tracked] gravity = the world gravity the brain measured (vehicles.rocket_g, 14.2); it lands, then rolls on a median
      8-12 m whatever the pitch; it goes off FUSE_S 3 s after the LAUNCH (timeToLive).
  [V game data] splash radius 15 m.
DESIGN [D]: blast point = ballistic flight to the terrain (ctx.terr heights) + a roll of min(ROLL_M, ROLL_V x time left) along the throw.
Every on-foot brain bot within DANGER_M of that point 'notices' it REACT_S after the launch (per bot between the two values) and runs
straight away from it (first of away / +-30 / +-60 / +-90 deg with a clear line on the walking map) until it is SAFE_M away or the grenade
has gone off; then its normal logic takes over again. A grenade throw in progress (GREN) is finished first. No vision test: a grenade
landing within 12 m is taken as noticed [D].
UNTESTED in the game (v59z77): everything here. Diagnostics for the first test: DODGE / DODGEEND lines and DODGEPRED = the projectile's REAL
position (object +0xA4, the offset MINEPROBE reads on mines [V s7t4]; on a grenade projectile [U]) read PRED_PEEK_S after the launch against
the predicted blast point."""
import math, struct

V_MIN, V_MAX = 6.0, 35.0
FUSE_S = 3.0
ROLL_M, ROLL_V = 10.0, 12.0
DANGER_M = 12.0
SAFE_M = 15.0
REACT_S = (0.4, 0.8)
END_PAD_S = 0.3              # the plan ends this long after the predicted blast
PRED_PEEK_S = 2.8
# v59z78 LIVE TRACK. FACTS [V s8t147, the first game test]: the projectile's position read at object +0xA4 is a real position (4 of 4 on the map at
# terrain height); the prediction was 2.2 m and 2.5 m off for two grenades and 45.7 m / 32.2 m off for two that had hit something at the launch
# and lay 4 m / 9 m from their thrower (bot10's from a window spot: round 'impact at 0.8 m'). Now the position is read every TRACK_S from
# TRACK_T0_S after the launch; two readings TRACK_REST_M or less apart = the grenade lies still -> THAT is the blast point (bots running from the
# predicted point re-plan or stop running, bots near the real one start).
TRACK_T0_S, TRACK_S, TRACK_REST_M, TRACK_MOVE_M, TRACK_MAX_M = 0.5, 0.3, 1.0, 3.0, 150.0
LOG_MAX = 300
BEARINGS = (0.0, 30.0, -30.0, 60.0, -60.0, 90.0, -90.0)
SHORT_RUNS = (1.0, 0.6, 0.35)  # [D] share of the run length tried when no bearing has a clear line for all of it
STALL_S, STALL_M = 0.6, 0.5   # [D] less than STALL_M of ground in STALL_S -> blocked
KEEP_STATES = ("GREN", "BREACH")   # plans a dodge does not interrupt (v59z199: a breacher runs from its own charges by its own trail)


class Dodge:
    def __init__(self, ctx, rounds, mover, clear=None):
        self.ctx, self.mover, self.clear = ctx, mover, clear
        self.team = rounds.hits.team   # bot -> team (hits.py)
        self.th = []             # active grenades: dict(t0, tb, x, z, ux, uz, own, team, proj, bots {i: distance at the start})
        self.nlog = 0; self.on = True
        rounds.on_round = self.on_round
        ctx.on("peek Gd", self._pred)
        ctx.__dict__.setdefault("dodge", self)   # s8t332 (agent B): engineer.py's timed charges reach add_charge through ctx (no bf42brain wiring)

    def _g(self):
        try:
            from .vehicles import rocket_g; return rocket_g(self.ctx)
        except Exception: return 14.2

    def predict(self, pos, vel):
        """-> (x, z, landing time s) of the blast point."""
        g = self._g(); x, y, z = pos; vx, vy, vz = vel; t = 0.0; dt = 0.05; terr = getattr(self.ctx, "terr", None); landed = False
        while t < FUSE_S:
            t += dt; x += vx * dt; z += vz * dt; vy -= g * dt; y += vy * dt
            h = terr.h_in(x, z) if terr is not None else None
            if h is None: h = pos[1] - 1.5          # no height data: the thrower's feet [D]
            if y <= h + 0.1: landed = True; break
        hv = math.hypot(vx, vz)
        if landed and hv > 0.5:
            roll = min(ROLL_M, ROLL_V * max(0.0, FUSE_S - t)); x += vx / hv * roll; z += vz / hv * roll
        return x, z, t

    def add_charge(self, land, t0, tb, proj, own, team, ux, uz, danger, safe, keep=None):
        """v59z199 (brainlib/breach.py): a Bangalore-like charge (fuse ~5 s, radius 15) lying at land - bots near it run like from a grenade,
        with its own blast time and radius (FUSE_S / DANGER_M are a grenade's).
        s8t332 (agent B, engineer.py timed charges): keep = the thrower's bot index - the round may already be listed as a grenade (a launch at
        V_MIN..V_MAX, on_round) -> that entry is replaced; the thrower is no threat to himself while his plan carries 'dodge_own' (it runs from its
        own charge by its trail); the plan aborted -> he dodges it like everyone else."""
        if not self.on: return
        if keep is not None: self.th = [o for o in self.th if o.get("proj") != proj]
        th = dict(t0=t0, tb=tb, x=land[0], z=land[1], ux=ux, uz=uz, own=own, team=team, proj=proj, bots={}, peeked=True, d=0.0, spd=0.0,
                  x0=land[0], z0=land[1], p0=land, trk=[], trk_t=0.0, gone=True, r=danger, safe=safe, charge=True, bot=keep)
        self.th.append(th); self.ctx.inc("dodge_charges")

    def on_round(self, r, proj):
        if not self.on or r.get("charge"): return   # v59z199: breach.py took it as a charge (add_charge)
        spd = math.sqrt(sum(c * c for c in r["vel"]))
        if not (V_MIN <= spd <= V_MAX): return
        x, z, tl = self.predict(r["pos"], r["vel"]); hv = math.hypot(r["vel"][0], r["vel"][2]) or 1.0
        th = dict(t0=r["t"], tb=r["t"] + FUSE_S, x=x, z=z, ux=r["vel"][0] / hv, uz=r["vel"][2] / hv, own=r["own"], team=r["team"], proj=proj,
                  bots={}, peeked=False, d=math.hypot(x - r["pos"][0], z - r["pos"][2]), spd=spd, x0=x, z0=z, p0=(r["pos"][0], r["pos"][2]), trk=[], trk_t=0.0, gone=False,
                  bot=r.get("bot"))   # s8t332: the thrower (threat: own charges of a 'dodge_own' plan)
        self.th.append(th); self.ctx.inc("dodge_grenades")

    def tick(self, now):
        """once per loop: outcome of the grenades that went off, the prediction check."""
        for th in list(self.th):
            if not th["gone"] and th["t0"] + TRACK_T0_S <= now < th["tb"] - 0.1 and now - th["trk_t"] >= TRACK_S:
                th["trk_t"] = now; self.ctx.send(f"peek Gd{th['proj']:x} {th['proj'] + 0xA4:#x} {0xC:#x}")
            if now < th["tb"] + END_PAD_S: continue
            self.th.remove(th)
            for i, b in self.ctx.bots.items():   # diagnostics: on-foot brain bots still inside at the blast that never ran, with their plan
                if i in th["bots"] or b.get("kind") != 2 or b.get("x") is None or b.get("veh") not in (None, "0x00000000", "0") or b.get("seated") == 1: continue
                d = math.hypot(b["x"] - th["x"], b["z"] - th["z"])
                if d >= th.get("r", DANGER_M): continue
                st = (self.ctx.plan.get(i) or {}).get("state"); self.ctx.inc("dodge_missed"); self.ctx.inc(f"dodge_missed_{st}")
                if self.nlog < LOG_MAX: self.nlog += 1; self.ctx.log(f"DODGEMISS grenade {th['proj']:#x}: bot{i} ({st}) {d:.1f} m from the predicted blast point and did not run")
            if not th["bots"]: continue
            ds = []
            for i in th["bots"]:
                b = self.ctx.bots.get(i)
                if b and b.get("x") is not None: ds.append(math.hypot(b["x"] - th["x"], b["z"] - th["z"]))
            out = sum(1 for d in ds if d >= th.get("r", DANGER_M)); self.ctx.inc("dodge_out", out); self.ctx.inc("dodge_inside", len(ds) - out)
            if self.nlog < LOG_MAX and ds:
                self.nlog += 1
                self.ctx.log(f"DODGEEND grenade {th['proj']:#x}: {len(ds)} bots ran, at the blast {out} beyond {DANGER_M:.0f} m (nearest {min(ds):.1f} m; "
                             f"at the start nearest {min(th['bots'].values()):.1f} m)")

    def _pred(self, data):
        p = data.split()
        if len(p) < 4: return
        try: proj = int(p[1][2:], 16)
        except ValueError: return
        th = next((t for t in self.th if t["proj"] == proj), None)
        if th is None: return
        if p[3] == "ERR": th["gone"] = True; self.ctx.inc("dodge_pred_err"); return
        try: x, y, z = struct.unpack("<3f", bytes.fromhex(p[3])[:12])
        except (ValueError, struct.error): self.ctx.inc("dodge_pred_err"); return
        if not all(math.isfinite(c) for c in (x, y, z)) or math.hypot(x - th["p0"][0], z - th["p0"][1]) > TRACK_MAX_M: self.ctx.inc("dodge_pred_far"); return
        import time as _t
        now = _t.time(); tr = th["trk"]; tr.append((now, x, y, z)); self.ctx.inc("dodge_track_n")
        if len(tr) >= 2 and not th.get("rest") and now - tr[-2][0] >= 0.2 and math.hypot(x - tr[-2][1], z - tr[-2][3]) <= TRACK_REST_M and abs(y - tr[-2][2]) <= TRACK_REST_M:
            th["rest"] = True; e = math.hypot(x - th["x0"], z - th["z0"]); self.ctx.inc("dodge_track_rest")
            if e > TRACK_MOVE_M:
                th["x"], th["z"] = x, z; th["moved"] = True; self.ctx.inc("dodge_track_moved")
                if self.nlog < LOG_MAX:
                    self.nlog += 1
                    self.ctx.log(f"DODGETRACK grenade {proj:#x} lies still at ({x:.1f},{y:.1f},{z:.1f}) {now - th['t0']:.1f} s after the launch, {math.hypot(x - th['p0'][0], z - th['p0'][1]):.1f} m from its thrower, "
                                 f"{e:.1f} m from the predicted blast point ({th['x0']:.1f},{th['z0']:.1f}) -> blast point moved")
        if not th["peeked"] and now >= th["t0"] + PRED_PEEK_S - TRACK_S:
            th["peeked"] = True; e = math.hypot(x - th["x0"], z - th["z0"]); self.ctx.inc("dodge_pred_n"); self.ctx.inc("dodge_pred_err_dm", int(e * 10))
            if self.nlog < LOG_MAX:
                self.nlog += 1
                self.ctx.log(f"DODGEPRED grenade {proj:#x} (launch {th['spd']:.1f} m/s, thrown {th['d']:.0f} m): real position {now - th['t0']:.1f} s after the launch "
                             f"({x:.1f},{y:.1f},{z:.1f}) = {e:.1f} m from the predicted blast point ({th['x0']:.1f},{th['z0']:.1f}), {math.hypot(x - th['p0'][0], z - th['p0'][1]):.1f} m from the thrower, {len(tr)} readings")

    def _react(self, i, th):
        return REACT_S[0] + ((i * 7919 + (th["proj"] >> 4)) % 100) / 100.0 * (REACT_S[1] - REACT_S[0])

    def threat(self, i, b, now):
        """-> the grenade this bot has to run from now (the one going off first), or None."""
        best = None
        own_ = None
        for th in self.th:
            if now >= th["tb"] or now < th["t0"] + self._react(i, th): continue
            if th.get("bot") == i:   # s8t332: a thrower whose plan runs from its own charge (engineer timed charges) - not a threat to him
                if own_ is None: own_ = bool((self.ctx.plan.get(i) or {}).get("dodge_own"))
                if own_: continue
            if math.hypot(b["x"] - th["x"], b["z"] - th["z"]) >= th.get("r", DANGER_M): continue
            if best is None or th["tb"] < best["tb"]: best = th
        return best

    def start(self, i, b, th, now, prev):
        """-> the DODGE plan (the caller stores it)."""
        dx, dz = b["x"] - th["x"], b["z"] - th["z"]; d = math.hypot(dx, dz)
        if d < 1.0: dx, dz, dn = -th["ux"], -th["uz"], 1.0     # on the blast point: back along the throw (it rolls on the other way)
        else: dn = d
        brg0 = math.degrees(math.atan2(dx / dn, dz / dn)); L0 = max(4.0, th.get("safe", SAFE_M) - d + 1.0); L = L0; g = None; used = 0.0
        for fr in SHORT_RUNS:           # the whole run on a clear line first; fenced in (sim: 2 of 4 runs had no clear line) -> the longest clear part
            L = max(3.0, L0 * fr)
            for off in BEARINGS:
                a = math.radians(brg0 + off); gx, gz = b["x"] + math.sin(a) * L, b["z"] + math.cos(a) * L
                if any(o is not th and now < o["tb"] and math.hypot(gx - o["x"], gz - o["z"]) < o.get("r", DANGER_M) for o in self.th): continue   # not into another grenade
                if self.clear is None or self.clear(b["x"], b["z"], gx, gz): g = (gx, gz); used = off; break
            if g is not None:
                if fr < 1.0: self.ctx.inc("dodge_short_run")
                break
        if g is None:
            L = L0; a = math.radians(brg0); g = (b["x"] + math.sin(a) * L, b["z"] + math.cos(a) * L); self.ctx.inc("dodge_no_clear_line")
        th["bots"].setdefault(i, d); self.ctx.inc("dodge_start"); self.ctx.inc("dodge_own_side" if th["team"] == self.team.get(i) else "dodge_enemy_side")
        if self.nlog < LOG_MAX:
            self.nlog += 1
            self.ctx.log(f"DODGE bot{i} ({prev}): grenade {th['proj']:#x} of player {th['own']} lands {d:.1f} m away, goes off in {th['tb'] - now:.1f} s -> "
                         f"runs {L:.0f} m on bearing {brg0 + used:+.0f} ({'straight away' if not used else 'turned %+.0f deg: wall' % used})")
        return dict(state="DODGE", t0=now, target=g, until=th["tb"] + END_PAD_S, th=th, arrive_m=1.0)

    def step(self, i, b, pl, now):
        """-> False when the plan is over."""
        if now >= pl["until"]: self.ctx.inc("dodge_end"); return False
        if pl["th"].get("moved") and not pl.get("moved_seen"):   # v59z78: the grenade lies somewhere else than predicted
            pl["moved_seen"] = True
            if math.hypot(b["x"] - pl["th"]["x"], b["z"] - pl["th"]["z"]) >= DANGER_M: self.ctx.inc("dodge_end_moved"); return False
            n = self.start(i, b, pl["th"], now, "DODGE"); n["moved_seen"] = True; n["re"] = pl.get("re"); pl.clear(); pl.update(n)
        th2 = self.threat(i, b, now)
        if th2 is not None and th2 is not pl["th"] and not pl.get("re"):   # a second grenade where the bot is now: one new direction
            n = self.start(i, b, th2, now, "DODGE"); n["re"] = True; n["until"] = max(n["until"], pl["until"]); pl.clear(); pl.update(n)
        if pl.get("arr"): self.ctx.send(f"ctl {i} 0 0 300"); return True
        g = pl["target"]
        if math.hypot(g[0] - b["x"], g[1] - b["z"]) < 1.0:
            pl["arr"] = True; self.ctx.send(f"mv {i} 0 0 0 0"); self.ctx.inc("dodge_arrived"); return True
        if pl.get("slow"):      # the straight run made no ground: the normal mover (stuck probes, jumps) takes it from here
            if self.mover.step(i, b, pl, now): pl["arr"] = True; self.ctx.inc("dodge_arrived")
            return True
        # run NOW in the flee direction whatever the heading (DLL 'mv' throttle + strafe vector, as the under-fire zig-zag and the mobile
        # grenade throw use it) and turn toward it meanwhile - the turn-first walk would cost the seconds the bot does not have
        err = (math.degrees(math.atan2(g[0] - b["x"], g[1] - b["z"])) - b.get("hd", 0.0) + 180.0) % 360.0 - 180.0
        self.ctx.send(f"ctl {i} 0.00 {max(-1.0, min(1.0, err / 30.0)):.3f} 400"); self.ctx.send(f"mv {i} {g[0]:.2f} {g[1]:.2f} 1 400"); self.mover._wake(i, b)
        p0 = pl.setdefault("p0", (now, b["x"], b["z"]))
        if now - p0[0] > STALL_S:
            if math.hypot(b["x"] - p0[1], b["z"] - p0[2]) < STALL_M: pl["slow"] = True; self.ctx.send(f"mv {i} 0 0 0 0"); self.ctx.inc("dodge_blocked")
            pl["p0"] = (now, b["x"], b["z"])
        return True
