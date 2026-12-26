"""s8t470 TURNLEARN, the player's half (brainlib/turnlearn.py has the rules): the turns a human flew in a replay -> BF42AI/turn_human.json.

usage: python tools/turnlearn.py <replay.ndjson> <mod> [--local] [--wait s]
  --local  only the local player (id 255; a local game) - the brain starts it so at every round end, on that round's replay
  (without it every player in the replay counts: a server replay of human players only)
  --wait   seconds to wait first (the game may still be writing the file)
Per mod / plane template / speed band / |bank| band: samples n, mean turn rate (deg/s, the flight path's), mean climb rate (m/s) - the same bands as
the bot table (turnlearn.bkey). Samples every 0.5 s while the player is the pilot, the plane at least AIR_M over the lowest point of that flight
(its ground roll / landing; the replay has no ground height) and faster than turnlearn.MIN_SPD, bank steady (STEADY_DEG), turning the bank's way.
A replay already studied (its file name in 'seen') is skipped."""
import json, math, os, sys, time, collections
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tools")); sys.path.insert(0, HERE)
import replay_parse as RP
from brainlib import turnlearn as TL
AIR_M = 20.0
PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber", "VTTransport")


def vtypes(mod):
    vt = {}
    for f in sorted(os.listdir(HERE), key=lambda f: (f.lower() != f"vehicles_{mod}.json", f)):   # the mod's own file first
        if f.startswith("vehicles") and f.endswith(".json"):
            try: D = json.load(open(os.path.join(HERE, f)))
            except (OSError, ValueError): continue
            for n, v in ((D.get("vehicles") or {}) if isinstance(D, dict) else {}).items():
                if isinstance(v, dict) and v.get("vtype") and not ((v.get("phys") or {}).get("heli")): vt.setdefault(n.lower(), v["vtype"])
    return vt


def bank_of(q):
    qx, qy, qz, qw = q
    up = (2 * (qx * qy - qw * qz), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz + qw * qx)); fw = (2 * (qx * qz + qw * qy), 2 * (qy * qz - qw * qx), 1 - 2 * (qx * qx + qy * qy))
    rx, rz = fw[2], -fw[0]; n = math.hypot(rx, rz) or 1.0
    return math.degrees(math.atan2((up[0] * rx + up[2] * rz) / n, up[1]))


def study(path, mod, local=True):
    R = RP.load(path); tm = {k: str(v).lower() for k, v in R["tmpl"].items()}; VT = vtypes(mod)
    planes = {k for k, v in tm.items() if VT.get(v) in PLANE_VT}
    who = {255} if local else set(R["team"])
    if local and 255 not in R["team"]: return {}, "no local player (id 255) in this replay"
    occ = []   # (from, to, root, pid) - the player as the pilot of a plane
    for pid, ev in R["seat"].items():
        if pid not in who: continue
        cur = None
        for e in ev:
            if cur: occ.append((cur[0], e[1], cur[1], pid)); cur = None
            if e[0] == "in" and e[2] in planes and (e[3] == e[2] or e[3] is None): cur = (e[1], e[2])
        if cur: occ.append((cur[0], R["end"], cur[1], pid))
    if not occ: return {}, "the player flew no plane"
    roots = {o[2] for o in occ}; hist = collections.defaultdict(list)
    for l in open(path):
        o = json.loads(l)
        if o["k"] == "s":
            t = o.get("t", 0.0)
            for r in o["o"]:
                if r[0] in roots and len(r) >= 8: hist[r[0]].append((t,) + tuple(r[1:8]))
    T = {}; n_all = 0
    for a, b, rt, pid in occ:
        H = [h for h in hist.get(rt, ()) if a <= h[0] <= b]
        if len(H) < 20: continue
        ylo = min(h[2] for h in H); prev = None; tpl = tm[rt]
        for j, c in enumerate(H):
            if prev is not None and c[0] - prev[0] < TL.STEP_S: continue
            x0, x1 = H[max(0, j - 2)], H[min(len(H) - 1, j + 2)]; dt = x1[0] - x0[0]
            if dt <= 0.05: continue
            vx, vy, vz = (x1[1] - x0[1]) / dt, (x1[2] - x0[2]) / dt, (x1[3] - x0[3]) / dt; v = math.hypot(vx, vz)
            trk = math.degrees(math.atan2(vx, vz)); bk = bank_of(c[4:8]); cur = (c[0], trk, bk)
            if prev is not None and c[0] - prev[0] <= 1.5 and c[2] - ylo >= AIR_M and v >= TL.MIN_SPD and abs(bk) < 100.0 and abs(bk - prev[2]) <= TL.STEADY_DEG:
                rate = TL.wrapd(trk - prev[1]) / (c[0] - prev[0]); bm = 0.5 * (bk + prev[2])
                if not (abs(bm) >= 10.0 and rate * bm < 0.0): TL.add(T, tpl, v, bm, abs(rate), vy); n_all += 1
            prev = cur
    return T, f"{len(occ)} flights, {n_all} samples"


def main():
    a = sys.argv[1:]
    if len(a) < 2: print(__doc__); return
    path, mod = a[0], a[1].lower(); local = "--local" in a
    if "--wait" in a: time.sleep(float(a[a.index("--wait") + 1]))
    out = os.path.join(HERE, TL.FILE_HUM); allm = {}
    try:
        if os.path.exists(out): allm = json.load(open(out))
    except (OSError, ValueError): allm = {}
    sec = allm.get(mod) or {}; seen = sec.get("seen") or []; hum = sec.get("hum") or {}
    if os.path.basename(path) in seen: print(time.strftime("%H:%M:%S"), "turnlearn:", os.path.basename(path), "already studied"); return
    T, why = study(path, mod, local)
    for tpl, cells in T.items():   # merge: sample-weighted means
        tb = hum.setdefault(tpl, {})
        for k, c in cells.items():
            o = tb.get(k)
            if o is None: tb[k] = c; continue
            n = o[0] + c[0]; tb[k] = [min(n, TL.N_CAP), round((o[1] * o[0] + c[1] * c[0]) / n, 2), round((o[2] * o[0] + c[2] * c[0]) / n, 2)]
    seen = (seen + [os.path.basename(path)])[-200:]
    TL.merge_file(out, mod, {"hum": hum, "seen": seen})
    print(time.strftime("%H:%M:%S"), "turnlearn:", os.path.basename(path), mod, why, "->", out)
    for tpl in sorted(T): print("  ", tpl, sorted((k, c) for k, c in T[tpl].items() if c[0] >= 2))


if __name__ == "__main__": main()
