"""s8t347 (USER 2026-12-05: step 4 of BF42AI_review_of_DISCUSS_WITH_BURD.md - no player names stored): remove player names from the stored data
of a whole install at once (the brain also cleans replay_learned.json / human_strategy.json at their next save, brainlib/learnstore.py note).
  python tools/scrubnames.py [--dry] [--backup <dir>]     (run from anywhere; works on the BF42AI folder this file sits in)
Files (DELETE, logs, mapwork, pylib, reports folders skipped):
  */replay_learned.json   'hold' / 'arty'.'bat' player name lists -> counts, 'spots_players' -> '*'
  */replay_routes.json    route 'src' 'replay <tag> <name> <how>' -> 'replay <tag> player <how>'
  */human_strategy.json   approach routes lose 'by'
  humans_round.json       humans keyed 'P<id>', no 'name'
  rounds.jsonl            each round's 'humans' keyed 'P<id>'
Logs are not touched (the logs folder rotates; a release leaves it out). --backup copies every file it changes there first (same relative paths)."""
import json, os, shutil, sys
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from brainlib.learnstore import scrub_learned, scrub_strategy, scrub_src
SKIP = {"DELETE", "logs", "mapwork", "pylib", "reports", "__pycache__"}

def rekey(hd):
    """{'<name>#<id>': {...}} -> {'P<id>': {...}} without 'name' -> (new dict, n changed)"""
    out, n = {}, 0
    for k, v in (hd or {}).items():
        nk = k
        if "#" in k:
            pid = k.rsplit("#", 1)[1]; nk = f"P{pid}" if pid.lstrip("-").isdigit() else "P?"; n += 1
        if isinstance(v, dict) and "name" in v: v = {a: b for a, b in v.items() if a != "name"}; n += 1
        while nk in out: nk += "'"   # two players with one id in one round (a reconnect)
        out[nk] = v
    return out, n

def fix_json(fp, base):
    d = json.load(open(fp, encoding="utf-8"))
    if base == "replay_learned.json": n = scrub_learned(d)
    elif base == "human_strategy.json": n = scrub_strategy(d)
    elif base == "replay_routes.json":
        n = 0
        for r in d.get("routes") or []:
            s = scrub_src(r.get("src"))
            if s != r.get("src"): r["src"] = s; n += 1
    elif base == "humans_round.json": d["humans"], n = rekey(d.get("humans"))
    else: return None, 0
    return d, n

def main(argv):
    dry = "--dry" in argv; bk = argv[argv.index("--backup") + 1] if "--backup" in argv else None
    tot = 0
    for root, dirs, files in os.walk(HERE):
        dirs[:] = [x for x in dirs if x not in SKIP]
        for f in files:
            fp = os.path.join(root, f); rel = os.path.relpath(fp, HERE)
            try:
                if f in ("replay_learned.json", "human_strategy.json", "replay_routes.json", "humans_round.json"):
                    d, n = fix_json(fp, f); txt = None
                    if n: txt = json.dumps(d, separators=(",", ":"))
                elif f == "rounds.jsonl":
                    lines, n = [], 0
                    for line in open(fp, encoding="utf-8"):
                        s = line.rstrip("\n")
                        try: r = json.loads(s)
                        except ValueError: lines.append(s); continue
                        if isinstance(r, dict) and isinstance(r.get("humans"), dict):
                            r["humans"], m = rekey(r["humans"])
                            if m: n += m; s = json.dumps(r, separators=(",", ":"))
                        lines.append(s)
                    txt = "\n".join(lines) + "\n" if n else None
                else: continue
            except (OSError, ValueError) as e: print(f"  {rel}: skipped ({e!r})"); continue
            if not n: continue
            tot += n; print(f"  {rel}: {n} name entries {'would be ' if dry else ''}removed")
            if dry: continue
            if bk:
                dst = os.path.join(bk, rel); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copy2(fp, dst)
            tmp = fp + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as fo: fo.write(txt)
            os.replace(tmp, fp)
    print(f"scrubnames: {tot} name entries {'found' if dry else 'removed'}")
    return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
