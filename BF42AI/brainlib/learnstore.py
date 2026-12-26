"""v54d (USER 2026-11-02: everything related to bot behaviour must apply automatically at every new round). Values the brain measures every
round and used to throw away at the end, kept in BF42AI/learned_calib.json (map independent - they belong to the vehicle / weapon):
- launch_off: main-gun launch pitch / yaw offsets per weapon (rounds.py LAUNCHOFF, crew.launch_off uses the last 15) - the last 15 are kept,
  so a new round aims with measured offsets from its first shot instead of the default until 3 are measured;
- crew_cal: steer / turret sign calibration per vehicle template and gear (crew._learn_steer VCAL) - the sign is kept, its agreement count
  capped at CAL_KEEP_N so a wrong sign still flips after a few disagreeing samples (crew.CAL_FLIP_N rule)."""
import os, json
KEEP_SHOTS, CAL_KEEP_N = 15, 5   # [D] 5 = crew.CAL_FLIP_N: a wrong carried-over sign flips after > 5 disagreeing samples

# s8t509. FACT [V learned_calib.json, 1.07 MB]: 3,549 of 4,190 launch_off keys were 'gun ... @veh 0x<address>' - a vehicle's memory address, new every round, never found again; 479 were 'gun ... @x,z' without the map, so a gun of another map at the same
# place took them over. RULE: a vehicle key lives for its round only; a place key is stored with its map ('@<map>:x,z'), the other maps' keys are kept aside (ctx.launch_other) and written back. OTHER_N = most place keys kept
OTHER_N = 1500
def split_keys(lo, lvl):
    """stored launch_off -> (this round's, the other maps')"""
    a, b = {}, {}
    for w, v in lo.items():
        n, s, p = w.partition(" @")
        if not s: a[w] = v
        elif p.startswith("veh"): continue
        elif ":" in p:
            m, q = p.rsplit(":", 1)
            if m == lvl: a[f"{n} @{q}"] = v
            else: b[w] = v
    return a, b
def join_keys(lo, other, lvl):
    """-> what is stored"""
    r = {}
    for w, v in lo.items():
        n, s, p = w.partition(" @")
        if s and p.startswith("veh"): continue
        r[f"{n} @{lvl}:{p}" if s and lvl else w] = v
    k = [w for w in other if w not in r]
    for w in k[max(0, len(k) - OTHER_N):]: r[w] = other[w]
    return r
def load(ctx, here, log=print, lvl=None):
    fp = os.path.join(here, "learned_calib.json")
    try: d = json.load(open(fp))
    except (OSError, ValueError): return
    lo = {w: [tuple(x) if isinstance(x, list) else x for x in v][-KEEP_SHOTS:] for w, v in (d.get("launch_off") or {}).items()}
    ctx.__dict__["launch_lvl"] = lvl; lo, ctx.__dict__["launch_other"] = split_keys(lo, lvl)
    ctx.__dict__.setdefault("launch_off", {}).update(lo)
    ctx.__dict__.setdefault("coax_lat", {}).update({w: list(v)[-KEEP_SHOTS:] for w, v in (d.get("coax_lat") or {}).items()})   # v59z123
    cal = ctx.__dict__.setdefault("crew_cal", {})
    for key, c in (d.get("crew_cal") or {}).items():
        name, kind = key.split("|", 1); cal[(name, kind)] = [c[0], min(c[1], CAL_KEEP_N), 0]
    from . import vehicles as _v509
    hh_ = _v509.hhd_load(d.get("turret_hd"))   # s8t509 HULLHDKEEP
    if hh_: log(f"LEARNED start: the driver looks along the turret, the hull's heading comes from the vehicle row: {', '.join(hh_)}")
    log(f"LEARNED start: launch offsets for {len(lo)} weapons, {len(d.get('crew_cal') or {})} steer / turret calibrations from earlier rounds ({fp})")

def save(ctx, here):
    fp = os.path.join(here, "learned_calib.json")
    lo = {w: [list(x) if isinstance(x, tuple) else x for x in v][-KEEP_SHOTS:] for w, v in (ctx.__dict__.get("launch_off") or {}).items() if v}
    lo = join_keys(lo, ctx.__dict__.get("launch_other") or {}, ctx.__dict__.get("launch_lvl"))   # s8t509
    cal = {f"{k[0]}|{k[1]}": [c[0], c[1]] for k, c in (ctx.__dict__.get("crew_cal") or {}).items() if isinstance(k, tuple) and len(k) == 2 and c}
    cl = {w: list(v)[-KEEP_SHOTS:] for w, v in (ctx.__dict__.get("coax_lat") or {}).items() if v}   # v59z123: coax launch-point offsets (crew.coax_lat)
    # s8t339 (brainlib/housekeep.py): written to a .tmp and swapped in - a crash mid-write no longer leaves half a file (the next start read it as empty)
    from . import vehicles as _v509   # s8t509 HULLHDKEEP
    tmp = fp + ".tmp"
    with open(tmp, "w") as f_: json.dump({"note": "v54d brainlib/learnstore.py", "launch_off": lo, "crew_cal": cal, "coax_lat": cl, "turret_hd": _v509.hhd_save()}, f_, indent=0)
    os.replace(tmp, fp)
    return fp, len(lo), len(cal)

# v59z69 (USER 2026-11-11: lessons from player replays, per level and as defaults for every level / mod): Maps/<level>/replay_learned.json and
# BF42AI/replay_global.json are written by tools/replaylearn.py; the brain reads sections at start (missing file / section = {}).
_RL = {}
def replay_learned(lvl, section):
    if lvl not in _RL:
        try: _RL[lvl] = json.load(open(os.path.join(lvl, "replay_learned.json")))
        except (OSError, ValueError): _RL[lvl] = {}
    return _RL[lvl].get(section) or {}
def replay_global(here, key):
    k = ("G", here)
    if k not in _RL:
        try: _RL[k] = json.load(open(os.path.join(here, "replay_global.json")))
        except (OSError, ValueError): _RL[k] = {}
    return _RL[k].get(key) or {}
# s8t347 NO PLAYER NAMES (USER 2026-12-05 'Lets do ... 4, but turn on learning from players' - point 4 of BF42AI_review_of_DISCUSS_WITH_BURD.md).
# FACTS [V this PC, scratchpad t347\findnames.py]: about 220 player names (the user's and other people's from multiplayer replays) were stored in
# replay_learned.json ('hold' / 'arty'.'bat' player lists, 'spots_players'), replay_routes.json ('src'), human_strategy.json ('by'), humans_round.json
# and rounds.jsonl (keys '<name>#<id>'). The only reader of a name was hold.load_human: 2+ DIFFERENT players at a spot. Rule [D]: with anonplayers
# on (default) nothing stores a name - a spot keeps a COUNT of player-rounds (each player once per round / replay; the same person in two rounds
# counts twice, which also means 'used in two rounds'), a live player is 'P<id>' (their slot in the round), a replay player 'p<id>'. Learning from
# players is unchanged and on. Old files lose their names at the next save (scrub_*), tools/scrubnames.py cleans a whole install at once.
try:
    from . import switches as _sw347; ANON = _sw347.flag("anonplayers", True)
except Exception: ANON = True
def nplayers(v):
    """players at a learned spot: an int count (s8t347) or a legacy name list"""
    return int(v) if isinstance(v, (int, float)) else len(v) if isinstance(v, list) else 0
def add_player(e, i, token, seen):
    """s8t347: one player at spot entry e (players in e[i]); seen = set of (entry id, token) already counted in this pass (a round / a replay)"""
    if ANON or not isinstance(e[i], list):
        k = (id(e), token)
        if k in seen: return
        seen.add(k); e[i] = nplayers(e[i]) + 1
    elif token not in e[i]: e[i].append(token)
def scrub_learned(d):
    """s8t347: names out of a replay_learned.json dict (hold / arty bat lists -> counts, spots_players -> '*' = every player of that replay applied) -> n changed"""
    n = 0
    for e in list((d.get("hold") or {}).values()) + list(((d.get("arty") or {}).get("bat") or {}).values()):
        if len(e) > 1 and isinstance(e[1], list): e[1] = len(e[1]); n += 1
    sp = d.get("spots_players") or {}
    for k, v in sp.items():
        if v != ["*"]: sp[k] = ["*"]; n += 1
    return n
def scrub_strategy(d):
    """s8t347: the 'by' (player name) out of human_strategy.json approach routes -> n changed"""
    n = 0
    for L in (d.get("approach") or {}).values():
        for r in L:
            if "by" in r: r.pop("by"); n += 1
    return n
def scrub_src(src):
    """s8t347: 'replay <tag> <player name> <how>' (replay_routes.json) -> 'replay <tag> player <how>'"""
    if not isinstance(src, str) or not src.startswith("replay "): return src
    p = src.split(" ", 2)
    if len(p) < 3: return src
    how = p[2].rsplit(" ", 1)
    return f"replay {p[1]} player {how[1]}" if len(how) == 2 else f"replay {p[1]} player"
def median(a):
    a = sorted(a); return a[len(a) // 2] if a else None
