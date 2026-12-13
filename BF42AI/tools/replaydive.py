"""s8t372 HOW HUMANS DROP BOMBS, FROM REPLAYS (USER 2026-12-08: 'I want you to study this as it shows player behavior on Battle of Britain and use it
to improve AI behavior ... as well as AI plane behavior on this map + all of them').

usage: python tools/replaydive.py <replay.ndjson> [more replays ...]   -> BF42AI/dive_profiles.json (merged; one entry per replay file name)

FACTS [V replay 8h4sbcea4g.ndjson, Battle of Britain MP server, 26 min, tools/replay_parse.py tracks]: bombs that damaged a target came from steep
dives - Ju88A 140 of 367 (release 196 m over the target, path -58 deg, 103 m/s, target 87 m ahead), Stuka 12 of 32 (274 m, -51 deg), BF109 13 of
67 (64 m, -35 deg, 86 m/s, 56 m ahead); level / flat drops hit 1-5 % (B17 13 of 291 at -18 deg, Spitfire 1 of 29, SBD 1 of 21 at 0 deg).
RULE [D]: a bomb release ('f' record, weapon name with 'bomb') counts as a HIT when a non-soldier object 'a' hp record drops >= DROP_HP within 0.3-HIT_S s after it (steady QUIET_S
before) and that object lies within AHEAD_M ahead / SIDE_M aside of the release point (along the plane's velocity) - the release is then measured: height
over the object, horizontal distance ahead, plane speed, flight path angle (plane track, 10 Hz positions +-0.3 s). Who counts: a local game
(a player with id 255 = the human, tools/replaylines.py) -> only him; else (a server replay) every player. Per plane template the medians of its
hits are kept with the counts; air.py (switch diveprof) flies a template's dive with them once it has >= air.DIVEPROF_MIN hits."""
import json, math, os, sys, bisect, collections, statistics as S
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tools"))
import replay_parse as RP
HIT_S, AHEAD_M, SIDE_M, DROP_HP, QUIET_S = 5.0, 200.0, 30.0, 10.0, 3.0   # a busy round damages something near every release - tightened
OUT = os.path.join(HERE, "dive_profiles.json")

def study(path):
    R = RP.load(path); tm = R["tmpl"]
    L = [json.loads(l) for l in open(path)]
    humans = {255} if 255 in R["team"] else None
    hist = collections.defaultdict(list); opos = {}; hp = collections.defaultdict(list)
    for o in L:
        k = o["k"]; t = o.get("t", 0.0)
        if k == "s":
            for r in o["o"]:
                hist[r[0]].append((t, r[1], r[2], r[3])); opos[r[0]] = (r[1], r[2], r[3])
        elif k == "a":
            for r in o["a"]: hp[r[0]].append((t, r[1]))
    seat = collections.defaultdict(list)
    for pid, ev in R["seat"].items():
        cur = None
        for e in ev:
            if e[0] == "in":
                if cur: seat[pid].append((cur[0], e[1], cur[1]))
                cur = (e[1], e[2])
            elif cur: seat[pid].append((cur[0], e[1], cur[1])); cur = None
        if cur: seat[pid].append((cur[0], R["end"], cur[1]))
    def root(pid, t): return next((r for a, b, r in seat.get(pid, ()) if a <= t <= b), None)
    def state(rt, t):
        h = hist.get(rt)
        if not h or len(h) < 3: return None
        ts = [q[0] for q in h]; j = bisect.bisect_left(ts, t); a = h[max(0, j - 3)]; b = h[min(len(h) - 1, j + 3)]; dt = b[0] - a[0]
        if dt <= 0: return None
        return (b[1] - a[1]) / dt, (b[2] - a[2]) / dt, (b[3] - a[3]) / dt
    def pos_at(oid, t):
        h = hist.get(oid)
        if not h: return opos.get(oid)
        ts = [q[0] for q in h]; j = min(len(h) - 1, bisect.bisect_left(ts, t)); return h[j][1:]
    out = collections.defaultdict(lambda: dict(n=0, hits=[]))
    for t, pid, w, p, d in R["shots"]:
        if "bomb" not in w.lower() or (humans is not None and pid not in humans): continue
        rt = root(pid, t); pt = (tm.get(rt) or "?").lower()
        if pt == "?": continue
        v = state(rt, t)
        if v is None or math.hypot(v[0], v[2]) < 5: continue
        out[pt]["n"] += 1
        ux, uz = v[0] / math.hypot(v[0], v[2]), v[2] / math.hypot(v[0], v[2])
        best = None
        for oid, s_ in hp.items():
            if oid == rt or (tm.get(oid) or "Soldier").endswith(RP.SOLDIER_SFX): continue
            bef = [x for tt, x in s_ if tt <= t]; aft = [x for tt, x in s_ if t + 0.3 < tt <= t + HIT_S]; pre = [x for tt, x in s_ if t - QUIET_S <= tt <= t]
            if not (bef and aft and min(aft) <= bef[-1] - DROP_HP) or (pre and max(pre) > min(pre) + 1.0): continue
            q = pos_at(oid, t)
            if q is None: continue
            along = (q[0] - p[0]) * ux + (q[2] - p[2]) * uz; side = abs(-(q[0] - p[0]) * uz + (q[2] - p[2]) * ux)
            if 0.0 <= along <= AHEAD_M and side < SIDE_M and (best is None or along < best[0]): best = (along, p[1] - q[1], tm.get(oid))
        if best is None: continue
        spd = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2); path = math.degrees(math.atan2(v[1], math.hypot(v[0], v[2])))
        out[pt]["hits"].append(dict(h=round(best[1], 1), ahead=round(best[0], 1), spd=round(spd, 1), path=round(path, 1), obj=best[2]))
    return out

def summarise(entries):
    """{template: {replay: {n, hits}}} -> {template: medians over all replays}"""
    res = {}
    for tp, per in entries.items():
        hits = [h for e in per.values() for h in e["hits"]]; n = sum(e["n"] for e in per.values())
        if not hits: res[tp] = dict(n=n, hits=0); continue
        med = lambda k: round(S.median(h[k] for h in hits), 1)
        res[tp] = dict(n=n, hits=len(hits), rel_h=med("h"), ahead=med("ahead"), spd=med("spd"), dive_deg=round(-med("path"), 1))
    return res

if __name__ == "__main__":
    try: D = json.load(open(OUT))
    except (OSError, ValueError): D = {}
    E = D.get("entries") or {}
    for rp in sys.argv[1:]:
        o = study(rp); name = os.path.basename(rp)
        for tp, e in o.items():
            E.setdefault(tp, {})[name] = e
        print(f"{name}: " + ", ".join(f"{tp} {len(e['hits'])}/{e['n']}" for tp, e in sorted(o.items())))
    D = {"_source": "tools/replaydive.py (s8t372) - human bomb releases that damaged an object, per plane template", "entries": E, "profiles": summarise(E)}
    json.dump(D, open(OUT, "w"), indent=1)
    for tp, p in sorted(D["profiles"].items()): print(f"  {tp}: {p}")
