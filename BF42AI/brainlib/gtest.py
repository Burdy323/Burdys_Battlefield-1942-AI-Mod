"""v36z12 grenade throw test with projectile tracking (user 00:56: build grenade tracking).
Game data (Objects.rfa GrenadeAxis): velocity 25, velocityDependentOnHeat 1, heatAddWhenFire 0.03, fireDelay 0.8, fuse 3 s,
AI range 5-20 m. Facts used: live weapon objects hold their template at +0x4C, template name std::string at tpl+8 (HANDOFF
v56/weapons.py). ASSUMPTION (UNVERIFIED, tested here): a live projectile object also references its template, so a heap scan for
the GrenadeAxisProjectile template address finds NEW references after a throw; the grenade position = a float triple near the
thrower in that object. One brain-team bot near the human throws with Fire held HOLDS s; everything is logged as GTEST lines."""
import math, struct, time
HOLDS = (0.2, 0.6, 1.2, 2.0)
CTL_MS = 300
PNAME = "GrenadeAxisProjectile"

def wrap(a): return (a + 180.0) % 360.0 - 180.0

def run(ctx, items, human, ab, hits, upkeep):
    rows = []
    ctx.on("tplq ", lambda d: rows.append(d))
    held = []
    def pump(sec):
        end = time.time() + sec
        while time.time() < end:
            if held: ctx.send(f"ctl {held[0]} 0 0 {CTL_MS} 0 0")   # v36z13: keep the native AI off the bot between throws (g3: bot moved 26 m)
            ctx.pump(time.time() + 0.03); upkeep(time.time())
    def u32(a):
        b = human._peek(a, 4); return struct.unpack("<I", b)[0] if b and len(b) == 4 else 0
    def tname(t):
        sb = human._peek(t + 8, 0x1C)
        if not sb or len(sb) < 0x1C: return "?"
        n, cap = struct.unpack_from("<II", sb, 0x14)
        if n > 64: return "?"
        txt = sb[4:4 + n] if cap < 16 else (human._peek(struct.unpack_from("<I", sb, 4)[0], n) or b"?")
        return "".join(chr(c) if 32 <= c < 127 else "." for c in txt)
    def scan(start, val):
        r = human._ask("scan", start & ~0xFFF, 0x1000000, f" {val:#x}")
        if not r or ":" not in " ".join(r): return None
        return {int(h, 16) for h in " ".join(r).split(":", 1)[1].split()}
    t_wait = time.time() + 25.0
    while time.time() < t_wait and not (human.pos and any(ab.controlled(i) for i, b in ctx.bots.items() if b["kind"] == 2)): pump(0.5)
    ctx.send(f"tplq {PNAME}"); pump(1.0)
    T = None
    for d in rows:
        if ":" not in d: continue
        for x in d.split(":", 1)[1].split("|")[0].split():
            f = x.split(",")
            if len(f) == 4 and tname(int(f[3], 16)) == PNAME: T = int(f[3], 16); break
        if T: break
    ctx.log(f"GTEST template {PNAME} = {T:#x}" if T else f"GTEST template {PNAME} not found in tplq rows ({len(rows)} replies) - positions will not be tracked")
    if not human.pos: ctx.log("GTEST: human position unknown - abort"); return
    hx, hy, hz = human.pos; best = None
    for i, b in ctx.bots.items():
        if b["kind"] != 2 or not ab.controlled(i): continue
        d = math.hypot(b["x"] - hx, b["z"] - hz)
        if d <= 40 and (best is None or d < best[0]): best = (d, i)
    if not best: ctx.log("GTEST: no brain-team bot within 40 m of the human - abort"); return
    i = best[1]; held.append(i); ctx.log(f"GTEST: bot{i} at {best[0]:.1f} m from the human")
    gi = next((ix for ix, n in items.by_index(i).items() if n and n.startswith("Grenade")), None)
    if gi is None: ctx.log(f"GTEST: bot{i} items {items.by_index(i)} - no grenade - abort"); return
    for k, hold in enumerate(HOLDS):
        b = ctx.bots.get(i)
        if not b: ctx.log("GTEST: bot gone"); return
        hx, hy, hz = human.pos or (hx, hy, hz)
        want = math.degrees(math.atan2(hx - b["x"], hz - b["z"])) + 90.0   # face 90 deg right of the human
        t_end = time.time() + 4.0
        while time.time() < t_end:
            b = ctx.bots.get(i) or b; err = wrap(want - b["hd"])
            ctx.send(f"ctl {i} 0 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS} 0 0")
            items.select(i, gi, time.time()); pump(0.05)
            if abs(err) < 3 and items.current(i) == gi and time.time() > t_end - 2.0: break
        b = ctx.bots.get(i) or b; bx, by, bz = b["x"], b["y"], b["z"]
        sol = int(b["sol"], 16) if b.get("sol") else 0; body = u32(sol + 0x3C) if sol else 0
        wins = [body - 0x400000 + w * 0x1000000 for w in (0, 1, -1)] if body else []
        base = {w: scan(w, T) for w in wins} if T else {}
        ctx.log(f"GTEST throw {k+1}: hold {hold} s | bot{i} ({bx:.1f},{by:.1f},{bz:.1f}) hd {b['hd']:.0f} item {items.current_name(i)} | "
                f"human {math.hypot(bx-hx, bz-hz):.1f} m | template refs before: {[len(v) if v is not None else None for v in base.values()]}")
        t0 = time.time()
        while time.time() - t0 < hold: ctx.send(f"ctl {i} 0 0 {CTL_MS} 1 0"); pump(0.04)
        ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); t_rel = time.time()
        # v36z13: g3 found new refs only once (one scan 0.9 s after release) -> scan every ~0.2 s from release for 2.5 s, track the
        # first new ref whose nearby float triple MOVES (a grenade in flight), sample until it stops changing / disappears
        track = None; seen_new = set()
        while time.time() - t_rel < 2.5 and not track:
            for w, s0 in base.items():
                s1 = scan(w, T)
                if s0 is None or s1 is None: continue
                for a in sorted(s1 - s0 - seen_new)[:4]:
                    seen_new.add(a); blk = human._peek(a - 0x200, 0x400) or b""; cands = []
                    for o in range(0, len(blk) - 11, 4):
                        x, y, z = struct.unpack_from("<3f", blk, o)
                        if all(math.isfinite(v) for v in (x, y, z)) and math.hypot(x - bx, z - bz) < 30 and abs(y - by) < 15: cands.append((a - 0x200 + o, (x, y, z)))
                    d0 = blk; pump(0.1); d1 = human._peek(a - 0x200, 0x400) or b""
                    try:   # v36z14: raw dumps of every new ref (offline analysis: which dwords/floats change)
                        with open("gtest_dump.txt", "a") as f: f.write(f"throw {k+1} ref {a:#x} t {time.time() - t_rel:.2f}\nA {d0.hex()}\nB {d1.hex()}\n")
                    except OSError: pass
                    for addr, p0 in cands[:40]:
                        bb = human._peek(addr, 12)
                        if bb and len(bb) == 12:
                            p1 = struct.unpack("<3f", bb)
                            if math.dist(p0, p1) > 0.05: track = (addr, a, time.time() - t_rel); break
                    if track: break
                if track: break
            pump(0.1)
        ctx.log(f"GTEST throw {k+1}: new refs {[hex(a) for a in sorted(seen_new)[:6]]}, moving position {'%#x (ref %#x) found %.1f s after release' % track if track else 'NOT found'}")
        if not track: pump(3.0); continue
        path = []; still = 0
        while time.time() - t_rel < 6.0:
            bb = human._peek(track[0], 12)
            if not bb or len(bb) < 12: break
            x, y, z = struct.unpack("<3f", bb)
            if not all(math.isfinite(v) for v in (x, y, z)): break
            if path and math.dist(path[-1][1:], (x, y, z)) < 0.01: still += 1
            else: still = 0
            path.append((time.time() - t_rel, x, y, z)); pump(0.05)
        if path:
            far = max(math.hypot(p[1] - bx, p[3] - bz) for p in path); last = path[-1]
            ctx.log(f"GTEST throw {k+1}: hold {hold} s -> {len(path)} samples, max horiz {far:.1f} m, last ({last[1]:.1f},{last[2]:.1f},{last[3]:.1f}) "
                    f"= {math.hypot(last[1]-bx, last[3]-bz):.1f} m from the bot at t {last[0]:.1f} s after release | t:horiz/dy "
                    + " ".join(f"{p[0]:.2f}:{math.hypot(p[1]-bx, p[3]-bz):.1f}/{p[2]-by:+.1f}" for p in path[::3]))
    ctx.send(f"ctl {i} 0 0 0")
