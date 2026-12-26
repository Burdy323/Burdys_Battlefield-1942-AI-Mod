"""s8t426 ROADGEN - map build step (MAPGEN 36, switch roads): finds the level's roads in its ground textures -> Maps/<level>/roads.json, which the
vehicle planner reads (brainlib/vnav.py ROADS: ground off the road costs more per metre, smoothing keeps to the road).
USER 2026-12-11: 'Can you make the bots learn where roads are? This is pretty important and would help a lot with vehicle navigation.'
FACTS [V all 28 levels of this PC read, scratchpad t426]: a level has no road layer - Materialmap.raw is no guide (Hastings: material 5 on one road
only, not aligned) - but every level's roads are painted into Textures/Tx<col>x<row>.dds (DXT1, 1024 px = 256 m each, row 0 = low z, picture rows run
up in z); Terrain.con texOffsetX / texOffsetY (in tiles, modulo the world: Tobruk -10 = 6) place the tiles in the world (Iwo, Wake, Omaha 2, Midway 6).
METHOD [D], every step on PX_M cells:
 1 colour -> brightness, red-green, yellow-blue (logarithms, so a dark level equals a bright one), each in units of the level's own graininess;
 2 'ribbon' score: a strip of one of WIDTHS m, LEN_M long, in NA directions, is as different from the ground on BOTH sides (SIDE_M wide, GAP_M off)
   as the weaker side says; an uneven strip counts less. A road scores high, a field border / wood edge (one side only) does not;
 3 score / its median over the level's land = how much it stands out here; lines = the ridges above LO that hold enough cells above HI (hysteresis),
   not the edge strip of a stronger line, not under water, not steep, not a tangle (jungle / crater texture: too much line in a 80 m window);
 4 rows [x, z, width, heading, line] every PX_M along the line; open = the vehicle map lets a hull drive there. Runways are left out.
Usage: roadgen.py <BF42AI folder> <game root> <mod> <level> <key> <out json> [picture.png]"""
import json, math, os, re, struct, sys, time, zlib
TILE_M, PX_M = 256.0, 2.0
WIDTHS = (5.0, 8.0, 12.0, 18.0, 26.0); NA = 16; LEN_M, GAP_M, SIDE_M = 36.0, 2.0, 6.0
UNEVEN_K = 0.35
HI, LO = 3.6, 2.1            # times the land's median score
HI2, LO2 = 4.0, 2.4          # the second pass (learn)
MINLEN_M, PIECE_M, HI_SHARE = 100.0, 30.0, 0.3
TWIN_M, TWIN_F = 16.0, 0.8   # a line within this of a stronger one of the same direction is its edge strip
DENS_WIN_M, DENS_MAX_M = 80.0, 260.0
SLOPE_MAX, WATER_M = 32.0, 0.2
RUNWAY_PAD_M = 6.0; SHORE_M = 7.0
SEED_W_M, SEED_MIN_M, SEED_EASE, ROUNDS = 14.0, 300.0, 0.75, 2   # learn: from lines this narrow, this many m of them (else easier limits), passes
STRIP_W_M, STRIP_STRAIGHT = 18.0, 0.97   # a line this wide and this straight over MINLEN_M is an airstrip (levels whose runways.json is not made yet)

def dds_rgb(d):
    """DXT1 / 3 / 5 top level -> (h, w, 3) ints"""
    import numpy as np
    h, w = struct.unpack_from("<II", d, 12); _, cc = struct.unpack_from("<I4s", d, 80)
    if cc not in (b"DXT1", b"DXT3", b"DXT5"): raise ValueError(f"texture format {cc}")
    bs = 8 if cc == b"DXT1" else 16; n = (w // 4) * (h // 4); a = np.frombuffer(d, np.uint8, n * bs, 128).reshape(n, bs)[:, bs - 8:]
    c0 = a[:, 0].astype(np.int32) | a[:, 1].astype(np.int32) << 8; c1 = a[:, 2].astype(np.int32) | a[:, 3].astype(np.int32) << 8
    rgb = lambda c: np.stack([(c >> 11) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31], 1)
    p0, p1 = rgb(c0), rgb(c1); g = (c0 > c1)[:, None] | (bs == 16)
    pal = np.stack([p0, p1, np.where(g, (2 * p0 + p1) // 3, (p0 + p1) // 2), np.where(g, (p0 + 2 * p1) // 3, 0)], 1)
    bits = a[:, 4:8]; ix = np.stack([(bits[:, r] >> (2 * q)) & 3 for r in range(4) for q in range(4)], 1)
    return pal[np.arange(n)[:, None], ix].reshape(h // 4, w // 4, 4, 4, 3).transpose(0, 2, 1, 3, 4).reshape(h, w, 3)

def read_level(root, mod, level):
    """-> dict(img (rows up in z, PX_M cells), miss, x0, z0, Z heights per cell, wl) or None (no ground textures)"""
    import numpy as np, gamefs
    from scipy import ndimage as ndi
    e = gamefs.read_entries(gamefs.level_archives(gamefs.mod_chain(root, mod), level), want=lambda n: bool(re.search(r"/tx\d+x\d+\.dds$", n)) or n.endswith("/heightmap.raw") or n.endswith("init/terrain.con"))
    p = {"worldsize": 2048.0, "yscale": 1.0, "waterlevel": -1e9, "texoffsetx": 0.0, "texoffsety": 0.0}; raw = None; tl = {}
    for k, (_, d) in e.items():
        if k.endswith("terrain.con"):
            for l in d.decode("latin1").splitlines():
                q = l.split()
                if len(q) > 1 and q[0].lower().startswith("geometrytemplate.") and q[0].lower()[17:] in p: p[q[0].lower()[17:]] = float(q[1])
        elif k.endswith(".raw"): raw = d
        else: m = re.search(r"tx(\d+)x(\d+)\.dds$", k); tl[(int(m[1]), int(m[2]))] = d
    if not tl or raw is None: return None
    ws = p["worldsize"]; nt = max(1, int(round(ws / TILE_M))); ox, oz = int(p["texoffsetx"]) % nt, int(p["texoffsety"]) % nt; S = int(TILE_M / PX_M)
    P = {}; bad = 0
    for (i, j), d in tl.items():
        a, b = i + ox, j + oz
        if a >= nt or b >= nt: continue
        try: t = dds_rgb(d)
        except Exception: bad += 1; continue
        q = t.shape[0] // S
        if q < 1 or t.shape[0] != t.shape[1]: bad += 1; continue
        P[(a, b)] = t[:q * S, :q * S].reshape(S, q, S, q, 3).mean((1, 3))
    if not P: return None
    a0, a1, b0, b1 = min(k[0] for k in P), max(k[0] for k in P) + 1, min(k[1] for k in P), max(k[1] for k in P) + 1
    img = np.zeros(((b1 - b0) * S, (a1 - a0) * S, 3), np.float32); miss = np.ones(img.shape[:2], bool)
    for (a, b), t in P.items(): r, c = (b - b0) * S, (a - a0) * S; img[r:r + S, c:c + S] = t; miss[r:r + S, c:c + S] = False
    n = int(round((len(raw) // 2) ** 0.5)); H = np.frombuffer(raw, "<u2", n * n).reshape(n, n).astype(np.float32) * p["yscale"] / 256.0; x0, z0 = a0 * TILE_M, b0 * TILE_M
    u = (x0 + (np.arange(img.shape[1]) + 0.5) * PX_M) * n / ws - 0.5; v = (z0 + (np.arange(img.shape[0]) + 0.5) * PX_M) * n / ws - 0.5
    zz, xx = np.meshgrid(v, u, indexing="ij")
    return dict(img=img, miss=miss, x0=x0, z0=z0, Z=ndi.map_coordinates(H, [zz, xx], order=1, mode="nearest"), wl=p["waterlevel"], world=ws, tiles=len(P), bad=bad, off=(ox, oz))

def relief(Z, wl):
    """what the painted light and the slope colours follow: the ground's slope and direction, its bends on two scales, its height"""
    import numpy as np
    from scipy import ndimage as ndi
    X = []
    for r in (3, 7):
        z = ndi.uniform_filter(Z, r); gz, gx = np.gradient(z, PX_M); sl = np.hypot(gz, gx); lap = np.clip(ndi.uniform_filter(z, 2 * r + 1) - z, -2, 2); q = 1.0 / np.sqrt(1.0 + sl * sl); nx, nz = gx * q, gz * q
        X += [nx, nz, nx * nx, nz * nz, nx * nz, q, np.minimum(sl, 1.5), np.minimum(sl, 1.5) ** 2, np.minimum(sl, 1.5) ** 3, np.abs(nx), np.abs(nz), lap, np.abs(lap), np.maximum(0, lap) ** 2]
    h = np.clip(Z - max(wl, float(Z.min())), -20, 200) / 50.0
    return np.stack(X + [h, h * h, np.exp(-np.clip(h * 50.0, 0, 60) / 4.0), np.ones(Z.shape)], 2).astype(np.float32)

def features(lv):
    """(brightness, red-green, yellow-blue) without what the relief explains, in units of the level's graininess"""
    import numpy as np
    from scipy import ndimage as ndi
    img, miss = lv["img"], lv["miss"]; a = np.log(img + 6.0); R, G, B = a[..., 0], a[..., 1], a[..., 2]; F = np.stack([(R + G + B) / 3.0, R - G, (R + G) * 0.5 - B], 2); ok = ~miss
    land = ok & (lv["Z"] > lv["wl"] + WATER_M)
    if land.sum() > 20000:
        X = relief(lv["Z"], lv["wl"]); A = X[land][::3]; Y = F[land][::3]; w = np.ones(len(A), np.float32)
        for _ in range(3):   # least squares, cells far off (roads, roofs) count less each time
            W = A * w[:, None]; c = np.linalg.solve((W.T @ A).astype(np.float64) + np.eye(A.shape[1]) * 1e-2 * len(A) / 1e3, (W.T @ Y).astype(np.float64)); r = np.abs(Y - A @ c).max(1); w = (1.0 / (1.0 + (r / (2.0 * np.median(r) + 1e-6)) ** 2)).astype(np.float32)
        F = F - (X @ c).astype(np.float32); F += (F[land].mean(0) * 0)
    for k in range(3):
        f = F[..., k]; d = (f - ndi.uniform_filter(f, 5))[ok]; sd = 1.4826 * float(np.median(np.abs(d - np.median(d)))) + 1e-3
        F[..., k] = f / max(sd, (0.02, 0.006, 0.006)[k]); F[..., k][miss] = np.median(F[..., k][ok])
    F[..., 0] *= 0.6   # brightness alone may be a painted shadow
    return F

def ribbon(F):
    """-> (score, index of the width, index of the direction); the strip of direction b runs along (z, x) = (-sin, cos)(pi b / NA)"""
    import numpy as np
    from scipy import ndimage as ndi
    h, w = F.shape[:2]; n = int(math.ceil(math.hypot(h, w))); best = np.zeros((h, w), np.float32); bw = np.zeros((h, w), np.int8); bt = np.zeros((h, w), np.int8)
    n = max(h, w) if h == w else n   # square maps: their corners rotate out - land there is never driven
    c = np.array([(n - 1) / 2.0] * 2); ci = np.array([(h - 1) / 2.0, (w - 1) / 2.0]); L = max(3, int(LEN_M / PX_M)); sk = max(1, int(round(SIDE_M / PX_M)))
    def one(b):
        th = math.pi * b / NA; M = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
        R = np.stack([ndi.affine_transform(F[..., k], M, ci - M @ c, output_shape=(n, n), order=1, mode="nearest") for k in range(F.shape[2])], 2)
        A = ndi.uniform_filter1d(R, L, axis=1, mode="nearest"); A2 = ndi.uniform_filter1d(R * R, L, axis=1, mode="nearest"); S = ndi.uniform_filter1d(A, sk, axis=0, mode="nearest"); sc = sw = None
        for wi, wd in enumerate(WIDTHS):
            k = max(1, int(round(wd / PX_M))); C = ndi.uniform_filter1d(A, k, axis=0, mode="nearest"); d = int(round((wd / 2.0 + GAP_M) / PX_M + sk / 2.0))
            dl, dr = C - np.roll(S, d, 0), C - np.roll(S, -d, 0); u = dl + dr; u /= np.sqrt((u * u).sum(2))[..., None] + 1e-6
            s = np.minimum((dl * u).sum(2), (dr * u).sum(2)) / (1.0 + UNEVEN_K * np.sqrt(np.maximum(0.0, ndi.uniform_filter1d(A2, k, axis=0, mode="nearest") - C * C).sum(2)))
            if sc is None: sc = s; sw = np.zeros(s.shape, np.int8)
            else: q = s > sc; sc = np.where(q, s, sc); sw[q] = wi
        off = c - M.T @ ci; return (ndi.affine_transform(sc, M.T, off, output_shape=(h, w), order=1, mode="constant"), ndi.affine_transform(sw, M.T, off, output_shape=(h, w), order=0, mode="constant"))
    import concurrent.futures as cf
    try:
        import workers
        nt = min(6, workers.count(NA))
    except ImportError: nt = 1
    with cf.ThreadPoolExecutor(max(1, nt)) as ex:   # s8t441: several directions at once (scipy works outside Python's lock), joined in their order - the same result
        for a0 in range(0, NA, 2 * max(1, nt)):   # (not all results in memory)
            for b, (v, w_) in zip(range(a0, NA), ex.map(one, range(a0, min(NA, a0 + 2 * max(1, nt))))): q = v > best; best[q] = v[q]; bw[q] = w_[q]; bt[q] = b
    return best, bw, bt

def learn(lv, F, seeds, w, drop=None):
    """second pass: one channel that tells the level's road surface (the sure lines of the first pass) from its other land - Fisher's discriminant over
    the relief-free colours, the colours as painted and the local graininess (a road is smooth)"""
    import numpy as np
    from scipy import ndimage as ndi
    a = np.log(lv["img"] + 6.0); raw = np.stack([a.mean(2), a[..., 0] - a[..., 1], (a[..., 0] + a[..., 1]) * 0.5 - a[..., 2]], 2); g = F[..., 0]; m = ndi.uniform_filter(g, 5)
    X = np.concatenate([F, raw, np.sqrt(np.maximum(0, ndi.uniform_filter(g * g, 5) - m * m))[..., None]], 2)
    land = ~lv["miss"] & (lv["Z"] > lv["wl"] + WATER_M); d = ndi.distance_transform_edt(~seeds) * PX_M; hw = np.array(WIDTHS)[w] / 2.0
    ix = ndi.distance_transform_edt(~seeds, return_distances=False, return_indices=True); hw = hw[ix[0], ix[1]]; R = land & (d <= np.maximum(1.0, hw - 1.0)); N = land & (d > 20.0) & (d < 200.0)
    if drop is not None: R &= ~drop; N &= ~drop
    if R.sum() < 60 or N.sum() < 1000: return None
    A, B = X[R].astype(np.float64), X[N][::7].astype(np.float64); Sw = np.cov(A.T) + np.cov(B.T); Sw += np.eye(len(Sw)) * np.trace(Sw) / len(Sw) * 1e-3; v = np.linalg.solve(Sw, A.mean(0) - B.mean(0))
    y = (X @ v).astype(np.float32); lo, hi = y[N].mean(), y[R].mean(); y = np.clip((y - lo) / max(1e-6, hi - lo), -1.0, 1.6); sep = (hi - lo) / math.sqrt(y[N].var() * (hi - lo) ** 2 + 1e-9)
    y[lv["miss"]] = 0.0; sd = 1.4826 * float(np.median(np.abs((y - ndi.uniform_filter(y, 5))[land]))) + 1e-3
    return (y / sd)[..., None], round(float(sep), 2)

def lines(lv, s, t, drop=None, HI=HI, LO=LO):
    """-> (mask of the road lines, their labels, score / median)"""
    import numpy as np
    from scipy import ndimage as ndi
    px = PX_M; miss = lv["miss"]; land = ~miss & (lv["Z"] > lv["wl"] + WATER_M); s = s / max(1e-3, float(np.median(s[land])) if land.any() else 1.0)
    s[ndi.binary_dilation(miss, iterations=int(24 / px))] = 0; e = int(20 / px); s[:e] = 0; s[-e:] = 0; s[:, :e] = 0; s[:, -e:] = 0
    gz, gx = np.gradient(ndi.uniform_filter(lv["Z"], 3), px); ok = land & (np.hypot(gz, gx) <= math.tan(math.radians(SLOPE_MAX)))
    sea = ~miss & ~land
    if sea.any(): ok &= ndi.distance_transform_edt(~sea) * px > SHORE_M   # the beach strip between the green and the water is no road
    if drop is not None: ok &= ~drop
    nz = [math.cos(math.pi * b / NA) for b in range(NA)]; nx = [math.sin(math.pi * b / NA) for b in range(NA)]; keep = np.zeros(s.shape, bool); r = int(TWIN_M / px); near_r = int(6 / px)
    for b in range(NA):
        m = (t == b) & (s > LO) & ok
        if not m.any(): continue
        q = np.where(np.isin(t, [(b - 1) % NA, b, (b + 1) % NA]), s, 0); near = np.zeros(s.shape, np.float32); far = np.zeros(s.shape, np.float32)
        for k in range(-r, r + 1):
            dz, dx = int(round(k * nz[b])), int(round(k * nx[b]))
            if dz == 0 and dx == 0: continue
            if abs(k) <= near_r: near = np.maximum(near, np.roll(np.roll(s, dz, 0), dx, 1))
            if abs(k) * px >= 5: far = np.maximum(far, np.roll(np.roll(q, dz, 0), dx, 1))
        keep |= m & (s >= near - 1e-6) & (s >= far * TWIN_F)
    W = int(DENS_WIN_M / px); dens = ndi.uniform_filter(keep.astype(np.float32), W) * W * W * px; keep &= dens <= DENS_MAX_M
    st = np.ones((3, 3)); lab, n = ndi.label(ndi.binary_dilation(keep, st), st); lab[~keep] = 0
    if not n: return keep, lab, s
    ix = np.arange(1, n + 1); ln = ndi.sum(keep, lab, ix) * px; hi = ndi.sum(keep & (s > HI), lab, ix) * px
    ext = np.array([math.hypot(q[0].stop - q[0].start, q[1].stop - q[1].start) * px if q else 0.0 for q in ndi.find_objects(lab)])
    good = ix[(ln >= MINLEN_M) & (hi >= HI_SHARE * ln) & (ext >= 0.7 * MINLEN_M)]; keep = np.isin(lab, good); lab[~keep] = 0
    return keep, lab, s

def open_cells(here, key, lv):
    """share of open 1 m vehicle-map cells per PX_M cell, or None (no vnav.bin)"""
    import numpy as np
    f = os.path.join(here, "Maps", key, "vnav.bin")
    if not os.path.exists(f): return None
    from brainlib import vnav as vnm
    vn = vnm.VNav(f); F = 1 - np.unpackbits(np.frombuffer(bytes(vn.fine), np.uint8), bitorder="little")[:vn.fw * vn.fh].reshape(vn.fh, vn.fw); h, w = lv["miss"].shape; q = int(PX_M)
    O = np.zeros((h * q, w * q), np.float32); dx, dz = int(vn.x0 - lv["x0"]), int(vn.z0 - lv["z0"]); a0, a1, b0, b1 = max(0, dx), min(w * q, dx + vn.fw), max(0, dz), min(h * q, dz + vn.fh)
    if a1 > a0 and b1 > b0: O[b0:b1, a0:a1] = F[b0 - dz:b1 - dz, a0 - dx:a1 - dx]
    return O.reshape(h, q, w, q).mean((1, 3))

def runway_mask(here, key, lv):
    """cells of the level's runways (runways.json rows with both ends and a width) - no vehicle road"""
    import numpy as np
    try: R = json.load(open(os.path.join(here, "Maps", key, "runways.json")))
    except (OSError, ValueError): return None
    rows = R.get("runways") if isinstance(R, dict) else R; m = np.zeros(lv["miss"].shape, bool); h, w = m.shape
    xx, zz = np.meshgrid(lv["x0"] + (np.arange(w) + 0.5) * PX_M, lv["z0"] + (np.arange(h) + 0.5) * PX_M)
    for r in rows or []:
        try:
            a, b, wd = (float(r["x0"]), float(r["z0"])), (float(r["x1"]), float(r["z1"])), float(r.get("width") or 20.0); dx, dz = b[0] - a[0], b[1] - a[1]; L = math.hypot(dx, dz)
            if L < 20: continue
            u = ((xx - a[0]) * dx + (zz - a[1]) * dz) / L; v = np.abs(-(xx - a[0]) * dz + (zz - a[1]) * dx) / L; m |= (u > -RUNWAY_PAD_M) & (u < L + RUNWAY_PAD_M) & (v < float(wd) / 2.0 + RUNWAY_PAD_M)
        except (KeyError, TypeError, ValueError, IndexError): continue
    return m if m.any() else None

def png(f, img):
    h, w = img.shape[:2]; raw = b"".join(b"\0" + img[j].tobytes() for j in range(h)); ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    open(f, "wb").write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 6)) + ch(b"IEND", b""))

def picture(lv, O, al, g):
    import numpy as np
    from scipy import ndimage as ndi
    a = lv["img"] * 0.75 + 25
    if O is not None: on = O >= 0.5; a[~on] = a[~on] * 0.45 + np.array([0, 0, 40])
    a = a.clip(0, 255).astype(np.uint8); a[ndi.binary_dilation(al & ~g)] = (210, 80, 0); a[ndi.binary_dilation(g)] = (0, 255, 120); return a[::-1].copy()

def main(here, root, mod, level, key, outp, pic=None, cache=None):
    sys.path[:0] = [here, os.path.join(here, "tools")]; t0 = time.time(); import numpy as np
    from scipy import ndimage as ndi
    lv = read_level(root, mod, level)
    if lv is None: json.dump(dict(v=1, level=key, skipped="no ground textures in the level's archives", rows=[]), open(outp, "w")); print(f"roadgen {key}: no ground textures - no roads"); return 0
    drop = runway_mask(here, key, lv); F = features(lv); sep = None
    if cache and os.path.exists(cache): z = np.load(cache); s, w, t = z["s"], z["w"], z["t"]
    else:
        s, w, t = ribbon(F)
        if cache: np.savez_compressed(cache, s=s, w=w, t=t)
    def parts(m, w_):   # the lines of a mask without airstrips, and the narrow ones to learn from
        lb, n = ndi.label(ndi.binary_dilation(m, np.ones((3, 3))), np.ones((3, 3))); lb[~m] = 0; keep = np.zeros(n + 1, bool); seed = np.zeros(n + 1, bool); wd = np.array(WIDTHS)[w_]
        for i, q in enumerate(ndi.find_objects(lb), 1):
            if q is None: continue
            c = lb[q] == i; mw = float(np.median(wd[q][c])); zz, xx = np.nonzero(c); ln = len(zz) * PX_M
            strip = mw >= STRIP_W_M and ln >= MINLEN_M and math.sqrt(max(0.0, 1.0 - np.linalg.eigvalsh(np.cov(np.stack([zz, xx]).astype(float)))[0] / max(1e-6, np.linalg.eigvalsh(np.cov(np.stack([zz, xx]).astype(float)))[1]) * 12.0)) > STRIP_STRAIGHT
            keep[i] = not strip; seed[i] = not strip and mw <= SEED_W_M
        return keep[lb] & m, seed[lb] & m
    al, seeds = parts(lines(lv, s, t, drop)[0], w)
    if seeds.sum() * PX_M < SEED_MIN_M: seeds = parts(lines(lv, s, t, drop, HI * SEED_EASE, LO * SEED_EASE)[0], w)[1]
    for _ in range(ROUNDS):   # the sure lines stay, each pass adds what has their surface
        q = learn(lv, F, seeds, w, drop)
        if q is None: break
        s2, w2, t2 = ribbon(q[0]); sep = q[1]; m2, _s = parts(lines(lv, s2, t2, drop, HI2, LO2)[0], w2); new = m2 & (ndi.distance_transform_edt(~al) * PX_M > 8.0) if al.any() else m2
        w = np.where(new, w2, w); t = np.where(new, t2, t); al = al | new; seeds = parts(al, w)[1]
    lab, _ = ndi.label(ndi.binary_dilation(al, np.ones((3, 3))), np.ones((3, 3))); lab[~al] = 0
    O = open_cells(here, key, lv); g = al; st = np.ones((3, 3))
    if O is not None:
        g = al & (ndi.maximum_filter(O, 3) >= 0.5); lb, n = ndi.label(ndi.binary_dilation(g, st), st); lb[~g] = 0
        if n: ix = np.arange(1, n + 1); g = np.isin(lb, ix[ndi.sum(g, lb, ix) * PX_M >= PIECE_M])
    zz, xx = np.nonzero(g); rows = [[round(lv["x0"] + (b + 0.5) * PX_M, 1), round(lv["z0"] + (a + 0.5) * PX_M, 1), WIDTHS[int(w[a, b])], round(math.degrees(math.atan2(math.cos(math.pi * t[a, b] / NA), -math.sin(math.pi * t[a, b] / NA))) % 180.0, 1), int(lab[a, b])] for a, b in zip(zz.tolist(), xx.tolist())]
    rep = dict(v=1, level=key, px=PX_M, tiles=lv["tiles"], bad_tiles=lv["bad"], tex_offset=lv["off"], surface_sep=sep, found_m=int(al.sum() * PX_M), drivable_m=int(g.sum() * PX_M), checked=O is not None, rows=rows)
    json.dump(rep, open(outp, "w"), separators=(",", ":"))
    print(f"roadgen {key}: {rep['drivable_m']} m of road on ground vehicles can drive ({rep['found_m']} m found in {lv['tiles']} ground textures{', ' + str(lv['bad']) + ' unreadable' if lv['bad'] else ''}), {len(set(r[4] for r in rows))} lines, surface contrast {sep}, {time.time() - t0:.0f} s")
    if pic: png(pic, picture(lv, O, al, g))
    return rep

if __name__ == "__main__":
    if len(sys.argv) < 7: print(__doc__); sys.exit(2)
    main(*sys.argv[1:8])
