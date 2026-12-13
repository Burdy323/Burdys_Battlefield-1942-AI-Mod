"""aimsim.py - offline model of the DLL per-frame yaw aim controller (bf42ai.c aimLX) for tuning 'aimk tauY tauP lookMax farE farK fast'.
Model [D]: heading rate = 85 * lookX deg/s (REFERENCE row 191/210, linear to 8), output applied after `lat` frames; target static or
moving at `om` deg/s with the DLL feed-forward. Reports time to stay within 1.4 deg (4 frames) and the overshoot past the target.
v103zs: the old cap (lookMax 1.5) vs the far-error cap clamp(|e|*farK, lookMax, fast)."""
def run(e0, cap_fn, fps=40, lat=1, om=0.0, tau=0.08, T=3.0):
    dt = 1 / fps; h = 0.0; w = e0; q = [0.0] * lat; t = 0; settle = None; over = 0.0; inside = 0
    while t < T:
        e = w - h; v = (e + om * tau) / (85 * tau); c = cap_fn(abs(e)); v = max(-c, min(c, v)); q.append(v); u = q.pop(0)
        h += 85 * u * dt; w += om * dt; t += dt; e2 = w - h
        if e0 > 0 and e2 < 0: over = max(over, -e2)
        inside = inside + 1 if abs(e2) < 1.4 else 0
        if inside >= 4 and settle is None: settle = t
    return settle, over

def far(K, F, lm=1.5): return lambda ae: max(lm, min(F, ae * K))

if __name__ == "__main__":
    fs = lambda s: "never" if s is None else f"{s:.2f}s"
    for name, f in [("old 1.5", lambda ae: 1.5), ("far .06/6", far(.06, 6)), ("flat 8 (r69)", lambda ae: 8)]:
        for fps, lat in [(30, 1), (30, 2), (45, 1), (60, 2)]:
            r = [run(e, f, fps, lat) for e in (30, 60, 90, 180)]; m = run(90, f, fps, lat, om=30)
            print(f"{name:12s} fps{fps} lat{lat}: " + "  ".join(f"{e}:{fs(s)} ov{o:.1f}" for e, (s, o) in zip((30, 60, 90, 180), r))
                  + f" | 90+30dps {fs(m[0])} ov{m[1]:.1f}")
