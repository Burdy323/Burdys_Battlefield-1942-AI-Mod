"""s8t493 LEGSIGHT / LIPSIDE / LIPBACK / LIPYIELD (USER 2026-12-21 'Fix the slipping': men fall off the corners at the south end of FH Alpenfestung's first bridge).
FACTS [V 8 recorded user rounds 12-19..12-21 (every man's position 25 x a second) + 10 server rounds of 12-21, scratchpad p3 falls.py / near.py / emu.py / corner.py]:
11 falls in 7 user rounds, 18 men over the lip in 10 server rounds, all at the two corners of the south end. The railings there reach 4-5 m past the deck onto the bank
(solid cells x 1190-1192, z 428-434 and x 1181-1184, z 430-437). A man on the OUTER side of a railing (3-6 m aside: out of a vehicle's way, round a queue, off a building
node) kept walking and facing exactly at (1201.5,480.5), his flank path's next point = the bridge's far end (error 0-4 deg over 10-15 m), along the railing's outside and
down the bank beside the deck (28 % at z 430, 80 % at z 437). Four causes [V code + offline]:
 (1) the flank path (bf42brain pl['via_path']) is a list made once; nothing looked again whether the next point still lies in a clear line (nav.path_to has that check since
     v59z222, the flank path copies its points out of it), and a corner counted as passed 2 m away;
 (2) from the closed cells outside the railing (1191.6-1192.3, 432.4-434) nav.open_k takes the nearest open cell = the deck behind the railing, 1.7 m above his feet: his
     route starts through the railing;
 (3) the way out from under a deck (UDWAY) is the building map's cheapest path - 8 m down to the river instead of 3 m back up;
 (4) 'far side' of a vehicle's path was a deck cell for men beside the deck, 1.5 m under it: they walked in under it.
 (5) a flank route kept from before had no path yet: flank_step searched 5000 cells, found none (the way over the bridge needs more) and walked STRAIGHT at the flank position, over the
     bank into the gorge [V server round 14:54 bot56: (1173,423) -> (1082,536), body 31.3 -> 24.7 m in 2 s; offline: 60000 cells or nav.path_to find the way over the bridge].
     RULE: without a path flank_step leaves the tick to objective_step, which plans it with nav.path_to or drops the flank.
 (1) held for every walk along a stored list, not only the flank path [V sim slip_bridge, first version: bot47 on the way to his squad position went over the lip].
RULES [D], each with its own switch (0 = as before):
 LEGSIGHT  the next point of a stored path (flank path or its side slot; follow(): the other walks along a list made once) is looked at every LOOK_S. A closed cell on the line within NEAR_M, or farther off in FAR_LOOKS looks in a row -> a short
           path from where he stands back onto the leg he left (A*, at most MAX_EXP cells, at most once per COOL_S); a corner is passed when the next point is in sight or
           TIGHT_M away. A leg that was never clear (over a jump link) is left alone. Near a deck's end nav.path_to looks as often (nav.near_mouth).
 LSGEXACT  (s8t494; the rule nav.path_to has as TIGHTCELL) with the point behind it out of sight a corner is passed only in its own cell or EXACT_IN_M from its middle, and he walks up to it that far.
           FACT [V server round 12-21 17:16 bot16 (1324,325), a passage one cell wide between a hut and a fence]: 0.7 m beside the corner it counted as passed, the next point was behind the fence, the same
           corner was put in front again - 23 times in 45 s, he walked rings (CIRCLE 619 deg) until the boarding ended. [V round 17:40 bot28, same place]: reached exactly he ran on at 4 m/s facing the other
           way and was out of the gap before he had turned -> up to such a corner and out of it the vector drive (pl 'orb_mv', move.py ORBITAIM: straight at the point, whatever way he faces).
 LSGRING   (s8t498) FACT [V server round 12-22 Kharkov 02:32:24-02:32:35 bot35 (640.4,445.2), two cells closed in front of him by a bank]: the new stretch was right, but at a run his arc round its corner ended
           beside the closed cells again - 5 new stretches in 10 s, 3 rings. RULE: the RING_N-th new stretch within RING_M and RING_S is walked with the vector drive for RING_MV_S.
 LIPSIDE   a man on closed ground beside a deck more than HEAD_M above his feet starts from open ground he can walk to, never from the deck.
 LIPBACK   a man under a deck's edge whose bank lies within UP_M, at his feet or higher and no steeper than UP_RISE, goes back up there instead of a way that ends
           DOWN_M or more below him.
 LIPYIELD  no step aside / vehicle detour onto or across a deck more than HEAD_M above the man's feet."""
import math
from . import switches as _sw
LEGSIGHT_ON = _sw.flag("legsight", True); LIPSIDE_ON = _sw.flag("lipside", True); LIPBACK_ON = _sw.flag("lipback", True); LIPYIELD_ON = _sw.flag("lipyield", True); SLOTEXACT_ON = _sw.flag("slotexact", True)
LSGEXACT_ON = _sw.flag("lsgexact", True); EXACT_IN_M, EXACT_ARRIVE_M, EXACT_NEAR_M, EXACT_MV_S = 0.35, 0.3, 1.5, 1.5
LSGRING_ON = _sw.flag("lsgring", True); RING_N, RING_M, RING_S, RING_MV_S = 3, 3.0, 15.0, 4.0
LOOK_S, NEAR_M, FAR_LOOKS, COOL_S, FAIL_S, MAX_EXP, END_EXP, TIGHT_M = 0.25, 8.0, 3, 1.0, 3.0, 1500, 4000, 0.8   # (A* 0.7 ms back onto the leg, 5.5 ms at most to its end 50 m on)
REJOIN_M, REJOIN_SIDE = (4.0, 8.0, 14.0), (0.0, 1.5, -1.5, 3.0, -3.0)   # back onto the leg this far ahead of where he stands beside it (a little aside when its end is not in sight there), else at its end
OWN_M = 1.5                   # closed cells this near him are the wall's margin he stands in
HEAD_M, UP_M, UP_RISE, UP_HIGH_M, UP_LOW_M, DOWN_M, SIDE_R, HEADROOM_M, SHUT_M = 0.6, 9.0, 1.05, 0.5, 0.3, 2.0, 3, 1.9, 1.0


def closed_at(nav, x, z, tx, tz):
    """metres from (x, z) to the first closed cell on the straight line to (tx, tz) (the margin he stands in left out); None = a clear line"""
    if nav._sees(x, z, (tx, tz)): return None
    L = math.hypot(tx - x, tz - z); n = max(1, int(L / 0.4)); was = False
    for q in range(n + 1):
        s = L * q / n; k = nav._k(x + (tx - x) * q / n, z + (tz - z) * q / n)
        if k is not None and not nav.grid[k]: was = True
        elif was or s > OWN_M: return s if L - s > 0.7 else None   # (the point's own cell may be closed: a door, a wall's margin)
    return None


def passed(pl, vp):
    """s8t509 HULLPASS (rules in hullgoal.py): the points before the one he was led to past a parked vehicle are behind him"""
    h = pl.pop("hg_pass", None) if pl else None
    if not h or not vp or tuple(vp[0]) != h[0]: return 0
    k = next((j for j in range(1, min(len(vp), 8)) if tuple(vp[j]) == h[1]), 0); del vp[:k]; return k


def pop(nav, x, z, vp, reach, pl=None, now=None):
    """takes the reached points off the front of the path vp; pl (his plan): the mover's stopping distance for a corner that has to be reached exactly"""
    held = False; passed(pl, vp)
    while vp:
        d = math.hypot(vp[0][0] - x, vp[0][1] - z)
        if LSGEXACT_ON and LEGSIGHT_ON and EXACT_IN_M < d < max(reach, EXACT_NEAR_M) and len(vp) > 1 and nav._k(x, z) != nav._k(vp[0][0], vp[0][1]) and not nav._sees(x, z, vp[1]): held = True; break
        if d >= reach or (LEGSIGHT_ON and d > TIGHT_M and len(vp) > 1 and not nav._sees(x, z, vp[1])): break
        vp.pop(0)
    if pl is not None:
        if held:
            pl["arrive_m"] = EXACT_ARRIVE_M; pl["lsx"] = True
            if now is not None: pl["orb_mv"] = now + 0.5; pl.pop("orb", None)
        elif pl.pop("lsx", None):
            pl.pop("arrive_m", None)
            if now is not None and vp: pl["orb_mv"] = now + EXACT_MV_S; pl.pop("orb", None)


def own(pl):
    """his next point is one of a stretch put in here: walked exactly, no side slot"""
    st = pl.get("lsg"); vp = pl.get("via_path")
    # s8t494 SLOTEXACT ([V round 16:03 bot18 16:07:39-16:08:05]: after a stretch the leg's own point got a side slot 7 m back the way he came - he walked rings): + that leg's point itself
    return bool(st and vp and st["l"] is vp and (tuple(vp[0]) in st["pts"] or (SLOTEXACT_ON and st["pts"] and tuple(vp[0]) == st["v"])))


def follow(nav, i, b, pl, vp, reach, now, ctx):
    """one step along a stored path (list vp, changed in place): takes the reached points off, puts a new stretch in front when the next one is no longer in a clear line; vp empty =
    there. For the walks whose list was made once: squad position, hunt, kit, boarding, engineer, steal, tank hunt, gun flank, door grenade"""
    if nav is None or not LEGSIGHT_ON:
        passed(pl, vp)
        while vp and math.hypot(vp[0][0] - b["x"], vp[0][1] - b["z"]) < reach: vp.pop(0)
        return
    pop(nav, b["x"], b["z"], vp, reach, pl, now)
    if vp: check(nav, i, b, pl, vp[0], now, ctx.inc, lambda s: ctx.log(s) if ctx.rn("legsight_replan") <= 60 else None, vp)


def check(nav, i, b, pl, tgt, now, inc=lambda k: None, log=lambda s: None, vp=None):
    """-> the point to walk at now: tgt (his side slot or the path's next point), or the path's next point after a new stretch was put in front of it"""
    vp = pl.get("via_path") if vp is None else vp
    if not LEGSIGHT_ON or not vp: return tgt
    x, z = b["x"], b["z"]; v = tuple(vp[0]); st = pl.get("lsg")
    if st is None or st.get("l") is not vp: st = pl["lsg"] = dict(l=vp, v=None, a=None, ok=True, pts=set(), t=-1e9, r=-1e9, n=0)   # another list = another walk
    if v != st["v"] and v not in st["pts"]:   # a new leg: from the point just passed, or from here
        a = st["v"] if st["v"] is not None else (x, z)
        if st["v"] is not None and math.hypot(a[0] - x, a[1] - z) > 25.0: a = (x, z)
        ka, kv = nav.open_k(*a), nav._k(*v); st.update(v=v, a=a, n=0, pts=set(), ok=ka is not None and kv is not None and (nav._los(ka, kv) or bool(nav.grid[kv])))
    if v in st["pts"]: tgt = vp[0]
    if not st["ok"] or now - st["t"] < LOOK_S: return tgt
    st["t"] = now; c = closed_at(nav, x, z, tgt[0], tgt[1])
    if c is None: st["n"] = 0; return tgt
    if tuple(tgt[:2]) != v and closed_at(nav, x, z, *v[:2]) is None: inc("legsight_slot"); return vp[0]
    st["n"] += 1
    if (c > NEAR_M and st["n"] < FAR_LOOKS) or now < st["r"]: return tgt
    while len(vp) > 1 and tuple(vp[0]) in st["pts"]: vp.pop(0)   # the rest of an older stretch
    st["n"] = 0; e = vp[0]; a = st["a"]; L = math.hypot(e[0] - a[0], e[1] - a[1]); ux, uz = ((e[0] - a[0]) / L, (e[1] - a[1]) / L) if L > 0.1 else (0.0, 0.0)
    s = max(0.0, min(L, (x - a[0]) * ux + (z - a[1]) * uz))
    ke = nav._k(e[0], e[1])
    for m in REJOIN_M + (None,):
        end = m is None or s + m >= L - 1.0; q = e if end else None
        for o in () if end else REJOIN_SIDE:
            w = (a[0] + ux * (s + m) + uz * o, a[1] + uz * (s + m) - ux * o); k = nav._k(*w)
            if k is not None and not nav.grid[k] and nav._los(k, ke): q = w; break
        if q is not None:
            p = nav.astar_xz(x, z, q[0], q[1], max_exp=END_EXP if end else MAX_EXP)
            if p and end and math.hypot(p[-1][0] - e[0], p[-1][1] - e[1]) < 1.5: p = p[:-1]
            if p:
                p = [tuple(w[:2]) for w in p]; vp[:0] = p; st["pts"] = set(p); st["r"] = now + COOL_S; inc("legsight_replan")
                if LSGRING_ON:
                    rg = pl["lsg_ring"] = [q_ for q_ in pl.get("lsg_ring") or () if now - q_[0] <= RING_S and math.hypot(q_[1] - x, q_[2] - z) <= RING_M] + [(now, x, z)]
                    if len(rg) >= RING_N: pl["orb_mv"] = now + RING_MV_S; pl.pop("orb", None); inc("legsight_ring")
                log(f"LEGSIGHT bot{i} {pl.get('state')} at ({x:.1f},{z:.1f}): ({tgt[0]:.1f},{tgt[1]:.1f}) no longer in a clear line (closed after {c:.0f} m) -> by "
                    + " ".join(f"({w[0]:.1f},{w[1]:.1f})" for w in p[:5]))
                return vp[0]
        if end: break
    st["r"] = now + FAIL_S; inc("legsight_none"); return tgt


def _top(nav, k):
    """the surface of the deck cell k means, None = no deck cell"""
    t = (getattr(nav, "deck", None) or {}).get(k)
    return t if t is not None else (getattr(nav, "tail_y", None) or {}).get(k)


def overhead(nav, k, feet):
    """cell k is a deck more than HEAD_M above a man's feet: from where he stands it is a wall or a roof"""
    t = _top(nav, k) if k is not None and feet is not None else None
    return t is not None and t > feet + HEAD_M


def under_line(nav, x0, z0, x1, z1, y):
    """LIPYIELD: the straight walk leads onto or under a deck above the feet of a man (body height y) who is not under one now"""
    if not LIPYIELD_ON or y is None or not getattr(nav, "deck", None): return False
    f = y - 1.0
    if overhead(nav, nav._k(x0, z0), f): return False
    n = max(1, int(math.hypot(x1 - x0, z1 - z0) / 0.5))
    return any(overhead(nav, nav._k(x0 + (x1 - x0) * q / n, z0 + (z1 - z0) * q / n), f) for q in range(1, n + 1))


def _walk(nav, hf, x, z, feet, tx, tz):
    """he can walk the straight line on the ground: no deck in the way, no step up steeper than UP_RISE"""
    L = math.hypot(tx - x, tz - z); n = max(1, int(L / 0.5 + 0.99)); h0 = min(feet, hf(x, z) + 0.3); under = overhead(nav, nav._k(x, z), feet)   # (he is under it already: out sideways)
    for q in range(1, n + 1):
        px, pz = x + (tx - x) * q / n, z + (tz - z) * q / n; h = hf(px, pz)
        t = _top(nav, nav._k(px, pz)) if under else None
        if h is None or h - h0 > UP_RISE * L / n + 0.05 or (t is not None and t - h < HEADROOM_M) or (q > 2 and not under and overhead(nav, nav._k(px, pz), min(h, feet))): return False
        h0 = h
    return True


def _plain(nav, k):
    """open ground that is no part of a deck (nor a gap in its end)"""
    if k is None or nav.grid[k] or k in nav.deck_rim or k in (getattr(nav, "deck_side", None) or ()): return False
    return all(_top(nav, k + dz * nav.w + dx) is None for dz in (-1, 0, 1) for dx in (-1, 0, 1))


def up(nav, hf, x, z, feet, bad=()):
    """LIPBACK -> (x, z) of the nearest open ground within UP_M that he can walk to: UP_HIGH_M or more above his feet, else at their level; or None"""
    if hf is None or feet is None: return None
    under = overhead(nav, nav._k(x, z), feet)
    for rise in (UP_HIGH_M, -UP_LOW_M):
        best = None
        for a in range(0, 360, 15):
            sx, cz = math.sin(math.radians(a)), math.cos(math.radians(a)); d = 1.0
            while d <= UP_M and (best is None or d < best[0]):
                px, pz = x + sx * d, z + cz * d; k = nav._k(px, pz)
                if k is None or (overhead(nav, k, feet) and d > 1.0 and not under): break
                if _plain(nav, k) and hf(px, pz) >= feet + rise and nav.fin_any(k):
                    q = (round(px + sx * 0.7, 1), round(pz + cz * 0.7, 1))
                    if q not in bad and _walk(nav, hf, x, z, feet, px, pz): best = (d, q); break
                d += 0.5
        if best is not None: return best[1]
    return None


def back_up(nav, hf, b, way, bad=()):
    """a man under a deck's edge whose way out ends at way = (x, z) (None = no way): the point on the bank to climb back to instead, or None"""
    if not LIPBACK_ON or hf is None or b.get("y") is None or bad: return None
    f = b["y"] - 1.0; g = hf(b["x"], b["z"])
    if g is None or f - g > 1.0: return None   # in the air / on something
    if way is not None:
        h = hf(way[0], way[1])
        if h is None or h > f - DOWN_M: return None
    return up(nav, hf, b["x"], b["z"], f)


def _shut_m(nav, x, z, px, pz):
    """metres of closed cells on the straight line"""
    L = math.hypot(px - x, pz - z); n = max(1, int(L / 0.25)); c = 0
    for q in range(n + 1):
        k = nav._k(x + (px - x) * q / n, z + (pz - z) * q / n); c += k is None or bool(nav.grid[k])
    return L * c / (n + 1)


def hints(nav, hf, men, inc=lambda k: None):
    """LIPSIDE: men [(x, z, body y)] on foot, once per brain tick after nav.sides_tick: whoever stands on closed ground beside a deck over his feet and would start from a deck
    cell gets the open ground cell on his own side of the railing with the shortest way (nav.side_hint -> open_k): in the direction of the nearest open ground, at most SHUT_M more
    closed ground in between than to that one"""
    if not LIPSIDE_ON or hf is None or not getattr(nav, "deck", None): return 0
    c = 0; F = next(iter((getattr(nav, "field", None) or {}).values()), None)
    for x, z, y in men:
        if y is None or not nav.near_mouth(x, z): continue
        k = nav._k(x, z)
        if k is None or not nav.grid[k]: continue
        f = y - 1.0; s = nav.open_k(x, z)
        if s is None or not overhead(nav, s, f): continue
        cx, cz = k % nav.w, k // nav.w; C = []
        for dz in range(-SIDE_R, SIDE_R + 1):
            for dx in range(-SIDE_R, SIDE_R + 1):
                if not (0 <= cx + dx < nav.w and 0 <= cz + dz < nav.h): continue
                q = (cz + dz) * nav.w + cx + dx
                if not _plain(nav, q): continue
                px, pz = nav.x0 + cx + dx + 0.5, nav.z0 + cz + dz + 0.5; d = math.hypot(px - x, pz - z)
                if abs(hf(px, pz) - f) <= 2.5 and _walk(nav, hf, x, z, f, px, pz): C.append((_shut_m(nav, x, z, px, pz), d, q, d + (F[q] / 10.0 if F is not None and F[q] != 65535 else 7000.0), px - x, pz - z))
        m = min(C, default=None); best = min(((c_[3], c_[2]) for c_ in C if c_[0] <= m[0] + SHUT_M and c_[4] * m[4] + c_[5] * m[5] > 0.0), default=None)   # (m = the nearest open ground)
        if best is not None: nav.side_hint = dict(nav.side_hint) if c == 0 else nav.side_hint; nav.side_hint[(x, z)] = best[1]; c += 1; inc("lipside_hint")
    return c
