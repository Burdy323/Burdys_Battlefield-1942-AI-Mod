"""v59z55 HUMAN PLAYER RECORDER (USER s8t107: 'Record your play ... compare that with what the bots do'; 'have it record all the player data
(assuming I'm not the only player - we haven't tested multiplayer yet) each round and then automatically overwrite/delete the data at the start
of the next round. That way, we don't create ginormous player logs').
Source [V static, DLL v104b 'players']: every HUMAN player (P+0xA8 == 0) from the PlayerManager list: player object, id, team, alive, position,
name - polled every POLL_S. Kills: the game's hit records carry the shooter's player id (hits.py, projectile +0x120); a bot whose death follows a
hit by a human id within KILL_S is that human's kill (with the distance). Deaths: alive -> not alive. Captures: a point turning to a human's team
while that human stands inside its radius.
Per round, per human [D]: distance walked / driven, seconds alive / in vehicles (a big jump between polls = riding), seconds inside each control
point, kills (count, distances), deaths, captures, hits, and a trail sampled every TRAIL_S (x, z, riding). At the round end (round summary hook)
the finished round goes to humans_round.json (OVERWRITTEN each round - only the last finished round is on disk) and a compact per-human line
goes into the round summary (rounds.jsonl, a few hundred bytes per round); the brain stop writes the unfinished round the same way."""
import json, math, os, time
from .hstrat import PATH_STEP_M, PATH_KEEP_S
try:
    from .hits import HUMANPID_ON   # s8t345 switch humanpid (read once in hits.py)
except Exception: HUMANPID_ON = True
from .learnstore import ANON as ANON_ON, nplayers, add_player, scrub_learned   # s8t347 switch anonplayers: no player names (learnstore note)

KILL_HIT_S = 2.0   # [D] v59z121: the distance recorded with the human's hit belongs to the kill when the two times are this close
POLL_S, TRAIL_S, KILL_S = 0.5, 6.0, 8.0      # [D] v59z56: poll 2 -> 0.5 s (walk cells below), kill window 5 -> 8 s (deaths are often seen late)
RIDE_MS = 9.0                                 # [D] faster than this between polls = in a vehicle (soldiers sprint ~6 m/s)
# v59z56 HUMAN WALK LEARNING (USER s8t109: 'You should be able to learn a lot from my gameplay ... I am able to position myself better, move quicker';
# 'Bots struggled to follow me on the base of mt Surabachi'). FACTS [V s8t109 humans_round.json vs the walking map]: 76 of the player's 170
# on-foot trail segments crossed cells the bots' walking map calls BLOCKED (Suribachi's lower slopes: 14-19 blocked cells on 25-37 m legs);
# a follow slot 66 m from bot31 needed a 712 m route (HOLDUNREACH x4, 'holds where it stands'). Where a player walked ON THE GROUND (no vehicle
# within WALK_VEH_M, body within WALK_DY_M of the terrain, not in water), the cells are walkable: they are written to
# Maps/<level>/human_walk.json (cell -> rounds seen) and opened at the next start (navauto.apply_and_bake + the walking-file bake) [D]
WALK_VEH_M, WALK_DY_M, WALK_SEG_M, WALK_SEG_S = 4.0, 2.0, 4.0, 1.5
WALK_VEH_T, WALK_MAX_MS, LOCAL_PID = 0.7, 8.0, 255   # v59z57: + speed x 0.7 s near a moving vehicle; a step faster than 8 m/s is not walked; the local player's id (hits.HUMAN_PID)
# v59z57 (USER s8t110: 'Lets implement 1-5' - learn more from watching the player; 'good spots/tactics/movement should be weighed so they happen
# more often' and a bad player must not teach bad positions) [D]:
# 1 DRIVE CORRIDORS: a land vehicle a human DRIVES (no bot driver): the vehicle-map cells of its route -> Maps/<level>/human_drive.json
#   (cell -> [route rounds, sampled rounds]); at the next start route cells cost less for bot vehicles (vnav HDRIVE_DISC) and a SAMPLED cell
#   the tank map calls blocked is opened (the vehicle stood there). FACT s8t109: the player's Sherman 5.4 m/s mean, moving 58 %; bots 1.2 m/s, 15 %.
# 2 FIRING SPOTS: every kill a human scores ON FOOT adds his weight (player weight = (kills + 1) / (deaths + 1) that round, clamped
#   SPOT_W_MIN..SPOT_W_MAX) to the SPOT_CELL cell he stood in (+ the bearing to the victim); a human death there subtracts SPOT_DEATH_W.
#   Maps/<level>/human_spots.json; a cell with score >= SPOT_TRUST is a candidate / bonus for the commander's defence positions.
# 3 DEATH CAUSE: the last hit on a non-bot body within DEATH_WIN_S of a human's death -> killer bot, kind (inf / armour / air / ship / veh),
#   weapon, distance, the killer's plan state (HUMANDEATH line, humans_round.json).
# 4 DRIVE SESSIONS: per human drive - time, distance, mean speed, % moving (> DRV_MOVE_MS), stops, longest stop, kills / hits in it (HUMANTANK
#   line, with the bot tank drivers' moving share this round for comparison).
DRIVE_ROLES, DRIVE_SEG_M, DRV_MOVE_MS = ("tank", "td", "apc", "jeep", "arty"), 20.0, 3.0
# s8t461 HDAFLOAT (found by the s8t455 HDWET check on round 12-18 12:30's learned data: 7 cells 1.7-2.7 m deep at (1394-1398, 1094-1114) beside
# FH Tarawa's pier, where the player parked an LVT4 afloat to cap the Pier, came back open for every land vehicle - close_wet keeps a deep cell
# within two cells of the game's own tank map open over deep water (its bridge rule), and the pier is that). RULE [D] (switch hdafloat): an
# amphibious vehicle afloat (crew.veh_wet) marks no driven cells; its drive is still timed and measured. 0 = as before
try:
    from . import switches as _sw461
    HDAFLOAT_ON = _sw461.flag("hdafloat", True)
except Exception: HDAFLOAT_ON = True
SPOT_CELL, SPOT_W_MIN, SPOT_W_MAX, SPOT_DEATH_W, SPOT_TRUST, SPOT_R, SPOT_CAP = 4.0, 0.3, 2.0, 1.0, 2.0, 8.0, 6.0
VEH_DEATH_S, VEH_FIRE_S = 5.0, 15.0   # a death this soon after leaving / losing a vehicle = in the vehicle; a shot at it this recent = the killer
# v59z85 LIVE LESSONS (USER 2026-11-13: 'Does the brain and AI commander automatically learn from the players ... routes taken, firing positions,
# flanking maneuvers, strategies ... if it's not, please make it so it's automatic at the conclusion of every round without me having to prompt
# you'). FACTS [V code]: automatic every round already - walked ground (human_walk.json), driven routes (human_drive.json), firing spots weighted
# by the player's kills / deaths (human_spots.json), the local player's jumps (human_jumps.json), the commanders' own doctrine / attack-point /
# defence-position scores (cmdlearn.json). Only from replay FILES run by hand through tools/replaylearn.py: where players stand to hold a flag
# (replay_learned.json 'hold' -> hold.load_human), where they die on foot ('deaths' -> threat.load_deaths), how many men they capture with
# ('tactics' cap_att -> the commander's spread rule), kit shares, artillery positions. NOW [D]: the first three are also taken from every human
# on the server during play, by the replay learner's own rules and constants, and merged into the same file at every round end / brain stop
# (the brain reads it at its next start). Kits and artillery positions stay replay-only: the DLL's player rows carry no kit [V 'players' fields].
HOLD_STILL_MS, HOLD_MIN_S, HOLD_MAX_M, HOLD_CELL, DEATH_CELL, CAP_M = 0.5, 3.0, 100.0, 2.0, 8.0, 50.0   # = tools/replaylearn.py
HOLD_ROUND_CAP_S, CAP_KEEP = 60.0, 200   # [D] one round adds at most this to a hold cell (a player away from his keyboard); capture sizes kept per team
DEATH_WIN_S, DEATH_LATE_S = 4.0, 3.0   # hit rows arrive up to ~2 s late: a death is resolved DEATH_LATE_S after it is seen


class HumanRec:
    def __init__(self, ctx, here, cps, nav):
        self.ctx, self.cps, self.nav = ctx, cps, nav
        self.path = os.path.join(here, "humans_round.json")
        self.t_poll = 0.0; self.ids = {}; self.H = {}; self.t0 = time.time(); self.owner = {}
        self.veh = None; self.vn = None   # v59z56: set by bf42brain (vehicle list, vehicle-map terrain heights)
        self.walk = set(); self.wprev = {}; self.walk_path = os.path.join(os.path.dirname(nav.path), "human_walk.json") if getattr(nav, "path", None) else None
        lvl_ = os.path.dirname(nav.path) if getattr(nav, "path", None) else None
        self.crew = None; self._nv = None   # v59z57: set by bf42brain (crew: vehicle roles / drivers)
        self.dcorr = set(); self.dsamp = set(); self.drive_path = os.path.join(lvl_, "human_drive.json") if lvl_ else None
        self.spot_path = os.path.join(lvl_, "human_spots.json") if lvl_ else None; self.pend_spots = []; self.pend_death = []
        self.spots = {}; self.trusted = {}; self.tk0 = (0, 0)
        try: self.spots = (json.load(open(self.spot_path)).get("cells") or {}) if self.spot_path else {}
        except (OSError, ValueError): self.spots = {}
        self.lhold = {}; self.ldeath = {}; self.lcap = {}; self.hprev = {}; self.hrun = {}   # v59z85 live lessons of this round
        self.strat = None   # v59z86: brainlib/hstrat.py (set by bf42brain)
        self.learn_path = os.path.join(lvl_, "replay_learned.json") if lvl_ else None
        self._trust()
        if self.trusted: ctx.log(f"HUMANSPOTS {len(self.trusted)} trusted firing spots of {len(self.spots)} ({self.spot_path})")
        ctx.on("players", self._on)
        ctx.__dict__["on_bot_death"] = self.bot_death       # ab.py calls it at every bot death
        ctx.__dict__["human_ids"] = self.ids                 # hits.py: shooter id -> human key

    def _rec(self, key, name, team):
        h = self.H.get(key)
        if h is None:
            h = self.H[key] = dict(team=team, alive_s=0.0, ride_s=0.0, walk_m=0.0, ride_m=0.0, kills=[], deaths=[], captures=[],
                                   hits=0, in_cp={}, trail=[], last=None, t_trail=-1e9, alive=False)
        h["team"] = team
        if name: h["name"] = name   # s8t347: only with anonplayers 0
        return h

    def _on(self, data):
        now = time.time(); seen = set()
        for q in data.split()[1:]:
            a = q.split(",", 7)
            if len(a) < 8: continue
            try: P, pid, team, alive, x, y, z = int(a[0], 16), int(a[1]), int(a[2]), int(a[3]), float(a[4]), float(a[5]), float(a[6])
            except ValueError: continue
            key = f"P{pid}" if ANON_ON else f"{a[7]}#{pid}"; seen.add(key); self.ids[pid] = key   # s8t347: the player's slot in the round, no name
            h = self._rec(key, None if ANON_ON else a[7], team)
            if alive:
                foot_ = self._on_foot(x, y, z, pid); self.ctx.inc(f"hwalk_{'foot' if foot_ else 'veh' if foot_ is False else 'unk'}")
                if foot_ is not None: self._walk(key, now, x, z, foot_)
                h["foot"] = foot_
                if foot_ is True and self.strat is not None:   # v59z86: the on-foot path (brainlib/hstrat.py approach routes)
                    pa_ = h.setdefault("path", [])
                    if not pa_ or math.hypot(x - pa_[-1][1], z - pa_[-1][2]) >= PATH_STEP_M:
                        pa_.append((now, x, z))
                        if now - pa_[0][0] > PATH_KEEP_S * 1.5: h["path"] = [q_ for q_ in pa_ if now - q_[0] <= PATH_KEEP_S]
                try: self._hold_note(key, h, now, x, z, foot_)   # v59z85
                except Exception: self.ctx.inc("humanrec_hold_exc")
                try:
                    if foot_ is False and self._nv is not None: self._drive(key, h, now, self._nv)
                    elif h.get("drv"): self._drive_end(key, h, now, "left")
                except Exception as e: self.ctx.inc("humanrec_drive_exc"); self.ctx.log(f"HUMANTANK error {e!r}") if self.ctx.stats["humanrec_drive_exc"] <= 3 else None
                if h["last"] is not None and h["alive"]:
                    dt = max(0.1, now - h["last"][0]); dd = math.hypot(x - h["last"][1], z - h["last"][2]); ride = foot_ is False or (foot_ is None and dd / dt > RIDE_MS)   # v59z57: on the ground with no vehicle near = walking (the quick walk test showed 26 % 'riding' without a vehicle: speed over 0.5 s polls)
                    if dd < 300.0:
                        h["ride_m" if ride else "walk_m"] += dd; h["alive_s"] += dt
                        if ride: h["ride_s"] += dt
                        for n, c in (getattr(self.nav, "cps", None) or {}).items():
                            if math.hypot(x - c[0], z - c[1]) < c[2]: h["in_cp"][n] = round(h["in_cp"].get(n, 0.0) + dt, 1)
                    if now - h["t_trail"] >= TRAIL_S: h["t_trail"] = now; h["trail"].append([round(now - self.t0), round(x), round(z), int(ride)])
                h["last"] = (now, x, z)
            elif h["alive"] and h["last"] is not None:
                dl_ = [round(now - self.t0), round(h["last"][1]), round(h["last"][2]), None]; h["deaths"].append(dl_); h["path"] = []   # v59z86: a new life, a new path
                if h.get("drv"): self._drive_end(key, h, now, "died")
                lv_ = h.get("lastveh") if (h.get("lastveh") and now - h["lastveh"][2] < VEH_DEATH_S) else None
                self.pend_death.append((now, key, dl_, h["last"][1], h["last"][2], lv_))   # v59z57: cause resolved in tick (hit rows come late)
                if lv_ is None: self.pend_spots.append((key, self._cell(h["last"][1], h["last"][2]), -1, 0.0, 0.0))   # on-foot deaths only mark spots
                if lv_ is None and h.get("foot") is True and h["team"] in (1, 2):   # v59z85: the death map (on-foot deaths, 8 m cells per team)
                    kd_ = f"{h['team']},{int(math.floor(h['last'][1] / DEATH_CELL) * DEATH_CELL)},{int(math.floor(h['last'][2] / DEATH_CELL) * DEATH_CELL)}"; self.ldeath[kd_] = self.ldeath.get(kd_, 0) + 1
            h["alive"] = bool(alive)

    def _on_foot(self, x, y, z, pid=None):
        """v59z56: True = on foot on the ground, False = in / at a vehicle, None = unknown or off the ground (parachute, upper floor, water)"""
        veh = self.veh
        if veh is None: return None
        self._nv = None
        # v59z57 (quick test 2 FACT [V]: HUMANVEH 'in Sherman 19 s', the recorder saw 12.6 s - the vehicle list is polled every 0.5 s, a moving
        # tank's listed position trails the player's by speed x up to 0.5 s): the local player's own seat ('H' in a crew list) decides for him;
        # for every player the near-vehicle radius grows WALK_VEH_T x the vehicle's speed [D]
        # s8t345 (switch humanpid): the player whose seat the crew lists show as 'H' is the TRACKED human - id 255 as before (bf42brain _hjump_learn
        # passes LOCAL_PID for him; on a dedicated server 255 is a bot's id, never in the players poll) or his own id (human.py ctx.human_pid)
        hp_ = self.ctx.__dict__.get("human_pid") if HUMANPID_ON else None
        if pid is not None and (pid == LOCAL_PID or (hp_ is not None and pid == hp_)):
            for v in veh.v.values():
                if "H" in (v.get("crew") or []) and veh.alive(v): self._nv = v; return False
        for v in veh.v.values():
            if veh.alive(v) and math.hypot(v["x"] - x, v["z"] - z) < WALK_VEH_M + WALK_VEH_T * (v.get("speed") or 0.0) and abs((v.get("y") or y) - y) < 4.0: self._nv = v; return False
        vn = self.vn
        if vn is None: return None
        hg = vn.h_in(x, z)
        if hg is None: return None
        # v59z57 (quick walk test 23:42 FACT [V human_walk.json]: the walked cells had gaps exactly where the ground falls 80.5 -> 57.6 m within
        # ~20 m (BUNKERS' slope toward sandBase); the vehicle map's heights are 4 m samples, so on a steep slope the body is off the
        # interpolated surface by more than 2 m): tolerance = WALK_DY_M + the local relief over one height sample [D]
        c_ = vn.c; rel_ = max(abs(vn.height(x + dx_, z + dz_) - hg) for dx_, dz_ in ((c_, 0.0), (-c_, 0.0), (0.0, c_), (0.0, -c_)))
        if abs(y - hg) > WALK_DY_M + rel_: self.ctx.inc("hwalk_off_ground"); return None
        try:
            if self.nav.is_wet(x, z): return None
        except Exception: pass
        return True
    def _walk(self, key, now, x, z, foot):
        p = self.wprev.get(key); self.wprev[key] = (now, x, z, foot)
        if not foot: return
        self.walk.add((int(math.floor(x)), int(math.floor(z))))
        if p is None or not p[3] or now - p[0] > WALK_SEG_S: return
        d = math.hypot(x - p[1], z - p[2])
        if d > WALK_SEG_M or d < 0.25 or d / max(0.05, now - p[0]) > WALK_MAX_MS: return
        n = int(d / 0.25) + 1   # 0.25 m steps: every 1 m cell the straight leg touches (4-connected chain for the no-corner-cutting A*)
        for j in range(n + 1): self.walk.add((int(math.floor(p[1] + (x - p[1]) * j / n)), int(math.floor(p[2] + (z - p[2]) * j / n))))
    # ---- v59z57 helpers ----
    def _cell(self, x, z): return f"{int(math.floor(x / SPOT_CELL) * SPOT_CELL)},{int(math.floor(z / SPOT_CELL) * SPOT_CELL)}"
    def _trust(self):
        self.trusted = {}
        for k, v in self.spots.items():
            if v[0] >= SPOT_TRUST:
                x, z = (float(q) for q in k.split(",")); self.trusted[k] = (x + SPOT_CELL / 2, z + SPOT_CELL / 2, v[0], math.degrees(math.atan2(v[4], v[5])) if (v[4] or v[5]) else None)
    def trusted_pts(self): return list(self.trusted.values())
    def spot_bonus(self, x, z):
        """0..1: trusted human firing spots within SPOT_R of (x, z), score-weighted (commander defence positions)"""
        if not self.trusted: return 0.0
        tot = 0.0; cx, cz = math.floor(x / SPOT_CELL), math.floor(z / SPOT_CELL); n = int(SPOT_R // SPOT_CELL) + 1
        for dx in range(-n, n + 1):
            for dz in range(-n, n + 1):
                t_ = self.trusted.get(f"{int((cx + dx) * SPOT_CELL)},{int((cz + dz) * SPOT_CELL)}")
                if t_ and math.hypot(t_[0] - x, t_[1] - z) <= SPOT_R: tot += min(t_[2], SPOT_CAP) / SPOT_CAP
        return min(1.0, tot)
    def _death_cause(self, t_d, key, dl, x, z, lv=None):
        rec = [q for q in (self.ctx.__dict__.get("hits_on_human") or []) if t_d - DEATH_WIN_S <= q[0] <= t_d + DEATH_LATE_S]
        alive_h = sum(1 for h in self.H.values() if h.get("alive"))
        if lv is not None:   # v59z57 (quick test 2 FACT: the player died 2 s after his Sherman was destroyed - 'no hit on a human body recorded'):
            fa = (self.ctx.__dict__.get("fired_at") or {}).get(lv[0])   # the last brain bot that fired at that vehicle (crew / AT soldier / AT gun)
            if fa and t_d - fa[0] <= VEH_FIRE_S:
                b = self.ctx.bots.get(fa[1]) or {}; d = math.hypot(b["x"] - x, b["z"] - z) if b.get("x") is not None else None
                rec = None; info = dict(killer=fa[1], kind=fa[3], weapon=fa[2], dist=round(d) if d is not None else None, state=(self.ctx.plan.get(fa[1]) or {}).get("state"), in_vehicle=lv[1])
            elif not rec: rec = None; info = dict(killer=None, why="vehicle lost, no recorded shooter", in_vehicle=lv[1])
        if rec is None: pass
        elif not rec: info = dict(killer=None, why="no hit on a human body recorded")
        else:
            q = max(rec, key=lambda r: r[0]); i = q[1]; b = self.ctx.bots.get(i) or {}
            d = math.hypot(b["x"] - x, b["z"] - z) if b.get("x") is not None else None
            info = dict(killer=i, kind=q[2], weapon=q[3], dist=round(d) if d is not None else None, state=(self.ctx.plan.get(i) or {}).get("state"),
                        ambiguous=alive_h > 1 or None)
        dl[3] = info; self.ctx.inc("human_death_" + str(info.get("kind") or "unknown"))
        self.ctx.log(f"HUMANDEATH {key} at ({x:.0f},{z:.0f}): " + json.dumps(info, separators=(",", ":")))
    def _drive(self, key, h, now, v):
        c, vn = self.crew, self.vn
        if c is None or vn is None: return
        if c.role(v) not in DRIVE_ROLES or c.driver_of(v) is not None:   # not a land vehicle / a bot drives it
            if h.get("drv"): self._drive_end(key, h, now, "left")
            return
        S = h.get("drv")
        if S is not None and S["root"] != v["root"]: self._drive_end(key, h, now, "changed"); S = None
        if S is None:
            S = h["drv"] = dict(root=v["root"], name=v.get("name"), t0=now, dist=0.0, mov=0.0, still=0.0, stop_t=None, stop_max=0.0, stops=0,
                                k0=len(h["kills"]), hit0=h["hits"], px=v["x"], pz=v["z"], pt=now, pk=vn.k(v["x"], v["z"]))
        dt = now - S["pt"]; d = math.hypot(v["x"] - S["px"], v["z"] - S["pz"])
        if dt <= 0.0 or d > 60.0: S.update(px=v["x"], pz=v["z"], pt=now); return
        S["dist"] += d; spd = v.get("speed"); spd = d / dt if spd is None else spd
        if spd > DRV_MOVE_MS:
            S["mov"] += dt
            if S["stop_t"] is not None: S["stop_max"] = max(S["stop_max"], now - S["stop_t"]); S["stop_t"] = None
        else:
            S["still"] += dt
            if S["stop_t"] is None: S["stop_t"] = now; S["stops"] += 1
        if HDAFLOAT_ON:   # s8t461 HDAFLOAT (rules at HDAFLOAT_ON): afloat - no driven cells
            try: af_ = bool(c.amphibious(v) and c.veh_wet(v))
            except Exception: af_ = False
            if af_: self.ctx.inc("human_drive_afloat"); S.update(px=v["x"], pz=v["z"], pt=now); return
        ks = vn.k(v["x"], v["z"])
        if ks is not None: self.dsamp.add(ks)
        if d <= DRIVE_SEG_M:
            n = int(d / 2.0) + 1
            for j in range(1, n + 1):
                k = vn.k(S["px"] + (v["x"] - S["px"]) * j / n, S["pz"] + (v["z"] - S["pz"]) * j / n)
                if k is None: continue
                self.dcorr.add(k)
                if k != S["pk"]:
                    S["pk"] = k
                    if k in vn.prior or k in vn.ev: vn.note_pass(k); self.ctx.inc("vlearn_pass_human")   # the human's drive = evidence against a learned cell
        S.update(px=v["x"], pz=v["z"], pt=now)
    def _drive_end(self, key, h, now, why):
        S = h.pop("drv", None)
        if not S: return
        h["lastveh"] = (S["root"], S["name"], now)   # v59z57: a death soon after = a death in / with this vehicle
        dur = now - S["t0"]
        if dur < 3.0: return
        if S["stop_t"] is not None: S["stop_max"] = max(S["stop_max"], now - S["stop_t"])
        kl = h["kills"][S["k0"]:]; kd = [k[1] for k in kl if k[1] is not None]
        st = self.ctx.stats; bt = st.get("tank_drv_ticks", 0) - self.tk0[0]; bm = st.get("tank_drv_moving", 0) - self.tk0[1]
        r = dict(veh=S["name"], s=round(dur), m=round(S["dist"]), spd=round(S["dist"] / max(1.0, dur), 1), moving_pct=round(100.0 * S["mov"] / max(1.0, S["mov"] + S["still"])),
                 stops=S["stops"], stop_max_s=round(S["stop_max"]), kills=len(kl), kill_m=kd, hits=h["hits"] - S["hit0"], end=why,
                 bot_tanks_moving_pct=round(100.0 * bm / bt) if bt > 0 else None)
        h.setdefault("drives", []).append(r); self.ctx.inc("human_drives"); h["lastveh"] = (S["root"], S["name"], now)
        self.ctx.log(f"HUMANTANK {key} " + json.dumps(r, separators=(",", ":")))
    def _apply_spots(self):
        """round end: pending kills / deaths -> human_spots.json with each human's weight this round"""
        if not self.pend_spots or not self.spot_path: self.pend_spots = []; return 0
        w = {}
        for key, h in self.H.items(): w[key] = max(SPOT_W_MIN, min(SPOT_W_MAX, (len(h["kills"]) + 1.0) / (len(h["deaths"]) + 1.0)))
        try: d = json.load(open(self.spot_path))
        except (OSError, ValueError): d = {}
        c = d.setdefault("cells", {}); d["note"] = "v59z57 human firing spots: '4 m cell' -> [score, kills, deaths, rounds, bearing x sum, bearing z sum]; score = sum of the player's weight per kill - 1 per human death"
        seen = set()
        for key, cell, sg, bx, bz in self.pend_spots:
            e = c.setdefault(cell, [0.0, 0, 0, 0, 0.0, 0.0])
            if sg > 0: e[0] += w.get(key, 1.0); e[1] += 1; e[4] += bx; e[5] += bz
            else: e[0] -= SPOT_DEATH_W; e[2] += 1
            e[0] = round(e[0], 2); e[4] = round(e[4], 2); e[5] = round(e[5], 2)
            if cell not in seen: seen.add(cell); e[3] += 1
        n = len(self.pend_spots); self.pend_spots = []
        try:
            tmp = self.spot_path + ".tmp"; json.dump(d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.spot_path)
        except OSError as e: self.ctx.log(f"HUMANSPOTS write failed {e!r}"); return 0
        self.spots = c; self._trust()
        self.ctx.log(f"HUMANSPOTS {n} kill / death marks this round -> {len(c)} cells, {len(self.trusted)} trusted (weights {json.dumps({k: round(v, 2) for k, v in w.items()})})")
        return n
    def save_drive(self):
        if (not self.dcorr and not self.dsamp) or not self.drive_path or self.vn is None: self.dcorr = set(); self.dsamp = set(); return 0
        try: d = json.load(open(self.drive_path))
        except (OSError, ValueError): d = {}
        if d.get("cell") not in (None, self.vn.c): d = {}
        c = d.setdefault("cells", {}); d["cell"] = self.vn.c
        d["note"] = "v59z57 cells of the vehicle map a human DROVE through: 'x,z' coarse cell centre -> [route rounds, sampled rounds]; route = cheaper for bot vehicles, sampled + blocked = opened"
        for k in self.dcorr | self.dsamp:
            key = self.vn._key(k); e = c.get(key, [0, 0]); c[key] = [e[0] + (1 if k in self.dcorr else 0), e[1] + (1 if k in self.dsamp else 0)]
        n = len(self.dcorr | self.dsamp); self.dcorr = set(); self.dsamp = set()
        try:
            tmp = self.drive_path + ".tmp"; json.dump(d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.drive_path)
            self.ctx.log(f"HUMANDRIVE {n} driven cells this round -> {self.drive_path} ({len(c)} cells in all)")
        except OSError as e: self.ctx.log(f"HUMANDRIVE write failed {e!r}")
        return n
    def save_walk(self):
        """v59z56: merge this round's walked cells into Maps/<level>/human_walk.json ('x,z' 1 m cell -> rounds), then start a new set"""
        if not self.walk or not self.walk_path: self.walk = set(); return 0
        try: d = json.load(open(self.walk_path))
        except (OSError, ValueError): d = {}
        c = d.setdefault("cells", {}); d["note"] = "v59z56 cells a human player walked on the ground: 'x,z' 1 m cell -> rounds; opened on the walking map at the next start"
        for (cx, cz) in self.walk: k = f"{cx},{cz}"; c[k] = c.get(k, 0) + 1
        n = len(self.walk); self.walk = set()
        try:
            tmp = self.walk_path + ".tmp"; json.dump(d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.walk_path)
            self.ctx.log(f"HUMANWALK {n} walked cells this round -> {self.walk_path} ({len(c)} cells in all)")
        except OSError as e: self.ctx.log(f"HUMANWALK write failed {e!r}")
        return n

    def _hold_note(self, key, h, now, x, z, foot):
        """v59z85: seconds a human stands still on foot (HOLD_MIN_S+ below HOLD_STILL_MS) within HOLD_MAX_M of a flag his team holds -> 2 m cell"""
        p = self.hprev.get(key); self.hprev[key] = (now, x, z, foot is True)
        if foot is not True or p is None or not p[3]: self.hrun.pop(key, None); return
        dt = now - p[0]
        if dt <= 0.0 or dt > 1.2 or math.hypot(x - p[1], z - p[2]) / dt > HOLD_STILL_MS: self.hrun.pop(key, None); return
        if now - self.hrun.setdefault(key, p[0]) < HOLD_MIN_S or h["team"] not in (1, 2): return
        cps = getattr(self.nav, "cps", None) or {}
        if not cps: return
        n = min(cps, key=lambda c: math.hypot(cps[c][0] - x, cps[c][1] - z))
        if math.hypot(cps[n][0] - x, cps[n][1] - z) > HOLD_MAX_M or (getattr(self.cps, "owner", {}) or {}).get(n) != h["team"]: return
        e = self.lhold.setdefault(f"{cps[n][0]:.0f},{cps[n][1]:.0f}|{h['team']}|{int(math.floor(x / HOLD_CELL) * HOLD_CELL)},{int(math.floor(z / HOLD_CELL) * HOLD_CELL)}", [0.0, []])
        if e[0] < HOLD_ROUND_CAP_S: e[0] += dt
        nm = h.get("name") or key
        if nm not in e[1]: e[1].append(nm)
    def save_lessons(self):
        """v59z85: this round's hold cells / on-foot deaths / capture group sizes of the human players -> merged into Maps/<level>/replay_learned.json"""
        if not self.learn_path or not (self.lhold or self.ldeath or self.lcap): return
        try: d = json.load(open(self.learn_path))
        except (OSError, ValueError): d = {}
        HD = d.setdefault("hold", {}); DT = d.setdefault("deaths", {}); TC = d.setdefault("tactics", {}).setdefault("cap_att", {}); sec = 0.0
        sn_ = scrub_learned(d) if ANON_ON else 0; seen_ = set()   # s8t347: names of earlier rounds / replays -> counts
        for k, v in self.lhold.items():
            e = HD.setdefault(k, [0.0, 0 if ANON_ON else []]); e[0] = round(e[0] + v[0], 1); sec += v[0]
            for nm in v[1]: add_player(e, 1, nm, seen_)   # s8t347: + each player of this round once (a count; a name list with anonplayers 0)
        if sn_: self.ctx.log(f"HUMANLEARN {sn_} stored player lists turned into counts (no names, s8t347)")
        for k, n in self.ldeath.items(): DT[k] = DT.get(k, 0) + n
        for t, a in self.lcap.items(): TC[str(t)] = (TC.get(str(t)) or []) + a; TC[str(t)] = TC[str(t)][-CAP_KEEP:]
        d["live_rounds"] = int(d.get("live_rounds") or 0) + 1
        d["live_note"] = "v59z85 brainlib/humanrec.py save_lessons: hold / deaths / tactics.cap_att also come from the human players of every round"
        tmp = self.learn_path + ".tmp"; json.dump(d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.learn_path)
        self.ctx.log(f"HUMANLEARN {len(self.lhold)} hold cells ({sec:.0f} s), {sum(self.ldeath.values())} on-foot deaths, capture groups {dict(self.lcap)} of this round -> {self.learn_path} (live rounds {d['live_rounds']}; hold cells {len(HD)}, death cells {len(DT)} in all)")
        self.lhold = {}; self.ldeath = {}; self.lcap = {}
    def tick(self, now):
        if now - self.t_poll >= POLL_S: self.t_poll = now; self.ctx.send("players")
        while self.pend_death and now - self.pend_death[0][0] >= DEATH_LATE_S:
            try: self._death_cause(*self.pend_death.pop(0))
            except Exception as e: self.ctx.inc("humanrec_death_cause_exc"); self.ctx.log(f"HUMANDEATH error {e!r}") if self.ctx.stats["humanrec_death_cause_exc"] <= 3 else None
        own = getattr(self.cps, "owner", {}) or {}
        for n, o in own.items():
            if n in self.owner and self.owner[n] != o and o in (1, 2):
                c = (getattr(self.nav, "cps", None) or {}).get(n)
                hc_ = 0
                for key, h in self.H.items():   # s8t479 (tests/test_static.py undef check): 'key' was read below without being set in this loop (only with switch anonplayers 0)
                    if c and h["team"] == o and h["alive"] and h["last"] and math.hypot(h["last"][1] - c[0], h["last"][2] - c[1]) < c[2]:
                        h["captures"].append([round(time.time() - self.t0), n]); hc_ += 1
                        if self.strat is not None:   # v59z86: which point, by which route
                            try: self.strat.note_capture(o, n, list(h.get("path") or []), len(h["captures"]) == 1, h.get("name") or ("" if ANON_ON else key))   # s8t347: no name stored
                            except Exception as e: self.ctx.inc("hstrat_exc"); (self.ctx.stats["hstrat_exc"] <= 3) and self.ctx.log(f"HSTRAT note failed {e!r}")
                if hc_ and c:   # v59z85: a capture a human took part in - the size of the group (humans + own bots within CAP_M of the flag)
                    try:
                        na_ = sum(1 for h in self.H.values() if h["team"] == o and h["alive"] and h["last"] and math.hypot(h["last"][1] - c[0], h["last"][2] - c[1]) < CAP_M)
                        if self.crew is not None: na_ += sum(1 for j, b in self.ctx.bots.items() if b.get("kind") == 2 and not b.get("person") and b.get("x") is not None and self.crew.team(j) == o and math.hypot(b["x"] - c[0], b["z"] - c[1]) < CAP_M)
                        self.lcap.setdefault(o, []).append(na_)
                    except Exception: self.ctx.inc("humanrec_cap_exc")
            self.owner[n] = o

    def bot_death(self, i, t, now, last_t=None, spawn_t=None):
        """v59z56: credited when the human's hit is the bot's LAST hit in this life (deaths are often seen late, at the respawn - the old 5 s
        window from the death sighting gave 0 kills in s8t109 while 31 axis deaths had a non-bot killer); without those times: KILL_S"""
        hl_ = getattr(self.ctx, "human_last_hit", None) or {}; lh = hl_.get(i)
        if not lh: return
        if spawn_t is not None and lh[0] <= spawn_t: return
        if last_t is not None:
            if abs(last_t - lh[0]) > 0.5: return
        elif time.time() - lh[0] > KILL_S: return
        hl_.pop(i, None)
        key = self.ids.get(lh[1])
        if key is None or key not in self.H: return
        h = self.H[key]; b = self.ctx.bots.get(i) or {}
        # v59z121 (FACT [V log 01:09-01:15]: humans_round.json kills at 268-451 m, HUMANSUM 'kill_m_avg 341', while the HUMANHIT lines gave 73 / 79 m
        # and a fight at 4 m - the victim's position was read when the death was seen, often at its respawn): the distance at the human's last
        # hit on this bot (hits.py, within KILL_HIT_S of that hit), else unknown
        hd_ = (self.ctx.__dict__.get("human_hit_d") or {}).get(i)
        d = hd_[1] if (hd_ is not None and abs(hd_[0] - lh[0]) <= KILL_HIT_S) else None
        h["kills"].append([round(time.time() - self.t0), round(d) if d is not None else None])
        if h.get("foot") and d is not None and d > 1.0:   # v59z57 firing spot (on foot only)
            self.pend_spots.append((key, self._cell(h["last"][1], h["last"][2]), 1, (b["x"] - h["last"][1]) / d, (b["z"] - h["last"][2]) / d))

    def note_hit(self, pid):
        key = self.ids.get(pid)
        if key in self.H: self.H[key]["hits"] += 1

    def round_end(self, partial=False):
        """-> compact summary per human; writes humans_round.json (overwrite); a finished round resets the recorder"""
        now_ = time.time()
        for key, h in self.H.items():   # v59z57: open drive sessions and unresolved deaths close with the round
            if h.get("drv"): self._drive_end(key, h, now_, "round end")
        while self.pend_death:
            try: self._death_cause(*self.pend_death.pop(0))
            except Exception: self.ctx.inc("humanrec_death_cause_exc")
        mins = max(0.1, (time.time() - self.t0) / 60.0); out = {}; full = {}
        for key, h in self.H.items():
            kd = [k[1] for k in h["kills"] if k[1] is not None]
            out[key] = dict(team=h["team"], kills=len(h["kills"]), deaths=len(h["deaths"]), kill_m_avg=round(sum(kd) / len(kd)) if kd else None,
                            hits=h["hits"], captures=len(h["captures"]), walk_m=round(h["walk_m"]), ride_m=round(h["ride_m"]),
                            ride_pct=round(100.0 * h["ride_s"] / max(1.0, h["alive_s"])), cp_s={n: round(s) for n, s in h["in_cp"].items()},
                            drives=len(h.get("drives") or []), killed_by={})
            for dd in h["deaths"]:   # v59z57 death causes by kind
                kk = (dd[3] or {}).get("kind") if len(dd) > 3 else None; out[key]["killed_by"][kk or "unknown"] = out[key]["killed_by"].get(kk or "unknown", 0) + 1
            full[key] = {k: v for k, v in h.items() if k not in ("last", "t_trail", "alive", "drv", "foot", "path")}
        try:
            tmp = self.path + ".tmp"
            json.dump({"when": time.strftime("%Y-%m-%d %H:%M:%S"), "minutes": round(mins, 1), "partial": partial, "humans": full}, open(tmp, "w"))
            os.replace(tmp, self.path)
        except OSError as e: self.ctx.log(f"HUMANREC write failed {e!r}")
        self.ctx.log("HUMANSUM " + json.dumps(out, separators=(",", ":")))
        try: self.save_walk()   # v59z56
        except Exception as e: self.ctx.log(f"HUMANWALK save failed {e!r}")
        for fn_ in (self._apply_spots, self.save_drive, self.save_lessons) + ((self.strat.save,) if self.strat is not None else ()):   # v59z57; v59z85 save_lessons; v59z86 strategy
            try: fn_()
            except Exception as e: self.ctx.log(f"HUMANREC {fn_.__name__} failed {e!r}")
        if not partial: self.H = {}; self.t0 = time.time(); self.tk0 = (self.ctx.stats.get("tank_drv_ticks", 0), self.ctx.stats.get("tank_drv_moving", 0))
        return out
