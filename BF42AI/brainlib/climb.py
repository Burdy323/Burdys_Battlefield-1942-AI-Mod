"""s8t510 LADDERLINK, the walking part: a man whose way over the building map leads over a ladder (navgraph.add_ladders) climbs it.
FACTS: [V REFERENCE, the user on ladders and ropes] 'run up, look up, move forward': W only, up AND down, the view decides; up 1.9-4.2 m/s, down 2.4-2.8 m/s; lookY 1 turns the view 30 deg/s.
[V Broodseinde] a trench ladder is 1.8 m high, leans 0.36 m and ends level with the ground above; the trench floor lies 0.3 m under its foot.
RULES [D] (switch ladderlink, in navgraph.py): turn square to it, W + view up until the feet are at the upper floor, then on over the edge with the view coming back; down: W over the edge, view a little down
(a man who misses the ladder drops 2 m at most on a trench ladder). No rise in PUSH_S = a step back and once more (with a jump), TRIES times; then the ladder is blocked for the team as any bad link
(not when a teammate stood there). A step a man jumps (navgraph.add_hops, HOPLINK) goes the same way: square to it, W and a jump, HOP_S a try. A man who climbs the same ladder again within AGAIN_S
of coming up, for the third time, has fallen back each time [V w565 bot49, 13 times]: that ladder is blocked too. Ladders another man is on are waited for, WAIT_S at most. nav3d._pre_step calls step(), move.Mover.step sends the order (pl['climb'])."""
import math
VIEW_UP_S, VIEW_DOWN_S = 1.2, 0.7      # how long the view turns (30 deg/s)
HOP_S, HOP_IN, HOP_DY = 1.5, 0.15, 0.35
TURN_OK, TURN_S, PUSH_S, BACK_S, OVER_S, WAIT_S, TRIES = 20.0, 3.0, 3.0, 0.6, 2.0, 3.0, 3
BACK_M = 0.8
OFF_SIDE, OFF_BACK, TOP_DY, FOOT_DY, MATE_R = 1.6, 2.2, 0.35, 0.5, 0.8
CTL_MS = 400   # (the order's key is 'lad_go': pl['climb'] is the state of a climb to a flag's floor (bf42brain._cp_climb) and of a ship's ladder (naval.py) - the same name broke those until s8t510 w574)
AGAIN_S, AGAIN_N = 8.0, 3
def _wrap(a): return (a + 180.0) % 360.0 - 180.0
def key(a, b): return (a, b) if a < b else (b, a)
def cut(G, P):
    """how many of the walking points P may go to the DLL's follower at once: it stops at the foot (or the head) of the first ladder"""
    for j in range(len(P) - 1):
        if key(P[j], P[j + 1]) in G.lad: return j + 1
    return len(P)
# LADFREE. FACTS [V w565 bot13; the user / brainlib/ladders.py: the game attaches a soldier who walks into a ladder]: he brushed a trench ladder (its mesh 4 cm from him) on his way along the trench and stood there for 100 s with
# full throttle, his view level and his back to it, nothing in his way: on a ladder W goes where the view goes, up or down, never away. RULE [D] (switch ladfree): a man who gets nowhere with throttle and whose body
# is within GRAB_M of a ladder jumps off it: with W, then with S, then he climbs it; each FREE_S long. Free = FREE_M from where he stood; none of the three: the stall goes on as before
# WEDGED [V w565: bot14 at (975.2,879.0) > 40 s, bot4 at (937.8,872.3) from his spawn on, freed by the moves of a firefight; 88-114 'moved 0.00 m with throttle 1' a round on Broodseinde before, 2-10 on other maps]: flat
# free floor ahead, no ladder, no mate, full throttle, not a centimetre - and each time 3-7 good links of the map were blamed. RULE [D]: who has not moved WEDGE_M in the time of a stall gets the same treatment, once in LATCH_S
GRAB_M, FREE_S, FREE_M, WEDGE_M, LATCH_S = 0.75, 0.7, 0.35, 0.03, 8.0
try:
    from . import switches as _sw510; LADFREE_ON = _sw510.flag("ladfree", True)
except Exception: LADFREE_ON = True
try: LADWALK_ON = _sw510.flag("ladwalk", True)
except Exception: LADWALK_ON = True
CLEAR_M = 0.95   # [D] LADWALK: loose = this far from the ladder, else it takes him again
def grabbed(nav, b, foot_up, r=None):
    """is this man's body against a ladder (any of the map, linked or not)?"""
    y = b["y"] - foot_up
    for fx, fy, fz, hx, hy, hz in nav.pg.lad_all if LADFREE_ON else ():
        if abs(fx - b["x"]) > 3.0 or abs(fz - b["z"]) > 3.0 or not fy - 1.0 < y < hy - 0.1: continue
        t = max(0.0, min(1.0, (y + 0.7 - fy) / max(hy - fy, 0.1)))
        if math.hypot(fx + t * (hx - fx) - b["x"], fz + t * (hz - fz) - b["z"]) < (r or GRAB_M): return True
    return False
def held(nav, b, st, sp, now, foot_up):
    """a stalled man (sp = nav3d's stall clock: (since, x, z, ..)) the map has nothing to do with?"""
    if not LADFREE_ON or now - st.get("latch_no", -99.0) <= LATCH_S: return False
    return grabbed(nav, b, foot_up) or math.hypot(b["x"] - sp[1], b["z"] - sp[2]) < WEDGE_M
def release(nav, i, b, st, pl, now, to):
    """one tick of getting off it -> the point he makes for (pl['lad_go'] holds the order) or None: over (st['latch_no'] = when it did not help). to: where he wanted to go"""
    c = st.get("latch"); ctx = nav.ctx
    if c is None: c = st["latch"] = dict(t=now, x=b["x"], z=b["z"], n=0, j=True); nav.stop_fn(i); ctx.inc("ladfree")
    if math.hypot(b["x"] - c["x"], b["z"] - c["z"]) > FREE_M and (not LADWALK_ON or now - c["t"] > FREE_S or not grabbed(nav, b, 1.0, CLEAR_M)):
        ctx.inc("ladfree_ok"); ctx.log(f"LADFREE bot{i} loose at ({c['x']:.1f},{c['z']:.1f}), way {c['n'] + 1}") if ctx.rn("ladfree_ok") < 30 else None; st.pop("latch"); st.pop("stall", None); st["latch_no"] = now; return None
    if now - c["t"] > FREE_S * (3 if c["n"] == 2 else 1):
        c["n"] += 1; c["t"] = now; c["j"] = True
        if c["n"] > 2: ctx.inc("ladfree_fail"); ctx.log(f"LADFREE bot{i} still at ({b['x']:.1f},{b['z']:.1f})") if ctx.rn("ladfree_fail") < 30 else None; st.pop("latch"); st["latch_no"] = now; return None
    er = _wrap(math.degrees(math.atan2(to[0] - b["x"], to[1] - b["z"])) - b.get("hd", 0.0)); up = c["n"] == 2
    pl["lad_go"] = (-1.0 if c["n"] == 1 else 1.0, 0.0 if up else max(-1.0, min(1.0, er / 60.0)), -1.0 if up and now - c["t"] < VIEW_UP_S else 0.0, c["j"] and not up, now); c["j"] = False; return to
# LADWALK (switch ladwalk). FACT [V w573 Amiens bot6: a watchtower's ladder took him in passing; 540 s 'moved 0.00 m with throttle 1', 11 watchdog alarms, 22 STUCK lines; Broodseinde w568-w572: 29-46 such lines a round]: LADFREE was
# asked by the building walker only, the man on the walking map got jumps over what is not there and side steps he could not make. RULE [D]: the mover's stall (1.5 s) of a man who did not move WEDGE_M gets the same
# treatment: at once beside a ladder, else at the second stall on the spot, once in LATCH_S
def walk_stuck(mv, i, b, pl, now, moved, rep):
    """the mover calls him stuck -> True: he is being freed"""
    n3 = getattr(mv, "n3", None); L = mv.__dict__.setdefault("latch", {}); st = L.get(i)
    if not (LADWALK_ON and LADFREE_ON) or n3 is None or getattr(n3, "pg", None) is None or moved >= WEDGE_M or pl.get("climb") is not None or b.get("pose") == 2: return False
    if st is not None and (st.get("latch") or now - st.get("latch_no", -99.0) <= LATCH_S): return False
    if rep < 2 and not grabbed(n3, b, 1.0): return False
    st = L[i] = {}; mv.ctx.inc("ladwalk"); return release(n3, i, b, st, pl, now, pl["target"]) is not None
def walk_step(mv, i, b, pl, now):
    """Mover.step: goes on with it (the order is in pl['lad_go'])"""
    st = mv.latch.get(i)
    if st and st.get("latch") and pl.get("lad_go") is None:
        if now - st["latch"].get("last", now) > 1.0: st.pop("latch"); st["latch_no"] = now; return   # something else drove him meanwhile
        st["latch"]["last"] = now; release(mv.n3, i, b, st, pl, now, pl["target"])
FOOT_R, FOOT_IN = 1.0, 0.6
def arrive(nav, st, b, fy):
    """a man this near the foot (or head) of the ladder on his way, on its floor, is AT the ladder: he waits his turn there [V w565 bot37: 19 stalls 0.8 m from the foot, a teammate in front of him]"""
    P = st.get("pp") or (); G = nav.pg
    for j in range(min(3, len(P) - 1)):
        e = G.lad.get(key(P[j], P[j + 1])); q = G.p(P[j])
        if e is not None and len(e) == 4 and math.hypot(q[0] - b["x"], q[2] - b["z"]) < FOOT_R and abs(q[1] - fy) < FOOT_IN: st["pcur"] = P[j]; del P[:j + 1]; st.pop("stall", None); return True
    return False
def on_ladder(nav, st):
    """-> the ladder this man's next leg goes over, or None"""
    P = st.get("pp"); a = st.get("pcur"); G = nav.pg
    return G.lad.get(key(a, P[0])) if G.lad and P and a is not None else None
def step(nav, i, b, st, pl, now, team, foot_up):
    """-> a point (pl['lad_go'] holds the order) while he climbs; None: no ladder now (done, off it, given up) - the normal walk goes on"""
    e = on_ladder(nav, st)
    if e is None: st.pop("clb", None); return None
    G = nav.pg; ctx = nav.ctx; P = st["pp"]; f, h = G.p(e[0]), G.p(e[1]); nx, nz = e[2], e[3]; up = P[0] == e[1]; fl = b["y"] - foot_up; hop = len(e) > 4; w = ("hop_" if hop else "") + ("up" if up else "down")
    D = (h[0] - f[0]) * nx + (h[2] - f[2]) * nz; al = (b["x"] - f[0]) * nx + (b["z"] - f[2]) * nz; sd = (b["x"] - f[0]) * -nz + (b["z"] - f[2]) * nx
    c = st.get("clb")
    if c is None or c["k"] != (st["pcur"], P[0]):
        c = st["clb"] = dict(k=(st["pcur"], P[0]), t0=now, y0=fl, ph="turn", tp=now, n=1, v=0.0, t=now); nav.stop_fn(i); ctx.inc("climb_" + w)
        m = nav.__dict__.setdefault("clb_up", {}).get(i)   # [ladder, when he came up, how often in a row]
        if up and m and m[0] == key(e[0], e[1]) and now - m[1] < AGAIN_S and m[2] >= AGAIN_N - 1:
            ctx.inc("climb_again"); ctx.log(f"CLIMB bot{i} {w} at ({(f[0] + h[0]) / 2:.1f},{(f[2] + h[2]) / 2:.1f}): fell back {m[2]} times - blocked"); nav.clb_up.pop(i)
            nav.pblk.setdefault(team, set()).add(key(e[0], e[1])); st["pp"] = None; st.pop("clb", None); st.pop("stall", None); return None
    dt = min(0.5, max(0.0, now - c["t"])); c["t"] = now
    def note(s):
        if ctx.rn("climb_log") < 80: ctx.inc("climb_log"); ctx.log(f"CLIMB bot{i} {w} at ({(f[0] + h[0]) / 2:.1f},{(f[2] + h[2]) / 2:.1f}) {s}: floor {c['y0']:.1f} -> {fl:.1f} in {now - c['t0']:.1f} s, try {c['n']}")
    if (al >= D - HOP_IN and abs(fl - h[1]) < HOP_DY if up else al <= HOP_IN and fl < f[1] + HOP_DY) if hop else (fl >= h[1] - 0.2 and al >= D - 0.2) if up else fl <= f[1] + FOOT_DY:
        ctx.inc("climb_" + w + "_ok"); note("done")
        if up: m = nav.__dict__.setdefault("clb_up", {}).get(i); k_ = key(e[0], e[1]); nav.clb_up[i] = [k_, now, m[2] + 1 if m and m[0] == k_ and c["t0"] - m[1] < AGAIN_S else 1]
        st["pcur"] = P.pop(0); st["segs"] = st.get("segs", 0) + 1; st["seg_t"] = now; st["pdone"] = []; st.pop("stall", None); st.pop("clb", None); return None
    if abs(sd) > OFF_SIDE or al < -OFF_BACK or al > D + OFF_BACK:   # pushed / fought off: a new plan from where he is
        ctx.inc("climb_off"); note("left it"); st["pp"] = None; st.pop("clb", None); st.pop("stall", None); return None
    if getattr(ctx, "frozen", False): c["tp"] += dt; c["t0"] += dt
    def ph(p): c["ph"] = p; c["tp"] = now
    if c["ph"] == "turn" and not hop and now - c["t0"] < WAIT_S:
        mx, mz = (f[0] + h[0]) / 2, (f[2] + h[2]) / 2
        if any(math.hypot(m[0] - mx, m[2] - mz) < MATE_R and f[1] + 0.3 < m[1] - foot_up < h[1] - 0.2 for m in ((o["x"], o["y"], o["z"]) for _, o in nav._mates(i, team))):
            ctx.inc("climb_wait_ticks"); c["tp"] = now; pl["lad_go"] = (0.0, 0.0, 0.0, False, now); return (b["x"], b["z"])
    s = 1.0 if up else -1.0; tx, tz = (h[0] + nx * 0.5, h[2] + nz * 0.5) if up else (f[0] - nx * 0.3, f[2] - nz * 0.3)
    er = _wrap(math.degrees(math.atan2(tx - b["x"], tz - b["z"])) - b.get("hd", 0.0)) if (tx - b["x"]) * nx * s + (tz - b["z"]) * nz * s > 0.3 else _wrap(math.degrees(math.atan2(nx * s, nz * s)) - b.get("hd", 0.0))
    look = max(-1.0, min(1.0, er / 60.0)); thr = 0.0; jump = False
    if c["ph"] == "turn" and (abs(er) <= TURN_OK or now - c["tp"] > TURN_S): ph("push"); jump = up and (hop or c["n"] == TRIES)
    if c["ph"] == "push":
        thr = 1.0 if abs(er) < 60.0 else 0.0
        if up and not hop and fl >= h[1] - TOP_DY: ph("over")
        elif now - c["tp"] > (HOP_S if hop else PUSH_S) + (max(0.0, h[1] - f[1] - 2.0) if abs(fl - c["y0"]) > 0.4 else 0.0):
            if c["n"] >= TRIES:
                ctx.inc("climb_" + w + "_fail"); note("FAILED"); st["pp"] = None; st.pop("clb", None); st.pop("stall", None)
                if nav._mate_d(i, b, team) >= 1.2: nav.pblk.setdefault(team, set()).add(key(e[0], e[1])); ctx.inc("climb_blocked")
                return None
            c["n"] += 1; c["y0"] = min(c["y0"], fl); ctx.inc("climb_retry"); ph("back")
    if c["ph"] == "back":
        thr = -1.0 if up else 0.0; look = 0.0
        if now - c["tp"] > BACK_S or (al < -BACK_M if up else al > D + BACK_M): ph("turn")
    if c["ph"] == "over":
        thr = 1.0
        if now - c["tp"] > OVER_S or fl < h[1] - 1.0: ph("push")
    want = 0.0 if hop or c["ph"] in ("over", "back") else VIEW_UP_S if up else -VIEW_DOWN_S; ly = 0.0   # the view: seconds turned up so far -> seconds wanted
    if abs(want - c["v"]) > 0.08: ly = -1.0 if want > c["v"] else 1.0; c["v"] += (dt or 0.1) if ly < 0 else -(dt or 0.1)
    pl["lad_go"] = (thr, look, ly, jump, now); ctx.inc("climb_ticks"); return (tx, tz)
def drive(ctx, i, o, now):
    """Mover.step: the order of this tick -> False when it is an old one"""
    if now - o[4] > 0.3: return False
    ctx.send(f"ctl {i} {o[0]:.2f} {o[1]:.3f} {CTL_MS} 0 {o[2]:.2f}")
    if o[3]: ctx.send(f"jump {i} 150")
    return True
