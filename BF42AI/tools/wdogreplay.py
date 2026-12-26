"""s8t479 WATCHDOG ON A REPLAY: the live watchdog's rules (brainlib/watchdog.detect) over every player's track in a bf42++ replay.

    py tools\\wdogreplay.py <replay.ndjson> [--mod FH] [--min 15] [--pattern ORBIT,ROCK,IDLE] [--json out.json]

A replay has no brain plan labels and no goals: NOPROG cannot run, and foot IDLE includes holders by design (shown, marked '(foot: holders
included)'). Tracks are taken at the live watchdog's SAMPLE_S (2 Hz). Seated players: the vehicle track; driver = the seat object is the vehicle root
(replay_parse 'seat' rows); kind from the template's vtype in vehicles_<mod>.json (plane / boat / drive), passengers skipped.
Prints the episodes (pattern, player, kind, template, start mm:ss, seconds, place) longest first. Used by tests/ (known cases of the saved
FH Alpenfestung rounds) and tools/soak.py (unattended server rounds)."""
import json, os, sys, collections

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "tools"))
from brainlib import watchdog as W
import replay_parse as RP


def vtypes(mod):
    try: d = json.load(open(os.path.join(HERE, f"vehicles_{mod}.json"))).get("vehicles", {})
    except (OSError, ValueError): return {}
    return {k.lower(): ((v.get("vtype"), v.get("drive") is not None) if isinstance(v, dict) else (None, True)) for k, v in d.items()}


def segments(R, pid, vt):
    """[(kind, template, [(t, x, z)])] - one per stretch of the same kind / vehicle"""
    seats = R["seat"].get(pid, []); drv = {}   # root -> list of (t_in, t_out, driver?)
    cur = None
    for ev in seats:
        if ev[0] == "in": cur = (ev[1], ev[2], ev[3] == ev[2] or ev[3] is None and R.get("seatno", {}).get((pid, ev[1])) == 1)
        elif ev[0] == "out" and cur is not None: drv.setdefault(cur[1], []).append((cur[0], ev[1], cur[2])); cur = None
    if cur is not None: drv.setdefault(cur[1], []).append((cur[0], 1e9, cur[2]))
    out = []; last = None
    for t, x, y, z, k in R["track"].get(pid, []):
        if last is not None and t - last < W.SAMPLE_S - 0.05: continue
        last = t
        root = None
        if k == "foot": kind = "foot"
        else:
            isd = False
            for r_, ivs in drv.items():
                if any(a - 0.6 <= t <= b and d for a, b, d in ivs) and (R["tmpl"].get(r_, "").lower() == k.lower()): isd = True; root = r_; break
            vtt, mob = vt.get(k.lower(), (None, True))
            kind = W.kind_of(vtt, k, isd, False, mob) if (k.lower() in vt or not vt) and "camera" not in k.lower() else "seat"
            if kind == "plane" and not isd: kind = "seat"
        if kind == "seat": continue
        if not out or out[-1][0] != kind or out[-1][1] != k or t - out[-1][2][-1][0] > 5.0: out.append((kind, k, [], root))
        out[-1][2].append((t, x, z, None, None, y))
    return out


def run(path, mod=None, min_s=15.0, pats=None):
    R = RP.load(path); vt = vtypes(mod) if mod else {}
    eps = []
    vtr = collections.defaultdict(list)   # vehicle IDLE (live watchdog _veh_tick): root -> [(t, x, z, pid)] while a player drives it
    jobs = []
    for pid in R["track"]:
        for kind, tpl, pts, root in segments(R, pid, vt):
            jobs.append((pid, kind, tpl, pts, None))
            if root is not None and kind != "foot":
                for p in pts: vtr[(root, kind, tpl)].append((p[0], p[1], p[2], pid, p[5]))
    for (root, kind, tpl), L in vtr.items():
        L.sort(); jobs.append((f"veh{root}", kind, tpl, [(t, x, z, None, None, y) for t, x, z, _, y in L], [(t, q) for t, _, _, q, _ in L]))
    for pid, kind, tpl, pts, drivers in jobs:
        if True:
            open_ = {}; clean = collections.Counter()
            win = collections.deque()
            def close(p, t):
                e = open_.pop(p); dur = t - e[0] + W.EVAL_S
                if dur >= min_s: eps.append(dict(pattern=p, pid=pid, name=R["names"].get(pid, f"pid{pid}") if not isinstance(pid, str) else pid, kind=kind, tpl=tpl, t0=e[0], s=round(dur), x=round(e[1]), z=round(e[2]), info=e[3]))
            next_t = None
            for p in pts:
                win.append(p)
                while win and win[0][0] < p[0] - W.KEEP_S: win.popleft()
                if next_t is None: next_t = p[0] + W.EVAL_S
                if p[0] < next_t: continue
                next_t = p[0] + W.EVAL_S
                hits = {h[0]: h[1] for h in W.detect(list(win), kind, "", None, p[0])}
                if drivers is not None:   # vehicle track: IDLE / GROUND only, and only with 2+ driver stints inside the idle window
                    iw = W.KIND.get(kind, {}).get("iw", 90.0)
                    hits = {h: i for h, i in hits.items() if h in ("IDLE", "GROUND") and W.stints([d for d in drivers if p[0] - iw <= d[0] <= p[0]]) >= 2}
                for h, info in hits.items():
                    clean[h] = 0
                    if h not in open_: open_[h] = (p[0] - (info.get("s", 0) if h in ("IDLE", "GROUND") else 0), p[1], p[2], info)
                for h in [h for h in open_ if h not in hits]:
                    clean[h] += 1
                    if clean[h] >= W.END_EVALS: close(h, p[0])
            for h in list(open_): close(h, pts[-1][0])
    if pats: eps = [e for e in eps if e["pattern"] in pats]
    eps.sort(key=lambda e: -e["s"])
    return R, eps


def main(argv):
    if not argv: print(__doc__); return 2
    path = argv[0]; mod = None; min_s = 15.0; pats = None; jout = None; a = argv[1:]
    while a:
        k = a.pop(0)
        if k == "--mod": mod = a.pop(0)
        elif k == "--min": min_s = float(a.pop(0))
        elif k == "--pattern": pats = set(a.pop(0).upper().split(","))
        elif k == "--json": jout = a.pop(0)
    R, eps = run(path, mod, min_s, pats)
    by = collections.Counter(e["pattern"] + " " + e["kind"] for e in eps); secs = collections.Counter()
    for e in eps: secs[e["pattern"] + " " + e["kind"]] += e["s"]
    print(f"{os.path.basename(path)}: {len(eps)} episodes >= {min_s:.0f} s - " + ", ".join(f"{k} {n} ({secs[k]} s)" for k, n in by.most_common()))
    for e in eps[:60]:
        m, s = divmod(int(e["t0"]), 60)
        print(f"  {e['pattern']:6} {e['kind']:5} {e['name'][:14]:14} {e['tpl'][:22]:22} {m:02d}:{s:02d} {e['s']:4d} s at ({e['x']},{e['z']}) {e['info']}" + ("  (foot: holders included)" if e["pattern"] == "IDLE" and e["kind"] == "foot" else ""))
    if jout: json.dump(eps, open(jout, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
