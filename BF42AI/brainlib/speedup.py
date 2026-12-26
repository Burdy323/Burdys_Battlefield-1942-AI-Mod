"""s8t498 SPEEDUP: a plane that just took off gets its speed before it attacks.

FACTS [V DLL logs of 40 server rounds 12-21 / 12-22, scratch first.py: 482 bomb runs]: a plane that began its run under 40 m/s got its bombs away in 27 of 58 cases, one with 40-50 m/s in 74 of 89, faster ones in 263 of
335; under 50 m over the ground in 24 of 51, higher up in 341 of 430. Bocage (12-22 01:41, the enemy 400 m from the airfields): 15 of 26 flights ended within 35 s, 0.31 bomb runs a flight (Alpenfestung 0.5-1.4) - the
departure climb (15 deg) ended at 30 m with 28-36 m/s and the run began in the same second, e.g. bot14 01:47:21-01:47:31, dead over the front line at 35 m/s. In the climb the planes gain 0.6 m/s every second, in level flight 3.1.
RULE [D]: after the departure climb a plane under SPD m/s flies on almost level for MAX_S at most, straight ahead or up to 50 deg aside where fewer known enemies stand under the leg and the ground lets it, then takes its first job.
Not transports. Switch speedup (0 = as before)."""
import math

try:
    from . import switches as _sw; ON = _sw.flag("speedup", True)
except Exception: ON = True
SPD, MAX_S, FRESH_S, LEG_M, CLEAR_M, ENEMY_M, CLIMB_DEG, MIN_H, BANK_DEG, EDGE_M = 45.0, 6.0, 2.0, 280.0, 18.0, 200.0, 3.0, 20.0, 25.0, 60.0
SIDES = (0.0, 25.0, -25.0, 50.0, -50.0)


def leg(A, x, y, z, hd, foes):
    """-> the heading (deg) to gather speed on, or None: the ground / the map's border is in the way on every one"""
    best = None
    for off in SIDES:
        a = math.radians(hd + off); s, c = math.sin(a), math.cos(a); ok = True
        for d in range(40, int(LEG_M) + 1, 40):
            px, pz = x + s * d, z + c * d
            try: g = A.ground_h(px, pz)
            except Exception: g = None
            if (g is not None and A.floor(px, pz, g) + CLEAR_M > y + d * math.tan(math.radians(CLIMB_DEG))) or not A.inb(px, pz, EDGE_M): ok = False; break
        if not ok: continue
        n = 0
        for ex, ez in foes:
            u = max(0.0, min(LEG_M, (ex - x) * s + (ez - z) * c)); n += math.hypot(ex - x - s * u, ez - z - c * u) < ENEMY_M
        k = (n, abs(off))
        if best is None or k < best[0]: best = (k, hd + off)
    return best[1] if best else None


def tick(A, i, st, r, W, x, y, z, h, now):
    """a plane whose departure climb ended: -> True while it flies its speed-up leg"""
    if not ON or st.get("su_done") or not r or r.get("spd") is None: return False
    su = st.get("su")
    if su is None:
        if st.get("takeoff") in (None, 0.0) or now - (st["t0"] + st["takeoff"]) > FRESH_S or r["spd"] >= SPD or r.get("vx") is None or A.is_transport(W): st["su_done"] = True; return False
        hd = leg(A, x, y, z, math.degrees(math.atan2(r["vx"], r["vz"])), [(e[0], e[1]) for e in A.crew.known_enemies(st["team"], now)])
        if hd is None: st["su_done"] = True; A.ctx.inc("air_speedup_none"); return False
        su = st["su"] = dict(t0=now, hd=hd, v0=r["spd"], h0=h); A.ctx.inc("air_speedup")
    if r["spd"] >= SPD or now - su["t0"] > MAX_S:
        st["su_done"] = True; A.ctx.inc("air_speedup_ok" if r["spd"] >= SPD else "air_speedup_slow")
        if A.ctx.rn("air_speedup") <= 30: A.ctx.log(f"AIRSPEEDUP bot{i} {W['name']}: {su['v0']:.0f} -> {r['spd']:.0f} m/s in {now - su['t0']:.1f} s, h {su['h0']:.0f} -> {h:.0f} m, heading {su['hd'] % 360.0:.0f}")
        return False
    a = math.radians(su["hd"]); st["why"] = "gathers speed after the take-off"
    A.fly(i, st, 2, (x + math.sin(a) * 2000.0, y + 300.0, z + math.cos(a) * 2000.0), 60.0, MIN_H, CLIMB_DEG, BANK_DEG, now=now); return True
