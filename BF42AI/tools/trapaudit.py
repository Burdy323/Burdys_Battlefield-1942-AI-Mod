"""trapaudit.py - s8t337 TRAP AUDIT at map build (USER 2026-12-04: 'Can you build it into the map generator so it can discover these things without using
Claude to test in order to find these issues? I will be releasing this mod, so I want the mod to be able to audit and fix issues on its own').
WHY. FACTS [V FH Battle_Of_Foy rounds s8t334 r1-r6 + Maps/FH_Battle_Of_Foy; scratchpad t336 analysis336.txt]: the stuck spots that took the most bot time were
places the walking map shuts but a soldier's body fits, or the other way round, at the places men are SENT to: the east gun pits E10-E12 (sandbag rings filled
solid by obstacles.json: STUCKMAP (1610,1050) x551, (1650,1040) x198, (1620,1040) x184), gun 20 (a Flak38 in a closed ring by the Axis flag: 158 walks, 0
entries), axiskit9 in a cart bed (26 walks, 21 ended 3.0-3.7 m short), soldier spawns in trenches. Each was found by a developer reading logs.
RULE [D]: after the slow stage this step rasterises every static object's soldier collision mesh (tools/solidraster.py, 0.25 m cells, full rotation) over the
Heightmap and asks, for every soldier spawn (all game modes), every gun a man is sent to (guns.json + stationary gun vehicles of vehicles.json) and every
kit spawner: can a soldier body (STEP_M step, HEAD_M tall, one cell wide margin) walk from there to the open walking map the bots use (the map as built +
the static evidence brainlib/navrules applies: obstacles, geometry walls, deck rims, barbed wire)?
  ok        - it can, on open walking-map cells;
  corridor  - it can, but through cells the walking map shuts (a trench floor): those 1 m cells are written 'open';
  pocket    - the body is shut in (a sandbag ring): the pocket's cells are written 'open', the cells over the lowest wall a jump clears (top <= JUMP_H over
              the take-off ground, JUMP_ROOM free above it, <= JUMP_SPAN wide) 'jump', and a jump link both ways (when the wall is low enough from the other side);
  shut      - no way out / in (no body room within reach of the gun / kit, or no wall low enough): the brain does not send men there;
  building / rule - the way runs through a building's ground floor (nav3d's map) or a deck rim / barbed wire / deep water: left to those rules.
Out: traps.json (consumers: navrules 'trap' evidence, the Mover's jump links, gunuse / spawnsel / kitpick 'shut' lists) - see TRAP_VER.
usage: trapaudit.py <StaticObjects.con> <store.pkl> <Heightmap.raw> <nav_<key>_nolinks.bin> <nav_bld.bin> <level folder> <out traps.json>
       --key K [--root R --mod M --level L] [--guns guns.json] [--gtpl gun_templates.json] [--veh vehicles.json] [--vdb vehicles_<mod>.json]"""
import sys, os, json, math, time, struct, zlib, base64, re, collections
TOOLS = os.path.dirname(os.path.abspath(__file__))
LIVE_TOOLS = r"A:\Program Files (x86)\EA GAMES\Battlefield 1942\BF42AI\tools"
if not os.path.exists(os.path.join(TOOLS, "worldnav.py")) and os.path.exists(LIVE_TOOLS): sys.path.insert(0, LIVE_TOOLS); HERE = os.path.dirname(LIVE_TOOLS)   # a staged copy
else: HERE = os.path.dirname(TOOLS)
sys.path[:0] = [TOOLS, HERE, os.path.join(HERE, "pylib")]
import numpy as np
import navio   # s8t501: walking maps, packed or not
TRAP_VER = 1
FINE = 0.25
STEP_M = 0.30       # [D] highest step walked without a jump (hazards OBST_BAND starts at 0.3; navgraph: stalls at a 0.31 m step)
HEAD_M = 1.80       # [D] body height (hazards OBST_BAND top)
SLOPE_STEP = 0.21   # [D] terrain-only rise between two 0.25 m cells (40 deg, tools/navslope open_max_deg)
MESH_G = 0.05       # a cell whose ground lies this much over the terrain stands on a mesh
JUMP_H = 1.15       # [D] a wall top this high over the take-off ground is jumped (s8t336 pit jumps: 8 of 9 got over the Foy rings)
JUMP_ROOM = 1.0     # [D] free height over a crossed wall top
JUMP_SPAN = 8       # [D] cells (2.0 m) from the last body cell to the landing body cell
WIN_R = 40.0        # [D] m round a place (corridors up to CORR_MAX)
CLUSTER_M = 16.0    # places this near share one window
CORR_MAX = 160      # [D] cells (40 m) of a corridor
POCKET_MAX = 6400   # [D] fine cells (400 m2): a bigger shut-in area is not a pocket (left alone)
ANCHOR_MIN = 400    # [D] 1 m cells: a walking-map piece this big (or holding a control point) is the open map
SNAP_M = 1.25       # [D] a spawn -> the nearest body cell within this (FACT [V Foy audit 1]: 11 spawn points stand on a 0.75 m plate 0.8 m up, the body
                    #     cells are 0.75-1.0 m away on the ground - the man drops off it)
RAISED_SNAP_M = 3.0 # [D] a man standing on a raised plate / platform (no body room at ground level near him) walks off it to a body cell this near
EXIT_SNAP_M = 1.5   # [D] a man leaving a gun stands this near its position (the seat / exit; FH entry radius up to 3.2 m)
SPAWN_DY = (-2.5, 0.6)   # [D] ground under the spawn / gun height: y - DY[1] .. y - DY[0] (a spawn point lies 0.4-1.3 m over what the man lands on; else 'air')
KIT_R, KIT_DY = 1.1, (-0.5, 1.6)   # [D] the game takes a kit within ~1.1 m (s8t336 kituse); kit height over the ground [U]
GUN_DY = 1.2        # [D] entry point height over the standing ground [U]
BLD_DY = 0.8        # [D] a building-map node this near the terrain = a building's ground floor (nav3d's map)
GROUND_DY = 0.5     # an anchor stands on the ground (not on a roof)
ROOF_M = 6.0        # [D] a span this low over the ground (and over HEAD_M) is a roof: a building-map cell is a building's inside only under a roof
                    #     (FACT [V Foy audit 3]: the Allied base 'bunker' spawn slots and the gun rings hold building-map nodes too - open earthworks, no roof)


def log(s): print(s, flush=True)


def read_nav(path):
    with navio.opened(path) as fh:
        n = struct.unpack("<I", fh.read(4))[0]; m = json.loads(fh.read(n)); w, h = int(m["w"]), int(m["h"]); g = fh.read(w * h)
    wet = np.zeros(w * h, bool)
    for k in ("wet", "water"):
        try:
            b = zlib.decompress(base64.b64decode(m[k]))
            if len(b) == w * h: wet |= np.frombuffer(b, np.uint8) > 0
        except Exception: pass
    return m, g, wet


def static_grid(navf, key, args):
    """the walking grid the bots get before any learning: the file as built + navrules' static evidence (obstacles, geometry walls, deck rims, wire,
    fences) - obstacles.json built in memory when the brain has not written a current one yet (never written here)"""
    m, grid, wet = read_nav(navf); x0, z0, w, h = int(m["x0"]), int(m["z0"]), int(m["w"]), int(m["h"])
    from brainlib import navrules, hazards
    lvl = os.path.join(HERE, "Maps", key); ev = navrules.evidence(lvl)
    for k_ in ("learned", "walk", "jumps", "survey"): ev[k_] = {}
    ev["jfail"] = set(); ev["trap"] = {}
    try: ov = json.load(open(os.path.join(lvl, "obstacles.json"))).get("_ver")
    except (OSError, ValueError): ov = None
    if ov != hazards.OBST_VER:
        try:
            import gamefs
            from brainlib import level as _lv
            ch = gamefs.mod_chain(args["root"], args["mod"]); _lv.CURRENT = {"key": key, "archives": gamefs.level_archives(ch, args["level"]), "chain": ch}
            cells, _per, opened = hazards.build_obstacles(HERE, key, log); ev["obst"], ev["obst_open"] = cells, opened
            log(f"obstacles built in memory: {len(cells)} cells, {len(opened)} room cells (obstacles.json ver {ov} != {hazards.OBST_VER})")
        except Exception as e: log(f"obstacles not built ({e!r}) - the audit uses obstacles.json as it is")
    want = navrules.plan(bytes(grid), x0, z0, w, h, ev)[0]
    E = np.frombuffer(grid, np.uint8).copy()
    for k, v in want.items(): E[k] = v
    sets = {"deckrim": set(), "wire": set()}
    for name in sets:
        for key_ in ev.get(name) or {}:
            try: x, z = (int(v) for v in key_.split(","))
            except ValueError: continue
            if 0 <= x - x0 < w and 0 <= z - z0 < h: sets[name].add((z - z0) * w + x - x0)
    return m, E, wet, sets


def bld_cells(path, T, m):
    """flat 1 m cell indices holding a building-map node near the terrain (a building's ground floor)"""
    x0, z0, w, h = int(m["x0"]), int(m["z0"]), int(m["w"]), int(m["h"])
    try:
        raw = zlib.decompress(open(path, "rb").read())
        if raw[:5] != b"BFNV1": return set()
        n = struct.unpack_from("<ifI", raw, 5)[0]; xyz = np.frombuffer(raw, np.float32, 3 * n, 17).reshape(n, 3)
    except Exception as e: log(f"no building map read ({e!r})"); return set()
    import solidraster
    dy = xyz[:, 1] - solidraster.terrain_y(T, xyz[:, 0], xyz[:, 2]); ok = np.abs(dy) <= BLD_DY
    kx = np.floor(xyz[ok, 0]).astype(np.int64) - x0; kz = np.floor(xyz[ok, 2]).astype(np.int64) - z0; ins = (kx >= 0) & (kx < w) & (kz >= 0) & (kz < h)
    return set(np.unique(kz[ins] * w + kx[ins]).tolist())


def places(init, args):
    """-> [dict(kind, name, x, y, z, R, ...)]: soldier spawns of every game mode, kit spawners, guns (static map guns + stationary gun vehicles)"""
    import conpos
    out = []; seen = set()
    def add(d):
        k_ = (d["kind"], round(d["x"], 1), round(d["z"], 1))
        if k_ in seen: return
        seen.add(k_); out.append(d)
    tpl = {}   # spawner template -> object templates (kits)
    files = []
    for dp, _, fs in os.walk(init):
        for f in fs: files.append((dp, f, f.lower()))
    for dp, f, fl in files:
        if fl != "objectspawntemplates.con": continue
        cur = None
        for l in open(os.path.join(dp, f), encoding="latin1"):
            p = l.split()
            if len(p) >= 3 and p[0].lower() == "objecttemplate.create": cur = p[2].lower(); tpl.setdefault(cur, [])
            elif len(p) >= 3 and p[0].lower() == "objecttemplate.setobjecttemplate" and cur: tpl[cur].append(p[2].lower())
    def is_kit(name):
        ts = tpl.get(name.lower()) or []
        return "kit" in name.lower() or any("kit" in t or re.match(r"^\d[a-z]", t) for t in ts if t != "none")   # [U] FH kit templates '4german_...'
    for dp, f, fl in files:
        if fl not in ("soldierspawns.con", "objectspawns.con"): continue
        mode = os.path.basename(dp); cur = None
        for l in open(os.path.join(dp, f), encoding="latin1"):
            p = l.split()
            if len(p) >= 2 and p[0].lower() == "object.create": cur = p[1]
            elif len(p) >= 2 and p[0].lower() == "object.absoluteposition" and cur:
                v3 = conpos.pos3(p[1]); n_ = cur; cur = None
                if not v3: continue
                if fl == "soldierspawns.con": add(dict(kind="spawn", name=n_, mode=mode, x=v3[0], y=v3[1], z=v3[2]))
                elif is_kit(n_): add(dict(kind="kit", name=n_, mode=mode, x=v3[0], y=v3[1], z=v3[2], R=KIT_R))
    try:   # static map guns (tools/guns.py): the walker presses E within max(1.6, entryRadius - 0.25) of the entry (gunuse.reach)
        gt = json.load(open(args["gtpl"])) if args.get("gtpl") and os.path.exists(args["gtpl"]) else {}
        for gi, gn in enumerate(json.load(open(args["guns"])).get("guns") or []):
            for t_, e in (gn.get("byTeam") or {}).items():
                try: er = float((gt.get(e.get("pco")) or {}).get("entryRadius") or 0.0)
                except (TypeError, ValueError): er = 0.0
                ex, ey, ez = e["entry"]; add(dict(kind="gun", name=f"{gn.get('spawner')}#{gi}", gun=gi, x=ex, y=ey, z=ez, R=max(1.6, er - 0.25), gx=gn["pos"][0], gz=gn["pos"][2]))
                add(dict(kind="gunexit", name=f"{gn.get('spawner')}#{gi}", gun=gi, x=gn["pos"][0], y=gn["pos"][1], z=gn["pos"][2], gx=gn["pos"][0], gz=gn["pos"][2])); break
    except (OSError, ValueError, KeyError, TypeError) as e: log(f"guns.json not read ({e!r})")
    try:   # stationary gun vehicles (gunuse.sync_vehicle_guns: no drive, one seat with weapons): E within max(1.2, 0.7 x the entry radius) of the entry
        vdb = json.load(open(args["vdb"])) if args.get("vdb") and os.path.exists(args["vdb"]) else {}
        vdb = vdb.get("vehicles", vdb) if isinstance(vdb.get("vehicles"), dict) else vdb   # vehicles_<mod>.json: templates under 'vehicles'
        vd = json.load(open(args["veh"])); vlow = {k.lower(): v for k, v in vdb.items() if isinstance(v, dict)}
        for s in (vd.get("vehicle_spawns") or []) + (vd.get("vehicle_spawns_conquest") or []):
            for t_, tn in (s.get("templates") or {}).items():
                d = vlow.get(str(tn).lower())
                if not d or d.get("drive") is not None or len(d.get("seats") or []) != 1 or not d["seats"][0].get("weapons") or str(d.get("vtype")) in ("VTPlane", "VTShip", "VTSub"): continue
                ep = (d.get("entry_pts") or [{}])[0]; lx, ly, lz = (ep.get("pos") or [0.0, 0.0, 0.0])[:3]; r_ = float(ep.get("radius") or 2.0)
                c_, s_ = math.cos(math.radians(s.get("yaw") or 0.0)), math.sin(math.radians(s.get("yaw") or 0.0)); px, py, pz = s["pos"]
                add(dict(kind="gun", name=f"{s.get('spawner')}:{tn}", gun=None, x=px + c_ * lx + s_ * lz, y=py + ly, z=pz - s_ * lx + c_ * lz, R=max(1.2, 0.7 * r_), gx=px, gz=pz))   # [U] offset turn (SUPPLY_ROT)
                add(dict(kind="gunexit", name=f"{s.get('spawner')}:{tn}", gun=None, x=px, y=py, z=pz, gx=px, gz=pz)); break
    except (OSError, ValueError, KeyError, TypeError) as e: log(f"vehicle guns not read ({e!r})")
    return out


class Audit:
    def __init__(self, D, T, m, E, wet, sets, bset):
        self.D, self.T, self.m, self.E, self.wet, self.sets, self.bset = D, T, m, E, wet, sets, bset
        self.x0, self.z0, self.w, self.h = int(m["x0"]), int(m["z0"]), int(m["w"]), int(m["h"])
        from scipy import ndimage
        op = ((E == 0) & ~wet).reshape(self.h, self.w); lab, nl = ndimage.label(op); sz = np.bincount(lab.ravel())
        good = sz >= ANCHOR_MIN; good[0] = False
        for cx, cz, *_ in (m.get("cps") or {}).values():
            k = (int(cz) - self.z0, int(cx) - self.x0)
            if 0 <= k[0] < self.h and 0 <= k[1] < self.w and lab[k]: good[lab[k]] = True
        self.Eanch = good[lab].ravel()   # open walking-map cells of the open map
        self.open = {}; self.jump = {}; self.links = []; self.lkeys = set(); self.res = []

    def window(self, cx, cz, R):
        import solidraster
        from scipy import ndimage
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        n = int(math.ceil(2 * R / FINE)) + 1; i0 = int(math.floor((cx - R) / FINE)); j0 = int(math.floor((cz - R) / FINE))
        A, B = solidraster.window(self.D, i0, j0, n, n)
        X = (i0 + np.arange(n) + 0.5) * FINE; Z = (j0 + np.arange(n) + 0.5) * FINE; XX, ZZ = np.meshgrid(X, Z, indexing="ij")
        g0 = solidraster.terrain_y(self.T, XX, ZZ); g = g0.copy()
        free = np.ones((n, n), bool); top = np.full((n, n), -np.inf); room = np.full((n, n), np.inf)
        for q in range(A.shape[2]):
            a = A[..., q].astype(float); b = B[..., q].astype(float); has = np.isfinite(a)
            below = has & (b < g + 0.05)
            stp = has & ~below & free & (a <= g + STEP_M) & (b <= g + STEP_M)
            g = np.where(stp, np.maximum(g, b), g)
            wall = has & ~below & ~stp & free & (a < g + HEAD_M)
            abv = has & ~below & ~free & ~wall & (a > top)   # a span over an earlier wall: the room above its top
            room = np.where(abv, np.minimum(room, a), room)
            top = np.where(wall, b, top); free &= ~wall
        roof = np.zeros((n, n), bool)
        for q in range(A.shape[2]): roof |= np.isfinite(A[..., q]) & (A[..., q] >= g + HEAD_M) & (A[..., q] <= g + ROOF_M)
        body = ndimage.binary_erosion(free, structure=np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], bool), border_value=1)
        mesh = g > g0 + MESH_G; idx = np.arange(n * n).reshape(n, n); us, vs = [], []
        for sl0, sl1 in (((slice(0, -1), slice(None)), (slice(1, None), slice(None))), ((slice(None), slice(0, -1)), (slice(None), slice(1, None)))):
            lim = np.where(mesh[sl0] | mesh[sl1], STEP_M, SLOPE_STEP)
            ok = body[sl0] & body[sl1] & (np.abs(g[sl1] - g[sl0]) <= lim)
            us.append(idx[sl0][ok]); vs.append(idx[sl1][ok])
        u = np.concatenate(us); v = np.concatenate(vs)
        G = coo_matrix((np.ones(len(u), np.int8), (u, v)), shape=(n * n, n * n)).tocsr()
        nl, lab = connected_components(G, directed=False)
        kx = np.floor(XX).astype(np.int64) - self.x0; kz = np.floor(ZZ).astype(np.int64) - self.z0
        ins = (kx >= 0) & (kx < self.w) & (kz >= 0) & (kz < self.h); K1 = np.where(ins, kz * self.w + kx, -1)
        Kc = np.clip(K1, 0, None)
        anchor = body & ins & self.Eanch[Kc] & (np.abs(g - g0) <= GROUND_DY)
        lab2 = lab.reshape(n, n); al = np.zeros(nl, bool); al[lab2[anchor]] = True
        edge = np.zeros(nl, bool); bd = np.zeros((n, n), bool); bd[0, :] = bd[-1, :] = bd[:, 0] = bd[:, -1] = True; edge[lab2[bd & body]] = True
        return dict(n=n, i0=i0, j0=j0, X=X, Z=Z, g=g, g0=g0, free=free, A=A, B=B, roof=roof, body=body, top=top, room=room, lab=lab2, al=al, edge=edge, K1=K1, anchor=anchor, G=G,
                    cnt=np.bincount(lab2[body], minlength=nl))

    # ---- helpers on one window
    def cell(self, W, x, z):
        i, j = int(math.floor(x / FINE)) - W["i0"], int(math.floor(z / FINE)) - W["j0"]
        return (i, j) if 0 <= i < W["n"] and 0 <= j < W["n"] else None
    def near_cells(self, W, x, z, r):
        c = self.cell(W, x, z)
        if c is None: return []
        k = int(math.ceil(r / FINE)) + 1; out = []
        for i in range(max(0, c[0] - k), min(W["n"], c[0] + k + 1)):
            for j in range(max(0, c[1] - k), min(W["n"], c[1] + k + 1)):
                d = math.hypot(W["X"][i] - x, W["Z"][j] - z)
                if d <= r and W["body"][i, j]: out.append((d, i, j))
        return sorted(out)
    def surface(self, W, x, z, r, ylo, yhi):
        """s8t337 review: a surface a man could stand on (a span top in ylo..yhi with HEAD_M - 0.2 free above, or free ground in the band) within r of (x, z)"""
        c = self.cell(W, x, z)
        if c is None: return False
        k = int(math.ceil(r / FINE)) + 1
        for i in range(max(0, c[0] - k), min(W["n"], c[0] + k + 1)):
            for j in range(max(0, c[1] - k), min(W["n"], c[1] + k + 1)):
                if math.hypot(W["X"][i] - x, W["Z"][j] - z) > r: continue
                if W["free"][i, j] and ylo <= W["g"][i, j] <= yhi: return True
                a_, b_ = W["A"][i, j], W["B"][i, j]
                for q in range(len(a_)):
                    if not math.isfinite(float(a_[q])): break
                    if ylo <= float(b_[q]) <= yhi:
                        nxt = float(a_[q + 1]) if q + 1 < len(a_) and math.isfinite(float(a_[q + 1])) else 1e9
                        if nxt - float(b_[q]) >= HEAD_M - 0.2: return True
        return False
    def bld_near(self, W, x, z, r):
        """a building-map node (near the terrain) in a 1 m cell within r of (x, z)"""
        for ox in range(-int(math.ceil(r)), int(math.ceil(r)) + 1):
            for oz in range(-int(math.ceil(r)), int(math.ceil(r)) + 1):
                kx, kz = int(math.floor(x)) + ox - self.x0, int(math.floor(z)) + oz - self.z0
                if 0 <= kx < self.w and 0 <= kz < self.h and kz * self.w + kx in self.bset: return True
        return False
    def raised(self, W, x, z, y):
        """s8t337 (FACT [V Foy audit 2]: city_4 stands on a 0.37 m plate - above STEP_M, so its cells are 'wall' at ground level): the surface top t the
        man at (x, y, z) stands on (a span top in y - 2.5 .. y + 0.6 with HEAD_M - 0.2 free above), then the nearest body cell within RAISED_SNAP_M whose
        ground is at most 0.3 m above t that a straight walk reaches: every cell on the line is ground room or has a top within 0.3 m of t with room
        above, none a wall in t's body band -> [(d, i, j)] or []"""
        c = self.cell(W, x, z)
        if c is None: return []
        A, B = W["A"][c], W["B"][c]; t = None
        for q in range(len(A)):
            if not math.isfinite(float(A[q])) or not (y - 2.5 <= float(B[q]) <= y + 0.6): continue
            nxt = float(A[q + 1]) if q + 1 < len(A) and math.isfinite(float(A[q + 1])) else 1e9
            if nxt - float(B[q]) >= HEAD_M - 0.2: t = float(B[q])
        if t is None: return []
        def ok(i, j):
            if W["free"][i, j] and W["g"][i, j] <= t + STEP_M: return True
            a_, b_ = W["A"][i, j], W["B"][i, j]; on = False
            for q in range(len(a_)):
                if not math.isfinite(float(a_[q])): break
                lo, hi = float(a_[q]), float(b_[q])
                if hi < t - 0.3: continue
                if abs(hi - t) <= 0.3:
                    nxt = float(a_[q + 1]) if q + 1 < len(a_) and math.isfinite(float(a_[q + 1])) else 1e9
                    on = nxt - hi >= HEAD_M - 0.2
                    continue
                if lo < t + HEAD_M: return False
            return on or (W["free"][i, j] and W["g"][i, j] <= t + STEP_M)
        for d, i, j in self.near_cells(W, x, z, RAISED_SNAP_M):
            if not (t - 2.5 <= W["g"][i, j] <= t + STEP_M): continue
            n_ = max(1, int(d / (FINE / 2))); good = True
            for k in range(1, n_):
                q_ = self.cell(W, x + (float(W["X"][i]) - x) * k / n_, z + (float(W["Z"][j]) - z) * k / n_)
                if q_ is None or not ok(*q_): good = False; break
            if good: return [(d, i, j)]
        return []
    def path_to_anchor(self, W, i, j):
        """body cells from (i, j) to the nearest anchor cell (breadth first on the body graph) -> [(i, j)] or None"""
        from scipy.sparse.csgraph import breadth_first_order
        n = W["n"]; s = i * n + j
        if W["anchor"][i, j]: return [(i, j)]
        order, pred = breadth_first_order(W["G"], s, directed=False, return_predecessors=True)
        hit = order[W["anchor"].ravel()[order]]
        if not len(hit): return None
        k = int(hit[0]); out = []
        while k >= 0 and k != s:
            out.append((k // n, k % n)); k = int(pred[k])
            if len(out) > CORR_MAX: return None
        out.append((i, j)); return out[::-1]
    def check(self, W, cells):
        """1 m cells the walking map shuts along fine cells -> (set of flat 1 m indices to open, None) or (None, reason)"""
        need = set()
        for i, j in cells:
            k = int(W["K1"][i, j])
            if k < 0: return None, "rule:outside the walking map"
            if self.E[k] == 0 and not self.wet[k]: continue
            if self.wet[k]: return None, "rule:deep water"
            if k in self.sets["deckrim"]: return None, "rule:deck rim"
            if k in self.sets["wire"]: return None, "rule:barbed wire"
            if k in self.bset and W["roof"][i, j]: return None, "building"
            need.add(k)
        return need, None
    def crossing(self, W, L, both=False):
        """-> (take-off (i, j), landing (i, j), path cells, wall top over the take-off, wall top over the landing) over the lowest low wall from pocket
        label L to a body cell of the open map, or None. both (a gun / kit: men must get in too - s8t337 review): the wall is jumped from both sides
        (its top within JUMP_H of the take-off ground AND of the landing ground) and the crossing with the lower of the two heights is taken"""
        lab, body, free, g, top, room, n = W["lab"], W["body"], W["free"], W["g"], W["top"], W["room"], W["n"]
        P = np.argwhere(body & (lab == L)); Pset = {(int(a), int(b)) for a, b in P}; best = None
        for si, sj in Pset:
            nb = [(si + 1, sj), (si - 1, sj), (si, sj + 1), (si, sj - 1)]
            if all(q in Pset for q in nb): continue
            gs = g[si, sj]; par = {(si, sj): None}; fr = [(si, sj)]; mt = {(si, sj): gs}
            for dep in range(1, JUMP_SPAN + 1):
                nf = []
                for c in fr:
                    for q in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)):
                        if q in par or not (0 <= q[0] < n and 0 <= q[1] < n) or q in Pset: continue
                        if body[q]:   # a body cell of the open map: the landing (a ledge up / down counts as the wall)
                            t_ = max(mt[c], g[q])
                            if lab[q] != L and W["al"][lab[q]] and t_ - gs <= JUMP_H and (not both or t_ - g[q] <= JUMP_H):
                                par[q] = c; cand = (max(t_ - gs, t_ - g[q]) if both else t_ - gs, dep, (si, sj), q, t_)
                                if best is None or cand[:2] < best[:2]: best = cand
                            continue
                        if free[q]:
                            if g[q] - gs > JUMP_H: continue
                            t_ = max(mt[c], g[q])
                        else:
                            if top[q] - gs > JUMP_H or room[q] - top[q] < JUMP_ROOM: continue
                            t_ = max(mt[c], top[q])
                        par[q] = c; mt[q] = t_; nf.append(q)
                fr = nf
                if not fr: break
            if best is not None and best[2] == (si, sj):
                path = []; c = best[3]
                while c is not None: path.append(c); c = par[c]
                best = best + (path[::-1],)
        if best is None or len(best) < 6: return None
        tg, dep, s, q, tabs, path = best
        return s, q, path, tabs - g[s], tabs - g[q]

    def fix(self, W, kind, name, cells_open, cells_jump):
        for k in cells_open: self.open.setdefault(f"{self.x0 + k % self.w},{self.z0 + k // self.w}", f"{kind} {name}")
        for k in cells_jump: self.jump.setdefault(f"{self.x0 + k % self.w},{self.z0 + k // self.w}", f"{kind} {name}")

    def judge(self, W, p):
        """one place -> (state, detail)"""
        kind = p["kind"]
        if kind in ("spawn", "gunexit"):   # a place a man appears at (spawn, leaving a gun): he must get out
            cs = [c for c in self.near_cells(W, p["x"], p["z"], SNAP_M if kind == "spawn" else EXIT_SNAP_M) if SPAWN_DY[0] <= W["g"][c[1], c[2]] - p["y"] <= SPAWN_DY[1]]
            if not cs: cs = self.raised(W, p["x"], p["z"], p["y"])
            if not cs:
                c_ = self.cell(W, p["x"], p["z"])
                if c_ is not None and p["y"] - float(W["g0"][c_]) > 3.0: return "air", "no ground under it"
                return "shut", "no body room at it"
        else:
            dy = KIT_DY if kind == "kit" else (-GUN_DY, GUN_DY)
            cs = [c for c in self.near_cells(W, p["x"], p["z"], p["R"]) if dy[0] <= p["y"] - W["g"][c[1], c[2]] <= dy[1]]
            if not cs:   # s8t337 review (FACT [V installed maps' guns.json over Heightmap.raw]: FH Omaha 9 of 19 gun entries 1.8-17.4 m up, Mimoyecques 7 of 13,
                # LD_Omaha 7 of 22 - casemate / storey guns gunuse mans): this model knows the ground and low plates only, so 'shut' only where it sees the whole place
                c_ = self.cell(W, p["x"], p["z"]); hi = p["y"] - float(W["g0"][c_]) if c_ is not None else 0.0
                if hi > dy[1] + 0.3: return "raised", f"{hi:.1f} m over the terrain (a floor / deck / platform - the building map's part)"
                if self.surface(W, p["x"], p["z"], p["R"], p["y"] - dy[1], p["y"] - dy[0]): return "raised", "a standing surface within reach over the ground (plate / step / bed)"
                if self.bld_near(W, p["x"], p["z"], p["R"]): return "building", "building-map node within reach"
                return "shut", f"no body room within {p['R']:.2f} m"
        c0 = self.cell(W, p["x"], p["z"]); k0 = int(W["K1"][c0]) if c0 else -1
        if kind in ("spawn", "gunexit") and k0 >= 0 and k0 in self.bset and self.E[k0] and W["roof"][c0]: return "building", "inside a building (nav3d)"
        lab, al = W["lab"], W["al"]
        for d, i, j in cs:
            if W["anchor"][i, j]: return "ok", f"{d:.2f} m"
        conn = [(d, i, j) for d, i, j in cs if al[lab[i, j]]]
        if conn:
            why = None
            for d, i, j in conn[:6]:
                path = self.path_to_anchor(W, i, j)
                if path is None: why = "corridor longer than %d m" % (CORR_MAX * FINE); continue
                need, why = self.check(W, path)
                if need is None: continue
                if not need: return "ok", f"{d:.2f} m, open way {len(path) * FINE:.1f} m"
                self.fix(W, kind, p["name"], need, ()); return "corridor", f"{len(need)} cells opened along {len(path) * FINE:.1f} m"
            return (why.split(":")[0] if why else "shut"), why or "no way"
        d, i, j = cs[0]; L = lab[i, j]
        if W["edge"][L]: return "large", "shut-in area reaches the window edge"
        if W["cnt"][L] > POCKET_MAX: return "large", f"shut-in area {W['cnt'][L] * FINE * FINE:.0f} m2"
        both = kind in ("gun", "kit")   # s8t337 review: men walk in to a gun / kit - the wall must be jumped from outside too
        cr = self.crossing(W, L, both)
        Kp = {int(W["K1"][a, b]) for a, b in np.argwhere(W["body"] & (lab == L))}
        if cr is None:   # (a pocket holding building-map nodes is a room the building map may know the way into: not 'shut')
            if Kp & self.bset: return "building", f"pocket {W['cnt'][L] * FINE * FINE:.1f} m2 with building-map nodes, no low wall"
            return "shut", f"pocket {W['cnt'][L] * FINE * FINE:.1f} m2, no wall low enough to jump" + (" in and out" if both else "")
        s, q, path, tg, tl = cr
        land = self.path_to_anchor(W, q[0], q[1])
        if land is None: return ("building", "landing has no way to the open map (building-map nodes)") if Kp & self.bset else ("shut", "landing has no way to the open map")
        P = [(int(a), int(b)) for a, b in np.argwhere(W["body"] & (lab == L))]
        need_p, why = self.check(W, P)
        need_j, why2 = self.check(W, path)
        need_l, why3 = self.check(W, land)
        if need_p is None or need_j is None or need_l is None:
            w_ = why or why2 or why3; return w_.split(":")[0], w_
        self.fix(W, kind, p["name"], (need_p | need_l) - need_j, need_j)
        X, Z = W["X"], W["Z"]; sx, sz, lx, lz = float(X[s[0]]), float(Z[s[1]]), float(X[q[0]]), float(Z[q[1]]); L_ = math.hypot(lx - sx, lz - sz) or 1.0
        ux, uz = (lx - sx) / L_, (lz - sz) / L_
        self.link([round(sx, 2), round(sz, 2), round(ux, 3), round(uz, 3), f"t{int(sx)},{int(sz)},{int(lx)},{int(lz)}", round(float(tg), 2), round(L_, 2)])
        if tl <= JUMP_H: self.link([round(lx, 2), round(lz, 2), round(-ux, 3), round(-uz, 3), f"t{int(lx)},{int(lz)},{int(sx)},{int(sz)}", round(float(tl), 2), round(L_, 2)])
        return "pocket", f"{W['cnt'][L] * FINE * FINE:.1f} m2, wall {tg:.2f} m (in) / {tl:.2f} m (out), {len(need_p)} + {len(need_j)} jump + {len(need_l)} cells"

    def link(self, r):
        """one jump link per key (a gun and the place its gunner stands on leaving share a pocket and so its crossing)"""
        if r[4] not in self.lkeys: self.lkeys.add(r[4]); self.links.append(r)

    def run(self, P):
        P = sorted(P, key=lambda p: (p["x"], p["z"])); cl = []
        for p in P:
            for c in cl:
                if abs(c[0] - p["x"]) <= CLUSTER_M and abs(c[1] - p["z"]) <= CLUSTER_M: c[2].append(p); break
            else: cl.append([p["x"], p["z"], [p]])
        t0 = time.time()
        for ci, (x, z, ps) in enumerate(cl):
            mx = sum(p["x"] for p in ps) / len(ps); mz = sum(p["z"] for p in ps) / len(ps); sp = max(max(abs(p["x"] - mx), abs(p["z"] - mz)) for p in ps)
            try: W = self.window(mx, mz, WIN_R + sp)
            except MemoryError: log(f"window at ({mx:.0f},{mz:.0f}) too big"); continue
            for p in ps:
                try: st, det = self.judge(W, p)
                except Exception as e: st, det = "error", repr(e)[:120]
                self.res.append((p, st, det))
            if ci % 20 == 19: log(f"  {ci + 1} of {len(cl)} windows ({time.time() - t0:.0f} s)")


def main():
    av = sys.argv[1:]; pos = [a for a in av if not a.startswith("--")]; opt = {}
    i = 0
    while i < len(av):
        if av[i].startswith("--") and i + 1 < len(av): opt[av[i][2:]] = av[i + 1]; i += 2
        else: i += 1
    so, store, hm, navf, bldf, init, outp = pos[:7]; key = opt.get("key") or os.path.basename(os.path.dirname(os.path.abspath(navf)))
    lvl = os.path.join(HERE, "Maps", key)
    args = dict(root=opt.get("root"), mod=opt.get("mod"), level=opt.get("level"), guns=opt.get("guns") or os.path.join(lvl, "guns.json"),
                gtpl=opt.get("gtpl") or os.path.join(lvl, "gun_templates.json"), veh=opt.get("veh") or os.path.join(lvl, "vehicles.json"), vdb=opt.get("vdb"))
    t0 = time.time()
    import worldnav, solidraster
    T = worldnav.Terrain(open(hm, "rb").read())
    D = solidraster.build(so, store, worldnav.WORLD, log, par=True)
    m, E, wet, sets = static_grid(navf, key, args)
    bset = bld_cells(bldf, T, m)
    log(f"walking map {m['w']} x {m['h']} at ({m['x0']},{m['z0']}): open {int((E == 0).sum())}, building ground-floor cells {len(bset)}, deck rim {len(sets['deckrim'])}, wire {len(sets['wire'])} ({time.time() - t0:.0f} s)")
    P = places(init, args)
    log(f"places: {collections.Counter(p['kind'] for p in P)}")
    a = Audit(D, T, m, E, wet, sets, bset); a.run(P)
    st = collections.Counter((p["kind"], s) for p, s, _ in a.res)
    for p, s, det in a.res:
        if s not in ("ok", "air"): log(f"  {p['kind']} {p['name']} ({p['x']:.1f},{p['y']:.1f},{p['z']:.1f}): {s} - {det}")
    for k in a.jump: a.open.pop(k, None)
    out = {"_ver": TRAP_VER, "_source": "tools/trapaudit.py (s8t337): soldier-body reach of spawns / guns / kits from the static collision meshes", "key": key,
           "nav": [int(m["x0"]), int(m["z0"]), int(m["w"]), int(m["h"])],
           "params": dict(step=STEP_M, head=HEAD_M, jump_h=JUMP_H, jump_span=JUMP_SPAN * FINE, win=WIN_R, pocket_max=POCKET_MAX * FINE * FINE),
           "open": a.open, "jump": a.jump, "links": a.links,
           "spawns": [[p["name"], p.get("mode"), round(p["x"], 2), round(p["y"], 2), round(p["z"], 2), s, d] for p, s, d in a.res if p["kind"] == "spawn"],
           "guns": [[p["name"], p.get("gun"), round(p["gx"], 2), round(p["gz"], 2), round(p["x"], 2), round(p["y"], 2), round(p["z"], 2), s, d] for p, s, d in a.res if p["kind"] == "gun"],
           "gunexits": [[p["name"], p.get("gun"), round(p["gx"], 2), round(p["gz"], 2), s, d] for p, s, d in a.res if p["kind"] == "gunexit"],
           "kits": [[p["name"], p.get("mode"), round(p["x"], 2), round(p["y"], 2), round(p["z"], 2), s, d] for p, s, d in a.res if p["kind"] == "kit"],
           "stats": {f"{k[0]} {k[1]}": v for k, v in sorted(st.items())}, "secs": round(time.time() - t0)}
    tmp = outp + ".tmp"; json.dump(out, open(tmp, "w"), indent=0); os.replace(tmp, outp)
    log(f"wrote {outp}: open {len(a.open)} jump {len(a.jump)} links {len(a.links)} | {out['stats']} ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
