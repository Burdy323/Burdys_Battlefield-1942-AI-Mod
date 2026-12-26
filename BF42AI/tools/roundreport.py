"""v59z124 ROUND REPORT (USER 2026-11-17: 'Is there a more effective way of auditing the ai ... without needing continual in game tests and
me prompting tweaks?' - item 1: an automatic report with red flags after every round).
Reads one round's bf42brain.log (plain or .gz) and prints / writes a report: health, planes, gunners, tank crews, coax / gun impacts,
vehicles, infantry, the round result - then RED FLAGS: measured values past a limit, each with the evidence lines. Every check reads only
the brain's own log lines, so it works on every map and every mod. Limits are design choices [D] (FLAG_* below); a flag is a lead to read,
not a verdict. History: reports/history.jsonl keeps each round's metrics; a metric worse than the median of the last HIST_N rounds by
REGRESS_F is flagged too.
usage: python3 tools/roundreport.py [log] [--out DIR] [--quiet]     (default log: bf42brain.log beside this folder)
       the brain calls report(path, here) at every round end (roundsum.py) before the log is gzipped."""
import gzip, json, math, os, re, sys, collections, statistics

# ---- limits [D]
FLAG_PLANE_SHORT_S = 3.0      # a sortie that ends within this many seconds counts as 'got in and out'
FLAG_PLANE_SHORT_FRAC = 0.5   # flag when at least this share of sorties end that fast
FLAG_GUN_IDLE_TGT_N = 5       # a manned gun with this many target picks and 0 fire samples
FLAG_GUN_HIT_PCT = 1.0        # gunner weapon with >= FLAG_GUN_MIN_ROUNDS rounds and fewer hits than this percent (AI victims only)
FLAG_GUN_MIN_ROUNDS = 150
FLAG_GUN_FLICK_FRAC, FLAG_GUN_LOSE_FRAC = 0.75, 0.2     # v59z125: share of gunner target changes within 2 s of the previous; s8t509 [V 50 reports: median 0.44, 95 % under 0.72, from SEEN to known 0.08 / 0.16]: the old limit 0.3 flagged 391 of 437 rounds
FLAG_DUEL_DROP_S = 3.0        # a tank that left an enemy armour target for a soldier while that armour was within DUEL_M, within this long
DUEL_M, DUEL_KEEP_S = 150.0, 20.0
FLAG_ELEV_SKIP_RATIO = 3.0    # crew_tgt_elev_skip per (front + side + rear) target check
FLAG_IMPACT_CLOSE_M, FLAG_IMPACT_OFF_M, FLAG_IMPACT_FRAC = 25.0, 0.5, 0.5   # sampled rounds at <= 25 m, > 0.5 m off the aim line, share
FLAG_VSTUCK_N = 5             # stucks per vehicle per round
FLAG_GOALFLIP_N = 5           # goal flips per vehicle / bot per round
FLAG_SWIM_S = 60.0            # a bot swimming this long (CENSUS 'waiting longest')
FLAG_STILL_N = 8              # STILL lines per bot (20 s standing still each)
FLAG_STUCK_BOT_N = 8          # STUCK lines per bot
FLAG_LOOP_MS = 60.0           # brain loop (pump) time
HIST_N, REGRESS_F = 5, 1.5
EVID_N = 4                    # evidence lines kept per flag

TS = re.compile(r"^(\d\d):(\d\d):(\d\d) (\S+) ?(.*)$")
KV = re.compile(r"(\w+)=(-?\d+(?:\.\d+)?)")
def secs(h, m, s): return int(h) * 3600 + int(m) * 60 + int(s)

def read(path):
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt", errors="replace") as f:
        for line in f: yield line.rstrip("\n")

class R:
    def __init__(self): self.flags = []; self.sec = collections.OrderedDict(); self.metrics = {}
    def flag(self, area, text, evid=()):
        self.flags.append(dict(area=area, text=text, evidence=[e[:260] for e in list(evid)[:EVID_N]]))
    def put(self, area, k, v): self.sec.setdefault(area, collections.OrderedDict())[k] = v
    def m(self, k, v, worse="up"): self.metrics[k] = (v, worse)

ARMED_VT = ("VTLightTank", "VTHeavyTank", "VTTankHunter", "VTArmoredCar", "VTATGun")   # [V vehicles_<mod>.json vtype names] vehicles whose gun kills tanks
# s8t361 (USER 2026-12-06 Wake test: the report's red flags were counting artefacts) [D]
SHELL_ROF = 1.0               # a gun weapon firing slower than this per second (or with a splash radius) is a shell gun: its hits are splash / vehicle damage, not in the hit rows
GUN_VEH_FRAC = 0.5            # a weapon whose target picks were at least this share vehicles is judged by craft health / deaths, not by soldier hits
VSTUCK_PLACE_M = 30.0         # VSTUCK lines within this distance of a place's first line count as one place
def mods_for(here, level):
    """mod keys to try for a level key, most specific first ('XPack2_Hellendoorn' -> XPack2, then bf1942)"""
    return ([level.split("_", 1)[0]] if level and "_" in level else []) + ["bf1942"]
def wdata_for(here, level):
    """s8t361: gun weapon facts {name lower: (rof /s or None, splash radius m)} from vehicles_<mod>.json seat weapons + guns_<mod>.json templates"""
    out = {}
    for m_ in mods_for(here, level):
        try:
            for v in (json.load(open(os.path.join(here, f"vehicles_{m_}.json"))).get("vehicles") or {}).values():
                for st in (v or {}).get("seats") or []:
                    for w in (st or {}).get("weapons") or []:
                        if w.get("name"): out.setdefault(w["name"].lower(), (w.get("rof"), (w.get("radius") or 0.0) if (w.get("att_splash") or -1) > 0 else 0.0))
        except (OSError, ValueError, AttributeError, TypeError): pass
        try:
            for g in (json.load(open(os.path.join(here, f"guns_{m_}.json"))) or {}).values():
                if isinstance(g, dict) and g.get("weapon"): out.setdefault(str(g["weapon"]).lower(), (g.get("roundOfFire"), 0.0))
        except (OSError, ValueError, AttributeError, TypeError): pass
    return out
def shell_weapon(w, wd):
    """s8t361: True when any part of a gunner weapon string ('DefgunGunBarrel+DefgunGunBarrel') is a slow-firing or splash weapon"""
    for p_ in str(w).split("+"):
        d_ = wd.get(p_.lower())
        if d_ and ((d_[0] is not None and 0 < d_[0] < SHELL_ROF) or (d_[1] or 0) > 0): return True
    return False
def vdata_for(here, level):
    """vehicles_<mod>.json for a level key ('XPack2_Hellendoorn', 'FH_Fall_Weiss-1939', 'Iwo_Jima' = base game) -> {name: vtype}"""
    for m_ in ([level.split("_", 1)[0]] if level and "_" in level else []) + ["bf1942"]:
        fp = os.path.join(here, f"vehicles_{m_}.json")
        if os.path.exists(fp):
            try: return {k: (v or {}).get("vtype") for k, v in json.load(open(fp)).get("vehicles", {}).items()}
            except (OSError, ValueError): pass
    return {}
def analyse(path, here=None):
    r = R(); kinds = collections.Counter(); counters = {}
    tb = exc = 0; exc_ev = []; t_first = t_last = None; day = 0; prev_s = None
    loop_ms = []
    air = dict(start=0, ok=0, fail=0, short=0, ev=[], runway=collections.Counter(), runway_ev={}, launch=0, learned=[])
    gun = collections.defaultdict(lambda: dict(w="?", tgt=0, seen=0, fire=0, last="", rounds=0.0, hits=0)); gun_cur = {}
    gacc = collections.defaultdict(lambda: [0.0, 0]); gflick = [0, 0, 0, 0, 0]   # s8t361: [3] = the same target picked again (no change), [4] = fast changes between two known-only targets
    gvrd = collections.defaultdict(float)   # s8t490: weapon -> rounds fired at vehicles / aircraft (GUNACC '... N at vehicles')
    wveh = collections.defaultdict(lambda: [0, 0])   # s8t361: weapon -> [vehicle target picks, all target picks]
    crew_t = {}; duel_drop = []; elevskip_ev = []; crew_why = {}; duel_unseen = 0
    imp = collections.defaultdict(list); imp_ev = collections.defaultdict(list)
    vstuck = collections.Counter(); vstuck_ev = {}; gflip = collections.Counter(); gflip_ev = {}; gflip_src = collections.Counter()
    vplace = []   # s8t361: [[x, z, n, Counter(vehicle), first line]] - VSTUCK grouped by place (one vehicle type's stucks are often far apart)
    swim = {}; still = collections.Counter(); stuck = collections.Counter(); still_ev = {}
    roundsum = None; grenveh = collections.Counter(); census_veh = []
    wd_sum = []; wd_top = []; wd_ep = collections.Counter(); assume_ev = []; stale = []   # s8t479: watchdog / assumption / stale-data lines
    for line in read(path):
        if "Traceback" in line: tb += 1; exc_ev.append(line)
        if " exception " in line: exc += 1; exc_ev.append(line)
        mt = TS.match(line)
        if not mt: continue
        h, mi, s, kind, rest = mt.groups(); t = secs(h, mi, s)
        if prev_s is not None and t < prev_s - 3600: day += 86400   # past midnight
        prev_s = t; t += day
        if t_first is None: t_first = t
        t_last = t; kinds[kind] += 1
        if kind.startswith("V5") or kind in ("V58Z", "FIRECNT"):   # cumulative counter dumps
            for k, v in KV.findall(rest): counters[k] = float(v)
        elif kind == "TIMING":
            m_ = re.search(r"pump (\d+)", rest)
            if m_ and "loops 1 " not in rest + " ": loop_ms.append(int(m_.group(1)))
        elif kind == "WDOGSUM":   # s8t479 (brainlib/watchdog.py): the round's patterns, then the top places
            if rest.split(" ", 1)[0].endswith(":"): wd_sum.append(rest)
            else: wd_top.append(rest)
        elif kind == "WDOG":
            wd_ep[rest.split(" ", 2)[0] + " " + (rest.split(" ")[2] if len(rest.split(" ")) > 2 else "?")] += 1
        elif kind in ("ASSUME", "ASSUMESUM"): assume_ev.append(f"{kind} {rest}")
        elif kind == "DATASTALE": stale.append(rest)
        elif kind == "AIRTEST":
            if " START " in rest: air["start"] += 1
            elif "TAKEOFF ok" in rest: air["ok"] += 1
            elif "TAKEOFF FAIL" in rest: air["fail"] += 1; air["ev"].append(line)
            elif " END " in rest:
                m_ = re.search(r"left the seat after (\d+) s", rest)
                if m_ and float(m_.group(1)) <= FLAG_PLANE_SHORT_S: air["short"] += 1; air["ev"].append(line)
        elif kind == "AIRRUNWAY":
            m_ = re.match(r"bot\d+ (\S+) at", rest); nm = m_.group(1) if m_ else "?"
            if "getting out" in rest: air["runway"][nm] += 1; air["runway_ev"].setdefault(nm, line)
        elif kind == "AIRLAUNCH": air["launch"] += 1
        elif kind == "AIRRUN": air["learned"].append(rest)
        elif kind == "GUNNER":
            m_ = re.match(r"bot(\d+) (.*)", rest)
            if not m_: continue
            b, tail = m_.groups()
            if tail.startswith("mounted gun"):
                w = re.search(r"weapon (?:seat )?(\S+)", tail); key = (b, len([k for k in gun if k[0] == b]))
                gun_cur[b] = key; gun[key]["w"] = w.group(1) if w else "?"
            elif b in gun_cur:
                g = gun[gun_cur[b]]
                if tail.startswith("target "):
                    g["tgt"] += 1; g["seen"] += " SEEN " in tail; g["last"] = line
                    wveh[g["w"]][0] += tail.startswith("target (v,"); wveh[g["w"]][1] += 1
                    tid_ = re.match(r"target (\(.*?\)|\S+)", tail); tid_ = tid_.group(1) if tid_ else None
                    if tid_ is not None and tid_ == g.get("tid"):   # s8t361: the gun lost its target for a tick and picked the same one again - not a change
                        gflick[3] += 1; g["tk"] = "SEEN" if " SEEN " in tail else "known"
                    else:
                        if t - g.get("tt", -99) <= 2 and g.get("tk") == "known" and " known " in tail: gflick[4] += 1   # s8t361: between two targets the gun never saw - it fires at neither, nothing unsettled
                        elif t - g.get("tt", -99) <= 2: gflick[0] += 1; gflick[2] += (g.get("tk") == "SEEN" and " known " in tail)   # v59z125: a change within 2 s of the previous
                        gflick[1] += 1; g["tt"] = t; g["tk"] = "SEEN" if " SEEN " in tail else "known"
                    g["tid"] = tid_
                elif " fire 1 " in tail: g["fire"] += 1
                elif tail.startswith("leaves after ") and re.search(r"modelled rounds fired [1-9]", tail): g["fire"] += 1   # s8t365: the 'fire' column is sampled - Wake 12-07 bot52 Chi-ha MG42 'fire 0' in every line yet 2 ROCKETLAUNCH + 'modelled rounds fired 15'
        elif kind == "GUNACC":
            m_ = re.match(r"bot(\d+) (\S+): (\d+) rounds, (\d+) hits", rest)
            if m_:
                gacc[m_.group(2)][0] += float(m_.group(3)); gacc[m_.group(2)][1] += int(m_.group(4))
                mv_ = re.search(r", (\d+) at vehicles", rest); gvrd[m_.group(2)] += float(mv_.group(1)) if mv_ else 0.0
                if m_.group(1) in gun_cur: gun[gun_cur[m_.group(1)]]["rounds"] += float(m_.group(3)); gun[gun_cur[m_.group(1)]]["hits"] += int(m_.group(4))
        elif kind == "CREWTGT":
            m_ = re.match(r"bot(\d+) (\S+) -> (.+?) (armour|soldier) (\d+) m .*?weapon (\S+)", rest)
            if m_:
                b, veh, tgt, kd, d, wpn = m_.group(1), m_.group(2), m_.group(3), m_.group(4), float(m_.group(5)), m_.group(6); p_ = crew_t.get(b)
                # an armour target the MAIN gun was laid on (not the coax / an MG: a jeep or truck) left for a soldier within DUEL_KEEP_S
                if kd == "soldier" and p_ and p_[1] == "armour" and p_[4] and p_[2] <= DUEL_M and t - p_[0] <= DUEL_KEEP_S:
                    w_ = crew_why.get(b)   # s8t361: the CREWWHY line just before says the armour was out of sight (seen False sight4s False) - no duel dropped
                    if w_ and t - w_[0] <= 1 and not w_[1] and not w_[2]: duel_unseen += 1
                    else: duel_drop.append(f"{line}   (was {p_[3]} armour {p_[2]:.0f} m, {t - p_[0]:.0f} s before)")
                crew_t[b] = (t, kd, d, tgt, not re.search(r"coax|mg|browning|dt19|bren", wpn, re.I))
        elif kind == "CREWWHY":
            m_ = re.match(r"bot(\d+) .*?armour cand .*? seen (True|False) sight4s (True|False)", rest)
            if m_: crew_why[m_.group(1)] = (t, m_.group(2) == "True", m_.group(3) == "True")
        elif kind == "ELEVSKIP" and len(elevskip_ev) < EVID_N: elevskip_ev.append(line)
        elif kind == "ROCKETLAUNCH":   # s8t509: seen firing [V w552 bot53 Hotchkiss: one burst, 'modelled rounds fired 0', flagged as a gun that never fired]
            m_ = re.match(r"bot(\d+) gun ", rest)
            if m_ and m_.group(1) in gun_cur: gun[gun_cur[m_.group(1)]]["fire"] += 1
        elif kind == "COAXIMPACT":
            m_ = re.match(r"bot\d+ (.+?) target (\d+) m: impact \d+ m, ([-+\d.]+) m \w+ of the aim line, ([-+\d.]+) m high", rest)
            if m_:
                grp = "gun MG" if m_.group(1).startswith("gun ") else "coax"
                imp[grp].append((float(m_.group(2)), float(m_.group(3)), float(m_.group(4)))); imp_ev[grp].append(line)
        elif kind == "VSTUCK":
            m_ = re.match(r"(\S+) at", rest); vstuck[m_.group(1) if m_ else "?"] += 1; vstuck_ev.setdefault(m_.group(1) if m_ else "?", line)
            p_ = re.match(r"(\S+) at \(([-\d.]+),([-\d.]+)\)", rest)
            if p_:
                x_, z_ = float(p_.group(2)), float(p_.group(3))
                pl_ = next((q for q in vplace if math.hypot(q[0] - x_, q[1] - z_) <= VSTUCK_PLACE_M), None)
                if pl_ is None: pl_ = [x_, z_, 0, collections.Counter(), line]; vplace.append(pl_)
                pl_[2] += 1; pl_[3][p_.group(1)] += 1
        elif kind == "GOALFLIP":
            m_ = re.match(r"(bot\d+) (\S+)", rest); k_ = (m_.group(1) + " " + m_.group(2)) if m_ else "?"
            gflip[k_] += 1; gflip_ev.setdefault(k_, line)
            s_ = re.search(r"\[(\w+):(\w+)\] \d+ s after", rest); gflip_src[s_.group(1) + ":" + s_.group(2) if s_ else "?"] += 1
        elif kind == "CENSUS":
            for b, s_ in re.findall(r"(bot\d+) swim (\d+) s", rest): swim[b] = max(swim.get(b, 0), int(s_))
        elif kind == "STILL":
            m_ = re.match(r"(bot\d+)", rest)
            if m_ and "HOLD" not in rest.split(" plan ", 1)[-1][:12]: still[m_.group(1)] += 1; still_ev.setdefault(m_.group(1), line)   # holding a point is meant to stand
        elif kind == "STUCK":
            m_ = re.match(r"(bot\d+)", rest)
            if m_: stuck[m_.group(1)] += 1
        elif kind == "GRENVEH":
            m_ = re.search(r"no grenade - (\w+)", rest); grenveh[m_.group(1) if m_ else "?"] += 1
        elif kind == "ROUNDSUM":
            try: roundsum = json.loads(rest)
            except ValueError: pass
    mins = max(0.1, ((t_last or 0) - (t_first or 0)) / 60.0)
    vt_ = vdata_for(here, (roundsum or {}).get("level")) if here else {}
    if vt_: duel_drop = [e for e in duel_drop if vt_.get(re.search(r"\(was (\S+) armour", e).group(1).lower()) in ARMED_VT]   # only enemy vehicles whose gun kills a tank
    C = lambda k: counters.get(k, 0.0)

    # ---- health
    r.put("health", "minutes", round(mins, 1)); r.put("health", "Traceback", tb); r.put("health", "exception lines", exc)
    if loop_ms: r.put("health", "loop pump ms median / max", f"{statistics.median(loop_ms):.0f} / {max(loop_ms)}"); r.m("loop_ms", statistics.median(loop_ms))
    if tb or exc: r.flag("health", f"{tb} Traceback / {exc} ' exception ' lines", exc_ev)
    if loop_ms and statistics.median(loop_ms) > FLAG_LOOP_MS: r.flag("health", f"brain loop {statistics.median(loop_ms):.0f} ms median > {FLAG_LOOP_MS:.0f}")
    r.m("exceptions", tb + exc)

    # ---- planes
    if air["start"]:
        r.put("planes", "sorties / take-off ok / fail / out within 3 s", f"{air['start']} / {air['ok']} / {air['fail']} / {air['short']}")
        r.put("planes", "runway refusals by type", dict(air["runway"])); r.put("planes", "ramp launches", air["launch"])
        r.m("plane_takeoff_frac", air["ok"] / air["start"], "down")
        if air["short"] >= FLAG_PLANE_SHORT_FRAC * air["start"]:
            r.flag("planes", f"{air['short']} of {air['start']} sorties ended within {FLAG_PLANE_SHORT_S:.0f} s (bots get in and out)", air["ev"] + list(air["runway_ev"].values()))
        if air["ok"] == 0: r.flag("planes", f"0 take-offs in {air['start']} sorties", list(air["runway_ev"].values()) or air["ev"])
    for l_ in air["learned"][:3]: r.put("planes", "learned run", l_)

    # ---- gunners (stationary + vehicle MG seats)
    idle = [(k, g) for k, g in gun.items() if g["tgt"] >= FLAG_GUN_IDLE_TGT_N and g["fire"] == 0 and g["seen"] > 0]
    r.put("gunners", "mounts", len(gun)); r.put("gunners", "rounds / hits (AI victims) by weapon", {w: f"{v[0]:.0f} / {v[1]}" for w, v in sorted(gacc.items())})
    if idle: r.flag("gunners", f"{len(idle)} manned gun(s) picked SEEN targets but never fired: " + ", ".join(f"bot{k[0]} {g['w']}" for k, g in idle[:6]), [g["last"] for k, g in idle])
    wd_ = wdata_for(here, (roundsum or {}).get("level")) if here else {}
    shell_ = []; jr_ = jh_ = 0.0   # s8t509: rounds / hits of the weapons that are judged
    for w, (rd, ht) in gacc.items():
        vf_ = wveh[w][0] / wveh[w][1] if wveh[w][1] else 0.0
        if shell_weapon(w, wd_) or vf_ >= GUN_VEH_FRAC:   # s8t361: shell / splash guns and guns firing mostly at vehicles - their hits are not in the soldier hit rows
            shell_.append(f"{w} {rd:.0f} rounds / {ht} hits ({'shell or splash' if shell_weapon(w, wd_) else 'vehicle targets %.0f %%' % (100.0 * vf_)})"); continue
        rd = max(0.0, rd - gvrd[w])   # s8t490 [V round 12-21 03:19: three MG42 nests fired 2100 rounds at a circling P-47 - 'MG42_unlimited 0.3 %']: only the rounds at men are judged
        jr_ += rd; jh_ += ht
        if rd >= FLAG_GUN_MIN_ROUNDS and 100.0 * ht / rd < FLAG_GUN_HIT_PCT:
            r.flag("gunners", f"{w}: {rd:.0f} rounds at men, {ht} hits on AI soldiers ({100.0 * ht / rd:.1f} % < {FLAG_GUN_HIT_PCT} %) - check range and impact lines")
    if shell_: r.put("gunners", "hit % not judged (splash / vehicle damage is not in the hit rows - judge by craft health and deaths)", "; ".join(shell_))
    if gflick[1]:   # v59z125 reactivity: a gun whose target flips every second never settles to fire
        r.put("gunners", "target changes within 2 s of the previous / all (SEEN -> known) / not counted: same target picked again, known -> known within 2 s", f"{gflick[0]} / {gflick[1]} ({gflick[2]}) / {gflick[3]}, {gflick[4]}"); r.m("gun_flicker_frac", gflick[0] / gflick[1])
        if gflick[1] >= 30 and (gflick[0] > FLAG_GUN_FLICK_FRAC * gflick[1] or gflick[2] > FLAG_GUN_LOSE_FRAC * gflick[1]): r.flag("gunners", f"gun targets flicker: {gflick[0]} of {gflick[1]} changes within 2 s of the previous ({gflick[2]} from a SEEN target to a known one)")
    # s8t509 FACT [V w563 Broodseinde]: '[regression] gunner_hit_pct 1.81 vs median 6.22' in the round in which the howitzers killed 34 men instead of 14: the figure counted 135 shells, which never have a
    # hit row, as misses. Only judged weapons count, from FLAG_GUN_MIN_ROUNDS rounds on (new name: the old history is another measure)
    if jr_ >= FLAG_GUN_MIN_ROUNDS: r.m("gunner_mg_hit_pct", 100.0 * jh_ / jr_, "down")
    if C("gun_pitch_none"): r.flag("gunners", f"gun_pitch_none {C('gun_pitch_none'):.0f}: gun seat with no pitch range anywhere (data)")

    # ---- tank crews
    chk = C("crew_tgt_front") + C("crew_tgt_side") + C("crew_tgt_rear")
    r.put("tanks", "main-gun shots / per min", f"{C('crew_main_shots'):.0f} / {C('crew_main_shots') / mins:.1f}"); r.m("main_shots_pm", C("crew_main_shots") / mins, "down")
    r.put("tanks", "hits / misses (crew_hit / crew_miss)", f"{C('crew_hit'):.0f} / {C('crew_miss'):.0f}")
    r.put("tanks", "duel-first picks (crew_tgt_duel)", int(C("crew_tgt_duel")))
    if C("crew_tgt_keep_band") or C("crew_tgt_keep_threat"):   # v59z193 ARMOUR_KEEP_M: armour held at 150-175 m (ticks) / given up for a threat soldier
        r.put("tanks", "armour held 150-175 m ticks / threat-soldier swaps", f"{C('crew_tgt_keep_band'):.0f} / {C('crew_tgt_keep_threat'):.0f}")
    if chk and C("crew_tgt_elev_skip") / chk > FLAG_ELEV_SKIP_RATIO:
        r.flag("tanks", f"crew_tgt_elev_skip {C('crew_tgt_elev_skip'):.0f} = {C('crew_tgt_elev_skip') / chk:.1f} x the target checks", elevskip_ev)
    if duel_unseen: r.put("tanks", "armour out of sight -> soldier (not a duel drop)", duel_unseen)
    if duel_drop: r.flag("tanks", f"{len(duel_drop)} times a tank left an enemy armour target within {DUEL_M:.0f} m for a soldier", duel_drop)
    r.m("duel_drops_pm", len(duel_drop) / mins)   # s8t361: per minute (rounds differ in length)

    # ---- impacts
    for grp, a in imp.items():
        close = [q for q in a if q[0] <= FLAG_IMPACT_CLOSE_M]; off = [q for q in close if abs(q[1]) > FLAG_IMPACT_OFF_M]
        r.put("impacts", grp, f"{len(a)} sampled, {len(close)} at <= {FLAG_IMPACT_CLOSE_M:.0f} m, {len(off)} of them > {FLAG_IMPACT_OFF_M} m off; mean side {statistics.mean(q[1] for q in a):+.2f} m")
        if len(close) >= 4 and len(off) >= FLAG_IMPACT_FRAC * len(close):
            r.flag("impacts", f"{grp}: {len(off)} of {len(close)} close rounds missed the aim line by > {FLAG_IMPACT_OFF_M} m", [e for e, q in zip(imp_ev[grp], a) if q[0] <= FLAG_IMPACT_CLOSE_M])
        if close: r.m(f"impact_close_off_{grp.replace(' ', '_')}", len(off) / len(close))

    # ---- vehicles
    r.put("vehicles", "VSTUCK by vehicle", dict(vstuck.most_common(6))); r.put("vehicles", "GOALFLIP by source", dict(gflip_src))
    vplace.sort(key=lambda q: -q[2])
    if vplace: r.put("vehicles", "VSTUCK by place", "; ".join(f"({q[0]:.0f},{q[1]:.0f}) {q[2]}x {dict(q[3])}" for q in vplace[:6]))
    vs_ = [q for q in vplace if q[2] >= FLAG_VSTUCK_N]   # s8t361: one place, not one vehicle type (an M3A1's 5 stucks at 5 places is no jam)
    if vs_: r.flag("vehicles", "vehicles stuck at one place: " + ", ".join(f"({q[0]:.0f},{q[1]:.0f}) {q[2]}x " + "/".join(f"{v_} {n_}" for v_, n_ in q[3].most_common()) for q in vs_), [q[4] for q in vs_])
    gf_ = [(k_, n_) for k_, n_ in gflip.most_common() if n_ >= FLAG_GOALFLIP_N]
    if gf_: r.flag("vehicles", "goal flipped back and forth: " + ", ".join(f"{k_} {n_}x" for k_, n_ in gf_), [gflip_ev[k_] for k_, n_ in gf_])
    r.m("goalflips_pm", sum(gflip.values()) / mins); r.m("vstuck_pm", sum(vstuck.values()) / mins)

    # ---- infantry
    n_stuck = int(C("selfaudit_stuck")) if "selfaudit_stuck" in counters else sum(stuck.values())   # s8t361: the counter books every stuck; STUCK lines stop at 100 a round (move.py)
    r.put("infantry", "STUCK events (counter) / STUCK lines (log stops at 100) / STILL lines", f"{n_stuck} / {sum(stuck.values())} / {sum(still.values())}")
    r.put("infantry", "grenades thrown (GRENLAUNCH)", kinds.get("GRENLAUNCH", 0)); r.put("infantry", "vehicle-grenade refusals", dict(grenveh))
    long_swim = {b: s_ for b, s_ in swim.items() if s_ >= FLAG_SWIM_S}
    if long_swim: r.flag("infantry", f"{len(long_swim)} bot(s) swam {FLAG_SWIM_S:.0f} s or longer: " + ", ".join(f"{b} {s_} s" for b, s_ in sorted(long_swim.items(), key=lambda q: -q[1])[:6]))
    st_ = [(b, n_) for b, n_ in still.most_common() if n_ >= FLAG_STILL_N]
    if st_: r.flag("infantry", "stood still (not holding a point): " + ", ".join(f"{b} {n_} x 20 s" for b, n_ in st_), [still_ev[b] for b, n_ in st_])
    sk_ = [(b, n_) for b, n_ in stuck.most_common() if n_ >= FLAG_STUCK_BOT_N]
    if sk_: r.flag("infantry", "stuck on foot: " + ", ".join(f"{b} {n_}x" for b, n_ in sk_))
    r.m("swim_long_pm", len(long_swim) / mins); r.m("stuck_pm", n_stuck / mins)   # s8t361: per minute, stucks from the counter

    # ---- s8t479 watchdog / assumptions / stale data
    if stale: r.flag("data", "the round ran on OLD map data (built since this brain loaded it) - map fixes were not live: " + stale[-1][:160], stale)
    if wd_sum: r.put("watchdog", "patterns", wd_sum[-1])
    for k_, v_ in wd_ep.most_common(8): r.put("watchdog", f"episodes {k_}", v_)
    for l_ in wd_top[:10]: r.put("watchdog", f"top {wd_top.index(l_) + 1}", l_[:200])
    big = [l_ for l_ in wd_top if re.search(r"(\d+) bot-s", l_) and int(re.search(r"(\d+) bot-s", l_).group(1)) >= 120 and not l_.startswith("IDLE foot")]
    if big: r.flag("watchdog", f"{len(big)} places where bots made no progress for 120+ bot-seconds (WDOGSUM; trace each from its WDOG lines)", big[:6])
    if any(" ASSUME " in " " + l_ + " " or l_.startswith("ASSUME ") for l_ in assume_ev):
        r.flag("assumptions", f"{sum(1 for l_ in assume_ev if l_.startswith('ASSUME '))} broken assumptions (brainlib/assume.py) - each is a fact some module relies on", [l_ for l_ in assume_ev if l_.startswith("ASSUME ")][:6])
    r.m("wdog_episodes", sum(wd_ep.values()))

    # ---- round
    if roundsum:
        r.put("round", "level / minutes / winner", f"{roundsum.get('level')} / {roundsum.get('minutes')} / {roundsum.get('winner')}")
        r.put("round", "tickets lost per min", roundsum.get("loss_pm")); r.put("round", "captures", roundsum.get("captures"))
    r.level = (roundsum or {}).get("level"); r.counters = counters; r.kinds = kinds
    r.mode = (roundsum or {}).get("mode") or (roundsum or {}).get("gamemode")   # s8t361: compared only with rounds of the same level and game mode (when the log names one)
    return r

def regressions(r, hist):
    # s8t361 (USER 2026-12-06 Wake test: Wake was compared with Stalingrad / Husky rounds of other lengths): only rounds of the same level
    # (and game mode when both rows name one), metrics per minute - rows from before s8t361 hold raw counts under other names and never match
    lv_, md_ = getattr(r, "level", None), getattr(r, "mode", None)
    if not lv_: return
    rows = [h for h in hist if h.get("metrics") and h.get("level") == lv_ and (not md_ or not h.get("mode") or h.get("mode") == md_)][-HIST_N:]
    if len(rows) < 2: return
    for k, (v, worse) in r.metrics.items():
        past = [h["metrics"][k][0] if isinstance(h["metrics"].get(k), list) else h["metrics"].get(k) for h in rows]
        past = [p for p in past if isinstance(p, (int, float))]
        if len(past) < 2: continue
        med = statistics.median(past); fl_ = 0.5 if k.endswith("_pm") else 1.0
        if worse == "up" and v > max(med * REGRESS_F, med + fl_): r.flag("regression", f"{k} {v:.2f} vs median {med:.2f} of the last {len(past)} {lv_} rounds")
        if worse == "down" and med > 0 and v < med / REGRESS_F: r.flag("regression", f"{k} {v:.2f} vs median {med:.2f} of the last {len(past)} {lv_} rounds")

def render(r, path):
    out = [f"ROUND REPORT {os.path.basename(path)} | level {getattr(r, 'level', None)} | {len(r.flags)} red flag(s)", ""]
    if r.flags:
        out.append("RED FLAGS")
        for i, f in enumerate(r.flags, 1):
            out.append(f" {i:2d}. [{f['area']}] {f['text']}")
            for e in f["evidence"]: out.append(f"       | {e}")
        out.append("")
    for area, kv in r.sec.items():
        out.append(area.upper())
        for k, v in kv.items(): out.append(f"   {k}: {v}")
    return "\n".join(out)

# s8t509 ONE ROUND, ONE ENTRY. FACT [V reports/history.jsonl: 502 entries]: every run of the report over a log added its round again (w551-w562 two to four times; a server round also as 'bf42brain.log'), so 'the
# median of the last 5 rounds' could be one round five times. RULE [D]: rounds are told apart by 'sig' (checksum of the log's first lines); older entries without one are the same round when level and
# minutes agree and SAME_FRAC of the metrics that are not 0 do (at least SAME_N of them)
SAME_FRAC, SAME_N = 0.8, 4
def log_sig(path):
    import gzip, zlib
    try:
        with (gzip.open if str(path).endswith(".gz") else open)(path, "rb") as f: return zlib.crc32(f.read(65536).replace(b"\r\n", b"\n")[:16000])
    except (OSError, EOFError): return None
def same_round(a, b):
    if a.get("sig") and b.get("sig"): return a["sig"] == b["sig"]
    if a.get("level") != b.get("level") or a.get("minutes") != b.get("minutes"): return False
    v = lambda e, k: e["metrics"][k][0] if isinstance(e["metrics"][k], list) else e["metrics"][k]; A, B = a.get("metrics") or {}, b.get("metrics") or {}; K = [k for k in A if k in B and (v(a, k) or v(b, k))]
    return len(K) >= SAME_N and sum(v(a, k) == v(b, k) for k in K) >= SAME_FRAC * len(K)
def distinct(hist):
    """the history with every round once: the newest entry of it, at the place of the first"""
    out = []
    for e in hist:
        i = next((i for i in range(len(out) - 1, -1, -1) if same_round(out[i], e)), None)
        if i is None: out.append(e)
        else: out[i] = e
    return out

def report(path, here, quiet=True, out_dir=None, name=None):
    """-> (text, report dict); writes reports/<log name>.txt + .json and appends reports/history.jsonl"""
    r = analyse(path, here)
    od = out_dir or os.path.join(here, "reports"); os.makedirs(od, exist_ok=True)
    hp = os.path.join(od, "history.jsonl"); hist = []
    try: hist = [json.loads(l) for l in open(hp) if l.strip()]
    except (OSError, ValueError): pass
    n0_ = len(hist); hist = distinct(hist); me_ = dict(log=os.path.basename(path), level=getattr(r, "level", None), mode=getattr(r, "mode", None), minutes=(r.sec.get("health") or {}).get("minutes"), sig=log_sig(path), metrics={k: list(v) for k, v in r.metrics.items()})
    at_ = next((i for i, e in enumerate(hist) if same_round(e, me_)), None)
    if (r.sec.get("health") or {}).get("minutes", 0) >= 2.0: regressions(r, hist if at_ is None else hist[:at_])   # s8t498: a 6 s stub was 'stuck_pm 1670 vs 11.6'
    try:   # v59z124: the five largest human-gap measures for this round's mod, when replays of human play were learned for it
        import humangap as _hg
        lv_ = getattr(r, "level", None) or ""; mod_ = lv_.split("_", 1)[0] if "_" in lv_ and os.path.exists(os.path.join(here, f"vehicles_{lv_.split('_', 1)[0]}.json")) else "bf1942"
        H_, n_ = _hg.human_profile(here, mod_)
        if H_:
            B_, src_ = _hg.bot_profile_log(path)
            for g_, k_, txt_, d_ in _hg.gaps(H_, B_)[:5]: r.put("human gap", k_, f"human | bot = {txt_}")
    except Exception as e_: r.put("human gap", "failed", repr(e_))
    txt = render(r, path); base = name or os.path.basename(path).replace(".gz", "").replace(".log", "")
    d = dict(log=os.path.basename(path), level=getattr(r, "level", None), flags=r.flags, sections=r.sec, metrics={k: list(v) for k, v in r.metrics.items()})
    open(os.path.join(od, base + "_report.txt"), "w").write(txt + "\n")
    json.dump(d, open(os.path.join(od, base + "_report.json"), "w"), indent=1)
    if (r.sec.get("health") or {}).get("minutes", 0) >= 2.0:   # a stub log (brain stopped right after a rotation) is no round for the history
        me_["nflags"] = len(r.flags); add_ = json.dumps(me_) + "\n"
        if at_ is None and n0_ == len(hist):
            with open(hp, "a") as f: f.write(add_)
        else:   # (the round is in it already, or old doubles were found: the file is written anew)
            if at_ is None: hist.append(me_)
            else: hist[at_] = me_
            with open(hp + ".new", "w") as f: f.write("".join(json.dumps(e) + "\n" for e in hist))
            os.replace(hp + ".new", hp)
    if not quiet: print(txt)
    return txt, d

if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    od = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
    if od in a: a.remove(od)
    report(a[0] if a else os.path.join(here, "bf42brain.log"), here, quiet="--quiet" in sys.argv, out_dir=od)
