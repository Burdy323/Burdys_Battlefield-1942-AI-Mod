"""s8t373 HOW HUMANS DOGFIGHT AND EVADE, FROM REPLAYS (USER 2026-12-08: 'Lets do that - check the fighters. Also, study how they evade when an
enemy is attacking them').

usage: python tools/replayfight.py <replay.ndjson> [more replays ...]   -> BF42AI/fight_profiles.json (merged; raw records kept per replay file name)

DATA [V replay 8h4sbcea4g.ndjson, s8t373 scratch fight1 / fight2]: 's' rows = [id, x, y, z, qx, qy, qz, qw] at ~9.5 Hz (the quaternion's nose
(2(xz+wy), 2(yz-wx), 1-2(xx+yy)) lies 2.4 deg from the flight path in flight), 'f' shots = {pid, w, p, d (unit direction)}, 'a' hp rows, 'd' destroyed.
ATTACK (a burst = one pilot's gun shots from a fighter with gaps <= 0.4 s): its target = the enemy plane (team of its pilot) nearest the gun line (< 20
deg, <= 900 m) at the first shot; measured: range, angle off the target's tail (0 = dead astern), shooter height over the target, shooter speed,
closing speed, burst length, hit (the target's hp drops between the burst start and its end + range / 500 m/s + 0.4 s).
EVADE (an attack episode = the first burst on a plane after 8 s without one): the victim's response in the 4 s after it - turn rate (heading change
over 1 s windows), bank (quaternion), height / speed change; kind dive (height -40 m or a sink rate past 25 m/s), climb (+40 m), jink (2+ turn
reversals), break (turn >= 20 deg/s), none; turn into / away from the attacker's side; reaction time (turn > max(15, 2 x before) deg/s or vertical
speed change > 10 m/s); outcome: hit again 1.5-10 s later, destroyed within 15 s, separation at 6 s, attacker fired again within 10 s.
Who counts: a local game (a player with id 255 = the human) -> only his bursts / his plane; a server replay -> every player.
air.py (switches fightprof / fightevade) uses the profiles: a template with >= MIN_N records, else the pool of all fighters."""
import json, math, os, sys, bisect, collections, statistics as S
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tools"))
import replay_parse as RP
OUT = os.path.join(HERE, "fight_profiles.json")
GAP_S, CONE_DEG, MAX_R, EP_GAP_S, MIN_N = 0.4, 20.0, 900.0, 8.0, 5
FIGHT_VT = ("VTFighter",)

def vtypes():
    vt = {}
    for f in os.listdir(HERE):
        if f.startswith("vehicles") and f.endswith(".json"):
            try: D = json.load(open(os.path.join(HERE, f)))
            except (OSError, ValueError): continue
            for n, v in ((D.get("vehicles") or {}) if isinstance(D, dict) else {}).items():
                if isinstance(v, dict) and v.get("vtype"): vt.setdefault(n.lower(), v["vtype"])
    return vt
VT = vtypes()
PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber", "VTTransport")
def wrap(a): return (a + 180.0) % 360.0 - 180.0
def hdg(v): return math.degrees(math.atan2(v[0], v[2]))
def ang(a, b):
    na = math.sqrt(sum(x * x for x in a)) or 1.0; nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b)) / na / nb))))

def study(path):
    R = RP.load(path); tm = {k: v.lower() for k, v in R["tmpl"].items()}
    planes = {k for k, v in tm.items() if VT.get(v) in PLANE_VT}
    hist = collections.defaultdict(list); hp = collections.defaultdict(list); dead = {}
    for l in open(path):
        o = json.loads(l); k = o["k"]; t = o.get("t", 0.0)
        if k == "s":
            for r in o["o"]:
                if r[0] in planes and len(r) >= 8: hist[r[0]].append((t,) + tuple(r[1:8]))
        elif k == "a":
            for r in o["a"]: hp[r[0]].append((t, r[1]))
        elif k == "d": dead.setdefault(o["id"], t)
    TS = {k: [q[0] for q in v] for k, v in hist.items()}
    humans = {255} if 255 in R["team"] else None
    seat = collections.defaultdict(list); occ = collections.defaultdict(list)
    for pid, ev in R["seat"].items():
        cur = None
        for e in ev:
            if cur: seat[pid].append((cur[0], e[1], cur[1], cur[2])); cur = None
            if e[0] == "in": cur = (e[1], e[2], e[3] == e[2] or e[3] is None)
        if cur: seat[pid].append((cur[0], R["end"], cur[1], cur[2]))
    for pid, iv in seat.items():
        for a, b, rt, drv in iv: occ[rt].append((a, b, pid, drv))
    def root(pid, t): return next((rt for a, b, rt, d in seat.get(pid, ()) if a <= t <= b), None)
    def pilot(rt, t): return next((p for a, b, p, d in occ.get(rt, ()) if a <= t <= b and d), None) or next((p for a, b, p, d in occ.get(rt, ()) if a <= t <= b), None)
    def at(rt, t, w=0.3):
        h = hist.get(rt)
        if not h or len(h) < 4: return None
        ts = TS[rt]; j = min(len(h) - 1, bisect.bisect_left(ts, t))
        if abs(ts[j] - t) > 1.0: return None
        a = h[min(len(h) - 1, max(0, bisect.bisect_left(ts, t - w)))]; b = h[min(len(h) - 1, bisect.bisect_left(ts, t + w))]; dt = b[0] - a[0]
        if dt <= 0.05: return None
        c = h[j]; v = ((b[1] - a[1]) / dt, (b[2] - a[2]) / dt, (b[3] - a[3]) / dt); qx, qy, qz, qw = c[4], c[5], c[6], c[7]
        up = (2 * (qx * qy - qw * qz), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz + qw * qx)); fw = (2 * (qx * qz + qw * qy), 2 * (qy * qz - qw * qx), 1 - 2 * (qx * qx + qy * qy))
        return dict(p=(c[1], c[2], c[3]), v=v, up=up, fw=fw, spd=math.sqrt(sum(x * x for x in v)))
    def bank(s):
        f = s["fw"]; u = s["up"]; rx, rz = f[2], -f[0]; n = math.hypot(rx, rz) or 1.0
        return math.degrees(math.atan2((u[0] * rx + u[2] * rz) / n, u[1]))
    def drop(rt, t0, t1):
        h = hp.get(rt, ()); b0 = None
        for t, v in h:
            if t < t0: b0 = v
            elif t <= t1 and b0 is not None and v < b0 - 0.5: return True
            elif t > t1: break
        return False
    def trate(rt, t):
        a, c = at(rt, t - 0.5), at(rt, t + 0.5)
        return wrap(hdg(c["v"]) - hdg(a["v"])) if a and c else None
    # ---- bursts
    shots = collections.defaultdict(list)
    for t, pid, w, p, d in R["shots"]:
        wl = w.lower()
        if "bomb" in wl or "rocket" in wl or "torpedo" in wl: continue
        rt = root(pid, t)
        if rt is None or VT.get(tm.get(rt)) not in FIGHT_VT or pilot(rt, t) != pid: continue
        shots[pid].append((t, rt, d))
    bursts = []
    for pid, L2 in shots.items():
        cur = []
        for q in L2:
            if cur and (q[0] - cur[-1][0] > GAP_S or q[1] != cur[-1][1]): bursts.append((pid, cur)); cur = []
            cur.append(q)
        if cur: bursts.append((pid, cur))
    B = []
    for pid, bl in bursts:
        t0, rt, d = bl[0]; t1 = bl[-1][0]; me = at(rt, t0); tmm = R["team"].get(pid)
        if me is None or me["spd"] < 30.0: continue
        best = None
        for ot in hist:
            if ot == rt: continue
            po = pilot(ot, t0); tt = R["team"].get(po) if po is not None else None
            if tt is None or tt == tmm: continue
            s = at(ot, t0)
            if s is None or s["spd"] < 25.0: continue
            los = tuple(s["p"][k] - me["p"][k] for k in range(3)); r = math.sqrt(sum(x * x for x in los))
            if r > MAX_R: continue
            off = ang(d, los)
            if off < CONE_DEG and (best is None or off < best[0]): best = (off, ot, s, r, los)
        if best is None: continue
        off, ot, s, r, los = best
        aot = ang(tuple(-x for x in s["v"]), tuple(-x for x in los))
        s2 = at(ot, t0 + 0.5); m2 = at(rt, t0 + 0.5); clos = (r - math.dist(s2["p"], m2["p"])) / 0.5 if s2 and m2 else None
        B.append(dict(t=round(t0, 2), pid=pid, tpl=tm[rt], tgt=tm[ot], tvt=VT.get(tm[ot]), ot=ot, r=round(r, 1), aot=round(aot, 1), dy=round(me["p"][1] - s["p"][1], 1),
                      spd=round(me["spd"], 1), tspd=round(s["spd"], 1), clos=None if clos is None else round(clos, 1), dur=round(t1 - t0, 2), n=len(bl),
                      hit=drop(ot, t0, t1 + r / 500.0 + 0.4), kill=dead.get(ot) is not None and t0 <= dead[ot] <= t1 + 4.0, human=humans is None or pid in humans))
    # ---- attack episodes on a plane and the victim's response
    on = collections.defaultdict(list)
    for b in B: on[b["ot"]].append(b)
    E = []
    for ot, bs in on.items():
        bs.sort(key=lambda b: b["t"]); last = -1e9
        for b in bs:
            t0 = b["t"]
            if t0 - last < EP_GAP_S: last = t0; continue
            last = t0
            vp = pilot(ot, t0)
            if humans is not None and vp not in humans: continue
            v0 = at(ot, t0); ar = root(b["pid"], t0); a0 = at(ar, t0) if ar else None
            if v0 is None or a0 is None: continue
            rel = wrap(hdg(tuple(a0["p"][k] - v0["p"][k] for k in range(3))) - hdg(v0["v"]))
            pre = max((abs(x) for x in (trate(ot, t0 - 1.0), trate(ot, t0 - 2.0)) if x is not None), default=0.0)
            post = [(k, trate(ot, t0 + k), at(ot, t0 + k)) for k in (0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4)]
            post = [(k, tr, s) for k, tr, s in post if tr is not None and s is not None]
            if len(post) < 5: continue
            trmax = max(abs(q[1]) for q in post); tsign = 1 if sum(q[1] for q in post) > 0 else -1
            react = next((k for k, tr, s in post if abs(tr) > max(15.0, 2 * pre) or abs(s["v"][1] - v0["v"][1]) > 10.0), None)
            s4 = post[-1][2]; dy4 = s4["p"][1] - v0["p"][1]; dv4 = s4["spd"] - v0["spd"]; vzmin = min(s["v"][1] for _, _, s in post)
            bk = max(abs(bank(s)) for _, _, s in post); flips = sum(1 for a_, b_ in zip(post, post[1:]) if a_[1] * b_[1] < 0 and abs(a_[1]) > 8 and abs(b_[1]) > 8)
            kind = "dive" if (dy4 < -40 or vzmin < -25) else "climb" if dy4 > 40 else "jink" if flips >= 2 else "break" if trmax >= 20 else "none"
            a6 = at(ar, t0 + 6.0); v6 = at(ot, t0 + 6.0)
            E.append(dict(t=t0, vt=tm[ot], vvt=VT.get(tm[ot]), at=b["tpl"], kind=kind, trmax=round(trmax, 1), react=react, dy4=round(dy4, 1), dv4=round(dv4, 1),
                          bank=round(bk, 1), into=(tsign > 0) == (rel > 0), rel=round(rel, 1), aot=b["aot"], r=b["r"], h=round(v0["p"][1], 1), spd0=round(v0["spd"], 1),
                          hitlater=drop(ot, t0 + 1.5, t0 + 10.0), killed=dead.get(ot) is not None and t0 <= dead[ot] <= t0 + 15.0,
                          again=any(t0 + 1.5 <= x["t"] <= t0 + 10.0 for x in bs), sep=round(math.dist(a6["p"], v6["p"]), 1) if a6 and v6 else None))
    return [b for b in B if b["human"]], E

def med(xs):
    xs = [x for x in xs if x is not None]; return round(S.median(xs), 1) if xs else None
def pq(xs, p):
    xs = sorted(x for x in xs if x is not None); return round(xs[min(len(xs) - 1, int(len(xs) * p))], 1) if xs else None
def attack_prof(bs):
    h = [b for b in bs if b["hit"]]
    if not h: return dict(n=len(bs), hits=0)
    fb = [b for b in h if b["tvt"] == "VTFighter"]; bb = [b for b in h if b["tvt"] != "VTFighter"]
    return dict(n=len(bs), hits=len(h), fire_r=pq([b["r"] for b in h], 0.8), open_r=med([b["r"] for b in bs]), hit_r=med([b["r"] for b in h]),
                spd=med([b["spd"] for b in h]), clos=med([b["clos"] for b in h]), clos_lo=pq([b["clos"] for b in h], 0.25), burst_s=med([b["dur"] for b in h]),
                aot=med([b["aot"] for b in h]), dy_fighter=med([b["dy"] for b in fb]), n_fighter=len(fb), dy_bomber=med([b["dy"] for b in bb]), n_bomber=len(bb),
                far_hit=round(sum(b["hit"] for b in bs if b["r"] >= 450) / max(1, sum(1 for b in bs if b["r"] >= 450)), 2))
def evade_prof(es):
    if not es: return dict(n=0)
    kinds = {}
    for k in ("break", "dive", "climb", "jink", "none"):
        y = [e for e in es if e["kind"] == k]
        if y: kinds[k] = dict(n=len(y), hit_again=round(sum(e["hitlater"] for e in y) / len(y), 2), killed=round(sum(e["killed"] for e in y) / len(y), 2),
                              fired_again=round(sum(e["again"] for e in y) / len(y), 2), sep6=med([e["sep"] for e in y]), dy4=med([e["dy4"] for e in y]),
                              dv4=med([e["dv4"] for e in y]), turn=med([e["trmax"] for e in y]), bank=med([e["bank"] for e in y]))
    tr = [e for e in es if e["kind"] in ("break", "jink", "dive")]
    into = [e for e in tr if e["into"]]; away = [e for e in tr if not e["into"]]
    return dict(n=len(es), kinds=kinds, into=dict(n=len(into), hit_again=round(sum(e["hitlater"] for e in into) / max(1, len(into)), 2)),
                away=dict(n=len(away), hit_again=round(sum(e["hitlater"] for e in away) / max(1, len(away)), 2)),
                react=[pq([e["react"] for e in es], p) for p in (0.25, 0.5, 0.75)], att_r=[pq([e["r"] for e in es], p) for p in (0.5, 0.75, 0.9)],
                att_aot=[pq([e["aot"] for e in es], p) for p in (0.5, 0.75, 0.9)])

def main(paths):
    try: D = json.load(open(OUT))
    except (OSError, ValueError): D = {}
    ent = D.get("entries") or {}
    for p in paths:
        B, E = study(p); ent[os.path.basename(p)] = dict(bursts=B, episodes=E)
        print(f"{os.path.basename(p)}: {len(B)} human bursts on planes ({sum(b['hit'] for b in B)} hits), {len(E)} attack episodes on human planes")
    allB = [b for v in ent.values() for b in v["bursts"]]; allE = [e for v in ent.values() for e in v["episodes"]]
    att = {"_fighters": attack_prof(allB)}; ev = {"_fighters": evade_prof([e for e in allE if e["vvt"] == "VTFighter"]), "_all": evade_prof(allE)}
    for tp in {b["tpl"] for b in allB}:
        bs = [b for b in allB if b["tpl"] == tp]
        if len(bs) >= MIN_N: att[tp] = attack_prof(bs)
    for tp in {e["vt"] for e in allE}:
        es = [e for e in allE if e["vt"] == tp]
        if len(es) >= MIN_N: ev[tp] = evade_prof(es)
    D = dict(_source="tools/replayfight.py (s8t373): human bursts on planes / responses to attacks, see the module docstring", min_n=MIN_N,
             entries=ent, attack=att, evade=ev)
    json.dump(D, open(OUT, "w"), indent=1)
    print(json.dumps(dict(attack=att, evade={k: v for k, v in ev.items() if k.startswith("_")}), indent=1)[:4000])

if __name__ == "__main__":
    if len(sys.argv) < 2: print(__doc__); sys.exit(1)
    main(sys.argv[1:])
