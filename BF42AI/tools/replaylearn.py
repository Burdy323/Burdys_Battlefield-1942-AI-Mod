"""v59z64 REPLAY LEARNING (USER 2026-11-11: 'study and learn from all the players you listed' - bfstats.io .ndjson replays, v5 format).

python tools/replaylearn.py <level dir, e.g. Maps/Tobruk> <player names 'A|B|C' or '*'> <replay.ndjson> [more replays]

From the chosen players' play it merges into the level's learned files (the same files and formats humanrec.py writes from the local player,
so the brain uses them the same way):
  human_spots.json  firing spots: each on-foot kill adds the player's weight that match ((kills + 1) / (deaths + 1), 0.3..2.0) to the 4 m cell he
                    stood in (+ the bearing to the victim); an on-foot death there subtracts 1 (humanrec SPOT_* rules)
  human_drive.json  vehicle-map cells the player DROVE (driver seat of a tank / tank destroyer / artillery / half-track / scout car): route cells
                    (segments <= 20 m) cost less for bot vehicles; cells the hull stood in or passed through (straight between 0.5 s samples) open blocked cells
                    (vnav.load_human_drive). FACT [V s8t133 replay d8hmhsud5e]: the Tobruk vehicle map blocked cells the players drove, 6 of 17 vehicle spawns
  replay_routes.json each drive as a route [team, to = control point nearest its end, 4 m points] - vehicles.py adds them to tank_routes
                    (engineers mine the enemy's routes; crew uses enemy routes to the point it guards)
  human_walk.json   v59z67: the 1 m cells EVERY player walked on the ground (terrain height from vnav.bin) - opened on the walking map
  human_jumps.json  v59z67: every player's jumps over cells the walking map blocks and nobody walked (see learn_walk)
A replay already applied (its file name) is skipped. Positions in vehicles: tools/replay_parse.py (seat ids -> vehicle root, heuristic [D])."""
import sys, os, json, math, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import replay_parse as rp
import navio   # s8t501: walking maps, packed or not
from brainlib.vnav import VNav
from brainlib.learnstore import ANON, add_player, scrub_learned, scrub_src   # s8t347 switch anonplayers: no player names stored (learnstore note)
SPOT_CELL, SPOT_W_MIN, SPOT_W_MAX, SPOT_DEATH_W = 4.0, 0.3, 2.0, 1.0      # = humanrec
DRIVE_SEG_M, ROUTE_STEP_M, ROUTE_MIN_M = 20.0, 4.0, 60.0
DRIVE_VT = ("VTLightTank", "VTHeavyTank", "VTTankDestroyer", "VTArtillery", "VTApc", "VTScoutCar")
WALK_DY_LO, WALK_DY_HI, WALK_LEG_M = -0.5, 2.0, 2.0     # body height over the terrain that counts as on the ground (humanrec WALK_DY_M 2.0); longest filled leg
JUMP_MIN_M, JUMP_MAX_M, JUMP_CELL_M = 0.5, 6.0, 2.0     # travel of a jump that counts; take-off cell of a jump link
def nav_grid(lvl):
    """(x0, z0, w, h, grid) of the level's walking file nav_<level>.bin (not nav_bld / _nolinks / _prelearn) or None"""
    import glob, struct
    fs = [f for f in sorted(glob.glob(os.path.join(lvl, "nav_*.bin")))
          if os.path.basename(f).lower() != "nav_bld.bin" and not os.path.basename(f).lower().endswith(("_nolinks.bin", "_prelearn.bin"))]
    if not fs: return None
    with navio.opened(fs[0]) as fh:
        n = struct.unpack("<I", fh.read(4))[0]; m = json.loads(fh.read(n)); g = fh.read(m["w"] * m["h"])
    return m["x0"], m["z0"], m["w"], m["h"], g
def walk_and_jumps(path, vn):
    """10 Hz pass over a replay, every player on foot: -> (set of 1 m cells walked ON THE GROUND, legs between samples filled; list of jumps
    (take-off x, z, landing x, z, pid)). Ground = the body WALK_DY_LO..WALK_DY_HI over the vnav terrain height, lower-body animation not a jump /
    death / swim / ladder state. A jump = the samples in an 'Lb_*Jump*' state; take-off = the last sample before it, landing = the first after."""
    anims = {}; lb = {}; soldier = {}; inveh = set(); walk = set(); jumps = []; cur = {}; prev = {}
    for line in open(path):
        o = json.loads(line); k = o["k"]; t = o.get("t", 0.0); e = o.get("e")
        if k == "anim": anims = {s_[0]: s_[1] for s_ in o["states"]}
        elif k == "st":
            for r in o["o"]: lb[r[0]] = r[1]
        elif e == "control": soldier[o["pid"]] = o["netId"]; inveh.discard(o["pid"]); prev.pop(o["pid"], None); cur.pop(o["pid"], None)
        elif e == "destroyPlayer": soldier.pop(o["pid"], None); inveh.discard(o["pid"]); prev.pop(o["pid"], None); cur.pop(o["pid"], None)
        elif e == "enterVehicle": inveh.add(o["pid"]); prev.pop(o["pid"], None); cur.pop(o["pid"], None)
        elif e == "exitVehicle": inveh.discard(o["pid"]); prev.pop(o["pid"], None)
        elif k == "s":
            upd = {r[0]: (r[1], r[2], r[3]) for r in o["o"]}
            for pid, nid in soldier.items():
                if pid in inveh or nid not in upd: continue
                x, y, z = upd[nid]; a = anims.get(lb.get(nid), "?"); h = vn.height(x, z)
                if h is None: continue
                jmp = "Jump" in a; pv = prev.get(pid); prev[pid] = (t, x, z, jmp)
                if jmp:
                    if pid not in cur: cur[pid] = (pv[1], pv[2]) if pv and t - pv[0] < 0.3 else (x, z)
                    continue
                p0 = cur.pop(pid, None)
                if p0 is not None: jumps.append((p0[0], p0[1], x, z, pid))
                if not (WALK_DY_LO <= y - h <= WALK_DY_HI) or a.startswith(("Lb_Die", "Lb_Swim", "Lb_Float", "Lb_StartSwim", "Lb_EndSwim", "Lb_Climb")): continue
                if pv and not pv[3] and t - pv[0] < 0.3 and math.hypot(x - pv[1], z - pv[2]) < WALK_LEG_M:
                    n = int(math.hypot(x - pv[1], z - pv[2]) / 0.25) + 1
                    for j in range(n + 1): walk.add((int(math.floor(pv[1] + (x - pv[1]) * j / n)), int(math.floor(pv[2] + (z - pv[2]) * j / n))))
                else: walk.add((int(math.floor(x)), int(math.floor(z))))
    if not anims: print(f"  WARNING {os.path.basename(path)}: no animation name table in this replay (recorder without 'anim' rows) - no jumps can be read from it and swim / ladder / death samples are filtered by height only")
    return walk, jumps
def learn_walk(lvl, tag, path, vn):
    """v59z67 (USER 2026-11-11: 'Lets do 1, 2 and 3. For 1, bots can jump so wouldn't this be possible (blocked routes accessed by jumping)?'):
    human_walk.json += the cells every player walked on the ground (not cells the bots learned blocked: learned_blocks.json >= 2 stuck events);
    human_jumps.json += OBSTACLE JUMPS = jumps whose straight line take-off -> landing crosses a cell that is blocked on the walking map and that
    nobody walked: 'links' (take-off JUMP_CELL_M cell + 45 deg direction -> sums of take-off x / z, direction x / z, jumps, players) and 'cells'
    (the blocked cells under those lines -> jumps). The brain opens the cells (navauto / navlearn bake; a cell with >= 2 bot stuck events stays
    blocked) and jumps at a link's take-off point when it runs across it in the link's direction (move.Mover._jump_spot)."""
    jp = os.path.join(lvl, "human_jumps.json"); J = jload(jp)
    if tag in (J.get("replays") or []): print(f"  walk / jumps of {tag}: already applied - skipped"); return
    NG = nav_grid(lvl)
    if NG is None: print("  walk / jumps: no nav_<level>.bin - skipped"); return
    X0, Z0, W, H, G = NG
    def blocked(c): gx, gz = c[0] - X0, c[1] - Z0; return 0 <= gx < W and 0 <= gz < H and bool(G[gz * W + gx])
    walk, jumps = walk_and_jumps(path, vn)
    wp = os.path.join(lvl, "human_walk.json"); WK = jload(wp); wc = WK.setdefault("cells", {})
    WK.setdefault("note", "v59z56 cells a human player walked on the ground: 'x,z' 1 m cell -> rounds; opened on the walking map at the next start")
    lb = {k for k, ev in (jload(os.path.join(lvl, "learned_blocks.json")).get("cells") or {}).items() if ev >= 2}
    known = {tuple(int(q) for q in k.split(",")) for k in wc} | walk; skip = 0; nb = 0
    for c in walk:
        k = f"{c[0]},{c[1]}"
        if k in lb: skip += 1; continue
        wc[k] = wc.get(k, 0) + 1; nb += blocked(c)
    links = J.setdefault("links", {}); jc = J.setdefault("cells", {}); nj = no = 0
    for x0, z0, x1, z1, pid in jumps:
        d = math.hypot(x1 - x0, z1 - z0)
        if not (JUMP_MIN_M <= d <= JUMP_MAX_M): continue
        nj += 1; n = int(d / 0.25) + 1
        cells = {(int(math.floor(x0 + (x1 - x0) * i / n)), int(math.floor(z0 + (z1 - z0) * i / n))) for i in range(n + 1)}
        ob = [c for c in cells if blocked(c) and c not in known]
        if not ob: continue
        no += 1; ux, uz = (x1 - x0) / d, (z1 - z0) / d
        key = f"{int(x0 // JUMP_CELL_M)},{int(z0 // JUMP_CELL_M)},{int(((math.degrees(math.atan2(ux, uz)) + 22.5) % 360.0) // 45.0)}"
        e = links.setdefault(key, [0.0, 0.0, 0.0, 0.0, 0, []])
        e[0] = round(e[0] + x0, 2); e[1] = round(e[1] + z0, 2); e[2] = round(e[2] + ux, 3); e[3] = round(e[3] + uz, 3); e[4] += 1
        pk = f"{tag}:{pid}"
        if pk not in e[5]: e[5].append(pk)
        for c in ob: k = f"{c[0]},{c[1]}"; jc[k] = jc.get(k, 0) + 1
    J["replays"] = sorted(set(J.get("replays") or []) | {tag})
    J["note"] = ("v59z67 obstacle jumps of replay players (tools/replaylearn.py): links 'take-off 2 m cell x,z,dir8' -> [sum x, sum z, sum dir x, sum dir z, "
                 "jumps, players]; cells 'x,z' blocked 1 m cells under those jumps -> jumps (opened unless the bots learned them blocked)")
    jsave(wp, WK); jsave(jp, J)
    print(f"  walk: {len(walk)} ground cells ({nb} blocked on the walking map, {skip} left out: bots learned them blocked) -> {len(wc)} cells in human_walk.json")
    print(f"  jumps: {nj} jumps of {JUMP_MIN_M}-{JUMP_MAX_M} m, {no} over a blocked cell nobody walked -> {len(links)} links "
          f"({sum(1 for v in links.values() if v[4] >= 2)} jumped 2+ times), {len(jc)} cells in human_jumps.json")
ARTY_CELL, ARTY_TGT_CELL, HOLD_CELL, DEATH_CELL = 16.0, 20.0, 2.0, 8.0
HOLD_STILL_MS, HOLD_MIN_S, HOLD_MAX_M = 0.5, 3.0, 100.0
def _cellkey(x, z, c): return f"{int(math.floor(x / c) * c)},{int(math.floor(z / c) * c)}"
def add_spots(SP, R, pids):
    """humanrec format: every on-foot kill adds the player's weight ((K + 1) / (D + 1), 0.3..2) to his 4 m cell (+ bearing), an on-foot death -1"""
    c = SP.setdefault("cells", {}); SP["note"] = "v59z57 human firing spots: '4 m cell' -> [score, kills, deaths, rounds, bearing x sum, bearing z sum]; score = sum of the player's weight per kill - 1 per human death"
    seen = set(); nk = nd = 0
    for p in pids:
        K = [k for k in R["kills"] if k["a"] == p and R["team"].get(k["v"]) != R["team"].get(p)]; D = [d for d in R["deaths"] if d["v"] == p]
        w = max(SPOT_W_MIN, min(SPOT_W_MAX, (len(K) + 1.0) / (len(D) + 1.0)))
        for k in K:
            if not k["pa"] or not k["pv"] or k["pa"][3] != "foot": continue
            cell = _cellkey(k["pa"][0], k["pa"][2], SPOT_CELL)
            e = c.setdefault(cell, [0.0, 0, 0, 0, 0.0, 0.0]); dx, dz = k["pv"][0] - k["pa"][0], k["pv"][2] - k["pa"][2]; L = math.hypot(dx, dz) or 1.0
            e[0] = round(e[0] + w, 2); e[1] += 1; e[4] = round(e[4] + dx / L, 2); e[5] = round(e[5] + dz / L, 2); nk += 1
            if cell not in seen: seen.add(cell); e[3] += 1
        for d in D:
            kk = next((k for k in R["kills"] if k["v"] == p and abs(k["t"] - d["t"]) < 0.05), None)
            if not kk or not kk["pv"] or kk["pv"][3] != "foot": continue
            e = c.setdefault(_cellkey(kk["pv"][0], kk["pv"][2], SPOT_CELL), [0.0, 0, 0, 0, 0.0, 0.0]); e[0] = round(e[0] - SPOT_DEATH_W, 2); e[2] += 1; nd += 1
    return nk, nd
def learn_extras(lvl, here, tag, path, R, SP, RT):
    """v59z69 (USER 2026-11-11 'Lets do 1-6' + 'make sure everything we are building now off of the player replays is built into the mod so future
    map generations already assume these kind of paths, know where to jump'). Per level -> Maps/<level>/replay_learned.json (sections, each
    additive over replays; this replay once): spots_players (who already fed human_spots.json - now EVERY player), arty (battery cells per
    team: shots / players; target cells: artillery kills), hold (2 m cells where a player stood still >= 3 s on foot within 100 m of a flag his
    team held - flags that changed hands in the replay only; per flag position / team: seconds, players), kits (spawn kits per team by role,
    kitsel.role_of_name), deaths (8 m cells, on-foot deaths per team), tactics (players of the capturing team within 50 m at each capture).
    Map-independent sums -> BF42AI/replay_global.json (kits by role, artillery kill ranges, capture groups, jumps) = the defaults of every
    level / mod without replays of its own."""
    lp = os.path.join(lvl, "replay_learned.json"); LR = jload(lp); gp = os.path.join(here, "replay_global.json"); GL = jload(gp)
    N, T = R["names"], R["team"]
    # ---- 1 firing spots: every player not yet applied for this replay (legacy: the chosen players of v59z64 = the names in the routes' sources)
    spd = LR.setdefault("spots_players", {})
    if tag not in spd and tag in (RT.get("replays") or []):
        spd[tag] = sorted({r["src"].split(" ", 2)[2].rsplit(" ", 1)[0] for r in RT.get("routes") or [] if (r.get("src") or "").startswith(f"replay {tag} ")})
        if "player" in spd[tag]: spd[tag] = ["*"]   # s8t347: a scrubbed route no longer says who - take every player of that replay as applied
    had = set(spd.get(tag) or []); new = [] if "*" in had else [p for p, n in N.items() if n not in had and f"p{p}" not in had]   # s8t347: '*' = all applied
    nk, nd = add_spots(SP, R, new); spd[tag] = sorted(had | {(f"p{p}" if ANON else N[p]) for p in new})
    if ANON: scrub_learned(LR); SL = set()   # s8t347: names of earlier replays / rounds -> counts; SL = (spot, player) counted for this replay
    else: SL = set()
    c_ = SP.get("cells") or {}
    print(f"  spots: + {len(new)} players ({len(had)} had been applied): {nk} kills / {nd} deaths on foot -> {len(c_)} cells, {sum(1 for v in c_.values() if v[0] >= 2.0)} trusted (>= 2.0)")
    # v59z109 (USER 2026-11-15 'fight closer'): the distances of the on-foot kills per hand weapon -> weapons.human_close_m. v59z119: kept PER MOD
    # with the stance / movement / burst rows of every shot (tools/replayfire.py -> replay_global.json 'fire' -> <mod>; the name-keyed 'kill_m'
    # list stays as the default of a mod without replays). The mod = the replay's own game mod (or the one given to replayfire with --mod once).
    jsave(gp, GL)
    try:
        import replayfire; replayfire.learn(here, path)
    except Exception as e_: print(f"  fire data: failed {e_!r}")
    GL = jload(gp)
    if tag in (LR.get("replays") or []): jsave(lp, LR); print(f"  artillery / hold / kits / deaths / tactics of {tag}: already applied - skipped"); return
    gnew = tag not in (GL.get("replays") or [])   # the global sums take each replay once, whatever level folder it is applied to
    L = [json.loads(l) for l in open(path)]
    own0 = {o["id"]: o["team"] for o in L if o["k"] == "cp" and o.get("t", 0) == 0 and "team" in o}; ch = sorted(R["cpch"]); cps = R["cps"]
    changed = {c for _, c, _ in ch}
    def owner_at(cid, t):
        o = own0.get(cid)
        for tt, c, tm in ch:
            if tt > t: break
            if c == cid: o = tm
        return o
    # ---- 2 artillery
    vt = veh_types(here, lvl)
    AR = LR.setdefault("arty", {}); bat = AR.setdefault("bat", {}); tgt = AR.setdefault("tgt", {}); ranges = []; nsh = 0
    for t, p, w, pos, d in R["shots"]:
        s_ = _at(R, p, t)
        if s_ is None or vt.get((s_[4] or "").lower()) != "VTArtillery" or T.get(p) not in (1, 2): continue
        e = bat.setdefault(f"{T[p]},{_cellkey(pos[0], pos[2], ARTY_CELL)}", [0, []]); e[0] += 1; nsh += 1
        while len(e) < 5: e.append(0)   # v59z75: + sum x, sum z, shots in the sums -> the battery point is where the guns stood, not the cell centre
        e[2] = round(e[2] + pos[0], 1); e[3] = round(e[3] + pos[2], 1); e[4] += 1
        add_player(e, 1, f"p{p}" if ANON else N[p], SL)   # s8t347
    for k in R["kills"]:
        if not (k["pa"] and k["pv"]) or vt.get((k["pa"][3] or "").lower()) != "VTArtillery" or T.get(k["a"]) not in (1, 2) or T.get(k["v"]) == T.get(k["a"]): continue
        key = f"{T[k['a']]},{_cellkey(k['pv'][0], k['pv'][2], ARTY_TGT_CELL)}"; tgt[key] = tgt.get(key, 0) + 1; ranges.append(round(rp.d2(k["pa"], k["pv"])))
    # ---- 3 hold positions
    HD = LR.setdefault("hold", {}); nh = 0.0
    for p in N:
        tr = R["track"][p]; run = None
        for a, b in zip(tr, tr[1:]):
            dt = b[0] - a[0]
            if dt > 1.2 or a[4] != "foot" or b[4] != "foot" or math.hypot(b[1] - a[1], b[3] - a[3]) / dt > HOLD_STILL_MS: run = None; continue
            if run is None: run = a[0]
            if b[0] - run < HOLD_MIN_S: continue
            cid = min(cps, key=lambda c: math.hypot(cps[c][1][0] - b[1], cps[c][1][2] - b[3]))
            if cid not in changed or math.hypot(cps[cid][1][0] - b[1], cps[cid][1][2] - b[3]) > HOLD_MAX_M or owner_at(cid, b[0]) != T.get(p) or T.get(p) not in (1, 2): continue
            e = HD.setdefault(f"{cps[cid][1][0]:.0f},{cps[cid][1][2]:.0f}|{T[p]}|{_cellkey(b[1], b[3], HOLD_CELL)}", [0.0, 0 if ANON else []]); e[0] = round(e[0] + dt, 1); nh += dt
            add_player(e, 1, f"p{p}" if ANON else N[p], SL)   # s8t347
    # ---- 4 kits (the kit picked up within 1 s of taking control of a new soldier = the spawn kit)
    from brainlib.kitsel import role_of_name
    tm_ = {}; ctrl = {}; KT = LR.setdefault("kits", {}); nkit = 0
    for o in L:
        if o["k"] == "o": tm_[o["id"]] = o["tmpl"]
        e = o.get("e")
        if e == "createObject": tm_.setdefault(o["netId"], o["tmpl"])
        elif e == "control": ctrl[o["pid"]] = o["t"]
        elif e == "pickupKit":
            t0 = ctrl.pop(o["pid"], None); role = role_of_name(tm_.get(o["netId"]) or "")
            if t0 is None or o["t"] - t0 > 1.0 or role is None or T.get(o["pid"]) not in (1, 2): continue
            d_ = KT.setdefault(str(T[o["pid"]]), {}); d_[role] = d_.get(role, 0) + 1; nkit += 1
            if gnew: g_ = GL.setdefault("kits", {}); g_[role] = g_.get(role, 0) + 1
    # ---- 5 deaths on foot
    DT = LR.setdefault("deaths", {}); ndt = 0
    for d in R["deaths"]:
        kk = next((k for k in R["kills"] if k["v"] == d["v"] and abs(k["t"] - d["t"]) < 0.05), None)
        if not kk or not kk["pv"] or kk["pv"][3] != "foot" or T.get(d["v"]) not in (1, 2): continue
        key = f"{T[d['v']]},{_cellkey(kk['pv'][0], kk['pv'][2], DEATH_CELL)}"; DT[key] = DT.get(key, 0) + 1; ndt += 1
    # ---- 6 capture groups
    TC = LR.setdefault("tactics", {}).setdefault("cap_att", {}); own = dict(own0); ncap = 0
    for t, cid, team in ch:
        own[cid] = team
        if team not in (1, 2): continue
        pos = cps[cid][1]; na = 0
        for p in N:
            s_ = _at(R, p, t)
            if s_ and T.get(p) == team and math.hypot(s_[1] - pos[0], s_[3] - pos[2]) < 50.0: na += 1
        TC.setdefault(str(team), []).append(na); ncap += 1
        if gnew: GL.setdefault("cap_att", []).append(na)
    if gnew: GL.setdefault("arty_kill_m", []).extend(ranges)
    LR["replays"] = sorted(set(LR.get("replays") or []) | {tag}); GL["replays"] = sorted(set(GL.get("replays") or []) | {tag})
    LR["note"] = "v59z69 tools/replaylearn.py learn_extras: per-level lessons from replays (see its doc string); the brain reads the sections at start"
    GL["note"] = "v59z69 map-independent sums over all replays (kits by role, artillery kill ranges m, capturing players within 50 m per capture) - defaults for levels without replays"
    jsave(lp, LR); jsave(gp, GL)
    print(f"  artillery: {nsh} shots -> {len(bat)} battery cells, {len(ranges)} kills -> {len(tgt)} target cells (kill range median {sorted(ranges)[len(ranges) // 2] if ranges else 0} m)")
    print(f"  hold: {nh:.0f} s still near own flags -> {len(HD)} cells ({sum(1 for v in HD.values() if v[0] >= 20 or len(v[1]) >= 2)} with >= 20 s or 2+ players)")
    print(f"  kits: {nkit} spawn kits {({t_: dict(sorted(v.items(), key=lambda e: -e[1])) for t_, v in KT.items()})}")
    print(f"  deaths: {ndt} on foot -> {len(DT)} cells; captures: {ncap} (capturing players within 50 m: median " + ", ".join(f"team {t_} {sorted(v)[len(v) // 2]}" for t_, v in sorted(TC.items()) if v) + ")")
def _at(R, p, t, tol=1.5):
    tr = R["track"][p]
    if not tr: return None
    lo, hi = 0, len(tr) - 1
    while lo < hi:
        m = (lo + hi) // 2
        if tr[m][0] < t: lo = m + 1
        else: hi = m
    return tr[lo] if abs(tr[lo][0] - t) < tol else None
def jload(p):
    try: return json.load(open(p))
    except (OSError, ValueError): return {}
def jsave(p, d):
    tmp = p + ".tmp"; json.dump(d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, p)
def veh_types(here, lvl):
    """v59z119 (FACT [V code]: both vehicle-type tables here read vehicles_bf1942.json only - on a level of another mod its own vehicles had no
    type: no artillery cells, no drives): -> {vehicle template (lower case): vtype} from the base game's file with the file of the level's mod
    over it. The level's mod = the '<mod>_' prefix of its Maps folder (brainlib/level.key_of) when a vehicles_<mod>.json exists."""
    vt = {k.lower(): v.get("vtype") for k, v in (jload(os.path.join(here, "vehicles_bf1942.json")).get("vehicles") or {}).items()}
    name = os.path.basename(os.path.normpath(lvl)); mods = sorted((f[9:-5] for f in os.listdir(here) if f.startswith("vehicles_") and f.endswith(".json")), key=len, reverse=True)
    for m in mods:
        if m.lower() != "bf1942" and name.lower().startswith(m.lower() + "_"):
            vt.update({k.lower(): v.get("vtype") for k, v in (jload(os.path.join(here, f"vehicles_{m}.json")).get("vehicles") or {}).items()}); break
    return vt
def main(lvl, who, files):
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    vt = veh_types(here, lvl)
    vn = VNav(os.path.join(lvl, "vnav.bin"))
    sp_p, dr_p, rt_p = (os.path.join(lvl, f) for f in ("human_spots.json", "human_drive.json", "replay_routes.json"))
    SP, DR, RT = jload(sp_p), jload(dr_p), jload(rt_p)
    if DR.get("cell") not in (None, vn.c): DR = {}
    done = set(RT.get("replays") or [])
    for f in files:
        tag = os.path.basename(f)
        learn_walk(lvl, tag, f, vn)   # v59z67: every player's walked ground + obstacle jumps (own 'applied' list in human_jumps.json)
        R = rp.load(f); N = R["names"]; pids = [p for p, n in N.items() if who == ["*"] or n in who]
        learn_extras(lvl, here, tag, f, R, SP, RT)   # v59z69: all players' firing spots, artillery, hold positions, kits, deaths, capture groups
        if tag in done: print(f"{tag}: drives / routes already applied - skipped"); continue
        print(f"{tag}: {len(R['kills'])} kills, players used: {[N[p] for p in pids]}")
        cps = {i: (t, p) for i, (t, p) in R["cps"].items()}
        # 2 drive cells + 3 routes
        dc = DR.setdefault("cells", {}); DR["cell"] = vn.c
        DR["note"] = "v59z57 cells of the vehicle map a human DROVE through: 'x,z' coarse cell centre -> [route rounds, sampled rounds]; route = cheaper for bot vehicles, sampled + blocked = opened"
        routes = RT.setdefault("routes", []); corr, samp = set(), set(); nr = 0
        for p in pids:
            tr = R["track"][p]; drives = []; cur = None
            for s in tr:
                m = s[4]; drv = m != "foot" and vt.get(m.lower()) in DRIVE_VT and rp_driver(R, p, s[0])
                if drv:
                    if cur is None or cur[0] != m: cur = [m, []]; drives.append(cur)
                    cur[1].append(s)
                else: cur = None
            for m, pts in drives:
                prev = None; path = []; dist = 0.0
                for s in pts:
                    k = vn.k(s[1], s[3])
                    if k is not None: samp.add(k)
                    if prev is not None:
                        d = math.hypot(s[1] - prev[1], s[3] - prev[3])
                        if d <= DRIVE_SEG_M:
                            n = int(d / 2.0) + 1
                            for j in range(1, n + 1):
                                kk = vn.k(prev[1] + (s[1] - prev[1]) * j / n, prev[3] + (s[3] - prev[3]) * j / n)
                                if kk is not None: corr.add(kk); samp.add(kk)   # the hull passed here (0.5 s samples, straight between them, <= 20 m): opened like a sampled cell
                            dist += d
                    if not path or math.hypot(s[1] - path[-1][0], s[3] - path[-1][1]) >= ROUTE_STEP_M: path.append((round(s[1], 1), round(s[3], 1)))
                    prev = s
                if dist >= ROUTE_MIN_M and len(path) >= 4:
                    end = path[-1]; to = min(cps.values(), key=lambda cp: math.hypot(cp[1][0] - end[0], cp[1][2] - end[1]))[0]
                    routes.append(dict(team=R["team"][p], to=to, src=f"replay {tag} {'player' if ANON else N[p]} {m}", len_m=round(dist), pts=[list(q) for q in path])); nr += 1   # s8t347
        for k in corr | samp:
            key = vn._key(k); e = dc.get(key, [0, 0]); dc[key] = [e[0] + (1 if k in corr else 0), e[1] + (1 if k in samp else 0)]
        done.add(tag)
        print(f"  drive: {len(corr)} route cells, {len(samp)} sampled cells ({sum(1 for k in samp if vn.grid[k])} of them blocked on the vehicle map) -> {len(dc)} cells in all")
        print(f"  routes: {nr} drives >= {ROUTE_MIN_M:.0f} m -> {len(routes)} routes in all")
    if ANON:   # s8t347: names out of the routes of earlier replays
        for r in RT.get("routes") or []: r["src"] = scrub_src(r.get("src"))
    RT["replays"] = sorted(done); RT["note"] = "v59z64 replay drives of chosen players (tools/replaylearn.py): team, to = point nearest the drive's end, 4 m points; vehicles.py adds them to tank_routes"
    jsave(sp_p, SP); jsave(dr_p, DR); jsave(rt_p, RT)
_DRV = {}
def rp_driver(R, p, t):
    """the player sat in the vehicle ROOT seat (enterVehicle netId == root) at time t = the driver"""
    s = _DRV.setdefault(id(R), {}).get(p)
    if s is None:
        s = []
        for kind, tt, root, nid in R["seat"][p]:
            if kind == "in": s.append((tt, nid == root))
        _DRV[id(R)][p] = s
    cur = None
    for tt, drv in s:
        if tt <= t: cur = drv
        else: break
    return bool(cur)
if __name__ == "__main__":
    if len(sys.argv) < 4: print(__doc__); sys.exit(1)
    main(sys.argv[1], sys.argv[2].split("|"), sys.argv[3:])
