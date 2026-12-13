"""v59z119 HOW HUMANS FIRE EACH WEAPON, FROM A REPLAY (USER 2026-11-16: 'Use it to learn how human players use Forgotten Hope weapons, for every
FH map: kill distances per weapon, stance at the first shot, share fired on the move, burst lengths'). Map independent - no level folder needed.

python tools/replayfire.py <replay.ndjson> [more replays] [--mod <weapon data mod, e.g. FH>] [--dry]

Per hand weapon it adds to BF42AI/replay_global.json 'fire' -> <mod> -> 'weapons' -> <weapon template>:
  kill_m   distances (m) of the kills made ON FOOT with it against an enemy (tools/replay_parse positions)
  bursts   one row per burst [target distance m or -1, pose 0 stand / 1 crouch / 2 prone, moving 0 / 1, rounds]; a burst = the shots of one
           player with one weapon no more than BURST_GAP_S apart; pose and moving are those of its FIRST shot; target = the nearest enemy to
           the aim line within TARGET_DEG (the median over the burst's shots), -1 when there is none
  fired / hit   the server's round statistics (rounds fired / rounds that hit), all players
Only weapon names found in weapons_<mod>.json are stored (the brain joins on the template name); the others are listed in the report.
WHICH MOD: the replay names its game mod (serverInfo 'mod'). It is stored under the weapon data mod of the same name (weapons_<mod>.json,
case ignored), else under the mod given with --mod - that choice is kept in 'fire' -> '_alias' and used for later replays of the same game mod.
A replay already applied (its file name) is skipped. The brain reads the result in brainlib/weapons.py (human_close_m, human_pose).

FACTS this rests on [V replay nnnzjz8myz, 1211 shots by soldiers on foot]:
- an 'f' row is ONE round (rows per weapon = the server's 'fired' counts within a few rounds: Thompson 266 / 267, M1Garand 50 / 50, K98Sniper 34 / 34);
- its 'p' is the fire origin; origin height minus the soldier's position height falls in three tight groups -0.7 / +0.1 / +0.6..0.7 m = the
  game's own camera heights prone / crouch / stand (fight.POSE_EYE -0.70 / 0.12 / 0.65; lower-body animation ids are disjoint between the groups);
- a soldier's 's' row is sent only when he MOVES (not when he only turns): 'moving' is measurable, a turn of a standing shooter is NOT;
- this recorder version ('plus' 2.0) writes no animation name table: stance cannot come from the 'st' rows (tools/replay_parse gives None)."""
import sys, os, json, math, bisect, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import replay_parse as rp
POSE_EYE = (0.65, 0.12, -0.70)     # = brainlib/fight.py POSE_EYE (game data: CommonSoldierData setPoseCameraPos) stand / crouch / prone
BURST_GAP_S, TARGET_DEG, MOVE_MPS, MOVE_WIN_S = 0.35, 12.0, 0.5, 0.35   # [D] 12 deg / 0.5 m/s = the Tobruk analysis of v59z67 / fight.STILL_MPS
KEEP_KILLS, KEEP_BURSTS = 400, 600
BANDS = (0.0, 15.0, 30.0, 60.0, 120.0)   # report only - the brain bands the stored rows itself (weapons.HUMAN_POSE_BANDS)

def pose_of(dy):
    """fire origin height over the soldier's position -> 0 stand / 1 crouch / 2 prone (nearest camera height)"""
    return min(range(3), key=lambda k: abs(dy - POSE_EYE[k]))

def data_mod(here, game_mod, want, alias):
    """-> the weapon data mod (the <mod> of an existing weapons_<mod>.json) this replay's weapons belong to, or None"""
    have = {f[8:-5].lower(): f[8:-5] for f in os.listdir(here) if f.startswith("weapons_") and f.endswith(".json")}
    for c in (want, alias.get((game_mod or "").lower()), game_mod):
        if c and c.lower() in have: return have[c.lower()]
    return None

def shots_of(path, R):
    """one pass: every round fired by a soldier on foot -> dict(t, pid, w, pose, moving, tgt = distance to the enemy nearest the aim line or None)"""
    tm, team, soldier, seated, dead, lastpos = {}, {}, {}, set(), set(), {}
    hist = collections.defaultdict(lambda: collections.deque(maxlen=8)); out = []; edge = 0
    tr_t = {p: [s[0] for s in tr] for p, tr in R["track"].items()}
    for line in open(path):
        o = json.loads(line); k = o["k"]; t = o.get("t", 0.0); e = o.get("e")
        if k == "roster":
            for r in o["p"]: team[r[0]] = r[1]
        elif e in ("createPlayer", "setTeam"): team[o["pid"]] = o["team"]
        elif k == "o": tm[o["id"]] = o["tmpl"]
        elif e == "createObject": tm.setdefault(o["netId"], o["tmpl"])
        elif k == "s":
            for r in o["o"]:
                lastpos[r[0]] = (r[1], r[2], r[3])
                if tm.get(r[0], "").endswith(rp.SOLDIER_SFX): hist[r[0]].append((t, r[1], r[3]))
        elif e == "control": soldier[o["pid"]] = o["netId"]; seated.discard(o["pid"]); dead.discard(o["pid"])
        elif e == "destroyPlayer": soldier.pop(o["pid"], None); seated.discard(o["pid"])
        elif e == "enterVehicle": seated.add(o["pid"])
        elif e == "exitVehicle": seated.discard(o["pid"])
        elif e == "score" and o["kind"] == 5: dead.add(o["pid"])
        elif k == "p":   # v59z124: player rows (recorders without player events) - [pid, team, seat obj, root obj, seat no, ?]
            for r in o["p"]:
                team[r[0]] = r[1]
                if r[2] == r[3] and tm.get(r[2], "Soldier").endswith(rp.SOLDIER_SFX):   # on foot (a driver controls the vehicle root: seat == root too)
                    if soldier.get(r[0]) != r[2]: dead.discard(r[0])
                    soldier[r[0]] = r[2]; seated.discard(r[0])
                else: seated.add(r[0])
        elif k == "d":   # a destroyed soldier object = its player is dead until he controls a new one
            for q, sn in list(soldier.items()):
                if sn == o.get("id"): dead.add(q)
        elif k == "f":
            i, pid = o["id"], o["pid"]
            if not tm.get(i, "").endswith(rp.SOLDIER_SFX) or pid in seated or i not in lastpos or team.get(pid) not in (1, 2): continue
            dy = o["p"][1] - lastpos[i][1]
            if min(abs(dy - h) for h in POSE_EYE) > 0.2: edge += 1
            h = [x for x in hist[i] if t - x[0] <= MOVE_WIN_S]
            mv = len(h) >= 2 and h[-1][0] > h[0][0] and math.hypot(h[-1][1] - h[0][1], h[-1][2] - h[0][2]) / (h[-1][0] - h[0][0]) > MOVE_MPS
            d = o["d"]; n = math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]) or 1.0; best = None
            for q, sn in soldier.items():
                if team.get(q) == team.get(pid) or team.get(q) not in (1, 2) or q in dead: continue
                if q in seated:   # a seated enemy: the vehicle's position from the parser's track (0.5 s samples; the soldier row is stale)
                    j = bisect.bisect_right(tr_t.get(q, ()), t) - 1
                    if j < 0 or t - tr_t[q][j] > 1.5: continue
                    s_ = R["track"][q][j]; ep = (s_[1], s_[2], s_[3])
                else:
                    ep = lastpos.get(sn)
                    if ep is None: continue
                v = (ep[0] - o["p"][0], ep[1] - o["p"][1], ep[2] - o["p"][2]); r = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
                if r < 0.5: continue
                a = math.degrees(math.acos(max(-1.0, min(1.0, (v[0] * d[0] + v[1] * d[1] + v[2] * d[2]) / (r * n)))))
                if a <= TARGET_DEG and (best is None or a < best[0]): best = (a, r)
            out.append(dict(t=t, pid=pid, w=o["w"], pose=pose_of(dy), mv=bool(mv), tgt=best[1] if best else None))
    return out, edge

def bursts_of(shots):
    """-> {weapon: [[target m or -1, pose, moving, rounds], ...]}"""
    by = collections.defaultdict(list); out = collections.defaultdict(list)
    for s in shots: by[(s["pid"], s["w"])].append(s)
    for (pid, w), a in by.items():
        a.sort(key=lambda s: s["t"]); cur = [a[0]]
        for s in a[1:] + [None]:
            if s is not None and s["t"] - cur[-1]["t"] <= BURST_GAP_S: cur.append(s); continue
            td = sorted(x["tgt"] for x in cur if x["tgt"] is not None)
            out[w].append([round(td[len(td) // 2]) if td else -1, cur[0]["pose"], int(cur[0]["mv"]), len(cur)])
            if s is not None: cur = [s]
    return out

def round_stats(path):
    fired, hit = collections.Counter(), collections.Counter()
    for line in open(path):
        if '"roundStats"' not in line: continue
        o = json.loads(line)
        if o.get("stat") in ("fired", "hit"):
            for r in o["rows"]: (fired if o["stat"] == "fired" else hit)[r["tmpl"]] += r["n"]
    return fired, hit

def game_mod_of(path):
    for n, line in enumerate(open(path)):
        if '"serverInfo"' in line: return json.loads(line).get("mod")
        if n > 50: break
    return None

def _band(d):
    for k in range(len(BANDS) - 1, -1, -1):
        if d >= BANDS[k]: return k

def report(mod, W, db, log=print):
    """the stored data of one mod as a table (and the pooled firearms the brain falls back to)"""
    def pc(a, f): return f"{100 * sum(1 for x in a if f(x)) // len(a):3d}" if a else "  -"
    def q(a, p): a = sorted(a); return a[min(len(a) - 1, int(len(a) * p))] if a else None
    log(f"HUMAN FIRE DATA of mod {mod}: {len(W)} weapons. Bands by target distance: " + " / ".join(f"{int(b)}+" for b in BANDS) + " m; cells 'stand/crouch/prone % moving % (bursts)'")
    for w, e in sorted(W.items(), key=lambda x: -len(x[1].get("bursts") or [])):
        km = e.get("kill_m") or []; B = [b for b in e.get("bursts") or [] if b[0] >= 0]; o = f"  {w:18s}"
        o += f" kills {len(km):3d}" + (f" median {q(km, .5):3d} p75 {q(km, .75):3d} m" if km else " " * 21)
        o += f" | hit {100 * e.get('hit', 0) // e['fired']:2d} % of {e['fired']:4d}" if e.get("fired") else " " * 20
        for k in range(len(BANDS)):
            c = [b for b in B if _band(b[0]) == k]
            o += f" | {pc(c, lambda b: b[1] == 0)}/{pc(c, lambda b: b[1] == 1)}/{pc(c, lambda b: b[1] == 2)} mv{pc(c, lambda b: b[2])} ({len(c):2d})"
        if km or len(e.get("bursts") or []) >= 5: log(o)
    P = [b for w, e in W.items() if isinstance(db.get(w), dict) and db[w].get("minDev") is not None for b in e.get("bursts") or [] if b[0] >= 0]
    o = "  ALL weapons with a spread value (minDev)" + " " * 23
    for k in range(len(BANDS)):
        c = [b for b in P if _band(b[0]) == k]
        o += f" | {pc(c, lambda b: b[1] == 0)}/{pc(c, lambda b: b[1] == 1)}/{pc(c, lambda b: b[1] == 2)} mv{pc(c, lambda b: b[2])} ({len(c):2d})"
    log(o)

def learn(here, path, want_mod=None, dry=False, log=print):
    """add one replay to replay_global.json 'fire'; -> the data mod it went to, or None"""
    gp = os.path.join(here, "replay_global.json")
    try: GL = json.load(open(gp))
    except (OSError, ValueError): GL = {}
    FR = GL.setdefault("fire", {}); alias = FR.setdefault("_alias", {}); tag = os.path.basename(path); gm = game_mod_of(path)
    mod = data_mod(here, gm, want_mod, alias)
    if mod is None:
        log(f"{tag}: game mod {gm!r} has no weapons_<mod>.json here and no --mod was given - nothing stored (give --mod <mod> once; it is remembered)"); return None
    M = FR.setdefault(mod, {"replays": {}, "weapons": {}})
    if tag in M["replays"]: log(f"{tag}: fire data already applied to mod {mod} - skipped"); return mod
    try: db = json.load(open(os.path.join(here, f"weapons_{mod}.json")))
    except (OSError, ValueError): db = {}
    if not M["replays"] and not M["weapons"] and mod.lower() == "bf1942":   # the name-keyed lists of v59z109 came from base-game replays: carry them over once
        for w, a in (GL.get("kill_m") or {}).items(): M["weapons"].setdefault(w, {})["kill_m"] = list(a)
    R = rp.load(path); T = R["team"]; S, edge = shots_of(path, R); B = bursts_of(S); fired, hit = round_stats(path)
    nk = 0; unk = collections.Counter(); KM = collections.defaultdict(list)
    for k in R["kills"]:
        if not (k["pa"] and k["pv"]) or k["pa"][3] != "foot" or not k.get("w") or k["w"] == "?" or T.get(k["a"]) not in (1, 2) or T.get(k["v"]) == T.get(k["a"]): continue
        KM[k["w"]].append(round(rp.d2(k["pa"], k["pv"])))
    for w in set(KM) | set(B):
        if not isinstance(db.get(w), dict): unk[w] += len(B.get(w, ())) + len(KM.get(w, ())); continue
        e = M["weapons"].setdefault(w, {})
        e["kill_m"] = ((e.get("kill_m") or []) + KM.get(w, []))[:KEEP_KILLS]; nk += len(KM.get(w, []))
        e["bursts"] = ((e.get("bursts") or []) + B.get(w, []))[:KEEP_BURSTS]
        e["fired"] = e.get("fired", 0) + fired.get(w, 0); e["hit"] = e.get("hit", 0) + hit.get(w, 0)
    M["replays"][tag] = dict(game_mod=gm, shots_on_foot=len(S), kills_on_foot=nk)
    if gm and gm.lower() != mod.lower(): alias[gm.lower()] = mod
    M["note"] = "v59z119 tools/replayfire.py: per weapon kill_m (on-foot kills), bursts [target m or -1, pose 0/1/2, moving, rounds], fired / hit (server round statistics)"
    log(f"{tag}: game mod {gm} -> weapon data mod {mod}: {len(S)} rounds fired on foot, {sum(len(b) for b in B.values())} bursts, {nk} kills on foot stored; "
        f"pose from the fire height: {edge} rounds more than 0.2 m from a camera height")
    if not R.get("anims"): log(f"  note: this replay has no animation name table - the parser's kill stances are empty; the poses here come from the fire-origin height")
    if unk: log(f"  not in weapons_{mod}.json (not stored): " + ", ".join(f"{w} {n}" for w, n in unk.most_common(25)))
    report(mod, M["weapons"], db, log)
    if not dry:
        json.dump(GL, open(gp, "w"), separators=(",", ":"))
    return mod

if __name__ == "__main__":
    a = sys.argv[1:]; mod = None; dry = "--dry" in a
    if "--mod" in a: mod = a[a.index("--mod") + 1]; del a[a.index("--mod"):a.index("--mod") + 2]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for f in [x for x in a if x != "--dry"]: learn(here, f, mod, dry)
