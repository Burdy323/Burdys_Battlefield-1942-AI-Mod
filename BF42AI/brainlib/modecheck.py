"""s8t347 (USER 2026-12-05, step 5 of BF42AI_review_of_DISCUSS_WITH_BURD.md: 'make sure that the map data comes from the appropriate game mode (i.e. any
differences between Conquest and Coop such as the flags)'; rule TIED at brainlib/level.py). When two game modes of a level place the very same control
points, brainlib/level.detect cannot tell them apart by the live points (CURRENT['tied'] holds both; match ranks co-op first) - yet their vehicles and
guns may differ (crew.mode_spawns, gunner.map). The game's own vehicles tell the mode:
  a vehicle that stands still with nobody in it within SPAWN_M of a spawner of its template in one mode's list, while that template has no spawner
  within FAR_M in another tied mode's list, is one vote for the first mode (each vehicle once). DECIDE_N votes, DECIDE_SHARE of them for one mode ->
  that mode: written to Maps/<key>/mode_seen.json (the next detect picks it on a tie). When it is not the mode this brain loaded, tick() returns
  'restart' - bf42brain hands over to a fresh brain (the brainlib/reload.py way, DLL launches only) at most RESTART_MAX times per RESTART_GAP_S
  per level: a flip-flop (X -> Y -> X) stops after one return, while a round in the other mode soon after a restart (Conquest, then co-op on the
  same map within the gap - the remembered mode is the wrong one) still gets its restart (review s8t347; was once per gap).
  Modes whose spawner lists are the same (to SPAWN_M) cannot be told apart: no check (nothing would differ). No verdict within GIVEUP_S: stops.
[D] numbers. Switch 'modecheck'."""
import json, math, os, time
SPAWN_M, FAR_M, DECIDE_N, DECIDE_SHARE, GIVEUP_S, RESTART_GAP_S, RESTART_MAX, TICK_S = 3.0, 10.0, 4, 0.8, 900.0, 1800.0, 2, 2.0
try:
    from . import switches as _sw; ON = _sw.flag("modecheck", True)
except Exception: ON = True

def _spawn_lists(vmap, guns, modes):
    """{mode: [(template names lower, x, z)]} from vehicles.json (as built) + guns.json (as built)"""
    out = {m: [] for m in modes}
    for m in modes:
        k = "vehicle_spawns" if m in ("singleplayer", "coop") else f"vehicle_spawns_{m}"
        for s in (vmap or {}).get(k) or []:
            p = s.get("pos"); ts = {str(t).lower() for t in (s.get("templates") or {}).values() if t}
            if p and ts: out[m].append((ts, float(p[0]), float(p[2])))
    for g in guns or []:
        p = g.get("pos"); ts = {str(b.get("pco")).lower() for b in (g.get("byTeam") or {}).values() if b.get("pco")}
        if not p or not ts: continue
        for m in [str(q).lower() for q in (g.get("modes") or [])]:
            if m in out: out[m].append((ts, float(p[0]), float(p[2])))
    return out

def _same(a, b):
    """two spawner lists the same (each entry has one of the same templates within SPAWN_M in the other)?"""
    if len(a) != len(b): return False
    near = lambda e, L: any(e[0] & f[0] and (e[1] - f[1]) ** 2 + (e[2] - f[2]) ** 2 <= SPAWN_M ** 2 for f in L)
    return all(near(e, b) for e in a) and all(near(f, a) for f in b)

class ModeCheck:
    def __init__(self, ctx, here, info, veh, gunner=None, log=None):
        self.ctx, self.here, self.veh, self.log = ctx, here, veh, (log or ctx.log)
        self.key = (info or {}).get("key"); self.mode = ((info or {}).get("mode") or "").lower()
        tied = [str(m).lower() for m in ((info or {}).get("tied") or [])]
        self.on = ON and bool(self.key) and len(tied) > 1; self.verdict = None; self.t0 = time.time(); self.t_tick = 0.0
        self.votes = {}; self.seen = set(); self.lists = {}
        if not self.on: return
        self.lists = _spawn_lists(getattr(veh, "mapd_file", None) or getattr(veh, "mapd", None), getattr(gunner, "map_file", None) if gunner is not None else None, tied)
        ms = list(self.lists)
        if all(_same(self.lists[ms[0]], self.lists[m]) for m in ms[1:]):
            self.on = False
            self.log(f"MODECHECK the modes {tied} place the same points and the same vehicle / gun spawners - nothing differs, {self.mode} stays"); return
        self.votes = {m: 0 for m in ms}
        self.log(f"MODECHECK the modes {tied} place the same points but other spawners ({', '.join(f'{m} {len(L)}' for m, L in self.lists.items())}) - "
                 f"{self.mode} loaded; where the game's empty vehicles stand decides (Maps/{self.key}/mode_seen.json)")

    def tick(self, now):
        """-> None, or 'restart' once when the verdict is another mode than the loaded one"""
        if not self.on or now - self.t_tick < TICK_S: return None
        self.t_tick = now
        if now - self.t0 > GIVEUP_S:
            self.on = False; self.log(f"MODECHECK no verdict in {GIVEUP_S:.0f} s (votes {self.votes}) - {self.mode} stays"); return None
        for root, v in list((getattr(self.veh, "v", None) or {}).items()):
            if root in self.seen or v.get("crew") or (v.get("speed") or 0.0) > 0.3: continue
            self.seen.add(root); nm = str(v.get("name") or "").lower()
            if not nm: continue
            best = {m: min((math.hypot(x - v["x"], z - v["z"]) for ts, x, z in L if nm in ts), default=math.inf) for m, L in self.lists.items()}
            near = [m for m, d in best.items() if d <= SPAWN_M]
            if len(near) == 1 and any(d > FAR_M for m, d in best.items() if m != near[0]):
                self.votes[near[0]] += 1; self.ctx.inc("modecheck_vote")
        n = sum(self.votes.values())
        if n < DECIDE_N: return None
        top = max(self.votes, key=self.votes.get)
        if self.votes[top] < DECIDE_SHARE * n: return None
        self.on = False; self.verdict = top
        prev = self._read(); restart = top != self.mode; t_ = time.time(); prev = prev if isinstance(prev, dict) else {}
        try: rs = [float(q) for q in (prev.get("restarts") or ([prev["restart_t"]] if prev.get("restart_t") else [])) if t_ - float(q) < RESTART_GAP_S]
        except (TypeError, ValueError): rs = []
        if restart and len(rs) >= RESTART_MAX:
            restart = False; self.log(f"MODECHECK the vehicles say {top} (votes {self.votes}), {self.mode} loaded - {len(rs)} restarts for the mode in the last {RESTART_GAP_S:.0f} s: no more")
        if restart: rs.append(t_)
        rec = {"mode": top, "votes": self.votes, "loaded": self.mode, "when": time.strftime("%Y-%m-%d %H:%M"), "restart_t": max(rs, default=0.0), "restarts": rs,
               "note": "brainlib/modecheck.py: the game mode the vehicles showed when the modes place the same points (read by brainlib/level.detect)"}
        try:
            fp = os.path.join(self.here, "Maps", self.key, "mode_seen.json")
            with open(fp + ".tmp", "w") as f: json.dump(rec, f)
            os.replace(fp + ".tmp", fp)
        except OSError as e: self.log(f"MODECHECK mode_seen.json not written {e!r}"); restart = False
        self.log(f"MODECHECK verdict {top} (votes {self.votes}, loaded {self.mode})" + (" - the brain hands over to a fresh one that loads it" if restart else ""))
        return "restart" if restart else None

    def _read(self):
        try: return json.load(open(os.path.join(self.here, "Maps", self.key, "mode_seen.json")))
        except (OSError, ValueError): return {}
