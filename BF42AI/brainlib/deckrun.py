"""s8t486 DECKRUN (USER 2026-12-20 20:31 FH Alpenfestung: 'when units are crossing bridges with no cover (so the market garden bridges have cover for the
most part, but the bridge in this map doesn't) - they should just focus on getting across as fast as possible as opposed to running backwards, trying
to crouch, slowing down, etc').
FACTS [V replay_20261220-203120 + bf42brain.log, scratchpad p2 why.py]: Allied men spent 415 s on the first bridge's deck, 91 s of it under 2 m/s and
58 s walking back (36 %): taking cover (UNDERFIRE) 29 s, fights 25 s, nav3d 'PRE EXIT' to the nearest exit = the end they came from 20 s (24 men, see
bf42brain DECKONWARD), out of a vehicle's way / waiting for one 23 s, squad positions back across the river 10 s and more.
FACTS [V spots.bin, 9 surveyed bridges on 7 maps, p2 deckax.py]: no bridge gives a crouched man cover against fire ALONG it (share of deck cells 0.00 on
all, Market Garden's too) - the cover data does not tell the user's two kinds apart, the length does: ordinary bridges 31-52 m (7-10 s at a run), Market
Garden 116 / 257 m, piers 82-155 m (p2 deck list, 27 maps).
RULE [D] (switch deckrun, 0 = as before): a RUN DECK is a deck of the walking map MIN_L..MAX_L long, up to MAX_W wide, with no control point within
CP_NEAR_M. A man on foot who has started across one goes on to the far end upright at a run: no cover, no fight, no healing, no squad position on it, no
stepping aside for a vehicle going his way. Exceptions: an enemy he sees within FIGHT_M, a player's order, boarding / demolition / mine work. A NEW
objective that turns him round counts in the first half of the deck (he runs back then); later he finishes the crossing first; a waypoint behind him or
the main route's direction never turns him."""
import math
from . import switches as _sw
DECKRUN_ON = _sw.flag("deckrun", True)
MIN_L, MAX_L, MAX_W, MIN_CELLS, MIN_FILL = 20.0, 70.0, 14.5, 80, 0.5
CP_NEAR_M, FIGHT_M, END_M, RUN_MAX_S, HEAD_EVERY_S = 25.0, 15.0, 2.5, 25.0, 0.4
# the run ends OUT_M past the deck (men who stop and fight in its exit block those behind), at most OFF_MAX_S after leaving it; no new run for DONE_S; a man
# who gets no STALL_M further in STALL_S is let go for STALL_OFF_S (the usual rescue / way-out rules take him) [sim deck_run 2026-12-20: men sent back over
# the bridge from its far end, and a stuck man taken from the building rescue every tick]
OUT_M, OUT_R, OFF_MAX_S, DONE_S, STALL_M, STALL_S, STALL_OFF_S, HEAD_MIN_M = (8.0, 6.0, 4.0), 2.0, 3.0, 5.0, 0.8, 2.5, 6.0, 3.0
FOOT_UP, DY_M = 1.0, 1.4
# a vehicle coming the other way: he runs past it along the edge (free width of the 39 bridges 5-10 m, a tank 3 m) instead of back in front of it [sim deck_run:
# an M10 driving south sent four men 10 m back off the bridge]; over to the other side only while it is CROSS_M away
# a walking plan's own target sets the direction only when it points the same way SURE_S later (a stale one sent men back to where they had come from)
SURE_S, SURE_MAX_S = 0.3, 1.5
PAST_GAP, PAST_AHEAD, PAST_S, CROSS_M = (0.9, 0.6), (6.0, 4.0, 2.0), 1.5, 9.0
KEEP = ("BOARD", "STEAL", "REPAIR", "DISARM", "BREACH", "MINE", "VEXP", "CAPHOLD", "DECK", "GREN")   # work that has its own reason to be there
WALKS = ("bld", "uw", "climb", "climbed", "swim_exit", "yield_")
runs = {}   # bot -> {sol, k, sg, t0, half, ht, hs}
sure = {}   # bot -> (direction his walking plan pointed, first seen, last seen)


def index(nav):
    """-> {'cells': {cell index: deck number}, 'near': cells + 1 round, 'decks': [...]} for the walking map, built once per deck table"""
    dk = getattr(nav, "deck", None) or {}; c_ = nav.__dict__.get("_rundk")
    if c_ is not None and c_["src"] is dk and c_["n"] == len(dk): return c_
    out = dict(src=dk, n=len(dk), cells={}, near={}, decks=[]); w = nav.w; seen = set()
    if DECKRUN_ON:
        for k0 in dk:
            if k0 in seen: continue
            q, comp = [k0], []; seen.add(k0)
            while q:
                k = q.pop(); comp.append(k)
                for dz in (-w, 0, w):
                    for dx in (-1, 0, 1):
                        n = k + dz + dx
                        if n in dk and n not in seen and abs((n % w) - (k % w)) <= 1: seen.add(n); q.append(n)
            d = _deck(nav, comp)
            if d is None: continue
            d["k"] = len(out["decks"]); out["decks"].append(d)
            for k in comp:
                out["cells"][k] = d["k"]
                for dz in (-w, 0, w):
                    for dx in (-1, 0, 1): out["near"].setdefault(k + dz + dx, (d["k"], dk[k]))
            for k in comp: out["near"][k] = (d["k"], dk[k])
    nav._rundk = out; return out


def _deck(nav, comp):
    """a deck's axis, length and end points, or None when it is no RUN DECK"""
    n = len(comp)
    if n < MIN_CELLS: return None
    pts = [(nav.x0 + k % nav.w + 0.5, nav.z0 + k // nav.w + 0.5, k) for k in comp]
    cx, cz = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
    sxx = sum((p[0] - cx) ** 2 for p in pts); szz = sum((p[1] - cz) ** 2 for p in pts); sxz = sum((p[0] - cx) * (p[1] - cz) for p in pts)
    a = 0.5 * math.atan2(2 * sxz, szz - sxx); ux, uz = math.sin(a), math.cos(a)
    al = [(p[0] - cx) * ux + (p[1] - cz) * uz for p in pts]; la = [(p[0] - cx) * uz - (p[1] - cz) * ux for p in pts]
    a0, a1 = min(al), max(al); L, W = a1 - a0, max(la) - min(la)
    if not (MIN_L <= L <= MAX_L and W <= MAX_W and n / ((L + 1.0) * (W + 1.0)) >= MIN_FILL): return None
    d = dict(cx=cx, cz=cz, ux=ux, uz=uz, a0=a0, a1=a1, cells=n)
    for q in (getattr(nav, "cps", None) or {}).values():   # a point at the bridge is fought for there
        s, l = (q[0] - cx) * ux + (q[1] - cz) * uz, (q[0] - cx) * uz - (q[1] - cz) * ux
        if math.hypot(max(0.0, a0 - s, s - a1), l) < CP_NEAR_M: return None
    for nm, e, sg in (("e0", a0, -1.0), ("e1", a1, 1.0)):   # the open cell nearest the middle of each end
        c = [(abs(l) + abs(e - s) * 2.0, p) for s, l, p in zip(al, la, pts) if abs(e - s) < 3.0 and not nav.grid[p[2]]]
        if not c: return None
        p = min(c)[1]; d[nm] = d[nm + "out"] = (p[0], p[1])
        for o, l in [(o_, l_) for o_ in OUT_M for l_ in (0.0, 2.0, -2.0, 4.0, -4.0)]:   # an open point past the end, straight on or a little aside
            q = (p[0] + ux * sg * o + uz * l, p[1] + uz * sg * o - ux * l); k = nav._k(*q)
            if k is not None and not nav.grid[k] and k not in (getattr(nav, "deck", None) or {}) and nav._clear(p[0], p[1], q[0], q[1], 0.0): d[nm + "out"] = q; break
    return d


def cells(nav):
    """cells of all run decks (hold.py: no squad position on one); empty when the switch is off"""
    return index(nav)["cells"] if DECKRUN_ON and nav is not None and getattr(nav, "deck", None) else {}


def at(nav, x, z, y):
    """the run deck a man with body height y stands on at (x, z), or None"""
    if not DECKRUN_ON or nav is None or y is None or not getattr(nav, "deck", None): return None
    ix = index(nav); q = ix["near"].get(nav._k(x, z)) if ix["decks"] else None
    return ix["decks"][q[0]] if q is not None and abs(y - FOOT_UP - q[1]) <= DY_M else None


def _heading(b, pl, nav, d, last_cp, in3d, walk=False):
    """+1 / -1 along the deck axis: where the man's plan leads him; None = nowhere along the deck. walk = only by his own walking target: the main route to
    his point starts a run but never turns one (a flank route may cross a bridge the other way)"""
    st = (pl or {}).get("state"); p = lambda q: (q[0] - b["x"]) * d["ux"] + (q[1] - b["z"]) * d["uz"]
    c = []
    if st in ("OBJ", "OBJHOLD") and not in3d and pl.get("target"): t = pl["target"]; c.append((t[0], t[-1]))
    if st == "OBJHOLD" and pl.get("slot"): c.append(pl["slot"])
    for q in c:
        if abs(p(q)) > HEAD_MIN_M: return 1.0 if p(q) > 0 else -1.0
    if st == "OBJHOLD": return None
    cp = (pl or {}).get("cp") or last_cp
    if not walk and cp in (getattr(nav, "cps", None) or {}):
        wl = getattr(nav, "wlink", None); w = nav.waypoint(cp, b["x"], b["z"]); nav.wlink = wl
        if w is not None and abs(p(w)) > HEAD_MIN_M: return 1.0 if p(w) > 0 else -1.0
    return None


def decide(i, b, pl, now, nav, near_m, last_cp, ordered=False, in3d=False, inc=lambda k: None):
    """-> None (not crossing: the usual rules) | 'OBJ' (his own walk goes on, nothing else) | (x, z) = run to this point past the deck's end"""
    d = at(nav, b["x"], b["z"], b.get("y")); r = runs.get(i)
    if d is None and r is not None and DECKRUN_ON and not r.get("done") and r["sol"] == b.get("sol") and r["k"] < len(index(nav)["decks"]):   # just off the far end: on to the point past it
        e = index(nav)["decks"][r["k"]]; o = e["e1out"] if r["sg"] > 0 else e["e0out"]; s = (b["x"] - e["cx"]) * e["ux"] + (b["z"] - e["cz"]) * e["uz"]
        r.setdefault("off", now); past = (s > e["a1"] - 1.0) if r["sg"] > 0 else (s < e["a0"] + 1.0)
        if past and now - r["off"] <= OFF_MAX_S and OUT_R < math.hypot(o[0] - b["x"], o[1] - b["z"]) < OUT_M[0] + 8.0: d = e
    if d is None:
        if r is not None: runs.pop(i, None); inc("deckrun_off")
        return None
    if ordered or (pl or {}).get("state") in KEEP or any((pl or {}).get(k) for k in WALKS): return None
    s = (b["x"] - d["cx"]) * d["ux"] + (b["z"] - d["cz"]) * d["uz"]; left = lambda g: d["a1"] - s if g > 0 else s - d["a0"]
    if r is not None and (r["sol"] != b.get("sol") or r["k"] != d["k"] or (r.get("done") and now - r["done"] > DONE_S)): runs.pop(i, None); r = None
    if r is not None and r.get("done"): return None
    mine = bool((pl or {}).get("drun"))
    if r is None:
        g = _heading(b, None if mine else pl, nav, d, last_cp, in3d)
        if g is None or left(g) < END_M: return None
        if (pl or {}).get("state") in ("OBJ", "OBJHOLD") and not mine:
            q = sure.get(i)
            if q is None or q[0] != g or now - q[2] > SURE_MAX_S: sure[i] = (g, now, now); return None
            sure[i] = (g, q[1], now)
            if now - q[1] < SURE_S: return None
        r = runs[i] = dict(cp=(pl or {}).get("cp") or last_cp, sol=b.get("sol"), k=d["k"], sg=g, t0=now, hs=g, ht=now, turned=False, p=(now, s)); inc("deckrun_start")
    elif not mine and now - r["ht"] >= HEAD_EVERY_S:
        r["ht"] = now; h = _heading(b, pl, nav, d, last_cp, in3d, walk=True)
        if h is not None: r["hs"] = h
        if h is not None and h != r["sg"]:
            c = (pl or {}).get("cp")   # only a new objective turns him: a waypoint of the same route may lie a few metres behind him for a moment [sim]
            if c is not None and c != r["cp"] and left(r["sg"]) > 0.5 * (d["a1"] - d["a0"]) and not r["turned"]: r["cp"] = c; r["sg"] = h; r["turned"] = True; r["p"] = (now, s); inc("deckrun_turned")
            else: inc("deckrun_finish_first")
    o = d["e1out"] if r["sg"] > 0 else d["e0out"]
    if math.hypot(o[0] - b["x"], o[1] - b["z"]) <= OUT_R: r["done"] = now; inc("deckrun_across"); return None
    if (s - r["p"][1]) * r["sg"] >= STALL_M or now < r.get("stall", 0.0): r["p"] = (now, s)
    elif now - r["p"][0] > STALL_S and left(r["sg"]) > 0.0: r["stall"] = now + STALL_OFF_S; inc("deckrun_stall")
    if now < r.get("stall", 0.0): return None
    if now - r["t0"] > RUN_MAX_S: inc("deckrun_timeout"); return None
    if near_m is not None and near_m < FIGHT_M: inc("deckrun_enemy_close"); return None
    inc("deckrun_ticks"); v = r.get("via")
    if v is not None and now < v[2] and ((v[0] - b["x"]) * d["ux"] + (v[1] - b["z"]) * d["uz"]) * r["sg"] > 1.0: return v[0], v[1]
    if (pl or {}).get("state") == "OBJ" and r["hs"] == r["sg"]: return "OBJ"
    return o


def same_way(i, fx, fz, nav):
    """a vehicle heading (fx, fz) goes the way man i is running across: he runs on ahead of it, no step aside"""
    r = runs.get(i)
    if r is None or r.get("done") or nav is None: return False
    d = index(nav)["decks"]
    return r["k"] < len(d) and (fx * d[r["k"]]["ux"] + fz * d[r["k"]]["uz"]) * r["sg"] > 0.5


def past(i, b, req, nav, ok, now):
    """a vehicle comes at man i on his run (req = crew.yield_requests row; ok(x0, z0, x1, z1) = open walk): sets the point beside it, further on along his run,
    that decide() returns next -> True; False = not on a run, it does not come at him, or no room beside it (the usual step-aside rule)"""
    r = runs.get(i); d = index(nav)["decks"] if r is not None and nav is not None else []
    if r is None or r.get("done") or r["k"] >= len(d): return False
    _, vx, vz, fx, fz, hw, lat, _n = req; e = d[r["k"]]; ux, uz = e["ux"] * r["sg"], e["uz"] * r["sg"]
    if fx * ux + fz * uz > -0.5: return False
    al = (b["x"] - vx) * fx + (b["z"] - vz) * fz; s0 = 1.0 if lat >= 0 else -1.0
    for s in (s0, -s0):
        if s != s0 and al < CROSS_M: break
        for g in PAST_GAP:
            du = 0.0 if s == s0 and abs(lat) >= hw + g else s * (hw + g) - lat
            for f in PAST_AHEAD:
                q = (b["x"] + ux * f + fz * du, b["z"] + uz * f - fx * du)
                if ok(b["x"], b["z"], q[0], q[1]): r["via"] = (q[0], q[1], now + PAST_S); return True
    return False
