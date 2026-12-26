"""s8t479 SWITCH RETIREMENT (USER 2026-12-20 'work through all six', item 6: fewer rules): which switches are settled and can leave switches.txt.

    py tools\\swretire.py [--age N]                 report -> reports\\swretire.txt (nothing changes)
    py tools\\swretire.py --apply name [name ...]   moves those switches' lines to switches_retired.txt
    py tools\\swretire.py --restore name [...]      puts them back into switches.txt

FACT [V brainlib/switches.py raw/flag]: a switch with no switches.txt line (and no old <name>.txt) takes the code's default, and every rule's
default is on (work method: 'default 1, 0 = old behaviour'). So retiring = moving the line out; the brain behaves exactly as with '= 1', and
putting the line back (with 0) brings the old behaviour back - no code change, nothing deleted.
A CANDIDATE [D] has: value exactly 1; every brain read is flag(..)/_flag(..) with the literal default True; no other kind of read (raw / has /
rows / values().get); NOT read by the DLL (bf42ai.c swGet - its default for a missing line is its own); no old <name>.txt; not a test row;
and neither HANDOFF.md nor an s8t tag in its own switches.txt comment names it within --age sessions (default 30) - long played since.
The retired names stay listed in switches_retired.txt (tests/test_static.py accepts a read switch that is there)."""
import collections, glob, os, re, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SW = os.path.join(HERE, "switches.txt"); RET = os.path.join(HERE, "switches_retired.txt")
TEST_ROWS = {"airtest", "ferrytest", "ladtest", "climbtest", "gototest", "navtest", "simtest", "seattest"}
BRAIN = [os.path.join(HERE, "bf42brain.py")] + sorted(glob.glob(os.path.join(HERE, "brainlib", "*.py")))
TOOLS = sorted(glob.glob(os.path.join(HERE, "tools", "*.py")))


def switch_lines(path=SW):
    """name -> (line index, value) for the active lines"""
    out = {}
    for n, l in enumerate(open(path, encoding="utf-8-sig").read().split("\n")):
        s = l.split("#", 1)[0]
        if l.lstrip().startswith("#") or "=" not in s: continue
        k, v = s.split("=", 1); k = k.strip().lower()
        if k: out.setdefault(k, []).append((n, v.strip()))
    return out


def reads():
    """name -> Counter of read kinds over the brain + tools ('flagT' = flag(name, True), 'flagX' = any other default, 'other')"""
    r = collections.defaultdict(collections.Counter)
    for f in BRAIN + TOOLS:
        t = open(f, encoding="utf-8").read()
        for m in re.finditer(r"""\b_?flag\(\s*["']([a-z0-9_]+)["']\s*,\s*([^)]*)\)""", t): r[m.group(1)]["flagT" if m.group(2).strip() == "True" else "flagX"] += 1
        for m in re.finditer(r"""\b(?:raw|has|rows|set_value)\(\s*["']([a-z0-9_]+)["']""", t): r[m.group(1)]["other"] += 1
        for m in re.finditer(r"""values\(\)\.get\(\s*["']([a-z0-9_]+)["']""", t): r[m.group(1)]["other"] += 1
    return r


def dll_names():
    try: t = open(os.path.join(HERE, "bf42ai.c"), encoding="latin-1").read()
    except OSError: return None
    return set(re.findall(r'swGet\(\s*"([a-z0-9_]+)"', t))


def last_mention(names):
    """name -> newest s8t session whose HANDOFF.md entry names it (whole word); entries are not in file order"""
    last = {}; cur = 0; pats = {n: re.compile(rf"\b{re.escape(n)}\b", re.I) for n in names}
    for l in open(os.path.join(HERE, "HANDOFF.md"), encoding="utf-8", errors="replace"):
        m = re.match(r"^## s8t(\d+)", l)
        if m: cur = int(m.group(1))
        if not cur: continue
        for n, p in pats.items():
            if cur > last.get(n, 0) and p.search(l): last[n] = cur
    return last, cur


def own_tags(path=SW):
    """name -> newest s8t tag on its own line or the comment lines straight above it (a switch added this session has no HANDOFF entry yet:
    s8t479 review - wdog / assume / lease were candidates until the s8t479 entry was written)"""
    L = open(path, encoding="utf-8-sig").read().split("\n"); out = {}
    for k, rows in switch_lines(path).items():
        n = rows[-1][0]; txt = [L[n]]; i = n - 1
        while i >= 0 and L[i].lstrip().startswith("#"): txt.append(L[i]); i -= 1
        tags = [int(x) for x in re.findall(r"\bs8t(\d+)", " ".join(txt))]
        if tags: out[k] = max(tags)
    return out


def candidates(age=30, path=SW):
    sl = switch_lines(path); rd = reads(); dll = dll_names(); lm, _ = last_mention(sl)
    for k, s in own_tags(path).items(): lm[k] = max(lm.get(k, 0), s)
    newest = max(lm.values() or [0])
    why = collections.Counter(); cands = []
    for k, rows in sorted(sl.items()):
        v = rows[-1][1]
        if len(rows) > 1: why["duplicate line"] += 1; continue
        if v != "1": why["value not 1"] += 1; continue
        if k in TEST_ROWS: why["test row"] += 1; continue
        if dll is None or k in dll: why["read by the DLL"] += 1; continue
        c = rd.get(k, collections.Counter())
        if not c["flagT"]: why["no flag(name, True) read in the brain"] += 1; continue
        if c["flagX"] or c["other"]: why["read with another default / raw"] += 1; continue
        if os.path.exists(os.path.join(HERE, k + ".txt")): why["old <name>.txt exists"] += 1; continue
        if newest - lm.get(k, 0) < age: why[f"named in HANDOFF (or tagged) within {age} sessions"] += 1; continue
        cands.append((k, lm.get(k, 0), c["flagT"]))
    return cands, why, newest, len(sl)


def _move(names, src, dst, header=None):
    lines = open(src, encoding="utf-8-sig").read().split("\n"); keep = []; moved = []; want = {n.lower() for n in names}
    for l in lines:
        s = l.split("#", 1)[0]
        k = s.split("=", 1)[0].strip().lower() if "=" in s and not l.lstrip().startswith("#") else None
        if k in want:
            while keep and keep[-1].lstrip().startswith("#") and re.search(rf"\b{re.escape(k)}\b", keep[-1]): moved.append(keep.pop())   # its own comment lines above
            moved.append(l); want.discard(k)
        else: keep.append(l)
    if want: print(f"not found in {os.path.basename(src)}: {sorted(want)}")
    if not moved: return 0
    open(src, "w", encoding="utf-8", newline="\n").write("\n".join(keep))
    old = open(dst, encoding="utf-8").read() if os.path.exists(dst) else (header or "")
    open(dst, "w", encoding="utf-8", newline="\n").write(old.rstrip("\n") + "\n" + "\n".join(moved) + "\n")
    return len([m for m in moved if not m.lstrip().startswith("#")])


HEADER = ("# BF42AI retired switches (tools/swretire.py, s8t479): settled rules, ON as their code default. The brain does NOT read this file.\n"
          "# To switch one off again: copy its line back into switches.txt with 0 (or: py tools\\swretire.py --restore <name>).\n")


def main(argv):
    if argv[:1] == ["--apply"]:
        ok = {c[0] for c in candidates()[0]}; bad = [n for n in argv[1:] if n.lower() not in ok]
        if bad: print(f"not candidates (see the report): {bad}"); return 1
        print(f"retired {_move(argv[1:], SW, RET, HEADER)} switch(es) -> {RET}"); return 0
    if argv[:1] == ["--restore"]:
        print(f"restored {_move(argv[1:], RET, SW)} switch(es) into switches.txt"); return 0
    age = int(argv[argv.index("--age") + 1]) if "--age" in argv else 30
    cands, why, newest, n = candidates(age)
    out = [f"BF42AI switch retirement report (newest HANDOFF session s8t{newest}, age {age})", f"{n} switches in switches.txt; {len(cands)} candidates", "",
           "kept, by reason:"] + [f"  {v:4d}  {k}" for k, v in why.most_common()] + ["", "candidates (name, last HANDOFF session naming it, brain reads):"]
    out += [f"  {k:24s} s8t{s or '-':<5} {r}" for k, s, r in cands]
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    open(os.path.join(HERE, "reports", "swretire.txt"), "w", encoding="utf-8", newline="\n").write("\n".join(out) + "\n")
    print("\n".join(out[:16])); print(f"... -> reports\\swretire.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
