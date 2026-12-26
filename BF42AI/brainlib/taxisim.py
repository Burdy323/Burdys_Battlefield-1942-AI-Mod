"""s8t422 TAXI2 - a plane's ground roll simulated round parked planes and the vehicle map; routes for air.py (live) and tools/taximap.py (map build)

USER 2026-12-11: 'The bots tried to taxi in an allied jet but failed and blew up as he clipped an empty plane. I believe he was flying the
F4. I gave an example of how to taxi around said empty plane', then: 'The taxi rules that are being applied to this map should also be
applied to every map where taxi'ing is required to take off - i.e. the map generator/bots should know how to get their planes to the
runway if they need to in order to take off'.
FACTS [V replay 20261211-145649 + BF42AI.log 'FLY .. m7']: three bot F4s taxied on the s8t420 routes (straight segments, one turning point)
and each pilot died the moment his F4 touched a parked plane: bot61 cut the corner of an 89 deg left turn from the stand (1388,98) hd 58 -
the Skyraider parked 29 m ahead passed 11.2 m from his centre; bot16 rolled 15 m/s, overshot its point and circled it into the Skyraider;
bot36 rolled 17.7 m/s, turned 130 deg round a point and swept the SR71's wing. At full rudder an F4 turned on a ~20 m radius at 2-9 m/s.
The human (t 450-464 s) backed up ~6 m (heading 59 -> 39), rolled north past the Skyraider's tail side (>= 16.8 m between the centres)
and turned right onto heading 58 at (1404,135). EoD had no airframes file: every plane was a 14 m square.
RULES [D]: a route is a list of legs - ('back', d) straight backwards d m with the rudder centred (DLL v106i spd < 0) and ('roll', pts) the
points followed as the DLL steers (bearing to the point, the turn limited to a TAXI_R radius, a point passed within REACH m). sim() moves
the plane's airframe box (airframes_<mod>.json, + PAD each side) along the route in STEP m steps and fails on another plane's / parked
vehicle's box (separating axis test) or a blocked 1 m vehicle-map cell under the nose, tail, wing tips or centre (the first SKIP0 m of the
roll left out: the stand itself). plan() tries, cheapest first and within a time budget, backing up 0 / 6 / 12 m x (straight / one turning
point on rings or beside the straight way) to each candidate line's approach point APPROACH m behind its start, then along the line; the
roll must come within ALIGN deg of the line's heading near its start (air.py then takes off along it)."""
import math, time

TAXI_R = 21.0        # [V 20 m at full rudder, F4 2-9 m/s] + 1 m margin
STEP = 1.0
PAD = 1.0            # [D] room kept each side of the airframe box
REACH = 9.0          # [D] a route point closer than this is passed (look-ahead; reach_at: closer for dense points)
BACKS = (0.0, 6.0, 12.0)
BACK_COST = 3.0      # [D] route cost per metre backed (route cost = metres rolled + penalties)
SKIP0 = 3.0
ALIGN = 10.0         # = air.TAXI_ALIGN_DEG
APPROACH = 25.0      # [D] the line leg steers from at most this far behind the line start
NEAR_START = 55.0    # (sim line=: aligned within this of the line start counts - offline tests)
LEAD = 40.0          # the roll's last point: this far along the line
VIA_R = (12.0, 20.0, 35.0, 50.0)
VIA_DEG = 30
LONG_K = 3.0         # a roll longer than LONG_K x its straight length + 60 m circles a point it cannot reach
BANDS = 6            # [D] slices of an airframe's top view (shape_from_tris)
CARROT = 15.0       # [D] the line leg steers at the point this far ahead of the plane's projection on the line
LINE_OFF, LINE_BEHIND = 3.0, 15.0   # [D] lined up: within ALIGN deg, LINE_OFF m beside the line, from LINE_BEHIND m before its start to LEAD m past it


# s8t430 NOTAXI (USER 2026-12-12, FH_Bombing_The_Reich-1943: 'none of the planes should have to taxi on this map'). FACTS [V bf42brain.log 13:53-13:55]: all 11
# ground take-offs of that round rolled straight from their stands, seven of them from stands the map build had marked 'taxi' or 'none'. RULE (switch notaxi):
# on these maps the map build stores no taxi route and the brain plans none; a plane takes its own line, or the nearest clear heading from its stand.
NOTAXI_KEYS = ("fh_bombing_the_reich-1943",)
# s8t430 RWYEDGE. FACT [V vnav heights + walking grid]: the 'blocked ground' 149-216 m ahead of seven Allied stands there is the edge of the airfield hill
# (109 m, then down to 80 m within 40 m): too steep to walk, nothing a plane hits. RULE [D] (switch rwyedge): a blocked cell at least EDGE_MIN_M ahead does not
# block a take-off when the ground itself is the reason (slope >= EDGE_SLOPE), it falls away below the start height and no building / tree stands up there.
EDGE_MIN_M, EDGE_SLOPE, EDGE_DROP_M, EDGE_LOOK_M = 100.0, 0.35, 1.0, 5.0
SAME_STAND_M = 5.0   # s8t430: two plane spawners closer than this are one parking place (that map: the co-op and the Conquest stand of one Bf 109, 1.6 m apart, 'blocked' each other)


def _flag(name):
    try:
        from brainlib import switches as _sw; return _sw.flag(name, True)
    except Exception: return True


# s8t436 TAXIROOM2 (USER 2026-12-13, Op Hastings, picture: 'this bot was controlling the jet on the right, and couldn't pass the plane on the left (even though he
# had enough clearance). he then got out of the jet, got into the plane on the left, couldn't get that on the runway (despite again, having plenty of clearance),
# and then got out and ran away'). FACTS [V replay 23:55:44-23:56:56 + bf42brain.log + offline plans]: bot24's F-4 rolled the route 'onto the line' past the
# parked Skyraider; planned with a turn of full rudder at any heading error, flown with the DLL's rudder error / 12 deg less the turn rate / 40: the real nose
# came round 0 -> 20 deg over 40 m where the plan had 37 deg (a turn proportional to the error, full at ~28 deg, fits all four samples); it stopped 0.1 m off
# the Skyraider's outline, and from there all 2475 routes failed on their first step, because the padded outlines already overlapped - the Skyraider 13 m away
# then failed the same way for the F-4 left there; the player drove that Skyraider out 25 s later. RULES [D] (switch taxiroom2): (1) the simulated turn is
# proportional to the heading error (TURN_E); (2) outlines of BANDS2 slices; (3) an obstacle nearer than the pad at the start keeps the room it has
# (less ROOM_SLACK), so a route that leads away from it is a route; (4) plan() tries a roomy route first, then the ordinary one, then a tight one with more
# backing up (TIERS: pad, turn radius, backing steps, share of the time); (5) the live guard uses half the plan's pad. 0 = as before.
BANDS2, TURN_E, ROOM_SLACK, ROOM_MIN = 12, 28.0, 0.1, -0.6
TIERS = ((1.5, 25.0, (0.0, 6.0, 12.0), 0.3), (1.0, 21.0, (0.0, 6.0, 12.0), 0.3), (0.3, 21.0, (0.0, 6.0, 12.0, 18.0, 25.0), 0.4))


ROOM2 = _flag("taxiroom2")


def notaxi(key): return str(key or "").lower() in NOTAXI_KEYS and _flag("notaxi")


def edge_free(height, top, g0, hd, x, z):
    """s8t430 RWYEDGE: the blocked cell at (x, z) on a take-off heading hd is only ground falling away below g0 (height(x, z) -> m, top(x, z) -> the
    highest building / tree over it or None; top None = no building data -> False)"""
    if height is None or top is None or g0 is None: return False
    try:
        hx, hz = math.sin(math.radians(hd)), math.cos(math.radians(hd)); h = height(x, z)
        if h > g0 + 0.3 or height(x + hx * EDGE_LOOK_M, z + hz * EDGE_LOOK_M) > g0 - EDGE_DROP_M: return False
        if math.hypot(height(x + 2.0, z) - height(x - 2.0, z), height(x, z + 2.0) - height(x, z - 2.0)) / 4.0 < EDGE_SLOPE: return False
        t = top(x, z); return t is None or t <= g0 - EDGE_DROP_M
    except Exception: return False


# s8t430 CURVELINE (USER 2026-12-12: 'none of the planes should have to taxi on this map'). FACT [V StaticObjects / walking grid]: four stands there are in or
# beside a hangar with a hut or containers 70-165 m straight ahead; the brain tested other headings as straight rays from the stand, which start in the hangar
# wall, and refused the plane. The take-off mode really turns onto its heading while it rolls. RULE [D] (switch curveline): no straight line -> the headings
# up to CURVE_DEG either side are tested along that curve, for every radius of CURVE_R (tight, middle, wide), ground roll and climb-out.
CURVE_DEG, CURVE_R, CURVE_STEP, CURVE_OUT_M = 45, (40.0, 70.0, 110.0), 2.0, 160.0


def curve_run(x, z, h0, h1, R, half, lift, grad, cell, height, top, edge=True):
    """metres a plane gets that starts at (x, z) on heading h0 and turns with radius R onto h1, until something is hit; None = clear to CURVE_OUT_M past
    the lift-off. cell(x, z) -> walking cell blocked (None = off the map); height, top as in edge_free; on the ground to 1.15 x lift, then climbing"""
    g0 = height(x, z); h = h0; dh = math.degrees(CURVE_STEP / R); s = 0.0; px, pz = x, z; end = lift * 1.15 + CURVE_OUT_M
    while s < end:
        h += max(-dh, min(dh, wrap(h1 - h))); hx, hz = math.sin(math.radians(h)), math.cos(math.radians(h)); px += hx * CURVE_STEP; pz += hz * CURVE_STEP; s += CURVE_STEP
        alt = max(0.0, (s - lift) * grad)
        for o in (-half, -0.5 * half, 0.0, 0.5 * half, half):
            qx, qz = px - hz * o, pz + hx * o
            if s <= lift * 1.15:
                c = cell(qx, qz)
                if (c is None or c) and s > 6.0 and not (edge and c is not None and s >= EDGE_MIN_M and edge_free(height, top, g0, h, qx, qz)): return s
            else:
                t = top(qx, qz); gh = height(qx, qz); gh = gh if t is None else max(gh, t)
                if g0 + alt - gh < min(3.0, 0.5 * alt): return s
    return None


def wrap(a): return (a + 180.0) % 360.0 - 180.0


def turn_by(e, r_turn):
    """degrees the plane turns in one STEP at heading error e (s8t436: proportional, full at TURN_E; before: the whole error up to the full turn)"""
    tm = math.degrees(STEP / r_turn); return max(-tm, min(tm, e * tm / TURN_E if ROOM2 else e))


def qcr(q):
    """(corners, centre x, z, radius) of a quad"""
    cx, cz = (q[0][0] + q[2][0]) * 0.5, (q[0][1] + q[2][1]) * 0.5; return q, cx, cz, math.hypot(q[0][0] - cx, q[0][1] - cz)


def touch(A, B):
    """any quad of A (list of qcr) overlaps any of B"""
    for qa, ax, az, ar in A:
        for qb, bx, bz, br in B:
            if (ax - bx) ** 2 + (az - bz) ** 2 <= (ar + br) ** 2 and overlap(qa, qb): return True
    return False


def quad(x, z, hd, box, pad=PAD):
    """the airframe box (x0, x1, z0, z1: +x right wing, +z nose) at (x, z) heading hd, padded -> 4 world (x, z) corners"""
    x0, x1, z0, z1 = box[0] - pad, box[1] + pad, box[2] - pad, box[3] + pad
    s, c = math.sin(math.radians(hd)), math.cos(math.radians(hd))
    return [(x + lx * c + lz * s, z - lx * s + lz * c) for lx, lz in ((x0, z0), (x1, z0), (x1, z1), (x0, z1))]


def overlap(A, B):
    """separating axis test of two convex quads"""
    for Q in (A, B):
        for i in (0, 1):
            ax, az = -(Q[i + 1][1] - Q[i][1]), Q[i + 1][0] - Q[i][0]
            pa = [p[0] * ax + p[1] * az for p in A]; pb = [p[0] * ax + p[1] * az for p in B]
            if max(pa) < min(pb) or max(pb) < min(pa): return False
    return True


def shape(box):
    """box (x0, x1, z0, z1) or a shape (bounding box, [part boxes]) -> (bb, parts)"""
    if len(box) == 2 and isinstance(box[1], (list, tuple)) and box[1] and isinstance(box[1][0], (list, tuple)): return tuple(box[0]), [tuple(b) for b in box[1]]
    return tuple(box), [tuple(box)]


def shape_from_tris(tris, bands=None, res=0.5):
    """airframe collision triangles (airframes_<mod>.json 'tris': 9 floats each, x right, z nose) -> (bounding box, parts): the top view cut
    into BANDS slices along the length, each slice its own width (a plane is a cross, not a rectangle: the s8t422 human's F4 passed the
    Skyraider's tail where the two bounding boxes overlap)"""
    P = []
    for q in tris:
        a, b, c = (q[0], q[2]), (q[3], q[5]), (q[6], q[8])
        n = max(1, int(max(math.hypot(b[0] - a[0], b[1] - a[1]), math.hypot(c[0] - a[0], c[1] - a[1]), math.hypot(c[0] - b[0], c[1] - b[1])) / res))
        for i in range(n + 1):
            for j in range(n + 1 - i):
                u, v = i / n, j / n; P.append((a[0] + (b[0] - a[0]) * u + (c[0] - a[0]) * v, a[1] + (b[1] - a[1]) * u + (c[1] - a[1]) * v))
    if not P: return None
    bands = bands or (BANDS2 if ROOM2 else BANDS)
    bb = (min(p[0] for p in P), max(p[0] for p in P), min(p[1] for p in P), max(p[1] for p in P)); L = (bb[3] - bb[2]) / bands or 1.0; parts = []
    for k in range(bands):
        z0, z1 = bb[2] + k * L, bb[2] + (k + 1) * L; xs = [p[0] for p in P if z0 - 0.01 <= p[1] <= z1 + 0.01]
        if xs: parts.append((round(min(xs), 2), round(max(xs), 2), round(z0, 2), round(z1, 2)))
    return tuple(round(v, 2) for v in bb), parts


def obstacle(x, z, hd, box, name, pad=0.0):
    """another plane / parked vehicle -> dict for sim (its box / shape unpadded: the moving plane carries PAD)"""
    bb, parts = shape(box)
    return dict(x=x, z=z, q=quad(x, z, hd, bb, pad), qs=[quad(x, z, hd, b, pad) for b in parts] if len(parts) > 1 else None,
                r=math.hypot(max(-bb[0], bb[1]), max(-bb[2], bb[3])) + pad, name=name, qc=[qcr(quad(x, z, hd, b, pad)) for b in parts])


def radius(box, pad=PAD): bb = shape(box)[0]; return math.hypot(max(-bb[0], bb[1]), max(-bb[2], bb[3])) + pad


def sim(x, z, hd, legs, box, obs, blocked=None, line=None, r_turn=TAXI_R, skip0=SKIP0, limit=None, pad=PAD):
    """roll the plane along legs -> dict(ok, why, x, z, hd, len, back, hit, aligned); line = (sx, sz, shd): stop with ok once lined up near its
    start (after the route's approach point); limit = stop with ok after this many metres (the live guard's look-ahead)"""
    rad = radius(box, pad if ROOM2 else PAD); L = 0.0; back = 0.0
    pts_all = [p for lg in legs if lg[0] == "roll" for p in lg[1]] + [lg[1][:2] for lg in legs if lg[0] == "line"]
    span_ = max([math.hypot(p[0] - x, p[1] - z) for p in pts_all] + [sum(lg[1] for lg in legs if lg[0] == "back"), 10.0])
    near = [o for o in obs if math.hypot(o["x"] - x, o["z"] - z) < o["r"] + rad + span_ + 10.0]
    bb, parts = shape(box)
    pl = [(0.0, bb[3]), (0.0, bb[2]), (bb[0], 0.0), (bb[1], 0.0), (bb[0] * 0.5, 0.0), (bb[1] * 0.5, 0.0), (0.0, 0.0)]   # nose, tail, wing tips, mid wings, centre

    room = {}
    if ROOM2:   # (3): how much room each obstacle leaves at the start
        for j_, o in enumerate(near):
            if math.hypot(o["x"] - x, o["z"] - z) >= o["r"] + rad or not touch([qcr(quad(x, z, hd, b, pad)) for b in parts], o["qc"]): continue
            lo, hi = ROOM_MIN, pad
            if touch([qcr(quad(x, z, hd, b, lo)) for b in parts], o["qc"]): room[j_] = None; continue   # inside it (a rough outline): not counted until they are apart
            for _ in range(5):
                m_ = 0.5 * (lo + hi)
                if touch([qcr(quad(x, z, hd, b, m_)) for b in parts], o["qc"]): hi = m_
                else: lo = m_
            room[j_] = lo - ROOM_SLACK

    def hit2(x, z, hd):
        c = {}
        for j_, o in enumerate(near):
            if math.hypot(o["x"] - x, o["z"] - z) >= o["r"] + rad: continue
            p_ = room.get(j_, pad)
            if p_ is None:
                if 0.0 not in c: c[0.0] = [qcr(quad(x, z, hd, b, 0.0)) for b in parts]
                if not touch(c[0.0], o["qc"]): room[j_] = -ROOM_SLACK
                continue
            if ("b", p_) not in c: c[("b", p_)] = quad(x, z, hd, bb, p_)
            if not overlap(c[("b", p_)], o["q"]): continue   # (the bounding boxes first: cheap)
            if p_ not in c: c[p_] = [qcr(quad(x, z, hd, b, p_)) for b in parts]
            if touch(c[p_], o["qc"]): return o["name"]
        if blocked is not None and L >= skip0:
            s, c_ = math.sin(math.radians(hd)), math.cos(math.radians(hd))
            for lx, lz in pl:
                if blocked(x + lx * c_ + lz * s, z - lx * s + lz * c_): return "blocked ground"
        return None

    def hit(x, z, hd):
        if ROOM2: return hit2(x, z, hd)
        if L < skip0: return None
        q = None; qs = None
        for o in near:
            if math.hypot(o["x"] - x, o["z"] - z) < o["r"] + rad:
                q = q or quad(x, z, hd, bb)
                if not overlap(q, o["q"]): continue
                if len(parts) == 1 and o["qs"] is None: return o["name"]
                qs = qs or [quad(x, z, hd, b) for b in parts]
                if any(overlap(a, c) for a in qs for c in (o["qs"] or [o["q"]])): return o["name"]
        if blocked is not None:
            s, c = math.sin(math.radians(hd)), math.cos(math.radians(hd))
            for lx, lz in pl:
                if blocked(x + lx * c + lz * s, z - lx * s + lz * c): return "blocked ground"
        return None

    def res(ok, why, h=None, al=False): return dict(ok=ok, why=why, x=x, z=z, hd=hd, len=L, back=back, hit=h, aligned=al)
    for li, lg in enumerate(legs):
        if lg[0] == "back":
            s, c = math.sin(math.radians(hd)), math.cos(math.radians(hd)); n = int(round(lg[1] / STEP))
            for _ in range(n):
                x -= s * STEP; z -= c * STEP; L += STEP; back += STEP
                h = hit(x, z, hd)
                if h: return res(False, f"backing into {h}", h)
                if limit is not None and L >= limit: return res(True, "look-ahead clear")
            continue
        if lg[0] == "line":   # chase a point CARROT m ahead of the plane's projection on the line until lined up on it (the human turned onto his line)
            sx, sz, shd = lg[1]; ux, uz = math.sin(math.radians(shd)), math.cos(math.radians(shd)); cap = L + 4.0 * (math.hypot(sx - x, sz - z) + APPROACH) + 80.0
            while True:
                a = (x - sx) * ux + (z - sz) * uz; off = (x - sx) * uz - (z - sz) * ux
                if abs(wrap(hd - shd)) <= ALIGN and abs(off) <= LINE_OFF and -LINE_BEHIND <= a <= LEAD: return res(True, "lined up", al=True)
                if a > LEAD + 20.0: return res(False, "passed the line start not lined up")
                cx = sx + ux * (max(a, -APPROACH) + CARROT); cz = sz + uz * (max(a, -APPROACH) + CARROT)
                hd = wrap(hd + turn_by(wrap(math.degrees(math.atan2(cx - x, cz - z)) - hd), r_turn))
                x += math.sin(math.radians(hd)) * STEP; z += math.cos(math.radians(hd)) * STEP; L += STEP
                h = hit(x, z, hd)
                if h: return res(False, f"rolls into {h}", h)
                if limit is not None and L >= limit: return res(True, "look-ahead clear")
                if L > cap: return res(False, "cannot line up")
        pts = lg[1]; k = 0; sl_ = 0.0; px, pz = x, z
        for p in pts: sl_ += math.hypot(p[0] - px, p[1] - pz); px, pz = p
        cap = L + LONG_K * sl_ + 60.0; si = len(pts) - 2 if line is not None and li == len(legs) - 1 and lg is legs[-1] else None
        while k < len(pts):
            tx, tz = pts[k]
            if math.hypot(tx - x, tz - z) < reach_at(pts, k, li < len(legs) - 1) and (k < len(pts) - 1 or li < len(legs) - 1): k += 1; continue   # (the next leg takes over)
            if line is not None and si is not None and k >= si and abs(wrap(hd - line[2])) <= ALIGN and math.hypot(line[0] - x, line[1] - z) <= NEAR_START:
                return res(True, "lined up", al=True)
            if math.hypot(tx - x, tz - z) < 2.0: k += 1; continue   # the last point reached
            hd = wrap(hd + turn_by(wrap(math.degrees(math.atan2(tx - x, tz - z)) - hd), r_turn))
            x += math.sin(math.radians(hd)) * STEP; z += math.cos(math.radians(hd)) * STEP; L += STEP
            h = hit(x, z, hd)
            if h: return res(False, f"rolls into {h}", h)
            if limit is not None and L >= limit: return res(True, "look-ahead clear")
            if L > cap: return res(False, "circles a point it cannot reach")
    if line is not None: return res(False, "not lined up at the line start")
    if legs and legs[-1][0] == "line": return res(False, "not lined up")
    return res(True, "route clear")


def candidates(x, z, hd, lines, backs=BACKS):
    """-> [(estimate, back m, via or None, tail pts, line)] cheapest first; lines = [(sx, sz, shd, label, pen)]"""
    out = []; s0, c0 = math.sin(math.radians(hd)), math.cos(math.radians(hd))
    for ln in lines:
        sx, sz, shd, _lab, pen = ln[:5]; ux, uz = math.sin(math.radians(shd)), math.cos(math.radians(shd))
        ax, az = sx - ux * APPROACH, sz - uz * APPROACH
        tail = ("line", (sx, sz, shd))   # s8t422: merge onto the line (was: a straight approach APPROACH m behind its start)
        for b in backs:
            bx, bz = x - s0 * b, z - c0 * b; base = math.hypot(ax - bx, az - bz)
            out.append((base + pen + BACK_COST * b, b, None, tail, ln))
            L_ = base or 1.0; px_, pz_ = -(az - bz) / L_, (ax - bx) / L_; mx_, mz_ = (bx + ax) / 2.0, (bz + az) / 2.0
            via = [(bx + r_ * math.sin(math.radians(a_)), bz + r_ * math.cos(math.radians(a_))) for r_ in VIA_R for a_ in range(0, 360, VIA_DEG)]
            via += [(mx_ + px_ * o_, mz_ + pz_ * o_) for o_ in (20.0, -20.0, 35.0, -35.0, 50.0, -50.0)]
            for m in via: out.append((math.hypot(m[0] - bx, m[1] - bz) + math.hypot(ax - m[0], az - m[1]) + pen + BACK_COST * b, b, m, tail, ln))
    out.sort(key=lambda c: c[0])
    return out


def plan(x, z, hd, box, lines, obs, blocked=None, budget_s=0.15, backs=None, max_sims=4000):
    """s8t436 TAXIROOM2 (4): the first of TIERS with a route -> its dict + pad (backs given: only those)"""
    if not ROOM2: return plan1(x, z, hd, box, lines, obs, blocked, budget_s, backs or BACKS, max_sims)
    n = 0; t = 0.0; why = None; left = budget_s
    for k, (pad, r_turn, bk, share) in enumerate(TIERS):
        p = plan1(x, z, hd, box, lines, obs, blocked, left if k == len(TIERS) - 1 else budget_s * share, backs or bk, max_sims, pad, r_turn)
        n += plan.last[0]; t += plan.last[2]; why = why or plan.last[1]; left = max(0.02, budget_s - t)
        if p is not None: break
    plan.last = (n, why, t)
    return p


def plan1(x, z, hd, box, lines, obs, blocked=None, budget_s=0.15, backs=BACKS, max_sims=4000, pad=PAD, r_turn=TAXI_R):
    """-> dict(legs, line=(sx, sz, shd), label, len, back, cost, sims) of the cheapest clear route found within budget_s, else None (with
    plan.last = (sims, why of the cheapest failure))"""
    t0 = time.perf_counter(); best = None; n = 0; why0 = None
    for est, b, via, tail, ln in candidates(x, z, hd, lines, backs):
        if best is not None and est >= best["cost"]: break
        if n >= max_sims or time.perf_counter() - t0 > budget_s: break
        legs = ([("back", b)] if b > 0.0 else []) + ([("roll", [via])] if via else []) + [tail]
        r = sim(x, z, hd, legs, box, obs, blocked, r_turn=r_turn, pad=pad); n += 1
        if not r["ok"]:
            why0 = why0 or r["why"]; continue
        cost = r["len"] + ln[4] + BACK_COST * b
        if best is None or cost < best["cost"]:
            best = dict(legs=legs, line=(ln[0], ln[1], ln[2]), label=ln[3], len=r["len"], back=b, cost=cost, sims=n, end=(r["x"], r["z"], r["hd"]), pad=pad)
    plan.last = (n, why0, time.perf_counter() - t0)
    if best is not None: best["sims"] = n
    return best


plan.last = (0, None, 0.0)


def legs_json(legs): return [[lg[0], lg[1] if lg[0] == "back" else ([round(v, 1) for v in lg[1]] if lg[0] == "line" else [[round(p[0], 1), round(p[1], 1)] for p in lg[1]])] for lg in legs]


def legs_from_json(j):
    out = []
    for lg in j or []:
        if lg[0] == "back": out.append(("back", float(lg[1])))
        elif lg[0] == "roll": out.append(("roll", [(float(p[0]), float(p[1])) for p in lg[1]]))
        elif lg[0] == "line": out.append(("line", tuple(float(v) for v in lg[1][:3])))
    return out


def track_legs(trk, min_back=1.5, step_m=4.0, min_roll=4.0):
    """a recorded ground track [(x, z, hd)] (the human's taxi, 1 sample a second) -> legs: runs moving against the nose become ('back', metres),
    forward runs become roll points every step_m m (the last sample kept)"""
    legs = []; cur = None
    for (x0, z0, h0), (x1, z1, h1) in zip(trk, trk[1:]):
        d = math.hypot(x1 - x0, z1 - z0)
        if d < 0.3: continue
        al = (x1 - x0) * math.sin(math.radians(h0)) + (z1 - z0) * math.cos(math.radians(h0))
        if al < -0.3 * d:
            if cur is None or cur[0] != "back": cur = ["back", 0.0]; legs.append(cur)
            cur[1] += d
        else:
            if cur is None or cur[0] != "roll": cur = ["roll", [], 0.0]; legs.append(cur)
            cur[2] += d
            if not cur[1] or math.hypot(x1 - cur[1][-1][0], z1 - cur[1][-1][1]) >= step_m: cur[1].append((x1, z1))
    for lg in legs:
        if lg[0] == "roll" and trk and (not lg[1] or lg[1][-1] != (trk[-1][0], trk[-1][1])) and lg is legs[-1]: lg[1].append((trk[-1][0], trk[-1][1]))
    legs = [lg for k, lg in enumerate(legs) if not (lg[0] == "roll" and lg[2] < min_roll and k < len(legs) - 1)]   # a creep before backing up
    return [(lg[0], round(lg[1], 1)) if lg[0] == "back" else ("roll", lg[1]) for lg in legs if (lg[0] == "back" and lg[1] >= min_back) or (lg[0] == "roll" and lg[1])]


RWY_R = 300.0          # [D] runways are searched within this of an airfield's plane stands (their centre)
RWY_CELL = 2.0         # raster of 'open and at the airfield's height' cells
RWY_DY = 2.5           # [D] a runway cell lies within this of the stands' mean height, no step > RWY_STEP_DY to a neighbour
RWY_STEP_DY = 0.4
RWY_BAND = 16.0        # [D] the strip must be this wide all along (an F4 spans 12.3 m)
RWY_MIN_M = 200.0      # [D] shorter strips are no runway (the F4's learned run 168 m)
RWY_LANE = 2.0


def find_runways(stands, blocked, height, log=None):
    """s8t422 RUNWAYS (USER 2026-12-11: 'Ideally, the mod knows where the runways are so in taxi situations like this it doesn't need to learn
    from watching a player'. FACTS [V EoD Hastings level files + walking grid]: no object marks the Ca Lu runway - it is the open level strip
    z ~128-158 from x ~1312 to the drop at ~1606 (the human lined up at (1372,143) heading 89 and lifted off at x 1601); the apron beside it is
    as level but cluttered). stands = [(x, z, y)] plane stands; blocked(x, z) / height(x, z) -> for each airfield (stands within 2 x RWY_R of
    each other) the longest straight strip RWY_BAND m wide of open cells within RWY_DY of the stands' height, its centre line in the middle
    of the clear band round it -> [dict(x0, z0, x1, z1, hd, len, width, y)]"""
    out = []; left = list(stands)
    while left:
        c = [left.pop(0)]
        for s in list(left):
            if any(math.hypot(s[0] - q[0], s[1] - q[1]) < 2 * RWY_R for q in c): c.append(s); left.remove(s)
        cx, cz = sum(s[0] for s in c) / len(c), sum(s[1] for s in c) / len(c); hy = sum(s[2] for s in c) / len(c)
        n = int(2 * RWY_R / RWY_CELL) + 1; x0, z0 = cx - RWY_R, cz - RWY_R; H = [None] * (n * n)
        for b in range(n):
            for a in range(n):
                x, z = x0 + a * RWY_CELL, z0 + b * RWY_CELL
                try: h = height(x, z)
                except Exception: h = None
                if h is not None and abs(h - hy) <= RWY_DY and not blocked(x, z): H[b * n + a] = h
        ok = bytearray(n * n)
        for b in range(1, n - 1):
            for a in range(1, n - 1):
                h = H[b * n + a]
                if h is None: continue
                if all(H[k] is not None and abs(H[k] - h) <= RWY_STEP_DY for k in (b * n + a - 1, b * n + a + 1, (b - 1) * n + a, (b + 1) * n + a)): ok[b * n + a] = 1

        def okp(x, z):
            a, b = int((x - x0) / RWY_CELL + 0.5), int((z - z0) / RWY_CELL + 0.5)
            return 0 <= a < n and 0 <= b < n and ok[b * n + a]

        def scan(hd, lanes, band):
            """-> (len, lane offset, start along, lane runs) of the longest band-wide straight strip at heading hd"""
            ux, uz = math.sin(math.radians(hd)), math.cos(math.radians(hd)); vx, vz = uz, -ux; m = int(2 * RWY_R / RWY_CELL)
            masks = []
            for v in lanes:
                bits = 0
                for j in range(m):
                    u = -RWY_R + j * RWY_CELL
                    if okp(cx + ux * u + vx * v, cz + uz * u + vz * v): bits |= 1 << j
                masks.append(bits)
            k = max(1, int(round(band / (lanes[1] - lanes[0])))) + 1 if len(lanes) > 1 else 1; best = (0, None, None)
            for i in range(len(lanes) - k + 1):
                b_ = masks[i]
                for q in masks[i + 1:i + k]: b_ &= q
                L = 0; s = 0; run = 0
                for j in range(m):
                    if (b_ >> j) & 1:
                        run += 1
                        if run > L: L = run; s = j - run + 1
                    else: run = 0
                if L * RWY_CELL > best[0]: best = (L * RWY_CELL, lanes[i] + (lanes[i + k - 1] - lanes[i]) / 2.0, -RWY_R + s * RWY_CELL)
            return best + (masks,)
        found = []
        for _ in range(1):   # one runway per airfield (a second search found a level valley beside Ca Lu, not a runway)
            cand = []
            for hd in range(0, 180, 3):
                if any(abs((hd - f["hd"] + 90.0) % 180.0 - 90.0) < 20.0 for f in found): continue
                L, v, s, _m = scan(float(hd), [-RWY_R + 4.0 * j for j in range(int(2 * RWY_R / 4.0) + 1)], RWY_BAND)
                if L >= RWY_MIN_M: cand.append((L, hd, v, s))
            if not cand: break
            L, hd, v, s = max(cand)
            for h2 in [hd + d for d in (-2, -1, 0, 1, 2)]:   # refine the heading
                L2, v2, s2, _m = scan(float(h2), [v - 30.0 + RWY_LANE * j for j in range(int(60 / RWY_LANE) + 1)], RWY_BAND)
                if L2 > L: L, hd, v, s = L2, h2, v2, s2
            # the clear band round the strip: lanes whose run covers >= 90 % of it -> centre line in its middle
            lanes = [v - 40.0 + RWY_LANE * j for j in range(int(80 / RWY_LANE) + 1)]; _L, _v, _s, masks = scan(float(hd), lanes, RWY_LANE)
            j0, j1 = int((s + RWY_R) / RWY_CELL), int((s + L + RWY_R) / RWY_CELL); need = 0.9 * (j1 - j0)
            good = [sum((mk >> j) & 1 for j in range(j0, j1)) >= need for mk in masks]; ic = min(range(len(lanes)), key=lambda q: abs(lanes[q] - v))
            lo = hi = ic
            while lo > 0 and good[lo - 1]: lo -= 1
            while hi < len(lanes) - 1 and good[hi + 1]: hi += 1
            if good[ic]: v = (lanes[lo] + lanes[hi]) / 2.0
            wd = (hi - lo) * RWY_LANE if good[ic] else RWY_BAND
            ux, uz = math.sin(math.radians(hd)), math.cos(math.radians(hd)); vx, vz = uz, -ux
            a = (cx + ux * s + vx * v, cz + uz * s + vz * v); b = (a[0] + ux * L, a[1] + uz * L)
            found.append(dict(x0=round(a[0], 1), z0=round(a[1], 1), x1=round(b[0], 1), z1=round(b[1], 1), hd=float(hd % 360), len=round(L), width=round(wd), y=round(hy, 1)))
            if log: log(f"RUNWAY airfield ({cx:.0f},{cz:.0f}) {len(c)} stand(s): ({a[0]:.0f},{a[1]:.0f}) -> ({b[0]:.0f},{b[1]:.0f}) heading {hd % 360:.0f} / {(hd + 180) % 360:.0f}, {L:.0f} m long, clear {wd:.0f} m wide")
        out += found
    return out


RWY_END_M = 15.0       # [V s8t422: the F4 nose + pad passed the Ca Lu strip end at 1606 (the ground falls away there; the human lifted off at x 1601)] the run checks stop this short of the strip end
RWY_PREF = 40.0        # [D] taxi route cost added to a take-off line that is not on a runway of its airfield (taximap + air.taxi_plan_from)
RWY_ON_M, RWY_ON_DEG = 6.0, 10.0


def off_runway_pen(rwys, sx, sz, hd):
    """RWY_PREF when runways lie within RWY_R of (sx, sz) and the line (sx, sz, hd) is not on one of their centre lines (within RWY_ON_M /
    RWY_ON_DEG either way), else 0"""
    near = False
    for r in rwys or []:
        try: ax, az, bx, bz = float(r["x0"]), float(r["z0"]), float(r["x1"]), float(r["z1"])
        except (KeyError, TypeError, ValueError): continue
        L = math.hypot(bx - ax, bz - az)
        if L < 1.0: continue
        ux, uz = (bx - ax) / L, (bz - az) / L; u = (sx - ax) * ux + (sz - az) * uz; v = abs((sx - ax) * uz - (sz - az) * ux)
        if min(math.hypot(sx - ax, sz - az), math.hypot(sx - bx, sz - bz), v if 0.0 <= u <= L else 1e9) > RWY_R: continue
        near = True; rh = math.degrees(math.atan2(ux, uz))
        if -RWY_ON_M <= u <= L and v <= RWY_ON_M and min(abs(wrap(hd - rh)), abs(wrap(hd - rh - 180.0))) <= RWY_ON_DEG: return 0.0
    return RWY_PREF if near else 0.0


def runway_lines(rwys, min_avail, step=15.0, edge=8.0):
    """runways -> take-off lines (sx, sz, hd, label, pen, available run) on the centre line from both ends inward every `step` m while
    >= min_avail m of runway remain (a parked plane on the runway end blocks the first ones: the line checks drop those)"""
    out = []
    for r in rwys:
        try: ax0, az0, bx0, bz0 = float(r["x0"]), float(r["z0"]), float(r["x1"]), float(r["z1"])
        except (KeyError, TypeError, ValueError): continue
        L = math.hypot(bx0 - ax0, bz0 - az0)
        if L < 1.0: continue
        for (ax, az, bx, bz) in ((ax0, az0, bx0, bz0), (bx0, bz0, ax0, az0)):
            ux, uz = (bx - ax) / L, (bz - az) / L; hd = math.degrees(math.atan2(ux, uz)) % 360.0; off = edge
            while L - off >= min_avail:
                out.append((ax + ux * off, az + uz * off, hd, f"runway {hd:.0f} +{off - edge:.0f} m", (off - edge) * 0.1, L - off - RWY_END_M)); off += step
    return out


def reach_at(pts, k, more=False):
    """the distance at which route point k counts as passed: REACH, closer for densely spaced points (a human's track every ~4 m is followed
    tightly, not cut); the last point of the last leg needs 2 m (more = another leg follows: REACH)"""
    if k >= len(pts) - 1: return REACH if more else 2.0
    return max(3.0, min(REACH, 0.75 * math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])))
