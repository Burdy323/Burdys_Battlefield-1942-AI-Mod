"""s8t498 DRYWALK: no long swim on the way to an objective that can be walked.
FACTS [V Irving server round 12-22 03:08-03:21; walking map offline, scratch wetmap.py / wetall.py]: up to three Americans at a time circled for most of the round at the river bank (1096,784), 518 bot-seconds: their
walking field led into the river there - 437 m of deep water in one go (over 200 s of swimming; the game's water damage begins after 90 s) against a dry way of 2139 m by the bridge. In the water crew.swim_wet sent
them back ashore ('crosses 400 m of deep water - to land, waits for a ride'), on land crew.wet_hold let them go (crew.dry_route: a dry walk exists) - and the field led them in again, every 3-4 s. Of 1028 places
of a 32 m grid on that map 167-293 per point have such a route (Broken Arrow, Hue, Bocage, Foy: none).
RULE [D] (switch drywalk): when the walking field from here swims SWIM_M or more in one go and the nav's metric field (no deep water at all) has a way, he walks by the metric field. Checked per 16 m square, point and
field once a round, at most one check a tick (1-2 ms). 0 = as before."""
import math
try:
    from . import switches as _sw
    DRYWALK_ON = _sw.flag("drywalk", True)
except Exception: DRYWALK_ON = True
SWIM_M, CELL_M, STEPS_N, INF, KEEP_S = 100, 16.0, 5000, 65535, 8.0   # [D]


def longest_swim(nav, f, k):
    """cells of deep water in one go on the way down field f from cell k"""
    g, wt, dk, W, n = nav.grid, nav.water, getattr(nav, "deck", None) or {}, nav.w, len(nav.grid); run = best = 0
    for _ in range(STEPS_N):
        b, fb = None, f[k]
        for q in (k + 1, k - 1, k + W, k - W, k + W + 1, k + W - 1, k - W + 1, k - W - 1):
            if 0 <= q < n and f[q] < fb and not g[q]: b, fb = q, f[q]
        if b is None: break
        k = b
        if wt[b] and b not in dk:
            run += 1
            if run > best: best = run
            if best >= SWIM_M: break
        else: run = 0
    return best


def field(ctx, nav, i, b, cp, now):
    """-> the metric field man i walks by to point cp, or None (the walking field as always)"""
    if not DRYWALK_ON or nav is None or getattr(nav, "water", None) is None: return None
    f, mf = (getattr(nav, "field", None) or {}).get(cp), (getattr(nav, "mfield", None) or {}).get(cp)
    if f is None or mf is None or mf is f: return None
    k = nav.open_k(b["x"], b["z"])
    if k is None or nav.water[k] or mf[k] == INF or f[k] == INF: return None
    S = ctx.__dict__.setdefault("drywalk", dict(t=None, m={}, on={})); key = (cp, id(f), int(b["x"] // CELL_M), int(b["z"] // CELL_M)); r = S["m"].get(key); on = S["on"].get(i)
    if r is None:
        if S["t"] == now: r = bool(on and on[0] == cp and now - on[1] < KEEP_S)   # one check a tick: as he walked until now
        else:
            S["t"] = now
            if len(S["m"]) > 4000: S["m"].clear()
            r = S["m"][key] = longest_swim(nav, f, k) >= SWIM_M; ctx.inc("dry_checks")
            if r and ctx.rn("dry_log") < 30: ctx.inc("dry_log"); ctx.log(f"DRYWALK bot{i} at ({b['x']:.0f},{b['z']:.0f}) to {cp}: the walking field ({f[k] / 10:.0f}) swims {SWIM_M} m or more in one go - walks by the dry way, {mf[k] / 10:.0f} m")
    if not r: return None
    S["on"][i] = (cp, now); ctx.inc("obj_dry_walk"); return mf
