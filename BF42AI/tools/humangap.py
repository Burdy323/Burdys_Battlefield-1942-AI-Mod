"""v59z124 HUMAN-GAP REPORT (USER 2026-11-17, item 4: measure the bots the way the humans are measured and rank where they differ most).
HUMANS: the replays already learned for the mod (replay_global.json 'fire' -> <mod>: per weapon bursts [target m or -1, pose 0/1/2, moving,
rounds] and kill distances, tools/replayfire.py) and physics_<mod>.json (_soldier walk / run, tools/replayphys.py).
BOTS, best source first:
  1. a replay of a bot round (--replay): the SAME measurement (replayfire.shots_of / bursts_of) on the AI players (createPlayer ai 1) -
     like for like;
  2. else the brain log of a round: SHOTDIST (brain fire pulses per distance band, moving share), rangepose picks (stand / crouch / prone),
     CREWFIRE distances, CENSUS vehicle share - proxies, marked as such.
Bands: < 30 / 30-60 / 60+ m (the log's 0-10 + 10-25 / 25-50 / 50+ are mapped onto them: their edges differ by 5-10 m [D]).
Output: a table per measure (human vs bot) and the gaps ranked by size; a gap is a lead for a rule change, not a rule.
usage: python3 tools/humangap.py --mod MOD [--log bf42brain.log] [--replay bot_round.ndjson] [--here BF42AI]"""
import json, math, os, re, sys, gzip, collections, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
BANDS = ((0, 30), (30, 60), (60, 1e9))

def band(d):
    for i, (a, b) in enumerate(BANDS):
        if a <= d < b: return i
    return None

def profile_bursts(B):
    """bursts {weapon: [[d, pose, moving, rounds]]} -> measures"""
    rows = [b for a in B.values() for b in a if b[0] is not None and b[0] >= 0]
    if not rows: return {}
    P = {}
    n = [sum(1 for b in rows if band(b[0]) == i) for i in range(3)]
    for i in range(3): P[f"fire share {BANDS[i][0]}-{int(min(BANDS[i][1], 999))} m"] = n[i] / len(rows)
    for i in range(3):
        c = [b for b in rows if band(b[0]) == i]
        if len(c) >= 5:
            P[f"moving share {BANDS[i][0]}-{int(min(BANDS[i][1], 999))} m"] = sum(1 for b in c if b[2]) / len(c)
            P[f"prone share {BANDS[i][0]}-{int(min(BANDS[i][1], 999))} m"] = sum(1 for b in c if b[1] == 2) / len(c)
            P[f"crouch share {BANDS[i][0]}-{int(min(BANDS[i][1], 999))} m"] = sum(1 for b in c if b[1] == 1) / len(c)
            P[f"burst rounds median {BANDS[i][0]}-{int(min(BANDS[i][1], 999))} m"] = statistics.median(b[3] for b in c)
    P["fire distance median m"] = statistics.median(b[0] for b in rows)
    P["prone share (all bands)"] = sum(1 for b in rows if b[1] == 2) / len(rows); P["crouch share (all bands)"] = sum(1 for b in rows if b[1] == 1) / len(rows)
    return P

def human_profile(here, mod):
    try: F = (json.load(open(os.path.join(here, "replay_global.json"))).get("fire") or {}).get(mod) or {}
    except (OSError, ValueError): F = {}
    B = {w: e.get("bursts") or [] for w, e in (F.get("weapons") or {}).items()}
    P = profile_bursts(B)
    km = [k for e in (F.get("weapons") or {}).values() for k in e.get("kill_m") or []]
    if km: P["kill distance median m"] = statistics.median(km)
    try: S = (json.load(open(os.path.join(here, f"physics_{mod}.json"))).get("pooled") or {}).get("_soldier") or {}
    except (OSError, ValueError): S = {}
    if S.get("run_v"): P["foot speed p95 m/s"] = S["run_v"]
    return P, len(F.get("replays") or {})

def human_pids(log):
    """the human player ids the brain found (HUMAN ... player object ... id N), from a brain log"""
    out = set()
    try:
        op = gzip.open if log.endswith(".gz") else open
        with op(log, "rt", errors="replace") as f:
            for line in f:
                m = re.search(r"HUMAN found via \S+ \S+ player object \S+ id (\d+)", line)
                if m: out.add(int(m.group(1)))
    except OSError: pass
    return out

def replay_profiles(path, humans=None):
    """-> (bot profile, human-in-this-replay profile, note). AI = createPlayer ai 1 when the replay has player events, else every player
    who is not one of the human ids (the brain log's HUMAN id) [D]"""
    import replay_parse as rp, replayfire as rf
    R = rp.load(path); ai = set(); hu = set(humans or ())
    for line in open(path):
        if '"createPlayer"' in line:
            o = json.loads(line); (ai if o.get("ai") else hu).add(o["pid"])
    if not ai: ai = {p for p, t in R["team"].items() if t in (1, 2) and p not in hu}
    S, _ = rf.shots_of(path, R); SB = [s for s in S if s["pid"] in ai]; SH = [s for s in S if s["pid"] in hu]
    PB = profile_bursts(rf.bursts_of(SB)); PH = profile_bursts(rf.bursts_of(SH))
    for P_, who in ((PB, ai), (PH, hu)):
        km = [round(rp.d2(k["pa"], k["pv"])) for k in R["kills"] if k["a"] in who and k["pa"] and k["pv"] and k["pa"][3] == "foot"]
        if km: P_["kill distance median m"] = statistics.median(km)
    # vehicles: driver speeds by class (player rows: seat no 1 = driver [V replay_20261117: drivers of every vehicle template sit in seat 1])
    vs = vehicle_speeds(path, ai, hu)
    for tpl, (b, h) in vs.items():
        if len(b) >= 30: PB[f"drive speed p75 {tpl} m/s"] = sorted(b)[int(len(b) * 0.75)]
        if len(h) >= 30: PH[f"drive speed p75 {tpl} m/s"] = sorted(h)[int(len(h) * 0.75)]
    return PB, PH, f"replay {os.path.basename(path)} ({len(ai)} AI players, {len(SB)} rounds on foot; human ids {sorted(hu)}: {len(SH)} rounds)"

def vehicle_speeds(path, ai, hu):
    tm = {}; drv = {}; pos = {}; out = collections.defaultdict(lambda: ([], []))
    for line in open(path):
        o = json.loads(line); k = o["k"]; t = o.get("t", 0.0)
        if k == "o": tm[o["id"]] = o["tmpl"]
        elif k == "p":
            for r in o["p"]:   # [V replay_20261117]: the DRIVER controls the vehicle root (seat obj == root obj, a vehicle template); seat k = root + k
                if r[2] == r[3] and not tm.get(r[2], "Soldier").endswith("Soldier"): drv[r[3]] = r[0]
                else:
                    for v_, p_ in list(drv.items()):
                        if p_ == r[0]: drv.pop(v_)
        elif k == "s":
            for r in o["o"]:
                if r[0] in drv:
                    p0 = pos.get(r[0]); pos[r[0]] = (t, r[1], r[3])
                    if p0 and 0.05 < t - p0[0] <= 0.6:
                        v = math.hypot(r[1] - p0[1], r[3] - p0[2]) / (t - p0[0])
                        if 1.0 < v < 150.0: out[tm.get(r[0], "?")][0 if drv[r[0]] in ai else 1].append(round(v, 1))
    return out

def bot_profile_log(path):
    op = gzip.open if path.endswith(".gz") else open
    shot = None; rp_ = {}; crew = []; cen = []
    with op(path, "rt", errors="replace") as f:
        for line in f:
            if " SHOTDIST " in line: shot = line
            elif " FIRECNT " in line: rp_ = dict((k, float(v)) for k, v in re.findall(r"(rangepose_pick_\w+)=(\d+)", line))
            elif " CREWFIRE " in line:
                m = re.search(r" d (\d+) m", line)
                if m: crew.append(int(m.group(1)))
            elif " CENSUS " in line:
                m = re.search(r"ashore (\d+), vehicle (\d+)", line)
                if m: cen.append((int(m.group(1)), int(m.group(2))))
    P = {}
    if shot:
        rows = re.findall(r"(\d+)(?:-(\d+))?\+?: rounds \d+ pulses (\d+) meanYawErr [\d.]+ moving (\d+)", shot)
        agg = [[0, 0] for _ in BANDS]
        for lo, hi, pu, mv in rows:
            i = 0 if int(lo) < 25 else 1 if int(lo) < 50 else 2   # 0-10 / 10-25 -> < 30, 25-50 -> 30-60, 50+ -> 60+ [D mapping]
            agg[i][0] += int(pu); agg[i][1] += int(mv)
        tot = sum(a[0] for a in agg)
        for i in range(3):
            if tot: P[f"fire share {BANDS[i][0]}-{int(min(BANDS[i][1], 999))} m"] = agg[i][0] / tot
            if agg[i][0] >= 5: P[f"moving share {BANDS[i][0]}-{int(min(BANDS[i][1], 999))} m"] = agg[i][1] / agg[i][0]
    pk = sum(rp_.values())
    if pk:
        P["prone share (all bands)"] = rp_.get("rangepose_pick_prone", 0) / pk   # proxy: the brain's pose picks
        P["crouch share (all bands)"] = rp_.get("rangepose_pick_crouch", 0) / pk
    if crew: P["tank main-gun distance median m"] = statistics.median(crew)
    if cen: P["vehicle share of living bots"] = statistics.mean(v / max(1, a + v) for a, v in cen)
    return P, f"brain log {os.path.basename(path)} (proxies: fire pulses, pose picks)"

def gaps(H, B):
    out = []
    for k in sorted(set(H) | set(B)):
        h, b = H.get(k), B.get(k)
        if h is None or b is None: continue
        if "share" in k: g = abs(b - h); txt = f"{100 * h:5.0f} % | {100 * b:5.0f} %"
        else: g = abs(b - h) / max(abs(h), 1e-6); txt = f"{h:7.1f} | {b:7.1f}"
        out.append((g, k, txt, b - h))
    return sorted(out, reverse=True)

def main():
    a = sys.argv
    here = a[a.index("--here") + 1] if "--here" in a else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    mod = a[a.index("--mod") + 1] if "--mod" in a else "bf1942"
    H, nrep = human_profile(here, mod); log_ = a[a.index("--log") + 1] if "--log" in a else os.path.join(here, "bf42brain.log")
    if "--replay" in a:
        B, HR, src = replay_profiles(a[a.index("--replay") + 1], human_pids(log_))
        if HR:   # the human in the SAME round, measured the same way - the closest comparison
            print(f"HUMAN-GAP (same round) {src}")
            print(f"  {'measure':42s} {'you':>8s} | {'bots':>7s}   gap")
            for g, k, txt, d in gaps(HR, B): print(f"  {k:42s} {txt}   {'bots MORE' if d > 0 else 'bots LESS'}")
            if not H: return
    else: B, src = bot_profile_log(log_)
    print(f"HUMAN-GAP mod {mod}: humans from {nrep} replay(s); bots from {src}")
    if not H: print("  no human data for this mod (tools/replayfire.py <replay> first)"); return
    print(f"  {'measure':42s} {'human':>8s} | {'bot':>7s}   gap")
    for g, k, txt, d in gaps(H, B): print(f"  {k:42s} {txt}   {'bots MORE' if d > 0 else 'bots LESS'}")
    only_h = [k for k in H if k not in B]; only_b = [k for k in B if k not in H]
    if only_h: print("  human only: " + ", ".join(f"{k} {H[k]:.2f}" for k in only_h))
    if only_b: print("  bot only:   " + ", ".join(f"{k} {B[k]:.2f}" for k in only_b))

if __name__ == "__main__": main()
