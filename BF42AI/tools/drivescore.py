r"""drivescore.py - s8t427: the driving score (rules at brainlib/drivemem.py)
  py tools\drivescore.py [n]                              the last n rounds of drive_history.jsonl, one table per kind
  py tools\drivescore.py replay <level> <file.ndjson> ..  the same score out of recorded rounds (the live code reads the replay) and the places it would learn
  py tools\drivescore.py seed <level> <file.ndjson> ..    the same, and Maps/<level>/drive_places.json is written (only when there is none yet); brain logs (.log / .log.gz) among the
                                                      files give the stucks (VSTUCK lines), at most SEED_MAX per place"""
import glob, gzip, json, math, os, re, sys
SEED_MAX = 6.0   # (the maps were mended since: a place that holds nobody any more is forgotten after 2 rounds)
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "pylib")]


def history(n=12):
    try: L = [json.loads(l) for l in open(os.path.join(HERE, "drive_history.jsonl"), encoding="utf-8") if l.strip()][-n:]
    except OSError: print("no drive_history.jsonl yet - it is written at the end of a round"); return
    for kind in ("bots car", "bots track", "player car", "player track"):
        rows = [(o, o["rows"][kind]) for o in L if kind in o["rows"] and o["rows"][kind]["km"] > 0.3]
        if not rows: continue
        print(f"\n{kind:13s} {'version':9s} {'level':26s} {'min':>5s} {'km':>6s} {'m/s':>5s} {'crash':>6s} {'(veh)':>6s} {'stuck':>6s} {'hard':>6s}  per km, {'still':>5s} %")
        for o, r in rows:
            k = r["km"]; print(f"{o['t'][5:]:13s} {str(o.get('ver'))[:9]:9s} {str(o['level'])[:26]:26s} {r['s'] / 60:5.0f} {k:6.1f} {1000 * k / r['s']:5.1f} {r['crash'] / k:6.2f} {r['veh'] / k:6.2f} {r['stuck'] / k:6.2f} {r['hard'] / k:6.2f}  {100 * r['slow'] / r['s']:5.0f}")


class _Ctx:
    frozen = False
    def __init__(s): s.stats = {}; s.lines = []
    def inc(s, k, n=1): s.stats[k] = s.stats.get(k, 0) + n
    def log(s, m): s.lines.append(m)


class _Veh:
    def __init__(s): s.v = {}
    def alive(s, v): return True


class Shim:
    """the bits of crew.Crew drivemem reads, filled from a replay"""
    def __init__(s, level):
        from brainlib import vnav, vdrive
        s.ctx = _Ctx(); s.veh = _Veh(); s.vs = {}; s.vdata = {}; s.vn = vnav.load(HERE, level); s.role_ = {}
        for p in glob.glob(os.path.join(HERE, "vehicles_*.json")):
            try: d = json.load(open(p, encoding="utf-8"))
            except (OSError, ValueError): continue
            for k, q in (d.get("vehicles") or d).items():
                if isinstance(q, dict): s.vdata.setdefault(k.lower(), q)
        s.vdrv = vdrive.VDrive(s)
    def role(s, v):
        q = s.vdata.get((v.get("name") or "").lower()) or {}; dr = (q.get("drive") or {}).get("type")
        if q.get("role"): return q["role"]
        return "tank" if dr == "c_ETTank" else "jeep" if dr == "c_ETCar" else None
    def driver_of(s, v): return None if v["pid"] == 255 else v["pid"]


def feed(m, c, f, t0, on_round=None):
    """runs the live tick over one replay"""
    tm, seat = {}, {}
    for l in open(f, errors="replace"):
        try: o = json.loads(l)
        except ValueError: continue
        k = o.get("k"); t = t0 + o.get("t", 0.0)
        if k == "o": tm[o["id"]] = o["tmpl"]
        elif k == "d": c.veh.v.pop(o["id"], None)
        elif k == "p":
            for r in o["p"]:
                old = seat.get(r[0]); new = r[3] if r[2] == r[3] and not tm.get(r[3], "Soldier").endswith("Soldier") else None
                if old != new:
                    if old in c.veh.v and c.veh.v[old].get("pid") == r[0]: c.veh.v[old]["pid"] = None; c.veh.v[old]["crew"] = []
                    seat[r[0]] = new
        elif k == "s":
            by = {v: p for p, v in seat.items() if v is not None}
            for r in o["o"]:
                i = r[0]; n = tm.get(i)
                if not n or n.endswith("Soldier") or "Camera" in n: continue
                x, y, z, w = r[4:8]; v = c.veh.v.setdefault(i, dict(root=i, name=n, vtype=None)); p = by.get(i)
                v.update(x=r[1], y=r[2], z=r[3], fx=2 * (x * z + w * y), fz=1 - 2 * (x * x + y * y), pid=p, crew=[] if p is None else ["H"] if p == 255 else [p], _t=t); c.vs[i] = {"path": True}
            if len(c.veh.v) > 400: c.veh.v = {a: b for a, b in c.veh.v.items() if t - b.get("_t", t) < 30}
            m.tick(t)
    return t


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0].isdigit(): history(int(a[0]) if a else 12); sys.exit()
    from brainlib import drivemem as dm
    cmd, level, files = a[0], a[1], a[2:]; c = Shim(level); m = dm.DriveMem(c, HERE, level, "replay"); m.live = False; had = len(m.pl)
    if cmd == "replay": m.path = None
    if cmd == "seed" and had: sys.exit(f"{level}: {had} places known already - nothing done")
    dm.AGE_MIN_S = 1e18; m.here = os.path.join(HERE, "reports", "_none_")   # (no history line, no ageing between the files)
    logs = [f for f in files if ".log" in os.path.basename(f)]; files = [f for f in files if f not in logs]
    for f in logs:   # the stucks first: what drives over the place in the replays counts against it
        q = 0
        for l in (gzip.open(f, "rt", errors="replace") if f.endswith(".gz") else open(f, errors="replace")):
            g = re.search(r"VSTUCK (\S+) at \(([-\d.]+),([-\d.]+)\)", l)
            if not g: continue
            p = m._place(float(g[2]), float(g[3]), 4.0); p["s"] = min(SEED_MAX, p["s"] + 1.0); q += 1; w = os.path.basename(f)[10:25] + g[1]; m.dirty = True
            if w not in p["who"]: p["who"].append(w); del p["who"][:-12]
        print(os.path.basename(f), q, "VSTUCK")
    for n, f in enumerate(files):
        m.t0 = 1e6 * (n + 1); m.rid = 100 + n; c.veh.v = {}; c.vs = {}; m.tr = {}; m.t_tick = 0.0; m.t_log = 1e18; end = feed(m, c, f, 1e6 * (n + 1))
        print(os.path.basename(f), *(f"\n   {k}: {dm.row_text(r)}" for k, r in sorted(m.rows.items()) if r["s"] > 20)); p, d = m.path, m.dirty; m.path = None; m.round_end(end, "replay"); m.path, m.dirty = p, d
    S = sorted((p for p in m.pl if m.solid(p)), key=lambda p: -p["h"]); print(f"{len(m.pl)} places, {len(S)} hit {dm.PL_SOLID_N}+ times by {dm.PL_WHO_N}+ and more often than passed; objects for the arcs {len(m.objects(0, 0, 1e9))}:", " ".join(f"({p['x']:.0f},{p['z']:.0f}) {p['h']:.0f}x/{p['p']:.0f}" for p in S[:20]))
    T = sorted((p for p in m.pl if p["s"] >= dm.TRAP_N), key=lambda p: -p["s"]); print(f"{len(T)} places held vehicles {dm.TRAP_N}+ times, {sum(p['s'] > 0.5 * p['p'] for p in T)} of them cost extra:", " ".join(f"({p['x']:.0f},{p['z']:.0f}) {p['s']:.0f}x/{p['p']:.0f}" for p in T[:30]))
    if cmd == "seed": print("written:", m.save())
