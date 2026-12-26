"""s8t479 WATCHDOG (USER 2026-12-20 'work through all six', item 1): one monitor for every bot - is it getting anywhere?

FACTS [V HANDOFF s8t466-s8t478]: nearly every bug of the last test rounds was a bot not getting nearer its goal for a long time - the B26 idling
600 s at base (s8t478), men stopped in front of the player's half-track (s8t478), 7 Axis vehicles 5 min at their base flag (s8t478), the M19 stuck
all round (s8t477), the jeep looping a tree / half-track rocking 34202 ticks / circling men (s8t475-476), bot59 75 s in the shallows (s8t473). Each
got its own detector after the user saw it (ORBITSTOP, ORBITSPIN, MANCIRCLE, CREEPCALM, VLOOP ...); nothing general existed (tools/roundreport.py
had no progress check).

RULE [D] (switch wdog, default 1 = log only): every SAMPLE_S each living bot row is sampled (position, kind: foot / drive / boat / plane / seat,
a label = the owning module's state, the goal when one is known). Every EVAL_S (staggered per bot) the pure detector `detect` looks at the
recent track for:
  ORBIT   2+ closed loops in the window (turned >= LOOP_TURN the same way and back within orad of the loop's start: circling a point / a tree)
  ROCK    many back-and-forth reversals with no net movement (creep / halt rocking, shunting) - not for foot fight states (strafing is meant)
  NOPROG  a fixed goal (within GOAL_SAME_M) no nearer by PROG_M over the window while not there
  IDLE    standing still for IDLE_S while the label is not a hold-by-design state (HOLD / guns / heal ...) - a pilot on the ground too
  GROUND  a manned plane that gained no height (< GROUND_DY) for its window: short take-off rolls that stop (the s8t478 B26 rolled 60-100 m,
          stopped, its pilot was thrown out, again - never airborne in 600 s; neither IDLE nor ORBIT saw it)
An episode logs 'WDOG <pattern> bot N ...' once when it starts and 'WDOGEND <pattern> bot N <secs> s' when it ends; the round end logs
'WDOGSUM' lines (top places by bot-seconds, grouped by pattern / kind / label / 10 m cell) for tools/roundreport.py. Escapes only with switch
wdogfix 1 (default 0 until a played round shows what the watchdog catches): foot -> the plan is dropped (the main loop plans again), driver ->
the crew route is planned again; one try per bot per FIX_COOL_S.

The detector is pure Python (no ctx) so tools/wdogreplay.py runs the SAME rules over replay tracks. 0 = no watchdog (as before)."""
import collections, json, math, os

SAMPLE_S = 0.5          # [D] two samples per bot per second (a man circling 1-2 m round a point loops in ~2 s: 1 Hz read it as back-and-forth)
EVAL_S = 5.0            # [D] each bot judged every 5 s (staggered)
KEEP_S = 200.0          # [D] track kept per bot (the longest window + slack)
# per kind: orbit window / min path / max radius, rock window / reversals / max radius, no-progress window / min progress / arrive, idle window
KIND = {
    "foot":  dict(ow=20.0, opath=20.0, orad=6.0, rw=20.0, rrev=8, rrad=3.0, pw=40.0, prog=3.0, arr=4.0, iw=180.0, step=0.3),
    "drive": dict(ow=30.0, opath=40.0, orad=15.0, rw=30.0, rrev=6, rrad=8.0, pw=60.0, prog=8.0, arr=12.0, iw=150.0, step=0.5),
    "boat":  dict(ow=45.0, opath=60.0, orad=25.0, rw=40.0, rrev=6, rrad=10.0, pw=90.0, prog=10.0, arr=25.0, iw=240.0, step=0.5),
    "plane": dict(ow=0.0, opath=0.0, orad=0.0, rw=0.0, rrev=0, rrad=0.0, pw=0.0, prog=0.0, arr=0.0, iw=90.0, step=1.0, gw=120.0),
}
LOOP_TURN = 330.0       # [D] one closed loop = the heading turned this far the same way and came back near its start
REV_DOT = -0.5          # [D] successive steps more than 120 deg apart = a reversal
GOAL_SAME_M = 3.0       # [D] a goal that moved more than this restarts the no-progress clock
IDLE_RAD = 2.0          # [D] 'still' = within 2 m of the window's centre
GROUND_DY = 8.0         # [D] a plane whose height stayed within 8 m over its GROUND window never flew
JUMP_M = 40.0           # [D] a sample this far from the last within 1.5 s = respawn / teleport -> new track
END_EVALS = 2           # [D] an episode ends after 2 clean evaluations
FIX_COOL_S = 60.0       # [D] one escape per bot per minute (wdogfix)
FIX_AFTER = 2           # [D] escape only after the pattern held 2 evaluations
LOG_CAP = 400           # [D] WDOG / WDOGEND lines per round
FOOT_FIGHT = ("FIGHT", "FMOVE", "FSEARCH", "VFIGHT", "WIN", "WINHOLD", "DODGE", "GREN", "HUNT", "UNDERFIRE", "NOCOVER", "GFLANK", "VHUNT", "VCOVER", "DOORGREN")
STATIC_OK = ("HOLD", "GUN", "HEAL", "REPAIR", "MINE", "DISARM", "SUPPLY", "SNIPE", "DEF", "post", "battery", "arty", "halt", "gunner", "park", "PRE")


def _static(lab):
    """[D] a label that stands still by design (no IDLE, no NOPROG: s8t479 sim - OBJHOLD holders stand a few m off their exact point);
    a walk to such a job (GUNWALK, HEALGO) is not one"""
    s0 = lab.split(":")[0]
    if "WALK" in s0 or s0.endswith("GO"): return False
    return any(s in lab for s in STATIC_OK)
# s8t480 MISSIONHOLD (SECOND SOAK: WDOG IDLE 'drive:td:-:StuG3G' 211 + 165 bot-s = 'halt mission:td' on its ambush spot, 'drive:apc:support:Hanomag'
# 232 bot-s = its support post): a vehicle halted by its own mission (crew st['halt_why'] 'mission:<goal source>') and an APC's support post stand
# still by design - label mode 'halt' / 'support' (STATIC_OK). Not the halts that mean a problem (jam, queue, crew wait). Switch missionhold.
try:
    from . import switches as _sw480
    MISSIONHOLD_ON = _sw480.flag("missionhold", True)
except Exception: MISSIONHOLD_ON = True
HOLD_WHY = "mission:"
HOLD_NOT = ("mission:None",)
if MISSIONHOLD_ON: STATIC_OK = STATIC_OK + ("support",)
REPAIR_NEAR_M = 4.0   # [D] an engineer this near the thing he mends steps about, he does not circle
BOAT_HINTS = ("lcvp", "ship", "boat", "destroyer", "carrier", "sub", "battleship", "craft", "lct", "lvt")


def _ad(a, b):
    """signed smallest angle a - b in degrees"""
    return (a - b + 180.0) % 360.0 - 180.0


def detect(pts, kind, label="", goal=None, now=None):
    """pure rule: pts = [(t, x, z, gx, gz[, y])] oldest first (gx / gz None = no goal, y for GROUND); returns [(pattern, info)] - same rules live and offline"""
    P = KIND.get(kind)
    if not P or len(pts) < 3: return []
    now = pts[-1][0] if now is None else now; out = []
    def win(w, cap=0):
        ws = [p for p in pts if p[0] >= now - w]
        return ws[::max(1, len(ws) // cap)] if cap and len(ws) > cap else ws   # long windows thinned (cost), the end point kept below
    def rad(ws):
        cx = sum(p[1] for p in ws) / len(ws); cz = sum(p[2] for p in ws) / len(ws)
        return max(math.hypot(p[1] - cx, p[2] - cz) for p in ws)
    def steps(ws):
        st = []
        for a, b in zip(ws, ws[1:]):
            dx, dz = b[1] - a[1], b[2] - a[2]; d = math.hypot(dx, dz)
            if d >= P["step"] * max(0.5, b[0] - a[0]): st.append((dx, dz, d))
        return st
    lab = label or ""
    if P["ow"] and pts[-1][0] - pts[0][0] >= P["ow"] * 0.9:
        # closed loops: the heading turned >= LOOP_TURN the same way and the track came back within orad of where that turn began; 2+ loops in the
        # window = ORBIT (the s8t476 jeep looped a tree twice while drifting 70 m - a radius-of-the-window test missed it)
        ws = win(P["ow"]); st = []
        for a, b in zip(ws, ws[1:]):
            dx, dz = b[1] - a[1], b[2] - a[2]; d = math.hypot(dx, dz)
            if d >= P["step"] * max(0.5, b[0] - a[0]): st.append((dx, dz, d, b[1], b[2]))
        path = sum(q[2] for q in st)
        if path >= P["opath"] and len(st) >= 6:
            C = [0.0]
            for a, b in zip(st, st[1:]):
                dd = _ad(math.degrees(math.atan2(b[0], b[1])), math.degrees(math.atan2(a[0], a[1])))
                C.append(C[-1] + (dd if abs(dd) < 150.0 else 0.0))   # reversals are ROCK, not ORBIT
            loops = 0; i0 = 0; tot = 0.0
            for j in range(1, len(st)):
                for i in range(i0, j):
                    if abs(C[j] - C[i]) >= LOOP_TURN and math.hypot(st[j][3] - st[i][3], st[j][4] - st[i][4]) <= P["orad"]:
                        loops += 1; tot += C[j] - C[i]; i0 = j; break
            if loops >= 2 and lab.startswith("REPAIR") and pts[-1][3] is not None and all(math.hypot(p[1] - p[3], p[2] - p[4]) <= REPAIR_NEAR_M for p in ws[-3:] if p[3] is not None): loops = 0   # s8t494 (bot46 16:24:42): walked up, then round its patient
            if loops >= 2 and abs(tot) >= 0.9 * loops * LOOP_TURN: out.append(("ORBIT", dict(loops=loops, turn=round(tot), path=round(path, 1))))   # same way round (an S-bend is not an orbit)
    if P["rw"] and pts[-1][0] - pts[0][0] >= P["rw"] * 0.9 and not (kind == "foot" and lab.split(":")[0] in FOOT_FIGHT):
        ws = win(P["rw"]); st = steps(ws); rev = 0
        for a, b in zip(st, st[1:]):
            if (a[0] * b[0] + a[1] * b[1]) < REV_DOT * a[2] * b[2]: rev += 1
        r = rad(ws)
        if rev >= P["rrev"] and r <= P["rrad"]: out.append(("ROCK", dict(rev=rev, rad=round(r, 1))))
    if P["pw"] and goal is not None and pts[-1][0] - pts[0][0] >= P["pw"] * 0.9 and not _static(lab):
        ws = [p for p in win(P["pw"], 90) if p[3] is not None] + ([pts[-1]] if pts[-1][3] is not None else [])
        if len(ws) >= 3 and all(math.hypot(p[3] - goal[0], p[4] - goal[1]) <= GOAL_SAME_M for p in ws) and ws[0][0] <= now - P["pw"] * 0.85:
            d0 = math.hypot(ws[0][1] - goal[0], ws[0][2] - goal[1]); dn = math.hypot(ws[-1][1] - goal[0], ws[-1][2] - goal[1])
            best = min(math.hypot(p[1] - goal[0], p[2] - goal[1]) for p in ws)
            if dn > P["arr"] and d0 - best < P["prog"]: out.append(("NOPROG", dict(d=round(dn, 1), gain=round(d0 - best, 1))))
    if P["iw"] and pts[-1][0] - pts[0][0] >= P["iw"] * 0.95 and not _static(lab):
        ws = win(P["iw"], 90) + [pts[-1]]
        if len(ws) >= 3 and rad(ws) <= IDLE_RAD: out.append(("IDLE", dict(s=round(ws[-1][0] - ws[0][0]))))
    if P.get("gw") and pts[-1][0] - pts[0][0] >= P["gw"] * 0.95 and len(pts[-1]) > 5 and pts[-1][5] is not None:
        ws = [p for p in win(P["gw"], 90) if len(p) > 5 and p[5] is not None]
        if len(ws) >= 3 and ws[-1][0] - ws[0][0] >= P["gw"] * 0.9 and max(p[5] for p in ws) - min(p[5] for p in ws) < GROUND_DY:
            out.append(("GROUND", dict(dy=round(max(p[5] for p in ws) - min(p[5] for p in ws), 1), s=round(ws[-1][0] - ws[0][0]))))
    return out


def stints(drv):
    """number of separate stints in a driver seat: [(t, who)] oldest first; a new stint = another driver or a gap > 1.5 s (out and in again)"""
    n = 0; last = None
    for t, q in drv:
        if last is None or q != last[1] or t - last[0] > 1.5: n += 1
        last = (t, q)
    return n


def kind_of(vt, name, driver, pilot, mobile=True):
    """kind of a seated bot from its vehicle's type / template: pilot -> plane, driver -> boat / drive, else seat; a gun with no engine in the
    vehicle data (mobile False: MG nests, towed guns, flak) is a seat - standing still is its job"""
    vt = (vt or ""); n = (name or "").lower(); low = vt.lower()
    if pilot or vt in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber") or "heli" in low: return "plane" if (pilot or driver) else "seat"
    if not driver or not mobile: return "seat"
    return "boat" if any(h in low or h in n for h in BOAT_HINTS) and "lvt" not in n else "drive"


class Watchdog:
    def __init__(self, ctx, crew=None, gunuse=None, here=None, level_dir=None, fix=False):
        self.ctx, self.crew, self.gunuse, self.fix = ctx, crew, gunuse, fix
        self.tr = {}; self.t_s = -1e9; self.next_eval = {}; self.ep = {}; self.groups = {}; self.fixed = {}; self.sol = {}
        self.level_dir = level_dir; self.data0 = self._data_sig()

    # ---- the map data the brain loaded vs what is on disk now (preflight's runtime half) ----
    def _data_sig(self):
        if not self.level_dir: return None
        try:
            bj = json.load(open(os.path.join(self.level_dir, "build.json")))
            return (bj.get("gen"), bool(bj.get("fast_done")), bool(bj.get("slow_done")), round(os.path.getmtime(os.path.join(self.level_dir, "build.json"))))
        except (OSError, ValueError): return None

    def _label(self, i, b, kind, v):
        if kind == "foot":
            pl = self.ctx.plan.get(i) or {}; s = pl.get("state") or "NOPLAN"
            if self.gunuse is not None and i in getattr(self.gunuse, "walk", {}): s = "GUNWALK" if s in ("NOPLAN", "OBJ", "MOVE") else s
            return s
        if kind == "plane":
            air = getattr(getattr(self.crew, "naval", None), "air", None); a = (getattr(air, "st", {}) or {}).get(i) or {}
            return f"plane:{a.get('phase') or '?'}:{(v or {}).get('name') or '?'}"
        st = (getattr(self.crew, "vs", {}) or {}).get((v or {}).get("root")) or {}
        role = None
        try: role = self.crew.role(v) if (self.crew is not None and v is not None) else None
        except Exception: role = None
        m_ = st.get('mode') or '-'
        if MISSIONHOLD_ON and m_ == '-' and str(st.get('halt_why') or '').startswith(HOLD_WHY) and st.get('halt_why') not in HOLD_NOT: m_ = 'halt'   # s8t480 MISSIONHOLD
        return f"{kind}:{role or '?'}:{m_}:{(v or {}).get('name') or '?'}"

    def _goal(self, i, kind, v):
        if kind == "foot":
            pl = self.ctx.plan.get(i) or {}; g = pl.get("target") or pl.get("goal")
        elif kind in ("drive", "boat"):
            g = ((getattr(self.crew, "vs", {}) or {}).get((v or {}).get("root")) or {}).get("goal")
        else: g = None
        try: return (float(g[0]), float(g[1])) if g is not None and len(g) >= 2 else None
        except (TypeError, ValueError, IndexError): return None

    def _kind(self, i, b):
        if b.get("veh") in (None, "0x00000000", "0"): return "foot", None
        v = None
        try: v = self.crew.vehicle_of_bot(i) if self.crew is not None else None
        except Exception: v = None
        if v is None: return "seat", None
        air = getattr(getattr(self.crew, "naval", None), "air", None); a = (getattr(air, "st", {}) or {}).get(i)
        pilot = a is not None and a.get("phase") != "gunner"
        drv = False
        try: drv = self.crew.driver_of(v) == i
        except Exception: drv = False
        mob = True
        try: mob = (self.crew.data(v) or {}).get("drive") is not None or not self.crew.data(v)
        except Exception: mob = True
        return kind_of(v.get("vtype"), v.get("name"), drv, pilot, mob), v

    def tick(self, now):
        ctx = self.ctx
        if getattr(ctx, "frozen", False) or now - self.t_s < SAMPLE_S: return
        self.t_s = now
        try: from brainlib.core import person_row
        except Exception: person_row = lambda i, b=None: False
        live = set()
        for i, b in list(ctx.bots.items()):
            if person_row(i, b) or b.get("dying") == 1: continue
            live.add(i)
            if self.sol.get(i) != b.get("sol"): self.sol[i] = b.get("sol"); self._reset(i, now)   # a new soldier object = a new life
            kind, v = self._kind(i, b)
            if kind == "seat":   # s8t479 soak (bot15: BOARD ORBIT open 643 s while it sat as the StuG's gunner): a man who sits down ends his episodes NOW
                if i in self.tr: self._reset(i, now); self.tr.pop(i, None)
                continue
            lab = self._label(i, b, kind, v); g = self._goal(i, kind, v)
            T = self.tr.get(i)
            if T is None or T["kind"] != kind:
                if T is not None: self._reset(i, now)   # foot -> driver and back: the old kind's episodes end at the change
                T = self.tr[i] = dict(kind=kind, pts=collections.deque())
            pts = T["pts"]
            if pts and math.hypot(b["x"] - pts[-1][1], b["z"] - pts[-1][2]) > JUMP_M and now - pts[-1][0] < 1.5: pts.clear()
            pts.append((now, b["x"], b["z"], g[0] if g else None, g[1] if g else None, b.get("y"))); T["lab"] = lab; T["goal"] = g; T["v"] = (v or {}).get("root")
            while pts and pts[0][0] < now - KEEP_S: pts.popleft()
            ne = self.next_eval.get(i)
            if ne is None: self.next_eval[i] = now + EVAL_S * ((i % 10) / 10.0 + 1.0); continue
            if now >= ne:
                self.next_eval[i] = now + EVAL_S; self._judge(i, b, T, now)
        for i in list(self.tr):
            if not isinstance(i, tuple) and i not in live: self._reset(i, now); self.tr.pop(i, None)
        self._veh_tick(now)

    def _veh_tick(self, now):
        """VEHICLE IDLE (s8t478 B26 case): per vehicle with a bot driver, the hull's track while manned; IDLE only with 2+ driver stints inside the
        idle window (another driver, or the same one out and in again - the B26 pilot was thrown out every ~55 s; one long stint is the per-bot rule's case)"""
        vv = (getattr(getattr(self.crew, "veh", None), "v", {}) or {}) if self.crew is not None else {}
        seen = set()
        for root, v in list(vv.items()):
            if v.get("x") is None: continue
            try: d = self.crew.driver_of(v)
            except Exception: d = None
            if not isinstance(d, int): continue
            kind, _ = self._kind(d, self.ctx.bots.get(d) or {}) if d in self.ctx.bots else ("seat", None)
            if kind == "seat" or _static((self.tr.get(d) or {}).get("lab") or ""): continue   # s8t509: a gun manned at its post [V w552: Ger77er 348 s 'idle', battery mode, two crews, firing] - as the per-bot rule
            k = ("v", root); seen.add(k); T = self.tr.get(k)
            if T is None or T["kind"] != kind or (T["pts"] and now - T["pts"][-1][0] > 15.0): T = self.tr[k] = dict(kind=kind, pts=collections.deque(), drv=collections.deque())
            T["pts"].append((now, v["x"], v["z"], None, None, v.get("y"))); T["drv"].append((now, d)); T["lab"] = f"veh:{kind}:{v.get('name') or '?'}"
            while T["pts"] and T["pts"][0][0] < now - KEEP_S: T["pts"].popleft()
            while T["drv"] and T["drv"][0][0] < now - KIND.get(kind, {}).get("iw", 90.0): T["drv"].popleft()
            ne = self.next_eval.get(k)
            if ne is None or now >= ne:
                self.next_eval[k] = now + EVAL_S
                if stints(T["drv"]) >= 2: self._judge(k, dict(x=v["x"], z=v["z"]), T, now, only=("IDLE", "GROUND"))
                else:
                    for kk in [kk for kk in self.ep if kk[0] == k]: self._end(kk, now)
        for k in [k for k in self.tr if isinstance(k, tuple) and k not in seen and (not self.tr[k]["pts"] or now - self.tr[k]["pts"][-1][0] > 15.0)]:
            for kk in [kk for kk in self.ep if kk[0] == k]: self._end(kk, now)
            self.tr.pop(k, None)

    def _reset(self, i, now):
        for k in [k for k in self.ep if k[0] == i]: self._end(k, now)
        T = self.tr.get(i)
        if T is not None: T["pts"].clear()

    def _judge(self, i, b, T, now, only=None):
        ctx = self.ctx; hits = detect(list(T["pts"]), T["kind"], T.get("lab", ""), T.get("goal"), now); seen = set()
        if only: hits = [h for h in hits if h[0] in only]
        who = f"veh {i[1]}" if isinstance(i, tuple) else f"bot{i}"
        for pat, info in hits:
            k = (i, pat); seen.add(k); e = self.ep.get(k)
            if e is None:
                e = self.ep[k] = dict(t0=now - (info.get("s", 0) if pat in ("IDLE", "GROUND") else 0), n=0, kind=T["kind"], lab=T.get("lab", ""), x=b["x"], z=b["z"], info=info, clean=0)
                ctx.inc(f"wdog_{pat.lower()}"); ctx.inc(f"wdog_{T['kind']}_{pat.lower()}")
                if ctx.rn("wdog_log") < LOG_CAP:
                    ctx.inc("wdog_log"); g = T.get("goal")
                    ctx.log(f"WDOG {pat} {who} {T['kind']} at ({b['x']:.0f},{b['z']:.0f}) label {T.get('lab', '')} goal " + (f"({g[0]:.0f},{g[1]:.0f})" if g else "-") + " " + " ".join(f"{a}={c}" for a, c in info.items()))
            e["n"] += 1; e["clean"] = 0; e["info"] = info; e["lab"] = T.get("lab", e["lab"])
            if self.fix and not isinstance(i, tuple) and e["n"] >= FIX_AFTER and now - self.fixed.get(i, -1e9) >= FIX_COOL_S and pat != "IDLE": self._escape(i, T, pat, now)
        for k in [k for k in self.ep if k[0] == i and k not in seen]:
            self.ep[k]["clean"] += 1
            if self.ep[k]["clean"] >= END_EVALS: self._end(k, now)

    def _escape(self, i, T, pat, now):
        """switch wdogfix: the generic way out - foot: drop the plan (planned again next tick); driver / boat: the crew route planned again"""
        ctx = self.ctx; self.fixed[i] = now
        if T["kind"] == "foot":
            ctx.plan.pop(i, None); ctx.inc("wdog_fix_foot"); ctx.log(f"WDOGFIX bot{i} {pat}: plan dropped (planned again)")
        elif T["kind"] in ("drive", "boat") and T.get("v") is not None:
            st = (getattr(self.crew, "vs", {}) or {}).get(T["v"])
            if st is not None:
                st["goal"] = None; st["path"] = None; st["job"] = None; ctx.inc("wdog_fix_drive"); ctx.log(f"WDOGFIX bot{i} {pat}: route planned again ({T.get('lab', '')})")

    def _end(self, k, now):
        e = self.ep.pop(k, None)
        if e is None: return
        dur = max(EVAL_S, now - e["t0"] + EVAL_S); ctx = self.ctx
        if ctx.rn("wdog_log") < LOG_CAP:
            ctx.inc("wdog_log"); ctx.log(f"WDOGEND {k[1]} " + (f"veh {k[0][1]}" if isinstance(k[0], tuple) else f"bot{k[0]}") + f" {dur:.0f} s {e['kind']} at ({e['x']:.0f},{e['z']:.0f}) label {e['lab']}")
        lab = e["lab"].split(":"); lab = ":".join(lab[:2] + lab[3:4]) if len(lab) > 3 and e["kind"] in ("drive", "boat") else e["lab"]   # crew mode left out of the group key (it churns)
        gk = (k[1], e["kind"], lab, int(e["x"] // 10) * 10, int(e["z"] // 10) * 10)
        g = self.groups.setdefault(gk, [0, 0.0, set()]); g[0] += 1; g[1] += dur; g[2].add(k[0] if not isinstance(k[0], tuple) else "v")
        ctx.inc("wdog_s", int(dur))

    def round_end(self, now, why="round"):
        for k in list(self.ep): self._end(k, now)
        ctx = self.ctx; top = sorted(self.groups.items(), key=lambda kv: -kv[1][1])
        tot = collections.Counter(); secs = collections.Counter()
        for (pat, kind, lab, x, z), (n, s, bots) in top: tot[pat] += n; secs[pat] += s
        ctx.log(f"WDOGSUM {why}: " + (", ".join(f"{p} {tot[p]} episodes {secs[p]:.0f} bot-s" for p in sorted(tot)) or "no episodes"))
        for (pat, kind, lab, x, z), (n, s, bots) in top[:15]:
            ctx.log(f"WDOGSUM {pat} {kind} {lab} at ({x},{z}) {n} episodes {s:.0f} bot-s bots {','.join(str(b) for b in sorted(bots, key=str)[:8])}")
        d1 = self._data_sig()
        if self.data0 is not None and d1 is not None and d1 != self.data0:
            ctx.log(f"DATASTALE this brain loaded map data gen {self.data0[0]} fast {self.data0[1]} slow {self.data0[2]}; build.json is now gen {d1[0]} fast {d1[1]} slow {d1[2]} - map changes since were NOT live this round"); ctx.inc("wdog_datastale")
        self.groups = {}   # data0 stays what this brain LOADED: every later round on the same old data is flagged too
