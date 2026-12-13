"""v59z124 REPLAY PHYSICS (USER 2026-11-17: 'Is there anyway to have it so you see ingame physics from both the replays I send and your own
simulations?'). A bfstats replay (.ndjson v5, 10 Hz) is a recording of the real engine: object positions + orientations ('s'), gun / turret
joint orientations ('j' with names in 'jn'), engine rows ('g'), seats (enterVehicle / exitVehicle), players ('createPlayer' ai 0/1).
This tool measures, per vehicle template while CREWED (a driver aboard), how it really moves:
  top speed (p95 of ground speed while driven forward), reverse speed, time 0 -> 80 % of top speed from a standstill, turn rate (p95 of yaw rate
  while moving), for planes the take-off run (standstill -> 3 m above the start, the DLL's own 'airborne' test), lift-off speed, climb rate,
  top air speed; per gun joint (by joint name) the slew rate (p95 of the joint's own angular rate while crewed); soldiers on foot: speed
  quantiles (walk / run) and per 'st' stance code.
Self-check [V per replay]: the heading read from the quaternion must match the direction of travel - the share of moving samples within 30 deg
(forward) is printed; under 70 % means the axis convention is wrong for this data and nothing is stored.
Results are merged into BF42AI/physics_<mod>.json (per replay tag, then pooled: max of p95 tops, median of runs); the calibrated sim and the
brain read the pooled values. Mod key: the replay's serverInfo mod -> the data mod with vehicles_<mod>.json (case ignored), else --mod (kept
in '_alias' for later replays of that game mod).
usage: python3 tools/replayphys.py <replay.ndjson> [--mod MOD] [--dry] [--here BF42AI]"""
import json, math, os, sys, collections, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

STILL_V, MOVE_V = 0.8, 3.0          # [D] m/s: standstill / moving thresholds
AIR_RISE_M = 3.0                    # [V bf42ai.c TAKEOFF] airborne = 3 m above the start height
FWD_OK = 0.70                       # [D] self-check: share of moving samples whose travel matches the quaternion heading (forward or reverse)
MIN_SAMPLES = 20                    # [D] per template before a value is stored
MAX_V = 150.0                       # [D] m/s: faster = a teleport / respawn sample
PLANE_CLIMB = 5.0                   # [D] m/s p95 climb: only such templates keep take-off values (a land vehicle cresting a hill is no take-off)
import re
JOINT_SKIP = re.compile(r"wheel|leg|steering|hook|shake|periscope|hide|seat|windshield|selector|camera|cambase", re.I)   # moving parts that are not guns

def q_fwd(qx, qy, qz, qw):
    """forward (local +z) of a unit quaternion (x, y, z, w) -> (fx, fy, fz)"""
    return (2 * (qx * qz + qw * qy), 2 * (qy * qz - qw * qx), 1 - 2 * (qx * qx + qy * qy))
def q_angle(a, b):
    d = abs(a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]); return 2 * math.degrees(math.acos(min(1.0, d)))
def wrap(a): return (a + 180.0) % 360.0 - 180.0
def pct(a, p):
    a = sorted(a); return a[min(len(a) - 1, int(len(a) * p))] if a else None

def load(path):
    tmpl, team_of, ai = {}, {}, {}
    pos = collections.defaultdict(list)          # id -> [(t, x, y, z, q)]
    joints = collections.defaultdict(list)       # (id, j) -> [(t, q)]
    jname = {}; seats = []; stance = collections.defaultdict(list); ctrl = []; pseat = {}; ctrl_last = {}
    mod = None
    for line in open(path):
        if '"k":"o"' in line[:12] or True: pass
        o = json.loads(line); k = o["k"]; t = o.get("t", 0.0)
        if k == "s":
            for r in o["o"]: pos[r[0]].append((t, r[1], r[2], r[3], (r[4], r[5], r[6], r[7])))
        elif k == "j":
            for r in o["o"]: joints[(r[0], r[1])].append((t, (r[2], r[3], r[4], r[5])))
        elif k == "jn":
            for r in o["o"]: jname[(r[0], r[1])] = r[2]
        elif k == "o": tmpl[o["id"]] = o["tmpl"]
        elif k == "st":
            for r in o["o"]: stance[r[0]].append((t, r[5] if len(r) > 5 else None))
        elif k == "p":   # player rows [pid, team, seat obj, root obj, seat no, ?] (recorders without player events): seat changes -> seats
            for r in o["p"]:
                cur_ = pseat.get(r[0]); team_of[r[0]] = r[1]
                foot_ = r[2] == r[3] and tmpl.get(r[2], "Soldier").endswith("Soldier")   # a driver controls the root: seat == root, a vehicle template
                new_ = None if foot_ else r[3]
                if new_ != cur_:
                    if cur_ is not None: seats.append((t, "exitVehicle", r[0], cur_))
                    if new_ is not None: seats.append((t, "enterVehicle", r[0], new_))
                    pseat[r[0]] = new_
                if foot_ and ctrl_last.get(r[0]) != r[2]: ctrl.append((t, r[0], r[2])); ctrl_last[r[0]] = r[2]
        elif k == "e":
            e = o["e"]
            if e == "createObject": tmpl.setdefault(o["netId"], o["tmpl"])
            elif e == "createPlayer": ai[o["pid"]] = o.get("ai"); team_of[o["pid"]] = o.get("team")
            elif e in ("enterVehicle", "exitVehicle"): seats.append((t, e, o["pid"], o.get("netId")))
            elif e == "control": ctrl.append((t, o["pid"], o["netId"]))
            elif e == "serverInfo": mod = o.get("mod")
    return dict(tmpl=tmpl, pos=pos, joints=joints, jname=jname, seats=seats, stance=stance, ctrl=ctrl, ai=ai, mod=mod)

def crewed_spans(R):
    """vehicle root id -> [(t_in, t_out)] while somebody sits in it; the seat netId is mapped to the nearest lower vehicle id within 12
    (replay_parse.py rule [D])"""
    vehs = sorted(i for i, n in R["tmpl"].items() if not n.endswith("Soldier") and i in R["pos"])
    def root(nid):
        if nid in R["tmpl"] and nid in R["pos"] and not R["tmpl"][nid].endswith("Soldier"): return nid
        c = [i for i in vehs if nid - 12 <= i <= nid]; return c[-1] if c else None
    open_ = {}; spans = collections.defaultdict(list); driver_ = {}
    for t, e, pid, nid in R["seats"]:
        if e == "enterVehicle":
            rt = root(nid)
            if rt is None: continue
            if pid in open_: spans[open_[pid][0]].append((open_[pid][1], t))
            open_[pid] = (rt, t); driver_.setdefault((rt, t), nid == rt)
        elif pid in open_: rt, t0 = open_.pop(pid); spans[rt].append((t0, t))
    for pid, (rt, t0) in open_.items(): spans[rt].append((t0, 1e12))
    return spans

def inside(t, sp): return any(a <= t <= b for a, b in sp)

def measure(R):
    spans = crewed_spans(R); V = collections.defaultdict(lambda: collections.defaultdict(list)); chk = [0, 0]
    for vid, sp in spans.items():
        name = R["tmpl"].get(vid, "?"); P = R["pos"][vid]
        st_t = None; st_p = None; acc_t0 = None; prev = None
        for i in range(1, len(P)):
            t0, x0, y0, z0, q0 = P[i - 1]; t1, x1, y1, z1, q1 = P[i]; dt = t1 - t0
            if dt <= 0.05 or dt > 0.6 or not inside(t1, sp): st_t = None; continue
            vx, vy, vz = (x1 - x0) / dt, (y1 - y0) / dt, (z1 - z0) / dt; vh = math.hypot(vx, vz)
            if vh > MAX_V or abs(vy) > MAX_V: st_t = None; continue
            f = q_fwd(*q1); hd1 = math.degrees(math.atan2(f[0], f[2])); f0 = q_fwd(*q0); hd0 = math.degrees(math.atan2(f0[0], f0[2]))
            e = V[name]
            if vh > MOVE_V:
                dv = wrap(math.degrees(math.atan2(vx, vz)) - hd1); fwd = abs(dv) < 30.0; rev = abs(dv) > 150.0
                chk[0] += 1; chk[1] += fwd or rev
                (e["fwd_v"] if fwd else e["rev_v"] if rev else e["side_v"]).append(vh)
                e["yaw_dps"].append(abs(wrap(hd1 - hd0)) / dt)
                e["vy"].append(vy); e["v3"].append(math.sqrt(vh * vh + vy * vy))
            # standstill -> 80 % of the eventual top speed, and plane take-off runs
            if vh < STILL_V: st_t, st_p = t1, (x1, y1, z1); continue
            if st_t is not None:
                if y1 > st_p[1] + AIR_RISE_M and math.hypot(x1 - st_p[0], z1 - st_p[2]) > 15.0:
                    e["takeoff_run"].append(math.hypot(x1 - st_p[0], z1 - st_p[2])); e["liftoff_v"].append(math.sqrt(vh * vh + vy * vy)); e["takeoff_s"].append(t1 - st_t); st_t = None
                else: e["run"].append((t1 - st_t, vh))
        for (jid, j), Q in R["joints"].items():
            if jid != vid: continue
            jn = R["jname"].get((jid, j), f"joint{j}")
            if JOINT_SKIP.search(jn): continue
            for i in range(1, len(Q)):
                t0, a = Q[i - 1]; t1, b = Q[i]; dt = t1 - t0
                if 0.05 < dt <= 0.6 and inside(t1, sp):
                    r_ = q_angle(a, b) / dt
                    if r_ > 1.0: V[name]["joint:" + jn].append(r_)
    # soldiers on foot: the controlled soldier object of each player
    S = collections.defaultdict(list); cur = {}
    for t, pid, nid in R["ctrl"]: cur[nid] = pid
    for nid in cur:
        P = R["pos"].get(nid) or []
        for i in range(1, len(P)):
            dt = P[i][0] - P[i - 1][0]
            if 0.05 < dt <= 0.6:
                vh = math.hypot(P[i][1] - P[i - 1][1], P[i][3] - P[i - 1][3]) / dt
                if 0.3 < vh < 12.0: S["foot"].append(vh)
    return V, S, chk

def summarise(V, S):
    out = {}
    for name, e in V.items():
        n = len(e["fwd_v"]) + len(e["rev_v"])
        if n < MIN_SAMPLES and not e["takeoff_run"]: continue
        top = pct(e["fwd_v"], 0.95); d = dict(samples=n)
        if top: d["top_v"] = round(top, 1)
        rv_ = [v for v in e["rev_v"] if not top or v <= 1.5 * top]
        if len(rv_) >= 5: d["rev_v"] = round(pct(rv_, 0.95), 1)
        if len(e["yaw_dps"]) >= MIN_SAMPLES: d["turn_dps"] = round(pct(e["yaw_dps"], 0.95), 1)
        if top:
            a80 = [t for t, v in e["run"] if v >= 0.8 * top]
            if a80: d["t80_s"] = round(statistics.median(a80[:50]), 1)
        plane_ = bool(e["vy"]) and pct(e["vy"], 0.95) >= PLANE_CLIMB
        if e["takeoff_run"] and plane_:
            d["takeoff_run_m"] = round(statistics.median(e["takeoff_run"]), 0); d["takeoff_n"] = len(e["takeoff_run"])
            d["liftoff_v"] = round(statistics.median(e["liftoff_v"]), 1); d["takeoff_s"] = round(statistics.median(e["takeoff_s"]), 1)
        if plane_: d["climb_ms"] = round(pct(e["vy"], 0.95), 1); d["air_top_v"] = round(pct(e["v3"], 0.95), 1)
        J = {k[6:]: round(pct(v, 0.95), 1) for k, v in e.items() if k.startswith("joint:") and len(v) >= 10}
        if J: d["joint_slew_dps"] = J
        out[name] = d
    if S["foot"]: out["_soldier"] = dict(samples=len(S["foot"]), walk_v=round(pct(S["foot"], 0.5), 2), run_v=round(pct(S["foot"], 0.95), 2))
    return out

def data_mod(here, gm, want, alias):
    if want: return want
    if gm and gm.lower() in alias: return alias[gm.lower()]
    try: fa_ = (json.load(open(os.path.join(here, "replay_global.json"))).get("fire") or {}).get("_alias") or {}   # replayfire.py's choice for this game mod
    except (OSError, ValueError): fa_ = {}
    if gm and gm.lower() in fa_: return fa_[gm.lower()]
    for f in os.listdir(here):
        if f.lower() == f"vehicles_{(gm or '').lower()}.json": return f[9:-5]
    return None

def pool(per):
    """pooled per template over the replays: the highest p95 speed / turn / slew values, the median of take-off runs"""
    P = {}
    for tag, D in per.items():
        for name, d in D.items():
            p = P.setdefault(name, {})
            for k, v in d.items():
                if k == "joint_slew_dps":
                    js = p.setdefault(k, {})
                    for jn, r in v.items(): js[jn] = max(js.get(jn, 0.0), r)
                elif k in ("takeoff_run_m", "liftoff_v", "takeoff_s", "t80_s", "walk_v"): p.setdefault("_" + k, []).append(v)
                elif isinstance(v, (int, float)): p[k] = max(p.get(k, 0), v) if k != "samples" else p.get(k, 0) + v
    for name, p in P.items():
        for k in [k for k in p if k.startswith("_")]: p[k[1:]] = round(statistics.median(p.pop(k)), 1)
    return P

def learn(here, path, want=None, dry=False, log=print):
    R = load(path); V, S, chk = measure(R); tag = os.path.basename(path)
    share = chk[1] / chk[0] if chk[0] else 0.0
    log(f"{tag}: game mod {R['mod']}, {len(R['pos'])} objects, {sum(1 for a in R['ai'].values() if a)} AI / {sum(1 for a in R['ai'].values() if not a)} human players; "
        f"self-check: {100 * share:.0f} % of {chk[0]} moving vehicle samples travel along the quaternion heading (forward or reverse)")
    if chk[0] and share < FWD_OK: log(f"  self-check FAILED (< {100 * FWD_OK:.0f} %): axis convention wrong for this data - nothing stored"); return None
    out = summarise(V, S)
    for name, d in sorted(out.items(), key=lambda q: -q[1].get("samples", 0))[:40]: log(f"  {name:24s} {json.dumps(d)}")
    fp = os.path.join(here, "physics_{}.json")
    try: alias = json.load(open(os.path.join(here, "physics_alias.json")))
    except (OSError, ValueError): alias = {}
    mod = data_mod(here, R["mod"], want, alias)
    if mod is None: log(f"  game mod {R['mod']!r}: no vehicles_<mod>.json here and no --mod - nothing stored (give --mod once; it is remembered)"); return out
    if dry: return out
    try: G = json.load(open(fp.format(mod)))
    except (OSError, ValueError): G = {"replays": {}}
    G["replays"][tag] = out; G["pooled"] = pool(G["replays"])
    G["note"] = "v59z124 tools/replayphys.py: per vehicle template measured from replays while crewed (top_v / rev_v m/s p95, turn_dps p95, t80_s, takeoff_run_m / liftoff_v / takeoff_s / climb_ms / air_top_v, joint_slew_dps by joint name); _soldier walk / run"
    json.dump(G, open(fp.format(mod), "w"), indent=1)
    if R["mod"] and R["mod"].lower() != mod.lower(): alias[R["mod"].lower()] = mod; json.dump(alias, open(os.path.join(here, "physics_alias.json"), "w"), indent=1)
    log(f"  stored under physics_{mod}.json ({len(out)} templates; pooled over {len(G['replays'])} replay(s))")
    return out

if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    here = sys.argv[sys.argv.index("--here") + 1] if "--here" in sys.argv else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    want = sys.argv[sys.argv.index("--mod") + 1] if "--mod" in sys.argv else None
    for x in (want, here):
        if x in a: a.remove(x)
    for p in a: learn(here, p, want, "--dry" in sys.argv)
