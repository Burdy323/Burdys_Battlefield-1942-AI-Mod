"""v59z142 DISPERSION CHECK (USER 2026-11-20: 'Make sure this logic is applied to all weapons/weapon types so dispersion levels can be applied mod
to mod and behavior checked in relation to the base game behavior (and necessary tweaks thus being made)').
For every gun in weapons_<mod>.json (entries with damage cells and minDev) and every vehicle / stationary Fire weapon with dispersion data in
vehicles_<mod>.json, the bot behaviour the brain's own rules give (brainlib.weapons: fire_mode, steady_terms, steady_ok, steady_wait_s, p_hit,
move_pen; fight.py thresholds), next to the base game's weapon of the same name:
  mode      auto / single and where it came from (measured heldFire / the mod's fireOnce / default)
  settle    s a still shooter waits after walking before a single shot at 50 m (stand / crouch / prone)
  after     s between single shots at 50 m standing (the fire term of one round; the weapon's own cycle 1 / roundOfFire is the floor)
  move      m out to which it still fires while walking (single: steady_ok; auto: move_pen >= MOVE_FIRE_MIN, threat exempt in the brain)
  burst     rounds per burst at 25 / 50 / 100 m standing (auto: until the hit chance < BURST_STOP of the first round's)
Usage: python3 tools/dispcheck.py [mod ...] (default: every weapons_*.json next to this folder) -> reports/dispersion_<mod>.txt + a summary on stdout.
Nothing here changes the brain; it shows what the data make the bots do, so a mod's numbers can be compared with the base game's."""
import os, sys, json, math
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, HERE)
from brainlib import weapons as W
MOVE_FIRE_MIN, BURST_STOP = 0.5, 0.4   # = fight.MOVE_FIRE_MIN / fight.BURST_STOP

def single_after(w, r=50.0):
    st = {}; W.steady_terms(w, st, False, 0.0, 0.0, 0, 1.0); t = 0.0
    while t < 10.0 and not W.steady_ok(w, r, st["sfs"] + st["sts"] + st["sms"]): W.steady_terms(w, st, False, 0.0, W.TICK_S, 0, 0.0); t += W.TICK_S
    return max(t, 1.0 / (w["rpm"] / 60.0) if w.get("rpm") else 0.0)

def move_range(w, auto):
    if auto:
        r = 1.0
        while r < 300.0 and W.move_pen(w, r) >= MOVE_FIRE_MIN: r += 0.5
        return r - 0.5
    st = {}
    for _ in range(80): W.steady_terms(w, st, True, 0.0, W.TICK_S, 0, 0.0)
    r = 1.0
    while r < 300.0 and W.steady_ok(w, r, st["sms"]): r += 0.5
    return r - 0.5

def burst_len(w, r, D=None):
    fd = w.get("fire_dev"); rpm = w.get("rpm")
    if not fd or not rpm or w.get("spread_deg") is None: return None
    dm = w.get("dev_mod") or (1.0,); D = D or float(dm[0] or 1.0); cap, add, rec = (float(x) for x in fd[:3])
    p0 = W.p_hit(r, w["spread_deg"]); fs = 0.0; n = 0; gap = max(1, math.ceil(round(1.0 / (rpm / 60.0 * W.TICK_S), 3)))
    while n < 200 and W.p_hit(r, w["spread_deg"] + fs) >= BURST_STOP * p0:
        n += 1; fs = min(cap, fs + add); fs = max(0.0, fs - rec / D * gap)
    return n

def rows(mod):
    db = json.load(open(os.path.join(HERE, f"weapons_{mod}.json"))); out = {}
    for name, raw in db.items():
        if not isinstance(raw, dict) or not (raw.get("soldierCells") or raw.get("cells")) or raw.get("minDev") is None or not raw.get("roundOfFire"): continue
        w = W.model_inputs(raw); mode, src = W.fire_mode(raw); auto = mode == "auto"
        out[name] = dict(mode=f"{mode}/{src}", settle=[round(W.steady_wait_s(w, 50.0, p), 2) for p in (0, 1, 2)],
                         after=None if auto else round(single_after(w), 2), move=move_range(w, auto),
                         burst=[burst_len(w, r) for r in (25.0, 50.0, 100.0)] if auto else None)
    return out

def guns(mod):
    p = os.path.join(HERE, f"vehicles_{mod}.json")
    if not os.path.exists(p): return {}
    V = json.load(open(p)).get("vehicles") or {}; out = {}
    for vk, v in V.items():
        for s in v.get("seats") or []:
            for g in s.get("weapons") or []:
                fd = g.get("fire_dev")
                if g.get("fire_slot") != 8 or g.get("min_dev") is None or not fd or float(fd[0]) <= 0: continue
                w = dict(spread_deg=float(g["min_dev"]), fire_dev=fd, dev_mod=g.get("dev_mod") or [1.0], rpm=(g.get("rof") or 10.0) * 60.0)
                out.setdefault(g["name"], dict(burst=[burst_len(w, r) for r in (25.0, 50.0, 100.0)], min_dev=g["min_dev"], fire_dev=fd, used_by=[]))["used_by"].append(vk)
    return out

def main():
    mods = sys.argv[1:] or sorted(f[8:-5] for f in os.listdir(HERE) if f.startswith("weapons_") and f.endswith(".json"))
    base = rows("bf1942"); bg = guns("bf1942"); os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    for mod in mods:
        R = rows(mod); G = guns(mod); L = [f"DISPERSION CHECK {mod} (tools/dispcheck.py, brain rules v59z142; base = bf1942 weapon of the same name)",
                                          "weapon | mode | settle s st/cr/pr @50 m | between shots s @50 m | fires walking to m | burst rounds @25/50/100 m || base game"]
        n_auto = sum(1 for r in R.values() if r["mode"].startswith("auto")); n_data = sum(1 for r in R.values() if r["mode"].endswith("/data"))
        for name in sorted(R):
            r = R[name]; b = base.get(name)
            L.append(f"{name} | {r['mode']} | {r['settle']} | {r['after']} | {r['move']} | {r['burst']}" + (f" || {b['mode']} {b['settle']} {b['after']} {b['move']} {b['burst']}" if b and mod != "bf1942" else ""))
        L.append(""); L.append("vehicle / stationary Fire weapons with dispersion data: name | minDev | fireDev | burst rounds @25/50/100 m | vehicles || base game")
        for name in sorted(G):
            g = G[name]; b = bg.get(name)
            L.append(f"{name} | {g['min_dev']} | {g['fire_dev']} | {g['burst']} | {', '.join(sorted(set(g['used_by']))[:4])}" + (f" || {b['min_dev']} {b['fire_dev']} {b['burst']}" if b and mod != "bf1942" else ""))
        open(os.path.join(HERE, "reports", f"dispersion_{mod}.txt"), "w").write("\n".join(L) + "\n")
        print(f"{mod}: {len(R)} guns ({n_auto} automatic, mode from the mod's data for {n_data}), {len(G)} vehicle guns with dispersion data -> reports/dispersion_{mod}.txt")

if __name__ == "__main__": main()
