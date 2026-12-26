"""s8t479 SOAK: unattended bot-only rounds on the dedicated server, then one digest of what went wrong (USER 2026-12-20 'work through all six',
item 4; the first run is done together with the user).

    py tools\\soak.py plan <mod> <level> [<level> ...] [--rounds N] [--minutes M] [--players P]
    py tools\\soak.py status
    py tools\\soak.py start                 (the server files' own start: BF42AI\\server\\files\\setup.py start, no pause)
    py tools\\soak.py stop                  (ends the BF1942_w32ded.exe this soak started - by its process id)
    py tools\\soak.py digest [--all]        -> reports\\soak_<plan time>.md (+ printed summary)
    py tools\\soak.py restore               (puts the map list / server settings / start_options back)

WHY [V HANDOFF s8t460-s8t478]: the sim cannot show turret headings, DLL row mix-ups, real plane physics or mounted-gun hits, so every one of
those bugs waited for a user test round. A dedicated server runs the REAL game with BF42AI bots and no player. The live watchdog
(brainlib/watchdog.py), the assumption checks (brainlib/assume.py) and the round report (tools/roundreport.py) then say where bots made no
progress and which 'facts' broke. Bot-only rounds cannot show anything that needs a player (boarding the player's vehicle, player orders).

plan: backs up Mods\\bf1942\\Settings\\maplist.con + ServerSettings.con and server\\server_switches.txt into server\\soak_backup\\, writes a
Co-op map list (bots on every map) with each level `--rounds` times, the time limit `--minutes` (game.serverGameTime), the player count
(bots fill up to it), start_options +game <mod>, and records the plan in server\\soak_state.json. Nothing starts.
digest: every brain round log closed since the plan (logs\\bf42brain_*_prev.log.gz) plus the live bf42brain.log, through roundreport.analyse:
per level the rounds, red flags, broken assumptions, stale-data rounds, and the watchdog's places merged over all rounds by bot-seconds.
Rules kept: one game process at a time (no sims, no BF1942.exe while it runs), C: free >= 8 GB (preflight's floor), never while the user plays."""
import collections, glob, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); GAME = os.path.dirname(HERE)
SRV = os.path.join(HERE, "server"); STATE = os.path.join(SRV, "soak_state.json"); BACK = os.path.join(SRV, "soak_backup")
SETTINGS = os.path.join(GAME, "Mods", "bf1942", "Settings")   # an expansion / FH has no Settings folder of its own (server/files/setup.py maps)
FILES = {"maplist.con": os.path.join(SETTINGS, "maplist.con"), "ServerSettings.con": os.path.join(SETTINGS, "ServerSettings.con"),
         "server_switches.txt": os.path.join(SRV, "server_switches.txt")}
sys.path.insert(0, os.path.join(HERE, "tools")); sys.path.insert(0, HERE)


def _state():
    try: return json.load(open(STATE))
    except (OSError, ValueError): return None


def _set_line(text, key, value, prefix=""):
    """replace 'key value' (con) / 'key = value' (switches) keeping the rest; append when missing"""
    pat = re.compile(rf"^({re.escape(key)})(\s*=?\s*)([^#\r\n]*?)(\s*#.*)?$", re.M)
    if pat.search(text): return pat.sub(lambda m: f"{m.group(1)}{m.group(2)}{value}" + (("   " + m.group(4).strip()) if m.group(4) else ""), text, count=1)
    return text.rstrip("\n") + f"\n{prefix}{key}{' = ' if prefix == '' and key.islower() and '.' not in key else ' '}{value}\n"


def _running():
    try: out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=20).stdout.lower()
    except (OSError, subprocess.SubprocessError): return None
    return {"server": "bf1942_w32ded.exe" in out, "game": "bf1942.exe" in out}


def level_name(mod, name):
    """the level's archive name in the mod or bf1942 (any case; our Maps folders' 'FH_' in front is taken off), None = no such level.
    s8t490 [V 12-21 07:08]: planned with 'FH_Omaha_Charlie-Sector-1944' the server stood 3 minutes at a 'Level init.con file not found' window"""
    have = {}
    for m in (mod, "bf1942"):
        for f in glob.glob(os.path.join(GAME, "Mods", m, "Archives", "bf1942", "levels", "*.rfa")): have.setdefault(os.path.basename(f)[:-4].lower(), os.path.basename(f)[:-4])
    k = name.lower(); return have.get(k) or (have.get(k[len(mod) + 1:]) if k.startswith(mod.lower() + "_") else None)


def plan(argv):
    if len(argv) < 2: print("plan <mod> <level> [<level> ...] [--rounds N] [--minutes M] [--players P]"); return 2
    mod = argv[0]; levels = []; rounds, minutes, players = 2, 15, None; a = argv[1:]
    while a:
        k = a.pop(0)
        if k == "--rounds": rounds = int(a.pop(0))
        elif k == "--minutes": minutes = int(a.pop(0))
        elif k == "--players": players = int(a.pop(0))
        else: levels.append(k)
    st = _state()
    if st and not st.get("restored"): print("A soak plan is already in place - 'restore' it first (or 'digest' it)."); return 1
    real = [level_name(mod, lv) for lv in levels]
    if None in real: print("No such level in the mod: " + ", ".join(lv for lv, q in zip(levels, real) if q is None)); return 2
    levels = real; r = _running()
    if r and (r["server"] or r["game"]): print("BF1942 / the dedicated server is running - close it first."); return 1
    os.makedirs(BACK, exist_ok=True)
    for n, p in FILES.items():
        if os.path.exists(p): shutil.copy2(p, os.path.join(BACK, n))
    ml = [f"game.addLevel {lv} GPM_COOP {mod}" for lv in levels for _ in range(max(1, rounds))]
    ml.append(f"game.setCurrentLevel {levels[0]} GPM_COOP {mod}")
    open(FILES["maplist.con"], "w", newline="\r\n").write("\n".join(ml) + "\n")
    ss = open(FILES["ServerSettings.con"], errors="replace").read()
    ss = _set_line(ss, "game.serverGameTime", str(minutes)); ss = _set_line(ss, "game.serverNumberOfRounds", "1")
    if players: ss = _set_line(ss, "game.serverMaxPlayers", str(players))
    open(FILES["ServerSettings.con"], "w", newline="\r\n").write(ss.replace("\r\n", "\n"))
    sw = open(FILES["server_switches.txt"], encoding="utf-8", errors="replace").read()
    sw = _set_line(sw, "start_options", f"+game {mod}")
    open(FILES["server_switches.txt"], "w", encoding="utf-8", newline="\n").write(sw)
    json.dump(dict(planned=time.time(), when=time.strftime("%Y-%m-%d %H:%M"), mod=mod, levels=levels, rounds=rounds, minutes=minutes, players=players, pid=None, restored=False),
              open(STATE, "w"), indent=1)
    print(f"Soak planned: {mod} {', '.join(levels)} x{rounds}, {minutes} min each, Co-op (bots on every map); backups in {BACK}.")
    print("Before 'start': py tools\\preflight.py <level> for each level (map data built and current), nobody playing, no sim running.")
    return 0


def status(argv):
    st = _state(); r = _running()
    print(json.dumps(st, indent=1) if st else "no soak plan"); print(f"processes: {r}")
    return 0


C_GB = 8.0   # s8t500: was only a line in the notes; on 2026-12-22 14:29 a start with 6.6 GB free went through (the page file had just grown to 8.3 GB)


def _c_free_gb(): return shutil.disk_usage("C:\\").free / 2 ** 30


OWN_GB = 0.5   # s8t500: a round writes about 100 MB beside the server; on 2026-12-22 15:10 another program had filled this drive to the last byte in the middle of a round


def _own_free_gb(): return shutil.disk_usage(os.path.dirname(os.path.abspath(__file__))).free / 2 ** 30


def start(argv):
    st = _state()
    if not st or st.get("restored"): print("no soak plan - 'plan' first"); return 1
    r = _running()
    if r and r["game"]: print("BF1942.exe is running - the soak needs the game closed."); return 1
    free = _c_free_gb()
    if free < C_GB: print(f"drive C: has {free:.1f} GB free, a server start needs {C_GB:.0f} GB - not started (the page file grows while the memory is reserved; it shrinks again later)."); return 1
    own = _own_free_gb()
    if own < OWN_GB: print(f"the drive of BF42AI has {own:.2f} GB free, a round needs {OWN_GB} GB for its logs - not started."); return 1
    before = set(_pids())
    env = dict(os.environ); env["BF42_NOPAUSE"] = "1"
    py = os.path.join(HERE, "python", "python.exe"); py = py if os.path.exists(py) else sys.executable
    rc = subprocess.run([py, "-B", os.path.join(SRV, "files", "setup.py"), "start"], env=env).returncode
    new = [p for p in _pids() if p not in before]
    st["pid"] = new[0] if new else None; st["started"] = time.time(); json.dump(st, open(STATE, "w"), indent=1)
    print(f"server start returned {rc}; dedicated server pid {st['pid']}")
    return rc


def _pids():
    try: out = subprocess.run(["tasklist", "/fi", "imagename eq BF1942_w32ded.exe", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError): return []
    return [int(m) for m in re.findall(r'"BF1942_w32ded\.exe","(\d+)"', out, re.I)]


def _ded_procs():
    """[(pid, parent pid, start time (epoch s), started with +restart)] of every BF1942_w32ded.exe (the parent pid stays recorded after the parent exited)"""
    try: out = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process -Filter \"Name='BF1942_w32ded.exe'\" | "
                               "ForEach-Object { '{0} {1} {2} {3}' -f $_.ProcessId, $_.ParentProcessId, "
                               "[int64](($_.CreationDate.ToUniversalTime() - [datetime]'1970-01-01').TotalSeconds), [int]($_.CommandLine -match '\\+restart 1') }"],
                              capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError): return []
    return [tuple(int(x) for x in l.split()) for l in out.splitlines() if len(l.split()) == 4 and l.replace(" ", "").isdigit()]


def current(st, procs=None):
    """this soak's live server: follow() from the last pid we know; when a middle link already exited (soak 2026-12-20 10:10: 32756 -> 14552
    -> 27712 with 14552 gone, so 32756 had no living child), the ONLY server started with +restart after this soak's start. Saves what it finds."""
    procs = _ded_procs() if procs is None else procs
    pid = follow(st.get("pid"), procs)
    if pid is None and st.get("started"):
        c = [p[0] for p in procs if len(p) >= 4 and p[3] and p[2] >= st["started"] - 5]
        pid = c[0] if len(c) == 1 else None
    if pid is not None and pid != st.get("pid"):
        st.setdefault("restarts", []).append(pid); st["pid"] = pid
    return pid


def follow(pid, procs=None):
    """the live server of this soak: the started pid, or - FACT [V soak 2026-12-20 09:54, ARCHITECTURE 'restarts its own process at every
    map change'] - the process it started with +restart 1 at the map change (parent = the old pid), followed down the chain. None = none."""
    procs = _ded_procs() if procs is None else procs; live = {p[0] for p in procs}; kids = {}
    for p in procs: kids.setdefault(p[1], []).append(p[0])
    seen = set()
    while pid and pid not in live and pid not in seen:
        seen.add(pid); pid = (kids.get(pid) or [None])[0]
    return pid if pid in live else None


def stop(argv):
    st = _state() or {}; pid = current(st)
    if not pid: print("no dedicated server started by this soak is running"); return 0
    json.dump(st, open(STATE, "w"), indent=1)
    subprocess.run(["taskkill", "/pid", str(pid)], capture_output=True)
    time.sleep(5)
    if pid in _pids(): subprocess.run(["taskkill", "/f", "/pid", str(pid)], capture_output=True)
    print(f"stopped the dedicated server pid {pid}"); return 0


def restore(argv):
    st = _state()
    if not st: print("no soak plan"); return 0
    r = _running()
    if r and r["server"]: print("the dedicated server is running - 'stop' it first"); return 1
    for n, p in FILES.items():
        b = os.path.join(BACK, n)
        if os.path.exists(b): shutil.copy2(b, p)
    st["restored"] = True; json.dump(st, open(STATE, "w"), indent=1)
    print("map list, server settings and server_switches.txt put back"); return 0


WTOP = re.compile(r"^(\w+) (\w+) (\S+) at \((-?\d+),(-?\d+)\) (\d+) episodes (\d+) bot-s")


def _name_t(p):
    """epoch time in a round log's name (bf42brain_YYYYmmdd_HHMMSS_...); the file time when the name has none"""
    m = re.search(r"bf42brain_(\d{8}_\d{6})", os.path.basename(p))
    try: return time.mktime(time.strptime(m.group(1), "%Y%m%d_%H%M%S")) if m else os.path.getmtime(p)
    except (ValueError, OverflowError): return os.path.getmtime(p)


def digest(argv):
    import roundreport as RR
    st = _state() or {}; t0 = 0.0 if "--all" in argv or not st else st.get("planned", 0.0) - 60
    # FACT [V soak 2026-12-20]: a round the brain closes itself is saved by roundsum as bf42brain_<t>_r<n>.log.gz; a round cut by the server's
    # own restart at the map change is saved as ..._prev.log.gz by the next brain's start (core.py) - both are rounds of this soak
    # the file time is NOT the round's: the soak's first brain start renamed the user's last game log (bf42brain_20261219_235311_prev) at 09:38 -
    # the name carries the log's own last write (core.py / roundsum.py), so that is what is compared
    logs = sorted({p for pat in ("bf42brain_*_prev.log.gz", "bf42brain_*_r*.log.gz") for p in glob.glob(os.path.join(HERE, "logs", pat)) if _name_t(p) >= t0})
    live = os.path.join(HERE, "bf42brain.log")
    if os.path.exists(live) and os.path.getmtime(live) >= t0: logs.append(live)
    if not logs: print("no round logs since the plan"); return 1
    lv = collections.defaultdict(lambda: dict(rounds=0, minutes=0.0, flags=collections.Counter(), flag_ev={}, assume=collections.Counter(), stale=0, wd=collections.Counter(), wd_eps=collections.Counter(), exc=0))
    for p in logs:
        try: r = RR.analyse(p, HERE)
        except Exception as e: print(f"{os.path.basename(p)}: report failed {e!r}"); continue
        if not r.level and p == live: continue   # s8t480: the live log of a brain that only started (the server's restart after the last round) - no round
        L = lv[r.level or "?"]; L["rounds"] += 1
        try: L["minutes"] += float((r.sec.get("round", {}).get("level / minutes / winner") or "").split(" / ")[1])
        except (IndexError, ValueError): pass
        for f in r.flags:
            L["flags"][f"{f['area']}: {f['text'][:110]}"] += 1; L["flag_ev"].setdefault(f"{f['area']}: {f['text'][:110]}", f["evidence"][:3])
            if f["area"] == "assumptions":
                for e in f["evidence"]: L["assume"][e[:160]] += 1
            if f["area"] == "data": L["stale"] += 1
            if f["area"] == "health": L["exc"] += 1
        for k, v in (r.sec.get("watchdog") or {}).items():
            m = WTOP.match(str(v)) if k.startswith("top") else None
            if m:
                key = f"{m.group(1)} {m.group(2)} {m.group(3)} at ({m.group(4)},{m.group(5)})"; L["wd"][key] += int(m.group(7)); L["wd_eps"][key] += int(m.group(6))
    name = time.strftime("%Y%m%d_%H%M", time.localtime(st.get("planned", time.time())))
    plan_ = f"Plan: {st.get('mod')} {', '.join(st.get('levels') or [])} x{st.get('rounds')} ({st.get('minutes')} min)" if st and "--all" not in argv else "All round logs (no soak plan)"
    out = [f"# BF42AI soak digest {name}", "", f"{plan_}; {len(logs)} round logs read.", ""]
    for level, L in sorted(lv.items()):
        out += [f"## {level}: {L['rounds']} rounds, {L['minutes']:.0f} min", ""]
        if L["stale"]: out.append(f"- **{L['stale']} round(s) ran on OLD map data** - map changes were not live there.")
        if L["exc"]: out.append(f"- {L['exc']} round(s) with exceptions / health flags.")
        if L["wd"]:
            out += ["", "Watchdog places (all rounds, by bot-seconds):", "", "| pattern | kind | label | place | episodes | bot-s |", "|---|---|---|---|---|---|"]
            for k, s in L["wd"].most_common(15):
                pat, kind, lab, place = k.split(" ", 3); out.append(f"| {pat} | {kind} | {lab} | {place[3:]} | {L['wd_eps'][k]} | {s} |")
        if L["assume"]:
            out += ["", "Broken assumptions:", ""] + [f"- {k} (x{n})" for k, n in L["assume"].most_common(10)]
        if L["flags"]:
            out += ["", "Red flags (rounds):", ""] + [f"- {k} (x{n})" for k, n in L["flags"].most_common(20)]
        out.append("")
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    dst = os.path.join(HERE, "reports", f"soak_{name}.md"); open(dst, "w", encoding="utf-8", newline="\n").write("\n".join(out) + "\n")
    print("\n".join(out[:60])); print(f"\n-> {dst}")
    return 0


def main(argv):
    cmds = dict(plan=plan, status=status, start=start, stop=stop, digest=digest, restore=restore)
    if not argv or argv[0] not in cmds: print(__doc__); return 2
    return cmds[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
