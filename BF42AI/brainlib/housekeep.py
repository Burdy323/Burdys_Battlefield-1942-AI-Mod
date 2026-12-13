"""s8t339 HOUSEKEEPING (USER 2026-12-04, item 6: cap the logs, learned files written safely with a backup, capped).
FACTS [V BF42AI folder 2026-12-04]: logs/ 627 MB in 205 files (roundsum keeps 200 round logs by count, whatever their size); bf42runs.log 26 MB,
rounds.jsonl 0.5 MB, autobrain.log 0.1 MB grow without end (appended per run / round / start); learned files are written in place
(learnstore.save: a crash mid-write left half a file - the next start read it as empty and the learned values were lost).
RULES [D] (switch housekeep), at brain start before any learned file is read:
 LOGS     logs/ is cut to LOG_CAP_MB (oldest first; files changed in the last 10 minutes stay); the text logs of TEXT_LOGS above TRIM_MB keep their
          last TRIM_KEEP_MB (from a line start). reports/ keeps the newest KEEP_REPORTS bundles (brainlib/bundle.py).
 GUARD    every learned JSON (Maps/<key>/*.json written after the map's build.json, and the BF42AI learned files: names with 'learn', LEARNED_ROOT)
          is parsed: a good one is copied to <name>.json.bak (when the copy is older than BAK_AGE_S, files up to BAK_MAX_MB); a broken one is
          replaced by its .bak when that parses (the broken file kept as .json.bad), else set aside as .json.bad (the code starts it afresh).
 SAVE     atomic_json(path, obj): write <path>.tmp, then swap it in (learnstore.save and the s8t339 ledgers write this way)."""
import os, json, time, glob, shutil

LOG_CAP_MB, TRIM_MB, TRIM_KEEP_MB, KEEP_REPORTS = 400.0, 8.0, 2.0, 5   # [D]
BAK_AGE_S, BAK_MAX_MB = 6 * 3600.0, 20.0                              # [D]
TEXT_LOGS = ("bf42runs.log", "autobrain.log", "rounds.jsonl")
LEARNED_ROOT = ("humans_round.json", "learned_limits.json")


def atomic_json(path, obj, **kw):
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(obj, f, **kw)
    os.replace(tmp, path)


def cap_logs(here, log=print):
    d = os.path.join(here, "logs"); out = [0, 0.0]
    try: fs = [os.path.join(d, f) for f in os.listdir(d)]
    except OSError: return out
    fs = [f for f in fs if os.path.isfile(f)]
    try: fs.sort(key=os.path.getmtime)
    except OSError: return out
    tot = sum(os.path.getsize(f) for f in fs); cap = LOG_CAP_MB * 1048576.0; now = time.time()
    for f in fs:
        if tot <= cap: break
        try:
            if now - os.path.getmtime(f) < 600.0: continue
            n = os.path.getsize(f); os.remove(f); tot -= n; out[0] += 1; out[1] += n / 1048576.0
        except OSError: continue
    if out[0]: log(f"HOUSEKEEP logs/: {out[0]} oldest files removed ({out[1]:.0f} MB) - the folder is kept under {LOG_CAP_MB:.0f} MB")
    return out


def trim_text(here, log=print):
    for n in TEXT_LOGS:
        p = os.path.join(here, n)
        try:
            sz = os.path.getsize(p)
            if sz <= TRIM_MB * 1048576.0: continue
            with open(p, "rb") as f: f.seek(int(sz - TRIM_KEEP_MB * 1048576.0)); tail = f.read()
            nl = tail.find(b"\n"); tail = tail[nl + 1:] if nl >= 0 else tail
            tmp = p + ".tmp"
            with open(tmp, "wb") as f: f.write(tail)
            os.replace(tmp, p); log(f"HOUSEKEEP {n}: {sz / 1048576.0:.1f} MB -> its last {len(tail) / 1048576.0:.1f} MB")
        except OSError: continue


def _learned(here, lvl, root=True):
    fs = []
    if lvl and os.path.isdir(lvl):
        try: tb = os.path.getmtime(os.path.join(lvl, "build.json"))
        except OSError: tb = None
        for f in glob.glob(os.path.join(lvl, "*.json")):
            b = os.path.basename(f)
            if b.startswith("build"): continue
            try:
                if tb is None or os.path.getmtime(f) > tb + 60.0: fs.append(f)
            except OSError: pass
    if not root: return fs
    for f in glob.glob(os.path.join(here, "*.json")):
        b = os.path.basename(f).lower()
        if "learn" in b or b in LEARNED_ROOT: fs.append(f)
    return fs


def guard(here, lvl, log=print, root=True):
    """root: the BF42AI folder's learned files too (bf42brain guards those at its very start, before blast_learned.json is read, and the map's
    files once the level is known)"""
    n_ok = n_bak = n_fix = n_bad = 0; now = time.time()
    for f in _learned(here, lvl, root):
        bak = f + ".bak"
        try:
            if os.path.getsize(f) > BAK_MAX_MB * 1048576.0: continue
            ok = True
            try:
                with open(f) as fh: json.load(fh)   # the way the brain's loaders read them (json.load(open(path)))
            except UnicodeDecodeError: continue      # not ours to judge - left alone
            except ValueError: ok = False
            if ok:
                n_ok += 1
                if not os.path.exists(bak) or now - os.path.getmtime(bak) > BAK_AGE_S: shutil.copy2(f, bak); n_bak += 1
                continue
            good_bak = False
            if os.path.exists(bak):
                try:
                    with open(bak) as fh: json.load(fh)
                    good_bak = True
                except (ValueError, OSError): good_bak = False
            os.replace(f, f[:-5] + ".json.bad") if f.endswith(".json") else None
            if good_bak: shutil.copy2(bak, f); n_fix += 1; log(f"HOUSEKEEP {os.path.basename(f)} was broken (a write cut short?) - restored from its backup ({time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(bak)))}); the broken file kept as .json.bad")
            else: n_bad += 1; log(f"HOUSEKEEP {os.path.basename(f)} was broken and has no good backup - set aside as .json.bad (its learning starts afresh)")
        except OSError: continue
    log(f"HOUSEKEEP {'BF42AI' if not lvl else 'map' if not root else ''} learned files: {n_ok} good ({n_bak} backed up), {n_fix} restored from backup, {n_bad} set aside".replace("  ", " "))
    return n_fix, n_bad


def cap_reports(here):
    try: fs = sorted(glob.glob(os.path.join(here, "reports", "bundle_*.zip")), key=os.path.getmtime)
    except OSError: return
    for f in fs[:-KEEP_REPORTS]:
        try: os.remove(f)
        except OSError: pass


def run(here, lvl, log=print, root=True):
    for fn in (lambda: cap_logs(here, log), lambda: trim_text(here, log), lambda: guard(here, lvl, log, root), lambda: cap_reports(here)):
        try: fn()
        except Exception as e: log(f"HOUSEKEEP step failed {e!r}")
