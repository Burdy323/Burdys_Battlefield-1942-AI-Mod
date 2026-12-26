"""s8t454 VEHICLE DECKS (USER 2026-12-17 FH Tarawa pic 5: 'Axis vehicles seem unable to reach the pier despite being able to drive on it'). FACTS [V
betio_pier_m1 + Tank0Level0Map.raw + bf42brain.log 00:13:22-00:17:05]: vehicles meet a static object's FIRST collision mesh; the pier's is a solid box, flat top
y 63.8, 9.6 m wide, z 956-1136, level with the ground at its south end only (0.2-0.5 m step at z 956-958) and 0.8-2.3 m over the sand beside it further out. The
game's own tank map has that deck only up to z 1006 (two crates narrow it there and the map grows every object by its 3 m brush), so every route to the
pier's flag ended 'at (1406,1002), 82 m short' - and, because the planner's 4 m cells know no heights, it led there over the BEACH: two Ha-Go stood against
the deck's side at (1409-1415,995-1004) for 2.5 min. An amphibious LVT4 steered for the gaps between the piles and stuck to the box's side the same way.
RULE [D], from the collision meshes alone (no template names):
  surface  = per 0.5 m point the highest up-facing face (within FLAT_DEG of level) of a static object's first mesh, where it lies over the ground / water
  obstacle = any other face of those meshes OBST_BAND over that surface (crates, rails, posts; a crate's own top is a step of more than STEP_M)
  deck     = the surface points reached from drivable ground (open on the tank map, dry) over steps of at most STEP_M - a roof nobody drives up to is none
  centre   = deck points whose hull circle (HALF_M) touches no obstacle, no edge and no step; pieces of CENTRE_MIN_M2 / LEN_MIN_M and more that the tank map
             does not have already (under KNOWN_F of them open on it)
  use      = a control point or a vehicle spawn stands on it (USE_M / USE_DY) - else it is left out [V Tarawa: without this rule five bunker roofs and sand
             walls a tank could climb came out as decks = short cuts over roofs]
  far end  = dry ground the deck leads to that the tank map lacks, when a vehicle spawn / point stands there (the Willy's spawner at the pier's head): part of it
Output Maps/<level>/vdeck.json: decks [{obj, y, cells {'x,z': [y, clearance]} (centre, 1 m), body ['x,z'] (the whole surface), ends [[deck x, z, ground x, z]]}]
-> brainlib/vnav.py set_decks: own cells of the planner, joined to the ground at the ends only; crew.water_ahead keeps a hull on it. Build switch vdeck.
usage: python vdeck.py <level dir> staticobjects.con colstore.pkl heightmap.raw vnav.bin out.json [vehicles_<mod>.json]"""
import sys, os, json, math, time, pickle, collections
import numpy as np
HERE_T = os.path.dirname(os.path.abspath(__file__)); BF42AI = os.path.dirname(HERE_T)
sys.path.insert(0, HERE_T); sys.path.insert(0, BF42AI)
VD_VER = 4   # s8t500: 4 = 'use' by points and vehicles that drive only (DECKUSE); s8t469: 2 = bridges kept (BRIDGEDECK); s8t472: 3 = + 'spans' (DRYDECK)
# s8t472 DRYDECK (USER 2026-12-19 20:14 FH Alpenfestung pic 1: 'I often catch bots getting stuck running into the railing like this ... on this map, and many
# other maps ... It's been an issue for over a month now'). FACTS [V bf42brain.log 20:17:20-20:18:24 + replay pid 205 = bot49, scratchpad br\gorge.py]:
# bot49 shuttled 25 s, then 21 s on the 34.05 m bridge over the dry gorge at (1328-1364, 527-543) (8-12 m deep, its floor OPEN in the walking map):
# deck_guard walked it to the west entry, then the 2D route to its VCOVER spot (1339,553) on the gorge floor / to Lumbermill went straight back over
# the deck and out through the railing ('pathmap blocked ahead 11111'). The walking map has one layer; tools/deckrim.py gives a deck + walled rim only to
# decks over water ('A bridge over dry ground has no seed'), so the bridge's own footprint joined the gorge floor to the banks. RULE [D]: every raised
# surface that passes the bridge test's (a) ends at both ends and (b) a drop of BR_GAP_M (dry: water bridges are deckrim's own) is listed in 'spans'
# {obj, y, body, ends, gap}; deckrim seeds them as walking decks. Build switch drydeck (DRYDECK_ON).
DRYDECK_ON = True
SPANS = []   # filled by build()
RES, FLAT_DEG, STEP_M, OBST_BAND = 0.5, 25.0, 0.45, (0.4, 2.2)   # [D]
HALF_M, RAISED_M, CENTRE_MIN_M2, LEN_MIN_M, KNOWN_F = 1.6, 0.35, 30, 15.0, 0.6   # [D] HALF_M: Sherman 1.5 / Ha-Go 1.1 m half width + a hand; RAISED_M: less than this over the ground = the ground's own cell (a kerb tracks climb)
FACE_MIN_M2, OBJ_MIN_M2, END_M, WET_M = 0.3, 30.0, 4.0, 0.2
USE_M, USE_DY, FAR_M, END_STEP_M = 6.0, 1.2, 60.0, 0.35   # [D]
# s8t469 BRIDGEDECK (USER 2026-12-19 FH Alpenfestung pic: 'Allied vehicles were massing beside the bridge instead of crossing the bridge'). FACTS [V
# bf42brain.log 18:46-18:52 + offline plans on Maps/FH_Alpenfestung-1945/vnav.bin, scratchpad alpen\vbr.py]: every Allied route from the south spawn to
# Lumbermill_Cpoint came back 'ok partial' and ended at the river bank (1110,466-470), 75 m west of the woodbrdg_m1 at (1192,450) - the M4A1Sherman / M10
# / GMC stood there with 'a slope into water' EDGE stops. The bridge runs 17 deg off the planner's 4 m grid: its cells on the tank map are open, but one
# cell wide in a zigzag, and every sideways step of the zigzag is closed by FINEWALL (blocked across a tank's width on the 1 m map) - the planner has
# no way over it (from its south end the plan turns back to the bank; from its north end it reaches the point). This step had found all three
# bridges ('woodbrdg_m1 ... 73-100 % on the tank map, 44-53 end cells') and left them out: the keep rule (s8t454) wants a deck the tank map lacks
# (KNOWN_F) with a point / spawn on it, a rule made against bunker roofs. RULE [D]: a deck is also kept as a BRIDGE when (a) it has ends at both of
# its ends (the two outermost end cells along the deck's axis at least BR_SPAN_F of its length apart), (b) it spans water (BR_WET_F of its centre
# points over terrain under the water level) or a drop (its 75th-percentile height over the terrain at least BR_GAP_M), and (c) the tank map's own
# planner finds no way between the ground at its two ends within BR_EXP expansions, or one longer than BR_DETOUR_F x the straight way + BR_DETOUR_M
# (a roof / wall the map drives round is never one). Then the brain's VDECK cells (vnav.set_decks) carry vehicles along its centre line, and
# crew.water_ahead's deck edge guard keeps them on it. Build switch bridgedeck; MAPGEN 50 redoes this step on every map.
# s8t500 DECKUSE. FACTS [V Broodseinde, 5 server rounds + this step's log]: six of the map's seven decks were trench parapets (1.3-1.9 m over their ground, water in the trench;
# every real bridge has 5-22 m), kept because a 'vehicle spawn' stood on them: machine guns, mortars, kit boxes, fuel drums. The route of every Allied tank led over the one at
# (722,748), 110 m shorter than the way round it (496 / 605 m, no goal lost without it); not one tank crossed it in five rounds, each time a Mark IV spent the round there (101, 80, 78, 93
# driving samples, 18-38 of a round's 46-61 jams). RULE [D]: the spawn of a thing without an engine (vehicles_<mod>.json 'drive') is no use of a deck; a control point still is.
BR_SPAN_F, BR_WET_F, BR_GAP_M, BR_EXP, BR_DETOUR_F, BR_DETOUR_M = 0.6, 0.2, 4.0, 40000, 3.0, 60.0


BRIDGE_ON = True


def first_tris(objs, col):
    """every static object's FIRST collision mesh (what vehicles meet) in world space -> (triangles, owner index)"""
    import worldnav, tplres
    out, own = [], []
    for oi, o in enumerate(objs):
        R = worldnav.rotm(*o["rot"]) @ np.diag(o["scale"]); P = np.array(o["pos"])
        for f, off, rot, coll in tplres.meshes(o["t"]):
            if coll != "1" or f not in col or not col[f] or isinstance(off[0], str): continue
            V, F, _ = col[f][0]
            if len(V) == 0 or len(F) == 0: continue
            L = np.array([v[:3] for v in V], float); Rk = worldnav.rotm(*rot) if rot != (0, 0, 0) else np.eye(3)
            W = (R @ (Rk @ L.T + np.array(off)[:, None])).T + P; t = W[np.array([f_[:3] for f_ in F])]; out.append(t); own += [oi] * len(t)
    return (np.concatenate(out), np.array(own)) if out else (np.zeros((0, 3, 3)), np.zeros(0, int))


def use_points(vj, vdb):
    """the places a deck is kept for: the control points and the spawns of what drives (rule at DECKUSE; vdb None / unreadable = every spawn, as before) -> [(x, y, z)]"""
    pts = [tuple(float(q) for q in p[:3]) for p in (vj.get("cps") or {}).values() if p and len(p) >= 3]
    def drives(s):
        if not vdb: return True
        n = {str(q).lower() for q in list((s.get("templates") or {}).values()) + [s.get("template")] if q}
        return any((vdb.get(q) or {}).get("drive") for q in n)
    for k in ("vehicle_spawns", "vehicle_spawns_conquest"): pts += [tuple(float(q) for q in s["pos"][:3]) for s in (vj.get(k) or []) if s.get("pos") and drives(s)]
    return pts


def dry_span(ends, X, Z, S, G, me, L_, wl):
    """s8t472 DRYDECK -> the deck's drop (m) when it has ends at both ends and spans a dry drop of BR_GAP_M (rule at DRYDECK_ON), else None"""
    jj, ii = np.nonzero(me)
    if len(jj) < 3 or len(ends) < 2: return None
    px, pz = X[jj, ii], Z[jj, ii]; cx, cz = float(px.mean()), float(pz.mean())
    ev, evec = np.linalg.eigh(np.cov(np.stack([px - cx, pz - cz]))); ux, uz = float(evec[0, -1]), float(evec[1, -1])
    tt = sorted((e[0] + 0.5 - cx) * ux + (e[1] + 0.5 - cz) * uz for e in ends)
    if tt[-1] - tt[0] < BR_SPAN_F * L_: return None
    wet_f = float((G[me] < wl - WET_M).mean()) if wl is not None else 0.0; gap = float(np.percentile(S[me] - G[me], 75))
    return round(gap, 2) if wet_f < BR_WET_F and gap >= BR_GAP_M else None


def bridge_way(vn, ends, X, Z, S, G, me, L_, wl, log=print):
    """s8t469 BRIDGEDECK (rule at BR_SPAN_F) -> why this deck is a bridge the tank map cannot cross (text), else None"""
    jj, ii = np.nonzero(me); px, pz = X[jj, ii], Z[jj, ii]; cx, cz = float(px.mean()), float(pz.mean())
    ev, evec = np.linalg.eigh(np.cov(np.stack([px - cx, pz - cz]))); ux, uz = float(evec[0, -1]), float(evec[1, -1])
    tt = sorted(((e[0] + 0.5 - cx) * ux + (e[1] + 0.5 - cz) * uz, tuple(e)) for e in ends)
    (ta, ea), (tb, eb) = tt[0], tt[-1]
    if tb - ta < BR_SPAN_F * L_: return None
    wet_f = float((G[me] < wl - WET_M).mean()) if wl is not None else 0.0; gap = float(np.percentile(S[me] - G[me], 75))
    if wet_f < BR_WET_F and gap < BR_GAP_M: return None
    ga, gb = (ea[2] + 0.5, ea[3] + 0.5), (eb[2] + 0.5, eb[3] + 0.5); d0 = math.hypot(gb[0] - ga[0], gb[1] - ga[1])
    j = vn.start(ga[0], ga[1], gb[0], gb[1], max_total=BR_EXP)
    while j is not None and not vn.step(j, 5000): pass
    p = (j or {}).get("path") if (j or {}).get("why") == "ok" else None
    way = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(p, p[1:])) if p else None
    span = f"spans {'water (%.0f %% of it)' % (100 * wet_f) if wet_f >= BR_WET_F else 'a %.1f m drop' % gap}"
    if way is not None and way <= BR_DETOUR_F * d0 + BR_DETOUR_M: log(f"  bridge test: {span}, the tank map drives between its ends ({way:.0f} m for {d0:.0f} m) - not needed"); return None
    return f"a bridge: {span}, ends ({ga[0]:.0f},{ga[1]:.0f}) / ({gb[0]:.0f},{gb[1]:.0f}) {d0:.0f} m apart, " + (f"the tank map's way between them {way:.0f} m" if way is not None else f"no way between them on the tank map ({(j or {}).get('why')})")


def build(tris, own, objs, ground, blk, x0, z0, wl, log=print, pts=(), vn=None):
    """pts = [(x, y, z)] control points and vehicle spawns; ground(x, z) = terrain height at arrays of points; blk = the tank map's 1 m cells (True = blocked) from (x0, z0); wl = water level or None -> [deck dict]"""
    from scipy import ndimage
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    fh, fw = blk.shape; out = []
    if not len(tris): return out
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]); ln = np.linalg.norm(n, axis=1) + 1e-12; area = ln / 2.0; flat = np.abs(n[:, 1]) / ln >= math.cos(math.radians(FLAT_DEG))
    mid = tris.mean(1); wet = -1e9 if wl is None else wl; g_ = np.maximum(ground(mid[:, 0], mid[:, 2]), wet); up = flat & (mid[:, 1] - g_ > RAISED_M * 0.5)
    oa = collections.Counter()
    for o, a in zip(own[up].tolist(), area[up].tolist()): oa[o] += a / 2.0   # (a slab has a top and an underside)
    big = [o for o, a in oa.items() if a >= OBJ_MIN_M2]
    if not big: return out
    lo, hi = tris.min(1), tris.max(1); boxes = []
    for o in big:
        m = own == o; boxes.append([lo[m, 0].min() - 8, lo[m, 2].min() - 8, hi[m, 0].max() + 8, hi[m, 2].max() + 8])
    i = 0
    while i < len(boxes):   # decks that touch are one area
        a = boxes[i]; j = i + 1; hit = False
        while j < len(boxes):
            b = boxes[j]
            if a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3] and (max(a[2], b[2]) - min(a[0], b[0])) * (max(a[3], b[3]) - min(a[1], b[1])) < 4e5:
                a = boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]; del boxes[j]; hit = True; continue
            j += 1
        i = 0 if hit and i else i + (not hit)
    for bx in boxes:
        ax, az = max(x0, math.floor(bx[0])), max(z0, math.floor(bx[1])); bx1, bz1 = min(x0 + fw, math.ceil(bx[2])), min(z0 + fh, math.ceil(bx[3])); w, h = int((bx1 - ax) / RES), int((bz1 - az) / RES)
        if w < 8 or h < 8: continue
        X, Z = np.meshgrid(ax + (np.arange(w) + 0.5) * RES, az + (np.arange(h) + 0.5) * RES); G = ground(X, Z); S = G.copy(); isobj = np.zeros((h, w), bool)
        sel = (hi[:, 0] > ax) & (lo[:, 0] < bx1) & (hi[:, 2] > az) & (lo[:, 2] < bz1)
        for t in tris[sel & flat & (area >= FACE_MIN_M2)]:   # the surface: every flat face's height at the points it covers
            i0, i1 = max(0, int((t[:, 0].min() - ax) / RES)), min(w, int((t[:, 0].max() - ax) / RES) + 1); j0, j1 = max(0, int((t[:, 2].min() - az) / RES)), min(h, int((t[:, 2].max() - az) / RES) + 1)
            if i0 >= i1 or j0 >= j1: continue
            a, b, c = t; d = (b[0] - a[0]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[0] - a[0])
            if abs(d) < 1e-9: continue
            x, z = X[j0:j1, i0:i1], Z[j0:j1, i0:i1]; u = ((x - a[0]) * (c[2] - a[2]) - (z - a[2]) * (c[0] - a[0])) / d; v = ((b[0] - a[0]) * (z - a[2]) - (b[2] - a[2]) * (x - a[0])) / d
            y = np.where((u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6), a[1] + u * (b[1] - a[1]) + v * (c[1] - a[1]), -1e9); s = S[j0:j1, i0:i1]; m = y > s + 0.02; s[m] = y[m]; isobj[j0:j1, i0:i1] |= m
        ob = np.zeros((h, w), bool); Q = tris[sel & ~flat]
        if len(Q):
            import fastgeo
            for idx, P in fastgeo.samples(Q, 0.25, 400):
                fx, fz = np.floor((P[:, :, 0] - ax) / RES).astype(int), np.floor((P[:, :, 2] - az) / RES).astype(int); ok = (fx >= 0) & (fx < w) & (fz >= 0) & (fz < h); fx, fz, py = fx[ok], fz[ok], P[:, :, 1][ok]
                d = py - S[fz, fx]; m = (d > OBST_BAND[0]) & (d < OBST_BAND[1]); ob[fz[m], fx[m]] = True
        cx, cz = np.clip((X - x0).astype(int), 0, fw - 1), np.clip((Z - z0).astype(int), 0, fh - 1); tank = ~blk[cz, cx]; lev = np.maximum(G, wet)
        dry = G > wet - WET_M; land = ~isobj & dry; low = isobj & (S - lev < RAISED_M); deck = isobj & (S - lev >= RAISED_M)
        src = land & tank & ~ob; P = (land | isobj) & ~ob   # what is reached from the tank map's dry ground over small steps
        ix = np.arange(h * w).reshape(h, w); A, B = [], []
        for dz, dx in ((0, 1), (1, 0)):
            m = P[:h - dz, :w - dx] & P[dz:, dx:] & (np.abs(S[:h - dz, :w - dx] - S[dz:, dx:]) <= STEP_M); A.append(ix[:h - dz, :w - dx][m]); B.append(ix[dz:, dx:][m])
        A, B = np.concatenate(A), np.concatenate(B); _, cl = connected_components(coo_matrix((np.ones(len(A), np.int8), (A, B)), shape=(h * w, h * w)), directed=False)
        has = np.zeros(cl.max() + 1, bool); has[cl[src.ravel()]] = True; R = has[cl].reshape(h, w) & P
        # a step edge: two neighbours both walkable but more than STEP_M apart - neither may lie under a hull
        edge = np.zeros((h, w), bool)
        for dz, dx in ((0, 1), (1, 0)):
            a, b = S[:h - dz, :w - dx], S[dz:, dx:]; m = np.abs(a - b) > STEP_M; edge[:h - dz, :w - dx] |= m; edge[dz:, dx:] |= m
        body = R & isobj; free = R & ~edge; clr = ndimage.distance_transform_edt(free) * RES; cen = body & deck & (clr >= HALF_M)
        hull = cen | ((low | land) & R & (clr >= HALF_M)); lab, nl = ndimage.label(hull, np.ones((3, 3)))
        pcs, _np = ndimage.label(cen, np.ones((3, 3))); bl, _nb = ndimage.label(body & deck, np.ones((3, 3)))
        for pc_ in range(1, _np + 1):   # every deck piece by itself
            me = pcs == pc_; q = int(lab[me][0]); gr = (lab == q) & ~cen & tank
            if me.sum() * RES * RES < CENTRE_MIN_M2 or not gr.any(): continue
            jj, ii = np.nonzero(me); L_ = math.hypot((ii.max() - ii.min()) * RES, (jj.max() - jj.min()) * RES)
            if L_ < LEN_MIN_M: continue
            known = float(tank[me].mean()); far = np.zeros_like(me)
            def stands(mask, r_m):   # a point / spawn on these surface points
                for px, py, pz in pts:
                    i_, j_ = int((px - ax) / RES), int((pz - az) / RES); r_ = int(r_m / RES)
                    if not (-r_ <= i_ < w + r_ and -r_ <= j_ < h + r_): continue
                    a_, b_ = max(0, i_ - r_), max(0, j_ - r_); m_ = mask[b_:max(0, j_ + r_ + 1), a_:max(0, i_ + r_ + 1)] & (np.abs(S[b_:max(0, j_ + r_ + 1), a_:max(0, i_ + r_ + 1)] - py) <= USE_DY)
                    if m_.any(): return True
                return False
            gl, gn = ndimage.label((lab == q) & ~cen, np.ones((3, 3))); hast = set(np.unique(gl[tank & (gl > 0)]).tolist()); nearme = ndimage.distance_transform_edt(~me) * RES <= FAR_M
            for g_ in range(1, gn + 1):   # ground that only the deck joins to the tank map's
                if g_ not in hast and ((gl == g_) & nearme).sum() * RES * RES >= 20 and stands((gl == g_) & nearme, USE_M): far |= (gl == g_) & nearme
            used = stands(np.isin(bl, list(set(np.unique(bl[me]).tolist()) - {0})), 1.0) or far.any()   # on this very deck, or on the far end it leads to
            cells = {}; bd = set(); fj, fi = np.nonzero(far)
            for j_, i_ in list(zip(jj.tolist(), ii.tolist())) + list(zip(fj.tolist(), fi.tolist())):
                k = (int(math.floor(X[j_, i_])), int(math.floor(Z[j_, i_]))); v = cells.get(k)
                if v is None or clr[j_, i_] > v[1]: cells[k] = [round(float(S[j_, i_]), 2), round(float(clr[j_, i_]), 2)]
            ids = set(np.unique(bl[me]).tolist()) - {0}
            yd_ = float(np.median(S[me])); fl_, _ = ndimage.label(isobj & (S >= yd_ - 1.0), np.ones((3, 3))); fi_ = set(np.unique(fl_[me]).tolist()) - {0}   # the whole surface, with what stands on it (a crate is no edge)
            for j_, i_ in zip(*np.nonzero(np.isin(bl, list(ids)) | np.isin(fl_, list(fi_)))): bd.add((int(math.floor(X[j_, i_])), int(math.floor(Z[j_, i_]))))
            ends = []; gj, gi = np.nonzero(gr); gp = np.stack([X[gj, gi], Z[gj, gi]], 1)
            if not len(gj): continue
            near = ndimage.distance_transform_edt(~gr) * RES; ej, ei = np.nonzero(me & (near <= END_M))
            for j_, i_ in zip(ej.tolist(), ei.tolist()):
                p = (X[j_, i_], Z[j_, i_]); d = np.hypot(gp[:, 0] - p[0], gp[:, 1] - p[1])
                for q_ in np.argsort(d)[:12].tolist():   # the nearest ground it is driven onto / off straight, without a kerb higher than END_STEP_M (a side 0.5 m up is none [V the pier's flank at z 962])
                    if d[q_] > END_M: break
                    m_ = max(2, int(d[q_] / (RES * 0.5)) + 1); jl = np.rint(np.linspace(j_, gj[q_], m_)).astype(int); il = np.rint(np.linspace(i_, gi[q_], m_)).astype(int)
                    if np.abs(np.diff(S[jl, il])).max() <= END_STEP_M and P[jl, il].all():
                        g = gp[q_]; ends.append((int(math.floor(p[0])), int(math.floor(p[1])), int(math.floor(g[0])), int(math.floor(g[1])))); break
            ends = sorted(set(ends)); c_ = (float(X[jj, ii].mean()), float(Z[jj, ii].mean()))
            nm = next((objs[o]["t"] for o in big if any(lo[r, 0] <= c_[0] <= hi[r, 0] and lo[r, 2] <= c_[1] <= hi[r, 2] for r in np.flatnonzero((own == o) & flat)[:400])), "?")
            d_ = dict(obj=str(nm).lower(), y=round(float(np.median(S[me])), 2), known=round(known, 2), length=round(L_, 1), cells={f"{k[0]},{k[1]}": v for k, v in sorted(cells.items())}, body=[f"{a},{b}" for a, b in sorted(bd)], ends=[list(e) for e in ends])
            keep_ = bool(known < KNOWN_F and ends and used); br_ = None
            if DRYDECK_ON and ends:   # s8t472 DRYDECK
                try:
                    gp_ = dry_span(ends, X, Z, S, G, me, L_, wl)
                    if gp_ is not None: SPANS.append(dict(obj=d_["obj"], y=d_["y"], gap=gp_, body=d_["body"], ends=d_.get("ends") or [])); log(f"  dry span: {d_['obj']} y {d_['y']} over a {gp_:.1f} m drop - a walking deck (deckrim)")
                except Exception as e_: log(f"  dry span test failed {e_!r}")
            if not keep_ and ends and vn is not None and BRIDGE_ON:
                try: br_ = bridge_way(vn, ends, X, Z, S, G, me, L_, wl, log)
                except Exception as e_: log(f"  bridge test failed {e_!r}")
                if br_: keep_ = True; d_["bridge"] = 1
            log(f"vdeck {d_['obj']} y {d_['y']} length {L_:.0f} m, centre cells {len(cells)}, surface {len(bd)} m2, {known:.0%} on the tank map, {len(ends)} end cells" + (f", far end {far.sum() * RES * RES:.0f} m2" if far.any() else "") + (f" - kept, {br_}" if br_ else "" if keep_ else " - left out" + ("" if used else " (no point or vehicle on it)")))
            if keep_: out.append(d_)
    return out


def main():
    lvl, so, store, hm, vnp, outp = sys.argv[1:7]; t0 = time.time(); ws = ys = wl = None
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if f.lower() == "terrain.con" and os.path.basename(dp).lower() == "init" and ws is None:
                for l in open(os.path.join(dp, f), encoding="latin1"):
                    p = l.split()
                    if len(p) < 2: continue
                    k = p[0].lower()
                    if k == "geometrytemplate.worldsize": ws = float(p[1])
                    elif k == "geometrytemplate.yscale": ys = float(p[1])
                    elif k == "geometrytemplate.waterlevel": wl = float(p[1])
    os.environ.setdefault("BF_WORLD", str(ws)); os.environ.setdefault("BF_YSCALE", str(ys))
    import worldnav, fastgeo
    from bsw import switch
    from brainlib.vnav import VNav
    V = VNav(vnp); blk = np.unpackbits(np.frombuffer(V.fine, dtype=np.uint8), bitorder="little")[:V.fw * V.fh].reshape(V.fh, V.fw).astype(bool); T = worldnav.Terrain(open(hm, "rb").read()); decks = []
    global BRIDGE_ON, DRYDECK_ON
    BRIDGE_ON = switch("bridgedeck", True)   # s8t469 BRIDGEDECK
    DRYDECK_ON = switch("drydeck", True)   # s8t472 DRYDECK
    if switch("vdeck", True):
        objs = worldnav.objects(so); tris, own = first_tris(objs, pickle.load(open(store, "rb")))
        def ground(x, z): x, z = np.asarray(x, float), np.asarray(z, float); return np.asarray(fastgeo.ground(T, x.ravel(), z.ravel())).reshape(x.shape)
        pts = []
        try:
            vj = json.load(open(os.path.join(os.path.dirname(os.path.abspath(vnp)), "vehicles.json"))); vdb = None
            if len(sys.argv) > 7 and switch("deckuse", True):   # s8t500 DECKUSE
                try: vdb = {str(k).lower(): q for k, q in (json.load(open(sys.argv[7])).get("vehicles") or {}).items()}
                except (OSError, ValueError, AttributeError) as e: print("no vehicle list:", repr(e))
            pts = use_points(vj, vdb)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e: print("no points / spawns read:", repr(e))
        decks = build(tris, own, objs, ground, blk, int(V.x0), int(V.z0), wl, log=lambda s: print(s, flush=True), pts=pts, vn=V)
    json.dump({"_ver": VD_VER, "_source": "tools/vdeck.py (s8t454): raised decks vehicles can drive on that the game's tank map lacks; s8t472 'spans': dry bridges for tools/deckrim.py", "half": HALF_M, "decks": decks, "spans": SPANS}, open(outp, "w"))
    print(f"vdeck: {len(decks)} decks -> {outp} ({time.time() - t0:.0f} s)")


if __name__ == "__main__": main()
