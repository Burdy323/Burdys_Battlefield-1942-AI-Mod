"""s8t498 GUNACCEL: guns that start and stop slowly are braked in time.
FACTS [V server rounds 12-22 Wake 01:29 and FH Tarawa 04:35-04:46; game files]: the destroyer's gun on Wake had its target in sight, yet in 33 of 40 looks one second apart it stood more than 3 deg above or below it, on the
other side each time (95 % of the seconds; tanks 0-18 %); the two Fletchers off Tarawa fired no main-gun shell in 11 minutes. The turret rule (crew.TURRET_TAU) asks for a speed in proportion to the error and takes the gun to
have that speed at once. A Sherman's gun does (acceleration 1000); the Hatsuzuki's turns 50 deg/s but gains and loses only 70 deg/s per second: it needs 0.7 s and 18 deg to stop. Besides the brain started from 15 deg/s for
every gun, three times too few here. 17 gun bundles of BF1942 (all ships, the coastal gun), 19 of EoD, 61 of BF1918 and 291 of 796 in FH (nearly every tank turret: 30-36 deg/s, 100 deg/s2) need more than 0.12 s.
RULE [D] (switch gunaccel): each gun's acceleration is read from the mod's object files (once, kept in gunacc_<mod>.json until the vehicle data changes) into its seat data; a gun with top speed / acceleration above SLOW_S is
steered from where it will be LAG_S from now, at most at the speed it can still stop from (BRAKE of its acceleration), with the game's own top speed. Model (gsim.py: 8 guns, latency 0.1-0.3 s): on target in 0.7-3 s where the
old rule never settled. All other guns as before. 0 = as before."""
import json, math, os, re, sys, threading
try:
    from . import switches as _sw
    GUNACCEL_ON = _sw.flag("gunaccel", True)
except Exception: GUNACCEL_ON = True
SLOW_S, LAG_S, BRAKE, TAU_S = 0.12, 0.2, 0.6, 0.3   # [D] see above
SEEN_S, REST_S, GAP_S = 0.05, 0.2, 0.5   # [D] gun speed: from two readings this far apart at least; the same reading this long = it rests; a longer gap starts anew


def wrap(a): return (a + 180.0) % 360.0 - 180.0


def parse(text, out):
    """object file text -> out[bundle] = (yaw, pitch) acceleration, sizes only"""
    cur = None
    for m in re.finditer(r"(?im)^[ \t]*ObjectTemplate\.(create|active|setAcceleration)[ \t]+(.*?)[ \t\r]*$", text):
        k, p = m[1].lower(), m[2].split()
        if not p: continue
        if k == "create": cur = p[-1].lower()
        elif k == "active": cur = p[0].lower()
        elif cur:
            try: q = [abs(float(x)) for x in p[0].split("/")]
            except ValueError: continue
            if len(q) >= 2: out[cur] = (q[0], q[1])


def scan(root, mod):
    sys.path.insert(0, os.path.join(root, "BF42AI", "tools"))
    import gamefs
    out = {}
    for o, b in gamefs.read_entries(gamefs.object_archives(gamefs.mod_chain(root, mod)), lambda n: n.endswith((".con", ".inc"))).values(): parse(b.decode("latin1"), out)
    return out


def attach(data, acc):
    """-> number of slow gun axes; every seat's yaw / pitch data gets 'acc'"""
    n = 0
    for v in list((data.get("vehicles") or {}).values()):
        for s in (v.get("seats") or []) if isinstance(v, dict) else []:
            for j, ax in enumerate(("yaw", "pitch")):
                q = s.get(ax); a = acc.get(str(q.get("bundle")).lower()) if isinstance(q, dict) else None
                if a and a[j] > 0: q["acc"] = a[j]; n += slow(q) is not None
    return n


def start(here, path, data, log=lambda t: None):
    """fill the seats of vehicle data `data` (file path); the first time after the data changed the object files are read in the background"""
    if not GUNACCEL_ON or not data.get("vehicles"): return None
    m = re.fullmatch(r"vehicles_(.+)\.json", os.path.basename(path))
    if m is None: return None
    f = os.path.join(here, f"gunacc_{m[1]}.json"); st = os.stat(path); key = [int(st.st_mtime), st.st_size]
    try:
        with open(f) as h: c = json.load(h)
        if c.get("key") == key: log(f"GUNACC {attach(data, c['acc'])} slow gun axes ({m[1]})"); return None
    except (OSError, ValueError, KeyError, AttributeError): pass
    def job():
        try:
            want = {str((s.get(ax) or {}).get("bundle")).lower() for v in list(data["vehicles"].values()) for s in v.get("seats") or [] for ax in ("yaw", "pitch")}
            acc = {k: a for k, a in scan(os.path.dirname(here), m[1]).items() if k in want}
            log(f"GUNACC {attach(data, acc)} slow gun axes ({m[1]}, read from the object files)")
            if acc:
                with open(f + ".tmp", "w") as h: json.dump(dict(key=key, acc=acc), h)
                os.replace(f + ".tmp", f)
        except Exception as e: log(f"GUNACC {m[1]} not read: {e!r}")
    t = threading.Thread(target=job, daemon=True); t.start(); return t


def slow(q):
    """seat axis data -> (top speed, acceleration) of a gun that starts and stops slowly, None for all others"""
    if not GUNACCEL_ON or not q: return None
    v, a = q.get("max_speed") or 0.0, q.get("acc") or 0.0
    return (v, a) if a > 0 and v > SLOW_S * a else None


def stop_s(q):
    """seconds a slow gun needs from top speed to rest, 0 for all others"""
    g = slow(q); return g[0] / g[1] if g else 0.0


def speed(s, k, val, now):
    """deg/s of the gun's reading val; s = the crew state"""
    h = s.setdefault("gsp_" + k, [])
    if h and now - h[-1][0] > GAP_S: h.clear()
    if not h or val != h[-1][1]: h.append((now, val))
    elif now - h[-1][0] > REST_S: return 0.0
    while len(h) > 2 and h[-1][0] - h[1][0] >= SEEN_S: h.pop(0)
    dt = h[-1][0] - h[0][0]
    return wrap(h[-1][1] - h[0][1]) / dt if dt > 0.01 else 0.0


def cmd(q, s, k, err, val, ff, now):
    """-> input -1..1 (+ = the reading grows) that brings a slow gun over the error err and keeps it moving at ff deg/s; None = not a slow gun"""
    g = slow(q)
    if g is None: return None
    v, a = g; e = err - (speed(s, k, val, now) - ff) * LAG_S
    r = min(abs(e) / TAU_S, math.sqrt(2.0 * BRAKE * a * abs(e)))
    return max(-1.0, min(1.0, (math.copysign(r, e) + ff) / v))


def pair(seat, s, ey, ep, yaw, pitch, fy, fp, now):
    """gunner.py: both axes of the seat data `seat` -> (input or None, input or None)"""
    q = seat or {}
    return cmd(q.get("yaw"), s, "y", ey, yaw, fy, now), cmd(q.get("pitch"), s, "p", ep, pitch, fp, now)


def steady_run(q, s, k, x, now):
    """an input x of the last tick -> True once it has pushed one way long enough for a slow gun to follow (direction votes before that see the old swing)"""
    g = slow(q)
    if g is None: return True
    d = 1 if x >= 0.3 else -1 if x <= -0.3 else 0; r = s.get("grun_" + k)
    if r is None or r[0] != d: r = s["grun_" + k] = (d, now)
    return d != 0 and now - r[1] >= g[0] / g[1] + LAG_S
