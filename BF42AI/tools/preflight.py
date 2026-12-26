"""s8t479 PREFLIGHT (USER 2026-12-20, item 5 of the 'six' review): is the mod ready for a test round of <map>?

    py tools\\preflight.py [map key or part of its name] [--all]

Several test rounds were judged on the wrong data: s8t475 (the MAPGEN 51/52 build finished mid-round, the round ran on the old map),
s8t366 (the wading cost was not live: built mid-round), s8t336 (six Foy rounds before the slow build finished). This prints one line per check
(OK / WARN / FAIL) and READY / NOT READY at the end. Reads only; starts nothing. Exit code 0 = READY, 1 = NOT READY, 2 = bad arguments.

Checks: the game / a map build / a sim running, map build state (brainlib.mapauto.status: fast / slow done, generator current, archives
unchanged, build lock), mod data generator (modwork/<mod>/modgen.json gen vs tools/modgen.py GEN_VER), switches.txt parses and no test-row
switch left set (airtest / ferrytest / ...), BF42AI.dll present + its version mark, bundled Python, free space on C:, replay recording on.
With --all: the map state table of every map in Maps\\ (no per-map READY)."""
import json, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "tools"))
TEST_ROW_SWITCHES = ("airtest", "ferrytest", "ladtest", "climbtest", "gototest", "navtest", "simtest", "seattest")   # rows that drive a test, not a game
C_MIN_GB = 8.0   # the sim guard's start floor (ARCHITECTURE.md session settings)


def _procs():
    try: out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=20).stdout.lower()
    except (OSError, subprocess.SubprocessError): return None
    return out


def _gen(path, name):
    try:
        m = re.search(rf"^{name}\s*=\s*(\d+)", open(path, encoding="utf-8", errors="replace").read(), re.M)
        return int(m.group(1)) if m else None
    except OSError: return None


def find_key(arg):
    keys = sorted(d for d in os.listdir(os.path.join(HERE, "Maps")) if os.path.isdir(os.path.join(HERE, "Maps", d)))
    if arg in keys: return arg, keys
    hit = [k for k in keys if arg.lower() in k.lower()]
    return (hit[0] if len(hit) == 1 else None), (hit or keys)


def map_checks(key):
    """[(level, text)] for one map; level 'OK' / 'WARN' / 'FAIL'"""
    from brainlib import mapauto
    out = []; d = os.path.join(HERE, "Maps", key)
    try: bj = json.load(open(os.path.join(d, "build.json")))
    except (OSError, ValueError): bj = None
    mod = (bj or {}).get("mod")
    cur = None
    try:
        idx = json.load(open(os.path.join(HERE, "levels_index.json"))).get("levels", {})
        lvl = (bj or {}).get("level") or key
        ent = idx.get(f"{mod}|{lvl}") if mod else None
        if ent is None: ent = next((v for k_, v in idx.items() if k_.split("|", 1)[-1].lower() == key.lower()), None)
        if ent: cur = {"archives": ent.get("archives")}
    except (OSError, ValueError): pass
    try: st = mapauto.status(HERE, key, cur)
    except Exception as e: return [("FAIL", f"map {key}: status check failed {e!r}")]
    gen_now = mapauto.mapgen_ver(HERE)
    if bj is None and st.get("fast"): out.append(("WARN", f"map {key}: hand-built (no build.json) - map-build fixes never reach it"))
    elif bj is None: out.append(("FAIL", f"map {key}: never built - it builds at the next start; that round runs on the game's own AI"))
    else:
        out.append(("OK" if int(bj.get("gen") or 0) >= gen_now else "FAIL", f"map {key}: generator {bj.get('gen')} (current {gen_now})" + ("" if int(bj.get("gen") or 0) >= gen_now else " - a background rebuild starts at the next start and lands MID-ROUND: start the map once, let the build finish, then test")))
    out.append(("OK" if st["fast"] else "FAIL", f"map {key}: fast part {'done' if st['fast'] else 'NOT done'}"))
    out.append(("OK" if st["slow"] else "FAIL", f"map {key}: slow part {'done' if st['slow'] else 'NOT done'} (decks, building map, audits)"))
    if st.get("old_gen") and bj is not None and int(bj.get("gen") or 0) >= gen_now: out.append(("FAIL", f"map {key}: a step of the current generator is missing (old_gen) - it is redone at the next start"))
    if st.get("stale"): out.append(("FAIL", f"map {key}: the level archive changed since the build - rebuilt at the next start"))
    if cur is None: out.append(("WARN", f"map {key}: not in levels_index.json - archive change not checked"))
    if mapauto.running(HERE, key): out.append(("FAIL", f"map {key}: a build is RUNNING (Maps/{key}/build.lock fresh) - wait for it"))
    if st.get("error"): out.append(("WARN", f"map {key}: last build error {str(st['error'])[:160]}"))
    if mod:
        try: mg = json.load(open(os.path.join(HERE, "modwork", mod, "modgen.json"))).get("gen")
        except (OSError, ValueError): mg = None
        gv = _gen(os.path.join(HERE, "tools", "modgen.py"), "GEN_VER")
        out.append(("OK" if mg is not None and gv is not None and mg >= gv else "FAIL", f"mod {mod}: mod data generator {mg} (current {gv})" + ("" if mg is not None and gv is not None and mg >= gv else " - regenerated at the next start")))
        try:   # s8t479 role census (tools/rolecensus.py): what the brain believes this mod's vehicles are
            import rolecensus
            rows_, flags_ = rolecensus.census(mod)
            out.append(("OK" if not flags_ else "WARN", f"mod {mod}: role census {len(rows_)} vehicles, {len(flags_)} flag(s)" + ("" if not flags_ else ": " + "; ".join(f"{f[0]} {f[1]}" for f in flags_[:4]) + " (py tools\\rolecensus.py " + mod + ")")))
        except Exception as e: out.append(("WARN", f"mod {mod}: role census not run ({e!r:.80})"))
    return out


def global_checks(procs):
    out = []
    if procs is None: out.append(("WARN", "process list unreadable"))
    else:
        if "bf1942.exe" in procs: out.append(("WARN", "BF1942.exe is running - a change installed now is live only from the next brain start"))
        if "bf1942_w32ded.exe" in procs or "bf1942_lnxded" in procs: out.append(("WARN", "a dedicated server is running"))
    sims = os.path.join(HERE, "tools", "sim", "simguard.log")
    try:
        last = open(sims, encoding="utf-8", errors="replace").read().strip().splitlines()[-1:]
        if last and "start" in last[0].lower() and "end" not in last[0].lower(): out.append(("WARN", f"sim guard's last line looks like a running sim: {last[0][:120]}"))
    except OSError: pass
    try:
        from brainlib import switches as sw
        vals = sw.values()
        out.append(("OK" if vals else "FAIL", f"switches.txt: {len(vals)} switches read, {sum(1 for v in vals.values() if v == '0')} off"))
        left = [k for k in TEST_ROW_SWITCHES if vals.get(k, "").strip() not in ("", "0")]
        out.append(("FAIL" if left else "OK", "test-row switches set: " + ", ".join(f"{k} = {vals[k][:40]}" for k in left) if left else "no test-row switch set"))
        odd = [k for k, v in vals.items() if v not in ("0", "1") and k not in TEST_ROW_SWITCHES and not k.startswith(("autobrain", "hotkeys")) and not re.fullmatch(r"-?[0-9.]+", v)]
        if odd: out.append(("WARN", f"{len(odd)} switches with text values (check they are meant): " + ", ".join(odd[:8])))
    except Exception as e: out.append(("FAIL", f"switches.txt unreadable {e!r}"))
    dll = os.path.join(HERE, "BF42AI.dll")
    try:
        data = open(dll, "rb").read(); vs = sorted(set(re.findall(rb"v1\d\d[a-z]{1,2}(?= )", data)))
        out.append(("OK", f"BF42AI.dll {len(data)} bytes, version marks {', '.join(v.decode() for v in vs[-2:]) or '?'}"))
    except OSError: out.append(("FAIL", "BF42AI.dll missing"))
    py = os.path.join(HERE, "python", "python.exe")
    out.append(("OK" if os.path.exists(py) else "WARN", "bundled Python " + ("present" if os.path.exists(py) else "missing (the brain falls back to an installed Python)")))
    try:
        free = shutil.disk_usage("C:\\").free / 2 ** 30
        out.append(("OK" if free >= C_MIN_GB else "WARN", f"C: {free:.1f} GB free" + ("" if free >= C_MIN_GB else f" (< {C_MIN_GB} GB: logs / sims may stop)")))
    except OSError: pass
    try:
        ini = open(os.path.join(GAME, "bf42++.ini"), encoding="utf-8", errors="replace").read()
        on = re.search(r"^\s*recordReplays\s*=\s*(on|1|true)\s*$", ini, re.M | re.I) is not None
        out.append(("OK" if on else "WARN", "replay recording " + ("on" if on else "OFF (bf42++.ini recordReplays) - the round cannot be traced from a replay")))
    except OSError: out.append(("WARN", "bf42++.ini not found - replay recording unknown"))
    hf = os.path.join(HERE, "HANDOFF.md")
    try:
        heads = [l for l in open(hf, encoding="utf-8", errors="replace") if re.match(r"## s8t\d+", l)]   # entries are not in file order: newest = highest number
        if heads: out.append(("OK", "last HANDOFF entry: " + max(heads, key=lambda l: int(re.match(r"## s8t(\d+)", l).group(1))).strip()[3:110]))
    except OSError: pass
    return out


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if "--all" in argv:
        from brainlib import mapauto
        keys = sorted(d for d in os.listdir(os.path.join(HERE, "Maps")) if os.path.isdir(os.path.join(HERE, "Maps", d)) and not d.startswith("_"))
        for k in keys:
            bad = [t for lv, t in map_checks(k) if lv == "FAIL"]
            print(f"{'ready' if not bad else 'NOT  '} {k}" + ("" if not bad else "  <- " + "; ".join(b.split(': ', 1)[-1][:70] for b in bad[:2])))
        return 0
    res = global_checks(_procs())
    if args:
        key, cands = find_key(args[0])
        if key is None:
            print(f"map '{args[0]}' not found or not unique: {', '.join(cands[:12])}"); return 2
        res += map_checks(key)
    for lv, t in res: print(f"{lv:4} {t}")
    bad = [t for lv, t in res if lv == "FAIL"]
    print("READY" if not bad else f"NOT READY ({len(bad)} problem{'s' if len(bad) > 1 else ''})")
    if not args: print("(no map named: only the general checks ran - name the map you will test)")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
